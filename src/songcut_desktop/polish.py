"""Local quality loop. Only UI callbacks can authorize remote work or commit revisions."""
import copy
from dataclasses import replace
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QSpinBox, QListWidget, QListWidgetItem, QDialog
from songcut_agent import ced, quality as q
from songcut_agent.listening import concerns, note_key
from . import audio_review, ced_runtime, core as c, cut_review, recognition, selection
from .design import ask, button, heading, hint, row, form
from .production import dialog


def settings(host):
    d, lay = dialog(host, "智能精修", 610, 550)
    lay.addWidget(heading("本地检查切点、漏歌和同曲片段"))
    lay.addWidget(hint("检查整场录播，跳过已建、已勾选和手改区间。先预览再保存，可撤销上次精修。"))
    auto = QCheckBox("自动补齐首尾并复查（单侧最多延长 15 秒，合并仍逐轮确认）")
    auto.setChecked(True)
    lay.addWidget(auto)
    titles = QCheckBox("补查未核实歌名（联网发送指纹、查询歌词）")
    listen = QCheckBox("千问复听疑点与改动后的片段（可能计费）")
    if not audio_review.available(host.cfg):
        listen.setText("未配置千问，跳过联网复听")
        listen.setEnabled(False)
    for item in (titles,listen):
        lay.addWidget(item)

    def spin(n,lo,hi,unit):
        w = QSpinBox()
        w.setRange(lo,hi)
        w.setSuffix(unit)
        w.setValue(n)
        return w

    rounds = spin(2,1,4," 轮")
    calls = spin(4,1,20," 次")
    minutes = spin(15,1,120," 分钟")
    price = spin(0,0,100000," 分 / 次")
    limit = spin(0,0,100000," 分")
    lay.addLayout(form(("调整上限",rounds),("复听请求上限",calls),("累计音频上限",minutes),
                        ("预估每次最高费用",price),("预估费用上限",limit)))
    def toggle(active):
        for w in (calls,minutes,price,limit):
            w.setEnabled(active)
    listen.toggled.connect(toggle)
    toggle(False)
    lay.addWidget(hint("费用按人民币分估算，填 0 跳过金额限制。实际账单由服务商决定。次数和时长为本次硬上限，失败也计入次数。"))
    lay.addLayout(row(button("取消", d.reject),1,button("开始检查", d.accept,"primary")))
    try:
        while d.exec()==QDialog.Accepted:
            if listen.isChecked() and limit.value() and not price.value():
                from PySide6.QtWidgets import QMessageBox
                QMessageBox.information(d,"费用限制","设置金额上限时，请同时填写每次请求的预估最高费用。")
                continue
            budget = q.Budget(calls.value() if listen.isChecked() else 0, minutes.value()*60,limit.value(),price.value())
            return rounds.value(), titles.isChecked(), budget, auto.isChecked()
    finally:
        d.deleteLater()


def signature(root):
    return c.encode([root["identity"],root["candidates"],root.get("song_edits",{}),root.get("transcript")])


def commit(host, data, msg, undo=False, *, automatic=False, before_merge=None):
    t = host.t
    selection.ensure_source(t)
    update = dict(t, candidates=data["candidates"], music=data.get("music",[]),
                  song_edits=data.get("song_edits",{}),
                  audio_notes=data.get("audio_notes",{}), message=msg, auto_pick=None)
    if automatic:
        from .autocut import pick_token
        update["transcript"] = data.get("transcript","")
        update["auto_pick"] = pick_token(update)
    update["quality_undo"] = None if undo else dict(candidates=copy.deepcopy(t["candidates"]), music=copy.deepcopy(t.get("music",[])),
        after=signature(update), children=sorted(host.existing()),
        song_edits=copy.deepcopy(t.get("song_edits",{})),auto_pick=t.get("auto_pick"))
    if automatic and before_merge and not t["candidates"]:
        # A first scan has no previously saved list. Preserve the pre-edit intervals.
        original=dict(update,candidates=before_merge)
        update["quality_undo"].update(candidates=before_merge,music=copy.deepcopy(before_merge),
                                      auto_pick=pick_token(original))
    host.store.save(t["id"],update)
    t.update(update)
    host.load()
    host.reply = msg
    host.plan_saved = True
    host.show_candidates = True
    host.retry_picks = [i for i,s in enumerate(t["candidates"],1) if c.interval(s) in host.checked_spans]
    if t["candidates"]:
        host.picker_step()


