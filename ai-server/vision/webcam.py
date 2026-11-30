"""노트북 웹캠으로 Vision 인식을 바로 본다 (서버·LLM·Spring 안 거침, 저장 안 함). 창에서 q 누르면 끝.

실행: .venv\\Scripts\\python.exe webcam.py [카메라 번호=0]
"""
import sys
from datetime import datetime
from pathlib import Path

import cv2

from app import detect, draw

cap = cv2.VideoCapture(int(sys.argv[1]) if len(sys.argv) > 1 else 0, cv2.CAP_DSHOW)
if not cap.isOpened():
    sys.exit("웹캠을 못 열었음 → 다른 프로그램(줌·카메라 앱)이 쓰는지 확인, 또는 번호 1로")
while True:
    ok, frame = cap.read()
    if not ok:
        break
    objects = detect(frame)
    print(", ".join(f"{o['label']} {o['confidence']:.2f}" for o in objects) or "없음", flush=True)
    cv2.imshow("Vision webcam (q = quit, s = save)", draw(frame.copy(), objects))
    key = cv2.waitKey(1) & 0xFF
    if key == ord("s"):  # 안 잡힌 장면 저장 → 원인 확인용 (원본, 상자 없음)
        p = Path("captures") / f"webcam_{datetime.now():%H%M%S}.jpg"
        p.parent.mkdir(exist_ok=True)
        p.write_bytes(cv2.imencode(".jpg", frame)[1].tobytes())
        print("saved", p, flush=True)
    if key == ord("q"):
        break
cap.release()
cv2.destroyAllWindows()
