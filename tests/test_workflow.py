import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from songcut_agent import SongcutAgent
from songcut_agent.media import duration_ms, export_selection
from songcut_agent.selection import parse_selection


PARTS = [(0, 1000), (1000, 2000), (2000, 3000)]


class WorkflowTests(unittest.TestCase):
    def test_restart_and_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "agent.sqlite"
            with SongcutAgent(database) as app:
                step = app.start("recording", "projects")
                self.assertEqual(step.action, "scan")
                select = app.resume(step, PARTS)
                self.assertEqual(select.action, "select")
            with SongcutAgent(database) as app:
                self.assertEqual(app.current("recording"), select)
                build = app.resume(select, [3, 1, 3])
                self.assertEqual(build.selected, (3, 1))
                self.assertEqual(build.action, "build")
                self.assertEqual(app.resume(build, True).action, "created")

    def test_invalid_input_can_be_corrected(self):
        with SongcutAgent() as app:
            scan = app.start("a", "projects")
            for invalid in ([], [[10, 1]], [[-1, 3]], [[True, 1000]], [[0, 0]]):
                with self.assertRaises(ValueError):
                    app.resume(scan, invalid)
            step = app.resume(scan, PARTS)
            for invalid in ([1, 4], [True], [0], [], ["1"]):
                with self.assertRaises(ValueError):
                    app.resume(step, invalid)
            self.assertEqual(app.current("a"), step)
            self.assertEqual(app.resume(step, [1]).action, "build")

    def test_stale_and_cross_project_replies(self):
        with SongcutAgent() as app:
            first = app.start("a", "projects", intervals=PARTS)
            other = app.start("b", "projects", intervals=PARTS)
            with self.assertRaises(ValueError):
                app.start("a", "projects")
            active = app.start("a", "projects", intervals=PARTS, replace=True)
            with self.assertRaises(ValueError):
                app.resume(first, [1])
            app.resume(active, [1])
            with self.assertRaises(ValueError):
                app.resume(active, [2])
            self.assertEqual(app.current("b"), other)

    def test_review_requires_preflight_and_approval(self):
        with SongcutAgent() as app:
            current = app.start("song", "produce", intervals=PARTS)
            with self.assertRaises(ValueError):
                app.resume(current, [1, 2])
            current = app.resume(current, [2])
            self.assertEqual(current.action, "open_clip")
            current = app.resume(current, False)
            for action in ("export", "materials", "preflight"):
                self.assertEqual(current.action, action)
                with self.assertRaises(ValueError):
                    app.resume(current, False)
                current = app.resume(current, True)
            self.assertEqual(current.action, "confirm_upload")
            with self.assertRaises(ValueError):
                app.resume(current, "yes")
            upload = app.resume(current, True)
            self.assertEqual(upload.action, "upload_draft")
            end = app.resume(upload, True)
            self.assertEqual(end.action, "review")
            self.assertTrue(end.done)
            for old in (current, upload, end):
                with self.assertRaises(ValueError):
                    app.resume(old, True)

    def test_existing_video_and_decline(self):
        with SongcutAgent() as app:
            step = app.start("ready", "produce", recording=False, has_video=True)
            self.assertEqual(step.action, "materials")
            for _ in range(2):
                step = app.resume(step, True)
            end = app.resume(step, False)
            self.assertTrue(end.done)
            self.assertEqual(end.action, "declined")

    def test_selection_is_explicit(self):
        for text in ("选第1、3首", "pick 1,3", "选第一首和第三首", "select 1 3"):
            self.assertEqual(parse_selection(text), [1, 3])
        for text in ("不要选1、3", "pick 1 then upload", "1,3", "select 1?"):
            self.assertIsNone(parse_selection(text))
        self.assertEqual(parse_selection("1,3", allow_bare=True), [1, 3])

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
    def test_local_export(self):
        with tempfile.TemporaryDirectory() as directory, SongcutAgent() as app:
            source = Path(directory) / "test.mkv"
            output = Path(directory) / "cuts"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "testsrc2=size=320x240:duration=3", "-f", "lavfi", "-i",
                            "anullsrc=r=48000:cl=stereo:d=3", "-c:v", "libx264", "-c:a", "flac",
                            str(source)], check=True)
            select = app.start("test", "projects", intervals=PARTS)
            build = app.resume(select, [1, 3])
            files = export_selection(build, source, output)
            self.assertEqual([p.name for p in files], ["clip-001.mkv", "clip-003.mkv"])
            for path in files:
                self.assertAlmostEqual(duration_ms(path), 1000, delta=100)
            with self.assertRaises(FileExistsError):
                export_selection(build, source, output)
            self.assertEqual(app.resume(build, True).action, "created")
