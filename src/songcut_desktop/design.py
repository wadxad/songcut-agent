from pathlib import Path
from PySide6.QtCore import Qt, QSize, QRect
from PySide6.QtGui import QColor, QPainter, QPixmap, QIcon, QFont
from PySide6.QtWidgets import *

STYLE="""
* {font-family:"Microsoft YaHei UI","Segoe UI";font-size:14px;color:#20283d;}
QMainWindow,QStackedWidget,QScrollArea,QWidget#page,QDialog {background:#eef1f7;}
QScrollArea {border:none;}
QWidget#sidebar {background:#171b30;}
QLabel#brand {color:white;font-size:22px;font-weight:700;}
QLabel#section {color:#bec5dd;font-size:12px;font-weight:500;}
QLabel#title {font-size:23px;font-weight:700;color:#171d33;}
QLabel#heading {font-size:16px;font-weight:700;color:#202840;}
QLabel#muted {color:#586580;font-size:13px;}
QLabel#chip {border-radius:12px;border:1px solid #b4e2d7;color:#076556;background:#d9f5ec;padding:4px 11px;font-size:13px;font-weight:600;}
QLabel#guide {background:#e4e5ff;color:#392c8f;border:1px solid #cbcbf7;border-radius:9px;padding:8px 13px;font-size:13px;}
QFrame#card {background:white;border:1px solid #d9deec;border-radius:14px;}
QFrame#line {background:#e1e6f1;border:none;}
QFrame#sidebarLine {background:#343a55;border:none;}
QPushButton {
  background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 #ffffff,stop:1 #f5f7fc);
  color:#293553;border:1px solid #b6c1d8;border-bottom:2px solid #acb9d2;
  padding:7px 11px 8px 11px;border-radius:8px;font-weight:500;
}
QPushButton[step] {padding:6px 9px 5px 9px;}
QPushButton[step]:enabled,QPushButton#outline:enabled,QPushButton#textLink:enabled {
  background:#f1efff;border-color:#b7aff1;border-bottom-color:#aaa0ea;color:#5030b6;font-weight:600;
}
QPushButton#textLink {font-size:13px;padding:4px 8px;}
QPushButton#textLink:enabled {font-weight:500;}
QPushButton#outline {padding:7px 10px 6px 10px;}
QPushButton#turn {padding:0;font-size:18px;border-radius:6px;color:#5541a0;}
QPushButton:enabled:hover,QPushButton[step]:enabled:hover,QPushButton#outline:enabled:hover,
QPushButton#textLink:enabled:hover,QPushButton#turn:enabled:hover {
  background:#e5e1ff;color:#4224aa;border-color:#8975e3;
}
QPushButton:enabled:pressed,QPushButton[step]:enabled:pressed,QPushButton#outline:enabled:pressed,
QPushButton#textLink:enabled:pressed,QPushButton#turn:enabled:pressed {
  background:#d5cdff;border-color:#6f54d7;color:#351999;
}
QPushButton#primary:enabled {
  background:qlineargradient(x1:0,y1:0,x2:1,y2:0.35,stop:0 #6741df,stop:1 #5243d7);
  color:#ffffff;border-color:#583acb;border-bottom-color:#402ab1;font-weight:600;
}
QPushButton#primary:enabled:hover {background:#7752ea;border-color:#5b3dd1;}
QPushButton#primary:enabled:pressed {background:#4427b4;border-color:#39219b;}
QPushButton#playback:enabled {background:#08796e;color:white;border-color:#086a63;border-bottom-color:#05554e;font-weight:600;}
QPushButton#playback:enabled:hover {background:#078c7d;border-color:#04665c;}
QPushButton#playback:enabled:pressed {background:#07594f;}
QPushButton#audition:enabled {background:#e6f8f4;border-color:#87cfc1;color:#096b63;font-weight:600;}
QPushButton#audition:enabled:hover {background:#d0f1e9;border-color:#289f90;}
QPushButton#audition:enabled:pressed {background:#bce9df;}
QPushButton#danger:enabled {background:#fff4f5;border-color:#e9b4be;color:#aa304b;}
QPushButton#danger:enabled:hover {background:#ffe1e5;border-color:#da7390;}
QPushButton#danger:enabled:pressed {background:#facdd6;}
QPushButton#nav {padding:8px 11px;border-radius:9px;}
QPushButton#nav:enabled:!checked {background:#fff;border:1px solid #c5cfe2;color:#485471;}
QPushButton#nav:enabled:!checked:hover {background:#e5e1ff;border-color:#9385eb;color:#5433bc;}
QPushButton#nav:enabled:checked {background:#302b5f;color:white;border:1px solid #302b5f;font-weight:600;}
QPushButton:disabled,QPushButton#nav:disabled,QPushButton#turn:disabled {color:#808ba2;background:#e9edf4;border:1px solid #d9dfeb;border-bottom-width:2px;}
QPushButton#fold {background:#303752;color:#e5e9ff;border:1px solid #505775;border-radius:6px;padding:4px 6px;font-size:12px;}
QPushButton#side,QPushButton#library {color:#e4e7fb;background:#222941;border:1px solid #3a425e;padding:8px 10px;text-align:left;}
QPushButton#library {background:#2c3153;color:white;font-weight:600;padding:10px;}
QPushButton#side:enabled:hover,QPushButton#library:enabled:hover,QPushButton#fold:enabled:hover {background:#383e61;border-color:#807abb;color:white;}
QPushButton#side:enabled:pressed,QPushButton#library:enabled:pressed,QPushButton#fold:enabled:pressed {background:#272c51;border-color:#aba1ff;}
QPushButton#side:disabled,QPushButton#library:disabled,QPushButton#fold:disabled {background:#21253e;border-color:#343b54;color:#949bb8;}
QPushButton:enabled:focus {border-color:#7150e1;}
QPushButton#primary:enabled:focus,QPushButton#playback:enabled:focus,QPushButton#nav:enabled:focus {border-color:#a799ff;}
QComboBox,QLineEdit,QPlainTextEdit,QListWidget,QTableWidget,QSpinBox,QDoubleSpinBox {
  background:#f8faff;border:1px solid #d1d9e9;padding:7px 9px;border-radius:8px;
  selection-background-color:#5b43d3;selection-color:white;
}
QComboBox:enabled:hover,QLineEdit:enabled:hover,QPlainTextEdit:enabled:hover {border-color:#a7b1cc;}
QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus,QListWidget:focus,QSpinBox:focus,QDoubleSpinBox:focus {background:white;border-color:#765ce0;}
QLineEdit:disabled,QPlainTextEdit:disabled,QComboBox:disabled {background:#edf0f6;color:#6c7890;border-color:#dce1ec;}
QComboBox {padding-right:21px;}
QComboBox::drop-down {border:none;width:22px;}
QComboBox::down-arrow {image:url("$CHEVRON");width:12px;height:12px;}
QComboBox QAbstractItemView {background:white;border:1px solid #ccd3e6;selection-background-color:#5f45d9;selection-color:white;padding:4px;outline:none;}
QMenu {background:white;border:1px solid #c7d0e2;padding:5px;}
QMenu::item {padding:8px 18px;border-radius:5px;}
QMenu::item:selected {background:#ebe7ff;color:#4426af;}
QMenu::item:disabled {color:#8992ab;}
QToolTip {background:#222944;color:white;border:1px solid #394261;padding:5px;}
QTreeWidget#tasks,QTreeWidget#tasks::branch {background:#171b30;color:#bfc7eb;border:0;padding:0;outline:none;font-size:13px;}
QTreeWidget#tasks::item {padding:7px 2px;margin-bottom:2px;border-radius:7px;color:#c6c6de;}
QTreeWidget#tasks::item:selected {background:#3b386c;color:white;}
QTreeWidget#tasks::item:hover {background:#292e4c;}
QListWidget::item {padding:6px;border-radius:6px;}
QListWidget::item:hover {background:#edf0fb;}
QListWidget::item:selected {background:#e2dcff;color:#4225aa;border-radius:6px;}
QListWidget#people {border:none;background:white;padding:0;outline:none;}
QListWidget#people::item {padding:8px 6px;font-weight:600;}
QListWidget#people::item:hover {background:#f0effb;border-radius:7px;}
QTableWidget {background:white;alternate-background-color:#f5f7fd;gridline-color:#e1e5f1;padding:2px;outline:none;selection-background-color:#e1dcff;selection-color:#36277c;}
QTableWidget::item {padding:3px;}
QHeaderView::section,QTableCornerButton::section {background:#edf0f9;color:#495474;border:none;border-right:1px solid #dbe1ef;border-bottom:1px solid #d6ddee;padding:6px 5px;font-size:13px;font-weight:600;}
QLabel#preview {background:#22223b;color:#d5d3eb;border-radius:10px;}
QLabel#status {color:#586580;font-size:13px;padding:4px 8px;}
QSlider::groove:horizontal {height:6px;background:#dee4f1;border-radius:3px;}
QSlider::sub-page:horizontal {background:#7456ed;border-radius:3px;}
QSlider::handle:horizontal {width:12px;margin:-5px 0;border-radius:8px;background:#6040db;border:2px solid white;}
QSlider::handle:horizontal:hover {background:#3f23b9;}
QScrollBar:vertical {width:8px;background:transparent;}
QScrollBar::handle:vertical {background:#bbc4da;border-radius:4px;min-height:32px;}
QScrollBar::handle:vertical:hover {background:#9488d2;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
QTreeWidget#tasks QScrollBar::handle:vertical {background:#515b80;}
QScrollBar:horizontal {height:8px;background:transparent;}
QScrollBar::handle:horizontal {background:#bbc4da;border-radius:4px;min-width:32px;}
QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0;}
QProgressBar {border:0;background:#d9e1f3;max-height:5px;}
QProgressBar::chunk {background:#7051df;}
""".replace("$CHEVRON",(Path(__file__).parent/"assets"/"down.svg").as_posix())

