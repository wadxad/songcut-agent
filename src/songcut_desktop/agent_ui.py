"""Agent 的项目导航、消息流和输入框。"""
from PySide6.QtCore import Qt, Signal, QTimer, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QLinearGradient, QCursor
from PySide6.QtWidgets import (
    QWidget, QSplitter, QVBoxLayout, QHBoxLayout, QGridLayout, QFrame, QSizePolicy, QPushButton,
    QPlainTextEdit, QComboBox, QTreeWidgetItem, QLabel, QScrollArea, QStackedWidget,
    QListWidget, QProgressBar, QGraphicsDropShadowEffect, QTreeWidget, QHeaderView, QMenu, QToolTip,
)

import json
from pathlib import Path
from . import agent, workbench, chat_report, pictures, picture_ui, next_steps, agenda, memory
from .projects import ProjectsMixin
from . import project_progress as trail
from .progress_ui import Milestones
from . import updates, __version__
from . import audio_review
from . import recognition
from . import cut_review
from . import planning
from . import core as c
from . import performers
from .design import ProjectHeading, button, symbol, logo, row, divider, ask


DIRECT={'新手指引','帮助','导入录播','导入成品','播放小样','播放成片','打开目录','导出正片','微调歌词',
        '投稿资料','查投稿状态','查原唱','投稿预检','上传并填稿','确认制作','换一个形式','查看歌切方案','查看任务','更新方案',
        '试听这首','查看疑点','调整这首','调整切点','查看勾选的歌曲','查看图片','查看候选标题','成片设置',
        '选择主播','选择成片','选择封面','创作声明','查看分镜','项目进度','全部候选','查看历史成片','换一段前置'}


