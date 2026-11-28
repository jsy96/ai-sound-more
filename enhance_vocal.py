"""Vocal recording enhancement: EQ -> compression -> (reverb) -> loudness normalization.

Takes a dry phone recording of singing and produces two polished versions:
  1. *_enhanced.m4a      clean boost: EQ + compression + loudness (-15 LUFS)
  2. *_enhanced_stage.m4a same + subtle plate reverb for a stage/studio feel

Processing chain rationale (measured on 20261128_084751.m4a):
  - highpass 80 Hz        : rumble band (<80 Hz) has only ~15 dB SNR, cut it
  - low shelf -3 dB @250  : 80-250 Hz is ~17 dB hotter than mids (phone proximity
                            effect) -> reduce boominess, keep fundamentals
  - peak +3.5 dB @3.5 kHz : presence band is ~11 dB below mids -> add clarity
  - high shelf +3 dB @8k  : air band is weak -> add brightness
  - compressor 3:1        : LRA 7.8 means large loud/soft swings -> even it out
  - reverb (optional)     : dry recording has no sense of space
  - normalize to -15 LUFS : streaming standard; original is -25.8 LUFS
  - limiter -1 dBTP       : prevent clipping after normalization

Usage:
    uv run --no-project --with pedalboard --with numpy --with soundfile --with pyloudnorm enhance_vocal.py <input.(wav|flac|m4a|mp3)> <outdir>

Any input format ffmpeg can decode is accepted; non-PCM inputs (m4a/mp3) are
decoded to a temporary 48k stereo wav first. Intermediate wavs are removed
after successful m4a encoding.

Output files (named after the input's stem):
    <outdir>/<stem>_enhanced.m4a        clean: EQ + compression + loudness
    <outdir>/<stem>_enhanced_stage.m4a  same + subtle plate reverb
"""

import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from pedalboard import (
    Clipping,
    Compressor,
    HighShelfFilter,
    HighpassFilter,
    LowShelfFilter,
    PeakFilter,
    Pedalboard,
    Reverb,
)

APP_VERSION = "v1.0.261128-3"

TARGET_LUFS = -15.0
CEILING_DBTP = -1.0

# Shared "clean" chain: corrective EQ + compression
CLEAN_CHAIN = Pedalboard([
    HighpassFilter(cutoff_frequency_hz=80.0),
    LowShelfFilter(cutoff_frequency_hz=250.0, gain_db=-3.0),
    PeakFilter(cutoff_frequency_hz=3500.0, gain_db=3.5, q=1.0),
    HighShelfFilter(cutoff_frequency_hz=8000.0, gain_db=3.0),
    Compressor(threshold_db=-24.0, ratio=3.0, attack_ms=5.0, release_ms=120.0),
])

# Stage variant: same EQ/comp, then a subtle plate reverb before limiting
STAGE_WET_MIX = 0.18
STAGE_CHAIN = Pedalboard([
    HighpassFilter(cutoff_frequency_hz=80.0),
    LowShelfFilter(cutoff_frequency_hz=250.0, gain_db=-3.0),
    PeakFilter(cutoff_frequency_hz=3500.0, gain_db=3.5, q=1.0),
    HighShelfFilter(cutoff_frequency_hz=8000.0, gain_db=3.0),
    Compressor(threshold_db=-24.0, ratio=3.0, attack_ms=5.0, release_ms=120.0),
    Reverb(room_size=0.40, damping=0.60, wet_level=STAGE_WET_MIX,
           dry_level=1.0 - STAGE_WET_MIX, width=1.0),
])


def normalize_loudness(audio: np.ndarray, sr: int) -> np.ndarray:
    """Gain-adjust to TARGET_LUFS, then true-peak protect at CEILING_DBTP.

    `audio` uses pedalboard's (channels, samples) layout; pyloudnorm wants
    (samples, channels), so transpose around the meter calls.

    NOTE: pedalboard.Limiter (JUCE) applies auto makeup gain that pushes the
    output up to its threshold (~+4.5 dB here), defeating loudness targeting.
    Instead: attenuate only if peaks exceed the ceiling, then hard-clip at the
    ceiling as a final safety.
    """
    meter = pyln.Meter(sr)
    lufs = meter.integrated_loudness(audio.T)
    if np.isfinite(lufs):
        audio = pyln.normalize.loudness(audio.T, lufs, TARGET_LUFS).T
    peak_db = 20 * np.log10(np.abs(audio).max() + 1e-12)
    if peak_db > CEILING_DBTP:
        audio = audio * (10 ** ((CEILING_DBTP - peak_db) / 20))
    audio = Clipping(threshold_db=CEILING_DBTP)(audio, sr)
    return audio


def report(tag: str, audio: np.ndarray, sr: int) -> None:
    """audio is (samples, channels) here."""
    meter = pyln.Meter(sr)
    lufs = meter.integrated_loudness(audio)
    peak_db = 20 * np.log10(np.abs(audio).max() + 1e-12)
    print(f"  [{tag}] {len(audio) / sr:.2f}s  integrated {lufs:.1f} LUFS  "
          f"peak {peak_db:.1f} dBFS")


def decode_to_wav(src: str) -> str:
    """Return a path readable by soundfile; decode via ffmpeg if needed."""
    try:
        sf.info(src)
        return src
    except Exception:
        pass
    if not shutil.which("ffmpeg"):
        sys.exit(f"cannot read {src} directly and ffmpeg is not installed")
    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    tmp.close()
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-i", src, "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le",
         tmp.name],
        check=True)
    return tmp.name


def encode_m4a(wav_path: str, m4a_path: str) -> bool:
    if not shutil.which("ffmpeg"):
        print(f"  ! ffmpeg not found, keeping {wav_path}")
        return False
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
         "-i", wav_path, "-c:a", "aac", "-b:a", "256k", m4a_path],
        check=True)
    return True


def main() -> None:
    print(f"enhance_vocal {APP_VERSION}")
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    src, outdir = sys.argv[1], sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(src))[0]

    wav = decode_to_wav(src)
    audio, sr = sf.read(wav, dtype="float64", always_2d=False)
    if wav != src:
        os.unlink(wav)
    # pedalboard expects (channels, samples); mono input becomes (1, samples)
    audio = audio[np.newaxis, :] if audio.ndim == 1 else audio.T
    print(f"input: {src}  {audio.shape[1] / sr:.2f}s @ {sr} Hz")

    variants = [("enhanced", CLEAN_CHAIN), ("enhanced_stage", STAGE_CHAIN)]
    for suffix, board in variants:
        processed = board(audio, sr)
        processed = normalize_loudness(processed, sr)
        out = processed.T  # back to (samples, channels) for soundfile
        wav_path = os.path.join(outdir, f"{stem}_{suffix}.wav")
        sf.write(wav_path, out, sr, subtype="PCM_16")
        report(suffix, out, sr)
        m4a_path = os.path.join(outdir, f"{stem}_{suffix}.m4a")
        if encode_m4a(wav_path, m4a_path):
            print(f"  -> {m4a_path}")
            os.unlink(wav_path)

    print("done.")


if __name__ == "__main__":
    main()
