"""Persistent recording desk sharing the desktop player's source, volume and clock."""

from PySide6.QtCore import Qt, QTimer, QUrl, QProcess, QSignalBlocker
from PySide6.QtGui import QColor, QImage, QPixmap, QPainter, QPen
from PySide6.QtWidgets import (QFrame, QVBoxLayout, QHBoxLayout, QSizePolicy, QLineEdit,
                               QComboBox, QSlider, QLabel, QButtonGroup, QWidget, QStyle, QStyledItemDelegate, QStyleOptionViewItem)

from . import core as c, recognition, selection
from .cut_timeline import CutTimeline
from .design import row, button, label, symbol


def compact(ms):
    seconds=max(0,ms)//1000
    return f'{seconds//60:02}:{seconds%60:02}'


def state(part,note):
    scores=part.get('ced') or {}
    verdict=note or part
    if part.get('verdict')=='不选':
        return '初筛不选'
    if recognition.different_songs(part):
        return '疑似连唱'
    if verdict.get('talk') in ('短句','频繁') or scores.get('overlap'):
        return '有插话' if note else '疑似插话'
    if verdict.get('integrity')=='可能缺段':
        return '可能缺段'
    if scores.get('risk') or part['end']-part['start']>=480000:
        return '建议试听'
    return verdict.get('integrity') or part.get('verdict') or '待试听'


