"""Local transcription and word timestamps. Use only a prepared checkpoint."""
from pathlib import Path
import sys
import json
import codecs
import os
import re
import subprocess
import threading


def load_builtin(weights,language='auto'):
    import _pywhispercpp as pw
    from pywhispercpp.model import Model
    path=Path(weights).resolve(strict=True)
    if not path.is_file():
        raise ValueError('缺少内置 Whisper 模型。')
    model=Model(str(path),context_params={'use_gpu':False},n_threads=min(6,os.cpu_count() or 2),
                 params_sampling_strategy=1,beam_search={'beam_size':3,'patience':-1.0},
                 language='auto',no_context=True,print_progress=False,temperature_inc=0.0)
    # Match OpenAI Whisper's multilingual vocabulary layout.
    model.num_languages=pw.whisper_model_n_vocab(model._ctx)-51766
    require_language(model,language)
    return model


def pcm_command(audio,start=None,duration=None):
    args=['ffmpeg','-nostdin','-v','error']
    if start is not None:
        args+=['-ss',str(start/1000)]
    args+=['-i',audio]
    if duration is not None:
        args+=['-t',str(duration/1000)]
    return args+['-map','0:a:0','-vn','-ac','1','-ar','16000','-f','f32le','pipe:1']


def decode_tokens(tokens):
    # A Chinese character can span multiple BPE tokens.
    decoder=codecs.getincrementaldecoder('utf-8')('replace')
    start=None
    for a,b,data in tokens:
        if start is None:
            start=a
        text=decoder.decode(data)
        if text:
            if text.strip() and b>start:
                yield [start,b,text]
            start=b if decoder.getstate()[0] else None


def token_rows(ctx,index,offset,limit):
    import _pywhispercpp as pw
    eot=pw.whisper_token_eot(ctx)
    for i in range(pw.whisper_full_n_tokens(ctx,index)):
        token=pw.whisper_full_get_token_data(ctx,index,i)
        if token.id<eot and token.t0>=0:
            yield offset+10*token.t0,min(limit,offset+10*token.t1),pw.whisper_token_to_bytes(ctx,token.id)


def builtin_rows(model,samples,offset,*,words=False,excerpt=False,language='auto'):
    limit=offset+len(samples)//16
    segments=model.transcribe(samples,extract_probability=excerpt,token_timestamps=words,
                              language=language,translate=False,initial_prompt='')
    for i,seg in enumerate(segments):
        a,b=offset+seg.t0*10,min(limit,offset+seg.t1*10)
        text=seg.text.strip()
        if a>=b or not text or re.search(r'(.{1,16})\1{7,}',text):
            continue
        if excerpt and not seg.probability>=.33:
            continue
        if words:
            yield from decode_tokens(token_rows(model._ctx,i,offset,limit))
        else:
            yield [a,b,text[:120] if excerpt else text]


def stamp(ms):
    seconds,ms=divmod(ms,1000)
    minutes,seconds=divmod(seconds,60)
    hours,minutes=divmod(minutes,60)
    return f'{hours:02}:{minutes:02}:{seconds:02},{ms:03}'


