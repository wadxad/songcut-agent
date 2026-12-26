import unittest
from unittest.mock import Mock

from songcut_agent import PlanningLoop, song_planner


SCHEMAS = {"scan": (), "retry": ("skip_existing",), "show": ("complete",)}


class PlannerTests(unittest.TestCase):
    def test_song_policy_adapter(self):
        chat = Mock(side_effect=[{"tool": "retry_titles", "args": {"skip_existing": True}},
                                 {"tool": "show_candidates", "args": {"complete_only": True}}])
        loop = song_planner(chat)
        step = loop.start("复核待定歌名，只列完整的", {"可复核": 2}, tools=["retry_titles"])
        self.assertEqual(step.args, {"skip_existing": True})
        step = loop.resume(step, {"核实": 2}, {"可复核": 0}, tools=["show_candidates"])
        self.assertEqual(step.action, "show_candidates")
        guide, request = chat.call_args.args
        self.assertIn("complete_only", guide)
        self.assertEqual(request["history"][0]["result"], {"核实": 2})
        self.assertEqual(request["tools"], ["show_candidates"])

    def test_policy_uses_real_results(self):
        for pending in (0, 2):
            with self.subTest(pending=pending):
                calls = []

                def decide(request):
                    calls.append(request)
                    if not request["history"]:
                        return {"tool": "scan"}
                    if request["history"][-1]["result"]["pending"]:
                        return {"tool": "retry", "args": {"skip_existing": True}}
                    return {"tool": "show", "args": {"complete": True}}

                loop = PlanningLoop(decide, SCHEMAS)
                step = loop.start("find songs", {"count": 0}, tools=["scan"])
                self.assertEqual(step.action, "scan")
                next_step = loop.resume(step, {"pending": pending}, {"count": 4},
                                        tools=["retry", "show"])
                self.assertEqual(next_step.action, "retry" if pending else "show")
                self.assertEqual(len(calls), 2)
                self.assertEqual(calls[-1]["context"], {"count": 4})
                self.assertEqual(calls[-1]["remaining"], 5)
                self.assertEqual(calls[-1]["history"][0]["context"], {"count": 0})
                with self.assertRaises(ValueError):
                    loop.resume(step, {}, {})

    def test_rejects_unavailable_or_malformed_calls(self):
        for response in ({"tool": "upload"}, {"tool": "scan"},
                         {"tool": "show", "args": {"complete": "false"}},
                         {"tool": "show", "args": {"path": "/tmp"}},
                         {"tool": "show", "command": "scan"}, {"tool": "finish"}, []):
            with self.subTest(response=response), self.assertRaises(ValueError):
                PlanningLoop(lambda _: response, SCHEMAS).start("goal", {}, tools=["show"])

    def test_loop_guards(self):
        for limit, count in [(1, 1), (6, 2)]:
            decide = Mock(return_value={"tool": "scan"})
            loop = PlanningLoop(decide, SCHEMAS, max_turns=limit)
            step = loop.start("goal", {})
            stop = loop.resume(step, {"ok": True}, {})
            self.assertTrue(stop.done)
            self.assertEqual(stop.action, "limit")
            self.assertEqual(decide.call_count, count)

    def test_question_and_finish_stop(self):
        for name in ("ask", "finish"):
            loop = PlanningLoop(lambda _: {"tool": name, "message": "ok"}, SCHEMAS)
            step = loop.start("goal", {})
            self.assertTrue(step.done)
            self.assertEqual(step.message, "ok")
            with self.assertRaises(ValueError):
                loop.resume(step, {}, {})
            with self.assertRaises(ValueError):
                loop.start("again", {})
