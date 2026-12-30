"""재시작과 복구 확인. AI의 글은 여기까지 오지 않는다. 대상은 사람이 적어 둔 targets.json에서만 고른다.

두 번 재시작하지 않는 방법: 재시작 기록을 먼저 저장하고, 도중에 꺼졌으면 컨테이너가 켜진 시각이 바뀌었는지로 판단한다.
확실하지 않으면 다시 재시작하지 않고 사람에게 넘긴다.
"""
import json
import os
import subprocess
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

# 쇼핑몰을 볼 때는 환경변수 TARGETS_FILE=targets.shop.json
TARGETS = json.loads((Path(__file__).parents[1] / os.environ.get("TARGETS_FILE", "targets.json")).read_text(encoding="utf-8"))
APPROVAL_LIFE = timedelta(minutes=30)  # 승인을 요청한 지 이보다 오래됐으면 재시작하지 않는다
SLOW = 1.0  # 이보다 늦게 답하면 정상이 아니다 (초). 대상에 slow가 적혀 있으면 그 값을 쓴다
HEAL_WAIT = 30  # 재시작한 뒤 나을 때까지 기다리는 시간 (초)
SETTLE = 5  # 한 번 나은 뒤에도 계속 정상인지 다시 보는 간격 (초)


def docker(*args):
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=60, check=True).stdout.strip()


def started_at(container):
    return docker("inspect", "--type", "container", "--format", "{{.State.StartedAt}}", container)


def healthy(target):
    """실제 요청 5번이 모두 제때 성공하는가."""
    try:
        for _ in range(5):
            with urllib.request.urlopen(target["url"], timeout=target.get("slow", SLOW)) as r:
                r.read()
        return True
    except OSError:
        return False


def restart_once(pool, incident_id, service, asked_at, expires_at):
    """재시작했으면 None, 하지 않았거나 확실하지 않으면 그 이유. 같은 장애로 몇 번을 불러도 재시작은 한 번이 넘지 않는다."""
    target = TARGETS.get(service)
    if not target:
        return "재시작을 허용한 서비스가 아님"
    box = target["container"]
    with pool.connection() as c:
        c.execute("SELECT pg_advisory_lock(hashtext(%s))", (box,))  # 다른 장애가 같은 컨테이너를 동시에 재시작하지 못하게
        try:
            old = c.execute("SELECT * FROM restarts WHERE incident_id = %s", (incident_id,)).fetchone()
            if old:  # 앞에서 재시작하다가 꺼졌다
                if not old["done_at"] and started_at(box) == old["was_started_at"]:
                    return "재시작 도중 멈춰서 실제로 됐는지 확실하지 않음"
            else:
                if datetime.now(timezone.utc) > datetime.fromisoformat(expires_at):
                    return "승인이 너무 늦음. 상황이 바뀌었을 수 있음"
                if c.execute("SELECT 1 FROM restarts WHERE container = %s AND created_at > %s", (box, asked_at)).fetchone():
                    return "승인을 기다리는 사이 다른 장애로 이미 재시작됨"
                if healthy(target):
                    return "승인을 기다리는 사이 저절로 나아서 재시작하지 않음"
                c.execute("INSERT INTO restarts (incident_id, container, was_started_at) VALUES (%s, %s, %s)", (incident_id, box, started_at(box)))
                docker("restart", box)
            c.execute("UPDATE restarts SET done_at = coalesce(done_at, now()) WHERE incident_id = %s", (incident_id,))
        finally:
            if not c.broken:
                c.execute("SELECT pg_advisory_unlock(hashtext(%s))", (box,))


def recovered(service):
    """나았고, 잠시 뒤에도 정상인가."""
    target, end = TARGETS[service], time.monotonic() + HEAL_WAIT
    while time.monotonic() < end:
        if healthy(target):
            time.sleep(SETTLE)
            return healthy(target)
        time.sleep(0.5)
    return False
