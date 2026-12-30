"""Shot timing and local video layouts. Coordinates are independent of preview size."""
from bisect import bisect_right
from pathlib import Path
import math
import shutil
from functools import lru_cache
import cv2 as cv
import numpy as np
from PIL import Image,ImageOps,ImageFont,ImageDraw
from . import core as c

MINIMUM={c.PV:2,c.MV:3,c.OP:3,c.SINGLE:1,c.AIR:1,c.CYCLE:3}
LOCAL=(c.ACTOR,c.PLAYER,c.BACKDROP)
MOTIONS=['自动','留静','推进','拉远','向左','向右']


def boards(t):
    return t.get('boards',{}).get(t['video_mode'],[])


def validate(t):
    mode=t['video_mode']
    if mode==c.PLAYER and not Path(t.get('cover','')).is_file():
        raise ValueError('音乐播放器需要先制作封面。')
    if mode in (c.ACTOR,c.BACKDROP,*c.SCENERY) and not Path(t.get('video_material','')).is_file():
        raise ValueError('缺少本地舞台素材，请在主播管理设置素材后重新规划。')
    if mode in (c.STAGE,*MINIMUM) and t.get('foreground') and not Path(t['foreground']).is_file():
        raise ValueError('前景 PNG 已移动，请在成片设置里重新选择或清空。')
    if mode not in MINIMUM:return
    rows=boards(t)
    if len({Path(r['path']).resolve() for r in rows if r.get('path')})<MINIMUM[mode]:
        raise ValueError(f'{mode} 至少需要 {MINIMUM[mode]} 张不同的原画，请打开「分镜与原画」。')
    prev=-1
    for i,r in enumerate(rows):
        if not Path(r.get('path','')).is_file():raise ValueError(f'第 {i+1} 镜缺少原画。')
        if r.get('at') is not None:
            ms=r['at']
            if ms<=prev or ms>=t['end']-t['start'] or (i==0 and ms!=0) or (i>0 and ms==0):
                raise ValueError('首镜从零开始，后续时间须递增且在单曲内。')
            prev=ms


def timeline(t,rows,attack):
    shots=boards(t)
    length=t['end']-t['start']
    anchors={0:0,len(shots):length}
    anchors.update({i:r['at'] for i,r in enumerate(shots) if r.get('at') is not None})
    times=[0]
    beats=[i*50 for i,v in enumerate(attack) if v>.38]
    cues=[x for x,_,_ in rows]
    for i in range(1,len(shots)):
        if i in anchors:at=anchors[i]
        else:
            a=max(k for k in anchors if k<i)
            b=min(k for k in anchors if k>i)
            step=(anchors[b]-anchors[a])/(b-a)
            goal=round(anchors[a]+step*(i-a))
            near=[v for v in cues if abs(v-goal)<min(3000,step*.32)]
            at=min(near,key=lambda x:abs(x-goal),default=goal)
            near=[v for v in beats if abs(v-at)<min(260,step*.12)]
            at=min(near,key=lambda x:abs(x-at),default=at)
        times.append(at)
    if any(y-x<65 for x,y in zip(times,times[1:]+[length])):raise ValueError('相邻镜头太近，请调整时间。')
    return times+[length]


def fill(frame,w,h,zoom=1,x=.5,y=.5):
    fh,fw=frame.shape[:2]
    scale=max(w/fw,h/fh)*zoom
    cw,ch=min(fw,round(w/scale)),min(fh,round(h/scale))
    left,top=round(x*(fw-cw)),round(y*(fh-ch))
    return cv.resize(frame[top:top+ch,left:left+cw],(w,h),interpolation=cv.INTER_LINEAR)


def fit_text(draw,pos,text,max_width,size,font,color,anchor='lm'):
    while size>=9:
        face=ImageFont.truetype('C:/Windows/Fonts/'+font,size)
        if draw.textlength(text,font=face)<=max_width:break
        size-=2
    draw.text(pos,text,font=face,fill=color,anchor=anchor)


