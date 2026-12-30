"""Local-only artwork layers. Decoding, masking and static lighting run once per render."""
from pathlib import Path
import math
import shutil
import cv2 as cv
import numpy as np
from PIL import Image, ImageOps
from . import core as c


class Layer:
    def __init__(self,t,work,w,h):
        self.w,self.h=w,h
        self.mode=t['video_mode']
        player=self.mode==c.PLAYER
        source=Path(t['cover'] if player else t['video_material'])
        local=work/('唱片封面' if player else '舞台素材')
        local=local.with_suffix(source.suffix)
        shutil.copyfile(source,local)
        with Image.open(local) as source_image:
            art=ImageOps.exif_transpose(source_image).convert('RGBA')
        unit=min(w,h)
        if player or self.mode==c.BACKDROP:
            small=ImageOps.fit(art.convert('RGB'),(w//20,h//20))
            soft=cv.GaussianBlur(np.asarray(small),(15,15),6)
            self.base=cv.resize(cv.convertScaleAbs(soft[:,:,::-1],alpha=.48),(w,h))
            if not player:
                # Keep the complete artwork in view even when its aspect ratio differs.
                fit=ImageOps.contain(art.convert('RGB'),(w,h),Image.Resampling.LANCZOS)
                x,y=(w-fit.width)//2,(h-fit.height)//2
                self.base[y:y+fit.height,x:x+fit.width]=np.asarray(fit)[:,:,::-1]
                return
            d=int(unit*.59)
            disc=np.zeros((d,d,4),np.uint8)
            center=(d//2,d//2)
            cv.circle(disc,center,d//2-2,(22,21,23,255),-1,cv.LINE_AA)
            for r in range(int(d*.34),int(d*.49),5):
                cv.circle(disc,center,r,(44,41,42,255),1,cv.LINE_AA)
            label=ImageOps.fit(art,(d,d),Image.Resampling.LANCZOS)
            mask=np.zeros((d,d),np.uint8)
            cv.circle(mask,center,int(d*.33),255,-1,cv.LINE_AA)
            cv.copyTo(cv.cvtColor(np.asarray(label),cv.COLOR_RGBA2BGRA),mask,disc)
            cv.circle(disc,center,max(2,d//50),(25,24,24,255),-1,cv.LINE_AA)
            self.disc=disc
            thumb=ImageOps.contain(art.convert('RGB'),(int(w*.43),int(h*.36 if h>w else h*.48)))
            if h>w:thumb=ImageOps.contain(art.convert('RGB'),(int(w*.7),int(h*.3)))
            x=int(w*.5-thumb.width/2) if h>w else int(w*.29-thumb.width/2)
            y=int(h*(.21 if h>w else .42)-thumb.height/2)
            self.base[y:y+thumb.height,x:x+thumb.width]=np.asarray(thumb)[:,:,::-1]
            return
        bounds=art.getchannel('A').getbbox()
        if not bounds:raise ValueError('人物抠像完全透明。')
        art=ImageOps.contain(art.crop(bounds),(int(w*.84),int(h*.79)),Image.Resampling.LANCZOS)
        self.actor=cv.cvtColor(np.asarray(art),cv.COLOR_RGBA2BGRA)
        if self.mode==c.ACTOR:
            y,x=np.mgrid[0:90,0:160]
            light=np.exp(-((x-78)/52)**2-((y-34)/45)**2)
            rgb=np.array([43,31,33])+light[...,None]*[110,85,132]
            self.base=cv.resize(rgb.astype('uint8'),(w,h))

    def compose(self,art,ms,level,pulse):
        w,h=self.w,self.h
        unit=min(w,h)
        if self.mode==c.BACKDROP:
            from .scenes import fill
            return fill(self.base,w,h,1.01+.012*(1-math.cos(ms/9000)))
        if self.mode==c.PLAYER:
            art=self.base.copy()
            d=len(self.disc)
            rot=cv.getRotationMatrix2D((d/2,d/2),-ms*.018,1)
            layer=cv.warpAffine(self.disc,rot,(d,d))
            x=int(w*(.5 if h>w else .73)-d/2)
            y=int(h*(.55 if h>w else .42)-d/2)
            for j in range(51):
                energy=(.35+.65*math.sin(j*1.27+ms*.004)**2)*level
                a=int(w*(.24+j*.0104))
                b=int(h*.77)
                cv.rectangle(art,(a,b),(a+int(w*.006),b-int(unit*(.004+.074*energy))),(161,201,238),-1)
        else:
            if self.mode==c.ACTOR:
                art=cv.convertScaleAbs(self.base,alpha=.89+.13*level+.05*pulse)
                for i in range(55):
                    x=int(w*((i*.618+math.sin(ms*.0004+i)*.018)%1))
                    y=int(h*((i*.387-ms*(.000014+.000003*(i%4)))%1))
                    cv.circle(art,(x,y),max(1,int(unit*.0015)*(1+i%2)),(153,185,215),-1,cv.LINE_AA)
            layer=self.actor
            x=(w-layer.shape[1])//2
            y=int(h*(.88+.007*math.sin(ms/1500)))-len(layer)
        roi=art[y:y+len(layer),x:x+layer.shape[1]]
        alpha=layer[:,:,3].astype('float32')/255
        cv.blendLinear(layer[:,:,:3].copy(),roi,alpha,1-alpha,dst=roi)
        return art
