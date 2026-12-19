"""One outbound Wi-Fi TCP session to the ESP32. No commands survive reconnection."""
import asyncio
import hmac
import secrets
import socket
from device_address import paired_hosts
from pathlib import Path
import json
import os
import queue
import struct

import time
import math
import numpy as np


HEADER_STRUCT = struct.Struct("<BBIQH")
DEVICE_ID = os.getenv("SPINDLE_DEVICE_ID","spindlesense-01")


def decode(packet):
    if len(packet)!=616:
        raise ValueError("Invalid vibration length")
    kind, version, seq, us, count = HEADER_STRUCT.unpack_from(packet)
    if (kind,version,count)!=(1,1,100):
        raise ValueError("Invalid vibration header")
    return seq,us,np.frombuffer(packet,"<i2",offset=16).reshape(100,3)/8192


def read_features(payload):
    data=json.loads(payload)
    numeric=("timestamp_us","sequence","rpm","target_rpm","current_mv","tach_pulses",
             "current_avg_a","current_peak_a","motor_duty","target_duty")
    if isinstance(data,dict) and "stop_reason" in data:
        numeric+=("stop_id","stop_ms","stop_heartbeat_ms","stop_rpm","stop_pwm","session_id")
        if not isinstance(data["stop_reason"],str):
            raise ValueError("Invalid stop code")
    flags=("rpm_valid","current_valid","motor_armed","motor_running","driver_ready")
    if isinstance(data,dict) and "tape_active" in data:
        flags+=("tape_active",)
    if not isinstance(data,dict) or set(data)-set(numeric+flags+("stop_reason","mic_valid","sound_dbfs","sound_bands_dbfs")):
        raise ValueError("Unexpected device payload")
    if not all(type(data[k]) in (float,int) and math.isfinite(data[k]) for k in numeric):
        raise ValueError("Invalid measurement")
    if not all(type(data[k]) is bool for k in flags):
        raise ValueError("Invalid device flags")
    clean={k:data[k] for k in numeric+flags}
    if "stop_reason" in data:
        clean["stop_reason"]=data["stop_reason"]
    return clean



HEADER = struct.Struct("<BHII")
TOPICS = {1:"vib",2:"feat",3:"status",5:"ack"}


def link_key():
    path = Path(__file__).resolve().parents[1]/"firmware"/"SpindleSense"/"link_key.h"
    key = bytes(map(int,path.read_text().split("{")[1].split("}")[0].split(",")))
    if len(key)!=32:
        raise ValueError("Invalid device key")
    return key


def sign(key, data):
    return hmac.digest(key,data,"sha256")


async def read_frame(reader,key,expected):
    header=await reader.readexactly(HEADER.size)
    kind,n,seq,tick=HEADER.unpack(header)
    if not 0<n<=768 or kind not in TOPICS or seq!=expected:
        raise ValueError("Invalid frame header")
    payload=await reader.readexactly(n)
    if not hmac.compare_digest(await reader.readexactly(32),sign(key,header+payload)):
        raise ValueError("Invalid frame signature")
    return TOPICS[kind],payload,tick


class StreamClock:
    """Estimate queue delay from consecutive ESP millisecond ticks, including wrap."""
    def __init__(self):
        self.previous = None
        self.delay = 0.0

    def observe(self, tick, arrival):
        if self.previous is not None:
            prev_tick, prev_arrival = self.previous
            elapsed = ((tick - prev_tick) & 0xffffffff) / 1000
            # Allow for oscillator drift during long sessions.
            self.delay = max(0.0, self.delay + arrival - prev_arrival - elapsed * 1.001)
        self.previous = tick, arrival
        return self.delay