def dial(t,w,h):
    portrait=h>w
    im=Image.new('RGB',(w,h),'#361622')
    d=ImageDraw.Draw(im)
    unit=min(w,h)
    x,y,width=map(round,(w*.09,h*.52,w*.82) if portrait else (w*.565,h*.185,w*.37))
    cream='#ffedc6'
    teal='#7ce2c6'
    d.rounded_rectangle((w*.035,h*.035,w*.965,h*.965),radius=unit*.024,outline='#b37a5c',width=2)
    d.line((x,y,x+width,y),fill='#b37a5c',width=2)
    fit_text(d,(x,y+unit*.043),'FM    /    LIVE SESSION',width*.77,int(unit*.029),'msyhbd.ttc',teal)
    d.ellipse((x+width-unit*.025,y+unit*.029,x+width,y+unit*.054),fill='#ff8364')
    fit_text(d,(x,y+unit*.15),c.clip_name(t),width,int(unit*.099),'simsun.ttc',cream)
    fit_text(d,(x,y+unit*.26),c.byline(t),width,int(unit*.042),'msyh.ttc','#e8b496')
    line=int(y+unit*.36)
    for j in range(81):
        px=x+round(j/80*width)
        d.line((px,line,px,line+unit*(.038 if j%10==0 else .015)),fill=cream,width=2 if j%10==0 else 1)
    for j,v in enumerate(['88','93','98','103','108']):
        fit_text(d,(x+width*j/4,line+unit*.065),v,width*.15,int(.023*unit),'msyh.ttc',teal,'mm')
    return cv.cvtColor(np.asarray(im),cv.COLOR_RGB2BGR),(x,line,width)


