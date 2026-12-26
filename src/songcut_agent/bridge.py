"""Studio snapshot and pending requests. No network or desktop dependencies."""
from contextlib import closing
import hashlib
import json
from pathlib import Path, PureWindowsPath
import re
import sqlite3
import time
from uuid import uuid4

from .listening import FIELDS, MAX_MS, concerns, note_key


ACTIONS = {
    "recording": ("local_scan", "scan", "retry_titles", "listen", "build"),
    "clip": ("sample", "export", "check"),
    "product": ("check",),
}
QUEUE = "songcut-requests.sqlite"
TTL = 1800


def read_projects(folder: Path) -> list[dict]:
    # The MCP process opens the main database read-only, including in request mode.
    uri = (folder / "studio.db").resolve().as_uri() + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True, timeout=2)) as db:
            rows = db.execute("SELECT data FROM records WHERE id <> 'settings' ORDER BY rowid DESC")
            return [row for (raw,) in rows if (row := json.loads(raw)).get("kind") in ACTIONS]
    except (sqlite3.Error, ValueError, AttributeError):
        raise ValueError("无法读取项目，请检查声帧工作区或稍后重试。") from None


def project(tasks, project_id):
    for t in tasks:
        if t["id"] == project_id:
            return t
    raise ValueError("未知项目，请重新列出项目。")


def _label(value):
    value = " ".join(str(value or "").split())
    if re.search(r"[/\\]|://", value):
        return "（已隐藏路径）"
    return value[:128]


def _interval(part):
    return part["start"], part["end"]


def _children(tasks, root):
    return {_interval(t["suggested"]): t["id"] for t in tasks
            if t.get("parent_id") == root["id"] and t.get("suggested")}


def revision(tasks, t):
    fields = ("id", "kind", "locked", "identity", "artist", "song", "original", "start",
              "end", "candidates", "audio_notes", "video", "cover", "title", "statement",
              "video_mode", "project_name", "sample", "state")
    current = {k: t.get(k) for k in fields}
    # The classic editor initializes its transient checkboxes on project switch.
    current["candidates"] = [{k: v for k, v in part.items() if k != "picked"}
                             for part in (current["candidates"] or [])]
    data = [current, sorted(_children(tasks, t).items())]
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def summary(tasks, t):
    name = t.get("project_name") or t.get("song")
    if not name and t["kind"] == "recording":
        name = PureWindowsPath(t.get("source", "")).stem
    return dict(project_id=t["id"], name=_label(name) or "未命名", kind=t["kind"],
                parent_id=t.get("parent_id") or None, state=_label(t.get("state")),
                locked=bool(t.get("locked")), candidate_count=len(t.get("candidates", [])),
                has_video=bool(t.get("video")), has_cover=bool(t.get("cover")),
                checked=bool(t.get("check")), revision=revision(tasks, t))


def candidates(tasks, root, view="all", skip_existing=False):
    if root["kind"] != "recording":
        raise ValueError("请选择录播项目。")
    children = _children(tasks, root)
    for number, part in enumerate(root["candidates"], 1):
        child_id = children.get(_interval(part))
        if skip_existing and child_id:
            continue
        note = root.get("audio_notes", {}).get(note_key(root, part))
        flags = concerns(part, note)
        verified = bool(part.get("song") and (part.get("original_url") or
                        part.get("recognition", "").startswith(("高把握", "已有资料", "已核实", "手动确认"))))
        if not {"all": True, "attention": flags, "reviewed": note, "clean": note and not flags,
                "unverified": not verified, "priority": part.get("verdict") == "优先试听"}[view]:
            continue
        review = None
        if note:
            review = {k: note[k] for k, allowed in FIELDS.items() if note.get(k) in allowed}
            cue = note.get("cue_sec")
            if type(cue) is int and 0 <= cue * 1000 < part["end"] - part["start"]:
                review["cue_ms"] = part["start"] + cue * 1000
        yield dict(number=number, song=_label(part.get("song")), original=_label(part.get("original")),
                   start_ms=part["start"], end_ms=part["end"], verdict=_label(part.get("verdict")),
                   title_verified=verified, issues=flags, review=review, child_id=child_id)


