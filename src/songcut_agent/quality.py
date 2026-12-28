"""Conservative timeline revisions. All positions are absolute source milliseconds."""
from dataclasses import dataclass
import re
import unicodedata

from . import ced
from .listening import MAX_MS, note_key
from .refinement import _CHANGE, _CHAT, _SPOKEN


def span(part):
    return part["start"], part["end"]


def key(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text or "").casefold())


def protected(root, existing):
    fixed = set(existing)
    for s in root["candidates"]:
        a, b = span(s)
        if (s.get("picked") or s.get("song_edited") or s.get("original_edited")
                or s.get("original_url") or f"{a}-{b}" in root.get("song_edits", {})
                or s.get("recognition", "").startswith(("手动", "已有资料", "已核实"))
                or "草稿" in s.get("origin", "") or "手动" in s.get("origin", "")):
            fixed.add((a, b))
    return fixed


def intersects(interval, windows):
    a, b = interval
    return any(a < y and b > x for x, y in windows)


def note(root, s):
    return root.get("audio_notes", {}).get(note_key(root, s), {})


def _same(root, p, q, rows):
    """Require independent evidence beyond matching names. Never rely on a title alone."""
    gap = q["start"] - p["end"]
    if not 0 <= gap <= 90000 or q["end"]-p["start"] > MAX_MS:
        return False
    name = key(p.get("song"))
    if not name or name != key(q.get("song")):
        return False
    artists = {key(x.get("original")) for x in (p, q) if x.get("original")}
    if len(artists) > 1:
        return False
    for s in (p, q):
        if (s.get("verdict") == "不选" or not s.get("recognition", "").startswith("高把握")
                or any(key(h.get("song")) != name for h in s.get("matches", []))):
            return False
        n = note(root, s)
        if n.get("voice", "有演唱") != "有演唱" or n.get("integrity", s.get("integrity")) == "疑似完整":
            return False
    if any(_CHANGE.search(text) or re.search("重唱|再唱一遍|重新唱|再来一遍|从头来", text)
           for a,b,text in rows if p["end"]-8000 < b and a < q["start"]+8000):
        return False
    def phrases(part):
        return {key(text) for a,b,text in rows if part["start"] <= a < part["end"]
                and len(key(text)) >= 5 and not _CHAT.search(text)}
    left, right = phrases(p), phrases(q)
    # Repeated whole takes must not be joined even if their fingerprints match.
    if min(len(left), len(right)) >= 4 and len(left & right) >= .75*min(len(left), len(right)):
        return False
    incomplete = any(note(root, s).get("integrity", s.get("integrity")) == "可能缺段" for s in (p,q))
    near = (any(b >= p["end"]-9000 for a,b in p.get("ced",{}).get("vocals",[]))
            and any(a <= q["start"]+9000 for a,b in q.get("ced",{}).get("vocals",[])))
    return (incomplete and (near or bool(left & right))) or (near and gap <= 25000 and bool(left & right))


def revised(part, start, end, frames, why):
    new = dict(part, start=start, end=end, refinement=why,
               raw_span=part.get("raw_span", list(span(part))))
    if why=="补齐首尾" and part.get("refinement","").startswith("连唱拆分"):
        new["refinement"]=part["refinement"].removesuffix(" · 补齐首尾")+" · 补齐首尾"
    for k in ("cue", "talk", "integrity", "verdict", "ced"):
        new.pop(k, None)
    if frames:
        new["ced"] = ced.describe(frames, start, end)
    return new


def join(items, frames=()):
    """Retain elapsed time and store gap markers for a later non-destructive edit."""
    first, last = items[0], items[-1]
    links = [list(span(s)) for s in items]
    if any(a >= b for a,b in links) or any(x[1] > y[0] for x,y in zip(links, links[1:])):
        raise ValueError("合并区间有重叠或顺序不正确。")
    new = revised(first, first["start"], last["end"], frames, "同曲合并")
    new["pieces"] = [piece for s in items for piece in s.get("pieces", [list(span(s))])]
    new["speech"] = [w for s in items for w in s.get("speech", [])]
    new["reason"] = "已合并并保留原录播时间轴。制作视频时默认自动检查间隔中的插话。"
    new["origin"] = "同曲合并"
    new["cue"] = first["end"]
    return new