class SongDelegate(QStyledItemDelegate):
    """Keep standard check hit testing and keyboard navigation."""
    def paint(self,p,option,index):
        col=index.column()
        active=bool(option.state & QStyle.State_Selected)
        if col in (1,4,5):
            opt=QStyleOptionViewItem(option)
            self.initStyleOption(opt,index)
            opt.text=''
            opt.widget.style().drawControl(QStyle.CE_ItemViewItem,opt,p,opt.widget)
        else:
            super().paint(p,option,index)
        r=option.rect
        x,y=r.left()+5,r.center().y()
        p.save()
        p.setRenderHint(QPainter.Antialiasing)
        font=option.font
        if col==0:
            if active:
                p.fillRect(r.left(),r.top(),3,r.height()-1,QColor('#d7b47f'))
            if index.data(Qt.CheckStateRole)==Qt.Checked.value:
                p.setPen(QPen(QColor('#231e19'),1.9,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
                p.drawLine(x+4,y,x+7,y+3)
                p.drawLine(x+7,y+3,x+12,y-3)
        elif col==1:
            title,_,artist=index.data().partition('  /  ')
            font.setPixelSize(14)
            font.setBold(True)
            p.setFont(font)
            p.setPen(QColor('#edd2a2' if active else '#ededef'))
            p.drawText(x,y+5-(8 if artist else 0),p.fontMetrics().elidedText(title,Qt.ElideRight,r.width()-12))
            if artist:
                font.setPixelSize(11)
                font.setBold(False)
                p.setFont(font)
                p.setPen(QColor('#adb0b9'))
                p.drawText(x,y+15,p.fontMetrics().elidedText(artist,Qt.ElideRight,r.width()-12))
        elif col in (4,5):
            color=index.data(Qt.ForegroundRole).color()
            font.setPixelSize(12)
            p.setFont(font)
            p.setPen(Qt.NoPen)
            if col==4:
                p.setBrush(color)
                p.drawEllipse(x,y-3,6,6)
                x+=12
            elif color.name()=='#ecae82':
                p.setBrush(QColor('#463328'))
                p.drawRoundedRect(x-4,y-11,p.fontMetrics().horizontalAdvance(index.data())+10,22,5,5)
            p.setPen(color)
            p.drawText(x,y+5,index.data())
        p.restore()


class Monitor(QLabel):
    """Mirror the existing player, without opening a second decoder or audio output."""
    def __init__(self,chat):
        super().__init__('录播预览')
        self.chat=chat
        self.setObjectName('monitor')
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.setFixedHeight(175)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip('点击播放或暂停')
        self.image=None
        self.poster=QProcess(self)
        self.poster.setStandardErrorFile(QProcess.nullDevice())
        self.poster.finished.connect(self.poster_ready)
        self.delay=QTimer(self)
        self.delay.setSingleShot(True)
        self.delay.timeout.connect(self.load_poster)
        chat.host.screen.videoSink().videoFrameChanged.connect(self.show_frame)

    def reset(self):
        self.image=None
        self.setText('录播预览')
        self.delay.stop()
        if self.poster.state()!=QProcess.NotRunning:
            self.poster.kill()
            self.poster.waitForFinished(500)

    def load_poster(self):
        h=self.chat.host
        if h.player.isPlaying() or not h.t or not self.isVisible():return
        self.poster.start('ffmpeg',['-nostdin','-v','error','-ss',f'{self.at/1000:.3f}',
                           '-i',h.t['source'],'-frames:v','1','-vf','scale=720:-2',
                           '-f','image2pipe','-vcodec','mjpeg','pipe:1'])

    def poster_ready(self,code,status):
        data=bytes(self.poster.readAllStandardOutput())
        if not code and status==QProcess.NormalExit and not self.chat.host.player.isPlaying():
            self.image=QImage.fromData(data)
            self.render_frame()

    def preview(self,pos):
        self.reset()
        self.at=pos
        self.delay.start(170)

    def show_frame(self,frame):
        h=self.chat.host
        if (not self.isVisible() or not h.chatting() or not h.t or not frame.isValid()
                or h.player.source()!=QUrl.fromLocalFile(h.t['source'])):
            return
        if not h.preview_bound or self.delay.isActive():return
        self.image=frame.toImage()
        self.render_frame()

    def render_frame(self):
        if self.image is not None and not self.image.isNull():
            self.setPixmap(QPixmap.fromImage(self.image.scaled(self.size(),Qt.KeepAspectRatio,
                                                               Qt.SmoothTransformation)))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if not self.chat.desk.single:
            self.setFixedHeight(min(260,max(110,min(self.chat.height()//4,round(self.width()*9/16)))))
        self.render_frame()

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton and self.chat.desk.wave and not self.chat.host.busy:
            self.chat.desk.toggle()


IN_COLOR='#8ad4c3'
OUT_COLOR='#e7bf83'


class Timecode(QLineEdit):
    """An editable absolute cut position, with keyboard nudges."""
    def __init__(self,desk,tail):
        super().__init__()
        self.desk=desk
        self.tail=tail
        self.setObjectName('cutTime')
        self.setAccessibleName('终点时间' if tail else '起点时间')
        self.setToolTip('输入录播时间，回车预览。↑ ↓ 微调 0.1 秒，按住 Shift 调整 1 秒。')
        self.setFixedWidth(105)
        self.setMaxLength(15)
        self.setAlignment(Qt.AlignCenter)
        self.editingFinished.connect(self.commit)

    def commit(self):
        if not self.desk.wave or not self.isModified():return
        self.setModified(False)
        try:
            self.desk.trim(self.tail,c.parse_time(self.text()))
        except (ValueError,OverflowError):
            self.desk.notice('请输入有效时间，例如 00:03:15.500。')
        self.desk.refresh_edges()

    def keyPressEvent(self,event):
        if self.desk.wave:
            if event.key()==Qt.Key_Escape:
                self.desk.refresh_edges()
                self.desk.wave.setFocus()
                return
            if event.key() in (Qt.Key_Up,Qt.Key_Down):
                step=1000 if event.modifiers() & Qt.ShiftModifier else 100
                self.desk.nudge(self.tail,step if event.key()==Qt.Key_Up else -step)
                return
        super().keyPressEvent(event)


class CutEdge(QFrame):
    def __init__(self,desk,tail):
        super().__init__()
        self.setObjectName('outPoint' if tail else 'inPoint')
        caption='终点' if tail else '起点'
        color=OUT_COLOR if tail else IN_COLOR
        self.time=Timecode(desk,tail)
        self.listen=button(caption,lambda:desk.audition(tail),'edgeListen')
        self.listen.setIcon(symbol('play',color))
        self.listen.setToolTip('试听最后 8 秒' if tail else '试听开头 8 秒')
        self.listen.setAccessibleName('试听'+caption)
        self.back=button('−',lambda:desk.nudge(tail,-100),'tick')
        self.forward=button('＋',lambda:desk.nudge(tail,100),'tick')
        for btn,action in ((self.back,'提前'),(self.forward,'延后')):
            btn.setAutoRepeat(True)
            btn.setAutoRepeatInterval(90)
            btn.setFixedSize(22,24)
            btn.setAccessibleName(caption+action+' 0.1 秒')
            btn.setToolTip(btn.accessibleName()+'，长按连续调整')
        self.mark=button('O' if tail else 'I',lambda:desk.mark(tail),'setPoint')
        self.mark.setToolTip('以播放位置设为'+caption+'  ·  波形区按 '+self.mark.text())
        self.mark.setAccessibleName('以播放位置设为'+caption)
        self.mark.setFixedSize(23,23)
        group=row(self.listen,self.back,self.time,self.forward,self.mark)
        group.setSpacing(2)
        group.setContentsMargins(4,4,5,4)
        self.setLayout(group)

    def compact(self,width):
        self.mark.setVisible(width>=670)
        self.back.setVisible(width>=610)
        self.forward.setVisible(width>=610)
        self.listen.setText(('终点' if self.time.tail else '起点') if width>=510 else '')
        self.time.setFixedWidth(106 if width>=510 else 99)


class DeckWave(CutTimeline):
    def __init__(self,*args):
        super().__init__(*args)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setFixedHeight(94)
        self.setToolTip('点击跳听。拖手柄到边缘停住可继续向外扩展。按 I 设起点，O 设终点，空格播放或暂停。')

    def keyPressEvent(self,event):
        if not event.modifiers():
            if event.key() in (Qt.Key_I,Qt.Key_O):
                self.parent_desk.mark(event.key()==Qt.Key_O)
                return
            if event.key()==Qt.Key_Space:
                self.parent_desk.toggle()
                return
        super().keyPressEvent(event)

    def handle_at(self,pos):
        a,b=map(self.x_at,self.region)
        if 20<=pos.y()<=self.height()-5:
            left,right=abs(pos.x()-a),abs(pos.x()-b)
            if min(left,right)<=7:
                return 'start' if left<right else 'end'
        return 'playhead'

    def paintEvent(self,event):
        p=QPainter(self)
        middle=self.height()//2+7
        bottom=self.height()-10
        start,end=map(self.x_at,self.region)
        cursor=self.x_at(self.value())
        font=p.font()
        font.setFamily('Consolas')
        font.setPixelSize(11)
        p.setFont(font)
        p.setPen(QColor('#9a9faa'))
        span=self.maximum()-self.minimum()
        step=next((v for v in (1000,2000,5000,10000,15000,30000,60000,120000,300000,600000)
                   if v*self.width()>=span*82),1800000)
        tick=step//5
        for ms in range((self.minimum()+tick-1)//tick*tick,self.maximum()+1,tick):
            x=self.x_at(ms)
            major=ms%step==0
            p.drawLine(x,15 if major else 19,x,21)
            if major and 24<=x<=self.width()-24:
                p.drawText(x-25,0,50,15,Qt.AlignCenter,compact(ms))
        p.fillRect(self.pad,24,self.width()-2*self.pad,bottom-24,QColor('#22252b'))
        p.fillRect(start,24,end-start,bottom-24,QColor('#34312c'))
        p.fillRect(start,24,max(0,min(cursor,end)-start),bottom-24,QColor('#3e382e'))
        for x in range(self.pad,self.width()-self.pad,3):
            if not self.origin<=self.time_at(x)<self.wave_end:continue
            i=max(0,(self.time_at(x)-self.origin)//20)
            j=max(i+1,(self.time_at(x+3)-self.origin)//20)
            peak=max(self.peaks[i:j],default=0)
            height=round((middle-28)*(peak/128)**.62)
            color=('#f3d6a0' if x<cursor else '#c2ab85') if start<=x<=end else '#606571'
            p.fillRect(x,middle-height,2,2*height+1,QColor(color))
        if self.cue is not None:
            x=self.x_at(self.cue)
            p.setPen(QPen(QColor('#f09d72'),2,Qt.DashLine))
            p.drawLine(x,23,x,bottom+1)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        for x,color in ((start,IN_COLOR),(end,OUT_COLOR)):
            p.fillRect(x-1,22,2,bottom-20,QColor(color))
            p.setBrush(QColor(color))
            p.drawRoundedRect(x-6,middle-13,12,26,4,4)
            for dx in (-2,1):p.fillRect(x+dx,middle-6,1,12,QColor('#282b2d'))
        p.fillRect(cursor,19,1,bottom-15,QColor('#fffaf1'))
        p.setBrush(QColor('#fffaf1'))
        p.drawRoundedRect(cursor-4,17,9,6,2,2)
        p.end()


class Workbench(QFrame):
    def __init__(self,chat):
        super().__init__()
        self.chat=chat
        self.host=h=chat.host
        self.setObjectName('desk')
        self.setMinimumWidth(410)
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding)
        self.project=None
        self.single=False
        self.wave=None
        self.key=None
        self.part=None
        self.drafts={}
        self.layout_=layout=QVBoxLayout(self)
        layout.setContentsMargins(16,15,16,12)
        layout.setSpacing(10)
        self.count=label('','dim')
        self.search=QLineEdit()
        self.search.setPlaceholderText('搜索歌名或原唱')
        self.search.setClearButtonEnabled(True)
        self.search.setObjectName('trackSearch')
        self.search.setMaximumWidth(211)
        self.search.setMinimumWidth(80)
        self.search.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.search.textChanged.connect(self.filter_rows)
        self.left=button('项目',lambda:self.fold(chat.rail),'edge')
        self.right=button('助手',lambda:self.fold(chat.column),'edge')
        self.left.setToolTip('显示或收起项目栏')
        self.right.setToolTip('显示或收起视频和助手')
        self.library=QWidget()
        library=QVBoxLayout(self.library)
        library.setContentsMargins(0,0,0,0)
        library.setSpacing(10)
        library.addLayout(row(self.left,label('歌曲工作台','deskTitle'),self.count,1,self.search,self.right))
        layout.addWidget(self.library)
        self.clip_header=QWidget()
        self.clip_note=label('','dim')
        self.clip_note.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.close_cut=button('收起',chat.close_cut,'edge')
        self.clip_header.setLayout(row(label('单曲切点','deskTitle'),(self.clip_note,1),self.close_cut))
        self.clip_header.layout().setContentsMargins(0,0,0,0)
        self.clip_header.hide()
        layout.addWidget(self.clip_header)
        self.group=QButtonGroup(self)
        self.tabs=[]
        self.names=['全部','待识曲','有插话','已勾选']
        filters=QHBoxLayout()
        filters.setSpacing(4)
        for i,name in enumerate(self.names):
            btn=button(name,lambda i=i:self.change_filter(i),'tabFilter')
            btn.setCheckable(True)
            self.group.addButton(btn,i)
            filters.addWidget(btn)
            self.tabs.append(btn)
        self.tabs[0].setChecked(True)
        filters.addStretch()
        self.all=button('全选',self.select_visible,'edge')
        self.details=button('详情',self.toggle_details,'edge')
        self.details.setCheckable(True)
        filters.addWidget(self.all)
        filters.addWidget(self.details)
        library.addLayout(filters)
        self.slot=QVBoxLayout()
        layout.addLayout(self.slot,1)
        self.empty=label('在右侧告诉助手“自动歌切”','dim')
        self.empty.setAlignment(Qt.AlignCenter)
        self.emptyBox=QWidget()
        blank=QVBoxLayout(self.emptyBox)
        blank.addStretch()
        blank.addWidget(self.empty)
        blank.addStretch()
        self.slot.addWidget(self.emptyBox)
        self.selection=label('','selectionContext')
        self.selection.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.clear=button('×',self.uncheck,'clearContext')
        self.clear.setFixedSize(22,22)
        self.clear.setAccessibleName('清空勾选')
        self.clear.setToolTip('取消全部勾选，保留歌曲')
        self.context=QFrame()
        self.context.setObjectName('context')
        context=row((self.selection,1),self.clear)
        context.setContentsMargins(8,2,3,2)
        self.context.setLayout(context)
        self.context.hide()
        self.deck=QFrame()
        self.deck.setObjectName('deck')
        deck=QVBoxLayout(self.deck)
        deck.setContentsMargins(12,9,12,9)
        deck.setSpacing(3)
        self.prev=button('‹',lambda:self.move_row(-1),'skip')
        self.next=button('›',lambda:self.move_row(1),'skip')
        self.play=button('',self.toggle,'deckPlay')
        for btn,tip in ((self.prev,'上一首'),(self.next,'下一首'),(self.play,'播放或暂停')):
            btn.setFixedSize(32,32)
            btn.setToolTip(tip)
            btn.setAccessibleName(tip)
        self.title=label('','trackName')
        self.title.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.clock=label('','deckClock')
        self.speed=QComboBox()
        self.speed.addItems(['0.75×','1.0×','1.25×','1.5×','2.0×'])
        self.speed.setCurrentIndex(1)
        self.speed.currentIndexChanged.connect(lambda i:h.player.setPlaybackRate([.75,1,1.25,1.5,2][i]))
        self.volume=QSlider(Qt.Horizontal)
        self.volume.setRange(0,100)
        self.volume.setValue(h.volume.value())
        self.volume.setFixedWidth(70)
        self.volume.valueChanged.connect(h.volume.setValue)
        h.volume.valueChanged.connect(self.volume.setValue)
        self.sound=button('静音',self.mute,'edge')
        self.repeat=button('循环',lambda:None,'edge')
        self.repeat.setCheckable(True)
        deck.addLayout(row(self.prev,self.play,self.next,(self.title,1),self.clock,self.repeat,self.speed,self.sound,self.volume))
        self.earlier=button('',lambda:self.wave.extend(False),'rangeView')
        self.later=button('',lambda:self.wave.extend(True),'rangeView')
        self.expand=button('展开波形',self.resize_wave,'rangeView')
        self.expand.setCheckable(True)
        self.expand.setToolTip('双击歌曲也可在这里展开波形')
        self.before=label('','deckClock')
        self.after=label('','deckClock')
        deck.addLayout(row(self.earlier,self.before,1,self.expand,1,self.after,self.later))
        self.track=QVBoxLayout()
        deck.addLayout(self.track)
        self.begin=CutEdge(self,False)
        self.end=CutEdge(self,True)
        self.duration=label('','cutLength')
        self.duration.setAlignment(Qt.AlignCenter)
        self.undo=button('撤销',self.revert,'revert')
        self.save=button('保存',self.save_trim,'gold')
        self.save.setToolTip('保存当前歌曲的切点，原录播不变')
        self.save.setAccessibleName('保存切点')
        self.save.hide()
        controls=row(self.begin,1,self.duration,self.undo,self.save,1,self.end)
        controls.setSpacing(4)
        deck.addLayout(controls)
        layout.addWidget(self.deck)
        self.deck.hide()
        h.player.playbackStateChanged.connect(self.play_state)
        h.slider.valueChanged.connect(self.position)
        self.play_state()
        self.hide()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.begin.compact(self.width())
        self.end.compact(self.width())
        self.duration.setVisible(self.width()>=735 and self.key not in self.drafts)
        self.volume.setVisible(self.width()>=670)
        self.sound.setVisible(self.width()>=570)
        self.speed.setVisible(self.width()>=520)
        self.repeat.setVisible(self.width()>=475)
        self.before.setVisible(self.width()>=560)
        self.after.setVisible(self.width()>=560)
        self.count.setVisible(self.width()>=550)
        self.all.setVisible(self.width()>=495)
        if self.chat.picker:
            self.chat.picker.fit_list()

    def fold(self,widget):
        widget.setVisible(widget.isHidden())
        self.chat.fit_panels()

    def resize_wave(self):
        expanded=self.expand.isChecked()
        self.expand.setText('收起波形' if expanded else '展开波形')
        if self.wave:self.wave.setFixedHeight(158 if expanded else 94)

    def show_range(self,lo,hi):
        left,right=self.wave.bounds
        self.before.setText(c.clock(lo).split('.')[0])
        self.after.setText(c.clock(hi).split('.')[0])
        for btn,remaining,limit,caption,edge in (
                (self.earlier,lo-left,left,'← 向前','录播开头' if not left else '上一首终点'),
                (self.later,right-hi,right,'向后','录播结尾' if right==self.host.t['duration'] else '下一首起点')):
            btn.setEnabled(remaining>0)
            amount=' 30 秒' if remaining>=30000 else '至边界'
            btn.setText(caption+amount+(' →' if btn is self.later else '') if remaining else edge)
            btn.setToolTip('只扩展可试听的波形，不改切点。最远到'+edge+' '+c.clock(limit))

    def edit(self,number):
        picker=self.chat.picker
        if number not in picker.visible_numbers:
            self.tabs[0].setChecked(True)
            self.search.clear()
            self.change_filter(0)
            picker=self.chat.picker
        item=picker.items[number-1]
        picker.songs.setCurrentItem(item)
        picker.songs.scrollToItem(item)
        self.expand.setChecked(True)
        self.resize_wave()
        self.wave.setFocus()
        if c.interval(self.part) in self.host.existing():
            self.notice('已建单曲，双击左侧对应的单曲即可在底部调整切点。')

    def set_single(self,active):
        if active==self.single:return
        self.single=active
        self.library.setVisible(not active)
        self.clip_header.setVisible(active)
        self.prev.setVisible(not active)
        self.next.setVisible(not active)
        self.emptyBox.setVisible(not active and not self.chat.picker)
        monitor=self.chat.monitor
        if active:
            self.slot.addWidget(monitor,1)
            monitor.setMinimumHeight(100)
            monitor.setMaximumHeight(16777215)
            monitor.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding)
            self.expand.setChecked(True)
            self.clip_note.setText('拖动两侧手柄，试听后保存')
        else:
            self.chat.column.layout().insertWidget(0,monitor)
            monitor.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
            monitor.setFixedHeight(175)
        monitor.setVisible(active or self.chat.compact)

    def focus_clip(self):
        t=self.host.t
        self.focus_part(t,None,(0,t['duration']),None)
        if self.key in self.drafts:self.clip_note.setText('切点未保存')

    def reset(self,key):
        self.project=key
        self.stop_wave()
        self.chat.monitor.reset()
        self.drafts.clear()
        self.tabs[0].setChecked(True)
        self.search.clear()
        self.details.setChecked(False)
        self.speed.setCurrentIndex(1)
        self.repeat.setChecked(False)
        self.expand.setChecked(False)

    def stop_wave(self):
        if self.wave:
            self.wave.shutdown()
            self.track.removeWidget(self.wave)
            self.wave.hide()
            self.wave.deleteLater()
            self.wave=None
        self.key=self.part=None
        self.deck.hide()

    def change_filter(self,index):
        picker=self.chat.picker
        if picker and picker.flags:
            self.chat.set_picker({},preserve=True)
        self.filter_rows()

    def filter_rows(self):
        picker=self.chat.picker
        if not picker:
            return
        term=self.search.text().strip().casefold()
        selected=set(picker.selected())
        sets=[set(range(1,len(picker.parts)+1)),picker.pending,picker.speech,selected]
        visible=picker.base_numbers & sets[max(0,self.group.checkedId())]
        if term:
            visible={n for n in visible if term in picker.items[n-1].text(1).casefold() or
                     term==str(n) or term==f'{n:02}'}
        picker.visible_numbers=visible
        for i,item in enumerate(picker.items,1):
            item.setHidden(i not in visible)
        if not visible:
            self.host.pause_preview()
            self.chat.monitor.reset()
            self.stop_wave()
            picker.show_status('没有符合条件的歌曲，试试其他筛选或清空搜索。')
        else:
            if picker.songs.currentItem() not in [picker.items[n-1] for n in visible]:
                picker.songs.setCurrentItem(picker.items[min(visible)-1])
            picker.show_status('')
            self.focus()
        self.toggle_details()
        self.sync_count()

    def toggle_details(self):
        p=self.chat.picker
        if p:
            p.info.setVisible(self.details.isChecked() and bool(p.visible_numbers))

    def sync_count(self):
        p=self.chat.picker
        n=len(p.selected()) if p else 0
        counts=(len(p.parts),len(p.pending),len(p.speech),n) if p else (0,0,0,0)
        for i,tab in enumerate(self.tabs):
            tab.setText(f'{self.names[i]} {counts[i]}')
        self.count.setText(f'{counts[0]} 首')
        self.search.setEnabled(bool(p))
        self.emptyBox.setVisible(not p and not self.single)
        self.context.setVisible(n>0)
        if n:
            ids='、'.join(f'{i:02}' for i in p.selected())
            self.selection.setText(f'已勾选 {n} 首   ·   '+ids)
            self.selection.setToolTip('已勾选原编号 '+ids)
        self.all.setEnabled(bool(p and p.visible_numbers))
        self.details.setEnabled(bool(p))
        if p:
            self.tabs[0].setText('取消筛选' if p.flags else self.tabs[0].text())
        self.chat.update_guide()

    def select_visible(self):
        p=self.chat.picker
        if not p:return
        items=[p.items[n-1] for n in p.visible_numbers if p.items[n-1].data(0,Qt.CheckStateRole) is not None]
        value=Qt.Unchecked if all(i.checkState(0)==Qt.Checked for i in items) else Qt.Checked
        with QSignalBlocker(p.songs):
            for item in items:item.setCheckState(0,value)
        p.update_count()

    def uncheck(self):
        p=self.chat.picker
        if p:
            with QSignalBlocker(p.songs):
                for item in p.items:
                    if item.checkState(0)==Qt.Checked:item.setCheckState(0,Qt.Unchecked)
            p.update_count()

    def focus(self):
        picker=self.chat.picker
        if not picker:return
        index=picker.songs.indexOfTopLevelItem(picker.songs.currentItem())
        if index+1 not in picker.visible_numbers:return
        from .candidate_editor import review_cue
        part=picker.parts[index]
        bounds=(picker.parts[index-1]['end'] if index else 0,
                picker.parts[index+1]['start'] if index+1<len(picker.parts) else self.host.t['duration'])
        self.focus_part(part,index,bounds,review_cue(part,picker.notes[index]))

    def focus_part(self,part,index,bounds,cue):
        h=self.host
        self.index=index
        self.part=part
        a,b=c.interval(part)
        key=(self.project,a,b)
        self.title.setText(part.get('song') or ('单曲' if self.single else f'候选 {index+1:02}'))
        self.title.setToolTip(self.title.text())
        self.sound.setText('取消静音' if h.audio.isMuted() else '静音')
        if self.key==key and self.wave.bounds==bounds:
            self.refresh_edges()
            self.play_state()
            return
        self.stop_wave()
        self.key=key
        self.part=part
        if key in self.drafts:
            start,end=self.drafts[key]
            if start<bounds[0] or end>bounds[1]:
                self.drafts.pop(key)
                self.notice('相邻切点已变化，原草稿与相邻歌曲重叠，请重新调整。')
        self.wave=wave=DeckWave(self,h.t['source'],a,b,bounds,cue)
        wave.parent_desk=self
        self.track.addWidget(wave)
        self.resize_wave()
        wave.rangeChanged.connect(self.show_range)
        self.show_range(wave.minimum(),wave.maximum())
        wave.seeked.connect(self.seek)
        wave.trimmed.connect(self.drag_point)
        wave.set_region(self.drafts.get(key,(a,b)))
        self.refresh_edges()
        self.deck.show()
        a,b=wave.region
        pos=h.slider.value()
        if not a<=pos<b and not (getattr(h,'restoring_picks',False) and (h.player.isPlaying() or h.opening)):
            self.seek(a)
        else:
            self.position(pos if a<=pos<b else a)
            if not h.preview_bound:self.chat.monitor.preview(pos)
        self.play_state()

    def move_row(self,step):
        p=self.chat.picker
        if not p or not p.visible_numbers:return
        numbers=sorted(p.visible_numbers)
        current=self.index+1
        target=numbers[(numbers.index(current)+step)%len(numbers)]
        p.songs.setCurrentItem(p.items[target-1])

    def play_state(self,*_):
        h=self.host
        playing=h.player.isPlaying() or h.opening
        self.play.setIcon(symbol('pause' if playing else 'play','#201e1a'))
        self.play.setToolTip('暂停' if playing else '播放')
        self.sound.setText('取消静音' if h.audio.isMuted() else '静音')

    def toggle(self):
        h=self.host
        if not self.wave or h.busy:return
        if h.player.isPlaying() or h.opening:
            h.pause_preview()
        else:
            a,b=self.wave.region
            pos=self.wave.value()
            if self.wave.minimum()<=pos<a or b<pos<self.wave.maximum():
                self.play_range(pos,b if pos<a else self.wave.maximum())
            else:
                self.play_range(pos if a<=pos<b else a,b)
        self.play_state()

    def play_range(self,a,b):
        h=self.host
        try:
            selection.ensure_source(h.t)
        except (OSError,ValueError) as exc:
            h.say(str(exc))
            return
        self.chat.monitor.delay.stop()
        h.seek(a)
        h.limit=b
        h.play_preview()
        self.play_state()

    def position(self,pos):
        if not self.wave or self.host.loading:return
        if self.wave.drag!='playhead':
            self.wave.setValue(pos)
        a,b=self.wave.region
        self.clock.setText(compact(max(0,pos-a))+' / '+compact(b-a))
        self.clock.setToolTip('录播位置 '+c.clock(pos))
        h=self.host
        if (self.repeat.isChecked() and h.chatting() and h.limit==b and pos>=b
                and h.player.isPlaying() and not h.busy):
            h.seek(a)
            h.limit=b

    def seek(self,pos):
        if not self.wave:return
        self.wave.setValue(pos)
        self.host.seek(pos)
        if not self.host.player.isPlaying() and not self.host.preview_bound:
            self.chat.monitor.preview(pos)
        end=self.wave.region[1]
        self.host.limit=end if pos<end else self.wave.maximum()
        self.position(pos)

    def mute(self):
        self.host.toggle_mute()
        self.sound.setText('取消静音' if self.host.audio.isMuted() else '静音')

    def audition(self,tail):
        a,b=self.wave.region
        self.play_range(max(a,b-8000) if tail else a,b if tail else min(a+8000,b))

    def mark(self,tail):
        if self.wave:self.trim(tail,self.wave.value())

    def nudge(self,tail,delta):
        if self.wave:self.trim(tail,self.wave.region[int(tail)]+delta)

    def drag_point(self,tail,pos):
        a,b=self.wave.region
        lo,hi=self.wave.bounds
        if tail:
            pos=max(a+500,self.part['start']+1,min(hi,pos))
        else:
            pos=min(b-500,self.part['end']-1,max(lo,pos))
        if self.wave.region[int(tail)]!=pos:self.trim(tail,pos)

    def refresh_edges(self):
        if not self.wave:return
        a,b=self.wave.region
        self.begin.time.setText(c.clock(a))
        self.end.time.setText(c.clock(b))
        self.duration.setText('时长  '+c.clock(b-a).removeprefix('00:'))
        dirty=self.key in self.drafts
        self.save.setVisible(dirty)
        self.duration.setVisible(self.width()>=735 and not dirty)
        self.undo.setVisible(dirty or (not self.single and bool(self.host.t.get('quality_undo'))))
        self.undo.setText('还原' if dirty else '↶ 撤销')
        self.undo.setToolTip('还原当前歌曲的未保存切点' if dirty else '撤销上次已保存的调整')
        editable=not self.host.t['locked'] if self.single else c.interval(self.part) not in self.host.existing()
        for edge in (self.begin,self.end):
            edge.compact(self.width())
            for control in (edge.time,edge.back,edge.forward,edge.mark):
                control.setEnabled(editable)

    def notice(self,message):
        self.host.say(message)
        if self.single:
            self.clip_note.setText(message or ('切点未保存' if self.key in self.drafts else '拖动两侧手柄，试听后保存'))
            self.clip_note.setToolTip(self.clip_note.text())
        if self.chat.picker:self.chat.picker.show_status(message)

    def trim(self,tail,pos):
        if self.host.busy or not self.wave:return
        if self.single and (self.host.t is not self.part or self.part['locked']):return
        if not self.single and c.interval(self.part) in self.host.existing():
            self.notice('已有单曲，请在单曲项目里调整切点。')
            return
        self.host.pause_preview()
        a,b=self.wave.region
        a,b=(a,pos) if tail else (pos,b)
        from .candidate_editor import check_interval
        try:
            if self.single:
                check_cut(self.host.t,a,b)
            else:
                check_interval(self.host.t,self.index,a,b)
        except ValueError as exc:
            self.notice(str(exc))
            return
        self.wave.set_region((a,b))
        if (a,b)==c.interval(self.part):
            self.drafts.pop(self.key,None)
        else:
            self.drafts[self.key]=(a,b)
        self.refresh_edges()
        self.notice('')
        self.seek(pos)

    def revert(self):
        if self.key in self.drafts:
            self.drafts.pop(self.key)
            self.wave.set_region(c.interval(self.part))
            self.refresh_edges()
            self.notice('')
            self.seek(self.part['start'])
        else:
            self.chat.submit('撤销调整')

    def save_trim(self):
        if self.key not in self.drafts:return
        if self.single:
            return self.host.request('',approved=('clip_trim',(self.key,self.drafts[self.key])))
        self.host.request('',approved=('desk_trim',(self.index,self.key,self.drafts[self.key])))


def check_cut(t,a,b):
    if not 0<=a<b<=t['duration'] or b-a<500:
        raise ValueError('切点须在录播内，选段至少 0.5 秒。')
