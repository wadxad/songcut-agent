"""Supplement missing timings only when independent lines establish a local clock."""
from collections import Counter
from difflib import SequenceMatcher
from functools import lru_cache
from statistics import median

import numpy as np

from .recognition import normalized


@lru_cache(maxsize=8192)
def syllable(ch):
    if '\u4e00' <= ch <= '\u9fff':
        try:
            from pypinyin import lazy_pinyin
        except ImportError:
            return ch
        return lazy_pinyin(ch)[0]
    return ch


def window(rows, points, i, length):
    """No extrapolation over a verse, tempo change or unconfirmed instrumental."""
    neighbors=sorted((k for k in points if abs(k-i)<=6),key=lambda k:abs(k-i))[:5]
    if len(neighbors)<3:return
    if not (min(neighbors)<i<max(neighbors)) and abs(neighbors[0]-i)>1:return
    if abs(rows[i][0]-rows[neighbors[0]][0])>18000:return
    offsets=[points[k]-rows[k][0] for k in neighbors]
    shift=round(median(offsets))
    if sum(abs(x-shift)<=850 for x in offsets)<max(3,.75*len(offsets)):return
    if any(abs(x-shift)>1600 for x in offsets[:2]):return
    start=rows[i][0]+shift
    end=min(length,rows[i][1]+shift,start+12500)
    if 0<=start and end-start>=950:return start,end


def match_line(key,words,start,end,spans,*,repeat=False):
    """Require literal characters too. A reading alone never determines the text."""
    n=len(key)
    if not 4<=n<=60 or len(set(key))<3 or end<=start:return
    heard=[]
    for x,y,z in words:
        if y<=start-900 or x>=end+500 or y-x>16000:continue
        text=normalized(z)
        for j,ch in enumerate(text):
            at=x+(y-x)*j//len(text)
            if start-900<=at<end+500:heard.append((ch,at))
    if not 3<=len(heard)<=120:return
    sounds=[syllable(ch) for ch in key]
    heard_sounds=[syllable(ch) for ch,_ in heard]
    pairs=SequenceMatcher(None,sounds,heard_sounds,autojunk=False).get_matching_blocks()
    hits=[(a+j,b+j) for a,b,count in pairs for j in range(count)]
    if len(hits)<max(3,n*(.60 if repeat else .76)):return
    literal=sum(key[a]==heard[b][0] for a,b in hits)
    if literal<max(2,n*(.25 if repeat else .32)):return
    first,left=hits[0]
    last,right=hits[-1]
    if first>1 or right-left+1>1.35*n or last<.65*(n-1):return
    at=heard[left][1]
    duration=heard[right][1]-at
    if duration<300:return
    at-=first*min(500,duration//max(1,last-first))
    if abs(at-start)>900 or not 0<=at<end:return
    if spans and not any(x<at+850 and y>at+100 for x,y in spans):return
    return at


def repeat_offset(spec,source,target):
    """Search around the predicted beat, reject silence or competing peaks."""
    if spec is None or abs(source-target)<10000:return
    a,b=round(source/10),round(target/10)
    width=420
    if min(a,b-90)<0 or max(a,b+90)+width>len(spec):return
    passage=spec[a:a+width]
    scores=np.array([np.sum(passage*spec[k:k+width])/width for k in range(b-90,b+91)])
    peak=int(scores.argmax())
    best=scores[peak]
    scores[max(0,peak-15):peak+16]=0
    if best>=.105 and best-scores.max()>=.035:
        return (b+peak-90-a)*10


def supplement(rows,points,words,spans,length,read,features,*,skip=()):
    """Only original anchors may support a new one, never chain estimates."""
    if len(points)<max(6,len(rows)*.45) or len(points)==len(rows):return {},{}
    keys=[normalized(text.splitlines()[0]) if text.strip() else '' for _,_,text in rows]
    if len({keys[i] for i in points})<4:return {},{}
    pending={}
    found={}
    counts=Counter()
    repeat_checks=0
    for i,key in enumerate(keys):
        if i in points or i in skip or len(key)<4:continue
        bounds=window(rows,points,i,length)
        if not bounds:continue
        start,end=bounds
        pos=match_line(key,words,start,end,spans)
        method='读音与原字'
        if pos is None and features and spans and repeat_checks<48:
            for j in sorted(points,key=lambda j:abs(j-i)):
                if repeat_checks>=48:break
                if key!=keys[j] or abs(points[j]-start)<10000:continue
                repeat_checks+=1
                delta=repeat_offset(features(),points[j],start)
                if delta is None:continue
                beat=points[j]+delta
                hit=match_line(key,words,beat,end+beat-start,spans,repeat=True)
                if hit is not None and abs(hit-beat)<=500:
                    pos=beat
                    method='重复段落'
                    break
        if pos is not None:
            found[i]=pos
            counts[method]+=1
        else:
            pending[i]=bounds
    # Short, dense misrecognitions can pass the earlier silence-only gap test.
    # Prioritize windows covering several unresolved lines. The reader has a shared cap.
    consecutive=any(all(i+k in pending for k in range(4)) for i in pending)
    if read and pending and (consecutive or len(points)+len(skip)+len(found)<.85*len(rows)):
        windows={}
        for i,(a,b) in pending.items():
            if not any(a-500<=x<b for x,_,_ in words):continue
            left=max(0,round((a-1500)/500)*500)
            right=min(length,left+16000)
            windows[left,right]=[k for k,(x,y) in pending.items() if left<=x and y<=right]
        for (a,b),ids in sorted(windows.items(),key=lambda item:-len(item[1])):
            if not any(i not in found for i in ids):continue
            extra=read(a,b)
            if not extra:continue
            for i in ids:
                if i in found:continue
                pos=match_line(keys[i],extra,*pending[i],spans)
                if pos is not None:
                    found[i]=pos
                    counts['局部复听']+=1
    return found,counts
