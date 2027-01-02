"""Local performer profiles. Keys stay stable for old folders and uploader presets."""
from pathlib import Path
from PySide6.QtCore import QEvent
from PySide6.QtGui import QPen
from . import core as c
from . import cover_design as art
from . import stage
from .profile_styles import Choice, Choices, FRAME, Viewer, available
from .design import *


PROFILE_STYLE = """
QDialog#profiles,QWidget#page,QScrollArea {background:#1a1c20;}
QFrame#card {background:#22252a;border:1px solid #34373d;border-radius:12px;}
QLabel,QCheckBox {color:#e7e5e0;background:transparent;}
QCheckBox {spacing:7px;}
QCheckBox::indicator {width:14px;height:14px;border-radius:4px;border:1px solid #737986;background:#1a1c20;}
QCheckBox::indicator:hover {border-color:#e0c08c;}
QCheckBox::indicator:checked {border-color:#e0c08c;background:#e0c08c;}
QLabel#heading {color:#f3ede4;font-size:16px;font-weight:600;}
QLabel#title {color:#f7f2e9;font-size:21px;font-weight:600;}
QLabel#muted {color:#b4b7c0;font-size:13px;}
QLabel#chip {color:#efd19f;background:#3b342b;border:0;border-radius:6px;font-size:12px;padding:5px 9px;}
QLabel#previewText {color:#dfc499;font-size:13px;}
QListWidget#people {background:transparent;color:#dddfe2;}
QListWidget#people::item:hover {background:#2b2e34;}
QListWidget#people::item:selected {background:#40392e;color:#f0d19f;}
QLineEdit,QPlainTextEdit,QComboBox {background:#191b1f;color:#f1eee9;border:1px solid #40434b;
    border-radius:7px;selection-color:#16181b;selection-background-color:#dfc090;}
QLineEdit:enabled:hover,QComboBox:enabled:hover,QPlainTextEdit:enabled:hover {border-color:#646770;}
QLineEdit:focus,QPlainTextEdit:focus,QComboBox:focus {background:#1b1d21;border-color:#c8a671;}
QLineEdit:disabled {background:#2a2d33;color:#c1c4cb;border-color:#34373e;}
QComboBox QAbstractItemView {background:#282b31;color:#edeae4;selection-color:#f2d6a8;
    selection-background-color:#443a2d;border:1px solid #44474f;}
QPushButton,QPushButton#outline:enabled {background:#2b2e34;color:#e4e4e5;border:1px solid #42464e;border-radius:7px;}
QPushButton:hover,QPushButton#outline:enabled:hover {background:#383b41;color:#f2d5a4;border-color:#756446;}
QPushButton:focus {border-color:#bca06f;}
QPushButton#primary:enabled {background:#e0c08c;color:#211e19;border:1px solid #e0c08c;font-weight:600;}
QPushButton#primary:enabled:hover {background:#f2d3a0;border-color:#f2d3a0;}
QPushButton#add {background:#35312b;color:#efd19e;border-color:#766144;font-weight:600;}
QPushButton#add:hover {background:#433b30;}
QPushButton#profileTab {background:transparent;border:0;border-bottom:2px solid transparent;
    border-radius:0;color:#b6bac3;padding:8px 13px 10px 13px;}
QPushButton#profileTab:hover {color:#f3e6cf;}
QPushButton#profileTab:checked {color:#efd19f;border-bottom:2px solid #e0c08c;font-weight:600;}
QFrame#line {background:#393b41;}
QLabel#group {color:#9ecdc4;font-size:12px;font-weight:600;}
QLabel#option {font-size:14px;font-weight:600;}
QLabel#detail {font-size:12px;color:#b3b8c1;}
QPushButton#format {background:transparent;border:1px solid transparent;border-radius:7px;padding:0;}
QPushButton#format:hover {background:#2c3036;}
QPushButton#format:focus {border:1px solid #8b7961;}
QPushButton#format:checked {background:#39332b;border:1px solid #a98c5d;}
QPushButton#artSample {background:transparent;border:none;padding:0;}
QPushButton#artSample:focus,QPushButton#artSample:hover {background:#b79a69;}
QLabel#service {color:#c5dcd7;font-size:13px;}
QFrame#profileSide {background:#1e2025;border:1px solid #30333a;border-radius:12px;}
QLabel#stamp {color:#aaafb9;font-size:12px;}
QScrollBar::handle:vertical {background:#4b4e56;}
"""


def suggested_identity(name):
    handle=name.strip().lstrip('@＠').strip()
    if '@' in handle or '＠' in handle:
        handle=''
    tags=['翻唱','歌切']
    if handle and not any(ch in handle for ch in ',，') and handle not in tags:
        tags.append(handle)
    return handle,'，'.join(tags)


def new_profile(name):
    """Shared defaults only for deliberate creation. Never migrate an existing handle."""
    handle,tags=suggested_identity(name)
    return dict(profile({},name.strip()),mention=handle,default_tags=tags)


