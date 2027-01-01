"""本机常规歌切。只取现场人物的像素，按字幕时间控制构图。"""
from datetime import datetime
from pathlib import Path
import subprocess
import time
from contextlib import ExitStack
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from math import ceil, floor
from . import video_encoder
from . import highlight
import shutil
from . import core as c
from . import scenes
from . import sound
from . import songbook

CLOSEUP='白边 · 特写右侧直播间'
CENTER='白边 · 居中人物'
RIGHT='白边 · 右侧人物'
LEFT='白边 · 左侧人物'
GREEN='绿幕'
BLUE='蓝幕'
KEYS=[CENTER,RIGHT,LEFT,CLOSEUP,GREEN,BLUE]
BOX='框选人物'
MIN_BOX=.06


def profile(t):
    return t.get('matte') or CENTER


def method(t):
    key=profile(t)
    if t['video_mode']!=c.STAGE:return key
    return t.get('stage_method') or (key if key in (GREEN,BLUE) else BOX)


def default_box(t):
    # Fractions of the same padded 16:9 recording used by both encoders.
    return {RIGHT:[.50,0,.94,.88],LEFT:[.06,0,.50,.88],
            CLOSEUP:[.43,0,.82,.745]}.get(profile(t),[.28,0,.72,.88])


def frame_box(t):
    box=t.get('frame_box')
    if box is None:return default_box(t)
    if isinstance(box,(list,tuple)) and len(box)==4 and all(isinstance(v,(int,float)) and 0<=v<=1 for v in box):
        x,y,r,b=box
        if r-x>=MIN_BOX-1e-8 and b-y>=MIN_BOX-1e-8:return list(box)
    raise ValueError('人物框无效，请点「调整取景」重新框选。')


def remember_framing(t,path):
    if method(t)!=BOX:return
    import json
    from . import auto_frame
    try:
        meta=json.loads((Path(path).parent/'工程'/'合成参数.json').read_text(encoding='utf8'))
        if meta.get('auto_frame')==auto_frame.scope(t) and meta.get('frame_box'):
            t.update(frame_box=frame_box(meta),frame_auto=meta['auto_frame'],stage_method=BOX)
            return
    except (ValueError,OSError):pass
    t.update(frame_box=frame_box(t),stage_method=BOX)


def guide(t):
    if songbook.recording_only(t):
        return '录播直出 · 只按切点截取原画原声，不加字幕或前置，不精修、不去插话。'
    if songbook.uncaptioned(t):
        return '歌词未可靠对齐，保留当前画面，不叠加歌词。'
    if t['video_mode']==c.STAGE and method(t)!=BOX:
        return '按「'+method(t)+'」分离人物并换背景，底部加歌词。若无法分离，请改选「框选人物」。'
    return c.video_guide(t['artist'],t['video_mode'])


def box_pixels(box,w,h):
    l,t,r,b=box
    return ceil(l*w),ceil(t*h),floor(r*w),floor(b*h)


def compose_box(frame,bg,key=None,level=0,shade=None,portrait=False,*,box,captions=True,inplace=False):
    """Clip inward at each edge. The source window never follows the background zoom."""
    import cv2 as cv
    fh,fw=frame.shape[:2]
    l,t,r,b=box_pixels(box,fw,fh)
    crop=frame[t:b,l:r]
    ch,cw=crop.shape[:2]
    h,w=bg.shape[:2]
    top,bottom=((.055,.77) if h>w else (.036,.84)) if captions else (.075,.925)
    scale=min((.92 if captions or h>w else .68)*w/cw,(bottom-top)*h/ch)
    sw,sh=round(cw*scale),round(ch*scale)
    x,y=(w-sw)//2,round(((top+bottom)*h-sh)/2)
    edge=max(1,round(min(w,h)*.003))
    out=bg if inplace else bg.copy()
    # The resize below covers the interior. Only paint the four exposed edges.
    color=(225,240,251)
    out[y-edge:y,x-edge:x+sw+edge]=color
    out[y+sh:y+sh+edge,x-edge:x+sw+edge]=color
    out[y:y+sh,x-edge:x]=color
    out[y:y+sh,x+sw:x+sw+edge]=color
    cv.resize(crop,(sw,sh),dst=out[y:y+sh,x:x+sw],interpolation=cv.INTER_AREA if scale<1 else cv.INTER_LINEAR)
    return out


