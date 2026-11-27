"""Measure motion from the pixels, no AI: the camera (pan and zoom of the whole picture) and the ambient movement
inside a region (a pattern flowing, drift), per time step, in full-size px per second. With --vs it measures a
second video (the rebuild) over the same seconds, so the numbers sit side by side.

    .venv/bin/python rav/motion.py ORIGINAL.mp4 4.2-12.3 [--region x,y,w,h] [--vs REBUILD.mp4] [--step 0.25]

region = fractions of the frame (default: whole frame). Runs inside the engine's .venv (OpenCV)."""
import argparse
import math

import cv2
import numpy as np

W_WORK = 360  # measure on a 360 px wide copy; numbers are scaled back to full size


def frames(path, a, b):
    cap = cv2.VideoCapture(str(path))
    k = W_WORK / cap.get(cv2.CAP_PROP_FRAME_WIDTH)
    cap.set(cv2.CAP_PROP_POS_MSEC, a * 1000)
    while True:
        t = cap.get(cv2.CAP_PROP_POS_MSEC) / 1000
        ok, f = cap.read()
        if not ok or t > b:
            break
        yield t, k, cv2.cvtColor(cv2.resize(f, None, fx=k, fy=k, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)


def pair(prev, cur, box):
    """(camera dx, dy, zoom, ambient speed, ambient direction) between two frames, in work px; None on a cut."""
    if cv2.absdiff(prev, cur).mean() > 40:
        return None  # a cut
    p0 = cv2.goodFeaturesToTrack(prev, 300, 0.01, 7)
    M = None
    if p0 is not None and len(p0) >= 8:
        p1, st, _ = cv2.calcOpticalFlowPyrLK(prev, cur, p0, None)
        ok = st.ravel() == 1
        if ok.sum() >= 8:
            M, _ = cv2.estimateAffinePartial2D(p0[ok], p1[ok], method=cv2.RANSAC, ransacReprojThreshold=1.0)
    if M is None:
        M = np.array([[1, 0, 0], [0, 1, 0]], float)
    x, y, w, h = box
    flow = cv2.calcOpticalFlowFarneback(prev[y:y + h, x:x + w], cur[y:y + h, x:x + w], None, 0.5, 3, 15, 3, 5, 1.2, 0)
    gx, gy = np.meshgrid(np.arange(x, x + w), np.arange(y, y + h))
    cam_x = M[0, 0] * gx + M[0, 1] * gy + M[0, 2] - gx  # where the camera alone moves each pixel
    cam_y = M[1, 0] * gx + M[1, 1] * gy + M[1, 2] - gy
    lx, ly = flow[..., 0] - cam_x, flow[..., 1] - cam_y  # what moves on its own
    mag = np.hypot(lx, ly)
    moving = mag > 0.25
    amb = float(np.percentile(mag[moving], 75)) if moving.mean() > 0.01 else 0.0
    ang = math.degrees(math.atan2(ly[moving].mean(), lx[moving].mean())) if moving.any() else 0.0
    cx, cy = x + w / 2, y + h / 2  # camera move = how the region's centre is carried
    dx, dy = M[0, 0] * cx + M[0, 1] * cy + M[0, 2] - cx, M[1, 0] * cx + M[1, 1] * cy + M[1, 2] - cy
    return dx, dy, math.hypot(M[0, 0], M[1, 0]), amb, ang


def measure(path, a, b, region, step):
    rows, prev, pt = [], None, None
    for t, k, g in frames(path, a, b):
        H, W = g.shape
        box = (int(region[0] * W), int(region[1] * H), max(8, int(region[2] * W)), max(8, int(region[3] * H)))
        if prev is not None and t > pt:
            r = pair(prev, g, box)
            dt = t - pt
            rows.append((t, None) if r is None else (t, (r[0] / k / dt, r[1] / k / dt, (r[2] - 1) * 100 / dt, r[3] / k / dt, r[4])))
        prev, pt = g, t
    out, s = [], a  # average into steps
    while s < b - 1e-6:
        got = [v for t, v in rows if s <= t < s + step]
        vals = [v for v in got if v]
        out.append((s, None if not vals else tuple(np.median([v[i] for v in vals]) for i in range(5)), len(vals) < len(got)))
        s += step
    return out


def compass(deg):
    return ["right", "down-right", "down", "down-left", "left", "up-left", "up", "up-right"][round(deg / 45) % 8]


def summary(steps):
    cam = [(s, math.hypot(v[0], v[1]), abs(v[2])) for s, v, _ in steps if v]
    amb = [v[3] for s, v, _ in steps if v]
    moves, cur = [], None
    for s, sp, z in cam:  # a camera move = steps with pan > 40 px/s or zoom > 4 %/s
        on = sp > 40 or z > 4
        if on and cur is None:
            cur = [s, s, s, sp + z * 10]
        elif on:
            cur[1] = s
            if sp + z * 10 > cur[3]:
                cur[2], cur[3] = s, sp + z * 10
        elif cur:
            moves.append(cur); cur = None
    if cur:
        moves.append(cur)
    lines = [f"ambient movement (inside the region, camera removed): median {np.median(amb):.0f} px/s" if amb else "ambient: n/a"]
    for m0, m1, pk, _ in moves:
        frac = (pk - m0) / max(m1 - m0, 1e-6)
        feel = "fast start, long settle" if frac < 0.35 else "slow start, fast finish" if frac > 0.65 else "even / slow-in slow-out"
        lines.append(f"camera move {m0:.2f}-{m1 + 0.25:.2f}s, peak at {pk:.2f}s ({feel})")
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("range", help="seconds a-b")
    ap.add_argument("--region", default="0,0,1,1", help="x,y,w,h as fractions of the frame")
    ap.add_argument("--vs", help="a second video (the rebuild) measured over the same seconds")
    ap.add_argument("--step", type=float, default=0.25)
    o = ap.parse_args()
    a, b = (float(x) for x in o.range.split("-", 1))
    region = [float(x) for x in o.region.split(",")]
    vids = [("original", o.video)] + ([("rebuild", o.vs)] if o.vs else [])
    res = [(n, measure(p, a, b, region, o.step)) for n, p in vids]
    hdr = "  time  " + " | ".join(f"{n:>8}: pan px/s  dir         zoom %/s  ambient px/s" for n, _ in res)
    print(hdr)
    for i in range(len(res[0][1])):
        cells = []
        for _, steps in res:
            s, v, cut = steps[i] if i < len(steps) else (None, None, False)
            cells.append(f"{'cut':>44}" if v is None else
                         f"{math.hypot(v[0], v[1]):>18.0f}  {compass(math.degrees(math.atan2(v[1], v[0]))):<11} {v[2]:>8.1f}  {v[3]:>12.0f}"
                         + (" *" if cut else ""))
        print(f"{res[0][1][i][0]:6.2f}  " + " | ".join(cells))
    for n, steps in res:
        print(f"\n{n}:")
        for ln in summary(steps):
            print("  " + ln)


if __name__ == "__main__":
    main()
