"""Local waveform, draggable in/out points and an independent playhead."""
from PySide6.QtCore import QProcess, Qt, Signal, QTimer
from PySide6.QtWidgets import QSlider


class CutTimeline(QSlider):
    trimmed = Signal(bool, int)
    seeked = Signal(int)
    pad = 10

    def __init__(self, parent, source, start, end, bounds, cue):
        super().__init__(Qt.Horizontal, parent)
        self.setAccessibleName('预览位置，左右键微调 0.1 秒')
        self.setSingleStep(100)
        self.setPageStep(1000)
        self.setMouseTracking(True)
        self.source = source
        self.bounds = bounds
        self.setRange(max(bounds[0],start-30000), min(bounds[1],end+30000))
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
        self.reload = QTimer(self)
        self.reload.setSingleShot(True)
        self.reload.timeout.connect(self.decode)
        self.scroll = QTimer(self)
        self.scroll.setInterval(400)
        self.scroll.timeout.connect(self.extend_drag)
        self.decode()

    def decode(self):
        # Coalesce range changes and never display samples at the wrong time.
        self.stop_decoder()
        self.decoder.readAllStandardOutput()
        self.decoding = self.minimum(), self.maximum()
        start,end = self.decoding
        span = end-start
        if span <= 1800000:
            self.decoder.start('ffmpeg', ['-nostdin','-v','error','-ss',f'{start/1000:.3f}',
                '-i',str(self.source),'-t',f'{span/1000:.3f}','-map','0:a:0','-ac','1',
                '-ar','4000','-f','u8','pipe:1'])

    def decoded(self, code, status):
        if code or status != QProcess.NormalExit:
            return
        self.origin,self.wave_end = self.decoding
        samples = bytes(self.decoder.readAllStandardOutput())
        levels = samples.translate(bytes(abs(i-128) for i in range(256)))
        # One local peak per 20 ms. Silence stays flat.
        self.peaks = bytes(max(levels[i:i+80]) for i in range(0,len(levels),80))
        self.update()

    def shutdown(self):
        self.scroll.stop()
        self.reload.stop()
        self.stop_decoder()

    def stop_decoder(self):
        if self.decoder.state() != QProcess.NotRunning:
            self.decoder.kill()
            self.decoder.waitForFinished(500)

    def set_window(self, start, end):
        limits = max(self.bounds[0],start),min(self.bounds[1],end)
        if limits == (self.minimum(),self.maximum()):return
        self.setRange(*limits)
        self.reload.start(500 if self.drag else 140)
        self.update()

    def extend(self, tail, amount=30000):
        self.set_window(self.minimum()-(0 if tail else amount),self.maximum()+(amount if tail else 0))

    def extend_drag(self):
        if self.drag not in ('start','end'):return
        tail = self.drag=='end'
        old = self.maximum() if tail else self.minimum()
        self.extend(tail,5000)
        edge = self.maximum() if tail else self.minimum()
        if edge==old:
            self.scroll.stop()
        else:
            self.trimmed.emit(tail,edge)

    def set_region(self, region):
        self.region = region
        a,b = region
        self.set_window(a-30000 if a<self.minimum() else self.minimum(),
                        b+30000 if b>self.maximum() else self.maximum())
        self.update()

    def x_at(self, pos):
        ratio = (pos-self.minimum()) / max(1,self.maximum()-self.minimum())
        return self.pad + round(ratio*(self.width()-2*self.pad))

    def time_at(self, x):
        ratio = (x-self.pad) / max(1,self.width()-2*self.pad)
        return self.minimum()+round(max(0,min(1,ratio))*(self.maximum()-self.minimum()))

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
            tail = self.drag=='end'
            ms = self.time_at(pos.x())
            self.trimmed.emit(tail,ms)
            if ms == (self.maximum() if tail else self.minimum()) and self.region[int(tail)]==ms:
                if not self.scroll.isActive():self.scroll.start()
            else:
                self.scroll.stop()

    def mouseReleaseEvent(self,event):
        if self.drag and event.button()==Qt.LeftButton:
            self.scroll.stop()
            if self.reload.isActive():self.reload.start(100)
            self.drag = None
            self.setSliderDown(False)
