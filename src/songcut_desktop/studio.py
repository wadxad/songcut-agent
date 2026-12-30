import copy
import os
import sys
import traceback
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QThread, Signal, QTimer, QUrl, QLockFile, QEvent
from PySide6.QtGui import QDesktopServices, QImageReader
from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput, QMediaDevices
from PySide6.QtMultimediaWidgets import QVideoWidget

from . import __version__, core as c
from . import video_encoder, render_history
from . import highlight
from . import providers as ai
from . import kling
from . import selection
from . import recognition
from . import song_evidence
from . import cut_review
from . import ced_runtime
from . import stage
from .framing import FramingDialog
from . import examples
from . import art_ui
from . import sound
from . import scenes
from . import songbook
from .production import Production
from . import cover_design as design
from . import cover_scene
from . import performers
from .design import *


class ModeSelector(QComboBox):
    """Scrolling the editor must not silently change the production mode."""
    def wheelEvent(self,event):
        if self.view().isVisible():
            super().wheelEvent(event)
        else:
            event.ignore()


def mode_selector():
    box=ModeSelector()
    box.addItems(list(c.VIDEO_GUIDES))
    return box


class Worker(QThread):
    progress=Signal(str)

    def __init__(self,fn):
        super().__init__()
        self.fn=fn
        self.error=None
        self.result=None

    def report(self,msg):
        if self.isInterruptionRequested():
            raise ValueError('已停止本次操作，已完成的部分会保留。')
        self.progress.emit(msg)

    def run(self):
        try: self.result=self.fn(self.report)
        except Exception as e:
            self.error=str(e) or type(e).__name__


class ToolWindow(QDialog):
    """One project tool at a time. Closing it keeps the conversation open."""
    def done(self, result):
        if self.parent().busy:
            self.parent().say("请先等待当前任务完成，或停止任务后关闭。")
            return
        super().done(result)


