"""Title selection, cover artwork and the submission bar."""
from PySide6.QtCore import QRectF, QPointF
from PySide6.QtGui import QPainterPath, QLinearGradient, QPen, QImage, QFontMetrics
from PySide6.QtCore import Qt, QRect, QSize
from PySide6.QtGui import QColor, QFont, QPainter, QPixmap
from PySide6.QtWidgets import (
    QPlainTextEdit, QWidget, QSizePolicy, QStyledItemDelegate, QStyle, QListView,
    QAbstractItemView, QVBoxLayout, QBoxLayout,
)
from .design import label, button, heading, symbol, card, arrange, row, page
from . import core as c
from . import cover_design as artwork


def portrait(path, size):
    pix = artwork.thumbnail(path, size)
    if not pix.hasAlphaChannel():
        return pix
    # Transparent margins in the full-size character sheets can be very large.
    image = pix.toImage().convertToFormat(QImage.Format_RGBA8888)
    alpha = c.Image.frombytes('RGBA', (image.width(), image.height()),
                              bytes(image.constBits())).getchannel('A')
    box = alpha.point(lambda a: 255 if a > 18 else 0).getbbox()
    if not box:
        return pix
    x, y, right, bottom = box
    return pix.copy(x, y, right - x, bottom - y)


def tile(path):
    pix = portrait(path, 320)
    if pix.isNull():
        return pix
    side = min(pix.height(), pix.width())
    return pix.copy((pix.width()-side)//2, 0, side, side)


class TitleInput(QPlainTextEdit):
    """Wrap long titles for display while keeping a single line for posting."""
    def __init__(self):
        super().__init__()
        self.setTabChangesFocus(True)
        self.document().setDocumentMargin(2)

    def text(self):
        return self.toPlainText()

    def setText(self, text):
        self.setPlainText(text)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Enter, Qt.Key_Return):
            self.focusNextChild()
        else:
            super().keyPressEvent(event)

    def insertFromMimeData(self, source):
        self.insertPlainText(' '.join(source.text().splitlines()))


