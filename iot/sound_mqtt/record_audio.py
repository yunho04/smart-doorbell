
import sys
import subprocess
import threading
from pathlib import Path

import paho.mqtt.client as mqtt
import requests


# 실행 인자 확인
if len(sys.argv) < 3:
    print(
        "사용법: python record_audio.py "
        "<MQTT_BROKER> <AI_UPLOAD_URL> [DEVICE_ID]"
    )
    sys.exit(1)


BROKER = sys.argv[1]
AI_UPLOAD_URL = sys.argv[2]
DEVICE_ID = int(sys.argv[3]) if len(sys.argv) > 3 else 1

EVENT_TOPIC = f"doorbell/{DEVICE_ID}/event"

# 녹음 파일 저장 폴더
RECORD_DIR = Path("recordings")
RECORD_DIR.mkdir(exist_ok=True)

# 녹음 설정
SAMPLE_RATE = 16000
CHANNELS = 1

recording_process = None
current_event_id = None
lock = threading.Lock()


def start_recording(event_id):
    global recording_process, current_event_id

    with lock:
        if recording_process is not None:
            print("이미 녹음 중입니다.")
            return

        current_event_id = event_id
        wav_path = RECORD_DIR / f"event_{event_id}.wav"

        command = [
            "arecord",
            "-q",
            "-f", "S16_LE",
            "-r", str(SAMPLE_RATE),
            "-c", str(CHANNELS),
            "-t", "wav",
            str(wav_path)
        ]

        try:
            recording_process = subprocess.Popen(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
            print(f"[녹음 시작] eventId={event_id}")
            print(f"저장 경로: {wav_path}")

        except FileNotFoundError:
            recording_process = None
            current_event_id = None
            print("arecord가 없습니다. alsa-utils를 설치해 주세요.")


def stop_recording(event_id):
    global recording_process, current_event_id

    with lock:
        if recording_process is None:
            print("현재 녹음 중이 아닙니다.")
            return

        if str(event_id) != str(current_event_id):
            print("현재 녹음 중인 이벤트와 eventId가 다릅니다.")
            return

        process = recording_process
        wav_path = RECORD_DIR / f"event_{current_event_id}.wav"

        recording_process = None
        current_event_id = None

    # 녹음 프로세스 종료
    process.terminate()

    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()

    print(f"[녹음 종료] {wav_path}")

    # 녹음 파일 업로드
    threading.Thread(
        target=upload_audio,
        args=(event_id, wav_path),
        daemon=True
    ).start()


def upload_audio(event_id, wav_path):
    if not wav_path.exists():
        print("녹음 파일이 존재하지 않습니다.")
        return

    try:
        print(f"[업로드 시작] eventId={event_id}")

        with open(wav_path, "rb") as audio_file:
            response = requests.post(
                AI_UPLOAD_URL,
                data={"eventId": str(event_id)},
                files={
                    "file": (
                        wav_path.name,
                        audio_file,
                        "audio/wav"
                    )
                },
                timeout=60
            )

        print("[업로드 결과]", response.status_code)
        print(response.text)

        response.raise_for_status()
        print("[업로드 완료]")

    except requests.RequestException as e:
        print("[업로드 실패]", e)


def on_connect(client, userdata, flags, reason_code, properties):
    if reason_code == 0:
        print("[MQTT] 브로커 연결 성공")
        client.subscribe(EVENT_TOPIC, qos=1)
        print("[MQTT] 이벤트 구독:", EVENT_TOPIC)
    else:
        print("[MQTT] 연결 실패:", reason_code)


def on_message(client, userdata, msg):
    try:
        import json

        data = json.loads(msg.payload.decode("utf-8"))

        event_id = data["eventId"]
        status = data["status"]

        print("[이벤트 수신]", data)

        if status == "CREATED":
            start_recording(event_id)

        elif status == "ENDED":
            stop_recording(event_id)

        else:
            print("알 수 없는 이벤트 상태:", status)

    except (ValueError, KeyError) as e:
        print("[메시지 형식 오류]", e)


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.on_connect = on_connect
client.on_message = on_message

try:
    client.connect(BROKER, 1883)
    print("[대기 중] 방문자 이벤트를 기다립니다.")
    client.loop_forever()

except KeyboardInterrupt:
    print("\n프로그램 종료")

finally:
    if recording_process is not None:
        recording_process.terminate()
        recording_process.wait()

    client.disconnect()
