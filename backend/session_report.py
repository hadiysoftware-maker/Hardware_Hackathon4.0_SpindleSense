"""Offline HTML sessions. Append one compact record per received block."""
import base64
import csv
from io import StringIO
import html
import json
import struct
from collections import deque
from functools import lru_cache
from pathlib import Path
import numpy as np
from tcp_source import DEVICE_ID,decode

HERE=Path(__file__).resolve().parent

@lru_cache(maxsize=1)
def template():
    fonts=HERE.parent/"dashboard"/"vendor"/"fonts"
    css=[]
    for weight in (500,600,700):
        encoded=base64.b64encode((fonts/f"montserrat-{weight}.woff2").read_bytes()).decode()
        css.append(f"@font-face{{font-family:Montserrat;font-weight:{weight};src:url(data:font/woff2;base64,{encoded}) format('woff2')}}")
    license=(fonts/"OFL.txt").read_text(encoding="utf8").replace("--","—")
    return (HERE/"report.html").read_text(encoding="utf-8-sig").replace("__FONTS__","".join(css)).replace("<style>",f"<!--{license}--><style>")

class Report:
    def __init__(self,stream,session):
        self.stream=stream
        self.origin=None
        self.last_fft=None
        stream.write(template().replace("__ID__",session).replace("__DEVICE__",html.escape(DEVICE_ID)))
        stream.write("[")
    def append(self,host,seq,rpm,current,duty,rms,state,health,wave,fft,boot,stamp,peak,explanation=""):
        if self.origin is None:
            self.origin=host
        else:
            self.stream.write(",")
        data=[round((host-self.origin)/1e9,6),seq,rpm,current,duty,rms,state or "Unclassified",
              health,wave or None,(True if fft is self.last_fft else fft) if fft else None,
              boot,stamp,peak,str(host),explanation]
        self.last_fft=fft
        self.stream.write(json.dumps(data,allow_nan=False,separators=(",",":")).replace("<","\\u003c"))
        self.stream.write("\n")
    def close(self):
        self.stream.write("]</script></html>\n")

def convert(folder,session):
    """Preserve old CSV files and use the raw packets for missing chart samples."""
    target=folder/(session+".html")
    if target.exists():
        return
    source=folder/(session+".csv")
    if not source.exists():
        raise FileNotFoundError(source)
    tmp=target.with_suffix(".html.tmp")
    header=struct.Struct("<QQBI")
    blocks=deque(maxlen=10)
    prior=None
    with source.open(newline="",encoding="utf-8-sig") as trends, (folder/(session+".bin")).open("rb") as raw, tmp.open("w",encoding="utf8") as out:
        report=Report(out,session)
        fft=None
        with (folder/(session+".fft.csv")).open() if (folder/(session+".fft.csv")).exists() else StringIO() as bins:
            spectra=csv.reader(bins)
            next(spectra,None)
            spectrum=next(spectra,None)
            for row in csv.DictReader(trends):
                wave=None
                while True:
                    host,stamp,kind,n=header.unpack(raw.read(header.size))
                    payload=raw.read(n)
                    if kind==1:
                        seq,us,xyz=decode(payload)
                        if seq!=int(row["sequence"]) or us!=int(row["us"]):
                            raise ValueError("Mismatched legacy session")
                        if row.get("vibration_valid","1")=="1":
                            if prior!=(row["boot"],seq-1):blocks.clear()
                            prior=(row["boot"],seq)
                            blocks.append(xyz)
                            wave=(xyz-xyz.mean(axis=0)).round(4).T.tolist()
                    if kind==2:break
                def number(key):
                    return float(row[key]) if row.get(key) else None
                rms=number("rms_g")
                if not wave:
                    fft=None
                    blocks.clear()
                elif spectrum and spectrum[:3]==[row["boot"],row["sequence"],row["us"]]:
                    fft=list(map(float,spectrum[3:]))
                    spectrum=next(spectra,None)
                elif len(blocks)==10 and not row.get("host_ns"):
                    x=np.concatenate(blocks)
                    x-=x.mean(axis=0)
                    w=np.hanning(len(x))
                    fft=(np.linalg.norm(np.fft.rfft(w[:,None]*x,axis=0),axis=1)*2/w.sum())[:185].round(5).tolist()
                    rms=float(np.sqrt(np.mean(np.sum(x*x,axis=1))))
                report.append(int(row.get("host_ns") or host),int(row["sequence"]),number("rpm"),number("current_A"),
                              number("duty_pct"),rms,row["state"],number("health_pct"),wave,fft,int(row["boot"]),int(row["us"]),number("peak_g"))
        report.close()
    tmp.replace(target)

