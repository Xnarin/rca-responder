"""장애와 할 일을 PostgreSQL에 저장한다. 메시지 큐 대신 jobs 표를 쓴다."""
import os

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

URL = os.environ.get("DATABASE_URL", "postgresql://responder@127.0.0.1:5433/postgres")

DB_DOWN = (psycopg.OperationalError, psycopg.InterfaceError)  # 잠시 뒤 다시 하면 될 수 있는 오류

SCHEMA = """
CREATE TABLE IF NOT EXISTS incidents (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    alert_id text NOT NULL UNIQUE,
    case_id text NOT NULL,
    status text NOT NULL DEFAULT 'received'
        CHECK (status IN ('received', 'waiting', 'deciding', 'recovered', 'handed_over')),
    attempt int NOT NULL DEFAULT 0,
    reason text,
    stage text,
    expires_at timestamptz,
    answer jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS jobs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    incident_id bigint NOT NULL REFERENCES incidents,
    decision jsonb,
    created_at timestamptz NOT NULL DEFAULT now(),
    done_at timestamptz
);
CREATE TABLE IF NOT EXISTS restarts (
    incident_id bigint PRIMARY KEY REFERENCES incidents,
    container text NOT NULL,
    was_started_at text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    done_at timestamptz
);
CREATE INDEX IF NOT EXISTS jobs_todo ON jobs (id) WHERE done_at IS NULL;
"""


ROW = "i.*, r.container, r.created_at AS restarted_at FROM incidents i LEFT JOIN restarts r ON r.incident_id = i.id"


def connect(url=URL):
    # autocommit과 dict_row는 LangGraph의 PostgresSaver가 요구한다
    return ConnectionPool(url, kwargs={"autocommit": True, "row_factory": dict_row}, min_size=1, max_size=5,
                          check=ConnectionPool.check_connection, open=True)


def init(pool):
    with pool.connection() as c, c.transaction():
        c.execute("SELECT pg_advisory_xact_lock(1)")  # 서버와 작업 처리기가 동시에 켜져도 표는 한 번만 만든다
        c.execute(SCHEMA)


def receive(pool, alert_id, case_id):
    """장애와 할 일을 한 번에 저장한다. 같은 알림이 또 오면 이미 있는 장애 번호를 돌려준다.
    알림 번호는 같은데 내용이 다르면 조용히 버리지 않고 None을 돌려준다."""
    with pool.connection() as c, c.transaction():
        row = c.execute("INSERT INTO incidents (alert_id, case_id) VALUES (%s, %s) ON CONFLICT (alert_id) DO NOTHING RETURNING id", (alert_id, case_id)).fetchone()
        if row:
            c.execute("INSERT INTO jobs (incident_id) VALUES (%s)", (row["id"],))
            return row["id"]
        old = c.execute("SELECT id, case_id FROM incidents WHERE alert_id = %s", (alert_id,)).fetchone()
        return old["id"] if old["case_id"] == case_id else None


def decide(pool, incident_id, attempt, decision):
    """사람의 답을 저장한다. 답을 기다리는 바로 그 차례일 때 한 번만 받고, 나머지는 False."""
    with pool.connection() as c, c.transaction():
        row = c.execute("UPDATE incidents SET status = %s, updated_at = now() WHERE id = %s AND status = 'waiting' AND attempt = %s RETURNING id",
                        ("received" if decision["action"] == "look" else "deciding", incident_id, attempt)).fetchone()
        if row:
            c.execute("INSERT INTO jobs (incident_id, decision) VALUES (%s, %s)", (incident_id, Jsonb({**decision, "attempt": attempt})))
        return bool(row)


def take_job(c):
    """할 일 하나를 잠그고 가져온다. 트랜잭션이 열려 있는 동안 다른 작업 처리기는 건너뛰고, 처리 중에 꺼지면 잠금이 풀려 다시 잡힌다."""
    return c.execute("""SELECT j.id, j.incident_id, j.decision, i.case_id FROM jobs j JOIN incidents i ON i.id = j.incident_id
                        WHERE j.done_at IS NULL ORDER BY j.id LIMIT 1 FOR UPDATE OF j SKIP LOCKED""").fetchone()


def finish_job(c, job, status, state):
    # 오류로 끝나면 state에 답이 없다. 그때는 앞에서 저장한 답을 지우지 않는다
    c.execute("""UPDATE incidents SET status = %s, attempt = coalesce(%s, attempt), reason = %s, stage = %s,
                 expires_at = %s, answer = coalesce(%s, answer),
                 updated_at = clock_timestamp()  -- now()는 작업을 시작한 시각이라 재시작보다 앞선다
                 WHERE id = %s""",
              (status, state.get("attempt"), state.get("reason"), state.get("stage"), state.get("expires_at"), Jsonb(state["answer"]) if "answer" in state else None, job["incident_id"]))
    c.execute("UPDATE jobs SET done_at = clock_timestamp() WHERE id = %s", (job["id"],))


def get(pool, incident_id=None):
    with pool.connection() as c:
        if incident_id is None:
            # 아직 끝나지 않은 것은 오래됐어도 모두, 끝난 것은 최근 50건 안에서만
            return c.execute(f"""SELECT {ROW} WHERE i.status NOT IN ('recovered', 'handed_over')
                                OR i.id IN (SELECT id FROM incidents ORDER BY id DESC LIMIT 50) ORDER BY i.id DESC""").fetchall()
        return c.execute(f"SELECT {ROW} WHERE i.id = %s", (incident_id,)).fetchone()
