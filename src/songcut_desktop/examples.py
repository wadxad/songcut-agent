"""Offline visual guide. Images here are references, never production inputs."""
from PySide6.QtCore import Qt,QSize,QRect
from PySide6.QtGui import QIcon,QPixmap,QColor,QFont,QPainter,QLinearGradient
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QLabel,QToolButton,QSizePolicy,
                               QListWidget,QListWidgetItem,QAbstractItemView,QButtonGroup)
from . import core as c
from .design import label,heading,hint,button,row,card

# Each group has a source caption, practical requirements and ordered frames.
GUIDES={
    **{m:(m,c.VIDEO_GUIDES[m],[(m,m)]) for m in (c.PLAYER,c.ACTOR,c.BACKDROP,c.SINGLE,c.AIR,c.CYCLE)},
    c.STAGE:('框选人物与录播原画对比',
             '选好背景后点「调整取景」。框住主播，避开榜单和旧字幕，再看带声小样。',
             [('framed','横屏框选'),('live1','对照原画'),('framed_portrait','竖屏框选')]),
    c.LIVE:('直播原画',
            '只需录播。直播背景、弹幕和提示条都会保留，想加歌词可勾选「烧录字幕」。',
            [('live1','原画')]),
    c.CONCERT:('乐队现场样片',
               '适合路演、乐队和实拍演出。准备校时歌词，不需要抠像或背景图。',
               [('concert1','现场字幕')]),
    c.RADIO:('Agent 电台版',
             '准备歌名、主播名和歌词。选好特写位置，进度指针和音量条跟着录音变化。',
             [('radio1','电台双栏')]),
    c.PV:('多图插画样片',
          '至少 2 张原画。用环境、人物和道具特写换景，适合突出歌曲氛围。',
          [('pv1','环境与人物'),('pv2','道具特写'),('pv3','舞台近景')]),
    c.MV:('叙事样片',
          '至少 3 张原画。让同一个物件串起开场、转折和结局，按剧情指定切镜时间。',
          [('mv1','电话响起'),('mv2','拿起听筒'),('mv3','沉入水中')]),
    c.OP:('动作分解参考',
          '至少 3 张不同姿势的原画。按动作顺序排好，透明人物 PNG 还需要独立底图。',
          [('op1','望向灯光'),('op2','伸手触灯'),('op3','抬头')]),
    c.PORTRAIT:('封面排版参考','在资料与人设勾选授权并选好人设图。歌名和歌手由本机排版。',[('portrait','人设插画')]),
    c.GRADIENT:('本地制作','只需要抠像文件夹。',[('compose','渐变底色')]),
    c.FIXED:('本地制作','选择已含人物的底图，并在一侧给歌名留白。',[('local','固定背景')]),
    c.BACKGROUND:('Agent 封面','适合只有透明人物 PNG 的情况。画好场景后可复用底图，换人物时不用重新生图。',[('background','背景合成')]),
    c.COMPOSE:('封面排版参考','人物放在背景留白的一侧。标题会排在另一侧，先检查人物有没有挡住场景主体。',[('compose','本机排版')]),
    c.LOCAL:('已有投稿封面','准备带有歌名、署名的 4∶3 成品图。请核对文字和裁切边缘。',[('local','成品导入')])
}
TITLES={c.PORTRAIT:'AI 整张绘制',c.BACKGROUND:'AI 只画背景',c.COMPOSE:'本地合成',c.LOCAL:'导入成品封面'}


