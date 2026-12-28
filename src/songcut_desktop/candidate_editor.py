"""Local, non-destructive adjustments to one numbered recording candidate."""
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QPixmap
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QVideoSink
from PySide6.QtWidgets import QDialog, QLabel, QHBoxLayout, QVBoxLayout, QSizePolicy, QPushButton

from songcut_agent import quality
from . import audio_review, autocut, core as c, polish, selection
from .cut_timeline import CutTimeline
from .design import button, card, heading, hint, label, line, row


def review_cue(part,note):
    cue=part.get('cue',part.get('ced',{}).get('cue'))
    if note and note.get('cue_sec') is not None:
        cue=part['start']+round(note['cue_sec']*1000)
    if isinstance(cue,int) and part['start']<=cue<=part['end']:
        return cue


def cue_window(part,cue):
    start=part['start'] if cue is None else max(part['start'],min(cue-4000,part['end']-10000))
    return start,min(start+10000,part['end'])


def check_interval(root,index,start,end):
    parts=root['candidates']
    a,b=c.interval(parts[index])
    if not 0<=start<end<=root['duration'] or end-start<500:
        raise ValueError('切点需在录播内，终点至少比起点晚 0.5 秒。')
    if end<=a or start>=b:
        raise ValueError('调整的区间要和原候选有重叠。选另一首歌时，请先返回列表。')
    if index and start<parts[index-1]['end']:
        raise ValueError('起点早于上一段的终点 '+c.clock(parts[index-1]['end']))
    if index+1<len(parts) and end>parts[index+1]['start']:
        raise ValueError('终点晚于下一段的起点 '+c.clock(parts[index+1]['start']))


def revise(root, index, name, start, end):
    """Build a new list before touching the live project or its undo record."""
    parts=root['candidates']
    before=parts[index]
    a,b=c.interval(before)
    name=name.strip()
    if name and (len(name)>80 or '\n' in name):
        raise ValueError('请将歌名控制在 80 个字以内。')
    check_interval(root,index,start,end)
    item=dict(before,start=start,end=end,song=name)
    edits=dict(root.get('song_edits',{}))
    if (a,b)!=(start,end):
        item.update(origin='手动调整',reason='切点已调整，请重新试听。',verdict='待核',integrity='待核',talk='待核')
        for k in ('cue','ced','refinement','raw_span','matches','probe_count','probe_log','probe_note','title_detail','title_source'):
            item.pop(k,None)
        if not (before.get('song_edited') or before.get('original_url') or f'{a}-{b}' in edits):
            item['recognition']='切点已调整 · 歌名待核'
        item['speech']=[[max(x,start),min(y,end)] for x,y in before.get('speech',[]) if x<end and y>start]
        if f'{a}-{b}' in edits:
            edits[f'{start}-{end}']=edits.pop(f'{a}-{b}')
    if name!=before['song']:
        c.clear_credit(item)
        item.update(song_edited=True,original_edited=False,recognition='手动确认' if name else '手动留空')
        item.pop('matches',None)
        item.pop('probe_count',None)
        for k in ('probe_log','probe_note','title_detail','title_source'):
            item.pop(k,None)
        edits[f'{start}-{end}']=name
    revised=quality.apply(parts,[(index,index+1,item)],root['duration'])
    return dict(root,candidates=revised,music=revised,song_edits=edits)


