# 라즈베리파이 Edge 모듈 (소리 감지 · 녹음 업로드 · 응답 재생)

LLM 초인종의 Edge/IoT(Raspberry Pi) 파트 구현이다. 현재 범위는 다음과 같다.

1. 사운드 센서 소리 감지 → MQTT 발행 + HTTP 업로드 (통신 경로 검증)
2. Spring Boot에서 이벤트 발생 알림이 오면 USB 헤드셋 마이크로 5초 간격 녹음을 반복해 LLM(AI 서버)으로 업로드하고, 응답의 `isLastTurn`이 `true`가 오면 종료(`record_audio.py`). 소리 감지와는 무관하게 동작한다
3. MQTT로 응답(`responseCode`, `responseText`)이 오면 AI 서버의 미리 만든 응답 음성(wav)을 내려받아 재생하고, 파일이 없거나 받지 못하면 `responseText`를 gTTS로 읽어 재생(`response_speaker.py`)

카메라, 충격센서, 레이더, 모터(이중 잠금장치)는 구현 범위가 아니다. 소리 감지 센서는 "기준 이상의 소리가 났다"만 알려주며 사람과 다른 소리를 구분하지 않는다. 아래 값은 2026-11-25 기준 사용자 실행 결과이며, 자동화 테스트는 작성하지 않았고 모든 검증은 수동으로 했다.

## 실행 요구사항

| 구분 | 요구사항과 확인 상태 |
|---|---|
| 파이 | Raspberry Pi 4B (4GB), Raspberry Pi OS(Debian 기반), Python 3.13 (실행 출력의 경로 `python3.13` 기준). 가상환경은 `--system-site-packages`로 생성 |
| 파이 패키지 | `gpiozero`(OS 기본 제공 패키지 사용), `paho-mqtt` 2.x(`CallbackAPIVersion` 사용), `requests`, `gTTS`(wav가 없을 때의 대체용). `gpiozero`를 제외한 패키지는 가상환경에 pip로 설치 |
| 파이 시스템 도구 | `arecord`/`aplay`(ALSA, 녹음과 wav 재생), `mpg123`(TTS로 만든 mp3 재생, `sudo apt install mpg123`) |
| 오디오 장치 | USB 헤드셋(HyperX Cloud Stinger S)을 마이크와 스피커로 사용. 파이에서 ALSA card 3으로 인식됨 (번호는 연결 순서에 따라 바뀔 수 있으므로 `arecord -l`로 확인) |
| 맥북(임시 서버) | Docker Desktop, `eclipse-mosquitto` 이미지, FastAPI + uvicorn + python-multipart |
| 센서 | AO / G / + / DO 4핀 사운드 센서 모듈 (디지털 출력 DO만 사용, AO 미연결) |
| 네트워크 | 파이와 맥북이 같은 와이파이 또는 같은 아이폰 핫스팟. 맥북과 AI 서버 주소는 바뀔 때가 많으므로 코드에 쓰지 않고 실행 시 인자로 넘김 |

## 구성

| 파일 | 설명 | 상태 |
|---|---|---|
| `sound_upload.py` | 소리 감지 시 MQTT 발행 + `sample.wav` HTTP 업로드. 맥북 IP를 실행 인자로 받음 | 검증됨 |
| `record_audio.py` | 이벤트 발생 알림을 받으면 5초 간격으로 녹음해 LLM(AI 서버)으로 전송, `isLastTurn: true` 응답이 오면 종료. 서버 주소는 실행 인자 | 작성 완료 |
| `response_speaker.py` | `doorbell/{deviceId}/response` 토픽을 구독하고, `responseCode`의 응답 음성(wav)을 AI 서버에서 내려받아 `aplay`로 재생. 파일이 없으면 `responseText`를 gTTS로 변환해 `mpg123`으로 재생 | 작성 완료 |
| `tools/sound_event.py` | 센서 연결 확인용. 소리 감지 시각만 출력 | 검증됨 |
| `tools/mock_server.py` | 업로드 받는 임시 FastAPI 서버. 받은 파일을 `uploads/`에 저장. 백엔드 서버가 나오면 대체 | 검증됨 |

## 배선

파이 전원을 끈 상태에서 연결한다. BCM 번호와 물리 핀 번호를 구분한다.

| 센서 핀 | 파이 |
|---|---|
| `+` | 3.3V (물리 1) |
| `G` | GND (물리 6) |
| `DO` | GPIO17 (BCM17, 물리 11) |
| `AO` | 연결 안 함 |

