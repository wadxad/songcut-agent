"""Local transcription and word timestamps. Use only a prepared checkpoint."""
from pathlib import Path
import sys
import json
import codecs
import os
import re
import subprocess
import threading


def load_builtin(weights):
    from pywhispercpp.model import Model
    path=Path(weights).resolve(strict=True)
    if not path.is_file():
        raise ValueError('缺少内置 Whisper 模型。')
    return Model(str(path),context_params={'use_gpu':False},n_threads=min(6,os.cpu_count() or 2),
                 params_sampling_strategy=1,beam_search={'beam_size':3,'patience':-1.0},
                 language='auto',no_context=True,print_progress=False,temperature_inc=0.0)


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


def builtin_rows(model,samples,offset,*,words=False,excerpt=False):
    limit=offset+len(samples)//16
    segments=model.transcribe(samples,extract_probability=excerpt,token_timestamps=words,
                              initial_prompt='以下是演唱的歌曲，歌词为简体中文。' if excerpt else '')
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


def builtin_full(audio,weights,output):
    import numpy as np
    srt=output.suffix=='.srt'
    model=load_builtin(weights)
    rows=[]
    offset=0
    # Keep memory bounded on multi-hour recordings. Decode the audio stream only once.
    with subprocess.Popen(pcm_command(audio),stdout=subprocess.PIPE,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
        while data:=proc.stdout.read(300*16000*4):
            print(f'PROGRESS Whisper Medium · CPU · {stamp(offset)}',flush=True)
            samples=np.frombuffer(data,'<f4').copy()
            rows.extend(builtin_rows(model,samples,offset,words=not srt))
            offset+=len(samples)//16
        if proc.wait():
            raise ValueError('无法读取录播音轨。')
    if srt:
        if not rows:
            raise ValueError('没有可用字幕。')
        with output.open('x',encoding='utf8') as stream:
            for i,(a,b,text) in enumerate(rows,1):
                stream.write(f'{i}\n{stamp(a)} --> {stamp(b)}\n{text}\n\n')
    else:
        output.write_text(json.dumps(rows,ensure_ascii=False),encoding='utf8')



def run(audio, weights, output):
    if Path(weights).suffix=='.bin':
        return builtin_full(audio,weights,output)
    import torch
    import whisper
    path = Path(weights).resolve(strict=True)
    srt = output.suffix == ".srt"
    for device in (["cuda","cpu"] if torch.cuda.is_available() else ["cpu"]):
        try:
            print(f"PROGRESS Whisper · {device}", flush=True)
            model = whisper.load_model(str(path), device=device)
            result = model.transcribe(audio,task="transcribe",verbose=None,word_timestamps=not srt,
                                      temperature=0,condition_on_previous_text=False,fp16=device=="cuda")
            break
        except RuntimeError:
            if device == "cpu":
                raise
    segments = result["segments"]
    if srt:
        if not any(seg["text"].strip() for seg in segments):
            raise ValueError("没有可用字幕。")
        with output.open("x", encoding="utf8") as stream:
            whisper.utils.WriteSRT(str(output.parent)).write_result(result,stream)
    else:
        words=[[round(w["start"]*1000),round(w["end"]*1000),w["word"]]
               for segment in segments for w in segment.get("words",[])
               if w["end"]>w["start"] and w["word"].strip()]
        output.write_text(json.dumps(words,ensure_ascii=False),encoding="utf8")


def excerpts(audio,weights,manifest,output):
    """Load the checkpoint once. Decode only the requested recording windows."""
    import numpy as np
    jobs=json.loads(Path(manifest).read_text('utf8'))
    builtin=Path(weights).suffix=='.bin'
    if builtin:
        print('PROGRESS 内置 Whisper Medium · CPU',flush=True)
        model=load_builtin(weights)
    else:
        import torch
        import whisper
        device='cuda' if torch.cuda.is_available() else 'cpu'
        print(f'PROGRESS Whisper 片段转写 · {device}',flush=True)
        model=whisper.load_model(str(Path(weights).resolve(strict=True)),device=device)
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
        if builtin:
            result.append(list(builtin_rows(model,samples,a,excerpt=True))[:24])
            continue
        try:
            transcription=model.transcribe(samples,verbose=None,temperature=0,
                condition_on_previous_text=False,fp16=device=='cuda')
        except RuntimeError:
            if device=='cpu':
                raise
            device='cpu'
            model=model.cpu().float()
            transcription=model.transcribe(samples,verbose=None,temperature=0,
                condition_on_previous_text=False,fp16=False)
        rows=[]
        for seg in transcription['segments']:
            x,y=a+round(seg['start']*1000),min(b,a+round(seg['end']*1000))
            if x<y and seg.get('no_speech_prob',0)<.65 and seg.get('avg_logprob',0)>-1.1:
                rows.append([x,y,seg['text'].strip()[:120]])
        result.append(rows[:24])
    output.write_text(json.dumps(result,ensure_ascii=False),encoding='utf8')


def full_with_progress(audio, weights, output, interval=2):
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
        run(audio, weights, output)
    finally:
        finished.set()
        timer.join()


if __name__ == "__main__":
    if len(sys.argv)==5:
        excerpts(sys.argv[1],sys.argv[2],sys.argv[3],Path(sys.argv[4]))
    else:
        full_with_progress(sys.argv[1],sys.argv[2],Path(sys.argv[3]))
