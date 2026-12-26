#!/usr/bin/env python3
"""overlap.py OUT PHOTO... - which photos show the same trees, and how many birds are there in all?

Reads OUT/<name>_boxes.json (written by count_birds.py) and prints JSON; draws OUT/overlap_<a>_<b>.jpg
for each pair that matched. Pairs are aligned with SIFT features and a homography. That fits photos taken
from about the same spot (the phone turned or zoomed). From another spot, branches at different depths shift
against each other and the pair comes out as "unknown": that does NOT mean different trees, someone must look.

Per aligned group:
  best_view  each shared area counted once, from the photo that shows most birds; the usual answer
  union      also adds birds seen in the shared area only in another photo; an upper figure
"""
import itertools, json, sys
from pathlib import Path
import cv2, numpy as np
from count_birds import load_image

MIN_INLIERS, MIN_RATIO = 30, 0.25


def features(img):
    g = cv2.createCLAHE(3.0, (8, 8)).apply(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
    return cv2.SIFT_create(6000, contrastThreshold=0.02).detectAndCompute(g, None)


def align(fa, fb, sa, sb):
    """(H mapping a to b, inliers, matches) or (None, inliers, matches)"""
    (ka, da), (kb, db) = fa, fb
    if da is None or db is None or min(len(ka), len(kb)) < 50: return None, 0, 0
    m = [p[0] for p in cv2.BFMatcher().knnMatch(da, db, k=2) if len(p) == 2 and p[0].distance < .75 * p[1].distance]
    if len(m) < MIN_INLIERS: return None, 0, len(m)
    A, B = (np.float32([k[i].pt for i in ix]) for k, ix in ((ka, [x.queryIdx for x in m]), (kb, [x.trainIdx for x in m])))
    cv2.setRNGSeed(1)
    H, mask = cv2.findHomography(A, B, cv2.RANSAC, 6.0)
    n = int(mask.sum()) if mask is not None else 0
    if H is None or n < MIN_INLIERS or n < MIN_RATIO * len(m): return None, n, len(m)
    # the mapped frame must stay a sane quadrilateral, and matches must not sit in one small patch
    w, h = sa; q = cv2.perspectiveTransform(np.float32([[[0, 0], [w, 0], [w, h], [0, h]]]), H)[0]
    scale = abs(cv2.contourArea(q)) / (w * h)
    spread = np.ptp(A[mask.ravel() == 1], axis=0)
    if not cv2.isContourConvex(q) or not .1 < scale < 10 or max(spread / np.array(sa)) < .15: return None, n, len(m)
    return H, n, len(m)


def centres(b): return np.float32([[(x0 + x1) / 2, (y0 + y1) / 2] for x0, y0, x1, y1 in b]).reshape(-1, 2)
def project(p, H): return cv2.perspectiveTransform(p[None], H)[0] if len(p) else p
def within(p, size): return ((p >= 0) & (p < np.array(size))).all(1) if len(p) else np.zeros(0, bool)


def analyse(names, sizes, boxes, Hs):
    """Hs[(i, j)] maps photo i to photo j. Returns one summary per connected group."""
    n = len(names); H = dict(Hs)
    for (i, j), h in Hs.items(): H[j, i] = np.linalg.inv(h)
    group = list(range(n))
    for i, j in Hs: a, b = group[i], group[j]; group = [a if g == b else g for g in group]
    C = [centres(b) for b in boxes]
    size = [np.median([max(x1 - x0, y1 - y0) for x0, y0, x1, y1 in b]) if b else 20 for b in boxes]
    # chain alignments inside a group, so photos that only overlap via a third one are comparable too
    for k, i, j in itertools.product(range(n), repeat=3):
        if i != j and (i, j) not in H and (i, k) in H and (k, j) in H: H[i, j] = H[k, j] @ H[i, k]
    out = []
    for g in dict.fromkeys(group):
        ids = sorted((i for i in range(n) if group[i] == g), key=lambda i: -len(boxes[i]))
        best = union = 0; seen, view = [], []
        for i in ids:
            covered = np.zeros(len(C[i]), bool); matched = np.zeros(len(C[i]), bool)
            for j in seen:
                if (i, j) not in H or not len(C[i]): continue
                p = project(C[i], H[i, j]); covered |= within(p, sizes[j])
                if len(C[j]):
                    # one-to-one: a bird in j can explain only one bird in i
                    d = np.linalg.norm(p[:, None] - C[j][None], axis=2); used = set()
                    for a, b in sorted(np.argwhere(d < 1.2 * size[j]).tolist(), key=lambda t: d[t[0], t[1]]):
                        if not matched[a] and b not in used: matched[a] = True; used.add(b)
            view.append(dict(photo=names[i], boxes=len(boxes[i]), new_area=int((~covered & ~matched).sum()),
                             only_here_in_shared_area=int((covered & ~matched).sum())))
            best += int((~covered & ~matched).sum()); union += int((~matched).sum()); seen.append(i)
        out.append(dict(photos=[names[i] for i in ids], best_view=best, union=union, views=view))
    return out


def main(out, *photos):
    out = Path(out); names = [Path(p).name for p in photos]; imgs, sizes, boxes = [], [], []
    for p in photos:
        d = json.loads((out / f"{Path(p).stem}_boxes.json").read_text())
        imgs.append(load_image(p, max(d["size"]))); sizes.append(d["size"]); boxes.append(d["boxes"])
    F = [features(i) for i in imgs]; Hs, pairs = {}, []
    for i, j in itertools.combinations(range(len(photos)), 2):
        H, n, m = align(F[i], F[j], sizes[i], sizes[j])
        pairs.append(dict(a=names[i], b=names[j], result="same place, aligned" if H is not None else "unknown, compare by eye", inliers=n, matches=m))
        if H is None: continue
        Hs[i, j] = H
        w = cv2.warpPerspective(imgs[i], H, tuple(sizes[j])); v = cv2.addWeighted(imgs[j], .5, w, .5, 0)
        for x, y in centres(boxes[j]): cv2.circle(v, (int(x), int(y)), 16, (0, 0, 255), 2)
        for x, y in project(centres(boxes[i]), H): cv2.circle(v, (int(x), int(y)), 11, (0, 255, 255), 2)
        cv2.imwrite(str(out / f"overlap_{Path(names[i]).stem}_{Path(names[j]).stem}.jpg"), v, [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(json.dumps(dict(pairs=pairs, groups=analyse(names, sizes, boxes, Hs)), indent=1))


if __name__ == "__main__":
    if len(sys.argv) < 3: sys.exit(__doc__)
    main(*sys.argv[1:])
