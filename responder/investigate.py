"""AI 조사. 지금은 1차 프로젝트의 최종 Agent가 낸 답을 저장해 둔 파일에서 꺼낸다 (API 비용 0원)."""
import json
from functools import cache
from pathlib import Path


@cache
def saved():
    return json.loads((Path(__file__).parents[1] / "data/saved_answers.json").read_text(encoding="utf-8"))


def investigate(case_id, hints):
    # ponytail: 저장된 답이라 사람의 의견(hints)이 반영되지 않는다. 쇼핑몰을 붙일 때 실제 Agent 호출로 바꾼다
    return saved()[case_id]
