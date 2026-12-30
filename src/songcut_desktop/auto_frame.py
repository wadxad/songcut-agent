"""Find a single stable recording crop on CPU. No frames leave the machine."""
from pathlib import Path
from statistics import median
import subprocess


def detectors():
    import cv2 as cv
    # Read in memory so installations in Unicode paths work on Windows.
    result=[]
    for path in (Path(__file__).parent/'assets/lbpcascade_animeface.xml',
                 Path(cv.data.haarcascades)/'haarcascade_frontalface_default.xml'):
        if not path.is_file():continue
        storage=cv.FileStorage(path.read_text(encoding='utf8'),cv.FILE_STORAGE_READ|cv.FILE_STORAGE_MEMORY)
        try:
            model=cv.CascadeClassifier()
            if model.read(storage.getFirstTopLevelNode()):result.append(model)
        finally:
            storage.release()
    return result


def locate(frame,model):
    import cv2 as cv
    gray=cv.cvtColor(cv.resize(frame,(768,432),interpolation=cv.INTER_AREA),cv.COLOR_BGR2GRAY)
    faces,weights=model.detectMultiScale2(cv.equalizeHist(gray),scaleFactor=1.06,
                                         minNeighbors=4,minSize=(48,48))
    return [((x+w/2)/768,(y+h/2)/432,w/768,float(n))
            for (x,y,w,h),n in zip(faces,weights)]


def stable_box(frames):
    """One vote per frame. Discard isolated false detections and competing subjects."""
    tracks=[]
    for frame in frames:
        for x,y,size,_ in frame:
            track=[]
            for others in frames:
                near=[face for face in others if abs(face[0]-x)<max(.06,.38*size)
                      and abs(face[1]-y)<.19 and .65*size<face[2]<1.55*size]
                if near:track.append(max(near,key=lambda face:face[3]))
            if len(track)>=max(3,len(frames)*.55):
                tracks.append((len(track)*median(v[2] for v in track),track))
    if not tracks:return
    score,track=max(tracks,key=lambda pair:pair[0])
    cx,cy,size=[median(v[k] for v in track) for k in range(3)]
    if any(s>=score*.8 and abs(median(v[0] for v in other)-cx)>max(.12,size*.65)
           for s,other in tracks):return
    # Keep ears and hair in the frame, leaving room below the chin while avoiding
    # common bottom banners. Preserve the face centre rather than stretching pixels.
    half=max(.17,.81*size,max(abs(x-cx)+.6*w for x,y,w,_ in track))
    half=min(half,.48)
    left=max(0,min(1-2*half,cx-half))
    top=max(0,cy-size*1.85)
    bottom=min(1,max(top+.52,cy+size*1.06))
    return [round(float(v),5) for v in (left,top,left+2*half,bottom)]


def scope(t):
    return [t['identity'],t['start'],t['end']]


def avoid_banner(frames,box):
    """Trim persistent text at the bottom only when it lies below the face."""
    import cv2 as cv
    import numpy as np
    l,top,r,bottom=box
    h,w=frames[0].shape[:2]
    y=int(h*max(.66,bottom-.14))
    end=int(h*bottom)
    if end-y<24:return box
    edges=[cv.Canny(cv.cvtColor(f[y:end,int(w*l):int(w*r)],cv.COLOR_BGR2GRAY),100,180)>0
           for f in frames]
    stable=np.mean(edges,axis=0)>=.8
    # A clipped streamer banner usually crosses one side of the frame.
    bands=np.maximum.reduce([part.mean(axis=1) for part in np.array_split(stable,3,axis=1)])
    hits=np.flatnonzero(np.convolve(bands,np.ones(12)/12,'valid')>.055)
    if len(hits) and hits[0]>4:
        return [l,top,r,round(float(y+hits[0]-8)/h,5)]
    return box


def choose(t,report,*,force=False):
    import cv2 as cv
    from . import stage
    if stage.method(t)!=stage.BOX:return
    if not force and t.get('frame_box'):
        if not t.get('frame_auto') or t['frame_auto']==scope(t):return
    frames=[]
    for i,f in enumerate((.01,.12,.28,.46,.62,.81,.95),1):
        report(f'本机 AI 正在定位人物 · {i}/7')
        try:
            frame,_,_=stage.framing_preview(t,t['start']+round((t['end']-t['start'])*f),background=False)
            frames.append(frame)
        except (OSError,subprocess.SubprocessError):continue
        except ValueError as exc:
            if '读取录播画面失败' not in str(exc):raise
    if len(frames)<4:return
    try:
        for model in detectors():
            box=stable_box([locate(frame,model) for frame in frames])
            if box:return avoid_banner(frames,box)
    except (cv.error,OSError):
        return