class Layout:
    def __init__(self,t,work,w,h,rows,env,attack,bg):
        self.t=t
        self.has_captions=bool(rows)
        self.mode=t['video_mode']
        self.w,self.h=w,h
        self.env,self.attack,self.bg=env,attack,bg
        self.portrait=h>w
        self.front=None
        self.layer=None
        if self.mode in (*LOCAL,*c.SCENERY):
            from .local_stage import Layer
            self.layer=Layer(t,work,w,h)
        if self.mode in (c.STAGE,*MINIMUM) and t.get('foreground'):
            src=Path(t['foreground'])
            dst=work/'前景.png'
            shutil.copyfile(src,dst)
            with Image.open(dst) as im:
                layer=ImageOps.fit(im.convert('RGBA'),(round(w*1.12),round(h*1.12)))
                if layer.getchannel('A').getextrema()[0]==255:raise ValueError('前景应为有透明区域的 PNG。')
                self.front=cv.cvtColor(np.asarray(layer),cv.COLOR_RGBA2BGRA)
        self.paths=[]
        self.shots=[]
        self.load=lru_cache(maxsize=3)(self.read_image)
        if self.mode==c.RADIO:self.base,self.band=dial(t,w,h)
        if self.mode in MINIMUM:
            self.shots=boards(t)
            self.times=timeline(t,rows,attack)
            for i,shot in enumerate(self.shots):
                src=Path(shot['path'])
                dst=work/f'原画-{i+1:02}{src.suffix}'
                shutil.copyfile(src,dst)
                self.paths.append(dst)
            (work/'镜头表.json').write_text(c.encode([dict(r,start=self.times[i],end=self.times[i+1],file=self.paths[i].name)
                                                        for i,r in enumerate(self.shots)]),encoding='utf-8')
        self.marks=[0]+[r[0] for p,r in zip(rows,rows[1:]) if r[0]-p[1]>1450]
        self.marks+= [a for j,(a,_,_) in enumerate(rows) if j and j%5==0 and min(abs(a-b) for b in self.marks)>2400]
        self.marks=sorted(set(self.marks))
        # Only the subtitle band is shaded. Map each possible channel value once per
        # scanline, preserving the original float multiply and saturation rounding.
        self.shade_y=int(h*.66)
        weights=1-.56*np.clip((np.arange(self.shade_y,h,dtype='float32')/h-.66)/.31,0,1)
        self.values=np.arange(256,dtype='uint8')
        self.shade=cv.multiply(np.tile(self.values,(len(weights),1)),np.repeat(weights[:,None],256,axis=1),dtype=cv.CV_8U)

    def read_image(self,i):
        with Image.open(self.paths[i]) as im:
            im=ImageOps.exif_transpose(im)
            im.thumbnail((self.w*2,self.h*2),Image.Resampling.LANCZOS)
            mode='RGBA' if self.mode==c.OP and ('A' in im.getbands() or 'transparency' in im.info) else 'RGB'
            return cv.cvtColor(np.asarray(im.convert(mode)),cv.COLOR_RGBA2BGRA if mode=='RGBA' else cv.COLOR_RGB2BGR)

    def board(self,ms,strength):
        i=bisect_right(self.times,ms)-1
        a,b=self.times[i:i+2]
        elapsed=ms-a
        p=elapsed/(b-a)
        ease=p*p*(3-2*p)
        frame=self.load(i)
        w,h=self.w,self.h
        op=self.mode==c.OP
        if op and frame.shape[2]==4:
            if self.bg is None:raise ValueError('透明动作原画需要在分镜页指定一张底图。')
            canvas=fill(self.bg,w,h,1.06,.25+.5*ease)
            # Use actual poses, never synthesize intervening hands or faces.
            fall=math.exp(-elapsed/145)
            scale=min(w/frame.shape[1],h/frame.shape[0])*(.97-.018*fall)
            kw,kh=int(frame.shape[1]*scale),int(frame.shape[0]*scale)
            pose=cv.resize(frame,(kw,kh))
            x=(w-kw)//2+int(w*.012*fall*(-1)**i)
            y=h-kh-int(h*.02*fall)
            alpha=pose[:,:,3].astype('float32')/255
            roi=canvas[y:y+kh,x:x+kw]
            cv.blendLinear(pose[:,:,:3].copy(),roi,alpha,1-alpha,dst=roi)
            return canvas
        motion=self.shots[i].get('motion','自动')
        if motion=='自动':motion='推进' if self.mode in (c.SINGLE,*c.SCENERY) else ['留静','推进','向左','拉远','向右'][i%5]
        z={'推进':1+.095*ease,'拉远':1.095-.095*ease,'留静':1}.get(motion,1.12)
        x={'向左':.88-.76*ease,'向右':.12+.76*ease}.get(motion,.5)
        if op:z+=.04*math.exp(-elapsed/130)
        out=fill(frame,w,h,z,x,.42)
        if self.mode in (c.MV,c.CYCLE) and i and elapsed<min(480,(b-a)*.2):
            mix=elapsed/min(480,(b-a)*.2)
            prev=fill(self.load(i-1),w,h,1.03)
            out=cv.addWeighted(prev,1-mix,out,mix,0)
        return out

    def compose(self,frame,ms,composite,key):
        w,h=self.w,self.h
        k=min(len(self.env)-1,int(ms/50))
        strength=float(self.env[k])
        pulse=max(float(self.attack[k-j])*(1-j/5) for j in range(min(k+1,5)))
        j=bisect_right(self.marks,ms)-1
        level=(j%2)*.64+.36*strength
        mode=self.mode
        if mode==c.RADIO:
            out=self.base.copy()
            x,y,width=self.band
            rx,ry,rw,rh=map(round,(w*.075,h*.064,w*.85,h*.425) if self.portrait else (w*.065,h*.115,w*.45,h*.64))
            center=.64 if key.startswith('白边 · 特写') or '右侧' in key else .3 if '左侧' in key else .5
            roi=fill(frame,rw,rh,1.41+level*.12,center,.13) if '特写' in key else fill(frame,rw,rh,1.08+level*.22,center,.28)
            roi[::4]=cv.convertScaleAbs(roi[::4],alpha=.9)
            out[ry:ry+rh,rx:rx+rw]=roi
            cv.rectangle(out,(rx,ry),(rx+rw,ry+rh),(120,190,221),2)
            needle=x+round(width*ms/(self.t['end']-self.t['start']))
            cv.line(out,(needle,y-7),(needle,y+30),(100,140,255),3)
            for bar,v in enumerate(self.env[max(0,k-43):k+1]):
                v=.55*v+.45*self.attack[max(0,k-43)+bar]
                px=x+int(width*bar/44)
                bottom=int(y+min(w,h)*.175)
                cv.rectangle(out,(px,bottom-int((.009+.065*v)*min(w,h))),(px+int(width/65),bottom),(162,199,115),-1)
            return out
        if mode in (c.CONCERT,c.LIVE):
            if self.portrait:
                out=cv.GaussianBlur(cv.resize(frame,(45,80)),(15,15),6)
                out=cv.resize(cv.convertScaleAbs(out,alpha=.52),(w,h))
                fh=round(w*frame.shape[0]/frame.shape[1])
                y=round((h-fh)*.43)
                out[y:y+fh]=cv.resize(frame,(w,fh))
                return out
            return frame
        art=self.board(ms,strength) if self.shots else None
        if self.layer:art=self.layer.compose(art,ms,strength,pulse)
        elif art is None:art=fill(self.bg,w,h,1.03+.035*level,.5+.25*math.sin(ms/14000))
        if mode==c.STAGE:
            if self.portrait:
                art=composite(frame,art,key,level,None,portrait=True)
            else:art=composite(frame,art,key,level,None)
        if strength>.65:
            amount=min(1,(strength-.65)*3)
            bright=cv.convertScaleAbs(self.values,alpha=1+.04*amount,beta=3*amount+4*pulse)
            cv.LUT(art,bright,dst=art)
        if self.front is not None:
            fx=round(w*(.06+.049*math.sin(ms/9300)))
            fy=round(h*(.06+.027*math.cos(ms/6400)+.018*strength))
            layer=self.front[fy:fy+h,fx:fx+w]
            alpha=layer[:,:,3].astype('float32')/255
            cv.blendLinear(layer[:,:,:3].copy(),art,alpha,1-alpha,dst=art)
        if not self.has_captions:return art
        for line,table in zip(art[self.shade_y:],self.shade):
            cv.LUT(line,table,dst=line)
        return art
