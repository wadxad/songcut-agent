"""Drag the source window on the recording and inspect the resulting layout."""
import numpy as np
from PySide6.QtCore import Qt,QRectF,QPointF,Signal
from PySide6.QtGui import QImage,QPainter,QColor,QPen,QPixmap,QPainterPath
from PySide6.QtWidgets import QWidget,QDialog,QVBoxLayout,QSizePolicy
from . import core as c
from . import stage
from .design import arrange,button,heading,hint,row


def pixmap(frame):
    h,w=frame.shape[:2]
    return QPixmap.fromImage(QImage(frame.data,w,h,frame.strides[0],QImage.Format_BGR888))


class Canvas(QWidget):
    changed=Signal()

    def __init__(self,frame,box=None):
        super().__init__()
        self.picture=pixmap(frame)
        self.box=box
        self.drag=None
        self.setMouseTracking(box is not None)
        self.setMinimumSize(200,150)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)

    def area(self):
        size=self.picture.size().scaled(self.width()-16,self.height()-16,Qt.KeepAspectRatio)
        return QRectF((self.width()-size.width())/2,(self.height()-size.height())/2,size.width(),size.height())

    def selection(self):
        a=self.area()
        l,t,r,b=self.box
        return QRectF(a.x()+l*a.width(),a.y()+t*a.height(),(r-l)*a.width(),(b-t)*a.height())

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHints(QPainter.SmoothPixmapTransform|QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#151d30'))
        p.drawRoundedRect(self.rect(),9,9)
        p.drawPixmap(self.area(),self.picture,QRectF(self.picture.rect()))
        if self.box is None:return
        rect=self.selection()
        dim=QPainterPath()
        dim.addRect(self.area())
        dim.addRect(rect)
        p.fillPath(dim,QColor(5,10,25,175))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor('#20f3ce'),2))
        p.drawRect(rect)
        p.setBrush(Qt.white)
        p.setPen(QPen(QColor('#078a7c'),1.5))
        for x in (rect.left(),rect.center().x(),rect.right()):
            for y in (rect.top(),rect.center().y(),rect.bottom()):
                if QPointF(x,y)!=rect.center():p.drawEllipse(QPointF(x,y),5,5)

    def hit(self,pos):
        rect=self.selection()
        if not rect.adjusted(-9,-9,9,9).contains(pos):return ''
        h='l' if abs(pos.x()-rect.left())<=9 else 'r' if abs(pos.x()-rect.right())<=9 else ''
        v='t' if abs(pos.y()-rect.top())<=9 else 'b' if abs(pos.y()-rect.bottom())<=9 else ''
        return h+v or 'move'

    def mousePressEvent(self,event):
        if self.box is None or event.button()!=Qt.LeftButton:return
        edge=self.hit(event.position())
        if edge:self.drag=(edge,event.position(),self.box)

    def mouseReleaseEvent(self,event):
        if self.drag and event.button()==Qt.LeftButton:
            self.mouseMoveEvent(event)
            self.drag=None

    def mouseMoveEvent(self,event):
        if self.box is None:return
        if not self.drag:
            edge=self.hit(event.position())
            self.setCursor(Qt.SizeAllCursor if edge=='move' else Qt.SizeHorCursor if edge in ('l','r')
                           else Qt.SizeVerCursor if edge in ('t','b') else Qt.SizeFDiagCursor if edge in ('lt','rb')
                           else Qt.SizeBDiagCursor if edge else Qt.ArrowCursor)
            return
        edge,start,(l,t,r,b)=self.drag
        delta=event.position()-start
        a=self.area()
        dx,dy=delta.x()/a.width(),delta.y()/a.height()
        if edge=='move':
            dx,dy=max(-l,min(dx,1-r)),max(-t,min(dy,1-b))
            l,r,t,b=l+dx,r+dx,t+dy,b+dy
        else:
            if 'l' in edge:l=max(0,min(l+dx,r-stage.MIN_BOX))
            if 'r' in edge:r=min(1,max(r+dx,l+stage.MIN_BOX))
            if 't' in edge:t=max(0,min(t+dy,b-stage.MIN_BOX))
            if 'b' in edge:b=min(1,max(b+dy,t+stage.MIN_BOX))
        self.set_box([l,t,r,b])

    def set_box(self,box):
        self.box=box
        self.update()
        self.changed.emit()


class FramingDialog(QDialog):
    def __init__(self,parent,t,frame,bg,position):
        super().__init__(parent)
        self.setWindowTitle('调整取景  ·  '+c.clip_name(t))
        screen=self.screen().availableGeometry()
        self.resize(min(1260,int(screen.width()*.92)),min(610,int(screen.height()*.88)))
        self.frame=frame
        empty=bg is None
        if empty:
            bg=np.full((640,360,3) if t.get('portrait') else (360,640,3),(64,51,42),dtype=np.uint8)
        self.bg=bg
        try:box=stage.frame_box(t)
        except ValueError:box=stage.default_box(t)
        self.source=Canvas(frame,box)
        self.source.setAccessibleName('拖动人物取景框')
        self.result=Canvas(bg)
        self.result.setAccessibleName('合成预览')
        self.source.changed.connect(self.refresh)
        self.refresh()
        left=arrange(QVBoxLayout(),[heading('录播原画   ·   '+c.clock(position-t['start'])),(self.source,1)])
        right=arrange(QVBoxLayout(),[heading('合成预览   ·   '+('竖屏' if t.get('portrait') else '横屏')),(self.result,1)])
        panels=row(left,right)
        panels.setStretch(0,3)
        panels.setStretch(1,2)
        tip='深色区域是占位，保存后请选背景。' if empty else '预览仅显示取景和背景，发送「制作小样」查看完整效果。'
        reset=button('恢复默认',lambda:self.source.set_box(stage.default_box(t)))
        reset.setAutoDefault(False)
        save=button('保存取景',self.accept,'primary')
        save.setDefault(True)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(22,18,22,18)
        layout.setSpacing(12)
        arrange(layout,[heading('拖动框内移动，拖动边线或圆点调整大小'),
                        hint('整首歌只显示框内原画。给主播留出活动空间，避开弹幕、榜单和原字幕。'),
                        panels,hint(tip),row(reset,1,button('取消',self.reject),save)])

    def refresh(self):
        self.result.picture=pixmap(stage.compose_box(self.frame,self.bg,box=self.source.box))
        self.result.update()
