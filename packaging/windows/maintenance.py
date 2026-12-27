"""Only manage program-owned files within a marked Windows installation."""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile

VERSION_DIR = re.compile(r"\d+\.\d+\.\d+-[a-f0-9]{12}")
MANIFEST = "inventory.json"


def regular(path):
    return not (path.is_symlink() or
                getattr(path.lstat(), "st_file_attributes", 0) & 0x400)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def inventory(folder):
    result = {}
    for path in folder.iterdir():
        if not regular(path):
            raise ValueError("运行环境包含链接。")
        if path.is_dir():
            for name, value in inventory(path).items():
                result[path.name+"/"+name] = value
        else:
            result[path.name] = digest(path)
    return result


def record(stage):
    entries = inventory(stage)
    (stage/MANIFEST).write_text(json.dumps(entries, sort_keys=True), "ascii")


def reuse(stage, previous):
    """Use only verified dependencies, never copy old application code."""
    home = stage.parents[1]
    for base in dict.fromkeys([home, previous]):
        runtime = base/"runtime"
        try:
            active = (runtime/"active.txt").read_text("ascii").strip()
            old = runtime/active
            if (not VERSION_DIR.fullmatch(active) or not regular(runtime) or not regular(old)
                    or not (old/"ready").is_file() or not (old/MANIFEST).is_file()):
                continue
            if any(digest(old/f) != digest(stage/f) for f in ("wheels.lock", "python312.dll")):
                continue
            entries = json.loads((old/MANIFEST).read_text("ascii"))
            prefix = "Lib/site-packages/"
            expected = {k[len(prefix):]: v for k, v in entries.items() if k.startswith(prefix)}
            src = old/"Lib"/"site-packages"
            if not expected or not regular(old/"Lib") or not regular(src) or inventory(src) != expected:
                continue
            with tempfile.TemporaryDirectory(dir=stage) as tmp:
                copy = Path(tmp)/"site-packages"
                shutil.copytree(src, copy, symlinks=True)
                if inventory(copy) != expected:
                    continue
                (stage/"Lib").mkdir(exist_ok=True)
                copy.rename(stage/"Lib"/copy.name)
                return True
        except (OSError, ValueError, AttributeError):
            continue
    return False


def cleanup(stage):
    """Leave legacy, changed, unmarked and active runtimes alone."""
    runtime = stage.parent
    if (runtime.name != "runtime" or not regular(runtime) or
            (runtime/"active.txt").read_text("ascii").strip() != stage.name or
            (runtime.parent/".songcut-root").read_text("ascii").strip() != "songcut-v2"):
        return
    for old in runtime.iterdir():
        if old == stage or not VERSION_DIR.fullmatch(old.name) or not regular(old):
            continue
        if not (old/MANIFEST).is_file() or not (old/"ready").is_file():
            continue
        try:
            if not re.fullmatch(re.escape(old.name.split("-")[0])+r"-[a-f0-9]{10}",
                                (old/"ready").read_text("ascii")):
                continue
            expected = json.loads((old/MANIFEST).read_text("ascii"))
            actual = inventory(old)
            del actual[MANIFEST], actual["ready"]
            if (actual == expected and {"python.exe", "setup_runtime.py", "wheels.lock"} <= actual.keys()
                    and (runtime/"active.txt").read_text("ascii").strip() == stage.name):
                shutil.rmtree(old)
        except (ValueError, OSError, KeyError) as exc:
            print("保留旧运行环境", old.name, type(exc).__name__, flush=True)


def snapshot(src, dest):
    with closing(sqlite3.connect(src.as_uri()+"?mode=ro", uri=True)) as db, \
            closing(sqlite3.connect(dest)) as copy:
        db.backup(copy)
        if copy.execute("pragma quick_check").fetchone() != ("ok",):
            raise ValueError("原项目数据库校验未通过。")


def adjust_paths(dbfile, table, old, home, copied):
    if not dbfile.is_file():
        return
    with closing(sqlite3.connect(dbfile)) as db, db:
        if not db.execute("select 1 from sqlite_master where type='table' and name=?", (table,)).fetchone():
            return
        for key, raw in db.execute(f"select id,data from {table}").fetchall():
            item = json.loads(raw)
            if not isinstance(item, dict):
                continue
            changed = False
            if key == "settings" and Path(item.get("output") or "") in (
                    Path.home()/"Videos"/"Songcut", old.parent/"output" if old.name=="projects" else old/"output"):
                item["output"] = str(home/"output")
                changed = True
            text = Path(item.get("transcript") or "")
            if text.parent == old/"transcripts" and text.name in copied:
                item["transcript"] = str(home/"projects"/"transcripts"/text.name)
                changed = True
            if changed:
                db.execute(f"update {table} set data=? where id=?", (json.dumps(item, ensure_ascii=False),key))


def migrate(home, previous, enabled):
    projects, config = home/"projects", home/"config"
    projects.mkdir(exist_ok=True)
    config.mkdir(exist_ok=True)
    if not enabled:
        return
    legacy = Path(os.environ["LOCALAPPDATA"])/"SongcutAgent"
    old, prefs = previous/"projects", previous/"config"
    if previous == legacy and not (old/"studio.db").exists() and (previous/"studio.db").is_file():
        old = prefs = previous
    if old == projects or (projects/"studio.db").exists() or (config/"settings.db").exists():
        return
    if (old/"studio.lock").exists() or not regular(previous) or not regular(old):
        raise ValueError("原目录不可用或 Agent 仍在运行。")
    with tempfile.TemporaryDirectory(dir=home/"cache"/"temp") as tmp:
        temp = Path(tmp)
        new, settings = temp/"projects", temp/"config"
        new.mkdir()
        settings.mkdir()
        for name in ("studio.db", "agent-workflows.sqlite", "songcut-requests.sqlite"):
            src = old/name
            if src.is_file() and regular(src):
                snapshot(src, new/name)
        if prefs.is_dir() and regular(prefs):
            for name in ("deep.bin", "image.bin", "kling-oauth.bin", "settings.db"):
                src = prefs/name
                if src.is_file() and regular(src):
                    if name.endswith(".db"):
                        snapshot(src, settings/name)
                    else:
                        shutil.copyfile(src, settings/name)
                        if digest(src) != digest(settings/name):
                            raise ValueError("加密配置复制校验失败。")
        transcripts = old/"transcripts"
        copied = set()
        if transcripts.is_dir() and regular(transcripts):
            for src in transcripts.glob("*.srt"):
                if src.is_file() and regular(src):
                    (new/"transcripts").mkdir(exist_ok=True)
                    shutil.copyfile(src, new/"transcripts"/src.name)
                    copied.add(src.name)
        adjust_paths(new/"studio.db", "records", old, home, copied)
        adjust_paths(settings/"settings.db", "prefs", old, home, copied)
        files = [(p, config/p.name) for p in settings.iterdir()]
        files += [(p, projects/p.name) for p in new.iterdir()]
        if any(dest.exists() or dest.is_symlink() for _, dest in files):
            raise ValueError("目标目录已有项目或配置，请选择空目录。")
        moved = []
        try:
            for src, dest in files:
                src.rename(dest)
                moved.append((src,dest))
        except OSError:
            for src, dest in reversed(moved):
                dest.rename(src)
            raise
