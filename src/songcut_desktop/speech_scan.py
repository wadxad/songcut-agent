"""Recheck coarse speech cues on separated, close-timed vocal activity."""
from pathlib import Path
import hashlib
import json
import re
import tempfile
import wave

import numpy as np

from songcut_agent import ced_inference, quality
from . import accompaniment as mdx, core as c, selection

CHAT = re.compile(r"直播[间間]|[开開]播|[弹彈]幕|[灯燈]牌|[点點]歌|[谢謝]{2}.{0,8}(?:送|礼物|花花)|"
                  r"等一下|重[来來]一下|这首歌|[降升].?调|嗓子|嗓音|家人[们們]")


def merge(windows, gap=0):
    result = []
    for a,b in sorted(windows):
        if b <= a:
            continue
        if result and a <= result[-1][1]+gap:
            result[-1] = (result[-1][0], max(result[-1][1],b))
        else:
            result.append((a,b))
    return result


def subtract(windows, protected):
    for u,v in merge(protected):
        windows = [(x,y) for a,b in windows for x,y in ((a,min(u,b)),(max(v,a),b)) if y>x]
    return windows


def cues(part, rows, lyrics, intro):
    start,end = c.interval(part)
    length = end-start
    scores = part.get("ced",{})
    speech = scores.get("speech",[])
    raw = [*speech,*part.get("speech",[]),*scores.get("overlap",[])]
    raw.extend((a,b) for a,b,text in rows if CHAT.search(text))
    # Work in clip time from here on. Never use the coarse timestamps as edit boundaries.
    hints = merge((max(0,a-start),min(length,b-start)) for a,b in raw)
    protected = [(a-180,b+180) for a,b,_ in lyrics]
    protected.extend((a-start-120,b-start+120) for a,b in scores.get("vocals",[]))
    if intro:
        protected.append(tuple(intro))
    # A coarse overlap can contain two consecutive events. Only revisit it alongside
    # clean speech evidence. Actual overlapping singing is vetoed in the fine pass.
    clear = merge((a-start,b-start) for a,b in [*speech,*part.get("speech",[])])
    protected.extend((a-start,b-start) for a,b in scores.get("overlap",[])
                     if not quality.intersects((a-start-500,b-start+500),clear))
    gaps = subtract([(0,length)],protected)
    windows = merge((max(0,a-3000),min(length,b+3000)) for a,b in hints)
    return [(a,b) for a,b in subtract(windows,protected) if b-a>=700 and
            quality.intersects((a,b),hints)], gaps


def classify(voice, model, report):
    # 20 ms activity locates boundaries. CED sees overlapping 3 s of isolated
    # voice, repeated to its 8 s input, every half second.
    n = len(voice)//882
    if n<20:
        return []
    db = 10*np.log10(np.mean(voice[:n*882].reshape(n,882)**2,axis=1)+1e-10)
    high = np.percentile(db,95)
    if high < -52:
        return []
    active = np.flatnonzero(db>max(-55,high-21))
    runs = [(int(chunk[0])*20,int(chunk[-1]+1)*20) for chunk in
            np.split(active,np.flatnonzero(np.diff(active)>12)+1) if len(chunk)>=6]
    pcm = np.interp(np.arange(0,len(voice)-1,mdx.RATE/16000),np.arange(len(voice)),voice)
    points = [i for i in range(0,n*20,500) if quality.intersects((i-250,i+750),runs)]
    frames = []
    for j in range(0,len(points),4):
        report("复核人声起落，保护歌声与念白…")
        batch = points[j:j+4]
        chunks = [np.resize(pcm[max(0,i-1250)*16:(i+1750)*16],128000) for i in batch]
        for i,(sing,_,talk) in zip(batch,model.predict(np.array(chunks)*32768)):
            frames.append((i,sing,talk))
    return confident_runs(runs,frames)


