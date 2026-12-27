"""Analyse the complete performance so previews and exports use identical decisions."""
import os
import hashlib
import shutil
import tempfile
import json
import math
import re
import subprocess
from pathlib import Path
import numpy as np
from . import core as c

SEPARATOR=Path(os.getenv('SONGCUT_DEMUCS_PYTHON') or (c.ROOT or c.HOME)/'demucs'/'Scripts'/'python.exe')
WEIGHT=(c.MODELS/'demucs' if c.ROOT else Path.home()/'.cache/torch/hub/checkpoints')/'955717e8-8726e21a.th'
RAW='原声'
AUTO='自动精修'
BALLAD='抒情 · 保留动态'
POP='流行 · 人声清晰'
ROCK='摇滚 · 控制强峰'
MODES=[AUTO,RAW,BALLAD,POP,ROCK]


def choice(t):
    return t.get('sound') or (RAW if t['video_mode'] in (c.LIVE,c.CONCERT) else AUTO)


def intervals(t):
    segments=[]
    for part in re.split('[,，\n]',t.get('speech','')):
        if not part.strip():continue
        pair=part.strip().split('-')
        if len(pair)!=2:raise ValueError('插话时间示例  12.30-14.60, 01:05-01:06.5')
        a,b=map(c.parse_time,pair)
        if a<0 or a+100>b or b>t['end']-t['start'] or (segments and a<segments[-1][1]):
            raise ValueError('插话区间须按时间排列、互不重叠，且在单曲内。')
        segments.append((a,b))
    if segments and not t.get('instrumental') and t.get('separate'):
        if not WEIGHT.is_file() or not SEPARATOR.is_file():raise ValueError('未检测到本机 Demucs 模型或环境。请选同场伴奏。')
    elif segments and not Path(t.get('instrumental','')).is_file():
        raise ValueError('处理插话需要从本次演唱分离、与单曲同步的伴奏。')
    return segments


def ff(args):
    return c.run(['ffmpeg','-nostdin','-v','error','-n',*args],timeout=600)


def meter(file,flt='anull',target=-15):
    raw=c.run(['ffmpeg','-nostdin','-hide_banner','-nostats','-i',file,'-af',
               f'{flt},loudnorm=I={target}:TP=-1.8:LRA=11:print_format=json','-f','null','-'],timeout=420)
    m=re.search(r'\{\s*"input_i".*?\}',raw,re.S)
    if not m:raise ValueError('无法测量音频响度。')
    return json.loads(m[0])


def energy(file, *, span=None):
    start,end=span or (0,0)
    seek=['-ss',f'{start/1000:.3f}'] if span else []
    limit=['-t',f'{(end-start)/1000:.3f}','-map','0:a:0'] if span else []
    data=subprocess.run(['ffmpeg','-v','error','-nostdin',*seek,'-i',str(file),*limit,'-ac','1','-ar','8000','-f','s16le','pipe:1'],
                        stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True,timeout=180,
                        creationflags=subprocess.CREATE_NO_WINDOW).stdout
    samples=np.frombuffer(data,dtype='<i2').astype(np.float32)/32768
    if len(samples)<400:raise ValueError('音频太短，无法分析。')
    chunks=samples[:len(samples)//400*400].reshape(-1,400)
    rms=np.sqrt(np.mean(chunks**2,axis=1)+1.e-10)
    db=20*np.log10(rms)
    lo,hi=np.percentile(db,[8,96])
    strength=np.clip((db-lo)/max(6.,hi-lo),0,1)
    # Transient emphasis and phrase-scale average on a 50 ms grid.
    onset=np.maximum(0,np.diff(db,prepend=db[0]))
    attack=np.clip(onset/9,0,1)*strength
    smooth=np.convolve(np.pad(strength,(18,18),mode='edge'),np.ones(37)/37,'valid')
    return smooth,attack


def arrange(t,work,report,sample=False):
    clips=intervals(t)
    key=[t['identity'],t['start'],t['end'],choice(t),clips,c.stamp(t['instrumental'] or WEIGHT) if clips else None]
    base=work.parents[2 if sample else 1]/'音频缓存'
    dest=base/hashlib.sha256(c.encode(key).encode()).hexdigest()[:24]
    base.mkdir(exist_ok=True)
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=base) as temp:
            folder=Path(temp)
            track,env,attack=prepare(t,folder,report)
            np.savez(folder/'节拍.npz',env=env,attack=attack)
            (folder/'track.txt').write_text(track.name,encoding='utf8')
            report('保存音轨分析…')
            folder.rename(dest)
    report('加载本次录音的全曲音轨和节拍…')
    name=(dest/'track.txt').read_text(encoding='utf8')
    if name not in ('精修母带.wav','现场原音.wav','插话处理.wav'):raise ValueError('音频缓存记录异常，请移除该曲音频缓存。')
    with np.load(dest/'节拍.npz') as values:
        env,attack=values['env'],values['attack']
    shutil.copyfile(dest/'音频处理.json',work/'音频处理.json')
    if not sample:
        for wav in dest.glob('*.wav'):shutil.copyfile(wav,work/wav.name)
    return (dest if sample else work)/name,env,attack