def recording_scale(w,h):
    return f'scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2'


def read_background(path,w,h):
    import numpy as np
    with c.Image.open(path) as im:
        return np.array(c.ImageOps.fit(c.ImageOps.exif_transpose(im).convert('RGB'),(w,h)))[:,:,::-1].copy()


def framing_preview(t,position,*,background=True):
    import numpy as np
    if c.stamp(t['source'])!=t['identity']:raise ValueError('录播已改变，请重新导入。')
    pos=max(t['start'],min(position,t['end']-150))
    args=['ffmpeg','-v','error','-nostdin','-ss',f'{pos/1000:.3f}','-i',t['source'],
          '-an','-frames:v','1','-vf',recording_scale(1280,720),'-pix_fmt','bgr24','-f','rawvideo','pipe:1']
    data=subprocess.run(args,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW,timeout=30)
    if data.returncode or len(data.stdout)!=1280*720*3:
        raise ValueError('读取录播画面失败。请检查源文件，或在进度条上换个位置再试。')
    w,h=(360,640) if t.get('portrait') else (640,360)
    bg=read_background(scene(t),w,h) if background and Path(scene(t)).is_file() else None
    return np.frombuffer(data.stdout,dtype='uint8').reshape(720,1280,3),bg,pos


def scene(t):
    return t.get('stage_scene') or t.get('background','')


def lyrics(t):
    if not t.get('subtitle'):return []
    offset=t.get('lyric_offset',0)
    length=t['end']-t['start']
    return [[max(0,a+offset),min(length,b+offset),s] for a,b,s in c.subtitles(t['subtitle'])
            if b+offset>0 and a+offset<length]


def sample_at(t, position):
    length=t['end']-t['start']
    pos=position-t['start']
    if not 0<pos<length:
        if t['video_mode']==c.LIVE and not t['burn']:return 0
        pos=next((max(0,a-600) for a,b,_ in lyrics(t) if 500<b-a<15000),0)
    return min(pos,max(0,length-8000))


