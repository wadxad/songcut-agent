import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.parse

from songcut_agent import fingerprint as fp, ina, scan


class IntegratedTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.cache = Path(self.temp)
        self.seeds = ina.intervals([("music", 5000, 75000)], 180000)
        self.progress = lambda _: None

    def test_short_silence_but_not_speech_bridges_fragments(self):
        raw = [("music", 0, 30000), ("noEnergy", 30000, 32000), ("music", 32000, 64000)]
        self.assertEqual(ina.intervals(raw, 65000)[0]["end"], 65000)
        for label,gap in [("speech", 2000), ("noEnergy", 4000)]:
            raw[1:] = [(label, 30000, 30000+gap), ("music", 30000+gap, 64000)]
            self.assertEqual(ina.intervals(raw, 65000), [])

    def test_padding_merge_and_clipped_cues(self):
        spans = ina.intervals([("speech", 0, 3000), ("music", 3000, 48000),
            ("speech", 48000, 60000), ("music", 60000, 105000),
            ("speech", 105000, 109000)], 106000)
        self.assertEqual(len(spans), 1)
        self.assertEqual((spans[0]["start"], spans[0]["end"]), (2000, 106000))
        self.assertEqual(spans[0]["speech"], [[2000,3000],[48000,60000],[105000,106000]])

    def test_silence_between_performances_survives_padding(self):
        parts=ina.intervals([("music",0,180000),("noEnergy",180000,187000),
                             ("music",187000,400000)],400000)
        self.assertEqual([(s['start'],s['end']) for s in parts],[(0,184000),(186000,400000)])

    def test_viterbi_resists_transient_and_detects_change(self):
        self.assertEqual(list(ina._decode([-5,1,-5,8,8], 2)), [0,0,0,1,1])

    def test_hybrid_keeps_ina_with_ced_review_and_recovers_vocals(self):
        frames = [[.01,.8,.01]]*20 + [[.001,.01,.01]]*10 + [[.45,.72,.05]]*15
        with patch.object(scan, "install"), patch.object(ina, "analyze", return_value=self.seeds), \
                patch.object(scan.engine, "analyze", return_value=(frames,180000,[])):
            parts, device = scan.scan_file(__file__, "cpu", self.progress)
        self.assertEqual(device, "cpu")
        self.assertEqual([s["origin"] for s in parts], ["INA 音乐分段", "CED 补查"])
        self.assertIn("ced", parts[0])
        self.assertLessEqual(parts[0]["end"], parts[1]["start"])

    def test_backend_selection_and_independent_fallback(self):
        with patch.object(scan, "install", return_value=self.cache/"file"), \
                patch.object(ina, "analyze", return_value=self.seeds) as analyze_ina, \
                patch.object(scan.engine, "analyze", side_effect=RuntimeError("offline")) as ced:
            parts,_ = scan.scan_file(__file__, "cpu", self.progress, backend="ina")
            self.assertEqual(parts, self.seeds)
            ced.assert_not_called()
            parts,_ = scan.scan_file(__file__, "cpu", self.progress)
            self.assertEqual(parts, self.seeds)
            analyze_ina.reset_mock()
            with self.assertRaises(RuntimeError):
                scan.scan_file(__file__, "cpu", self.progress, backend="ced")
            analyze_ina.assert_not_called()
            analyze_ina.side_effect = ValueError("unavailable")
            ced.side_effect = None
            ced.return_value = ([[.4,.6,.01]]*20,80000,[])
            parts,_ = scan.scan_file(__file__, "cpu", self.progress)
            self.assertEqual(parts[0]["origin"], "CED 本地分段")

    def test_integrity_before_install(self):
        for setup in (lambda:scan.install("ina",self.cache,self.progress), lambda:fp.install(self.cache)):
            with patch("urllib.request.urlopen",return_value=io.BytesIO(b"invalid")), \
                    self.assertRaisesRegex(ValueError,"校验"):
                setup()
        self.assertFalse(any(p.is_file() for p in self.cache.rglob("*")))

    def test_legacy_labels_and_scan_option(self):
        self.assertEqual(ina.origin_label("OneClick 内置分段"), "INA 音乐分段")
        self.assertEqual(ina.origin_label("OneClick 草稿"), "INA 分段草稿")
        self.assertEqual(ina.origin_label("手动切点"), "手动切点")
        with patch("sys.argv", ["songcut-scan", "--backend", "oneclick", "--setup"]), \
                patch.object(scan, "install", return_value="ina") as install, \
                patch("builtins.print"):
            scan.run()
            install.assert_called_once_with("ina", scan.model_dir())

    def test_query_contains_no_media_or_paths(self):
        response = {"data":{"result":[{"song":{"name":"候选","ar":[{"name":"歌手"}]}}]}}
        with patch("urllib.request.urlopen",return_value=io.BytesIO(json.dumps(response).encode())) as request:
            self.assertEqual(fp.match("only-fingerprint"),dict(song="候选",artist="歌手"))
            fields = urllib.parse.parse_qs(request.call_args.args[0].data.decode())
            self.assertEqual(fields["rawdata"], ["only-fingerprint"])
            self.assertEqual(set(fields), {"rawdata","duration","algorithmCode","times","decrypt","sessionId"})

    def test_interactive_requires_explicit_identification(self):
        for choice in ("", "s"):
            with patch("sys.argv",["songcut-scan",__file__,"--interactive"]), \
                    patch.object(scan,"scan_file",return_value=(self.seeds,"cpu")), \
                    patch("builtins.input",side_effect=[choice,""]), patch("builtins.print"), \
                    patch.object(fp,"identify") as identify:
                scan.run()
                self.assertEqual(identify.call_count,int(bool(choice)))

    def test_grouped_matches_are_suggestions_only(self):
        with patch.object(fp,"node",return_value="node"), patch.object(fp,"encode",return_value="fp"), \
                patch.object(fp,"match",return_value=dict(song="候选",artist="歌手")) as lookup:
            fp.identify(self.seeds,__file__,self.cache,self.progress)
        self.assertEqual(lookup.call_count,2)
        self.assertEqual(self.seeds[0]["song"],"")
        self.assertEqual(len(self.seeds[0]["matches"]),2)
