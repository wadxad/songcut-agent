"""A bounded, single-goal LangGraph loop. Only the host can execute tools."""
from copy import deepcopy
from dataclasses import dataclass
from typing import Callable, TypedDict
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class _State(TypedDict):
    goal: str
    context: dict
    tools: list[str]
    history: list[dict]
    decision: dict


@dataclass(frozen=True)
class PlanStep:
    action: str
    args: dict[str, bool]
    message: str
    turn: int
    token: str = ""

    @property
    def done(self):
        return not self.token


class PlanningLoop:
    """One instance per goal. Run start/resume serially on a worker.

    The policy receives goal, context, history, tools and remaining (including
    this call). The host controls availability and permissions on every turn.
    Tool schemas allow only optional boolean flags. ask/finish end the goal.
    """

    def __init__(self, decide: Callable[[dict], dict], schemas: dict[str, tuple[str, ...]],
                 *, max_turns: int = 6):
        if type(max_turns) is not int or not 1 <= max_turns <= 20:
            raise ValueError("max_turns must be between 1 and 20")
        if set(schemas) & {"ask", "finish", "limit"}:
            raise ValueError("Reserved tool name")
        self._schemas = deepcopy(schemas)
        self._decide = decide
        self._limit = max_turns
        self._started = False
        self._pending = ""
        self._config = {"configurable": {"thread_id": uuid4().hex}}
        graph = StateGraph(_State)
        graph.add_node("plan", self._plan)
        graph.add_node("observe", self._observe)
        graph.add_edge(START, "plan")
        graph.add_conditional_edges("plan", lambda s: "observe" if s["decision"]["tool"]
                                    in self._schemas else END)
        graph.add_edge("observe", "plan")
        self._graph = graph.compile(checkpointer=InMemorySaver())

    def _plan(self, state: _State):
        remaining = self._limit - len(state["history"])
        if remaining <= 0:
            return {"decision": {"tool": "limit", "message": "已达到规划轮数上限。"}}
        request = {k: state[k] for k in ("goal", "context", "tools", "history")}
        decision = self._decide(deepcopy(dict(request, remaining=remaining)))
        if not isinstance(decision, dict) or set(decision) - {"tool", "args", "message"}:
            raise ValueError("规划结果格式错误。")
        name = decision.get("tool")
        args = decision.get("args", {})
        message = decision.get("message", "")
        if not isinstance(name, str) or name not in [*state["tools"], "finish", "ask"]:
            raise ValueError("规划请求了不可用的工具。")
        if (not isinstance(args, dict) or set(args) - set(self._schemas.get(name, ()))
                or any(type(v) is not bool for v in args.values())):
            raise ValueError("规划工具参数无效。")
        if not isinstance(message, str) or len(message) > 500 or (
                name in ("ask", "finish") and not message.strip()):
            raise ValueError("规划消息格式错误。")
        flags = {k: True for k, enabled in args.items() if enabled}
        if any(h["tool"] == name and h["args"] == flags and h["context"] == state["context"]
               for h in state["history"]):
            return {"decision": {"tool": "limit", "message": "状态未变，已停止重复操作。"}}
        return {"decision": {"tool": name, "args": flags, "message": message.strip()}}

    @staticmethod
    def _observe(state: _State):
        # This node replays on resume. Keep all policy and tool calls outside it.
        update = interrupt(state["decision"])
        d = state["decision"]
        event = dict(tool=d["tool"], args=d["args"], context=state["context"],
                     result=update["result"])
        return {"history": [*state["history"], event],
                "context": update["context"], "tools": update["tools"]}

    def _available(self, tools):
        names = list(self._schemas if tools is None else tools)
        if not set(names) <= self._schemas.keys():
            raise ValueError("Unknown tool")
        return names

    def start(self, goal: str, context: dict, *, tools=None) -> PlanStep:
        if self._started or not goal.strip():
            raise ValueError("Start a new loop for each non-empty goal")
        available = self._available(tools)
        self._started = True
        return self._run(dict(goal=goal, context=deepcopy(context), history=[], tools=available))

    def resume(self, step: PlanStep, result: dict, context: dict, *, tools=None) -> PlanStep:
        if not self._pending or step.token != self._pending:
            raise ValueError("Stale planning step")
        available = self._available(tools)
        self._pending = ""
        return self._run(Command(resume=dict(result=deepcopy(result),
                                             context=deepcopy(context), tools=available)))

    def _run(self, data):
        self._graph.invoke(data, self._config)
        state = self._graph.get_state(self._config)
        d = state.values["decision"]
        if state.next:
            self._pending = state.config["configurable"]["checkpoint_id"]
        turn = min(self._limit, len(state.values["history"]) + 1)
        return PlanStep(d["tool"], d.get("args", {}), d["message"], turn, self._pending)
