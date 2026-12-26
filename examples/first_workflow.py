"""分两次运行。先列出候选并退出，再从 SQLite 恢复并接收选歌指令。"""
import argparse

from songcut_agent import SongcutAgent
from songcut_agent.selection import parse_selection


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pick", help='例如 "选第 1、3 首"')
    parser.add_argument("--session", default="lesson-1", help="练习编号，两次运行使用同一个")
    args = parser.parse_args()

    with SongcutAgent("lesson.sqlite") as agent:
        step = agent.current(args.session)
        if step is None:
            step = agent.start(args.session, "projects")

        if step.action == "scan":
            # 用三段已知时间代替识曲工具。每对数字都是起点和终点，单位为毫秒。
            step = agent.resume(step, [(0, 10000), (20000, 30000), (40000, 60000)])

        if step.action == "select":
            print("select | 等你选歌")
            for number, (start, end) in enumerate(step.intervals, 1):
                print(f"  {number}  {start // 1000} 秒到 {end // 1000} 秒")
            if args.pick is None:
                print('进度已保存在 lesson.sqlite。下次运行时加上 --pick "选第 1、3 首"。')
                return
            numbers = parse_selection(args.pick, allow_bare=True)
            if not numbers or any(n < 1 or n > len(step.intervals) for n in numbers):
                print("请用表中的编号重新选择。进度仍停在 select。")
                return
            step = agent.resume(step, numbers)

        if step.action == "build":
            # 本练习只在内存中建立清单。实际应用应先保存项目，成功后再报告 True。
            projects = [step.intervals[n - 1] for n in step.selected]
            print("build | 选中的毫秒区间", projects)
            step = agent.resume(step, True)

        if step.done:
            print("created | 本轮已完成，选中的编号为", *step.selected)
            print("这是模拟练习，没有导出视频。换一个 --session 名称可以再练一次。")


if __name__ == "__main__":
    main()
