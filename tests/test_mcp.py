import asyncio
from importlib.util import find_spec
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from songcut_agent.bridge import Inbox, read_projects, revision, validate
from songcut_agent.listening import note_key
from songcut_agent.mcp_server import demo


class BridgeTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        demo(self.folder)
        self.tasks = read_projects(self.folder)
        self.root = self.tasks[0]
        self.version = revision(self.tasks, self.root)
        self.inbox = Inbox(self.folder)

    def submit(self, numbers):
        return self.inbox.submit(self.tasks, "demo", "build", self.version, numbers)

    def test_removed_review_is_rejected(self):
        with self.assertRaises(ValueError):
            self.inbox.submit(self.tasks,"demo","listen",self.version,[1])
        self.assertFalse(self.inbox.pending())

    def test_replay_and_stale(self):
        job = self.submit([2])
        key = job["request_id"]
        self.assertEqual(self.submit([2]), job)
        self.assertEqual(self.inbox.pending(), [key])
        self.root["candidates"].reverse()
        with self.assertRaises(ValueError):
            validate(self.tasks, job)
        self.assertTrue(self.inbox.change(key, "pending", "running"))
        self.assertFalse(self.inbox.change(key, "pending", "running"))
        self.assertFalse(self.inbox.change(key, "pending", "cancelled"))

    def test_expiration_and_invalid_jobs(self):
        for numbers in ([0], [3], [], [True], [1, 1]):
            with self.assertRaises(ValueError):
                self.submit(numbers)
        with self.assertRaises(ValueError):
            self.inbox.submit(self.tasks, "demo", "publish", self.version, [])
        with patch("songcut_agent.bridge.time.time", return_value=100):
            job = self.submit([1])
        key = job["request_id"]
        self.assertEqual(self.inbox.get(key)["status"], "expired")
        self.assertFalse(self.inbox.change(key, "pending", "running"))
        self.assertFalse(self.inbox.pending())

    @unittest.skipUnless(find_spec("mcp"), "install .[mcp] to test stdio")
    def test_mcp_client(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        t = self.root
        t.update(identity=["/private/archive", 10, 20], transcript="private_subtitles",
                 message="private_message", source="/private/example.mp4")
        part = t["candidates"][0]
        t["audio_notes"] = {note_key(t, part): dict(voice="有演唱", integrity="疑似完整",
                                                   talk="未见明显", sound="清晰", cue_sec=10)}
        db = sqlite3.connect(self.folder / "studio.db")
        with db:
            db.execute("UPDATE records SET data=?", (json.dumps(t),))
            db.execute("INSERT INTO records VALUES ('settings', 'private_credentials')")
        db.close()

        async def exercise(write):
            args = ["-B", "-m", "songcut_agent.mcp_server", "--workspace", str(self.folder)]
            if write:
                args.append("--requests")
            params = StdioServerParameters(command=sys.executable, args=args)
            async with stdio_client(params) as (reader, writer):
                async with ClientSession(reader, writer) as session:
                    await session.initialize()
                    names = {x.name for x in (await session.list_tools()).tools}
                    self.assertEqual(len(names), 6 if write else 3)

                    async def call(name, **kw):
                        result = await session.call_tool("songcut_" + name, kw)
                        self.assertFalse(result.isError, result.content)
                        self.assertNotIn("private", str(result.content))
                        self.assertNotIn("private", str(result.structuredContent))
                        return result.structuredContent

                    self.assertEqual((await call("list_projects"))["total"], 1)
                    detail = await call("get_project", project_id="demo")
                    rows = await call("list_candidates", project_id="demo", view="clean")
                    self.assertEqual(rows["candidates"][0]["review"]["cue_ms"], 10000)
                    self.assertEqual(rows["revision"], detail["revision"])
                    if not write:
                        return
                    kw = dict(project_id="demo", revision=rows["revision"], action="build", numbers=[2])
                    job = await call("request", **kw)
                    self.assertEqual(job["status"], "pending")
                    key = job["request_id"]
                    self.assertEqual((await call("request_status", request_id=key))["status"], "pending")
                    self.assertEqual((await call("cancel_request", request_id=key))["status"], "cancelled")
                    for changes in ({"action": "publish"}, {"numbers": [99]}, {"revision": "old"}):
                        bad = await session.call_tool("songcut_request", dict(kw, **changes))
                        self.assertTrue(bad.isError)
        for mode in (False, True):
            asyncio.run(asyncio.wait_for(exercise(mode), timeout=35))
        self.assertEqual(len(read_projects(self.folder)), 1)
