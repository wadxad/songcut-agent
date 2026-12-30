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


def inline(text):
    """Only generate trusted formatting. Media, links and raw HTML stay inert."""
    def style(m):
        if m[1]:
            return f'<span style="background-color:#34363a;color:#f0d29e;">{m[1]}</span>'
        return f'<b style="color:#f1ce92;">{m[2]}</b>'
    return _LITERAL.sub(style, escape(text))


def render(markdown):
    """A small, selectable Markdown subset for narrow Qt labels."""
    out = []
    for line in markdown.splitlines():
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
        content = inline(line).replace('　', '&nbsp;&nbsp;&nbsp;')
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
    if len(lines)>=2 and lines[0] in ('成片已导出并通过解码检查。','已生成带声小样。'):
        sample = lines[0]=='已生成带声小样。'
        name = re.split(r'[\\/]',lines[1])[-1]
        body = ['## '+('小样已生成' if sample else '成片已导出'), '**'+name+'**'+('' if sample else '　·　解码检查通过')]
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