class CoverPreview(QWidget):
    """Read-only illustration. Never assign the mockup to a project's cover."""
    def __init__(self):
        super().__init__()
        self.final = QPixmap()
        self.person = QPixmap()
        self.scene = QPixmap()
        self.inputs = None
        self.song = self.artist = ''
        self.left = self.local = self.missing = False
        self.setMinimumSize(130, 148)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Expanding)

    def set_file(self, path):
        self.final = artwork.thumbnail(path, 1100) if path else QPixmap()
        self.missing = bool(path and self.final.isNull())
        self.setToolTip(path or '排版示意仅供参考，不会作为投稿封面。')
        self.update()

    def draft(self, t, gallery, key):
        policy = c.art_policy(t)
        self.local = policy == c.LOCAL
        self.left = policy != c.PORTRAIT and t['placement'] == '人物在左'
        self.song, self.artist = t['song'], t['artist']
        ref = artwork.reference(t)
        if not ref and gallery.count():
            ref = gallery.item(0).data(Qt.UserRole)
        # A design sheet may contain several poses and a color chart.
        if policy == c.PORTRAIT:
            ref = ''
        scene = t['background'] if policy == c.COMPOSE else ''
        inputs = (ref, scene, self.local, key)
        if self.inputs != inputs:
            self.inputs = inputs
            self.person = portrait(ref, 760) if ref and not self.local else QPixmap()
            self.scene = artwork.thumbnail(scene, 960) if scene else QPixmap()
        self.update()

    def paintEvent(self, event):
        q = QPainter(self)
        q.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        scale = min(self.width()/800, self.height()/600)
        q.translate((self.width()-800*scale)/2, (self.height()-600*scale)/2)
        q.scale(scale, scale)
        rect = QRectF(0, 0, 800, 600)
        clip = QPainterPath()
        clip.addRoundedRect(rect, 28, 28)
        q.setClipPath(clip)
        if not self.final.isNull():
            q.fillRect(rect, QColor('#f3f3fa'))
            size = self.final.size().scaled(800, 600, Qt.KeepAspectRatio)
            q.drawPixmap((800-size.width())//2, (600-size.height())//2,
                         size.width(), size.height(), self.final)
        elif self.local or self.missing:
            q.fillRect(rect, QColor('#f3f1fc'))
            q.setPen(QColor('#7363b6'))
            q.setFont(self.font_at(44))
            q.drawText(rect, Qt.AlignCenter, '请重新导入封面' if self.missing else '导入 4∶3 封面')
        else:
            self.illustrate(q, rect)
        q.end()

    def font_at(self, size, bold=False):
        font = self.font()
        font.setPixelSize(size)
        font.setBold(bold)
        return font

    def illustrate(self, q, rect):
        q.save()
        if self.left:
            q.translate(800, 0)
            q.scale(-1, 1)
        if self.scene.isNull():
            sky = QLinearGradient(100, 0, 540, 600)
            for pos, color in [(0,'#58477e'), (.44,'#bc82ad'), (.72,'#ffbfaa'), (1,'#ffdfc2')]:
                sky.setColorAt(pos, QColor(color))
            q.fillRect(rect, sky)
            q.setPen(Qt.NoPen)
            q.setBrush(QColor('#ffe1c8'))
            q.drawEllipse(398, 62, 345, 345)
            q.setBrush(Qt.NoBrush)
            for i in range(6):
                q.setPen(QPen(QColor(255,240,224,140-i*20), 2))
                q.drawEllipse(QPointF(571,235), 194+i*19, 194+i*19)
            for i, color in enumerate(('#c47f98','#965f90','#624578','#443462')):
                path = QPainterPath(QPointF(0, 324+i*63))
                path.cubicTo(240, 300+i*70, 290, 560+i*12, 800, 274+i*69)
                path.lineTo(800,600)
                path.lineTo(0,600)
                q.fillPath(path, QColor(color))
        q.restore()
        if not self.scene.isNull():
            sz = self.scene.size().scaled(800,600,Qt.KeepAspectRatioByExpanding)
            q.drawPixmap((800-sz.width())//2,(600-sz.height())//2,sz.width(),sz.height(),self.scene)
            q.fillRect(rect,QColor(20,18,42,85))
        if not self.person.isNull():
            size = self.person.size().scaled(570, 710, Qt.KeepAspectRatio)
            x = (205 if self.left else 595) - size.width()//2
            q.drawPixmap(x, max(40, 610-size.height()), size.width(), size.height(), self.person)
        else:
            q.setPen(Qt.NoPen)
            center = QPointF(209 if self.left else 591,303)
            q.setBrush(QColor('#30263f'))
            q.drawEllipse(center,174,174)
            q.setBrush(Qt.NoBrush)
            q.setPen(QPen(QColor('#514162'),2))
            for radius in range(84,172,9):
                q.drawEllipse(center,radius,radius)
            q.setBrush(QColor('#ffc4ad'))
            q.drawEllipse(center,70,70)
            q.setBrush(QColor('#493354'))
            q.drawEllipse(center,13,13)
        x = 423 if self.left else 54
        q.setPen(QColor('#fff5ea'))
        q.setFont(self.font_at(24, True))
        q.drawText(x, 108, 'L I V E    /    C O V E R')
        name = self.song or '歌名'
        split = (len(name)+1)//2 if len(name)>3 else len(name)
        font = self.font_at(126, True)
        while QFontMetrics(font).horizontalAdvance(name[:split]) > 325 and font.pixelSize()>40:
            font.setPixelSize(font.pixelSize()-4)
        q.setFont(font)
        metrics = QFontMetrics(font)
        for i, part in enumerate((name[:split],name[split:])):
            q.drawText(x, 272+i*136, metrics.elidedText(part,Qt.ElideRight,340))
        q.setPen(QPen(QColor('#fff5ea'),4))
        q.drawLine(x,467,x+55,467)
        q.setFont(self.font_at(37, True))
        q.drawText(x,536,QFontMetrics(q.font()).elidedText(self.artist,Qt.ElideRight,324))


class TitleRows(QStyledItemDelegate):
    def __init__(self, w):
        super().__init__(w.titles)
        self.w = w

    def parts(self, value):
        first, sep, last = value.partition('｜')
        if sep and last.strip():
            return first.strip(), last.strip()
        return '', value

    def sizeHint(self, opt, index):
        width = self.w.titles.viewport().width()
        prefix, body = self.parts(index.data())
        bounds = opt.fontMetrics.boundingRect(QRect(0,0,max(100,width-56),1000),
                                              Qt.TextWrapAnywhere, body)
        compact = self.w.height()<830
        pad = 12 if compact else 32
        if prefix:
            pad += 19 if compact else 22
        return QSize(0, max(46, bounds.height()+pad))

    def paint(self, q, opt, index):
        q.save()
        chosen = index.data() == self.w.title.text()
        hover = opt.state & (QStyle.State_MouseOver | QStyle.State_HasFocus)
        compact = self.w.height()<830
        r = opt.rect.adjusted(1,2,-1,-2) if compact else opt.rect.adjusted(1,3,-1,-4)
        q.setRenderHint(QPainter.Antialiasing)
        q.setPen(QPen(QColor('#815bef' if chosen or hover else '#e5e5ef'),1))
        q.setBrush(QColor('#f3efff' if chosen else '#faf9ff' if hover else '#ffffff'))
        q.drawRoundedRect(r, 9,9)
        pos = QPointF(r.left()+21, r.center().y()+1)
        q.setPen(QPen(QColor('#7251dc' if chosen else '#c2c2d6'),1.5))
        q.setBrush(QColor('white'))
        q.drawEllipse(pos,7,7)
        if chosen:
            q.setPen(Qt.NoPen)
            q.setBrush(QColor('#7251dc'))
            q.drawEllipse(pos,4,4)
        prefix, body = self.parts(index.data())
        content = r.adjusted(40,0,-12,0)
        if prefix:
            small = QFont(opt.font)
            small.setPixelSize(12)
            q.setFont(small)
            q.setPen(QColor('#75738a'))
            q.drawText(content.adjusted(0,3 if compact else 7,0,0),Qt.AlignTop,
                       QFontMetrics(small).elidedText(prefix,Qt.ElideRight,content.width()))
            content.adjust(0,19 if compact else 24,0,-2 if compact else -4)
        q.setFont(opt.font)
        q.setPen(QColor('#5435bd' if chosen else '#36354d'))
        q.drawText(content, Qt.AlignVCenter|Qt.TextWrapAnywhere, body)
        q.restore()


def section(title, icon):
    text = label(title)
    text.setStyleSheet('font-size:18px;font-weight:700;color:#28263e')
    mark = label('')
    mark.setPixmap(symbol(icon,'#7046de').pixmap(21,21))
    return row(mark, text)


def build(w):
    for widget in (w.artist2, w.mode, w.policy, w.covers, w.song2, w.original):
        widget.setMinimumWidth(46)
        widget.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    w.properties = card(row(label('主播','muted'), (w.artist2,12),
                            label('歌名','muted'), (w.song2,11),
                            w.credit_label, (w.original,11), w.credit_btn,
                            label('视频形式','muted'), (w.mode,10), w.compare_btn))
    for b in (w.plan_btn, w.ref_btn, w.view_btn, w.compare_btn):
        b.setObjectName('textLink')
    w.counter = label('', 'muted')
    w.titles.setItemDelegate(TitleRows(w))
    w.titles.setResizeMode(QListView.Adjust)
    w.titles.setMouseTracking(True)
    w.titles.setCursor(Qt.PointingHandCursor)
    w.titles.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
    w.titles.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
    w.titles.setObjectName('ideas')
    w.empty_titles = label('还没有候选标题\n点击下方「本地标题」或「DeepSeek 拟标题」生成')
    w.empty_titles.setAlignment(Qt.AlignCenter)
    w.empty_titles.setStyleSheet('background:#f8f8fd;border:1px dashed #dcdbea;border-radius:10px;padding:14px')
    w.empty_titles.setMinimumHeight(130)
    w.notes.setMaximumHeight(152)
    w.notes.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
    w.title.setPlaceholderText('点击下方候选，或直接输入投稿标题')
    w.title.setObjectName('chosen')
    w.local_btn = button('本地标题', w.local_title, step=8)
    w.artedit = card(
        row(section('投稿标题','pen'), 1, w.plan_btn),
        row(heading('首选标题'),1,w.counter), w.title,
        row(heading('候选标题'),1,label('点击采用','muted')),
        (w.titles, 5), (w.empty_titles, 5),
        row(heading('实唱备注'),1,label('供 DeepSeek 参考','muted')), (w.notes,2),
        row((w.local_btn, 4),(w.copy_btn,6)))

    w.cover = CoverPreview()
    w.coverpath = label('', 'muted')
    w.coverpath.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    w.ref_hint = label('', 'muted')
    w.ref_hint.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
    w.gallery.setSpacing(2)
    w.gallery.setCursor(Qt.PointingHandCursor)
    w.gallery.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
    example = button('封面示例',lambda: w.compare_plans(True),'textLink')
    options = QVBoxLayout()
    options.setSpacing(9)
    w.plan_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    arrange(options,[1,heading('封面方式'),w.policy,w.placement,w.plan_hint,w.covers,1])
    preview = row()
    preview.addWidget(w.cover, 1)
    preview.addLayout(options, 1)
    preview.setSpacing(12)
    w.preview_layout = preview
    w.options_layout = options
    bar = w.gallery.horizontalScrollBar()
    def arrow(name, direction, tip):
        b = button(name,lambda:bar.setValue(bar.value()+direction*(w.gallery.iconSize().width()+14)*3),'turn')
        b.setFixedSize(25,24)
        b.setToolTip(tip)
        b.setAccessibleName(tip)
        return b
    prev = arrow('‹',-1,'查看前面的人物图')
    nxt = arrow('›',1,'查看更多人物图')
    def arrows():
        show = not w.gallery.isHidden() and bar.maximum()>0
        prev.setVisible(show)
        nxt.setVisible(show)
        prev.setEnabled(bar.value()>0)
        nxt.setEnabled(bar.value()<bar.maximum())
    bar.rangeChanged.connect(arrows)
    bar.valueChanged.connect(arrows)
    w.gallery_arrows = arrows
    arrows()
    w.artside = card(
        row(section('封面设计','picture'),(w.coverpath,1),w.view_btn,example),
        preview,
        row(w.source_title,(w.ref_hint,1),prev,nxt,w.ref_btn), w.gallery,
        row((w.background,1),w.bg_btn),row(w.prompt_title,1,w.cover_scene_btn),w.prompt,
        row((w.import_btn,4),(w.generate_btn,6)))
    w.artside.layout().setStretch(1, 1)
    w.artedit.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Ignored)
    w.submission = card(row(heading('创作声明'), w.fields['statement'],1,
                            w.package_btn, w.to_draft))
    columns = row((w.artedit, 46), (w.artside, 54))
    columns.setSpacing(14)
    scroll = page(w.properties, columns, w.submission)
    w.art_layout = scroll.widget().layout()
    w.art_layout.setStretch(1,1)
    w.policy.setObjectName('policy')
    w.artist2.setObjectName('artist')
    scroll.setStyleSheet("""
        QComboBox#policy, QComboBox#artist {padding-left:6px;padding-right:16px;font-size:13px;}
        QListWidget#ideas, QListWidget#gallery {background:white;border:none;padding:0;outline:none;}
        QListWidget#gallery::item {background:#f5f4fb;border:2px solid transparent;border-radius:9px;padding:1px;}
        QListWidget#gallery::item:hover {background:#eee9ff;}
        QListWidget#gallery::item:selected {background:#ede8ff;border-color:#7951ea;}
        QScrollBar:horizontal {height:6px;background:#f6f6fb;border-radius:3px;}
        QScrollBar::handle:horizontal {background:#c4c3d8;border-radius:3px;min-width:36px;}
        QScrollBar::add-line:horizontal,QScrollBar::sub-line:horizontal {width:0;}
        QPlainTextEdit#chosen {padding:5px 8px;font-size:14px;color:#2d2941;background:#faf9ff;border:1px solid #d8d0f6;}
        QPlainTextEdit#chosen:focus {border-color:#7651e7;}
        QPlainTextEdit {font-size:13px;padding:6px;color:#54556b;}
        QPushButton[step] {padding:8px 8px 7px 8px;}
    """)
    adapt(w, w.height())
    return scroll


