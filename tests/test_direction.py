import unittest

from songcut_agent.direction import MODES, validate_direction
from songcut_agent import song_planner


class DirectionTests(unittest.TestCase):
    def plan(self, mode):
        return dict(mode=mode, reason="用灯塔串起三幕", cover="灯塔下的旅人",
                    story=["告别","迷途","重逢"] if mode=="mv" else [],
                    shots=[dict(kind="环境空镜",prompt=f"海岸 {n}",path="untrusted",at=99)
                           for n in range(8 if mode=="mv" else 6)])

    def test_modes_and_constraints(self):
        def validate(data, narrative=True):
            return validate_direction(data, allowed=["pv","mv"], kinds=["环境空镜"], narrative=narrative)
        for mode in ("pv","mv"):
            plan = validate(self.plan(mode))
            self.assertEqual(set(plan["shots"][0]), {"kind","prompt"})
        with self.assertRaises(ValueError):
            validate(self.plan("mv"), False)
        for patch in (dict(mode="unsupported"), dict(story=[]), dict(story=["x"]*3),
                      dict(shots=[]), dict(shots=[dict(kind="other",prompt="x")]*8)):
            with self.assertRaises(ValueError):
                validate(dict(self.plan("mv"), **patch))

    def test_original_layouts_and_intro(self):
        def validate(data):
            return validate_direction(data, allowed=MODES, kinds=["环境空镜"], narrative=True)
        for mode in ("live", "concert", "stage", "radio", "op", "pv", "mv"):
            data = self.plan(mode)
            if mode in ("live", "concert", "stage", "radio"):
                with self.assertRaises(ValueError):
                    validate(data)
                data["shots"] = []
            self.assertNotIn("intro", validate(data))
            for seconds in (6, 8, 12):
                info = dict(enabled=True, seconds=seconds, reason="后段更突出")
                actual=validate(dict(data, intro=dict(info, start=42, path="x")))["intro"]
                if mode=="live":
                    self.assertFalse(actual["enabled"])
                    self.assertNotIn("start",actual)
                else:
                    self.assertEqual(actual,info)
        for bad in (None, {}, dict(info, enabled="false"), dict(info, seconds=6.0),
                    dict(info, seconds=20), dict(info, reason=" ")):
            with self.assertRaises(ValueError):
                validate(dict(data, intro=bad))
        with self.assertRaises(ValueError):
            validate_direction(self.plan("op"), allowed=["radio","live"], kinds=["环境空镜"], narrative=True)

    def test_tools_are_host_scoped(self):
        for tool in ("plan_video","draw_board","review_lyrics","replace_cover","auto_intro","background"):
            self.assertEqual(song_planner(lambda *_: {"tool":tool}).start("goal",{},tools=[tool]).action,tool)
            with self.assertRaises(ValueError):
                song_planner(lambda *_: {"tool":tool}).start("goal",{},tools=[])
