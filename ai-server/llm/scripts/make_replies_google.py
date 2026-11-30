"""응대 문장(data/reply_templates.json)을 Google Cloud TTS로 wav 파일로 만든다.

준비 (한 번만):
  1. https://console.cloud.google.com 에서 프로젝트 생성 (결제 계정 연결 필요, 무료 사용량 안에서 과금 거의 없음)
  2. "Cloud Text-to-Speech API" 사용 설정
  3. API 및 서비스 > 사용자 인증 정보 > API 키 만들기 (키 제한: Cloud Text-to-Speech API만)
  4. .env 에 GOOGLE_TTS_API_KEY=... 입력  (GitHub·채팅에 올리지 말 것)

실행:
  python scripts/make_replies_google.py              # 6개 전부 생성 -> data/replies/<코드>.wav
  python scripts/make_replies_google.py --list       # 사용 가능한 한국어 음성 목록
  python scripts/make_replies_google.py --voice ko-KR-Chirp3-HD-Aoede   # 음성 바꿔서 생성
  python scripts/make_replies_google.py --only DELIVERY_01              # 한 개만

서버 재시작 없이 바로 반영된다 (Pi는 다음 응대부터 새 음성을 받는다).
"""
import argparse
import base64
import json
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
API = "https://texttospeech.googleapis.com/v1"


def list_voices(key: str) -> None:
    r = httpx.get(f"{API}/voices", params={"languageCode": "ko-KR", "key": key}, timeout=15)
    r.raise_for_status()
    for v in sorted(r.json().get("voices", []), key=lambda v: v["name"]):
        print(f'{v["name"]:<32} {v["ssmlGender"]:<8} {v.get("naturalSampleRateHertz", "")}Hz')


def synthesize(key: str, text: str, voice: str, rate: float, sample_rate: int) -> bytes:
    body = {
        "input": {"text": text},
        "voice": {"languageCode": "ko-KR", "name": voice},
        "audioConfig": {"audioEncoding": "LINEAR16", "sampleRateHertz": sample_rate},
    }
    if rate != 1.0:
        body["audioConfig"]["speakingRate"] = rate
    r = httpx.post(f"{API}/text:synthesize", params={"key": key}, json=body, timeout=30)
    if r.status_code == 400 and "speakingRate" in body["audioConfig"]:
        body["audioConfig"].pop("speakingRate")   # 속도 조절을 지원하지 않는 음성이면 기본 속도로
        r = httpx.post(f"{API}/text:synthesize", params={"key": key}, json=body, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"{r.status_code} {r.text[:300]}")
    return base64.b64decode(r.json()["audioContent"])   # LINEAR16은 wav 헤더 포함


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--list", action="store_true", help="한국어 음성 목록 보기")
    p.add_argument("--voice", default=os.getenv("GOOGLE_TTS_VOICE", "ko-KR-Neural2-A"))
    p.add_argument("--rate", type=float, default=float(os.getenv("GOOGLE_TTS_RATE", "1.0")), help="말하기 속도 0.25~2.0")
    p.add_argument("--sample-rate", type=int, default=22050)
    p.add_argument("--only", help="이 코드 하나만 생성 (예: DELIVERY_01)")
    a = p.parse_args()

    key = os.getenv("GOOGLE_TTS_API_KEY", "")
    if not key:
        sys.exit("GOOGLE_TTS_API_KEY가 .env에 없어요. 파일 맨 위 준비 과정을 참고하세요.")
    if a.list:
        return list_voices(key)

    templates = json.loads((ROOT / "data/reply_templates.json").read_text(encoding="utf-8"))
    out_dir = ROOT / os.getenv("REPLY_AUDIO_DIR", "data/replies")
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"음성 {a.voice}, 속도 {a.rate}, {a.sample_rate}Hz -> {out_dir}")
    failed = 0
    for code, text in templates.items():
        if a.only and code != a.only:
            continue
        try:
            wav = synthesize(key, text, a.voice, a.rate, a.sample_rate)
        except Exception as e:  # noqa: BLE001
            print(f"  실패 {code}: {e}")
            failed += 1
            continue
        (out_dir / f"{code}.wav").write_bytes(wav)
        sec = (len(wav) - 44) / (a.sample_rate * 2)
        print(f"  {code + '.wav':<18} {sec:4.1f}초 {len(wav) // 1024:4d}KB  \"{text}\"")
    print("들어 보기(맥): afplay data/replies/DELIVERY_01.wav")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
