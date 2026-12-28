import json
import unittest

from songcut_agent import song_planner
from songcut_agent.listening import title_request, concerns, read_title

NOTE = dict(voice="有演唱", integrity="疑似完整", talk="未见明显", sound="清晰", cue_sec=None)
PART = dict(start=0, end=200000, integrity="疑似完整", talk="未见明显")


def stream(note, reason="stop"):
    text = json.dumps(note, ensure_ascii=False)
    for content, finish in ((text[:8], None), (text[8:], reason)):
        delta = dict(content=content, reasoning_content="ignored")
        event = dict(choices=[dict(delta=delta, finish_reason=finish)])
        yield ("data: " + json.dumps(event, ensure_ascii=False)).encode()
    yield b'data: {"choices":[]}'
    yield b"data: [DONE]"


class ListeningTests(unittest.TestCase):
    def test_request_is_audio_and_fixed_prompt_only(self):
        request = title_request(b"123")
        content = request["messages"][0]["content"]
        self.assertEqual(content[1]["input_audio"]["data"], "data:;base64,MTIz")
        self.assertEqual(request["modalities"], ["text"])
        for data in (b"", b"x"*7_500_000):
            with self.assertRaises(ValueError):
                title_request(data)

    def test_only_short_title_results_are_accepted(self):
        answer={"song":"演示曲"}
        self.assertEqual(read_title(stream(answer),24000),answer)
        for duration in (0,24001,600000):
            with self.assertRaises(ValueError):
                read_title(stream(answer),duration)
        for chunks in ([],stream(NOTE),stream(answer,"length"),stream(answer,None),[b'data: {"error":{}}']):
            with self.assertRaises(ValueError):
                read_title(chunks,1000)

    def test_flags_and_no_edits(self):
        self.assertFalse(concerns(PART, NOTE))
        for changes in ({"end": 480000}, {"integrity": "可能缺段"}, {"verdict": "不选"}):
            self.assertTrue(concerns(dict(PART, **changes), NOTE))
        self.assertTrue(concerns(PART, dict(NOTE, talk="频繁")))
        self.assertEqual(PART["end"], 200000)

    def test_planner_rejects_removed_review(self):
        loop = song_planner(lambda *_: {"tool": "listen", "args": {"attention_only": True}})
        with self.assertRaises(ValueError):
            loop.start("复听疑点",{},tools=["show_candidates"])
        loop = song_planner(lambda *_: {"tool": "listen", "args": {"send_all": True}})
        with self.assertRaises(ValueError):
            loop.start("复听疑点", {}, tools=["show_candidates"])
