"""Analyze band energies of a vocal recording to guide enhancement decisions.

Usage:
    uv run --no-project --with numpy --with soundfile analyze_audio.py <input.wav>
"""

import sys

import numpy as np
import soundfile as sf

# Frequency bands (Hz): (name, low, high)
BANDS = [
    ("rumble   <80", 0, 80),
    ("low    80-250", 80, 250),
    ("mid   250-2000", 250, 2000),
    ("pres  2k-6k", 2000, 6000),
    ("air   6k-16k", 6000, 16000),
    ("uhf  16k-24k", 16000, 24000),
]


def band_db(spec_db: np.ndarray, freqs: np.ndarray, low: float, high: float) -> float:
    """Average dB across a frequency band and all time frames."""
    mask = (freqs >= low) & (freqs < high)
    if not mask.any():
        return float("-inf")
    return float(spec_db[:, mask].mean())


def analyze(path: str) -> None:
    data, sr = sf.read(path, dtype="float64")
    if data.ndim > 1:
        data = data.mean(axis=1)
    n = len(data)
    dur = n / sr

    # ---- 1. locate voice-active region via short-window RMS ----
    win = int(0.05 * sr)
    nwin = n // win
    rms = np.sqrt((data[: nwin * win].reshape(nwin, win) ** 2).mean(axis=1))
    db = 20 * np.log10(rms + 1e-12)
    active = db > db.max() - 25  # within 25 dB of loudest window
    first_active = np.argmax(active) * 0.05
    last_active = (np.where(active)[0][-1] + 1) * 0.05

    # noise reference = quietest 10% of windows
    thresh = np.quantile(db, 0.10)
    noise_windows = db <= thresh + 1.0

    print(f"sample rate: {sr} Hz, duration: {dur:.2f} s")
    print(f"voice-active span: {first_active:.2f} s .. {last_active:.2f} s")
    print(f"window dB: max {db.max():.1f}, noise-quantile(10%) {thresh:.1f}, "
          f"SNR(approx) {db.max() - thresh:.1f} dB")

    # ---- 2. spectral comparison: voice region vs noise region ----
    nfft = 4096
    hop = nfft

    def spectrogram_db(seg: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        nseg = len(seg) // hop
        frames = seg[: nseg * hop].reshape(nseg, hop) * np.hanning(hop)
        spec = np.abs(np.fft.rfft(frames, axis=1)) ** 2
        freqs = np.fft.rfftfreq(nfft, 1 / sr)
        return 10 * np.log10(spec + 1e-16), freqs

    voice_seg = data[int(first_active * sr):int(last_active * sr)]
    # quietest windows assembled as noise segment
    noise_idx = np.where(noise_windows)[0]
    noise_seg = np.concatenate(
        [data[i * win:(i + 1) * win] for i in noise_idx]) if len(noise_idx) else data[: sr]

    vs, freqs = spectrogram_db(voice_seg)
    ns, _ = spectrogram_db(noise_seg)

    print(f"\n{'band (Hz)':<14}{'voice dB':>10}{'noise dB':>10}{'delta':>8}")
    for name, lo, hi in BANDS:
        v = band_db(vs, freqs, lo, hi)
        nz = band_db(ns, freqs, lo, hi)
        print(f"{name:<14}{v:>10.1f}{nz:>10.1f}{v - nz:>8.1f}")

    # ---- 3. level stats ----
    peak = np.abs(data).max()
    print(f"\npeak: {20 * np.log10(peak + 1e-12):.2f} dBFS")
    print("NOTE: voice/noise split is approximate; delta<8-10 dB in a band means "
          "noise is clearly audible there.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(f"usage: {sys.argv[0]} <input.wav>")
    analyze(sys.argv[1])
