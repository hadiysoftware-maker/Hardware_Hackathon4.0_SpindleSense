import asyncio
from session_report import Report
from contextlib import ExitStack

import json
import os
import sqlite3
import struct
import time
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException
from assets import Dashboard
from fastapi.responses import FileResponse
import uvicorn
from analysis import Monitor, MIN_WINDOWS, FIXED
from tcp_source import DEVICE_ID, decode
from tcp_source import DirectSource
from runtime import Runtime



ROOT = Path(__file__).resolve().parents[1]
DATA = Path(os.getenv("SPINDLE_DATA", ROOT/"data"/"hardware"))
DATA.mkdir(parents=True,exist_ok=True)
REC = struct.Struct("<QQBI")
TOPICS = ["status","vib","feat"]


class Service:
    def __init__(self):
        self.db = sqlite3.connect(DATA/"hardware.sqlite")
        self.db.execute("CREATE TABLE IF NOT EXISTS refs(bin TEXT PRIMARY KEY, samples TEXT, saved TEXT)")
        self.refs = {k:json.loads(v) for k,v in self.db.execute("SELECT bin,samples FROM refs")}
        self.device = DirectSource()
        self.current_alarm=None
        self.device.on_feature=self.check_current
        self.mode = "tcp"
        self.monitor = Monitor(self.refs)
        self.latest = {}
        self.record = None
        self.last_partial=None
        self.sessions = sorted(p.stem for p in DATA.glob("*.bin") if p.stem.isdigit())
        self.last = 0
        self._last_state_sent = None
        self.auto_stop=True
        self.start_deadline=0.0
        self.alarm_key=None
        self.last_alarm=None
        self.run_context=None
        self.recorded_stop=None
        self._last_ping = 0.0
        self._last_beep = -10.0
        self.operator = None
        self.runtime = Runtime(self.db)
        self.incoming = asyncio.Event()

    def publish(self):
        self.runtime.update(self)
        for changed in self.runtime.clients:
            changed.set()

    def process(self, packets):
        if not packets:
            return
        raw = None
        for topic,payload in packets:
            if topic=="vib":
                raw = payload
            if topic=="feat" and raw:
                f = json.loads(payload)
                if f.get("device_id") != DEVICE_ID:
                    raise ValueError("Unknown hardware source")
                previous=self.latest.get("f",{})
                self.latest = self.monitor.ingest(raw,f)
                if f.get("motor_armed"):
                    self.start_deadline=0.0
                if previous.get("motor_armed") and not f.get("motor_armed"):
                    self.operator=None
                    self.auto_stop=True
                    self.device.last_ack=""
                self.last = time.monotonic()
                self.describe_alarm()
                self.publish()
                self.save_signals(self.latest,raw,payload)
                raw=None

    def start_recording(self):
        session=str(time.time_ns())
        with ExitStack() as stack:
            self.log=stack.enter_context((DATA/(session+".bin")).open("xb"))
            self.html=stack.enter_context((DATA/(session+".html")).open("x",encoding="utf8",newline=""))
            self.report=Report(self.html,session)
            self.files=stack.pop_all()
        self.recorded_stop=None
        self.record=session
        self.flush_at=0

    def save_signals(self,view,raw,payload):
        if not self.record:
            return
        f=view["f"]
        stamp=f["timestamp_us"]
        feature_us=f.get("feature_timestamp_us",stamp)
        host=time.time_ns()
        m=view["metrics"]
        explanation=" ".join(view.get("alarm",{}).get(k,"") for k in ("reason","action")).strip() or view.get("note","")
        if self.current_alarm:
            explanation=self.current_alarm["reason"]+" "+self.current_alarm["action"]+" "+explanation
        if self.recorded_stop and self.recorded_stop[:2]==(f.get("session_id"),f.get("stop_id")):
            explanation=self.recorded_stop[2]
            self.recorded_stop=None
        try:
            if raw is not None:
                self.log.write(REC.pack(host,stamp,1,len(raw))+raw)
            self.log.write(REC.pack(host,feature_us,2,len(payload))+payload)
            self.report.append(host,f["sequence"],f["rpm"] if f["rpm_valid"] else None,
                f["current_avg_a"] if f["current_valid"] else None,f["motor_duty"],m.get("rms"),
                view.get("report_state",view["state"]),m.get("health_pct"),view["wave"],view["fft"],f["session_id"],stamp,m.get("peak"),
                explanation)
            if time.monotonic()>=self.flush_at:
                for stream in [self.log,self.html]:
                    stream.flush()
                self.flush_at=time.monotonic()+1
        except OSError as exc:
            self.finish()
            self.runtime.report("RECORDING",str(exc),"error")

    def finish(self):
        if self.record:
            session,self.record=self.record,None
            try:
                self.report.close()
            finally:
                self.files.close()
            if (DATA/(session+".bin")).stat().st_size:
                self.sessions.append(session)

    def capture_partial(self):
        if self.fresh() or not self.device.connected:
            return
        view,_=self.live_view()
        if not view.get("partial"):
            return
        f=view["f"]
        key=(f["session_id"],f["sequence"])
        if key==self.last_partial:
            return
        self.last_partial=key
        self.monitor.history.append([f["rpm"] if f["rpm_valid"] else None,
                                     f["current_avg_a"] if f["current_valid"] else None,None])
        self.save_signals(view,None,json.dumps(f).encode())
        self.publish()

    def check_current(self,f):
        # Inspect each valid 10 Hz current reading independently of vibration pairing.
        boot=f.get("session_id",f.get("boot_id"))
        alarm=self.current_alarm
        if alarm and alarm["boot"]!=boot:
            self.current_alarm=alarm=None
        running=f.get("motor_running") and f.get("motor_armed")
        if alarm and alarm["level"]=="error":
            if running:
                return  # A requested stop stays latched until disarm.
            if f.get("stop_reason")=="diagnostic" and not f.get("motor_armed"):
                alarm["action"]="Automatic stop confirmed. Inspect the load before restarting."
                return
            self.current_alarm=alarm=None
        if not running or not f.get("current_valid") or abs(f.get("current_avg_a",0))<=1.0:
            if alarm and running and f.get("current_valid"):
                self.runtime.report("OVERCURRENT","Supply current returned to 1 A or below.","ok")
            self.current_alarm=None
            return
        manual=not self.auto_stop and self.operator is not None
        if manual and alarm:
            return
        reason=f"Supply current exceeded 1 A ({f['current_avg_a']:.3f} A)."
        if manual:
            action="Auto-stop OFF. Motor running. Use Stop manually."
        else:
            result=self.device.send_cmd("set_state",state="STOP")
            if result.startswith("Sent"):
                self._last_state_sent="STOP"
                action="Auto-stop ON. Stop requested. Waiting for disarm."
            else:
                action="Stop unconfirmed. Use the physical cutoff."
            self.start_deadline=0.0
        level="warn" if manual else "error"
        self.current_alarm=dict(boot=boot,label="Overcurrent",level=level,reason=reason,action=action)
        self.runtime.report("OVERCURRENT",reason+" "+action,level)

    def describe_alarm(self):
        view=self.latest
        f=view["f"]
        state=view["state"]
        view.pop("alarm",None)
        if not f.get("motor_running"):
            self.alarm_key=None
            if self.last_alarm and self.last_alarm["boot"]==f.get("boot_id") and f.get("stop_reason")=="diagnostic":
                view["alarm"]=dict(self.last_alarm,action="Automatic stop confirmed. Inspect before restarting.")
            return
        if state not in ("CHECK","STOP"):
            if self.alarm_key and state=="GO":
                self.runtime.report("VIBRATION","Vibration returned to the learned range.","ok")
            self.alarm_key=None
            return
        note=view.get("note","")
        if "imbalance" in note:
            label="Possible imbalance"
        elif "looseness" in note:
            label="Possible looseness"
        elif "bearings" in note:
            label="Inspect bearings"
        else:
            label="Inspect load and mounting"
        manual=self.manual_alarm()
        mode="Auto-stop OFF" if manual else "Auto-stop ON"
        action=("Warning only. Motor running." if state=="CHECK" else
                "Motor running. Use Stop manually." if manual else "Automatic stop requested.")
        action=mode+". "+action
        view["alarm"]=dict(label=label,action=action,reason=note,boot=f.get("boot_id"))
        key=(state,label,manual)
        if key!=self.alarm_key:
            rms=view.get("metrics",{}).get("rms")
            level=f"{rms:.4f} g RMS / " if rms is not None else ""
            self.runtime.report("VIBRATION",f"{level}{f['rpm']:.0f} rpm / {note} {action}",
                                "error" if state=="STOP" else "warn")
            self.alarm_key=key
        if state=="STOP" and not manual:
            self.last_alarm=view["alarm"]

    def record_stop(self,event):
        context=""
        if self.run_context and event["session_id"]==self.run_context[0] and event["stop_id"]!=self.run_context[1]:
            context="Vibration and current auto-stop "+("ON" if self.run_context[2] else "OFF")
            if event["stop_reason"]=="diagnostic" and self.current_alarm and self.current_alarm["level"]=="error":
                context+=" / "+self.current_alarm["reason"]
            elif event["stop_reason"]=="diagnostic" and self.last_alarm:
                context+=" / "+self.last_alarm["reason"]
            self.run_context=None
        self.runtime.stop_event(event,context=context)
        if self.record and self.runtime.last_stop:
            self.recorded_stop=(event["session_id"],event["stop_id"],self.runtime.last_stop["value"])

    def manual_alarm(self):
        f=self.latest.get("f",{})
        return (not self.auto_stop and self.operator is not None and
                f.get("motor_armed") and f.get("motor_running") and self.fresh())

    def indicator_state(self):
        st=self.monitor.state
        if self.current_alarm and self.current_alarm["level"]=="error" and self.latest.get("f",{}).get("motor_running"):
            return "STOP"
        if self.current_alarm and self.current_alarm["level"]=="warn" and st!="STOP":
            return "CHECK"
        # Advisory applies only to the active operator's running session.
        if st=="STOP" and self.manual_alarm():
            return "CHECK"
        return st

    def drive_command(self, cmd, value, operator):
        f = self.latest.get("f", {})
        if cmd == "stop":
            self.operator = None
            self.start_deadline=0.0
            self.auto_stop=True
            return self.device.send_cmd("stop")
        if not self.fresh() or 'motor_armed' not in f:
            return "Drive locked. Check telemetry and firmware."
        if f.get("driver_ready") is False:
            return "PWM output initialization failed"
        if not all(f.get(k) for k in ('accel_valid','current_valid','rpm_valid')) or (self.monitor.state == "STOP" and not ((cmd=="keepalive" or (cmd=="auto_stop" and value==1)) and self.manual_alarm())):
            return "Drive locked. Check sensors."
        if self.current_alarm and self.current_alarm["level"]=="error" and f.get("motor_running"):
            return "Drive locked. Overcurrent stop pending."
        if cmd=="auto_stop":
            if (operator is None or self.operator is not operator or not f.get("motor_running") or
                not f["motor_armed"] or type(value) is not int or value not in (0,1)):
                return "Only the running drive owner can change auto-stop"
            self.auto_stop=bool(value)
            current=self.device.latest_feat
            self.check_current(current if isinstance(current,dict) and current else f)
            self.run_context=(f["boot_id"],f.get("stop_id",0),self.auto_stop)
            self.describe_alarm()
            self.incoming.set()
            result="Vibration and current auto-stop "+("ON" if self.auto_stop else "OFF")
            self.runtime.report("COMMAND",result,"info" if self.auto_stop else "warn")
            return result
        if cmd=="run":
            if self.device.status.get("one_click") is not True:
                return "Start requires firmware 1.6.2 or later"
            if (operator is None or self.operator is not None or f.get("motor_running") is not False
                or f["motor_armed"] is not False or f.get("rpm")!=0 or f.get("motor_duty")!=0
                or not f.get("driver_ready") or self.monitor.state!="IDLE"):
                return "Wait for a stationary, idle drive"
            if (not isinstance(value,dict) or type(value.get("autoStop")) is not bool
                or type(value.get("target")) is not int or value.get("mode") not in ("rpm","pwm")
                or type(value.get("boot")) is not int or value["boot"]!=f["boot_id"]):
                return "Invalid or expired Start request"
            target=value["target"]
            mode=value["mode"]
            lo,hi=(750,3300) if mode=="rpm" else (1,85)
            if not lo<=target<=hi:
                return "Target out of range"
            if value["autoStop"] and abs(f.get("current_avg_a",0))>1:
                return "Start blocked. Supply current exceeds 1 A."
            result=self.device.send_cmd("run_"+mode,target=target)
            if result.startswith("Sent "):
                self.operator=operator
                self.auto_stop=value["autoStop"]
                self.run_context=(f["boot_id"],f.get("stop_id",0),self.auto_stop)
                self._last_state_sent=None
                self.alarm_key=self.last_alarm=self.current_alarm=None
                self.start_deadline=time.monotonic()+1.5
                self.monitor.learning,self.monitor.samples=None,[]
                self.runtime.report("COMMAND",f"Start {target} {mode.upper()} / Vibration and current auto-stop "+
                                    ("ON" if self.auto_stop else "OFF"),"info" if self.auto_stop else "warn")
            return result
        if cmd == "arm":
            if self.operator is not None and self.operator is not operator or self.start_deadline:
                return "Drive already reserved"
            if operator is None or f.get("motor_running") or f["motor_armed"] or f.get("rpm"):
                return "Drive must be stationary and disarmed"
            result=self.device.send_cmd("arm")
            self.operator=None if result in ("TCP stalled","TCP disconnected") else operator
            self.auto_stop=not (self.operator is operator and type(value) is int and value==0)
            return result
        if operator is None or self.operator is not operator or not f["motor_armed"]:
            return "Arm from this window first"
        if cmd == "keepalive":
            self.device.send_cmd("keepalive")
            return ""
        duty = f.get("target_duty",0)
        if cmd in ("pwm","start_pwm"):
            if not f.get("driver_ready") or "target_duty" not in f:
                return "PWM requires firmware 1.2"
            if cmd == "pwm" and type(value) is int and 1 <= value <= 85:
                if f.get("motor_running") and not duty:
                    return "Stop before switching modes"
                self.monitor.learning,self.monitor.samples = None,[]
                self.monitor.clear()
                return self.device.send_cmd("set_pwm", duty=value)
            if (cmd == "start_pwm" and not f.get("motor_running") and not f.get("rpm")
                    and not f.get("target_rpm") and 1 <= duty <= 85 and type(value) is int and value == duty):
                return self.device.send_cmd("start_pwm")
            return "Apply and confirm a PWM target of 1-85%"
        if duty and (cmd=="start" or (cmd=="rpm" and f.get("motor_running"))):
            return "Stop before switching modes"
        if cmd == "rpm" and type(value) is int and 750 <= value <= 3300:
            self.monitor.learning,self.monitor.samples = None,[]
            self.monitor.clear()
            return self.device.send_cmd("set_rpm", rpm=value)
        if cmd == "start" and not f.get("motor_running") and 750 <= f.get("target_rpm",0) <= 3300:
            return self.device.send_cmd("start")
        return "Apply a target between 750 and 3300 rpm"

    def command(self, cmd, value, operator=None):
        if cmd in ("auto_stop","run","arm","start","start_pwm","stop","rpm","pwm","keepalive"):
            return self.drive_command(cmd,value,operator)
        m = self.monitor
        if cmd=="buzzer_test":
            if not self.fresh() or not self.device.status.get("buzzer_test"):
                return "Connect ESP32 firmware 1.5.0 or later"
            f=self.latest["f"]
            if (m.state!="IDLE" or f.get("motor_running",True) or f.get("motor_armed",True)
                    or f.get("rpm")!=0 or not f.get("rpm_valid")):
                return "Buzzer test requires idle, disarmed hardware"
            now=time.monotonic()
            if now-self._last_beep<7:
                return "Wait seven seconds between tests"
            self._last_beep=now
            return self.device.send_cmd("buzzer_test")
        if cmd=="finish":
            self.finish()
            return "Recording closed"
        if cmd not in ("learn","save","cancel","reset","record"):
            return "Unsupported command"
        if cmd!="cancel" and not self.fresh() and not (cmd=="record" and self.live_view()[0].get("partial")):
            return "Waiting for live measurements"
        if cmd=="learn" and m.ready and m.key not in self.refs:
            m.learning,m.samples = m.key,[]
            m.blocks.clear()
        elif cmd=="cancel":
            m.learning,m.samples = None,[]
        elif cmd=="save" and m.learning==m.key and len(m.samples)==MIN_WINDOWS:
            with self.db:
                self.db.execute("INSERT INTO refs VALUES(?,?,datetime('now'))",(m.key,json.dumps(m.samples)))
            self.refs[m.key] = m.samples
            m.learning,m.samples = None,[]
            m.clear()
        elif cmd=="reset" and value==m.key and value in self.refs:
            with self.db:
                self.db.execute("DELETE FROM refs WHERE bin=?",(value,))
            del self.refs[value]
            m.clear()
        elif cmd=="record" and not self.record:
            try:
                self.start_recording()
            except OSError as exc:
                return f"Recording failed: {exc}"
        else:
            return "Unavailable in current condition"
        return cmd.upper()+" acknowledged"

    def fresh(self):
        return bool(self.latest and self.device.connected and self.device.status.get("online") is True
                    and self.device.status.get("mpu_ok",True) and self.latest["f"]["boot_id"] == self.device.status.get("session_id")
                    and time.monotonic()-self.last < 1)

    def live_view(self):
        # Independent 10 Hz features are display-only without a vibration packet.
        now=time.monotonic()
        link=self.device
        if self.fresh() and link.status.get("mpu_ok") is True:
            return self.latest,now-self.last
        f=link.latest_feat
        age=now-link._last_feature_time
        if (not link.connected or not link.status.get("online") or not f or age>=1
                or now-link._status_time>4 or f.get("session_id")!=link.status.get("session_id")):
            return {},now-self.last
        # The first feature frame can precede the first vibration block.
        if link.status.get("mpu_ok") is True and not self.last and now-link.connected_at<.35:
            return {},age
        diag=link.status.get("mpu_diag")
        if diag not in ("no ACK 0x68/0x69","SDA low","SCL low","bus init","ID read","unexpected ID",
                        "configuration","clock","FIFO stalled","status read","count read","FIFO read","FIFO reset"):
            diag="no vibration packets"
        return dict(f=dict(f,accel_valid=False,feature_sequence=f["sequence"]),
                    partial=True,state="SENSOR FAULT",
                    report_state=f"SENSOR FAULT - MPU-6050 {diag}",
                    note=f"MPU-6050 - {diag}. Check power, ground, SDA GPIO4 and SCL GPIO5.",
                    metrics={},wave=[],fft=[],history=list(self.monitor.history),events=[],fixed=FIXED,
                    key="Vibration unavailable",known=False,ready=False,coverage=list(self.refs),
                    learning=None,count=0,minimum=MIN_WINDOWS),age

    async def run(self):
        while True:
            self.incoming.clear()
            if not self.device.connected:
                if self.last:
                    self.last=0
                    self.operator=None
                    self.auto_stop=True
                    self._last_state_sent=None
                    self.start_deadline=0.0
                    self.publish()
            while not self.device.stops.empty():
                self.record_stop(self.device.stops.get_nowait())
                self.publish()
            pkts = self.device.drain_packets()
            for i in range(0,len(pkts),2):
                try:
                    self.process(pkts[i:i+2])
                except Exception as exc:
                    print(f"[TCP] Packet skipped: {exc}")
            self.capture_partial()
            if self.start_deadline and time.monotonic()>=self.start_deadline:
                self.drive_command("stop",None,None)
                self.runtime.report("COMMAND","Start unconfirmed. Stop requested.","error")
                self.publish()
            if time.monotonic() - self._last_ping >= 1.5:
                self._last_ping = time.monotonic()
                self.device.send_cmd("ping")
            st = self.indicator_state()
            if st=="IDLE" and self._last_state_sent=="CHECK":
                st="GO"
            elif st in ("IDLE","RAMPING","WAITING","SENSOR FAULT") and self._last_state_sent!="STOP":
                self._last_state_sent=None
            if self.fresh() and st in ("GO","CHECK","STOP","LEARNING") and st != self._last_state_sent:
                if self.device.send_cmd("set_state", state=st).startswith("Sent"):
                    self._last_state_sent = st
            self.runtime.update(self)
            try:
                await asyncio.wait_for(self.incoming.wait(),.25)
            except asyncio.TimeoutError:
                pass