class BadgeColors:
    """Local navigator preferences, separate from posting profiles and project data."""
    def __init__(self,conn):
        self.conn=conn
        with conn:
            conn.execute('create table if not exists performer_colors '
                         '(owner text primary key, initial text not null, slot integer not null)')
        self.saved={key:(initial,slot) for key,initial,slot in
                    conn.execute('select owner,initial,slot from performer_colors')
                    if slot in range(len(BADGE_COLORS))}

    def color(self,key,name,*,choose=None):
        owner=key.strip().casefold()
        initial=initial_of(name)
        previous=self.saved.get(owner)
        if not initial or not owner:return None
        if choose is None and previous:
            slot=previous[1]
        elif choose in range(len(BADGE_COLORS)):
            slot=choose
        else:
            from collections import Counter
            others=[v for k,v in self.saved.items() if k!=owner]
            used=Counter(s for _,s in others)
            similar=Counter(s for ch,s in others if ch==initial)
            preferred=preferred_color(name)
            slot=min(range(len(BADGE_COLORS)),key=lambda i:
                     (similar[i],used[i],(i-preferred)%len(BADGE_COLORS)))
        if previous!=(initial,slot):
            with self.conn:
                self.conn.execute('insert or replace into performer_colors values (?,?,?)',(owner,initial,slot))
            self.saved[owner]=(initial,slot)
        return slot

    def icon(self,key,name):
        return performer_icon(name,self.color(key,name))


def profile(cfg,key):
    values=dict(name=key,mode=c.default_mode(key),policy=c.policies(key)[0],agent_art=False,agent_ref='',
                matte=stage.profile({'artist':key}),pictures=str(art.ART_DIR.get(key,'')),
                projects=str(art.PROJECTS.get(key,'')),**c.posting_defaults({},key))
    saved=cfg.get('profiles',{}).get(key,{})
    values.update(autodirect=True,creative_note='',image_limit=9,
                  ai_background=saved.get('policy')==c.BACKGROUND)
    values.update(saved)
    if c.PORTRAIT not in c.policies(key):
        values['agent_art']=False
    return values


def validate(cfg,keys,key,values):
    name=values['name']
    try:
        valid=name and c.safe_name(name)==name
    except ValueError:
        valid=False
    if not valid or name in ('选择演唱者','选择主播','＋ 添加主播','＋ 添加其他主播'):
        raise ValueError('请填写有效的主播名称，避开文件路径符号。')
    if any(name.casefold() in (other.casefold(),profile(cfg,other)['name'].casefold())
           for other in keys if other!=key):
        raise ValueError('该名称已被使用。可以在左侧选择原有主播，直接编辑。')
    if any(ch in values.get(k,'') for k in ('collection','mention','default_tags') for ch in '\r\n\0'):
        raise ValueError('投稿参数请填写单行文字。')
    if '@' in values.get('mention','') or '＠' in values.get('mention',''):
        raise ValueError('B 站昵称只填写主播的账号名，无需加 @。')
    for field in ('activity','category'):
        if any(ch in values.get(field,'') for ch in '\r\n\0'):
            raise ValueError('分区和活动名称必须为单行文字。')
    if 'category' in values and not values['category']:
        raise ValueError('投稿分区不能为空。')
    if 'description' in values:
        desc=values['description']
        default=c.posting_template(cfg,key,values.get('mention',''))['description']
        expected=default.rpartition('@')[2]
        if not desc or '\0' in desc or not expected or desc.count('@')!=1 or not desc.endswith('@'+expected):
            raise ValueError('请检查投稿简介，末尾须保留准确的主播 @ 署名，全文只能有一个 @。')
    if values.get('statement_default',c.STATEMENTS[0]) not in c.STATEMENTS:
        raise ValueError('请重新选择默认创作声明。')
    if values['policy'] not in c.policies(key or name) or values['mode'] not in c.VIDEO_GUIDES:
        raise ValueError('请重新选择视频和封面方式。')
    if values.get('agent_art') and c.PORTRAIT not in c.policies(key or name):
        raise ValueError('这位主播只允许使用原画。')
    ref=values.get('agent_ref','')
    if values.get('agent_art') and (not ref or not Path(ref).is_absolute() or not art.usable(ref)):
        raise ValueError('请选择不超过 10 MB 的 PNG、JPG 或 WebP 人设参考图。')
    cutout=values.get('cutout','')
    if cutout and cutout!=profile(cfg,key).get('cutout'):
        if not Path(cutout).is_absolute() or not art.usable(cutout,cutout=True):
            raise ValueError('请为本地合成选择带透明背景的人物 PNG。')
    for field in ('cutouts','backgrounds'):
        folder=values.get(field,'')
        if folder and folder!=profile(cfg,key).get(field):
            if not Path(folder).is_absolute() or not art.material(folder,cutout=field=='cutouts'):
                raise ValueError('抠像目录需要带透明背景的人物 PNG。' if field=='cutouts' else
                                 '固定背景目录需要可用的 JPG、PNG 或 WebP。')
    for field in ('pictures','projects'):
        path=values[field]
        if path and not Path(path).is_absolute():raise ValueError('请填写完整的目录路径，或清空后使用默认设置。')
        if path and path!=profile(cfg,key)[field] and not Path(path).is_dir():
            raise ValueError('找不到目录，请检查路径或留空。')


def clip_changes(t,cfg,values):
    """Apply only production defaults edited in this save to the current clip."""
    previous=profile(cfg,t['artist'])
    changes={}
    manual=not values.get('autodirect')
    switching=manual and previous['autodirect']
    if manual and (switching or values['mode']!=previous['mode']) and values['mode']!=t['video_mode']:
        changes['video_mode']=values['mode']
        if values['mode'] in (c.ACTOR,c.BACKDROP,*c.SCENERY):
            from . import strategy
            changes['video_material']=strategy.materials(t,values)[int(values['mode']==c.BACKDROP)]
    if values['matte']!=previous['matte'] and values['matte']!=stage.profile(t):
        changes['matte']=values['matte']
    if manual and (switching or (values['policy'],values.get('frame_only'))!=(previous['policy'],previous.get('frame_only'))):
        changes.update(art_policy=values['policy'],art_custom=True,frame_only=bool(values.get('frame_only')))
    return changes


