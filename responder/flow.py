"""장애 하나의 흐름. 멈췄다 이어 가기, 되돌아가기, 꺼져도 이어 가기만 LangGraph에 맡긴다. 판단은 모두 평범한 함수다."""
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from .investigate import investigate, saved

RESOURCE = {"cpu", "mem", "diskio", "disk", "socket"}
MAX_LOOKS = 2  # 사람의 의견으로 다시 조사하는 횟수
MIN_CHANGE = 1.95  # 저장된 진짜 장애의 95%를 살리는 값. 같은 조건에서 가짜 알림은 58%만 걸러졌다


class State(TypedDict, total=False):
    case_id: str
    attempt: int  # 몇 번째 조사의 답인가. 사람이 옛날 화면의 버튼을 누른 것을 가려낸다
    hints: list[str]
    answer: dict
    reason: str
    approved: bool


def trust(answer):
    """승인을 요청해도 되면 None, 아니면 사람에게 넘기는 이유. 실험 2에서 고정한 규칙이라 바꾸지 않는다."""
    if not (isinstance(answer["service"], str) and answer["service"].strip()):
        return "AI가 원인 서비스를 고르지 못함"  # 둘 다 비어 있으면 "서로 같다"가 되어 버린다
    if answer["indicator"] not in RESOURCE:
        return "재시작으로 나을 자원 문제가 아닌 것으로 보임"
    if answer["service"] != answer["rule_service"]:
        return "AI와 계산 규칙이 서로 다른 서비스를 고름"
    return None


def check(state: State) -> Command[Literal["look", "__end__"]]:
    if saved()[state["case_id"]]["change"] < MIN_CHANGE:
        return Command(goto=END, update={"reason": "눈에 띄게 변한 지표가 없음. 가짜 알림일 수 있음"})
    return Command(goto="look")


def look(state: State):
    return {"answer": investigate(state["case_id"], state.get("hints", [])), "attempt": state.get("attempt", 0) + 1}


def judge(state: State) -> Command[Literal["ask", "__end__"]]:
    reason = trust(state["answer"])
    return Command(goto=END, update={"reason": reason}) if reason else Command(goto="ask")


def ask(state: State) -> Command[Literal["look", "__end__"]]:
    # 이어 갈 때 이 함수는 처음부터 다시 실행된다. 그래서 멈추는 것 말고는 아무 일도 하지 않는다
    said = interrupt({"attempt": state["attempt"]})
    if said["action"] == "approve":
        return Command(goto=END, update={"approved": True})
    if said["action"] == "reject":
        return Command(goto=END, update={"reason": "사람이 거절함"})
    if len(state.get("hints", [])) >= MAX_LOOKS:
        return Command(goto=END, update={"reason": f"다시 조사를 {MAX_LOOKS}번 다 씀"})
    return Command(goto="look", update={"hints": [*state.get("hints", []), said["hint"]]})


def build(checkpointer):
    g = StateGraph(State)
    for node in (check, look, judge, ask):
        g.add_node(node)
    g.add_edge(START, "check")
    g.add_edge("look", "judge")
    return g.compile(checkpointer=checkpointer)
