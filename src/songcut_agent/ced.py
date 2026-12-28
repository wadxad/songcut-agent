"""Fuse CED-Base scores with proposed music intervals. Times are in ms."""
from itertools import groupby

from .ced_inference import STEP_MS as STEP


def _voice(frame):
    singing, _, speech = frame
    return singing >= .10 and speech < .35


def _talk(frame):
    singing, _, speech = frame
    return singing < .08 and speech >= .50


def music_intervals(frames,duration):
    """Coarse first pass for machines without the INA model. No transcript required."""
    clusters = []
    for i,frame in enumerate(frames):
        singing,music,speech = frame
        if not (_voice(frame) or (music>=.55 and speech<.42)):
            continue
        if clusters:
            gap = frames[clusters[-1][-1]+1:i]
            if len(gap)<=2 and sum(map(_talk,gap))<2:
                clusters[-1].append(i)
                continue
        clusters.append([i])
    parts = []
    for group in clusters:
        if len(group)<4 or (len(group)<6 and sum(_voice(frames[i]) for i in group)<3):
            continue
        start = max(0,group[0]*STEP-1000)
        end = min(duration,(group[-1]+1)*STEP+1500)
        if end-start<15000:
            continue
        event = describe(frames,start,end)
        parts.append(dict(start=start,end=end,origin="CED 本地分段",song="",ced=event,
                          reason="本机歌声与音乐检测，需试听首尾、演唱和插话。"))
    return parts


def _ranges(frames, test, start, end):
    found = [i for i in range(start//STEP, min(len(frames), (end+STEP-1)//STEP))
             if test(frames[i])]
    for _, group in groupby(enumerate(found), key=lambda pair:pair[1]-pair[0]):
        indices = [i for _,i in group]
        yield [max(start,indices[0]*STEP),min(end,(indices[-1]+1)*STEP)]


def describe(frames, start, end):
    """Ratios are fractions of overlapping windows, never calibrated probabilities."""
    first = max(0,start//STEP)
    part = frames[first:(end+STEP-1)//STEP]
    if not part:
        return {}
    voice = sum(map(_voice,part))/len(part)
    music = sum(m >= .5 for v,m,s in part)/len(part)
    talk = sum(map(_talk,part))/len(part)
    if talk >= .35:
        label = "说话较多"
    elif music >= .60 and voice < .12:
        label = "音乐为主，歌声较弱"
    elif voice >= .30:
        label = "持续歌声线索"
    else:
        label = "歌声待听"
    risk = talk >= .35 or voice < .12
    # Prefer a sustained vocal passage for audition. For speech-heavy clips
    # point the listener to a suspected interruption.
    def score(i):
        v,m,s = part[i]
        return s-v if talk >= .35 else v+.1*m-.35*s
    best = max(range(len(part)),key=lambda i: sum(score(j) for j in range(max(0,i-1),min(len(part),i+2))))
    cue = max(start,min(end-1,(first+best)*STEP+STEP//2))
    return dict(label=label,risk=risk,cue=cue,vocal_pct=round(voice*100),
                speech_pct=round(talk*100),music_pct=round(music*100),
                vocals=list(_ranges(frames,_voice,start,end)),
                overlap=list(_ranges(frames,lambda f: f[0]>=.08 and f[2]>=.35,start,end)),
                speech=list(_ranges(frames,_talk,start,end)))


def interruptions(frames, start, end):
    """Only propose sustained speech breaks with singing on BOTH sides."""
    def announcement(frame):
        return _talk(frame) and frame[1] < .50
    for a,b in _ranges(frames,announcement,start,end):
        if b-a < 12000:
            continue
        before = frames[max(start//STEP,a//STEP-15):a//STEP]
        after = frames[b//STEP:min(end//STEP,b//STEP+15)]
        if min(sum(map(_voice,before)),sum(map(_voice,after))) >= 5:
            yield a,b


def _sustained_songs(frames, active, start, end, quiet):
    """Recover a whole performance even if CED labels short phrases as speech."""
    groups = []
    for i in active:
        if not groups or i-groups[-1][-1]>6:
            groups.append([])
        groups[-1].append(i)
    for index,group in enumerate(groups):
        first,last = group[0],group[-1]+1
        size = last-first
        if not 24<=size<=120 or len(group)<max(16,size*.45):
            continue
        region = frames[first:last]
        if (sum(m>=.5 for v,m,s in region)<size*.75 or sum(map(_talk,region))>size*.25
                or sum(frames[i][0] for i in group)<len(group)*.14):
            continue
        a,b = first*STEP,last*STEP
        if (start and a-start<STEP and first and _voice(frames[first-1])) or (
                end-b<STEP and last<len(frames) and _voice(frames[last])):
            continue
        if sum(max(0,min(b,v)-max(a,u)) for u,v in quiet) > (b-a)*.2:
            continue
        # Restore intro and outro up to quiet edges, respecting manual cuts.
        lower=max(start,((groups[index-1][-1]+1)*STEP+a)//2) if index else start
        upper=min(end,(b+groups[index+1][0]*STEP)//2) if index+1<len(groups) else end
        heads=[v for u,v in quiet if max(lower,a-24000)<=v<=a and v-u>=800]
        tails=[u for u,v in quiet if b<=u<=min(upper,b+24000) and v-u>=800]
        left=max(heads)-350 if heads else a-1500
        right=min(tails)+650 if tails else b+1500
        yield max(lower,left),min(upper,right)


def recover_singing(frames, gaps, rows, quiet):
    """Nominate previously uncovered singing for review, including a cappella."""
    for start,end in gaps:
        # Ignore windows straddling an existing song. Never let a chorus
        # bleeding out of that song become a separate candidate.
        lo,hi = (start+STEP-1)//STEP, min(len(frames),end//STEP)
        active = [i for i in range(lo,hi) if _voice(frames[i])]
        # Reserve full performances before checking for shorter a cappella clips.
        songs=list(_sustained_songs(frames,active,start,end,quiet))
        yield from songs
        active=[i for i in active if not any(i*STEP-1500<b and (i+1)*STEP+1500>a for a,b in songs)]
        groups = []
        for i in active:
            if not groups or i-groups[-1][-1]>2 or (i-groups[-1][-1]==2 and _talk(frames[i-1])):
                groups.append([])
            groups[-1].append(i)
        for group in groups:
            x,y = group[0],group[-1]+1
            if len(group)<6 or len(group)<.70*(y-x) or (y-x)*STEP>480000:
                continue
            a,b = x*STEP,y*STEP
            if (start and a-start<STEP and x>0 and _voice(frames[x-1])) or (
                    end-b<STEP and y<len(frames) and _voice(frames[y])):
                continue
            if sum(max(0,min(b,v)-max(a,u)) for u,v in quiet) > (b-a)*.35:
                continue
            strength = sum(frames[i][0] for i in group)/len(group)
            text = {s for u,v,s in rows if a<=u<b and len(s)>=4}
            if strength < .14 or (len(text)<3 and (strength<.24 or len(group)<8)):
                continue
            yield max(start,a-1500),min(end,b+1500)