def apply_profile(t,cfg,defaults=False):
    if t.get('locked') or t.get('state') in (*c.ACTIVE,'已登记发布'):return
    key=t['artist']
    if t.get('check') or t.get('snap'):
        saved=t.get('snap',{}).get('posting',c.posting_defaults({},key))
        if saved!=c.posting(t,cfg) or (t.get('check',{}).get('audio') and
                any(field not in t['check'] for field in ('category','hires_enabled'))):
            t.pop('snap',None)
            t.pop('check',None)
            t.update(state='待预检' if t['video'] else '待编辑',message='主播投稿参数已更新，请重新预检。')
    values=profile(cfg,key)
    base=profile({},key)
    for field in ('pictures','projects'):
        t.pop('profile_'+field,None)
        if values[field] and values[field]!=base[field]:t['profile_'+field]=values[field]
    if values['name']!=key:t['artist_label']=values['name']
    else:t.pop('artist_label',None)
    if defaults:
        if stage.profile(t)!=values['matte']:
            t.pop('stage_method',None)
            t.pop('frame_box',None)
        t.update(video_mode=values['mode'],art_policy=values['policy'],matte=values['matte'],
                 art_custom=key in cfg.get('profiles',{}))
        t.pop('video_material',None)
        if t['video_mode'] in (c.ACTOR,c.BACKDROP,*c.SCENERY):
            from . import strategy
            t['video_material']=strategy.materials(t,values)[int(t['video_mode']==c.BACKDROP)]
        if values.get('frame_only'):t['frame_only']=True
        else:t.pop('frame_only',None)
        if t.get('statement')==c.STATEMENTS[0]:
            t['statement']=values.get('statement_default',c.STATEMENTS[0])


def identify(cfg,keys,filename,fallback=''):
    stem=Path(filename).stem.casefold()
    found=[(len(name),key) for key in keys for name in (key,profile(cfg,key)['name'])
           if name and name.casefold() in stem]
    return max(found)[1] if found else fallback


class Check(QCheckBox):
    def paintEvent(self,event):
        super().paintEvent(event)
        if not self.isChecked():return
        option=QStyleOptionButton()
        self.initStyleOption(option)
        rect=self.style().subElementRect(QStyle.SE_CheckBoxIndicator,option,self)
        painter=QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(rect.center())
        painter.setPen(QPen(QColor('#272219'),2,Qt.SolidLine,Qt.RoundCap))
        painter.drawLine(-3,0,0,3)
        painter.drawLine(0,3,5,-3)
        painter.end()


