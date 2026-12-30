"""알림 접수, 상태 조회, 사람의 답 받기.

    uvicorn responder.app:app --port 8000
"""
import json
import threading
import time
import urllib.request
from collections import deque
from contextlib import asynccontextmanager
from functools import cache
from http.client import HTTPException as BadReply
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, StrictInt, model_validator

from . import demo, store
from . import investigate as ai
from .investigate import saved
from .restart import SLOW, TARGETS


ALERT_LIFE = 900  # 초. 이보다 오래된 알림은 받지 않는다
PROBE_EVERY, PROBE_KEEP = 2, 150  # 초, 개수: 최근 5분
beats = {name: deque(maxlen=PROBE_KEEP) for name in TARGETS}  # 서비스마다 (잰 시각, 응답 시간 ms). ms가 없으면 비정상


def probe(name):
    """재시작할 수 있는 서비스에 실제 요청을 한 번 보내 응답 시간을 잰다."""
    at, began = time.time(), time.perf_counter()
    try:
        urllib.request.urlopen(TARGETS[name]["url"], timeout=TARGETS[name].get("slow", SLOW)).read()
        ms = round((time.perf_counter() - began) * 1000, 1)
    except (OSError, BadReply):
        ms = None
    beats[name].append((round(at * 1000), ms))


def watch(stop):
    for name in beats:  # 첫 요청은 준비 시간 때문에 느리게 재진다. 기록에서 뺀다
        probe(name)
        beats[name].clear()
    while not stop.wait(PROBE_EVERY):
        for name in beats:
            probe(name)


@asynccontextmanager
async def lifespan(app):
    stop = threading.Event()
    with store.connect() as pool:
        store.init(pool)
        app.state.pool = pool
        threading.Thread(target=watch, args=(stop,), daemon=True).start()
        yield
        stop.set()


# ponytail: 로그인이 없다. 127.0.0.1에서만 연다. 밖에 열려면 승인하는 사람의 신원 확인부터 붙인다
app = FastAPI(title="rca-responder", lifespan=lifespan)
app.include_router(demo.router)


def with_target(row):
    """승인하면 실제로 무엇이 재시작되는지 화면에 보여 준다."""
    return row | {"target": TARGETS.get((row["answer"] or {}).get("service"), {}).get("container")}


@app.get("/services")
def services():
    """감시 중인 서비스의 최근 5분 응답 시간."""
    return [{"name": name, "container": TARGETS[name]["container"], "beats": list(b)} for name, b in beats.items()]


@cache
def metrics():
    """서비스별로 평소에서 얼마나 벗어났는지. 실제 장애 기록을 줄인 것이고 정답은 들어 있지 않다."""
    return json.loads((Path(__file__).parents[1] / "data/metrics.json").read_text(encoding="utf-8"))


@app.get("/chart.js")
def chart():
    return FileResponse(Path(__file__).with_name("chart.js"), media_type="text/javascript", headers={"Cache-Control": "no-cache"})


class Alert(BaseModel):
    alert_id: str = Field(min_length=1, max_length=200)
    case_id: str | None = None  # 저장된 답으로 연습할 때
    fired_at: StrictInt | None = None  # 진짜 장애. 알림이 울린 시각 (유닉스 초)

    @model_validator(mode="after")
    def one_of_two(self):
        if (self.case_id is None) == (self.fired_at is None):
            raise ValueError("case_id와 fired_at 중 하나만 있어야 합니다")
        return self


class Decision(BaseModel):
    action: Literal["approve", "reject", "look"]
    attempt: int
    hint: str = Field("", max_length=500)

    @model_validator(mode="after")
    def look_needs_hint(self):
        if self.action == "look" and not self.hint.strip():
            raise ValueError("어디를 더 볼지 적어 주세요")
        return self


@app.post("/alerts", status_code=202)
def receive(alert: Alert, request: Request):
    case_id = alert.case_id
    if alert.fired_at is not None:
        if not 0 <= time.time() - alert.fired_at <= ALERT_LIFE:
            raise HTTPException(422, "알림 시각이 미래이거나 15분보다 오래되었습니다")
        case_id = f"live-{alert.fired_at}"
    elif case_id not in saved():
        raise HTTPException(422, "저장된 문제 번호가 아닙니다")
    incident_id = store.receive(request.app.state.pool, alert.alert_id, case_id)
    if incident_id is None:
        raise HTTPException(409, "같은 알림 번호로 다른 장애가 이미 접수되었습니다")
    return {"id": incident_id}


@app.get("/incidents")
def incidents(request: Request):
    return [with_target(row) for row in store.get(request.app.state.pool)]


@app.get("/incidents/{incident_id}")
def incident(incident_id: int, request: Request):
    row = store.get(request.app.state.pool, incident_id)
    if not row:
        raise HTTPException(404, "없는 장애 번호입니다")
    return with_target(row)


@app.get("/incidents/{incident_id}/metrics")
def incident_metrics(incident_id: int, request: Request):
    row = store.get(request.app.state.pool, incident_id)
    if row and row["case_id"].startswith("live-"):
        path = ai.LIVE / row["case_id"] / "chart.json"
        if path.exists():
            return ai.read(path)
    if not row or row["case_id"] not in metrics():
        raise HTTPException(404, "그래프로 볼 지표 기록이 없습니다")
    return metrics()[row["case_id"]]


@app.post("/incidents/{incident_id}/decision", status_code=202)
def decide(incident_id: int, decision: Decision, request: Request):
    if not store.decide(request.app.state.pool, incident_id, decision.attempt, decision.model_dump(exclude={"attempt"})):
        raise HTTPException(409, "이미 처리했거나 지금은 답을 기다리지 않습니다")
    return {"id": incident_id}


@app.get("/", include_in_schema=False)
def page():
    return FileResponse(Path(__file__).with_name("page.html"))
