"""Download a dog + monkey image dataset (with bounding boxes) and build a YOLOv8 dataset.

Source : Google Open Images V7 (bounding-box annotations for the classes "Dog" and "Monkey").
Output : dataset/images/{train,val}, dataset/labels/{train,val}, dataset/data.yaml   (0 = dog, 1 = monkey)

Usage  : python get_dataset.py                 # 600 images per class (default)
         python get_dataset.py --per-class 1000
Needs internet. The first run streams Open Images' big annotation file (~1.1 GB) once and caches
only the dog/monkey rows in dataset/_cache, so re-runs are fast.
"""
import argparse
import csv
import random
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "dataset"
CACHE = OUT / "_cache"

CLASS_CSV = "https://storage.googleapis.com/openimages/v5/class-descriptions-boxable.csv"
BOX_CSVS = {   # split name -> annotation file
    "validation": "https://storage.googleapis.com/openimages/v5/validation-annotations-bbox.csv",
    "train": "https://storage.googleapis.com/openimages/v6/oidv6-train-annotations-bbox.csv",
}
IMG_URL = "https://open-images-dataset.s3.amazonaws.com/{split}/{id}.jpg"
FALLBACK_MIDS = {"Dog": "/m/0bt9lr", "Monkey": "/m/08pbxl"}
CLASSES = ["dog", "monkey"]          # class ids 0, 1


def log(*a):
    print(*a, flush=True)


def find_mids():
    try:
        text = requests.get(CLASS_CSV, timeout=60).text
        found = {r[1]: r[0] for r in csv.reader(text.splitlines()) if len(r) == 2 and r[1] in ("Dog", "Monkey")}
        if len(found) == 2:
            return found
    except Exception as e:
        log("  (could not read class list, using built-in IDs):", e)
    return FALLBACK_MIDS


def boxes_for(split, url, mids):
    """Return rows [(image_id, class_id, xmin, xmax, ymin, ymax, is_group, is_depiction)] for our classes."""
    cache = CACHE / f"boxes_{split}.csv"
    if cache.exists():
        with open(cache, newline="") as f:
            return [tuple(r) for r in csv.reader(f)]
    log(f"Reading {split} annotations (one-time download, please wait)...")
    want = {mids["Dog"]: 0, mids["Monkey"]: 1}
    rows, got = [], 0
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        lines = (l.decode("utf-8", "ignore") for l in r.iter_lines())
        header = next(lines).split(",")
        ix = {n: header.index(n) for n in ("ImageID", "LabelName", "XMin", "XMax", "YMin", "YMax", "IsGroupOf", "IsDepiction")}
        for n, line in enumerate(lines):
            if n % 2_000_000 == 0 and n:
                log(f"   ...{n / 1e6:.0f}M rows scanned, {len(rows)} dog/monkey boxes so far")
            p = line.split(",")
            c = want.get(p[ix["LabelName"]])
            if c is not None:
                rows.append((p[ix["ImageID"]], c, p[ix["XMin"]], p[ix["XMax"]], p[ix["YMin"]], p[ix["YMax"]],
                             p[ix["IsGroupOf"]], p[ix["IsDepiction"]]))
    CACHE.mkdir(parents=True, exist_ok=True)
    with open(cache, "w", newline="") as f:
        csv.writer(f).writerows(rows)
    return rows


def pick_images(per_class, seed):
    mids = find_mids()
    log("Class IDs:", mids)
    imgs = {}                                   # (split, image_id) -> list of boxes
    for split, url in BOX_CSVS.items():
        for iid, c, x0, x1, y0, y1, grp, dep in boxes_for(split, url, mids):
            imgs.setdefault((split, iid), []).append((int(c), float(x0), float(x1), float(y0), float(y1), grp == "1", dep == "1"))
    # drop images with crowd boxes or drawings/cartoons - they give unlabeled or unrealistic animals
    imgs = {k: v for k, v in imgs.items() if not any(b[5] or b[6] for b in v)}
    rnd = random.Random(seed)
    chosen = {}
    for cid, name in enumerate(CLASSES):
        pool = [k for k, v in imgs.items() if any(b[0] == cid for b in v) and k not in chosen]
        rnd.shuffle(pool)
        log(f"  {name}: {len(pool)} usable images available, taking {min(per_class, len(pool))}")
        for k in pool[:per_class]:
            chosen[k] = imgs[k]
    return chosen


def fetch(job):
    (split, iid), dest = job
    if dest.exists() and dest.stat().st_size > 1000:
        return True
    for _ in range(3):
        try:
            r = requests.get(IMG_URL.format(split=split, id=iid), timeout=30)
            if r.status_code == 200 and len(r.content) > 1000:
                dest.write_bytes(r.content)
                return True
        except requests.RequestException:
            pass
    return False


def build(per_class=600, val_frac=0.15, seed=42):
    chosen = pick_images(per_class, seed)
    if not chosen:
        sys.exit("No images selected - check your internet connection.")
    keys = sorted(chosen)
    random.Random(seed).shuffle(keys)
    n_val = max(1, int(len(keys) * val_frac))
    split_of = {k: ("val" if i < n_val else "train") for i, k in enumerate(keys)}

    for s in ("train", "val"):
        for kind in ("images", "labels"):
            d = OUT / kind / s
            if d.exists() and kind == "labels":
                shutil.rmtree(d)
            d.mkdir(parents=True, exist_ok=True)

    log(f"Downloading {len(keys)} images (16 parallel)...")
    jobs = [(k, OUT / "images" / split_of[k] / f"{k[1]}.jpg") for k in keys]
    ok = {}
    with ThreadPoolExecutor(16) as ex:
        for n, (job, res) in enumerate(zip(jobs, ex.map(fetch, jobs)), 1):
            ok[job[0]] = res
            if n % 100 == 0 or n == len(jobs):
                log(f"   {n}/{len(jobs)}")

    counts = {"train": [0, 0], "val": [0, 0]}
    for k in keys:
        if not ok[k]:
            continue
        s = split_of[k]
        lines = []
        for cid, x0, x1, y0, y1, _, _ in chosen[k]:
            w, h = x1 - x0, y1 - y0
            if w <= 0.005 or h <= 0.005:
                continue
            lines.append(f"{cid} {(x0 + x1) / 2:.6f} {(y0 + y1) / 2:.6f} {w:.6f} {h:.6f}")
            counts[s][cid] += 1
        (OUT / "labels" / s / f"{k[1]}.txt").write_text("\n".join(lines))

    (OUT / "data.yaml").write_text(
        f"path: {OUT.as_posix()}\ntrain: images/train\nval: images/val\nnames:\n  0: dog\n  1: monkey\n")
    log("\nDataset ready ->", OUT / "data.yaml")
    for s in ("train", "val"):
        log(f"  {s}: {counts[s][0]} dog boxes, {counts[s][1]} monkey boxes")
    log("Failed downloads:", sum(1 for v in ok.values() if not v))
    log("Dataset images come from Open Images (CC BY 2.0 images / CC BY 4.0 annotations); keep the attribution if you publish.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-class", type=int, default=600, help="images to download per class")
    ap.add_argument("--val", type=float, default=0.15, help="validation fraction")
    a = ap.parse_args()
    build(a.per_class, a.val)