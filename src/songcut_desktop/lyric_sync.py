"""Offline lyric timing. All positions are milliseconds from the current cut."""
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from statistics import median
import hashlib
import json
import subprocess
import tempfile

import numpy as np
from . import core as c
from . import recognition as rec
from . import sound


@dataclass
class Result:
    rows: list
    detail: str
    review: list
    matched: int = 0
    omitted: int = 0
    tentative: int = 0

    @property
    def ready(self):
        return bool(self.rows and self.matched and not self.review and not self.omitted)


def reference_for(subtitle):
    if not subtitle:return
    path=Path(subtitle)
    choices=[p for p in path.parent.iterdir() if p.is_file() and p.suffix.lower() in
             ('.mp4','.mkv','.mov','.flac','.wav','.mp3','.m4a') and path.stem.startswith(p.stem.split(' - ')[0])]
    if len(choices)==1:return choices[0]


def mono(path,start,length):
    args=['ffmpeg','-v','error','-nostdin','-ss',f'{start/1000:.3f}','-i',str(path),
          '-t',f'{length/1000:.3f}','-map','0:a:0','-ac','1','-ar','8000','-f','f32le','pipe:1']
    raw=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW,timeout=90).stdout
    return np.frombuffer(raw,dtype='<f4')


def spectrum(x):
    # Local changes in the accompaniment survive differences in vocal level and mastering.
    frames=np.lib.stride_tricks.sliding_window_view(x,512)[::80]
    spec=np.abs(np.fft.rfft(frames*np.hanning(512).astype('f'),axis=1)[:,4:244])
    bands=np.log1p(20*spec.reshape(len(frames),60,4).mean(axis=2))
    flux=np.maximum(0,bands[3:]-bands[:-3])
    flux-=flux.mean(axis=1,keepdims=True)
    return flux/np.maximum(1.e-5,np.linalg.norm(flux,axis=1,keepdims=True))


def audio_offset(old,live):
    """Require agreement between independent windows across the entire song."""
    if min(len(old),len(live))<8000*20:return None
    a,b=spectrum(old),spectrum(live)
    width=420
    hits=[]
    for x in np.linspace(0,len(a)-width,17,dtype=int):
        lo,hi=max(0,x-6000),min(len(b),x+6000+width)
        if hi-lo<width:continue
        # Correlate the full frequency vectors without constructing a large sliding tensor.
        size=1<<int(hi-lo+width-1).bit_length()
        product=np.fft.rfft(a[x:x+width][::-1],size,axis=0)*np.fft.rfft(b[lo:hi],size,axis=0)
        score=np.fft.irfft(product.sum(axis=1),size)[width-1:hi-lo]/width
        pos=int(score.argmax())
        peak=score[pos]
        score[max(0,pos-25):pos+26]=0
        if peak>.13 and peak>score.max()+.035:hits.append((int(x),int(lo+pos-x)))
    if len(hits)<5:return None
    center=median(y for _,y in hits)
    good=[(x,y) for x,y in hits if abs(y-center)<=8]
    if len(good)<max(5,len(hits)*.8) or good[-1][0]-good[0][0]<.56*len(a):return None
    return round(median(y for _,y in good)*10),len(good)


