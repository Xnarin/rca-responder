"""진짜 장애의 길: 알림 시각만 받아 자료를 만들고(가짜 collector), 1차 Agent를 돌리고(가짜 AI), 복구까지 간다. AI 비용은 들지 않는다."""
import json
import time
from pathlib import Path

import pytest

from conftest import drain, look, say
from responder import investigate as ai
from responder import worker
from test_prepare import fake_collector


@pytest.fixture
def live(env, tmp_path, monkeypatch):
    """(환경, 알림 시각, 문제 폴더, AI가 할 일을 정하는 함수)"""
    alert = int(time.time()) - 1
    folder = tmp_path / f"live-{alert}"
    folder.mkdir()

    def plan(**kw):
        (folder / "fake.json").write_text(json.dumps({"ranks": ["cart_cpu", "front"]} | kw), encoding="utf-8")
    plan()
    with fake_collector(alert) as url:
        monkeypatch.setattr(ai, "LIVE", tmp_path)
        monkeypatch.setattr(ai, "PREPARE", [*ai.PREPARE, "--collector", url])
        monkeypatch.setattr(ai, "ASK", [ai.PYTHON, Path(__file__).with_name("fake_ask.py")])
        yield env, alert, folder, plan


def fire(live):
    env, alert, *_ = live
    r = env[0].post("/alerts", json={"alert_id": "L", "fired_at": alert})
    assert r.status_code == 202, r.text
    return r.json()["id"]


def asked(folder):
    """AI에게 조사를 시작시킨 첫 메시지들."""
    log = folder / "calls.log"
    calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
    return [c for c in calls if c["tools"] and c["turn"] == 0]


def die_while_waiting(live, monkeypatch):
    """AI가 조사하는 동안 작업 처리기가 꺼진다. 조사 프로그램은 살아 있다."""
    env, _, folder, _ = live

    def sleep(_):
        if asked(folder):
            raise SystemExit
        real(0.1)
    real = time.sleep
    with monkeypatch.context() as m:
        m.setattr(ai.time, "sleep", sleep)
        with pytest.raises(SystemExit):
            worker.run_one(env[1], env[2])


def test_alert_to_recovery(live, box):
    env, alert, folder, _ = live
    i = fire(live)
    assert fire(live) == i  # 같은 알림이 두 번 와도 장애는 하나
    drain(env)
    row = look(env, i)
    assert row["case_id"] == f"live-{alert}" and row["status"] == "waiting", row
    a = row["answer"]
    assert (a["service"], a["indicator"], a["rule_service"], a["reasoning_ko"]) == ("cart", "cpu", "cart", "한국어 근거") and a["change"] > 1.95
    assert env[0].get(f"/incidents/{i}/metrics").json()["before"] == 600

    assert say(env, i, "look", 1, "주문도 봐 줘") == 202
    assert look(env, i)["attempt"] == 2
    first, second = asked(folder)
    assert first["effort"] == "high" and "operator" not in first["first"]
    assert 'An operator adds: "주문도 봐 줘". Investigate again and submit your ranking.' in second["first"]

    assert say(env, i, "approve", 2) == 202
    assert look(env, i)["status"] == "recovered" and box["boots"] == 1


def test_worker_dies_during_investigation(live, monkeypatch):
    env, _, folder, plan = live
    plan(wait=2)
    i = fire(live)
    die_while_waiting(live, monkeypatch)
    drain(env)
    assert look(env, i)["status"] == "waiting" and len(asked(folder)) == 1


def test_both_die_during_investigation(live, monkeypatch):
    """조사 프로그램까지 같이 꺼졌으면 AI를 다시 부르지 않고 사람에게 넘긴다."""
    env, _, folder, plan = live
    plan(die=True, wait=1)
    i = fire(live)
    die_while_waiting(live, monkeypatch)
    monkeypatch.setattr(ai, "ASK_LIMIT", 0)
    drain(env)
    assert look(env, i)["status"] == "handed_over" and len(asked(folder)) == 1


def test_no_submission_goes_to_human(live):
    env, _, _, plan = live
    plan(ranks=[])
    i = fire(live)
    drain(env)
    assert look(env, i)["status"] == "handed_over"


def test_no_records_goes_to_human_without_ai(live, monkeypatch):
    env, _, folder, _ = live
    monkeypatch.setattr(ai, "PREPARE", [*ai.PREPARE[:-1], "http://127.0.0.1:9"])
    i = fire(live)
    drain(env)
    assert look(env, i)["status"] == "handed_over" and not asked(folder)


def test_alert_needs_one_recent_time(env):
    now = int(time.time())
    for body in ({}, {"case_id": "ask", "fired_at": now}, {"fired_at": now + 60}, {"fired_at": now - 1000}, {"fired_at": now + .5}, {"case_id": f"live-{now}"}):
        assert env[0].post("/alerts", json={"alert_id": "x"} | body).status_code == 422, body
