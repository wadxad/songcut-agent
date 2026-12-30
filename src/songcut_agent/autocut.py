"""Bounded local policies for the explicit auto-cut command.

Only counts and flags enter the graph. Media, secrets, permissions and writes
stay with the host. The same decisions work without a remote chat service.
"""
from .planner import PlanningLoop


def recording_policy(request):
    context = request["context"]
    used = {event["tool"] for event in request["history"]}
    if "scan" not in used:
        return {"tool":"scan"}
    if not context["count"]:
        return {"tool":"finish", "message":"未找到可靠的歌曲候选。"}
    if "review" in used:
        return {"tool":"finish", "message":"复核完成，请试听选歌。"}
    if context["pending"] and context["online"]:
        if context["fresh"] and "identify" not in used:
            return {"tool":"identify"}
        if "retry_titles" not in used and context["retry"]:
            return {"tool":"retry_titles"}
    return {"tool":"review"}


def recording_loop():
    return PlanningLoop(recording_policy, {k:() for k in ("scan","identify","retry_titles","review")},
                        max_turns=5)


def clip_policy(request):
    # The video director decides the creative details. Enforce dependencies
    # locally so the model cannot skip approvals or decide to publish.
    tools, state = request["tools"], request["context"]
    if (state.get("已有小样") or state.get("视频形式")=="音乐播放器" and "plan_video" not in tools) and "cover" in tools:
        return {"tool":"cover"}
    for name in ("plan_video", "auto_intro"):
        if name in tools:
            return {"tool":name}
    if state.get("需要歌词") and not state.get("已有单曲字幕"):
        if "review_lyrics" in tools:
            return {"tool":"review_lyrics"}
        return {"tool":"ask","message":"歌词尚未可靠匹配，本曲保留，稍后可以重试。"}
    for name in ("draw_board", "background"):
        if name in tools:
            return {"tool":name}
    if state.get("缺图数"):
        return {"tool":"ask","message":"分镜还缺图，请检查主播授权与参考图，或手动补图。"}
    if "sample" in tools:
        return {"tool":"sample"}
    if not state.get("已有小样"):
        return {"tool":"ask","message":"小样所需素材还不完整，请发送“切点与正片”检查画面和字幕。"}
    if "cover" in tools:
        return {"tool":"cover"}
    return {"tool":"finish","message":"请先播放小样核对音画。可说“导出正片”，或说“继续制作”确认导出并准备投稿。"}


def clip_loop(choose=None):
    def policy(request):
        default=clip_policy(request)
        if choose and default['tool'] in ('sample','background','draw_board') and 'cover' in request['tools']:
            # Independent jobs only. No override of prerequisites, handoffs or approval.
            options=[default['tool'],'cover']
            name=choose(dict(request,tools=options))
            if name in options:
                return {'tool':name}
        return default
    return PlanningLoop(policy, {k:() for k in (
        "plan_video","auto_intro","draw_board","background","review_lyrics","sample","cover")},
        max_turns=9)
