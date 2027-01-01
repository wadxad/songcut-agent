"""Read-only presentation of assistant replies, including older saved reports."""
from dataclasses import dataclass
from collections import Counter
from html import escape
import re


@dataclass(frozen=True)
class Report:
    markdown: str
    sections: tuple[tuple[str, str], ...] = ()


_HEADER = re.compile(r"候选 (\d{1,6}) 段，歌名待核 (\d{1,6}) 段。")
_RECHECK = re.compile(r"复核了 (\d+) 段，(\d+) 段高把握，(\d+) 段仍待核。同步了 (\d+) 个单曲项目。")
_SPLIT = re.compile(r"自动拆分 · (.+)结束 ([\d:.]+)，(.+)开始 ([\d:.]+)。")
_WARNING = re.compile(r"服务异常|提取失败|请求超时|查询失败|未完成|不可用|未找到 Node|未进行联网|跳过联网|没有可用识曲|已回退")
_NUMBERS = re.compile(r"(待核歌名|优先试听|歌名有依据，完整度请试听) · 第 ([\d、]+) 段")
_LITERAL = re.compile(r"\x60([^\x60\n]+)\x60|\*\*([^*\n]+)\*\*")


# Saved model responses are untrusted. Never inherit the composer's DIRECT set.
OPEN = frozenset("""
微调歌词 调整切点 成片设置 手动取景 查看分镜 查看精彩前置 查看歌切方案 查看图片 查看封面
播放小样 播放成片 播放修复音轨 查看历史成片 打开目录 投稿资料 查看候选标题
新手指引 项目进度 查看任务 查看记忆 帮助 主播管理 设置 导入录播 导入成品
查看制作 查看导出 查看投稿 查投稿状态
候选歌曲 全部候选 试听这首 调整这首 查看疑点 查看复听结果 查看勾选的歌曲
""".split())
_FILL = frozenset("""
继续制作 原唱是谁
自动歌切 自动选曲 本地分段 本地转写 精修分段 智能精修 补查漏识 重查这首 重新识曲
复核待定歌名 勾选推荐 清空勾选 合并勾选片段 勾选的歌名重新识别 建立项目 做已建项目歌切
确认制作 更新方案 换一个形式 封面换一种形式 换个视频形式 取消方案 上一个方案
规划歌切形式 自动对词 重新对词 用粤语转写 用粤语重查这首 整场用粤语转写
制作小样 生成背景 生成封面 补画分镜 消除说话声 保存切点 还原切点 恢复逐次确认
自动判断精彩前置 开启精彩前置 关闭精彩前置 调整精彩前置 换一段前置 重做成片
这张调亮一点 这张调暖一点 撤销改图 导出正片 继续任务 查原唱 重新核实原唱
生成标题 换一批标题 选择封面 选择成片 选择主播 创作声明 投稿预检 上传并填稿 原页续填 登记BV
""".split()) | {'AI 重新取景','换成多图 PV','封面调暖一点','改成多图 PV'}
_ALIASES = {'核验原页':'查投稿状态','试听调整':'微调歌词','试听调整歌词':'微调歌词','历史版本':'查看历史成片',
            '查看方案':'查看歌切方案','模型与路径设置':'设置','导入已有成品':'导入成品'}
_FIELDS = {'原唱：歌手名':'原唱：','歌名：歌曲名称':'歌名：','歌名：曲名':'歌名：',
           '主播：名字':'主播：','标题：新标题':'标题：','标题：自定义内容':'标题：'}
_QUOTED = re.compile(r'「([^「」\n]{1,20})」|“([^“”\n]{1,20})”')


def opens(command):
    return command in OPEN or bool(re.fullmatch(r'播放历史(?:成片|小样)[1-9][0-9]{0,3}',command))


def action(label):
    command = _ALIASES.get(label,label)
    if opens(command) or command in _FILL or re.fullmatch(
            r'\d{1,4}重新识曲|用第\d{1,2}个标题|第\d{1,4}首用粤语(?:转写|重查)',command):
        return command
    return _FIELDS.get(label)


def inline(text, links=None):
    """Only numeric handles generated here can become Qt anchors."""
    def anchor(label):
        command = action(label) if links is not None else None
        if not command:
            return label
        key = f'step:{len(links)}'
        links[key] = command
        color = '#88dfd1' if opens(command) else '#f1c682'
        return f'<a href="{key}" style="color:{color};text-decoration:underline;">{label}</a>'

    def quoted(s):
        return _QUOTED.sub(lambda m: m[0][0]+anchor(m[1] or m[2])+m[0][-1],s)

    def style(m):
        if m[1]:
            return f'<span style="background-color:#34363a;color:#f0d29e;">{anchor(m[1])}</span>'
        return f'<b style="color:#f1ce92;">{quoted(m[2])}</b>'
    parts = []
    start = 0
    escaped = escape(text)
    for m in _LITERAL.finditer(escaped):
        parts.extend((quoted(escaped[start:m.start()]),style(m)))
        start = m.end()
    return ''.join(parts)+quoted(escaped[start:])


