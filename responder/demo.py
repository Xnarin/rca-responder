"""연습 장애. 연습용 컨테이너(compose.yaml의 demo)를 일부러 고장 내고 알림까지 보낸다."""
import urllib.request
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import store
from .restart import TARGETS

router = APIRouter()
KINDS = {  # 고장 종류: (컨테이너에 낼 고장, 저장된 AI 답, 알림 이름)
    "hang": ("hang", "re2-ob-0012", "상품 목록 응답 없음"),
    "config": ("config", "re2-ob-0031", "상품 목록 설정 오류"),
    "network": ("none", "re2-ob-0008", "결제 지연"),
    "fake": ("none", "re2-tt-0065", "순간 부하"),
}


class Practice(BaseModel):
    kind: Literal["hang", "config", "network", "fake"]


@router.post("/practice", status_code=202)
def practice(p: Practice, request: Request):
    if "productcatalogservice" not in TARGETS:
        raise HTTPException(404, "지금 감시하는 대상에는 연습용 컨테이너가 없습니다")
    fault, case, name = KINDS[p.kind]
    try:
        url = f"{TARGETS['productcatalogservice']['url']}fault/{fault}"
        urllib.request.urlopen(urllib.request.Request(url, method="POST"), timeout=5).read()
    except OSError:
        raise HTTPException(503, "연습용 컨테이너가 꺼져 있습니다. docker compose up -d로 켜 주세요")
    alert_id = f"{name} {datetime.now():%H:%M:%S}-{uuid.uuid4().hex[:4]}"
    return {"id": store.receive(request.app.state.pool, alert_id, case)}
