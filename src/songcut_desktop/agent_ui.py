"""Agent 的项目导航、消息流和输入框。"""
from PySide6.QtCore import Qt, Signal, QTimer, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QLinearGradient
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QFrame, QSizePolicy, QPushButton,
    QPlainTextEdit, QComboBox, QTreeWidgetItem, QLabel, QScrollArea, QStackedWidget,
    QListWidget, QProgressBar, QGraphicsDropShadowEffect, QTreeWidget, QHeaderView, QMenu,
)

import json
from . import agent
from .projects import ProjectsMixin
from . import updates, __version__
from . import audio_review
from . import recognition
from . import cut_review
from . import planning
from . import core as c
from . import performers
from .design import ProjectHeading, button, symbol, logo, row, divider, ask


STYLE = """
QFrame#chat, QWidget#messages, QStackedWidget, QScrollArea {background:#fdfdff;}
QFrame#rail {background:#171b30;}
QFrame#top {background:white;border-bottom:1px solid #ececf4;}
QFrame#composer {background:white;border:1px solid #d9dcea;border-radius:20px;}
QLineEdit#search {background:#232840;border:1px solid #343b56;color:#eff1ff;padding:8px 12px;border-radius:9px;}
QLineEdit#search:focus {border-color:#8873e5;}
QLabel#railTitle {color:white;font-size:20px;font-weight:bold;}
QLabel#agent {color:#b5a3ff;font-size:15px;font-weight:bold;}
QLabel#sub {font-size:13px;color:#787f98;}
QLabel#tag {font-size:12px;color:#107b69;background:#e6f8f2;border-radius:9px;padding:4px 9px;}
QLabel#title {font-size:18px;}
QLabel#hello {font-size:27px;font-weight:700;color:#202440;}
QLabel#intro {font-size:15px;color:#69708b;}
QLabel#cardTitle {font-size:15px;color:#252947;font-weight:600;}
QLabel#user {background:#edeaff;border-radius:15px;padding:12px 16px;font-size:15px;color:#30295b;}
QLabel#answer {font-size:15px;padding:4px 2px;color:#272c44;}
QPlainTextEdit#message, QPlainTextEdit#message:focus {border:0;background:white;font-size:16px;padding:1px;}
QPushButton#new {background:#7655ea;border:none;color:white;font-size:15px;font-weight:600;border-radius:10px;padding:11px;}
QPushButton#new:hover, QPushButton#send:hover {background:#8769f4;}
QPushButton#plain {background:transparent;color:#d4d9ed;text-align:left;border:none;padding:7px 8px;}
QPushButton#plain:hover {background:#303650;}
QPushButton#planner, QPushButton#prompt, QPushButton#commands {
    background:#f2efff;color:#5941ba;border:1px solid #e8e3fc;border-radius:10px;
    padding:6px 11px;font-size:13px;font-weight:600;
}
QPushButton#planner {padding-right:24px;}
QPushButton#planner::menu-indicator {subcontrol-position:right center;right:8px;}
QPushButton#prompt, QPushButton#commands {background:white;color:#535a76;border-color:#dee0ef;}
QPushButton#planner:hover, QPushButton#prompt:hover, QPushButton#commands:hover {
    background:#ebe6ff;border-color:#b5a8ec;color:#5139b4;
}
QMenu {background:white;border:1px solid #dcdeec;padding:5px;}
QMenu::item {padding:7px 18px 7px 28px;border-radius:6px;}
QMenu::item:selected {background:#f0edff;color:#5139b4;}
QListWidget#hints {border:1px solid #e1def6;border-radius:12px;background:white;padding:5px;outline:0;}
QListWidget#hints::item {padding:6px 10px;border-radius:7px;color:#49446a;}
QListWidget#hints::item:selected {color:#5537bf;background:#f1eeff;}
QPushButton#send {background:#6946df;border:0;border-radius:18px;color:white;font-weight:600;font-size:21px;padding:0;}
QPushButton#send:disabled {background:#e6e6f1;color:#9092ab;}
QComboBox {background:#f6f6fb;border:0;font-size:13px;padding:7px 23px 7px 11px;color:#535a76;}
QComboBox:hover {background:#efecff;}
QTreeWidget#tasks::item {padding:10px 2px;}
QPushButton#more, QPushButton#railAction {border:none;background:transparent;color:#b7badd;padding:4px 7px;border-radius:6px;font-size:13px;}
QPushButton#more {padding:0;font-size:12px;}
QPushButton#railAction:hover,QPushButton#more:hover {background:#3a405f;color:white;}
QPushButton#trashAction {background:#533346;color:#ffbdc8;padding:6px 12px;border:0;border-radius:7px;}
QPushButton#trashAction:disabled {background:#272c44;color:#888da4;}
QPushButton#trashAction:hover {background:#753d51;}
QTreeWidget#tasks::indicator {width:15px;height:15px;border:1px solid #848cab;border-radius:4px;}
QTreeWidget#tasks::indicator:checked {background:#ae96ff;border-color:#ae96ff;image:none;}
QTreeWidget#tasks::indicator:disabled {border-color:#40455c;}
QTreeWidget#tasks::item:selected {background:#393660;}
QFrame#songPicker {background:white;border:1px solid #dadcec;border-radius:14px;}
QFrame#songReview {background:#f6f7fc;border:1px solid #e6e8f3;border-radius:10px;}
QLabel#songNumber {background:#e9e5ff;color:#5943bd;border-radius:6px;padding:3px 7px;font-size:13px;font-weight:600;}
QLabel#songName {color:#262b47;font-size:14px;font-weight:600;}
QLabel#reviewAlert {color:#954413;font-size:13px;font-weight:600;}
QLabel#reviewLabel {color:#646d88;font-size:13px;font-weight:600;}
QLabel#reviewText {color:#353d58;font-size:13px;}
QLabel#cedDetail {color:#495470;font-size:12px;}
QLabel#reviewCue {color:#5943bd;font-size:13px;font-weight:600;}
QLabel#localCue {color:#186c67;font-size:13px;font-weight:600;}
QTreeWidget#songs {background:white;border:0;outline:none;font-size:13px;}
QTreeWidget#songs::item {height:36px;border-bottom:1px solid #f0f1f7;}
QTreeWidget#songs::item:selected {color:#4935ad;background:#f1eeff;}
QTreeWidget#songs::item:hover {background:#f6f5ff;}
QTreeWidget#songs QHeaderView::section {background:#f5f5fa;border:none;padding:6px 3px;font-size:12px;}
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
        for pos, shade in [(0, '#dbd5ff'), (.38, '#8056ef'), (.58, '#643de1'), (1, '#82d8cd')]:
            gradient.setColorAt(pos, QColor(shade))
        p.setPen(QPen(gradient, 5.4, Qt.SolidLine, Qt.RoundCap))
        for i, height in enumerate([2,5,12,21,12,4,16,32,50,28,14,38,64,48,23,9,28,40,26,8,4,13,7,2]):
            x = 8 + 8*i
            p.drawLine(QPointF(x, 39-height/2), QPointF(x, 39+height/2))
        p.end()


def suggestions(t):
    general=['导入录播','导入成品','主播管理','设置','帮助','停止云端规划']
    if not t:
        return general
    if t['kind']=='recording':
        actions=['自动歌切','候选歌曲','试听第1首','调整第1首','第1首开头提前2秒','查看疑点',
                 '勾选的歌名重新识别','查看勾选的歌曲','合并勾选片段','重查这首','勾选推荐','清空勾选','建立项目','选1、3建项目',
                 '全部候选','复核待定歌名','撤销调整','撤销合并',
                 '本地分段','精修分段','智能精修','自动选曲','录播选曲']
        if t.get('audio_notes'):
            actions.append('查看复听结果')
    elif t['locked']:
        actions=['项目进度','投稿核验','核验原页','原页续填','登记BV','播放成片']
    else:
        actions=['标题与封面','生成标题','选择封面','生成封面','换个封面','查看封面','创作声明',
                 '选择成片','播放成片','投稿资料','投稿预检','投稿核验','另存投稿包','继续制作','发布视频']
        if t['kind']=='clip':
            actions=['自动歌切','自主制作歌切','切点与正片','成片设置','核对歌词时间轴','一键对歌词','处理插话',
                     '查看歌切方案','规划歌切形式','查看分镜','补画分镜','生成背景','自动判断精彩前置',
                     '调整精彩前置','关闭精彩前置','制作小样','播放小样','导出正片','返回录播']+actions
    return actions+['打开目录','项目进度']+general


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
        if not text.startswith('/'):
            menu.hide()
            return
        term=text[1:].strip().casefold()
        menu.addItems([s for s in dict.fromkeys(suggestions(self.chat.host.t)) if term in s.casefold()])
        menu.setVisible(bool(menu.count()))
        menu.setFixedHeight(14+min(4,menu.count())*31)
        menu.setCurrentRow(0)

    def fill(self,item):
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


class SongTree(QTreeWidget):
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
        self.rows['recognition'][1].setToolTip('\n'.join(f"{c.clock(v['at'])}  {v['status']}" for v in log))
        self.set_row('cut','切点调整',cut_review.detail(part))


class SongPicker(QFrame):
    """Only the latest candidate reply is interactive. Numbers always refer to the source order."""
    def __init__(self, chat, flags=None):
        super().__init__()
        self.setObjectName('songPicker')
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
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
        layout.setContentsMargins(15,10,15,10)
        layout.setSpacing(7)
        count = len(self.priority)
        title = '复听推荐' if self.flags.get('clean_only') else '待核对' if self.flags.get('attention_only') else '候选歌曲'
        self.selection_count=caption('')
        layout.addLayout(row(caption(f'{title}   {len(visible)}','cardTitle'),
                             caption(f'{count} 首优先试听' if count else '按录播原编号排列'),1,self.selection_count))
        self.songs = tree = SongTree()
        tree.setObjectName('songs')
        tree.setRootIsDecorated(False)
        tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        tree.setHeaderLabels(['编号','歌名 / 原唱','录播时间','初筛','核对'])
        tree.header().setStretchLastSection(False)
        for i,width in [(0,64),(2,191),(3,81),(4,85)]:
            tree.header().setSectionResizeMode(i,QHeaderView.Fixed)
            tree.setColumnWidth(i,width)
        tree.header().setSectionResizeMode(1,QHeaderView.Stretch)
        self.fit_list()
        self.items = []
        for n,part in enumerate(self.parts,1):
            child = existing.get(c.interval(part))
            source = child or part
            name = source['song'] or '待识曲'
            if source.get('original'):
                name += '  /  '+source['original']
            verdict = '已建项目' if child else part.get('verdict','待试听')
            note, issues = self.notes[n-1], self.issues[n-1]
            label = '有疑点' if issues else ('推荐' if note else '待试听')
            item = QTreeWidgetItem(tree,[f'{n:02}',name,agent.span(part),verdict,label])
            item.setForeground(4,QColor({'有疑点':'#a45b42','推荐':'#047d66'}.get(label,'#67708c')))
            item.setHidden(n not in visible)
            if not child and n in visible:
                item.setCheckState(0,Qt.Unchecked)
            item.setForeground(3,QColor({'优先试听':'#047d66','不选':'#a45b42'}.get(verdict,'#67708c')))
            self.items.append(item)
        layout.addWidget(tree)
        self.review = SongReview()
        self.review.setVisible(bool(visible))
        layout.addWidget(self.review)
        self.status = SongReview.wrapped('reviewText')
        self.status.hide()
        layout.addWidget(self.status)
        if visible:
            hint = caption('双击调整歌名和切点  ·  勾选后可说“重查勾选的歌名”或“建立项目”')
            hint.setWordWrap(True)
            layout.addWidget(hint)
        tree.currentItemChanged.connect(self.focus_song)
        tree.itemChanged.connect(self.update_count)
        tree.itemDoubleClicked.connect(self.adjust)
        if visible:
            tree.setCurrentItem(self.items[min(visible)-1])
        else:
            self.show_status('没有符合筛选条件的片段。')
        self.update_count()

    def fit_list(self):
        rows = 4 if self.chat.height()<700 else 5
        self.songs.setFixedHeight(36+min(rows,len(self.visible_numbers))*37)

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
        self.host.request('',approved=('adjust_candidate',n))

    def update_count(self):
        numbers=self.selected()
        self.selection_count.setText(f'已选 {len(numbers)} 首' if numbers else '可多选')
        self.selection_count.setToolTip('已勾选原编号 '+ '、'.join(map(str,numbers)) if numbers else '点编号旁的方框勾选，多选时保留原编号。')
        if numbers:
            self.chat.input.setPlaceholderText(f'已勾选 {len(numbers)} 首，可说“勾选的歌名重新识别”或“建立项目”…')
        else:
            self.chat.input.setPlaceholderText('试试“试听第2首”“第二首重新识别歌名”或“查看疑点”…')

    def focus_song(self, item, previous):
        if not item:
            return
        if previous and not getattr(self.host,"restoring_picks",False):
            self.host.pause_preview()
        index = self.songs.indexOfTopLevelItem(item)
        self.show_status('')
        self.review.show_song(item,self.parts[index],self.notes[index],self.issues[index])


class Chat(ProjectsMixin, QFrame):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.history = agent.History(host.store)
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
        self.rail.setFixedWidth(282)
        layout.addWidget(self.rail)
        side = QVBoxLayout(self.rail)
        side.setContentsMargins(16, 22, 16, 16)
        side.setSpacing(7)
        side.addLayout(row(brand(36), caption('声帧','railTitle'), caption('Agent','agent'), 1))
        side.addSpacing(14)
        self.new_btn = new = button('＋   新建项目', lambda: self.submit('导入录播'), 'new')
        new.setToolTip('选择录播文件，新建一个项目')
        side.addWidget(new)
        self.requests = button('MCP 待确认',lambda:host.mcp.review(),'new')
        self.requests.hide()
        self.requests.setToolTip('按收到的顺序核对外部 Agent 提出的操作')
        side.addWidget(self.requests)
        self.import_btn = self.tool('导入已有成品','folder','导入成品')
        side.addWidget(self.import_btn)
        self.build_projects(side)
        side.addWidget(divider(True))
        side.addWidget(self.tool('主播管理','mic','主播管理'))
        side.addWidget(self.tool('模型与路径设置','settings','设置'))
        update = button('检查更新  ·  v'+__version__, lambda: updates.request(host), 'plain')
        update.setIcon(symbol('window'))
        side.addWidget(update)
        main = QVBoxLayout()
        main.setSpacing(0)
        layout.addLayout(main, 1)
        top = QFrame()
        self.top = top
        top.setObjectName('top')
        header = QHBoxLayout(top)
        header.setContentsMargins(28, 16, 26, 16)
        self.heading = ProjectHeading()
        self.tag = caption('', 'tag')
        self.artist = QComboBox()
        self.artist.setFixedWidth(140)
        self.artist.activated.connect(self.change_artist)
        for w in (self.heading,self.tag):
            header.addWidget(w)
        header.addStretch()
        header.addWidget(self.artist)
        main.addWidget(top)
        center = QHBoxLayout()
        center.setContentsMargins(32, 0, 32, 0)
        main.addLayout(center, 1)
        self.column = column = QWidget()
        column.setMaximumWidth(850)
        center.addWidget(column)
        body = QVBoxLayout(column)
        body.setContentsMargins(0,0,0,16)
        body.setSpacing(12)
        self.pages = QStackedWidget()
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
        self.prompts = []
        actions = QHBoxLayout()
        actions.addStretch()
        for _ in range(3):
            prompt = QPushButton()
            prompt.setObjectName('prompt')
            prompt.setCursor(Qt.PointingHandCursor)
            prompt.clicked.connect(lambda checked=False, btn=prompt: self.fill_prompt(btn.text()))
            self.prompts.append(prompt)
            actions.addWidget(prompt)
        actions.addStretch()
        hero.addSpacing(6)
        hero.addLayout(actions)
        hero.addStretch(5)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        messages = QWidget()
        messages.setObjectName('messages')
        self.stream = QVBoxLayout(messages)
        self.stream.setContentsMargins(0,26,12,16)
        self.stream.setSpacing(22)
        self.stream.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(messages)
        self.scroll.verticalScrollBar().rangeChanged.connect(self.follow_bottom)
        self.last_maximum = 0
        self.pages.addWidget(self.scroll)
        self.working = QWidget()
        work = QVBoxLayout(self.working)
        work.setContentsMargins(0,0,0,0)
        self.progress = caption('')
        self.progress.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.stop = button('停止任务',host.cancel_work,'danger')
        work.addLayout(row((self.progress,1),self.stop))
        bar = QProgressBar()
        bar.setRange(0,0)
        work.addWidget(bar)
        self.working.hide()
        body.addWidget(self.working)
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
        shadow.setColor(QColor(45,36,97,20))
        shadow.setOffset(0,4)
        self.composer.setGraphicsEffect(shadow)
        box = QVBoxLayout(self.composer)
        box.setContentsMargins(17,13,15,13)
        self.input = Input(self)
        self.hints.itemClicked.connect(self.input.fill)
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
        self.send_btn = button('↑', self.send, 'send')
        self.send_btn.setAccessibleName('发送')
        self.send_btn.setToolTip('发送 (Enter)')
        self.send_btn.setFixedSize(36,36)
        self.input.textChanged.connect(self.compose_state)
        self.compose_state()
        self.fee_status=caption('付费免确认','sub')
        self.fee_status.setToolTip('已允许按需自动调用付费服务。发送“恢复逐次确认”即可关闭。')
        box.addLayout(row(self.planning_badge,self.commands,self.fee_status,1,
                          caption('Enter 发送   ·   Shift + Enter 换行','sub'),self.send_btn))
        body.addWidget(self.composer)

    def compose_state(self):
        filled = bool(self.input.toPlainText().strip())
        self.send_btn.setEnabled(filled)
        self.commands.setVisible(not filled)
        for prompt in self.prompts:
            prompt.setEnabled(not filled)

    def fill_prompt(self, text):
        if not self.host.busy and not self.input.toPlainText().strip():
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
        menu.addAction('模型与路径设置…',lambda:self.host.editor(3))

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
                '本次运行中，复杂请求会把当前消息、同项目最近 3 条发给规划模型的请求、项目状态和工具摘要发给 DeepSeek，每个目标最多 6 次规划请求，可能计费。请勿输入密钥。\n\n'
                '常用操作在本机理解。导出和上传另行确认。发送“停止云端规划”可撤回本次授权。继续？')
        if not self.cloud_allowed:
            self.host.reply='未发送给 DeepSeek。仍可直接说“自动歌切”或“第二首重新识别歌名”。'
        return self.cloud_allowed

    def change_artist(self, index):
        if index > 0 and self.artist.itemData(index) is None:
            self.submit('主播管理')
        elif index > 0:
            self.submit('主播：' + self.artist.itemText(index))
        else:
            self.refresh()

    def save_checks(self):
        if self.picker is not None and self.project:
            spans={self.picker.intervals[n-1] for n in self.picker.selected()}
            if spans!=self.history.checked(self.project):
                self.history.remember_checks(self.project,spans)

    def refresh(self, rebuild=True):
        h = self.host
        self.save_checks()
        self.planning_badge.setText(h.cfg['deep'])
        self.fee_status.setVisible(c.auto_services(h))
        t = h.t
        key = t['id'] if t else ''
        if self.project != key:
            self.drafts[self.project] = self.input.toPlainText()
            self.input.setPlainText(self.drafts.get(key,''))
            self.project = key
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
            self.tag.setText('录播' if t['kind']=='recording' else t['state'])
        if not t:
            title, intro = '今天想剪哪首歌？', '导入录播后可以挑歌和调整切点，也可以直接导入成品准备投稿。'
            placeholder = '输入“导入录播”开始，或问我能做什么…'
        elif t['kind']=='recording':
            title, intro = '从这场录播里选一首歌', agent.summary(t).splitlines()[0]
            placeholder = '试试“自动歌切”，分段、补查歌名，再由你选歌…'
        elif t['kind']=='clip' and not t['video']:
            title, intro = '一起完成这首歌切', agent.span(t)+'    ·    '+t['video_mode']
            placeholder = '试试“自主制作歌切”，也可以单独说“核对歌词时间轴”或“换个封面”…'
        else:
            title, intro = '检查投稿进度' if t['locked'] else '准备发布这首歌切', agent.summary(t).splitlines()[-1]
            placeholder = '输入“项目进度”查看当前状态…' if t['locked'] else '试试“生成标题”“投稿预检”或“发布视频”…'
        if not t:
            prompts = ('导入录播','导入成品','帮助')
        elif t['kind']=='recording':
            prompts = ('自动歌切','本地分段','自动选曲')
            if t['candidates']:
                prompts = ('候选歌曲','查看疑点','试听第1首')
                placeholder='说“候选歌曲”查看列表，或“调整第2首”…'
        elif t['locked']:
            prompts = ('项目进度','投稿核验','播放成片')
        elif t['kind']=='clip' and not t['video']:
            prompts = ('自主制作歌切','切点与正片','核对歌词时间轴')
        else:
            prompts = ('播放成片','标题与封面','投稿预检')
        for prompt, text in zip(self.prompts,prompts):
            prompt.setText(text)
            prompt.setToolTip('填入输入框，按 Enter 发送')
        self.input.setPlaceholderText(placeholder)
        self.input.hints()
        self.hello.setText(title)
        self.intro.setText(intro[:110])
        clear(self.stream)
        self.picker = None
        recent = self.history.recent(key)
        for i,(role, body) in enumerate(recent):
            if role in ('picker','filtered') and i<len(recent)-1:
                self.bubble('assistant','已列出候选歌曲。回复“候选歌曲”可重新查看。')
            else:
                self.bubble(role,body)
        saved=self.history.checked(key)
        if saved and t and t['kind']=='recording' and not h.action:
            if not self.picker and any(c.interval(p) in saved for p in t['candidates']):
                self.bubble('picker','')
            if self.picker:
                self.picker.restore_selection([n for n,p in enumerate(self.picker.parts,1) if c.interval(p) in saved])
        self.show_stream()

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
        bar.setValue(bar.maximum())

    def follow_bottom(self, minimum, maximum):
        bar = self.scroll.verticalScrollBar()
        if bar.value() >= self.last_maximum - 2:
            self.bottom()
        self.last_maximum = maximum

    def bubble(self, role, text):
        if role in ('picker','filtered') and self.host.t and self.host.t['candidates']:
            if self.picker:
                self.stream.removeWidget(self.picker)
                self.picker.hide()
                self.picker.deleteLater()
            self.picker = SongPicker(self, json.loads(text) if role=='filtered' else None)
            self.stream.addWidget(self.picker)
            return
        if role=='filtered':
            text = '候选已变化，请重新筛选。'
        user = role == 'user'
        line = QWidget()
        layout = QHBoxLayout(line)
        layout.setContentsMargins(0,0,0,0)
        layout.setSpacing(12)
        if user:
            layout.addSpacing(94)
            layout.addStretch()
        else:
            layout.addWidget(brand(30),0,Qt.AlignTop)
        msg = caption(text,'user' if user else 'answer')
        msg.setWordWrap(True)
        msg.setTextInteractionFlags(Qt.TextSelectableByMouse)
        msg.setMinimumWidth(0)
        layout.addWidget(msg)
        if not user:
            layout.addSpacing(36)
            layout.setStretch(1,1)
        self.stream.addWidget(line)

    def append(self, role, text):
        self.history.add(self.project,role,text)
        self.bubble(role,text)
        self.show_stream()

    def running(self, busy):
        if self.picker:
            self.picker.setEnabled(not busy)
        for w in (self.top,self.rail,self.composer,self.hints):
            w.setEnabled(not busy)
        self.working.setVisible(busy)
        self.stop.setVisible(not self.host.cancel_btn.isHidden())
        self.stop.setEnabled(self.host.cancel_btn.isEnabled())
        if not busy:
            self.input.setFocus()

    def send(self):
        text = self.input.toPlainText().strip()
        if text.startswith('/') and not self.hints.isHidden():
            self.input.fill(self.hints.currentItem())
            return
        if text and not self.host.busy:
            self.input.clear()
            text=text.removeprefix('/').strip() or '帮助'
            self.submit(text)

    def submit(self, text):
        if self.host.busy:
            return
        if text == '指定切点':
            self.input.setPlaceholderText('例如，剪 01:20 到 04:30《歌名》并导出')
            self.input.setFocus()
            if not self.input.toPlainText():
                self.input.insertPlainText('剪 ')
            return
        self.stop_manage()
        self.host.request(text)