class CandidateEditor(QDialog):
    def __init__(self,host,index):
        super().__init__(host)
        self.host=host
        self.root=host.t
        self.index=index
        self.token=polish.signature(self.root)
        self.part=self.root['candidates'][index]
        self.a,self.b=c.interval(self.part)
        self.duration=self.root['duration']
        self.ready=False
        self.cursor=self.a
        self.limit=None
        self.data=None
        self.setWindowTitle(f'调整第 {index+1} 首 · 声帧 Agent')
        self.setMinimumWidth(780)
        self.resize(1020,620)
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(20,16,20,16)
        layout.setSpacing(14)
        layout.addLayout(row(heading(f'调整第 {index+1} 首'),1,label('原区间    '+c.clock(self.a)+' – '+c.clock(self.b),'muted')))
        note=audio_review.note_for(self.root,self.part)
        issues=audio_review.concerns(self.part,note)
        summary=('原段复听   '+audio_review.describe(note) if note else
                 '原段初筛   '+(self.part.get('reason') or '暂无初筛意见'))
        self.review=label(summary,'muted')
        self.review.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.review.setToolTip(summary)
        self.cue=review_cue(self.part,note)
        self.listen_cue=button('听标记处',self.audition_cue,'audition')
        self.listen_cue.setVisible(self.cue is not None)
        if self.cue is not None:
            self.listen_cue.setText('听标记处  '+c.clock(self.cue))
            self.listen_cue.setToolTip('试听原段标记附近 10 秒 · '+c.clock(self.cue))
        flag=label('、'.join(issues) if issues else '未标记疑点','muted')
        flag.setToolTip(flag.text())
        flag.setMaximumWidth(250)
        if issues:
            flag.setStyleSheet('color:#9c5017')
        layout.addLayout(row((self.review,1),flag,self.listen_cue))
        columns=QHBoxLayout()
        columns.setSpacing(16)
        layout.addLayout(columns,1)
        screen=QVBoxLayout()
        columns.addLayout(screen,1)
        self.video=QLabel('正在加载原片…')
        self.video.setAlignment(Qt.AlignCenter)
        self.sink=QVideoSink(self)
        self.sink.videoFrameChanged.connect(self.show_frame)
        self.video.setMinimumSize(300,170)
        self.video.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding)
        self.video.setStyleSheet('background:#171b30;color:#ebe8fc;border-radius:10px')
        screen.addWidget(self.video,1)
        self.slider=CutTimeline(self,self.root['source'],self.a,self.b,self.duration,self.cue)
        self.slider.seeked.connect(self.seek)
        self.slider.trimmed.connect(self.trim)
        self.slider.sliderPressed.connect(self.begin_drag)
        self.time=label(c.clock(self.a),'muted')
        self.play=button('播放',self.toggle,'playback',icon='play')
        self.play.setToolTip('播放或暂停预览')
        screen.addWidget(self.slider)
        self.listen_start=button('听开头',lambda:self.audition(False),'audition')
        self.listen_end=button('听结尾',lambda:self.audition(True),'audition')
        screen.addLayout(row(self.play,self.time,1,self.listen_start,self.listen_end))
        self.info=hint('点击或拖动波形定位，播放中可直接跳听。拖动绿色起点或紫色终点调整范围。左右键微调播放位置。')
        self.info.setWordWrap(True)
        screen.addWidget(self.info)
        self.song=line('可留空，之后再识别')
        self.song.setText(self.part['song'])
        self.start=line('时:分:秒.毫秒')
        self.end=line('时:分:秒.毫秒')
        self.length=label('','muted')
        for field in (self.start,self.end):
            field.setClearButtonEnabled(False)
            field.textChanged.connect(self.update_length)
        def controls(field):
            return row(button('−0.5 秒',lambda:self.nudge(field,-500)),
                       button('+0.5 秒',lambda:self.nudge(field,500)),1,
                       button('用当前位置',lambda:field.setText(c.clock(self.cursor)),'outline'))
        start_label,end_label=label('起点'),label('终点')
        start_label.setStyleSheet('color:#08796e;font-weight:600')
        end_label.setStyleSheet('color:#5736c3;font-weight:600')
        panel=card(heading('歌名'),self.song,start_label,self.start,controls(self.start),
                   end_label,self.end,controls(self.end),self.length,1)
        panel.setFixedWidth(342)
        columns.addWidget(panel)
        self.notice=hint('保存仅更新本地候选，原录播保留。')
        self.save_btn=button('保存调整',self.accept,'primary')
        layout.addLayout(row((self.notice,1),button('重置',self.reset),button('取消',self.reject),self.save_btn))
        for btn in self.findChildren(QPushButton):
            btn.setAutoDefault(False)
        self.reset()
        self.player=QMediaPlayer(self)
        self.audio=QAudioOutput(host.audio.device(),self)
        self.audio.setVolume(host.audio.volume())
        self.audio.setMuted(host.audio.isMuted())
        self.player.setAudioOutput(self.audio)
        self.player.setVideoSink(self.sink)
        self.player.mediaStatusChanged.connect(self.loaded)
        self.player.positionChanged.connect(self.tick)
        self.player.playbackStateChanged.connect(self.state)
        self.player.errorOccurred.connect(self.failed)
        self.finished.connect(self.shutdown)
        self.player.setSource(QUrl.fromLocalFile(self.root['source']))
        self.enable_playback(self.ready)

    def enable_playback(self,ready):
        self.play.setEnabled(ready)
        self.listen_cue.setEnabled(ready)
        for btn in (self.listen_start,self.listen_end):
            btn.setEnabled(ready and self.slider.region is not None)

    def begin_drag(self):
        # Only moving a cut handle needs a stationary frame.
        if self.slider.drag in ('start','end'):
            self.player.pause()
        self.limit=None

    def trim(self,tail,pos):
        a,b=self.interval()
        parts=self.root['candidates']
        if tail:
            upper=parts[self.index+1]['start'] if self.index+1<len(parts) else self.duration
            pos=max(a+500,self.a+1,min(upper,pos))
        else:
            lower=parts[self.index-1]['end'] if self.index else 0
            pos=min(b-500,self.b-1,max(lower,pos))
        field=self.end if tail else self.start
        field.setText(c.clock(pos))
        self.seek(pos)

    def reset(self):
        self.song.setText(self.part['song'])
        self.start.setText(c.clock(self.a))
        self.end.setText(c.clock(self.b))
        if hasattr(self,'player'):
            self.player.pause()
            self.seek(self.a)
            self.slider.setRange(max(0,self.a-30000),min(self.duration,self.b+30000))

    def show_frame(self,frame):
        if frame.isValid():
            preview=frame.toImage().scaled(self.video.size(),Qt.KeepAspectRatio,Qt.FastTransformation)
            if not preview.isNull():
                self.video.setPixmap(QPixmap.fromImage(preview))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.show_frame(self.sink.videoFrame())

    def loaded(self,status):
        if not self.ready and status in (QMediaPlayer.LoadedMedia,QMediaPlayer.BufferedMedia):
            self.ready=True
            self.enable_playback(True)
            if not self.player.hasVideo():
                self.video.setText('音频录播')
            self.player.pause()
            self.seek(self.cursor)

    def state(self,*_):
        self.play.setText('暂停' if self.player.isPlaying() else '播放')

    def seek(self,pos):
        self.cursor=max(0,min(self.duration,pos))
        self.limit=None
        self.slider.setRange(min(self.slider.minimum(),self.cursor),max(self.slider.maximum(),self.cursor))
        self.slider.setValue(self.cursor)
        self.time.setText(c.clock(self.cursor))
        if self.ready:
            self.player.setPosition(self.cursor)

    def tick(self,pos):
        if self.ready and not self.slider.isSliderDown():
            self.cursor=pos
            self.time.setText(c.clock(pos))
            self.slider.setValue(pos)
            if pos>=self.slider.maximum() or (self.limit is not None and pos>=self.limit):
                self.limit=None
                self.player.pause()

    def toggle(self):
        if self.player.isPlaying():
            self.player.pause()
        else:
            if self.cursor>=self.slider.maximum():
                self.seek(self.a)
            self.limit=None
            self.player.play()

    def interval(self):
        a,b=c.parse_time(self.start.text()),c.parse_time(self.end.text())
        check_interval(self.root,self.index,a,b)
        return a,b

    def audition_cue(self):
        if self.ready and self.cue is not None:
            start,end=cue_window(self.part,self.cue)
            self.seek(start)
            self.limit=end
            self.player.play()

    def audition(self,tail):
        if not self.ready:
            self.info.setText('预览尚未就绪，请稍后再试。')
            return
        try:
            a,b=self.interval()
        except ValueError as exc:
            return self.notice.setText(str(exc))
        self.seek(max(a,b-8000) if tail else a)
        self.limit=min(self.cursor+8000,b)
        self.slider.setMaximum(max(self.slider.maximum(),self.limit))
        self.player.play()

    def nudge(self,field,delta):
        try:
            pos=max(0,min(self.duration,c.parse_time(field.text())+delta))
        except ValueError as exc:
            return self.notice.setText(str(exc))
        field.setText(c.clock(pos))
        self.player.pause()
        self.seek(pos)

    def update_length(self):
        try:
            a,b=self.interval()
            self.slider.set_region((a,b))
            self.length.setText('时长    '+c.clock(b-a))
            self.notice.setText('切点变化后需按新区间复听。' if (a,b)!=(self.a,self.b) else '原录播保留，不会自动建项目。')
        except ValueError as exc:
            self.slider.set_region(None)
            self.length.setText('等待有效的起止时间')
            self.notice.setText(str(exc))
        self.save_btn.setEnabled(self.slider.region is not None)
        self.enable_playback(self.ready)

    def accept(self):
        try:
            a,b=self.interval()
            selection.ensure_source(self.root)
            if (self.host.t is not self.root or self.host.busy or self.root.get('locked')
                    or self.token!=polish.signature(self.root) or (self.a,self.b) in self.host.existing()):
                raise ValueError('候选或项目已变化，请重新打开。')
            self.data=revise(self.root,self.index,self.song.text(),a,b)
        except (OSError,ValueError) as exc:
            self.notice.setText(str(exc))
            return
        super().accept()

    def failed(self,*_):
        self.ready=False
        self.enable_playback(False)
        self.video.setText('预览不可用')
        self.info.setText('预览加载失败，请检查原录播和本机解码支持。')

    def shutdown(self,*_):
        self.ready=False
        self.slider.shutdown()
        self.player.stop()
        self.player.setSource(QUrl())
        self.player.setVideoSink(None)


