"""1차 프로젝트의 Agent를 그대로 불러 조사시킨다. AI 비용이 든다 (한 건 평균 $0.005).
context-rca 폴더에서 Radix/.venv로 실행. 보통은 responder/investigate.py가 부른다.

    python ../rca-responder/live/ask.py <문제 묶음 폴더> <case_id> <몇 번째 조사>

사람의 의견은 runs/<몇 번째>/hints.json에서 읽고, 답은 같은 폴더의 answer.json에 쓴다."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, ".")
from context_rca.run import cost_of, litellm_completion, main, usage_hook  # noqa: E402
from RCAEval.agent import react  # noqa: E402
from RCAEval.benchmark.scoring import to_service  # noqa: E402

MODEL = "anthropic/claude-haiku-5-5"
FLAGS = ["--arm", "live", "--model", MODEL, "--reasoning-effort", "high", "--overview", "2", "--max-cost-usd", "0.1"]
BASE_PROMPT = react.case_prompt


def with_hints(hints):
    """1차의 첫 메시지는 그대로 두고, 사람의 의견이 있을 때만 끝에 덧붙인다."""
    said = " ".join(f'"{h}"' for h in hints)
    extra = f"\n\nAn operator adds: {said}. Investigate again and submit your ranking." if hints else ""
    return lambda task: BASE_PROMPT(task) + extra


def answer(pred):
    """2차_실험1/export_saved.py와 같은 방식. 제출하지 못했으면 service가 빈 글자라서 사람에게 넘어간다."""
    ranks = pred["ranks"]
    top = to_service(ranks[0]) if ranks else ""
    ind = next((r.rsplit("_", 1)[1] for r in ranks if "_" in r and to_service(r.rsplit("_", 1)[0]) == top), "")
    return {"service": top, "indicator": ind, "ranks": ranks[:5], "reasoning": pred["reasoning"] or "",
            "cost_usd": pred["usage"]["cost_usd"], "seconds": pred["usage"]["wall_time_s"]}


def translate(text, completion):
    """화면에만 쓰는 번역. 실패하면 영어 그대로 보여 주면 되므로 조사 결과를 버리지 않는다."""
    try:
        r = completion(model=MODEL, max_tokens=2000, timeout=60, messages=[{"role": "user", "content":
                       "Translate this incident analysis into plain Korean. Keep service names, metric names and numbers as they are. "
                       "Output only the translation.\n\n" + text}])
        hook = usage_hook()
        if hook:
            hook(r)
        return {"reasoning_ko": (r.choices[0].message.content or "").strip(), "translate_usd": cost_of(r)}
    except Exception as e:
        print("번역 실패:", type(e).__name__, e, flush=True)
        return {}


def ask(tasks, case_id, attempt, completion=None):
    out = Path(tasks) / "runs" / str(attempt)
    react.case_prompt = with_hints(json.loads((out / "hints.json").read_text(encoding="utf-8")))
    cases = out / "cases.txt"
    cases.write_text(case_id, encoding="utf-8")
    main([*FLAGS, "--tasks", str(tasks), "--cases", str(cases), "--out", str(out)], completion=completion)
    a = answer(json.loads((out / "preds.jsonl").read_text(encoding="utf-8").splitlines()[0]))
    if a["reasoning"]:
        a |= translate(a["reasoning"], completion or litellm_completion())
    part = out / "answer.part"  # 쓰다가 만 파일을 읽지 않게 다 쓴 뒤 이름을 바꾼다
    part.write_text(json.dumps(a, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(part, out / "answer.json")


if __name__ == "__main__":
    ask(*sys.argv[1:4])
