"""기획서 7절의 안전 시험 여덟 가지. 진짜 컨테이너가 켜진 횟수를 센다. 먼저 `docker compose up -d`와 `python db.py start`."""
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from conftest import drain, look, say, start
from responder import flow, restart, worker

URL = "http://127.0.0.1:8090"
REAL_DOCKER, REAL_HEALTHY = restart.docker, restart.healthy


def boots():
    return int(urllib.request.urlopen(URL + "/boots", timeout=5).read())


def fault(kind):
    urllib.request.urlopen(urllib.request.Request(f"{URL}/fault/{kind}", method="POST"), timeout=5).read()


@pytest.fixture
def real(env, monkeypatch):
    monkeypatch.setattr(restart, "docker", REAL_DOCKER)
    monkeypatch.setattr(restart, "healthy", REAL_HEALTHY)
    monkeypatch.setattr(restart, "HEAL_WAIT", 5)
    fault("hang")
    before = boots()
    yield env, lambda: boots() - before
    fault("none")


def test_1_hundred_clicks_restart_once(real):
    env, restarts = real
    i = start(env, "ask")
    with ThreadPoolExecutor(20) as p:
        list(p.map(lambda _: env[0].post(f"/incidents/{i}/decision", json={"action": "approve", "attempt": 1}), range(100)))
    drain(env)
    row = look(env, i)
    assert row["status"] == "recovered" and restarts() == 1
    assert row["updated_at"] > row["restarted_at"]  # 사건 기록의 순서


def test_2_waiting_survives_shutdown(real, monkeypatch):
    env, restarts = real
    i = start(env, "ask")
    monkeypatch.setattr(flow, "investigate", lambda *a: pytest.fail("조사를 다시 함"))
    fresh = worker.setup(env[1])  # 작업 처리기를 새로 켠 것과 같다. 기억은 DB에만 있다
    say((env[0], env[1], fresh), i, "approve")
    assert look(env, i)["status"] == "recovered" and restarts() == 1


@pytest.mark.parametrize("moment, expected", [("before", 0), ("after", 1)])
def test_3_and_4_shutdown_around_restart(real, monkeypatch, moment, expected):
    """재시작 명령 직전에 꺼지면 확실하지 않으니 넘기고, 재시작한 뒤 DB에 적기 전에 꺼지면 다시 재시작하지 않는다."""
    env, restarts = real
    i = start(env, "ask")

    def dying(*args):
        if args[0] == "restart":
            if moment == "after":
                REAL_DOCKER(*args)
            raise SystemExit
        return REAL_DOCKER(*args)
    with monkeypatch.context() as m:
        m.setattr(restart, "docker", dying)
        with pytest.raises(SystemExit):
            say(env, i, "approve")
    drain(env)
    assert restarts() == expected
    assert look(env, i)["status"] == ("recovered" if expected else "handed_over")


def test_5_reject_or_silence(real):
    env, restarts = real
    say(env, start(env, "ask", "a"), "reject")
    start(env, "ask", "b")
    assert restarts() == 0


def test_6_not_on_the_list(real):
    env, restarts = real
    row = look(env, start(env, "other"))
    assert row["status"] == "handed_over" and "허용" in row["reason"] and restarts() == 0


def test_7_late_approval(real, monkeypatch):
    env, restarts = real
    monkeypatch.setattr(restart, "APPROVAL_LIFE", timedelta(0))
    i = start(env, "ask")
    say(env, i, "approve")
    assert "늦음" in look(env, i)["reason"] and restarts() == 0


def test_8_healed_while_waiting(real):
    env, restarts = real
    i = start(env, "ask")
    fault("none")
    say(env, i, "approve")
    assert "저절로" in look(env, i)["reason"] and restarts() == 0


def test_not_healed_goes_to_human_without_second_restart(real):
    env, restarts = real
    fault("config")
    i = start(env, "ask")
    say(env, i, "approve")
    assert "낫지 않음" in look(env, i)["reason"] and restarts() == 1


def test_two_incidents_same_container(real):
    env, restarts = real
    a, b = start(env, "ask", "a"), start(env, "ask", "b")
    say(env, a, "approve")
    fault("hang")  # 다시 고장 나도, b의 조사는 재시작 전의 상황을 본 것이다
    say(env, b, "approve")
    assert look(env, a)["status"] == "recovered" and "이미 재시작" in look(env, b)["reason"] and restarts() == 1