def plan(root, rows, frames, fixed, *, merge=True, edges=True):
    """One bounded pass. Proposals are disjoint, so any subset can be accepted."""
    parts = root["candidates"]
    proposals = []
    i = 0
    while i < len(parts):
        p = parts[i]
        a,b = span(p)
        if intersects((a,b), fixed) or p.get("verdict") == "不选":
            i += 1
            continue
        j = i+1
        artist = key(p.get("original"))
        while (merge and j < len(parts) and parts[j]["end"]-a <= MAX_MS
               and not intersects((a,parts[j]["end"]), fixed)
               and _same(root,parts[j-1],parts[j],rows)):
            other = key(parts[j].get("original"))
            if artist and other and artist!=other:
                break
            artist = artist or other
            j += 1
        if j > i+1:
            proposals.append((i,j,join(parts[i:j],frames)))
            i = j
            continue
        review = note(root,p)
        incomplete = review.get("integrity",p.get("integrity")) == "可能缺段"
        if edges and review.get("integrity") != "疑似完整" and review.get("voice","有演唱") == "有演唱":
            # Midpoint guards prevent double assignment of the same source range.
            lo = (a+parts[i-1]["end"]+1)//2 if i else 0
            hi = (b+parts[j]["start"])//2 if j < len(parts) else root["duration"]
            x,y = a,b
            for u,v,text in rows:
                if _CHAT.search(text) or _CHANGE.search(text) or _SPOKEN.search(text):
                    continue
                if a-6000 <= u < a < v:
                    x = min(x,u-300)
                if u < b < v <= b+6000:
                    y = max(y,v+400)
            # A missing-part review alone gives no direction. Require singing
            # on both sides of the edge, not simply a nearby song.
            if frames:
                for pos,head in ((a,True),(b,False)):
                    start = max(0,pos-10000)
                    end = min(root["duration"],pos+10000)
                    for u,v in ced.describe(frames,start,end).get("vocals",[]):
                        if u <= pos-2000 and v >= pos+2000 and (incomplete or v-u >= 12000):
                            if head:
                                x = min(x, max(u-350,a-5000))
                            else:
                                y = max(y, min(v+500,b+5000))
            origin = p.get("quality_base", [a,b])
            x,y = max(x,lo,origin[0]-15000),min(y,hi,origin[1]+15000)
            if (0 <= x <= a < b <= y <= root["duration"] and y-x <= MAX_MS
                    and (a-x >= 300 or y-b >= 300) and not intersects((x,y),fixed)):
                new = revised(p,x,y,frames,"补齐首尾")
                new["quality_base"] = origin
                proposals.append((i,j,new))
        i += 1
    return proposals


def apply(parts, changes, duration):
    out = list(parts)
    for i,j,new in reversed(changes):
        out[i:j] = [new]
    last = 0
    for s in out:
        a,b = span(s)
        if not last <= a < b <= duration:
            raise ValueError("区间越界或相互覆盖，未应用修改。")
        last = b
    return out


def regressions(root, previous):
    """Roll back a change if a fresh review detects a new defect."""
    bad = []
    for i,s in enumerate(root["candidates"]):
        old = previous.get(span(s))
        n = note(root,s)
        if not old or not n:
            continue
        prior = [note(root,o) for o in old]
        if (n.get("voice") in ("纯伴奏","说话为主") or
                (all(p.get("sound")=="清晰" for p in prior) and n.get("sound") in ("噪声","削波")) or
                (all(p.get("talk")=="未见明显" for p in prior) and n.get("talk")=="频繁") or
                (all(p.get("integrity")=="疑似完整" for p in prior) and n.get("integrity")=="可能缺段")):
            bad.append((i,old))
    for i,old in reversed(bad):
        root["candidates"][i:i+1] = old
    return len(bad)


@dataclass
class Budget:
    calls: int
    seconds: int
    cents: int = 0
    per_call: int = 0
    used: int = 0
    ms: int = 0

    def reserve(self, length):
        if (not 0 < length <= MAX_MS or self.used >= self.calls
                or self.ms + length > self.seconds*1000
                or (self.cents and (self.per_call <= 0 or (self.used+1)*self.per_call > self.cents))):
            return False
        self.used += 1
        self.ms += length
        return True


def speech_windows(part, rows):
    """Locate speech, with singing overlap and uncertain boundaries flagged for review."""
    a,b = span(part)
    scores = part.get("ced",{})
    vocals = scores.get("vocals",[])
    speech = scores.get("speech",[])
    pieces = part.get("pieces",[])
    gaps = [(x[1],y[0]) for x,y in zip(pieces,pieces[1:]) if y[0]-x[1] >= 300]
    words = [(x,y) for x,y,text in rows if a < y and x < b and (_CHAT.search(text) or _SPOKEN.search(text))]
    hints = [(x,y) for x,y in part.get("speech",[]) if intersects((x,y),speech)]
    options = []
    for source,windows in (("字幕",words),("INA + CED",hints),("合并间隔",gaps),("CED 粗定位",speech),
                           ("疑似重叠",scores.get("overlap",[]))):
        for x,y in windows:
            x,y = max(a+150,x),min(b-150,y)
            if y-x < 300 or intersects((x,y),[(u,v) for u,v,*_ in options]):
                continue
            overlap = intersects((x-250,y+250), vocals) or intersects((x,y), scores.get("overlap",[]))
            safe = (not overlap and y-x <= 20000 and source != "CED 粗定位"
                    and intersects((x,y),speech) and bool(vocals))
            options.append((x,y,source,safe))
    return sorted(options)


def automatic_speech(part, rows, protected_ranges=()):
    """Intersect independent speech evidence, keeping the original recording clock."""
    scores = part.get("ced", {})
    vocals = scores.get("vocals", [])
    result = []
    for a,b,why,safe in speech_windows(part,rows):
        if not safe:
            continue
        for start,end in scores["speech"]:
            # A merged gap can contain an instrumental break. Never remove it wholesale.
            x,y = max(a,start),min(b,end)
            if y-x < 300 or intersects((x,y),protected_ranges):
                continue
            if not (any(v <= x for u,v in vocals) and any(u >= y for u,v in vocals)):
                continue
            if x-part["start"] < 500 or part["end"]-y < 500:
                continue
            if result and x-result[-1][1] < 500:
                continue
            result.append((x,y,why))
            if len(result)==16:
                return result
    return result
