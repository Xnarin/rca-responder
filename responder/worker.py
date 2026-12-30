"""작업 처리기. 할 일을 하나씩 꺼내 흐름을 진행시킨다.

    python -m responder.worker
"""
import logging
import time

from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.types import Command

from . import flow, store

log = logging.getLogger("worker")


def ended(snap):
    """결론이 났는가. snap.next는 믿을 수 없다. 단계의 결과만 저장되고 꺼지면, 할 일이 남았는데도 비어 있다."""
    return bool(snap.values.get("recovered") or snap.values.get("reason"))


def advance(graph, job):
    """흐름을 다음 멈춤이나 끝까지 진행시킨다. 같은 할 일을 두 번 받아도 결과가 같아야 한다 (처리 중에 꺼졌을 수 있다)."""
    config = {"configurable": {"thread_id": str(job["incident_id"])}}
    snap = graph.get_state(config)
    if not snap.created_at:  # 처음
        graph.invoke({"incident_id": job["incident_id"], "case_id": job["case_id"]}, config, durability="sync")
    elif snap.interrupts:  # 사람을 기다리는 중
        if job["decision"] and job["decision"]["attempt"] == snap.interrupts[0].value["attempt"]:
            graph.invoke(Command(resume=job["decision"]), config, durability="sync")
    elif not ended(snap):  # 도중에 꺼짐. 저장된 단계부터 이어 간다
        graph.invoke(None, config, durability="sync")
    snap = graph.get_state(config)
    if not snap.interrupts and not ended(snap):
        raise RuntimeError("흐름이 결론 없이 멈춤")
    status = "waiting" if snap.interrupts else "recovered" if snap.values.get("recovered") else "handed_over"
    return status, snap.values


def run_one(pool, graph):
    """할 일 하나를 처리한다. 할 일이 없으면 False."""
    with pool.connection() as c, c.transaction():
        job = store.take_job(c)
        if not job:
            return False
        try:
            status, state = advance(graph, job)
        except store.DB_DOWN:
            raise  # 장애 탓이 아니다. 할 일을 남겨 두고 DB가 돌아오면 다시 한다
        except Exception:
            log.exception("장애 %s 처리 실패", job["incident_id"])
            status, state = "handed_over", {"reason": "처리 중 오류가 나서 멈춤"}
        store.finish_job(c, job, status, state)
        log.info("장애 %s -> %s", job["incident_id"], status)
        return True


def setup(pool):
    store.init(pool)
    saver = PostgresSaver(pool)
    saver.setup()
    return flow.build(saver, pool)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    with store.connect() as pool:
        graph = setup(pool)
        while True:
            try:
                busy = run_one(pool, graph)
            except store.DB_DOWN as e:
                log.warning("DB에 연결하지 못함. 다시 시도한다: %s", e)
                busy = False
            if not busy:
                time.sleep(1)