센서 `+`는 5V가 아니라 3.3V에 연결한다. 점퍼선은 센서와 파이 핀이 모두 바늘형이라 암-암 케이블을 사용했다. 가변저항(파란 나사)으로 감도를 조절한다. USB 헤드셋은 파이의 USB 포트에 꽂는다.

## 통신 구성

### 현재 코드가 쓰는 임시 규약 (`sound_upload.py`)

| 방향 | 프로토콜 | 주소 | 내용 |
|---|---|---|---|
| 파이 → 브로커 | MQTT | 토픽 `sensor/sound` | 페이로드 `detected` |
| 브로커 → 파이 | MQTT | 토픽 `control` | 제어 명령 문자열 |
| 파이 → 서버 | HTTP POST | `http://<맥북IP>:8000/upload` | multipart `file` 필드, 응답 `{"filename", "size"}` |

### 백엔드(Spring Boot) API 명세 기준 목표 규격

| 방향 | 프로토콜 | 주소 | 내용 |
|---|---|---|---|
| 파이 → 브로커 | MQTT | `doorbell/{deviceId}/sensor` | 센서 감지 |
| 파이 → 브로커 | MQTT | `doorbell/{deviceId}/event` | 이벤트 |
| 파이 → 서버 | HTTP POST | `/api/v1/events/{eventId}/image` | 사진 업로드 |
| 브로커 → 파이 | MQTT | `doorbell/{deviceId}/response` | JSON `eventId`, `responseText`, `responseCode` (`response_speaker.py`가 수신해 재생) |

파이 코드는 이 규격에 맞춰 수정하고 별도 커밋으로 반영한다. 녹음 파일은 파이가 AI 서버(FastAPI)로 직접 HTTP 전송하고, 서버 주소는 자주 바뀌어 실행 인자로 넘긴다.

### 녹음 흐름 (`record_audio.py`)

1. Spring Boot에서 이벤트가 발생했다는 알림이 오면 녹음을 시작한다. 소리 센서 감지 여부와는 무관하다.
2. 5초 단위로 녹음해 LLM(AI 서버)으로 보낸다.
3. LLM 응답에 `isLastTurn: true`가 올 때까지 2번을 반복하고, 오면 녹음을 종료한다.

### 응답 재생 흐름 (`response_speaker.py`)

1. `doorbell/{deviceId}/response`로 `eventId`, `responseText`, `responseCode`가 담긴 JSON을 받는다.
2. AI 서버에서 `GET {AI서버주소}/api/v1/replies/{responseCode}.wav`로 미리 만든 응답 음성을 내려받아(타임아웃 5초) `aplay`로 재생한다.
3. 파일이 없거나(HTTP 200이 아님), wav 형식이 아니거나, 요청에 실패하거나, AI 서버 주소를 주지 않았으면 `responseText`를 gTTS로 변환해 `mpg123`으로 재생한다.
4. 응답이 연달아 와도 소리가 겹치지 않게 한 번에 하나씩 재생한다.

## 검증 결과

| 항목 | 확인 방법 | 결과 |
|---|---|---|
| 파이 SSH 접속 (집 와이파이, 학교 아이폰 핫스팟) | `ssh <사용자>@<호스트>.local` | 확인 |
| MQTT 파이 → 맥북 | `mosquitto_pub` / `mosquitto_sub` | 확인 |
| MQTT 맥북 → 파이 | `mosquitto_sub`(파이) / `mosquitto_pub`(맥북) | 확인 |
| HTTP 업로드 | `curl -F`로 텍스트 파일, 1MB 파일 | 확인 |
| 사운드 센서 DO 감지 | `tools/sound_event.py` 출력 | 확인 |
| 소리 감지 → MQTT 발행 | 맥북 구독 쪽에 `detected` 출력 | 확인 |
| 소리 감지 → MQTT + 파일 업로드 | `sound_upload.py`, 맥북 `uploads/`에 파일 생성 | 확인 |
| USB 헤드셋 마이크 녹음 | `arecord`로 5초 녹음 | 확인 |
| `record_audio.py` 5초 간격 녹음 → LLM 전송 → `isLastTurn` 종료 | AI 서버(Groq Whisper STT) 응답 확인 | 미확인 |
| `response_speaker.py` 응답 수신 → wav 재생, 없으면 TTS 대체 | `doorbell/{deviceId}/response` 발행 후 재생 | 미확인 |
| Tailscale 원격 접속 | - | 미설치 |
| 카메라 | - | 미연결 |

## 실행 방법

### 맥북 (브로커와 임시 서버)

