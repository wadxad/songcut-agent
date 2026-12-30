"""Compact, keyboard-accessible production choices for the performer editor."""
from pathlib import Path
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import QButtonGroup, QDialog, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget
from songcut_agent.direction import COUNTS, MODES
from . import core as c, cover_design
from .design import button, card, divider, heading, label, row, symbol

# Editor-only key. Stored separately to keep existing LOCAL projects on automatic covers.
FRAME = '录播选帧'
SAMPLES={FRAME:'frame',**{value:key for key,value in MODES.items()},c.PORTRAIT:'portrait',
         c.BACKGROUND:'background',c.GRADIENT:'gradient',c.FIXED:'fixed'}
VIDEO = [
    ('本地剪辑', [
        (c.PLAYER, 'record', c.PLAYER, '封面唱片、音量条与同步歌词'),
        (c.ACTOR, 'mic', c.ACTOR, '人物抠像、灯光与粒子'),
        (c.BACKDROP, 'picture', c.BACKDROP, '固定底图缓慢运镜'),
        (c.LIVE, 'play', c.LIVE, '保留直播画面和原声'),
        (c.CONCERT, 'mic', c.CONCERT, '原画叠加同步歌词'),
        (c.RADIO, 'record', c.RADIO, '人物特写、刻度和动态音量条')]),
    ('可用 AI 画背景', [
        (c.AIR, 'window', c.AIR, '1 张空景 ＋ 人物抠像'),
        (c.CYCLE, 'copy', c.CYCLE, '3 张空景随乐句切换'),
        (c.STAGE, 'window', c.STAGE, '保留主播动作，搭配背景和歌词')]),
    ('AI 分镜 · 本机合成', [
        (c.SINGLE, 'picture', c.SINGLE, '1 张主题插画，缓慢推进'),
        (c.PV, 'picture', c.PV, f'{COUNTS["pv"]} 镜 · 跟随乐句切换插画'),
        (c.MV, 'cut', c.MV, f'{COUNTS["mv"]} 镜 · 用连续画面讲故事'),
        (c.OP, 'copy', c.OP, f'{COUNTS["op"]} 镜 · 按节拍切换动作姿势')])]
COVERS = [
    ('AI 绘制', [
        (c.BACKGROUND, 'picture', 'AI 背景 ＋ 原人物', '按曲意画空景，本机贴上抠像'),
        (c.PORTRAIT, 'pen', 'AI 人设插画', '参考人设和曲意，重绘人物与场景')]),
    ('本地制作', [
        (FRAME, 'play', FRAME, '从录播中选画面并加标题'),
        (c.GRADIENT, 'copy', '渐变底色 ＋ 原人物', '单色渐变，本机贴上抠像'),
        (c.FIXED, 'window', '固定背景图', '使用完整底图，不再叠加人物')])]


def available(key,*,authorized,reference,cutout,background,ai_background=False,budget=9):
    # Credentials affect execution, never the performer's consent or preferences.
    video={c.LIVE,c.CONCERT,c.RADIO,c.PLAYER}
    covers={FRAME}
    if ai_background and budget:
        video.add(c.STAGE)
        if cutout:
            video.add(c.AIR)
            if budget>=3:video.add(c.CYCLE)
            covers.add(c.BACKGROUND)
    if budget and authorized and c.PORTRAIT in c.policies(key or '自定义') and cover_design.usable(reference):
        video.update(m for k,m in MODES.items() if m in c.CHARACTER and COUNTS[k]<=budget)
        covers.add(c.PORTRAIT)
    if cutout:
        video.add(c.ACTOR)
        covers.add(c.GRADIENT)
    if background:
        video.add(c.BACKDROP)
        covers.add(c.FIXED)
    return video,covers


def indicator(checked):
    pix=QPixmap(36,36)
    pix.fill(Qt.transparent)
    p=QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QPen(QColor('#e8c78e' if checked else '#666d79'),2.5))
    p.drawEllipse(3,3,30,30)
    if checked:
        p.setBrush(QColor('#e8c78e'))
        p.drawEllipse(11,11,14,14)
    p.end()
    pix.setDevicePixelRatio(2)
    return pix


class Viewer(QDialog):
    """A read-only comparison, independent of the selection and production inputs."""
    def __init__(self,parent,entries,index=0):
        super().__init__(parent)
        self.entries=entries
        self.setWindowTitle('图片预览')
        self.setObjectName('profiles')
        screen=self.screen().availableGeometry()
        self.resize(min(920,screen.width()-60),min(708,screen.height()-80))
        layout=QVBoxLayout(self)
        layout.setContentsMargins(18,16,18,16)
        layout.setSpacing(12)
        self.title=heading('')
        self.number=label('','previewText')
        layout.addLayout(row(self.title,1,self.number))
        self.photo=label('')
        self.photo.setAlignment(Qt.AlignCenter)
        self.photo.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Ignored)
        layout.addWidget(self.photo,1)
        self.caption=label('','muted',True)
        controls=row((self.caption,1))
        if len(entries)>1:
            for text,key,step in [('上一张','Left',-1),('下一张','Right',1)]:
                move=lambda delta=step:self.select(self.index+delta)
                controls.addWidget(button(text,move))
                QShortcut(key,self).activated.connect(move)
        controls.addWidget(button('关闭',self.reject,'primary'))
        layout.addLayout(controls)
        self.select(index)

    def select(self,index):
        self.index=index%len(self.entries)
        name,path,caption=self.entries[self.index]
        self.title.setText(name)
        self.number.setText(f'{self.index+1:02}   /   {len(self.entries):02}')
        self.caption.setText(caption)
        self.current=cover_design.thumbnail(path,1920)
        self.fit()

    def fit(self):
        if self.current.isNull():
            self.photo.setText('图片已移动或无法读取')
            return
        scale=self.devicePixelRatioF()
        pix=self.current.scaled(self.photo.size()*scale,Qt.KeepAspectRatio,Qt.SmoothTransformation)
        pix.setDevicePixelRatio(scale)
        self.photo.setPixmap(pix)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.fit()


