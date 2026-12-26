import unittest

from songcut_agent.refinement import refine_intervals, sample_windows


def phrases(start, name):
    return [[start+5000*i,start+5000*i+2600,f"{name}段落测试句{n}"]
            for i,n in enumerate((1,2,3,4,5,6,1,2))]


class RefinementTests(unittest.TestCase):
    def test_split_requires_independent_evidence(self):
        item = dict(start=0,end=310000,song="猜测",speech=[[150000,161000]])
        left = phrases(90000,"甲")
        right = phrases(175000,"乙")
        def cuts(rows, pauses=((151000,159000),), **args):
            return refine_intervals([item],rows,pauses,310000,**args)
        for rows in ([],left,left+phrases(175000,"甲")):
            self.assertEqual(cuts(rows),[item])
        self.assertEqual(cuts(left+right,protected=[(0,310000)]),[item])
        self.assertEqual(cuts(left+right,[]),[item])
        split = cuts(left+right)
        self.assertEqual(len(split),2)
        self.assertEqual(split[0]["end"],151550)
        self.assertEqual(split[1]["start"],158650)
        self.assertEqual(split[0]["speech"],[[150000,151550]])
        self.assertTrue(all(not s["song"] and s["raw_span"]==[0,310000] for s in split))
        self.assertEqual(item["song"],"猜测")
        self.assertEqual(len(cuts(left+right,[(151000,153000)])),1)
        self.assertEqual(len(cuts(left+[[148000,150000,"接下来唱下一首"]]+right,[(151000,153000)])),2)

    def test_padding_and_clipped_phrase(self):
        raw = [dict(start=2000,end=70000),dict(start=73000,end=113000)]
        quiet = [(0,3500),(66000,71500),(114000,119000)]
        clean = refine_intervals(raw,[],quiet,120000)
        self.assertEqual((clean[0]["start"],clean[0]["end"]),(3150,66650))
        self.assertEqual(clean[1]["end"],113000)
        lines = [[71000,74000,"开头提示"],[111000,113900,"结尾提示"]]
        extended = refine_intervals(raw,lines,quiet,120000)
        self.assertLessEqual(extended[0]["end"],extended[1]["start"])
        self.assertEqual(extended[1]["end"],114650)
        self.assertEqual(refine_intervals(raw,lines,[],120000),raw)
        with self.assertRaises(ValueError):
            refine_intervals(raw[::-1],lines,quiet,120000)

    def test_recover_needs_variety_and_activity(self):
        lines = phrases(10000,"甲")
        self.assertEqual(refine_intervals([],lines,[(0,60000)],60000),[])
        self.assertEqual(refine_intervals([],lines,[],60000,recover=False),[])
        self.assertFalse(refine_intervals([],[[a,b,"同一句转写反复出现"] for a,b,_ in lines],[],60000))
        out = refine_intervals([],lines,[],60000)
        self.assertEqual(len(out),1)
        self.assertEqual(out[0]["refinement"],"疑似漏歌")
        self.assertEqual(refine_intervals(out,lines,[],60000),out)

    def test_disjoint_samples_and_retry(self):
        for length in (11999,12000,30000,69000,230000):
            points = sample_windows(8000,8000+length,speech=[[12000,26000]])
            self.assertTrue(all(8000 <= p <= 8000+length-12000 for p in points))
            self.assertLessEqual(len(points),min(5,length//12000))
            self.assertTrue(all(b-a>=12000 for a,b in zip(sorted(points),sorted(points)[1:])))
        self.assertEqual(len(points),5)
        self.assertNotEqual(points[0],sample_windows(8000,238000,retry=True)[0])
        self.assertNotEqual(sample_windows(0,200000)[0],sample_windows(0,200000,speech=[[66000,77000]])[0])
