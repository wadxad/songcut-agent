"""主播素材目录、封面选材和本地排版。"""
from pathlib import Path
from functools import lru_cache
from datetime import datetime
import re
import hashlib
from PySide6.QtCore import Qt, QRect, QSize
from PySide6.QtGui import QImageReader, QPixmap, QPainter, QColor, QLinearGradient, QFont, QFontMetrics,QFontDatabase
from . import core as c

ART_DIR={}
PROJECTS={}


def art_dir(t,default=None):
    return Path(t['profile_pictures']) if t.get('profile_pictures') else ART_DIR.get(t['artist'],default)


def project_dir(t,default=None):
    return Path(t['profile_projects']) if t.get('profile_projects') else PROJECTS.get(t['artist'],default)


def reference(t):
    return t.get('ref','')


def find_background(t,output):
    root=project_dir(t)
    if not t['song'] or not root:return ''
    try:name=c.safe_name(t['song'])
    except ValueError:return ''
    places=[Path(output)/t['artist']/name,root/name]
    if t['folder']:places.insert(0,Path(t['folder']))
    for folder in places:
        if not folder.is_dir():continue
        for pattern in ('*背景*','制作文件/*背景*','工程/*背景*','[0-9]*/制作文件/*背景*'):
            for path in sorted(folder.glob(pattern),reverse=True):
                if path.suffix.lower() in ('.png','.jpg','.jpeg','.webp') and '封面' not in path.stem and path.is_file():
                    return str(path)
    return ''


def cutout_candidate(path):
    try:
        with c.Image.open(path) as im:
            return im.format=='PNG' and (im.mode in ('RGBA','LA') or 'transparency' in im.info)
    except OSError:return False


def thumbnail(path,size):
    reader=QImageReader(str(path))
    reader.setAutoTransform(True)
    if reader.size().isValid():reader.setScaledSize(reader.size().scaled(QSize(size,size),Qt.KeepAspectRatio))
    return QPixmap.fromImage(reader.read())


def validate_cutout(path):
    with c.Image.open(path) as im:
        if im.format!='PNG' or not (im.mode in ('RGBA','LA') or 'transparency' in im.info):
            raise ValueError('请选择带透明背景的人物 PNG，不能用带底色的整张照片。')
        lo,hi=im.convert('RGBA').getchannel('A').getextrema()
        if lo==255 or hi==0:raise ValueError('这张图没有可用的透明人物，请换一张 PNG。')


@lru_cache(maxsize=24)
def _valid_image(path,mtime,size,cutout):
    """Cache the check, never the image. Recheck when the file changes."""
    try:
        if cutout:
            validate_cutout(path)
        else:
            if size>10*1024*1024:return False
            with c.Image.open(path) as image:
                if image.format not in ('PNG','JPEG','WEBP'):return False
                image.verify()
        return True
    except (OSError,ValueError,SyntaxError,c.Image.DecompressionBombError):
        return False


def usable(path,*,cutout=False):
    if not path:return False
    try:
        info=Path(path).stat()
        return _valid_image(path,info.st_mtime_ns,info.st_size,cutout)
    except (OSError,ValueError):
        return False


def recording_cover(t, frame, output):
    """Use a local source frame and credit the performer. QImage is worker safe."""
    from PySide6.QtGui import QImage
    h,w = frame.shape[:2]
    source = QImage(frame.data,w,h,frame.strides[0],QImage.Format_BGR888)
    canvas = QImage(1600,1200,QImage.Format_RGB32)
    canvas.fill(QColor('#151627'))
    painter = QPainter(canvas)
    try:
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.setRenderHint(QPainter.TextAntialiasing)
        painter.drawImage(QRect(0,0,1600,900),source)
        fade = QLinearGradient(0,570,0,920)
        fade.setColorAt(0,QColor(21,22,39,0))
        fade.setColorAt(1,QColor('#151627'))
        painter.fillRect(QRect(0,570,1600,350),fade)
        painter.fillRect(88,798,96,10,QColor('#bda8ff'))
        for text,box,size,color in (
                (t['song'],QRect(80,818,1440,196),148,'#ffffff'),
                (c.byline(t),QRect(86,1022,1428,104),67,'#d1c3ff')):
            font = QFont("Microsoft YaHei UI")
            font.setBold(size>100)
            font.setPixelSize(size)
            while QFontMetrics(font).horizontalAdvance(text)>box.width() and size>42:
                size-=4
                font.setPixelSize(size)
            painter.setFont(font)
            painter.setPen(QColor(color))
            painter.drawText(box,Qt.AlignLeft|Qt.AlignVCenter,
                             QFontMetrics(font).elidedText(text,Qt.ElideRight,box.width()))
    finally:
        painter.end()
    dest=Path(output)/c.safe_name(t['artist'])/c.safe_name(t['song'])/'封面候选'
    dest.mkdir(parents=True,exist_ok=True)
    path=dest/datetime.now().strftime('录播封面-%Y%m%d-%H%M%S-%f.jpg')
    if not canvas.save(str(path),'JPEG',94):
        raise ValueError('保存录播封面失败，请检查输出目录。')
    return str(path)


def material(folder,*,cutout=False,seed='',previous=''):
    """Pick predictably per song, moving to the next file only for a replacement."""
    if not folder:return ''
    try:
        extensions=('.png',) if cutout else ('.png','.jpg','.jpeg','.webp')
        files=sorted(str(p) for p in Path(folder).iterdir()
                     if p.suffix.lower() in extensions and p.is_file() and not p.is_symlink())
    except (OSError,ValueError):
        return ''
    if not files:return ''
    start=(files.index(previous)+1 if previous in files else
           int.from_bytes(hashlib.sha256(seed.encode()).digest()[:4],'big'))%len(files)
    return next((p for p in files[start:]+files[:start] if usable(p,cutout=cutout)),'')


