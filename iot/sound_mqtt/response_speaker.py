
import sys
import json
import os
import tempfile
import subprocess
import threading

import paho.mqtt.client as mqtt
from gtts import gTTS

# 실행 인자
# python response_speaker.py <MQTT_BROKER> [DEVICE_ID]

if len(sys.argv) < 2:
    print("사용법: python response_speaker.py <MQTT_BROKER> [DEVICE_ID]")
    sys.exit(1)

BROKER = sys.argv[1]
DEVICE_ID = int(sys.argv[2]) if len(sys.argv) > 2 else 1

RESPONSE_TOPIC = f"doorbell/{DEVICE_ID}/response"


def play_tts(text):
    """텍스트를 한국어 음성으로 변환하고 스피커로 재생"""

    if not text.strip():
        print("출력할 텍스트가 없습니다.")
        return

    mp3_path = None

    try:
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

        # MP3 파일을 스피커로 출력
        subprocess.run(
            ["mpg123", "-q", mp3_path],
            check=True
        )

        print("[TTS] 재생 완료")

    except Exception as e:
        print("[TTS] 오류:", e)

    finally:
        if mp3_path and os.path.exists(mp3_path):
            os.remove(mp3_path)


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
        response_text = data["responseText"]

        print(f"[LLM 응답] eventId={event_id}")
        print("[LLM 응답 내용]", response_text)

        # 음성 재생은 별도 스레드에서 실행
        threading.Thread(
            target=play_tts,
            args=(response_text,),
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

try:
    client.loop_forever()
except KeyboardInterrupt:
    print("프로그램 종료")
finally:
    client.disconnect()