def undo(host):
    t = host.t
    old = t.get("quality_undo")
    if (not old or old["after"] != signature(t)
            or sorted(host.existing()) != [tuple(x) for x in old["children"]]):
        host.reply = "没有可撤销的精修，或项目、候选已变化。为保护后续编辑，未恢复。"
        return
    selected_parts=t["candidates"]
    selected=[i for i,s in enumerate(selected_parts,1) if c.interval(s) in host.checked_spans]
    if ask(host,"撤销调整","恢复上次调整前的候选和分段？已完成的复听意见仍按原时间保存。"):
        restored=dict(t,candidates=old["candidates"],music=old["music"],
                      song_edits=old.get("song_edits",t.get("song_edits",{})),auto_pick=old.get("auto_pick"))
        from .autocut import awaiting_pick
        commit(host,restored,"已恢复上次调整前的候选。",True,automatic=awaiting_pick(restored))
        if len(old["candidates"])==len(selected_parts):
            host.retry_picks=selected


def manual_join(host, numbers):
    t = host.t
    parts = t["candidates"]
    nums = sorted(set(numbers or (host.chat.picker.selected() if host.chat.picker else [])))
    if (len(nums)<2 or nums[0]<1 or nums[-1]>len(parts)
            or nums[-1]-nums[0]+1!=len(nums)):
        host.reply = "请选择原列表中连续的候选，例如「合并第1、2段」。中间若含另一首歌，请分别建曲。"
        return
    lo,hi = nums[0]-1,nums[-1]
    items = parts[lo:hi]
    merged = q.join(items)
    if q.intersects(q.span(merged),q.protected(t,host.existing())):
        host.reply = "选区含已建项目、草稿或手动修改，未合并。"
        return
    names = {q.key(p["song"]) for p in items if p["song"]}
    if len(names)>1 or merged["end"]-merged["start"]>600000:
        host.reply = "歌名冲突或总长超过 10 分钟，请先核实各段。"
        return
    if not merged["song"]:
        merged["song"] = next((p["song"] for p in items if p["song"]), "")
    if ask(host,"合并为同一首歌",f"第 {lo+1} 至 {hi} 段  {merged['song'] or '待核歌名'}\n"
            f"{c.clock(merged['start'])} – {c.clock(merged['end'])}\n将保留中间原声和画面。请确认是同一次演唱。"):
        revised = q.apply(parts,[(lo,hi,merged)],t["duration"])
        commit(host,dict(t,candidates=revised,music=revised),"已合并。制作时默认自动检查停唱插话，也可用「处理插话」手动试听。")


def choose_changes(host, proposals, turn):
    d,lay = dialog(host,"核对精修建议",700,420)
    lay.addWidget(heading(f"第 {turn} 轮   ·   {len(proposals)} 处建议"))
    lay.addWidget(hint("勾选要应用的调整。合并会保留中间原声，注意区分同一首歌的多次演唱。"))
    results = QListWidget()
    for i,j,s in proposals:
        label = f"{i+1}–{j}" if j>i+1 else str(i+1)
        entry = QListWidgetItem(f"{label}   {s['refinement']}    {s['song'] or '待核歌名'}    "
                                f"{c.clock(s['start'])} – {c.clock(s['end'])}")
        entry.setCheckState(Qt.Unchecked if j>i+1 else Qt.Checked)
        results.addItem(entry)
    lay.addWidget(results)
    def preview():
        i,j,s = proposals[max(0,results.currentRow())]
        cue = s.get("cue",s["start"]+3000)
        host.pause_preview()
        host.seek(max(0,cue-4000))
        host.limit = min(host.t["duration"],cue+6000)
        host.play_preview()
    lay.addLayout(row(button("试听选中处",preview),1,button("跳过本轮",d.reject),button("应用勾选并复查",d.accept,"primary")))
    try:
        if d.exec()!=QDialog.Accepted:
            return []
        return [item for k,item in enumerate(proposals) if results.item(k).checkState()==Qt.Checked]
    finally:
        host.pause_preview()
        d.deleteLater()