def guidance_line(line, help_page):
    line = line.replace('句建议试听，已在「试听调整」中标黄。','句时间待核对。点「微调歌词」逐句试听。')
    line = line.replace('点「试听调整」检查','点「微调歌词」检查')
    line = line.replace('先播放小样','先点「播放小样」')
    line = line.replace('「上传并填稿」会立即上传一次','发送「上传并填稿」会上传一次')
    line = line.replace('点击「上传并填稿」直接上传一次。再次点击','发送「上传并填稿」上传一次。再次发送')
    prefix = '**建议操作**　'
    if line.startswith(prefix) and action(label:=line[len(prefix):]):
        return prefix+'「'+label+'」'
    if help_page:
        return '　·　'.join('「'+part+'」' if action(part) else part for part in line.split('　·　'))
    return line


def render(markdown, links=None):
    """A small, selectable Markdown subset for narrow Qt labels."""
    out = []
    help_page = '导入录播后可以说\n' in markdown
    for line in markdown.splitlines():
        if links is not None:
            line = guidance_line(line,help_page)
        top = 8 if out else 0
        if not line.strip():
            if out:
                out.append('<p style="margin:0;font-size:4px">&nbsp;</p>')
            continue
        style = ''
        if heading := re.match(r"^(#{1,6}) +(.+)", line):
            size = 16 if len(heading[1]) <= 2 else 14
            line = heading[2]
            style = f'font-size:{size}px;font-weight:600;color:#f7f3e9;'
        elif line.startswith(('- ', '* ', '+ ')):
            line = '•  ' + line[2:]
        elif line.startswith('> '):
            style = 'font-size:12px;color:#b6bac4;'
            line = line[2:]
        elif line.startswith('! '):
            style = 'color:#ffb594;font-size:13px;'
            line = line[2:]
        if line.startswith('**待核歌名**'):
            top = 12
        content = inline(line,links).replace('　', '&nbsp;&nbsp;&nbsp;')
        out.append(f'<p style="margin:0;margin-top:{top}px;{style}">{content}</p>')
    return ''.join(out)


def numbers(raw):
    return "、".join(n.zfill(2) for n in raw.split("、") if n)


def warnings(lines):
    alerts = list(dict.fromkeys(s for s in lines if _WARNING.search(s)))
    if not alerts:
        return []
    time, sep, issue = alerts[0].partition(" · ")
    first = f"{issue}  ·  {time}" if sep and re.fullmatch(r'[\d:.]+', time) else alerts[0]
    if len(first) > 50:
        first = first[:48] + '…'
    return ["! " + first + (f" 等 {len(alerts)} 项" if len(alerts)>1 else "")]


