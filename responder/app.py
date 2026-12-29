"""알림 접수, 상태 조회, 사람의 답 받기.

    uvicorn responder.app:app --port 8000
"""
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, model_validator

from . import store
from .investigate import saved


@asynccontextmanager
async def lifespan(app):
    with store.connect() as pool:
        store.init(pool)
        app.state.pool = pool
        yield


# ponytail: 로그인이 없다. 127.0.0.1에서만 연다. 밖에 열려면 승인하는 사람의 신원 확인부터 붙인다
app = FastAPI(title="rca-responder", lifespan=lifespan)


class Alert(BaseModel):
    alert_id: str = Field(min_length=1, max_length=200)
    case_id: str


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
    if alert.case_id not in saved():
        raise HTTPException(422, "저장된 문제 번호가 아닙니다")
    incident_id = store.receive(request.app.state.pool, alert.alert_id, alert.case_id)
    if incident_id is None:
        raise HTTPException(409, "같은 알림 번호로 다른 장애가 이미 접수되었습니다")
    return {"id": incident_id}


@app.get("/incidents")
def incidents(request: Request):
    return store.get(request.app.state.pool)


@app.get("/incidents/{incident_id}")
def incident(incident_id: int, request: Request):
    row = store.get(request.app.state.pool, incident_id)
    if not row:
        raise HTTPException(404, "없는 장애 번호입니다")
    return row


@app.post("/incidents/{incident_id}/decision", status_code=202)
def decide(incident_id: int, decision: Decision, request: Request):
    if not store.decide(request.app.state.pool, incident_id, decision.attempt, decision.model_dump(exclude={"attempt"})):
        raise HTTPException(409, "이미 처리했거나 지금은 답을 기다리지 않습니다")
    return {"id": incident_id}


@app.get("/", include_in_schema=False)
def page():
    return FileResponse(Path(__file__).with_name("page.html"))
