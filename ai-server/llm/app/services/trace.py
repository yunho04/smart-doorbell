"""이벤트별 처리 기록 (무엇을 받고, LLM이 뭐라고 했고, 어디로 무엇을 보냈는지).

- 터미널 로그에 한 줄씩 찍는다
- logs/events.jsonl 에 한 줄(JSON)씩 쌓는다 -> 서버를 재시작해도 남음
- GET /api/v1/events/{eventId}/trace 로 이벤트 하나의 기록을 시간순으로 본다
"""
import json
import logging
import threading
from datetime import datetime

from app.config import settings

log = logging.getLogger("ai-llm")
_lock = threading.Lock()


def _short(v, n=120):
    s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)
    return s if len(s) <= n else s[:n] + "…"


def trace(event_id: int, step: str, **data) -> None:
    """step 예: audio_in, stt, purpose, reply_out, finalize_in, llm_analyze, spring_result_out ..."""
    log.info("[%s] eventId=%s %s", step, event_id, " ".join(f"{k}={_short(v)}" for k, v in data.items()))
    if not settings.TRACE_ENABLED:
        return
    row = {"time": datetime.now().isoformat(timespec="milliseconds"), "eventId": event_id, "step": step, **data}
    try:
        settings.LOG_DIR.mkdir(parents=True, exist_ok=True)
        with _lock, open(settings.LOG_DIR / "events.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
    except OSError as e:
        log.warning("기록 파일 저장 실패: %s", e)


def read_trace(event_id: int, limit: int = 500) -> list[dict]:
    path = settings.LOG_DIR / "events.jsonl"
    if not path.exists():
        return []
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            if f'"eventId": {event_id},' in line:
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return rows[-limit:]
