"""Download the YOLOv8 weights SENTINEX needs into ./models  (run once:  python download_model.py)

 - yolov8n.pt          COCO model (knows 'dog')                       ~6 MB
 - yolov8s-worldv2.pt  YOLO-World, open vocabulary ('dog','monkey')   ~26 MB
"""
import shutil
from pathlib import Path
from ultralytics.utils.downloads import attempt_download_asset

MODELS = Path(__file__).parent / "models"
MODELS.mkdir(exist_ok=True)

for name in ("yolov8n.pt", "yolov8s-worldv2.pt"):
    target = MODELS / name
    if target.exists():
        print(f"[ok] {name} already present")
        continue
    try:
        got = Path(attempt_download_asset(name))        # downloads to cwd / weights dir
        if got.resolve() != target.resolve():
            shutil.move(str(got), target)
        print(f"[ok] downloaded {name} -> {target}")
    except Exception as e:
        print(f"[!!] could not download {name}: {e}")

print("\nFor best monkey accuracy put your own trained model at models/sentinex.pt (see train_model.py).")
