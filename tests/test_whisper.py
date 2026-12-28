"""Local transcription selection and time handling, independent of model files."""
from importlib.util import find_spec
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock

from songcut_desktop import lyric_worker as worker


class TranscriptionTests(unittest.TestCase):
    def test_silent_decode_reports_for_cancellation(self):
        import threading
        seen=threading.Event()
        def decode(*args):
            self.assertTrue(seen.wait(2))
        with patch.object(worker,"run",side_effect=decode), patch("builtins.print",side_effect=lambda *a,**k:seen.set()) as log:
            worker.full_with_progress("in","model","out",interval=.02)
        self.assertTrue(log.call_args.args[0].startswith("PROGRESS Whisper"))

    def test_multipart_utf8_tokens(self):
        data="测".encode()
        tokens=[(0,40,data[:1]),(40,80,data[1:]),(80,90,b" "),(90,150,b"ok")]
        self.assertEqual(list(worker.decode_tokens(tokens)),[[0,80,"测"],[90,150,"ok"]])

    def test_window_offsets_confidence_and_repetition(self):
        def seg(text,p):
            return SimpleNamespace(t0=20,t1=3000,text=text,probability=p)
        model=Mock()
        model.transcribe.return_value=[seg("转写内容",.8),seg("重复"*32,.98),seg("低分",.1)]
        rows=list(worker.builtin_rows(model,range(16000*24),1283750,excerpt=True))
        self.assertEqual(rows,[[1283950,1307750,"转写内容"]])
        self.assertEqual(worker.stamp(3600000+10),"01:00:00,010")

    @unittest.skipUnless(find_spec("PIL"),"optional desktop")
    def test_external_override_and_fallback(self):
        from songcut_desktop import core as c
        folder=Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(c,"CONFIG",folder))
        self.enterContext(patch.object(c,"MODELS",folder))
        self.enterContext(patch.object(c,"WHISPER_MODEL",folder/"missing.pt"))
        self.assertIsNone(c.local_model())
        model=folder/"whisper"/"ggml-medium-q5_0.bin"
        model.parent.mkdir()
        model.touch()
        external=folder/"medium.pt"
        (folder/"whisper-local.json").write_text(json.dumps(
            dict(python=str(c.PYTHON),model=str(external))),encoding="utf8")
        self.assertEqual(c.local_model(),(c.PYTHON,model))
        external.touch()
        self.assertEqual(c.local_model(),(c.PYTHON,external))
        with patch.object(c,"run",side_effect=[ValueError("external failed"),None]) as run:
            c.run_whisper(c.local_model(),"sample",folder/"output")
            self.assertEqual([call.args[0][-2] for call in run.call_args_list],[external,model])
        with patch.object(c,"run",side_effect=ValueError("已停止")) as run:
            with self.assertRaisesRegex(ValueError,"已停止"):
                c.run_whisper(c.local_model(),"sample",folder/"output")
            run.assert_called_once()