def performer_icon(name):
    """A stable color for each display name, independent of sorting and restarts."""
    from zlib import crc32
    initial=next((ch for ch in name if ch.isalnum()),'')
    if not initial:return None
    palette=(('#25394c','#a5d5fc'),('#462e3a','#f5b8d1'),('#40312b','#ffc797'),
             ('#303449','#bbbfff'),('#363e2c','#cfdd9d'),('#203e3b','#8ee0cb'),
             ('#3e314a','#dcc0ff'),('#453a28','#f2ce90'))
    bg,fg=palette[crc32(name.strip().casefold().encode())%len(palette)]
    pix=QPixmap(96,96)
    pix.fill(Qt.transparent)
    q=QPainter(pix)
    q.setRenderHint(QPainter.Antialiasing)
    q.setPen(Qt.NoPen)
    q.setBrush(QColor(bg))
    q.drawRoundedRect(pix.rect(),29,29)
    font=QFont('Microsoft YaHei UI')
    font.setPixelSize(55 if not initial.isascii() else 59)
    font.setBold(True)
    q.setFont(font)
    q.setPen(QColor(fg))
    q.drawText(pix.rect(),Qt.AlignCenter,initial.upper() if initial.isascii() else initial)
    q.end()
    pix.setDevicePixelRatio(3)
    return QIcon(pix)


