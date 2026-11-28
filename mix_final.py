"""Final mix: voice-converted vocal over the pre-rendered accompaniment.

Takes the seed-vc output (44.1 kHz), resamples to 48 kHz (scipy, no librosa
dependency), runs the standard enhancement chain (enhance_vocal.CLEAN_CHAIN +
loudness), and mixes it over the accompaniment rendered by
auto_accompaniment.py, mastered to -14 LUFS.

Usage:
    uv run --no-project --with numpy --with soundfile --with scipy \
        --with pedalboard --with pyloudnorm mix_final.py <converted.wav> <accompaniment.wav> <out.m4a>
"""

import os
import subprocess
import sys

import numpy as np
import soundfile as sf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from enhance_vocal import CLEAN_CHAIN, normalize_loudness, report  # noqa: E402

APP_VERSION = "v1.1.261128-2"
SR = 48000


def main() -> None:
    print(f"mix_final {APP_VERSION}")
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    src, acc_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]

    from math import gcd
    from scipy.signal import resample_poly

    def load_any(path: str, mono: bool) -> np.ndarray:
        y, sr = sf.read(path, dtype="float64", always_2d=True)
        if sr != SR:
            g = gcd(int(sr), SR)
            y = resample_poly(y, up=SR // g, down=sr // g, axis=0)
        return y.mean(axis=1) if mono else y

    v = load_any(src, mono=True)
    a = load_any(acc_path, mono=False)

    v = CLEAN_CHAIN(v[np.newaxis, :], SR)
    v = normalize_loudness(v, SR)

    import pyloudnorm as pyln
    meter = pyln.Meter(SR)
    acc = a.T  # (2, samples)
    lufs = meter.integrated_loudness(acc.T)
    if np.isfinite(lufs):
        acc = acc * 10 ** ((-21.0 - lufs) / 20)

    n = max(v.shape[1], acc.shape[1])
    v_full = np.zeros((1, n))
    v_full[0, : v.shape[1]] = v[0]
    acc_full = np.zeros((2, n))
    acc_full[:, : acc.shape[1]] = acc
    mix = v_full + acc_full

    lufs = meter.integrated_loudness(mix.T)
    if np.isfinite(lufs):
        mix = mix * 10 ** ((-14.0 - lufs) / 20)
    peak = np.abs(mix).max()
    if peak > 10 ** (-1 / 20):
        mix = mix * 10 ** (-1 / 20) / peak

    tmp_wav = out_path.replace(".m4a", ".wav")
    if not tmp_wav.endswith(".wav"):
        tmp_wav = out_path + ".wav"
    sf.write(tmp_wav, mix.T, SR, subtype="PCM_16")
    report("final mix", mix.T, SR)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-i", tmp_wav, "-c:a", "aac", "-b:a", "256k", out_path],
                   check=True)
    os.unlink(tmp_wav)
    print(f"-> {out_path}")


if __name__ == "__main__":
    main()
