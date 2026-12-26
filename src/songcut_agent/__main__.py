"""Run the offline demo or cut a user-supplied recording."""
import argparse
from pathlib import Path
import subprocess

from . import SongcutAgent
from .media import export_selection
from .selection import parse_selection


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", nargs="?", type=Path, help="local recording")
    parser.add_argument("--range-ms", nargs=2, metavar=("START", "END"), type=int, action="append")
    parser.add_argument("--pick", help='e.g. "1,3" or "选第1、3首"')
    parser.add_argument("--output", type=Path, help="new output directory")
    args = parser.parse_args()
    if args.source and not (args.range_ms and args.output and args.pick):
        parser.error("Real exports require --range-ms, --pick and --output")
    if not args.source and (args.range_ms or args.output):
        parser.error("Supply a local recording for an export")
    choices = parse_selection(args.pick if args.pick is not None else "1,3", allow_bare=True)
    if not choices:
        parser.error("Invalid selection")
    with SongcutAgent() as agent:
        step = agent.start("cli", "projects")
        print("Step:", step.action)
        step = agent.resume(step, args.range_ms or [[0, 180000], [210000, 360000], [400000, 590000]])
        for number, (start, end) in enumerate(step.intervals, 1):
            print(f"{number:02d}    {start / 1000:.3f} - {end / 1000:.3f} s")
        step = agent.resume(step, choices)
        print("Selected:", *step.selected)
        if args.source:
            for path in export_selection(step, args.source, args.output):
                print(path)
        else:
            print("Dry run. No media opened and no files written.")
        print("Result:", agent.resume(step, True).action)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc)) from exc
