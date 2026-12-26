"""Chinese song-cutting policy shared by hosts with their own JSON chat client."""
from collections.abc import Callable

from .planner import PlanningLoop


FILTERS = {'complete_only':'疑似完整且未标为不选', 'skip_existing':'跳过已建项目',
           'verified_only':'歌名已核实', 'priority_only':'优先试听'}
LABELS = {'count_candidates':'统计候选', 'show_candidates':'展示选歌列表',
          'scan':'综合选曲', 'local_scan':'本地分段', 'retry_titles':'复核待定歌名',
          'sample':'制作小样', 'export':'导出正片', 'titles':'生成标题',
          'cover':'准备封面', 'check':'投稿预检'}
SCHEMAS = {name: () for name in LABELS}
SCHEMAS.update(count_candidates=tuple(FILTERS), show_candidates=tuple(FILTERS),
               retry_titles=('skip_existing',))
GUIDE = """你为当前一个歌切项目规划下一步。按 goal 的要求和限制，结合最新 context、history 中的实际结果，
每次仅输出 {"tool":"工具名","args":{},"message":"简短提示"}，禁止输出其他字段。
tools 是这轮允许的工具，另可用 ask 提问或 finish 总结，二者必须给出 message，均结束本轮任务。
remaining 包含本次调用。咨询、否定、含糊或要求切换录播时不要操作。只做用户要求的事，已有成果不要重做。
scan 综合选曲并评估完整度，local_scan 只在本机分段，不判断完整度。没有候选又要挑歌时优先 scan。
retry_titles 只复核可复核的歌名，用户要求跳过已做时设 skip_existing=true。不要用扫描代替复核。
count_candidates 统计筛选后的数量。show_candidates 直接显示可试听的列表并结束，用户自己选歌建项目。
两者可组合布尔参数 complete_only 仅疑似完整且非不选、skip_existing 跳过已建、verified_only 仅歌名已核实、
priority_only 仅优先试听。满足目标后直接展示，不能擅自放宽筛选条件。不要猜测编号或歌名。
sample 制作小样，export 导出，titles 拟标题待用户选，cover 准备封面，check 本机投稿预检。
除上述筛选及复核参数外 args 必须为空对象。缺少必要信息、需要用户选择标题或声明时用 ask。
只能准备到预检，上传需用户另发“发布视频”并确认。不要虚构执行结果、发布状态或文件。"""


def song_planner(chat: Callable[[str, dict], dict], *, max_turns: int = 6) -> PlanningLoop:
    """Inject chat(instruction, request). The host must supply tools per turn.

    Only advertise tools implemented by the host. Display show_candidates as
    a handoff to the user. Never treat a model reply as an upload approval.
    """
    return PlanningLoop(lambda request: chat(GUIDE, request), SCHEMAS, max_turns=max_turns)
