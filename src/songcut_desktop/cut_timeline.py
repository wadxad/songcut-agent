"""Local waveform, draggable in/out points and an independent playhead."""
from PySide6.QtCore import QProcess, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QSlider

from . import core as c


class CutTimeline(QSlider):
    trimmed = Signal(bool, int)
    seeked = Signal(int)
    pad = 10

    def __init__(self, parent, source, start, end, duration, cue):
        super().__init__(Qt.Horizontal, parent)
        self.setAccessibleName('预览位置，左右键微调 0.1 秒')
        self.setSingleStep(100)
        self.setPageStep(1000)
        self.setFixedHeight(82)
        self.setMouseTracking(True)
        self.setRange(max(0,start-30000), min(duration,end+30000))
        self.setValue(start)
        self.actionTriggered.connect(lambda _:self.seeked.emit(self.sliderPosition()))
        self.region = (start,end)
        self.cue = cue
        self.drag = None
        self.peaks = b''
        self.origin = self.minimum()
        self.wave_end = self.maximum()
        self.decoder = QProcess(self)
        self.decoder.setStandardErrorFile(QProcess.nullDevice())
        self.decoder.finished.connect(self.decoded)
        # Keep memory and decode work bounded even for unsegmented recordings.
        span = self.wave_end - self.origin
        if span <= 1800000:
            self.decoder.start('ffmpeg', ['-nostdin','-v','error','-ss',f'{self.origin/1000:.3f}',
                '-i',str(source),'-t',f'{span/1000:.3f}','-map','0:a:0','-ac','1',
                '-ar','4000','-f','u8','pipe:1'])

    def decoded(self, code, status):
        if code or status != QProcess.NormalExit:
            return
        samples = bytes(self.decoder.readAllStandardOutput())
        levels = samples.translate(bytes(abs(i-128) for i in range(256)))
        # One local peak per 20 ms. Silence stays flat.
        self.peaks = bytes(max(levels[i:i+80]) for i in range(0,len(levels),80))
        self.update()

    def shutdown(self):
        if self.decoder.state() != QProcess.NotRunning:
            self.decoder.kill()
            self.decoder.waitForFinished(500)

    def set_region(self, region):
        self.region = region
        if region:
            a,b = region
            self.setRange(min(self.minimum(),a),max(self.maximum(),b))
        self.update()

    def x_at(self, pos):
        ratio = (pos-self.minimum()) / max(1,self.maximum()-self.minimum())
        return self.pad + round(ratio*(self.width()-2*self.pad))

    def time_at(self, x):
        ratio = (x-self.pad) / max(1,self.width()-2*self.pad)
        return self.minimum()+round(max(0,min(1,ratio))*(self.maximum()-self.minimum()))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#e7eaf3'))
        p.drawRoundedRect(self.pad,10,self.width()-2*self.pad,44,5,5)
        left,right = (-1,-1)
        if self.region:
            left,right = map(self.x_at,self.region)
            p.fillRect(left,10,right-left,44,QColor('#ded8ff'))
        for x in range(self.pad,self.width()-self.pad,3):
            time = self.time_at(x)
            if not self.origin<=time<self.wave_end or not self.peaks:
                continue
            i = (time-self.origin)//20
            j = max(i+1,(self.time_at(x+3)-self.origin)//20)
            peak = max(self.peaks[i:j],default=0)
            height = 1+round(18*(peak/128)**0.5)
            color = '#775bd7' if left<=x<=right else '#adb5ce'
            p.fillRect(x,32-height,2,2*height,QColor(color))
        if self.cue is not None:
            x = self.x_at(self.cue)
            p.setPen(QPen(QColor('#c77616'),2,Qt.DashLine))
            p.drawLine(x,5,x,56)
        x = self.x_at(self.value())
        p.fillRect(x-1,4,2,55,QColor('#1e263f'))
        if self.region:
            for x,y,color in [(left,2,'#08796e'),(right,43,'#5736c3')]:
                p.fillRect(x-1,8,3,48,QColor(color))
                p.fillRect(x-7,y,15,17,QColor(color))
                p.fillRect(x,y+4,1,9,QColor('white'))
        p.setPen(QColor('#59617c'))
        p.drawText(self.pad,61,150,20,Qt.AlignLeft,c.clock(self.minimum()))
        p.drawText(self.width()-self.pad-150,61,150,20,Qt.AlignRight,c.clock(self.maximum()))
        p.end()

    def handle_at(self, pos):
        if self.region and pos.y()<60:
            a,b = map(self.x_at,self.region)
            if abs(pos.x()-a)<=9 and pos.y()<=25:
                return 'start'
            if abs(pos.x()-b)<=9 and pos.y()>=37:
                return 'end'
        return 'playhead'

    def mousePressEvent(self,event):
        if event.button()!=Qt.LeftButton:
            return
        self.drag = self.handle_at(event.position())
        self.setSliderDown(True)
        if self.drag=='playhead':
            self.seeked.emit(self.time_at(event.position().x()))

    def mouseMoveEvent(self,event):
        pos = event.position()
        if not self.drag:
            self.setCursor(Qt.PointingHandCursor if self.handle_at(pos)=='playhead' else Qt.SizeHorCursor)
        elif self.drag=='playhead':
            self.seeked.emit(self.time_at(pos.x()))
        else:
            self.trimmed.emit(self.drag=='end',self.time_at(pos.x()))

    def mouseReleaseEvent(self,event):
        if self.drag and event.button()==Qt.LeftButton:
            self.drag = None
            self.setSliderDown(False)