def write_lyrics(work,rows,t=None):
    t=t or {}
    def stamp(ms):
        return c.clock(ms).replace('.',',')
    def time(ms):
        return c.clock(ms)[1:-1]
    def escape(s):
        return s.replace('\\','＼').replace('{','｛').replace('}','｝').strip()
    srt=[]
    ass=['''[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes
[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Song,Microsoft YaHei,57,&H00EDFAFF,&H00FFFFFF,&H001E1224,&H70221522,-1,0,0,0,100,100,2,0,1,3,2,2,110,110,76,1
[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text''']
    style=t.get('lyric_style','清晰白')
    font,color={'暖金宋体':('SimSun','&H0099DFFF'),'青碧楷体':('KaiTi','&H00D3FFAD')}.get(style,('Microsoft YaHei','&H00EDFAFF'))
    portrait=t.get('portrait')
    ass[0]=ass[0].replace('Microsoft YaHei',font).replace('&H00EDFAFF',color)
    if portrait:
        ass[0]=ass[0].replace('X: 1920','X: 1080').replace('Y: 1080','Y: 1920').replace('110,110,76','58,58,280')
    for a,b,line in rows:
        if b-a<20:continue
        srt.append(f'{len(srt)+1}\n{stamp(a)} --> {stamp(b)}\n{line}')
        parts=[escape(s) for s in line.splitlines() if s.strip()]
        if not parts:continue
        fade=min(160,(b-a)//4)
        width=sum(1 if ord(x)>255 else .56 for x in parts[0])
        size=max(35,min(57,int((890 if portrait else 1600)/max(1,width))))
        main=parts[0]
        if style!='清晰白' and width<=(12 if portrait else 21):
            main=r'{\fnMicrosoft YaHei\fs23}◆  {\fn%s\fs%d}'%(font,size)+main+r'{\fnMicrosoft YaHei\fs23}  ◆'
        text=r'{\fad(%d,%d)\fs%d}'%(fade,fade,size)+main
        if len(parts)>1:
            text+=r'\N{\fs36\b0\fsp0\1c&HDAECFF&}'+' '.join(parts[1:])
        ass.append(f'Dialogue: 0,{time(a)},{time(b)},Song,,0,0,0,,{text}')
    (work/'lyrics.srt').write_text('\n\n'.join(srt),encoding='utf-8')
    (work/'lyrics.ass').write_text('\n'.join(ass)+'\n',encoding='utf-8-sig')


def matte(frame,key):
    import cv2 as cv
    import numpy as np
    f=cv.resize(frame,(800,450),interpolation=cv.INTER_AREA)
    b,g,r=cv.split(f)
    if key in (GREEN,BLUE):
        dominant,other=(g,b) if key==GREEN else (b,g)
        delta=cv.subtract(dominant,cv.max(other,r))
        mask=np.clip((46.-delta.astype(np.float32))*8,0,255).astype('uint8')
    else:
        closeup=key==CLOSEUP
        center={CENTER:400,RIGHT:536,LEFT:264,CLOSEUP:496}[key]
        kernel=np.ones((3,3),np.uint8)
        if closeup:
            # The pink studio has a pale yellow wall, white rim and a fixed lower banner.
            wall=cv.inRange(cv.subtract(g,b),15,255)&cv.inRange(g,161,255)
            wall[:,365:635]=0
            shape=cv.inRange(g,0,214)&~wall
            shape[:200,:285]&=cv.inRange(g[:200,:285],0,186)
            shape[:,:138]=0
            shape[338:,:350]=0
            shape[:,center-94:center+94]=255
        else:
            rim=cv.inRange(f,(209,209,209),(255,255,255))
            shape=~cv.morphologyEx(rim,cv.MORPH_CLOSE,kernel)
        def connected(plane):
            seed=(center,188)
            if not plane[seed[1],seed[0]]:raise ValueError('中心没有检测到人物，请换人物位置或抠像方式。')
            cv.floodFill(plane,None,seed,128)
            component=cv.inRange(plane,128,128)
            for y in [0,-1]:
                xs=np.flatnonzero(component[y])
                if len(xs):component[y,xs[0]:xs[-1]]=255
            contours,_=cv.findContours(component,cv.RETR_EXTERNAL,cv.CHAIN_APPROX_SIMPLE)
            cv.drawContours(component,contours,-1,255,-1)
            return component
        mask=connected(cv.erode(shape,kernel,iterations=2))
        mask=connected(cv.dilate(mask,np.ones((7,7),np.uint8))&shape)
        if closeup:
            holes=cv.dilate(cv.morphologyEx(wall,cv.MORPH_OPEN,kernel),np.ones((11,11),np.uint8))
            mask[(holes>0)&((g>225)|(wall>0))]=0
            mask[330:,:344]=0
    if not .035<cv.countNonZero(mask)/mask.size<.93:
        raise ValueError('未能分离直播人物和背景。请检查人物位置、白边或幕布颜色，换一种抠像方式再试。')
    return cv.GaussianBlur(mask,(5,5),1.1)


def composite(frame,bg,key,level,shade,portrait=False):
    import cv2 as cv
    import numpy as np
    h,w=frame.shape[:2]
    alpha=matte(frame,key)
    if portrait:
        ph,pw=bg.shape[:2]
        height=round(ph*(.91+.06*level))
        width=round(height*w/h)
        center=.616 if key==CLOSEUP else .66 if key==RIGHT else .33 if key==LEFT else .5
        left=max(0,min(width-pw,round(center*width-pw/2)))
        matrix=np.float32([[width/w,0,-left],[0,height/h,0]])
        fg=cv.warpAffine(frame,matrix,(pw,height))
        mask=cv.warpAffine(alpha,np.float32([[width/800,0,-left],[0,height/450,0]]),(pw,height)).astype('float32')/255
        limit=.755 if key==CLOSEUP else 1
        fade=np.clip((limit-np.arange(height,dtype='float32')/height)/.16,0,1)
        mask*=(fade*fade*(3-2*fade))[:,None]
        out=bg.copy()
        cv.blendLinear(fg,out[:height],mask,1-mask,dst=out[:height])
        return out
    if key==CLOSEUP:
        # Keep cropped head and right boundary anchored outside the canvas.
        zoom=1.00+.085*level
        dx=w*(.082-.04*level)
        dy=-.025*h
    else:
        zoom=1+.06*level
        dx=dy=0
    crop_w,crop_h=round(w/zoom),round(h/zoom)
    x=max(0,round((w-crop_w)*.55-dx/zoom))
    y=max(0,round((h-crop_h)*.42-dy/zoom))
    span=min(w-x,crop_w)
    nx=max(0,round(dx-(w-crop_w)*.55*zoom))
    size=(w-nx,h)
    fg=cv.resize(frame[y:y+crop_h,x:x+span],size)
    mask=cv.resize(alpha,(w,h))[y:y+crop_h,x:x+span]
    mask=cv.resize(mask,size).astype('float32')/255
    if key==CLOSEUP:
        sy=(y+np.arange(h,dtype='float32')*crop_h/h)/h
        fade=np.clip((.757-sy)/.13,0,1)
        mask*=(fade*fade*(3-2*fade))[:,None]
    out=bg.copy()
    cv.blendLinear(fg,out[:,nx:],mask,1-mask,dst=out[:,nx:])
    return out if shade is None else cv.multiply(out,shade,dtype=cv.CV_8U)


def needs_lyrics(t):
    return (t['video_mode']!=c.LIVE or t['burn']) and not songbook.uncaptioned(t)


def validate(t,*,check_lyrics=True):
    if not t.get('artist'):raise ValueError('请先选择演唱者。')
    if t['video_mode']==c.STAGE and not Path(scene(t)).is_file():raise ValueError('请先选择正片背景。')
    if method(t)==BOX:frame_box(t)
    scenes.validate(t)
    sound.intervals(t)
    if check_lyrics and needs_lyrics(t):
        if not t.get('subtitle') or not Path(t['subtitle']).is_file():
            raise ValueError('请先自动对词。录播转写仅供校对。')
        if t.get('lyric_key'):
            from . import songbook
            if t['lyric_key'][3:]!=songbook.signature(t)[3:] or t.get('lyric_stamp')!=c.stamp(t['subtitle']):
                raise ValueError('歌曲信息或字幕文件有变，请点「自动对词」重新校准。')
        if t.get('transcript') and Path(t['subtitle']).resolve()==Path(t['transcript']).resolve():
            raise ValueError('这是整场录播转写，请先找歌词或校对后另存单曲字幕。')


def render(t,cfg,progress,preview=None,*,reframe=False,avoid_intro=()):
    if t['video_mode']==c.LIVE:
        # Also cover old projects and batch jobs submitted without the editor.
        t=dict(t,intro_enabled=False,intro_range=None)
    if songbook.recording_only(t):
        # Bypass the entire processing chain, including separation and cached mixes.
        validate(t)
        cut=dict(t,transcript='')
        if preview is not None:
            length=t['end']-t['start']
            cut['start']+=max(0,min(preview,length-8000))
            cut['end']=min(t['end'],cut['start']+8000)
        progress('按切点截取录播原画和原声…')
        return c.export_cut(cut,cfg,progress,sample=preview is not None,original_rate=True)
    from . import speech_edit
    try:
        import cv2 as cv
        import numpy as np
    except ImportError:
        raise ValueError('缺少 OpenCV，请运行「Songcut.cmd」后重启。') from None
    validate(t)
    a,b=t['start'],t['end']
    if not 0<=a<b<=t['duration'] or b-a<500:raise ValueError('请核对切点，片段须长于半秒。')
    if c.stamp(t['source'])!=t['identity']:raise ValueError('录播已改变，请重新导入。')
    if method(t)==BOX:
        from . import auto_frame
        found=auto_frame.choose(t,progress,force=reframe)
        if found:
            t=dict(t,frame_box=found,frame_auto=auto_frame.scope(t))
        elif reframe:
            raise ValueError('多帧未能稳定定位同一人物，已保留原取景和小样。')
        elif not t.get('frame_box') or t.get('frame_auto') and t['frame_auto']!=auto_frame.scope(t):
            progress('人物位置不确定，使用宽取景保留上下文。')
            t=dict(t,frame_box=[0,0,1,1],frame_auto=auto_frame.scope(t))
    burn=needs_lyrics(t)
    rows=lyrics(t) if burn else []
    if burn and not rows:raise ValueError('没有可用歌词，请检查字幕。')
    if burn and not any(y-x>=20 and s.strip() for x,y,s in rows):raise ValueError('没有有效字幕。')
    protected=rows
    if not burn and t.get('subtitle'):
        try:
            protected=lyrics(t)
        except (ValueError,OSError):
            protected=[(0,b-a,'字幕不可用')]
    t,repair=speech_edit.automatic(t,cfg,progress,protected)
    if (preview is None and t['video_mode']==c.LIVE and not t['burn'] and not t.get('portrait')
            and not repair and not t.get('speech') and sound.choice(t)==sound.RAW):
        return c.export_cut(t,cfg,progress)
    sample=preview is not None
    offset=0 if t.get('intro_enabled') else (preview or 0)
    body=min(5000 if t.get('intro_enabled') else 8000,b-a-offset) if sample else b-a
    name=c.safe_name(c.clip_name(t))
    folder=Path(cfg['output']).resolve()/c.safe_name(t['artist'])/name
    if sample:folder=folder/'预览'
    folder=folder/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    work=folder/'工程'
    work.mkdir(parents=True)
    bg=None
    fw,fh=(1280,720) if sample else (1920,1080)
    w,h=(fh,fw) if t.get('portrait') else (fw,fh)
    if t['video_mode'] in (c.STAGE,c.OP) and Path(scene(t)).is_file():
        image=work/('正片背景'+Path(scene(t)).suffix)
        shutil.copyfile(scene(t),image)
        bg=read_background(image,w,h)
    track,env,attack=sound.arrange(t,work,progress,sample)
    intro=highlight.choose(t,rows,env,attack,cuts=avoid_intro,track=track,report=progress)
    lead=intro.length if intro else 0
    duration=body+lead
    visible=highlight.captions(rows,offset,body,intro)
    if repair:
        (work/'自动去插话.json').write_text(c.encode(dict(repair,start=a,offset=offset,body=body)),encoding='utf8')
    write_lyrics(work,visible,t)
    if intro:
        progress('精彩前置 · '+c.clock(intro.start)+' 至 '+c.clock(intro.end)+' · '+intro.reason)
        (work/'精彩前置.json').write_text(c.encode(intro.info()),encoding='utf8')
    layout=scenes.Layout(t,work,w,h,rows,env,attack,bg)
    key=method(t)
    box=frame_box(t) if key==BOX else None
    target=folder/(name+(' - 带声小样.mp4' if sample else '.mkv'))
    temp=work/('render'+target.suffix)
    fps=30
    count=round((body+lead)*fps/1000)
    seek=['-ss',f'{(a+offset)/1000:.3f}','-i',t['source']]
    common=['ffmpeg','-loglevel','error','-nostdin','-n']
    raw=['-pix_fmt','bgr24','-f','rawvideo']
    scale=f'fps={fps},'+recording_scale(fw,fh)
    # Crop after scaling, padding and BGR conversion. Odd pixel boundaries must
    # agree with the editor, even on 4:2:0 recordings and portrait canvases.
    rw,rh=fw,fh
    blend=composite
    if box and t['video_mode']==c.STAGE:
        left,top,right,bottom=box_pixels(box,fw,fh)
        rw,rh=right-left,bottom-top
        scale+=f',format=bgr24,crop={rw}:{rh}:{left}:{top}:exact=1'
        blend=partial(compose_box,box=(0,0,1,1),captions=burn,inplace=True)
    dec=[*common,*seek,'-an','-frames:v',str(count),'-vf',scale,*raw,'pipe:1']
    audio=['-c:a','aac','-b:a','192k'] if sample else ['-c:a','flac','-sample_fmt','s32']
    use_recording=t['video_mode'] not in (*scenes.MINIMUM,*scenes.LOCAL)
    direct=t['video_mode'] in (c.LIVE,c.CONCERT) and not t.get('portrait')
    vf=('ass=lyrics.ass' if burn and visible else 'null')
    audio_input=['-ss',f'{offset/1000:.3f}','-i',str(track)]
    mapping=['-map','0:v:0','-map','1:a:0','-t',f'{duration/1000:.3f}']
    lead_frames=lead*fps//1000
    if intro:
        audio_input=['-ss',f'{intro.start/1000:.3f}','-t',f'{lead/1000:.3f}','-i',str(track),'-i',str(track)]
        mapping=['-filter_complex',highlight.audio_graph(intro,body),'-map','0:v:0','-map','[sound]','-t',f'{duration/1000:.3f}']
        if use_recording:
            # Decode only the requested excerpt, then restart from the original cut.
            native=direct and not sample and not burn and sound.choice(t)==sound.RAW and not t.get('speech')
            fit='null' if native else scale
            trim=f'duration={lead/1000:.3f}' if native else f'end_frame={lead_frames}'
            fade=f',fade=t=out:st={(lead-180)/1000:.3f}:d=0.18' if direct else ''
            join=(f'[0:v:0]{fit},trim={trim},setpts=PTS-STARTPTS{fade}[first];'
                  f'[1:v:0]{fit},setpts=PTS-STARTPTS[rest];[first][rest]concat=n=2:v=1:a=0[frames]')
            inputs=['-ss',f'{(a+intro.start)/1000:.3f}','-t',f'{lead/1000+.25:.3f}','-i',t['source'],*seek]
            dec=[*common,*inputs,'-an',
                 '-filter_complex',join,'-map','[frames]','-frames:v',str(count),'-fps_mode','passthrough',*raw,'pipe:1']
    opts=dict(cwd=work,creationflags=subprocess.CREATE_NO_WINDOW)
    log_path=work/'ffmpeg.log'
    def write(codec,label):
        output=[*codec,'-pix_fmt','yuv420p',*audio,'-ar','48000',str(temp)]
        if direct:
            # Landscape original footage with subtitles requires no Python round trip.
            if intro:
                graph=join+';[frames]'+vf+'[picture];'+highlight.audio_graph(intro,body,2)
                return c.run([*common,'-progress','pipe:1',*inputs,*audio_input,'-filter_complex',graph,
                              '-map','[picture]','-map','[sound]','-fps_mode','vfr','-t',f'{duration/1000:.3f}',
                              *output],cwd=work,progress=lambda s:progress(label+' · '+s))
            return c.run([*common,'-progress','pipe:1',*seek,*audio_input,*mapping,
                          '-vf',scale+','+vf,*output],cwd=work,progress=lambda s:progress(label+' · '+s))
        enc=[*common,*raw,'-s',f'{w}x{h}','-r',str(fps),'-i','pipe:0',
             *audio_input,*mapping,'-vf',vf,*output]
        start=time.monotonic()
        last_report=-1
        with log_path.open('ab') as log,ExitStack() as stack:
            reader=None
            if use_recording:
                reader=stack.enter_context(subprocess.Popen(dec,stdout=subprocess.PIPE,stderr=log,**opts))
            writer=stack.enter_context(subprocess.Popen(enc,stdin=subprocess.PIPE,stderr=log,**opts))
            # At most one read and one write in flight. Compose in presentation
            # order and join the writer before reusing either buffer two frames later.
            pool=stack.enter_context(ThreadPoolExecutor(max_workers=2,thread_name_prefix='frames'))
            try:
                pending=None
                if reader:
                    buffers=[np.empty((rh,rw,3),dtype=np.uint8) for _ in range(2)]
                    incoming=pool.submit(reader.stdout.readinto,buffers[0])
                for i in range(count):
                    now=time.monotonic()
                    if now-last_report>=.3:
                        speed=i/fps/max(.001,now-start)
                        progress(f'{label} · {t["video_mode"]}    {i*100//count}%'+(f'    {speed:.1f} 倍速' if i else ''))
                        last_report=now
                    frame=None
                    if reader:
                        frame=buffers[i%2]
                        if incoming.result()!=frame.nbytes:
                            if i>=count-2:break
                            raise ValueError('录播解码提前结束，请核对切点及工程中的 ffmpeg.log。')
                        if i+1<count:
                            incoming=pool.submit(reader.stdout.readinto,buffers[(i+1)%2])
                    ms=(intro.start+1000*i/fps if i<lead_frames else offset+1000*(i-lead_frames)/fps)
                    try:result=layout.compose(frame,ms,blend,key)
                    except ValueError as e:raise ValueError(f'单曲 {c.clock(ms)} 处{e}') from None
                    if 0<lead_frames-i<=5:
                        result=cv.convertScaleAbs(result,alpha=(lead_frames-i)/6)
                    if pending:pending.result()
                    pending=pool.submit(writer.stdin.write,memoryview(result))
                if pending:pending.result()
                writer.stdin.close()
                if reader:
                    reader.stdout.close()
                    if reader.wait(timeout=30):raise ValueError('解码失败，请检查 '+str(log_path))
                if writer.wait(timeout=90):raise BrokenPipeError()
            except BrokenPipeError as exc:
                if label=='NVENC' and b'nvenc' in log_path.read_bytes().lower():
                    raise ValueError('NVENC 编码失败') from exc
                raise
            finally:
                for proc in (reader,writer):
                    if proc and proc.poll() is None:proc.kill()
    progress('正在制作'+t['video_mode']+'…')
    try:
        encoder=video_encoder.encode(cfg,progress,temp,write)
        progress('检查音视频解码…')
        if abs(c.probe(temp)['duration']-duration)>300:raise ValueError('成片时长不符，请检查录播时间轴。')
        from . import inspection
        inspection.verify_render(t,temp,progress)
        if c.stamp(t['source'])!=t['identity']:raise ValueError('录播已改变，请重新导入。')
        (work/'合成参数.json').write_text(c.encode(dict(source=t['source'],start=a+offset,end=a+offset+body,
            intro=intro.info() if intro else None,output_duration=duration,
            matte=key,frame_box=box,background=scene(t),subtitle=t.get('subtitle') if burn else '',lyric_origin=t.get('lyric_origin','') if burn else '',offset=t.get('lyric_offset',0),
            framing=layout.marks,auto_frame=t.get('frame_auto'),encoder=encoder,recording_video=use_recording,mode=t['video_mode'],portrait=bool(t.get('portrait')),audio=sound.choice(t))),encoding='utf-8')
        temp.rename(target)
    except BrokenPipeError as e:
        raise ValueError('编码失败，请检查 '+str(work/'ffmpeg.log')) from e
    finally:
        temp.unlink(missing_ok=True)
    return str(target)
