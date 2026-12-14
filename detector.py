"""SENTINEX detector with strict dog / monkey filtering at inference time."""
import os
import threading
from collections import deque

import cv2

import config

# ----------------------------- tunables (override with env vars if you like) ----------------------------
CONF = {"dog": float(os.getenv("SENTINEX_CONF_DOG", 0.60)),
        "monkey": float(os.getenv("SENTINEX_CONF_MONKEY", 0.65))}
MIN_BOX_FRAC = float(os.getenv("SENTINEX_MIN_BOX", 0.02))      # box area / frame area  (rejects tiny blobs)
MAX_BOX_FRAC = float(os.getenv("SENTINEX_MAX_BOX", 0.90))      # rejects near-full-frame boxes
ASPECT = (0.25, 4.0)                                            # width/height allowed range
CONFIRM_N, CONFIRM_M = 3, 5                                     # seen in 3 of the last 5 frames
IMGSZ = int(os.getenv("SENTINEX_IMGSZ", 480))
COLORS = {"dog": (0, 165, 255), "monkey": (46, 229, 157)}

COCO_DOG = 16
COCO_VETO = {0, 14, 15, 17, 18, 19, 20, 21, 22, 23, 77}
COCO_CONF = float(os.getenv("SENTINEX_COCO_CONF", 0.25))
REQUIRE_COCO_DOG = os.getenv("SENTINEX_REQUIRE_COCO_DOG", "1") == "1"
OVERLAP = 0.50


def _inside_frac(a, b):
    """Fraction of box a that lies inside box b. Boxes are (x1, y1, x2, y2)."""
    ix1, iy1, ix2, iy2 = max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])
    inter = max(0, ix2 - ix1) * max(0, iy2 - iy1)
    area = max((a[2] - a[0]) * (a[3] - a[1]), 1e-6)
    return inter / area


class Detector:
    def __init__(self):
        self.model = None
        self.coco = None
        self.mode = "not loaded"
        self.warning = None
        self.lock = threading.Lock()
        self.history = {}                       # device key -> deque of sets of species per frame

    # ------------------------------------------------------------------
    def load(self):
        from ultralytics import YOLO
        custom = config.MODELS_DIR / "sentinex.pt"
        if custom.exists():
            self.model = YOLO(str(custom))
            self.mode = "custom"
            self.warning = None
        else:
            # fallback: stock COCO model (has 'dog' but no 'monkey')
            base = config.MODELS_DIR / "yolov8n.pt"
            self.model = YOLO(str(base) if base.exists() else "yolov8n.pt")
            self.mode = "pretrained"
            self.warning = "Custom model models/sentinex.pt not found - using generic model (dogs only)."
        # A stock COCO model rejects other animals and verifies dog detections.
        try:
            base = config.MODELS_DIR / "yolov8n.pt"
            self.coco = self.model if self.mode == "pretrained" else YOLO(str(base) if base.exists() else "yolov8n.pt")
        except Exception as e:                  # offline and weights missing -> run without the verifier
            self.coco = None
            self.warning = (self.warning or "") + f" COCO verification disabled ({e})."

    # ------------------------------------------------------------------
    def _species(self, name):
        name = str(name).strip().lower().rstrip("s")
        return name if name in ("dog", "monkey") else None

    def _allowed_ids(self):
        return [i for i, name in self.model.names.items() if self._species(name)]

    def _coco_boxes(self, frame):
        if self.coco is None:
            return []
        classes = [COCO_DOG, *sorted(COCO_VETO)]
        result = self.coco.predict(frame, imgsz=IMGSZ, conf=COCO_CONF,
                                   classes=classes, verbose=False)[0]
        return [(int(box.cls[0]), float(box.conf[0]),
                 tuple(float(value) for value in box.xyxy[0].tolist()))
                for box in result.boxes]

    # ------------------------------------------------------------------
    def detect(self, frame, key="default"):
        if self.model is None:
            self.load()
        h, w = frame.shape[:2]
        annotated = frame.copy()
        with self.lock:
            ids = self._allowed_ids()
            if not ids:
                return annotated, []
            res = self.model.predict(frame, imgsz=IMGSZ, conf=min(CONF.values()),
                                     classes=ids, verbose=False)[0]
            coco = self._coco_boxes(frame) if self.mode == "custom" else []

        found = []
        for b in res.boxes:
            sp = self._species(self.model.names[int(b.cls[0])])
            conf = float(b.conf[0])
            if sp is None or conf < CONF[sp]:
                continue
            box = tuple(float(v) for v in b.xyxy[0].tolist())
            bw, bh = box[2] - box[0], box[3] - box[1]
            frac = (bw * bh) / float(w * h)
            if bh <= 0 or not (MIN_BOX_FRAC <= frac <= MAX_BOX_FRAC) or not (ASPECT[0] <= bw / bh <= ASPECT[1]):
                continue
            if self.coco is not None and self.mode == "custom":
                matching = [(class_id, score) for class_id, score, coco_box in coco
                            if _inside_frac(box, coco_box) >= OVERLAP]
                dog_score = max((score for class_id, score in matching if class_id == COCO_DOG), default=0.0)
                veto_score = max((score for class_id, score in matching if class_id in COCO_VETO), default=0.0)
                if veto_score > 0 and veto_score >= dog_score:
                    continue
                if sp == "dog" and REQUIRE_COCO_DOG and dog_score == 0:
                    continue
                if sp == "monkey" and dog_score > 0:
                    continue
            found.append({"species": sp, "conf": conf, "box": box})

        # temporal confirmation (per device)
        with self.lock:
            hist = self.history.setdefault(key, deque(maxlen=CONFIRM_M))
            hist.append({d["species"] for d in found})
            ok = {sp for sp in ("dog", "monkey") if sum(sp in s for s in hist) >= CONFIRM_N}
        dets = [d for d in found if d["species"] in ok]

        for d in dets:
            x1, y1, x2, y2 = (int(v) for v in d["box"])
            col = COLORS[d["species"]]
            cv2.rectangle(annotated, (x1, y1), (x2, y2), col, 2)
            cv2.putText(annotated, f"{d['species'].upper()} {d['conf'] * 100:.0f}%", (x1, max(y1 - 6, 12)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.55, col, 2)
        return annotated, dets


detector = Detector()
