"""응대 문장(data/reply_templates.json)을 OpenAI TTS로 wav 파일로 만든다. (유료, 6문장 기준 수 원 이하)

준비 (한 번만):
  1. https://platform.openai.com/api-keys 에서 API 키 발급 (결제 수단·크레딧 필요)
  2. .env 에 OPENAI_API_KEY=... 입력  (GitHub·채팅에 올리지 말 것)
     ※ Groq 키(GROQ_API_KEY)와 별개. 서버 실행에는 필요 없고 음성 만들 때만 씀

실행:
  python scripts/make_replies_openai.py                       # 6개 생성 -> data/replies/<코드>.wav
  python scripts/make_replies_openai.py --voice nova          # 목소리 바꾸기
  python scripts/make_replies_openai.py --only DELIVERY_01    # 한 개만
  python scripts/make_replies_openai.py --speed 1.2           # 조금 빠르게
  python scripts/make_replies_openai.py --model tts-1-hd --speed 1.2   # 속도를 숫자로 정확히 조절

목소리: alloy, ash, ballad, coral, echo, fable, nova, onyx, sage, shimmer, verse 등
서버 재시작 없이 바로 반영된다.
"""
import argparse
import json
import os
import sys
import wave
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DEFAULT_INSTRUCTIONS = (
    "한국어 스마트 초인종 안내 음성입니다. 친절하고 차분한 표준어로, "
    "또박또박 자연스러운 속도로 말하세요."
)


def speed_hint(speed: float) -> str:
    if speed >= 1.3:
        return "평소보다 꽤 빠른 속도로, 쉬는 구간을 짧게 말하세요."
    if speed > 1.0:
        return "평소보다 조금 빠른 속도로, 문장 사이 쉬는 구간을 짧게 말하세요."
    if speed < 1.0:
        return "평소보다 천천히 말하세요."
    return ""


def wav_seconds(path: Path) -> float:
    try:
        with wave.open(str(path)) as w:
            return w.getnframes() / w.getframerate()
    except Exception:  # noqa: BLE001  (헤더 길이 정보가 없는 스트리밍 wav)
        return (path.stat().st_size - 44) / (24000 * 2)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--model", default=os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts"))
    p.add_argument("--voice", default=os.getenv("OPENAI_TTS_VOICE", "coral"))
    p.add_argument("--speed", type=float, default=float(os.getenv("OPENAI_TTS_SPEED", "1.0")), help="0.25~4.0")
    p.add_argument("--instructions", default=os.getenv("OPENAI_TTS_INSTRUCTIONS", DEFAULT_INSTRUCTIONS),
                   help="말투 지시 (gpt-4o-mini-tts 전용)")
    p.add_argument("--only", help="이 코드 하나만 생성 (예: DELIVERY_01)")
    a = p.parse_args()

    key = os.getenv("OPENAI_API_KEY", "")
    if not key:
        sys.exit("OPENAI_API_KEY가 .env에 없어요. 파일 맨 위 준비 과정을 참고하세요.")
    client = OpenAI(api_key=key, base_url="https://api.openai.com/v1", timeout=60)

    templates = json.loads((ROOT / "data/reply_templates.json").read_text(encoding="utf-8"))
    out_dir = ROOT / os.getenv("REPLY_AUDIO_DIR", "data/replies")
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"모델 {a.model}, 목소리 {a.voice}, 속도 {a.speed} -> {out_dir}")

    failed = 0
    for code, text in templates.items():
        if a.only and code != a.only:
            continue
        kwargs = dict(model=a.model, voice=a.voice, input=text, response_format="wav")
        if a.model.startswith("gpt-"):
            # gpt-4o-mini-tts는 speed 값을 무시하므로 말투 지시로 속도를 조절한다
            kwargs["instructions"] = (a.instructions + " " + speed_hint(a.speed)).strip()
        elif a.speed != 1.0:
            kwargs["speed"] = a.speed     # tts-1, tts-1-hd는 speed 값으로 정확히 조절
        path = out_dir / f"{code}.wav"
        try:
            with client.audio.speech.with_streaming_response.create(**kwargs) as r:
                r.stream_to_file(path)
        except Exception as e:  # noqa: BLE001
            print(f"  실패 {code}: {type(e).__name__}: {e}")
            failed += 1
            continue
        print(f"  {code + '.wav':<18} {wav_seconds(path):4.1f}초 {path.stat().st_size // 1024:4d}KB  \"{text}\"")
    print("들어 보기(맥): afplay data/replies/DELIVERY_01.wav")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