def prepare(t,work,report):
    length=(t['end']-t['start'])/1000
    original=work/'现场原音.wav'
    report('提取现场首条音轨，分析全曲动态…')
    ff(['-ss',f"{t['start']/1000:.3f}",'-i',t['source'],'-t',f'{length:.3f}','-map','0:a:0',
        '-vn','-ar','48000','-c:a','pcm_s24le',original])
    source=original
    clips=intervals(t)
    if clips:
        report('仅在确认的插话区间交叉淡入同场伴奏…')
        inst=t['instrumental']
        if not inst:
            report('正在本机分离所选区间的人声…')
            stereo=work/'分离输入.wav'
            inst=work/'同场伴奏片段.wav'
            ff(['-i',original,'-ac','2','-ar','44100','-c:a','pcm_s24le',stereo])
            c.run([SEPARATOR,'-B','-X','utf8',Path(__file__).with_name('stem_worker.py'),stereo,inst,c.encode(clips),WEIGHT.parent],progress=report)
            stereo.unlink()
        duration=float(c.run(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',inst]))
        if abs(duration-length)>.15:raise ValueError('伴奏长度与单曲不符，请先校准起止点。')
        x='+'.join(f'clip(min((t-{a/1000})/.04,({b/1000}-t)/.04),0,1)' for a,b in clips)
        source=work/'插话处理.wav'
        ff(['-i',original,'-i',inst,'-filter_complex',
            f"[0:a]asetnsamples=n=240:p=0,volume='1-({x})':eval=frame[d];[1:a]aresample=48000,asetnsamples=n=240:p=0,volume='{x}':eval=frame[w];[d][w]amix=normalize=0:duration=first[out]",
            '-map','[out]','-ar','48000','-c:a','pcm_s24le',source])
    mode=choice(t)
    env,attack=energy(source)
    stats=dict(request=mode,intervals=clips)
    if mode!=RAW:
        report('扫描响度、真峰与动态范围…')
        before=meter(source)
        stats['before']=before
        peak=float(before['input_tp'])
        loud=float(before['input_i'])
        if not math.isfinite(loud) or not math.isfinite(peak) or loud<-60:
            raise ValueError('音频过短或接近静音，无法可靠精修。请核对原声后选择「原声」。')
        if mode==AUTO:
            mode=BALLAD if float(before['input_lra'])>=7 or peak-loud>=17 else ROCK if peak-loud<9 else POP
        target,filters={
            BALLAD:(-16,'highpass=f=33,equalizer=f=280:t=q:w=1.3:g=-0.65,equalizer=f=8200:t=q:w=1:g=0.45'),
            POP:(-15,'highpass=f=40,equalizer=f=310:t=q:w=1.1:g=-1.1,equalizer=f=2700:t=q:w=1.2:g=0.85'),
            ROCK:(-14,'highpass=f=34,equalizer=f=3700:t=q:w=1.1:g=-1.15,equalizer=f=110:t=q:w=1:g=0.4')
        }[mode]
        if mode!=BALLAD and peak-loud>10:
            filters+=f',acompressor=threshold={max(.02,min(.6,10**((loud+6)/20))):.5f}:ratio=1.45:attack=22:release=185:knee=2.4'
        report(f'{mode}，正在匹配响度与真峰…')
        measured=meter(source,filters,target)
        norm=f'loudnorm=I={target}:TP=-1.8:LRA=11:linear=true'
        for k,v in [('I','input_i'),('TP','input_tp'),('LRA','input_lra'),('thresh','input_thresh')]:
            norm+=f':measured_{k}={measured[v]}'
        norm+=':offset='+measured['target_offset']
        master=work/'精修母带.wav'
        ff(['-i',source,'-af',filters+','+norm,'-ar','48000','-c:a','pcm_s24le',master])
        report('复测母带…')
        after=meter(master)
        if not math.isfinite(float(after['input_i'])) or float(after['input_tp'])>-.8:
            raise ValueError('母带真峰或响度异常，已停止导出。请核对原音。')
        stats.update(after=after,profile=mode,filters=filters,target=target)
        source=master
    (work/'音频处理.json').write_text(c.encode(stats),encoding='utf-8')
    return source,env,attack
