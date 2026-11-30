"""응대 음성 파일 제공 (내 서버 -> Pi B).

[Pi B -> AI]  GET /api/v1/replies              코드·문장·음성 주소 목록
[Pi B -> AI]  GET /api/v1/replies/{code}.wav   응대 음성 파일 (/audio 응답의 responseAudioUrl)
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse

from app.security import verify_device_key
from app.services.templates import TEMPLATES, reply_audio_path, reply_audio_url

router = APIRouter(prefix="/api/v1/replies", tags=["replies"], dependencies=[Depends(verify_device_key)])


@router.get("")
def list_replies(request: Request):
    base = str(request.base_url)
    return [{"code": c, "text": t, "audioUrl": reply_audio_url(c, base), "ready": reply_audio_path(c) is not None}
            for c, t in TEMPLATES.items()]


@router.get("/{code}.wav")
def get_reply_audio(code: str):
    path = reply_audio_path(code)
    if path is None:
        raise HTTPException(404, detail=f"응대 음성 없음: {code} (scripts/make_replies_mac.sh로 생성)")
    return FileResponse(path, media_type="audio/wav", filename=f"{code}.wav")
