"""Bounded state transitions for dashboard and console, without credentials or raw payloads."""
from collections import deque
import time
import uuid


STOP_REASONS = {
    "operator":"Stop command received",
    "browser":"Controlling browser disconnected",
    "driver":"PWM output failed",
    "tcp":"ESP32 lost its direct TCP connection",
    "mqtt":"ESP32 lost its MQTT connection",
    "heartbeat":"No control heartbeat for 2 seconds",
    "arm_expired":"Arm window expired after 30 seconds",
    "accelerometer":"Accelerometer health check failed",
    "current":"Current sensor reading invalid",
    "tach_invalid":"Tachometer signal invalid",
    "tach_loss":"Measured speed below 10 rpm after the 1.5 s startup grace",
    "overspeed":"Measured speed above 6000 rpm",
    "diagnostic":"Diagnostic STOP received"
}

def category(name):
    if name=="STOP": return "stops"
    if name=="VIBRATION": return "vibration"
    if name in ("MOTOR","TARGET","COMMAND","DEVICE"): return "motor"
    if name in ("OVERCURRENT","CURRENT","TACH","MPU","MIC","CONDITION"): return "sensors"
    if name in ("NETWORK","WEB","TCP","MQTT","TELEMETRY","FIRMWARE","SOURCE"): return "connection"
    return "system"


class Runtime:
    def __init__(self, db=None):
        self.db=db
        self.last_stop=None
        if db is not None:
            db.execute("""CREATE TABLE IF NOT EXISTS events(
                id INTEGER PRIMARY KEY, stamp TEXT, name TEXT, value TEXT,
                level TEXT, category TEXT, event_key TEXT UNIQUE)""")
            self.last_stop=next(iter(self.search("stops",limit=1)),None)
        self.instance = uuid.uuid4().hex
        self.clients = set()
        self.states = {}
        self.events = deque(maxlen=48)
        self.serial = 0
        

    def search(self, group="", level="", q="", before=0, limit=100):
        where=[];params=[]
        for column,choice in (("category",group),("level",level)):
            if choice:
                where.append(column+"=?")
                params.append(choice)
        if q:
            where.append("instr(lower(stamp||' '||name||' '||value),lower(?))>0")
            params.append(q[:120])
        if before:
            where.append("id<?")
            params.append(before)
        sql="SELECT id,stamp,name,value,level,category FROM events"
        if where: sql+=" WHERE "+" AND ".join(where)
        rows=self.db.execute(sql+" ORDER BY id DESC LIMIT ?",[*params,limit])
        return [dict(zip(("id","time","name","value","level","category"),row)) for row in rows]

    def stop_event(self,f,stamp=None,context=""):
        code=f["stop_reason"]
        detail=STOP_REASONS.get(code,"Unknown device stop")
        value=(f'{detail} · {f["stop_rpm"]:.0f} rpm · {f["stop_pwm"]:.1f}% PWM'
               f' · heartbeat age {f["stop_heartbeat_ms"]} ms · uptime {f["stop_ms"]/1000:.2f} s')
        if context:
            value+=" · "+context
        if code not in ("operator","diagnostic"):
            value+=" · Drive protection applies in both modes"
        level="info" if code=="operator" else "warn" if code=="arm_expired" else "error"
        self.report("STOP",value,level,f'{f["session_id"]}/{f["stop_id"]}',stamp)

    def report(self, name, value, level="info", event_key=None, stamp=None):
        if event_key is None and name not in ("COMMAND","STOP") and self.states.get(name) == (value, level):
            return
        stamp=stamp or time.strftime("%Y-%m-%d %H:%M:%S")
        if self.db is not None:
            with self.db:
                row=self.db.execute("INSERT OR IGNORE INTO events(stamp,name,value,level,category,event_key) VALUES(?,?,?,?,?,?)",
                                    (stamp,name,value,level,category(name),event_key))
            if not row.rowcount: return
            if name=="STOP": self.last_stop=self.search("stops",limit=1)[0]
        self.states[name] = (value, level)
        self.serial += 1
        self.events.append(dict(id=self.serial, name=name, value=value, level=level,
                                time=stamp))

    def update(self, s):
        age = time.monotonic()-s.last if s.last else None
        fresh = s.fresh()
        view,view_age=s.live_view() if isinstance(s.device.latest_feat,dict) else ({},0)
        partial=view.get("partial",False)
        if partial:
            age=view_age
        frame = s.latest.get("f",{}) if fresh else view.get("f",{})
        self.report("SOURCE","ESP32-S3")
        self.report("TCP","Connected" if s.device.connected else s.device.error or "Connecting",
                    "ok" if s.device.connected else "warn")
        if s.device.connected and "last_close" in s.device.status:
            st=s.device.status
            self.report("NETWORK",f"Last TCP close · {st['last_close']} · {st.get('tx_retries',0)} send retries since boot")
        link = "Online" if fresh else "Vibration unavailable" if partial else "Waiting" if age is None else "Stale"
        if not fresh and s.device.status.get("online") is False:
            link = "Offline"
        self.report("TELEMETRY",link,"ok" if fresh else "warn")
        if s.device.last_ack:
            self.report("DEVICE",s.device.last_ack[:160],"info")
        if s.device.status.get("fw"):
            self.report("FIRMWARE",str(s.device.status["fw"])[:20])
        for label,key in (("MPU","accel"),("TACH","rpm"),("CURRENT","current"),("MIC","mic")):
            if key=="mic":
                mic=s.device.status
                self.report(label,mic.get("mic_diag") or ("Valid" if mic.get("mic_ok") else "No signal" if "mic_dbfs" in mic else "Unavailable"),
                            "ok" if mic.get("mic_ok") else "warn")
            elif key=="rpm" and fresh and s.latest.get("state")=="SETTLING":
                self.report(label,"Checking for motion","info")
            elif not frame:
                self.report(label,"Unavailable","warn")
            elif frame.get(key+"_valid"):
                self.report(label,"Valid","ok")
            else:
                self.report(label,"Invalid","error")
        condition = s.latest.get("state","Waiting") if fresh else view.get("state","Waiting")
        self.report("CONDITION",condition, "error" if condition in ("STOP","SENSOR FAULT") else
                    "warn" if condition in ("CHECK","Waiting") else "ok" if condition=="GO" else "info")
        drive = ("Unknown" if not frame else "Running" if frame.get("motor_running") else
                 "Armed" if frame.get("motor_armed") else "Disarmed")
        if frame.get("target_duty",0)>0:
            self.report("TARGET",str(frame["target_duty"])+"% PWM","active")
        elif frame and frame.get("target_rpm") is not None:
            self.report("TARGET",str(round(frame["target_rpm"]))+" rpm")
        self.report("MOTOR",drive,"active" if drive in ("Running","Armed") else "info")
        self.report("RECORDING","Active" if s.record else "Idle","active" if s.record else "info")
        self.report("WEB",str(len(self.clients))+" connected")
        return age

    def snapshot(self,s):
        age=self.update(s)
        total=s.latest.get("total",0)
        fresh=s.fresh()
        return dict(application="SpindleSense",instance=self.instance,mode=s.mode,clients=len(self.clients),
                    age_ms=None if age is None else round(age*1000),changes=list(self.events),
                    hz=s.device.status.get("sample_hz") if fresh else None,
                    loss=round(100*s.latest["lost"]/total,2) if fresh and total else None,
                    ping=s.device.ping_rtt_ms if fresh else None)