def audition(host,number):
    selection.ensure_source(host.t)
    part=host.t['candidates'][number-1]
    note=audio_review.note_for(host.t,part)
    start,end=cue_window(part,review_cue(part,note))
    host.seek(start)
    host.limit=end
    host.play_preview()
    host.reply=f'从 {c.clock(start)} 试听第 {number} 首。发送“停止试听”可提前停止。'


def adjust(host,number,*,shift=None):
    root=host.t
    if root['kind']!='recording' or not 1<=number<=len(root['candidates']):
        raise ValueError('请在录播的候选列表中指定有效的原编号。')
    part=root['candidates'][number-1]
    child=host.existing().get(c.interval(part))
    if child:
        if shift:
            raise ValueError('该候选已有单曲，请双击它，在单曲中调整实际切点。')
        host.select_project(child['id'])
        host.chat.refresh()
        host.editor()
        return
    selection.ensure_source(root)
    picker=host.chat.picker
    selected=picker.selected() if picker else []
    host.picker_flags=picker.flags if picker and number in picker.visible_numbers else {}
    host.show_candidates=True
    host.retry_picks=selected
    host.focus_number=number
    dialog=CandidateEditor(host,number-1)
    try:
        if shift:
            tail,delta=shift
            field=dialog.end if tail else dialog.start
            target=c.parse_time(field.text())+delta
            if not 0<=target<=root['duration']:
                dialog.shutdown()
                raise ValueError('调整会超出录播时间，请缩小幅度。')
            dialog.nudge(field,delta)
            dialog.notice.setText('已预填新切点。试听确认后点“保存调整”生效。')
        if not dialog.exec():
            host.reply='已取消调整，第 %d 首保持原样。'%number
            return
        data=dialog.data
    finally:
        dialog.deleteLater()
    item=data['candidates'][number-1]
    if item==part:
        host.reply=f'第 {number} 首没有变化。'
        return
    name=item['song'] or '待识曲'
    message=f'已保存第 {number} 首《{name}》 · {c.clock(item["start"])} – {c.clock(item["end"])}。可发送“撤销调整”。'
    polish.commit(host,data,message,automatic=autocut.awaiting_pick(root))
    host.retry_picks=selected
    if host.picker_flags:
        from .planning import matching
        if number not in matching(root,host.existing(),host.picker_flags):
            host.picker_flags={}
