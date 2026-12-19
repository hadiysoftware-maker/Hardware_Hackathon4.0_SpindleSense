import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import main
from runtime import Runtime
from tcp_source import DirectSource


class RuntimeTests(unittest.TestCase):
    def test_mpu_recovery_requires_fresh_timestamps(self):
        monitor = main.Monitor({})
        monitor.previous = (4500,500000000,1)
        monitor.last_feature_us = 500000000
        f = dict(boot_id=1,sequence=2,timestamp_us=502000000,accel_valid=False,
                 rpm_valid=False,current_valid=False,feature_timestamp_us=500000000)
        with patch("analysis.decode",return_value=(2,502000000,None)):
            with self.assertRaisesRegex(ValueError,"old packet"):
                monitor.ingest(b"",f)
            f["feature_timestamp_us"] = 502000000
            monitor.ingest(b"",f)
            self.assertEqual(monitor.lost,0)
            self.assertIsNone(monitor.history[-2])
            with self.assertRaisesRegex(ValueError,"old packet"):
                monitor.ingest(b"",f)

    def test_idle_edge_locks_until_quiet_and_persistent_noise_faults(self):
        import numpy as np
        monitor=main.Monitor({})
        def sample(seq,valid=False,running=False):
            us=seq*100000
            f=dict(boot_id=1,sequence=seq,timestamp_us=us,accel_valid=True,
                   rpm_valid=valid,current_valid=True,current_avg_a=0,rpm=0,
                   motor_running=running,motor_armed=running,motor_duty=10 if running else 0)
            with patch("analysis.decode",return_value=(seq,us,np.zeros((100,3)))):
                return monitor.ingest(b"",f)
        for i in range(1,12):
            result=sample(i)
            self.assertEqual(result["state"],"SETTLING")
            self.assertFalse(result["f"]["rpm_valid"])
        self.assertEqual(sample(12,True)["state"],"IDLE")
        self.assertEqual(sample(13,running=True)["state"],"SENSOR FAULT")
        for i in range(14,44): self.assertEqual(sample(i)["state"],"SETTLING")
        result=sample(44)
        self.assertEqual(result["state"],"SENSOR FAULT")

    def test_transition_log(self):
        log=Runtime()
        for _ in range(60):
            log.report("WEB","Ready")
        self.assertEqual(log.serial,1)
        for i in range(60):
            log.report("TEST",str(i))
        self.assertEqual(len(log.events),48)
        self.assertEqual(log.events[-1]["id"],61)

    def test_tcp_notify_and_discard_backlog(self):
        tcp=DirectSource()
        events=[]
        tcp.notify=lambda: events.append(True)
        tcp._enqueue_pair(b"sample",{"a":1})
        self.assertEqual(events,[True])
        self.assertEqual(tcp.drain_packets()[0],("vib",b"sample"))
        tcp._enqueue_pair(b"old",{"a":2})
        with patch("tcp_source.time.monotonic",return_value=time.monotonic()+1):
            self.assertEqual(tcp.drain_packets(),[])

    def test_device_disconnect_and_staleness(self):
        with tempfile.TemporaryDirectory() as d, patch.object(main,"DATA",Path(d)):
            s=main.Service()
            try:
                s.device.connected=True
                s.device.status={"online":True,"session_id":9}
                s.latest={"f":{"boot_id":9}}
                s.last=time.monotonic()
                s.publish()
                self.assertEqual(s.runtime.states["TELEMETRY"][0],"Online")
                s.last-=2
                s.runtime.update(s)
                self.assertEqual(s.runtime.states["TELEMETRY"][0],"Stale")
                s.device.status={"online":False}
                s.runtime.update(s)
                self.assertEqual(s.runtime.states["TELEMETRY"][0],"Offline")
                self.assertEqual(s.runtime.states["MOTOR"][0],"Unknown")
                self.assertNotIn("password",json.dumps(s.runtime.snapshot(s)))
            finally:
                s.db.close()

    def test_stop_history(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as temp:
            file=Path(temp)/"events.db"
            db=sqlite3.connect(file)
            log=Runtime(db)
            event=dict(stop_reason="tach_loss",stop_id=1,session_id=9,stop_ms=1500,
                       stop_heartbeat_ms=135,stop_rpm=0,stop_pwm=27)
            log.stop_event(event)
            log.stop_event(event)
            log.report("TACH","Invalid","error")
            db.close()
            db=sqlite3.connect(file)
            log=Runtime(db)
            self.assertIn("27.0%",log.last_stop["value"])
            self.assertEqual(len(log.search("stops","error","rpm")),1)
            self.assertEqual(len(log.search("sensors")),1)
            self.assertEqual(log.search("connection"),[])
            self.assertEqual(log.search(before=log.last_stop["id"]),[])
            db.close()

    def test_health_requires_reference_and_resets(self):
        import numpy as np
        m=main.Monitor({})
        def window(amplitude):
            x=np.zeros((1000,3))
            x[:,0]=amplitude*np.sin(2*np.pi*25*np.arange(1000)/1000)
            m.blocks.clear()
            for block in np.split(x,10):
                m.blocks.append((block,dict(rpm=1500,current_avg_a=.2)))
            m.analyze()
            return m.values.get("health_pct")
        self.assertIsNone(window(.01))
        m.refs[m.key]=[[.007,.01,0,0,0]]*6
        self.assertEqual(window(.01),100)
        self.assertLess(window(.05),100)
        self.assertEqual(window(.3),0)
        m.clear()
        self.assertNotIn("health_pct",m.values)

    def test_features_without_mpu_are_display_only(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(main,"DATA",Path(temp)):
            s=main.Service()
            s.db.close()
            a=s.device
            a.connected=True
            a.status=dict(online=True,mpu_ok=False,session_id=9)
            a._last_feature_time=a._status_time=time.monotonic()
            a.latest_feat=dict(sequence=12,session_id=9,rpm=0,current_avg_a=.21)
            view,age=s.live_view()
            self.assertTrue(view["partial"])
            self.assertFalse(view["f"]["accel_valid"])
            self.assertEqual(view["f"]["current_avg_a"],.21)
            self.assertFalse(s.fresh())
            self.assertEqual(view["wave"],[])
            a._last_feature_time-=2
            self.assertEqual(s.live_view()[0],{})
            a._last_feature_time=time.monotonic()
            a.status["session_id"]=10
            self.assertEqual(s.live_view()[0],{})

    def test_no_alternate_source(self):
        with tempfile.TemporaryDirectory() as temp,patch.object(main,"DATA",Path(temp)):
            s=main.Service()
            try:
                self.assertFalse(s.fresh())
                self.assertEqual(s.command("mode","other"),"Unsupported command")
                self.assertEqual(s.command("record",None),"Waiting for live measurements")
                self.assertEqual(s.latest,{})
            finally:
                s.db.close()
