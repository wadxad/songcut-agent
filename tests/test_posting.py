"""Offline tests for the local Chrome upload boundary. No Bilibili requests."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch


@unittest.skipUnless(find_spec("playwright") and find_spec("PIL"), "optional desktop dependencies")
class PostingTests(unittest.TestCase):
    def setUp(self):
        from songcut_desktop import posting
        self.p=posting
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root=Path(tmp.name)
        self.enterContext(patch.multiple(posting.c,HOME=self.root,CONFIG=self.root))
        self.t=dict(snap=dict(uid='123'),check=dict(video=str(self.root/"测试.mkv")))
        self.cfg=dict(uid='123')
        self.record=posting.draft_record(self.t)

    def attempt(self,frame):
        p=self.p
        def act(uid,action):
            return action(None)
        def select(ctx,t,mode):
            p.select_video(frame,t["check"]["video"],self.record,"tab1")
            return frame,self.record
        with patch.object(p,'browser',act),patch.object(p,'draft_frame',select), \
                patch.object(p.c,'snapshot',return_value=self.t["snap"]):
            return p.upload(self.t,self.cfg,'fill')

    def frame(self):
        frame=MagicMock()
        frame.page.url=self.p.UPLOAD
        frame.locator.return_value.count.return_value=0
        return frame,frame.page.expect_file_chooser.return_value.__enter__.return_value.value

    def test_no_selection_allows_retry(self):
        from playwright.sync_api import Error
        frame,chooser=self.frame()
        frame.page.expect_file_chooser.side_effect=Error("timeout")
        result=self.attempt(frame)
        chooser.set_files.assert_not_called()
        self.assertFalse(self.record.exists())
        self.assertEqual(result["state"],"已预检")
        self.assertIn("尚未上传",result["message"])

    def test_old_tab_record_never_blocks_fresh_fill(self):
        from playwright.sync_api import Error
        frame,chooser=self.frame()
        chooser.set_files.side_effect=Error("FileChooser.set_files: Cannot transfer files larger than 50Mb to a browser not co-located with the server")
        self.assertEqual(self.attempt(frame)["state"],"已预检")
        self.assertFalse(self.record.exists())
        self.record.write_text('{"tab":"old"}')
        for index in range(2):
            self.t.update(id='one',draft_attempt=str(index))
            ctx=MagicMock()
            ctx.new_page.return_value=frame.page
            frame.page.frames=[frame]
            frame.url=self.p.UPLOAD
            frame.locator.side_effect=lambda s: MagicMock(count=lambda:int(s==self.p.VIDEO))
            with patch.object(self.p,"select_video") as select:
                current,record=self.p.draft_frame(ctx,self.t,'fill')
                ctx.new_page.assert_called_once()
                select.assert_called_once()
                self.assertIs(current,frame)
                self.assertNotEqual(record,self.record)
                record.write_text('{"tab":"new"}')
                self.record=record

    def test_uncertain_upload_and_queue_mismatch_preserve_tab(self):
        from playwright.sync_api import Error
        frame,chooser=self.frame()
        chooser.set_files.side_effect=Error("timeout")
        with self.assertRaisesRegex(ValueError,"新开一页"):
            self.attempt(frame)
        self.assertEqual(json.loads(self.record.read_text()),dict(tab="tab1"))
        self.t["snap"]["uid"]="456"
        self.record=self.p.draft_record(self.t)
        frame,chooser=self.frame()
        with patch.object(self.p,"fill") as fill, self.assertRaisesRegex(ValueError,"上传队列"):
            self.attempt(frame)
        fill.assert_not_called()
        self.assertTrue(self.record.exists())

    def test_resume_and_verify_never_choose_video(self):
        ctx=MagicMock()
        for mode in ('resume','verify'):
            with self.assertRaisesRegex(ValueError,"未找到原稿件"):
                self.p.draft_frame(ctx,self.t,mode)
            with patch.object(self.p,'browser',side_effect=ValueError("断开")):
                with self.assertRaisesRegex(ValueError,"断开"):
                    self.p.upload(self.t,self.cfg,mode)
        ctx.new_page.assert_not_called()

    def test_large_local_video_uses_real_chrome_file_chooser_offline(self):
        from playwright.sync_api import sync_playwright
        chrome=Path(os.environ.get("PROGRAMFILES",""))/"Google/Chrome/Application/chrome.exe"
        if not chrome.is_file():
            self.skipTest("Chrome unavailable")
        profile=self.root/'upload-browser'
        video=Path(self.t["check"]["video"])
        with video.open("wb") as out:
            out.truncate(119850534)
        with sync_playwright() as pw:
            owner=pw.chromium.launch_persistent_context(profile,executable_path=chrome,headless=True,
                args=["--remote-debugging-port=0"],offline=True)
            try:
                ctx=self.p.connect(pw,False).contexts[0]
                page=ctx.new_page()
                page.set_content("""<label class="upload-area">上传视频
                    <input hidden type="file" name="buploader" accept=".mp4,.mkv"></label>""")
                with patch.object(self.p,"UPLOAD",page.url):
                    self.p.select_video(page.main_frame,str(video),self.record,"tab1")
                self.assertEqual(page.locator(self.p.VIDEO).evaluate(
                    "e=>[e.files.length,e.files[0].name,e.files[0].size]"),[1,video.name,119850534])
            finally:
                owner.close()