def avatar(name,i):
    pix=QPixmap(80,80)
    pix.fill(Qt.transparent)
    q=QPainter(pix)
    q.setRenderHint(QPainter.Antialiasing)
    q.setPen(Qt.NoPen)
    q.setBrush(QColor(['#6451cc','#b44877','#206f82','#9f501e','#216d55'][i%5]))
    q.drawEllipse(0,0,80,80)
    font=QFont('Microsoft YaHei UI')
    font.setPixelSize(43)
    font.setBold(True)
    q.setFont(font)
    q.setPen(QColor('white'))
    q.drawText(pix.rect(),Qt.AlignCenter,name[:1])
    q.end()
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


def symbol(key,color='#d8d6f5'):
    from PySide6.QtGui import QPen
    pix=QPixmap(48,48)
    pix.fill(Qt.transparent)
    p=QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(2,2)
    p.setPen(QPen(QColor(color),1.75,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
    if key=='mic':
        p.drawRoundedRect(9,2,6,13,3,3)
        p.drawArc(5,5,14,13,0,-180*16)
        p.drawLine(12,18,12,22)
        p.drawLine(8,22,16,22)
    elif key=='play':
        from PySide6.QtGui import QPainterPath
        path=QPainterPath()
        path.moveTo(6,3)
        path.lineTo(21,12)
        path.lineTo(6,21)
        path.closeSubpath()
        p.fillPath(path,QColor(color))
    elif key=='pause':
        p.fillRect(5,4,5,16,QColor(color))
        p.fillRect(14,4,5,16,QColor(color))
    elif key=='export':
        p.drawLine(12,2,12,16)
        p.drawLine(6,10,12,16)
        p.drawLine(12,16,18,10)
        p.drawLine(3,15,3,21)
        p.drawLine(3,21,21,21)
        p.drawLine(21,21,21,15)
    elif key=='cut':
        p.drawEllipse(2,3,6,6)
        p.drawEllipse(2,15,6,6)
        p.drawLine(7,8,21,20)
        p.drawLine(7,16,21,4)
    elif key=='check':
        p.drawRoundedRect(3,2,18,20,4,4)
        p.drawLine(7,12,11,16)
        p.drawLine(11,16,17,8)
    elif key=='window':
        p.drawRoundedRect(2,3,20,18,3,3)
        p.drawLine(2,9,22,9)
        p.drawPoint(6,6)
        p.drawPoint(10,6)
    elif key=='folder':
        for a,b in zip([(2,19),(2,5),(9,5),(11,8),(22,8),(22,19)],[(2,5),(9,5),(11,8),(22,8),(22,19),(2,19)]):p.drawLine(*a,*b)
    elif key=='picture':
        p.drawRoundedRect(2,3,20,18,3,3)
        p.drawEllipse(6,7,4,4)
        p.drawLine(3,18,8,14)
        p.drawLine(8,14,11,16)
        p.drawLine(11,16,17,10)
        p.drawLine(17,10,22,15)
    elif key=='pen':
        p.drawLine(3,21,21,21)
        for a,b in zip([(4,16),(5,11),(15,1),(19,5),(9,15)],[(5,11),(15,1),(19,5),(9,15),(4,16)]):p.drawLine(*a,*b)
        p.drawLine(12,4,16,8)
    elif key=='copy':
        p.drawRoundedRect(8,8,13,13,2,2)
        p.drawLine(3,15,3,3)
        p.drawLine(3,3,15,3)
    elif key=='remove':
        p.drawLine(3,6,21,6)
        p.drawLine(9,3,15,3)
        p.drawRoundedRect(6,6,12,15,2,2)
        p.drawLine(10,10,10,17)
        p.drawLine(14,10,14,17)
    elif key=='settings':
        for x,y in [(5,8),(12,16),(19,10)]:
            p.drawLine(x,3,x,y-2)
            p.drawLine(x,y+2,x,21)
            p.drawEllipse(x-2,y-2,4,4)
    elif key=='song':
        p.drawLine(10,17,10,5)
        p.drawLine(10,5,20,3)
        p.drawLine(20,3,20,15)
        p.drawEllipse(4,15,6,5)
        p.drawEllipse(14,13,6,5)
    elif key=='record':
        p.drawRoundedRect(2,4,20,16,3,3)
        for x,y in [(6,2),(10,4),(14,3),(18,1)]:p.drawLine(x,12-y,x,12+y)
    p.end()
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


def backdrop(q,w,h,center=.5):
    from PySide6.QtGui import QLinearGradient,QPainterPath,QPen,QRadialGradient
    from PySide6.QtCore import QPointF
    import math
    q.setRenderHint(QPainter.Antialiasing)
    base=QLinearGradient(0,0,w,h)
    base.setColorAt(0,QColor('#101933'))
    base.setColorAt(.58,QColor('#2a245e'))
    base.setColorAt(1,QColor('#131730'))
    path=QPainterPath()
    path.addRoundedRect(0,0,w,h,12,12)
    q.setClipPath(path)
    q.fillPath(path,base)
    g=QRadialGradient(QPointF(w*center,h*.44),w*.52)
    g.setColorAt(0,QColor(133,81,237,144))
    g.setColorAt(1,QColor(110,49,240,0))
    q.fillPath(path,g)
    hue=QLinearGradient(0,0,w,0)
    for x,color in [(0,'#39cbe7'),(.28,'#8088fc'),(.50,'#ca92ff'),(.78,'#ffa5bb'),(1,'#8b83ff')]:
        hue.setColorAt(x,QColor(color))
    q.setPen(QPen(hue,1.05))
    for i in range(38):
        t=i/37
        curve=QPainterPath()
        curve.moveTo(-3,h*(.54-.22*t))
        curve.cubicTo(w*.25,h*(1.43-.88*t),w*.27,h*(-.54+1.2*t),w*.53,h*.49)
        curve.cubicTo(w*.75,h*(1.56-1.65*t),w*.77,h*(-.72+1.5*t),w+4,h*(.55+.12*t))
        q.setOpacity(.14+.45*math.sin(t*math.pi)**2)
        q.drawPath(curve)
    q.setOpacity(1)
    if center>.5:
        shade=QLinearGradient(0,0,w,0)
        shade.setColorAt(0,QColor(27,25,53,240))
        shade.setColorAt(.38,QColor(27,25,53,218))
        shade.setColorAt(.7,QColor(27,25,53,0))
        q.fillPath(path,shade)


class ProjectTree(QTreeWidget):
    def __init__(self):
        super().__init__()
        # Qt's automatic scroll to the current clip reopens its folded parent on show.
        self.setAutoScroll(False)

    def showEvent(self,event):
        super().showEvent(event)
        node=self.currentItem()
        if node and (not node.parent() or node.parent().isExpanded()):self.scrollToItem(node)

    def drawBranches(self,p,rect,index):
        p.fillRect(rect,QColor('#16181c'))
        if not self.model().hasChildren(index):return
        from PySide6.QtGui import QPen
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(rect.right()-self.indentation()//2,rect.center().y())
        if not self.isExpanded(index):p.rotate(-90)
        p.setPen(QPen(QColor('#ccb690'),2,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
        p.drawLine(-4,-2,0,2)
        p.drawLine(0,2,4,-2)
        p.restore()


class ProjectItem(QStyledItemDelegate):
    """Keep the task state readable even when the source filename is long."""
    def sizeHint(self,option,index):
        return QSize(150,58)

    def paint(self,p,option,index):
        info=index.data(Qt.UserRole+1)
        if not info:return super().paint(p,option,index)
        title,detail,status=info
        tree=self.parent()
        current=tree.currentIndex()
        when=index.data(Qt.UserRole+4)
        badge=index.data(Qt.UserRole+5)
        if current.parent()==index and not tree.isExpanded(index):
            child=current.data(Qt.UserRole+1)
            if child:
                detail='当前 · '+child[0].split('·',1)[-1].strip()
                when=''
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        r=option.rect.adjusted(0,2,-1,-2)
        active=bool(option.state & QStyle.State_Selected)
        hover=bool(option.state & QStyle.State_MouseOver)
        if active or hover:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor('#38332c' if active else '#292b31'))
            p.drawRoundedRect(r,9,9)
            if active:
                p.setBrush(QColor('#dec090'))
                p.drawRoundedRect(r.x()+1,r.y()+10,3,r.height()-20,1.5,1.5)
        icon=index.data(Qt.DecorationRole)
        compact=bool(when and r.width()<156)
        inset=30
        if badge:
            size=23 if compact else 27
            icon.paint(p,QRect(r.x()+7,r.y()+(3 if compact else 11),size,size))
            inset=size+14
        elif icon:
            icon.paint(p,QRect(r.x()+8,r.y()+9,16,16))
        font=QFont('Microsoft YaHei UI')
        font.setPixelSize(14)
        font.setBold(active)
        p.setFont(font)
        p.setPen(QColor('#ffffff' if active else '#e0e0e2'))
        text_rect=r.adjusted(inset,4,-5,-26)
        visible=p.fontMetrics().elidedText(title,Qt.ElideRight,text_rect.width())
        if when and visible!=title:
            # Let the actual stream title distinguish recordings on narrow rails.
            head,sep,tail=title.partition('】')
            if sep and tail.strip() and head.startswith(('【','★ 【')) and len(visible)<=len(head)+4:
                visible=p.fontMetrics().elidedText(('★ ' if title.startswith('★ ') else '')+
                                                   tail.strip(),Qt.ElideRight,text_rect.width())
        p.drawText(text_rect,Qt.AlignVCenter,visible)
        font.setBold(False)
        font.setPixelSize(12)
        p.setFont(font)
        metrics=p.fontMetrics()
        subtitle=r.adjusted(7 if compact else inset,26 if compact else 24,-6,-7)
        states=index.data(Qt.UserRole+2)
        if states:
            colors={'done':'#72b4a3','now':'#e8bf82','skip':'#34363b','later':'#41454c'}
            width=(subtitle.width()-12)/5
            for i,state in enumerate(states):
                p.fillRect(subtitle.x()+round(i*(width+3)),r.bottom()-4,max(1,int(width)),2,QColor(colors[state]))
        if when and status and metrics.horizontalAdvance(detail+'  '+status)>subtitle.width():
            status='已登记' if status.startswith('已登记 ') else status.replace('已建 ','已建').replace(' 首','首')
            if metrics.horizontalAdvance(detail+'  '+status)>subtitle.width():
                font.setPixelSize(11)
                p.setFont(font)
                metrics=p.fontMetrics()
            if status.startswith('已建') and metrics.horizontalAdvance(detail+'  '+status)>subtitle.width():
                status='已建'
        if status:
            color='#72dbc6' if status=='已预检' or status.startswith('已登记') else '#ffce97' if status=='待预检' else '#cbb797'
            p.setPen(QColor(color))
            p.drawText(subtitle,Qt.AlignRight|Qt.AlignVCenter,metrics.elidedText(status,Qt.ElideRight,subtitle.width()))
            subtitle.adjust(0,0,-metrics.horizontalAdvance(status)-6,0)
        p.setPen(QColor('#e6dac6' if active else '#a2a5ad'))
        if index.parent().isValid() and metrics.horizontalAdvance(detail)>subtitle.width():
            # Keep the clip's start time legible when the sidebar is narrow.
            detail=detail.strip().rsplit('  ',1)[-1]
            if detail.startswith('00:'):detail=detail[3:]
            if metrics.horizontalAdvance(detail)>subtitle.width():detail=''
        if subtitle.width()>12:
            p.drawText(subtitle,Qt.AlignVCenter,metrics.elidedText(detail,Qt.ElideRight,subtitle.width()))
        p.restore()


class ProjectHeading(QLabel):
    def __init__(self):
        super().__init__()
        self.setObjectName('title')
        self.setTextFormat(Qt.PlainText)
        self.setMinimumWidth(96)
        self.setSizePolicy(QSizePolicy.Maximum,QSizePolicy.Preferred)

    def paintEvent(self,event):
        if self.fontMetrics().horizontalAdvance(self.text()) <= self.width():
            return super().paintEvent(event)
        p=QPainter(self)
        p.setPen(self.palette().windowText().color())
        p.drawText(self.rect(),Qt.AlignVCenter,self.fontMetrics().elidedText(self.text(),Qt.ElideRight,self.width()))
        p.end()


class ShotStrip(QAbstractButton):
    """Small contact sheet using only images already assigned to this project."""
    def __init__(self,open_board):
        super().__init__()
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.setToolTip('点击查看分镜与原画')
        self.setAccessibleName('查看已配原画')
        self.clicked.connect(open_board)
        self.paths=()
        self.pictures=[]
        self.hide()

    def set_shots(self,shots):
        paths=tuple(v['path'] for v in shots if v.get('path'))
        if paths!=self.paths:
            from .cover_design import thumbnail
            self.paths=paths
            self.pictures=[thumbnail(path,230) for path in paths[:4]]
            self.update()
        self.setVisible(bool(paths))

    def paintEvent(self,event):
        from PySide6.QtGui import QPainterPath,QPen
        if not self.pictures:return
        p=QPainter(self)
        p.setRenderHints(QPainter.Antialiasing|QPainter.SmoothPixmapTransform)
        count=4
        width=(self.width()-6*(count-1))//count
        height=self.height()
        for i,pix in enumerate(self.pictures):
            rect=QRect(i*(width+6)+1,1,width-2,height-2)
            path=QPainterPath()
            path.addRoundedRect(rect,7,7)
            p.save()
            p.setClipPath(path)
            p.fillPath(path,QColor('#e7ebf6'))
            if not pix.isNull():
                size=pix.size().scaled(rect.size(),Qt.KeepAspectRatioByExpanding)
                p.drawPixmap(rect.x()+(rect.width()-size.width())//2,(height-size.height())//2,
                             size.width(),size.height(),pix)
            if i==count-1 and len(self.paths)>count:
                p.fillPath(path,QColor(15,18,40,152))
                p.setPen(Qt.white)
                p.drawText(rect,Qt.AlignCenter,'+'+str(len(self.paths)-count))
            p.restore()
            if self.underMouse():
                p.setPen(QPen(QColor('#816de4'),2))
                p.drawPath(path)
        p.end()


class IdlePreview(QLabel):
    def __init__(self,play):
        super().__init__()
        self.play=play
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Ignored)

    def enterEvent(self,event):
        self.update()

    def leaveEvent(self,event):
        self.update()

    def mouseReleaseEvent(self,event):
        if event.button()==Qt.LeftButton and self.rect().contains(event.position().toPoint()):self.play()

    def paintEvent(self,event):
        from PySide6.QtGui import QPainterPath
        p=QPainter(self)
        w,h=self.width(),self.height()
        backdrop(p,w,h)
        p.translate(w/2,h*.45)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255,255,255,68 if self.underMouse() else 36))
        p.drawEllipse(-33,-33,66,66)
        p.setBrush(QColor('#ffffff'))
        p.drawEllipse(-27,-27,54,54)
        path=QPainterPath()
        path.moveTo(-6,-10)
        path.lineTo(11,0)
        path.lineTo(-6,10)
        path.closeSubpath()
        p.fillPath(path,QColor('#5938d4'))
        if h>146:
            p.setPen(QColor('#f2f1ff'))
            p.drawText(-w//2,40,w,27,Qt.AlignCenter,'点击播放录播')
        p.end()


def logo():
    p=QPixmap(128,128)
    p.fill(Qt.transparent)
    q=QPainter(p)
    q.setRenderHint(QPainter.Antialiasing)
    q.setBrush(QColor('#ddbd89'))
    q.setPen(Qt.NoPen)
    q.drawRoundedRect(0,0,128,128,32,32)
    q.setBrush(QColor('#232328'))
    for i,h in enumerate([25,54,86,49,28]):
        q.drawRoundedRect(22+18*i,64-h//2,12,h,6,6)
    q.end()
    return p


def label(text,kind='',wrap=False):
    obj=QLabel(text)
    obj.setTextFormat(Qt.PlainText)
    obj.setObjectName(kind)
    obj.setWordWrap(wrap)
    return obj


def step_badge(number,primary=False):
    # Render at double resolution to keep two-digit numbers sharp at Windows display scaling.
    pix=QPixmap(44,44)
    pix.fill(Qt.transparent)
    q=QPainter(pix)
    q.setRenderHint(QPainter.Antialiasing)
    q.setBrush(QColor('#ffffff' if primary else '#0a786c' if number==6 else '#6545d8'))
    q.setPen(Qt.NoPen)
    q.drawEllipse(1,1,42,42)
    font=QFont('Segoe UI')
    font.setBold(True)
    font.setPixelSize(26 if number<10 else 23)
    q.setFont(font)
    q.setPen(QColor('#5830c4' if primary else '#ffffff'))
    q.drawText(pix.rect(),Qt.AlignCenter,str(number))
    q.end()
    pix.setDevicePixelRatio(2)
    return QIcon(pix)


def divider(dark=False):
    line=QFrame()
    line.setObjectName('sidebarLine' if dark else 'line')
    line.setFixedHeight(1)
    return line


def mark_icon(icon):
    mark=label('')
    mark.setFixedWidth(20)
    mark.setPixmap(symbol(icon,'#6749d9').pixmap(20,20))
    return mark


def section_title(text,icon):
    return row(mark_icon(icon),heading(text))


class IntroSwitch(QCheckBox):
    def __init__(self):
        super().__init__('精彩前置')
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(110,30)
        self.setToolTip('先放一段精彩演唱，再从原切点完整播放。只影响这首歌。')

    def hitButton(self,pos):
        return self.rect().contains(pos)

    def paintEvent(self,event):
        painter=QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor('#5941cf' if self.isChecked() else '#79859d') if self.isEnabled() else QColor('#abb4c9'))
        painter.drawRoundedRect(2,5,36,20,10,10)
        painter.setBrush(QColor('white'))
        painter.drawEllipse(21 if self.isChecked() else 5,8,14,14)
        painter.setPen(QColor('#4830b6' if self.isChecked() else '#46536a'))
        painter.drawText(QRect(45,0,65,30),Qt.AlignVCenter|Qt.AlignLeft,self.text())
        if self.hasFocus():
            painter.setBrush(Qt.NoBrush)
            painter.drawRoundedRect(0,1,self.width()-1,self.height()-3,6,6)
        painter.end()


def button(text,callback,kind='',*,step=None,icon=None):
    obj=QPushButton(text)
    if step is not None:
        obj.setProperty('step',step)
        obj.setIcon(step_badge(step,kind=='primary'))
        obj.setIconSize(QSize(22,22))
        obj.setAccessibleDescription(f'第 {step} 步')
    elif icon:
        obj.setIcon(symbol(icon,'#ffffff' if kind in ('primary','playback') else '#0b776a' if kind=='audition' else '#6050bd'))
        obj.setIconSize(QSize(17,17))
    obj.setObjectName(kind)
    obj.setCursor(Qt.PointingHandCursor)
    obj.clicked.connect(lambda checked=False: callback())
    return obj


class TimelineSlider(QSlider):
    def move_handle(self,event):
        opt=QStyleOptionSlider()
        self.initStyleOption(opt)
        handle=self.style().subControlRect(QStyle.CC_Slider,opt,QStyle.SC_SliderHandle,self)
        span=max(1,self.width()-handle.width())
        x=round(event.position().x()-handle.width()/2-self.offset)
        self.setSliderPosition(QStyle.sliderValueFromPosition(self.minimum(),self.maximum(),x,span,opt.upsideDown))

    def mousePressEvent(self,event):
        if event.button()!=Qt.LeftButton:return super().mousePressEvent(event)
        opt=QStyleOptionSlider()
        self.initStyleOption(opt)
        handle=self.style().subControlRect(QStyle.CC_Slider,opt,QStyle.SC_SliderHandle,self)
        self.offset=event.position().x()-handle.x()-handle.width()/2 if handle.contains(event.position().toPoint()) else 0
        self.setSliderDown(True)
        self.move_handle(event)

    def mouseMoveEvent(self,event):
        if self.isSliderDown():self.move_handle(event)

    def mouseReleaseEvent(self,event):
        if self.isSliderDown() and event.button()==Qt.LeftButton:
            self.move_handle(event)
            self.setSliderDown(False)
        else:super().mouseReleaseEvent(event)


def line(hint=''):
    obj=QLineEdit()
    obj.setPlaceholderText(hint)
    obj.setClearButtonEnabled(True)
    return obj


def area(hint='',height=85):
    obj=QPlainTextEdit()
    obj.setPlaceholderText(hint)
    obj.setFixedHeight(height)
    return obj


def combo(values):
    obj=QComboBox()
    obj.addItems(values)
    return obj


def arrange(layout,items):
    for item in items:
        if isinstance(item,int): layout.addStretch(item)
        elif isinstance(item,QLayout): layout.addLayout(item)
        elif isinstance(item,tuple): layout.addWidget(*item)
        else: layout.addWidget(item)
    return layout


def row(*items):
    lay=QHBoxLayout()
    lay.setSpacing(9)
    return arrange(lay,items)


def card(*items):
    obj=QFrame()
    obj.setObjectName('card')
    lay=QVBoxLayout(obj)
    lay.setSpacing(12)
    lay.setContentsMargins(18,16,18,16)
    arrange(lay,items)
    return obj


def page(*items):
    obj=QWidget()
    obj.setObjectName('page')
    lay=QVBoxLayout(obj)
    lay.setSpacing(14)
    lay.setContentsMargins(0,0,10,4)
    arrange(lay,items)
    scroll=QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(obj)
    return scroll


def heading(text): return label(text,'heading')
def hint(text): return label(text,'muted',True)


def form(*pairs):
    lay=QGridLayout()
    lay.setSpacing(10)
    lay.setColumnStretch(1,1)
    for i,(name,obj) in enumerate(pairs):
        lay.addWidget(label(name,'muted'),i,0)
        if isinstance(obj,QLayout): lay.addLayout(obj,i,1)
        else: lay.addWidget(obj,i,1)
    return lay


def ask(parent,title,msg):
    dialog=QMessageBox(QMessageBox.Question,title,'',parent=parent)
    dialog.setTextFormat(Qt.PlainText)
    dialog.setText(msg)
    yes=dialog.addButton('确认',QMessageBox.AcceptRole)
    no=dialog.addButton('取消',QMessageBox.RejectRole)
    yes.setObjectName('primary')
    dialog.setDefaultButton(no)
    dialog.exec()
    return dialog.clickedButton()==yes