@asynccontextmanager
async def lifespan(app):
    global service
    service = Service()
    loop = asyncio.get_running_loop()
    service.device.notify = lambda: loop.call_soon_threadsafe(service.incoming.set)
    service.device.start()
    jobs = [asyncio.create_task(service.run())]
    try:
        yield
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs,return_exceptions=True)
        service.device.notify = lambda: None
        service.device.stop()
        service.finish()
        service.db.close()


app = FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None)


@app.get("/health")
async def health():
    return service.runtime.snapshot(service)


@app.get("/events")
async def events(group: str="",level: str="",q: str="",before: int=0):
    return service.runtime.search(group,level,q,before)


@app.get("/file/{name}")
def download(name:str,download:bool=False):
    session=Path(name).stem
    if session not in service.sessions or name not in (session+".html",session+".bin") or not (DATA/name).is_file():
        raise HTTPException(404)
    if name.endswith(".html"):
        return FileResponse(DATA/name,media_type="text/html",filename="SpindleSense-"+name,
                            content_disposition_type="attachment" if download else "inline",
                            headers={"Cache-Control":"no-store","X-Content-Type-Options":"nosniff"})
    return FileResponse(DATA/name,filename="SpindleSense-"+name)


@app.websocket("/ws")
async def stream(ws: WebSocket):
    if ws.headers.get("host","").split(":")[0] not in ("127.0.0.1","localhost","testserver") or ws.headers.get("origin") not in (None,"http://"+ws.headers.get("host","")):
        await ws.close()
        return
    await ws.accept()
    s = service
    ack = ""
    changed = asyncio.Event()
    s.runtime.clients.add(changed)
    receive = asyncio.create_task(ws.receive_json())
    event_cursor = -1
    wake = None
    try:
        while True:
            changed.clear()
            s.runtime.update(s)
            status = s.runtime.states
            changes = list(s.runtime.events) if s.runtime.serial != event_cursor else None
            event_cursor = s.runtime.serial
            view,age=s.live_view()
            await ws.send_json(dict(**view,age=age,
                                    record=s.record,
                                    sessions=s.sessions,ack=(s.device.last_ack if ack.startswith("Sent") else ack),
                                    mode=s.mode,tcp_connected=s.device.connected,operator=s.operator is ws,auto_stop=s.auto_stop,starting=bool(s.start_deadline),
                                    device_status=s.device.status,ping_ms=s.device.ping_rtt_ms,
                                    current_alarm=s.current_alarm if view else None,
                                    tcp_attempts=s.device.attempts,last_rssi=s.device.last_rssi,
                                    changes=changes,last_stop=s.runtime.last_stop,link_state=status["TELEMETRY"][0],tcp_state=status["TCP"][0]))
            wake = asyncio.create_task(changed.wait())
            # One outstanding receive. Coalesce bursts and keep idle connections observable.
            done,_ = await asyncio.wait([receive,wake],timeout=.5,return_when=asyncio.FIRST_COMPLETED)
            if wake not in done:
                wake.cancel()
            if receive in done:
                msg = receive.result()
                receive = asyncio.create_task(ws.receive_json())
                if not isinstance(msg,dict) or not isinstance(msg.get("cmd"),str):
                    continue
                result = s.command(msg["cmd"],msg.get("value"),ws)
                if msg["cmd"]=="arm" and s.operator is ws:
                    s.runtime.report("COMMAND","Vibration and current auto-stop "+("ON" if s.auto_stop else "OFF"),"info" if s.auto_stop else "warn")
                if msg["cmd"] != "keepalive":
                    if msg["cmd"] in ("run","buzzer_test","arm","start","start_pwm","stop","rpm","pwm","record","finish","save","cancel","reset","learn"):
                        s.runtime.report("COMMAND",msg["cmd"].upper()+" / "+str(result or "Accepted"),"info")
                    ack = result
                    s.publish()
    except WebSocketDisconnect:
        pass
    finally:
        s.runtime.clients.discard(changed)
        for task in (receive,wake):
            if task:
                task.cancel()
        await asyncio.gather(*(t for t in (receive,wake) if t),return_exceptions=True)
        if s.operator is ws:
            s.operator = None
            s.auto_stop=True
            if s.start_deadline or s.latest.get("f",{}).get("motor_armed"):
                s.start_deadline=0.0
                s.device.send_cmd("stop",reason="browser")


app.mount("/",Dashboard(directory=ROOT/"dashboard",html=True))
if __name__=="__main__":
    uvicorn.run(app,host="127.0.0.1",port=8765)
