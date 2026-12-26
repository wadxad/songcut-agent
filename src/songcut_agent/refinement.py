"""Offline fusion of music windows, quiet intervals and timed transcript cues (ms)."""
from collections import Counter
import re
from . import ced


_CHANGE = re.compile(r"下一首|接下[來来](?:唱|是|[給给])|再[來来]一首|[换換]一首|下面一首|下首歌|唱完了")
_CHAT = re.compile(r"直播[间間]|[謝谢]{2}.*(?:送|[礼禮]物|[点點]歌)|[关關]注|[弹彈]幕|粉[丝絲]|[点點][赞贊]")
_SPOKEN = re.compile(r"哈哈|[这這]个|你[们們]|对不对|我[觉覺]得|那[个個]|就是|然[后後]|[謝谢]{2}|好吧|大家|等一下")


def _phrases(rows):
    return Counter(key for _, _, key in rows if 5 <= len(key) <= 80 and not _CHAT.search(key)
                   and not _CHANGE.search(key) and len(set(key)) >= 4)


def _hooks(rows):
    return {key for key, n in _phrases(rows).items() if 2 <= n <= 8}


def _breaks(start, end, rows, quiet, frames):
    """Do not equate a long interlude with a change of song."""
    if end-start < 150_000:
        return []
    cuts = []
    last = start
    anchors = [(x,y,False) for x,y in quiet]
    if frames:
        anchors.extend((a,b,True) for a,b in ced.interruptions(frames,start,end))
    for x, y, talking in sorted(anchors):
        if y-x < 1100 or x-last < 60_000 or end-y < 60_000:
            continue
        if not talking and any(a < y-300 and b > x+300 for a,b,_ in rows):
            continue
        before = [r for r in rows if last <= r[0] < x]
        after = [r for r in rows if y <= r[0] < end]
        if min(len(_phrases(before)), len(_phrases(after))) < 4:
            continue
        old, new = _hooks(before), _hooks(after)
        if old & new:
            continue
        announcement = any(_CHANGE.search(s) for a,b,s in rows if x-12_000 <= a <= y+8000)
        independent = y-x >= 4000 and min(len(old),len(new)) >= 2 and end-last >= 270_000
        if not announcement and (talking or not independent):
            continue
        if frames and any(ced.describe(frames,u,v).get("vocal_pct",0)<8
                          for u,v in ((last,x),(y,end))):
            continue
        reason = "换歌提示与停顿" if announcement else "两组独立重复唱句与停顿"
        cuts.append((x+550, y-350, "CED 说话段与换歌提示" if talking else reason))
        last = y-350
    return cuts


def _edges(start, end, rows, quiet, lower, upper):
    # ASR often stretches the last line through silence. Only extend a cut
    # when a timed phrase crosses it and the audio supports that phrase.
    left, right = start, end
    head = [(a,b) for a,b,key in rows if a < start < b and not _CHAT.search(key)]
    tail = [(a,b) for a,b,key in rows if a < end < b and not _CHAT.search(key)]
    near_tail = any(end-4800 <= x <= end and y-x >= 900 for x,y in quiet)
    for x,y in quiet:
        if y-x < 600:
            continue
        if x <= start <= y and 950 <= y-start <= 5500:
            left = max(start, y-350)
        elif start-2100 <= y < start and any(y-400 <= a < start-200 for a,_ in head):
            left = max(lower, y-350)
        if x <= end <= y and 1300 <= end-x <= 5500:
            right = min(end, x+650)
        elif (end < x <= end+1800 and right == end and not near_tail
              and any(end+200 < b <= x+400 for _,b in tail)):
            right = min(upper, x+650)
    if right-left < 12_000:
        return start, end
    return left, right


def _missed(gaps, rows, quiet):
    for lo,hi in gaps:
        if hi-lo < 28_000:
            continue
        group = []
        for a,b,key in [r for r in rows if lo <= r[0] < r[1] <= hi] + [(hi,hi,"")]:
            chat = _CHAT.search(key) or _CHANGE.search(key)
            if group and (not key or chat or a-group[-1][1] > 8500):
                x, y = group[0][0], group[-1][1]
                # Several distinct lines must repeat. A looped ASR hallucination
                # or one catchphrase alone is not a performance.
                if (25_000 <= y-x <= 480_000 and len(_phrases(group)) >= 6
                        and len(_hooks(group)) >= max(2,len(group)*.07)
                        and sum(bool(_SPOKEN.search(s)) for _,_,s in group) <= len(group)*.2
                        and sum(max(0,min(y,v)-max(x,u)) for u,v in quiet) < (y-x)*.45):
                    yield max(lo,x-600), min(hi,y+900)
                group = []
            if key and not chat:
                group.append((a,b,key))