def picture(key,width=0):
    """Layout diagrams drawn with Qt, independent of performer material."""
    mode,caption=next((m,label) for m,(_,_,items) in GUIDES.items() for name,label in items if name==key)
    cover=mode in c.COVER_GUIDES
    w,h=(960,720) if cover else (960,540)
    pix=QPixmap(w,h)
    q=QPainter(pix)
    q.setRenderHint(QPainter.Antialiasing)
    try:
        colors=[('#233956','#25646b'),('#39315e','#80528e'),('#681d3b','#271a30')]
        a,b=colors[2 if mode==c.RADIO else list(GUIDES).index(mode)%2]
        gradient=QLinearGradient(0,0,w,h)
        gradient.setColorAt(0,QColor(a))
        gradient.setColorAt(1,QColor(b))
        q.fillRect(pix.rect(),gradient)
        def block(x,y,dx,dy,text,color,size):
            q.setPen(Qt.NoPen)
            q.setBrush(QColor(color))
            q.drawRoundedRect(x,y,dx,dy,16,16)
            q.setPen(QColor('#f3fafb'))
            q.setFont(QFont('Microsoft YaHei UI',size,QFont.Bold))
            q.drawText(QRect(x,y,dx,dy),Qt.AlignCenter,text)
        if cover:
            block(515,48,395,620,'人物主体','#407f91',29)
            block(46,224,445,134,'《歌曲名》','#293455',39)
            block(86,380,300,75,'演唱者','#314969',22)
        elif mode in (c.PLAYER,c.ACTOR,c.BACKDROP,c.SINGLE,c.AIR,c.CYCLE):
            block(128,55,704,338,mode,'#315072',34)
        elif mode==c.RADIO:
            block(42,58,378,340,'现场特写','#813951',29)
            block(448,100,460,160,'FM   /   歌曲名','#56253c',30)
            for i in range(35):
                q.fillRect(454+i*13,300,3,42 if i%5==0 else 20,QColor('#f8c89b'))
        elif mode in c.ILLUSTRATED:
            for i,(_,label) in enumerate(GUIDES[mode][2]):
                block(35+302*i,64,282,338,label,'#237e85' if label==caption else '#3a456a',23)
        else:
            block(36,38,888,374,'现场原画' if mode!=c.STAGE else '背景                                      ','#414a74',26)
            if mode==c.STAGE:
                block(351,65,258,330,'人物取景','#288080',28)
        if not cover:
            block(112,434,736,74,'校时歌词' if mode!=c.LIVE else '原声  ·  字幕可选','#1b2336',24)
    finally:
        q.end()
    return pix.scaledToWidth(width,Qt.SmoothTransformation) if width else pix


def thumbnail(key,callback):
    b=QToolButton()
    b.setCursor(Qt.PointingHandCursor)
    b.setFixedSize(100,59)
    b.setIconSize(QSize(96,54))
    b.setStyleSheet('QToolButton{padding:0;background:#162940;border:2px solid #162940;border-radius:5px;}'
                    'QToolButton:hover,QToolButton:checked{border-color:#12a291;}')
    b.clicked.connect(lambda checked=False:callback())
    if key:b.setIcon(QIcon(picture(key,192)))
    return b


def set_thumbnail(btn,mode):
    if btn.property('mode')==mode:return
    btn.setProperty('mode',mode)
    pix=picture(GUIDES[mode][2][0][0],192)
    btn.setIcon(QIcon(pix))
    btn.setText('示例' if pix.isNull() else '')
    btn.setToolTip('查看「'+mode+'」大图及其他形式')
    btn.setAccessibleName('查看'+mode+'示例')


class Picture(QLabel):
    def __init__(self,click=None):
        super().__init__()
        self.original=QPixmap()
        self.callback=click
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(220,165)
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding)
        self.setStyleSheet('background:#102032;border-radius:8px;color:#ffffff;')
        if click:
            self.setCursor(Qt.PointingHandCursor)
            self.setToolTip('点击放大')
    def fit(self):
        if self.original.isNull():self.setText('选择一种形式查看布局。')
        else:self.setPixmap(self.original.scaled(self.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))
    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.fit()
    def mouseReleaseEvent(self,event):
        if self.callback and event.button()==Qt.LeftButton:self.callback()
        super().mouseReleaseEvent(event)


