"""Optional cold open. All inputs are local to the cut, in milliseconds."""
from collections import Counter
from dataclasses import dataclass,asdict
import json
from pathlib import Path
import re
import subprocess

import numpy as np

from . import core as c
from . import sound


@dataclass(frozen=True)
class Intro:
    start:int
    end:int
    reason:str

    @property
    def length(self):
        return self.end-self.start

    def info(self):
        return dict(asdict(self),length=self.length)


def requested(t):
    seconds=t.get('intro_seconds',8)
    return seconds if seconds in (6,8,12) else 8


def describe(t):
    span=t.get('intro_range')
    if span:return '手选 '+c.clock(span[0])+' – '+c.clock(span[1])
    if t.get('sample') and t.get('intro_preview'):
        a,b=t['intro_preview']
        return '自动 '+c.clock(a)+' – '+c.clock(b)
    return f'自动选段 · 约 {requested(t)} 秒'


def sample_details(path):
    try:
        data=json.loads((Path(path).parent/'工程'/'精彩前置.json').read_text('utf8'))
        return [data['start'],data['end']]
    except (OSError,ValueError,TypeError,KeyError):
        return None


def manual(t,start,end):
    if not 0<=start<end<=t['end']-t['start']:
        raise ValueError('请使用本曲内的时间，结束位置不能超过歌曲时长。')
    if not 1000<=end-start<=30000:
        raise ValueError('前置片段请选 1 到 30 秒。')
    # A multiple of 100 ms lands exactly on a 30 fps frame and a 48 kHz sample.
    return Intro(start,start+((end-start)//100)*100,'手动选段')


def repeated_audio(pcm,rate=12000):
    """Detect adjacent replayed PCM packets, not similar phrases or periodic notes."""
    # Whiten the signal before correlating to suppress sustained notes and bass.
    x=np.diff(np.asarray(pcm,dtype=np.float32))
    width=rate//4
    for pos in range(0,len(x)-2*width,width//2):
        block=x[pos:pos+width]
        power=float(block@block)
        if power<width*1e-7:continue
        tail=x[pos+width:pos+width+3*rate]
        size=1<<(len(tail)+width-2).bit_length()
        dots=np.fft.irfft(np.fft.rfft(tail,size)*np.fft.rfft(block[::-1],size),size)[width-1:len(tail)]
        energy=np.cumsum(np.r_[0.,tail*tail],dtype='d')
        corr=dots/np.sqrt(power*np.maximum(1.e-8,energy[width:]-energy[:-width]))
        peak=int(corr.argmax())
        if corr[peak]<.985:continue
        # A single strong, unique delay must continue into a second window.
        corr[max(0,peak-8):peak+9]=0
        if corr.max()>.92:continue
        lag=peak+width
        a=pos+width
        b=min(a+width,pos+lag)
        if b-a<width//2 or b+lag>len(x):continue
        first,second=x[a:b],x[a+lag:b+lag]
        if float(first@first)>len(first)*1.e-7 and np.linalg.norm(first-second)<.15*np.linalg.norm(first):
            return (round(pos*1000/rate),round(lag*1000/rate))


def replay_in(track,part):
    args=['ffmpeg','-v','error','-nostdin','-ss',f'{part.start/1000:.3f}','-i',str(track),
          '-t',f'{part.length/1000:.3f}','-map','0:a:0','-ac','1','-ar','12000','-f','f32le','pipe:1']
    pcm=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW,timeout=30).stdout
    return repeated_audio(np.frombuffer(pcm,dtype='<f4'))


def choose(t,rows,env,attack,*,cuts=(),track=None,report=None):
    if not c.intro_active(t):return None
    if t.get('intro_range'):return manual(t,*t['intro_range'])
    avoid=list(cuts)
    for _ in range(6):
        try:
            part=candidate(t,rows,env,attack,cuts=avoid)
        except ValueError:
            if not avoid:raise
            break
        if track is None:return part
        replay=replay_in(track,part)
        if not replay:return part
        if report:
            report(f'前置候选在本曲 {c.clock(part.start+replay[0])} 附近有约 {replay[1]/1000:.2f} 秒音频重复，正在换段…')
        avoid.append((part.start,part.end))
    raise ValueError('没有找到其他合适的精彩片段。请手选前置或关闭精彩前置，原版本已保留。')


def candidate(t,rows,env,attack,*,cuts=()):
    """Local evidence for a possible non-live plan, before its mode is known."""
    length=t['end']-t['start']
    if length<3000:raise ValueError('本曲太短，无法自动选段。请手选精彩片段或关闭精彩前置。')
    goal=min(requested(t)*1000,length//2)
    avoid=[*sound.intervals(t),*cuts]
    if not rows and t.get('subtitle'):
        try:
            offset=t.get('lyric_offset',0)
            rows=[[a+offset,b+offset,s] for a,b,s in c.subtitles(t['subtitle'])]
        except (OSError,ValueError):pass
    if not rows:
        try:rows=c.excerpt(t)
        except (OSError,ValueError):rows=[]
    cues=[(a,b,re.sub(r'[\W_]+','',s.splitlines()[0].casefold())) for a,b,s in rows
          if s.strip() and 350<=b-a<=16000 and 0<=a<b<=length]
    counts=Counter(key for _,_,key in cues if len(key)>=3)
    choices=[]
    def score(a,b,repeat,reason):
        if b-a<1000 or any(x<b and y>a for x,y in avoid):return
        lo,hi=a//50,max(a//50+1,b//50)
        volume=env[lo:hi]
        if not len(volume):return
        energy=float(np.mean(volume))
        start=float(np.mean(volume[:22]))
        beat=float(np.mean(attack[lo:hi]))
        # Prefer an immediate vocal entrance, repeated phrases and a sustained lift.
        value=(.43*energy+.23*start+.12*beat+.22*repeat
               -.18*abs(b-a-goal)/goal-.2*float(np.mean(volume<.12)))
        choices.append((value,a,b,reason))
    for i,(first,_,_) in enumerate(cues):
        if first<min(6000,length*.16):continue
        prior=cues[i-1][1] if i else 0
        start=max(first-120,min(prior,first))
        repeat=0
        for j in range(i,len(cues)):
            a,b,key=cues[j]
            if j>i and a-cues[j-1][1]>1250:break
            if b-start>min(16000,goal*1.65):break
            repeat+=int(counts[key]>1)
            if b-start<goal*.50:continue
            stop=min(cues[j+1][0] if j+1<len(cues) else length,b+180)
            stop=start+((stop-start)//100)*100
            score(start,stop,repeat/(j-i+1),'重复唱句与强拍' if repeat else '完整唱句与强拍')
    if not choices:
        width=goal//100*100
        for a in range(min(6000,length//5),length-width+1,250):
            score(a,a+width,0,'声音强度与节奏')
    if not choices:raise ValueError('找不到避开插话的精彩片段，请手选起止位置或关闭精彩前置。')
    _,a,b,reason=max(choices,key=lambda v:v[0])
    return Intro(a,b,reason)


def captions(rows,offset,duration,intro):
    def section(start,end,shift):
        return [[max(a,start)-start+shift,min(b,end)-start+shift,s]
                for a,b,s in rows if a<end and b>start]
    prefix=section(intro.start,intro.end,0) if intro else []
    return prefix+section(offset,offset+duration,intro.length if intro else 0)


def audio_graph(intro,body_ms,index=1,*,post=''):
    # Fade only the excerpt. The complete performance starts at its original sample 0.
    n=intro.length*48
    return (f'[{index}:a]atrim=end_sample={n},asetpts=PTS-STARTPTS,'
            f'afade=t=in:ns=720,afade=t=out:ss={n-6720}:ns=6720[lead];'
            f'[{index+1}:a]atrim=end_sample={body_ms*48},asetpts=PTS-STARTPTS[main];'
            '[lead][main]concat=n=2:v=0:a=1'+(','+post if post else '')+'[sound]')