def adapt(w, height):
    small = height < 830
    w.art_layout.setSpacing(8 if small else 12)
    for panel in (w.properties, w.submission):
        panel.layout().setContentsMargins(*((14,6,14,6) if small else (16,11,16,11)))
    for panel in (w.artside,w.artedit):
        panel.layout().setSpacing(5 if small else 10)
        panel.layout().setContentsMargins(*((12,8,12,9) if small else (18,14,18,18)))
    w.options_layout.setSpacing(6 if small else 9)
    w.title.setFixedHeight(58 if small else 64)
    w.titles.scheduleDelayedItemsLayout()
    side = 48 if small else 64
    w.gallery.setIconSize(QSize(side,side))
    w.gallery.setFixedHeight(side+21)
    w.prompt.setFixedHeight(52 if small else 76)
    w.notes.setMinimumHeight(52 if small else 76)
    w.titles.setMinimumHeight(152 if small else 158)
    preview_size(w)


def preview_size(w):
    layout = w.preview_layout
    if layout.direction() == QBoxLayout.TopToBottom:
        layout.setStretch(0, 1)
        layout.setStretch(1, 0)
    else:
        compact = w.width()<1260
        layout.setStretch(0, 10 if compact else 11)
        layout.setStretch(1, 11 if compact else 10)
