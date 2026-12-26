#!/usr/bin/env python3
"""
count_birds.py - count crows, rooks and jackdaws roosting in bare trees
at night or against a grey sky.

Usage
-----
    python count_birds.py photo1.jpg photo2.jpg ...            # detector
    python count_birds.py photos/*.jpg --method classic        # no ML, fast
    python count_birds.py photos/*.jpg --method both           # compare
    python count_birds.py photos/*.jpg --out results --score 0.2

Output (in --out, default ./results)
    <name>_marked.jpg   photo with marks:
                          red box    = counted bird
                          yellow box = detector box that was rejected
                          blue dot   = classic method peak (classic/both)
    <name>_boxes.json   counted boxes in working-size pixels (for overlap.py)
    results.csv         one row per photo: count, classic count, time, GPS
    results.geojson     points for photos that have GPS (for mapping)

How it works
------------
1. Detector (main count). OWLv2, an open-vocabulary object detector, is
   run on overlapping tiles with text prompts such as "a crow". Tiling
   gives the small birds enough pixels. Duplicate boxes from overlapping
   tiles are merged (non-maximum suppression).
2. Verification (classical checks on each detector box):
     - score     : detector confidence >= --score
     - size      : box area must be near the typical box area; a large box
                   with 2+ other boxes inside is a "group" box and dropped
     - darkness  : the box must hold a solid dark core. "Dark" is measured
                   relative to the local sky (pixel / sky brightness), so
                   it works for bright and dark exposures. Thin branches
                   give no solid core and are dropped.
3. Classic method (no ML, cross-check and fallback). A morphological blob
   filter: opening with a round kernel keeps dark shapes at least one bird
   wide; opening with long bars at 12 angles keeps branches. Round minus
   bar = round dark things, i.e. birds. The bird size is found
   automatically as the scale with the most strong responses. Peaks must
   also be very dark and have sky around them.
   This method is rough (often off by +-50% in dense branches). Use it
   to spot gross detector errors, or when torch is not installed.

Tested on 6 phone photos of a winter roost in Warsaw (Dec 2026), against
rough hand counts: 118 vs ~125, 75 vs ~70, 70 vs ~55-70, 13 vs ~10,
2 vs ~3-5. Later photos were less kind: in one tree it boxed 16 of about 72
birds. It misses birds that overlap heavily or sit in haze near
street lamps (try --dark 0.45), and sometimes counts a dense knot of
twigs as a bird. Always look at the _marked.jpg before you trust a count.

Requirements
------------
    pip install opencv-python numpy pillow
    pip install torch transformers scipy   # for the detector (recommended)
The detector downloads ~600 MB of model weights on first use (Hugging Face
cache). It takes ~3 min per photo on a 2-core CPU, a few seconds on a GPU.
"""
import argparse
import csv
import json
import os
import sys
import time

import cv2
import numpy as np
from PIL import Image, ImageOps

try:  # optional: iPhone/Android HEIC photos
    import pillow_heif
    pillow_heif.register_heif_opener()
except ImportError:
    pass


# ======================================================================
# metadata and loading
# ======================================================================
def read_exif(path):
    """Capture time and GPS (decimal degrees), if the file has them."""
    out = {"datetime": "", "lat": "", "lon": ""}
    try:
        exif = Image.open(path).getexif()
    except Exception:
        return out
    if not exif:
        return out
    sub = exif.get_ifd(0x8769)
    out["datetime"] = str(sub.get(36867) or exif.get(306) or "")
    gps = exif.get_ifd(0x8825)
    if gps and 2 in gps and 4 in gps:
        def dec(v, ref):
            d = float(v[0]) + float(v[1]) / 60 + float(v[2]) / 3600
            return -d if ref in ("S", "W") else d
        out["lat"] = round(dec(gps[2], gps.get(1, "N")), 6)
        out["lon"] = round(dec(gps[4], gps.get(3, "E")), 6)
    return out


