"""finalize 시 최종 분석 (명세서 4장 LLM 동작).

eventId에 대해 AI 파트가 보유한 Vision 결과와 STT 기록을 종합해
최종 위험도와 요약을 만들고 Spring /result로 보낸다.

최종 위험도 = max(Vision 1차 위험도, LLM 2차 판단)
-> 흉기·얼굴 가림처럼 Vision이 HIGH로 본 상황을 LLM이 낮추지 못하게 한다 (NFR-01).
"""
import logging
import time
from datetime import datetime

from app.config import settings
from app.schemas import EventFeatures, Purpose, RiskLevel, SpringResultRequest, ConversationTurn
from app.services.event_cache import EventData, event_cache
from app.services.llm import llm
from app.services.rag_store import case_store
from app.services.pending_store import pending_store
from app.services.spring_client import send_result
from app.services.trace import trace
from app.services.vision_client import send_representative

log = logging.getLogger("ai-llm")

LEVEL_ORDER = {RiskLevel.LOW: 0, RiskLevel.MEDIUM: 1, RiskLevel.HIGH: 2}


def max_level(*levels: RiskLevel | None) -> RiskLevel:
    return max((lv for lv in levels if lv), key=LEVEL_ORDER.get, default=RiskLevel.LOW)


def build_features(data: EventData) -> EventFeatures:
    """Vision 누적 결과와 음성 기록으로 판단용 피처를 만든다.

    MVP v1에서는 Spring이 센서 값을 보내지 않으므로
    충격 횟수·반복 접근은 0, 초인종은 '음성 응대가 있었는지'로 대체한다.
    """
    times = sorted(data.observed_at) or [datetime.now()]
    v = data.latest_vision
    spoken = [x for x in data.voices if x.purpose != Purpose.UNKNOWN]
    last_voice = spoken[-1] if spoken else (data.voices[-1] if data.voices else None)
    visible_sec = max((x.person_visible_sec for x in data.visions), default=0)

    return EventFeatures(
        hour=times[0].hour,
        # Vision은 바뀔 때만 보내므로 수신 시각 간격과 Vision의 '사람 보인 시간' 중 큰 값 사용
        stay_sec=max(int((times[-1] - times[0]).total_seconds()), visible_sec),
        doorbell_pressed=bool(data.voices),
        person_count=max((x.person_count for x in data.visions), default=0),
        person_visible_sec=visible_sec,
        package_detected=v.package_detected if v else False,
        face_covered=any(x.face_covered for x in data.visions),
        weapon_detected=any(x.weapon_labels for x in data.visions),
        vision_risk_level=max_level(*(x.vision_risk_level for x in data.visions)) if data.visions else None,
        purpose=last_voice.purpose if last_voice else Purpose.UNKNOWN,
        purpose_confidence=last_voice.purpose_confidence if last_voice else 0.0,
    )


def select_best_frame(data: EventData) -> int | None:
    """대표 사진: 사람 인식 신뢰도가 가장 높은 사진의 frame_no (명세서 6장).

    Vision은 이벤트당 최근 VISION_KEEP_FRAMES장만 보관하므로 그 안에서만 고른다 (오래된 번호는 404).
    신뢰도가 같으면 더 최근 사진을 고른다.
    """
    def person_conf(v) -> tuple[float, int]:
        return (max((o.confidence for o in v.objects if o.label == "person"), default=0.0), v.frame_no)

    if not data.visions:
        return None
    newest = max(v.frame_no for v in data.visions)
    recent = [v for v in data.visions if v.frame_no > newest - settings.VISION_KEEP_FRAMES]
    candidates = [v for v in recent if v.person_detected] or recent
    return max(candidates, key=person_conf).frame_no if candidates else None


def vision_reasons(data: EventData) -> list[str]:
    v = data.latest_vision
    return list(v.vision_reasons) if v else []


PURPOSE_KO = {"DELIVERY": "택배", "VISIT": "방문", "REPAIR": "점검·수리", "OTHER": "기타", "UNKNOWN": "불분명"}


