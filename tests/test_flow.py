"""진짜 PostgreSQL로 접수부터 승인까지 확인한다. 먼저 `python db.py start`."""
import itertools
import os
from concurrent.futures import ThreadPoolExecutor

import psycopg
import pytest
from fastapi.testclient import TestClient

from responder import app as api
from responder import flow, store, worker
from responder.investigate import saved

ASK = {"service": "cart", "indicator": "cpu", "rule_service": "cart", "ranks": ["cart_cpu"], "reasoning": "<b>x</b>", "change": 99.0}


@pytest.fixture(scope="module")
def db():
    """시험용 DB를 새로 만들고, 끝나면 지운다."""
    name = f"test_{os.getpid()}"
    with psycopg.connect(store.URL, autocommit=True) as c:
        c.execute(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")
        c.execute(f"CREATE DATABASE {name}")
    real, url = store.connect, store.URL.rsplit("/", 1)[0] + "/" + name
    with pytest.MonkeyPatch.context() as m:
        m.setattr(store, "connect", lambda: real(url))
        with TestClient(api.app) as client, store.connect() as pool:
            yield client, pool, worker.setup(pool)
    with psycopg.connect(store.URL, autocommit=True) as c:
        c.execute(f"DROP DATABASE {name} WITH (FORCE)")


@pytest.fixture
def env(db, monkeypatch):
    with db[1].connection() as c:
        c.execute("TRUNCATE incidents, jobs, checkpoints, checkpoint_blobs, checkpoint_writes RESTART IDENTITY")
    monkeypatch.setitem(saved(), "ask", ASK)
    monkeypatch.setitem(saved(), "net", ASK | {"indicator": "latency"})
    monkeypatch.setitem(saved(), "differ", ASK | {"rule_service": "front"})
    monkeypatch.setitem(saved(), "quiet", ASK | {"change": 0.0})
    return db


def start(env, case, alert="a1"):
    client, pool, graph = env
    r = client.post("/alerts", json={"alert_id": alert, "case_id": case})
    assert r.status_code == 202
    while worker.run_one(pool, graph):
        pass
    return r.json()["id"]


def say(env, i, action, attempt=1, hint=""):
    client, pool, graph = env
    code = client.post(f"/incidents/{i}/decision", json={"action": action, "attempt": attempt, "hint": hint}).status_code
    while worker.run_one(pool, graph):
        pass
    return code


def look(env, i):
    return env[0].get(f"/incidents/{i}").json()


def test_approve(env):
    i = start(env, "ask")
    assert look(env, i)["status"] == "waiting"
    assert say(env, i, "approve") == 202
    assert look(env, i)["status"] == "approved"
    assert say(env, i, "approve") == 409


@pytest.mark.parametrize("case", ["net", "differ", "quiet"])
def test_unsure_goes_to_human(env, case):
    row = look(env, start(env, case))
    assert row["status"] == "handed_over" and row["reason"]


def test_reject(env):
    i = start(env, "ask")
    say(env, i, "reject")
    assert look(env, i)["status"] == "handed_over"


def test_hints_run_out(env):
    i = start(env, "ask")
    assert say(env, i, "look") == 422  # 의견 없이는 다시 조사하지 않는다
    assert say(env, i, "look", 1, "DB") == 202
    assert say(env, i, "approve", 1) == 409  # 옛날 화면에서 누른 승인은 새 답에 쓰이지 않는다
    assert say(env, i, "look", 2, "캐시") == 202
    assert look(env, i)["attempt"] == 3 and look(env, i)["status"] == "waiting"
    assert say(env, i, "look", 3, "또") == 202
    assert look(env, i)["status"] == "handed_over"


def test_same_alert_once(env):
    assert start(env, "ask") == start(env, "ask")
    assert len(env[0].get("/incidents").json()) == 1


def test_100_clicks(env):
    i = start(env, "ask")
    with ThreadPoolExecutor(20) as p:
        codes = list(p.map(lambda _: env[0].post(f"/incidents/{i}/decision", json={"action": "approve", "attempt": 1}).status_code, range(100)))
    assert codes.count(202) == 1 and codes.count(409) == 99


def crash_after(monkeypatch, name):
    """진행은 저장됐는데 '할 일 끝'을 적기 전에 꺼진 상황을 만든다."""
    def boom(*a):
        monkeypatch.undo()
        raise SystemExit
    monkeypatch.setattr(store, name, boom)


def test_crash_before_done(env, monkeypatch):
    client, pool, graph = env
    calls = []
    real = flow.investigate
    with monkeypatch.context() as m:
        m.setattr(flow, "investigate", lambda *a: calls.append(1) or real(*a))
        for action in (None, "look", "approve"):
            if action:
                assert client.post("/incidents/1/decision", json={"action": action, "attempt": len(calls), "hint": "DB"}).status_code == 202
            else:
                client.post("/alerts", json={"alert_id": "a", "case_id": "ask"})
            with monkeypatch.context() as crash:
                crash_after(crash, "finish_job")
                with pytest.raises(SystemExit):
                    worker.run_one(pool, graph)
            assert worker.run_one(pool, graph) and not worker.run_one(pool, graph)
    assert look(env, 1)["status"] == "approved"
    assert len(calls) == 2  # 처음 한 번, 의견을 받고 한 번. 꺼져도 다시 조사하지 않는다


def test_crash_inside_flow(env, monkeypatch):
    """조사는 끝났고 다음 단계에서 꺼지면, 조사를 다시 하지 않고 이어 간다."""
    client, pool, graph = env
    calls, real = [], flow.investigate
    monkeypatch.setattr(flow, "investigate", lambda *a: calls.append(1) or real(*a))
    client.post("/alerts", json={"alert_id": "a", "case_id": "ask"})
    with monkeypatch.context() as m:
        m.setattr(flow, "trust", lambda a: (_ for _ in ()).throw(SystemExit()))
        with pytest.raises(SystemExit):
            worker.run_one(pool, graph)
    assert worker.run_one(pool, graph)
    assert look(env, 1)["status"] == "waiting" and len(calls) == 1


def test_error_goes_to_human(env, monkeypatch):
    monkeypatch.setattr(flow, "investigate", lambda *a: 1 / 0)
    assert look(env, start(env, "ask"))["status"] == "handed_over"


@pytest.mark.parametrize("after", [False, True])
def test_crash_at_every_save(env, monkeypatch, after):
    """LangGraph가 무언가를 저장하는 모든 순간의 직전과 직후에 꺼 본다. 어디서 꺼져도 끝은 같아야 한다."""
    client, pool, graph = env
    saver = type(graph.checkpointer)
    for n in range(1, 100):
        i = client.post("/alerts", json={"alert_id": f"{after}{n}", "case_id": "ask"}).json()["id"]
        order, crashes = itertools.count(1), []

        def dying(real):
            def call(*a, **k):
                mine = next(order)
                if crashes or (mine == n and not after):  # 한 번 꺼졌으면 그 뒤로는 아무것도 저장되지 않는다
                    crashes.append(mine)
                    raise SystemExit
                out = real(*a, **k)
                if mine == n:
                    crashes.append(mine)
                    raise SystemExit
                return out
            return call

        total = 0
        for action in (None, "look", "approve"):
            if action:
                row = look(env, i)
                assert row["status"] == "waiting", (n, action, row)
                client.post(f"/incidents/{i}/decision", json={"action": action, "attempt": row["attempt"], "hint": "DB"})
            order, crashes = itertools.count(1), []
            with monkeypatch.context() as m:
                for where, name in ((saver, "put"), (saver, "put_writes"), (store, "finish_job")):
                    m.setattr(where, name, dying(getattr(where, name)))
                try:
                    worker.run_one(pool, graph)
                except SystemExit:
                    pass
            total += bool(crashes)
            while worker.run_one(pool, graph):
                pass
        row = look(env, i)
        assert (row["status"], row["attempt"]) == ("approved", 2), (n, row)
        if not total:
            break
    assert n > 10  # 정말로 여러 순간을 거쳤는지


@pytest.mark.parametrize("empty", [None, "", " "])
def test_empty_answer_goes_to_human(env, monkeypatch, empty):
    monkeypatch.setitem(saved(), "ask", ASK | {"service": empty, "rule_service": empty})
    assert look(env, start(env, "ask"))["status"] == "handed_over"


def test_same_alert_id_other_incident_is_refused(env):
    start(env, "ask")
    assert env[0].post("/alerts", json={"alert_id": "a1", "case_id": "net"}).status_code == 409


def test_old_waiting_incident_stays_listed(env):
    i = start(env, "ask", "old")
    with env[1].connection() as c:
        c.execute("INSERT INTO incidents (alert_id, case_id, status) SELECT 'x' || n, 'net', 'handed_over' FROM generate_series(1, 60) n")
    rows = env[0].get("/incidents").json()
    assert len(rows) == 51 and i in [r["id"] for r in rows]


def test_db_error_keeps_the_job(env, monkeypatch):
    """조사 도중 DB가 끊기면 사람에게 넘기지 않고, 할 일을 남겨 뒀다가 다시 한다."""
    client, pool, graph = env
    client.post("/alerts", json={"alert_id": "a", "case_id": "ask"})
    with monkeypatch.context() as m:
        m.setattr(flow, "investigate", lambda *a: (_ for _ in ()).throw(psycopg.OperationalError("끊김")))
        with pytest.raises(psycopg.OperationalError):
            worker.run_one(pool, graph)
    assert worker.run_one(pool, graph) and look(env, 1)["status"] == "waiting"
