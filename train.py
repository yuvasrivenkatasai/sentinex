"""Train the SENTINEX dog + monkey YOLOv8 model.

    python train_model.py                 # downloads the dataset first if needed, then trains
    python train_model.py --epochs 50 --imgsz 640 --batch 16

Result: models/sentinex.pt  (app.py picks it up automatically on the next start)
Tip: on a CPU-only PC use the defaults (small & slow-but-feasible). With a GPU, or on Google Colab,
use --epochs 60 --imgsz 640 for better accuracy.
"""
import argparse
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--epochs", type=int, default=30)
    ap.add_argument("--imgsz", type=int, default=480)
    ap.add_argument("--batch", type=int, default=8)
    ap.add_argument("--per-class", type=int, default=600, help="images per class if the dataset must be downloaded")
    a = ap.parse_args()

    data_yaml = ROOT / "dataset" / "data.yaml"
    if not data_yaml.exists():
        print("Dataset not found - downloading it first (get_dataset.py)...")
        import get_dataset
        get_dataset.build(per_class=a.per_class)

    from ultralytics import YOLO
    model = YOLO(str(ROOT / "models" / "yolov8n.pt") if (ROOT / "models" / "yolov8n.pt").exists() else "yolov8n.pt")
    model.train(data=str(data_yaml), epochs=a.epochs, imgsz=a.imgsz, batch=a.batch, workers=2,
                project=str(ROOT / "runs"), name="sentinex", exist_ok=True, patience=15)
    best = ROOT / "runs" / "sentinex" / "weights" / "best.pt"
    (ROOT / "models").mkdir(exist_ok=True)
    shutil.copy(best, ROOT / "models" / "sentinex.pt")
    print("\nSaved models/sentinex.pt - restart `python app.py` to use it.")


if __name__ == "__main__":      # required on Windows (dataloader worker processes)
    main()