"""방문 목적 -> 사전 정의 대사 선택 (ADR-04, 명세서 3장의 responseCode).

대사 코드와 문구는 data/reply_templates.json에서 관리한다.
응대 음성은 data/replies/<코드>.wav (scripts/make_replies_mac.sh로 생성).
Pi B는 /audio 응답의 responseAudioUrl에서 받아 재생한다.
"""
import json
from pathlib import Path

from app.config import settings
from app.schemas import Purpose

TEMPLATES: dict[str, str] = json.loads(settings.TEMPLATES_PATH.read_text(encoding="utf-8"))

PURPOSE_TO_CODE = {
    Purpose.DELIVERY: "DELIVERY_01",
    Purpose.VISIT: "VISIT_01",
    Purpose.REPAIR: "REPAIR_01",
    Purpose.OTHER: "OTHER_01",
}


def select_response(purpose: Purpose, turn_no: int) -> tuple[str, bool]:
    """(대사 코드, 마지막 응대 여부)를 돌려준다."""
    if purpose == Purpose.UNKNOWN:
        if turn_no >= settings.MAX_TURNS:
            return "HANDOVER_01", True    # 최대 횟수 도달 -> 거주자에게 전달하고 종료
        return "ASK_AGAIN_01", False      # 다시 말해 달라고 요청
    return PURPOSE_TO_CODE[purpose], True


def reply_audio_path(code: str) -> Path | None:
    """코드에 해당하는 음성 파일. 등록된 코드만 허용(경로 조작 방지)하고, 파일이 없으면 None."""
    if code not in TEMPLATES:
        return None
    path = settings.REPLY_AUDIO_DIR / f"{code}.wav"
    return path if path.is_file() else None


def reply_audio_url(code: str, base_url: str) -> str | None:
    """Pi가 받을 전체 주소. 파일이 없으면 None (Pi는 responseText로 대체하거나 무음)."""
    if reply_audio_path(code) is None:
        return None
    return f"{settings.PUBLIC_BASE_URL or base_url.rstrip('/')}/api/v1/replies/{code}.wav"
