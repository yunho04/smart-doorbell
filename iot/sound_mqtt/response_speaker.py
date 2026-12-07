"""LLM 응답 재생 (Pi 2 스피커).

doorbell/{deviceId}/response 로 응답이 오면
  1) AI 서버에 responseCode 의 미리 만든 음성 파일(wav)이 있으면 내려받아 aplay 로 재생하고
  2) 파일이 없거나 받을 수 없으면 responseText 를 gTTS 로 읽어서 mpg123 으로 재생한다.

사용: python response_speaker.py <MQTT_BROKER> [DEVICE_ID] [AI_BASE_URL]
  예) python response_speaker.py <브로커IP> 1 http://<AI서버IP>:8001
  AI_BASE_URL 을 생략하면(또는 환경변수 AI_BASE_URL 이 없으면) 항상 TTS 로만 재생한다.

환경변수(선택): SPEAKER_DEVICE(기본 plughw:3,0), AI_BASE_URL
"""
import sys
import json
import os
import re
import tempfile
import subprocess
import threading

import paho.mqtt.client as mqtt
import requests

if len(sys.argv) < 2:
    print("사용법: python response_speaker.py <MQTT_BROKER> [DEVICE_ID] [AI_BASE_URL]")
    sys.exit(1)

BROKER = sys.argv[1]
DEVICE_ID = int(sys.argv[2]) if len(sys.argv) > 2 else 1
AI_BASE_URL = (
    sys.argv[3] if len(sys.argv) > 3 else os.environ.get("AI_BASE_URL", "")
).rstrip("/")

RESPONSE_TOPIC = f"doorbell/{DEVICE_ID}/response"

# 재생 장치. 기본값은 USB 헤드셋(aplay -l 의 card 번호)
SPEAKER_DEVICE = os.environ.get("SPEAKER_DEVICE", "plughw:3,0")

# responseCode 를 URL 경로에 쓰므로 안전한 문자만 허용
CODE_RE = re.compile(r"[A-Za-z0-9_]+")

# 응답이 연달아 와도 소리가 겹치지 않게 한 번에 하나씩 재생
play_lock = threading.Lock()


def fetch_reply_wav(code):
    """서버의 미리 만든 응답 음성(wav)을 내려받아 임시 파일 경로를 돌려준다. 없으면 None."""
    if not AI_BASE_URL or not code or not CODE_RE.fullmatch(str(code)):
        return None

    url = f"{AI_BASE_URL}/api/v1/replies/{code}.wav"
    try:
        r = requests.get(url, timeout=5)
    except requests.RequestException as e:
        print("[음성 파일] 요청 실패:", e)
        return None

    if r.status_code != 200:
        print(f"[음성 파일] 아직 없음 (HTTP {r.status_code}) -> TTS로 대체")
        return None
    if not r.content.startswith(b"RIFF"):
        print("[음성 파일] wav 형식이 아님 -> TTS로 대체")
        return None

    fd, path = tempfile.mkstemp(suffix=".wav")
    with os.fdopen(fd, "wb") as f:
        f.write(r.content)
    return path


def play_tts(text):
    """텍스트를 한국어 음성으로 변환하고 스피커로 재생"""

    if not text.strip():
        print("출력할 텍스트가 없습니다.")
        return

    mp3_path = None

    try:
        from gtts import gTTS

        print("[TTS] 음성 변환 시작:", text)

        # 임시 MP3 파일 생성
        with tempfile.NamedTemporaryFile(
            suffix=".mp3", delete=False
        ) as temp:
            mp3_path = temp.name

        # 한국어 텍스트를 음성으로 변환
        tts = gTTS(text=text, lang="ko")
        tts.save(mp3_path)

        print("[TTS] 음성 재생 시작")

        with play_lock:
            subprocess.run(
                ["mpg123", "-q", "-a", SPEAKER_DEVICE, mp3_path],
                check=True
            )

        print("[TTS] 재생 완료")

    except Exception as e:
        print("[TTS] 오류:", e)

    finally:
        if mp3_path and os.path.exists(mp3_path):
            os.remove(mp3_path)


def play_response(code, text):
    """서버 음성 파일을 우선 재생하고, 안 되면 TTS로 재생"""

    wav_path = None
    try:
        wav_path = fetch_reply_wav(code)
        if wav_path:
            print(f"[재생] 서버 음성 파일: {code}")
            with play_lock:
                subprocess.run(
                    ["aplay", "-q", "-D", SPEAKER_DEVICE, wav_path],
                    check=True
                )
            print("[재생 완료]")
            return
    except Exception as e:
        print("[재생 오류]", e)
    finally:
        if wav_path and os.path.exists(wav_path):
            os.remove(wav_path)

    play_tts(text)


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code == 0:
        print("MQTT 브로커 연결 성공")
        client.subscribe(RESPONSE_TOPIC, qos=1)
        print("응답 구독:", RESPONSE_TOPIC)
    else:
        print("MQTT 연결 실패:", reason_code)


def on_message(client, userdata, msg):
    try:
        data = json.loads(msg.payload.decode("utf-8"))

        event_id = data["eventId"]
        response_text = str(data["responseText"])
        response_code = data.get("responseCode")

        print(f"[LLM 응답] eventId={event_id} code={response_code}")
        print("[LLM 응답 내용]", response_text)

        # 음성 재생은 별도 스레드에서 실행
        threading.Thread(
            target=play_response,
            args=(response_code, response_text),
            daemon=True
        ).start()

    except (ValueError, KeyError, UnicodeDecodeError) as e:
        print("응답 메시지 형식 오류:", e)


client = mqtt.Client(
    mqtt.CallbackAPIVersion.VERSION2
)

client.on_connect = on_connect
client.on_message = on_message

client.connect(BROKER, 1883)

print("LLM 응답 대기 중... (Ctrl+C로 종료)")
print("구독 토픽:", RESPONSE_TOPIC)
print("서버 음성 파일:", AI_BASE_URL or "사용 안 함(TTS만)")

try:
    client.loop_forever()
except KeyboardInterrupt:
    print("프로그램 종료")
finally:
    client.disconnect()
