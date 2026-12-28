"""On-device second pass. Audio is decoded in bounded blocks, never saved."""
import subprocess

import numpy as np
from songcut_agent.listening import note_key
from songcut_agent.refinement import refine_intervals

from . import core as c
from . import ced_runtime
from . import selection


def quiet_spans(t, report):
    cmd = ['ffmpeg','-nostdin','-v','error','-i',t['source'],'-map','0:a:0','-vn',
           '-ac','1','-ar','8000','-f','s16le','pipe:1']
    levels = []
    with subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW) as proc:
        try:
            while data := proc.stdout.read(16000*30):
                samples = np.frombuffer(data,dtype='<i2').astype(np.float32)/32768
                frames = samples[:len(samples)//800*800].reshape(-1,800)
                levels.append(10*np.log10(np.mean(frames**2,axis=1)+1e-10))
                report('本地复核音量和停顿 · '+c.clock(min(t['duration'],len(levels)*30000)))
        except BaseException:
            if proc.poll() is None:
                proc.kill()
            raise
        if proc.wait() or not levels:
            raise ValueError('无法读取音轨')
    db = np.concatenate(levels)
    if abs(len(db)*100-t['duration']) > 2000:
        raise ValueError('音轨时长和录播不符')
    # Estimate the active level around each minute. Avoid treating quiet
    # passages of a heavily compressed recording as silence.
    mask = np.zeros(len(db),bool)
    for i in range(0,len(db),600):
        anchor = np.percentile(db[max(0,i-300):i+900],80)
        mask[i:i+600] = db[i:i+600] < np.clip(anchor-23,-58,-38)
    mask[1:-1] |= mask[:-2] & mask[2:]
    edges = np.flatnonzero(np.diff(np.r_[False,mask,False])).reshape(-1,2)
    return [(int(x)*100,min(t['duration'],int(y)*100)) for x,y in edges if y-x>=6]


def sound_change(source,lo,hi):
    """Locate a persistent timbre change between two confirmed, different titles."""
    if hi-lo<8000:
        return None
    # Limit decoding to the disputed passage. Compare relative band energies,
    # so changing volume alone cannot create a boundary.
    if hi-lo>180000:
        return None
    try:
        pcm=subprocess.run(['ffmpeg','-nostdin','-v','error','-ss',str(lo/1000),'-i',source,
                            '-t',str((hi-lo)/1000),'-map','0:a:0','-vn','-ac','1','-ar','8000',
                            '-f','s16le','pipe:1'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                           creationflags=subprocess.CREATE_NO_WINDOW,timeout=30,check=True).stdout
    except (OSError,subprocess.SubprocessError):
        return None
    samples=np.frombuffer(pcm,'<i2')
    bins=len(samples)//4000
    if bins<16 or abs(bins*500-(hi-lo))>1000:
        return None
    blocks=samples[:bins*4000].reshape(bins,10,400)
    energy=np.abs(np.fft.rfft(blocks*np.hanning(400),axis=-1)).mean(axis=1)
    bands=np.add.reduceat(energy,[2,5,9,15,24,38,60,95,145],axis=1)
    features=np.sqrt(bands/np.maximum(1,bands.sum(axis=1,keepdims=True)))
    width=min(16,bins//4)
    scores=[]
    for i in range(width,bins-width+1):
        left,right=features[i-width:i],features[i:i+width]
        delta=np.linalg.norm(left.mean(0)-right.mean(0))
        noise=np.linalg.norm(left.std(0))+np.linalg.norm(right.std(0))
        scores.append(delta/(.08+noise))
    peak=int(np.argmax(scores))
    if scores[peak]>=.55 and scores[peak]>1.6*np.median(scores):
        return lo+500*(width+peak)


def protected(t, children):
    locked = set(children)
    for s in [*t['candidates'],*t.get('music',[])]:
        a,b = c.interval(s)
        if (s.get('picked') or s.get('song_edited') or s.get('original_edited')
                or s.get('original_url') or f'{a}-{b}' in t.get('song_edits',{})
                or s.get('recognition','').startswith(('手动确认','已核实','已有资料'))
                or note_key(t,s) in t.get('audio_notes',{})
                or '手动' in s.get('origin','') or '草稿' in s.get('origin','')):
            locked.add((a,b))
    return locked


def review(t, children, rows, report, *, ced_mode=ced_runtime.OFF, pauses=None, split_only=False):
    selection.ensure_source(t)
    raw = t.get('music',[])
    if any('草稿' in s.get('origin','') for s in raw):
        return raw,'沿用草稿切点。'
    locked = protected(t,children)
    old = {c.interval(s):s for s in t['candidates']}
    # Retain all siblings of a split once any one of them belongs to a project.
    pinned = {tuple(old[k].get('raw_span',k)) for k in locked if k in old}
    pinned.update(locked)
    keep = [s for k,s in old.items() if tuple(s.get('raw_span',k)) in pinned]
    baseline = [s for s in raw if not any(r['start']<s['end'] and r['end']>s['start'] for r in keep)]
    baseline = sorted([*baseline,*keep],key=lambda s:s['start'])
    locked.update(c.interval(s) for s in keep)
    for seg in baseline:
        if any(a<seg['end'] and b>seg['start'] for a,b in locked):
            locked.add(c.interval(seg))
    if t['duration']<12000:
        return baseline,''
    try:
        quiet = quiet_spans(t,report)
        if pauses is not None:
            pauses.extend(quiet)
    except (OSError,ValueError) as exc:
        if '已停止本次操作' in str(exc):
            raise
        return baseline,'无法可靠分析音量，保留原切点。'
    selection.ensure_source(t)
    frames,info=ced_runtime.analyze(t,ced_mode,report)
    if not frames and not rows and not baseline:
        return [],info+'无可用字幕或音乐区间。'
    report('结合音乐区间、字幕与停顿检查连唱、遗漏和首尾…')
    try:
        result = refine_intervals(baseline,[r for r in rows if selection.usable_text(r[2])],
                                  quiet,t['duration'],protected=locked,frames=frames,recover=not split_only)
        if split_only:
            # The local-only button should not move unrelated edges or add new songs.
            by_span={}
            for part in result:
                if part.get('refinement','').startswith('连唱拆分'):
                    by_span.setdefault(tuple(part['raw_span']),[]).append(part)
            result=[part for s in baseline for part in by_span.get(c.interval(s),[s])]
    except ValueError:
        return baseline,'区间存在重叠或越界，保留原切点。'
    return result,info if ced_mode!=ced_runtime.OFF else ''


def summary(items):
    split = {tuple(s['raw_span']) for s in items if s.get('refinement','').startswith('连唱拆分')}
    edges = sum(s.get('refinement')=='首尾精修' for s in items)
    extra = sum(s.get('refinement')=='疑似漏歌' for s in items)
    msg=f'精修首尾 {edges} 段 · 拆分连唱 {len(split)} 处 · 补查疑似漏歌 {extra} 段。'
    if any(s.get('ced') for s in items):
        added=sum(s.get('origin')=='CED 补查' for s in items)
        flagged=sum(bool(s.get('ced',{}).get('risk')) for s in items)
        msg+=f'其中 CED 补查 {added} 段，整场提示复听 {flagged} 段。'
    return msg


def detail(s):
    label = s.get('refinement','')
    if s.get('raw_span'):
        a,b = s['raw_span']
        label += ' · 原区间 '+c.clock(a)+' – '+c.clock(b)
    return label
