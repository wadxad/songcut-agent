"""主播素材目录、封面选材和本地排版。"""
from pathlib import Path
from datetime import datetime
import re
from PySide6.QtCore import Qt, QRect, QSize
from PySide6.QtGui import QImageReader, QPixmap, QPainter, QColor, QLinearGradient, QFont, QFontMetrics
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


def compose(t,background,output):
    bg=QPixmap(str(background))
    fg=QPixmap(t['ref'])
    if bg.isNull() or fg.isNull():raise ValueError('背景或人物原图无法读取，请重新选择。')
    bg=bg.scaled(1600,1200,Qt.KeepAspectRatioByExpanding,Qt.SmoothTransformation)
    canvas=bg.copy((bg.width()-1600)//2,(bg.height()-1200)//2,1600,1200)
    left=t.get('placement')=='人物在左'
    with c.Image.open(t['ref']) as im:
        bounds=im.convert('RGBA').getchannel('A').getbbox()
    if not bounds:raise ValueError('人物 PNG 为空。')
    x0,y0,x1,y1=bounds
    fg=fg.copy(x0,y0,x1-x0,y1-y0)
    fg=fg.scaled(1070,1190,Qt.KeepAspectRatio,Qt.SmoothTransformation)
    x=880 if left else 60
    p=QPainter(canvas)
    try:
        p.setRenderHint(QPainter.TextAntialiasing)
        shade=QLinearGradient(1600 if left else 0,0,600 if left else 1000,0)
        shade.setColorAt(0,QColor(10,18,36,182))
        shade.setColorAt(1,QColor(10,18,36,0))
        p.fillRect(canvas.rect(),shade)
        # Let the outer edge bleed while preserving the title's clear area.
        inset=max(0,fg.width()-875)
        p.drawPixmap(-inset if left else 1600-fg.width()+inset,1200-fg.height(),fg)
        font=QFont('Microsoft YaHei UI')
        font.setBold(True)
        flags=Qt.AlignCenter|Qt.TextWrapAnywhere
        for size in range(202,15,-4):
            font.setPixelSize(size)
            bounds=QFontMetrics(font).boundingRect(QRect(0,0,654,630),flags,t['song'])
            if bounds.height()<=630 and bounds.width()<=654:break
        p.setFont(font)
        box=QRect(x,160,654,630)
        p.setPen(QColor(0,0,0,160))
        p.drawText(box.translated(4,6),flags,t['song'])
        p.setPen(QColor('#fff3d5'))
        p.drawText(box,flags,t['song'])
        y=475+bounds.height()//2+55
        p.fillRect(x+220,y,214,4,QColor('#ffdc9c'))
        font.setPixelSize(63)
        p.setFont(font)
        p.setPen(QColor('white'))
        p.drawText(QRect(x,y+26,654,110),Qt.AlignCenter,c.byline(t))
    finally:
        p.end()
    name=c.safe_name(t['song'])
    dest=Path(output)/c.safe_name(t['artist'])/name/'封面候选'/datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    dest.mkdir(parents=True,exist_ok=False)
    path=dest/f"{name} - {c.byline(t)} 封面.jpg"
    if not canvas.save(str(path),'JPEG',96):raise ValueError('保存封面失败，请检查输出目录。')
    return str(path)
