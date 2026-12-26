"""Resumable song-cutting workflows. All side effects stay in the host application."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Literal, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


Goal = Literal["projects", "produce"]


class State(TypedDict):
    goal: Goal
    recording: bool
    intervals: list[list[int]]
    selected: list[int]
    has_video: bool
    approved: bool
    outcome: str


@dataclass(frozen=True)
class Step:
    """One outstanding host request, or the outcome of a finished workflow."""

    thread: str
    checkpoint: str
    action: str
    intervals: tuple[tuple[int, int], ...]
    selected: tuple[int, ...]
    goal: Goal

    @property
    def done(self) -> bool:
        return self.action in {"created", "declined", "review"}


def _intervals(value):
    result = []
    if not isinstance(value, (list, tuple)):
        raise ValueError("Expected an ordered sequence of intervals")
    for pair in value:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("Expected [start_ms, end_ms]")
        a, b = pair
        if type(a) is not int or type(b) is not int or not 0 <= a < b:
            raise ValueError("Invalid millisecond interval")
        result.append([a, b])
    return result


def _validate(step: Step, result):
    if step.action == "scan":
        parts = _intervals(result)
        if not parts:
            raise ValueError("No candidates found")
        return parts
    if step.action == "select":
        if not isinstance(result, (list, tuple)) or not result:
            raise ValueError("Choose at least one song")
        if any(type(n) is not int or not 1 <= n <= len(step.intervals) for n in result):
            raise ValueError("Invalid candidate number")
        numbers = list(dict.fromkeys(result))
        if step.goal == "produce" and len(numbers) != 1:
            raise ValueError("Produce one song at a time")
        return numbers
    if step.action in {"confirm_upload", "open_clip"}:
        if type(result) is not bool:
            raise ValueError("Expected a boolean")
        return result
    if result is not True:
        raise ValueError("Only successful tool calls may advance this step")
    return True


def _request(name: str, field: str | None = None):
    def node(state: State):
        # LangGraph replays a node on resume. Never put an external call here.
        answer = interrupt({"action": name})
        return {field: answer} if field else {}
    return node


def _entry(state: State):
    if state["recording"]:
        return "select" if state["intervals"] else "scan"
    return _clip(state)


def _clip(state: State):
    return "materials" if state["has_video"] else "export"


def _compile(saver):
    graph = StateGraph(State)
    for name, field in {
        "scan": "intervals", "select": "selected", "open_clip": "has_video",
        "build": None, "export": "has_video", "materials": None, "preflight": None,
        "confirm_upload": "approved", "upload_draft": None,
    }.items():
        graph.add_node(name, _request(name, field))
    for outcome in ("created", "declined", "review"):
        graph.add_node(outcome, lambda state, value=outcome: {"outcome": value})
        graph.add_edge(outcome, END)
    graph.add_conditional_edges(START, _entry, ["scan", "select", "materials", "export"])
    graph.add_edge("scan", "select")
    graph.add_conditional_edges("select", lambda s: s["goal"],
                                {"projects": "build", "produce": "open_clip"})
    graph.add_edge("build", "created")
    graph.add_conditional_edges("open_clip", _clip, ["materials", "export"])
    graph.add_edge("export", "materials")
    graph.add_edge("materials", "preflight")
    graph.add_edge("preflight", "confirm_upload")
    graph.add_conditional_edges("confirm_upload", lambda s: s["approved"],
                                {True: "upload_draft", False: "declined"})
    graph.add_edge("upload_draft", "review")
    return graph.compile(checkpointer=saver)


class SongcutAgent:
    """One SQLite connection per host. Serialize operations for each thread."""

    def __init__(self, database: str | Path = ":memory:"):
        self._lock = RLock()
        self._conn = sqlite3.connect(database, check_same_thread=False)
        self._saver = SqliteSaver(self._conn)
        self.graph = _compile(self._saver)

    def close(self):
        with self._lock:
            self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    @staticmethod
    def _config(thread: str):
        if not isinstance(thread, str) or not thread.strip():
            raise ValueError("A nonempty thread ID is required")
        return {"configurable": {"thread_id": thread}}

    def start(self, thread: str, goal: Goal, *, recording: bool = True,
              intervals=(), has_video: bool = False, replace: bool = False) -> Step:
        """Create a workflow. Replacing an existing run invalidates its old replies."""
        if goal not in ("projects", "produce") or (goal == "projects" and not recording):
            raise ValueError("Invalid goal for this type of source")
        if type(recording) is not bool or type(has_video) is not bool:
            raise ValueError("Expected boolean source flags")
        state = State(goal=goal, recording=recording, intervals=_intervals(intervals),
                      selected=[], has_video=has_video, approved=False, outcome="")
        config = self._config(thread)
        with self._lock:
            if self.current(thread) is not None:
                if not replace:
                    raise ValueError("Thread already exists. Resume it or explicitly replace it.")
                self._saver.delete_thread(thread)
            self.graph.invoke(state, config)
            return self._read(thread)

    def current(self, thread: str) -> Step | None:
        with self._lock:
            snapshot = self.graph.get_state(self._config(thread))
            state = snapshot.values
            if not state:
                return None
            action = state["outcome"] or snapshot.next[0]
            return Step(thread, snapshot.config["configurable"]["checkpoint_id"], action,
                        tuple(map(tuple, state["intervals"])), tuple(state["selected"]), state["goal"])

    def _read(self, thread):
        step = self.current(thread)
        if step is None:
            raise RuntimeError("Missing workflow checkpoint")
        return step

    def resume(self, step: Step, result) -> Step:
        """Reject stale or invalid replies before writing anything to the graph."""
        with self._lock:
            if step.done or self.current(step.thread) != step:
                raise ValueError("Stale or completed step")
            answer = _validate(step, result)
            self.graph.invoke(Command(resume=answer), self._config(step.thread))
            return self._read(step.thread)