STYLE = """
QFrame#chat, QWidget#messages, QStackedWidget, QScrollArea, QFrame#assistantColumn {background:#1b1d21;border:0;}
QFrame#rail {background:#16181c;}
QFrame#desk, QFrame#songPicker {background:#202227;border:0;}
QSplitter::handle {background:#2b2e34;}
QSplitter::handle:hover {background:#b49970;}
QFrame#top {background:#1b1d21;border-bottom:1px solid #32353b;}
QFrame#composer {background:#25282e;border:1px solid #3e414a;border-radius:13px;}
QWidget#mission {background:#24272d;border:1px solid #3b3e45;border-radius:10px;}
QListWidget#queue {background:transparent;color:#c4c7ce;font-size:12px;border:0;}
QListWidget#queue::item {padding:3px;}
QListWidget#queue::item:selected {background:#40392e;color:#f4d6a0;border-radius:4px;}
QLabel {color:#e7e6e3;background:transparent;}
QLabel#railTitle {color:#f8f4ed;font-size:20px;font-weight:700;}
QLabel#agent {color:#dfc597;font-size:16px;font-weight:600;}
QLabel#deskTitle {color:#f6f4ef;font-size:20px;font-weight:700;}
QLabel#title {color:#f0eee9;font-size:16px;font-weight:600;}
QLabel#sub,QLabel#dim,QLabel#section {font-size:12px;color:#abaeb8;}
QPushButton#pictureContext:hover {color:#f5dfb8;background:#514430;}
QLabel#tag,QLabel#songNumber,QPushButton#pictureContext {font-size:12px;color:#e4c590;background:#39342d;border-radius:5px;padding:3px 7px;}
QLabel#hello {font-size:21px;font-weight:600;color:#f6f3ed;}
QLabel#intro {font-size:13px;color:#b8b9be;}
QLabel#user {background:#41392c;border-radius:11px;padding:9px 13px;font-size:14px;color:#f5dfb8;}
QLabel#answer {font-size:14px;padding:1px 0;color:#d6d7da;}
QPushButton#disclosure {text-align:left;color:#bfc5cf;font-size:13px;padding:5px 2px;border-radius:0;border-top:1px solid #35383f;}
QPushButton#disclosure:hover,QPushButton#disclosure:checked {color:#eed4a8;background:#25282e;}
QLabel#monitor {background:#101115;color:#9a9ea9;font-size:13px;}
QLineEdit#search,QLineEdit#trackSearch {background:#282b31;border:1px solid #373a41;color:#eeece9;padding:7px 10px;border-radius:7px;font-size:13px;}
QLineEdit#search:focus,QLineEdit#trackSearch:focus {border-color:#b39b74;}
QPlainTextEdit#message,QPlainTextEdit#message:focus {background:#25282e;color:#f4f3f1;border:0;font-size:14px;padding:2px;}
QPushButton {border:none;background:transparent;color:#c4c7ce;font-size:13px;font-weight:500;padding:6px 9px;border-radius:6px;}
QPushButton#plain {text-align:left;padding:7px 9px;}
QPushButton#railAction,QPushButton#more {padding:4px 6px;font-size:12px;}
QPushButton#new {background:#292b30;color:#eed4a8;border:1px solid #665841;padding:10px;font-size:14px;font-weight:600;}
QPushButton#new:hover {background:#3a352d;}
QPushButton#edge,QPushButton#prompt,QPushButton#planner,QPushButton#commands {border:1px solid #41444b;background:#292c32;color:#dddfe3;}
QLabel#nextStage {font-size:12px;color:#b9bcc4;}
QFrame#nextGuide {background:#22252a;border:1px solid #383c43;border-radius:11px;}
QPushButton#phase {border-top:3px solid #42464f;border-radius:0;color:#989da8;font-size:11px;padding:5px 0 3px;}
QPushButton#phase[state="done"] {border-color:#71ad9e;color:#a1ccc1;}
QPushButton#phase[state="pending"] {border-color:#7d7568;color:#decfb8;}
QPushButton#phase[state="skip"] {border-top:2px dashed #555963;color:#999eaa;}
QPushButton#phase[state="now"] {border-color:#dfc08e;color:#f3d29e;background:#343029;font-weight:700;}
QPushButton#phase:hover,QPushButton#phase:checked {background:#414047;color:#fff0d2;}
QListWidget#phaseList {background:#1b1d21;border-radius:6px;color:#e4dfd5;font-size:12px;}
QListWidget#phaseList::item {padding:5px 8px;}
QListWidget#phaseList::item:hover,QListWidget#phaseList::item:selected {background:#40392e;color:#f4d6a0;}
QLabel#stepTitle {font-size:14px;font-weight:600;color:#f4eee6;}
QLabel#stepTip {font-size:12px;color:#c6cbd4;}
QPushButton#guideLink {font-size:11px;color:#e1c398;padding:3px 2px;}
QPushButton#guideLink:hover {background:#39352f;color:#ffe1af;}
QPushButton#prompt {font-size:12px;padding:7px 5px;border-radius:7px;}
QPushButton#prompt[primary="true"] {background:#dfc08e;color:#201d19;border-color:#dfc08e;font-weight:600;}
QPushButton#prompt[primary="true"]:hover {background:#f1d5a8;color:#201d19;border-color:#f1d5a8;}
QPushButton#planner {padding-right:20px;font-size:12px;}
QPushButton#planner::menu-indicator {subcontrol-position:right center;right:5px;}
QPushButton#edge:hover,QPushButton#prompt:hover,QPushButton#planner:hover,QPushButton#commands:hover,QPushButton#plain:hover,QPushButton#railAction:hover,QPushButton#more:hover,QPushButton#skip:hover {background:#383b42;color:#f6e3bf;}
QPushButton#edge:checked {background:#40392e;color:#f2d299;border-color:#8d7653;}
QPushButton#tabFilter {background:transparent;color:#a9acb6;border-radius:0;border-bottom:2px solid transparent;padding:7px 5px;}
QPushButton#tabFilter:hover {color:#f7e2bd;}
QPushButton#tabFilter:checked {color:#eacb96;border-bottom:2px solid #dfbd85;font-weight:600;}
QPushButton#gold,QPushButton#send,QPushButton#deckPlay {background:#dfc08e;color:#211f1b;border:none;padding:7px 12px;font-weight:600;}
QPushButton#send,QPushButton#deckPlay {border-radius:16px;padding:0;font-size:19px;}
QPushButton#send {border-radius:9px;font-size:13px;}
QPushButton#skip {font-size:25px;padding:0;color:#dedee3;}
QPushButton#gold:hover,QPushButton#send:hover,QPushButton#deckPlay:hover {background:#f4d7a7;}
QPushButton#send:disabled,QPushButton#gold:disabled,QPushButton#edge:disabled {background:#2b2e34;color:#82858d;border-color:#363940;}
QPushButton#danger,QPushButton#trashAction {background:#4c3031;color:#f7bbb4;}
QPushButton#trashAction:disabled {color:#9b8583;}
QMenu,QComboBox QAbstractItemView,QListWidget#hints {background:#292c32;color:#e9e6e1;border:1px solid #43464e;padding:4px;outline:0;}
QMenu::item {padding:7px 18px 7px 24px;}
QListWidget#hints::item {padding:5px 8px;}
QListWidget#hints::item:selected,QMenu::item:selected,QComboBox QAbstractItemView::item:selected {color:#edd4a8;background:#423a2f;}
QComboBox {background:#292c31;border:1px solid #3a3e44;color:#dfdee2;font-size:12px;border-radius:6px;padding:5px 20px 5px 8px;}
QTreeWidget#tasks,QTreeWidget#tasks::branch {background:#16181c;color:#c7c9cf;border:0;outline:0;}
QTreeWidget#tasks::item {padding:10px 2px;}
QTreeWidget#tasks::item:selected {background:#36312a;color:#f2d5a5;}
QTreeWidget#tasks::item:hover {background:#292c31;}
QTreeWidget#tasks::indicator,QTreeWidget#songs::indicator {width:14px;height:14px;border:1px solid #70737c;border-radius:4px;background:#23262c;}
QTreeWidget#tasks::indicator:checked,QTreeWidget#songs::indicator:checked {background:#e3c28c;border:1px solid #e3c28c;}
QTreeWidget#songs {background:#202227;color:#e9e9eb;border:0;outline:none;font-size:13px;}
QTreeWidget#songs::item {height:45px;border-bottom:1px solid #303339;padding-left:3px;}
QTreeWidget#songs::item:hover {background:#292c32;}
QTreeWidget#songs::item:selected {background:#373229;color:#f6d59d;}
QTreeWidget#songs QHeaderView {background:#292c32;border:0;}
QTreeWidget#songs QHeaderView::section {background:#292c32;color:#b4b7be;border:0;padding:7px 3px;font-size:12px;}
QFrame#deck {background:#191b1f;border:1px solid #35383e;border-radius:10px;}
QFrame#deck QPushButton#edge {font-size:12px;padding:5px 7px;}
QFrame#deck QSlider::groove:horizontal {height:3px;background:#44464e;}
QFrame#deck QSlider::sub-page:horizontal {background:#d8b987;}
QFrame#deck QSlider::handle:horizontal {width:10px;background:#ece3d5;margin:-4px 0;border-radius:5px;}
QLabel#deckClock {color:#c4c6ce;font:12px Consolas;}
QFrame#deck QPushButton#rangeView {font-size:12px;color:#c6c9cf;background:#25282e;padding:3px 8px;border:0;border-radius:5px;}
QFrame#deck QPushButton#rangeView:hover {background:#35383d;color:#f3d7a3;}
QFrame#deck QPushButton#rangeView:disabled {background:transparent;color:#91949f;}
QFrame#deck QPushButton#rangeView:checked {background:#40372b;color:#f3d7a3;}
QFrame#context {background:#36332d;border:1px solid #544a39;border-radius:7px;}
QLabel#selectionContext {font-size:12px;color:#e4c897;}
QPushButton#clearContext {font:16px "Segoe UI";padding:0;color:#d8be91;}
QPushButton#clearContext:hover {background:#53483a;}
QFrame#inPoint,QFrame#outPoint {background:#22262b;border-radius:7px;border:1px solid #34383e;}
QFrame#inPoint {border-left:3px solid #8ad4c3;}
QFrame#outPoint {border-right:3px solid #e7bf83;}
QLineEdit#cutTime {background:transparent;color:#ececee;font:13px Consolas;padding:1px;border:1px solid transparent;border-radius:4px;}
QLineEdit#cutTime:focus {background:#181a1e;border-color:#9a886d;}
QPushButton#edgeListen,QPushButton#tick,QPushButton#setPoint,QPushButton#revert {padding:3px;border:none;border-radius:4px;color:#bcc0ca;font-size:12px;}
QPushButton#setPoint {border:1px solid #47494e;font:12px Consolas;}
QFrame#inPoint QPushButton#edgeListen,QFrame#inPoint QPushButton#setPoint {color:#8ad4c3;}
QFrame#outPoint QPushButton#edgeListen,QFrame#outPoint QPushButton#setPoint {color:#e7bf83;}
QPushButton#revert {margin-left:5px;}
QPushButton#tick:hover,QPushButton#edgeListen:hover,QPushButton#setPoint:hover,QPushButton#revert:hover {background:#3b3f45;}
QPushButton#tick:disabled,QPushButton#setPoint:disabled {color:#646972;}
QFrame#deck QPushButton#gold {font-size:12px;padding:5px 7px;}
QLabel#cutLength {color:#c8c9ce;font-size:12px;}
QLabel#trackName {font-size:14px;color:#f0e9dc;font-weight:600;}
QFrame#songReview {background:#26292f;border:0;}
QLabel#songName {font-weight:600;}
QLabel#reviewAlert {color:#efb18e;font-size:12px;}
QLabel#reviewLabel,QLabel#cedDetail {color:#a9adb6;font-size:12px;}
QLabel#reviewText {color:#d1d4da;font-size:13px;}
QLabel#reviewCue {color:#e8c998;font-size:12px;}
QLabel#localCue {color:#a0cdbe;font-size:12px;}
QScrollBar::handle:vertical,QTreeWidget#tasks QScrollBar::handle:vertical {background:#50535c;border-radius:4px;}
QFrame#sidebarLine {background:#32353a;}
QProgressBar {background:#303239;border:0;}
QProgressBar::chunk {background:#dfc08e;}
"""


def caption(text, kind='sub', center=False):
    obj = QLabel()
    obj.setTextFormat(Qt.PlainText)
    obj.setObjectName(kind)
    obj.setText(text)
    if center:
        obj.setAlignment(Qt.AlignCenter)
    return obj


def brand(size):
    obj = QLabel()
    obj.setPixmap(logo().scaled(size, size, Qt.KeepAspectRatio, Qt.SmoothTransformation))
    return obj


