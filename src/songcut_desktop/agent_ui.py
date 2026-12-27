"""Agent 的项目导航、消息流和输入框。"""
from PySide6.QtCore import Qt, Signal, QSize, QTimer, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QLinearGradient
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QFrame, QSizePolicy, QLineEdit,
    QPlainTextEdit, QComboBox, QTreeWidgetItem, QLabel, QScrollArea, QStackedWidget,
    QPushButton, QMenu, QProgressBar, QGraphicsDropShadowEffect, QTreeWidget, QHeaderView,
)

import json
from . import agent
from . import updates, __version__
from . import audio_review
from . import cut_review
from . import selection
from . import planning
from . import core as c
from . import performers
from .design import ProjectHeading, ProjectTree, button, symbol, logo, row, divider, ask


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
QPushButton#switch {border:1px solid #e1deee;color:#5640b5;background:#faf9ff;padding:7px 13px;}
QPushButton#chipAction {border:1px solid #e1e3ed;border-radius:13px;color:#4d5673;background:white;padding:6px 13px;font-size:13px;}
QPushButton#choice {border:1px solid #e2e4ef;border-radius:15px;background:white;padding:0;}
QPushButton#choice:hover, QPushButton#chipAction:hover,QPushButton#switch:hover {background:#f5f3ff;border-color:#a595f0;color:#563bd1;}
QPushButton#attach,QPushButton#edit {background:#f4f4fa;border:none;padding:5px;color:#545b78;border-radius:9px;}
QPushButton#attach:hover,QPushButton#edit:hover {background:#ebe7ff;}
QPushButton#send {background:#6946df;border:0;border-radius:18px;color:white;font-weight:600;font-size:21px;padding:0;}
QComboBox {background:#f6f6fb;border:0;font-size:13px;padding:7px 23px 7px 11px;color:#535a76;}
QComboBox:hover {background:#efecff;}
QTreeWidget#tasks::item {padding:9px 2px;}
QTreeWidget#tasks::item:selected {background:#393660;}
QFrame#songPicker {background:white;border:1px solid #dadcec;border-radius:14px;}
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


class Input(QPlainTextEdit):
    submitted = Signal()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not event.modifiers() & Qt.ShiftModifier:
            self.submitted.emit()
        else:
            super().keyPressEvent(event)


def choices(t):
    if not t:
        return [('导入录播','record','从直播录像里选歌'), ('导入成品','folder','继续准备 B 站投稿'),
                ('帮助','window','查看常用说法')], ['主播管理','设置']
    if t['kind'] == 'recording':
        items = [('自动歌切','song','分段、补查歌名，等你选歌'), ('指定切点','cut','按时间截取一首歌'),
                 ('制作并投稿','export','从选歌到上传填稿')]
        quick = ['自动歌切','本地分段','智能精修','候选歌曲']
        if t['candidates']:
            quick.insert(2,'复核待定歌名')
        return items, quick
    if t['locked']:
        if t['bv'] or t['state'] in c.ACTIVE:
            return [('项目进度','record','查看最新状态'), ('播放成片','play','复核本地视频'),
                    ('投稿核验','check','查看投稿信息')], ['项目进度','投稿核验']
        return [('核验原页','check','检查稿件填写情况'), ('原页续填','pen','继续处理原稿件'),
                ('登记BV','window','手动发布后登记')], ['核验原页','原页续填','登记BV']
    if t['kind'] == 'clip' and not t['video']:
        if t.get('sample'):
            return [('播放小样','play','核对声音与精彩前置'), ('导出正片','export','确认后制作成片'),
                    ('继续制作','record','导出并准备投稿资料')], [
                        '播放小样','查看封面' if t['cover'] else '自动歌切','导出正片','继续制作','换个封面']
        steps = ['查看分镜','补画分镜'] if t.get('boards',{}).get(t['video_mode']) else ['规划歌切形式']
        return [('制作小样','play','先试听一小段'), ('导出正片','export','使用当前制作设置'),
                ('原画导出','cut','保留录播画面')], ['自动歌切','处理插话',*steps,'核对歌词时间轴','换个封面']
    return [('投稿资料','pen','核对标题与封面'), ('投稿预检','check','检查文件和音轨'),
            ('发布视频','export','确认后上传并填稿')], ['播放成片','生成标题','换个封面','投稿预检','发布视频']


def clear(layout):
    while layout.count():
        item = layout.takeAt(0)
        if item.widget():
            item.widget().hide()
            item.widget().deleteLater()


class SongPicker(QFrame):
    """Only the latest candidate reply is interactive. Numbers always refer to the source order."""
    def __init__(self, chat, flags=None):
        super().__init__()
        self.setObjectName('songPicker')
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.host = h = chat.host
        self.parts = h.t['candidates']
        existing = h.existing()
        self.flags = flags or {}
        self.visible_numbers = visible = set(planning.matching(h.t, existing, self.flags))
        self.notes = [audio_review.note_for(h.t, p) for p in self.parts]
        self.issues = [audio_review.concerns(p, note) for p,note in zip(self.parts,self.notes)]
        self.priority = {n for n,s in enumerate(self.parts,1) if n in visible and c.interval(s) not in existing
                         and (not self.issues[n-1] if self.notes[n-1] else s.get('verdict')=='优先试听')}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15,12,15,12)
        layout.setSpacing(9)
        count = len(self.priority)
        self.recommended = button('勾选推荐',lambda:self.mark(True),'chipAction')
        title = '复听推荐' if self.flags.get('clean_only') else '待核对' if self.flags.get('attention_only') else '候选歌曲'
        layout.addLayout(row(caption(f'{title}   {len(visible)}','cardTitle'),
                             caption(f'优先试听 {count} 首' if count else '请试听确认'),1,
                             self.recommended,button('清空',lambda:self.mark(False),'chipAction')))
        self.songs = tree = QTreeWidget()
        tree.setObjectName('songs')
        tree.setRootIsDecorated(False)
        tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        tree.setHeaderLabels(['编号','歌名 / 原唱','录播时间','初筛','复听'])
        tree.header().setStretchLastSection(False)
        for i,width in [(0,64),(2,191),(3,81),(4,85)]:
            tree.header().setSectionResizeMode(i,QHeaderView.Fixed)
            tree.setColumnWidth(i,width)
        tree.header().setSectionResizeMode(1,QHeaderView.Stretch)
        tree.setFixedHeight(36+min(5,len(visible))*37)
        self.items = []
        for n,part in enumerate(self.parts,1):
            child = existing.get(c.interval(part))
            source = child or part
            name = source['song'] or '待识曲'
            if source.get('original'):
                name += '  /  '+source['original']
            verdict = '已建项目' if child else part.get('verdict','待试听')
            note, issues = self.notes[n-1], self.issues[n-1]
            label = ('有疑点' if issues else '推荐') if note else '未复听'
            item = QTreeWidgetItem(tree,[f'{n:02}',name,agent.span(part),verdict,label])
            tip = ([audio_review.describe(note)] if note else []) + issues
            item.setToolTip(4,' · '.join(tip))
            item.setForeground(4,QColor({'有疑点':'#a45b42','推荐':'#047d66'}.get(label,'#67708c')))
            item.setHidden(n not in visible)
            item.setToolTip(1,name+'\n'+part.get('recognition',''))
            item.setToolTip(3,'\n'.join(filter(None,(cut_review.detail(part),selection.ced_detail(part),part.get('reason','')))))
            if not child and n in visible:
                item.setCheckState(0,Qt.Unchecked)
            item.setForeground(3,QColor({'优先试听':'#047d66','不选':'#a45b42'}.get(verdict,'#67708c')))
            self.items.append(item)
        layout.addWidget(tree)
        self.reason = caption('')
        self.reason.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        layout.addWidget(self.reason)
        self.analyze = button('AI 复听',lambda:chat.submit('AI 复听'),'chipAction')
        self.analyze.setToolTip('复听勾选项，未勾选时处理可见候选。跳过已建、已复听的片段。发送音频前确认。')
        configured = audio_review.available(h.cfg)
        self.analyze.setEnabled(bool(visible) and configured)
        if not configured:
            self.analyze.setToolTip('未配置千问，已跳过联网复听。仍可用本地 CED 精修分段。')
        self.issue_view = button('查看疑点',lambda:chat.submit('查看疑点'),'chipAction')
        layout.addLayout(row(self.analyze,self.issue_view,
                             button('合并勾选片段',lambda:chat.submit('合并勾选片段'),'chipAction'),
                             button('复听推荐',lambda:chat.submit('复听推荐'),'chipAction'),
                             button('全部候选',lambda:chat.submit('候选歌曲'),'chipAction'),1))
        self.listen = button('试听 10 秒',self.preview,'audition',icon='play')
        self.create = button('建立项目',lambda:chat.submit('选'+ '、'.join(map(str,self.selected()))+'建项目'),'primary')
        hint = '按原编号选择，发送“候选歌曲”查看全部' if flags else '可多选，也可以回复“选 1、3”'
        layout.addLayout(row(self.listen,caption(hint),1,self.create))
        tree.currentItemChanged.connect(self.focus_song)
        tree.itemChanged.connect(self.update_count)
        tree.itemClicked.connect(self.toggle)
        h.player.playbackStateChanged.connect(self.play_state)
        if visible:
            tree.setCurrentItem(self.items[min(visible)-1])
        else:
            self.listen.setEnabled(False)
            self.reason.setText('没有符合筛选条件的片段。')
        self.update_count()

    def selected(self):
        return [n for n,item in enumerate(self.items,1) if item.checkState(0)==Qt.Checked]

    def restore_selection(self,numbers):
        for n,item in enumerate(self.items,1):
            if n in numbers and item.data(0,Qt.CheckStateRole) is not None:
                item.setCheckState(0,Qt.Checked)

    def toggle(self,item,column):
        if column and item.data(0,Qt.CheckStateRole) is not None:
            item.setCheckState(0,Qt.Unchecked if item.checkState(0)==Qt.Checked else Qt.Checked)

    def mark(self, recommended):
        self.songs.blockSignals(True)
        for n,item in enumerate(self.items,1):
            if item.data(0,Qt.CheckStateRole) is not None:
                check = recommended and n in self.priority
                item.setCheckState(0,Qt.Checked if check else Qt.Unchecked)
        self.songs.blockSignals(False)
        self.update_count()

    def update_count(self):
        count = len(self.selected())
        self.create.setText(f'建立项目 · {count} 首')
        self.create.setEnabled(count>0)
        self.recommended.setEnabled(bool(self.priority))

    def focus_song(self, item, previous):
        if not item:
            return
        if previous:
            self.host.pause_preview()
        index = self.songs.indexOfTopLevelItem(item)
        part = self.parts[index]
        reason = part.get('reason') or '尚未判断是否实唱，请先试听。'
        if part.get('recognition'):
            reason = '歌名 '+part['recognition']+'    ·    '+reason
        self.review_cue = None
        note = self.notes[index]
        if note:
            cue = note['cue_sec']
            if cue is not None:
                self.review_cue = part['start'] + cue*1000
            reason = '复听 · '+audio_review.describe(note) + ('    定位 '+c.clock(self.review_cue) if cue is not None else '')
        if self.issues[index]:
            reason = '、'.join(self.issues[index])+'    '+reason
        if part.get('refinement'):
            reason = cut_review.detail(part)+'    '+reason
        if part.get('probe_count',0)>3:
            reason = f"已换位置复核 · 共 {part['probe_count']} 处    "+reason
        if part.get('ced'):
            reason = selection.ced_detail(part)+'    '+reason
            if self.review_cue is None and part.get('cue') is None:
                self.review_cue = part['ced']['cue']
        self.reason.setText(item.text(0)+'    '+reason)
        self.reason.setToolTip(reason)
        self.play_state()

    def play_state(self):
        playing = self.host.player.isPlaying() or self.host.opening
        self.listen.setText('停止试听' if playing else '试听定位处' if getattr(self,'review_cue',None) is not None else '试听 10 秒')
        self.listen.setIcon(symbol('pause' if playing else 'play','#0b776a'))

    def preview(self):
        h = self.host
        if h.opening or h.player.isPlaying():
            h.pause_preview()
        else:
            part = self.parts[self.songs.indexOfTopLevelItem(self.songs.currentItem())]
            cue = self.review_cue if self.review_cue is not None else part.get('cue') or part['start']+4000
            start = max(part['start'],min(cue-4000,part['end']-10000))
            h.seek(start)
            h.limit = min(start+10000,part['end'])
            h.play_preview()
        self.play_state()


class Chat(QFrame):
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
        self.rail.setFixedWidth(264)
        layout.addWidget(self.rail)
        side = QVBoxLayout(self.rail)
        side.setContentsMargins(16, 22, 16, 16)
        side.setSpacing(10)
        side.addLayout(row(brand(36), caption('声帧','railTitle'), caption('Agent','agent'), 1))
        side.addSpacing(14)
        new = button('＋   新建项目', lambda: self.submit('导入录播'), 'new')
        new.setToolTip('选择录播文件，新建一个项目')
        side.addWidget(new)
        self.requests = button('MCP 待确认',lambda:host.mcp.review(),'new')
        self.requests.hide()
        self.requests.setToolTip('按收到的顺序核对外部 Agent 提出的操作')
        side.addWidget(self.requests)
        side.addWidget(self.tool('导入已有成品','folder','导入成品'))
        self.search = QLineEdit()
        self.search.setObjectName('search')
        self.search.setPlaceholderText('搜索项目或主播')
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)
        side.addWidget(self.search)
        side.addSpacing(8)
        self.count = caption('项目','section')
        side.addWidget(self.count)
        self.tree = ProjectTree()
        self.tree.setObjectName('tasks')
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(16)
        self.tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.tree.setIconSize(QSize(17,17))
        self.tree.currentItemChanged.connect(self.select)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self.context_menu)
        side.addWidget(self.tree, 1)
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
        self.rename = button('', lambda: self.submit('重命名项目'), 'edit', icon='pen')
        self.rename.setToolTip('重命名项目')
        self.tag = caption('', 'tag')
        self.artist = QComboBox()
        self.artist.setFixedWidth(140)
        self.artist.activated.connect(self.change_artist)
        for w in (self.heading,self.rename,self.tag):
            header.addWidget(w)
        header.addStretch()
        header.addWidget(self.artist)
        header.addSpacing(6)
        header.addWidget(button('打开工作台',lambda: host.editor(),'switch',icon='window'))
        main.addWidget(top)
        center = QHBoxLayout()
        center.setContentsMargins(32, 0, 32, 0)
        main.addLayout(center, 1)
        column = QWidget()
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
        hero.addSpacing(20)
        self.cards = QHBoxLayout()
        self.cards.setSpacing(14)
        hero.addLayout(self.cards)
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
        self.scroll.verticalScrollBar().rangeChanged.connect(self.bottom)
        self.pages.addWidget(self.scroll)
        self.tools = QWidget()
        self.quick = QHBoxLayout(self.tools)
        self.quick.setContentsMargins(0,0,0,0)
        body.addWidget(self.tools)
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
        self.composer = QFrame()
        self.composer.setObjectName('composer')
        shadow = QGraphicsDropShadowEffect(self.composer)
        shadow.setBlurRadius(24)
        shadow.setColor(QColor(45,36,97,20))
        shadow.setOffset(0,4)
        self.composer.setGraphicsEffect(shadow)
        box = QVBoxLayout(self.composer)
        box.setContentsMargins(17,13,15,13)
        self.input = Input()
        self.input.setObjectName('message')
        self.input.setFixedHeight(62)
        self.input.submitted.connect(self.send)
        box.addWidget(self.input)
        self.attach = button('＋', self.menu,'attach')
        self.attach.setFixedSize(32,32)
        self.attach.setToolTip('添加素材或选择操作')
        self.mode = QComboBox()
        self.mode.addItems(['本地指令','DeepSeek 辅助','自主规划 · DeepSeek'])
        self.mode.activated.connect(self.opt_in)
        self.mode.setToolTip('常用指令优先在本机解析。辅助模式建议一条指令，自主规划按工具结果逐步决策。')
        send = button('↑', self.send, 'send')
        send.setToolTip('发送 (Enter)')
        send.setFixedSize(36,36)
        box.addLayout(row(self.attach,self.mode,1,send))
        body.addWidget(self.composer)
        body.addWidget(caption('Enter 发送    ·    Shift + Enter 换行    ·    上传前确认，最后由你在 B 站发布','sub',True))
        self.refresh()

    def tool(self, text, icon, command):
        obj = button(text,lambda: self.submit(command),'plain')
        obj.setIcon(symbol(icon))
        return obj

    def opt_in(self, i):
        picks = self.picker.selected() if self.picker else []
        if i:
            from . import providers
            try:
                providers.key('deep')
            except (OSError,ValueError):
                self.mode.setCurrentIndex(0)
                if ask(self.host,'使用自己的 DeepSeek 账号','自主规划和辅助理解需要你的 DeepSeek Key，费用由服务商向你的账号收取。打开设置？取消后可继续使用本地指令。'):
                    self.host.editor(3)
                return
        if i==2 and not ask(self.host,'开启自主规划',
                '本次运行中，常用指令仍直接执行。其他目标会连同当前项目的状态统计、待补字段和工具结果摘要发给 DeepSeek，每个目标最多 6 次规划请求，可能计费。请勿输入隐私信息。\n\n'
                'Agent 可按需调用本地工具和筛选候选。千问复听需要发送候选音频，和联网识曲、拟标题、生图一样另行确认，可能计费。选歌、建项目和上传由你决定。继续？'):
            self.mode.setCurrentIndex(0)
        elif i==1 and not ask(self.host,'开启 DeepSeek 辅助',
                '本次使用期间，无法在本机解析的消息会连同本项目最近 4 条用户消息、歌曲信息和制作状态发送给 DeepSeek，可能计费。请勿输入密钥等隐私信息。继续？'):
            self.mode.setCurrentIndex(0)
        self.refresh(False)
        if self.picker and picks:
            self.picker.restore_selection(picks)

    def context_menu(self, pos):
        item = self.tree.itemAt(pos)
        if item:
            self.tree.setCurrentItem(item)
            self.popup(['重命名项目','打开目录','打开工作台'], self.tree.viewport().mapToGlobal(pos))

    def menu(self):
        items = ['导入录播','导入成品','做歌切并发布视频']
        t = self.host.t
        if t and t['kind']=='recording':
            items += ['自动歌切','帮我挑歌','本地分段','精修分段','自动选曲']
        if t and not t['locked'] and t['kind'] != 'recording':
            items += ['选择成片','选择封面','生成封面','创作声明','另存投稿包']
            if t['kind'] == 'clip':
                items += ['自主制作歌切','查看歌切方案','查看分镜','补画分镜','核对歌词时间轴','换个封面','生成背景','一键对歌词',
                          '自动判断精彩前置','调整精彩前置','关闭精彩前置']
        self.popup(items + ['打开目录','帮助'],self.attach.mapToGlobal(self.attach.rect().topLeft()))

    def popup(self, items, pos):
        menu = QMenu(self)
        for name in items:
            menu.addAction(name)
        result = menu.exec(pos)
        if result:
            self.submit(result.text())
        menu.deleteLater()

    def change_artist(self, index):
        if index > 0 and self.artist.itemData(index) is None:
            self.submit('主播管理')
        elif index > 0:
            self.submit('主播：' + self.artist.itemText(index))
        else:
            self.refresh()

    def select(self, item, previous):
        if item and not self.host.busy:
            self.host.list.setCurrentItem(self.host.nodes[item.data(0,Qt.UserRole)])
            self.refresh(rebuild=False)

    def filter(self):
        word = self.search.text().strip().casefold()
        for i in range(self.tree.topLevelItemCount()):
            parent = self.tree.topLevelItem(i)
            match = word in parent.toolTip(0).casefold()
            visible = match
            for j in range(parent.childCount()):
                child = parent.child(j)
                show = match or word in child.toolTip(0).casefold()
                child.setHidden(not show)
                visible |= show
            parent.setHidden(not visible)
            if word and visible:
                parent.setExpanded(True)

    def projects(self):
        h = self.host
        old = {self.tree.topLevelItem(i).data(0,Qt.UserRole):self.tree.topLevelItem(i).isExpanded()
               for i in range(self.tree.topLevelItemCount())}
        self.tree.blockSignals(True)
        self.tree.clear()
        nodes = {t['id']:QTreeWidgetItem() for t in h.tasks}
        for i in range(h.list.topLevelItemCount()):
            source = h.list.topLevelItem(i)
            node = nodes[source.data(0,Qt.UserRole)]
            self.tree.addTopLevelItem(node)
            for j in range(source.childCount()):
                node.addChild(nodes[source.child(j).data(0,Qt.UserRole)])
        for t in h.tasks:
            item = nodes[t['id']]
            name = agent.project_name(t)
            item.setText(0,name)
            item.setData(0,Qt.UserRole,t['id'])
            item.setIcon(0,symbol('record' if t['kind']=='recording' else 'song','#beb4ff'))
            item.setToolTip(0, name+'  ·  '+c.byline(t)+'  ·  '+t['state'])
            item.setExpanded(t['id']==self.expand_project or old.get(t['id'],False))
        self.expand_project = None
        self.count.setText(f'项目    {len(h.tasks)}' if h.tasks else '还没有项目')
        if h.t:
            item = nodes[h.t['id']]
            if item.parent():
                item.parent().setExpanded(True)
            self.tree.setCurrentItem(item)
            self.filter()
            if item.isHidden():
                self.search.clear()
            self.tree.scrollToItem(item)
        self.tree.blockSignals(False)

    def card(self, command, icon, detail):
        item = button('',lambda: self.submit(command),'choice')
        item.setAccessibleName(command)
        item.setFixedHeight(122)
        item.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        box = QVBoxLayout(item)
        box.setContentsMargins(18,14,14,14)
        pic = QLabel()
        pic.setPixmap(symbol(icon,'#7352dc').pixmap(23,23))
        box.addLayout(row(pic,1,caption('↗')))
        box.addSpacing(2)
        box.addWidget(caption(command,'cardTitle'))
        box.addWidget(caption(detail))
        self.cards.addWidget(item,1)

    def refresh(self, rebuild=True):
        h = self.host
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
        self.rename.setVisible(bool(t))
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
        cards, quick = choices(t)
        clear(self.cards)
        clear(self.quick)
        for cmd,icon,hint in cards:
            self.card(cmd,icon,hint)
        for cmd in quick:
            self.quick.addWidget(button(cmd, lambda cmd=cmd:self.submit(cmd),'chipAction'))
        self.quick.addStretch()
        if not t:
            title, intro = '今天想剪哪首歌？', '本地剪辑无需密钥。想让 Agent 自主规划，可在设置中填写自己的 DeepSeek Key。'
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
        if self.mode.currentIndex()==2 and t and not t['locked']:
            placeholder = ('试试“自动歌切”，或“复核待定歌名，跳过已建项目”'
                           if t['kind']=='recording' else '先看看还缺什么，准备好成片和投稿资料，先别上传')
        self.input.setPlaceholderText(placeholder)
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
        self.show_stream()

    def show_stream(self):
        active = self.stream.count() > 0
        self.pages.setCurrentIndex(int(active))
        self.tools.setVisible(active and bool(self.host.t) and not self.host.busy)
        if active:
            QTimer.singleShot(0,self.bottom)

    def bottom(self):
        bar = self.scroll.verticalScrollBar()
        bar.setValue(bar.maximum())

    def bubble(self, role, text):
        if role in ('picker','filtered') and self.host.t and self.host.t['candidates']:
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
        for w in (self.top,self.rail,self.composer):
            w.setEnabled(not busy)
        self.working.setVisible(busy)
        self.tools.setVisible(not busy and bool(self.host.t) and self.stream.count()>0)
        self.stop.setVisible(not self.host.cancel_btn.isHidden())
        self.stop.setEnabled(self.host.cancel_btn.isEnabled())
        if not busy:
            self.input.setFocus()

    def send(self):
        text = self.input.toPlainText().strip()
        if text and not self.host.busy:
            self.input.clear()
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
        self.host.request(text)
