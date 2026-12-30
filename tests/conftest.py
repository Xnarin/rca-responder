import os

import psycopg
import pytest
from fastapi.testclient import TestClient

from responder import app as api
from responder import restart, store, worker
from responder.investigate import saved

ASK = {"service": "cart", "indicator": "cpu", "rule_service": "cart", "ranks": ["cart_cpu"], "reasoning": "<b>x</b>", "change": 99.0}


@pytest.fixture(scope="session")
def db():
    """시험용 DB를 새로 만들고, 끝나면 지운다."""
    name = f"test_{os.getpid()}"
    with psycopg.connect(store.URL, autocommit=True) as c:
        c.execute(f"CREATE DATABASE {name}")
    real, url = store.connect, store.URL.rsplit("/", 1)[0] + "/" + name
    with pytest.MonkeyPatch.context() as m:
        m.setattr(store, "connect", lambda: real(url))
        with TestClient(api.app) as client, store.connect() as pool:
            yield client, pool, worker.setup(pool)
    with psycopg.connect(store.URL, autocommit=True) as c:
        c.execute(f"DROP DATABASE {name} WITH (FORCE)")


@pytest.fixture
def box(monkeypatch):
    """가짜 컨테이너. 재시작하면 낫는다."""
    state = {"boots": 0, "broken": True}

    def docker(*args):
        if args[0] == "restart":
            state.update(boots=state["boots"] + 1, broken=False)
        return str(state["boots"])
    monkeypatch.setattr(restart, "docker", docker)
    monkeypatch.setattr(restart, "healthy", lambda target: not state["broken"])
    return state


@pytest.fixture
def env(db, box, monkeypatch):
    with db[1].connection() as c:
        c.execute("TRUNCATE incidents, jobs, restarts, checkpoints, checkpoint_blobs, checkpoint_writes RESTART IDENTITY")
    monkeypatch.setitem(restart.TARGETS, "cart", {"container": "rr-demo", "url": "http://127.0.0.1:8090/"})
    monkeypatch.setattr(restart, "HEAL_WAIT", 0.2)
    monkeypatch.setattr(restart, "SETTLE", 0)
    monkeypatch.setitem(saved(), "ask", ASK)
    monkeypatch.setitem(saved(), "net", ASK | {"indicator": "latency"})
    monkeypatch.setitem(saved(), "differ", ASK | {"rule_service": "front"})
    monkeypatch.setitem(saved(), "quiet", ASK | {"change": 0.0})
    monkeypatch.setitem(saved(), "other", ASK | {"service": "db", "rule_service": "db"})
    return db


def drain(env):
    while worker.run_one(env[1], env[2]):
        pass


def start(env, case, alert="a1"):
    r = env[0].post("/alerts", json={"alert_id": alert, "case_id": case})
    assert r.status_code == 202
    drain(env)
    return r.json()["id"]


def say(env, i, action, attempt=1, hint=""):
    code = env[0].post(f"/incidents/{i}/decision", json={"action": action, "attempt": attempt, "hint": hint}).status_code
    drain(env)
    return code


def look(env, i):
    return env[0].get(f"/incidents/{i}").json()