def confident_runs(runs, frames):
    result = []
    previous_safe = False
    for a,b in runs:
        local = [(v,s) for i,v,s in frames if a < i+500 and b > i]
        good = sum(v<.04 and s>=.47 for v,s in local)
        safe = bool(local and not any(v>=.08 for v,_ in local)
                    and good>=.65*len(local) and max(s for _,s in local)>=.54)
        if safe:
            if previous_safe and a-result[-1][1]<=700:
                result[-1] = (result[-1][0],b)
            else:
                result.append((a,b))
        previous_safe = safe
    return [(a,b) for a,b in result if 450<=b-a<=20000]


def analyze(t,part,rows,lyrics,model_path,report):
    length = t["end"]-t["start"]
    windows,gaps = cues(part,rows,lyrics,t.get("intro_range") if t.get("intro_enabled") else None)
    if not windows or not part.get("ced",{}).get("vocals"):
        return "",[]
    model_file = c.MODELS/"ced-small"/"model.onnx"
    if not model_file.is_file():
        raise ValueError("缺少本机 CED 复核模型。")
    # Cache only the intervals and their accompaniment. The rest of the file is silence.
    key = hashlib.sha256(c.encode(["speech-3",mdx.SHA,t["identity"],c.interval(t),windows,gaps]).encode()).hexdigest()
    base = c.CACHE/"speech"
    base.mkdir(parents=True,exist_ok=True)
    cache = base/key
    info,bed = cache/"spans.json",cache/"bed.wav"
    if info.is_file():
        try:
            found = json.loads(info.read_text("utf8"))
            if (isinstance(found,list) and len(found)<=16 and all(
                    0<=a<b<=length and (not i or a>=found[i-1][1]) and
                    any(u<=a<b<=v for u,v in windows) for i,(a,b) in enumerate(found))
                    and (not found or (bed.is_file() and bed.stat().st_size==44+4*round(length*mdx.RATE/1000)))):
                return str(bed),found
        except (OSError,TypeError,ValueError):
            pass
    model = ced_inference.CedSmall(model_file)
    sep = mdx.Separator(model_path)
    found = []
    spent = 0
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        out = Path(tmp)/"bed.wav"
        report("正在对齐单曲音轨…")
        decoded = mdx.decode(t,Path(tmp))
        with wave.open(str(out),"wb") as f, decoded.open("rb") as stream:
            f.setparams((2,2,mdx.RATE,0,"NONE",""))
            def pad(ms):
                remaining = round(ms*mdx.RATE/1000)-f.tell()
                while remaining>0:
                    count = min(remaining,mdx.RATE*4)
                    f.writeframesraw(bytes(count*4))
                    remaining -= count
            for a,b in windows:
                if b-a>45000 or spent+b-a>180000 or len(found)>=16:
                    continue
                spent += b-a
                left,right = max(0,a-1500),min(length,b+1500)
                source = mdx.read(stream,left,right)
                if len(source)<round(right*mdx.RATE/1000)-round(left*mdx.RATE/1000)-2646:
                    continue
                music = sep.separate(source,report)
                vocal = (source-music).mean(axis=1)
                def index(ms):
                    return round(ms*mdx.RATE/1000)-round(left*mdx.RATE/1000)
                for x,y in classify(vocal[index(a):index(b)],model,report):
                    u,v = max(a,x+a-130),min(b,y+a+180)
                    # Reject a silent replacement and implausible vocal-only passages.
                    section = music[index(u):index(v)]
                    floor = np.mean(section**2)
                    if not 1e-7 < floor < 2*np.mean(source[index(u):index(v)]**2):
                        continue
                    pad(u)
                    size = round(v*mdx.RATE/1000)-f.tell()
                    f.writeframesraw((np.clip(section[:size],-1,1)*32767).astype("<i2").tobytes())
                    found.append([u,v])
                    if len(found)>=16:
                        break
            if found:
                pad(length)
        selection.ensure_source(t)
        report("已复核本次演唱的插话位置。")
        cache.mkdir(exist_ok=True)
        if found:
            out.replace(bed)
        tmp_info = Path(tmp)/"spans.json"
        tmp_info.write_text(c.encode(found),encoding="utf8")
        tmp_info.replace(info)
    return str(bed),found
