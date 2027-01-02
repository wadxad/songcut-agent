"""Discover recordings in place. Only the UI thread commits new projects."""
import os
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
import time

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QDialog, QFileDialog, QHeaderView, QLabel, QLineEdit,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from . import core as c, performers
from .design import button, row

EXTENSIONS = {'.mkv','.mp4','.flv','.ts','.mov','.avi','.webm','.m4v'}
SETTING = 'recording_folders'


def key(path):
    return os.path.normcase(os.path.normpath(path))


def known_paths(tasks):
    return {key(p) for t in tasks for p in (t.get('source'),t.get('sample'),t.get('video'),
            (t.get('identity') or [None])[0] if t.get('kind')=='recording' else None) if p}


def recording_open(path):
    if os.name!='nt':
        return False
    # Refuse an existing writer even when it has paused long enough to look stable.
    import ctypes
    from ctypes import wintypes
    lib=ctypes.WinDLL('kernel32',use_last_error=True)
    open_file=lib.CreateFileW
    open_file.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,
                        wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
    open_file.restype=wintypes.HANDLE
    handle=open_file(str(path),0x80000000,1,None,3,0,None)
    if handle==wintypes.HANDLE(-1).value:
        return True
    lib.CloseHandle(wintypes.HANDLE(handle))
    return False


def scan(roots,known,exclude,stop=lambda:False):
    seen=set(known)
    # Windows can return both 8.3 filenames and canonical paths for the same file.
    for path in known:
        if '~' in path:
            try:seen.add(key(Path(path).resolve()))
            except (OSError,RuntimeError):pass
    exclude={Path(p).resolve() for p in exclude}
    found=[]
    reports={}
    for root in roots:
        if stop():break
        counts=dict(total=0,new=0,pending=0,errors=0)
        def failed(_):
            counts['errors']+=1
        try:
            base=Path(root).resolve(strict=True)
            if not base.is_dir():raise OSError
        except (OSError,RuntimeError):
            reports[root]='目录不可用，稍后重试'
            continue
        if any(base.is_relative_to(p) for p in exclude):
            reports[root]='已跳过输出或缓存目录'
            continue
        for folder,dirs,files in os.walk(base,onerror=failed):
            if stop():return [],{}
            current=Path(folder)
            keep=[]
            for name in dirs:
                child=current/name
                if name.startswith(('.','$')) or name.casefold() in ('system volume information','@eadir'):
                    continue
                try:
                    if child not in exclude and not child.is_symlink() and not getattr(os.path,'isjunction',lambda _:False)(child):
                        keep.append(name)
                except OSError:failed(None)
            dirs[:]=keep
            for name in files:
                if stop():return [],{}
                file=current/name
                if (file.suffix.lower() not in EXTENSIONS or name.startswith(('.','~')) or
                        file.stem.lower().endswith(('.part','.tmp','.download','.partial',' - 带声小样'))):
                    continue
                counts['total']+=1
                if key(file) in seen:continue
                seen.add(key(file))
                try:
                    if file.is_symlink():continue
                    stamp=c.stamp(file)
                    if not stamp[1] or time.time_ns()-stamp[2]<60_000_000_000 or recording_open(file):
                        counts['pending']+=1
                        continue
                    meta=c.probe(file)
                    if stamp!=c.stamp(file) or recording_open(file):
                        counts['pending']+=1
                        continue
                    found.append((stamp,meta))
                    counts['new']+=1
                except (ValueError,OSError,RuntimeError,KeyError,TypeError):
                    failed(None)
        info=f"{counts['total']} 个视频 · 新增 {counts['new']}"
        if counts['pending']:info+=f" · 等待写完 {counts['pending']}"
        if counts['errors']:info+=f" · 跳过 {counts['errors']}"
        reports[root]=info
    return sorted(found,key=lambda pair:pair[0][2],reverse=True),reports


