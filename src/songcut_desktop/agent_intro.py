"""Local evidence and user overrides for the optional cold open."""
import copy
from pathlib import Path
import re
import subprocess

from . import core as c, highlight
from . import sound
from . import stage
from .design import ask


def manual(t):
    if t.get('video_mode')==c.LIVE:return False
    return bool(t.get('intro_range') or t.get('intro_policy') == 'manual'
                or (not t.get('intro_policy') and (t.get('intro_enabled') or highlight.requested(t) != 8)))


def key(t):
    return [t['song'], t['start'], t['end']]


def decided(t):
    return t.get('video_mode')==c.LIVE or manual(t) or (t.get('intro_policy')!='live' and t.get('intro_key')==key(t))


LIVE_NOTE='直播原画从原切点播放，不加精彩前置。'


def for_mode(t, mode, fields):
    """Constrain the proposed mode, which can differ from the active one."""
    if mode!=c.LIVE:
        return {} if fields.get('intro_policy')=='live' else fields
    return dict(intro_enabled=False,intro_range=None,intro_policy='live',intro_key=key(t),intro_reason=LIVE_NOTE)


def describe(t):
    if t.get('video_mode')==c.LIVE:return LIVE_NOTE
    state = '开启 · '+highlight.describe(t) if t.get('intro_enabled') else '关闭'
    reason = '保留手动设置' if manual(t) else t.get('intro_reason','') if decided(t) else ''
    return '精彩前置 · '+state+(' · '+reason if reason else '')


def evidence(t, rows):
    """Read only this cut. No waveform, paths or proposed timecodes leave the host."""
    duration = t['end']-t['start']
    if not (3000 <= duration <= 1200000 and 0 <= t['start'] and Path(t['source']).is_file()):
        return {}
    try:
        env, attack = sound.energy(t['source'], span=(t['start'], t['end']))
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}
    try:
        candidate = highlight.candidate(t, rows, env, attack)
    except ValueError:
        return dict(可用片段=False)
    opening = float(env[:120].mean())
    peak = float(env[candidate.start//50:candidate.end//50].mean())
    return dict(可用片段=peak >= .18, 开头相对强度=round(opening,2), 候选相对强度=round(peak,2),
                选段依据=candidate.reason, 每秒强起音数=round(float((attack>.38).mean())*20,2))


def decision(t, facts, suggestion=None, goal=''):
    if t.get('video_mode')==c.LIVE:
        return for_mode(t,c.LIVE,{})
    if manual(t):
        return {}
    length = t['end']-t['start']
    seconds = suggestion['seconds'] if suggestion else (6 if length < 90000 else 8)
    enabled = False
    if re.search(r'(不要|关闭|别|不加|不用|取消|禁用|不做)(?:加|做|开启)?精彩前置',goal):
        reason = '按要求保留原开头'
    elif length < 30000:
        reason = '不足 30 秒，避免短时间内重复播放'
    elif facts.get('可用片段') is False:
        reason = '没有找到能避开标记插话且强度足够的片段'
    elif suggestion:
        enabled, reason = suggestion['enabled'], suggestion['reason']
    elif facts and facts['候选相对强度'] >= facts['开头相对强度']+.18:
        enabled, reason = True, facts['选段依据']+'突出，适合在较缓的开头前试听'
    else:
        reason = '开头与候选段落的强度差较小' if facts else '缺少可判断的音频线索，保留原开头'
    return dict(intro_policy='auto', intro_key=key(t), intro_enabled=enabled,
                intro_seconds=seconds, intro_reason=reason)


def changes_preview(t, fields):
    return any(t.get(k)!=fields[k] for k in ('intro_enabled','intro_range','intro_seconds') if k in fields
               and (t.get('intro_enabled') or fields.get('intro_enabled')))


def save(host, fields):
    if changes_preview(host.t,fields):
        host.stage_change(**fields)
    else:
        host.t.update(fields)
        host.persist()


def adjust(host, action):
    t = host.t
    if action=='show_intro' or t['video_mode']==c.LIVE:
        host.reply = describe(t)
        return
    if t['video'] or t.get('check'):
        host.reply = '已保留成片和预检，请在新版本中调整精彩前置。'
        return
    if action=='edit_intro':
        host.intro_settings()
        host.reply = describe(t)
        return
    original = key(t)
    def apply(fields):
        if host.t is not t or original!=key(t) or t['locked'] or t['video'] or t.get('check'):
            raise ValueError('当前单曲已变化，未修改精彩前置。')
        if t.get('sample') and changes_preview(t,fields) and not ask(host,'调整精彩前置','小样需重做，原文件保留在磁盘。继续？'):
            host.reply = '已保留原小样和前置设置。'
            return
        save(host,fields)
        host.plan_saved = True
        host.reply = describe(t)
    if action in ('intro_on','intro_off'):
        apply(dict(intro_enabled=action=='intro_on',intro_policy='manual'))
        return
    if manual(t) and (host.plan_loop or not ask(host,'改为自动判断','将替换本曲手动开关和选段。继续？')):
        host.reply = describe(t)
        return
    request = copy.deepcopy(t)
    request.update(intro_policy='auto',intro_range=None)
    def work(report):
        rows = stage.lyrics(request) if Path(request.get('subtitle') or '').is_file() else []
        facts = evidence(request, rows)
        return dict(decision(request,facts),intro_range=None)
    host.run('正在本机比较开头与精彩段落…',work,apply,cancellable=True)
