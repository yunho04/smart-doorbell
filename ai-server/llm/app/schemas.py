"""API 요청/응답 형식.

- Spring과 주고받는 형식: 「LLM 연동 API 명세서 MVP v1」 기준 (camelCase)
- Vision -> AI : Vision 담당 코드의 형식 그대로 (snake_case, POST /vision/result)
- Pi B -> AI  : AI 파트 내부 규약 (명세서에 없음, Pi 담당과 공유 필요)
"""
from datetime import datetime
from enum import Enum

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel


class CamelModel(BaseModel):
    """JSON에서는 camelCase(eventId), 파이썬 코드에서는 snake_case(event_id)로 쓴다."""
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


# ---------- 공통 코드값 ----------
class Purpose(str, Enum):
    DELIVERY = "DELIVERY"
    VISIT = "VISIT"
    REPAIR = "REPAIR"
    OTHER = "OTHER"
    UNKNOWN = "UNKNOWN"


class RiskLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class UserLabel(str, Enum):
    NORMAL = "NORMAL"
    CAUTION = "CAUTION"
    DANGER = "DANGER"


# =====================================================================
# Spring <-> LLM (명세서 MVP v1)
# =====================================================================
class FinalizeRequest(CamelModel):
    """Spring -> LLM : POST /api/v1/events/{eventId}/finalize"""
    event_id: int


class FinalizeAck(CamelModel):
    event_id: int
    status: str = Field(..., description="ACCEPTED | ALREADY_FINALIZED")


class SpringResponseRequest(CamelModel):
    """LLM -> Spring : POST /api/v1/events/{eventId}/response"""
    response_code: str
    response_text: str


class ConversationTurn(CamelModel):
    """AI 응대 한 번 (방문자 발화 -> AI 응대)"""
    turn_no: int
    visitor_text: str
    purpose: Purpose
    response_code: str
    response_text: str


class SpringResultRequest(CamelModel):
    """LLM -> Spring : POST /api/v1/events/{eventId}/result

    명세서 필수: riskLevel, summary
    Spring 실제 DTO(EventResultRequest)는 responseCode, responseText도 받아 events 행에 저장한다.
    -> 마지막으로 재생한 대사를 함께 보낸다 (응대가 없었으면 null).
    """
    risk_level: RiskLevel
    summary: str
    response_code: str | None = None
    response_text: str | None = None
    # AI 응대 요약 (음성 응대가 없었으면 purpose=null, conversationSummary=null, conversation=[])
    purpose: Purpose | None = None                  # 마지막으로 판단한 방문 목적
    conversation_summary: str | None = None         # 응대 내용 한 줄 요약 (앱 목록 표시용)
    conversation: list[ConversationTurn] = []       # 턴별 상세 (앱 상세 화면용)


# =====================================================================
# Vision / Pi B -> AI 서버
# =====================================================================
class DetectedObject(BaseModel):
    label: str
    confidence: float = Field(..., ge=0, le=1)
    bbox: list[float] = Field(default_factory=list, description="[x1, y1, x2, y2] 픽셀")


class VisionResult(BaseModel):
    """Vision 서버 -> AI 서버 : POST /vision/result

    Vision 담당(장준용) 코드의 전송 형식을 그대로 받는다 (snake_case).
    11-17 결정: Vision은 사진마다(1초에 1번) 보낸다.
    """
    model_config = ConfigDict(extra="ignore")

    event_id: int
    frame_no: int = Field(..., description="이 Event에서 몇 번째 사진인지 (대표 사진 번호로 사용)")
    captured_at: str | None = Field(None, description="Vision이 사진을 받은 시각 (기록용)")
    # 이번 사진
    person_detected: bool = False
    person_count: int = Field(0, ge=0)
    objects: list[DetectedObject] = Field(default_factory=list)
    processing_ms: int = 0
    # Event 누적 (Vision이 2장 이상에서 확인한 것만)
    person_visible_sec: int = Field(0, ge=0)
    package_detected: bool = False
    face_covered: bool = False
    weapon_labels: list[str] = Field(default_factory=list)
    vision_risk_level: "RiskLevel" = Field(..., description="Vision 1차 위험도")
    vision_reasons: list[str] = Field(default_factory=list)