class Manager(QDialog):
    def __init__(self,studio,*,create=False,examples=None):
        super().__init__(studio)
        self.host=studio
        self.key=None
        self.change=None
        self.initial=None
        self.setWindowTitle('主播管理')
        self.setObjectName('profiles')
        self.setStyleSheet(PROFILE_STYLE)
        screen=self.screen().availableGeometry()
        examples=examples or c.CONFIG/'style-examples'
        illustrated=examples.is_dir()
        self.resize(min(1180 if illustrated else 1110,screen.width()-48),
                    min(820 if illustrated else 748,screen.height()-60))
        layout=QHBoxLayout(self)
        layout.setContentsMargins(18,18,18,18)
        layout.setSpacing(18)
        self.search=line('搜索主播')
        self.list=QListWidget()
        self.list.setObjectName('people')
        self.list.setSpacing(2)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.add=button('＋  添加主播',lambda:self.choose(''),'add')
        self.ref_preview=button('',self.view_reference,'artSample')
        self.ref_preview.setFixedSize(164,148)
        self.ref_preview.setIconSize(QSize(164,148))
        self.ref_preview.setAccessibleName('放大人设参考图')
        self.ref_preview.setToolTip('点击放大人设原图')
        self.ref_caption=label('人设参考图','muted')
        self.ref_stamp=None
        side=card(heading('主播管理'),self.search,(self.list,1),self.ref_caption,self.ref_preview,self.add)
        side.setObjectName('profileSide')
        side.setFixedWidth(206)
        layout.addWidget(side)
        panel=QVBoxLayout()
        panel.setSpacing(12)
        layout.addLayout(panel,1)
        self.title=label('','title')
        self.badge=label('','chip')
        self.name=line('输入主播名，其他资料自动填写')
        self.name.setAccessibleName('主播名称')
        self.mode=Choices(self,video=True,examples=examples)
        self.policy=Choices(self,examples=examples)
        self.agent_art=Check('允许 AI 使用这张人设图绘制人物封面和视频分镜')
        self.agent_ref=line('选择一张已获授权的 PNG、JPG 或 WebP')
        def pick_agent_ref():
            path=QFileDialog.getOpenFileName(self,'选择已获授权的形象参考图','','图片 (*.png *.jpg *.jpeg *.webp)')[0]
            if path:self.agent_ref.setText(path)
        self.ref_button=button('选图',pick_agent_ref)
        self.agent_art.toggled.connect(self.agent_ref.setEnabled)
        self.agent_art.toggled.connect(self.ref_button.setEnabled)
        self.matte=combo(stage.KEYS)
        for i,key in enumerate(stage.KEYS):self.matte.setItemData(i,key)
        self.matte.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.matte.installEventFilter(self)
        self.matte.setAccessibleName('人物取景')
        self.cutouts=line('透明人物 PNG 所在文件夹')
        self.backgrounds=line('已含人物、未加文字的底图所在文件夹')
        self.cutouts.setAccessibleName('直播人物抠像文件夹')
        self.backgrounds.setAccessibleName('固定背景图文件夹')
        names=[c.posting_defaults(studio.cfg,k)['collection'] for k in studio.performers]
        self.collection=combo(list(dict.fromkeys(x for x in [*names,*c.DEFAULT_COLLECTIONS.values()] if x)))
        self.collection.setEditable(True)
        self.collection.setInsertPolicy(QComboBox.NoInsert)
        self.collection.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.collection.setCompleter(None)
        self.collection.lineEdit().setPlaceholderText('留空不选合集')
        self.collection.lineEdit().setStyleSheet('border:none;padding:0;background:transparent')
        self.collection.setAccessibleName('投稿合集')
        self.clear_target=button('不选合集',self.collection.clearEditText,'outline')
        self.restore_target=button('恢复默认合集',lambda:self.collection.setCurrentText(c.DEFAULT_COLLECTIONS[self.key]))
        self.mention=line('填写实际昵称，留空不启用自动填稿')
        self.mention.setAccessibleName('B 站昵称')
        self.same_name=Check('同主播名')
        self.mention_row=QWidget()
        self.mention_row.setLayout(form(('B 站昵称',row((self.mention,1),self.same_name))))
        self.mention_row.layout().setContentsMargins(0,0,0,0)
        self.default_tags=line()
        self.default_tags.setAccessibleName('主播普通标签')
        self.default_tags.setClearButtonEnabled(False)
        self.default_tags.editingFinished.connect(self.restore_if_empty)
        self.reset_tags=button('恢复默认标签',self.restore_tags)
        self.activity=line('留空不参加活动；输入活动的完整名称')
        self.activity.setAccessibleName('投稿活动')
        self.restore_activity=button('恢复默认活动',lambda:self.activity.setText(self.template['activity'] or ''))
        self.description=area('可编辑简介正文，末尾保留主播 @ 署名',114)
        self.description.setAccessibleName('投稿简介')
        self.restore_description=button('恢复默认简介',lambda:self.update_description(force=True))
        self.category=line('填写投稿页的完整分区名称')
        self.category.setAccessibleName('投稿分区')
        self.hires=Check('开启 Hi-Res 无损音质')
        self.statement_default=combo(c.STATEMENTS)
        self.statement_default.setAccessibleName('新曲默认创作声明')
        self.auto_description=''
        self.setting_profile=False
        self.mention.textChanged.connect(lambda _:self.update_description())
        self.same_name.toggled.connect(self.sync_mention)
        self.name.textChanged.connect(self.sync_name)
        self.tag_note=hint('用逗号分隔标签。投稿时自动补上歌名和原唱，重复标签只保留一次。')
        self.full_tags=hint('')
        self.full_tags.setTextFormat(Qt.PlainText)
        self.default_tags.textChanged.connect(self.fit_tag_preview)
        self.default_tags.installEventFilter(self)
        def folder(field):
            def pick():
                path=QFileDialog.getExistingDirectory(self,'选择目录',field.text())
                if path:field.setText(path)
            return row((field,1),button('浏览',pick,icon='folder'))
        self.apply_btn=button('保存并选用',lambda:self.save(True),'primary')
        self.save_btn=button('保存资料',lambda:self.save(False),'primary')
        self.error=hint('')
        self.error.setStyleSheet('color:#ffae93')
        self.error.hide()
        self.post_card=card(form(('投稿合集',row((self.collection,1),self.clear_target,self.restore_target)),
                            ('普通标签',row((self.default_tags,1),self.reset_tags)),
                            ('活动话题',row((self.activity,1),self.restore_activity)),
                            ('投稿分区',self.category),
                            ('创作声明',self.statement_default),
                            ('更多设置',self.hires)),
                       self.full_tags,self.tag_note,
                       form(('投稿简介',self.description)),row(1,self.restore_description),
                       hint('活动留空即不参加。创作声明用于新曲，投稿前请按实际素材核对。'))
        self.ref_row=QWidget()
        self.ref_row.setLayout(form(('人设参考',row((self.agent_ref,1),self.ref_button))))
        self.ref_row.layout().setContentsMargins(0,0,0,0)
        self.ref_note=hint('生成人物时会把授权参考图发给生图服务，可能按张收费。只画背景时不发送人物图。')
        self.preview=label('','previewText',True)
        self.preview.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        basic=card(heading('基本资料'),form(('主播名称',self.name)),self.mention_row,form(('投稿预览',self.preview)))
        identity=card(heading('人设参考图'),self.agent_art,self.ref_row,self.ref_note)
        self.material_note=hint('')
        local=card(row(heading('本地素材'),1,label('仅在本机使用','chip')),
                   form(('直播人物抠像',folder(self.cutouts)),('固定背景图',folder(self.backgrounds))),
                   self.material_note,
                   hint('抠像可用于封面和人物舞台。固定背景图直接叠加标题或歌词。'))
        self.director=QButtonGroup(self)
        self.auto=Choice('pen','Agent 自主编导','根据曲意、节奏与可用素材逐首规划')
        self.manual=Choice('picture','指定制作形式','固定视频和封面形式，单曲可以调整')
        for control in (self.auto,self.manual):
            self.director.addButton(control)
            control.setFixedHeight(62)
        self.ai_background=Check('允许 AI 绘制无人背景')
        self.ai_background.setCursor(Qt.PointingHandCursor)
        self.consent=label('','previewText',True)
        self.budget=combo(['仅本地制作 · 0 张']+[f'最多 {n} 张' for n in range(1,26)])
        self.budget.setAccessibleName('每曲绘图上限')
        self.budget.installEventFilter(self)
        self.creative=area('例如，保留主播原貌。慢歌用柔和暖光，快歌多用节奏转场。',82)
        self.creative.setAccessibleName('制作偏好')
        self.capability=hint('')
        self.strategy_card=card(row(heading('编导方式'),1,label('每首歌独立规划','chip')),
            row((self.auto,1),(self.manual,1)),divider(),
            row(self.ai_background,1,self.consent,button('人设与素材',lambda:self.basic.setChecked(True))),
            form(('绘图上限',row(self.budget,(hint('每曲合计封面、背景和分镜。已有图片可复用。'),1))),
                 ('制作偏好',self.creative)),self.capability)
        self.framing=QWidget()
        self.framing.setLayout(form(('人物取景',self.matte)))
        self.framing.layout().setContentsMargins(4,6,4,0)
        self.mode.panel.layout().addWidget(self.framing)
        self.summary_label=label('','previewText',True)
        self.summary_label.setContentsMargins(6,6,6,0)
        self.production_note=hint('')
        self.production_note.setContentsMargins(6,4,6,4)
        self.profile_link=button('设置人设与素材',lambda:self.basic.setChecked(True))
        self.policy.panel.layout().addWidget(self.summary_label)
        self.policy.panel.layout().addWidget(self.production_note)
        self.policy.panel.layout().addWidget(self.profile_link)
        self.service_note=label('','service',True)
        self.compact=QBoxLayout(QBoxLayout.LeftToRight)
        self.compact.setSpacing(13)
        self.compact.addWidget(self.mode.panel,1)
        self.compact.addWidget(self.policy.panel,1)
        production=QVBoxLayout()
        production.setSpacing(11)
        production.addWidget(self.strategy_card)
        production.addWidget(self.service_note)
        production.addLayout(self.compact)
        self.tabs=QButtonGroup(self)
        self.content=page(basic,identity,local,production,self.post_card,1)
        self.content.widget().layout().setSpacing(13)
        self.content.widget().layout().setContentsMargins(0,0,2,2)
        self.content.viewport().installEventFilter(self)
        def tab(name,*widgets):
            btn=button(name,lambda:None,'profileTab')
            btn.setCheckable(True)
            self.tabs.addButton(btn)
            for w in widgets:
                w.hide()
                btn.toggled.connect(w.setVisible)
            btn.toggled.connect(lambda active: self.content.verticalScrollBar().setValue(0) if active else None)
            return btn
        self.basic=tab('资料与人设',basic,identity,local)
        self.production=tab('制作策略',self.strategy_card,self.mode.panel,self.policy.panel,self.service_note)
        self.production.toggled.connect(lambda on:self.summarize() if on else None)
        self.posting=tab('投稿设置',self.post_card)
        self.scope_note=label('','muted',True)
        self.title.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        arrange(panel,[row((self.title,1),self.badge),row(*self.tabs.buttons(),1),(self.content,1),self.error,
                       row(button('取消',self.reject),(self.scope_note,1),self.save_btn,self.apply_btn)])
        for edit in (self.mention,self.default_tags,self.agent_ref,self.cutouts,self.backgrounds):
            edit.textChanged.connect(self.summarize)
        for selector in (self.mode,self.policy):
            selector.buttonToggled.connect(lambda _,active:self.summarize() if active else None)
        for selector in (self.collection,self.statement_default):
            selector.installEventFilter(self)
        self.agent_art.toggled.connect(self.summarize)
        self.ai_background.toggled.connect(self.summarize)
        self.budget.currentIndexChanged.connect(self.summarize)
        self.director.buttonToggled.connect(lambda _,on:self.summarize() if on else None)
        for btn in self.findChildren(QPushButton):
            btn.setAutoDefault(False)
        for check in (self.same_name,self.agent_art,self.hires):
            check.setCursor(Qt.PointingHandCursor)
        self.search.textChanged.connect(self.filter)
        self.list.currentItemChanged.connect(self.changed)
        current=studio.t['artist'] if studio.t else ''
        self.list.blockSignals(True)
        for key in studio.performers:
            name=profile(studio.cfg,key)['name']
            item=QListWidgetItem(studio.badges.icon(key,name) or QIcon(),name)
            item.setData(Qt.UserRole,key)
            item.setToolTip(name)
            self.list.addItem(item)
        self.list.setIconSize(QSize(30,30))
        self.list.blockSignals(False)
        if studio.performers and not create:self.list.setCurrentRow(studio.performers.index(current) if current in studio.performers else 0)
        else:self.choose('')

    def view_reference(self):
        path=self.agent_ref.text().strip()
        if not self.agent_art.isChecked() or not art.usable(path):return
        dialog=Viewer(self,[(self.name.text()+'  ·  人设参考图',path,Path(path).name)])
        dialog.exec()
        dialog.deleteLater()

    def refresh_reference(self):
        path=self.agent_ref.text().strip()
        stamp=None
        if self.agent_art.isChecked() and art.usable(path):
            try:stamp=c.stamp(path)
            except OSError:pass
        if stamp!=self.ref_stamp:
            self.ref_stamp=stamp
            self.ref_preview.setIcon(QIcon(art.thumbnail(path,328)) if stamp else QIcon())
        self.ref_preview.setVisible(bool(stamp))
        self.ref_caption.setVisible(bool(stamp))

    def summarize(self):
        if self.setting_profile:return
        self.refresh_reference()
        self.ref_row.setVisible(self.agent_art.isChecked())
        self.ref_note.setVisible(self.agent_art.isChecked())
        user=self.mention.text().strip().lstrip('@＠').strip()
        tags=c.tag_list(self.default_tags.text()) or self.template['tags']
        signature='@'+user if user else '暂不自动填稿'
        if not self.name.text().strip() and self.same_name.isChecked():
            signature='@主播名'
        self.preview.setText(signature+'    ·    '+' / '.join(tags[:4])+(' 等' if len(tags)>4 else ''))
        self.preview.setToolTip('投稿标签　'+'、'.join(tags))
        mode,policy=self.mode.currentText(),self.policy.currentText()
        authorized=self.agent_art.isChecked()
        cutout=art.material(self.cutouts.text().strip(),cutout=True)
        legacy=not self.cutouts.text().strip() and art.usable(self.old_cutout,cutout=True)
        background=art.material(self.backgrounds.text().strip())
        self.material_note.setText('人物抠像  ·  '+('可用' if cutout else '沿用原单图' if legacy else '未找到透明 PNG' if self.cutouts.text() else '未设置')+
                                   '       固定背景  ·  '+('可用' if background else '未找到可用图片' if self.backgrounds.text() else '未设置'))
        video,covers=available(self.key,authorized=authorized,reference=self.agent_ref.text().strip(),
                               cutout=cutout or legacy,background=background,
                               ai_background=self.ai_background.isChecked(),budget=self.budget.currentIndex())
        manual=self.manual.isChecked() and self.production.isChecked()
        for panel in (self.mode.panel,self.policy.panel):
            panel.setVisible(manual)
        self.consent.setText('已授权人设图' if authorized and self.ref_stamp else '待选择人设图' if authorized else '未授权人设图')
        self.mode.restrict(video)
        self.policy.restrict(covers)
        self.framing_labels(mode)
        self.framing.setVisible(mode in video and mode in (c.STAGE,c.RADIO))
        from . import autocut
        online=autocut.image_ready(self.host)
        message='已配置生图服务' if online else ('生图前请连接服务' if manual else '生图服务尚未配置，自主编导会选用本地形式')
        if not self.budget.currentIndex() or not (self.ai_background.isChecked() or authorized):
            message='只用本地画面，无需 AI 绘图'
        self.service_note.setText(f'可选  {len(video)} 种视频  ·  {len(covers)} 种封面      /      '+message)
        self.capability.setText('单曲先看封面和方案，确认后制作小样。批量按每首歌的策略直接制作。' if self.auto.isChecked()
                                else '只显示符合授权、素材和绘图上限的选项。点击示例图可放大。')
        self.scope_note.setText('单曲制作前可预览封面和视频方案。' if self.key else '填写主播名即可创建，其他资料可稍后补充。')
        title=self.policy.checkedButton().accessibleName() if policy in covers else (
              '自动选封面' if policy==c.LOCAL else '录播选帧' if policy==FRAME else '原有合成方式' if policy==c.COMPOSE else '录播选帧')
        self.summary_label.setText((mode if mode in video else '由 Agent 推荐')+'   +   '+title)
        tips=[]
        if covers=={FRAME}:tips.append('添加人设图、抠像或固定背景后，这里会显示对应的封面形式。')
        elif c.PORTRAIT not in covers:tips.append('勾选授权并选好人设图，可使用人设插画和人物分镜。')
        if mode not in video or policy in self.policy.items and policy not in covers:
            tips.append('暂不可用的偏好会保留。')
        from . import autocut
        needs_images=(mode in video and mode in (*c.ILLUSTRATED,c.STAGE)) or (policy in covers and policy in (c.BACKGROUND,c.PORTRAIT))
        if needs_images and not autocut.image_ready(self.host):
            tips.append('可先保存偏好，生图前请在「模型与路径设置」连接生图服务。')
        if not tips:tips.append('已有封面优先保留。歌名和歌手由本机排版。')
        self.production_note.setText(''.join(tips))

    def sync_mention(self):
        same=self.same_name.isChecked()
        self.mention.setEnabled(not same)
        self.mention.setPlaceholderText('跟随主播名称' if same else '填写实际昵称，留空不启用自动填稿')
        if self.setting_profile:return
        if same:self.mention.setText(suggested_identity(self.name.text())[0])
        else:
            self.mention.setFocus()
            self.mention.selectAll()
        self.summarize()

    def sync_name(self):
        if self.setting_profile or self.key:return
        handle,tags=suggested_identity(self.name.text())
        if self.same_name.isChecked():
            self.mention.setText(handle)
        if self.default_tags.text()==self.auto_tags:
            self.default_tags.setText(tags)
        self.auto_tags=tags
        self.summarize()

    def framing_labels(self,mode):
        for i,key in enumerate(stage.KEYS):
            self.matte.setItemText(i,key.replace('白边','框选') if mode==c.STAGE else key)
        self.matte.setToolTip('初始取景位置。单曲可说「AI 重新取景」或「手动取景」。' if mode==c.STAGE else '')

    def filter(self,s):
        for i in range(self.list.count()):
            item=self.list.item(i)
            item.setHidden(s.strip().casefold() not in (item.text()+item.data(Qt.UserRole)).casefold())

    def fit_tag_preview(self):
        field=self.default_tags
        text=field.text()
        self.full_tags.setText('全部标签    '+'  /  '.join(c.tag_list(text)))
        self.full_tags.setVisible(field.fontMetrics().horizontalAdvance(text)>max(0,field.width()-28))

    def eventFilter(self,watched,event):
        if event.type()==QEvent.Resize and hasattr(self,'content') and watched is self.content.viewport():
            width=834 if self.mode.samples or self.policy.samples else 670
            self.compact.setDirection(QBoxLayout.TopToBottom if event.size().width()<width else QBoxLayout.LeftToRight)
        if event.type()==QEvent.Wheel and isinstance(watched,QComboBox) and not watched.view().isVisible():
            event.ignore()
            return True
        if event.type()==QEvent.Resize and watched is getattr(self,'default_tags',None):self.fit_tag_preview()
        return super().eventFilter(watched,event)

    def restore_tags(self):
        self.default_tags.setText(self.auto_tags)
        self.default_tags.setCursorPosition(0)

    def restore_if_empty(self):
        if not c.tag_list(self.default_tags.text()):self.restore_tags()

    def update_description(self,force=False):
        if self.setting_profile:return
        user=self.mention.text().strip().lstrip('@＠').strip()
        description=c.posting_template(self.host.cfg,self.key,user)['description']
        current=self.description.toPlainText()
        previous=self.auto_description.rpartition('@')[2]
        if force or not current or current==self.auto_description:
            self.description.setPlainText(description)
        elif previous and current.endswith('@'+previous) and current.count('@')==1:
            self.description.setPlainText(current[:-len(previous)]+user)
        elif not previous and user and current.endswith('@') and current.count('@')==1:
            self.description.setPlainText(current+user)
        self.auto_description=description

    def values(self):
        tags=self.default_tags.text().strip()
        if not self.key:tags='，'.join(c.tag_list(tags or self.auto_tags))
        if not c.tag_list(tags) or c.tag_list(tags)==self.template['tags']:tags=''
        vals=dict(autodirect=self.auto.isChecked(),ai_background=self.ai_background.isChecked(),
                    image_limit=self.budget.currentIndex(),creative_note=self.creative.toPlainText().strip(),
                    collection=self.collection.currentText().strip(),
                    agent_art=self.agent_art.isChecked(),agent_ref=self.agent_ref.text().strip(),
                    mention=self.mention.text().strip().lstrip('@＠').strip(),default_tags=tags,
                    name=self.name.text().strip(),mode=self.mode.currentText(),policy=self.policy.currentText(),
                    matte=self.matte.currentData(),**self.old_dirs)
        for field in ('cutouts','backgrounds'):
            path=getattr(self,field).text().strip()
            if path:vals[field]=path
        if vals['policy']==FRAME:
            vals['policy']=c.LOCAL
            if self.manual.isChecked() or self.legacy_frame:vals['frame_only']=True
        if self.old_cutout and not vals.get('cutouts'):vals['cutout']=self.old_cutout
        desc=self.description.toPlainText().strip()
        default_desc=c.posting_template(self.host.cfg,self.key,vals['mention'])['description']
        if desc!=default_desc:vals['description']=desc
        activity=self.activity.text().strip()
        if activity!=(self.template['activity'] or ''):vals['activity']=activity
        if self.category.text().strip()!='音乐':vals['category']=self.category.text().strip()
        if not self.hires.isChecked():vals['hires_enabled']=False
        if self.statement_default.currentIndex()!=0:vals['statement_default']=self.statement_default.currentText()
        return vals

    def changed(self,item,previous):
        if item and not self.choose(item.data(Qt.UserRole)):
            self.list.blockSignals(True)
            self.list.setCurrentItem(previous)
            self.list.blockSignals(False)

    def choose(self,key):
        if self.initial is not None and self.values()!=self.initial:
            if not ask(self,'切换主播','有尚未保存的资料，放弃本次修改？'):return False
        if not key:
            self.list.setCurrentRow(-1)
            self.search.clear()
        self.key=key
        self.setting_profile=True
        values=profile(self.host.cfg,key) if key else new_profile('')
        self.title.setText(values['name'] if key else '添加主播')
        built=key in c.ARTISTS
        self.badge.setText(('内置预设' if built else '自定义') if key else '只需填写主播名')
        self.restore_target.setVisible(built)
        self.mention_row.setVisible(not built)
        self.collection.setCurrentIndex(-1)
        self.collection.setEditText(values['collection'])
        self.template=c.posting_template(self.host.cfg,key)
        self.same_name.setVisible(not key)
        self.same_name.setChecked(not key)
        self.mention.setEnabled(bool(key))
        self.mention.setText(values['mention'])
        self.auto_description=c.posting_template(self.host.cfg,key,values['mention'])['description']
        self.description.setPlainText(values.get('description',self.auto_description))
        self.activity.setText(values.get('activity',self.template['activity']) or '')
        self.activity.setPlaceholderText('不参加活动（可输入活动全名）')
        self.category.setText(values.get('category','音乐'))
        self.hires.setChecked(values.get('hires_enabled',True))
        self.statement_default.setCurrentText(values.get('statement_default',c.STATEMENTS[0]))
        self.auto_tags=suggested_identity(values['name'])[1]
        self.default_tags.setPlaceholderText('自动补齐默认标签')
        self.default_tags.setText(values['default_tags'] or '，'.join(self.template['tags']))
        self.default_tags.setCursorPosition(0)
        self.default_tags.setToolTip('恢复默认标签会加入翻唱、歌切和主播名')
        self.collection.setToolTip('输入已有的 B 站合集全名，或留空不选合集。')
        self.description.setToolTip('正文可编辑；保留末尾准确的主播 @ 署名。')
        self.activity.setToolTip('按 B 站活动入口匹配完整名称；留空表示不参加活动。')
        self.category.setToolTip('按投稿页实际分区名称填写，默认音乐。')
        self.hires.setToolTip('默认开启；关闭时投稿脚本会取消勾选并核验。')
        self.name.setText(values['name'])
        (self.auto if values['autodirect'] else self.manual).setChecked(True)
        self.ai_background.setChecked(values['ai_background'])
        self.budget.setCurrentIndex(values['image_limit'])
        self.creative.setPlainText(values['creative_note'])
        self.legacy_frame=values.get('frame_only',False) and values['autodirect']
        self.mode.setCurrentText(values['mode'])
        self.policy.setCurrentText(FRAME if values['policy']==c.LOCAL else values['policy'])
        self.old_cutout=values.get('cutout','')
        self.old_dirs={k:values[k] for k in ('pictures','projects')}
        self.cutouts.setText(values.get('cutouts',''))
        self.backgrounds.setText(values.get('backgrounds',''))
        allowed=c.PORTRAIT in c.policies(key or '自定义')
        self.agent_art.setEnabled(allowed)
        self.agent_art.setChecked(allowed and values.get('agent_art') is True)
        self.agent_ref.setText(values.get('agent_ref',''))
        self.agent_ref.setEnabled(self.agent_art.isChecked())
        self.ref_button.setEnabled(self.agent_art.isChecked())
        self.matte.setCurrentIndex(max(0,self.matte.findData(values['matte'])))
        self.setting_profile=False
        (self.production if key else self.basic).setChecked(True)
        self.summarize()
        t=self.host.t
        same_clip=bool(t and t['kind']=='clip' and key and t['artist']==key)
        can_use=bool(t and not t['locked'] and t['kind']!='product' and (not key or t['artist']!=key or same_clip))
        self.apply_btn.setText('保存并应用改动到本曲' if same_clip else '保存并选用' if key else '创建并选用')
        self.save_btn.setText('保存资料' if key else '仅创建' if can_use else '创建主播')
        self.apply_btn.setToolTip('只应用本次改动的制作选项。只改标签或简介会保留本曲画面和成片。' if same_clip else '')
        self.apply_btn.setVisible(can_use)
        self.save_btn.setToolTip('保留当前单曲的制作设置，新建单曲使用新默认值')
        self.save_btn.setObjectName('' if can_use else 'primary')
        self.save_btn.style().unpolish(self.save_btn)
        self.save_btn.style().polish(self.save_btn)
        self.save_btn.setDefault(not key and not can_use)
        self.apply_btn.setDefault(can_use and not key)
        self.error.clear()
        self.error.hide()
        self.initial=self.values()
        self.content.verticalScrollBar().setValue(0)
        if not key:self.name.setFocus()
        return True

    def save(self,use):
        values=self.values()
        try:
            validate(self.host.cfg,self.host.performers,self.key,values)
            if len(values['creative_note'])>800:raise ValueError('制作偏好请控制在 800 字以内。')
            if not values['autodirect']:
                from songcut_agent.direction import COUNTS
                from . import strategy
                n=COUNTS.get(strategy.CODES[values['mode']],int(values['mode']==c.STAGE))
                if n+int(values['policy'] in (c.PORTRAIT,c.BACKGROUND))>values['image_limit']:
                    raise ValueError('制作组合超出绘图上限，请提高上限或选择其他形式。')
                if any(b and b.isHidden() for b in (self.mode.checkedButton(),self.policy.checkedButton())):
                    raise ValueError('制作形式需要更多素材或授权，请重新选择。')
        except ValueError as e:
            message=str(e)
            if '制作' in message:
                self.production.setChecked(True)
            elif any(word in message for word in ('简介','投稿','分区','活动','声明')):
                self.posting.setChecked(True)
            else:
                self.basic.setChecked(True)
                field=(self.agent_ref if '参考图' in message else self.cutouts if '抠像' in message else
                       self.backgrounds if '背景目录' in message else self.mention if '昵称' in message else self.name)
                self.content.ensureWidgetVisible(field)
                field.setFocus()
            self.error.setText(message)
            self.error.show()
            return
        t=self.host.t
        if use and t and t['kind']=='clip' and self.key and self.key==t['artist']:
            changes=clip_changes(t,self.host.cfg,values)
            details=[]
            if 'video_mode' in changes:
                details.append(f"视频形式将从「{t['video_mode']}」切换为「{changes['video_mode']}」。")
            if 'matte' in changes:
                details.append(f"人物画面将改为「{changes['matte']}」，并重置本曲取景。")
            if details and (t['video'] or t.get('sample')) and not ask(self,'更新本曲的制作设置',
                    '\n'.join(details)+'\n旧版本会保留在历史记录中。继续应用到本曲吗？'):
                return
        self.change=(self.key or values['name'],values,use)
        self.accept()