def refine_intervals(items, transcript, quiet, duration, *, protected=(), recover=True, frames=()):
    """Return new records without editing the inputs. Pass ordered, non-overlapping
    music and quiet spans, and protect user-owned windows by (start, end).
    """
    frozen = set(protected)
    rows = sorted((a,b,re.sub(r"[\W_]+","",text.casefold())) for a,b,text in transcript
                  if 0 <= a < b <= duration and text.strip())
    quiet = sorted((x,y) for x,y in quiet if 0 <= x < y <= duration)
    out = []
    last = 0
    for i, item in enumerate(items):
        a,b = item["start"],item["end"]
        if not last <= a < b <= duration:
            raise ValueError("音乐区间重叠、无序或超出录播。")
        last = b
        if (a,b) in frozen or b-a < 12_000:
            out.append(dict(item))
            continue
        lo = (items[i-1]["end"]+a)//2 if i else 0
        hi = (b+items[i+1]["start"])//2 if i+1 < len(items) else duration
        nearby = [r for r in rows if r[0] < b+3000 and r[1] > a-3000]
        pauses = [(x,y) for x,y in quiet if x <= b+3000 and y >= a-3000]
        start,end = _edges(a,b,nearby,pauses,lo,hi)
        splits = _breaks(start,end,nearby,pauses,frames)
        for left,right,why in [*splits,(end,end,"")]:
            part = dict(item,start=start,end=left)
            if splits or (start,left)!=(a,b):
                part["raw_span"] = [a,b]
                part["refinement"] = ("连唱拆分 · "+(why or splits[-1][2]) if splits else "首尾精修")
                part["speech"] = [[max(x,start),min(y,left)] for x,y in item.get("speech",[])
                                  if x < left and y > start]
                if splits:
                    for k in ("original","original_url","recognition","matches","cue","verdict","integrity","talk"):
                        part.pop(k,None)
                    part["song"] = ""
            out.append(part)
            start = right
    if recover:
        spans = [(0,0)]+[(s["start"],s["end"]) for s in out]+[(duration,duration)]
        gaps = [(b,x) for (_,b),(x,_) in zip(spans,spans[1:])]
        for a,b in _missed(gaps,rows,quiet):
            out.append(dict(start=a,end=b,song="",origin="转写补查",refinement="疑似漏歌",
                            reason="原音乐段外有重复唱句，需试听核对是否为清唱或背景播放。"))
        if frames:
            for a,b in ced.recover_singing(frames,gaps,rows,quiet):
                if not any(s["start"] < b and s["end"] > a for s in out):
                    out.append(dict(start=a,end=b,song="",origin="CED 补查",refinement="疑似漏歌",
                                    reason="检测到持续歌声，请试听确认是否清唱、短歌或背景播放。"))
    for part in out:
        part.pop("ced",None)
        if frames:
            part["ced"] = ced.describe(frames,part["start"],part["end"])
    return sorted(out,key=lambda s:s["start"])


def sample_windows(start, end, *, lines=(), speech=(), retry=False, limit=5, vocals=(), talking=()):
    """Space out 12 second probes, preferring dense text without long speech cues."""
    if end-start < 12_000:
        return []
    if not talking and not vocals and 24_000 <= end-start < 36_000:
        return [start,end-12_000][:limit]
    order = (.19,.81,.45,.65,.32) if retry else (.36,.67,.52,.18,.83)
    selected = []
    for fraction in order:
        point = max(start,min(end-12_000,start+int((end-start)*fraction)-6000))
        spread = min(8000,(end-start)//16)
        options = [p for p in range(max(start,point-spread),min(end-12_000,point+spread)+1,1000)]
        options += [point,start,end-12_000]
        for a,b in vocals:
            options.extend(p for p in (a,(a+b)//2-6000,b-12000) if start<=p<=end-12000)
        def rank(p):
            cues = sum(1 for a,b,*_ in lines if a < p+12_000 and b > p)
            talk = sum(max(0,min(p+12_000,b)-max(p,a)) for a,b in speech)
            singing = sum(max(0,min(p+12_000,b)-max(p,a)) for a,b in vocals)
            chatter = sum(max(0,min(p+12_000,b)-max(p,a)) for a,b in talking)
            distance = min(abs(p-point),30000) if vocals or talking else abs(p-point)
            return min(cues,4)*1200 - min(12_000,talk)*.6 - distance*.3 + singing*.8 - chatter*1.5
        valid = [p for p in options if all(abs(p-v) >= 12_000 for v in selected)]
        if not valid or len(selected) >= limit:
            continue
        selected.append(max(valid,key=rank))
    return selected
