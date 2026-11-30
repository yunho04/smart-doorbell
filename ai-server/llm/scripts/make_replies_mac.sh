#!/usr/bin/env bash
# 응대 문장(data/reply_templates.json)을 맥 한국어 음성으로 wav 파일로 만든다. (macOS 전용)
#   ./scripts/make_replies_mac.sh            # 전체 다시 만들기
#   RATE=170 ./scripts/make_replies_mac.sh   # 말하기 속도 조절 (기본 170)
# 결과: data/replies/<코드>.wav (22kHz mono) -> 서버가 /api/v1/replies/<코드>.wav 로 Pi에 제공
# 문장을 바꾸면 이 스크립트를 다시 실행하고 git에 올리면 된다. (서버 재시작 불필요)
set -e
cd "$(dirname "$0")/.."
OUT=data/replies
mkdir -p "$OUT"
RATE=${RATE:-170}

VOICES=()
while IFS= read -r v; do VOICES+=("$v"); done < <(say -v '?' | grep ko_KR | sed -E 's/ +ko_KR.*//' \
  | awk '{p = ($0 ~ /Premium|Enhanced|프리미엄|고품질/) ? 0 : 1; print p "\t" $0}' | sort -s -k1,1 | cut -f2-)
if [ ${#VOICES[@]} -eq 0 ]; then
  echo "한국어 음성이 없어요. 시스템 설정 > 손쉬운 사용 > 읽어 주기 > 시스템 음성 > 관리에서 한국어 Yuna를 내려받으세요."
  exit 1
fi
echo "사용할 음성 후보: ${VOICES[*]}"

python3 -c 'import json; [print(k + "\t" + v) for k, v in json.load(open("data/reply_templates.json", encoding="utf-8")).items()]' |
while IFS=$'\t' read -r code text; do
  tmp="/tmp/reply_$code.aiff"; ok=0
  for v in "${VOICES[@]}"; do
    rm -f "$tmp"
    say -v "$v" -r "$RATE" -o "$tmp" "[[slnc 200]]$text[[slnc 300]]" 2>/dev/null || true
    if [ -s "$tmp" ] && [ "$(stat -f%z "$tmp")" -gt 20000 ]; then
      afconvert -f WAVE -d LEI16@22050 -c 1 "$tmp" "$OUT/$code.wav" && rm -f "$tmp"
      printf "  %-16s %4s초 %4sKB  \"%s\"\n" "$code.wav" \
        "$(afinfo "$OUT/$code.wav" | awk '/estimated duration/{printf "%.1f", $3}')" \
        "$(( $(stat -f%z "$OUT/$code.wav") / 1024 ))" "$text"
      ok=1; break
    fi
  done
  [ $ok -eq 1 ] || echo "  실패: $code"
done
echo "들어 보기: afplay $OUT/DELIVERY_01.wav"