def load_image(path, max_side):
    """Load with EXIF rotation; shrink so the long side is <= max_side.
    A fixed working size keeps the birds at similar pixel sizes."""
    pil = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    img = cv2.cvtColor(np.array(pil), cv2.COLOR_RGB2BGR)
    h, w = img.shape[:2]
    if max(h, w) > max_side:
        s = max_side / max(h, w)
        img = cv2.resize(img, (int(w * s), int(h * s)),
                         interpolation=cv2.INTER_AREA)
    return img


# ======================================================================
# shared image measures
# ======================================================================
def disk(d):
    d = max(1, int(round(d)))
    d += (d % 2 == 0)
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d))


def darkness(img, close_px):
    """Relative darkness 0..1: 1 - pixel / local sky brightness.
    The local sky is found with a closing, which removes dark objects
    smaller than close_px. Max of B,G,R is used because birds are dark in
    every channel while lit branches are brighter in red."""
    v = img.max(axis=2).astype(np.float32)
    bg = cv2.morphologyEx(v, cv2.MORPH_CLOSE, disk(close_px))
    bg = cv2.GaussianBlur(bg, (0, 0), close_px / 6)
    return np.clip(1 - v / np.maximum(bg, 1), 0, 1), bg


# ======================================================================
# method 1: OWLv2 detector on tiles
# ======================================================================
PROMPTS = ("a photo of a bird", "a crow", "a black bird sitting on a branch")
_MODEL = None


def _load_model(name):
    global _MODEL
    if _MODEL is None:
        import torch
        from transformers import Owlv2Processor, Owlv2ForObjectDetection
        dev = "cuda" if torch.cuda.is_available() else "cpu"
        proc = Owlv2Processor.from_pretrained(name)
        model = Owlv2ForObjectDetection.from_pretrained(name).to(dev).eval()
        _MODEL = (proc, model, dev)
    return _MODEL


def detector_boxes(img, tile=480, overlap=0.2, raw_thr=0.05,
                   model_name="google/owlv2-base-patch16-ensemble"):
    """Return Nx5 array [x0, y0, x1, y1, score]."""
    import torch
    proc, model, dev = _load_model(model_name)
    H, W = img.shape[:2]
    step = int(tile * (1 - overlap))
    boxes = []
    ys = list(range(0, max(1, H - tile), step)) + [max(0, H - tile)]
    xs = list(range(0, max(1, W - tile), step)) + [max(0, W - tile)]
    for y in sorted(set(ys)):
        for x in sorted(set(xs)):
            crop = img[y:y + tile, x:x + tile]
            pil = Image.fromarray(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB))
            inp = proc(text=[list(PROMPTS)], images=pil,
                       return_tensors="pt").to(dev)
            with torch.no_grad():
                out = model(**inp)
            side = max(crop.shape[:2])  # OWLv2 pads to a square
            res = proc.post_process_grounded_object_detection(
                out, threshold=raw_thr,
                target_sizes=torch.tensor([[side, side]]))[0]
            for b, s in zip(res["boxes"].cpu().numpy(),
                            res["scores"].cpu().numpy()):
                boxes.append([b[0] + x, b[1] + y, b[2] + x, b[3] + y, s])
    if not boxes:
        return np.zeros((0, 5), np.float32)
    B = np.array(boxes, np.float32)
    B[:, [0, 2]] = B[:, [0, 2]].clip(0, W)
    B[:, [1, 3]] = B[:, [1, 3]].clip(0, H)
    keep = cv2.dnn.NMSBoxes(
        [[int(a), int(b), int(c - a), int(d - b)] for a, b, c, d, _ in B],
        B[:, 4].tolist(), 0.0, 0.3)
    return B[np.array(keep).flatten()] if len(keep) else B[:0]