class AudioResult(CamelModel):
    """Pi B -> AI 서버 : POST /api/v1/events/{eventId}/audio 의 응답

    11-18 결정: Pi B는 이 응답의 responseCode로 바로 대사를 재생한다 (Spring을 거치지 않음).
    """
    event_id: int
    turn_no: int
    transcript: str
    stt_confidence: float
    purpose: Purpose
    purpose_confidence: float
    response_code: str
    response_text: str
    response_audio_url: str | None = None   # Pi B가 받아서 재생할 응대 음성 (파일이 없으면 null)
    sent_to_spring: bool
    is_last_turn: bool
    processing_ms: int


class Ack(CamelModel):
    event_id: int
    received: bool = True


# =====================================================================
# 판단용 피처 / RAG
# =====================================================================
class EventFeatures(CamelModel):
    """Vision·STT 결과로 만든 판단용 피처 (RAG 사례 저장 형식)."""
    hour: int = Field(..., ge=0, le=23)
    stay_sec: int = Field(0, ge=0, description="첫 관측~마지막 관측 (Vision·음성 기준)")
    repeat_24h: int = Field(0, ge=0, alias="repeat24h", description="MVP: 정보 없음 -> 0")
    shock_count: int = Field(0, ge=0, description="MVP: 충격 센서 정보 없음 -> 0")
    doorbell_pressed: bool = Field(False, description="MVP: 초인종 정보 없음 -> 음성 응대 여부로 대체")
    person_count: int = Field(0, ge=0)
    person_visible_sec: int = Field(0, ge=0)
    package_detected: bool = False
    face_covered: bool = Field(False, description="Vision: 헬멧·마스크·복면")
    weapon_detected: bool = Field(False, description="Vision: 흉기 의심")
    vision_risk_level: RiskLevel | None = Field(None, description="Vision 1차 위험도")
    purpose: Purpose = Purpose.UNKNOWN
    purpose_confidence: float = Field(0.0, ge=0, le=1)


LABEL_ALIASES = {
    "NORMAL": "NORMAL", "SAFE": "NORMAL", "LOW": "NORMAL", "정상": "NORMAL", "안전": "NORMAL",
    "CAUTION": "CAUTION", "WARNING": "CAUTION", "MEDIUM": "CAUTION", "주의": "CAUTION",
    "DANGER": "DANGER", "DANGEROUS": "DANGER", "HIGH": "DANGER", "위험": "DANGER",
}


class _FeedbackBody(CamelModel):
    """Spring -> LLM 피드백 본문 (팀 통일 형식)

    { "eventId": 27, "summary": "낯선 방문자가 현관 앞에 장시간 머물렀음", "accuracyLevel": "HIGH" }
    - accuracyLevel: 사용자가 본 실제 위험도 LOW/MEDIUM/HIGH -> RAG 라벨 NORMAL/CAUTION/DANGER
    - summary: 사용자 설명 (사례 memo로 저장)
    예전 형식(userLabel, memo)과 한글(정상/주의/위험)도 받는다.
    """
    user_label: UserLabel = Field(validation_alias=AliasChoices(
        "accuracyLevel", "accuracy_level", "userLabel", "user_label", "label", "feedback", "riskLevel"))
    memo: str | None = Field(default=None, max_length=500,
                             validation_alias=AliasChoices("summary", "memo", "comment", "note", "content"))

    @field_validator("user_label", mode="before")
    @classmethod
    def _normalize_label(cls, v):
        if isinstance(v, str):
            return LABEL_ALIASES.get(v.strip().upper(), LABEL_ALIASES.get(v.strip(), v))
        return v


class FeedbackRequest(_FeedbackBody):
    """POST /api/v1/feedback (eventId 필수)"""
    event_id: int


class EventFeedbackRequest(_FeedbackBody):
    """POST /api/v1/events/{eventId}/feedback (eventId는 경로에 있으므로 생략 가능)"""
    event_id: int | None = None


class FeedbackResponse(CamelModel):
    case_id: str
    total_cases: int
    updated: bool = False   # 같은 eventId에 다시 평가가 와서 기존 사례 라벨만 바꾼 경우 true


class EventState(CamelModel):
    """디버깅용 : GET /api/v1/events/{eventId}/state"""
    event_id: int
    vision_updates: int
    audio_turns: int
    transcripts: list[str]
    vision_reasons: list[str]
    best_frame_no: int | None
    finalized: bool
    features: EventFeatures | None
