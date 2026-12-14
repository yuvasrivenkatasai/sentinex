"""Optional: train a dog + monkey YOLOv8 model.

1. Collect/label images (Roboflow, CVAT, LabelImg) with exactly two classes: 0 = dog, 1 = monkey
2. Export in YOLOv8 format and point DATA_YAML below at its data.yaml
3. python train_model.py   ->  copies the best weights to models/sentinex.pt
"""
import shutil
from pathlib import Path
from ultralytics import YOLO

DATA_YAML = "dataset/data.yaml"
EPOCHS, IMGSZ = 60, 640

model = YOLO("yolov8n.pt")
model.train(data=DATA_YAML, epochs=EPOCHS, imgsz=IMGSZ, project="runs", name="sentinex", exist_ok=True)
best = Path("runs/sentinex/weights/best.pt")
Path("models").mkdir(exist_ok=True)
shutil.copy(best, "models/sentinex.pt")
print("Saved models/sentinex.pt")