def title_font():
    # Offscreen Windows sessions may start without a populated font database.
    if not QFontMetrics(QFont('Microsoft YaHei UI')).inFont('歌'):
        for name in ('msyh.ttc','msyhbd.ttc'):
            QFontDatabase.addApplicationFont('C:/Windows/Fonts/'+name)
    return QFont('Microsoft YaHei UI')


def cutout_hue(path,song):
    """Pick the strongest clothing or hair colour, ignoring the transparent margin."""
    with c.Image.open(path) as im:
        sample=im.convert('RGBA')
        sample.thumbnail((64,64))
    weights=[0]*24
    for r,g,b,a in (sample.get_flattened_data() if hasattr(sample,'get_flattened_data') else sample.getdata()):
        if a<180:continue
        hue,sat,value,_=QColor(r,g,b).getHsv()
        if hue>=0 and sat>40 and value>80:weights[hue//15]+=sat*value
    offset=hashlib.sha256(song.encode()).digest()[0]%25-12
    return (weights.index(max(weights))*15+7+offset)%360 if any(weights) else 224


def compose(t,background,output,*,overlay=True):
    if background:
        reader=QImageReader(str(background))
        reader.setAutoTransform(True)
        bg=QPixmap.fromImage(reader.read())
        if bg.isNull():raise ValueError('背景无法读取，请重新选择。')
        bg=bg.scaled(1600,1200,Qt.KeepAspectRatioByExpanding,Qt.SmoothTransformation)
        canvas=bg.copy((bg.width()-1600)//2,(bg.height()-1200)//2,1600,1200)
    elif c.art_policy(t)==c.GRADIENT:
        canvas=QPixmap(1600,1200)
        hue=cutout_hue(t['ref'],t['song'])
        wash=QLinearGradient(0,1200,1200,0)
        wash.setColorAt(0,QColor.fromHsv((hue-23)%360,125,68))
        wash.setColorAt(1,QColor.fromHsv(hue,76,209))
        painter=QPainter(canvas)
        painter.fillRect(canvas.rect(),wash)
        painter.end()
    else:raise ValueError('请选择封面底图。')
    left=t.get('placement')=='人物在左'
    if overlay:
        fg=QPixmap(t['ref'])
        if fg.isNull():raise ValueError('人物原图无法读取，请重新选择。')
        with c.Image.open(t['ref']) as im:
            bounds=im.convert('RGBA').getchannel('A').getbbox()
        if not bounds:raise ValueError('人物 PNG 为空。')
        x0,y0,x1,y1=bounds
        fg=fg.copy(x0,y0,x1-x0,y1-y0)
        fg=fg.scaled(1080,1170,Qt.KeepAspectRatio,Qt.SmoothTransformation)
    x=880 if left else 60
    p=QPainter(canvas)
    try:
        p.setRenderHint(QPainter.TextAntialiasing)
        shade=QLinearGradient(1600 if left else 0,0,600 if left else 1000,0)
        shade.setColorAt(0,QColor(10,18,36,182))
        shade.setColorAt(1,QColor(10,18,36,0))
        p.fillRect(canvas.rect(),shade)
        if overlay:
            edge=min(0,(875-fg.width())//2)
            p.drawPixmap(edge if left else 1600-fg.width()-edge,1200-fg.height(),fg)
        font=title_font()
        match=re.fullmatch(r'(.+?)\s*[（(]([^()（）]{1,26})[)）]',t['song'])
        title=match[1] if match else t['song']
        font.setBold(True)
        flags=Qt.AlignCenter|Qt.TextWrapAnywhere
        for size in range(202,15,-4):
            font.setPixelSize(size)
            bounds=QFontMetrics(font).boundingRect(QRect(0,0,654,630),flags,title)
            if bounds.height()<=(460 if match else 630) and bounds.width()<=654:break
        p.setFont(font)
        box=QRect(x,160,654,630)
        p.setPen(QColor(0,0,0,160))
        p.drawText(box.translated(4,6),flags,title)
        p.setPen(QColor('#fff3d5'))
        p.drawText(box,flags,title)
        y=475+bounds.height()//2+55
        if match:
            for size in range(62,12,-2):
                font.setPixelSize(size)
                if QFontMetrics(font).horizontalAdvance(match[2])<=650:break
            p.setFont(font)
            p.drawText(QRect(x,y-36,654,90),Qt.AlignCenter,match[2])
            y+=96
        p.fillRect(x+220,y,214,4,QColor('#ffdc9c'))
        for size in range(63,10,-2):
            font.setPixelSize(size)
            if QFontMetrics(font).horizontalAdvance(c.byline(t))<=654:break
        p.setFont(font)
        p.setPen(QColor('white'))
        p.drawText(QRect(x,y+26,654,110),Qt.AlignCenter,c.byline(t))
    finally:
        p.end()
    name=c.safe_name(t['song'])
    dest=Path(output)/c.safe_name(t['artist'])/name/'封面候选'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    dest.mkdir(parents=True,exist_ok=False)
    path=dest/f"{name} - {c.safe_name(c.byline(t))} 封面.jpg"
    if not canvas.save(str(path),'JPEG',96):raise ValueError('保存封面失败，请检查输出目录。')
    return str(path)
