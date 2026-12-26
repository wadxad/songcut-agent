"""Offline exercise: compare two outcomes for the same song-selection goal."""

from songcut_agent import PlanningLoop


def decide(request):
    # Replace this policy with a model returning one validated tool call per turn.
    if not request["history"]:
        return {"tool": "scan"}
    last = request["history"][-1]
    if last["tool"] == "scan" and last["result"]["pending"]:
        return {"tool": "retry_titles", "args": {"skip_existing": True}}
    return {"tool": "ask", "message": "请试听候选，选择要建立项目的歌曲。"}


def run(pending):
    loop = PlanningLoop(decide, {"scan": (), "retry_titles": ("skip_existing",)})
    step = loop.start("复核没把握的歌名，跳过已建项目，然后让我选。", {}, tools=["scan"])
    print(f"模拟扫描发现 {pending} 段待核")
    while not step.done:
        print(f"  第 {step.turn} 步 · {step.action}")
        if step.action == "scan":
            result = {"pending": pending}
        elif step.action == "retry_titles":
            result = {"pending": 0}
        else:
            raise ValueError("Unexpected tool")
        available = ["retry_titles"] if result["pending"] else []
        step = loop.resume(step, result, {"candidates": 3}, tools=available)
    print(f"  {step.message}")


if __name__ == "__main__":
    run(2)
    run(0)