class Choice(QPushButton):
    def __init__(self,icon,name,description):
        super().__init__()
        self.setObjectName('format')
        self.setAccessibleName(name)
        self.setAccessibleDescription(description)
        self.setCursor(Qt.PointingHandCursor)
        self.setCheckable(True)
        self.setFixedHeight(48)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        mark=self.mark=label('')
        dot=label('')
        title=label(name,'option')
        def paint(active):
            title.setStyleSheet('color:'+('#f4d4a1' if active else '#e5e6e9'))
            mark.setPixmap(symbol(icon,'#edcd95' if active else '#aab2c0').pixmap(20,20))
            dot.setPixmap(indicator(active))
        self.toggled.connect(paint)
        paint(False)
        text=QVBoxLayout()
        text.setSpacing(1)
        text.addWidget(title)
        self.detail=label(description,'detail')
        text.addWidget(self.detail)
        layout=row(mark,text,1,dot)
        layout.setSpacing(13)
        layout.setContentsMargins(12,2,12,2)
        self.setLayout(layout)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)

    def add_sample(self,path,callback,video):
        pix=cover_design.thumbnail(path,192)
        if pix.isNull():return
        self.mark.hide()
        self.sample=button('',callback,'artSample')
        self.sample.setCursor(Qt.PointingHandCursor)
        self.sample.setToolTip('点击放大示例，不更改选择')
        self.sample.setAccessibleName('预览'+self.accessibleName())
        size=QSize(80,45) if video else QSize(92,69)
        self.sample.setFixedSize(size)
        self.sample.setIconSize(size)
        self.sample.setIcon(QIcon(pix))
        self.setFixedHeight(57 if video else 81)
        self.layout().setContentsMargins(7,4,12,4)
        self.layout().setSpacing(11)
        self.layout().insertWidget(0,self.sample)


class Choices(QButtonGroup):
    def __init__(self,parent,video=False,examples=None):
        super().__init__(parent)
        self.items={}
        self.legacy=''
        self.samples={}
        self.groups={}
        self.caption=label('','stamp')
        self.default_caption='新曲偏好' if video else '歌名和歌手由本机排版'
        self.fallback_caption='暂由 Agent 推荐' if video else '保留原偏好'
        self.panel=card(row(heading('视频形式' if video else '封面形式'),1,self.caption))
        layout=self.panel.layout()
        layout.setContentsMargins(14,13,14,12)
        layout.setSpacing(3)
        for group,options in (VIDEO if video else COVERS):
            header=QWidget()
            caption=label(group,'group')
            legend=row(caption,(divider(),1))
            legend.setContentsMargins(5,6,5,2)
            header.setLayout(legend)
            layout.addWidget(header)
            self.groups[options[0][0]]=header,caption,{option[0] for option in options}
            for key,icon,name,description in options:
                b=Choice(icon,name,description)
                self.items[key]=b
                self.addButton(b)
                b.setToolTip((c.VIDEO_GUIDES if video else c.COVER_GUIDES).get(key,description)
                             if key!=c.LOCAL else description)
                if examples and key in SAMPLES:
                    path=examples/(SAMPLES[key]+'.png')
                    if path.is_file():
                        b.add_sample(path,lambda k=key:self.open_sample(k),video)
                        if hasattr(b,'sample'):self.samples[key]=path
                layout.addWidget(b)
        layout.addStretch(1)

    def open_sample(self,key):
        keys=[k for k in self.samples if not self.items[k].isHidden()]
        if key not in keys:return
        entries=[(self.items[k].accessibleName()+'  ·  静态示例',self.samples[k],
                  self.items[k].accessibleDescription()) for k in keys]
        dialog=Viewer(self.panel,entries,keys.index(key))
        dialog.exec()
        dialog.deleteLater()

    def setCurrentText(self,value):
        self.legacy=value
        if value in self.items:
            self.items[value].setChecked(True)
        elif self.checkedButton():
            self.setExclusive(False)
            self.checkedButton().setChecked(False)
            self.setExclusive(True)

    def currentText(self):
        return next((k for k,b in self.items.items() if b.isChecked()),self.legacy)

    def restrict(self,allowed):
        self.caption.setText(self.default_caption if self.currentText() in allowed or self.currentText() not in self.items else self.fallback_caption)
        for key,b in self.items.items():
            # Filtering the view must not replace a stored preference on save.
            b.setEnabled(key in allowed)
            b.setVisible(key in allowed)
        for header,_,keys in self.groups.values():
            header.setVisible(bool(keys & allowed))

    def describe(self,key,text):
        b=self.items[key]
        b.detail.setText(text)
        b.setToolTip(text)
        b.setAccessibleDescription(text)
