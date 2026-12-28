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
        self.setFixedHeight(min(260,max(110,min(self.chat.height()//4,round(self.width()*9/16)))))
        self.render_frame()

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton and self.chat.picker and not self.chat.host.busy:
            self.chat.desk.toggle()


class DeckWave(CutTimeline):
    def paintEvent(self,event):
        p=QPainter(self)
        start,end=map(self.x_at,self.region)
        p.fillRect(start,10,end-start,44,QColor('#36312b'))
        p.fillRect(self.pad,32,self.width()-2*self.pad,1,QColor('#49494e'))
        for x in range(self.pad,self.width()-self.pad,3):
            i=max(0,(self.time_at(x)-self.origin)//20)
            j=max(i+1,(self.time_at(x+3)-self.origin)//20)
            peak=max(self.peaks[i:j],default=0)
            height=round(20*(peak/128)**.58)
            p.fillRect(x,32-height,2,2*height+1,QColor('#e0c391' if start<=x<=end else '#737780'))
        p.setPen(QColor('#a6a9b2'))
        font=p.font()
        font.setPixelSize(11)
        p.setFont(font)
        steps=max(2,self.width()//105)
        for i in range(steps+1):
            x=self.pad+round((self.width()-2*self.pad)*i/steps)
            p.drawLine(x,57,x,60)
            p.drawText(max(0,min(self.width()-70,x-35)),62,70,18,Qt.AlignCenter,compact(self.time_at(x)))
        if self.cue is not None:
            x=self.x_at(self.cue)
            p.setPen(QPen(QColor('#f09d72'),2,Qt.DashLine))
            p.drawLine(x,6,x,54)
        for x,y in [(start,2),(end,41)]:
            p.fillRect(x-1,8,2,47,QColor('#dfbb80'))
            p.fillRect(x-6,y,13,16,QColor('#dfbb80'))
            p.fillRect(x,y+4,1,8,QColor('#302924'))
        x=self.x_at(self.value())
        p.fillRect(x,3,2,54,QColor('#faf8f2'))
        p.fillRect(x-3,1,8,5,QColor('#faf8f2'))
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
        layout.addLayout(row(self.left,label('歌曲工作台','deskTitle'),self.count,1,self.search,self.right))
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
        layout.addLayout(filters)
        self.slot=QVBoxLayout()
        layout.addLayout(self.slot,1)
        self.empty=label('导入完成，开始分析这场录播','dim')
        self.empty.setAlignment(Qt.AlignCenter)
        self.scan=button('自动歌切',lambda:chat.submit('自动歌切'),'gold')
        self.emptyBox=QWidget()
        blank=QVBoxLayout(self.emptyBox)
        blank.addStretch()
        blank.addWidget(self.empty)
        blank.addWidget(self.scan,0,Qt.AlignCenter)
        blank.addStretch()
        self.slot.addWidget(self.emptyBox)
        self.selection=label('','dim')
        self.retry=button('重新识曲',lambda:chat.submit('勾选的歌名重新识别'),'edge')
        self.merge=button('合并',lambda:chat.submit('合并勾选片段'),'edge')
        self.build=button('＋ 建立项目',self.build_checked,'gold')
        self.clear=button('清空',self.uncheck,'edge')
        layout.addLayout(row(self.selection,self.clear,1,self.retry,self.merge,self.build))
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
        self.track=QVBoxLayout()
        deck.addLayout(self.track)
        self.head=button('听开头',lambda:self.audition(False),'edge')
        self.tail=button('听结尾',lambda:self.audition(True),'edge')
        self.edit=button('调整切点',self.adjust,'edge')
        self.undo=button('撤销',self.revert,'edge')
        self.save=button('保存切点',self.save_trim,'gold')
        self.save.hide()
        deck.addLayout(row(self.head,self.tail,self.edit,1,self.save,self.undo))
        layout.addWidget(self.deck)
        self.deck.hide()
        h.player.playbackStateChanged.connect(self.play_state)
        h.slider.valueChanged.connect(self.position)
        self.play_state()
        self.hide()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.volume.setVisible(self.width()>=670)
        self.sound.setVisible(self.width()>=570)
        self.speed.setVisible(self.width()>=520)
        self.repeat.setVisible(self.width()>=475)
        self.count.setVisible(self.width()>=550)
        self.all.setVisible(self.width()>=495)
        self.clear.setVisible(self.width()>=490)
        if self.chat.picker:
            self.chat.picker.fit_list()

    def fold(self,widget):
        widget.setVisible(widget.isHidden())
        self.chat.fit_panels()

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
        self.selection.setText(f'已选 {n} 首')
        self.search.setEnabled(bool(p))
        self.emptyBox.setVisible(not p)
        for b in (self.clear,self.retry,self.build):
            b.setEnabled(n>0)
        self.merge.setEnabled(n>1)
        self.all.setEnabled(bool(p and p.visible_numbers))
        self.details.setEnabled(bool(p))
        if p:
            self.tabs[0].setText('取消筛选' if p.flags else self.tabs[0].text())
            self.retry.setToolTip('重新识别所有勾选歌曲，包含筛选隐藏的歌曲')

    def build_checked(self):
        p=self.chat.picker
        if not p or not p.selected():return
        if set(p.selected())-p.visible_numbers:
            self.search.clear()
            self.tabs[3].click()
            self.host.say('已列出全部勾选项。请核对后再点建立项目。')
            return
        self.chat.submit('建立项目')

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
        h=self.host
        self.index=index
        self.part=part=picker.parts[index]
        a,b=c.interval(part)
        key=(self.project,a,b)
        self.title.setText(part.get('song') or f'候选 {index+1:02}')
        self.title.setToolTip(self.title.text())
        self.sound.setText('取消静音' if h.audio.isMuted() else '静音')
        if self.key==key:
            self.play_state()
            return
        from .candidate_editor import review_cue
        self.stop_wave()
        self.key=key
        self.part=part
        self.wave=wave=DeckWave(self,h.t['source'],a,b,h.t['duration'],review_cue(part,picker.notes[index]))
        self.track.addWidget(wave)
        wave.seeked.connect(self.seek)
        wave.trimmed.connect(self.trim)
        wave.set_region(self.drafts.get(key,(a,b)))
        self.save.setVisible(key in self.drafts)
        self.deck.show()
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

    def adjust(self):
        self.host.request('',approved=('adjust_candidate',self.index+1))

    def trim(self,tail,pos):
        if self.host.busy:return
        if c.interval(self.part) in self.host.existing():
            self.host.say('已有单曲，请在单曲项目里调整切点。')
            return
        self.host.pause_preview()
        a,b=self.wave.region
        a,b=(a,pos) if tail else (pos,b)
        from .candidate_editor import check_interval
        try:
            check_interval(self.host.t,self.index,a,b)
        except ValueError as exc:
            self.host.say(str(exc))
            return
        self.wave.set_region((a,b))
        self.drafts[self.key]=(a,b)
        self.save.show()
        self.host.say('切点预览  '+c.clock(a)+' – '+c.clock(b)+'   ·   保存后生效')
        self.seek(pos)

    def revert(self):
        if self.key in self.drafts:
            self.drafts.pop(self.key)
            self.wave.set_region(c.interval(self.part))
            self.save.hide()
            self.host.say('')
            self.seek(self.part['start'])
        else:
            self.chat.submit('撤销调整')

    def save_trim(self):
        if self.key not in self.drafts:return
        self.host.request('',approved=('desk_trim',(self.index,self.key,self.drafts[self.key])))
