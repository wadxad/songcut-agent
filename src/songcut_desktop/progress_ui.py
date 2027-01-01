"""The compact milestone strip stays in the conversation during edits and jobs."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                               QPushButton, QSizePolicy, QVBoxLayout)
from . import next_steps as ns, project_progress as progress


class Milestones(QFrame):
    def __init__(self,chat):
        super().__init__()
        self.chat=chat
        self.key=None
        self.opened=None
        self.setObjectName('nextGuide')
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Minimum)
        self.stack=QVBoxLayout(self)
        self.stack.setSpacing(6)
        self.stack.setContentsMargins(10,9,10,9)
        line=QHBoxLayout()
        line.setSpacing(4)
        self.stack.addLayout(line)
        self.buttons=[]
        for i,name in enumerate(ns.PHASES):
            btn=QPushButton(name)
            btn.setObjectName('phase')
            btn.setCursor(Qt.PointingHandCursor)
            btn.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
            btn.setCheckable(True)
            btn.clicked.connect(lambda on,i=i:self.inspect(i if on else None))
            line.addWidget(btn,1)
            self.buttons.append(btn)
        self.note=QLabel()
        self.note.setObjectName('stepTip')
        self.note.setTextFormat(Qt.PlainText)
        self.note.setWordWrap(True)
        self.note.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.note.setMaximumHeight(62)
        self.note.hide()
        self.stack.addWidget(self.note)
        self.list=QListWidget()
        self.list.setObjectName('phaseList')
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setCursor(Qt.PointingHandCursor)
        self.list.itemClicked.connect(self.open_song)
        self.list.itemActivated.connect(self.open_song)
        self.list.hide()
        self.stack.addWidget(self.list)

    def open_song(self,item):
        h=self.chat.host
        if h.busy or h.action or self.chat.managing or not h.t or h.t['kind']!='recording':
            return
        key=item.data(Qt.UserRole)
        child=h.nodes.get(key)
        if not child or child['parent_id']!=h.t['id'] or key not in self.chat.items:
            return
        target=self.chat.items[key]
        if target.isHidden():
            self.chat.search.clear()
        target.parent().setExpanded(True)
        self.chat.tree.setCurrentItem(target)
        self.chat.tree.scrollToItem(target)

    def refresh(self,phase):
        t=self.chat.host.t
        key=t and t['id']
        if self.key!=key or phase!=getattr(self,'phase',None):
            self.opened=None
            self.key=key
        rows=self.chat.family
        self.info=progress.details(t,rows,self.chat.picker.selected() if self.chat.picker else ())
        self.phase=phase
        self.finished=bool(t and (t['state']=='已登记发布' or
                                  rows and all(r.finished for r in rows) and phase==4))
        self.product=bool(t and t['kind']=='product')
        self.paint_track()
        self.inspect(self.opened)

    def paint_track(self,active=None):
        phase=self.phase if active is None else active
        rows=self.chat.family
        for i,btn in enumerate(self.buttons):
            subset=progress.group(rows,i)
            state=('skip' if self.product and i in (1,2,3) else
                   'done' if (self.finished and active is None) or i<phase else
                   'now' if i==phase else 'pending' if subset else 'later')
            text=ns.PHASES[i]
            if subset:
                text+=f' {len(subset)}'
            elif state=='done':
                text='✓ '+text
            elif state=='skip':
                text='– '+text
            btn.setText(text)
            if btn.property('state')!=state:
                btn.setProperty('state',state)
                btn.style().unpolish(btn)
                btn.style().polish(btn)
            status={'done':'已完成','skip':'已跳过','now':'当前','pending':'有单曲','later':'后续'}[state]
            btn.setAccessibleName(f'{ns.PHASES[i]}，{status}，查看阶段详情')
            btn.setToolTip(status+'  ·  '+self.info[i]+'\n点击展开或收起详情')

    def inspect(self,index):
        self.opened=index
        for i,btn in enumerate(self.buttons):
            btn.setChecked(i==index)
        self.list.clear()
        self.note.setVisible(index is not None)
        subset=progress.group(self.chat.family,index) if index is not None else []
        self.list.setVisible(bool(subset))
        self.chat.compose_state()
        if index is None:
            return
        self.note.setText(self.info[index])
        self.note.setToolTip(self.info[index])
        for row in sorted(subset,key=lambda r:r.finished):
            item=QListWidgetItem(row.label+'    '+row.name)
            item.setData(Qt.UserRole,row.key)
            item.setToolTip(row.name+'  ·  '+row.stage)
            self.list.addItem(item)
        if subset:
            self.list.setFixedHeight(min(3,len(subset))*self.list.sizeHintForRow(0)+6)

    def running(self,busy):
        if not hasattr(self,'phase'):
            return
        self.setEnabled(not busy)
        if busy:
            self.inspect(None)
            h=self.chat.host
            action=getattr(getattr(h,'step',None),'action',None) or h.action
            phase=(2 if h.project_batch else 4 if action in
                   ('publish','check','verify','resume','upload_draft','preflight','titles') else
                   3 if action in ('export','raw') else self.phase)
            self.paint_track(phase)
        else:
            self.paint_track()