class Wave(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(200, 78)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        gradient = QLinearGradient(8, 0, 192, 0)
        for pos, shade in [(0, '#5e564b'), (.38, '#c5a672'), (.58, '#e5c89c'), (1, '#8f7a5b')]:
            gradient.setColorAt(pos, QColor(shade))
        p.setPen(QPen(gradient, 5.4, Qt.SolidLine, Qt.RoundCap))
        for i, height in enumerate([2,5,12,21,12,4,16,32,50,28,14,38,64,48,23,9,28,40,26,8,4,13,7,2]):
            x = 8 + 8*i
            p.drawLine(QPointF(x, 39-height/2), QPointF(x, 39+height/2))
        p.end()


def suggestions(t):
    return next_steps.guide(t)[1]


class Input(QPlainTextEdit):
    submitted = Signal()

    def __init__(self,chat):
        super().__init__()
        self.chat=chat
        self.textChanged.connect(self.hints)
        self.document().documentLayout().documentSizeChanged.connect(self.fit_lines)

    def fit_lines(self):
        lines = self.document().lineCount()
        height = self.fontMetrics().lineSpacing() * min(6, max(2, lines)) + 14
        if height != self.height():
            self.setFixedHeight(height)

    def hints(self):
        text=self.toPlainText()
        menu=self.chat.hints
        menu.clear()
        if not text.startswith(('/', '／')):
            menu.hide()
            return
        term=text[1:].strip().casefold()
        aliases={'做已建项目歌切':'批量歌切 批量做歌切','导出正片':'导出成品 导出成片 导出视频','播放成片':'播放成品 预览成片',
                 '打开目录':'打开成片目录 打开成品目录','勾选的歌名重新识别':'重新识曲','微调歌词':'试听调整 歌词试听 待听'}
        matches=[s for s in self.chat.command_list if term in s.casefold() or term in aliases.get(s,'')]
        menu.addItems(matches)
        menu.setVisible(bool(menu.count()))
        menu.setFixedHeight(12+min(4,menu.count())*max(28,menu.sizeHintForRow(0)))
        menu.setCurrentRow(0)

    def fill(self,item):
        if item and item.text() in ('投稿资料','微调歌词'):
            command=item.text()
            self.clear()
            return self.chat.submit(command)
        if item:
            self.setPlainText(item.text())
            self.moveCursor(self.textCursor().MoveOperation.End)
            self.setFocus()

    def keyPressEvent(self,event):
        menu=self.chat.hints
        if not menu.isHidden():
            if event.key() in (Qt.Key_Down,Qt.Key_Up):
                delta=1 if event.key()==Qt.Key_Down else -1
                menu.setCurrentRow((menu.currentRow()+delta)%menu.count())
                return
            if event.key() in (Qt.Key_Tab,Qt.Key_Enter,Qt.Key_Return):
                self.fill(menu.currentItem())
                return
            if event.key()==Qt.Key_Escape:
                self.clear()
                return
        if event.key() in (Qt.Key_Return,Qt.Key_Enter) and not event.modifiers() & Qt.ShiftModifier:
            self.submitted.emit()
        else:
            super().keyPressEvent(event)


class ChatMessage(QLabel):
    """Qt may cache the old chat width while the splitter is moving."""
    def __init__(self,text,user,chat=None):
        super().__init__()
        self.setObjectName('user' if user else 'answer')
        self.setTextFormat(Qt.PlainText if user else Qt.RichText)
        self.setWordWrap(True)
        links={} if not user and chat else None
        self.setText(text if user else chat_report.render(text,links))
        self.setAlignment(Qt.AlignTop|Qt.AlignLeft)
        flags=Qt.TextSelectableByMouse
        if links:
            project=chat.project
            flags |= Qt.LinksAccessibleByMouse | Qt.LinksAccessibleByKeyboard
            self.setOpenExternalLinks(False)
            self.setMouseTracking(True)
            def activate(key):
                if key in links:
                    QToolTip.hideText()
                    # The action may rebuild this label and open a nested dialog.
                    QTimer.singleShot(0,chat,lambda:chat.follow_link(project,links[key]))
            def hover(key):
                if key not in links:
                    QToolTip.hideText()
                    return
                command=links[key]
                hint=('点击打开歌词试听，定位到待核对的唱句' if command=='微调歌词' else
                      '点击打开 · '+command if chat_report.opens(command) else
                      '点击填入，补全后发送' if command.endswith('：') else '点击填入，发送后执行 · '+command)
                QToolTip.showText(QCursor.pos(),hint,self)
            self.linkActivated.connect(activate)
            self.linkHovered.connect(hover)
        self.setTextInteractionFlags(flags)
        # Override the minimum size hint from long paths in older messages.
        self.setMinimumWidth(min(156,38+self.fontMetrics().horizontalAdvance(text[:24])) if user else 1)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        height=self.heightForWidth(max(1,self.width()))
        if height>0 and self.minimumHeight()!=height:
            self.setMinimumHeight(height)


class SongTree(QTreeWidget):
    def mousePressEvent(self,event):
        # Checking a different song must not move the current playback position.
        point=event.position().toPoint()
        item=self.itemAt(point)
        if (event.button()==Qt.LeftButton and item and self.columnAt(point.x())==0
                and point.x()<25 and item.data(0,Qt.CheckStateRole) is not None):
            item.setCheckState(0,Qt.Unchecked if item.checkState(0)==Qt.Checked else Qt.Checked)
            return
        super().mousePressEvent(event)

    def keyPressEvent(self,event):
        if event.key() in (Qt.Key_Return,Qt.Key_Enter) and self.currentItem():
            self.itemDoubleClicked.emit(self.currentItem(),1)
        else:
            super().keyPressEvent(event)


def clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()


def recommended(host,flags):
    existing=host.existing()
    visible=set(planning.matching(host.t,existing,flags))
    return {n for n,s in enumerate(host.t['candidates'],1)
            if n in visible and c.interval(s) not in existing
            and (not audio_review.concerns(s,note) if (note:=audio_review.note_for(host.t,s))
                 else s.get('verdict')=='优先试听')}


class SongReview(QFrame):
    """Keep each source's assessment and absolute recording time together."""
    def __init__(self):
        super().__init__()
        self.setObjectName('songReview')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10,8,10,8)
        layout.setSpacing(6)
        self.number = caption('','songNumber')
        self.name = self.wrapped('songName')
        self.alert = self.wrapped('reviewAlert')
        self.alert.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        heading = row(self.number,(self.name,1),(self.alert,2))
        heading.setAlignment(self.number,Qt.AlignVCenter)
        layout.addLayout(heading)
        grid = QGridLayout()
        grid.setContentsMargins(0,0,0,0)
        grid.setHorizontalSpacing(9)
        grid.setVerticalSpacing(4)
        grid.setColumnStretch(1,1)
        layout.addLayout(grid)
        self.rows = {}
        for i,key in enumerate(('result','initial','ced','recognition','cut')):
            title = caption('','reviewLabel')
            body = self.wrapped('cedDetail' if key=='ced' else 'reviewText')
            cue = caption('','localCue' if key=='ced' else 'reviewCue')
            cue.setTextInteractionFlags(Qt.TextSelectableByMouse)
            cue.setAlignment(Qt.AlignTop | Qt.AlignRight)
            self.rows[key] = title,body,cue
            grid.addWidget(title,i,0,Qt.AlignTop)
            grid.addLayout(row((body,1),cue),i,1)

    @staticmethod
    def wrapped(kind):
        field = caption('',kind)
        field.setWordWrap(True)
        field.setMinimumWidth(0)
        field.setTextInteractionFlags(Qt.TextSelectableByMouse)
        return field

    def set_row(self,key,title,body,time=''):
        for field,text in zip(self.rows[key],(title,body,time)):
            field.setText(text)
            field.setVisible(bool(body and text))

    def show_song(self,item,part,note,issues):
        self.number.setText(item.text(0))
        self.name.setText(item.text(1))
        self.alert.setText(' · '.join(issues))
        self.alert.setVisible(bool(issues))
        if note:
            talk = {'短句':'有短句插话','频繁':'插话频繁','未见明显':'未见明显插话','待核':'插话待核'}
            sound = {'清晰':'音质清晰','噪声':'有噪声','削波':'有削波','待核':'音质待核'}
            result = ' · '.join((note['voice'],note['integrity'],talk.get(note['talk'],note['talk']),
                                sound.get(note['sound'],note['sound'])))
            cue = note.get('cue_sec')
            time = '复听定位 '+c.clock(part['start']+round(cue*1000)) if cue is not None else ''
            self.set_row('result','历史复听',result,time)
        else:
            self.set_row('result','','')
        cue = part.get('cue')
        time = '初筛定位 '+c.clock(cue) if cue is not None else ''
        reason = part.get('reason') or ('' if note and not time else '尚未判断是否实唱，请先试听。')
        self.set_row('initial','初筛意见',reason,time)
        ced = part.get('ced')
        if ced:
            detail = (f"{ced['label']} · 歌声窗{ced['vocal_pct']}%  "
                      f"说话窗{ced['speech_pct']}%  音乐窗{ced['music_pct']}%")
            self.set_row('ced','本地 CED',detail,'建议试听 '+c.clock(ced['cue']))
        else:
            self.set_row('ced','','')
        probes = part.get('probe_count',0)
        checked = f'已换位置复核，共 {probes} 处' if probes>3 else ''
        self.set_row('recognition','歌名识别','  ·  '.join(filter(None,(part.get('recognition'),checked,recognition.diagnostics(part)))))
        log=part.get('probe_log',[])
        self.rows['recognition'][1].setToolTip('\n'.join(
            f"{c.clock(v['at'])}  {'补查 · ' if v.get('extra') else ''}{v['status']}  {v.get('song','')}"
            for v in sorted(log,key=lambda entry:entry['at'])))
        self.set_row('cut','切点调整',cut_review.detail(part))