def conversation_summary(voices) -> str | None:
    """예: 방문 목적 택배 (응대 1회) · 방문자 "택배 왔습니다" → 안내 "택배는 문 앞에 놓아 주세요. 감사합니다." """
    if not voices:
        return None
    last = voices[-1]
    said = " / ".join(f'"{v.transcript}"' for v in voices if v.transcript) or "(발화 인식 안 됨)"
    return (f"방문 목적 {PURPOSE_KO.get(last.purpose.value, last.purpose.value)} (응대 {len(voices)}회) · "
            f"방문자 {said} → 안내 \"{last.response_text}\"")


def analyze(event_id: int) -> tuple[SpringResultRequest, dict]:
    """최종 위험도·요약을 만든다. (Spring 전송은 하지 않음)"""
    data = event_cache.get(event_id)
    if not data.visions and not data.voices:
        result = SpringResultRequest(risk_level=RiskLevel.LOW, summary="분석할 영상·음성 데이터가 없습니다.")
        return result, {"reason": "데이터 없음", "referenced_case_ids": [], "best_frame_no": None}

    features = build_features(data)
    transcripts = [x.transcript for x in data.voices]

    reasons_v = vision_reasons(data)

    # 1) Retrieval: 유사 사례 검색  2) Generation: LLM 위험도 판단 + 요약 (한 번의 호출)
    examples = case_store.search(features, k=settings.RAG_TOP_K)
    t0 = time.perf_counter()
    out = llm.analyze_event(features, transcripts, examples, reasons_v)
    trace(event_id, "llm_analyze", model=out.get("model_name"),
          input={"features": features.model_dump(mode="json"), "transcripts": transcripts,
                 "vision_reasons": reasons_v, "cases": [f"{c['case_id']}:{c['label']}" for c in examples]},
          output={k: (v.value if hasattr(v, "value") else v) for k, v in out.items() if k != "model_name"},
          ms=int((time.perf_counter() - t0) * 1000))
    llm_level, reason, summary = out["risk_level"], out["reason"], out["summary"]

    # 3) Vision 1차 위험도보다 낮출 수 없음 (LLM이 규칙을 어겨도 코드에서 한 번 더 막음)
    final_level = max_level(llm_level, features.vision_risk_level)
    if reasons_v:
        reason = f"Vision: {', '.join(reasons_v)} / LLM: {reason}"
    last = data.voices[-1] if data.voices else None
    detail = {
        "reason": reason,
        "vision_level": features.vision_risk_level.value if features.vision_risk_level else None,
        "llm_level": llm_level.value,
        "model": out.get("model_name"),
        "referenced_case_ids": [c["case_id"] for c in examples],
        "best_frame_no": select_best_frame(data),
        "features": features,
    }
    return SpringResultRequest(risk_level=final_level, summary=summary,
                               purpose=last.purpose if last else None,
                               conversation_summary=conversation_summary(data.voices),
                               conversation=[ConversationTurn(turn_no=v.turn_no, visitor_text=v.transcript,
                                                              purpose=v.purpose, response_code=v.response_code,
                                                              response_text=v.response_text) for v in data.voices],
                               response_code=last.response_code if last else None,
                               response_text=last.response_text if last else None), detail


def finalize_event(event_id: int) -> bool:
    """finalize 백그라운드 작업: 분석 후 Spring /result 전송."""
    result, d = analyze(event_id)
    log.info("최종 분석 eventId=%s risk=%s (vision=%s, llm=%s, model=%s) reason=%s 참조사례=%s 대표프레임=%s",
             event_id, result.risk_level.value, d.get("vision_level"), d.get("llm_level"), d.get("model"),
             d["reason"], d["referenced_case_ids"], d["best_frame_no"])
    # 사용자 피드백이 오면 RAG 사례로 옮길 수 있게 features 한 줄만 파일에 남긴다
    if d.get("features") is not None:
        pending_store.save(event_id, d["features"])
    sent = send_result(event_id, result)
    trace(event_id, "result_out", to="Spring", ok=sent, body=result.model_dump(by_alias=True, mode="json"))
    # 대표 사진: LLM이 고른 frame_no를 Vision에 보내면 Vision이 Spring /image로 원본 업로드
    if d["best_frame_no"] is not None:
        ok = send_representative(event_id, d["best_frame_no"])
        trace(event_id, "representative_out", to="Vision", ok=ok, frame_no=d["best_frame_no"])
    return sent
