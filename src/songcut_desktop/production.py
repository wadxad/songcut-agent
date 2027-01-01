"""Production controls for the single-song workspace and offline render queue."""
import copy
from collections import deque
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
import time
from pathlib import Path
from .design import *
from PySide6.QtCore import QThread
from . import core as c
from . import stage, render_history
from . import sound
from . import scenes
from . import songbook
from . import auto_lyrics
from .lyric_ui import Audition
from . import providers as ai
from . import kling
from . import cover_design
from . import shot_design as sd
from . import highlight


def dialog(parent,title,width=780,height=540):
    d=QDialog(parent)
    d.setWindowTitle(title)
    d.resize(width,height)
    layout=QVBoxLayout(d)
    layout.setSpacing(12)
    layout.setContentsMargins(20,18,20,18)
    return d,layout


def selected(w,value):
    w.setCurrentText(value)
    return w


def table(columns):
    grid=QTableWidget(0,len(columns))
    grid.setHorizontalHeaderLabels(columns)
    grid.setSelectionBehavior(QAbstractItemView.SelectRows)
    grid.setSelectionMode(QAbstractItemView.SingleSelection)
    grid.horizontalHeader().setStretchLastSection(True)
    grid.setAlternatingRowColors(True)
    return grid


def append(grid,values):
    n=grid.rowCount()
    grid.insertRow(n)
    for i,v in enumerate(values):grid.setItem(n,i,QTableWidgetItem(v))


def multi_prompt(t,number):
    if t['video_mode'] in c.SCENERY:return f'{number} 镜，只用环境空镜，画面无人，中央为本地人物留白。'
    if t['video_mode']==c.SINGLE:return '一镜人物动作，绘制一幅完整的主题插画，底部为歌词留白。'
    if t['video_mode']==c.OP:return '设计一个连续动作，分解为起势、中间动作、动作落点和停留。保持衣装、光线、机位和人物尺度一致。'
    if t['video_mode']==c.MV:return '用一种关键道具串起完整起承转合。每个段落有新动作或场景推进，结尾呼应开场。'
    flow='同一意象在开场和结尾呼应，中间穿插人物、环境和物件，不能每镜都出现人物。'
    return flow


MAX_DRAWINGS=6


def worker_setting(cfg):
    return 'kling_workers' if kling.selected(cfg) else 'image_workers'


def drawing_limit(cfg):
    key=worker_setting(cfg)
    try:value=int(cfg.get(key,c.DEFAULTS[key]))
    except (TypeError,ValueError,OverflowError):value=c.DEFAULTS[key]
    return min(MAX_DRAWINGS,max(1,value))


def make_drawings(t,cfg,shots,report,ref,*,cancelled=None,redraw=None):
    """Only the coordinator changes shot data. Pool threads perform independent requests."""
    result=copy.deepcopy(shots)
    pending=deque(i for i,v in enumerate(result) if v.get('prompt') and
                  (not v.get('path') if redraw is None else i in redraw))
    total=len(pending)
    if not total:return result,0,''
    limit=min(total,drawing_limit(cfg))
    running={}
    retried=set()
    cooldown=0
    completed=0
    error=''

    def draw(row):
        return ai.generate(sd.request(t,row,ref),cfg)

    # Never queue the whole board in the executor. Stop dispatching on interruption
    # or an ambiguous failure, and collect every already-paid result before returning.
    with ThreadPoolExecutor(max_workers=limit,thread_name_prefix='songcut-shot') as pool:
        last_message=None
        while running or (pending and not error):
            if not error and cancelled and cancelled():
                error='已停止发送新请求。'
            delay=max(0,cooldown-time.monotonic())
            if not error:
                status=(f'限流，降为单张，{int(delay)+1} 秒后重试' if delay else
                        f'同时最多 {limit} 张 · 还需 {total-completed} 张')
                message=f'分镜原画  {completed}/{total} 已完成  ·  '+status
                if message!=last_message:
                    try:report(message)
                    except Exception as exc:error=str(exc) or '已停止发送新请求。'
                    last_message=message
            while not error and not delay and pending and len(running)<limit:
                if cancelled and cancelled():
                    error='已停止发送新请求。'
                    break
                i=pending.popleft()
                running[pool.submit(draw,result[i])]=i
            if not running:
                if not error and delay:time.sleep(min(.25,delay))
                continue
            done,_=wait(running,timeout=.25,return_when=FIRST_COMPLETED)
            for future in done:
                i=running.pop(future)
                try:
                    path=future.result()
                except Exception as exc:
                    if (not kling.selected(cfg) and isinstance(exc,ai.ImageRateLimit) and not error and
                            exc.retry_after is not None and i not in retried):
                        retried.add(i)
                        limit=1
                        cooldown=max(cooldown,time.monotonic()+exc.retry_after)
                        pending.appendleft(i)
                    elif not error:
                        error=f'第 {i+1} 镜未完成。{exc}'
                else:
                    if result[i].get('path'):
                        result[i].setdefault('history',[]).append([result[i]['path'],result[i].get('generated',False)])
                    result[i].update(path=path,generated=True)
                    completed+=1
    return result,completed,error


