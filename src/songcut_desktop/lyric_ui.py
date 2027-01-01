"""Audition the cut on a local audio clock, independent of FLV keyframes."""
import io
import wave
from PySide6.QtCore import QBuffer, QIODevice, QProcess, QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from .design import (Qt, QWidget, QVBoxLayout, QSizePolicy,
                    row, card, button, label, hint, heading, combo, TimelineSlider)
from . import core as c
from . import lyric_sync


def move(rows,index,delta,scope,length):
    """Move all, the tail or one cue. Never drop text or reverse line order."""
    start=0 if scope==0 else index
    stop=index+1 if scope==2 else len(rows)
    updated=[list(r) for r in rows]
    for i in range(start,stop):
        a,b,_=rows[i]
        updated[i][0]=a+delta
        updated[i][1]=min(length,b+delta)
    for i,r in enumerate(updated):
        if i+1<len(updated):r[1]=min(r[1],updated[i+1][0])
        if r[0]<0 or r[1]-r[0]<min(180,rows[i][1]-rows[i][0]):
            raise ValueError('再移动会挤掉一行歌词。可以换成「只调这句」或撤销上次调整。')
    return updated


class Audition(QWidget):
    def __init__(self,studio,grid,read,parent):
        super().__init__(parent)
        self.grid=grid
        self.read=read
        self.history=[]
        self.length=studio.t['end']-studio.t['start']
        self.clock=0
        self.stop_at=None
        self.pending=None
        self.ready=False
        self.closed=False
        self.cues=[]
        self.player=QMediaPlayer(self)
        self.output=QAudioOutput(studio.audio.device(),self)
        self.output.setVolume(studio.audio.volume())
        self.output.setMuted(studio.audio.isMuted())
        self.player.setAudioOutput(self.output)
        self.buffer=QBuffer(self)
        self.decoder=QProcess(self)
        self.decoder.finished.connect(self.decoded)
        self.decoder.errorOccurred.connect(lambda *_:self.failed())
        self.player.mediaStatusChanged.connect(self.loaded)
        self.player.errorOccurred.connect(lambda *_:self.failed())
        self.player.positionChanged.connect(self.tick)
        self.player.playbackStateChanged.connect(self.state)
        parent.finished.connect(self.shutdown)

        layout=QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(12)
        self.target=combo([])
        self.target.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.target.activated.connect(self.select)
        layout.addLayout(row(heading('试听位置'),(self.target,1),
            button('开头',lambda:self.select(0)),
            button('中间',lambda:self.select(len(self.cues)//2)),
            button('结尾',lambda:self.select(len(self.cues)-1))))
        self.screen=label('')
        self.screen.setTextFormat(Qt.PlainText)
        self.screen.setWordWrap(True)
        self.screen.setAlignment(Qt.AlignCenter)
        self.screen.setMinimumHeight(98)
        self.screen.setStyleSheet('background:#23223e;color:white;font-size:22px;font-weight:600;border-radius:12px;padding:12px')
        layout.addWidget(self.screen,1)
        self.slider=TimelineSlider(Qt.Horizontal)
        self.slider.setRange(0,max(1,self.length))
        self.slider.sliderMoved.connect(self.scrub)
        self.slider.sliderReleased.connect(lambda:self.scrub(self.slider.value()))
        self.time=label('','muted')
        self.play=button('播放',self.toggle,'playback')
        self.replay=button('试听这句',self.listen,'audition',icon='play')
        layout.addLayout(row(self.play,(self.slider,1),self.time,self.replay))
        self.notice=hint('字和人声一起出现，点「保存歌词」。偏差很大时，拖到开唱前，听到上面选的那句就点「这句现在开唱」。')
        self.scope=combo(['整首一起调','从这句往后','只调这句'])
        self.undo=button('撤销',self.rollback)
        self.undo.setEnabled(False)
        self.tap=button('这句现在开唱',self.mark,'outline')
        self.tap.setToolTip('选好上方那句歌词，听到第一个字时点这里。')
        self.tap.setEnabled(False)
        early=button('字出早了 · 延后',lambda:self.change(300))
        late=button('字出晚了 · 提前',lambda:self.change(-300))
        early.setToolTip('让歌词晚出现 0.3 秒并重听')
        late.setToolTip('让歌词早出现 0.3 秒并重听')
        layout.addWidget(card(row(heading('没对上？'),self.scope,1,early,late,self.tap,self.undo),self.notice))
        self.source=studio.t['source']
        self.start=studio.t['start']
        self.refresh()

    def refresh(self):
        try:self.cues=self.read()
        except ValueError as exc:
            self.notice.setText(str(exc))
            return False
        if len(self.cues)!=self.grid.rowCount():
            self.notice.setText('请补全或删除空白歌词行。')
            self.cues=[]
            return False
        self.target.clear()
        for i,(_,_,s) in enumerate(self.cues):
            mark='待听 · ' if self.grid.item(i,0).data(Qt.UserRole) else ''
            self.target.addItem(f'{i+1:02}   {mark}{s.splitlines()[0]}')
        self.target.setCurrentIndex(max(0,self.grid.currentRow()))
        self.tick(self.clock)
        return True

    def select(self,i,play=True):
        if not 0<=i<len(self.cues):return
        self.target.setCurrentIndex(i)
        self.grid.setCurrentCell(i,0)
        if play:self.listen()
        else:self.tick(max(0,self.cues[i][0]-2000))

    def listen(self):
        i=self.target.currentIndex()
        if i<0:return
        a,b,_=self.cues[i]
        self.begin(max(0,a-2000),min(self.length,b+900))

    def toggle(self):
        if self.player.isPlaying():
            self.player.pause()
        else:self.begin(self.clock if self.clock<self.length-50 else 0,self.length)

    def begin(self,position,stop):
        if self.closed:return
        self.pending=(position,stop)
        if self.ready:
            self.stop_at=stop
            self.pending=None
            self.player.setPosition(position)
            self.player.play()
            if self.output.isMuted() or self.output.volume()==0 or self.output.device().isNull():
                self.notice.setText('没有可用声音，请回主窗口检查静音、音量和输出设备。')
        elif self.decoder.state()==QProcess.NotRunning and not self.buffer.isOpen():
            if self.length>1800000:
                return self.notice.setText('请先将录播切成 30 分钟内的单曲再试听。')
            self.screen.setText('正在准备单曲试听…')
            self.decoder.start('ffmpeg',['-v','error','-nostdin','-ss',f'{self.start/1000:.3f}',
                '-i',self.source,'-t',f'{self.length/1000:.3f}','-map','0:a:0',
                '-ar','24000','-ac','1','-f','s16le','pipe:1'])

    def decoded(self,code,*_):
        if self.closed:return
        pcm=bytes(self.decoder.readAllStandardOutput())
        if code or not pcm:return self.failed()
        data=io.BytesIO()
        with wave.open(data,'wb') as f:
            f.setparams((1,2,24000,0,'NONE','NONE'))
            f.writeframes(pcm)
        self.buffer.setData(data.getvalue())
        self.buffer.open(QIODevice.ReadOnly)
        self.player.setSourceDevice(self.buffer,QUrl('memory:clip.wav'))

    def loaded(self,status):
        if self.closed or status!=QMediaPlayer.LoadedMedia:return
        self.ready=True
        if self.pending:self.begin(*self.pending)

    def failed(self):
        if not self.closed:
            self.screen.setText('无法试听，请检查录播文件和切点')
            self.pending=None

    def state(self,*_):
        playing=self.player.isPlaying()
        self.play.setText('暂停' if playing else '播放')
        self.tap.setEnabled(playing)

    def scrub(self,ms):
        self.stop_at=None
        self.pending=None
        if self.ready:self.player.setPosition(ms)
        self.tick(ms)

    def tick(self,ms):
        if self.closed:return
        self.clock=ms
        if not self.slider.isSliderDown():self.slider.setValue(ms)
        self.time.setText(c.clock(ms)[3:-2]+' / '+c.clock(self.length)[3:-4])
        current=next((s for a,b,s in self.cues if a<=ms<b),None)
        if not current:
            first=next((a for a,_,_ in self.cues if a>ms),None)
            current=f'还有 {(first-ms)/1000:.1f} 秒出字' if first is not None else '尾奏'
        self.screen.setText(current)
        if self.stop_at is not None and ms>=self.stop_at:
            self.stop_at=None
            self.player.pause()

    def change(self,delta):
        i=self.target.currentIndex()
        if i<0:return
        try:new=move(self.cues,i,delta,self.scope.currentIndex(),self.length)
        except ValueError as e:return self.notice.setText(str(e))
        self.history.append((self.cues,i))
        self.apply(new,i,self.scope.currentText()+' · '+lyric_sync.direction(delta)+'。正在重听，满意后点保存。')

    def mark(self):
        i=self.target.currentIndex()
        if i>=0 and self.player.isPlaying():
            self.change(self.player.position()-self.cues[i][0])

    def rollback(self):
        if self.history:
            data,i=self.history.pop()
            self.apply(data,i,'已撤销上次调整。')

    def apply(self,rows,i,message):
        self.undo.setEnabled(bool(self.history))
        self.cues=rows
        for j,(a,b,_) in enumerate(rows):
            self.grid.item(j,0).setText(c.clock(a))
            self.grid.item(j,1).setText(c.clock(b))
        self.notice.setText(message)
        self.select(i)

    def shutdown(self,*_):
        self.closed=True
        self.pending=None
        self.player.stop()
        self.player.setSource(QUrl())
        self.buffer.close()
        if self.decoder.state()!=QProcess.NotRunning:
            self.decoder.kill()
            self.decoder.waitForFinished(1000)
