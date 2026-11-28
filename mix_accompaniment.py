"""Mix an a-cappella vocal with a downloaded instrumental accompaniment.

Steps:
  1. Key detection (Krumhansl-Schmuckler over chroma) for vocal & accompaniment
  2. Global transpose of the vocal to the accompaniment's key (integer
     semitones, librosa phase-vocoder pitch shift)
  3. Timing alignment: DTW over chroma features -> fit a robust linear map
     (offset + scale) from the DTW path, so the vocal is resampled exactly once
     (no piecewise warping artifacts)
  4. Loudness balance: instrumental to -16 LUFS, vocal to --vocal-lufs
  5. Mix down + true-peak protection

Usage:
    uv run --no-project --with numpy --with soundfile --with librosa --with pyloudnorm mix_accompaniment.py \
        <vocal.wav> <instrumental.(wav|mp3|m4a)> <out.wav> [--vocal-lufs -12.5]

Requires ffmpeg on PATH for non-wav instrumental inputs.
"""

import os
import shutil
import subprocess
import sys
import tempfile

import librosa
import numpy as np
import pyloudnorm as pyln
import soundfile as sf

APP_VERSION = "v1.0.261128-1"

MAJOR_PROFILE = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09,
                          2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
MINOR_PROFILE = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53,
                          2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def decode(path: str, sr: int) -> np.ndarray:
    """Load any ffmpeg-decodable file as mono float64 at sr."""
    try:
        y, _ = librosa.load(path, sr=sr, mono=True)
        return y.astype(np.float64)
    except Exception:
        tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        tmp.close()
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                        "-i", path, "-ar", str(sr), "-ac", "1",
                        "-c:a", "pcm_s16le", tmp.name], check=True)
        y, _ = librosa.load(tmp.name, sr=sr, mono=True)
        os.unlink(tmp.name)
        return y.astype(np.float64)


def detect_key(y: np.ndarray, sr: int) -> tuple[str, str]:
    """Return (root, mode) with strongest K-S profile correlation."""
    chroma = librosa.feature.chroma_cqt(y=y, sr=sr)
    dist = chroma.sum(axis=1)
    if dist.max() > 0:
        chroma = chroma / dist.max()
    scores = []
    for mode, profile in (("maj", MAJOR_PROFILE), ("min", MINOR_PROFILE)):
        p = profile / profile.sum()
        for root in range(12):
            scores.append((float(np.corrcoef(chroma.mean(axis=1),
                                             np.roll(p, root))[0, 1]),
                           root, mode))
    _, root, mode = max(scores)
    return NOTE_NAMES[root], mode


def semitones_between(src: tuple[str, str], dst: tuple[str, str]) -> int:
    s = NOTE_NAMES.index(src[0]) + (12 if src[1] == "min" else 0)
    d = NOTE_NAMES.index(dst[0]) + (12 if dst[1] == "min" else 0)
    # fold into [-6, +5] to keep the shift small
    return (d - s + 6) % 12 - 6


def fit_alignment(vocal: np.ndarray, accomp: np.ndarray, sr: int
                  ) -> tuple[np.ndarray, float]:
    """DTW-align chroma sequences, fit a robust linear time map from the path,
    then resample the vocal onto the accompaniment timeline."""
    hop = 512
    ch_v = librosa.feature.chroma_cqt(y=vocal, sr=sr, hop_length=hop)
    ch_a = librosa.feature.chroma_cqt(y=accomp, sr=sr, hop_length=hop)
    # keep only the vocal's span that overlaps accompaniment content to avoid
    # dragging the map with leading silence
    D, wp = librosa.sequence.dtw(ch_v, ch_a, metric="cosine")
    wp = np.asarray(wp)  # (vocal_frames, accomp_frames), decreasing
    v_f, a_f = wp[:, 0].astype(float), wp[:, 1].astype(float)
    # robust linear fit accomp = k * vocal + b  (least squares)
    k, b = np.polyfit(v_f, a_f, 1)
    r = np.corrcoef(v_f, a_f)[0, 1]
    print(f"  DTW path {len(wp)} pts, linear fit slope={k:.4f} "
          f"offset={b * hop / sr:+.2f}s, r={r:.3f}")
    # resample: vocal sample i sits at accomp time (i/sr)*k + b*hop/sr
    out_len = int(len(vocal) * k)
    idx = (np.arange(out_len) / k)  # position in vocal samples (dropping b: b only shifts placement)
    stretched = np.interp(idx, np.arange(len(vocal)), vocal)
    lead = b * hop / sr  # seconds to delay (>0) or trim (<0) the vocal
    return stretched, lead, r


def to_lufs(y: np.ndarray, sr: int, target: float) -> np.ndarray:
    meter = pyln.Meter(sr)
    lufs = meter.integrated_loudness(y)
    if np.isfinite(lufs):
        y = y * 10 ** ((target - lufs) / 20)
    peak = np.abs(y).max()
    if peak > 10 ** (-1 / 20):  # keep <= -1 dBFS
        y = y * 10 ** (-1 / 20) / peak
    return y


def place(vocal: np.ndarray, lead_s: float, total: int) -> np.ndarray:
    """Place vocal at lead_s offset inside a total-length buffer."""
    out = np.zeros(total)
    start = int(round(lead_s))
    end = min(total, start + len(vocal))
    if start < 0:
        out[: end + start] = vocal[-start: -start + total]
    else:
        out[start:end] = vocal[: end - start]
    return out


def main() -> None:
    print(f"mix_accompaniment {APP_VERSION}")
    argv = sys.argv[1:]
    opts = {argv[i][2:]: argv[i + 1] for i, a in enumerate(argv) if a.startswith("--")}
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 3:
        sys.exit(__doc__)
    voc_path, acc_path, out_path = args
    vocal_lufs = float(opts.get("vocal-lufs", -12.5))
    sr = 48000

    vocal = decode(voc_path, sr)
    accomp = decode(acc_path, sr)

    kv, ka = detect_key(vocal, sr), detect_key(accomp, sr)
    print(f"vocal key ~ {kv[0]} {kv[1]}, accompaniment key ~ {ka[0]} {ka[1]}")
    shift = semitones_between(kv, ka)
    if shift:
        print(f"transposing vocal {shift:+d} semitones to match accompaniment")
        vocal = librosa.effects.pitch_shift(vocal.astype(np.float32),
                                            sr=sr, n_steps=shift).astype(np.float64)

    stretched, lead, r = fit_alignment(vocal, accomp, sr)
    total = max(len(accomp), int(lead * sr) + len(stretched))
    v = place(stretched, lead, total)
    a = place(accomp, 0.0, total)

    v = to_lufs(v, sr, vocal_lufs)
    a = to_lufs(a, sr, -16.0)
    mix = v + a
    peak = np.abs(mix).max()
    if peak > 10 ** (-1 / 20):
        mix = mix * 10 ** (-1 / 20) / peak
    sf.write(out_path, mix, sr, subtype="PCM_16")
    print(f"-> {out_path} ({total / sr:.1f}s, vocal {vocal_lufs} LUFS over "
          f"-16 LUFS accompaniment, alignment confidence r={r:.2f})")


if __name__ == "__main__":
    main()