class DirectSource:
    def __init__(self):
        self.host=""
        self.port=8766
        self._task=self._writer=None
        self.error=""
        self.attempts=0
        self.last_rssi=None
        self.connected = False
        self.status = {}
        self.latest_feat = {}
        self.last_ack = ""
        self.ping_rtt_ms = None
        self._ping_sent = None
        self._cmd_id = time.time_ns() & 0x3fffffff
        self._status_time = 0.0
        self.connected_at = 0.0
        self._last_feature_time = 0.0
        self.notify = lambda: None
        self.on_feature = lambda feature: None
        self.stops = queue.SimpleQueue()
        self._stop_key = None
        self._packets = queue.Queue(maxsize=32)


    def start(self):
        self._task=asyncio.create_task(self._run())

    def stop(self):
        self.connected=False
        if self._writer:
            self._writer.close()
        if self._task:
            self._task.cancel()

    async def _run(self):
        retry=.3
        while True:
            stage="discovery"
            try:
                hosts=await asyncio.to_thread(paired_hosts)
                if not hosts:
                    self.host=""
                    self.attempts=0
                    self.error="Waiting for ESP32 on the Wi-Fi hotspot"
                    self.notify()
                    await asyncio.sleep(1)
                    continue
                # Windows can briefly retain an old lease alongside the new one.
                self.host=hosts[(hosts.index(self.host)+1)%len(hosts)] if self.host in hosts else hosts[0]
                self.attempts+=1
                key=link_key()
                stage="connect"
                reader,writer=await asyncio.wait_for(asyncio.open_connection(self.host,self.port),3.5 if len(hosts)==1 else 1.5)
                self._writer=writer
                writer.get_extra_info("socket").setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
                stage="handshake"
                challenge=await asyncio.wait_for(reader.readexactly(16),3.5)
                nonce=secrets.token_bytes(16)
                writer.write(nonce+sign(key,b"S"+challenge+nonce))
                self._session=sign(key,b"K"+challenge+nonce)
                stage="stream"
                clock=StreamClock()
                self._tx=seq=0
                self._ping_sent=None
                self.last_ack=""
                while True:
                    seq+=1
                    idle = (self.latest_feat.get("motor_armed") is False and
                            self.latest_feat.get("motor_running") is False and
                            self.latest_feat.get("motor_duty")==0 and self.latest_feat.get("rpm")==0)
                    topic,payload,tick=await asyncio.wait_for(read_frame(reader,self._session,seq),7 if idle else 4)
                    arrival=time.monotonic()
                    delay=clock.observe(tick,arrival)
                    # Consume every authenticated sequence number, but never let
                    # a delayed TCP burst refresh the drive controls.
                    if delay>=.5:
                        continue
                    self._tick=tick
                    self._arrival=arrival-delay
                    if topic=="status":
                        status=json.loads(payload)
                        if not isinstance(status,dict) or status.get("device_id")!=DEVICE_ID or not status.get("tcp_ok"):
                            raise ValueError("Unexpected device")
                        if not self.connected:
                            self.connected_at=arrival
                            print(f"[TCP] Authenticated {DEVICE_ID} at {self.host}:{self.port}")
                        self.connected=True
                        self.attempts=0
                        self.last_rssi=status.get("wifi_rssi")
                        self.error=""
                        retry=.3
                    self._receive(topic,payload)
            except asyncio.IncompleteReadError as exc:
                self.error=f"{self.host} closed the {stage} ({len(exc.partial)}/{exc.expected} bytes)"
                print(f"[TCP] Peer closed stream ({len(exc.partial)}/{exc.expected} bytes)")
            except asyncio.TimeoutError:
                self.error=f"{self.host} / {stage} timeout"
            except (OSError,EOFError,ValueError,KeyError,IndexError,TypeError) as exc:
                self.error=f"{self.host} / {stage} / {type(exc).__name__}"
            finally:
                if self.connected and self.last_rssi is not None:
                    self.error+=f" · last Wi-Fi {self.last_rssi} dBm"
                self.connected=False
                self.last_ack=""
                self.latest_feat={}
                self.status={}
                self.ping_rtt_ms=None
                self.drain_packets()
                if self._writer:
                    self._writer.close()
                    self._writer=None
                self.notify()
            # Try the next paired address promptly after a DHCP change.
            await asyncio.sleep(.15 if stage=="connect" and len(hosts)>1 else retry)
            retry=min(1.5,retry*2)

    def _enqueue_pair(self, raw_vib: bytes, feat_dict: dict):
        if self._packets.full():
            try:
                self._packets.get_nowait()
            except queue.Empty:
                pass
        self._packets.put_nowait((time.monotonic(),[("vib", raw_vib), ("feat", json.dumps(feat_dict).encode("utf-8"))]))
        self.notify()

    def _receive(self,topic,payload):
        if topic=="status":
            self.status=json.loads(payload)
            self._status_time=time.monotonic()
            self.notify()
        elif topic == "ack":
            try:
                ack = json.loads(payload.decode("utf-8"))
                if ack.get("cmd") == "ping" and self._ping_sent is not None:
                    self.ping_rtt_ms = round((time.monotonic() - self._ping_sent) * 1000.0, 1)
                    self._ping_sent = None
                elif ack.get("cmd") not in ("set_state","keepalive"):
                    self.last_ack = f"{ack.get('cmd','').upper()}: {ack.get('msg','')}"
            except Exception:
                pass
        elif topic == "feat":
            try:
                feature=read_features(payload)
                if "session_id" in feature and feature["session_id"]!=self.status.get("session_id"):
                    return
                key=(feature.get("session_id"),feature.get("stop_id"))
                if feature.get("stop_id") and key!=self._stop_key:
                    self._stop_key=key
                    self.stops.put(feature)
                    self.notify()
                self.latest_feat=feature
                self._last_feature_time=time.monotonic()
                self.on_feature(feature)
                self.notify()
            except (ValueError, TypeError, KeyError, OverflowError):
                self.latest_feat={}
        elif topic == "vib":
            st=self.status
            now=time.monotonic()
            if (not self.connected or not st.get("online") or
                    "session_id" not in st or now-self._status_time>4 or
                    not self.latest_feat or now-self._last_feature_time>.6 or len(payload)!=616):
                return
            kind,version,seq,ts_us,count=HEADER_STRUCT.unpack_from(payload)
            if (kind,version,count)!=(1,1,100):
                return
            feat=dict(self.latest_feat)
            if abs(feat["timestamp_us"]-ts_us)>500000:
                return
            feat.update(feature_sequence=feat["sequence"],feature_timestamp_us=feat["timestamp_us"],
                        sequence=seq,timestamp_us=ts_us,device_id=DEVICE_ID,
                        boot_id=st["session_id"],accel_valid=st.get("mpu_ok") is True)
            self._enqueue_pair(payload,feat)

    def drain_packets(self):
        out = []
        while True:
            try:
                received, packets = self._packets.get_nowait()
                if time.monotonic()-received < .5:
                    out.extend(packets)
            except queue.Empty:
                break
        return out

    def send_cmd(self, cmd: str, **kwargs) -> str:
        if not self.connected or not self._writer or self._writer.is_closing():
            return "TCP disconnected"
        # A background latency probe is optional. Let the stream deadline
        # handle a late packet; never queue a ping or close a link for it.
        stalled=time.monotonic()-self._arrival>.8 or self._writer.transport.get_write_buffer_size()>2048
        if stalled and (cmd=="ping" or (cmd=="set_state" and kwargs.get("state")!="STOP")):
            if cmd=="ping":
                self.ping_rtt_ms=None
                return "Ping skipped"
            return "Indicator skipped"
        if stalled:
            self._writer.close()
            return "TCP stalled"
        self._cmd_id += 1
        body = {"id": self._cmd_id, "cmd": cmd, **kwargs}
        if cmd == "ping":
            self._ping_sent = time.monotonic()
        if cmd in ("run_rpm","run_pwm","buzzer_test","arm","start","start_pwm","set_pwm","set_rpm","stop"):
            self.last_ack = ""
        data=json.dumps(body,separators=(",",":")).encode()
        if len(data)>=256:
            return "Invalid command length"
        self._tx+=1
        frame=HEADER.pack(4,len(data),self._tx,self._tick)+data
        self._writer.write(frame+sign(self._session,frame))
        return f"Sent {cmd.upper()} (#{self._cmd_id})"
