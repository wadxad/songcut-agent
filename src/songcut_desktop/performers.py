"""Local performer profiles. Keys stay stable for old folders and uploader presets."""
from pathlib import Path
from PySide6.QtCore import QEvent, QTimer
from PySide6.QtGui import QPen
from . import core as c
from . import cover_design as art
from . import stage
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
QPushButton#foldProfile {background:#23262b;border:1px solid #373a40;border-radius:9px;padding:0;}
QPushButton#foldProfile:hover,QPushButton#foldProfile:checked {background:#2b2e34;border-color:#766448;}
QPushButton#foldProfile:checked QLabel#foldTitle {color:#efd19e;}
QLabel#foldTitle {font-weight:600;}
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


def profile(cfg,key):
    values=dict(name=key,mode=c.default_mode(key),policy=c.policies(key)[0],agent_art=False,agent_ref='',
                matte=stage.profile({'artist':key}),pictures=str(art.ART_DIR.get(key,'')),
                projects=str(art.PROJECTS.get(key,'')),**c.posting_defaults({},key))
    values.update(cfg.get('profiles',{}).get(key,{}))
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
    if values.get('agent_art') and ref and (not Path(ref).is_absolute() or not Path(ref).is_file()):
        raise ValueError('请重新选择允许用于 Agent 生图的参考图。')
    for field in ('pictures','projects'):
        path=values[field]
        if path and not Path(path).is_absolute():raise ValueError('请填写完整的目录路径，或清空后使用默认设置。')
        if path and path!=profile(cfg,key)[field] and not Path(path).is_dir():
            raise ValueError('找不到目录，请检查路径或留空。')


def clip_changes(t,cfg,values):
    """Apply only production defaults edited in this save to the current clip."""
    previous=profile(cfg,t['artist'])
    changes={}
    if values['mode']!=previous['mode'] and values['mode']!=t['video_mode']:
        changes['video_mode']=values['mode']
    if values['matte']!=previous['matte'] and values['matte']!=stage.profile(t):
        changes['matte']=values['matte']
    if values['policy']!=previous['policy'] and values['policy']!=c.art_policy(t):
        changes.update(art_policy=values['policy'],art_custom=True)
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


class Section(QPushButton):
    def __init__(self,title,body):
        super().__init__()
        self.setObjectName('foldProfile')
        self.setAccessibleName(title)
        self.setCursor(Qt.PointingHandCursor)
        self.setCheckable(True)
        self.setFixedHeight(52)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed)
        self.summary=label('','muted')
        self.summary.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        arrow=label('＋','previewText')
        layout=row(label(title,'foldTitle'),(self.summary,1),arrow)
        layout.setContentsMargins(17,0,17,0)
        layout.setSpacing(20)
        self.setLayout(layout)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        body.hide()
        self.toggled.connect(body.setVisible)
        self.toggled.connect(lambda opened:arrow.setText('－' if opened else '＋'))


