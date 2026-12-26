"""Human approval boundary between the stdio server and the existing desktop actions."""
import sqlite3

from PySide6.QtCore import QTimer
from songcut_agent.bridge import Inbox, QUEUE, validate, read_projects

from . import agent
from .design import ask


COMMANDS = {
    'local_scan': '本地分段', 'scan': '综合选曲', 'retry_titles': '复核待定歌名',
    'listen': 'AI 复听', 'build': '建立项目', 'sample': '制作小样',
    'export': '导出正片', 'check': '投稿预检'
}


class DesktopRequests:
    def __init__(self, host):
        self.host = host
        self.inbox = None
        self.job = None
        self.timer = QTimer(host)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2000)
        self.refresh()

    def refresh(self):
        folder = self.host.store.directory
        btn = self.host.chat.requests
        if not (folder / QUEUE).is_file():
            self.inbox = None
            btn.hide()
            return
        try:
            if not self.inbox:
                self.inbox = Inbox(folder)
            count = len(self.inbox.pending())
            btn.setVisible(bool(count))
            btn.setText(f'MCP 待确认  ·  {count}')
        except sqlite3.Error:
            btn.hide()

    def review(self):
        h = self.host
        if h.busy or h.action or self.job or not self.inbox:
            return
        self.timer.stop()
        try:
            keys = self.inbox.pending()
            if not keys:
                return
            key = keys[0]
            try:
                job = self.inbox.get(key)
                t = validate(h.tasks, job)
                action, numbers = job['action'], job['numbers']
                label = COMMANDS[action]
                rows = [f"{n:02}   {agent.span(t['candidates'][n-1])}   "
                        f"{t['candidates'][n-1].get('song') or '待识曲'}" for n in numbers]
                if action in ('scan','local_scan') and t['candidates']:
                    rows.append('重新分段可能替换已有候选，请先核对。')
                if action == 'retry_titles':
                    rows.append('按本场待核歌名范围复核，跳过受保护片段。')
                message = '\n'.join([f'项目  {agent.project_name(t)}', f'操作  {label}',
                                     *rows, '', '确认后在声帧执行。联网和收费操作仍会另行询问。'
                                     '点取消将拒绝本次请求。'])
                if not ask(h, 'MCP 请求 · '+key[:8], message):
                    self.inbox.change(key, 'pending', 'declined')
                    return
                # A client can withdraw the request while this dialog is open.
                validate(h.tasks, job)
                validate(read_projects(h.store.directory), job)
            except (ValueError, KeyError, TypeError, IndexError):
                self.inbox.change(key, 'pending', 'stale')
                h.say('MCP 请求已失效，未执行。请重新读取项目与候选。')
                return
            if not self.inbox.change(key, 'pending', 'running'):
                h.say('MCP 请求已过期或已被撤回。')
                return
            try:
                h.list.setCurrentItem(h.nodes[t['id']])
                h.chat.refresh()
                if h.t is not t or h.busy or h.action:
                    raise ValueError('无法切换到目标项目。')
                validate(h.tasks, job)
                self.job = job
                self.saved = False
                h.plan_saved = False
                suffix = ' · '+ '、'.join(map(str,numbers)) if numbers else ''
                h.request('MCP 已确认 · '+label+suffix,
                          approved=(action, numbers if action in ('listen','build') else None))
            except Exception:
                self.job = None
                self.inbox.change(key, 'running', 'failed')
                h.say('MCP 请求未完成，请检查目标项目。')
        except sqlite3.Error:
            h.say('无法读取 MCP 请求队列，请稍后再试。')
        finally:
            self.refresh()
            self.timer.start()

    def finish(self, error):
        job, self.job = self.job, None
        if not job:
            return
        h = self.host
        t = h.t
        status = 'failed'
        if not error and t and t['id'] == job['project_id']:
            action = job['action']
            if action == 'build':
                ok = h.step and h.step.action == 'created'
            elif action == 'listen':
                ok = h.plan_saved
            elif action in ('sample','export'):
                ok = bool(t.get('sample' if action=='sample' else 'video'))
            else:
                ok = self.saved
            status = 'completed' if ok else 'not_completed'
        try:
            self.inbox.change(job['request_id'], 'running', status)
        except sqlite3.Error:
            h.say('请核对执行结果，MCP 状态暂时无法写入。')
