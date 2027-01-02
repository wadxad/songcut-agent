"""Agent project navigation and local, reversible project management."""
import os
import re
import sqlite3
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt, QSignalBlocker
from PySide6.QtWidgets import (
    QDialog, QHeaderView, QLabel, QLineEdit, QMenu, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from . import agent, core as c, project_progress as trail
from .next_steps import PHASES
from .design import BADGE_COLORS, performer_icon, ProjectItem, ProjectTree, ask, button, row, symbol

KEY = Qt.UserRole
KINDS = {'recording': '录播', 'clip': '单曲', 'product': '成品'}


@lru_cache(maxsize=2048)
def filename_time(stem):
    recorder=re.match(r'^录制-(\d+)-(\d{8}-\d{6})(?:-(\d{3}))?(?:-|$)',stem)
    if recorder:
        try:
            at=datetime.strptime(recorder[2],'%Y%m%d-%H%M%S')
            return recorder[1],at.replace(microsecond=int(recorder[3] or 0)*1000)
        except ValueError:return '',None
    # Also accept common recorder/date export names such as 2026-12-31 16-30-20.
    match=re.search(r'(?<!\d)(20\d{2})[-_.]?(\d{2})[-_.]?(\d{2})[ T_-]'
                    r'(\d{2})[-_.]?(\d{2})(?:[-_.]?(\d{2}))?(?!\d)',stem)
    if match:
        try:return '',datetime(*(int(v or 0) for v in match.groups()))
        except ValueError:pass
    return '',None


def recording_time(t):
    """Prefer the recorder's local wall clock, including sub-second file splits."""
    source=Path(t.get('source',''))
    room,at=filename_time(source.stem)
    if at:return room,at
    # Use the import snapshot, avoiding disk or disconnected network drives on repaint.
    stamp=t.get('identity')
    if isinstance(stamp,(tuple,list)) and len(stamp)==3 and isinstance(stamp[2],int) and stamp[2]>0:
        try:return '',datetime.fromtimestamp(stamp[2]/1e9)
        except (OverflowError,ValueError,OSError):pass
    return '',None


def recording_label(t):
    source=Path(t.get('source',''))
    room,at=recording_time(t)
    when=at.strftime('%m/%d %H:%M') if at else ''
    folder=re.fullmatch(r'(\d+)\s*-\s*(.+)',source.parent.name)
    if room and folder and folder[1]==room:
        return room,when,folder[2].strip()
    return room,when,''


def room_names(tasks):
    # Never infer credit from another clip, a title, or a conflicting room.
    names={}
    for t in tasks:
        if t['kind']!='recording':continue
        room,_,folder=recording_label(t)
        label=c.byline(t).strip() or folder
        if room and label:names.setdefault(room,set()).add(label)
    return {room:next(iter(group)) for room,group in names.items() if len(group)==1}


def recording_key(stamp):
    if not stamp or len(stamp)!=3 or not stamp[0]:
        return None
    return os.path.normcase(os.path.normpath(stamp[0])),stamp[1],stamp[2]


def recording_groups(tasks):
    # Use resolved paths saved at import. Never stat offline drives while painting.
    groups={}
    parents={t.get('parent_id') for t in tasks}
    for t in tasks:
        if t.get('kind')=='recording':
            key=recording_key(t.get('identity'))
            if key:
                groups.setdefault(key,[]).append(t)
    def rank(t):
        return (t['id'] in parents,len(t.get('candidates') or []),bool(t.get('transcript')),
                bool(t.get('pinned')),bool(t.get('artist')),bool(t.get('project_name')))
    for group in groups.values():
        if len(group)>1:
            group.sort(key=rank,reverse=True)
    return groups


def ordered(tasks):
    # Preserve independent products' positions, pin groups and child clip order.
    items=sorted(tasks,key=lambda t:(not t.get('pinned',False),
                                    t.get('suggested',t)['start'] if t['parent_id'] else -1))
    for pinned in (True,False):
        slots=[i for i,t in enumerate(items) if t['kind']=='recording' and bool(t.get('pinned'))==pinned]
        recordings=sorted((items[i] for i in slots),key=lambda t:recording_time(t)[1] or datetime.min,
                          reverse=True)
        for i,t in zip(slots,recordings):items[i]=t
    return items


def recycle_dialog(host, removed):
    dialog = QDialog(host)
    dialog.setWindowTitle('项目回收站')
    dialog.resize(620, 460)
    box = QVBoxLayout(dialog)
    box.addWidget(QLabel('勾选需要恢复的项目。若所属录播也在回收站，会一并恢复。'))
    tree = QTreeWidget()
    tree.setHeaderLabels(['项目名称', '类型', '主播', '状态'])
    tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
    tree.setRootIsDecorated(False)
    tree.setAlternatingRowColors(True)
    box.addWidget(tree)
    items = {}
    for t in removed:
        item = QTreeWidgetItem([agent.project_name(t), KINDS[t['kind']], c.byline(t), t['state']])
        item.setToolTip(0, agent.project_name(t)+'\n'+t['source'])
        item.setCheckState(0, Qt.Unchecked)
        items[t['id']] = item
        tree.addTopLevelItem(item)

    def selected():
        return [key for key,item in items.items() if item.checkState(0)==Qt.Checked]

    def update():
        count = len(selected())
        restore.setText(f'恢复选中 ({count})')
        restore.setEnabled(count > 0)

    def toggle():
        state = Qt.Unchecked if len(selected())==len(items) else Qt.Checked
        with QSignalBlocker(tree):
            for item in items.values():
                item.setCheckState(0, state)
        update()

    restore = button('',dialog.accept,'primary')
    tree.itemChanged.connect(update)
    box.addLayout(row(button('全选 / 取消',toggle), 1,button('关闭',dialog.reject),restore))
    update()
    keys = selected() if dialog.exec()==QDialog.Accepted else []
    dialog.deleteLater()
    return keys


class AgentTree(ProjectTree):
    def __init__(self,chat):
        super().__init__()
        self.bindings = {Qt.Key_Delete: chat.delete_selected, Qt.Key_F2: chat.rename_selected,
                         Qt.Key_Escape: chat.stop_manage}
        self.toggle_all = chat.toggle_all

    def mousePressEvent(self,event):
        # In bulk mode the entire label toggles the box. Keep the branch arrow independent.
        point = event.position().toPoint()
        item = self.itemAt(point)
        if (item and event.button()==Qt.LeftButton and self.isColumnHidden(1)
                and self.visualItemRect(item).contains(point)):
            if item.flags() & Qt.ItemIsUserCheckable:
                self.setCurrentItem(item)
                state = Qt.Unchecked if item.checkState(0)==Qt.Checked else Qt.Checked
                item.setCheckState(0,state)
            return
        super().mousePressEvent(event)

    def keyPressEvent(self,event):
        if event.key()==Qt.Key_A and event.modifiers()==Qt.ControlModifier:
            self.toggle_all()
        elif event.key() in self.bindings and not event.modifiers():
            self.bindings[event.key()]()
        else:
            super().keyPressEvent(event)


class ProjectsMixin:
    def build_projects(self, side):
        self.managing = False
        self.undo_keys = []
        self.items = {}
        self.search = QLineEdit()
        self.search.setObjectName('search')
        self.search.setPlaceholderText('搜索项目、主播或状态')
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.filter)
        side.addWidget(self.search)
        self.count = QLabel('项目')
        self.count.setObjectName('section')
        self.fold = button('折叠', self.toggle_fold, 'railAction')
        self.manage = button('管理', self.toggle_manage, 'railAction')
        self.manage.setToolTip('勾选多个项目，批量移到回收站')
        side.addLayout(row(self.count, 1, self.fold, self.manage))
        tree = self.tree = AgentTree(self)
        tree.setObjectName('tasks')
        tree.setItemDelegateForColumn(0,ProjectItem(tree))
        tree.setMouseTracking(True)
        tree.setHeaderHidden(True)
        tree.setColumnCount(2)
        tree.header().setStretchLastSection(False)
        tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        tree.header().setSectionResizeMode(1, QHeaderView.Fixed)
        tree.header().setMinimumSectionSize(28)
        tree.setColumnWidth(1,32)
        tree.setIndentation(15)
        tree.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        tree.currentItemChanged.connect(self.select)
        tree.setExpandsOnDoubleClick(False)
        tree.itemDoubleClicked.connect(self.open_project)
        tree.setContextMenuPolicy(Qt.CustomContextMenu)
        tree.customContextMenuRequested.connect(self.context_menu)
        tree.itemChanged.connect(self.mark_family)
        tree.itemExpanded.connect(self.fold_label)
        tree.itemCollapsed.connect(self.fold_label)
        side.addWidget(tree,1)
        self.bulk = QWidget()
        self.all_btn = button('全选',self.toggle_all,'railAction')
        self.delete_btn = button('删除',self.delete_selected,'trashAction')
        line = row(self.all_btn,1,self.delete_btn)
        line.setContentsMargins(0,0,0,0)
        self.bulk.setLayout(line)
        self.bulk.hide()
        side.addWidget(self.bulk)
        self.trash = button('回收站',self.restore_removed,'plain')
        self.trash.setIcon(symbol('remove'))
        self.trash.setToolTip('恢复已删除的项目和对话')
        self.undo = button('撤销删除',lambda:self.restore_removed(self.undo_keys),'railAction')
        self.undo.hide()
        side.addLayout(row((self.trash,1),self.undo))

    def open_project(self,item,column):
        h=self.host
        if self.managing or h.busy or h.action or column!=0 or not h.t or h.t['id']!=item.data(0,KEY):
            return
        if h.t['kind']=='recording':
            if h.t['candidates']:
                self.submit('候选歌曲')
            else:
                self.input.setFocus()
        elif h.t['video'] or h.t['kind']=='product':
            self.submit('投稿资料')
        else:
            self.open_cut()

    def select(self, item, previous):
        if item and not self.managing and not self.host.busy:
            self.host.select_project(item.data(0,KEY))
            self.refresh(rebuild=False)

    def update_project(self, t, entry=None):
        item = self.items.get(t['id'])
        if item is None:
            return
        name = agent.project_name(t)
        info = [name,KINDS[t['kind']],c.byline(t),t['state']]
        label=c.byline(t).strip()
        detail=label or KINDS[t['kind']]
        when=hint=''
        if t['kind']=='recording':
            room,when,folder=recording_label(t)
            if not label:
                label=folder or self.room_labels.get(room,'')
                if label:hint=('目录提示' if folder else '同房间提示')+' · '+label+'（未绑定）'
            detail=when or label or '录播'
            info.extend([label,when])
        if entry is None:
            entry=(trail.recording(t,trail.children(t,self.host.tasks,self.host.cfg)) if t['kind']=='recording'
                   else trail.song(t,self.host.cfg))
        status=entry.label
        if t['kind']=='clip':
            detail = c.clock(t['start']).split('.')[0]
        info.append(status)
        if t['kind']!='recording':info.extend([PHASES[entry.phase],entry.stage])
        with QSignalBlocker(self.tree):
            item.setText(0, ('★ ' if t.get('pinned') else '')+name)
            summary='  ·  '.join(filter(None,dict.fromkeys(info)))
            tip=summary
            if t['kind']=='recording' and t.get('source'):
                source=Path(t['source'])
                summary+='  ·  '+source.name
                tip=source.name+'\n'+str(source.parent)+'\n'+tip
                if when and not filename_time(source.stem)[1]:tip+='\n时间取自导入时的文件修改日期'
                if t['id'] in self.same_source:
                    tip+='\n同一录播有多个项目，点「管理」查看全部'
                    summary+='  ·  重复录播'
                    if self.managing:
                        item.setText(0,'[同源] '+item.text(0))
                if hint:tip+='\n'+hint
                if item.childCount():tip+='\n'+entry.stage
            item.setData(0,KEY+3,summary)
            item.setToolTip(0,tip)
            if not self.managing:
                item.setData(0,KEY+1,(item.text(0),detail,'' if detail==status else status))
                item.setData(0,KEY+2,[entry.state(i) for i in range(5)])
            owner=t['artist'] or self.profile_aliases.get(label.casefold(),label)
            icon=self.host.badges.icon(owner,label) if label and not item.parent() else None
            item.setData(0,KEY+6,owner if icon else '')
            item.setData(0,KEY+4,when)
            item.setData(0,KEY+5,label if icon else '')
            item.setIcon(0,icon or symbol('record' if t['kind']=='recording' else 'song','#d3bc97'))

    def projects(self):
        h = self.host
        tree = self.tree
        self.same_source=set()
        self.folded_sources=set()
        parents={t.get('parent_id') for t in h.tasks}
        for group in recording_groups(h.tasks).values():
            if len(group)<2:continue
            self.same_source.update(t['id'] for t in group)
            # Keep every working branch accessible. Only fold unused imports.
            primary=group[0]
            if (any(t is h.t for t in group) and primary['id'] not in parents and
                    not any(primary.get(k) for k in ('pinned','candidates','transcript','project_name','notes','job','artist'))):
                primary=h.t
            for t in group:
                if (t['id'] not in parents and t is not primary and t is not h.t and
                        not any(t.get(k) for k in ('pinned','candidates','transcript','project_name','notes','job'))
                        and t.get('artist') in ('',group[0].get('artist'))):
                    self.folded_sources.add(t['id'])
        self.room_labels=room_names(h.tasks)
        self.profile_aliases={v['name'].strip().casefold():k for k,v in h.cfg.get('profiles',{}).items()
                              if v.get('name')}
        expanded = {k for k,v in self.items.items() if v.isExpanded()}
        checked = set(self.checked()) if self.managing else set()
        with QSignalBlocker(tree):
            tree.clear()
            self.items = {t['id']:QTreeWidgetItem() for t in h.tasks}
            summaries={}
            groups={}
            for t in ordered(h.tasks):
                key = t['id']
                if t['kind']!='recording':
                    summaries[key]=trail.song(t,h.cfg)
                    if t['kind']=='clip':
                        groups.setdefault(t['parent_id'],[]).append(summaries[key])
                item = self.items[key]
                item.setData(0,KEY,key)
                parent = self.items.get(t['parent_id'])
                if parent:
                    parent.addChild(item)
                else:
                    tree.addTopLevelItem(item)
            for t in h.tasks:
                key = t['id']
                item = self.items[key]
                self.update_project(t,summaries.get(key) or trail.recording(t,groups.get(key,())))
                if self.managing:
                    item.setCheckState(0,Qt.Checked if key in checked else Qt.Unchecked)
                else:
                    more = button('•••',lambda k=key:self.project_menu(k),'more')
                    more.setToolTip(item.toolTip(0)+'\n项目操作' if t['kind']=='recording' else '项目操作')
                    more.setAccessibleName(agent.project_name(t)+' 的项目操作')
                    more.setFocusPolicy(Qt.NoFocus)
                    tree.setItemWidget(item,1,more)
                item.setExpanded(key==self.expand_project or key in expanded)
            self.expand_project = None
            tree.setColumnHidden(1,self.managing)
            self.filter()
            if h.t:
                item = self.items[h.t['id']]
                if item.parent() and not self.managing:
                    item.parent().setExpanded(True)
                tree.setCurrentItem(item)
                if not item.isHidden() and not self.managing:
                    tree.scrollToItem(item)
        self.manage.setVisible(bool(h.tasks))
        self.fold.setVisible(any(v.childCount() for v in self.items.values()))
        self.fold_label()
        self.trash.setText(f'回收站    {h.store.removed_count()}')

    def filter(self):
        word = self.search.text().strip().casefold()
        self.matches = set()
        with QSignalBlocker(self.tree):
            for i in range(self.tree.topLevelItemCount()):
                parent = self.tree.topLevelItem(i)
                if not self.managing and parent.data(0,KEY) in self.folded_sources:
                    parent.setHidden(True)
                    continue
                match = word in (parent.data(0,KEY+3) or '').casefold()
                if match:
                    self.matches.add(parent.data(0,KEY))
                visible = match
                for j in range(parent.childCount()):
                    child = parent.child(j)
                    show = match or word in child.toolTip(0).casefold()
                    child.setHidden(not show)
                    if show:
                        self.matches.add(child.data(0,KEY))
                    visible |= show
                parent.setHidden(not visible)
                if word and visible:
                    parent.setExpanded(True)
            if self.managing:
                for k,item in self.items.items():
                    if k not in self.matches:
                        item.setCheckState(0,Qt.Unchecked)
                        item.setFlags(item.flags() & ~Qt.ItemIsUserCheckable)
                    else:
                        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        self.count.setText(('匹配' if word else '项目')+f'    {len(self.matches)}')
        self.fold_label()
        self.update_batch()

    def fold_label(self):
        self.fold.setText('折叠' if any(i.isExpanded() and i.childCount() for i in self.items.values()) else '展开')

    def toggle_fold(self):
        if self.fold.text()=='折叠':
            self.tree.collapseAll()
        else:
            self.tree.expandAll()

    def set_management(self,enabled):
        self.managing = enabled
        self.bulk.setVisible(enabled)
        self.manage.setText('完成' if enabled else '管理')
        for widget in (self.top,self.column,self.new_btn,self.import_btn,self.requests):
            widget.setEnabled(not enabled)

    def toggle_manage(self):
        self.set_management(not self.managing)
        self.projects()
        self.tree.setFocus()

    def stop_manage(self):
        if self.managing:
            self.toggle_manage()

    def checked(self):
        return [k for k,item in self.items.items() if k in self.matches and item.checkState(0)==Qt.Checked]

    def toggle_all(self):
        if not self.managing:
            self.toggle_manage()
        state = Qt.Unchecked if len(self.checked())==len(self.matches) else Qt.Checked
        with QSignalBlocker(self.tree):
            for key in self.matches:
                self.items[key].setCheckState(0,state)
        self.update_batch()

    def targets(self, keys):
        return [t for t in self.host.tasks if t['id'] in keys or t['parent_id'] in keys]

    def mark_family(self,item,column):
        if not self.managing:
            return
        state = item.checkState(0)
        with QSignalBlocker(self.tree):
            for i in range(item.childCount()):
                item.child(i).setCheckState(0,state)
            if item.parent() and state==Qt.Unchecked:
                item.parent().setCheckState(0,Qt.Unchecked)
        self.update_batch()

    def update_batch(self):
        if not self.managing:
            return
        checked = set(self.checked())
        count = len(self.targets(checked))
        self.all_btn.setText('取消全选' if checked and checked==self.matches else '全选')
        self.delete_btn.setText(f'删除 ({count})')
        self.delete_btn.setEnabled(bool(count))

    def rename_selected(self):
        if not self.managing and self.host.t and self.host.t['id'] in self.matches:
            self.submit('重命名项目')

    def context_menu(self, pos):
        item = self.tree.itemAt(pos)
        if item:
            self.project_menu(item.data(0,KEY),self.tree.viewport().mapToGlobal(pos))

    def project_menu(self,key,pos=None):
        h = self.host
        if self.managing or h.busy or h.action or key not in self.items:
            return
        item = self.items[key]
        self.tree.setCurrentItem(item)
        if pos is None:
            more = self.tree.itemWidget(item,1)
            pos = more.mapToGlobal(more.rect().bottomLeft())
        t = h.nodes[key]
        menu = QMenu(self)
        pin = menu.addAction('取消置顶' if t.get('pinned') else '置顶')
        choices={}
        name=item.data(0,KEY+5)
        owner=item.data(0,KEY+6)
        if owner and name:
            colors=menu.addMenu('主播首字颜色')
            selected=h.badges.color(owner,name)
            for i,(title,_,_) in enumerate(BADGE_COLORS):
                choice=colors.addAction(performer_icon(name,i),title+('  ✓' if i==selected else ''))
                choices[choice]=i
            colors.addSeparator()
            choices[colors.addAction('重新自动配色')]=-1
        rename = menu.addAction('重命名项目\tF2')
        folder = menu.addAction('打开目录')
        duplicate = menu.addAction('复制为新版本') if t['kind']!='recording' else None
        menu.addSeparator()
        remove = menu.addAction(symbol('remove','#cb4256'),'删除项目\tDel')
        result = menu.exec(pos)
        menu.deleteLater()
        if not result or h.t is not t or h.busy or h.action:
            return
        if result==pin:
            t['pinned'] = not t.get('pinned')
            h.persist()
            self.projects()
        elif result in choices:
            h.badges.color(owner,name,choose=choices[result])
            self.projects()
        elif result==rename:
            self.submit('重命名项目')
        elif result==folder:
            h.open_dir()
        elif result==duplicate:
            h.duplicate()
            self.search.clear()
            self.refresh()
        elif result==remove:
            self.delete_projects({key})

    def delete_selected(self):
        if self.managing:
            self.delete_projects(set(self.checked()))
        elif self.host.t and self.host.t['id'] in self.matches:
            self.delete_projects({self.host.t['id']})

    def delete_projects(self, keys):
        h = self.host
        if not keys or h.busy or h.action:
            return
        if getattr(h,'polling',False):
            return h.warn('正在核验投稿，请稍后重试。')
        targets = self.targets(keys)
        if not targets:
            return
        for t in targets:
            if t['state'] in c.ACTIVE:
                return h.warn(f'「{agent.project_name(t)}」正在上传或核验，请稍后再试。此次没有删除任何项目。')
        names = [agent.project_name(t) for t in targets if t['id'] in keys]
        extra = len(targets)-len(names)
        message = '、'.join(f'「{name}」' for name in names[:3])
        if len(names)>3:
            message += f' 等 {len(names)} 个选中项目'
        if extra:
            message += f'\n另含所选录播下的 {extra} 个关联单曲。'
        message += f'\n共 {len(targets)} 个项目移到回收站，可恢复项目和对话。\n保留原录播、成片、封面和 B 站稿件。'
        if not ask(h,'删除本地项目',message):
            return
        if h.busy or h.action or getattr(h,'polling',False):
            return h.warn('项目状态正在更新，未删除任何项目，请稍后重试。')
        h.persist()
        deleted = {t['id'] for t in targets}
        current = h.t['id'] if h.t else ''
        parent = h.t['parent_id'] if h.t else ''
        try:
            h.store.archive_projects(targets)
        except (sqlite3.Error,ValueError) as exc:
            return h.warn(str(exc))
        self.undo_keys = [t['id'] for t in targets]
        self.undo.show()
        h.tasks[:] = [t for t in h.tasks if t['id'] not in deleted]
        if current in deleted:
            h.t = None
        preferred = current if current not in deleted else parent
        index = next((i for i,t in enumerate(h.tasks) if t['id']==preferred),0)
        h.refresh_list(index)
        self.set_management(False)
        self.refresh()
        if not self.matches:
            self.search.clear()
        self.tree.setFocus()

    def restore_removed(self,keys=None):
        h = self.host
        if h.busy or h.action:
            return
        removed = h.store.removed_projects()
        if not removed:
            return h.warn('回收站为空。删除的本地项目会保留在这里。')
        if keys is None:
            keys = recycle_dialog(h,removed)
        if not keys or h.busy or h.action:
            return
        h.persist()
        try:
            restored = h.store.restore_projects(keys)
        except (sqlite3.Error,ValueError) as exc:
            return h.warn(str(exc))
        self.undo_keys = []
        self.undo.hide()
        h.tasks[:0] = restored
        h.refresh_list(next(i for i,t in enumerate(h.tasks) if t['id']==keys[0]))
        self.search.clear()
        self.set_management(False)
        self.refresh()
