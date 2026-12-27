"""Windows installer and disk controls, using only disposable workspaces."""
from contextlib import closing
import hashlib
from importlib.util import module_from_spec, spec_from_file_location
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from songcut_agent import storage
from songcut_desktop import disk, updates

spec = spec_from_file_location("maintenance", Path(__file__).resolve().parents[1]/"packaging/windows/maintenance.py")
maintenance = module_from_spec(spec)
spec.loader.exec_module(maintenance)


class StorageTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.legacy = self.base/"SongcutAgent"
        self.legacy.mkdir()
        env = patch.dict(os.environ, LOCALAPPDATA=str(self.base))
        env.start()
        self.addCleanup(env.stop)
        self.root = self.base/"个人 目录"
        (self.root/"cache"/"temp").mkdir(parents=True)
        (self.root/".songcut-root").write_text("songcut-v2", "ascii")

    def test_legacy_copy_is_optional_and_does_not_replace_existing_projects(self):
        old = self.legacy
        (old/"transcripts").mkdir()
        text = old/"transcripts"/"x.srt"
        text.write_bytes(b"test")
        with closing(sqlite3.connect(old/"studio.db")) as db, db:
            db.execute("create table records(id text primary key, data text)")
            db.execute("insert into records values ('x',?)", (json.dumps({"transcript":str(text)}),))
            db.execute("insert into records values ('settings',?)", (json.dumps({"output":str(self.base/"custom")}),))
        (old/"deep.bin").write_bytes(b"encrypted")
        (old/"cookies.bin").write_bytes(b"do not copy")
        original = (old/"studio.db").read_bytes()
        projects = self.root/"projects"
        maintenance.migrate(self.root, old, False)
        self.assertFalse((projects/"studio.db").exists())
        maintenance.migrate(self.root, old, True)
        self.assertEqual(original, (old/"studio.db").read_bytes())
        self.assertFalse((self.root/"config"/"cookies.bin").exists())
        with closing(sqlite3.connect(projects/"studio.db")) as db:
            rows = dict(db.execute("select id,data from records"))
        self.assertEqual(Path(json.loads(rows["x"])["transcript"]), projects/"transcripts"/"x.srt")
        self.assertEqual(json.loads(rows["settings"])["output"], str(self.base/"custom"))
        self.assertEqual((projects/"transcripts"/"x.srt").read_bytes(), b"test")
        (old/"deep.bin").write_bytes(b"other")
        maintenance.migrate(self.root, old, True)
        self.assertEqual((self.root/"config"/"deep.bin").read_bytes(), b"encrypted")

    def test_launcher_and_mcp_paths(self):
        runtime = self.root/"runtime"/"1.2.0-123456789abc"
        runtime.mkdir(parents=True)
        (runtime/"python312._pth").touch()
        with patch.object(storage.sys,"executable", str(runtime/"python.exe")):
            self.assertEqual(storage.installed_root(), self.root)
        with patch.object(storage, "ROOT", None):
            self.assertEqual(storage.agent_workspace(), self.legacy)
            (self.legacy/"install.path").write_text(str(self.root), "utf8")
            self.assertEqual(storage.agent_workspace(), self.root/"projects")

    def test_cache_preserves_user_files(self):
        cache = self.root/"cache"/"ced-cache"
        cache.mkdir()
        (cache/("a"*64+".json")).write_bytes(b"123")
        (cache/"manual.json").write_bytes(b"keep")
        (self.root/"cache"/"temp"/"editing.wav").touch()
        for folder in ("models", "projects", "output", "config"):
            (self.root/folder).mkdir()
            (self.root/folder/"keep").write_bytes(b"keep")
        self.assertEqual(disk.clear(self.root), 3)
        self.assertEqual(disk.sizes(self.root)["cache"], 4)
        self.assertTrue((self.root/"cache"/"temp"/"editing.wav").is_file())
        for folder in ("models","projects","output","config"):
            self.assertEqual((self.root/folder/"keep").read_bytes(),b"keep")

    def test_cleanup_only_verified_old_updates(self):
        folder = self.root/"updates"
        folder.mkdir()
        for idx in (0,1,2,3):
            path = folder/f"Songcut-Agent-1.0.{idx}-win-x64-Online.exe"
            path.write_bytes(b"exe")
            if idx:
                path.with_suffix(".sha256").write_text(hashlib.sha256(b"exe" if idx!=2 else b"other").hexdigest())
        with patch.object(updates, "__version__", "1.0.2"):
            updates.remove_installed_downloads(self.root)
        self.assertEqual(len(list(folder.glob("*.exe"))), 3)
        self.assertFalse((folder/"Songcut-Agent-1.0.1-win-x64-Online.exe").exists())

    def test_only_unmodified_managed_runtimes_are_removed(self):
        runtime = self.root/"runtime"
        active, old, changed = [runtime/("1.2.0-"+digit*12) for digit in "123"]
        for path in (active, old, changed):
            site = path/"Lib"/"site-packages"
            site.mkdir(parents=True)
            (site/"data").write_bytes(b"dependency")
            for name in ("python.exe", "python312.dll","setup_runtime.py","wheels.lock"):
                (path/name).touch()
            maintenance.record(path)
            (path/"ready").write_text("1.2.0-0123456789")
        pointer = runtime/"active.txt"
        pointer.write_text(old.name)
        stage = runtime/"staging"
        stage.mkdir()
        for name in ("python312.dll","wheels.lock"):
            (stage/name).touch()
        self.assertTrue(maintenance.reuse(stage,self.root))
        (changed/"user.txt").touch()
        pointer.write_text(active.name)
        maintenance.cleanup(active)
        self.assertFalse(old.exists())
        self.assertTrue((changed/"user.txt").exists())
        self.assertTrue((active/"python.exe").exists())