def report(text):
    """Derive summaries only from this message. Never use today's song numbers for old runs."""
    lines = text.splitlines()
    if not lines:
        return Report(text)
    if lines[0].endswith('》 · 待确认') and '\n### 方案依据\n' in text:
        main,_,details=text.partition('\n### 方案依据\n')
        reason,_,shots=details.partition('\n### 分镜草案\n')
        sections=[('方案依据',reason)]
        if shots:
            sections.append(('分镜草案',shots))
        return Report(main,tuple(sections))
    if len(lines)>=2 and lines[0] in ('成片已导出并通过解码检查。','已生成带声小样。','制作小样已完成。','导出正片已完成。'):
        sample = '小样' in lines[0]
        name = re.split(r'[\\/]',lines[1])[-1]
        body = ['## '+('小样已生成' if sample else '成片已导出'), '**'+name+'**'+('' if sample else '　·　解码检查通过')]
        body.append('「播放小样」　「导出正片」' if sample else '「播放成片」　「打开目录」　「投稿资料」')
        details = [('文件位置',lines[1])]
        for line in lines[2:]:
            if line.startswith('单曲位置　'):
                details.append(('插话处理位置',line[5:].replace('、','\n')))
            elif line!='可以播放成片，或继续准备标题和封面。':
                body.append(line)
        return Report('\n'.join(body),tuple(details))
    if lines[0]=='复核待定歌名已完成。' and len(lines)>1 and _RECHECK.match(lines[1]):
        lines=lines[1:]
    if len(lines)>2 and (one:=re.fullmatch(r"仅复核第 (\d+) 首，本次采样 (\d+) 处。",lines[1])):
        number, samples = one.groups()
        body=[f"## {number.zfill(2)}　·　单曲识别"]
        outcome=next((line for line in lines[2:] if line.startswith((
            "不同位置命中了","新线索指向","新证据仍指向","新证据不足"))),None)
        if outcome:
            if outcome.startswith('新证据仍指向'):
                body.append('**'+lines[0].split(' · ',2)[-1]+'**　与原歌名一致')
            elif outcome.startswith('新线索指向'):
                body.append('**'+outcome.removeprefix('新线索指向')+'**')
            elif outcome.startswith('不同位置命中了'):
                body.append('**'+next((s for s in lines if s.startswith(('疑似连唱 · ','异名待核 · '))),
                                      '不同位置识别出不同歌名，请展开核对。')+'**')
                if not any(s.startswith('命中分布 · ') for s in lines):
                    # Old reports have timestamps but no supplementary probes or verdict.
                    hits=Counter(m[1] for s in lines if (m:=re.fullmatch(r'\d+:\d\d:\d\d\s*·\s*《(.+?)》',s)))
                    if len(hits)>1:
                        body.append('上次命中 · '+'、'.join(f'《{k}》{v} 处' for k,v in hits.most_common()))
                        body.append(f'> 可说「{number}重新识曲」补查，旧记录未重新采样。')
            else:
                body.append('**证据不足，暂时无法确认歌名。**')
            body.extend(s for s in lines if s.startswith(('命中分布 · ','实唱核对 · ')) or '仅 1 处，疑似误识' in s)
            status=next((s for s in lines if '已确认为《' in s),None)
            body.append('> '+('歌名已更新' if status else '已保留原记录')+f'　·　采样 {samples} 处　·　切点未改')
            body.extend(line for line in lines if line.startswith('原唱 · '))
            body.extend(warnings(lines))
            return Report('\n'.join(body), (("识曲明细",text),))
    header = _HEADER.match(lines[0])
    retry = _RECHECK.match(lines[0])
    if not header and not retry:
        if re.match(r'仅复核第 [\d、]+ 首，更新了 \d+ 个歌名。切点保持不变。', lines[0]):
            # Keep the rest visible, since a multi-step request may include other outcomes.
            headline, _, tail = lines[0].partition('。')
            return Report('## 歌名复核\n**' + headline + '**\n' + tail + '\n' + '\n'.join(lines[1:]))
        if text.startswith("导入录播后可以说\n"):
            return Report(re.sub(r'(?m)^(.{1,12}可以说)$', r'### \1', text))
        return Report(text)
    if retry:
        count, verified, pending, synced = retry.groups()
        body = ["## 歌名复核完成", f"复核 {count} 段　高把握 {verified} 段　**待核 {pending} 段**"]
        for line in lines:
            if match := re.match(r'仍待核的编号为 ([\d、]+)', line):
                body.append(f"**待核歌名**　{numbers(match[1])}")
                body.append("> 已保留原歌名，请试听确认。")
        body.extend(warnings(lines))
        if synced != '0':
            body.append(f"已同步 {synced} 个单曲项目")
        body.extend(dict.fromkeys(s for s in lines if s.startswith(('指纹未查完 · ','指纹识曲已恢复'))))
        return Report('\n'.join(body), (("复核明细", text),))

    count, pending = map(int, header.groups())
    if pending > count:
        return Report(text)
    splits, logs, picks = [], [], {}
    automatic = False
    hint = ''
    for line in lines:
        if match := _SPLIT.fullmatch(line):
            left, end, right, start = match.groups()
            splits.append(f"**{left} → {right}**\n> {end}  →  {start}")
            continue
        if match := _NUMBERS.match(line):
            picks[match[1]] = match[2]
        if line.startswith('已保存候选，可发'):
            automatic = True
            hint = '> 建项后自动制作小样和封面，可能计费。\n> 导出和上传需确认。'
        elif line.startswith('试听后勾选并建立项目'):
            hint = '> 试听后勾选并发送「建立项目」。导出和投稿需确认。'
        logs.append(line)

    title = "自动歌切完成" if hint else "分段检查完成"
    body = ["## " + title + ("　·　已保存" if automatic else ""),
            f"候选 {count}　·　已核实 {count-pending}　·　待核 {pending}"]
    body.extend(line for line in lines if line.startswith('**原唱**　已填 '))
    body.extend(dict.fromkeys(s for s in lines if s.startswith(('指纹未查完 · ','指纹识曲已恢复'))))
    disputes=[s for s in lines if s.startswith('异名复核 · ')]
    if disputes:
        body.append(f'> 已复核 {len(disputes)} 段异名，展开处理记录查看各歌名命中次数。')
    if pending and "待核歌名" in picks:
        ids = picks["待核歌名"].split("、")
        suffix = ' 等' if len(ids)<pending or len(ids)>8 else ''
        body.append("**待核歌名**　**" + numbers('、'.join(ids[:8])) + "**" + suffix)
    for label, short in (("优先试听","优先试听"), ("歌名有依据，完整度请试听","试听完整度")):
        if label in picks:
            ids = picks[label].split('、')
            body.append(short + "　" + numbers('、'.join(ids[:6])) + (' 等' if len(ids)>6 else ''))
    checks = []
    if listen := re.search(r"(?:仍需试听|建议试听) (\d+) 段", lines[0]):
        checks.append(f"建议试听 {listen[1]} 段")
    if speech := re.search(r"有 (\d+) 段存在插话线索", lines[0]):
        checks.append(f"疑似插话 {speech[1]} 段")
    if checks:
        body.append('> ' + '　·　'.join(checks))
    body.extend(warnings(logs))
    if hint:
        body.append(hint)
    sections = []
    if splits:
        sections.append((f"自动拆分　·　{len(splits)} 处", "\n\n".join(splits)))
    sections.append(("处理记录", "\n".join(logs)))
    return Report("\n".join(body), tuple(sections))