class Production:
    def render_queue(self):
        if not self.t or self.busy:return
        root=self.t['id'] if self.t['kind']=='recording' else self.t['parent_id']
        choices=[t for t in self.tasks if t['kind']=='clip' and t['parent_id']==root]
        if not choices:return self.warn('请先勾选候选并一键建曲。')
        d,lay=dialog(self,'批量制作  ·  本场录播',840,520)
        box=QListWidget()
        allowed={}
        for t in sorted(choices,key=lambda x:x['start']):
            reason=''
            changes=songbook.fallback_to_live(t) if songbook.uncaptioned(t) else {}
            view=dict(t,**changes)
            if t['locked'] or t.get('check'):reason='正在上传或已预检'
            else:
                try:stage.validate(view)
                except ValueError as e:reason=str(e)
            suffix=' · '+t['version_label'] if t.get('version_label') else ''
            lead=' · 精彩前置' if c.intro_active(view) else ''
            mode='录播直出 · 原画原声' if songbook.recording_only(view) else view['video_mode']
            item=QListWidgetItem(f"{c.clip_name(t)}{suffix}    /    {mode}{lead}    /    "+(reason or ('已有成片，另存新版' if t['video'] else '可制作')))
            if reason:item.setFlags(Qt.NoItemFlags)
            else:
                allowed[t['id']]=(t,changes)
                item.setData(Qt.UserRole,t['id'])
                item.setCheckState(Qt.Unchecked if t['video'] else Qt.Checked)
            box.addItem(item)
        lay.addWidget(heading('选择要制作的单曲'))
        lay.addWidget(hint('按每首歌已保存的画面、字幕与音轨设置依次制作。灰色项目需补资料、正在上传或已预检。文件另存，不联网、不上传。'))
        lay.addWidget(box,1)
        preview=QCheckBox('只做小样')
        preview.setChecked(True)
        lay.addLayout(row(preview,1,button('取消',d.reject),button('开始制作',d.accept,'primary')))
        if d.exec()!=QDialog.Accepted:return
        targets=[allowed[box.item(i).data(Qt.UserRole)] for i in range(box.count()) if box.item(i).checkState()==Qt.Checked]
        if not targets:return self.say('未勾选单曲。')
        sample=preview.isChecked()
        def work(p):
            results=[]
            for i,(t,changes) in enumerate(targets):
                name=c.clip_name(t)
                def report(msg):
                    if not msg.startswith('out_time='):p(f'{i+1}/{len(targets)}  {name}  ·  {msg}')
                    else:p(f'{i+1}/{len(targets)}  {name}  ·  {msg[9:]}')
                try:
                    report('准备')
                    view=dict(t,**changes)
                    path=stage.render(view,self.cfg,report,stage.sample_at(view,t['start']) if sample else None)
                    results.append((t,path,'',changes))
                except Exception as e:
                    results.append((t,'',str(e),{}))
                    if QThread.currentThread().isInterruptionRequested():break
            return results
        def done(results):
            saved=[]
            lines=[]
            for t,path,error,changes in results:
                if path:
                    render_history.remember(t)
                    if changes:
                        t.update(changes,sample='',intro_preview=None)
                    stage.remember_framing(t,path)
                    if sample:t.update(sample=path,intro_preview=highlight.sample_details(path),message='小样已就绪，请在单曲页播放核对。')
                    else:
                        t.pop('check',None)
                        t.pop('snap',None)
                        t.update(video=path,rendered_mode=t['video_mode'],folder=str(Path(path).parent),state='待预检',message='批量制作完成，请播放成片复核。')
                    render_history.mark(t,'sample' if sample else 'video')
                    saved.append((t['id'],t))
                    self.update_node(t)
                lines.append(c.clip_name(t)+'    '+(error or '已完成'))
            self.store.save_many(saved)
            self.summary()
            self.say(f'已完成 {len(saved)} / {len(targets)} 首。')
            QMessageBox.information(self,'制作结果','\n'.join(lines))
        self.run('本机批量制作…',work,done,cancellable=True)

    def toggle_intro(self,enabled):
        if not self.t or self.loading or self.busy or self.t['locked']:return
        if self.t['video_mode']==c.LIVE:return
        self.stage_change(intro_enabled=enabled,intro_policy='manual')
        self.say('已开启精彩前置。'+highlight.describe(self.t)+'，发送「制作小样」试听衔接。' if enabled
                 else '已关闭精彩前置，按原切点播放。')

    def intro_settings(self):
        if not self.t or self.t['video_mode']==c.LIVE:return
        if not self.times() or self.busy:return
        t=self.t
        length=t['end']-t['start']
        position=self.slider.value()-t['start']
        d,lay=dialog(self,'精彩前置  ·  '+c.clip_name(t),620,440)
        method=combo(['自动选精彩唱句','手动指定片段'])
        size=combo(['约 6 秒','约 8 秒','约 12 秒'])
        presets=(6,8,12)
        size.setCurrentIndex(presets.index(highlight.requested(t)))
        chosen=t.get('intro_range')
        first=max(0,min(position,length-highlight.requested(t)*1000))
        previous=t.get('intro_preview') if t.get('sample') else None
        a,b=chosen or previous or (first,min(length,first+highlight.requested(t)*1000))
        start=line()
        end=line()
        start.setText(c.clock(a))
        end.setText(c.clock(b))
        def current():
            if not 0<=position<length:return self.warn('进度条不在当前单曲内，请先定位到要选的唱句。')
            method.setCurrentIndex(1)
            start.setText(c.clock(position))
            end.setText(c.clock(min(length,position+presets[size.currentIndex()]*1000)))
        pick=button('从播放位置开始',current,'outline')
        def change(index):
            size.setEnabled(index==0)
            start.setEnabled(index==1)
            end.setEnabled(index==1)
        method.currentIndexChanged.connect(change)
        method.setCurrentIndex(int(bool(chosen)))
        change(method.currentIndex())
        def save(preview=False):
            span=None
            if method.currentIndex():
                try:segment=highlight.manual(t,c.parse_time(start.text()),c.parse_time(end.text()))
                except ValueError as e:return self.warn(str(e))
                span=[segment.start,segment.end]
            seconds=presets[size.currentIndex()]
            if not t.get('intro_enabled') or chosen!=span or seconds!=highlight.requested(t):
                self.stage_change(intro_enabled=True,intro_range=span,intro_seconds=seconds,intro_policy='manual')
            elif t.get('intro_policy')!='manual':
                t['intro_policy']='manual'
                self.persist()
            d.accept()
            if preview:self.render_sample()
        arrange(lay,[card(heading('精彩片段  →  轻收  →  从头完整播放'),
            hint('片段在原曲里照常保留。自动选择会参考重复唱句、声音强弱和节拍，避开已标记的插话。小样包含精彩段和正片开头 5 秒。'),
            row((method,1),size)),
            card(row(heading('指定本曲内的时间'),1,pick),
                 row(label('开始'),(start,1),label('结束'),(end,1)),
                 hint('起点从本曲 0 秒算起，可填秒数或分:秒。手选 1–30 秒，时长按 0.1 秒对齐。'),
                 hint('本曲时长  '+c.clock(length)+'     当前播放位置  '+(c.clock(position) if 0<=position<length else '切点外'))),
            1,row(button('取消',d.reject),1,button('保存选段',save),button('保存并试听衔接',lambda:save(True),'primary'))])
        d.exec()
        d.deleteLater()

    def production_settings(self):
        t=self.t
        d,lay=dialog(self,'成片设置  ·  '+c.clip_name(t),680,525)
        aspect=selected(combo(['横屏 16∶9','竖屏 9∶16']),'竖屏 9∶16' if t.get('portrait') else '横屏 16∶9')
        style=selected(combo(['清晰白','暖金宋体','青碧楷体']),t.get('lyric_style','清晰白'))
        audio=selected(combo(sound.MODES),sound.choice(t))
        # Preserve specified intervals in legacy projects without asking for a file.
        ranges=line('已有手填时间，清空后改用自动处理')
        ranges.setText(t.get('speech',''))
        front=line('可选透明 PNG，与背景分层运动')
        front.setText(t.get('foreground',''))
        def overlay():
            path=QFileDialog.getOpenFileName(d,'选择透明前景','','前景图片 (*.png)')[0]
            if path:front.setText(path)
        lay.addWidget(heading('画面与声音'))
        lay.addLayout(form(('画幅',aspect),('歌词字形',style),('音轨处理',audio)))
        if t['video_mode'] in (c.STAGE,*c.ILLUSTRATED):
            lay.addLayout(row((front,1),button('选前景',overlay)))
        lay.addWidget(hint('自动精修会测量全曲动态、响度与真峰，选择均衡、压缩与响度参数。工程保留原音、处理记录和独立母带。'))
        auto_speech=QCheckBox('制作时自动去除停唱插话')
        auto_speech.setChecked(t.get('auto_speech',True) and not t.get('repair_parent'))
        auto_speech.setEnabled(not t.get('repair_parent'))
        lay.addWidget(auto_speech)
        if t.get('speech'):
            lay.addWidget(ranges)
        lay.addWidget(hint('自动定位停唱插话，保留伴奏、画面和时长。歌声重叠或把握不足时保留原声。已有手填时间优先。'))
        lay.addStretch()
        lay.addLayout(row(1,button('取消',d.reject),button('保存设置',d.accept,'primary')))
        def settings():
            return dict(foreground=front.text(),portrait=aspect.currentIndex()==1,lyric_style=style.currentText(),sound=audio.currentText(),
                        auto_speech=auto_speech.isChecked(),speech=ranges.text().strip(),
                        separate=bool(ranges.text().strip() and not t.get('instrumental')))
        initial=settings()
        while d.exec()==QDialog.Accepted:
            fields=settings()
            if fields==initial:break
            try:sound.intervals(dict(t,**fields))
            except ValueError as e:
                self.warn(str(e))
                continue
            self.stage_change(**{k:v for k,v in fields.items() if initial[k]!=v})
            break

    def use_recording(self):
        changes=songbook.fallback_to_live(self.t)
        if changes:
            self.stage_change(**changes)
            self.load()
        return songbook.recording_only(self.t)

    def prepare_lyrics(self,resume):
        if songbook.uncaptioned(self.t):
            return self.use_recording()
        if not stage.needs_lyrics(self.t) or songbook.available(self.t):return True
        self.lyric_library(resume)
        return False

    def sync_lyrics(self):
        self.lyric_library(current=songbook.available(self.t))

    def lyric_library(self,resume=None,*,current=False,fresh=False):
        self.lyrics_pending=False
        if self.busy or not self.t or not self.require_song() or not self.times():return
        t=self.t
        if t.get('video') or t.get('check'):
            self.reply='已有成片或预检资料，已保留现有歌词和成片。'
            self.say(self.reply)
            return
        current=current and not fresh
        if not current and not c.auto_services(self) and not ask(self,'查询同步歌词',
                '允许向 LRCLIB 和网易云音乐查询歌名、原唱、专辑与时长？音频和转写留在本机。'):
            self.reply='已取消在线找词，未改动原歌词。'
            self.say(self.reply)
            return
        request=copy.deepcopy(t)
        allow_credit=not current and c.auto_services(self)
        request['_allow_mdx']=allow_credit
        def state(item):
            return (songbook.preview_key(item),item.get('burn'),item.get('subtitle'),
                    item.get('original_edited'),item.get('original_url'),item.get('original'),item.get('suggested'),
                    item.get('lyric_offset'),item.get('transcript'),item.get('source'),
                    item.get('sample'),item.get('video'),item.get('check'))
        original=songbook.previous(request)
        def work(report):
            from . import song_evidence
            match,reason=auto_lyrics.choose(request,report,online=not current,current=current)
            fields=(song_evidence.credit_from_take(request,match.origin,self.cfg,report)
                    if match and allow_credit and not original else {})
            report('已核对歌词版本和时间范围。')
            return match,reason,fields
        def done(value):
            if (self.t is not t or t['locked'] or self.loading or state(t)!=state(request)
                    or original!=songbook.previous(t) or c.stamp(t['source'])!=request['identity']):
                raise ValueError('歌曲、切点或文件已变更，未应用本次歌词。')
            if self.worker.isInterruptionRequested() or (getattr(self,'plan_loop',None) and self.plan_cancelled):
                raise ValueError('已停止自动对词，原歌词已保留。')
            match,reason,fields=value
            if not match:
                self.lyrics_pending=True
                self.reply=f"《{t['song']}》歌词未对齐。"+reason
                if fresh and songbook.available(t):
                    self.reply+=' 没有找到更可靠的版本，已保留现有字幕。'
                elif self.use_recording():
                    self.reply+='\n\n**已改为录播直出**　保留封面，按切点使用原画原声。无歌词、无前置，不精修、不去插话。'
                    if t.get('sample') and Path(t['sample']).is_file():
                        self.reply+=' 试听满意后点「导出正片」，无需重复对词。'
                    elif not resume and not getattr(self,'automatic_plan',False):
                        self.reply+=' 可点「制作小样」试听。'
                self.say(self.reply)
                if resume and songbook.recording_only(t):
                    self.reply=''
                    resume()
                return
            result=match.result
            path=songbook.store(t,result.rows,self.cfg)
            values=songbook.reviewed(dict(t,**fields),path,match.origin+' · 自动校准')
            values.update(fields)
            restore=songbook.restore_mode(t)
            if restore and not values.get('previous_lyrics'):
                values['previous_lyrics']=t.get('previous_lyrics')
            values.update(lyric_review=result.review,lyric_fallback=None,lyric_return=None,**restore)
            self.stage_change(**values)
            msg=f"《{t['song']}》已保存 {len(result.rows)} 句歌词。{match.origin}，{result.detail}。"
            if fields:
                msg+=f"\n原唱补查 · {fields['original']}（AI 待核）"
                if not restore:self.load()
            if restore:
                self.load()
                msg+=' 已恢复「'+t['video_mode']+'」，可重新制作小样。'
            if result.review:
                msg+=f'\n{len(result.review)} 句时间待核对。点「微调歌词」逐句试听。'
            self.say(msg)
            if resume:resume()
            else:self.reply=msg
        self.run('正在自动匹配歌词和演唱时间…',work,done,cancellable=True)


    def edit_lyrics(self,rows=None,*,origin='',resume=None,detail='',review=None,calibrated=False,audition=False):
        t=self.t
        if not t['artist']:return self.warn('请选择演唱者。')
        if rows is None and not t.get('subtitle'):return self.lyric_library()
        existing=rows is None
        try:rows=stage.lyrics(t) if existing else rows
        except Exception as e:return self.warn(str(e))
        if not rows:return self.warn('没有可用的时间轴，请重新自动对词。')
        if existing and t.get('lyric_review') and t.get('lyric_key')==songbook.signature(t):
            review=[i for i in t['lyric_review'] if 0<=i<len(rows)]
            detail='待听句的时间由附近唱句和人声推算。'+('点「下一处待听」逐句核对。' if len(review)>1 else '点「试听这句」重听。')
            origin='已校对 · '+t.get('lyric_origin','').split(' · ')[0]
        origin=origin or '单曲字幕 · 已校对'
        self.pause_preview()
        d,lay=dialog(self,'歌词对齐  ·  '+c.clip_name(t),942,592)
        grid=table(['起点','终点','原词 / 主行','译文 / 副行'])
        for i,w in enumerate([127,127,300]):grid.setColumnWidth(i,w)
        def load(data):
            grid.setRowCount(0)
            for a,b,s in data:
                lines=s.splitlines()
                if lines:append(grid,[c.clock(a),c.clock(b),lines[0],' '.join(lines[1:])])
        def read():
            values=[]
            for i in range(grid.rowCount()):
                a,b,top,bottom=[grid.item(i,k).text().strip() for k in range(4)]
                if not top:continue
                a,b=c.parse_time(a),c.parse_time(b)
                if not 0<=a<b<=t['end']-t['start'] or (values and a<values[-1][1]):
                    raise ValueError(f'请核对第 {i+1} 行的起止时间，唱句不可重叠。')
                values.append([a,b,(top+'\n'+bottom).strip()])
            if not values:raise ValueError('请至少保留一句歌词。')
            return values
        def insert():
            index=grid.currentRow()+1 if grid.currentRow()>=0 else grid.rowCount()
            try:start=c.parse_time(grid.item(index-1,1).text()) if index else 0
            except ValueError as e:return self.warn(str(e))
            grid.insertRow(index)
            for k,val in enumerate([c.clock(start),c.clock(min(start+2500,t['end']-t['start'])),'','']):
                grid.setItem(index,k,QTableWidgetItem(val))
            grid.setCurrentCell(index,2)
        def listen_selected():
            i=grid.currentRow()
            if show_list(False):panel.select(max(0,i))

        def accept(translate=False):
            try:items=read()
            except ValueError as e:return self.warn(str(e))
            if translate and not c.auto_services(self) and not ask(d,'生成双语歌词',f'将 {len(items)} 行主行文本发给 DeepSeek，共 {(len(items)+31)//32} 次请求，可能计费。译文将供校对。继续？'):return
            try:
                path=songbook.store(t,items,self.cfg)
                self.stage_change(**songbook.reviewed(t,path,origin))
            except (OSError,ValueError) as e:return self.warn(str(e))
            d.accept()
            if translate:
                self.run('正在翻译…',lambda p:songbook.translate(items,self.cfg,p),
                         lambda data:self.edit_lyrics(data,origin='双语 · 已校对',resume=resume),cancellable=True)
            elif resume:resume()
        load(rows)
        review=review or []
        for idx in review:
            grid.item(idx,0).setData(Qt.UserRole,True)
            for column in range(4):grid.item(idx,column).setBackground(QColor('#fff0cd'))
        def next_review(play=True):
            for step in range(1,grid.rowCount()+1):
                idx=(grid.currentRow()+step)%grid.rowCount()
                if grid.item(idx,0).data(Qt.UserRole):
                    grid.setCurrentCell(idx,0)
                    grid.scrollToItem(grid.item(idx,0),QAbstractItemView.PositionAtCenter)
                    if play and stack.currentIndex()==0:panel.select(idx)
                    return
        if review:next_review(False)
        else:grid.setCurrentCell(0,0)
        stack=QStackedWidget()
        panel=Audition(self,grid,read,d)
        if 0<len(review)<len(rows)/3:panel.scope.setCurrentIndex(2)
        stack.addWidget(panel)
        advanced=QWidget()
        controls=QVBoxLayout(advanced)
        controls.setContentsMargins(0,0,0,0)
        controls.addLayout(row(hint('双击改词或时间。黄色行建议试听。'),1,
            button('试听选中句',listen_selected),button('插入一句',insert),
            button('移除选中行',lambda:grid.removeRow(grid.currentRow()),'danger')))
        controls.addWidget(grid,1)
        stack.addWidget(advanced)
        def show_list(show):
            if show:
                panel.player.pause()
                panel.pending=None
                panel.history.clear()
                panel.undo.setEnabled(False)
            elif not panel.refresh():
                self.warn(panel.notice.text())
                return False
            else:panel.select(max(0,grid.currentRow()),False)
            stack.setCurrentIndex(int(show))
            switch.setText('返回试听' if show else '改词 / 双语')
            translate.setVisible(show)
            return True
        title='已按实唱校准' if calibrated else '请试听时间' if audition else '歌词试听'
        if review:title+=f'   ·   {len(review)} 处建议试听'
        jump=button('下一处待听',next_review,'outline')
        jump.setVisible(len(review)>1)
        switch=button('改词 / 双语',lambda:show_list(stack.currentIndex()==0))
        lay.addLayout(row(heading(title),1,jump,switch))
        if detail:lay.addWidget(hint(detail))
        lay.addWidget(stack,1)
        translate=button('保存并用 DeepSeek 生成双语',lambda:accept(True))
        save=button('保存并继续制作' if resume else '保存歌词',lambda:accept(False),'primary')
        lay.addLayout(row(translate,label('另存一份字幕，保留原文件。','muted'),1,button('取消',d.reject),save))
        show_list(not audition or not panel.cues)
        if audition and panel.cues and Path(t['source']).is_file():panel.listen()
        d.exec()
        d.deleteLater()

    def storyboard(self):
        t=self.t
        if not t or t['locked'] or self.busy or not self.require_song():return
        mode=t['video_mode']
        screen=QApplication.primaryScreen().availableGeometry()
        d,lay=dialog(self,'分镜与原画  ·  '+mode,min(1160,screen.width()-42),min(808,screen.height()-54))
        parallel=combo([f'{n} 张' for n in range(1,MAX_DRAWINGS+1)])
        parallel.setCurrentIndex(drawing_limit(self.cfg)-1)
        parallel.setAccessibleName('同时画')
        parallel.setToolTip('最多同时提交的可灵任务数。按张计费，失败不自动重试。' if kling.selected(self.cfg)
                            else '同时向千问提交的图片数。遇到限流会降低到一张。')
        grid=table(['起点','原画  ·  勾选重画','运镜','镜头类型','画面描述  ·  双击编辑'])
        for i,w in enumerate([103,189,98,122]):grid.setColumnWidth(i,w)
        grid.setIconSize(QSize(78,54))
        grid.setShowGrid(False)
        grid.verticalHeader().setMinimumWidth(36)
        grid.verticalHeader().setDefaultSectionSize(72)
        def add(v):
            path=v.get('path','')
            caption='已生成' if path and v.get('generated') else Path(path).name if path else '待配图'
            append(grid,[c.clock(v['at']) if v.get('at') is not None else '',caption,'','',v.get('prompt','')])
            n=grid.rowCount()-1
            item=grid.item(n,1)
            item.setData(Qt.UserRole,(path,v.get('generated',False)))
            item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            item.setData(Qt.UserRole+1,v.get('history',[]))
            if path:
                item.setCheckState(Qt.Checked if v.get('_checked') else Qt.Unchecked)
                item.setToolTip(path)
                item.setIcon(QIcon(cover_design.thumbnail(Path(path),100)))
            grid.setCellWidget(n,2,selected(combo(scenes.MOTIONS),v.get('motion','自动')))
            typ=selected(combo(sd.allowed(t)),sd.kind(t,v))
            typ.setToolTip('只有人物动作镜头会上传人设图。')
            grid.setCellWidget(n,3,typ)
            grid.item(n,4).setToolTip(v.get('prompt',''))
        def read():
            result=[]
            for n in range(grid.rowCount()):
                value=grid.item(n,0).text().strip()
                path,generated=grid.item(n,1).data(Qt.UserRole)
                result.append(dict(at=c.parse_time(value) if value else None,path=path,generated=generated,
                                   motion=grid.cellWidget(n,2).currentText(),kind=grid.cellWidget(n,3).currentText(),
                                   prompt=grid.item(n,4).text().strip()))
                history=grid.item(n,1).data(Qt.UserRole+1)
                if history:result[-1]['history']=history
            return result
        def replace():
            i=grid.currentRow()
            if i<0:return
            name=QFileDialog.getOpenFileName(d,'选择原画','','图片 (*.jpg *.jpeg *.png *.webp)')[0]
            if name:
                item=grid.item(i,1)
                item.setData(Qt.UserRole,(name,False))
                item.setCheckState(Qt.Unchecked)
                item.setIcon(QIcon(cover_design.thumbnail(Path(name),100)))
                item.setText(Path(name).name)
                item.setToolTip(name)
        def import_files():
            files=QFileDialog.getOpenFileNames(d,'按文件名顺序导入原画','','图片 (*.jpg *.jpeg *.png *.webp)')[0]
            for path in sorted(files):add(dict(path=path))
        def move(step):
            i=grid.currentRow()
            if not 0<=i+step<grid.rowCount() or i<0:return
            try:values=read()
            except ValueError as e:return self.warn(str(e))
            for n,v in enumerate(values):v['_checked']=grid.item(n,1).checkState()==Qt.Checked
            values[i],values[i+step]=values[i+step],values[i]
            grid.setRowCount(0)
            for v in values:add(v)
            grid.selectRow(i+step)
        def toggle_group():
            items=[grid.item(n,1) for n in range(grid.rowCount()) if grid.item(n,1).data(Qt.UserRole)[0] and grid.item(n,4).text().strip()]
            state=Qt.Unchecked if all(v.checkState()==Qt.Checked for v in items) else Qt.Checked
            for item in items:item.setCheckState(state)
        def inspect():
            i=grid.currentRow()
            if i<0:return self.warn('请先选中一行。')
            try:shot=read()[i]
            except ValueError as e:return self.warn(str(e))
            if not shot['prompt']:return self.warn('请先双击画面描述，写下场景。')
            with_ref=sd.needs_ref(t,shot)
            box,layout=dialog(d,f'第 {i+1} 镜 · '+shot['kind'],666,400)
            text=QPlainTextEdit()
            text.setReadOnly(True)
            text.setPlainText(sd.prompt(dict(t,shot_kind=shot['kind'],shot_prompt=shot['prompt'])))
            arrange(layout,[heading('上传人设图 · 重新设计动作' if with_ref else '仅发送文字 · 不上传人设图'),
                            (text,1),row(hint('仅预览，不调用模型。'),1,button('关闭',box.accept))])
            box.exec()
            box.deleteLater()
        def restore_image():
            i=grid.currentRow()
            if i<0:return self.warn('请先选中一行。')
            item=grid.item(i,1)
            history=item.data(Qt.UserRole+1) or []
            if not history:return self.warn('本镜没有可恢复的旧图。')
            path,generated=history.pop()
            if not Path(path).is_file():return self.warn('找不到本镜的旧图。')
            history.insert(0,list(item.data(Qt.UserRole)))
            item.setData(Qt.UserRole+1,history)
            item.setData(Qt.UserRole,(path,generated))
            item.setText('已生成' if generated else Path(path).name)
            item.setToolTip(path)
            item.setCheckState(Qt.Unchecked)
            item.setIcon(QIcon(cover_design.thumbnail(Path(path),100)))
        def save(action=''):
            try:shots=read()
            except ValueError as e:return self.warn(str(e))
            redraw={i for i,v in enumerate(shots) if v['path'] and grid.item(i,1).checkState()==Qt.Checked} if action=='redraw' else None
            indices=[i for i,v in enumerate(shots) if (i in redraw if redraw is not None else not v['path'] and v['prompt'])]
            todo=[shots[i] for i in indices]
            if action=='plan':
                number,ok=QInputDialog.getInt(d,'分镜数量','在已有分镜后新增多少镜？',6,2,24)
                if not ok:return
                if not c.auto_services(self) and not ask(d,'生成分镜','将歌名、演唱者、备注和最多 80 条歌词发给 DeepSeek，调用 1 次，可能计费。只生成文字描述。'):return
                try:lines=(stage.lyrics(t) if t.get('subtitle') else c.excerpt(t))[:80]
                except Exception as e:return self.warn(str(e))
            workers=parallel.currentIndex()+1
            if action in ('draw','redraw'):
                from . import strategy
                profile=strategy.profile(self)
                if len(todo)>strategy.remaining(t,profile):return self.warn('超出绘图上限，请先检查制作策略。')
                if mode in c.SCENERY and not profile['ai_background']:return self.warn('未开启 AI 背景。')
                if mode in c.CHARACTER and not agent_direction.reference(t,self.cfg):return self.warn('请先授权并选择人设图。')
                if redraw is not None and not redraw:return self.warn('请勾选要重画的原画，或点「勾选全部」勾选整组。')
                if not kling.valid_service(self.cfg):return self.warn(kling.LOCK)
                if kling.selected(self.cfg) and not kling.TOKEN.exists():return self.warn('请先连接可灵。')
                if not todo:return self.warn('请先添加画面描述。已有图片的镜头不会重复生成。')
                if len(todo)>24:return self.warn('一次最多生成 24 张，请分批操作。')
                ref=agent_direction.reference(t,self.cfg)
                using=[str(i+1) for i in indices if sd.needs_ref(t,shots[i])]
                if using and not Path(ref).is_file():return self.warn('第 '+'、'.join(using)+' 镜需要人设图。请在「资料与人设」勾选授权并选图，或更改镜头类型。')
                for i in indices:
                    if not shots[i]['prompt']:return self.warn(f'第 {i+1} 镜没有画面描述。')
                    try:sd.request(t,shots[i],ref)
                    except ValueError as e:return self.warn(f'第 {i+1} 镜 · {e}')
                detail=('仅第 '+'、'.join(using)+' 镜上传人设图，其余只传文字。\n'+ref if using else '全批只传文字，不上传人物图。')
                if redraw:detail+='\n重画第 '+'、'.join(str(i+1) for i in indices)+' 镜。生成成功才替换，旧图可恢复，更换原画后需要重新导出正片。'
                if kling.selected(self.cfg):
                    if not c.auto_services(self) and not ask(d,'允许这批可灵任务扣费？',f'可灵 Image 4.0 · 2K · 共 {len(todo)} 张，同时最多画 {min(workers,len(todo))} 张。\n'
                               '可能逐张扣费，不自动重试。停止后已提交的任务仍可能扣费。\n'+detail):return
                elif not c.auto_services(self) and not ask(d,'生成原画',f'共 {len(todo)} 张，同时最多画 {min(workers,len(todo))} 张，可能计费。\n仅在明确限流时自动重试一次。\n'+detail):return
            key=worker_setting(self.cfg)
            if workers!=self.cfg.get(key):
                self.cfg[key]=workers
                self.store.save('settings',self.cfg)
            def commit(values):
                if values!=scenes.boards(t):
                    boards={**t.get('boards',{}),mode:values}
                    def visuals(rows):return [(r.get('path',''),r.get('at'),r.get('motion','自动')) for r in rows]
                    if visuals(values)==visuals(scenes.boards(t)):
                        t['boards']=boards
                        self.persist()
                    else:self.stage_change(boards=boards)
                if any(v.get('generated') for v in values):self.fields['statement'].setCurrentText('含AI生成内容')
            commit(shots)
            d.accept()
            if action=='plan':
                def plan(_):
                    instruction=f'为{mode}写{number}条连续的场景生图提示词。仅输出 JSON，shots 为分镜数组。'+sd.plan_rule(t)+multi_prompt(t,number)
                    values=ai.chat(self.cfg,instruction,dict(歌名=t['song'],主播=c.byline(t),备注=t['notes'],歌词=lines)).get('shots')
                    return shots+sd.parse_plan(t,values,number)
                self.run('正在拟分镜…',plan,lambda values:(commit(values),self.storyboard()))
            elif action in ('draw','redraw'):
                def done(result):
                    values,n,error=result
                    strategy.record(t,n)
                    commit(values)
                    if error:self.warn(f'已保留 {n} 张新原画，另有 {len(todo)-n} 张待补画。'+error)
                    else:self.say(f'已补画 {n} 张原画，按分镜顺序保存。')
                    self.storyboard()
                request,settings=copy.deepcopy(t),self.cfg.copy()
                if kling.selected(settings):settings['_kling_permission']=kling.APPROVED
                def draw_all(report):
                    return make_drawings(request,settings,shots,report,ref,redraw=redraw,
                                         cancelled=QThread.currentThread().isInterruptionRequested)
                self.run('正在制作原画…',draw_all,done,cancellable=True)
        for v in scenes.boards(t):add(v)
        lay.addLayout(row(section_title(mode+'  ·  '+c.clip_name(t),'picture'),1))
        lay.addWidget(hint(c.video_guide(t['artist'],mode)+f'  至少 {scenes.MINIMUM[mode]} 张。起点留空按乐句和强拍分配，手填秒数可指定切镜。'))
        lay.addLayout(row(button('导入多张图',import_files,'outline',icon='folder'),button('添加空镜',lambda:add({})),button('替换图',replace,icon='picture'),
                          button('上移',lambda:move(-1)),button('下移',lambda:move(1)),button('移除',lambda:grid.removeRow(grid.currentRow()),'danger'),1))
        lay.addWidget(grid,1)
        redraw_btn=button('重画勾选',lambda:save('redraw'),'outline')
        def checked_count():
            count=sum(1 for i in range(grid.rowCount()) if grid.item(i,1) and grid.item(i,1).checkState()==Qt.Checked)
            redraw_btn.setText(f'重画勾选 · {count} 张')
            redraw_btn.setEnabled(count>0)
        grid.itemChanged.connect(checked_count)
        grid.model().rowsRemoved.connect(checked_count)
        checked_count()
        if grid.rowCount():grid.selectRow(0)
        lay.addLayout(row(button('查看本镜提示词',inspect,'outline'),button('恢复旧图',restore_image),
                          1,button('勾选全部',toggle_group),redraw_btn))
        from . import agent_direction
        ref=agent_direction.reference(t,self.cfg)
        lay.addWidget(hint('人物动作镜头使用已授权人设图  ·  '+Path(ref).name if ref else
                           '未设置授权人设图。可绘制空景，或在「资料与人设」勾选授权并选图。'))
        lay.addLayout(row(button('DeepSeek 拟分镜',lambda:save('plan'),icon='pen'),label('同时画','muted'),parallel,
                          button('可灵补画缺图' if kling.selected(self.cfg) else '千问补画缺图',lambda:save('draw'),'outline',icon='picture'),1,
                          button('取消',d.reject),button('保存分镜',lambda:save(),'primary')))
        d.exec()