class Library:
    def __init__(self,host):
        self.host=host
        self.dialog=None
        self.results=SimpleQueue()
        self.reports={}
        self.busy=False
        self.closed=False
        self.generation=0
        self.timer=QTimer(host)
        self.timer.timeout.connect(self.refresh)
        self.poll=QTimer(host)
        self.poll.timeout.connect(self.collect)
        self.timer.start(60000)
        self.display()
        if self.roots:QTimer.singleShot(500,self.refresh)

    @property
    def roots(self):
        return self.host.cfg.get(SETTING,[])

    def close(self):
        self.closed=True
        self.timer.stop()
        self.poll.stop()

    def change(self,roots):
        cfg=dict(self.host.cfg,recording_folders=roots)
        self.host.store.save('settings',cfg)
        self.host.cfg=cfg
        self.generation+=1
        self.refresh()
        self.display()

    def add(self,text):
        path=Path(text.strip().strip('"')).expanduser()
        if not path.is_absolute() or '\n' in text or '\r' in text:
            raise ValueError('请输入完整的录播文件夹路径。')
        path=os.path.normpath(path)
        if key(path) in map(key,self.roots):
            self.refresh()
            return '已添加过这个文件夹，正在刷新。'
        self.change([*self.roots,path])
        return '已添加录播文件夹，正在后台扫描。新录播会出现在左侧项目中。'

    def known(self):
        return known_paths(self.host.tasks+self.host.store.removed_projects())

    def refresh(self):
        if self.closed or not self.roots or self.busy:return
        roots=list(self.roots)
        known=self.known()
        exclude={Path(self.host.cfg['output']),c.CACHE,c.HOME,c.MODELS,c.CONFIG}
        generation=self.generation
        def worker():
            try:
                result=scan(roots,known,exclude,lambda:self.closed or generation!=self.generation)
            except Exception:
                result=[],{r:'暂时无法扫描，稍后重试' for r in roots}
            self.results.put((generation,result))
        self.busy=True
        self.display()
        self.poll.start(300)
        Thread(target=worker,daemon=True,name='recording-folders').start()

    def collect(self):
        h=self.host
        if self.closed or h.busy or h.action not in (None,'recording_folder') or h.chat.managing:return
        try:generation,(found,reports)=self.results.get_nowait()
        except Empty:return
        self.poll.stop()
        self.busy=False
        if generation!=self.generation:
            self.refresh()
            self.display()
            return
        self.reports=reports
        new=[]
        known=self.known()
        for stamp,meta in found:
            path=stamp[0]
            if key(path) in known:continue
            artist=performers.identify(h.cfg,h.performers,path,meta.pop('performer',''))
            new.append(c.task(kind='recording',source=path,identity=stamp,artist=artist,
                              end=meta['duration'],**meta))
        if new:
            h.store.save_many([(t['id'],t) for t in reversed(new)])
            h.tasks[:0]=new
            h.nodes.update({t['id']:t for t in new})
            if h.t is None:
                from .projects import ordered
                h.select_project(ordered(new)[0]['id'])
                h.chat.refresh()
            else:
                h.chat.projects()
        self.display()
        if self.dialog:
            self.message.setText(f'扫描完成，新增 {len(new)} 个录播项目。' if new else
                                 '扫描完成，没有新增项目。未就绪的录播会在下次扫描时重试。')

    def display(self):
        n=len(self.roots)
        btn=self.host.chat.folders_btn
        btn.setText(('正在扫描…' if self.busy else f'录播文件夹  {n}') if n else '添加文件夹')
        btn.setToolTip('添加或管理录播目录，自动检索子文件夹。不会移动文件或启动歌切。')
        if self.dialog:
            self.tree.clear()
            for path in self.roots:
                status='正在扫描…' if self.busy else self.reports.get(path,'等待扫描')
                item=QTreeWidgetItem([path,status])
                item.setToolTip(0,path)
                item.setToolTip(1,status)
                self.tree.addTopLevelItem(item)
            self.remove_btn.setEnabled(False)
            self.reload_btn.setEnabled(bool(n) and not self.busy)

    def show(self):
        dialog=self.dialog=QDialog(self.host)
        dialog.setWindowTitle('录播文件夹 · 声帧 Agent')
        dialog.resize(720,365)
        dialog.setStyleSheet("""
            QDialog,QLabel {background:#1b1d21;color:#dddfe3;}
            QLineEdit,QTreeWidget {background:#24272d;color:#f1f1f2;
                border:1px solid #383d46;border-radius:6px;padding:6px;}
            QHeaderView::section {color:#dac19a;background:#292c31;border:none;padding:7px 5px;}
            QTreeWidget::item {height:36px;}
            QTreeWidget::item:selected {background:#39332c;color:#f4d5a3;}
            QPushButton {background:#2c3036;color:#edeff1;border:1px solid #444952;padding:7px 12px;border-radius:6px;}
            QPushButton:hover {border-color:#dfbf8b;} QPushButton:disabled {color:#818895;}
            QPushButton#addSource {background:#dfbf8b;color:#201e1a;font-weight:bold;}
        """)
        box=QVBoxLayout(dialog)
        box.setContentsMargins(18,18,18,18)
        box.setSpacing(12)
        box.addWidget(QLabel('添加一次，启动时和每分钟自动查找子目录里的新录播。只建项目，不会自动歌切或上传。'))
        field=QLineEdit()
        field.setPlaceholderText('粘贴录播文件夹路径，按回车添加')
        field.setClearButtonEnabled(True)
        self.message=message=QLabel('移除路径只停止扫描，已建项目和原文件都会保留。')
        def add():
            try:message.setText(self.add(field.text()))
            except (OSError,ValueError) as exc:
                message.setText(str(exc))
                return
            field.clear()
        def browse():
            path=QFileDialog.getExistingDirectory(dialog,'添加录播文件夹')
            if path:
                field.setText(path)
                add()
        def remove():
            current=self.tree.currentItem()
            if current:
                self.change([p for p in self.roots if p!=current.text(0)])
                message.setText('已停止扫描该目录，原文件和项目已保留。')
        box.addLayout(row((field,1),button('浏览并添加',browse),button('添加',add,'addSource')))
        field.returnPressed.connect(add)
        self.tree=QTreeWidget()
        self.tree.setHeaderLabels(['录播文件夹','最近扫描'])
        self.tree.setRootIsDecorated(False)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0,QHeaderView.Stretch)
        self.tree.setColumnWidth(1,283)
        self.tree.setTextElideMode(Qt.ElideMiddle)
        message.setWordWrap(True)
        box.addWidget(self.tree,1)
        self.remove_btn=button('移除路径',remove)
        self.tree.itemSelectionChanged.connect(lambda:self.remove_btn.setEnabled(bool(self.tree.selectedItems())))
        self.reload_btn=button('立即刷新',self.refresh)
        box.addLayout(row((message,1),self.remove_btn,self.reload_btn,button('完成',dialog.accept)))
        for btn in dialog.findChildren(type(self.remove_btn)):btn.setAutoDefault(False)
        field.setFocus()
        self.display()
        dialog.exec()
        self.dialog=None
        dialog.deleteLater()