def srt_rows(audio,model,builtin,device,language,span):
    """Detect the language afresh during a mixed-language stream. Keep recording time."""
    import numpy as np
    start,end=span or (0,None)
    if end is not None and not 0<=start<end:
        raise ValueError('转写区间不正确。')
    offset=start
    with subprocess.Popen(pcm_command(audio,start,end-start if end is not None else None),
                          stdout=subprocess.PIPE,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
        while data:=proc.stdout.read(60*16000*4):
            print(f'PROGRESS Whisper · {device} · {stamp(offset)}',flush=True)
            samples=np.frombuffer(data,'<f4').copy()
            limit=offset+len(samples)//16
            if end is not None:
                limit=min(end,limit)
            if builtin:
                rows=builtin_rows(model,samples,offset,language=language)
            else:
                result=model.transcribe(samples,task='transcribe',verbose=None,temperature=0,
                    language=None if language=='auto' else language,
                    condition_on_previous_text=False,fp16=device=='cuda')
                rows=((offset+round(s['start']*1000),offset+round(s['end']*1000),s['text'].strip())
                      for s in result['segments'])
            for a,b,text in rows:
                if offset<=a<min(limit,b) and text and not re.search(r'(.{1,16})\1{7,}',text):
                    yield a,min(limit,b),text
            offset=limit
        if proc.wait():
            raise ValueError('无法读取录播音轨。')


def write_srt(output,rows):
    rows=list(rows)
    if not rows:
        raise ValueError('没有可用字幕。')
    with output.open('x',encoding='utf8') as stream:
        for i,(a,b,text) in enumerate(rows,1):
            stream.write(f'{i}\n{stamp(a)} --> {stamp(b)}\n{text}\n\n')


def builtin_full(audio,weights,output,language='auto',span=None):
    import numpy as np
    model=load_builtin(weights,language)
    if output.suffix=='.srt':
        return write_srt(output,srt_rows(audio,model,True,'CPU',language,span))
    rows=[]
    offset=0
    # Keep memory bounded on multi-hour recordings. Decode the audio stream only once.
    with subprocess.Popen(pcm_command(audio),stdout=subprocess.PIPE,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
        while data:=proc.stdout.read(300*16000*4):
            print(f'PROGRESS Whisper · CPU · {stamp(offset)}',flush=True)
            samples=np.frombuffer(data,'<f4').copy()
            rows.extend(builtin_rows(model,samples,offset,words=True,language=language))
            offset+=len(samples)//16
        if proc.wait():
            raise ValueError('无法读取录播音轨。')
    output.write_text(json.dumps(rows,ensure_ascii=False),encoding='utf8')



def run(audio, weights, output, language='auto', span=None):
    if Path(weights).suffix=='.bin':
        return builtin_full(audio,weights,output,language,span)
    import torch
    import whisper
    path = Path(weights).resolve(strict=True)
    srt = output.suffix == ".srt"
    for device in (["cuda","cpu"] if torch.cuda.is_available() else ["cpu"]):
        try:
            print(f"PROGRESS Whisper · {device}", flush=True)
            model = whisper.load_model(str(path), device=device)
            require_language(model,language)
            if srt:
                return write_srt(output,srt_rows(audio,model,False,device,language,span))
            result = model.transcribe(audio,task="transcribe",verbose=None,word_timestamps=not srt,
                                      language=None if language=='auto' else language,
                                      temperature=0,condition_on_previous_text=False,fp16=device=="cuda")
            break
        except RuntimeError:
            if device == "cpu":
                raise
    segments = result["segments"]
    words=[[round(w["start"]*1000),round(w["end"]*1000),w["word"]]
           for segment in segments for w in segment.get("words",[])
           if w["end"]>w["start"] and w["word"].strip()]
    output.write_text(json.dumps(words,ensure_ascii=False),encoding="utf8")


def require_language(model,language):
    if language=='yue' and getattr(model,'num_languages',0)<100:
        raise ValueError('当前模型缺少粤语标记，请使用 Whisper large-v3 或 Turbo。')


def excerpt_rows(decode,samples,start,language,supports_yue):
    """Re-decode sparse Chinese evidence once in shorter windows. Never pool both passes."""
    def score(lines):
        return len({text for _,_,text in lines if len(text)>=4})
    rows,detected=decode(samples,start,language)
    if (not supports_yue or len(samples)<16000*16 or score(rows)>=2
            or language!='yue' and detected not in ('zh','yue')):
        return rows
    print('PROGRESS 中文实唱线索不足，分两段用粤语补转…',flush=True)
    mid=len(samples)//32
    left,_=decode(samples[:mid*16],start,'yue')
    right,_=decode(samples[mid*16:],start+mid,'yue')
    retry=left+right
    return retry if score(retry)>score(rows) else rows


def excerpts(audio,weights,manifest,output,language='auto'):
    """Load the checkpoint once. Decode only the requested recording windows."""
    import numpy as np
    jobs=json.loads(Path(manifest).read_text('utf8'))
    builtin=Path(weights).suffix=='.bin'
    if builtin:
        print('PROGRESS 内置 Whisper · CPU',flush=True)
        import _pywhispercpp as pw
        model=load_builtin(weights,language)
    else:
        import torch
        import whisper
        device='cuda' if torch.cuda.is_available() else 'cpu'
        print(f'PROGRESS Whisper 片段转写 · {device}',flush=True)
        model=whisper.load_model(str(Path(weights).resolve(strict=True)),device=device)
        require_language(model,language)
    if isinstance(jobs,dict) and jobs.get('mode')=='vocal-clock':
        # One model load for all windows. Use only the central region of each
        # decode so that padding cannot duplicate adjacent lyric fragments.
        data=subprocess.check_output(pcm_command(audio),timeout=60,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        pcm=np.frombuffer(data,'<f4').copy()
        parts=jobs['parts']
        results=[]
        for i,(left,right) in enumerate(parts,1):
            if not 0<=left<right<=min(left+16000,len(pcm)//16+1):
                raise ValueError('人声复核区间异常')
            print(f'PROGRESS 人声分段复核 · {i}/{len(parts)}',flush=True)
            a,b=max(0,left-1500),min(len(pcm)//16,right+1500)
            samples=pcm[a*16:b*16]
            if builtin:
                words=list(builtin_rows(model,samples,a,words=True))
                lang=pw.whisper_lang_str(pw.whisper_full_lang_id(model._ctx))
            else:
                r=model.transcribe(samples,verbose=None,temperature=0,word_timestamps=True,
                                   condition_on_previous_text=False,fp16=device=='cuda')
                words=[(a+round(w['start']*1000),a+round(w['end']*1000),w['word'])
                       for seg in r['segments'] for w in seg.get('words',[])]
                lang=r.get('language','')
            results.append([lang,[[x,y,z] for x,y,z in words if left-400<=x<right-400
                                 and x<y<=min(b,x+3000) and z.strip()]])
        output.write_text(json.dumps(results,ensure_ascii=False),encoding='utf8')
        return
    def decode(samples,a,lang):
        nonlocal device,model
        if builtin:
            rows=list(builtin_rows(model,samples,a,excerpt=True,language=lang))
            return rows,pw.whisper_lang_str(pw.whisper_full_lang_id(model._ctx))
        kwargs=dict(verbose=None,temperature=0,language=None if lang=='auto' else lang,
                    condition_on_previous_text=False)
        try:
            transcription=model.transcribe(samples,**kwargs,fp16=device=='cuda')
        except RuntimeError:
            if device=='cpu':
                raise
            device='cpu'
            model=model.cpu().float()
            transcription=model.transcribe(samples,**kwargs,fp16=False)
        rows=[]
        limit=a+len(samples)//16
        for seg in transcription['segments']:
            x,y=a+round(seg['start']*1000),min(limit,a+round(seg['end']*1000))
            text=seg['text'].strip()
            if (a<=x<y and seg.get('no_speech_prob',0)<.65 and seg.get('avg_logprob',0)>-1.1
                    and text and not re.search(r'(.{1,16})\1{7,}',text)):
                rows.append([x,y,text[:120]])
        return rows,transcription['language']
    result=[]
    for i,(a,b) in enumerate(jobs,1):
        if not 0<=a<b<=a+24000:
            raise ValueError('转写片段超出范围')
        print(f'PROGRESS Whisper 正在转写识曲片段 {i}/{len(jobs)}',flush=True)
        data=subprocess.check_output(pcm_command(audio,a,b-a),
            timeout=40,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        samples=np.frombuffer(data,'<f4').copy()
        if len(samples)<80000:
            result.append([])
            continue
        rows=excerpt_rows(decode,samples[:(b-a)*16],a,language,getattr(model,'num_languages',0)>=100)
        result.append(rows[:24])
    output.write_text(json.dumps(result,ensure_ascii=False),encoding='utf8')


def full_with_progress(audio, weights, output, interval=2, *, language='auto',span=None):
    # Long transcriptions may emit no output until the whole recording is done.
    # Keep the desktop's cancellation check active even during a silent decode.
    finished = threading.Event()
    def tick():
        elapsed = 0
        while not finished.wait(interval):
            elapsed += interval
            print(f"PROGRESS Whisper 正在本机转写 · {int(elapsed)} 秒", flush=True)
    timer = threading.Thread(target=tick, daemon=True)
    timer.start()
    try:
        run(audio, weights, output, language, span)
    finally:
        finished.set()
        timer.join()


if __name__ == "__main__":
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--yue',action='store_true')
    parser.add_argument('--span',nargs=2,type=int)
    parser.add_argument('audio')
    parser.add_argument('weights')
    parser.add_argument('manifest',nargs='?')
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    language='yue' if args.yue else 'auto'
    if args.manifest:
        excerpts(args.audio,args.weights,args.manifest,args.output,language)
    else:
        full_with_progress(args.audio,args.weights,args.output,language=language,span=args.span)
