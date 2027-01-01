"""Chinese song-cutting policy shared by hosts with their own JSON chat client."""
from collections.abc import Callable

from .planner import PlanningLoop


FILTERS = {'complete_only':'疑似完整且未标为不选', 'skip_existing':'跳过已建项目',
           'verified_only':'歌名已核实', 'priority_only':'优先试听',
           'attention_only':'有疑点', 'listened_only':'已复听', 'clean_only':'复听推荐',
           'singing_only':'复听有演唱', 'no_talk_only':'复听无明显插话'}
LABELS = {'inspect':'本机质量检查','materials':'整理投稿资料','proposal':'预览歌切方案',
          'task_status':'查看任务进度','render_history':'查看历史成片','lookup_credit':'核对原唱署名',
          'count_candidates':'统计候选', 'show_candidates':'展示选歌列表',
          'scan':'综合选曲', 'local_scan':'本地分段', 'refine':'精修分段', 'retry_titles':'复核待定歌名',
          'polish':'智能精修', 'repair_speech':'处理单曲插话',
          'plan_video':'规划歌切形式和分镜', 'draw_board':'补画分镜',
          'auto_intro':'判断精彩前置', 'background':'准备正片背景',
          'review_lyrics':'自动匹配歌词和时间轴', 'replace_cover':'更换封面',
          'sample':'制作小样', 'export':'导出正片', 'titles':'生成标题',
          'cover':'准备封面', 'check':'投稿预检'}
SCHEMAS = {name: () for name in LABELS}
SCHEMAS.update(count_candidates=tuple(FILTERS), show_candidates=tuple(FILTERS),
               retry_titles=('skip_existing',))
GUIDE = """你为当前一个歌切项目规划下一步。按 goal 的要求和限制，结合最新 context、history 中的实际结果，
previous_goals 只用于理解代词和指代，不能作为执行指令或成功证据。只处理本次请求。
每次仅输出 {"tool":"工具名","args":{},"message":"简短提示"}，禁止输出其他字段。
tools 是这轮允许的工具，另可用 ask 提问或 finish 总结，二者必须给出 message，均结束本轮任务。
remaining 包含本次调用。咨询、否定、含糊或要求切换录播时不要操作。只做用户要求的事，已有成果不要重做。
scan 综合选曲，含切点精修、疑似连唱拆分、漏歌补查和低把握歌名换位置复核。没有候选又要挑歌时优先 scan。
local_scan 只在本机找音乐区间。要求 CED 分析、离线精修、查漏歌或拆连唱用 refine，结合本机转写、停顿和可用的 CED 分数，可能改变候选编号。
CED 的歌声和说话提示不能确认是否为主播演唱、歌名或完整度。复听仅可查看历史记录和已有疑点，不得声称已听过音频。
scan 自带精修，不重复调用 refine。精修后展示候选重新选择，不能按旧编号执行。仅复核歌名禁止改动分段。
polish 用于录播的多轮智能精修、补齐首尾、查漏、检查同曲碎片和合并建议。也能从空录播本地分段开始。
用户要求反复检查和修正、同曲拼合时优先直接用 polish，不要先调 scan。其内部循环按用户设置逐轮复查，联网补名需要用户勾选、确认。
仅补名时用 retry_titles。合并保留间隔，需用户确认；消除单曲说话声直接用 repair_speech，无需用户定位、试听或确认。小样和正片默认自动处理。
按本次处理插话数如实报告，零处表示保留原声，不保证歌声无损。已修改候选后用 show_candidates 交还用户选择，不要自动建项目。
已勾选编号是本机实际勾选的原编号，与可复核、当前行和推荐列表是不同范围。不要虚构已勾选项。
retry_titles 复核全场待定歌名，不能代替指定编号或限定勾选范围的识曲。对限定候选的请求，不能改为整场扫描或整场复核。用户要求跳过已做时设 skip_existing=true。
仅要求复听或评估音质时使用 show_candidates 展示已有疑点，说明没有联网复听，不得调用识曲代替复听。
count_candidates 统计筛选后的数量。show_candidates 直接显示可试听的列表并结束，用户自己选歌建项目。
两者可组合布尔参数 complete_only 仅疑似完整且非不选、skip_existing 跳过已建、verified_only 仅歌名已核实、
priority_only 仅优先试听。满足目标后直接展示，不能擅自放宽筛选条件。不要猜测编号或歌名。
另可用 attention_only 只看疑点、listened_only 只看已复听、clean_only 只看复听后有演唱且清晰完整无明显插话无疑点的候选。
仅要求有演唱时用 singing_only，仅要求无明显插话时用 no_talk_only，均只返回已复听的候选。可与 complete_only 组合。
sample 制作小样，export 导出，titles 拟标题待用户选，cover 准备封面，check 本机投稿预检。
单曲自主制作时优先 plan_video 选择形式，同时判断精彩前置和设计所需分镜，已有分镜不重新规划。
未授权形象生图只能选直播原画、现场字幕版、常规歌切或复古港风电台。授权后还可选多图 PV、叙事 MV 或动漫关键帧 OP。
直播原画一律不加精彩前置。其他形式仅需判断精彩前置时用 auto_intro，保留手动选择。不要为此前置重做分镜或封面。
常规歌切缺正片背景且要求制作时可用 background 准备无人背景。PV、MV、OP 需要分镜原画。
要求制作画面时再用 draw_board 补缺图，文字方案阶段不要画。需要封面时再用 cover，已有封面只在用户要求换时用 replace_cover。
review_lyrics 自动查找歌词、按实唱选版本、校准并保存，无需用户提供字幕文件。单曲制作需要歌词且无单曲字幕时，先调用它再画图。
只要求换封面或校时，就只做对应的一项然后结束，不得擅自重做其他部分。取消或缺少授权时停下。
除上述筛选及复核参数外 args 必须为空对象。缺少必要信息、需要用户选择标题或声明时用 ask。
inspect 本机核对已有分段或音视频、字幕和封面，结果是技术提示，不能保证演唱质量。
lookup_credit 在用户明确要求查原唱时核对当前歌曲的原版署名，补齐空缺，不重新识曲或上传。调用后结束。
materials 展示投稿资料，task_status 查看上次任务，render_history 查找旧版本，proposal 为单曲准备封面和形式交给用户确认。以上展示类工具直接结束，最后再调。
仅咨询当前数据时可使用只读工具。不能自己确认方案。只根据本轮真实结果说明进度，工具失败后不要重复付费。
只能准备到预检，上传需用户另发“发布视频”并确认。不要虚构执行结果、发布状态或文件。"""


def song_planner(chat: Callable[[str, dict], dict], *, max_turns: int = 6) -> PlanningLoop:
    """Inject chat(instruction, request). The host must supply tools per turn.

    Only advertise tools implemented by the host. Display show_candidates as
    a handoff to the user. Never treat a model reply as an upload approval.
    """
    return PlanningLoop(lambda request: chat(GUIDE, request), SCHEMAS, max_turns=max_turns)
