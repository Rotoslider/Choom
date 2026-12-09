"""Candle flicker for a rendered show: the model leaves candle flames still, so each flame and its glow is
brightened and dimmed on its own soft, irregular rhythm. Flames are found in the show's start picture
(bright, warm, small, in the lower part of the picture, away from her).
python flicker.py <start picture> <in.mp4> <out.mp4>"""
import subprocess, sys
import cv2
import numpy as np

start, src, dst = sys.argv[1:4]
img = cv2.imread(start)
H, W = img.shape[:2]
hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
h, s, v = hsv[..., 0], hsv[..., 1], hsv[..., 2]
m = ((v > 215) & (h >= 5) & (h <= 40) & (s > 40)).astype(np.uint8)
m[: int(H * 0.55)] = 0                       # wall lamps above are electric: they stay steady
n, lab, stats, cent = cv2.connectedComponentsWithStats(m)
flames = [(cent[i], stats[i]) for i in range(1, n)
          if 150 <= stats[i][4] <= 3000 and (cent[i][0] < W * 0.27 or cent[i][0] > W * 0.75)]  # not on her
print("flames:", [(int(c[0]), int(c[1])) for c, _ in flames])

cap = cv2.VideoCapture(src)
fps = cap.get(cv2.CAP_PROP_FPS)
total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
rng = np.random.default_rng(7)
masks, curves = [], []
yy, xx = np.mgrid[0:H, 0:W]
for (cx, cy), st in flames:
    r = max(st[2], st[3]) * 1.6 + 18            # the flame and its glow
    masks.append(np.clip(1 - np.hypot((xx - cx) / r, (yy - cy) / (r * 1.25)), 0, 1)[..., None] ** 1.5)
    # irregular flicker: smoothed noise at a few speeds, plus a rare deeper dip, around 1.0
    t = np.arange(total + 1)
    fast = np.convolve(rng.normal(0, 1, total + 30), np.ones(3) / 3, "same")[:total + 1]
    slow = np.convolve(rng.normal(0, 1, total + 60), np.ones(12) / 12, "same")[:total + 1]
    dips = -np.convolve((rng.random(total + 30) < 0.01) * 1.0, np.hanning(8), "same")[:total + 1]
    curves.append(1 + 0.07 * fast + 0.10 * slow * 3 + 0.25 * dips)

enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", str(fps),
                        "-i", "-", "-i", src, "-map", "0:v", "-map", "1:a?", "-c:v", "libx264", "-crf", "16", "-preset", "medium",
                        "-pix_fmt", "yuv420p", "-c:a", "copy", dst], stdin=subprocess.PIPE)
i = 0
while True:
    ok, f = cap.read()
    if not ok:
        break
    out = f.astype(np.float32)
    for mk, cv in zip(masks, curves):
        out *= 1 + mk * (np.clip(cv[i], 0.6, 1.35) - 1)
    enc.stdin.write(np.clip(out, 0, 255).astype(np.uint8).tobytes())
    i += 1
enc.stdin.close()
enc.wait()
print("frames:", i)
