"""장애 하나의 흐름. 멈췄다 이어 가기, 되돌아가기, 꺼져도 이어 가기만 LangGraph에 맡긴다. 판단은 모두 평범한 함수다."""
from datetime import datetime, timezone
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from . import restart
from .investigate import investigate, summary

RESOURCE = {"cpu", "mem", "diskio", "disk", "socket"}
MAX_LOOKS = 2  # 사람의 의견으로 다시 조사하는 횟수
MIN_CHANGE = 1.95  # 저장된 진짜 장애의 95%를 살리는 값. 같은 조건에서 가짜 알림은 58%만 걸러졌다


class State(TypedDict, total=False):
    incident_id: int
    case_id: str
    attempt: int  # 몇 번째 조사의 답인가. 사람이 옛날 화면의 버튼을 누른 것을 가려낸다
    hints: list[str]
    answer: dict
    reason: str
    asked_at: str  # 승인을 요청한 시각
    expires_at: str  # 이때까지 승인받지 못하면 재시작하지 않는다
    stage: str  # 사람에게 넘겼다면 어느 단계에서 멈췄나
    recovered: bool


def trust(answer):
    """승인을 요청해도 되면 None, 아니면 사람에게 넘기는 이유. 실험 2에서 고정한 규칙이라 바꾸지 않는다.
    rule_service를 고르는 식은 2026-12-31에 한 번 고쳤다 (live/prepare.py의 facts)."""
    if not (isinstance(answer["service"], str) and answer["service"].strip()):
        return "AI가 원인 서비스를 고르지 못함"  # 둘 다 비어 있으면 "서로 같다"가 되어 버린다
    if answer["indicator"] not in RESOURCE:
        return "재시작으로 나을 자원 문제가 아닌 것으로 보임"
    if answer["service"] != answer["rule_service"]:
        return "AI와 계산 규칙이 서로 다른 서비스를 고름"
    return None


def check(state: State) -> Command[Literal["look", "__end__"]]:
    if summary(state["case_id"])["change"] < MIN_CHANGE:
        return Command(goto=END, update={"stage": "check", "reason": "눈에 띄게 변한 지표가 없음. 가짜 알림일 수 있음"})
    return Command(goto="look")


def look(state: State):
    return {"answer": investigate(state["case_id"], state.get("hints", [])), "attempt": state.get("attempt", 0) + 1}


def judge(state: State) -> Command[Literal["ask", "__end__"]]:
    reason = trust(state["answer"])
    if not reason and state["answer"]["service"] not in restart.TARGETS:
        reason = "재시작을 허용한 서비스가 아님"  # 어차피 못 할 일은 묻지 않는다
    if not reason and restart.healthy(restart.TARGETS[state["answer"]["service"]]):
        reason = "지금은 정상으로 답하고 있어 재시작할 필요가 없음"
    if reason:
        return Command(goto=END, update={"stage": "judge", "reason": reason})
    now = datetime.now(timezone.utc)
    return Command(goto="ask", update={"asked_at": now.isoformat(), "expires_at": (now + restart.APPROVAL_LIFE).isoformat()})


def ask(state: State) -> Command[Literal["look", "act", "__end__"]]:
    # 이어 갈 때 이 함수는 처음부터 다시 실행된다. 그래서 멈추는 것 말고는 아무 일도 하지 않는다
    said = interrupt({"attempt": state["attempt"]})
    if said["action"] == "approve":
        return Command(goto="act")
    if said["action"] == "reject":
        return Command(goto=END, update={"stage": "ask", "reason": "사람이 거절함"})
    if len(state.get("hints", [])) >= MAX_LOOKS:
        return Command(goto=END, update={"stage": "ask", "reason": f"다시 조사를 {MAX_LOOKS}번 다 씀"})
    return Command(goto="look", update={"hints": [*state.get("hints", []), said["hint"]]})


def verify(state: State):
    if restart.recovered(state["answer"]["service"]):
        return {"recovered": True}
    return {"stage": "verify", "reason": "재시작했지만 낫지 않음. 다시 재시작하지 않음"}


def build(checkpointer, pool):
    def act(state: State) -> Command[Literal["verify", "__end__"]]:
        reason = restart.restart_once(pool, state["incident_id"], state["answer"]["service"], state["asked_at"], state["expires_at"])
        return Command(goto=END, update={"stage": "act", "reason": reason}) if reason else Command(goto="verify")

    g = StateGraph(State)
    for node in (check, look, judge, ask, act, verify):
        g.add_node(node)
    g.add_edge(START, "check")
    g.add_edge("look", "judge")
    return g.compile(checkpointer=checkpointer)