class ToolHost(QMainWindow,Production):
    def __init__(self,store):
        super().__init__()
        self.store=store
        self.cfg,self.tasks=store.load()
        self.busy=self.loading=False
        self.t=None
        self.worker=None
        self.fields={}
        self.performers=list(dict.fromkeys([*c.ARTISTS,*self.cfg.get('performers',[]),*self.cfg.get('profiles',{}),*(v['artist'] for v in self.tasks if v['artist'])]))
        self.add_performer_label='＋ 添加其他主播'
        for task in self.tasks:performers.apply_profile(task,self.cfg)
        self.setMinimumSize(960,640)
        size=QApplication.primaryScreen().availableGeometry()
        self.resize(min(1430,size.width()-50), min(920,size.height()-60))
        self.tools_window=ToolWindow(self)
        self.tools_window.setWindowModality(Qt.WindowModal)
        self.tools_window.setWindowFlag(Qt.WindowMaximizeButtonHint)
        self.tools_window.resize(min(1240,size.width()-40),min(880,size.height()-60))
        main=QVBoxLayout(self.tools_window)
        main.setContentsMargins(16,14,16,14)
        main.setSpacing(10)
        self.head=ProjectHeading()
        self.chip=label('','chip')
        close=button('关闭',self.tools_window.accept,'outline')
        close.setAutoDefault(False)
        main.addLayout(row(self.head,self.chip,1,close))
        self.stack=QStackedWidget()
        self.stack.addWidget(self.media_page())
        self.stack.addWidget(self.art_page())
        self.stack.addWidget(self.draft_page())
        self.stack.addWidget(self.settings_page())
        self.refresh_performers()
        main.addWidget(self.stack,1)
        self.progress=QProgressBar()
        self.progress.setRange(0,0)
        self.progress.hide()
        main.addWidget(self.progress)
        self.status=label('','status')
        self.status.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.cancel_btn=button('停止任务',self.cancel_work,'danger')
        self.cancel_btn.hide()
        main.addLayout(row((self.status,1),self.cancel_btn))
        for btn in self.tools_window.findChildren(QPushButton):
            btn.setAutoDefault(False)
        self.pending=QTimer(self)
        self.pending.setSingleShot(True)
        self.pending.timeout.connect(self.persist)
        self.poller=QTimer(self)
        self.poller.timeout.connect(self.poll)
        self.poller.start(5500)
        self.cursor=0
        self.refresh_list(0)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,'art_layout'):art_ui.adapt(self,event.size().height())
        if hasattr(self,'shot_strip'):
            small=event.size().height()<830
            self.shot_strip.setFixedHeight(42 if small else 62)
            self.fit_visuals()
            self.scanbox.layout().setSpacing(6 if small else 8)
            self.leftmedia.layout().setSpacing(6 if small else 8)
            self.report.setMinimumHeight(96 if small else 146)
            self.logs.setFixedHeight(64 if small else 80)
            for box in (self.publishmeta,self.report_card,self.actions):
                box.layout().setSpacing(5 if small else 8)
                box.layout().setContentsMargins(*((12,8,12,8) if small else (16,12,16,12)))
            for panel in (self.visuals,self.delivery):
                panel.layout().setSpacing(5 if small else 10)
                panel.layout().setContentsMargins(*((11,9,11,9) if small else (15,14,15,14)))

    def field(self,name,obj):
        self.fields[name]=obj
        sig=(obj.textChanged if isinstance(obj,(QLineEdit,QPlainTextEdit)) else
             obj.currentTextChanged if isinstance(obj,QComboBox) else obj.toggled)
        sig.connect(lambda *args:self.edited(name))
        return obj

    def media_page(self):
        self.preview_bound=False
        self.opening=False
        self.player=QMediaPlayer(self)
        audio_row=self.preview_controls()
        self.screen=QVideoWidget()
        self.player.setVideoOutput(self.screen)
        self.screen.setAspectRatioMode(Qt.KeepAspectRatio)
        self.preview=QStackedWidget()
        # After the first frame QVideoWidget reports the native resolution.
        # Keep that hint out of the scroll area's layout, even on the idle page.
        self.screen.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Ignored)
        self.preview.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Ignored)
        empty=IdlePreview(self.toggle)
        empty.setAlignment(Qt.AlignCenter)
        empty.setMinimumHeight(120)
        self.idle_preview=empty
        self.preview.addWidget(empty)
        self.preview.addWidget(self.screen)
        self.preview.setMinimumHeight(120)
        self.preview.setMaximumHeight(436)
        self.player.positionChanged.connect(self.player_position)
        self.player.errorOccurred.connect(self.preview_error)
        self.play=button('播放',self.toggle,'playback',icon='play')
        self.player.playbackStateChanged.connect(self.play_state)
        self.timer=label('00:00:00.000 / 00:00:00.000','muted')
        self.limit=None
        self.slider=TimelineSlider(Qt.Horizontal)
        self.slider.setSingleStep(100)
        self.slider.setPageStep(1000)
        self.slider.setMinimumHeight(20)
        self.zoom=combo(['整场','选段 ±5 秒','局部 60 秒','精调 10 秒'])
        self.zoom.currentIndexChanged.connect(self.zoom_changed)
        self.slider.sliderPressed.connect(self.begin_drag)
        self.slider.sliderMoved.connect(self.show_time)
        self.slider.sliderReleased.connect(lambda:self.seek(self.slider.sliderPosition()))
        self.slider.actionTriggered.connect(lambda a:self.seek(self.slider.sliderPosition()) if not self.slider.isSliderDown() else None)
        self.player.mediaStatusChanged.connect(self.media_ready)
        self.range_label=label('','muted')
        self.src=hint('未选择录播')
        self.a=line('时:分:秒.毫秒')
        self.b=line('时:分:秒.毫秒')
        for w in (self.a,self.b):
            w.setClearButtonEnabled(False)
            w.setStyleSheet('padding:7px 4px;')
            w.setMinimumWidth(w.fontMetrics().horizontalAdvance('00:00:00.000')+17)
            w.setMaximumWidth(145)
            w.editingFinished.connect(self.times)
        self.sub=hint('未关联字幕')
        self.segments=QListWidget()
        self.segments.setMinimumHeight(132)
        self.segments.itemChanged.connect(self.update_batch)
        self.batch_btn=button('一键建曲',self.batch,'primary',step=3)
        self.open_btn=button('新建单曲',self.use_segment,step=3)
        self.candidate_song=line('暂无歌名，可先建曲')
        self.candidate_song.textEdited.connect(self.rename_candidate)
        self.segments.itemDoubleClicked.connect(lambda *_:self.use_segment())
        self.candidate_info=hint('')
        self.candidate_info.setMaximumHeight(68)
        self.listen_cue=button('复听提示',lambda:self.listen_segment('cue'),'audition')
        self.listen_first=button('听开头',lambda:self.listen_segment('start'),'audition')
        self.listen_last=button('听结尾',lambda:self.listen_segment('end'),'audition')
        self.scan_title=heading('综合选曲')
        self.segments.currentRowChanged.connect(self.show_candidate)
        self.artist=self.field('artist',combo(['选择演唱者',*self.performers,self.add_performer_label]))
        self.artist.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.artist.setMinimumContentsLength(7)
        self.song=self.field('song',line('待识曲，可先剪辑，投稿前再核对'))
        self.meta_title=heading('录播')
        self.to_art=button('标题与封面  →',lambda:self.tab(1),step=8)
        self.to_parent=button('返回录播',self.go_parent)
        self.identify_btn=button('补歌名',self.identify)
        self.identify_btn.setToolTip('用 DeepSeek 补勾选项缺失的歌名或原唱，保留已有内容。发送字幕前会询问。')
        self.export_btn=button('按手动切点建曲',self.export,'primary',step=3)
        self.render_mode=mode_selector()
        self.render_mode.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.render_mode.currentTextChanged.connect(lambda v:self.mode.setCurrentText(v) if not self.loading else None)
        self.render_help=hint('')
        self.example_thumb=examples.thumbnail(None,self.compare_plans)
        self.example_btn=button('看图选形式',self.compare_plans)
        self.keyer=combo(stage.KEYS)
        self.keyer.currentTextChanged.connect(lambda v:self.stage_change(matte=v))
        self.stage_method=combo([stage.BOX,*stage.KEYS])
        self.stage_method.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.stage_method.currentTextChanged.connect(lambda v:self.stage_change(stage_method=v))
        self.frame_btn=button('调整取景',self.edit_frame,'outline',step=4)
        self.frame_btn.setToolTip('从进度条当前位置取一帧，拖框保留主播，框外铺满所选背景。')
        self.scene_label=hint('')
        self.scene_thumb=examples.thumbnail(None,self.preview_scene)
        self.scene_thumb.setAccessibleName('预览正片背景')
        self.scene_thumb.setToolTip('点击查看当前背景大图')
        self.scene_view=button('查看大图',self.preview_scene,'outline',icon='picture')
        self.scene_view.setAccessibleName('查看背景大图')
        self.scene_thumb.hide()
        self.scene_view.hide()
        self.scene_stamp=None
        self.srt_label=hint('')
        self.srt_nudge=button('试听调整',lambda:self.edit_lyrics(audition=True),'audition')
        self.srt_nudge.setToolTip('边听边对歌词，可调整整首、从某句往后，或只调一句。')
        self.sample_tip=hint('小样从进度条位置开始，未移动时自动找第一句。')
        self.sample_tip.setMaximumHeight(42)
        self.scene_reset=button('用封面底图',lambda:self.stage_change(stage_scene='',scene_prompt=''))
        self.stage_box=QWidget()
        details=QVBoxLayout(self.stage_box)
        details.setContentsMargins(0,0,0,0)
        details.setSpacing(8)
        self.key_label=label('人物抠像')
        self.scene_choose=button('选背景',self.select_scene,step=4)
        self.scene_ai=button('自动画背景',self.draw_scene,step=4)
        self.scene_ai.setToolTip('DeepSeek 按歌曲拟场景，所选图像服务画背景。无需填写提示词。')
        self.scene_custom=button('自定义',lambda:self.draw_scene(custom=True))
        self.scene_custom.setToolTip('查看上次的正片描述，或自己指定场景')
        self.board_btn=button('分镜与原画',self.storyboard,step=4)
        self.shot_strip=ShotStrip(self.storyboard)
        self.shot_strip.setFixedHeight(62)
        self.mix_btn=button('成片设置',self.production_settings,icon='settings')
        self.lyric_search=button('自动对词',self.sync_lyrics,'primary',step=5)
        self.lyric_search.setToolTip('自动找词、按实唱校准并另存。无法可靠匹配时保留原版。')
        self.lyric_more=QPushButton('更多')
        self.lyric_more.setCursor(Qt.PointingHandCursor)
        self.lyric_options=QMenu(self.lyric_more)
        self.lyric_more.setMenu(self.lyric_options)
        self.lyric_options.addAction('重新找歌词',lambda:self.lyric_library(fresh=True))
        self.lyric_edit=self.lyric_options.addAction('改词 / 双语',lambda:self.edit_lyrics())
        self.restore_lyrics=self.lyric_options.addAction('恢复上一版歌词',self.restore_subtitle)
        self.reset_lyrics=self.lyric_options.addAction('用录播转写做草稿',lambda:self.transcript_draft())
        arrange(details,[row(self.key_label,(self.keyer,1),(self.stage_method,1),self.frame_btn),row(self.scene_thumb,(self.scene_label,1),self.scene_view,self.scene_reset),
                row(self.scene_choose,(self.scene_ai,1),self.scene_custom),self.shot_strip,self.board_btn,divider(),self.srt_label,
                row((self.lyric_search,1),self.srt_nudge,self.lyric_more)])
        self.sample_btn=button('生成 8 秒带声小样',self.render_sample,'audition',step=6)
        self.open_sample=button('播放小样',lambda:self.open_file('sample'),'audition')
        self.render_btn=button('导出常规歌切',self.export,'primary',step=7)
        self.product_btn=button('播放成片',lambda:self.open_file('video'),'audition',icon='play')
        self.candidate_label=label('所选歌名','muted')
        self.burn=self.field('burn',QCheckBox('烧录字幕'))
        self.edit_title=heading('确认切点')
        self.visuals=card(row(section_title('画面与歌词','picture'),1,self.example_btn),
                           row(label('视频形式'),(self.render_mode,1)),
                           row(self.example_thumb,(self.render_help,1)),self.burn,self.stage_box,1)
        self.intro_switch=IntroSwitch()
        self.intro_switch.clicked.connect(self.toggle_intro)
        self.intro_btn=button('选段',self.intro_settings,'outline')
        self.delivery=card(row(section_title('预览与导出','export'),1,self.intro_switch,self.intro_btn),
                           self.mix_btn,self.sample_tip,row((self.sample_btn,1),self.open_sample),
                           self.render_btn,self.product_btn)
        self.render_box=QWidget()
        panels=QVBoxLayout(self.render_box)
        panels.setContentsMargins(0,0,0,0)
        panels.setSpacing(10)
        panels.addWidget(self.visuals,1)
        panels.addWidget(self.delivery)
        cut_times=row(label('起点'),self.a,button('用当前帧',lambda:self.mark(self.a)),1,
                      label('终点'),self.b,button('用当前帧',lambda:self.mark(self.b)))
        cut_times.setSpacing(5)
        self.media_edit=card(
            row(mark_icon('cut'),self.edit_title,1,button('试听开头',lambda:self.listen(False),'audition'),button('试听结尾',lambda:self.listen(True),'audition')),
            cut_times,self.export_btn)
        more=button('更多工具',lambda:self.tools_panel.setVisible(self.tools_panel.isHidden()))
        more.setToolTip('本地分段、草稿导入、转写和字幕工具')
        self.tools_panel=QWidget()
        tools_layout=QVBoxLayout(self.tools_panel)
        tools_layout.setContentsMargins(0,0,0,0)
        arrange(tools_layout,[row(button('本地分段',lambda:self.local_music(False)),button('读取草稿',self.read_draft)),
                             row(button('本地转写',self.transcribe),button('字幕选曲',self.scan)),self.sub])
        self.tools_panel.hide()
        self.scan_btn=button('综合选曲  ·  分段、初筛、识曲',self.hybrid,'primary',step=2)
        self.scanbox=card(row(mark_icon('record'),(self.scan_title,1),more),
            self.scan_btn,
            self.tools_panel,
            row(button('勾优先',lambda:self.check_segments(True)),button('清空',lambda:self.check_segments(False)),(self.batch_btn,1)),
            (self.segments,1),row(self.listen_first,self.listen_last,self.listen_cue),self.candidate_info,
            row((self.open_btn,1),button('批量制作',self.render_queue)))
        self.meta=card(row(self.meta_title,self.artist,self.candidate_label,(self.candidate_song,1),(self.song,1),self.identify_btn,self.to_parent,self.to_art))
        self.preview_size=button('缩小预览',self.toggle_preview_size)
        self.leftmedia=card(self.src,(self.preview,1),
                            row(self.zoom,self.range_label,1,button('−0.1 秒',lambda:self.nudge(-100)),button('+0.1 秒',lambda:self.nudge(100))),
                            self.slider,row(self.play,self.timer,1,self.preview_size,button('外部播放',lambda:self.open_file('source'))),
                            audio_row)
        left=QVBoxLayout()
        left.addWidget(self.leftmedia,1)
        left.addWidget(self.media_edit)
        left.addStretch(0)
        self.apply_preview_size()
        body=row(left,self.scanbox,self.render_box)
        body.setSpacing(12)
        body.setStretch(0,6)
        body.setStretch(1,4)
        body.setStretch(2,4)
        self.scanbox.setMinimumWidth(340)
        for widget in (self.meta,self.leftmedia,self.media_edit,self.scanbox):
            widget.layout().setSpacing(8)
            widget.layout().setContentsMargins(11,10,11,10)
        self.leftmedia.setStyleSheet('QPushButton {padding:7px 8px;}')
        self.media_edit.setStyleSheet('QPushButton {padding:7px 7px;}')
        details.setSpacing(6)
        return page(self.meta,body)

    def fit_visuals(self):
        # Prefer actual shots over the example when space is limited.
        concise=not self.scene_thumb.isHidden() or (self.height()<830 and not self.shot_strip.isHidden())
        self.example_thumb.setVisible(not concise)
        self.render_help.setVisible(not concise)
        compact=self.height()<830
        self.scene_thumb.setFixedSize(QSize(73,43) if compact else QSize(100,59))
        self.scene_thumb.setIconSize(QSize(69,39) if compact else QSize(96,54))
        self.sample_tip.setVisible(not (compact and not self.scene_thumb.isHidden()))

    def apply_preview_size(self):
        compact=self.cfg.get('compact_preview',False)
        self.preview_size.setText('恢复预览' if compact else '缩小预览')
        self.leftmedia.setMaximumHeight(380 if compact else 600)

    def toggle_preview_size(self):
        self.cfg['compact_preview']=not self.cfg.get('compact_preview',False)
        self.apply_preview_size()
        self.store.save('settings',self.cfg)

    def preview_controls(self):
        self.media_devices=QMediaDevices(self)
        self.speakers=QComboBox()
        self.speakers.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.speakers.setMinimumContentsLength(10)
        self.speakers.view().setMinimumWidth(380)
        self.volume=QSlider(Qt.Horizontal)
        self.volume.setRange(0,100)
        self.volume.setFixedWidth(94)
        self.volume.setValue(self.cfg.get('preview_volume',65))
        self.volume.setToolTip('仅调整预览音量，不影响导出或系统音量')
        self.volume_text=label('','muted')
        self.volume_text.setFixedWidth(40)
        self.mute=button('静音',self.toggle_mute)
        self.audio=None
        self.refresh_outputs()
        self.update_volume()
        self.volume.valueChanged.connect(self.update_volume)
        self.speakers.activated.connect(self.select_output)
        self.media_devices.audioOutputsChanged.connect(self.refresh_outputs)
        return row(label('声音','muted'),(self.speakers,1),self.mute,self.volume,self.volume_text)

    def refresh_outputs(self,force=False):
        # Qt can retain the endpoint that was active when the player was created.
        default=QMediaDevices.defaultAudioOutput()
        devices={bytes(d.id()).hex():d for d in QMediaDevices.audioOutputs()}
        preferred=self.cfg.get('preview_device','')
        target=devices.get(preferred,default)
        options=[('跟随系统 · '+(default.description() or '暂无设备'),'')]
        options.extend((d.description(),key) for key,d in devices.items())
        if preferred and preferred not in devices:
            options[0]=('设备已断开 · '+(default.description() or '暂无设备'),'')
        if options!=getattr(self,'output_options',None):
            self.output_options=options
            self.speakers.clear()
            for name,key in options:self.speakers.addItem(name,key)
        self.speakers.setCurrentIndex(max(0,self.speakers.findData(preferred)))
        self.speakers.setToolTip(self.speakers.currentText()+'。重新选择可重连设备。')
        key=bytes(target.id()).hex()
        if force or self.audio is None or key!=self.bound_device:
            old=self.audio
            self.audio=QAudioOutput(target,self)
            self.audio.setVolume(self.volume.value()/100)
            self.audio.setMuted(old.isMuted() if old else self.cfg.get('preview_muted',False))
            self.player.setAudioOutput(self.audio)
            self.bound_device=key
            if old:old.deleteLater()

    def select_output(self,index):
        self.cfg['preview_device']=self.speakers.itemData(index) or ''
        self.refresh_outputs(force=True)
        self.store.save('settings',self.cfg)
        self.say('预览输出已切换至 '+(self.audio.device().description() or '暂无音频设备'))

    def update_volume(self):
        level=self.volume.value()
        self.audio.setVolume(level/100)
        self.volume_text.setText(f'{level}%')
        self.mute.setText('取消静音' if self.audio.isMuted() else '静音')
        if self.cfg.get('preview_volume',65)!=level:
            self.cfg['preview_volume']=level
            self.store.save('settings',self.cfg)

    def toggle_mute(self):
        self.audio.setMuted(not self.audio.isMuted())
        self.cfg['preview_muted']=self.audio.isMuted()
        self.update_volume()
        self.store.save('settings',self.cfg)

    def play_state(self,*_):
        self.play.setIcon(symbol('pause' if self.player.isPlaying() or self.opening else 'play','white'))
        self.play.setText('取消加载' if self.opening else '暂停' if self.player.isPlaying() else '播放')

    def pause_preview(self):
        if self.opening:
            self.opening=False
            self.preview_bound=False
            self.preview.setCurrentIndex(0)
        if self.player.isPlaying():self.player.pause()
        self.play_state()

    def preview_error(self,*_):
        if not self.preview_bound:return
        self.preview_bound=self.opening=False
        self.limit=None
        self.preview.setCurrentIndex(0)
        self.play_state()
        self.say('播放器无法预览此格式，可用外部播放器核对切点。')

    def play_preview(self):
        if not self.t or not self.t['source']:return
        self.refresh_outputs()
        url=QUrl.fromLocalFile(self.t['source'])
        if not self.preview_bound:
            self.preview_bound=self.opening=True
            self.preview.setCurrentIndex(1)
            self.play_state()
            if self.player.source()!=url or self.player.mediaStatus()==QMediaPlayer.InvalidMedia:
                self.player.setSource(url)
            self.media_ready(self.player.mediaStatus())
            return
        if not self.opening:self.start_playback()

    def start_playback(self):
        if self.audio.device().isNull():
            self.say('没有可用的音频输出设备，请连接耳机或音箱。')
        elif self.audio.isMuted() or not self.volume.value():
            self.say('预览已静音或音量为零，请在播放器下方调整。')
        elif self.player.mediaStatus()==QMediaPlayer.LoadedMedia and not self.player.hasAudio():
            self.say('播放器没有检测到可用音轨，请核对原片。')
        self.player.play()

    def art_page(self):
        self.artist2=combo([])
        self.artist2.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.artist2.setMinimumContentsLength(4)
        self.song2=line('待识曲，生成前核对歌名')
        self.policy=self.field('art_policy',combo([]))
        self.mode=self.field('video_mode',mode_selector())
        self.compare_btn=button('形式图解',self.compare_plans)
        self.plan_btn=button('查看制作单',self.view_plan)
        self.copy_btn=button('DeepSeek 拟标题',self.copywriting,'primary',step=8)
        self.generate_btn=button('生成一张',self.generate,'primary',step=9)
        self.ref_btn=button('选参考图',self.pick_ref)
        self.prompt_title=heading('千问封面')
        self.cover_scene_btn=button('取景与完整提示词',self.edit_cover_scene,'outline')
        self.artist2.currentTextChanged.connect(lambda x:self.artist.setCurrentText(x) if not self.loading else None)
        self.song2.editingFinished.connect(self.prepare_art)
        self.song2.textChanged.connect(lambda x:self.song.setText(x) if not self.loading else None)
        self.original=self.field('original',line('待补全'))
        self.credit_label=label('原唱','muted')
        self.title=self.field('title',art_ui.TitleInput())
        self.notes=self.field('notes',area('写下本场实唱听感、已核实的短歌词和曲意，供 DeepSeek 参考。',59))
        self.titles=QListWidget()
        self.titles.itemActivated.connect(lambda item:self.title.setText(item.text()))
        self.titles.itemClicked.connect(lambda item:self.title.setText(item.text()))
        self.prompt=self.field('prompt',area('场景、光线、构图、文字位置。可描述希望保留的留白区域。',85))
        self.ref=self.field('ref',line())
        self.ref.hide()
        self.background=self.field('background',line('本曲的场景图，不含人物和文字'))
        self.bg_btn=button('选背景图',self.pick_background)
        self.placement=self.field('placement',combo(['人物在右','人物在左']))
        self.gallery=QListWidget()
        self.gallery.setObjectName('gallery')
        self.gallery.setViewMode(QListView.IconMode)
        self.gallery.setMovement(QListView.Static)
        self.gallery.setWrapping(False)
        self.gallery.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.gallery.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.gallery.currentItemChanged.connect(self.choose_reference)
        self.gallery_key=None
        self.source_title=heading('人物原图')
        self.plan_hint=hint('')
        self.import_btn=button('导入成品封面',self.pick_cover,step=9)
        self.view_btn=button('查看大图',lambda:self.open_file('cover'))
        self.covers=QComboBox()
        self.covers.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.covers.activated.connect(self.choose_cover)
        self.package_btn=button('另存投稿包',self.package)
        self.to_draft=button('查看投稿资料  →',self.show_materials,'primary',step=10)
        self.field('statement',combo(c.STATEMENTS))
        return art_ui.build(self)

    def show_materials(self):
        self.tools_window.accept()
        self.chat.submit('投稿资料')

    def draft_page(self):
        self.video=hint('')
        self.draft_title=hint('')
        self.draft_cover=hint('')
        self.tag=self.field('tags',line())
        self.tag.setAccessibleName('本曲普通标签')
        self.tag.setClearButtonEnabled(False)
        self.tag.editingFinished.connect(self.show_song_tags)
        self.tag_origin=label('主播标签','muted')
        self.reset_tags=button('恢复主播标签',self.reset_song_tags)
        self.tag.setMinimumWidth(100)
        self.statement2=combo(c.STATEMENTS)
        self.statement2.currentTextChanged.connect(lambda s:self.fields['statement'].setCurrentText(s) if not self.loading else None)
        self.uid=label('')
        self.report=QPlainTextEdit()
        self.report.setReadOnly(True)
        self.report.setMinimumHeight(146)
        self.report.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Ignored)
        self.logs=area('',80)
        self.logs.setPlaceholderText('在此查看预检、填稿和核验记录')
        self.logs.setReadOnly(True)
        self.file_btn=button('换成片',self.pick_video)
        self.cover_btn=button('换封面',self.pick_cover)
        self.check_btn=button('离线预检',self.check,'primary',step=10)
        self.fill_btn=button('上传并填稿',self.fill_once,'primary',step=11)
        self.resume_btn=button('续填原页',lambda:self.send('resume'))
        self.verify_btn=button('核验原页',lambda:self.send('verify'),'outline')
        self.done_btn=button('登记已发布',self.register,'outline')
        self.job_btn=button('刷新进度',lambda:self.poll(True))
        self.draft_play=button('播放成片',lambda:self.open_file('video'),'audition',icon='play')
        self.publishmeta=card(row(section_title('版本与文件','folder'),1,self.draft_play,self.file_btn,self.cover_btn),
                self.video,self.draft_cover,self.draft_title,row(self.statement2,self.tag_origin,(self.tag,1),self.reset_tags,self.check_btn))
        self.actions=card(row(section_title('专用 Chrome','window'),1,self.uid,button('打开登录页',lambda:self.browser('open')),
                              button('检查账号',lambda:self.browser('status'))),
                    hint('每点一次「上传并填稿」都会新开一页并上传一次。只改原页请选「续填原页」。最后请在 B 站发布。'),
                    row(self.fill_btn,self.verify_btn,self.resume_btn,self.job_btn,1,self.done_btn),self.logs)
        self.collection_label=label('','chip')
        self.post_settings=button('主播投稿设置',self.manage_performers,'outline')
        self.report_card=card(row(section_title('实际填稿内容','check'),1,self.collection_label,self.post_settings),
                              (self.report,1))
        return page(self.publishmeta,(self.report_card,1),self.actions)

    def settings_page(self):
        self.deep=combo(['deepseek-flash','deepseek-v4-pro'])
        self.deep.setEditable(True)
        self.img=combo(ai.IMAGES)
        self.service=combo([kling.QWEN,kling.ASK])
        self.ws=line('填专属域名第一段，例如 llm-…，不含地域和路径')
        self.endpoint=hint('')
        self.region=combo(ai.REGIONS)
        self.keys={}
        self.cfgfields={'image_service':self.service,'deep':self.deep,'image':self.img,'workspace':self.ws,'region':self.region,
                        'ced_mode':combo(list(ced_runtime.MODES))}
        def keyform(service,caption,*fields):
            w=line()
            w.setEchoMode(QLineEdit.Password)
            self.keys[service]=w
            provider='DeepSeek' if service=='deep' else '阿里云百炼'
            link=button('官网获取 API Key',lambda:self.open_key_page(service),'textLink')
            link.setAccessibleName(f'打开{provider}官方 API Key 页面')
            link.setToolTip(f'在默认浏览器打开{provider}的 API Key 管理页'+
                            ('，使用当前选中的服务地域' if service=='image' else ''))
            layout=form(*fields,(caption,w))
            actions=row(link,1,button('清除',lambda:self.clear_key(service),'danger'),
                        button('保存并测试',lambda:self.test_api(service),'outline'))
            layout.addLayout(actions,layout.rowCount(),0,1,2)
            return layout
        def pathrow(k,mode='folder'):
            w=line()
            self.cfgfields[k]=w
            w.textChanged.connect(w.setToolTip)
            def pick():
                f=QFileDialog.getExistingDirectory(self,'选择目录') if mode=='folder' else QFileDialog.getOpenFileName(self,'选择 Python','','python.exe (*.exe)')[0]
                if f: w.setText(f)
            return row((w,1),button('浏览',pick,icon='folder'))
        self.cfgfields['uid']=line('仅投稿时需要，选歌和导出可留空')
        self.cfgfields['video_encoder']=combo([video_encoder.AUTO,video_encoder.CPU])
        self.cfgfields['video_encoder'].setToolTip('小样、正片和批量导出共用。自动模式会先试用 NVENC，显卡编码不可用时回退到 CPU。')
        self.endpoint.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.deep.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.img.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        grid=QGridLayout()
        grid.setSpacing(14)
        grid.setColumnStretch(0,1)
        grid.setColumnStretch(1,1)
        grid.addWidget(card(section_title('DeepSeek  ·  选曲与文案','pen'),divider(),
                            keyform('deep','API Key',('模型',self.deep)),
                            hint('用于自主规划、选曲和文案，费用由你的账号承担。'),1),0,0)
        self.service.setAccessibleName("生图服务")
        self.service.setToolTip('千问图像和短段识曲共用百炼的地域、业务空间与密钥。')
        self.service.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        grid.addWidget(card(row((self.service,1),button('连接可灵',lambda:self.run('请在浏览器授权可灵…',lambda _:kling.connect(),self.say)),
                                button('查余额',lambda:self.run('查询可灵…',lambda _:kling.check(),self.say))),divider(),
                            keyform('image','百炼 Key',('千问模型',self.img),('服务地域',self.region),
                                    ('业务空间',self.ws)),self.endpoint,1),1,0)
        self.cfgfields['ced_mode'].setAccessibleName('CED 歌声分析')
        self.cfgfields['ced_mode'].setToolTip('仅 CPU 使用内置 INA 和 CED-Small。关闭 CED 后仍可使用 INA 音乐分段。')
        grid.addWidget(card(row(section_title('本地分段','record'),1,label('CED'),self.cfgfields['ced_mode'],
                                button('自检 GPU',self.test_gpu,'outline')),
                            divider(),form(('外部项目',pathrow('segmenter')),('分段 Python',pathrow('gpu_python','file'))),
                            hint('已内置 INA 音乐分段。上方路径仅供外部 GPU 版和旧草稿使用。'),
                            hint(c.whisper_status()),1),0,1)
        grid.addWidget(card(section_title('视频导出与投稿','folder'),divider(),
                            form(('视频编码',self.cfgfields['video_encoder']),('作品根目录',pathrow('output')),('外部脚本（选填）',pathrow('scripts')),
                                 ('投稿 Python',pathrow('python','file')),('预期账号 UID',self.cfgfields['uid'])),
                            1),1,1)
        self.cfgfields['scripts'].setPlaceholderText('留空使用内置投稿工具')
        self.cfgfields['segmenter'].setPlaceholderText('留空使用内置 INA 分段')
        self.cfgfields['gpu_python'].setPlaceholderText('仅外部 INA 分段需要')
        from .disk import show_storage
        storage = button('存储与缓存',lambda:show_storage(self),'outline',icon='folder')
        storage.setVisible(c.ROOT is not None)
        self.auto_services_box=QCheckBox('允许自动调用付费服务，免逐次确认')
        self.auto_services_box.setChecked(self.cfg.get('auto_services') is True)
        self.auto_services_box.setToolTip('适用于本机发起的歌切任务，按服务商实际用量计费。关闭并保存可恢复逐次确认。')
        view=page(grid,card(self.auto_services_box,
                           hint('按需联网识曲、查询歌词、用千问听短段原声识曲、用 DeepSeek 核对转写、规划及写文案。可能发送短段原声、对话、字幕和参考图。'),
                           hint('自动歌切会保存可撤销的候选，选歌建项后继续制作小样和封面。导出和上传仍需确认。'),
                           row((hint('密钥通过 Windows 当前用户加密保存。测试仅查询模型列表，不生成内容。'),1),storage,
                                button('保存设置',self.save_settings,'primary',icon='check'))),1)
        for i in range(grid.count()):
            panel=grid.itemAt(i).widget()
            panel.layout().setSpacing(10)
            panel.layout().setContentsMargins(16,12,16,12)
        for k,w in self.cfgfields.items():
            if isinstance(w,QComboBox): w.setCurrentText(self.cfg[k])
            else: w.setText(self.cfg[k])
        if not kling.valid_service(self.cfg):
            self.service.setPlaceholderText('请重新选择生图服务')
            self.service.setCurrentIndex(-1)
        def preview_endpoint():
            service=self.service.currentText()
            if service!=kling.QWEN:
                self.endpoint.setText('请选择生图服务' if not service else '可灵 Image 4.0 · 2K · 按生成张数计费')
                return
            try:
                host=ai.base('image',dict(workspace=self.ws.text().strip(),region=self.region.currentText()))
                self.endpoint.setText('生图地址  '+host+ai.IMAGE_ROUTE)
            except ValueError as e:self.endpoint.setText(str(e))
        self.service.currentTextChanged.connect(preview_endpoint)
        self.ws.textChanged.connect(preview_endpoint)
        self.region.currentTextChanged.connect(preview_endpoint)
        preview_endpoint()
        self.key_hints()
        return view

    def say(self,text):
        self.status.setText(text.replace('\n',' ')[:180])
        self.status.setToolTip(text)

    def warn(self,text):
        self.say(text)
        msg=QMessageBox(QMessageBox.Warning,'请检查','',parent=self)
        msg.setTextFormat(Qt.PlainText)
        msg.setText(text[:900])
        msg.exec()

    def cancel_work(self):
        if self.busy and self.worker:
            self.worker.requestInterruption()
            self.say('正在停止。已发送的模型请求会等待返回，仍可能计费。')
            self.cancel_btn.setEnabled(False)

    def run(self,msg,fn,done,failed=None,cancellable=False):
        if self.busy: return
        self.busy=True
        self.say(msg)
        self.progress.show()
        self.cancel_btn.setVisible(cancellable)
        self.cancel_btn.setEnabled(True)
        self.pause_preview()
        self.stack.setEnabled(False)
        self.worker=Worker(fn)
        self.worker.progress.connect(self.say)
        def finish():
            w=self.worker
            self.busy=False
            self.stack.setEnabled(True)
            self.progress.hide()
            self.cancel_btn.hide()
            try:
                if w.error:
                    if not failed or not failed(w.error):self.warn(w.error)
                else: done(w.result)
            except Exception as e: self.warn(str(e))
            w.deleteLater()
        self.worker.finished.connect(finish)
        self.worker.start()

    def open_key_page(self,service):
        try:
            url=ai.key_page(service,self.region.currentText())
        except ValueError as e:
            self.warn(str(e))
            return
        if not QDesktopServices.openUrl(QUrl(url)):
            self.warn('无法打开默认浏览器，请复制以下官网地址手动访问。\n'+url)

    def key_hints(self):
        for name,w in self.keys.items():
            w.setPlaceholderText('已保存，留空不变' if (c.CONFIG/(name+'.bin')).exists() else
                '已从环境变量读取' if os.getenv(ai.ENV[name]) else '输入密钥或使用 '+ai.ENV[name])

    def clear_key(self,name):
        if ask(self,'清除密钥','删除本机保存的密钥？环境变量不受影响。'):
            ai.save_key(name,'')
            self.keys[name].clear()
            self.key_hints()

    def save_settings(self):
        cfg=self.cfg.copy()
        cfg['auto_services']=self.auto_services_box.isChecked()
        cfg.update({k:(w.currentText() if isinstance(w,QComboBox) else w.text()).strip() for k,w in self.cfgfields.items()})
        try:
            if not kling.valid_service(cfg):raise ValueError(kling.LOCK)
            if cfg['uid'] and (not cfg['uid'].isascii() or not cfg['uid'].isdecimal()): raise ValueError('UID 必须是数字。')
            if not Path(cfg['output']).is_absolute() or not cfg['deep']: raise ValueError('请填写完整的输出路径和模型名。')
            if not kling.selected(cfg):ai.base('image',cfg)
            for name,w in self.keys.items():
                if w.text().strip():
                    ai.save_key(name,w.text().strip())
                    w.clear()
            self.key_hints()
            self.store.save('settings',cfg)
            if getattr(self,'chat',None) and cfg['auto_services']!=self.cfg.get('auto_services'):
                self.chat.cloud_allowed=False
                self.chat.planning_revoked=False
            self.cfg=cfg
            if getattr(self,'chat',None):
                self.chat.planning_badge.setText(cfg['deep'])
            if self.t:self.configure_art()
            self.say('设置已保存。')
            self.summary()
            return True
        except Exception as e:
            self.warn(str(e))
            return False

    def test_api(self,name):
        if self.save_settings():
            self.run('查询服务商模型列表…',lambda _:ai.test_service(name,self.cfg),self.say)

    def test_gpu(self):
        if self.save_settings():
            self.run('检查分段环境…',lambda _:selection.gpu_probe(self.cfg),self.say)

    def tab(self,i):
        if self.busy:return
        self.pause_preview()
        if self.t and self.t['kind']=='recording' and i in (1,2):i=0
        if i!=3 and not self.t:return
        title=('录播选曲' if self.t and self.t['kind']=='recording' else '切点与正片',
               '标题与封面','投稿核验','模型与路径设置')[i]
        self.tools_window.setWindowTitle('声帧 Agent  ·  '+title)
        self.stack.setCurrentIndex(i)
        if i==1:self.prepare_art()
        self.summary()
        if i==3:self.say('先保存密钥，再测试连接。未配置模型也可以剪辑和预检。')
        elif not self.t:self.say('从左侧导入录播或已有成品目录，新建第一条歌曲任务。')
        else:self.say(self.t['message'] or '编辑内容自动保存在本机。')

    def persist(self):
        self.pending.stop()
        if self.t:self.store.save(self.t['id'],self.t)

    def refresh_performers(self):
        prior=self.loading
        self.loading=True
        try:
            for selector in (self.artist,self.artist2):
                selector.clear()
                selector.addItem('选择演唱者','')
                for i,key in enumerate(self.performers):
                    name=performers.profile(self.cfg,key)['name']
                    selector.addItem(avatar(name,i),name,key)
                selector.addItem(self.add_performer_label,None)
                if self.t:selector.setCurrentIndex(max(0,selector.findData(self.t['artist'])))
        finally:self.loading=prior

    def manage_performers(self,*,create=False):
        if self.busy:return
        self.pause_preview()
        dialog=performers.Manager(self,create=create)
        if dialog.exec()==QDialog.Accepted:
            self.save_performer(*dialog.change)
        dialog.deleteLater()

    def save_performer(self,key,values,use=False):
        clip_edits={}
        if (use and self.t and self.t['kind']=='clip' and self.t['artist']==key
                and not self.t['locked'] and self.t['state'] not in (*c.ACTIVE,'已登记发布')):
            clip_edits=performers.clip_changes(self.t,self.cfg,values)
        cfg=copy.deepcopy(self.cfg)
        cfg.setdefault('profiles',{})[key]=values
        if key not in c.ARTISTS and key not in cfg.get('performers',[]):cfg.setdefault('performers',[]).append(key)
        changes=[('settings',cfg)]
        self.cfg=cfg
        if key not in self.performers:self.performers.append(key)
        for item in self.tasks:
            if item['artist']==key:
                checked=bool(item.get('check') or item.get('snap'))
                performers.apply_profile(item,cfg)
                if checked and not (item.get('check') or item.get('snap')):changes.append((item['id'],item))
                self.update_node(item)
        self.store.save_many(changes)
        self.refresh_performers()
        self.gallery_key=None
        if self.t and use and not self.t['locked'] and self.t['artist']!=key:
            self.artist.setCurrentIndex(self.artist.findData(key))
        elif self.t and self.t['artist']==key and not self.t['locked']:
            if clip_edits:
                if 'video_mode' in clip_edits or 'matte' in clip_edits:
                    self.reset_render()
                if 'matte' in clip_edits:
                    self.t.pop('stage_method',None)
                    self.t.pop('frame_box',None)
                self.t.update(clip_edits)
                if 'video_mode' in clip_edits:
                    render_history.retire_live_intro(self.t)
                    render_history.reconnect(self.t)
                self.load()
            self.persist()
            if self.stack.currentIndex()==1:self.refresh_gallery()
            self.summary()
        target=c.posting_defaults(cfg,key)['collection']
        self.say('已保存主播「'+values['name']+'」 · '+('投稿合集「'+target+'」' if target else '不选合集')
                 + ('。投稿参数已更新，请重新预检。' if len(changes)>1 else '。'))

    def edited(self,name):
        if not self.t or self.loading or self.t['locked']:return
        w=self.fields[name]
        val=(w.text() if isinstance(w,QLineEdit) else w.toPlainText() if isinstance(w,QPlainTextEdit)
             else w.currentText() if isinstance(w,QComboBox) else w.isChecked())
        if name=='artist':
            if val==self.add_performer_label:
                self.refresh_performers()
                return self.manage_performers(create=True)
            val=self.artist.currentData() or ''
            if val!=self.t['artist'] and self.t['kind']=='clip' and any(self.t.get(k) for k in ('cover','video','stage_scene','boards','sample','ref','background')):
                if not ask(self,'更换本项目的主播','更换主播会重置本项目的画面、封面和导出设置。磁盘文件保留。只想改名请使用左侧「主播管理」。仍要更换？'):
                    self.refresh_performers()
                    return
        if isinstance(val,str): val=val.strip()
        if name=='tags' and not c.tag_list(val):val=''
        if val==self.t.get(name):return
        reset=(name in ('artist','video_mode','burn') or (name=='song' and self.t['video_mode']==c.RADIO)
               or (name=='background' and self.t['video_mode'] in (c.STAGE,c.OP) and not self.t.get('stage_scene')))
        if reset:self.reset_render()
        self.t[name]=val
        if name=='video_mode':render_history.retire_live_intro(self.t)
        if name=='video_mode' and val in (c.ACTOR,c.BACKDROP,*c.SCENERY):
            from . import strategy
            self.t['video_material']=strategy.materials(self.t,strategy.profile(self))[int(val==c.BACKDROP)]
        if name in ('song','art_policy','video_mode','placement') and self.t.get('auto_cover_prompt')==self.t.get('prompt') and self.t.get('prompt'):
            self.t.pop('auto_cover_prompt',None)
            self.prompt.clear()
        if name=='original':
            self.t.update(original_source='手填' if val else '',original_url='',original_edited=True)
        if name=='song':
            self.t.pop('scene_prompt',None)
            if self.t.get('auto_scene') and self.t.get('auto_scene')==self.t.get('background'):
                self.t.update(auto_scene='',background='')
                self.background.clear()
                if not self.t.get('art_custom'):
                    self.t['art_policy']=performers.profile(self.cfg,self.t['artist'])['policy']
                    self.configure_art()
            if self.t.get('original_source') not in ('手填','',None):
                c.clear_credit(self.t)
                self.original.blockSignals(True)
                self.original.clear()
                self.original.blockSignals(False)
            self.t['original_edited']=False
            self.t['song_edited']=True
            self.identify_btn.setVisible(bool(self.t['source'] and not val))
        if name=='art_policy':
            self.t['art_custom']=True
            self.t.pop('frame_only',None)
        if name=='artist':
            self.t.update(background='',stage_scene='',ref='',foreground='',boards={},prompt='')
            self.t.pop('frame_box',None)
            self.t.pop('stage_method',None)
            performers.apply_profile(self.t,self.cfg,defaults=True)
            render_history.retire_live_intro(self.t)
            self.t.pop('board_ref',None)
            self.t.pop('scene_prompt',None)
            self.t.pop('scene_history',None)
            self.background.clear()
            self.prompt.clear()
            self.mode.blockSignals(True)
            self.mode.setCurrentText(self.t['video_mode'])
            self.mode.blockSignals(False)
            self.configure_art()
            self.ref.clear()
            self.t['ref']=''
            if self.t['kind']!='product':
                self.t['covers']=[]
                self.t['cover']=''
                self.covers.clear()
                self.covers.hide()
                self.update_cover()
        if name in ('artist','song','title','statement','original','tags','art_policy','video_mode'):self.invalidate()
        restored=render_history.reconnect(self.t) if name=='video_mode' else ''
        if name in ('artist','art_policy','video_mode'):
            self.configure_art()
            if self.stack.currentIndex()==1:self.prepare_art()
            self.say(restored or ('旧版本已保留，可说「查看历史成片」。' if reset and self.t.get('render_history')
                                  else '已更新制作选项，请核对画面、标题和封面。'))
        if name in ('ref','notes') and self.stack.currentIndex()==1:self.sync_reference()
        if name=='background':self.background.setToolTip(val)
        if name in ('artist','song','statement'):
            self.loading=True
            if name=='song' and self.song2.text()!=self.song.text():self.song2.setText(self.song.text())
            self.artist2.setCurrentIndex(self.artist.currentIndex())
            self.statement2.setCurrentText(self.fields['statement'].currentText())
            self.loading=False
        self.summary()
        self.pending.start(350)

    def invalidate(self):
        self.t.pop('snap',None)
        self.t.pop('check',None)
        self.t['job']=''
        self.t['state']='待预检' if self.t['video'] else '待编辑'
        self.t['message']=''

    def update_node(self,t):
        if self.chat:
            self.chat.update_project(t)

    def refresh_list(self,index):
        self.nodes={t['id']:t for t in self.tasks}
        self.select_project(self.tasks[index]['id'] if self.tasks else None)

    def select_project(self,key):
        if self.t and self.t in self.tasks:self.persist()
        self.t=self.nodes[key] if key is not None else None
        for i in range(3):self.stack.widget(i).verticalScrollBar().setValue(0)
        self.load()
        if self.tools_window.isVisible():
            self.tab(2 if self.t and self.t['locked'] else 1 if self.t and not self.t['source'] else 0)

    def go_parent(self):
        self.select_project(self.t['parent_id'])

    def load(self):
        t=self.t or c.task(artist='')
        self.loading=True
        self.limit=None
        # Do not tear down the FFmpeg pipeline while Qt is resizing the selection
        # panel. A paused player can be reused, even across cuts of the same file.
        self.pause_preview()
        self.preview_bound=False
        self.preview.setCurrentIndex(0)
        self.idle_preview.setText('▶    点击播放或试听，预览当前录播' if t['source'] else
                                  '♫    导入录播，试听并标记每首歌的起止位置')
        root=t['kind']=='recording'
        self.zoom.setCurrentIndex(0 if root else 1)
        self.set_range(t['start'])
        self.show_time(t['start'])
        if t['artist'] and t['artist'] not in self.performers:
            self.performers.append(t['artist'])
            self.refresh_performers()
        performers.apply_profile(t,self.cfg)
        self.meta_title.setText('录播' if root else '单曲' if t['source'] else '成品')
        self.candidate_label.setVisible(root)
        self.candidate_song.setVisible(root)
        self.song.setVisible(not root)
        self.to_art.setVisible(not root)
        self.identify_btn.setVisible(root or bool(t['source'] and not t['song']))
        self.to_parent.setVisible(t['parent_id'] in self.nodes)
        self.scanbox.setVisible(root)
        self.export_btn.setVisible(root)
        self.render_box.setVisible(t['kind']=='clip')
        self.edit_title.setText('手动切点' if root else '确认切点')
        self.configure_art()
        self.src.setText((Path(t['source']).name[:44]+'   ·   '+t.get('info','')) if t['source'] else '未关联录播，可从左侧导入')
        self.src.setToolTip(t['source'])
        self.sub.setText(Path(t['transcript']).name[:38] if t['transcript'] else '可用本地 Whisper 转写录播')
        self.a.setText(c.clock(t['start']))
        self.b.setText(c.clock(t['end']))
        for name,w in self.fields.items():
            v=t[name]
            if name=='artist':w.setCurrentIndex(max(0,w.findData(v)))
            elif isinstance(w,QComboBox):w.setCurrentIndex(max(0,w.findText(v)))
            elif isinstance(w,QLineEdit):w.setText(v)
            elif isinstance(w,QPlainTextEdit):w.setPlainText(v)
            else:w.setChecked(v)
        self.artist2.setCurrentIndex(self.artist.currentIndex())
        self.song2.setText(t['song'])
        self.statement2.setCurrentText(t['statement'])
        self.populate_candidates()
        self.titles.clear()
        self.titles.addItems(t.get('titles',[]))
        for i in range(self.titles.count()):self.titles.item(i).setToolTip(self.titles.item(i).text())
        self.titles.setVisible(bool(t.get('titles')))
        self.empty_titles.setVisible(not t.get('titles'))
        self.covers.clear()
        for f in t['covers']:
            self.covers.addItem(Path(f).name,f)
        self.covers.setCurrentIndex(self.covers.findData(t['cover']))
        self.covers.setVisible(len(t['covers'])>1 or bool(t['covers'] and not t['cover']))
        self.update_cover()
        editable=bool(self.t) and not t['locked']
        for w in [self.artedit,self.artside,self.properties,self.submission,self.meta,self.tag,self.statement2,self.file_btn,self.cover_btn,self.check_btn]:
            w.setEnabled(editable)
        for w in [self.media_edit,self.scanbox,self.render_box]:w.setEnabled(editable and bool(t['source']))
        self.leftmedia.setEnabled(bool(t['source']))
        self.loading=False
        if self.stack.currentIndex()==1 and not root:self.prepare_art()
        self.summary()

    def summary(self):
        t=self.t or c.task()
        is_cfg=self.stack.currentIndex()==3
        name=Path(t['source']).stem if t['kind']=='recording' else c.clip_name(t)
        if t.get('version_label'):name+=' · '+t['version_label']
        if t['kind']=='recording':
            name=c.re.sub(r'^录制-\d+-20\d{6}-\d{6}-\d{3}-','',name)
        self.head.setText('模型设置' if is_cfg else t.get('project_name') or name if self.t else '开始制作歌切')
        self.head.setToolTip(self.head.text())
        self.chip.setText('本机配置' if is_cfg else '录播 · 选曲' if t['kind']=='recording' else t['state'] if self.t else '等待导入')
        self.update_node(t)
        source=t.get('original_source','') if t['original'] else ''
        self.credit_label.setToolTip(source)
        length=len(self.title.text())
        self.counter.setText(f'{length} / 80')
        self.counter.setStyleSheet('color:#c64747' if length>80 else '')
        self.titles.viewport().update()
        if self.stack.currentIndex()==1:self.refresh_draft()
        self.original.setToolTip(t.get('original_url') or ('请核对原唱，点输入框可修改。' if t['original'] else '识曲时自动核对原唱，未确定时可以手填。'))
        self.uid.setText('UID  '+(self.cfg['uid'] or '未设置'))
        self.draft_play.setEnabled(bool(t['video']))
        self.video.setText('成片    '+(t['video'] or '请导出歌切或选择成片'))
        self.draft_cover.setText('封面    '+(t['cover'] or '请在标题与封面页选择图片'))
        self.draft_title.setText('标题    '+(t['title'] or '待填写'))
        prefs=c.posting(t,self.cfg)
        target=t.get('check',{}).get('collection',prefs['collection']) if t['locked'] else prefs['collection']
        prefix='处理中 · ' if t['state'] in c.ACTIVE else ''
        self.collection_label.setText(prefix+('合集 · '+target[:18]+('…' if len(target)>18 else '') if target else '不选合集'))
        self.collection_label.setToolTip(target or '不选合集')
        self.post_settings.setEnabled(bool(self.t and not t['locked']))
        if self.stack.currentIndex()==2 and self.t:
            self.show_song_tags(keep_input=self.tag.hasFocus() and self.tag.isModified())
            report=self.report_text(t)
            if self.report.toPlainText()!=report:self.report.setPlainText(report)
        self.logs.setPlainText('\n'.join(t['log'][-20:])+('\n'+t['message'] if t['message'] else ''))
        self.logs.verticalScrollBar().setValue(self.logs.verticalScrollBar().maximum())
        self.fill_btn.setEnabled(bool(t['video']) and t['state'] not in c.ACTIVE and c.can_draft(t,self.cfg))
        can=c.has_draft(t)
        self.resume_btn.setEnabled(can)
        self.verify_btn.setEnabled(can)
        self.done_btn.setEnabled(can)
        self.job_btn.setEnabled(bool(t['job']) and t['state']!='已登记发布')
        self.check_btn.setEnabled(not t['locked'] and c.can_draft(t,self.cfg))
        self.check_btn.setToolTip('' if c.can_draft(t,self.cfg) else '请在主播投稿设置填写 B 站昵称，或另存投稿包手动上传。')
        self.guidance()

    def guidance(self):
        t=self.t
        if not t:return
        if t['kind']=='clip':
            mode=t['video_mode']
            regular=mode==c.STAGE
            board=mode in c.ILLUSTRATED
            need_bg=regular or mode==c.OP
            key=regular or mode==c.RADIO
            for combo_box,val in [(self.render_mode,mode),(self.keyer,stage.profile(t)),(self.stage_method,stage.method(t))]:
                combo_box.blockSignals(True)
                combo_box.setCurrentText(val)
                combo_box.blockSignals(False)
            self.render_help.setText(stage.guide(t))
            examples.set_thumbnail(self.example_thumb,mode)
            self.stage_box.setVisible(mode!=c.LIVE or t['burn'])
            self.key_label.setVisible(key)
            self.keyer.setVisible(key and not regular)
            self.stage_method.setVisible(regular)
            self.frame_btn.setVisible(regular and stage.method(t)==stage.BOX)
            self.key_label.setText('人物画面' if regular else '特写位置' if mode==c.RADIO else '人物抠像')
            for w in (self.scene_choose,self.scene_ai,self.scene_custom,self.scene_label):w.setVisible(need_bg)
            self.board_btn.setVisible(board)
            self.shot_strip.set_shots(scenes.boards(t) if board else [])
            self.render_mode.setToolTip(self.render_help.text())
            self.board_btn.setText(f"分镜与原画   ·   已配 {sum(bool(v.get('path')) for v in scenes.boards(t))} 张")
            self.mix_btn.setText('成片设置    ·    '+('竖屏' if t.get('portrait') else '横屏')+'    /    '+sound.choice(t))
            path=stage.scene(t)
            self.update_scene_thumbnail(path if need_bg else '')
            self.fit_visuals()
            self.scene_label.setText(('正片背景' if t.get('stage_scene') else '封面底图') if path else '可直接自动画背景，或选择本地场景图')
            if need_bg and path and self.scene_thumb.isHidden():self.scene_label.setText('背景无法读取，请重新选图')
            self.scene_label.setToolTip(path+('\n'+t['scene_prompt'] if path and path==t.get('stage_scene') and t.get('scene_prompt') else ''))
            self.scene_reset.setVisible(need_bg and bool(t.get('stage_scene') and t['background']))
            self.scene_label.setVisible(need_bg and self.scene_reset.isHidden())
            if mode==c.OP and not path:self.scene_label.setText('导入透明动作 PNG 时需要指定底图')
            origin=t.get('lyric_origin') or '单曲字幕'
            extra=f" · 微调 {t['lyric_offset']/1000:+.2f} 秒" if t.get('lyric_offset') else ''
            if t.get('lyric_review'):extra+=f" · {len(t['lyric_review'])} 句建议试听"
            self.srt_label.setText(origin+extra if t['subtitle']
                                   else '歌词待校准 · 当前不叠加歌词' if songbook.uncaptioned(t)
                                   else '点「自动对词」，自动找词并跟着人声对齐' if stage.needs_lyrics(t) else '原画不烧字幕')
            self.srt_label.setToolTip(t['subtitle'] or '先查询 LRCLIB 和网易云音乐的同步歌词，再按实唱校准时间轴。')
            self.lyric_edit.setVisible(bool(t['subtitle']))
            self.restore_lyrics.setVisible(bool(t.get('previous_lyrics')))
            self.srt_nudge.setVisible(bool(t['subtitle']))
            self.reset_lyrics.setVisible(bool(t['transcript']))
            self.burn.setVisible(mode==c.LIVE)
            intro=c.intro_active(t)
            self.intro_switch.setVisible(mode!=c.LIVE)
            self.intro_switch.setChecked(intro)
            self.intro_btn.setVisible(intro)
            self.sample_btn.setText('试听前置与衔接' if intro else '生成 8 秒带声小样')
            self.sample_tip.setText(highlight.describe(t)+'，再从头完整播放。' if intro else '小样从进度条位置开始，未移动时自动找第一句。')
            self.sample_btn.setVisible(True)
            self.sample_btn.setToolTip(self.sample_tip.text())
            self.open_sample.setVisible(bool(t.get('sample')))
            self.render_btn.setText('导出'+mode)
            self.product_btn.setText('播放已有成片' if not t.get('rendered_mode') else '播放成片 · '+t['rendered_mode'])
            self.product_btn.setVisible(bool(t['video']))

    def reset_song_tags(self):
        if not self.t or self.t['locked']:return
        self.tag.clear()
        self.show_song_tags()

    def show_song_tags(self,keep_input=False):
        t=self.t
        if not t:return
        for widget in (self.tag,self.tag_origin,self.reset_tags):widget.setVisible(not t['locked'])
        if t['locked']:return
        base='，'.join(c.performer_tags(t,self.cfg))
        override=t['tags'] if c.tag_list(t['tags']) else ''
        self.tag_origin.setText('本曲标签' if override else '主播标签')
        self.reset_tags.setEnabled(bool(override))
        self.tag.setPlaceholderText(base)
        self.tag.setToolTip('修改仅用于本曲，用逗号分隔。\n主播标签 · '+base)
        if not keep_input and self.tag.text()!=(override or base):
            blocked=self.tag.blockSignals(True)
            self.tag.setText(override or base)
            self.tag.setCursorPosition(0)
            self.tag.blockSignals(blocked)

    def report_text(self,t):
        d=t.get('check')
        if not d:
            if not t['artist']:return '请先选择主播，再核对投稿内容。'
            preview=c.posting_preview(t,self.cfg)
            tags='  /  '.join(preview['tags'])
            source='本曲' if c.tag_list(t['tags']) else '主播'
            return '\n'.join([f"标签预览    {tags}",
                f"活动           {preview['activity'] or '不参加'}",
                f"分区           {preview['category']}    ·    Hi-Res {'开启' if preview['hires_enabled'] else '关闭'}",
                f"普通标签来自{source}，自动补上歌名和原唱并去重。",
                '', '投稿简介',preview['description'] or '未填写 B 站昵称，请手动投稿。'])
        a=d['audio']
        return '\n'.join([f"演唱者    {d['performer']}       歌名    {d['song']}       原唱    {d['original_singer']}",
            f"{d.get('category','音乐')}区    {('合集 · '+d['collection']) if d['collection'] else '不选合集'}    ·    {d['activity'] or '无活动'}    ·    {d['creation_statement']}",
            f"Hi-Res    {'开启' if d.get('hires_enabled',True) else '关闭'}",
            '标签        '+'  /  '.join(d['tags']),
            f"音轨        {a.get('codec_name')}   {a.get('sample_rate')} Hz   {a.get('bits_per_raw_sample','未知')} bit    ·    "+
            ('FLAC 规格符合，需核实网页勾选' if d['hires_flac'] else '不符合 48 kHz / 24-bit FLAC 预设'),
            f"封面        {d['封面尺寸']}    {d.get('提示','')}",'简介\n'+d['description'],t.get('bv','')])

    def new(self,t):
        self.persist()
        if t.get('artist') and t.get('statement')==c.STATEMENTS[0] and not t.get('locked'):
            t['statement']=performers.profile(self.cfg,t['artist']).get('statement_default',c.STATEMENTS[0])
        self.store.save(t['id'],t)
        self.tasks.insert(0,t)
        self.refresh_list(0)

    def duplicate(self):
        if not self.t:return
        from .agent import project_name
        t=copy.deepcopy(self.t)
        t['project_name']=project_name(t)[:84]+' · 副本'
        for k in ('snap','check','agent_run','agent_checkpoint','pinned','draft_attempt','clip_proposal'): t.pop(k,None)
        t.update(id=c.task()['id'],state='待编辑',locked=False,job='',log=[],message='新版本，请核对文件并另存投稿包。',bv='')
        self.new(t)

    def update_task(self,**kw):
        if kw.get('video') and kw['video']!=self.t.get('video'):
            render_history.remember(self.t)
        if 'candidates' in kw:
            edits=self.t.get('song_edits',{})
            kw['candidates']=copy.deepcopy(kw['candidates'])
            known={c.interval(v):v for v in self.t['candidates'] if v['song']}
            for seg in kw['candidates']:
                prev=known.get(c.interval(seg),{})
                if not seg['song']:seg['song']=prev.get('song','')
                key=str(seg['start'])+'-'+str(seg['end'])
                if key in edits and seg['song']!=edits[key]:
                    seg['song']=edits[key]
                    c.clear_credit(seg)
                if not seg.get('original') or prev.get('original_url'):
                    seg.update(c.inherit_credit(seg['song'],prev))
        self.t.update(kw)
        if kw.get('video') and kw.get('rendered_mode'):
            render_history.mark(self.t,'video')
        self.persist()
        self.load()
        self.say(self.t['message'] or '已保存。')

    def open_dir(self):
        folder=(self.t and self.t['folder']) or self.cfg['output']
        p=Path(folder)
        if not p.exists() and folder==self.cfg['output']: p.mkdir(parents=True,exist_ok=True)
        if not p.is_dir():return self.warn('文件夹已不存在。')
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def open_file(self,name):
        self.open_media(self.t.get(name,'') if self.t else '')

    def open_media(self,path):
        if not path or not Path(path).is_file():return self.warn('请先选择文件。')
        if Path(path).suffix.lower() not in ('.mkv','.mp4','.avi','.mov','.flv','.ts','.webm','.png','.jpg','.jpeg','.webp','.m4v'):
            return self.warn('不支持打开此格式。')
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def add_source(self):
        f=QFileDialog.getOpenFileName(self,'导入录播','','视频 (*.mkv *.mp4 *.flv *.ts *.mov *.avi *.webm *.m4v)')[0]
        if not f:return
        def loaded(meta):
            artist=performers.identify(self.cfg,self.performers,f,meta.pop('performer',''))
            self.new(c.task(kind='recording',source=f,identity=c.stamp(f),artist=artist,end=meta['duration'],**meta))
        self.run('正在读取时长与音轨…',lambda _:c.probe(f),loaded)

    def add_product(self):
        f=QFileDialog.getExistingDirectory(self,'选择本次歌曲版本目录')
        if f:
            try:
                product=c.import_product(f)
                product['artist']=next((key for key in self.performers if performers.profile(self.cfg,key)['name']==product['artist']),product['artist'])
                self.new(product)
            except Exception as e:self.warn(str(e))

    def focus_interval(self):
        t=self.t or c.task()
        i=self.segments.currentRow()
        if not self.loading and t['kind']=='recording' and 0<=i<len(t['candidates']):
            return dict(t,**{k:t['candidates'][i][k] for k in ('start','end')})
        return t

    def set_range(self,pos):
        t=self.focus_interval()
        mode=self.zoom.currentIndex()
        a,b=c.timeline(t,mode,pos)
        self.slider.setRange(a,b)
        self.slider.setValue(pos)
        self.range_label.setText(c.clock(a)[:8]+' – '+c.clock(b)[:8])

    def zoom_changed(self,mode):
        if self.loading or not self.t:return
        pos=self.slider.value()
        target=self.focus_interval()
        if mode==1 and not target['start']<=pos<=target['end']:
            pos=target['start']
            self.set_range(pos)
            self.seek(pos)
        else:self.set_range(pos)

    def show_time(self,pos):
        self.timer.setText(c.clock(pos)+' / '+c.clock(self.t['duration'] if self.t else 0))

    def begin_drag(self):
        self.limit=None

    def nudge(self,delta):
        self.pause_preview()
        self.seek(self.slider.value()+delta)

    def player_position(self,pos):
        if self.preview_bound and not self.opening and not self.loading:
            self.position(pos)

    def position(self,pos):
        if self.slider.isSliderDown():return
        if self.t and not self.loading and not self.slider.minimum()<=pos<=self.slider.maximum():
            if self.zoom.currentIndex()==1:
                self.zoom.setCurrentIndex(2)
            self.set_range(pos)
        self.slider.setValue(pos)
        self.show_time(pos)
        if self.limit is not None and pos>=self.limit:
            self.limit=None
            self.player.pause()

    def media_ready(self,status):
        if not self.opening or not self.preview_bound:return
        if status==QMediaPlayer.InvalidMedia:return self.preview_error()
        if status not in (QMediaPlayer.LoadedMedia,QMediaPlayer.BufferedMedia,
                          QMediaPlayer.BufferingMedia,QMediaPlayer.EndOfMedia):return
        if not self.t or self.player.source()!=QUrl.fromLocalFile(self.t['source']):return
        pos=self.slider.value()
        self.opening=False
        self.player.setPosition(pos)
        self.start_playback()
        self.play_state()

    def seek(self,pos):
        if not self.t:return
        pos=max(0,min(self.t['duration'],pos))
        self.limit=None
        self.position(pos)
        if self.preview_bound and not self.opening:self.player.setPosition(pos)

    def toggle(self):
        self.limit=None
        if self.opening or self.player.isPlaying():self.pause_preview()
        else:self.play_preview()

    def times(self):
        if not self.t or self.loading or self.t['locked']:return False
        try:
            a,b=c.parse_time(self.a.text()),c.parse_time(self.b.text())
            if not 0<=a<b<=self.t['duration']:raise ValueError('请核对起点、终点和录播时长。')
        except ValueError as e:
            self.say(str(e))
            return False
        if (a,b)!=(self.t['start'],self.t['end']):
            render_history.remember(self.t)
            if self.t.get('subtitle'):self.t['lyric_offset']=self.t.get('lyric_offset',0)+self.t['start']-a
            self.t.update(start=a,end=b,video='',folder='',rendered_mode='',sample='',intro_preview=None,speech='',instrumental='',intro_range=None)
            if self.zoom.currentIndex()==1:self.zoom_changed(1)
            self.invalidate()
            self.summary()
            self.say('切点已更改，需重新导出。旧文件仍保留。')
            self.persist()
        return True

    def mark(self,w):
        w.setText(c.clock(self.slider.value()))
        self.times()

    def listen(self,end):
        if not self.times():return
        a,b=self.t['start'],self.t['end']
        self.seek(max(a,b-8000) if end else max(0,a-1500))
        self.limit=min(self.t['duration'],b+1500) if end else min(b,a+8000)
        self.play_preview()

    def transcribe(self):
        self.run('正在本机运行 Whisper，长录播可能需要较长时间…',lambda p:c.transcribe(self.t,p),
                 lambda f:self.update_task(transcript=f,transcript_language='auto',
                                           message='本地转写完成。请检查字幕或使用综合选曲。'),cancellable=True)

    def read_draft(self):
        folder=Path(self.cfg['segmenter'])/'data/webui-drafts'
        f=QFileDialog.getOpenFileName(self,'读取当前录播的草稿',str(folder),'INA 分段草稿 (*.json)')[0]
        if f:
            try:
                selection.ensure_source(self.t)
                items=[dict(row,origin='手选草稿') for row in c.draft(f,self.t)]
                self.update_task(music=items,candidates=items,message='已载入草稿。点综合选曲可继续核对实唱线索。')
            except Exception as e:self.warn(str(e))

    def hybrid(self):
        self.local_music(True)

    def local_music(self,continue_scan,*,local_only=False):
        root=self.t
        protected=set(self.existing()) | set(getattr(self,'checked_spans',()))
        mode=self.cfg.get('ced_mode',ced_runtime.AUTO)
        def work(report):
            items=selection.local_segments(root,self.cfg,report,force=not continue_scan)
            if not continue_scan and mode!=ced_runtime.OFF and any(
                    s.get('origin','').startswith('INA') and s['end']-s['start']>=180000 for s in items):
                report('本机检查 INA 长段是否包含多首歌…')
                items,_=cut_review.review(dict(root,music=items),protected,[],report,ced_mode=mode,split_only=True)
            return items
        def done(items):
            if self.t is not root or root['locked']:
                raise ValueError('录播项目已改变，未应用分段。')
            selection.ensure_source(root)
            if not items and (not continue_scan or self.t.get('music')):
                self.say('未提取到符合阈值的音乐段。请用「字幕选曲」检查清唱或短歌。已保留已有结果。')
                return
            if not continue_scan:
                song_evidence.restore(root,items,song_evidence.confirmed_titles(self),protected)
            if not continue_scan or self.t.get('music')!=items:
                self.update_task(music=items,candidates=self.t['candidates'] if continue_scan and self.t['candidates'] else items,
                    message=f'已得到 {len(items)} 个音乐区间，尚未判断是否实唱。')
            if not continue_scan:return
            if self.t['transcript'] and Path(self.t['transcript']).is_file():
                self.analyze_music(local_only=local_only)
                return
            def ready(filename):
                self.update_task(transcript=filename,transcript_language='auto',message='转写完成，已保存本地音乐区间和字幕。')
                self.analyze_music(local_only=local_only)
            def fallback(error):
                if '已停止本次操作' in error or self.worker.isInterruptionRequested():return False
                if not items and self.cfg.get('ced_mode')==ced_runtime.OFF:return False
                self.analyze_music(skip_transcript=True,local_only=local_only)
                return True
            self.run('Whisper 正在本机转写，稍后核对音乐区间…',
                     lambda p:c.transcribe(self.t,p),ready,failed=fallback,cancellable=True)
        self.run('正在匹配录播及音乐边界…',work,done,cancellable=True)

    def analyze_music(self,skip_transcript=False,*,local_only=False):
        root=self.t
        selection.ensure_source(root)
        children=self.existing()
        labels=song_evidence.confirmed_titles(self)
        filename=root['transcript']
        try:rows=c.subtitles(filename) if filename and not skip_transcript else []
        except (OSError,ValueError):rows=[]
        def ready(result):
            if self.t is not root or root['locked']:raise ValueError('录播项目已改变，已停止。')
            selection.ensure_source(root)
            segments,warning=result
            if not segments:
                self.say(warning or '未找到可靠音乐段，已保留原候选。可用「字幕选曲」进一步检查。')
                return
            items=recognition.prepare(root,segments,children)
            summary=cut_review.summary(items)+warning
            recovered=song_evidence.restore(root,items,labels,protected)
            if recovered:
                summary+=f'沿用同一录播手动确认的歌名 {len(recovered)} 首。'
            if skip_transcript:
                summary+='本机转写失败，未使用字幕。'
            if local_only:
                self.update_task(candidates=items,message=summary)
                self.plan_saved=True
                self.say(summary)
                return
            self.identify_music(root,items,children,rows,summary)
        protected=set(children)
        if getattr(self,'action',None):
            protected.update(getattr(self,'checked_spans',()))
        mode=self.cfg.get('ced_mode',ced_runtime.AUTO)
        self.run('正在本地精修音乐段…',lambda report:cut_review.review(root,protected,rows,report,ced_mode=mode),
                 ready,cancellable=True)

    def identify_music(self,root,items,children,rows,summary):
        groups=selection.evidence(items,rows)
        deep=bool(groups and ((c.CONFIG/'deep.bin').is_file() or os.getenv('DEEPSEEK_API_KEY')))
        tools=recognition.fingerprint_tools(self.cfg)
        notes=[f'共 {len(items)} 段。{summary}综合选曲会补齐能确认的歌名和原唱，同步到已建单曲，保留手动修改与切点。']
        if not rows:notes.append('未能取得有效转写，本次仅使用已有资料和可用的识曲服务。')
        if deep:
            notes.append(f'DeepSeek 初筛并按需复核，最多 {2*len(groups)} 次请求，可能计费。发送区间、语音提示、歌名线索、指纹匹配结果及段内和前后 8 秒字幕。')
        else:
            notes.append('没有可用字幕或未配置 DeepSeek，跳过整场字幕初筛。')
        if tools:notes.append('网易云仅接收本机提取的音频指纹。'+recognition.PROBE_NOTICE)
        else:notes.append('未找到网易云识曲组件，跳过指纹匹配。')
        notes.append('向 LRCLIB 查询待核对的歌名，在本机比对歌词。取消则保留本地结果。')
        if song_evidence.deep_ready():notes.append(song_evidence.CREDIT_NOTICE)
        fallback=song_evidence.available(self.cfg)
        if fallback:notes.append(song_evidence.NOTICE)
        if not deep and not tools and not fallback and not any(i['song'] for i in items):
            self.update_task(candidates=items,message=summary)
            self.say(summary+'未检测到识曲组件，请检查项目路径、Node、字幕和 DeepSeek 设置。')
            return
        if not c.auto_services(self) and not ask(self,'综合选曲 · 一次确认全部步骤','\n\n'.join(notes)):
            self.say('已保留本地结果，没有调用联网服务。')
            return
        def work(p):
            parts,issues=recognition.complete(root,items,groups,self.cfg,p,deep,tools,children)
            if fallback:
                unresolved=[v for v in parts if c.interval(v) not in children and v.get('verdict')!='不选']
                song_evidence.recover(root,unresolved,self.cfg,p,rows)
            song_evidence.fill_credits([v for v in parts if c.interval(v) not in children],self.cfg,p,issues)
            selection.ensure_source(root)
            return parts,issues
        def done(result):
            segments,issues=result
            if not deep:issues.append('未做模型初筛')
            issues.insert(0,summary)
            self.save_selection(segments,issues)
        self.run('正在综合选曲…',work,done,cancellable=True)

    def save_selection(self,segments,issues,*,rechecked=None):
        root=self.t
        updates=recognition.child_updates(root,segments if rechecked is None else rechecked,
                                          self.tasks,recheck=rechecked is not None)
        wanted=[s for s in segments if s.get('verdict')!='不选']
        priority=sum(s.get('verdict')=='优先试听' for s in segments)
        named=sum(bool(s['song']) for s in wanted)
        credited=sum(bool(s.get('original')) for s in wanted)
        msg=(f'优先试听 {priority} · 候选 {len(wanted)} · 有歌名 {named} · 有原唱 {credited} · '
             f'待识曲 {len(wanted)-named} · 已同步 {len(updates)} 首单曲。')
        msg+='  '.join(issues) if issues else '请试听核对。'
        data=dict(root,candidates=segments,message=msg)
        if rechecked is not None:
            from . import autocut
            if root.get('music')==root.get('candidates'):
                data['music']=segments
            if autocut.awaiting_pick(root):
                data['auto_pick']=autocut.pick_token(data)
        self.store.save_many([(t['id'],dict(t,**fields)) for t,fields in updates]+[(root['id'],data)])
        for t,fields in updates:
            t.update(fields)
            self.update_node(t)
        root.update(data)
        self.load()
        self.say(msg)
        return len(updates)

    def candidates(self,items):
        self.update_task(candidates=items,message=f'得到 {len(items)} 条候选。双击一条建立单曲任务，原录播任务会保留。')

    def scan(self):
        try:
            selection.ensure_source(self.t)
            if not self.t['transcript']:raise ValueError('请先在本机转写录播。')
            groups=ai.batches(self.t)
        except Exception as e:return self.warn(str(e))
        if c.auto_services(self) or ask(self,'DeepSeek 选曲',f'将发送带时间戳的字幕文本，共 {len(groups)} 次请求，可能计费。不会发送音视频。继续？'):
            self.run('分析中…',lambda p:ai.scan(groups,self.t['duration'],self.cfg,p),self.candidates,cancellable=len(groups)>1)

    def existing(self):
        children={}
        for t in self.tasks:
            if self.t and t['parent_id']==self.t['id'] and t.get('suggested'):
                key=c.interval(t['suggested'])
                if key not in children or (t.get('lyric_key') and not children[key].get('lyric_key')):
                    children[key]=t
        return children

    def candidate_text(self,i,seg,child):
        rating='已建' if child else seg.get('verdict','待核')
        name=(child or seg)['song'] or '待识曲'
        if (child or seg).get('original'):name+=' · '+(child or seg)['original']
        return f"{i+1:02}   {rating}   {name}\n{c.clock(seg['start'])} – {c.clock(seg['end'])}"

    def populate_candidates(self):
        items=self.t['candidates'] if self.t and self.t['kind']=='recording' else []
        self.segments.blockSignals(True)
        self.segments.clear()
        missing=sum(not s['song'] and s.get('verdict')!='不选' for s in items)
        self.scan_title.setText((f'{len(items)} 段' if items else '综合选曲')+(f'  ·  {missing} 段待识曲' if missing else ''))
        existing=self.existing()
        for i,v in enumerate(items):
            child=existing.get(c.interval(v))
            item=QListWidgetItem(self.candidate_text(i,v,child))
            item.setToolTip(selection.describe(v))
            item.setForeground(QColor({'优先试听':'#08786b','不选':'#8b6f68'}.get(v.get('verdict'),'#415877')))
            if not child:
                checked=v.get('picked',v.get('verdict')=='优先试听')
                item.setCheckState(Qt.Checked if checked else Qt.Unchecked)
            self.segments.addItem(item)
        index=min(len(items)-1,max(0,self.t.get('last_segment',0))) if items else -1
        self.segments.setCurrentRow(index)
        self.segments.blockSignals(False)
        self.show_candidate(index)
        self.update_batch()

    def checked_indices(self):
        return [i for i in range(self.segments.count()) if self.segments.item(i).checkState()==Qt.Checked]

    def update_batch(self,item=None):
        if item is not None and not self.loading and item.data(Qt.CheckStateRole) is not None:
            self.t['candidates'][self.segments.row(item)]['picked']=item.checkState()==Qt.Checked
            self.pending.start(350)
        count=len(self.checked_indices())
        if self.t and self.t['kind']=='recording':
            missing=sum(not self.t['candidates'][i].get('original') for i in self.checked_indices())
            self.identify_btn.setText(f'补歌名和原唱 ({missing})')
            self.identify_btn.setEnabled(bool(missing))
        else:
            self.identify_btn.setText('补歌名')
            self.identify_btn.setEnabled(True)
        self.batch_btn.setText(f'一键建曲 ({count})')
        self.batch_btn.setEnabled(count>0)
        if not self.loading and self.t and self.t['kind']=='recording':self.guidance()
        self.batch_btn.setToolTip('将勾选项建到左侧当前录播下，跳过已建单曲，不导出、不调用 API。')

    def check_segments(self,priority):
        for i,seg in enumerate(self.t['candidates']):
            item=self.segments.item(i)
            if item.data(Qt.CheckStateRole) is not None:
                item.setCheckState(Qt.Checked if priority and seg.get('verdict')=='优先试听' else Qt.Unchecked)

    def rename_candidate(self,text):
        i=self.segments.currentRow()
        if i<0 or self.candidate_song.isReadOnly():return
        seg=self.t['candidates'][i]
        if text.strip()!=seg['song']:c.clear_credit(seg)
        seg['song']=text.strip()
        self.t.setdefault('song_edits',{})[str(seg['start'])+'-'+str(seg['end'])]=seg['song']
        self.segments.item(i).setText(self.candidate_text(i,seg,None))
        self.update_batch()
        self.pending.start(350)

    def show_candidate(self,i):
        seg=self.t['candidates'][i] if self.t and 0<=i<len(self.t['candidates']) else None
        child=self.existing().get(c.interval(seg)) if seg else None
        if seg:
            self.t['last_segment']=i
            if not self.loading:
                self.pending.start(350)
                if self.zoom.currentIndex()==1:
                    self.limit=None
                    self.zoom_changed(1)
        self.candidate_song.setPlaceholderText('暂无歌名，可先建曲' if seg else '选中候选后自动显示歌名')
        self.candidate_song.setText((child or seg)['song'] if seg else '')
        self.candidate_song.setEnabled(bool(seg))
        self.candidate_song.setReadOnly(bool(child))
        self.candidate_song.setToolTip('已建单曲，请在单曲里改名' if child else '随所选候选切换，建曲时自动带入')
        self.open_btn.setEnabled(bool(seg))
        self.open_btn.setText('打开已建单曲' if child else '新建当前单曲')
        self.listen_first.setEnabled(bool(seg))
        self.listen_last.setEnabled(bool(seg))
        self.listen_cue.setEnabled(bool(seg and ('cue' in seg or seg.get('ced'))))
        self.candidate_info.setToolTip(selection.describe(seg) if seg else '')
        singer=(child or seg).get('original','') if seg else ''
        info=('原唱 '+singer+' · '+(child or seg).get('original_source','')+'  ' if singer else '')
        self.candidate_info.setText(info+selection.describe(seg)[:80] if seg else
                                   '先定位音乐，再转写。有字幕可直接复用。发送给 DeepSeek 前会询问。')

    def listen_segment(self,which):
        i=self.segments.currentRow()
        if i<0:return
        seg=self.t['candidates'][i]
        point=seg[which] if which in seg else seg['ced']['cue']
        before,after={'start':(2000,8000),'end':(8000,2000),'cue':(4000,6000)}[which]
        self.zoom.setCurrentIndex(1)
        self.seek(max(0,point-before))
        self.limit=min(self.t['duration'],point+after)
        self.play_preview()

    def identify(self):
        t=self.t
        root=t['kind']=='recording'
        targets=[t['candidates'][i] for i in self.checked_indices() if not t['candidates'][i].get('original')] if root else [t]
        if not targets or not root and t['song']:return
        if not t['transcript']:return self.warn('需要原片字幕。请先在录播里用 Whisper 转写。')
        try:
            selection.ensure_source(t)
            groups=selection.evidence(targets,c.subtitles(t['transcript']))
        except Exception as e:return self.warn(str(e))
        if not groups:return self.say('这些片段没有可用字幕，未调用模型。')
        if not c.auto_services(self) and not ask(self,'DeepSeek 补歌名和原唱',f'将发送歌名线索和 {sum(map(len,groups))} 段的时间、语音提示及段内和前后 8 秒字幕，预计 {len(groups)} 次请求，可能计费。只补缺失的歌名和原唱，结果需核对。继续？'):return
        def done(results):
            for index,fields in results.items():
                seg=targets[index]
                if root:
                    seg.update(fields)
                    seg.setdefault('recognition','待核 · 字幕识曲')
                else:
                    self.song.setText(fields['song'])
                    if not t['original']:t.update(c.inherit_credit(t['song'],fields))
            if root:return self.save_selection(t['candidates'],[])
            self.update_task(message=f'已补 {len(results)} 段资料，其中 {sum(bool(r.get("original")) for r in results.values())} 段有原唱，请核对。')
        self.run('DeepSeek 正在根据歌词线索核对歌名与原唱…',lambda p:selection.identify(groups,self.cfg,p,include_original=True),done,cancellable=len(groups)>1)

    def make_clip(self,seg,number=None):
        src=self.t
        clip=c.task(kind='clip',parent_id=src['id'],number=number,suggested=copy.deepcopy(seg),
                      start=seg['start'],end=seg['end'],song=seg['song'],notes='待核 · '+selection.describe(seg),
                      **c.inherit_credit(seg['song'],seg),
                      **{k:src[k] for k in ['artist','duration','identity','source','info','transcript','transcript_language'] if k in src})

        performers.apply_profile(clip,self.cfg,defaults=True)
        return clip

    def batch(self, *, indices=None, mode=None):
        src=self.t
        if not src or src['kind']!='recording' or src['locked']:return
        if not src['artist']:return self.warn('先在上方选一次演唱者，勾选的单曲会一起继承。')
        created=[]
        seen=set(self.existing())
        for i in (self.checked_indices() if indices is None else indices):
            seg=src['candidates'][i]
            if c.interval(seg) not in seen:
                clip=self.make_clip(seg,i+1)
                if mode is not None:clip['video_mode']=mode
                created.append(clip)
                seen.add(c.interval(seg))
        if not created:return self.say('没有新的勾选项。已建的单曲会保留。')
        self.store.save_many((t['id'],t) for t in [*created,src])
        self.tasks.extend(created)
        self.refresh_list(self.tasks.index(src))
        self.chat.expand_project=src['id']
        self.say(f'已在本场录播下新建 {len(created)} 首单曲，{sum(not t["song"] for t in created)} 首待识曲。点击左侧单曲试听。')
        return created

    def open_segment(self,seg,number=None):
        child=self.existing().get(c.interval(seg))
        if child:
            self.select_project(child['id'])
        else:self.new(self.make_clip(seg,number))

    def use_segment(self):
        i=self.segments.currentRow()
        if i<0:return self.warn('请先选中一条候选。')
        self.open_segment(self.t['candidates'][i],i+1)

    def require_song(self):
        if not self.t['song'] or not self.t['artist']:
            self.warn('请先选择演唱者。' if not self.t['artist'] else '这段没有识别出歌名，可以先剪辑。生成投稿资料前请在单曲里核对歌名。')
            return False
        return True

    def reset_render(self):
        t=self.t
        if t['kind']!='clip' or t['locked']:return
        render_history.remember(t)
        t['sample']=''
        t.pop('intro_preview',None)
        if t['video'] and t.get('rendered_mode'):
            t.update(video='',folder='',rendered_mode='')
            self.invalidate()
            self.say('制作参数已变更，需要重新导出。旧成片仍在磁盘上。')

    def stage_change(self,**changes):
        if not self.t or self.loading or self.t['locked'] or self.busy:return
        if all(self.t.get(k)==v for k,v in changes.items()):return
        self.reset_render()
        self.t.update(changes)
        self.persist()
        self.summary()

    def edit_frame(self):
        if self.busy or not self.times():return
        t=self.t
        pos=self.slider.value()
        if not t['start']<pos<t['end']:pos=t['start']+min(5000,(t['end']-t['start'])//2)
        def show(data):
            if self.t is not t or t['locked']:return
            dlg=FramingDialog(self,t,*data)
            try:
                if dlg.exec()!=QDialog.Accepted:
                    self.say('已取消，取景保持不变。')
                    return
                box=dlg.source.box
                if box!=t.get('frame_box') or t.get('frame_auto'):
                    self.stage_change(frame_box=box,frame_auto=None)
                self.say('已保存本曲取景。'+('可生成带声小样查看完整效果。' if data[1] is not None else '请再选择一张背景。'))
            finally:dlg.deleteLater()
        self.run('正在读取取景画面…',lambda p:stage.framing_preview(t,pos),show)

    def update_scene_thumbnail(self,path):
        try:stamp=c.stamp(path) if path else None
        except (ValueError,OSError):stamp=None
        if stamp==self.scene_stamp:return
        self.scene_stamp=stamp
        pix=design.thumbnail(path,260) if stamp else QPixmap()
        self.scene_thumb.setIcon(QIcon(pix))
        self.scene_thumb.setVisible(not pix.isNull())
        self.scene_view.setVisible(not pix.isNull())

    def preview_scene(self):
        if not self.t:return
        path=stage.scene(self.t)
        if not path or not Path(path).is_file():return self.warn('背景文件已移动，请重新选图。')
        reader=QImageReader(str(path))
        reader.setAutoTransform(True)
        image=reader.read()
        if image.isNull():return self.warn('无法读取这张背景图，请重新选择。')
        self.pause_preview()
        dlg=QDialog(self)
        dlg.setWindowTitle('正片背景  ·  '+c.clip_name(self.t))
        bounds=dlg.screen().availableGeometry()
        vertical=image.height()>image.width()
        dlg.resize(min(bounds.width()-60,710 if vertical else 1080),min(bounds.height()-76,940 if vertical else 770))
        picture=examples.Picture()
        picture.original=QPixmap.fromImage(image)
        picture.fit()
        size=f'{image.width()} × {image.height()}'
        title=heading('正片背景')
        title.setToolTip(path)
        arrange(QVBoxLayout(dlg),[
            row(title,label(size,'muted'),1,button('打开原图',lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(path)),'outline'),
                button('打开目录',lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).parent))),icon='folder')),
            (picture,1),
            row((hint('这里只显示背景。要查看人物、歌词与背景合成的效果，请生成第 6 步小样。'),1),
                button('关闭',dlg.accept,'primary'))])
        dlg.exec()
        dlg.deleteLater()

    def select_scene(self):
        path=QFileDialog.getOpenFileName(self,'选择正片背景（不含人物和文字）',stage.scene(self.t),'场景图 (*.png *.jpg *.jpeg *.webp)')[0]
        if path:self.stage_change(stage_scene=path,scene_prompt='')

    def generate_art(self,request,done,*,failed=None):
        from . import strategy,agent_direction
        profile=strategy.profile(self)
        if not strategy.remaining(self.t,profile):raise ValueError('本曲已达到绘图上限，请检查制作策略。')
        if c.art_policy(request)==c.BACKGROUND:
            if not profile['ai_background']:raise ValueError('请先在制作策略中允许 AI 绘制无人背景。')
            request=dict(request,ref='')
        elif not request.get('ref') or request['ref']!=agent_direction.reference(self.t,self.cfg):
            raise ValueError('请在资料与人设中授权并选择参考图。')
        if getattr(self,'chat',None):
            from . import memory
            request=dict(request,_preferences=memory.brief(self,self.t))
        cfg=self.cfg.copy()
        if not kling.valid_service(cfg):return self.warn(kling.LOCK)
        use_kling=kling.selected(cfg)
        if use_kling and not kling.TOKEN.exists():return self.warn('请先在模型与路径设置中连接可灵。')
        scene=request.get('for_stage',False)
        background=c.art_policy(request)==c.BACKGROUND
        text=request['prompt'].strip()
        if text and background and c.mentions_artist(request,text):
            return self.warn('请从背景描述里删去主播名，或清空描述让软件自动拟词。')
        deep=not text and bool((c.CONFIG/'deep.bin').is_file() or os.getenv(ai.ENV['deep']))
        purpose='正片背景' if scene else '封面背景' if background else '封面插画'
        size=('9∶16' if request.get('portrait') else '16∶9') if scene else '4∶3'
        notes=[f"《{request['song']}》  ·  {purpose}  ·  {size}"]
        if deep:
            notes.append('DeepSeek 将根据歌名、原唱、备注、构图和选段内部分歌词拟词，最多 1 次。若拟词失败，千问将按歌名构图。')
            if not background and cover_scene.frames(request):notes.append('同时发送本曲分镜文字，不发送分镜原画。')
        elif not text:
            notes.append('未配置 DeepSeek，千问将直接按歌名和构图要求绘制。')
        else:notes.append('使用已有描述，本次不调用 DeepSeek。')
        if text and not background:notes.append('封面场景\n'+text[:235]+('…' if len(text)>235 else ''))
        notes.append('千问只接收场景描述，不上传录播或人物图。' if background else
                     '千问接收场景描述、歌名及已授权人设图\n'+request['ref'])
        notes.append(f"{self.cfg['image']} 生成 1 张，模型调用可能计费。继续？")
        if use_kling:
            notes=[v.replace('千问','可灵') for v in notes[:-1]]
            notes.append('可灵 Image 4.0 · 2K · 1 张。官方 MCP 可能扣除灵感值，无法预估费用。确认允许本次扣费？')
        if not c.auto_services(self) and not ask(self,'生成'+purpose,'\n\n'.join(notes)):return

        if use_kling:cfg["_kling_permission"]=kling.APPROVED
        review=(not background and not use_kling and request.get('_check_character') and c.auto_services(self))
        original=self.t
        def work(report):
            description,source=text,'已有描述'
            if not text:
                lines=''
                if deep:
                    # Check the image configuration before spending a text request.
                    if use_kling:kling.access()
                    else:
                        ai.base('image',cfg)
                        ai.key('image')
                    if report:report('DeepSeek 正在根据歌曲设计场景…')
                    try:rows=stage.lyrics(request)
                    except (OSError,ValueError):rows=[]
                    if not rows:
                        try:rows=c.excerpt(request)
                        except (OSError,ValueError):rows=[]
                    lines='\n'.join(dict.fromkeys(s.splitlines()[0] for _,_,s in rows if s.strip()))[:2400]
                description,source=ai.auto_description(request,cfg,lines,deep)
            if report:report(source+('  ·  可灵正在生成' if use_kling else '  ·  千问正在生成')+purpose+'…')
            path=ai.generate(dict(request,prompt=description),cfg)
            note,others='',[]
            if review:
                from . import inspection
                path,note,others=inspection.review_new(request,cfg,path,report)
            return path,description,source,note,others

        def ready(result):
            path,description,source,note,others=result
            if self.t is not original or original['locked']:
                raise ValueError('项目已变化，图片已另存。')
            strategy.record(original,len(others))
            for other in others:
                original['covers'].append(other)
                original.setdefault('ai_covers',[]).append(other)
            done(path,description,source)
            if note:
                self.chat.append('assistant','**人设核对**　'+note)
        self.run('正在准备'+purpose+'…',work,ready,failed=failed)

    def draw_scene(self,custom=False):
        t=self.t
        if not t or self.busy or t['locked'] or not self.require_song():return
        from . import strategy
        strategy.check(self,c.STAGE)
        text=''
        if custom:
            text,ok=QInputDialog.getMultiLineText(self,'自定义正片背景','可选填场景和光线。留空按歌曲自动生成。',t.get('scene_prompt',''))
            if not ok:return
        side={stage.CLOSEUP:'右',stage.RIGHT:'右',stage.LEFT:'左'}.get(stage.method(t),'中')
        request=dict(t,art_policy=c.BACKGROUND,prompt=text,for_stage=True,subject_side=side,ref='')
        def done(path,description,source):
            strategy.record(t,1)
            t.setdefault('ai_backgrounds',[]).append(path)
            self.stage_change(stage_scene=path,scene_prompt=description)
            self.fields['statement'].setCurrentText('含AI生成内容')
            self.say(source+'  ·  点背景缩略图或「查看大图」预览原图，第 6 步小样可查看合成效果。')
        self.generate_art(request,done)

    def transcript_draft(self):
        try:rows=c.excerpt(self.t)
        except Exception as e:return self.warn(str(e))
        self.edit_lyrics(rows,origin='转写 · 手动校对',detail='录播转写可能含错词或间奏杂音。请逐句试听并修正，确认后再保存。')

    def restore_subtitle(self):
        if not self.times():return
        try:changes=songbook.restore(self.t)
        except (OSError,ValueError) as e:return self.warn(str(e))
        restore=songbook.restore_mode(self.t)
        if restore:changes.update(restore,lyric_fallback=None,lyric_return=None)
        self.stage_change(**changes)
        if restore:self.load()
        self.say('已恢复上一版歌词，点「试听调整」检查。')

    def render_sample(self,*,reframe=False):
        if not self.times():return
        t=self.t
        if not t['artist']:return self.warn('请选择或添加主播。')
        if not reframe and not self.prepare_lyrics(self.render_sample):return
        try:stage.validate(t,check_lyrics=False)
        except ValueError as e:return self.warn(str(e))
        try:pos=stage.sample_at(t,self.slider.value())
        except Exception as e:return self.warn(str(e))
        def done(path):
            render_history.remember(t)
            stage.remember_framing(t,path)
            t.update(sample=path,intro_preview=highlight.sample_details(path),
                     message='已生成无歌词小样。试听满意后点「导出正片」保存完整版。' if songbook.uncaptioned(t)
                     else '已生成带声小样。检查取景、字幕和声音，再导出正片。')
            render_history.mark(t,'sample')
            self.persist()
            self.summary()
            self.say(t['message'])
            if not getattr(self,'auto_batch',False):
                self.open_file('sample')
        self.run('正在制作带声小样…',lambda p:stage.render(t,self.cfg,p,pos,**({'reframe':True} if reframe else {})),done,cancellable=True)

    def export(self):
        if not self.times():return
        t=self.t
        if t['kind']=='recording':
            for i,seg in enumerate(t['candidates']):
                if c.interval(seg)==c.interval(t):return self.open_segment(seg,i+1)
            return self.open_segment(dict(start=t['start'],end=t['end'],song=t['song'],origin='手动切点',reason='请试听确认'))
        if not t['artist']:return self.warn('请先选择演唱者。')
        if not self.prepare_lyrics(self.export):return
        try:stage.validate(t,check_lyrics=False)
        except ValueError as e:return self.warn(str(e))
        mode=t['video_mode']
        description=stage.guide(t)+'  ·  '+sound.choice(t)
        description+='\n视频编码 · '+self.cfg['video_encoder']
        if c.intro_active(t):description+='\n精彩前置 · '+highlight.describe(t)+'，随后从头播放完整正片。'
        if t.get('speech'):description+='\n将处理插话区间 '+t['speech']
        elif t.get('auto_speech',True) and not t.get('repair_parent'):
            description+='\n自动检查停唱插话，只在可靠区间替换为同场伴奏，保留原时长。'
        if stage.needs_lyrics(t):description+='\n烧录 · '+(t.get('lyric_origin') or '单曲字幕')
        elif songbook.uncaptioned(t):description+='\n本次导出的正片不带歌词。需要歌词请取消并重新对词。'
        if not t.get('sample'):description+='\n还没有生成小样，建议先核对。'
        if not ask(self,'确认导出',f"{c.byline(t)}  ·  {c.clip_name(t)}  ·  {mode}\n{c.clock(t['start'])} — {c.clock(t['end'])}\n{description}\n确认导出？"):return
        def done(path):
            stage.remember_framing(t,path)
            self.invalidate()
            self.update_task(video=path,rendered_mode=mode,folder=str(Path(path).parent),state='待预检',message='已导出并解码检查。请播放成片复核音画。')
            self.tab(1)
        render=stage.render
        self.run('正在制作'+mode+'…',lambda p:render(t,self.cfg,p),done,cancellable=True)

    def update_cover(self):
        file=self.t['cover'] if self.t else ''
        self.cover.set_file(file)
        self.view_btn.setVisible(not self.cover.final.isNull())

    def refresh_draft(self):
        if not self.t:return
        actual=not self.cover.final.isNull()
        local=c.art_policy(self.t)==c.LOCAL
        status='已选封面' if actual else '文件不可用' if self.cover.missing else '待导入' if local else '排版示意 · 未生成'
        self.coverpath.setText('4∶3   /   '+status)
        self.coverpath.setToolTip(self.t['cover'])
        if not actual and self.stack.currentIndex()==1:
            self.cover.draft(self.t,self.gallery,self.gallery_key)

    def choose_cover(self,i):
        if i>=0:self.assign_cover(self.covers.itemData(i))

    def assign_cover(self,f,generated=False):
        self.invalidate()
        if self.t['cover'] and self.t['cover'] not in self.t['covers']:
            self.t['covers'].append(self.t['cover'])
        if f not in self.t['covers']: self.t['covers'].append(f)
        if generated:
            self.t.setdefault('ai_covers',[]).append(f)
        self.t['statement']='含AI生成内容' if (
            f in self.t.get('ai_covers',[]) or self.t.get('stage_scene') in self.t.get('ai_backgrounds',[])
            or any(r.get('generated') for r in self.t.get('boards',{}).get(self.t['video_mode'],[]))
        ) else performers.profile(self.cfg,self.t['artist']).get('statement_default',c.STATEMENTS[0])
        self.update_task(cover=f,message='请核对封面、标题和创作声明。')

    def pick_cover(self):
        f=QFileDialog.getOpenFileName(self,'选择独立封面','','封面 (*.png *.jpg *.jpeg)')[0]
        if f:self.assign_cover(f)

    def pick_video(self):
        f=QFileDialog.getOpenFileName(self,'选择本次成片','','成片 (*.mp4 *.mkv)')[0]
        if f:
            self.invalidate()
            self.update_task(video=f,rendered_mode='',folder=str(Path(f).parent),state='待预检',message='成片已更换，请核实是否与标题和封面匹配。')

    def compare_plans(self,cover=False):
        if not self.t:return
        dlg=examples.Gallery(self,self.t,cover)
        if dlg.exec()==QDialog.Accepted and not self.t['locked']:
            mode,policy=dlg.selection
            self.policy.setCurrentText(policy)
            self.mode.setCurrentText(mode)

    def view_plan(self):
        if not self.require_song():return
        text=c.production_notes(self.t)
        dlg=QDialog(self)
        dlg.setWindowTitle('单曲制作单')
        dlg.resize(630,550)
        lay=QVBoxLayout(dlg)
        box=QPlainTextEdit()
        box.setReadOnly(True)
        box.setPlainText(text)
        lay.addWidget(box)
        def save():
            try:name=c.safe_name(c.clip_name(self.t))
            except ValueError as e:return self.warn(str(e))
            dest=QFileDialog.getSaveFileName(dlg,'另存制作单',name+' - 制作单.txt','文本 (*.txt)')[0]
            if dest:
                try:Path(dest).write_text(text,encoding='utf-8')
                except OSError as e:return self.warn(str(e))
                self.say('已保存制作单。')
                dlg.accept()
        suggest=button('生成画面建议',dlg.accept)
        suggest.setVisible(not self.t['locked'] and (self.t['video_mode']!=c.LIVE or
                           c.art_policy(self.t) in (c.PORTRAIT,c.BACKGROUND)))
        lay.addLayout(row(suggest,1,button('关闭',dlg.reject),button('另存制作单',save,'primary')))
        if dlg.exec()==QDialog.Accepted and not self.t['locked']:
            self.art_plan()

    def configure_art(self):
        t=self.t or c.task(artist='')
        artist=t['artist']
        policy=c.art_policy(t)
        upload=policy==c.PORTRAIT
        compose=policy==c.COMPOSE
        ready=policy==c.LOCAL
        preset=policy in (c.GRADIENT,c.FIXED)
        drawing=upload or policy==c.BACKGROUND
        self.policy.blockSignals(True)
        self.policy.clear()
        self.policy.addItems(c.policies(artist))
        self.policy.setCurrentText(policy)
        self.policy.blockSignals(False)
        self.preview_layout.setDirection(QBoxLayout.TopToBottom if ready else QBoxLayout.LeftToRight)
        art_ui.preview_size(self)
        self.placement.setVisible(not ready and not upload)
        for w in (self.gallery,self.ref_btn,self.source_title,self.ref_hint):w.setVisible(not ready and not preset and not upload)
        self.gallery_arrows()
        for w in (self.background,self.bg_btn):w.setVisible(compose)
        for w in (self.prompt,self.prompt_title):w.setVisible(drawing)
        self.generate_btn.setVisible(not ready)
        self.import_btn.setObjectName('primary' if ready else '')
        self.import_btn.setIcon(step_badge(9,ready))
        self.import_btn.style().unpolish(self.import_btn)
        self.import_btn.style().polish(self.import_btn)
        self.import_btn.setText('选择做好的 JPG / PNG 封面' if ready else '导入封面')
        self.copy_btn.setToolTip('根据实唱备注、强弱变化和单曲歌词拟标题。画面建议可在制作单中生成。')
        self.generate_btn.setText({c.GRADIENT:'合成渐变封面',c.FIXED:'使用固定背景',
                                   c.PORTRAIT:'绘制人设插画并排版',c.BACKGROUND:'千问画背景并合成',
                                   c.COMPOSE:'在本机合成封面',c.LOCAL:'导入封面'}[policy])
        self.source_title.setText('人设参考图' if upload else '人物原图')
        self.ref_btn.setText('另选参考图' if upload else '另选透明 PNG')
        self.cover_scene_btn.setVisible(upload)
        self.prompt_title.setText('封面场景' if upload else '背景描述（选填）')
        self.prompt.setPlaceholderText('留空即可按歌曲自动生成。想指定画面时再填写。')
        if ready:
            guide='导入带人物和文字的成品图，无需再生成。'
        elif compose:
            guide='用人物原图和场景图在本机合成，不上传图片。'
        elif upload or preset:
            guide=c.COVER_GUIDES[policy]
        else:
            guide='千问只画背景。人物和文字在本机合成，原图不上传。'
        if kling.selected(self.cfg):
            guide=guide.replace('千问','可灵')
            self.generate_btn.setText(self.generate_btn.text().replace('千问','可灵'))
        self.prompt_title.setToolTip(self.cfg.get('image_service',kling.QWEN))
        self.plan_hint.setText(guide)
        self.policy.setToolTip(self.cfg.get('image_service',kling.QWEN)+'。'+guide)
        mode=t['video_mode']
        detail=c.video_guide(artist,mode)
        self.mode.setToolTip(detail)
        self.plan_btn.setText('查看分镜和制作单' if t.get('shots') and t.get('shots_key')==c.plan_key(t) else '查看制作单')
        for i,key in enumerate(c.VIDEO_GUIDES):self.mode.setItemData(i,c.video_guide(artist,key),Qt.ToolTipRole)
        for i,key in enumerate(c.policies(artist)):self.policy.setItemData(i,c.COVER_GUIDES[key],Qt.ToolTipRole)

    def refresh_cover_scene(self):
        t=self.t
        if t and cover_scene.refresh(t):
            self.prompt.setPlainText(t['prompt'])
            self.pending.start(350)

    def edit_cover_scene(self):
        t=self.t
        if not t or t['locked'] or self.busy:return
        d=QDialog(self)
        d.setWindowTitle('封面取景 · '+t['song'])
        d.resize(min(850,d.screen().availableGeometry().width()-48),min(748,d.screen().availableGeometry().height()-66))
        choices=combo(['当前场景'])
        choices.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        for i,s in cover_scene.frames(t):
            if cover_scene.scene(t,i):choices.addItem(f'第 {i} 镜  ·  '+s[:48],i)
        desc=area('写入场景、人物动作和目光。也可在上方选择分镜。',167)
        desc.setPlainText(t['prompt'])
        preview=QPlainTextEdit()
        preview.setReadOnly(True)
        def update():
            text=desc.toPlainText().strip()
            copy_btn.setText('复制提示词')
            copy_btn.setEnabled(bool(text))
            preview.setPlainText(ai.cover_prompt(t,text) if text else
                '生成前将自动拟场景。以下为固定的人设与排版要求。\n\n'+ai.art_brief(t))
        def change(index):
            if index==0:desc.setPlainText(t['prompt'])
            else:desc.setPlainText(cover_scene.scene(t,choices.itemData(index))[1])
        choices.currentIndexChanged.connect(change)
        desc.textChanged.connect(update)
        def save():
            text=desc.toPlainText().strip()
            if text!=t['prompt']:
                t.pop('auto_cover_prompt',None)
                t.pop('cover_context',None)
                self.prompt.setPlainText(text)
                self.persist()
            d.accept()
        def copy_text():
            QApplication.clipboard().setText(preview.toPlainText())
            copy_btn.setText('已复制')
        copy_btn=button('复制提示词',copy_text)
        update()
        arrange(QVBoxLayout(d),[card(heading('选择一个场景'),choices,desc,
            hint('分镜只取文字，不上传原画。这里的修改只影响封面，不会更改正片。')),
            (card(row(heading('完整提示词'),1,copy_btn),(preview,1)),1),
            row(label('本页只预览和保存文字，不调用模型。','muted'),1,button('取消',d.reject),button('保存场景',save,'primary'))])
        d.exec()
        d.deleteLater()

    def prepare_art(self):
        t=self.t
        if not t or t['kind']=='recording':return
        self.refresh_cover_scene()
        if not t['locked'] and t.get('profile_projects') and not t['background'] and not t.get('art_custom'):
            scene=design.find_background(t,self.cfg['output'])
            if scene:
                if t['video_mode']==c.STAGE and not t.get('stage_scene'):self.reset_render()
                t.update(background=scene,auto_scene=scene,art_policy=c.COMPOSE)
                self.background.setText(scene)
                self.configure_art()
                self.pending.start(350)
        self.refresh_gallery()

    def refresh_gallery(self):
        t=self.t
        policy=c.art_policy(t)
        if policy in (c.LOCAL,c.PORTRAIT,c.FIXED,c.GRADIENT):
            self.gallery.hide()
            self.gallery_arrows()
            self.refresh_draft()
            return
        root=design.art_dir(t)
        paths=[]
        if root:
            if t.get('profile_pictures') and root.is_dir():
                paths=sorted((p for p in root.iterdir() if p.is_file() and
                              (p.suffix.lower() in ('.png','.jpg','.jpeg','.webp') if policy==c.PORTRAIT else
                               p.suffix.lower()=='.png' and design.cutout_candidate(p))),key=lambda p:p.name)[:100]
        if t['ref'] and Path(t['ref']) not in paths:paths.insert(0,Path(t['ref']))
        paths=[p for p in paths if p.is_file()]
        key=(policy,[(str(p),p.stat().st_mtime_ns) for p in paths])
        if self.gallery_key!=key:
            self.gallery.blockSignals(True)
            self.gallery.clear()
            for p in paths:
                pix=art_ui.tile(p)
                if pix.isNull():continue
                icon=QIcon(pix)
                icon.addPixmap(pix,QIcon.Selected)
                item=QListWidgetItem(icon,'')
                item.setToolTip(str(p))
                item.setData(Qt.UserRole,str(p))
                self.gallery.addItem(item)
            self.gallery.blockSignals(False)
            self.gallery_key=key
        self.background.setToolTip(t['background'])
        self.gallery.setVisible(self.gallery.count()>0)
        self.gallery_arrows()
        self.sync_reference()
        self.refresh_draft()

    def sync_reference(self):
        path=design.reference(self.t)
        selected=-1
        for i in range(self.gallery.count()):
            if path and Path(self.gallery.item(i).data(Qt.UserRole))==Path(path):selected=i
        self.gallery.blockSignals(True)
        self.gallery.setCurrentRow(selected)
        self.gallery.blockSignals(False)
        if selected>=0:
            stem=Path(path).stem
            text='已选 · '+(stem if len(stem)<=7 else '第 '+str(selected+1)+' 张')
        elif path:text='找不到 '+Path(path).name[:15]
        else:text='点击下方图片选择' if self.gallery.count() else '请选本机图片'
        self.ref_hint.setText(text)
        self.ref_hint.setToolTip(path or str(design.art_dir(self.t,'')))

    def choose_reference(self,item,previous):
        if item and not self.loading:self.ref.setText(item.data(Qt.UserRole))

    def pick_background(self):
        t=self.t
        scene=design.find_background(t,self.cfg['output'])
        start=scene or t['folder'] or str(design.project_dir(t,design.PICTURES))
        f=QFileDialog.getOpenFileName(self,'选一张没有人物和文字的场景图',start,'场景图 (*.png *.jpg *.jpeg *.webp)')[0]
        if f:self.background.setText(f)

    def local_title(self):
        if self.require_song():
            self.update_task(titles=[ai.title_prefix(self.t)],message='已生成本地标题，点击候选采用。')

    def pick_ref(self):
        root=design.art_dir(self.t,design.PICTURES)
        f=QFileDialog.getOpenFileName(self,'选定可用参考图',str(root),'图片 (*.png *.jpg *.jpeg *.webp)')[0]
        if f:
            if c.art_policy(self.t) in (c.BACKGROUND,c.COMPOSE):
                try:design.validate_cutout(f)
                except (OSError,ValueError) as e:return self.warn(str(e))
            self.ref.setText(f)
            self.refresh_gallery()

    def copywriting(self):
        if not self.require_song():return
        if not c.auto_services(self) and not ask(self,'生成标题',
                '向 DeepSeek 发送歌曲资料、听感备注、整体强弱变化、部分唱词或选段转写和旧候选标题。可能计费，不上传音视频或图片。继续？'):return
        def done(result):
            self.update_task(**result,message='点击候选采用。请核对标题和唱词。')
        from . import memory
        snapshot=dict(self.t,_preferences=memory.brief(self,self.t) if getattr(self,'chat',None) else [])
        self.run('正在核对唱词和本场强弱变化，拟定标题…',lambda _:ai.write_copy(snapshot,self.cfg),done)

    def art_plan(self):
        if not self.require_song() or self.t['locked']:return
        if self.t['video_mode']==c.LIVE and c.art_policy(self.t) in (c.LOCAL,c.COMPOSE,c.GRADIENT,c.FIXED):
            return self.say('直播原画和本地封面无需生成画面建议。')
        if not c.auto_services(self) and not ask(self,'生成画面建议',
                '向 DeepSeek 发送本曲信息、备注、选段内部分转写和分镜文字，生成制作建议，可能计费。继续？'):return
        def done(result):
            if result.get('prompt'):result['auto_cover_prompt']=result['prompt']
            self.update_task(**result,message='画面建议已更新，可在制作单和封面设置中查看。' if result else '未收到可用画面建议。')
        self.run('正在拟定画面建议…',lambda _:ai.write_art_plan(self.t,self.cfg),done)

    def generate(self):
        t=self.t
        if not t or t['locked']:return
        policy=c.art_policy(t)
        if policy==c.LOCAL:return self.pick_cover()
        if not self.require_song():return
        if policy in (c.GRADIENT,c.FIXED,c.PORTRAIT,c.BACKGROUND):
            from . import autocut
            return autocut.automatic_cover(self,alternate=True)
        ref=design.reference(t)
        if not Path(ref).is_file():return self.warn('请先选好透明人物 PNG。')
        if not Path(t['background']).is_file():return self.warn('请选这首歌的场景图。')
        try:
            design.validate_cutout(ref)
            out=design.compose(t,t['background'],self.cfg['output'])
        except (OSError,ValueError) as e:return self.warn(str(e))
        self.assign_cover(out,t['background'] in t.get('ai_backgrounds',[]))

    def package(self):
        if not self.require_song():return
        if not self.t['video']:return self.warn('请先导出歌切，或在投稿页选择已有成片。')
        def done(files):
            self.invalidate()
            self.update_task(**files,state='待预检',message='已另存投稿目录，封面居中裁为 4∶3。请重新核对。')
            self.tab(2)
        self.run('正在另存投稿包…',lambda _:c.save_materials(self.t,self.cfg),done)

    def check(self):
        if not self.require_song():return
        self.invalidate()
        self.summary()
        def done(result):
            self.update_task(**result,state='已预检',message='预检通过。请核对文件、原唱、声明及账号后再决定上传。')
        self.run('本地预检，不启动浏览器…',lambda _:c.preflight(self.t,self.cfg),done)

    def browser(self,mode):
        def work(_):
            text=c.script(self.cfg,'draft_browser',['--'+mode,'--account-uid',self.cfg['uid']])
            return c.json.loads(text.splitlines()[-1])['message']
        self.run('核对专用 Chrome 账号…',work,self.say)

    def record(self,t,values):
        was_busy=t['locked']
        t.update(values)
        t['locked']=bool(t.get('job') and t['state'] in c.ACTIVE)
        if t['state'] not in c.ACTIVE:t['job']=''
        msg=values.get('message','')
        if msg and (not t['log'] or msg not in t['log'][-1]):
            t['log']=(t['log']+[datetime.now().strftime('%H:%M:%S')+'  '+msg])[-50:]
        self.store.save(t['id'],t)
        if self.t is t:
            if was_busy!=t['locked']:self.load()
            else:self.summary()
            self.say(msg or t['state'])
        else:
            self.update_node(t)

    def fill_once(self):
        t=self.t
        if not t or self.busy or t['state'] in c.ACTIVE:return
        def ready(result):
            if self.t is not t:return
            self.update_task(**result,state='已预检',message='本次预检通过。')
            self.send('fill',direct=True)
        self.run('正在核对成片、音轨和投稿资料…',lambda _:c.preflight(t,self.cfg),ready)

    def confirm_upload(self,message):
        return ask(self,'确认上传并填稿',message)

    def send(self,mode,*,direct=False):
        t=self.t
        if not t or self.busy or t['state'] in c.ACTIVE:return
        if mode!='fill' and not c.has_draft(t):
            return self.warn('当前资料没有可核验或续填的稿件。')
        try:
            if c.snapshot(t,self.cfg)!=t.get('snap'):raise ValueError('版本文件、账号或脚本设置已变化，请检查原页或重新预检。')
        except Exception as e:return self.warn(str(e))
        if mode=='fill':
            msg=(f"目标 UID  {self.cfg['uid']}\n投稿合集  {t['check']['collection'] or '不选合集'}\n{t['title']}\n{t['video']}\n{t['cover']}\n{t['statement']}\n\n"
                 "这会上传成片、封面并填表。每次上传新开一页，最终由你在 B 站发布。继续？")
            if not direct and not self.confirm_upload(msg):return
            self.run('先检查目标账号，尚未选择视频…',
                     lambda _:c.script(self.cfg,'draft_browser',['--open','--account-uid',self.cfg['uid']]),
                     lambda result:self.start_publish(mode) if self.t is t and c.json.loads(result.splitlines()[-1])['state']=='ready'
                     else self.warn('请在专用 Chrome 核实账号。'))
            return
        if mode=='resume' and not ask(self,'原页续填','在原页重新填写本版资料与封面，不重新选择视频。继续？'):return
        self.start_publish(mode)

    def start_publish(self,mode):
        t=self.t
        if self.busy or t['state'] in c.ACTIVE:return
        if mode=='fill':
            t['draft_attempt']=c.uuid.uuid4().hex
        self.record(t,dict(state='上传中' if mode=='fill' else '核验中',job='',message='正在操作专用 Chrome。'))
        self.load()
        self.run('等待账号核验和原页操作…',lambda _:c.publish(t,self.cfg,mode),
                 lambda result:self.record(t,result),
                 lambda err:self.record(t,dict(state='待处理',message=err)))

    def poll(self,manual=False):
        if self.busy or getattr(self,'polling',False):return
        active=[t for t in self.tasks if t['job'] and t['state'] in c.ACTIVE]
        if manual and self.t and self.t['job']:t=self.t
        elif active:
            t=active[self.cursor%len(active)]
            self.cursor+=1
        else:return
        job=t['job']
        cfg=self.cfg.copy()
        cfg['python'],cfg['scripts']=t['snap']['engine']
        self.polling=True
        w=Worker(lambda _:c.status(cfg,job))
        self.poll_worker=w
        def finish():
            self.polling=False
            if t in self.tasks and t['job']==job and t['state']!='已登记发布':
                result=w.result or dict(state='待处理',message=w.error)
                if result['state']!=t['state'] or result['message']!=t['message'] or manual:
                    self.record(t,result)
            w.deleteLater()
        w.finished.connect(finish)
        w.start()

    def register(self):
        bv,ok=QInputDialog.getText(self,'手动登记','仅在已亲自发布后登记 BV 号或链接')
        if ok:
            m=c.re.fullmatch(r'(?:https?://(?:www\.)?bilibili\.com/video/)?(BV[A-Za-z0-9]{10})/?(?:\?.*)?',bv.strip())
            if not m:return self.warn('BV 号格式不正确。')
            self.record(self.t,dict(state='已登记发布',bv=m[1],message='人工登记  '+m[1]))

    def closeEvent(self,event):
        if self.busy or getattr(self,'polling',False):
            self.say('当前任务仍在执行，请完成后关闭窗口。')
            event.ignore()
            return
        self.persist()
        self.preview_bound=self.opening=False
        self.player.stop()
        self.player.setSource(QUrl())
        self.poller.stop()
        event.accept()


def main(window_class):
    app=QApplication(sys.argv)
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    app.setWindowIcon(QIcon(logo()))
    c.HOME.mkdir(exist_ok=True,parents=True)
    lock=QLockFile(str(c.HOME/'studio.lock'))
    if not lock.tryLock(100):
        QMessageBox.information(None,'声帧','声帧 Agent 已运行，请切换到已打开的窗口。')
        return
    def on_error(cls,exc,tb):
        traceback.print_exception(cls,exc,tb)
        QMessageBox.warning(None,'操作未完成',str(exc)[:500])
    sys.excepthook=on_error
    window=window_class(c.Store())
    window.show()
    if c.ROOT:
        from threading import Thread
        from .updates import remove_installed_downloads
        Thread(target=remove_installed_downloads,args=(c.ROOT,),daemon=True).start()
    app.exec()
    lock.unlock()