def validate(tasks, job):
    t = project(tasks, job["project_id"])
    action, numbers = job["action"], job["numbers"]
    if t.get("locked") or action not in ACTIONS[t["kind"]]:
        raise ValueError("项目已锁定或不支持此操作。")
    if revision(tasks, t) != job["revision"]:
        raise ValueError("项目已变化，请重新获取 revision 和候选编号。")
    if not isinstance(numbers, list) or any(type(n) is not int for n in numbers):
        raise ValueError("编号必须是整数列表。")
    if action in ("build", "listen"):
        parts = t["candidates"]
        if not 1 <= len(numbers) <= (10 if action == "listen" else 50):
            raise ValueError("请指定明确的候选编号，复听最多 10 段，建项目最多 50 段。")
        if any(not 1 <= n <= len(parts) for n in numbers):
            raise ValueError("候选编号越界。")
        used = set(_children(tasks, t))
        for n in numbers:
            part = parts[n-1]
            interval = _interval(part)
            if interval in used:
                raise ValueError("已有项目或重复的片段。")
            used.add(interval)
            if action == "listen" and (note_key(t, part) in t.get("audio_notes", {})
                                       or part["end"]-part["start"] > MAX_MS):
                raise ValueError("片段已复听或超过 10 分钟。")
    elif numbers:
        raise ValueError("该操作不接受候选编号。")
    if action == "retry_titles" and not t["candidates"]:
        raise ValueError("请先分段。")
    if (action == "sample" and t.get("sample")) or (action == "export" and t.get("video")):
        raise ValueError("已有输出，请在桌面端确认是否重新制作。")
    return t


class Inbox:
    """Short-lived, version-bound requests. Only the local UI can claim jobs."""

    def __init__(self, folder: Path):
        self.path = folder / QUEUE
        with closing(self.connect()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, created INTEGER, status TEXT, body TEXT)""")

    def connect(self):
        return sqlite3.connect(self.path, timeout=2, isolation_level=None)

    def submit(self, tasks, project_id, action, revision, numbers):
        job = dict(project_id=project_id, action=action, revision=revision, numbers=numbers)
        validate(tasks, job)
        body = json.dumps(job)
        now = int(time.time())
        with closing(self.connect()) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM jobs WHERE created < ?", (now - 604800,))
            rows = db.execute("SELECT id, body FROM jobs WHERE status='pending' AND created > ?",
                              (now - TTL,)).fetchall()
            for key, existing in rows:
                if existing == body:
                    db.commit()
                    return self.get(key)
            if len(rows) >= 20:
                raise ValueError("等待确认的请求过多，请先在声帧处理。")
            key = uuid4().hex
            db.execute("INSERT INTO jobs VALUES (?, ?, 'pending', ?)", (key, now, body))
            db.commit()
        return self.get(key)

    def pending(self):
        with closing(self.connect()) as db:
            return [row[0] for row in db.execute(
                "SELECT id FROM jobs WHERE status='pending' AND created > ? ORDER BY rowid",
                (int(time.time()) - TTL,))]

    def get(self, key):
        with closing(self.connect()) as db:
            row = db.execute("SELECT created,status,body FROM jobs WHERE id=?", (key,)).fetchone()
        if not row:
            raise ValueError("请求不存在。")
        created, status, body = row
        if status == "pending" and created + TTL <= time.time():
            status = "expired"
        if status == "running" and created + 86400 <= time.time():
            status = "unknown"
        job = json.loads(body)
        return dict(request_id=key, status=status, expires_at=created+TTL,
                    project_id=job["project_id"], action=job["action"],
                    numbers=job["numbers"], revision=job["revision"])

    def change(self, key, old, new):
        with closing(self.connect()) as db:
            updated = db.execute("""UPDATE jobs SET status=? WHERE id=? AND status=?
                                    AND (status!='pending' OR created > ?)""",
                                 (new, key, old, int(time.time())-TTL))
            return updated.rowcount == 1