class SongPicker(QFrame):
    """Persistent table. Numbers always refer to the recording order."""
    def __init__(self, chat, flags=None):
        super().__init__()
        self.setObjectName('songPicker')
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        self.host = h = chat.host
        self.chat = chat
        self.parts = h.t['candidates']
        self.intervals=tuple(c.interval(part) for part in self.parts)
        existing = h.existing()
        self.flags = flags or {}
        self.visible_numbers = visible = set(planning.matching(h.t, existing, self.flags))
        self.notes = [audio_review.note_for(h.t, p) for p in self.parts]
        self.issues = [audio_review.concerns(p, note) for p,note in zip(self.parts,self.notes)]
        self.priority = recommended(h,self.flags)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(4)
        self.base_numbers=visible.copy()
        self.pending=set()
        self.speech=set()
        self.songs = tree = SongTree()
        tree.setObjectName('songs')
        tree.setItemDelegate(workbench.SongDelegate(tree))
        tree.setRootIsDecorated(False)
        tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        tree.setHeaderLabels(['编号','歌名 / 原唱','时长','录播起点','识曲 / 进度','演唱状态'])
        tree.header().setStretchLastSection(False)
        for i,width in [(0,65),(2,64),(3,95),(4,90),(5,88)]:
            tree.header().setSectionResizeMode(i,QHeaderView.Fixed)
            tree.setColumnWidth(i,width)
        tree.header().setSectionResizeMode(1,QHeaderView.Stretch)
        tree.setMinimumHeight(82)
        tree.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        tree.setUniformRowHeights(True)
        tree.setVerticalScrollMode(QTreeWidget.ScrollPerPixel)
        self.items = []
        for n,part in enumerate(self.parts,1):
            child = existing.get(c.interval(part))
            source = child or part
            name = source['song'] or '待识曲'
            if source.get('original'):
                name += '  /  '+source['original']
            note=self.notes[n-1]
            verified=recognition.title_verified(part)
            if not verified:self.pending.add(n)
            state=workbench.state(part,note)
            if (state in ('有插话','疑似插话') or (note or part).get('talk') in ('短句','频繁')
                    or part.get('ced',{}).get('overlap')):
                self.speech.add(n)
            entry=chat.entries.get(child['id']) if child else None
            title=entry.label if entry else '已建项目' if child else '已确认' if verified else '待核实' if part.get('song') else '待识曲'
            item=QTreeWidgetItem(tree,[f'{n:02}',name,workbench.compact(part['end']-part['start']),
                                       c.clock(part['start'])[:8],title,state])
            item.setForeground(4,QColor('#9dcab8' if verified or child else '#dfbc86'))
            if entry:
                item.setToolTip(4,'已建项目  ·  '+entry.stage)
                if not entry.finished:item.setForeground(4,QColor('#e6c38c'))
            item.setForeground(5,QColor('#ecae82' if state in ('有插话','疑似插话','可能缺段','疑似连唱') else '#b3b6bd'))
            item.setForeground(2,QColor('#b9bdc5'))
            item.setForeground(3,QColor('#b9bdc5'))
            item.setHidden(n not in visible)
            if not child:
                item.setCheckState(0,Qt.Unchecked)
            self.items.append(item)
        layout.addWidget(tree,1)
        self.review=SongReview()
        self.info=QScrollArea()
        self.info.setWidget(self.review)
        self.info.setWidgetResizable(True)
        self.info.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.info.setFixedHeight(139)
        self.info.hide()
        layout.addWidget(self.info)
        self.status=SongReview.wrapped('reviewText')
        self.status.setMaximumHeight(42)
        self.status.hide()
        layout.addWidget(self.status)
        tree.currentItemChanged.connect(self.focus_song)
        tree.itemChanged.connect(self.update_count)
        tree.itemDoubleClicked.connect(self.adjust)
        if visible:
            tree.setCurrentItem(self.items[min(visible)-1])
        else:
            self.show_status('没有符合筛选条件的片段。')
        self.update_count()

    def fit_list(self):
        width=self.chat.desk.width()
        self.songs.setColumnHidden(3,width<645)
        self.songs.setColumnHidden(5,width<535)
        self.songs.setColumnHidden(2,width<445)
        self.info.setFixedHeight(112 if self.chat.height()<740 else 139)

    def show_status(self,text):
        self.status.setText(text)
        self.status.setVisible(bool(text))

    def selected(self):
        return [n for n,item in enumerate(self.items,1) if item.checkState(0)==Qt.Checked]

    def restore_selection(self,numbers):
        for n,item in enumerate(self.items,1):
            if n in numbers and item.data(0,Qt.CheckStateRole) is not None:
                item.setCheckState(0,Qt.Checked)

    def adjust(self,item,column):
        n=self.songs.indexOfTopLevelItem(item)+1
        if (self.host.busy or self.host.action or n not in self.visible_numbers
                or self.chat.picker is not self or self.host.t['candidates'] is not self.parts):
            return
        if column!=0:
            self.chat.desk.edit(n)

    def update_count(self):
        if self.chat.picker is self:
            if self.chat.desk.group.checkedId()==3:
                self.chat.desk.filter_rows()
            else:
                self.chat.desk.sync_count()

    def focus_song(self, item, previous):
        if not item:
            return
        self.show_status('')
        if self.chat.picker is self:
            self.chat.desk.focus()
            self.chat.update_guide()
        index = self.songs.indexOfTopLevelItem(item)
        self.review.show_song(item,self.parts[index],self.notes[index],self.issues[index])
        self.review.setMinimumHeight(self.review.heightForWidth(max(200,self.info.viewport().width())))


