"""Song artwork stays beside the conversation, independent of the message log."""
from pathlib import Path

from PySide6.QtCore import Qt, QSize, QSignalBlocker
from PySide6.QtGui import QImageReader, QIcon, QPixmap
from PySide6.QtWidgets import (
    QFrame, QVBoxLayout, QHBoxLayout, QLabel, QSizePolicy, QComboBox, QToolButton,
    QScrollArea, QWidget, QDialog,
)

from . import pictures, agent, cover_design
from .design import button, row


def label(text,kind='sub'):
    obj=QLabel()
    obj.setObjectName(kind)
    obj.setTextFormat(Qt.PlainText)
    obj.setText(text)
    return obj


class Canvas(QLabel):
    def __init__(self):
        super().__init__()
        self.setAlignment(Qt.AlignCenter)
        self.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Ignored)
        self.setStyleSheet('background:#131518;color:#abaeb8;border-radius:9px;')
        self.original=QPixmap()

    def display(self,path):
        self.clear()
        self.original=cover_design.thumbnail(Path(path),2200) if path else QPixmap()
        if self.original.isNull():
            self.setText('图片不可用')
        self.fit()

    def fit(self):
        if not self.original.isNull() and self.width()>1 and self.height()>1:
            self.setPixmap(self.original.scaled(self.size(),Qt.KeepAspectRatio,Qt.SmoothTransformation))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.fit()