```bash
# 브로커: 설정 파일을 만들고 컨테이너 실행 (최초 1회)
mkdir -p ~/mosq
printf "listener 1883\nallow_anonymous true\n" > ~/mosq/mosquitto.conf
docker run -d --name mosquitto -p 1883:1883 \
  -v ~/mosq/mosquitto.conf:/mosquitto/config/mosquitto.conf \
  eclipse-mosquitto

# 이후에는
docker start mosquitto

# 맥북 IP 확인
ipconfig getifaddr en0

# 임시 업로드 서버 (tools 폴더에서)
cd iot/sound_mqtt/tools
pip install fastapi uvicorn python-multipart
uvicorn mock_server:app --host 0.0.0.0 --port 8000

# 구독으로 수신 확인 (다른 터미널)
docker exec -it mosquitto mosquitto_sub -h localhost -p 1883 -d -t "sensor/sound"
```

`allow_anonymous true`는 인증 없는 테스트용 설정이다. 개발 중 같은 로컬 망에서만 사용한다.

### 파이

```bash
python3 -m venv --system-site-packages ~/venv
source ~/venv/bin/activate
pip install paho-mqtt requests gTTS
sudo apt install mpg123

# 헤드셋 인식 확인 (card 번호 확인) 및 5초 녹음 테스트
arecord -l
arecord -D plughw:3,0 -f S16_LE -r 16000 -d 5 test.wav

# 가짜 음성 파일 생성 (440Hz 사인파 2초, 실제 녹음이 아님)
python - << 'EOF'
import wave, math, struct
with wave.open("sample.wav", "w") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(16000)
    for i in range(32000):
        w.writeframes(struct.pack("<h", int(12000 * math.sin(2 * math.pi * 440 * i / 16000))))
EOF

python tools/sound_event.py                 # 센서 감지 확인
python sound_upload.py <맥북IP>             # 감지 → MQTT + 업로드
python record_audio.py <서버주소>           # 이벤트 기반 녹음 → AI 서버 업로드
python response_speaker.py <브로커IP> [DEVICE_ID] [AI서버주소]   # 응답 수신 → wav 재생(없으면 TTS)
# 예: python response_speaker.py <브로커IP> 1 http://<AI서버IP>:8001
```

`record_audio.py`의 실행 인자는 파일 상단의 사용법을 따른다. `response_speaker.py`는 `DEVICE_ID`(기본 1)와 `AI서버주소`를 생략할 수 있고, 서버 주소를 생략하면(환경변수 `AI_BASE_URL`도 없으면) 항상 TTS로만 재생한다. 재생 장치는 환경변수 `SPEAKER_DEVICE`로 바꿀 수 있다(기본 `plughw:3,0`).

정상이면 `sound_upload.py`는 파이에 `소리 감지 -> MQTT 발행`과 `업로드 결과: {...}`가 출력되고, 맥북 구독 터미널에 `detected`가 나타나며, 맥북 `uploads/`에 `<타임스탬프>_sample.wav`가 저장된다.

## 동작 상세

- 이 모듈은 소리가 감지되면 DO가 `1`에서 `0`으로 내려간다. 코드는 내려가는 순간(`when_deactivated`)을 소리 감지로 본다.
- 일정 간격으로 값을 읽는 폴링 방식(0.01초 주기)은 박수처럼 몇 ms짜리 짧은 신호를 놓쳤다. 이벤트 방식은 짧은 신호도 잡았다.
- `bounce_time`을 주면 짧은 신호가 걸러진다. 그래서 `bounce_time`은 쓰지 않고, 코드에서 마지막 발행 후 일정 시간(3초) 안의 감지는 무시한다.
- 가변저항을 감도가 너무 높은 쪽에 두면 한 번의 소리에 여러 번 감지된다. 이 경우 조용할 때 감지가 없는 위치로 반 바퀴 되돌린다.
- 맥북 IP와 AI 서버 주소는 코드에 쓰지 않고 실행 인자로 받는다.

## 한계와 다음 작업

- 센서는 소리 유무만 알려주며, 음성 내용이나 크기 수치는 알 수 없다. 크기 수치가 필요하면 AO를 ADC 칩에 연결해야 한다.
- `sound_upload.py`는 통신 경로 검증용이며 업로드 파일은 프로그램이 만든 `sample.wav`다. 실제 녹음 업로드는 이벤트 알림으로 시작하는 `record_audio.py`가 담당한다.
- `sound_upload.py`의 MQTT 토픽과 업로드 엔드포인트는 임시 규약이다. 백엔드 명세(`doorbell/{deviceId}/...`, `/api/v1/events/{eventId}/image`)에 맞춰 코드를 수정해야 한다.
- 브로커 인증은 구현하지 않았다.
- 집 밖 접속(Tailscale)은 아직 설정하지 않았다.