class Chat(ProjectsMixin, QFrame):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.family=()
        self.entries={}
        self.history = agent.History(host.store)
        memory.initialize(host.store.conn)
        self.drafts = {}
        self.project = None
        self.picker = None
        self.expand_project = None
        self.setObjectName('chat')
        self.setStyleSheet(STYLE)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.rail = QFrame()
        self.rail.setObjectName('rail')
        self.rail.setMinimumWidth(205)
        self.rail.setMaximumWidth(360)
        self.split=QSplitter(Qt.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(4)
        layout.addWidget(self.split)
        self.split.addWidget(self.rail)
        self.desk=workbench.Workbench(self)
        self.split.addWidget(self.desk)
        self.gallery=picture_ui.Gallery(self)
        self.split.addWidget(self.gallery)
        self.show_gallery=False
        self.cut_project=None
        self.picture_focus=False
        self.command_list=[]
        side = QVBoxLayout(self.rail)
        side.setContentsMargins(12, 17, 12, 12)
        side.setSpacing(7)
        side.addLayout(row(brand(36), caption('声帧','railTitle'), caption('Agent','agent'), 1))
        side.addSpacing(14)
        self.new_btn = new = button('＋   导入录播', lambda: self.submit('导入录播'), 'new')
        new.setToolTip('选择录播文件，新建一个项目')
        side.addWidget(new)
        self.requests = button('MCP 待确认',lambda:host.mcp.review(),'new')
        self.requests.hide()
        self.requests.setToolTip('按收到的顺序核对外部 Agent 提出的操作')
        side.addWidget(self.requests)
        self.folders_btn=button('添加文件夹',lambda:host.library.show(),'plain')
        self.folders_btn.setIcon(symbol('folder'))
        side.addWidget(self.folders_btn)
        self.import_btn = self.tool('导入已有成品','record','导入成品')
        side.addWidget(self.import_btn)
        self.build_projects(side)
        side.addWidget(divider(True))
        side.addWidget(self.tool('主播管理','mic','主播管理'))
        side.addWidget(self.tool('模型与路径设置','settings','设置'))
        update = button('检查更新  ·  v'+__version__, lambda: updates.request(host), 'plain')
        update.setIcon(symbol('window'))
        side.addWidget(update)
        self.column=QFrame()
        self.column.setObjectName('assistantColumn')
        self.column.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding)
        self.column.setMinimumWidth(300)
        self.split.addWidget(self.column)
        main=QVBoxLayout(self.column)
        main.setContentsMargins(0,0,0,0)
        main.setSpacing(0)
        self.monitor=workbench.Monitor(self)
        main.addWidget(self.monitor)
        self.compact=None
        top = QFrame()
        self.top = top
        top.setObjectName('top')
        header = QHBoxLayout(top)
        header.setContentsMargins(13, 12, 13, 12)
        self.heading = ProjectHeading()
        self.tag = caption('', 'tag')
        self.materials_btn=button('投稿资料',lambda:self.submit('投稿资料'),'edge')
        self.materials_btn.setToolTip('在对话中查看本曲投稿资料')
        self.pictures_btn=button('查看图片',lambda:self.submit('查看图片'),'edge')
        self.cut_btn=button('调整切点',self.open_cut,'edge')
        self.artist = QComboBox()
        self.artist.setMinimumWidth(74)
        self.artist.setMaximumWidth(112)
        self.artist.activated.connect(self.change_artist)
        for w in (self.heading,self.tag):
            header.addWidget(w)
        header.addStretch()
        header.addWidget(self.cut_btn)
        header.addWidget(self.materials_btn)
        header.addWidget(self.pictures_btn)
        header.addWidget(self.artist)
        main.addWidget(top)
        center = QHBoxLayout()
        center.setContentsMargins(13, 0, 13, 0)
        main.addLayout(center, 1)
        column = QWidget()
        column.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Expanding)
        column.setMaximumWidth(850)
        center.addWidget(column)
        body = QVBoxLayout(column)
        body.setContentsMargins(0,0,0,16)
        body.setSpacing(12)
        self.pages = QStackedWidget()
        self.pages.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Ignored)
        body.addWidget(self.pages, 1)
        welcome = QWidget()
        self.pages.addWidget(welcome)
        hero = QVBoxLayout(welcome)
        hero.setContentsMargins(0,0,0,0)
        hero.setSpacing(12)
        hero.addStretch(4)
        hero.addWidget(Wave(),0,Qt.AlignCenter)
        self.hello = caption('', 'hello', True)
        self.intro = caption('', 'intro', True)
        self.intro.setWordWrap(True)
        hero.addWidget(self.hello)
        hero.addWidget(self.intro)
        hero.addStretch(5)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        messages = QWidget()
        messages.setObjectName('messages')
        self.stream = QVBoxLayout(messages)
        self.stream.setContentsMargins(0,14,7,12)
        self.stream.setSpacing(15)
        self.stream.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(messages)
        self.scroll.verticalScrollBar().rangeChanged.connect(self.follow_bottom)
        self.last_maximum = 0
        self.reading_section = False
        self.pages.addWidget(self.scroll)
        self.working = QWidget()
        self.working.setObjectName('mission')
        work = QVBoxLayout(self.working)
        work.setContentsMargins(10,7,10,8)
        self.mission=caption('','nextStage')
        self.mission.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.queue=QListWidget()
        self.queue.setObjectName('queue')
        self.queue.setFocusPolicy(Qt.NoFocus)
        self.queue.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        work.addWidget(self.mission)
        work.addWidget(self.queue)
        self.progress = caption('')
        self.progress.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.stop = button('停止任务',host.cancel_work,'danger')
        work.addLayout(row((self.progress,1),self.stop))
        bar = self.task_bar = QProgressBar()
        bar.setTextVisible(False)
        bar.setFixedHeight(4)
        bar.setRange(0,0)
        work.addWidget(bar)
        self.working.hide()
        body.addWidget(self.working)
        self.track=Milestones(self)
        self.phases=self.track.buttons
        body.addWidget(self.track)
        self.next_bar=QWidget()
        self.next_bar.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Minimum)
        steps=QVBoxLayout(self.next_bar)
        steps.setSpacing(7)
        steps.setContentsMargins(0,0,0,0)
        self.stage_label=caption('', 'stepTitle')
        self.stage_label.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.guide_help=button('新手指引',lambda:self.submit('新手指引'),'guideLink')
        self.history_link=button('历史版本',lambda:self.submit('查看历史成片'),'guideLink')
        self.history_link.setToolTip('查看以前的小样和正片')
        steps.addLayout(row((self.stage_label,1),self.history_link,self.guide_help))
        self.step_tip=caption('', 'stepTip')
        self.step_tip.setWordWrap(True)
        self.step_tip.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        steps.addWidget(self.step_tip)
        actions=QHBoxLayout()
        actions.setSpacing(5)
        self.prompts=[]
        for i in range(3):
            prompt=QPushButton()
            prompt.setObjectName('prompt')
            prompt.setProperty('primary', i==0)
            prompt.setCursor(Qt.PointingHandCursor)
            prompt.clicked.connect(lambda checked=False, btn=prompt: self.fill_prompt(btn.property('command')))
            self.prompts.append(prompt)
            actions.addWidget(prompt)
        steps.addLayout(actions)
        self.track.stack.addWidget(self.next_bar)
        self.hints=QListWidget()
        self.hints.setObjectName('hints')
        self.hints.setFocusPolicy(Qt.NoFocus)
        self.hints.setAccessibleName('常用说法，按上下键选择，回车填入')
        self.hints.hide()
        body.addWidget(self.hints)
        self.composer = QFrame()
        self.composer.setObjectName('composer')
        shadow = QGraphicsDropShadowEffect(self.composer)
        shadow.setBlurRadius(24)
        shadow.setColor(QColor(0,0,0,15))
        shadow.setOffset(0,4)
        self.composer.setGraphicsEffect(shadow)
        box = QVBoxLayout(self.composer)
        box.setContentsMargins(10,9,10,9)
        box.addWidget(self.desk.context)
        self.picture_context=button('',self.leave_picture,'pictureContext')
        self.picture_context.setToolTip('返回当前制作阶段的推荐，保留选中的图片')
        self.picture_context.hide()
        box.addWidget(self.picture_context,0,Qt.AlignLeft)
        self.pending_prompt=''
        self.send_hint=caption('已填入指令，可修改。点「发送」或按回车执行。','sub')
        self.send_hint.setWordWrap(True)
        self.send_hint.hide()
        box.addWidget(self.send_hint)
        self.input = Input(self)
        self.hints.itemClicked.connect(self.click_hint)
        self.input.setObjectName('message')
        self.input.fit_lines()
        self.input.submitted.connect(self.send)
        box.addWidget(self.input)
        self.cloud_allowed = False
        self.planning_revoked = False
        self.goals = {}
        self.planning_badge = QPushButton()
        self.planning_badge.setObjectName('planner')
        self.planning_badge.setCursor(Qt.PointingHandCursor)
        self.planning_badge.setAccessibleName('选择对话模型')
        self.planning_badge.setToolTip('切换并保存对话模型。常用指令在本机处理。')
        menu = QMenu(self.planning_badge)
        self.planning_badge.setMenu(menu)
        menu.aboutToShow.connect(self.model_menu)
        self.commands = button('/  常用指令',lambda:self.fill_prompt('/'),'commands')
        self.send_btn = button('发送', self.send, 'send')
        self.send_btn.setAccessibleName('发送')
        self.send_btn.setToolTip('发送 (Enter)')
        self.send_btn.setFixedSize(48,32)
        self.input.textChanged.connect(self.compose_state)
        self.compose_state()
        self.fee_status=caption('付费免确认','sub')
        self.fee_status.setToolTip('已允许按需自动调用付费服务。发送“恢复逐次确认”即可关闭。')
        self.shortcuts=caption('Enter 发送   ·   Shift + Enter 换行','sub')
        self.planning_badge.setMinimumWidth(60)
        self.planning_badge.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.planning_badge.setMaximumWidth(190)
        box.addLayout(row((self.planning_badge,1),self.commands,self.fee_status,self.shortcuts,self.send_btn))
        body.addWidget(self.composer)

    def compose_state(self):
        filled = bool(self.input.toPlainText().strip())
        self.send_btn.setEnabled(filled)
        if self.input.toPlainText()!=self.pending_prompt:
            self.pending_prompt=''
        self.send_hint.setVisible(bool(self.pending_prompt))
        self.commands.setVisible(not filled)
        self.next_bar.setVisible(not filled and self.working.isHidden() and self.track.list.isHidden())

    def leave_picture(self):
        self.picture_focus=False
        self.picture_context.hide()
        self.update_guide()
        self.input.setFocus()

    def update_guide(self, *, choosing_title=False):
        root=self.host.t
        clip_count=len(self.family)
        step,self.command_list=next_steps.guide(
            self.host.t, picker=self.picker, picture=self.gallery.key,
            focus=self.picture_focus, siblings=not self.pictures_btn.isHidden(),
            cfg=self.host.cfg, choosing_title=choosing_title, clip_count=clip_count)
        self.command_list=list(self.command_list)+['查看记忆','查看任务','质量检查']
        if root and root['kind']=='clip':
            self.command_list.append('检查人设一致性')
        if (root and not root.get('clip_proposal') and not root.get('video') and not root.get('locked')
                and root['state'] not in c.ACTIVE
                and not (root.get('sample') and Path(root['sample']).is_file())
                and not (self.picker and self.picker.selected())
                and (resuming:=trail.resumable(self.host,root,self.family))):
            self.command_list.insert(0,'继续任务')
            step=next_steps.Guide(f'可继续制作 {resuming} 首',('继续任务','查看任务',step.commands[0]),
                                  '说「继续任务」，从已保存的进度接着做…')
        phase,tip,primary=next_steps.guidance(root,step)
        if self.family and step.commands[0]=='做已建项目歌切':
            step,phase,tip,primary=trail.family_guide(root,self.family,step)
            self.command_list=list(dict.fromkeys([*step.commands,*self.command_list]))
        self.current_guide=(step,phase,tip,primary)
        self.track.refresh(phase)
        self.history_link.setVisible(bool(root and root.get('render_history') and not root.get('locked')))
        self.stage_label.setText(step.stage)
        self.stage_label.setAccessibleName(f'第 {phase+1} 步，{next_steps.PHASES[phase]}，'+step.stage)
        self.step_tip.setText(tip)
        self.stage_label.setToolTip(step.stage)
        self.stage_label.setWordWrap(True)
        self.input.setPlaceholderText(step.placeholder)
        short={'勾选的歌名重新识别':'重新识曲','查看勾选的歌曲':'查看勾选','做已建项目歌切':'批量歌切',
               '换一个形式':'换个形式','查看歌切方案':'查看方案','封面换一种形式':'换封面',
               '换个视频形式':'换形式','查看候选标题':'选标题','查看历史成片':'历史版本'}
        for i,btn in enumerate(self.prompts):
            command=step.commands[i] if i<len(step.commands) else ''
            btn.setVisible(bool(command))
            btn.setText(short.get(command,command))
            btn.setProperty('command',command)
            if btn.property('primary')!=(i==primary):
                btn.setProperty('primary',i==primary)
                btn.style().unpolish(btn)
                btn.style().polish(btn)
            btn.setAccessibleName(('下一步，' if i==primary else '')+command)
            btn.setToolTip('展开该阶段的单曲清单' if command in ('查看制作','查看导出','查看投稿') else
                           '在对话中查看投稿资料' if command=='投稿资料' else
                           '打开歌词试听，从第一处待核对的唱句开始' if command=='微调歌词' else
                           '按当前方案制作小样，不会导出或上传' if command=='确认制作' else
                           '保留当前封面，换一种歌切形式供你确认' if command=='换一个形式' else
                           '查看本曲封面和方案' if command=='查看歌切方案' else
                           '仅处理本场已建单曲，跳过已有成片，点击填入后按 Enter 发送' if command=='做已建项目歌切' else
                           '在 B 站稿件管理查询，唯一匹配的已发布稿件会登记 BV，不会上传' if command=='查投稿状态' else
                           '点击立即上传一次并填稿，最后由你在 B 站发布' if command=='上传并填稿' else
                           '生成完整视频文件，仅保存到本机' if command=='导出正片' else
                           '保留原文件，只换前置，生成新小样供试听' if command=='换一段前置' else
                           command+('  ·  点击执行' if command in DIRECT else '  ·  点击填入，再点发送'))
        self.input.hints()
        self.compose_state()

    def walkthrough(self):
        self.update_guide()
        return next_steps.walkthrough(*self.current_guide,details=self.track.info,recording=bool(self.family),
                                      product=self.track.product,finished=self.track.finished)

    def progress_report(self):
        self.family=trail.children(self.host.t,self.host.tasks,self.host.cfg)
        self.update_guide()
        return trail.report(self.host.t,self.family,self.current_guide,self.picker.selected() if self.picker else ())

    def click_hint(self,item):
        if item and item.text()=='上传并填稿':
            self.input.clear()
            return self.submit('上传并填稿')
        self.input.fill(item)

    def follow_link(self,project,command):
        h=self.host
        if project!=self.project or project!=(h.t['id'] if h.t else ''):
            return
        if h.busy or h.action:
            QToolTip.showText(QCursor.pos(),'当前任务完成后再点这里。',self)
            return
        if command in ('查看制作','查看导出','查看投稿'):
            return self.track.inspect(next_steps.PHASES.index(command[2:]))
        if chat_report.opens(command):
            return self.submit(command)
        if self.input.toPlainText().strip() and not self.pending_prompt:
            QToolTip.showText(QCursor.pos(),'已保留正在编辑的内容。请先发送或清空输入框。',self.input)
            self.input.setFocus()
            return
        self.prefill(command)

    def fill_prompt(self, text):
        if self.host.busy:return
        if text in ('查看制作','查看导出','查看投稿'):
            return self.track.inspect(next_steps.PHASES.index(text[2:]))
        # Independent posting and review controls keep any unsent message intact.
        if self.input.toPlainText().strip() and text not in (
                '投稿资料','上传并填稿','确认制作','换一个形式','查看歌切方案','查看任务','更新方案'):
            return
        if text in DIRECT:
            return self.submit(text)
        self.prefill(text)

    def prefill(self,text):
        self.pending_prompt=text if text!='/' else ''
        self.send_hint.setText('请补全内容后再发送。' if text.endswith('：') else
                               '已填入指令，可修改。点「发送」或按回车执行。')
        self.input.setPlainText(text)
        self.input.moveCursor(self.input.textCursor().MoveOperation.End)
        self.input.setFocus()

    def model_menu(self):
        menu = self.planning_badge.menu()
        menu.clear()
        for i in range(self.host.deep.count()):
            model = self.host.deep.itemText(i)
            action = menu.addAction(model)
            action.setCheckable(True)
            action.setChecked(model == self.host.cfg['deep'])
            action.triggered.connect(lambda checked, name=model: self.select_model(name))
        menu.addSeparator()
        menu.addAction('模型与路径设置…',self.host.open_settings)

    def select_model(self, model):
        h = self.host
        if h.busy or model == h.cfg['deep']:
            return
        # Only persist the selected model, never unsaved fields or credentials.
        cfg = dict(h.cfg, deep=model)
        try:
            h.store.save('settings',cfg)
        except Exception as exc:
            h.warn(str(exc))
            return
        h.cfg = cfg
        h.deep.setCurrentText(model)
        self.planning_badge.setText(model)
        self.input.setFocus()

    def tool(self, text, icon, command):
        obj = button(text,lambda: self.submit(command),'plain')
        obj.setIcon(symbol(icon))
        return obj

    def previous_goals(self,text):
        history = self.goals.setdefault(self.project,[])
        previous = history[-3:]
        self.goals[self.project] = previous+[text[:400]]
        return previous

    def authorize_planning(self):
        from . import providers
        try:
            providers.key('deep')
        except (OSError,ValueError):
            self.cloud_allowed=False
            self.host.reply='复杂对话需要在「模型与路径设置」中配置 DeepSeek。现在可以直接说“自动歌切”“第二首重新识别歌名”或“帮助”。'
            return False
        if c.auto_services(self.host) and not self.planning_revoked:
            return True
        if not self.cloud_allowed:
            self.cloud_allowed=ask(self.host,'使用 DeepSeek 自主规划',
                '本次运行中，复杂请求会把当前消息、同项目最近 3 条规划请求、创作偏好、歌名、项目状态和工具摘要发给 DeepSeek，每个目标最多 6 次规划请求，可能计费。请勿输入密钥。\n\n'
                '常用操作在本机理解。云端规划不会自动上传。发送“停止云端规划”可撤回本次授权。继续？')
        if not self.cloud_allowed:
            self.host.reply='未发送给 DeepSeek。仍可直接说“自动歌切”或“第二首重新识别歌名”。'
        return self.cloud_allowed

    def change_artist(self, index):
        if index > 0 and self.artist.itemData(index) is None:
            self.submit('添加主播')
        elif index > 0:
            self.submit('主播：' + self.artist.itemText(index))
        else:
            self.refresh()

    def save_checks(self):
        if self.picker is not None and self.project:
            spans={self.picker.intervals[n-1] for n in self.picker.selected()}
            if spans!=self.history.checked(self.project):
                self.history.remember_checks(self.project,spans)

    def open_cut(self):
        if self.host.busy or self.host.action:return
        self.host.pause_preview()
        self.host.edit_cut()
        if not self.desk.single:self.append('assistant',self.host.reply)

    def close_cut(self):
        if self.host.busy:return
        self.host.pause_preview()
        self.cut_project=None
        self.refresh(rebuild=False)

    def refresh(self, rebuild=True):
        h = self.host
        self.save_checks()
        self.planning_badge.setText(h.cfg['deep'])
        self.fee_status.setVisible(c.auto_services(h))
        t = h.t
        key = t['id'] if t else ''
        if self.project != key:
            self.picture_focus=False
            self.drafts[self.project] = self.input.toPlainText()
            self.input.setPlainText(self.drafts.get(key,''))
            self.project = key
        self.family=trail.children(t,h.tasks,h.cfg)
        self.entries={r.key:r for r in self.family}
        if rebuild:
            self.projects()
        self.heading.setText(agent.project_name(t))
        self.heading.setToolTip(self.heading.text())
        self.tag.setVisible(bool(t))
        self.artist.setVisible(bool(t))
        self.artist.clear()
        self.artist.addItem('选择主播','')
        for k in h.performers:
            self.artist.addItem(performers.profile(h.cfg,k)['name'],k)
        self.artist.addItem('＋ 添加主播',None)
        if t:
            self.artist.setCurrentIndex(max(0,self.artist.findData(t['artist'])))
            self.artist.setEnabled(not t['locked'])
            self.tag.setText('录播' if t['kind']=='recording' else trail.song(t,h.cfg).label)
        if not t:
            title, intro = '从一场录播开始', '我会找出每首歌。你只需试听、勾选，再确认封面和视频形式。'
        elif t['kind']=='recording':
            title, intro = '从这场录播里选一首歌', agent.summary(t).splitlines()[0]
        elif t['kind']=='clip' and not t['video']:
            title, intro = '一起完成这首歌切', agent.span(t)+'    ·    '+t['video_mode']
        else:
            title, intro = '检查投稿进度' if t['locked'] else '准备发布这首歌切', agent.summary(t).splitlines()[-1]
        self.hello.setText(title)
        self.intro.setText(intro[:110])
        clear(self.stream)
        self.reading_section = False
        compact=bool(t and t['kind']=='recording')
        if key!=self.desk.project:
            self.remove_picker()
            self.desk.reset(key)
        can_cut=bool(t and t['kind']=='clip' and t['source'] and not t['locked'] and t['duration']>0)
        if not can_cut or self.cut_project!=key:self.cut_project=None
        cutting=bool(self.cut_project)
        self.cut_btn.setVisible(can_cut and not cutting)
        gallery=self.gallery.refresh(t)
        if cutting:
            self.gallery.hide()
            gallery=False
        if not gallery:self.picture_focus=False
        self.picture_context.setVisible(gallery and self.picture_focus)
        self.materials_btn.setVisible(bool(t and not compact))
        self.pictures_btn.setVisible(bool(compact and pictures.siblings(h)))
        if compact!=self.compact or gallery!=self.show_gallery or cutting!=self.desk.single:
            self.show_gallery=gallery
            self.compact=compact
            self.desk.set_single(cutting)
            self.desk.setVisible(compact or cutting)
            self.monitor.setVisible(compact or cutting)
            self.column.show()
            self.rail.show()
            self.shortcuts.setVisible(not (compact or gallery or cutting))
            self.hello.setWordWrap(True)
            self.commands.setText('/' if compact or gallery or cutting else '/  常用指令')
            self.fit_panels()
        if gallery or cutting:
            self.heading.setText('声帧助手')
            self.heading.setToolTip(agent.project_name(t))
            self.tag.hide()
        if compact:
            if not self.pictures_btn.isHidden():
                self.heading.setText('助手')
            else:
                self.heading.setText('声帧助手')
            self.tag.hide()
            self.hello.setText('从这场录播开始')
            self.intro.setText(agent.project_name(t))
        if cutting:
            self.remove_picker()
            self.desk.focus_clip()
            self.desk.sync_count()
        elif compact and t['candidates']:
            self.set_picker(self.picker.flags if self.picker else {},preserve=True)
        else:
            self.remove_picker()
            self.desk.stop_wave()
            self.desk.sync_count()
        # Older versions stored both table snapshots and transient dismissals
        # as messages. Keep the database intact and show the useful conversation.
        for role,body in self.history.recent(key):
            if role in ('picker','filtered'):
                continue
            if compact and role=='assistant' and c.re.fullmatch(r'已取消调整，第 [0-9]+ 首保持原样。',body):
                continue
            self.bubble(role,body)
        self.show_stream()

    def fit_panels(self):
        width=self.width() if self.width()>800 else self.host.width()
        side=min(265,max(212,round(width*.165)))
        assistant=max(315,round(width*.267))
        center=width-side-assistant
        desk=self.compact or self.desk.single
        self.split.setSizes([side,center if desk else 0,center if self.show_gallery else 0,
                             assistant if desk or self.show_gallery else width-side])

    def remove_picker(self):
        if self.picker:
            self.desk.slot.removeWidget(self.picker)
            self.picker.hide()
            self.picker.deleteLater()
            self.picker=None

    def set_picker(self,flags,preserve=False):
        old=self.picker
        h=self.host
        children=[(k,t.get('song'),t.get('original'),self.entries[t['id']].label if t['id'] in self.entries else '')
                  for k,t in h.existing().items()]
        revision=c.encode([h.t['candidates'],h.t.get('audio_notes'),children])
        if (preserve and old and old.parts is h.t['candidates'] and old.flags==flags
                and old.revision==revision):
            old.update_count()
            return
        current=old.songs.currentItem() if old else None
        span=old.intervals[old.songs.indexOfTopLevelItem(current)] if current else None
        offset=old.songs.verticalScrollBar().value() if old else 0
        saved=self.history.checked(self.project) if preserve else set()
        if preserve and old:
            saved={old.intervals[n-1] for n in old.selected()}
        self.remove_picker()
        p=SongPicker(self,flags)
        p.revision=revision
        self.desk.slot.addWidget(p)
        if span in p.intervals:
            p.songs.setCurrentItem(p.items[p.intervals.index(span)])
        p.restore_selection([n for n,x in enumerate(p.intervals,1) if x in saved])
        if not preserve:p.restore_selection(getattr(self.host,'retry_picks',()))
        self.picker=p
        p.fit_list()
        self.desk.filter_rows()
        if offset:
            p.songs.verticalScrollBar().setValue(offset)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self.picker:
            self.picker.fit_list()

    def show_stream(self):
        active = self.stream.count() > 0
        self.pages.setCurrentIndex(int(active))
        if active:
            QTimer.singleShot(0,self.bottom)

    def bottom(self):
        bar = self.scroll.verticalScrollBar()
        last=self.stream.itemAt(self.stream.count()-1) if self.stream.count() else None
        if last and last.widget() and last.widget().property('materials'):
            bar.setValue(max(0,last.widget().y()-8))
        else:
            bar.setValue(bar.maximum())

    def follow_bottom(self, minimum, maximum):
        bar = self.scroll.verticalScrollBar()
        if not self.reading_section and bar.value() >= self.last_maximum - 2:
            self.bottom()
        self.last_maximum = maximum

    def add_section(self, stack, title, detail):
        toggle = QPushButton("›   "+title)
        toggle.setCheckable(True)
        toggle.setAccessibleName(title)
        toggle.setCursor(Qt.PointingHandCursor)
        toggle.setObjectName("disclosure")
        content = ChatMessage(detail,False,self)
        content.hide()
        stack.addWidget(toggle)
        stack.addWidget(content)
        def reveal(opened):
            # Show the beginning of the expanded text instead of jumping to its end.
            self.reading_section = opened
            toggle.setText(("⌄   " if opened else "›   ")+title)
            content.setVisible(opened)
            if opened:
                QTimer.singleShot(0, toggle, focus_section)
        def focus_section():
            self.reading_section = False
            if toggle.isVisible() and toggle.isChecked():
                bar = self.scroll.verticalScrollBar()
                y = toggle.mapTo(self.scroll.widget(),toggle.rect().topLeft()).y()
                bar.setValue(max(bar.value(), y - 12))
        toggle.toggled.connect(reveal)

    def bubble(self, role, text):
        if role in ('picker','filtered'):
            if self.compact and self.host.t['candidates']:
                if getattr(self.host,'request_goal','') in ('全部候选','候选歌曲','查看全部候选') or role=='filtered':
                    self.desk.tabs[0].setChecked(True)
                    self.desk.search.clear()
                self.set_picker(json.loads(text) if role=='filtered' else {})
            return
        user = role == 'user'
        line = QWidget()
        layout = QHBoxLayout(line)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(12)
        if user:
            layout.addSpacing(18 if self.compact or self.show_gallery or self.desk.single else 94)
            layout.addStretch()
        else:
            layout.addWidget(brand(22 if self.compact or self.show_gallery or self.desk.single else 30),0,Qt.AlignTop)
        report = chat_report.Report(text) if user else chat_report.report(text)
        msg=ChatMessage(report.markdown,user,self)
        if report.sections:
            stack = QVBoxLayout()
            stack.setSpacing(5)
            stack.addWidget(msg)
            for title, detail in report.sections:
                self.add_section(stack,title,detail)
            layout.addLayout(stack)
        else:
            layout.addWidget(msg)
        if not user:
            layout.addSpacing(3 if self.compact or self.show_gallery or self.desk.single else 36)
            layout.setStretch(1,1)
        if not user and text.startswith(('## 投稿资料','## 下一步 · ')):
            line.setProperty('materials',True)
        self.stream.addWidget(line)

    def append(self, role, text):
        if role not in ('picker','filtered'):
            self.history.add(self.project,role,text)
        self.bubble(role,text)
        self.show_stream()

    def show_task(self):
        h=self.host
        b=h.project_batch
        self.queue.clear()
        self.queue.setVisible(bool(b))
        if b:
            current=b.current
            self.mission.setText(('本首结束后暂停' if b.paused else '批量歌切')+
                f'    完成 {len(b.completed)}  ·  待查 {len(b.pending)}  ·  跳过 {len(b.skipped)}')
            self.task_bar.setRange(0,b.total)
            self.task_bar.setValue(max(0,b.total-len(b.queue)-int(bool(current))))
            for mark,items in [('完成',b.completed),('待查',b.pending),('跳过',b.skipped)]:
                self.queue.addItems([mark+'   '+s for s in items])
            i=self.queue.count()
            if current:
                self.queue.addItem('制作   '+current['song']+'  ·  '+(b.styles.get(current['id']) or current['video_mode']))
            for t,_ in b.queue:
                self.queue.addItem('等待   '+t['song']+'  ·  '+(b.styles.get(t['id']) or '待规划'))
            self.queue.setFixedHeight(min(4,self.queue.count())*max(25,self.queue.sizeHintForRow(0))+6)
            if current:
                self.queue.setCurrentRow(i)
                self.queue.scrollToItem(self.queue.currentItem())
            example='、'.join('「'+t['song'][:18]+suffix+'」' for (t,_),suffix in zip(
                b.queue,('先别做','用多图 PV')))
            self.input.setPlaceholderText('可说「暂停任务」「查看任务」'+('，或说'+example if example else ''))
        else:
            self.task_bar.setRange(0,0)
            self.mission.setText('声帧 Agent   ·   '+(getattr(h,'request_goal','') or '正在执行任务')[:60])
            if h.plan_loop and h.plan_log:
                self.mission.setText('  ›  '.join(h.plan_log[-3:]))
        self.mission.setToolTip(self.mission.text())

    def running(self, busy):
        if busy and self.compact and self.column.isHidden():
            self.column.show()
            self.fit_panels()
        self.desk.setEnabled(not busy)
        self.gallery.songs.setEnabled(not busy)
        self.gallery.edit.setEnabled(not busy)
        for w in (self.top,self.rail,self.hints,self.commands,self.planning_badge):
            w.setEnabled(not busy)
        self.composer.setEnabled(not busy or bool(self.host.project_batch))
        if busy:
            self.show_task()
        self.working.setVisible(busy)
        self.track.running(busy)
        self.compose_state()
        self.stop.setVisible(not self.host.cancel_btn.isHidden())
        self.stop.setEnabled(self.host.cancel_btn.isEnabled())
        if not busy:
            self.input.setFocus()

    def send(self):
        text = self.input.toPlainText().strip()
        if self.pending_prompt and text==self.pending_prompt and text.endswith('：'):
            self.input.setFocus()
            return
        if text and self.host.busy and self.host.project_batch:
            self.input.clear()
            agenda.steer(self.host,text)
            return
        if text.startswith(('/', '／')) and not self.hints.isHidden():
            self.input.fill(self.hints.currentItem())
            return
        if text and not self.host.busy:
            self.input.clear()
            text=text.removeprefix('/').removeprefix('／').strip() or '帮助'
            self.submit(text)

    def submit(self, text):
        if self.host.busy:
            if self.host.project_batch:
                agenda.steer(self.host,text)
            return
        if text == '指定切点':
            self.input.setPlaceholderText('例如，剪 01:20 到 04:30《歌名》并导出')
            self.input.setFocus()
            if not self.input.toPlainText():
                self.input.insertPlainText('剪 ')
            return
        self.stop_manage()
        self.host.request(text)
