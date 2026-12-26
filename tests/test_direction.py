import unittest

from songcut_agent.direction import validate_direction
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

    def test_tools_are_host_scoped(self):
        for tool in ("plan_video","draw_board","review_lyrics","replace_cover"):
            self.assertEqual(song_planner(lambda *_: {"tool":tool}).start("goal",{},tools=[tool]).action,tool)
            with self.assertRaises(ValueError):
                song_planner(lambda *_: {"tool":tool}).start("goal",{},tools=[])
