import asyncio
from pathlib import Path
import sys
import unittest
import time
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
from tcp_source import HEADER, DEVICE_ID, StreamClock, DirectSource, sign, read_frame
from device_address import BOARD_MAC, ROW, addresses, paired_hosts


class AddressTests(unittest.TestCase):
    def test_only_paired_board_and_usable_entries(self):
        other=bytes.fromhex("000102030405")
        rows=[(other,107,4),(BOARD_MAC,55,2),(BOARD_MAC,86,4),(BOARD_MAC,86,3)]
        table=len(rows).to_bytes(4,"little")+b"".join(
            ROW.pack(1,6,mac,bytes([192,168,137,last]),kind) for mac,last,kind in rows)
        self.assertEqual(addresses(table),["192.168.137.86"])

    def test_explicit_host(self):
        with patch.dict("os.environ",SPINDLE_ESP_HOST="192.168.137.8"):
            self.assertEqual(paired_hosts(),["192.168.137.8"])


class FrameTests(unittest.IsolatedAsyncioTestCase):
    async def test_power_on_and_lease_change(self):
        source=DirectSource()
        old,new="192.168.137.107","192.168.137.86"
        calls=[]
        async def attempt(host,port):
            calls.append((host,port))
            if host==old:
                raise TimeoutError()
            raise asyncio.CancelledError()
        with patch("tcp_source.paired_hosts",side_effect=[[],[old],[old,new]]), \
             patch("tcp_source.link_key",return_value=bytes(32)), \
             patch("tcp_source.asyncio.open_connection",side_effect=attempt), \
             patch("tcp_source.asyncio.sleep"):
            with self.assertRaises(asyncio.CancelledError):
                await source._run()
        self.assertEqual(calls,[(old,8766),(new,8766)])
        self.assertFalse(source.connected)
        self.assertEqual(source.send_cmd("start"),"TCP disconnected")

    def test_delayed_burst_and_device_tick_wrap(self):
        clock=StreamClock()
        self.assertEqual(clock.observe(0xffffff9c,50),0)
        self.assertEqual(clock.observe(0,50.1),0)
        self.assertGreater(clock.observe(100,51.1),.5)
        self.assertGreater(clock.observe(200,51.11),.5)
        self.assertLess(clock.observe(1100,51.21),.05)

    def test_optional_updates_skip_congestion_but_controls_fail_closed(self):
        source=DirectSource()
        source.connected=True
        source._writer=Mock()
        source._writer.is_closing.return_value=False
        source._writer.transport.get_write_buffer_size.return_value=3000
        source._arrival=time.monotonic()
        self.assertEqual(source.send_cmd("set_state",state="CHECK"),"Indicator skipped")
        self.assertEqual(source.send_cmd("ping"),"Ping skipped")
        source._writer.close.assert_not_called()
        self.assertEqual(source.send_cmd("run_rpm",target=750),"TCP stalled")
        source._writer.close.assert_called_once()
        source._writer.write.assert_not_called()

    async def test_cut_frame_reconnects_without_replaying_commands(self):
        source=DirectSource()
        writers=[]
        sessions=[]
        key=bytes(range(32))
        nonce=bytes(16)
        async def connect(host,port):
            if len(writers)==2:
                raise asyncio.CancelledError()
            reader=asyncio.StreamReader()
            writer=Mock()
            writer.is_closing.return_value=False
            writer.transport.get_write_buffer_size.return_value=0
            writers.append(writer)
            challenge=bytes([len(writers)])*16
            session=sign(key,b"K"+challenge+nonce)
            status=('{"device_id":"%s","tcp_ok":true,"session_id":%d}' %
                    (DEVICE_ID,len(writers))).encode()
            frame=HEADER.pack(3,len(status),1,33)+status
            reader.feed_data(challenge+frame+sign(session,frame)+HEADER.pack(1,616,2,50)+b"short")
            reader.feed_eof()
            return reader,writer
        def notify():
            if source.connected:
                sessions.append(source.status["session_id"])
                if len(sessions)==1:
                    source.send_cmd("run_rpm",target=750)
        source.notify=notify
        with patch("tcp_source.paired_hosts",return_value=["localhost"]), \
             patch("tcp_source.link_key",return_value=key), \
             patch("tcp_source.secrets.token_bytes",return_value=nonce), \
             patch("tcp_source.asyncio.open_connection",side_effect=connect), \
             patch("tcp_source.asyncio.sleep"):
            with self.assertRaises(asyncio.CancelledError):
                await source._run()
        self.assertEqual(sessions,[1,2])
        self.assertEqual([w.write.call_count for w in writers],[2,1])
        self.assertTrue(all(w.close.called for w in writers))
        self.assertFalse(source.connected)
        self.assertFalse(source.status)

    async def test_fragmented_and_joined(self):
        reader=asyncio.StreamReader()
        key=bytes(range(32))
        def packet(seq):
            buf=HEADER.pack(5,2,seq,99)+b"{}"
            return buf+sign(key,buf)
        data=packet(1)+packet(2)
        reader.feed_data(data[:6])
        asyncio.get_running_loop().call_soon(reader.feed_data,data[6:])
        for i in (1,2):
            self.assertEqual(await read_frame(reader,key,i),("ack",b"{}",99))

    async def test_reject_replay_tamper_and_oversize(self):
        key=bytes(range(32))
        buf=HEADER.pack(5,2,1,99)+b"{}"
        valid=buf+sign(key,buf)
        for data,n in [(valid,2),(buf+bytes(32),1),(HEADER.pack(2,800,1,9),1),(valid,0)]:
            reader=asyncio.StreamReader()
            reader.feed_data(data)
            reader.feed_eof()
            with self.assertRaises(ValueError):
                await read_frame(reader,key,n)

    def test_idle_probe_does_not_tear_down_slow_stream(self):
        source=DirectSource()
        source.connected=True
        source._writer=Mock()
        source._writer.is_closing.return_value=False
        source._arrival=time.monotonic()-1
        self.assertEqual(source.send_cmd("ping"),"Ping skipped")
        source._writer.write.assert_not_called()
        source._writer.close.assert_not_called()

    def test_command_never_queued_for_later(self):
        s=DirectSource()
        self.assertEqual(s.send_cmd("arm"),"TCP disconnected")
        s.connected=True
        s._writer=Mock()
        s._writer.is_closing.return_value=False
        s._arrival=time.monotonic()-1
        self.assertEqual(s.send_cmd("start"),"TCP stalled")
        s._writer.write.assert_not_called()
        s._writer.close.assert_called_once()