def ordered_matches(text,heard,times):
    """Global alignment with gaps. A repeated chorus cannot steal a longer later match."""
    # Keep just the traceback bitmap and two score rows. Use the original sparse
    # matcher on exceptionally large transcripts to bound memory.
    if len(text)*len(heard)>16000000:
        matcher=SequenceMatcher(None,text,''.join(ch for ch,_ in heard),autojunk=False)
        return {x+i:y+i for x,y,n in matcher.get_matching_blocks() for i in range(n)}
    chars=np.array([ch for ch,_ in heard])
    clock=np.array([ms for _,ms in heard],dtype=np.int64)
    trace=np.empty((len(text),len(heard)),dtype=np.uint8)
    best=np.zeros(len(heard)+1,dtype=np.int64)
    prev=np.zeros(len(heard),dtype=bool)
    for i,ch in enumerate(text):
        gap=np.abs(clock-times[i])
        same=(chars==ch)&(gap<=90000)
        # Maximize matched characters first. Reward adjacent text and use the
        # original clock only as a soft preference among competing repeats.
        score=best[:-1]+1000-np.minimum(gap//160,450)
        score[1:]+=prev[:-1]*180
        diag=np.where(same,score,-1)
        current=np.maximum.accumulate(np.maximum(diag,best[1:]))
        prev=(current==diag)
        trace[i]=np.where(prev,2,current==best[1:])
        best[1:]=current
    i,j=len(text)-1,len(heard)-1
    mapping={}
    while i>=0 and j>=0:
        step=trace[i,j]
        if step==2:mapping[i]=j
        if step!=0:i-=1
        if step!=1:j-=1
    return mapping


def anchors(rows,cues):
    # Match the complete sequence so merged lines and repeated choruses stay in song order.
    keys=[rec.normalized(s.splitlines()[0]) if s.strip() else '' for _,_,s in rows]
    heard=[]
    for a,b,s in cues:
        key=rec.normalized(s)
        if not key or b-a>25000:continue
        heard.extend((ch,a+(b-a)*j//len(key)) for j,ch in enumerate(key))
    if not heard:return {}
    times=[a+(b-a)*j//len(key) for (a,b,_),key in zip(rows,keys) for j in range(len(key))]
    mapping=ordered_matches(''.join(keys),heard,times)
    result={}
    pos=0
    for i,key in enumerate(keys):
        hits=[(j,heard[mapping[pos+j]][1]) for j in range(len(key)) if pos+j in mapping]
        pos+=len(key)
        if len(hits)<max(3,.58*len(key)) or hits[0][0]>max(1,len(key)//5):continue
        if hits[-1][1]-hits[0][1]>max(16000,2*(rows[i][1]-rows[i][0])):continue
        estimate=hits[0][1]-hits[0][0]*min(500,(hits[-1][1]-hits[0][1])//len(hits))
        if abs(estimate-rows[i][0])<=90000:result[i]=estimate
    return result


def phrases(samples):
    n=len(samples)//160
    if n<10:return []
    return active_phrases(np.mean(samples[:n*160].reshape(n,160)**2,axis=1))


def active_phrases(power):
    if len(power)<10:return []
    db=10*np.log10(1.e-10+power)
    high=float(np.percentile(db,95))
    if high<-65:return []
    active=np.flatnonzero(db>high-17)
    return [(int(part[0])*20,(int(part[-1])+1)*20) for part in
            np.split(active,np.flatnonzero(np.diff(active)>14)+1) if len(part)>=8]


def attacks(samples):
    n=len(samples)//160
    if n<60:return []
    db=10*np.log10(1.e-10+np.mean(samples[:n*160].reshape(n,160)**2,axis=1))
    # Difference between the quiet lead-in and a sustained rise. Reject single beat transients.
    windows=np.lib.stride_tricks.sliding_window_view(db,36)
    before=np.median(windows[:,:18],axis=1)
    after=np.median(windows[:,18:],axis=1)
    rise=after-before
    hits=[]
    used=np.zeros(len(rise),dtype=bool)
    for i in np.argsort(-rise):
        if rise[i]<5:break
        if after[i]<-50 or used[i]:continue
        hits.append(int(i))
        used[max(0,i-21):i+22]=True
    return sorted((i+18)*20 for i in hits)


def acoustic_fit(rows,points,attacks):
    """Refine an existing match only. Music alone cannot verify a missing lyric."""
    from bisect import bisect_left, bisect_right
    ids=sorted(points)
    result={}
    if len(ids)<8 or not attacks:return result
    for j,i in enumerate(ids):
        local=ids[max(0,j-4):j+5]
        offsets=[points[k]-rows[k][0] for k in local]
        center=median(offsets)
        if sum(abs(d-center)<650 for d in offsets)<.7*len(local):
            # Near a change in tempo the following section may have its own clock.
            local=ids[j:j+6] if j+5<len(ids) else ids[max(0,j-5):j+1]
            offsets=[points[k]-rows[k][0] for k in local]
            center=median(offsets)
            if sum(abs(d-center)<650 for d in offsets)<5:continue
        if abs(points[i]-rows[i][0]-center)>3500:continue
        if len({rec.normalized(rows[k][2].splitlines()[0]) for k in local})<3:continue
        # Look for a consensus onset relative to the reference, allowing for early word clocks.
        votes={}
        for k,d in zip(local,offsets):
            if abs(d-center)>950:continue
            a=rows[k][0]
            lo=bisect_left(attacks,max(a+center-400,points[k]-450))
            hi=bisect_right(attacks,min(a+center+1250,points[k]+1350))
            votes[k]=[x-a for x in attacks[lo:hi]]
        candidates=[v for vs in votes.values() for v in vs]
        if not candidates:continue
        def score(d):
            return sum(max((max(0,1-abs(x-d)/500) for x in vs),default=0) for vs in votes.values())
        best=max(candidates,key=score)
        near=[min(vs,key=lambda v:abs(v-best)) for vs in votes.values() if vs]
        agree=[v for v in near if abs(v-best)<=350]
        if len(agree)<max(4,len(local)*.6):continue
        shift=round(median(agree))
        own=min(votes.get(i) or [shift],key=lambda x:abs(x-shift))
        if abs(own-shift)<=350:shift=own
        result[i]=rows[i][0]+shift
    return result



def groups(rows,points):
    """Separate sustained timing changes from isolated early/late transcript cues."""
    def partition(ids):
        offsets=[points[i]-rows[i][0] for i in ids]
        candidates=[]
        for j in range(2,len(ids)-1):
            left=offsets[max(0,j-4):j]
            right=offsets[j:j+4]
            a,b=median(left),median(right)
            delta=abs(a-b)
            if delta<4500 or abs(offsets[j-1]-a)>delta*.46 or abs(offsets[j]-b)>delta*.46:continue
            if any(abs(x-a)>delta*.49 for x in left[-2:]) or any(abs(x-b)>delta*.49 for x in right[:2]):continue
            candidates.append((delta,j))
        if not candidates:return [ids]
        j=max(candidates)[1]
        return partition(ids[:j])+partition(ids[j:])
    return partition(sorted(points))


def vocal_center(rows,ids,center,spans):
    # Transcript timestamps often begin in the silence before a line. Find the common
    # correction supported by independent vocal attacks, not the loudest syllable.
    offsets=[[a-rows[i][0] for a,b in spans if b-a>=380 and -2300<=a-rows[i][0]-center<=5600] for i in ids]
    def score(d):
        return sum(max((max(0,1-abs(x-d)/850) for x in choices),default=0) for choices in offsets)
    candidates=[x for choices in offsets for x in choices]
    if not candidates:return center
    best=max(candidates,key=lambda x:score(x)-abs(x-center)/9000)
    near=[min(choices,key=lambda x:abs(x-best)) for choices in offsets if choices]
    agree=[x for x in near if abs(x-best)<780]
    return round(median(agree)) if len(agree)>=max(2,len(ids)*.4) else center


def tempo(rows,ids,offsets):
    """Allow a different live tempo when several independent lines agree."""
    if len(ids)<4:return
    times=[rows[i][0] for i in ids]
    slopes=[(offsets[j]-offsets[i])/(times[j]-times[i])
            for i in range(len(ids)) for j in range(i+1,len(ids))
            if times[j]-times[i]>=10000 and (len(ids)<100 or (j-i)%10==0)]
    if not slopes:return
    slope=median(slopes)
    if abs(slope)>.20 or abs(slope)*(times[-1]-times[0])<850:return
    base=median(d-slope*x for d,x in zip(offsets,times))
    values=[round(base+slope*x) for x in times]
    if sum(abs(x-y)<800 for x,y in zip(offsets,values))>=.8*len(ids):return values


def fit(rows,points,spans=()):
    result={}
    for ids in groups(rows,points):
        offsets=[points[i]-rows[i][0] for i in ids]
        center=round(median(offsets))
        # Preserve measured gradual tempo drift; do not magnify jitter in coarse SRT cues.
        smooth=all(abs(y-x)<1200 for x,y in zip(offsets,offsets[1:]))
        trend=smooth and (max(offsets)-min(offsets)>250)
        fitted=tempo(rows,ids,offsets)
        if fitted:
            # An early transcript cue in a long rest should not bend the whole section.
            baseline=fitted
            aligned={i:[rows[i][0]+d-center] for i,d in zip(ids,baseline)}
            shift=vocal_center(aligned,ids,center,spans)
        else:
            baseline=offsets if trend else [center]*len(ids)
            shift=vocal_center(rows,ids,center,spans)
        for i,d,base in zip(ids,offsets,baseline):
            if abs(d-base)>max(4000,abs(shift-center)+2400) and not smooth:continue
            expected=rows[i][0]+base+shift-center
            candidates=[a for a,b in spans if b-a>=280 and abs(a-expected)<=1050]
            if candidates:expected=min(candidates,key=lambda a:abs(a-expected))
            elif spans and abs(points[i]-expected)>2200:
                # A held note or extra rest near the end can shift just one line.
                late=[a for a,b in spans if b-a>=450 and -250<=a-points[i]<=2400]
                if late and points[i]>expected:expected=min(late)
            result[i]=expected
    return result


def clipped(rows,length):
    return [[max(0,a),min(length,b),s] for a,b,s in rows if a<length and b>0 and a<b]


def unverified(rows,length,reason,points):
    kept=clipped(rows,length)
    return Result(kept,reason+'，已保留原时间，请试听。',list(range(len(kept))),
                  omitted=len(rows)-len(kept),tentative=len(points))


def adjust(rows,length,points,spans=(),audio=None,*,onsets=()):
    if audio:
        offset,n=audio
        out=clipped([[a+offset,b+offset,s] for a,b,s in rows],length)
        review=[i for i,(a,b,_) in enumerate(out) if i and a<out[i-1][1]]
        return Result(out,f'伴奏匹配 {n} 段，整体{direction(offset)}',review,n,len(rows)-len(out))
    unique={rec.normalized(rows[i][2].splitlines()[0]) for i in points}
    if len(unique)<3 or len(points)<max(3,len(rows)*.22):
        return unverified(rows,length,'实唱与歌词相符的句子太少',points)
    known=fit(rows,points,spans)
    refined=acoustic_fit(rows,{i:points[i] for i in known},onsets)
    known.update(refined)
    ids=sorted(known)
    if len(ids)<3 or known[ids[-1]]-known[ids[0]]<12000:
        return unverified(rows,length,'没有足够的连续唱句',points)
    starts=[]
    unsure=set()
    for i,(a,b,_) in enumerate(rows):
        if i in known:
            target=known[i]
            if abs(target-points[i])>6500:unsure.add(i)
        else:
            # An unmatched line may sit on either side of a long instrumental break.
            near=[j for j in (max((k for k in ids if k<i),default=None),
                              min((k for k in ids if k>i),default=None)) if j is not None]
            predictions=[a+known[j]-rows[j][0] for j in sorted(near,key=lambda j:abs(j-i))]
            target=predictions[0]
            if len(near)==2 and abs(predictions[0]-predictions[1])<3200:
                l,r=near
                span=rows[r][0]-rows[l][0]
                if span>0:
                    target=round(known[l]+(a-rows[l][0])*(known[r]-known[l])/span)
                    predictions=[target]
            hits=[(abs(x-p),x) for p in predictions for x,y in spans if y-x>=320 and abs(x-p)<1300]
            if hits:target=min(hits)[1]
            elif len(near)==2 and all(j in refined for j in near) and len(predictions)==1:
                hits=[(abs(x-target),x) for x in onsets if abs(x-target)<350]
                if hits:target=min(hits)[1]
            unsure.add(i)
        if i==len(rows)-1 and spans and i in known:
            # A singer may hold the penultimate note and take a longer pause than the record.
            late=[x for (p,q),(x,y) in zip(spans,spans[1:])
                  if p<target-1200 and target-350<q<target+2000 and x-q>2600
                  and y-x>1000 and x-target<7500]
            if late:
                target=late[0]
                unsure.add(i)
        starts.append(target)
    # Repair a single bad cue locally, without discarding the rest of a reliable match.
    for i in range(1,len(starts)):
        if starts[i]>starts[i-1]+100:continue
        fixed=False
        for k in sorted((i-1,i),key=lambda k:k not in unsure):
            if not 0<k<len(starts)-1:continue
            left,right=starts[k-1],starts[k+1]
            span=rows[k+1][0]-rows[k-1][0]
            if span<=0 or not .55*span<=right-left<=1.6*span:continue
            pos=round(left+(rows[k][0]-rows[k-1][0])*(right-left)/span)
            if left+100<pos<right-100:
                starts[k]=pos
                unsure.add(k)
                fixed=True
                break
        if not fixed:return unverified(rows,length,'相邻唱句的时间推算冲突，无法确认是否跳唱',points)
    out=[]
    review=[]
    for i,((a,b,s),start) in enumerate(zip(rows,starts)):
        stop=starts[i+1] if i+1<len(rows) else length
        end=min(start+b-a,stop)
        if spans:
            voice=[(x,y) for x,y in spans if x<min(stop,start+max(14500,b-a+1200)) and y>start+150]
            if voice:
                # Short silences inside a line are allowed, a long instrumental is not.
                last=start
                for x,y in voice:
                    if x-last>3000:break
                    last=y
                if last>start+300:
                    end=min(stop,last+140)
                else:unsure.add(i)
            else:unsure.add(i)
        if start>=length or end<=0:continue
        if i in unsure or (not spans and i in points and abs(start-points[i])>1400):review.append(len(out))
        out.append([max(0,start),min(length,end),s])
    changes=[round(median(known[k]-rows[k][0] for k in section)) for section in groups(rows,known)]
    note='、'.join(direction(d) for d in changes[:4])
    detail=f'匹配 {len(known)}/{len(rows)} 句，'+('按段调整' if len(changes)>1 else '整体调整')+'约 '+note
    if spans:detail+='，已按人声起落微调'
    elif refined:detail+=f'，按录播声音起落分段校准 {len(refined)} 句'
    return Result(out,detail,review,len(known),len(rows)-len(out))


def direction(ms):
    if abs(ms)<5:return '0 秒'
    return ('提前' if ms<0 else '延后')+f' {abs(ms)/1000:.2f} 秒'


def mdx_phrases(t,model,folder,report):
    """Keep only intervals. Bound separation memory even on long selections."""
    from . import accompaniment as mdx
    sep=mdx.Separator(model)
    length=t['end']-t['start']
    def progress(_):
        report(f'正在本机分离人声，定位起唱和停顿 · {c.clock(start)}…')
    chunks=[]
    clock=t.get('_vocal_clock')
    vocals=[]
    with mdx.decode(t,folder).open('rb') as stream:
        for start in range(0,length,30000):
            end=min(length,start+30000)
            left=max(0,start-1000)
            mix=mdx.read(stream,left,min(end+1000,length))
            if len(mix)<round((end-left)*mdx.RATE/1000)-2646:
                raise ValueError('录播音轨不完整')
            vocal=(mix-sep.separate(mix,progress)).mean(axis=1)
            # 20 ms frames at native rate, same time base as phrases().
            offset=round((start-left)*mdx.RATE/1000)
            size=mdx.RATE//50
            samples=vocal[offset:offset+((end-start)//20)*size]
            if clock is not None:
                vocals.append(samples.copy())
            n=len(samples)//size
            chunks.append(np.mean(samples[:n*size].reshape(n,size)**2,axis=1))
    spans=active_phrases(np.concatenate(chunks))
    if clock is not None:
        clock.capture(np.concatenate(vocals),mdx.RATE,folder)
    return spans


def analyze(t,length,report,need_words):
    # Cache timing evidence, never the separated waveform.
    clock=t.get('_vocal_clock')
    model=c.local_model() if need_words else None
    language=t.get('transcript_language','auto')
    separate=sound.SEPARATOR.is_file() and sound.WEIGHT.is_file()
    transcribe=model is not None
    from . import accompaniment as mdx
    if not (separate or transcribe or (c.MODELS/'mdx'/mdx.NAME).is_file() or t.get('_allow_mdx')):return [],[]
    folder=c.CACHE/'lyrics-timing'
    folder.mkdir(exist_ok=True,parents=True)
    key=hashlib.sha256(c.encode([t['identity'],t['start'],t['end'],2]).encode()).hexdigest()[:24]
    def cached(name,run,*,refresh=False):
        dest=folder/(key+name+'.json')
        if not refresh and dest.is_file():
            try:
                values=json.loads(dest.read_text(encoding='utf8'))
                if isinstance(values,list):return values
            except (OSError,ValueError):pass
        try:
            values=run()
            if values:
                tmp=base/dest.name
                tmp.write_text(c.encode(values),encoding='utf8')
                tmp.replace(dest)
            return values
        except (OSError,ValueError,subprocess.SubprocessError) as exc:
            if '已停止' in str(exc):raise
            report('本机分析未完成，继续用已有时间证据校准…')
            return []
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        base=Path(tmp)
        def extract(path,rate,channels):
            sound.ff(['-ss',f"{t['start']/1000:.3f}",'-i',t['source'],'-t',f'{length/1000:.3f}',
                      '-map','0:a:0','-ar',str(rate),'-ac',str(channels),path])
        def vocals():
            wave=base/'stereo.wav'
            voice=base/'voice.wav'
            extract(wave,44100,2)
            chunks=[[i,min(length,i+40000)] for i in range(0,length,40000)]
            c.run([sound.SEPARATOR,'-B','-X','utf8',Path(__file__).with_name('stem_worker.py'),
                   wave,voice,c.encode(chunks),sound.WEIGHT.parent,'--timing'],progress=report)
            if clock is not None:
                path=base/'voice16.f32'
                sound.ff(['-i',voice,'-ac','1','-ar','16000','-f','f32le',path])
                clock.pcm=np.fromfile(path,dtype='<f4')[:length*16]
            return phrases(mono(voice,0,length))
        def words():
            wave=base/'mono.wav'
            result=base/'times.json'
            extract(wave,16000,1)
            c.run_whisper(model,wave,result,progress=report,language=language)
            return json.loads(result.read_text(encoding='utf8'))
        timed,spans=[],[]
        if separate:
            report('正在定位本场人声的起唱和停顿…')
            spans=cached('phrases',vocals,refresh=clock is not None)
        if not spans:
            try:
                def separate_mdx():
                    path=mdx.prepare(c.MODELS,t.get('_allow_mdx') is True,report)
                    return mdx_phrases(t,path,base,report) if path else []
                spans=cached('voice-'+mdx.SHA[:12],separate_mdx,refresh=clock is not None)
            except Exception as exc:
                # ONNX Runtime's native exceptions do not inherit RuntimeError.
                if '已停止' in str(exc):raise
                if not (isinstance(exc,(ImportError,RuntimeError,MemoryError))
                        or type(exc).__module__.startswith('onnxruntime.')):raise
                report('人声分离不可用，继续用录播核对…')
        if transcribe:
            report('在本机识别本曲的逐词时间…')
            timed=cached('words-'+hashlib.sha256(f'{model[1]}:{language}'.encode()).hexdigest()[:12],words)
            if clock is not None and clock.pcm is None:
                report('人声轨不可用，改用原录播分段复核…')
                path=base/'mix.f32'
                try:
                    sound.ff(['-ss',f"{t['start']/1000:.3f}",'-i',t['source'],'-t',f'{length/1000:.3f}',
                              '-map','0:a:0','-ar','16000','-ac','1','-f','f32le',path])
                    clock.pcm=np.fromfile(path,dtype='<f4')[:length*16]
                    clock.mixed=True
                except (OSError,ValueError,subprocess.SubprocessError) as exc:
                    if '已停止' in str(exc):raise
            if clock is not None and clock.pcm is not None:
                model_key=hashlib.sha256(f'{model[1]}:{separate}:{clock.mixed}:v1'.encode()).hexdigest()[:12]
                clock.parts=cached('vocal-windows-'+model_key,lambda:clock.listen(model,spans,base))
        return timed,spans


def gap_reader(t,report):
    """Share a bounded number of short, local decodes across all candidate editions."""
    windows={}
    def read(a,b):
        if (a,b) in windows:return windows[a,b]
        model=c.local_model()
        if not model or len(windows)>=4:return []
        windows[a,b]=[]
        report(f'整曲识别有空档，正在本机补查 {c.clock(a)} 至 {c.clock(b)}…')
        try:
            with tempfile.TemporaryDirectory() as tmp:
                wave=Path(tmp)/'gap.wav'
                result=Path(tmp)/'times.json'
                sound.ff(['-ss',f"{(t['start']+a)/1000:.3f}",'-i',t['source'],
                          '-t',f"{(b-a)/1000:.3f}",'-map','0:a:0','-ar','16000','-ac','1',wave])
                c.run_whisper(model,wave,result,progress=report,language='auto')
                words=json.loads(result.read_text(encoding='utf8'))
                windows[a,b]=[(a+x,a+y,z) for x,y,z in words if 0<=x<y<=b-a and isinstance(z,str)]
        except (OSError,ValueError,subprocess.SubprocessError) as exc:
            if '已停止' in str(exc):raise
            report('短段补查未完成，继续核对已有时间证据…')
        return windows[a,b]
    return read


def recover_gaps(rows,points,words,length,read):
    """Recheck missing verses only where both sides agree on the live clock."""
    if not words or len(points)<max(6,len(rows)*.45):return {}
    ids=sorted(points)
    recovered={}
    for j,(left,right) in enumerate(zip(ids,ids[1:]),1):
        if not 3<=right-left-1<=12 or j<2 or j+1>=len(ids):continue
        offsets=[points[k]-rows[k][0] for k in ids[j-2:j+2]]
        if max(offsets)-min(offsets)>1800:continue
        shift=round(median(offsets))
        start=rows[left+1][0]+shift
        stop=rows[right][0]+shift
        if not 0<=start<stop<=length or not 6000<=stop-start<=45000:continue
        # Don't keep decoding a different take or an instrumental with dense speech.
        heard=sum(len(rec.normalized(z)) for x,y,z in words if start<=x<stop)
        expected=sum(len(rec.normalized(row[2].splitlines()[0])) for row in rows[left+1:right])
        if heard>.45*expected:continue
        extra=[]
        for a in range(max(0,round(start/500)*500-1000),stop-1000,16000):
            extra.extend(read(a,min(length,a+16000)))
        matches=anchors(rows[left+1:right],extra)
        valid={left+1+k:x for k,x in matches.items()
               if points[left]<x<points[right] and abs(x-rows[left+1+k][0]-shift)<=1500}
        if len(valid)>=2 and len({rec.normalized(rows[k][2]) for k in valid})>=2:
            recovered.update(valid)
    return recovered


def synchronize(t,rows,cues,report,reference=None,*,analysis=None,read_gap=None,onset_reader=None,features=None,
                clock=None):
    length=t['end']-t['start']
    if not rows or length<=0:raise ValueError('请先选好单曲切点和带时间的歌词。')
    if len(rows)>1500 or length>30*60*1000:raise ValueError('自动校准请使用单曲切点和单曲字幕。')
    if c.stamp(t['source'])!=t['identity']:raise ValueError('录播文件已改变，请重新导入。')
    audio=None
    if reference:
        report('正在比对历史成片与本次录播的伴奏…')
        try:
            ref=reference_for(reference)
            if ref and ref.resolve()!=Path(t['source']).resolve():
                audio=audio_offset(mono(ref,0,min(length+60000,rows[-1][1]+30000)),
                                   mono(t['source'],t['start'],length))
        except (OSError,ValueError,subprocess.SubprocessError):
            report('参考音轨不可用，改用实唱校准…')
    points={}
    spans=[]
    recovered={}
    evidence={}
    onsets=[]
    method=''
    if not audio:
        report('正在按演唱顺序匹配歌词…')
        points=anchors(rows,cues)
        # Full-stream captions can begin well before the singer (especially after
        # an instrumental). Prefer the local word clock even on high text coverage.
        words,spans=analysis() if analysis else analyze(t,length,report,True)
        if words or (clock is not None and clock.parts):
            precise=anchors(rows,words)
            if not points or len(precise)>=max(3,.6*len(points)):
                merged=dict(precise)
                for i,x in points.items():
                    if i in merged:continue
                    nearby=[precise[j]-rows[j][0] for j in precise if abs(j-i)<=3]
                    if nearby and abs(x-rows[i][0]-median(nearby))<=1600:
                        merged[i]=x
                points=merged
            else:
                for i,x in precise.items():
                    if i in points and abs(x-points[i])<=2400:points[i]=x
            from .lyric_evidence import supplement
            if clock is not None:
                points,method=clock.refine(rows,points,spans,words)
                if clock.parts:
                    split=[w for _,part in clock.parts for w in part]
                    if len(anchors(rows,split))>len(precise):
                        words=split
            if read_gap:
                recovered=recover_gaps(rows,points,words,length,read_gap)
            if len(points)+len(recovered)<len(rows):
                report('正在用原字、读音和局部时间核对未匹配的唱句…')
                extra,evidence=supplement(rows,points,words,spans,length,read_gap,features,skip=recovered)
                points.update(extra)
            points.update(recovered)
            if onset_reader and not spans and len(points)>=max(8,len(rows)*.55):
                onsets=onset_reader()
    report('核对首句、副歌、间奏和尾句…')
    if c.stamp(t['source'])!=t['identity']:raise ValueError('校准期间录播文件已改变，请重新导入。')
    result=adjust(rows,length,points,spans,audio,onsets=onsets)
    if method and result.matched:
        result.detail+='，'+method+'与整曲交叉核对'
    if recovered and result.matched:
        result.detail+=f'，短段补查找到 {len(recovered)} 句线索'
    if evidence and result.matched:
        result.detail+='，补充线索 · '+'、'.join(f'{name} {n} 句' for name,n in evidence.items())
    return result