class Gallery(QDialog):
    def __init__(self,parent,t,cover=False):
        super().__init__(parent)
        self.artist=t['artist']
        self.selection=[t['video_mode'],c.art_policy(t)]
        self.initial=self.selection.copy()
        self.previous=t.get('rendered_mode') and t.get('video')
        self.setWindowTitle('视频形式与封面示例')
        area=self.screen().availableGeometry()
        self.resize(min(1030,area.width()-36),min(748,area.height()-48))
        self.setStyleSheet('QDialog{background:#f2f5f9;} QListWidget#styles{background:white;padding:4px;}'
                           'QListWidget#styles::item{padding:6px;margin:1px;border-radius:6px;}'
                           'QListWidget#styles::item:selected{background:#d9f3ed;color:#05665d;}')
        layout=QVBoxLayout(self)
        layout.setContentsMargins(18,15,18,15)
        layout.setSpacing(10)
        self.tabs=[button('视频形式',lambda:self.select_tab(0),'nav'),
                   button('投稿封面',lambda:self.select_tab(1),'nav')]
        for b in self.tabs:b.setCheckable(True)
        layout.addLayout(row(*self.tabs,1,label('本地图片示例   ·   浏览不会调用模型','muted')))
        self.list=QListWidget()
        self.list.setObjectName('styles')
        self.list.setFixedWidth(277)
        self.list.setIconSize(QSize(94,53))
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list.currentRowChanged.connect(self.choose)
        self.title=heading('')
        self.caption=hint('')
        self.description=hint('')
        self.tips=hint('')
        self.tips.setStyleSheet('background:#eaf6f3;color:#075c54;border-radius:7px;padding:9px 12px;')
        self.picture=Picture(self.enlarge)
        self.group=QButtonGroup(self)
        self.chapters=[]
        strip=row()
        for i in range(3):
            b=thumbnail(None,lambda i=i:self.show_frame(i))
            b.setCheckable(True)
            self.group.addButton(b)
            self.chapters.append(b)
            strip.addWidget(b)
        self.frame_title=label('','muted')
        strip.addStretch()
        strip.addWidget(self.frame_title)
        detail=card(row(self.title,1,button('放大查看',self.enlarge)),(self.picture,1),self.caption,strip,self.description,self.tips)
        detail.layout().setSpacing(8)
        detail.setMinimumWidth(430)
        layout.addLayout(row(self.list,(detail,1)),1)
        self.summary=hint('')
        self.apply=button('应用到这首歌',self.accept,'primary')
        layout.addLayout(row((self.summary,1),button('关闭',self.reject),self.apply))
        self.select_tab(int(cover))

    def select_tab(self,index):
        self.index=index
        for j,b in enumerate(self.tabs):b.setChecked(j==index)
        self.keys=list(c.VIDEO_GUIDES) if index==0 else c.policies(self.artist)
        self.list.blockSignals(True)
        self.list.clear()
        for k in self.keys:
            preview=picture(GUIDES[k][2][0][0],188)
            item=QListWidgetItem(QIcon(preview),TITLES.get(k,k))
            item.setSizeHint(QSize(242,72))
            item.setToolTip(k)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.list.setCurrentRow(self.keys.index(self.selection[index]))

    def choose(self,n):
        if n<0:return
        key=self.keys[n]
        self.selection[self.index]=key
        self.title.setText(key)
        caption,tips,self.frames=GUIDES[key]
        self.caption.setText(caption)
        self.description.setText(c.video_guide(self.artist,key) if self.index==0 else c.COVER_GUIDES[key])
        self.tips.setText(tips)
        for i,b in enumerate(self.chapters):
            b.setVisible(i<len(self.frames) and len(self.frames)>1)
            if i<len(self.frames):
                name,desc=self.frames[i]
                b.setIcon(QIcon(picture(name,192)))
                b.setToolTip(desc)
                b.setAccessibleName(desc)
        self.show_frame(0)
        self.summary.setText('  /  '.join(self.selection)+
            ('\n更换视频形式后需重新导出，旧成片文件保留。' if self.previous and self.initial[0]!=self.selection[0] else ''))
        self.apply.setEnabled(self.selection!=self.initial)

    def show_frame(self,index):
        key,desc=self.frames[index]
        self.chapters[index].setChecked(True)
        self.frame_title.setText(f'{index+1} / {len(self.frames)}    {desc}' if len(self.frames)>1 else '')
        self.frame_title.setVisible(len(self.frames)>1)
        self.picture.original=picture(key)
        self.picture.fit()

    def enlarge(self):
        dlg=QDialog(self)
        dlg.setWindowTitle(self.title.text()+'  ·  '+self.caption.text())
        screen=self.screen().availableGeometry()
        dlg.resize(min(1280,screen.width()-60),min(940,screen.height()-60))
        pane=Picture(dlg.accept)
        pane.original=self.picture.original
        pane.setToolTip('点击图片或按 Esc 返回')
        QVBoxLayout(dlg).addWidget(pane)
        dlg.exec()