class Manager(QDialog):
    def __init__(self,studio,*,create=False):
        super().__init__(studio)
        self.host=studio
        self.key=None
        self.change=None
        self.initial=None
        self.setWindowTitle('主播管理')
        self.setObjectName('profiles')
        self.setStyleSheet(PROFILE_STYLE)
        screen=self.screen().availableGeometry()
        self.resize(min(956,screen.width()-48),min(652,screen.height()-60))
        layout=QHBoxLayout(self)
        layout.setContentsMargins(18,18,18,18)
        layout.setSpacing(18)
        self.search=line('搜索主播')
        self.list=QListWidget()
        self.list.setObjectName('people')
        self.list.setSpacing(2)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.add=button('＋  添加主播',lambda:self.choose(''),'add')
        side=card(heading('主播管理'),self.search,(self.list,1),self.add)
        side.setFixedWidth(218)
        layout.addWidget(side)
        panel=QVBoxLayout()
        panel.setSpacing(12)
        layout.addLayout(panel,1)
        self.title=label('','title')
        self.badge=label('','chip')
        self.name=line('输入主播名，其他资料自动填写')
        self.name.setAccessibleName('主播名称')
        self.mode=combo(list(c.VIDEO_GUIDES))
        self.policy=combo([])
        self.agent_art=Check('允许 Agent 用人设图生成分镜和封面')
        self.agent_ref=line('可选 · 留空使用本曲参考图')
        def pick_agent_ref():
            path=QFileDialog.getOpenFileName(self,'选择已获授权的形象参考图','','图片 (*.png *.jpg *.jpeg *.webp)')[0]
            if path:self.agent_ref.setText(path)
        self.ref_button=button('选图',pick_agent_ref)
        self.agent_art.toggled.connect(self.agent_ref.setEnabled)
        self.agent_art.toggled.connect(self.ref_button.setEnabled)
        self.matte=combo(stage.KEYS)
        for i,key in enumerate(stage.KEYS):self.matte.setItemData(i,key)
        self.mode.currentTextChanged.connect(self.framing_labels)
        self.framing_labels(self.mode.currentText())
        for box in (self.mode,self.policy,self.matte):
            box.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
            box.installEventFilter(self)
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
        self.pictures=line('可选 · 人物 PNG 或人设参考图所在目录')
        self.projects=line('可选 · 按歌名存放历史字幕和背景的目录')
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
        self.ref_note=hint('仅使用已获授权的图片。开启付费免确认后，自动歌切可能产生生图费用。')
        self.preview=label('','previewText',True)
        self.preview.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        basic=card(form(('主播名称',self.name)),self.mention_row,form(('投稿预览',self.preview)),
                   self.agent_art,self.ref_row,self.ref_note)
        production=card(form(('视频形式',self.mode),('人物画面',self.matte),('封面方式',self.policy)),
                        hint('用于新建单曲。自动歌切会结合歌曲和可用素材选择形式。'))
        local=card(form(('人物图库',folder(self.pictures)),('歌切目录',folder(self.projects))),
                   hint('留空使用默认目录，不影响作品保存位置。'))
        self.production=Section('制作偏好',production)
        self.posting=Section('投稿设置',self.post_card)
        self.local=Section('本地素材',local)
        for box in (basic,production,self.post_card,local):
            box.layout().setContentsMargins(18,14,18,14)
            box.layout().setSpacing(12)
        self.content=page(basic,self.production,production,self.posting,self.post_card,self.local,local,1)
        self.content.widget().layout().setSpacing(9)
        for tab in (self.production,self.posting,self.local):
            tab.toggled.connect(lambda opened,section=tab:self.open_section(section,opened))
        arrange(panel,[row((self.title,1),self.badge),(self.content,1),self.error,
                       row(button('取消',self.reject),1,self.save_btn,self.apply_btn)])
        for edit in (self.mention,self.default_tags,self.category,self.pictures,self.projects):
            edit.textChanged.connect(self.summarize)
        for selector in (self.mode,self.policy,self.collection):
            selector.currentTextChanged.connect(self.summarize)
        for selector in (self.collection,self.statement_default):
            selector.installEventFilter(self)
        for control in (self.hires,self.agent_art):
            control.toggled.connect(self.summarize)
        for btn in self.findChildren(QPushButton):
            btn.setAutoDefault(False)
        for check in (self.same_name,self.agent_art,self.hires):
            check.setCursor(Qt.PointingHandCursor)
        self.search.textChanged.connect(self.filter)
        self.list.currentItemChanged.connect(self.changed)
        current=studio.t['artist'] if studio.t else ''
        self.list.blockSignals(True)
        for i,key in enumerate(studio.performers):
            name=profile(studio.cfg,key)['name']
            item=QListWidgetItem(avatar(name,i),name)
            item.setData(Qt.UserRole,key)
            item.setToolTip(name)
            self.list.addItem(item)
        self.list.setIconSize(QSize(30,30))
        self.list.blockSignals(False)
        if studio.performers and not create:self.list.setCurrentRow(studio.performers.index(current) if current in studio.performers else 0)
        else:self.choose('')

    def open_section(self,section,opened):
        if not opened:return
        for other in (self.production,self.posting,self.local):
            if other is not section:other.setChecked(False)
        def reveal():
            if section.isChecked():
                self.content.verticalScrollBar().setValue(section.y())
        QTimer.singleShot(0,self,reveal)

    def summarize(self):
        if self.setting_profile:return
        self.ref_row.setVisible(self.agent_art.isChecked())
        self.ref_note.setVisible(self.agent_art.isChecked())
        user=self.mention.text().strip().lstrip('@＠').strip()
        tags=c.tag_list(self.default_tags.text()) or self.template['tags']
        signature='@'+user if user else '暂不自动填稿'
        if not self.name.text().strip() and self.same_name.isChecked():
            signature='@主播名'
        self.preview.setText(signature+'    ·    '+' / '.join(tags[:4])+(' 等' if len(tags)>4 else ''))
        self.preview.setToolTip('投稿标签　'+'、'.join(tags))
        self.production.summary.setText(f'{self.mode.currentText()}  ·  {self.policy.currentText()}')
        self.posting.summary.setText('  ·  '.join((self.category.text().strip() or '未填分区',
                'Hi-Res 开启' if self.hires.isChecked() else 'Hi-Res 关闭',
                '已选合集' if self.collection.currentText().strip() else '不选合集')))
        paths=[s for s,w in (('人物图库',self.pictures),('歌切目录',self.projects)) if w.text().strip()]
        self.local.summary.setText('已设置'+'、'.join(paths) if paths else '使用默认目录')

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
        self.matte.setToolTip('初始取景位置。每首歌可在第 4 步拖动边框微调。' if mode==c.STAGE else '')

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
        vals=dict(collection=self.collection.currentText().strip(),
                    agent_art=self.agent_art.isChecked(),agent_ref=self.agent_ref.text().strip(),
                    mention=self.mention.text().strip().lstrip('@＠').strip(),default_tags=tags,
                    name=self.name.text().strip(),mode=self.mode.currentText(),policy=self.policy.currentText(),
                    matte=self.matte.currentData(),pictures=self.pictures.text().strip(),projects=self.projects.text().strip())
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
        self.title.setText('编辑主播' if key else '添加主播')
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
        self.mode.setCurrentText(values['mode'])
        self.policy.clear()
        self.policy.addItems(c.policies(key or '自定义'))
        self.policy.setCurrentText(values['policy'])
        allowed=c.PORTRAIT in c.policies(key or '自定义')
        self.agent_art.setEnabled(allowed)
        self.agent_art.setChecked(allowed and values.get('agent_art') is True)
        self.agent_ref.setText(values.get('agent_ref',''))
        self.agent_ref.setEnabled(self.agent_art.isChecked())
        self.ref_button.setEnabled(self.agent_art.isChecked())
        self.matte.setCurrentIndex(max(0,self.matte.findData(values['matte'])))
        self.pictures.setText(values['pictures'])
        self.projects.setText(values['projects'])
        self.setting_profile=False
        for tab in (self.production,self.posting,self.local):
            tab.setChecked(False)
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
        try:validate(self.host.cfg,self.host.performers,self.key,values)
        except ValueError as e:
            message=str(e)
            if any(word in message for word in ('简介','投稿','分区','活动','声明')):
                self.posting.setChecked(True)
            elif '目录' in message:
                self.local.setChecked(True)
            elif '主播名称' in message or '名称已' in message:
                self.content.verticalScrollBar().setValue(0)
                self.name.setFocus()
            elif '参考图' in message:
                self.agent_ref.setFocus()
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
