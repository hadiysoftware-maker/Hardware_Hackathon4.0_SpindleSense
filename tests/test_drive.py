from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
import main


class WebDrive(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        with patch.object(main, "DATA", Path(temp.name)):
            self.s = main.Service()
        self.addCleanup(self.s.db.close)
        self.s.mode = "tcp"
        self.s.device = Mock(connected=True,status={"online":True,"session_id":1})
        self.s.last = time.monotonic()
        self.frame = dict(boot_id=1,motor_armed=False,motor_running=False,rpm=0,target_rpm=0,
                          current_valid=True,accel_valid=True,rpm_valid=True)
        self.s.latest = {"f":self.frame}
        self.client = object()

    def prepare_run(self):
        self.s.device.status["one_click"]=True
        self.s.device.send_cmd.return_value="Sent RUN"
        self.s.monitor.state="IDLE"
        self.frame.update(driver_ready=True,motor_duty=0,target_duty=0)
        return dict(mode="rpm",target=1500,autoStop=False,boot=1)

    def test_single_run_and_manual_alarm(self):
        value=self.prepare_run()
        self.s.command("run",value,self.client)
        self.s.device.send_cmd.assert_called_once_with("run_rpm",target=1500)
        self.assertIs(self.s.operator,self.client)
        self.assertFalse(self.s.auto_stop)
        self.s.command("run",value,object())
        self.s.command("run",value,self.client)
        self.s.device.send_cmd.assert_called_once()
        self.frame.update(motor_armed=True,motor_running=True)
        self.s.monitor.state="STOP"
        self.assertEqual(self.s.indicator_state(),"CHECK")
        self.s.command("keepalive",None,self.client)
        self.s.device.send_cmd.assert_called_with("keepalive")
        self.s.command("stop",None,object())
        self.s.device.send_cmd.assert_called_with("stop")
        self.assertFalse(self.s.start_deadline)
        self.assertIsNone(self.s.operator)

    def test_run_pwm_with_automatic_stop(self):
        value=dict(self.prepare_run(),mode="pwm",target=25,autoStop=True)
        self.s.command("run",value,self.client)
        self.s.device.send_cmd.assert_called_once_with("run_pwm",target=25)
        self.frame.update(motor_armed=True,motor_running=True)
        self.s.monitor.state="STOP"
        self.assertEqual(self.s.indicator_state(),"STOP")
        self.assertIn("locked",self.s.command("keepalive",None,self.client))

    def test_toggle_during_alarm_and_explain_stop(self):
        self.s.command("run",self.prepare_run(),self.client)
        self.frame.update(motor_armed=True,motor_running=True,rpm=1500)
        self.s.monitor.state="STOP"
        self.s.latest.update(state="STOP",note="Possible imbalance. Inspect rotor and shaft.",metrics={"rms":.12})
        self.s.describe_alarm()
        self.s.describe_alarm()
        self.assertEqual(len(self.s.runtime.search("vibration")),1)
        alarm=self.s.latest["alarm"]
        self.assertEqual(alarm["label"],"Possible imbalance")
        self.assertIn("Motor running",alarm["action"])
        self.s.command("auto_stop",1,object())
        self.assertEqual(self.s.indicator_state(),"CHECK")
        self.s.command("auto_stop",1,self.client)
        self.assertEqual(self.s.indicator_state(),"STOP")
        self.assertEqual(self.s.latest["alarm"]["label"],alarm["label"])
        self.assertIn("stop requested",self.s.latest["alarm"]["action"])
        self.assertEqual(len(self.s.runtime.search("vibration")),2)
        self.s.record_stop(dict(session_id=1,stop_id=1,stop_reason="diagnostic",
            stop_rpm=1500,stop_pwm=30,stop_heartbeat_ms=80,stop_ms=15000))
        self.assertIn("Possible imbalance",self.s.runtime.last_stop["value"])
        self.assertIn("auto-stop ON",self.s.runtime.last_stop["value"])
        self.frame.update(motor_running=False,stop_reason="diagnostic")
        self.s.latest.update(state="IDLE")
        self.s.describe_alarm()
        self.assertIn("confirmed",self.s.latest["alarm"]["action"])

    def test_current_limit_warn_toggle_and_confirm(self):
        self.s.command("run",self.prepare_run(),self.client)
        self.frame.update(motor_armed=True,motor_running=True,current_avg_a=1.0)
        self.s.latest.update(state="LEARNING")
        self.s.check_current(self.frame)
        self.assertIsNone(self.s.current_alarm)
        self.frame.update(current_avg_a=1.001)
        self.s.check_current(self.frame)
        self.s.check_current(self.frame)
        self.assertEqual(self.s.current_alarm["level"],"warn")
        self.assertEqual(self.s.indicator_state(),"CHECK")
        self.s.device.send_cmd.assert_called_once()
        self.s.command("auto_stop",1,self.client)
        self.s.check_current(self.frame)
        self.s.device.send_cmd.assert_called_with("set_state",state="STOP")
        self.assertEqual(self.s.device.send_cmd.call_count,2)
        self.assertEqual(self.s.current_alarm["level"],"error")
        self.frame.update(motor_running=False,motor_armed=False,stop_reason="diagnostic",current_avg_a=0)
        self.s.check_current(self.frame)
        self.assertIn("confirmed",self.s.current_alarm["action"])

    def test_current_recovers_or_trips_without_vibration(self):
        self.s.command("run",dict(self.prepare_run(),autoStop=True),self.client)
        self.frame.update(motor_armed=True,motor_running=True,current_avg_a=-1.1)
        self.s.check_current(self.frame)
        self.s.device.send_cmd.assert_called_with("set_state",state="STOP")
        self.assertIn("1.100",self.s.current_alarm["reason"])

    def test_run_fails_closed(self):
        v=self.prepare_run()
        for bad in [None,[],{},dict(v,mode="pwm",target=86),dict(v,target=749),
                    dict(v,target=3301),dict(v,boot=0),dict(v,autoStop=0),dict(v,target=True)]:
            self.s.command("run",bad,self.client)
        for key,val in dict(rpm=1,motor_running=True,motor_armed=True,driver_ready=False,
                            current_valid=False,rpm_valid=False,accel_valid=False,motor_duty=1).items():
            with patch.dict(self.frame,{key:val}):
                self.s.command("run",v,self.client)
        with patch.dict(self.s.device.status,one_click=False):
            self.s.command("run",v,self.client)
        self.s.last-=2
        self.s.command("run",v,self.client)
        self.s.device.send_cmd.assert_not_called()

    def test_manual_alarm_is_scoped_to_running_owner(self):
        self.s.command("arm",0,self.client)
        self.frame.update(motor_armed=True,motor_running=True)
        self.s.monitor.state="STOP"
        self.assertEqual(self.s.indicator_state(),"CHECK")
        self.assertEqual(self.s.command("keepalive",None,self.client),"")
        self.assertIn("locked",self.s.command("rpm",1500,self.client))
        self.frame["rpm_valid"]=False
        self.assertIn("locked",self.s.command("keepalive",None,self.client))
        self.s.command("stop",None,self.client)
        self.s.device.send_cmd.assert_called_with("stop")
        self.assertEqual(self.s.indicator_state(),"STOP")

    def test_automatic_stop_default(self):
        self.s.command("arm",None,self.client)
        self.frame.update(motor_armed=True,motor_running=True)
        self.s.monitor.state="STOP"
        self.assertEqual(self.s.indicator_state(),"STOP")
        self.assertIn("locked",self.s.command("keepalive",None,self.client))

    def test_no_start_with_unverified_inputs(self):
        for key in ("current_valid","accel_valid","rpm_valid"):
            with patch.dict(self.frame,{key:False}):
                self.s.command("arm",None,self.client)
        self.s.command("start",None,self.client)
        del self.frame["motor_armed"]
        self.s.command("arm",None,self.client)
        self.s.command("start",None,self.client)
        self.s.device.send_cmd.assert_not_called()

    def test_order_ownership_and_timeout(self):
        send = self.s.device.send_cmd
        self.s.command("arm",None,self.client)
        send.assert_called_once_with("arm")
        self.frame["motor_armed"] = True
        send.reset_mock()
        self.s.command("start",None,self.client)
        self.s.command("rpm",3301,self.client)
        self.s.command("rpm",1000,object())
        send.assert_not_called()
        self.s.command("rpm",1000,self.client)
        send.assert_called_once_with("set_rpm",rpm=1000)
        self.frame["target_rpm"] = 1000
        self.s.command("start",None,self.client)
        send.assert_called_with("start")
        self.s.command("keepalive",None,self.client)
        send.assert_called_with("keepalive")
        self.s.command("mode","other",self.client)
        self.assertEqual(self.s.mode,"tcp")
        self.s.last -= 2
        send.reset_mock()
        self.s.command("keepalive",None,self.client)
        self.s.command("start",None,self.client)
        send.assert_not_called()
        self.s.command("stop",None,object())
        send.assert_called_once_with("stop")
        self.assertIsNone(self.s.operator)

    def test_direct_pwm(self):
        send = self.s.device.send_cmd
        self.s.operator=self.client
        self.frame["motor_armed"]=True
        self.s.command("pwm",15,self.client)  # 1.1 lacks PWM telemetry
        send.assert_not_called()
        self.frame.update(driver_ready=True,target_duty=0)
        for duty in (0,-1,86,True,3.5,"30"):
            self.s.command("pwm",duty,self.client)
        self.s.command("start_pwm",10,self.client)
        self.s.command("pwm",20,object())
        send.assert_not_called()
        self.s.command("pwm",20,self.client)
        send.assert_called_once_with("set_pwm",duty=20)
        self.frame["target_duty"]=20
        send.reset_mock()
        self.s.command("start",None,self.client)
        self.s.command("start_pwm",19,self.client)
        send.assert_not_called()
        self.s.command("start_pwm",20,self.client)
        send.assert_called_once_with("start_pwm")
        self.frame["motor_running"]=True
        send.reset_mock()
        self.s.command("rpm",800,self.client)
        self.s.command("start_pwm",20,self.client)
        send.assert_not_called()
        self.s.command("pwm",25,self.client)
        send.assert_called_once_with("set_pwm",duty=25)
        self.frame["driver_ready"]=False
        send.reset_mock()
        self.s.command("pwm",30,self.client)
        send.assert_not_called()
        self.s.command("stop",None,self.client)
        send.assert_called_once_with("stop")

    def test_buzzer_guard(self):
        self.s.monitor.state="IDLE"
        beep=lambda:self.s.command("buzzer_test",None,self.client)
        beep()
        self.s.device.status["buzzer_test"]=True
        for key in ("rpm","motor_running","motor_armed"):
            with patch.dict(self.frame,{key:1}):
                beep()
        self.s.device.send_cmd.assert_not_called()
        beep()
        beep()
        self.s.device.send_cmd.assert_called_once_with("buzzer_test")
