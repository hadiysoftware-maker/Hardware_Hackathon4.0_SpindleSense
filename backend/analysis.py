from collections import deque
import numpy as np
from scipy.fft import rfft
from tcp_source import decode

FIXED = .075
MIN_WINDOWS = 6


class Monitor:
    def __init__(self, refs):
        self.refs = refs
        self.previous = None
        self.last_feature_us = 0
        self.idle_edge_us = None
        self.lost = self.received = 0
        self.blocks = deque(maxlen=10)
        self.signal_blocks = deque(maxlen=10)
        self.history = deque(maxlen=300)
        self.events = deque(maxlen=12)
        self.learning = None
        self.samples = []
        self.state = ""
        self.key = ""
        self.clear()

    def clear(self, waiting=True):
        self.blocks.clear()
        self.spectrum = []
        self.values = {}
        self.bad = self.good = self.severe = 0
        self.alert = "GO"
        self.reason = ""
        self.ready = False
        self.centers = None
        if waiting:
            self.set_state("WAITING","Collecting a continuous one-second window.")

    def set_state(self, state, note):
        if state != self.state:
            self.events.appendleft([self.previous[1]//1000000 if self.previous else 0,state,note])
        self.state, self.note = state, note

    def ingest(self, raw, f):
        seq, us, xyz = decode(raw)
        if (seq,us) != (f["sequence"],f["timestamp_us"]):
            raise ValueError("misaligned features")
        if self.previous:
            n,t,boot = self.previous
            step = (seq-n) % 2**32
            if boot != f["boot_id"]:
                self.__init__(self.refs)
            elif us <= t:
                raise ValueError("old packet")
            elif not 0 < step < 2**31:
                # MPU recovery resets the vibration counter within a boot.
                # Both hardware clocks must advance before starting a new window.
                if not self.last_feature_us or f.get("feature_timestamp_us",0) <= self.last_feature_us:
                    raise ValueError("old packet")
                self.clear()
                self.history.append(None)
                self.learning = None
                self.samples.clear()
            elif step != 1 or (abs((us - t) - 100000) > 15000):
                self.lost += step-1
                self.clear()
                self.history.append(None)
        if not f["accel_valid"]:
            self.signal_blocks.clear()
        else:
            if self.previous and (seq!=(self.previous[0]+1)%2**32 or abs(us-self.previous[1]-100000)>15000):
                self.signal_blocks.clear()
            self.signal_blocks.append(xyz)
        self.last_feature_us = f.get("feature_timestamp_us",0)
        self.previous = seq,us,f["boot_id"]
        self.received += 1
        valid = f["accel_valid"] and f["rpm_valid"] and f["current_valid"]
        key = (f'Hardware / {round(f["rpm"]/250)*250} rpm / {round(f["current_avg_a"]*10)/10 or 0.0:.1f} A'
               if valid else "Unavailable")
        # A single idle optical transition holds the ESP32 interlock until
        # one quiet second elapses. Preserve invalid feedback and lock Start.
        idle_edge = (not f["rpm_valid"] and f["accel_valid"] and f["current_valid"]
                     and f.get("motor_running") is False and f.get("motor_armed") is False
                     and f.get("motor_duty")==0 and f.get("rpm")==0)
        if not idle_edge:
            self.idle_edge_us=None
        elif self.idle_edge_us is None:
            self.idle_edge_us=us
        if not self.ready:
            self.key = key
        if not valid or not f["motor_running"]:
            self.clear(False)
            if not valid:
                if idle_edge and us-self.idle_edge_us<3000000:
                    self.set_state("SETTLING","Drive off. Checking for shaft motion. Start unlocks after a quiet second.")
                elif not f.get("accel_valid"):
                    self.set_state("SENSOR FAULT","Accelerometer input invalid. Check the MPU-6050.")
                elif not f.get("current_valid"):
                    self.set_state("SENSOR FAULT","Current input invalid. Check the current sensor on GPIO10.")
                else:
                    self.set_state("SENSOR FAULT","Tachometer fault on GPIO2.")
            else:
                self.set_state("IDLE","Start the motor to inspect a speed and load condition.")
        elif f.get("target_duty",0)>0 and f["rpm"]<10:
            self.clear(False)
            self.set_state("RAMPING","Waiting for tachometer pulses.")
        elif not f.get("target_duty") and abs(f["rpm"]-f["target_rpm"]) > 100:
            self.clear(False)
            self.set_state("RAMPING","Waiting for speed to settle.")
        else:
            if not self.blocks and not self.ready:
                self.set_state("WAITING","Collecting a continuous one-second window.")
            self.blocks.append((xyz,f))
            if len(self.blocks)==10:
                self.analyze()
                self.blocks.clear()
        # Display and log measured vibration even outside stable diagnostic windows.
        # These measurements never enter the learned reference or motor interlocks.
        if not self.ready and len(self.signal_blocks)==10:
            x=np.concatenate(self.signal_blocks)
            x-=x.mean(axis=0)
            w=np.hanning(len(x))
            self.spectrum=(np.linalg.norm(rfft(w[:,None]*x,axis=0),axis=1)*2/w.sum())[:185].round(5).tolist()
            self.values=dict(rms=float(np.sqrt(np.mean(np.sum(x*x,axis=1)))),
                             peak=float(np.linalg.norm(x,axis=1).max()))
        self.history.append([f["rpm"] if f["rpm_valid"] else None,f["current_avg_a"] if f.get("current_valid") else None,self.values.get("rms")])
        wave = (xyz - xyz.mean(axis=0)).round(4).T.tolist() if f["accel_valid"] else []
        key = self.key
        return dict(f=f,wave=wave,fft=self.spectrum,metrics=self.values,history=list(self.history),
                    events=list(self.events),state=self.state,note=self.note,key=key,
                    known=key in self.refs,ready=self.ready,coverage=list(self.refs),
                    learning=self.learning,count=len(self.samples),minimum=MIN_WINDOWS,
                    lost=self.lost,total=self.received+self.lost,fixed=FIXED)

    def analyze(self):
        x = np.concatenate([a for a,_ in self.blocks])
        x -= x.mean(axis=0)
        speeds = [f["rpm"] for _,f in self.blocks]
        if np.ptp(speeds)>35:
            self.clear()
            return
        load = np.mean([f["current_avg_a"] for _,f in self.blocks])
        speed = np.mean(speeds)
        # Keep the preceding bin inside a narrow deadband around each edge.
        center, amps = self.centers or (round(speed/250)*250,round(load*10)/10)
        if abs(speed-center)>130:
            center = round(speed/250)*250
        if abs(load-amps)>.055:
            amps = round(load*10)/10
        if amps==0: amps=0.0  # Keep negative zero in the same reference bin.
        self.centers = center,amps
        key = f'{center} rpm / {amps:.1f} A'
        key = "Hardware / " + key
        if key != self.key:
            self.bad = self.severe = self.good = 0
            self.alert = "GO"
            self.key = key
        w = np.hanning(len(x))
        spec = np.linalg.norm(rfft(w[:,None]*x,axis=0),axis=1)*2/w.sum()
        self.spectrum = spec[:185].round(5).tolist()
        rpm = np.mean(speeds)
        orders = [np.linalg.norm(spec[max(1,round(i*rpm/60)-2):round(i*rpm/60)+3])
                  /np.sqrt(1.5) for i in (1,2,3)]
        rms = np.sqrt(np.mean(np.sum(x*x,axis=1)))
        peak = np.linalg.norm(x,axis=1).max()
        high = np.linalg.norm(spec[140:185])/np.sqrt(3)
        self.values = dict(rms=rms,peak=peak,orders=orders,crest=peak/max(rms,1e-8),
                           axis=np.sqrt(np.mean(x*x,axis=0)).tolist(),rpm_std=np.std(speeds))
        features = np.array([rms,*orders,high])
        self.ready = True
        if self.learning == self.key and len(self.samples)<MIN_WINDOWS:
            self.samples.append(features.tolist())
        if self.key not in self.refs:
            self.set_state("LEARNING","New condition. Record a verified healthy run at this speed and load.")
            return
        ref = np.asarray(self.refs[self.key])
        median = np.median(ref,axis=0)
        mad = np.median(abs(ref-median),axis=0)
        z = (features-median)/np.maximum(1.4826*mad,[.006,.008,.006,.006,.004])
        self.values["z"] = z.tolist()
        # Condition index, not remaining life. Use the worst upward deviation.
        if len(ref)>=MIN_WINDOWS and np.isfinite(z).all():
            self.values["health_pct"] = round(float(np.interp(max(z),[1,4,8,12],[100,75,35,0])))
        strong = z[1]>8 and orders[0]>max(orders[1:])
        bad = max(z)>4
        severe = strong
        self.bad = self.bad+1 if bad else 0
        self.severe = self.severe+1 if severe else 0
        self.good = 0 if bad else self.good+1
        if self.good>=3:
            self.alert = "GO"
        if self.severe>=5:
            self.alert = "STOP"
        elif self.bad>=3 and self.alert!="STOP":
            self.alert = "CHECK"
        if bad:
            self.reason = ("Possible imbalance. Inspect rotor and shaft." if strong else
                           "Possible looseness. Inspect mounts and coupling." if min(z[2:4])>4 else
                           "High-frequency vibration. Inspect bearings and alignment." if z[4]>4 else
                           "Abnormal energy. Inspect load and mounting.")
        note = self.reason if self.alert!="GO" else ("Checking persistence." if bad else "Within learned variation.")
        self.set_state(self.alert,note)