def verify_boxes(B, D, score=0.2, dark=0.6, fill=0.2, size_lo=0.3,
                 size_hi=3.0):
    """Split detector boxes into kept and rejected (with reason)."""
    B = B[B[:, 4] >= score]
    kept, rejected = [], []
    if not len(B):
        return B, rejected
    area = (B[:, 2] - B[:, 0]) * (B[:, 3] - B[:, 1])
    ref = np.median(area[B[:, 4] >= np.median(B[:, 4])])
    cx, cy = (B[:, 0] + B[:, 2]) / 2, (B[:, 1] + B[:, 3]) / 2
    k3 = disk(3)
    for i, (x0, y0, x1, y1, s) in enumerate(B):
        if area[i] > ref * size_hi or area[i] < ref * size_lo:
            inside = ((cx > x0) & (cx < x1) & (cy > y0) & (cy < y1)).sum() - 1
            rejected.append((B[i], "group" if inside >= 2 else "size"))
            continue
        p = D[int(y0):int(y1) + 1, int(x0):int(x1) + 1]
        if p.size == 0 or np.percentile(p, 95) < dark:
            rejected.append((B[i], "light"))
            continue
        core = cv2.morphologyEx((p > dark).astype(np.uint8),
                                cv2.MORPH_OPEN, k3)
        if core.mean() < fill:
            rejected.append((B[i], "thin"))
            continue
        kept.append(i)
    return B[kept], rejected


# ======================================================================
# method 2: classic morphological blob filter
# ======================================================================
def _bar(L, w, th):
    s = int(np.ceil(L)) | 1
    k = np.zeros((s, s), np.uint8)
    c = s // 2
    dx, dy = np.cos(th) * L / 2, np.sin(th) * L / 2
    cv2.line(k, (int(round(c - dx)), int(round(c - dy))),
             (int(round(c + dx)), int(round(c + dy))), 1,
             max(1, int(round(w))))
    return k


def classic_peaks(img, work_side=1200, scales=(4, 5, 7, 9, 12, 16),
                  blob_thr=0.5, dark_thr=0.7, sky_thr=0.5, n_angles=12):
    """Return list of (x, y) in img coordinates, and the bird size used."""
    s = min(1.0, work_side / max(img.shape[:2]))
    sm = cv2.resize(img, None, fx=s, fy=s,
                    interpolation=cv2.INTER_AREA) if s < 1 else img
    D, bg = darkness(sm, 41)
    stack = {}
    for d in scales:
        round_open = cv2.morphologyEx(D, cv2.MORPH_OPEN, disk(d))
        bar_open = np.zeros_like(D)
        for a in range(n_angles):
            k = _bar(3 * d, d * 0.5, np.pi * a / n_angles)
            bar_open = np.maximum(bar_open,
                                  cv2.morphologyEx(D, cv2.MORPH_OPEN, k))
        stack[d] = np.clip(round_open - bar_open, 0, 1)
    # bird size: the scale with the most strong, very dark responses
    strength = {d: ((stack[d] > 0.5) & (D > 0.85)).sum() / (np.pi * d * d / 4)
                for d in scales}
    bs = max(strength, key=strength.get)
    Bm = np.max([stack[d] for d in scales if bs / 1.5 <= d <= bs * 1.5], 0)
    peaks = (Bm >= cv2.dilate(Bm, disk(max(3, bs))) - 1e-6) & (Bm > blob_thr)
    # sky around the peak: annulus 1.5r..3r mostly light
    r = bs / 2
    R = int(np.ceil(3 * r))
    yy, xx = np.mgrid[-R:R + 1, -R:R + 1]
    dd = np.sqrt(yy ** 2 + xx ** 2)
    ring = ((dd >= 1.5 * r) & (dd <= 3 * r)).astype(np.float32)
    ring /= ring.sum()
    sky = cv2.filter2D((D < 0.35).astype(np.float32), -1, ring)
    ok = peaks & (D > dark_thr) & (sky > sky_thr) & (bg > 25)
    ys, xs = np.nonzero(ok)
    return [(x / s, y / s) for x, y in zip(xs, ys)], bs / s


