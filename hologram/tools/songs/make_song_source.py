"""The song as a glass clip source: v5 (with its candle flicker) cropped to the glass's 816x1088, at the glass's
24 fps, with soft black edges (a hard edge shows on the glass), and the song's own sound."""
import subprocess, sys
import numpy as np
src, dst = sys.argv[1], sys.argv[2]
W, H = 816, 1088
mask = np.load("vignette_816x1088.npy")[..., None]  # in the song's work folder (see README.md: the soft edges)
dec = subprocess.Popen(["ffmpeg", "-v", "error", "-nostdin", "-i", src, "-vf", "crop=816:1088:8:8,fps=24", "-f", "rawvideo",
                        "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{W}x{H}", "-r", "24",
                        "-i", "-", "-i", src, "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "slow", "-crf", "14",
                        "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", "-shortest", dst], stdin=subprocess.PIPE)
n = 0
while True:
    b = dec.stdout.read(W * H * 3)
    if len(b) < W * H * 3: break
    f = np.frombuffer(b, np.uint8).reshape(H, W, 3).astype(np.float32)
    enc.stdin.write((f * mask + 0.5).astype(np.uint8).tobytes()); n += 1
enc.stdin.close(); enc.wait(); dec.wait()
print("frames", n)