class QualityRun:
    auto_merge = False

    def __init__(self,host,options):
        self.host = host
        self.limit,self.lookup,self.budget,self.auto = options
        self.root = host.t
        self.initial = signature(self.root)
        self.data = copy.deepcopy(self.root)
        self.data.setdefault("audio_notes",{})
        self.children = host.existing()
        self.fixed = q.protected(self.root, self.children) | set(host.checked_spans)
        self.cfg = host.cfg.copy()
        self.round = 0
        self.logs = []
        self.frames = []
        self.pauses = []
        self.rows = []
        self.changed = {}
        self.before_merge = None
        self.skipped = set()
        self.attempted = set()

    def guard(self):
        t = self.host.t
        if t is not self.root or t["locked"] or self.initial != signature(t) or self.children.keys()!=self.host.existing().keys():
            raise ValueError("当前项目发生变化，未应用精修。")
        selection.ensure_source(t)

    def start(self):
        self.guard()
        self.host.run("正在检查录播和切点…",self.inspect,self.after_scan,cancellable=True)

    def inspect(self,report):
        t = self.data
        mode = self.cfg.get("ced_mode",ced_runtime.AUTO)
        if t.get("transcript"):
            try:
                self.rows = c.subtitles(t["transcript"])
            except (OSError,ValueError):
                self.logs.append("字幕不可用，已跳过。")
        if not t["candidates"]:
            t["music"] = selection.local_segments(t,self.cfg,report)
        else:
            t["music"] = copy.deepcopy(t["candidates"])
        # A previous automatic name can describe just one song in a long span.
        pins = set(self.fixed)
        for s in t["candidates"]:
            long_take = self.auto_merge and s["end"]-s["start"]>=300000
            if s.get("pieces") or (s.get("song") and (
                    not long_take or s.get("refinement","").startswith("连唱拆分"))):
                pins.add(q.span(s))
        parts,info = cut_review.review(t,pins,self.rows,report,ced_mode=mode,pauses=self.pauses)
        if self.auto_merge and not self.root["candidates"] and any(
                p.get("refinement","").startswith("连唱拆分") for p in parts):
            self.before_merge = copy.deepcopy(t["music"])
        self.logs.append(cut_review.summary(parts)+info)
        if self.auto_merge:
            previous={q.span(p) for p in self.root["candidates"]}
            for p in parts:
                if p.get("refinement")=="疑似漏歌" and q.span(p) not in previous:
                    self.logs.append(f"补回疑似漏歌 · {c.clock(p['start'])} – {c.clock(p['end'])}，请试听。")
        if not parts:
            return
        t["candidates"] = recognition.prepare(t,parts,self.children)
        self.frames,info = ced_runtime.analyze(t,mode,report)
        if self.frames:
            for p in t["candidates"]:
                if not q.intersects(q.span(p),self.fixed):
                    p["ced"] = ced.describe(self.frames,*q.span(p))
        report("完成本地复核")

    def after_scan(self,_):
        self.guard()
        t = self.data
        if not t["candidates"]:
            self.host.reply = "未找到可靠候选。"+''.join(self.logs)
            return
        self.fixed |= q.protected(t,self.children)
        q.apply(t["candidates"],[],t["duration"])
        if self.lookup:
            targets = [i for i in recognition.retry_indices(t,[],())
                       if not q.intersects(q.span(t["candidates"][i]),self.fixed)]
            tools = recognition.fingerprint_tools(self.cfg)
            if targets and tools and (c.auto_services(self.host) or ask(self.host,"确认联网补查",
                    f"待核 {len(targets)} 段。向网易云发送每段最多 5 个本地指纹，有字幕时向 LRCLIB 查询候选名。"
                    "首次使用会下载指纹工具。不发送原声和字幕。继续？")):
                def work(report):
                    groups = selection.evidence([t["candidates"][i] for i in targets],self.rows,context_ms=0)
                    results,issues = recognition.retry_titles(t,targets,groups,self.cfg,report,False,tools)
                    for idx,item in zip(targets,results):
                        t["candidates"][idx] = item
                    self.logs.append(f"补查 {len(results)} 段，核实 {sum(recognition.title_verified(p) for p in results)} 段。")
                    self.logs.extend(issues)
                return self.host.run("正在补查歌名…",work,self.verify,cancellable=True)
            if targets:
                self.logs.append("未进行联网识曲。")
        self.verify()

    def verify(self,_=None):
        self.guard()
        parts = self.data["candidates"]
        report = f"第 {self.round+1} 轮复核"
        if self.budget.calls and self.budget.used < self.budget.calls:
            pending = []
            estimate = replace(self.budget)
            for s in parts:
                k = note_key(self.data,s)
                if (q.intersects(q.span(s),self.fixed) or q.note(self.data,s) or k in self.attempted
                        or (self.round and q.span(s) not in self.changed)
                        or (not self.round and not concerns(s))):
                    continue
                if estimate.reserve(s["end"]-s["start"]):
                    pending.append(s)
                if len(pending)>=10:
                    break
            if pending:
                text = "\n".join(f"{c.clock(s['start'])} – {c.clock(s['end'])}" for s in pending)
                if c.auto_services(self.host) or ask(self.host,report+" · 确认联网复听",
                        f"将发送以下区间的完整单声道原声（含说话）到阿里云百炼千问，可能计费。\n{text}\n"
                        f"本批 {len(pending)} 次，累计最多 {estimate.used} 次、{estimate.ms/1000:.1f} 秒。"
                        "拒绝后本次只做本地复查。确认发送？"):
                    return self.host.run(report,lambda p:self.listen(pending,p),self.decide,cancellable=True)
                self.budget.calls = 0
        self.decide()

    def listen(self,pending,report):
        for s in pending:
            k = note_key(self.data,s)
            report("正在复听 "+c.clock(s["start"]))
            if not self.budget.reserve(s["end"]-s["start"]):
                break
            self.attempted.add(k)
            try:
                self.data["audio_notes"][k] = audio_review.listen(self.data,s,self.cfg,report)
            except (OSError,ValueError) as exc:
                if "已停止" in str(exc):
                    raise
                self.logs.append("复听中断，改用本地复查。"+str(exc)[:120])
                self.budget.calls = 0
                break

    def decide(self,_=None):
        self.guard()
        restored = q.regressions(self.data,self.changed)
        if restored:
            self.logs.append(f"复听发现新增问题，已回退 {restored} 处调整。")
        if self.round >= self.limit:
            return self.finish()
        changes = q.plan(self.data,self.rows,self.frames,self.fixed)
        changes = [p for p in changes if q.span(p[2]) not in self.skipped]
        if not changes:
            return self.finish()
        manual = [item for item in changes if not self.auto or (item[1]-item[0]>1 and not self.auto_merge)]
        selected = choose_changes(self.host,manual,self.round+1) if manual else []
        selected = [p for p in changes if p not in manual or p in selected]
        self.skipped.update(q.span(p[2]) for p in changes if p not in selected)
        if not selected:
            return self.finish()
        t = self.data
        if self.auto_merge and self.before_merge is None and any(j>i+1 for i,j,_ in selected):
            self.before_merge = copy.deepcopy(t["candidates"])
        self.changed = {q.span(s):t["candidates"][i:j] for i,j,s in selected}
        self.skipped.update(self.changed)
        t["candidates"] = q.apply(t["candidates"],selected,t["duration"])
        for i,j,s in selected:
            if self.auto_merge and j>i+1:
                self.logs.append(f"自动合并《{s['song']}》的 {j-i} 个片段，{c.clock(s['start'])} – {c.clock(s['end'])}。")
        self.logs.append(f"第 {self.round+1} 轮合并 {sum(j>i+1 for i,j,s in selected)} 处，补齐首尾 {sum(j==i+1 for i,j,s in selected)} 段。")
        self.round += 1
        self.verify()

    def summary(self):
        t = self.data
        parts = t["candidates"]
        notes = [q.note(t,s) for s in parts]
        unresolved = sum(bool(concerns(s,n)) for s,n in zip(parts,notes))
        speech = sum(bool(q.speech_windows(s,self.rows)) for s in parts)
        summary = (f"候选 {len(parts)} 段，歌名待核 {sum(not recognition.title_verified(s) for s in parts)} 段。"
                   f"当前区间有复听意见 {sum(map(bool,notes))} 段，仍需试听 {unresolved} 段。"
                   f"本次复听请求 {self.budget.used} 次。")
        if speech:
            summary += f"有 {speech} 段存在插话线索，制作视频时默认自动处理把握高的停唱插话。"
        if self.budget.calls and any(not n and concerns(s) and not q.intersects(q.span(s),self.fixed)
                                     for s,n in zip(parts,notes)):
            summary += "部分疑点尚未复听，请核对本次额度、单段长度或分批复听。"
        return summary + "\n"+"\n".join(self.logs)

    def finish(self):
        self.guard()
        t = self.data
        parts = t["candidates"]
        summary = self.summary()
        if not ask(self.host,"保存精修结果",summary+"\n\n替换当前候选列表？保留原片和已建项目，可发送「撤销智能精修」。"):
            self.host.reply = "未应用候选修改。已发送的请求可能产生费用。"
            return
        commit(self.host,dict(t,music=copy.deepcopy(parts)),summary)


def start(host):
    opts = settings(host)
    if opts:
        QualityRun(host,opts).start()
    else:
        host.reply = "已取消智能精修。"
