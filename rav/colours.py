"""Sample the real colours of a region from the pixels, no AI: the main colours (hex, share of the region) at one
moment, brightest first, so fills, outlines and glows are copied from the frame instead of guessed by eye.

    .venv/bin/python rav/colours.py VIDEO 6.0 [--region x,y,w,h] [-k 6] [--vs REBUILD.mp4]

region = fractions of the frame (default: whole frame). Near-black background below 6% brightness is skipped."""
import argparse

import cv2
import numpy as np


def frame(path, t):
    cap = cv2.VideoCapture(str(path))
    cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
    ok, f = cap.read()
    if not ok:
        raise SystemExit(f"no frame at {t}s in {path}")
    return f


def colours(img, region, k):
    H, W = img.shape[:2]
    x, y, w, h = region
    px = img[int(y * H):int((y + h) * H), int(x * W):int((x + w) * W)].reshape(-1, 3).astype(np.float32)
    px = px[px.max(axis=1) > 15]  # skip the near-black ground
    if len(px) < k:
        return []
    _, lab, cen = cv2.kmeans(px, k, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.5), 3,
                             cv2.KMEANS_PP_CENTERS)
    share = np.bincount(lab.ravel(), minlength=k) / len(lab)
    out = [("#%02x%02x%02x" % tuple(int(v) for v in c[::-1]), s, c.mean()) for c, s in zip(cen, share)]
    return sorted(out, key=lambda r: -r[2])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("t", type=float)
    ap.add_argument("--region", default="0,0,1,1")
    ap.add_argument("-k", type=int, default=6)
    ap.add_argument("--vs", help="a second video (the rebuild) sampled at the same moment and region")
    o = ap.parse_args()
    region = [float(v) for v in o.region.split(",")]
    for name, path in [("original", o.video)] + ([("rebuild", o.vs)] if o.vs else []):
        rows = colours(frame(path, o.t), region, o.k)
        print(f"{name} @ {o.t}s: " + "  ".join(f"{hx} {s * 100:.0f}%" for hx, s, _ in rows))


if __name__ == "__main__":
    main()
