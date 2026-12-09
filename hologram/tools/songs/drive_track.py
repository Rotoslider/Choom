"""Build the vocal track that drives her mouth (the song itself stays as it is on the video).
- keep the centre of the stereo vocals (her lead is dead centre; the backup singers are spread wide)
- mute given ranges (backup singers alone, the sax leak after her last line)
- gate faint leaks under the threshold to silence
usage: drive_track.py vocals.wav out.wav "233.65-234.85,247.0-999" """
import sys, wave, numpy as np
from scipy.signal import stft, istft
src, out, mutes = sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else ""
w = wave.open(src); sr = w.getframerate(); ch = w.getnchannels()
a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).reshape(-1, ch).astype(np.float64) / 32768
L, R = a[:, 0], a[:, 1]
f, t, SL = stft(L, sr, nperseg=2048, noverlap=1536)
_, _, SR = stft(R, sr, nperseg=2048, noverlap=1536)
sim = 2 * np.abs(SL * np.conj(SR)) / (np.abs(SL) ** 2 + np.abs(SR) ** 2 + 1e-12)   # 1 = same in both ears (centre)
bal = np.abs(np.abs(SL) - np.abs(SR)) / (np.abs(SL) + np.abs(SR) + 1e-12)           # 0 = equally loud both sides
mask = np.clip((sim - 0.75) / 0.2, 0, 1) * np.clip(1 - bal / 0.3, 0, 1)
_, mid = istft((SL + SR) / 2 * mask, sr, nperseg=2048, noverlap=1536)
mid = mid[: len(L)]
gain = np.ones(len(mid))
fade = int(0.03 * sr)
for part in filter(None, mutes.split(",")):
    s, e = (float(x) for x in part.split("-"))
    i, j = int(s * sr), min(int(e * sr), len(mid))
    gain[i:j] = 0
    gain[max(0, i - fade):i] = np.minimum(gain[max(0, i - fade):i], np.linspace(1, 0, i - max(0, i - fade)))
    if j < len(mid): gain[j:j + fade] = np.minimum(gain[j:j + fade], np.linspace(0, 1, len(gain[j:j + fade])))
# gate: 50 ms blocks quieter than -45 dBFS go silent (smoothed)
blk = int(0.05 * sr); lv = np.array([np.sqrt(np.mean(mid[i:i + blk] ** 2) + 1e-12) for i in range(0, len(mid), blk)])
g = (20 * np.log10(lv) > -45).astype(float)
g = np.convolve(g, np.ones(3) / 3, mode="same")
gain *= np.repeat(g, blk)[: len(mid)]
y = mid * gain
y = (y / max(1e-9, np.abs(y).max()) * 0.9 * 32767).astype(np.int16)
o = wave.open(out, "wb"); o.setnchannels(1); o.setsampwidth(2); o.setframerate(sr); o.writeframes(y.tobytes()); o.close()
print("wrote", out, len(y) / sr, "s")