class Gallery(QFrame):
    def __init__(self,chat):
        super().__init__()
        self.chat=chat
        self.setObjectName('desk')
        self.setMinimumWidth(365)
        self.project=None
        self.key=''
        self.pics=[]
        self.thumbs={}
        self.signature=None
        outer=QVBoxLayout(self)
        outer.setContentsMargins(18,18,18,15)
        outer.setSpacing(12)
        self.count=label('','tag')
        self.songs=QComboBox()
        self.songs.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        self.songs.activated.connect(self.switch)
        self.name=label('','title')
        self.name.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        outer.addLayout(row(label('歌曲图片','deskTitle'),self.count,1,(self.name,2),(self.songs,2)))
        self.title=label('','title')
        self.size_label=label('')
        self.compare=button('对比上一版',lambda:None,'edge')
        self.compare.setCheckable(True)
        self.compare.toggled.connect(self.comparison)
        self.enlarge=button('放大',self.zoom,'edge')
        outer.addLayout(row(self.title,self.size_label,1,self.compare,self.enlarge))
        self.old=Canvas()
        self.now=Canvas()
        self.old.hide()
        self.now.setCursor(Qt.PointingHandCursor)
        self.now.setToolTip('点击放大')
        self.now.mousePressEvent=lambda event:self.zoom()
        outer.addLayout(row((self.old,1),(self.now,1)),1)
        self.note=label('')
        self.note.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.edit=button('改这张',self.edit_prompt,'gold')
        outer.addLayout(row((self.note,1),self.edit))
        self.scroll=QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFixedHeight(114)
        strip=QWidget()
        strip.setObjectName('film')
        strip.setStyleSheet("""
            QWidget#film {background:#202227;}
            QToolButton {background:#282b30;color:#c2c4ca;border:1px solid #34373d;
                         border-radius:7px;font-size:12px;padding:3px;}
            QToolButton:hover {background:#35383f;border-color:#81735e;}
            QToolButton:checked {color:#f1d29c;background:#39342d;border:2px solid #ddbb85;}
        """)
        self.cards=QHBoxLayout(strip)
        self.cards.setContentsMargins(0,0,0,0)
        self.cards.setSpacing(8)
        self.cards.setAlignment(Qt.AlignLeft|Qt.AlignTop)
        self.scroll.setWidget(strip)
        outer.addWidget(self.scroll)
        self.hide()

    def switch(self,index):
        host=self.chat.host
        key=self.songs.itemData(index)
        if not host.busy and not host.action and key in host.nodes:
            host.select_project(key)
            self.chat.refresh()

    def refresh(self,t):
        pics=pictures.items(t)
        key=t['id'] if t else None
        changed=key!=self.project
        if changed:self.key=''
        self.project=key
        self.setVisible(bool(pics))
        self.songs.clear()
        if pics:
            songs=pictures.siblings(self.chat.host)
            for song in songs:
                self.songs.addItem(agent.project_name(song),song['id'])
            self.songs.setCurrentIndex(self.songs.findData(key))
            self.songs.setVisible(len(songs)>1)
            self.name.setVisible(len(songs)<=1)
            self.name.setText(agent.project_name(t))
            self.name.setToolTip(self.name.text())
            self.name.setAlignment(Qt.AlignRight|Qt.AlignVCenter)
            self.edit.setVisible(not t['locked'])
        signature=(key,tuple((p,mtime(p.path)) for p in pics))
        if signature!=self.signature:
            self.signature=signature
            self.pics=pics
            self.count.setText(str(len(pics))+' 张')
            for thumb in self.thumbs.values():
                self.cards.removeWidget(thumb)
                thumb.hide()
                thumb.deleteLater()
            self.thumbs={}
            for p in pics:
                thumb=QToolButton()
                thumb.setText(p.label)
                thumb.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
                thumb.setIcon(QIcon(cover_design.thumbnail(Path(p.path),180)))
                thumb.setFixedHeight(91)
                thumb.setCursor(Qt.PointingHandCursor)
                thumb.setCheckable(True)
                thumb.clicked.connect(lambda checked=False,k=p.key:self.select(k))
                self.cards.addWidget(thumb)
                self.thumbs[p.key]=thumb
            self.fit_cards()
            if pics:
                self.select(self.key if self.key in self.thumbs else pics[0].key, automatic=True)
            else:
                self.key=''
                self.now.clear()
                self.now.original=QPixmap()
                self.compare.setChecked(False)
        if pics:
            self.hint()
        return bool(pics)

    def fit_cards(self):
        if not self.thumbs:return
        width=(self.scroll.viewport().width()+8)//len(self.thumbs)-8
        width=min(130,max(73,width))
        for thumb in self.thumbs.values():
            thumb.setFixedWidth(width)
            thumb.setIconSize(QSize(width-12,58))
        self.cards.activate()
        if self.key in self.thumbs:
            self.scroll.ensureWidgetVisible(self.thumbs[self.key],4,0)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self.fit_cards()

    def hint(self):
        self.chat.picture_context.setText('当前图片   ·   '+self.thumbs[self.key].text()+'    ×')

    def activate(self):
        self.chat.picture_focus=True
        self.chat.picture_context.show()
        self.chat.update_guide()

    def select(self,key,*,automatic=False):
        if key not in self.thumbs:return
        self.key=key
        self.pic=next(p for p in self.pics if p.key==key)
        p=self.pic
        self.title.setText(p.label)
        size=QImageReader(p.path).size()
        self.size_label.setText(f'{size.width()} × {size.height()}' if size.isValid() else '')
        self.now.display(p.path)
        self.compare.setVisible(bool(p.previous))
        self.enlarge.setEnabled(not self.now.original.isNull())
        self.compare.setChecked(False)
        self.comparison(False)
        for k,thumb in self.thumbs.items():
            with QSignalBlocker(thumb):
                thumb.setChecked(k==key)
        self.cards.activate()
        self.scroll.ensureWidgetVisible(self.thumbs[key],8,0)
        self.hint()
        if not automatic:self.activate()

    def comparison(self,enabled):
        old=self.pic.previous if enabled else None
        self.old.setVisible(bool(old))
        self.old.display(old[0] if old else '')
        self.compare.setText('结束对比' if old else '对比上一版')
        if old:
            self.note.setText('左侧为上一版，右侧为当前图。说「撤销改图」可恢复。')
        else:
            self.note.setText('点下方选图，点大图放大查看。' if self.chat.host.t['locked'] else
                              '选中一张图，直接告诉助手怎么改。')

    def edit_prompt(self):
        if not self.chat.host.busy:
            self.activate()
            self.chat.fill_prompt(self.pic.label+'：')
            self.chat.input.setFocus()

    def zoom(self):
        if self.now.original.isNull():return
        dialog=QDialog(self)
        dialog.setWindowTitle(self.pic.label+'   ·   '+self.size_label.text())
        dialog.setStyleSheet('QDialog {background:#131518;}')
        layout=QHBoxLayout(dialog)
        for canvas in ([self.old,self.now] if self.compare.isChecked() else [self.now]):
            view=Canvas()
            view.original=canvas.original
            view.mousePressEvent=lambda event:dialog.accept()
            layout.addWidget(view)
        bounds=dialog.screen().availableGeometry()
        dialog.resize(round(bounds.width()*.9),round(bounds.height()*.86))
        dialog.exec()
        dialog.deleteLater()


def mtime(path):
    try:return Path(path).stat().st_mtime_ns
    except OSError:return None
