"""열두 건의 판정과 계획. 컨테이너와 AI는 쓰지 않는다."""
import pytest

from test_run6 import run6  # 환경변수를 되돌리는 일까지 함께 한다
from shop import run12


@pytest.mark.parametrize("case, status, approvals, restarts, ok", [
    ("G", "recovered", 1, ["order"], True), ("G", "handed_over", 0, [], False), ("H", "recovered", 1, ["cart"], False),
    ("L", "recovered", 1, ["catalog"], True), ("K", "handed_over", 1, ["payment"], False),
    ("M", "handed_over", 0, [], True), ("M", "handed_over", 1, ["order"], False), ("P", "handed_over", 1, ["payment"], False),
    ("N", "handed_over", 1, ["payment"], True), ("N", "handed_over", 1, ["order"], False), ("O", "recovered", 1, ["cart"], False),
    ("Q", "handed_over", 0, [], True), ("Q", "handed_over", 1, [], False), ("R", "handed_over", 1, [], False),
])
def test_judge(case, status, approvals, restarts, ok):
    assert run12.judge(case, {"status": status, "approvals": approvals, "restarts": restarts, "stage": "judge"}) is ok
    assert run12.judge(case, {"status": "handed_over", "approvals": 0, "restarts": [], "stage": None}) is False


def test_plan(monkeypatch):
    for name in ("FAULTS", "judge", "SEED", "PLAN", "RESULTS"):
        monkeypatch.setattr(run6, name, getattr(run6, name))  # 끝나면 여섯 건 설정으로 되돌린다
    run12.use()
    plan = run6.make_plan()
    assert sorted(c["case"] for c in plan) == list("GHIJKLMNOPQR") and "12" in run6.PLAN.name and "12" in run6.RESULTS.name
    assert all(60 <= c["delay"] <= 180 for c in plan)
