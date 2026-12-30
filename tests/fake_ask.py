"""live/ask.py를 가짜 AI로 돌린다. 진짜 AI는 부르지 않는다. test_live.py가 ask.py 대신 부른다.
묶음 폴더의 fake.json: {"ranks": [...], "wait": 초, "die": true면 답하기 전에 꺼짐}. AI를 부를 때마다 calls.log에 한 줄 남긴다."""
import json
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace as NS

sys.path[:0] = [".", str(Path(__file__).parents[1] / "live")]
sys.modules["litellm"] = None  # 진짜 AI를 부르는 길을 막는다. 가격표를 읽는 시간도 아낀다
from ask import ask  # noqa: E402

tasks = Path(sys.argv[1])
plan = json.loads((tasks / "fake.json").read_text(encoding="utf-8"))


def completion(**kw):
    messages, turn = kw["messages"], sum(m["role"] == "assistant" for m in kw["messages"])
    with (tasks / "calls.log").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"turn": turn, "tools": "tools" in kw, "effort": kw.get("reasoning_effort"), "first": str(messages[-1 if turn == 0 else 1]["content"])}) + "\n")
    if "tools" not in kw:
        reply = NS(content="한국어 근거", tool_calls=None)
    else:
        if turn:
            time.sleep(plan.get("wait", 0))
            if plan.get("die"):
                os._exit(1)
        name, args = [("describe_case", {}), ("submit", {"ranks": plan["ranks"], "reasoning": "cart cpu rose"})][min(turn, 1)]
        reply = NS(content="", tool_calls=[NS(id=str(turn), function=NS(name=name, arguments=json.dumps(args)))])
    return NS(choices=[NS(message=reply)], usage=NS(prompt_tokens=10, completion_tokens=5, prompt_tokens_details=None, completion_tokens_details=None))


ask(*sys.argv[1:4], completion=completion)
