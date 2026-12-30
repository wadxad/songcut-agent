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
    @unittest.skipUnless(find_spec("PIL"),"optional desktop")
    def test_scoped_cantonese_requests(self):
        from songcut_desktop import agent
        for text in ('38用粤语转写','用广东话转写第38首','请把第三十八首按粤语重新转写'):
            self.assertEqual(agent.parse(text),('yue_transcribe',38))
        self.assertEqual(agent.parse('用粤语重查这首'),('yue_retry',None))
        self.assertEqual(agent.parse('整场用粤语转写'),('yue_recording',None))
        for text in ('不要用粤语转写','用粤语转写吗','第1首用粤语重查第2首','整场用粤语重查'):
            self.assertEqual(agent.parse(text),('yue_help',None))

    @unittest.skipUnless(find_spec("numpy"),"optional desktop")
    def test_mixed_recording_restarts_detection_and_bounds_timestamps(self):
        model=Mock()
        model.transcribe.return_value=dict(segments=[dict(start=0,end=61,text='測試')])
        with patch.object(worker.subprocess,'Popen') as launch:
            proc=launch.return_value.__enter__.return_value
            proc.stdout.read.side_effect=[bytes(60*16000*4),bytes(16000*4),b'']
            proc.wait.return_value=0
            rows=list(worker.srt_rows('source',model,False,'cpu','auto',(5000,66000)))
        self.assertEqual(rows,[(5000,65000,'測試'),(65000,66000,'測試')])
        self.assertEqual([call.kwargs['language'] for call in model.transcribe.call_args_list],[None,None])

    def test_retry_only_sparse_chinese_without_pooling(self):
        samples=range(24000*16)
        old=[[5000,20000,'第一遍结果']]
        left=[[5000,17000,'前一段样例']]
        right=[[17000,28000,'后一段样例']]
        for lang in ('zh','yue'):
            decode=Mock(side_effect=[(old,lang),(left,'yue'),(right,'yue')])
            self.assertEqual(worker.excerpt_rows(decode,samples,5000,'auto',True),left+right)
            self.assertEqual([(len(a),t,k) for (a,t,k),_ in decode.call_args_list],
                             [(384000,5000,'auto'),(192000,5000,'yue'),(192000,17000,'yue')])
        for lang,support,initial in [('en',True,old),('zh',False,old),('zh',True,left+right)]:
            decode=Mock(return_value=(initial,lang))
            self.assertEqual(worker.excerpt_rows(decode,samples,5000,'auto',support),initial)
            decode.assert_called_once()
        decode=Mock(side_effect=[(old,'yue'),(left,'yue'),(left,'yue')])
        self.assertEqual(worker.excerpt_rows(decode,samples,5000,'yue',True),old)

    def test_cantonese_requires_language_token(self):
        with self.assertRaisesRegex(ValueError,'粤语'):
            worker.require_language(SimpleNamespace(num_languages=99),'yue')
        worker.require_language(SimpleNamespace(num_languages=100),'yue')
        model=Mock()
        model.transcribe.return_value=[]
        for language in ('yue','auto'):
            list(worker.builtin_rows(model,range(160000),1000,excerpt=True,language=language))
            self.assertEqual(model.transcribe.call_args.kwargs['language'],language)
            self.assertFalse(model.transcribe.call_args.kwargs['initial_prompt'])
            self.assertFalse(model.transcribe.call_args.kwargs['translate'])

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
        turbo=folder/'whisper'/'ggml-large-v3-turbo-q5_0.bin'
        turbo.touch()
        self.assertEqual(c.builtin_model(),(c.PYTHON,turbo))
        with patch.object(c,'run',side_effect=[ValueError('旧模型'),None]) as run:
            c.run_whisper(c.local_model(),'sample',folder/'clip.srt',language='yue',span=(500,2200))
            for call in run.call_args_list:
                self.assertEqual(call.args[0][6:10],['--yue','--span',500,2200])
            self.assertEqual(run.call_args.args[0][-2],turbo)
