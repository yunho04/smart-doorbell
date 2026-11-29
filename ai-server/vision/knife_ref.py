"""우리 칼 예시 사진 → 시각 임베딩 파일 (학습 아님, YOLOE visual prompt). app.py 가 있으면 'knife' 로 같이 찾는다.

11-25: 시연용 검은 날 부엌칼을 글 'knife' 로는 거의 못 잡아서 (웹캠 18장 중 2장) 예시 3장을 넣음 → 10장.
사진은 남기지 않고 임베딩(숫자 3x512)만 저장한다 — 사진엔 사람 얼굴이 있어서.

실행: .venv\\Scripts\\python.exe knife_ref.py <모델> <사진> x1,y1,x2,y2 [<사진> x1,y1,x2,y2 ...]
"""
import sys
from pathlib import Path

import cv2
import numpy as np
import torch
from ultralytics import YOLOE
from ultralytics.models.yolo.yoloe import YOLOEVPSegPredictor

model_name, args = sys.argv[1], sys.argv[2:]
m = YOLOE(model_name)
vpes = []
for img_path, box in zip(args[::2], args[1::2]):
    img = cv2.imdecode(np.frombuffer(Path(img_path).read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    bbox = np.array([[float(v) for v in box.split(",")]])
    m.predict(img, refer_image=img, visual_prompts={"bboxes": bbox, "cls": np.array([0])},
              predictor=YOLOEVPSegPredictor, verbose=False)
    vpes.append(m.model.pe.clone().cpu())
out = Path(__file__).with_name(f"knife_vpe_{Path(model_name).stem}.pt")
torch.save(torch.cat(vpes, 1), out)
print("saved", out, tuple(torch.cat(vpes, 1).shape))
