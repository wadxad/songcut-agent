"""Synthetic timing tests. No copyrighted audio, network or model downloads."""
from importlib.util import find_spec
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch


@unittest.skipUnless(find_spec('numpy') and find_spec('PySide6') and find_spec('requests'), 'desktop dependencies')
class VocalTests(unittest.TestCase):
    def setUp(self):
        from songcut_desktop import singing_align, lyric_sync
        import numpy
        self.a, self.sync, self.np = singing_align, lyric_sync, numpy
        self.rows = [[i*3100,i*3100+2800,chr(0x4e00+i)+'测试字样'] for i in range(48)]
        self.t = dict(start=0,end=150000)
        self.direct = {i:r[0] for i,r in enumerate(self.rows)}
        self.spans = [(0,150000)]

    def test_low_first_pass_recovers_from_independent_windows(self):
        clock = self.a.VocalClock(self.t,lambda _:None)
        clock.pcm = self.np.ones(16000)
        clock.parts = [['zh',self.rows]]
        clock.disabled = True
        old = {i:self.direct[i] for i in range(0,38,2)}
        self.assertEqual(len(old),19)
        new,_ = clock.refine(self.rows,old,self.spans)
        self.assertEqual(new,self.direct)

    def test_forced_output_alone_never_confirms_skipped_lines(self):
        old = {k:v for k,v in self.direct.items() if not 11<=k<=16}
        self.assertEqual(self.a.corroborate(self.rows,old,{},self.direct,self.spans,forced=True),old)
        self.assertFalse(self.a.corroborate(self.rows,{},{},self.direct,self.spans))
        spans = [(0,31000),(53000,150000)]
        self.assertEqual(self.a.corroborate(self.rows,old,{},self.direct,spans),old)
        from songcut_desktop.auto_lyrics import Match
        self.assertFalse(Match('test',self.sync.adjust(self.rows,150000,old)).reliable(150000))

    def test_acoustic_holes_need_a_stable_nearby_clock(self):
        old = dict(self.direct)
        del old[12]
        for shift in (0,3500):
            result = self.a.corroborate(self.rows,old,{},{12:self.direct[12]+shift},self.spans)
            self.assertEqual(12 in result,not shift)

    def test_ctc_duplicate_label_requires_a_blank(self):
        scores = self.np.log(self.np.array([[.01,.99],[.99,.01],[.01,.99]]))
        peaks = self.a.ctc_path(scores,[1,1])
        self.assertEqual([x for _,x in peaks],[0,80])
        self.assertIsNone(self.a.ctc_path(scores[:2],[1,1]))
        self.assertEqual(len(set(self.a.alphabet())),256)

    def test_overlapping_windows_use_only_core_and_skip_breaks(self):
        self.assertEqual(self.a.windows(39000,[(2000,9000),(25000,38000)]),
                         [(0,11000),(22000,33000),(33000,39000)])
        self.assertEqual(self.a.windows(22200,[]),[(0,11000),(11000,22000)])

    def test_qwen_temporal_units_and_short_context(self):
        net = Mock()
        net.run.return_value = [self.np.array([0,1,4,0,4,9])]
        out = self.a.qwen_chars(net,self.np.zeros(16001),['ab'],{'a':5,'b':6})
        self.assertEqual(out,[[80,320],[320,720]])
        args = net.run.call_args.args[1]
        self.assertEqual(len(args['samples']),16000)
        self.assertEqual(list(args['text_ids']),[5,151705,151705,6,151705,151705])

    def test_bad_mandarin_fit_checks_qwen_once_per_edition(self):
        a = self.a
        clock = a.VocalClock(self.t,Mock())
        clock.pcm = self.np.ones(16000)
        clock.net = Mock()
        clock.scores = self.np.zeros(1)
        clock.parts = [['en',self.rows]]
        with patch.object(a,'cmn_lines',return_value={}),patch.object(a,'qwen_lines',return_value={}) as q:
            for _ in range(6):
                clock.refine(self.rows,self.direct,self.spans)
            self.assertEqual(q.call_count,3)

    def test_unavailable_model_keeps_evidence_and_honors_cancel(self):
        for reason in ('已停止','缺少文件'):
            clock = self.a.VocalClock(dict(self.t,transcript_language='yue'),Mock())
            clock.pcm = self.np.ones(16000)
            with patch.object(self.a.assets,'ensure',side_effect=ValueError(reason)):
                if reason=='已停止':
                    with self.assertRaisesRegex(ValueError,'已停止'):
                        clock.refine(self.rows,self.direct,self.spans)
                else:
                    self.assertEqual(clock.refine(self.rows,self.direct,self.spans)[0],self.direct)

    def test_bad_asset_never_loaded_offline(self):
        assets = self.a.assets
        with tempfile.TemporaryDirectory() as tmp, patch('urllib.request.urlopen') as request:
            path = Path(tmp)/assets.CMN
            path.write_bytes(b'bad')
            with self.assertRaises(ValueError):
                assets.ensure(Path(tmp),assets.CMN,False,Mock())
            request.assert_not_called()