# ======================================================================
# output
# ======================================================================
def draw(img, kept, rejected, peaks, count, classic_n):
    out = img.copy()
    for b, _ in rejected:
        cv2.rectangle(out, (int(b[0]), int(b[1])), (int(b[2]), int(b[3])),
                      (0, 220, 255), 1)
    for b in kept:
        cv2.rectangle(out, (int(b[0]) - 2, int(b[1]) - 2),
                      (int(b[2]) + 2, int(b[3]) + 2), (0, 0, 255), 2)
    for x, y in peaks:
        cv2.circle(out, (int(x), int(y)), 3, (255, 120, 0), -1)
    txt = f"birds: {count}"
    if classic_n is not None and count != classic_n:
        txt += f"   (classic: {classic_n})"
    for col, th in (((0, 0, 0), 6), ((255, 255, 255), 2)):
        cv2.putText(out, txt, (20, 55), cv2.FONT_HERSHEY_SIMPLEX, 1.5, col, th)
    return out


def main():
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("images", nargs="+")
    ap.add_argument("--out", default="results")
    ap.add_argument("--method", choices=("detector", "classic", "both"),
                    default="detector",
                    help="detector (default), classic (no ML, rough), or "
                         "both (detector count + classic count for comparison)")
    ap.add_argument("--max-side", type=int, default=2200,
                    help="working size, long side in pixels (default 2200)")
    ap.add_argument("--tile", type=int, default=480,
                    help="detector tile size; smaller finds smaller birds")
    ap.add_argument("--score", type=float, default=0.2,
                    help="min detector score (lower = more birds and more "
                         "false hits)")
    ap.add_argument("--dark", type=float, default=0.6,
                    help="how much darker than the sky a bird must be (0-1); "
                         "lower it for birds in haze near street lamps")
    ap.add_argument("--fill", type=float, default=0.2,
                    help="min fraction of a box that must be solid dark")
    a = ap.parse_args()

    use_det = a.method in ("detector", "both")
    if use_det:
        try:
            import torch, transformers  # noqa: F401
        except ImportError:
            print("torch/transformers not found, so using the classic method "
                  "only (rough). For the detector: pip install torch "
                  "transformers", file=sys.stderr)
            use_det = False

    os.makedirs(a.out, exist_ok=True)
    rows = []
    for path in a.images:
        t0 = time.time()
        img = load_image(path, a.max_side)
        meta = read_exif(path)
        peaks, _ = ([], 0)
        classic_n = None
        if a.method in ("both", "classic") or not use_det:
            peaks, _ = classic_peaks(img)
            classic_n = len(peaks)
        kept, rejected = np.zeros((0, 5)), []
        if use_det:
            D, _ = darkness(img, 61)
            B = detector_boxes(img, tile=a.tile)
            kept, rejected = verify_boxes(B, D, score=a.score, dark=a.dark,
                                          fill=a.fill)
            count = len(kept)
        else:
            count = classic_n
        name = os.path.splitext(os.path.basename(path))[0]
        cv2.imwrite(os.path.join(a.out, f"{name}_marked.jpg"),
                    draw(img, kept, rejected, peaks, count, classic_n),
                    [cv2.IMWRITE_JPEG_QUALITY, 90])
        with open(os.path.join(a.out, f"{name}_boxes.json"), "w") as f:
            json.dump({"size": [img.shape[1], img.shape[0]],
                       "boxes": [[round(float(v), 1) for v in b[:4]]
                                 for b in kept]}, f)
        row = {"file": os.path.basename(path), "count": count,
               "method": "detector" if use_det else "classic",
               "classic_count": "" if classic_n is None else classic_n,
               **meta, "seconds": round(time.time() - t0, 1)}
        rows.append(row)
        print(f"{row['file']}: {count} birds"
              + (f" (classic {classic_n})" if use_det and classic_n is not None else "")
              + (f", taken {meta['datetime']}" if meta["datetime"] else "")
              + (f", GPS {meta['lat']},{meta['lon']}" if meta["lat"] != "" else "")
              + f"  [{row['seconds']} s]", flush=True)

    with open(os.path.join(a.out, "results.csv"), "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        wr.writeheader()
        wr.writerows(rows)
    feats = [{"type": "Feature",
              "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
              "properties": {k: r[k] for k in ("file", "count", "datetime")}}
             for r in rows if r["lat"] != ""]
    if feats:
        with open(os.path.join(a.out, "results.geojson"), "w") as f:
            json.dump({"type": "FeatureCollection", "features": feats}, f,
                      indent=1)


if __name__ == "__main__":
    main()
