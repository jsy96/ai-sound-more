"""Note-level autotune for singing recordings using the WORLD vocoder.

Pipeline:
  1. WORLD analysis: harvest f0 + cheaptrick spectral envelope + d4c aperiodicity
  2. Note segmentation from the f0 contour (voiced runs, split on pitch jumps
     and unvoiced gaps, min note length)
  3. Per-note correction: shift each note's median pitch to the nearest
     semitone (constant frequency ratio -> vibrato depth preserved in cents,
     spectral envelope untouched -> same voice timbre)
  4. WORLD resynthesis with the corrected f0 contour

Why constant-ratio per note: scaling a whole note by one factor keeps natural
vibrato and portamento inside the note; only the note's center moves. The
spectral envelope (formants) is not modified, so the singer's timbre stays
intact -- unlike naive playback-speed pitch shift.

Usage:
    uv run --no-project --with numpy --with soundfile --with pyworld autotune_vocal.py <in.wav> <out.wav> [--min-cents N] [--strength F] [--scale "C:maj"]

Notes:
- input should be a wav (use ffmpeg to decode m4a first); output is mono 48k
- --min-cents: notes flatter than this deviation are left untouched (default 15)
- --strength: 1.0 = full snap to target, 0.5 = halve the offset (default 1.0)
- --scale: snap only to pitches within a musical scale, e.g. "C:maj", "A:min"
  (chromatic snap to any semitone when omitted)
"""

import sys

import numpy as np
import pyworld as pw
import soundfile as sf

APP_VERSION = "v1.1.261128-1"

NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

MAJOR_STEPS = [0, 2, 4, 5, 7, 9, 11]
MINOR_STEPS = [0, 2, 3, 5, 7, 8, 10]


def hz_to_midi(f: float) -> float:
    return 69.0 + 12.0 * np.log2(f / 440.0)


def midi_to_hz(m: float) -> float:
    return 440.0 * 2 ** ((m - 69.0) / 12.0)


def note_name(midi_f: float) -> str:
    m = int(round(midi_f))
    return f"{NOTE_NAMES[m % 12]}{m // 12 - 1}"


def parse_scale(spec: str) -> set[int] | None:
    """'C:maj' / 'A:min' -> set of allowed pitch classes (mod 12)."""
    if not spec:
        return None
    try:
        root, mode = spec.split(":")
        root_pc = NOTE_NAMES.index(root.upper().replace("DB", "C#").replace("EB", "D#")
                                   .replace("GB", "F#").replace("AB", "G#").replace("BB", "A#"))
    except Exception:
        sys.exit(f"bad --scale {spec!r}; use e.g. 'C:maj' or 'A:min'")
    steps = MAJOR_STEPS if mode.startswith("maj") else MINOR_STEPS
    return {(root_pc + s) % 12 for s in steps}


def snap_midi(m: float, scale: set[int] | None) -> float:
    """Nearest allowed semitone (chromatic when scale is None)."""
    if scale is None:
        return round(m)
    best, best_d = None, None
    for cand in (np.floor(m), np.ceil(m)):
        if int(cand) % 12 in scale:
            d = abs(m - cand)
            if best_d is None or d < best_d:
                best, best_d = cand, d
    return best if best is not None else round(m)


def segment_notes(f0: np.ndarray, times: np.ndarray, hop_s: float
                  ) -> list[tuple[int, int]]:
    """Group frames into notes: contiguous voiced runs, split on pitch jumps
    (>= 0.9 semitone sustained across 3+ frames) and unvoiced gaps."""
    voiced = f0 > 0
    runs: list[tuple[int, int]] = []
    start = None
    gap = 0
    for i, v in enumerate(voiced):
        if v:
            if start is None:
                start = i
            gap = 0
        elif start is not None:
            gap += 1
            if gap * hop_s >= 0.10:  # 100 ms unvoiced ends the note
                runs.append((start, i - gap + 1))
                start, gap = None, 0
    if start is not None:
        runs.append((start, len(f0)))

    # split runs on sustained pitch jumps
    min_frames = max(2, int(round(0.12 / hop_s)))  # >=120 ms notes
    notes: list[tuple[int, int]] = []
    for s, e in runs:
        seg = f0[s:e]
        midi = np.where(seg > 0, 69 + 12 * np.log2(np.where(seg > 0, seg, 1) / 440), 0)
        cut = s
        i = 1
        while i < len(seg):
            local = np.arange(max(0, i - 3), i)
            if len(local) and np.all(np.abs(midi[local] - midi[i]) >= 0.9):
                if i - (cut - s) >= min_frames:
                    notes.append((cut, s + i))
                    cut = s + i
                else:
                    i += 3  # skip past the jump; too short to split off
                    continue
            i += 1
        if e - cut >= min_frames:
            notes.append((cut, e))
    return notes


def main() -> None:
    print(f"autotune_vocal {APP_VERSION}")
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    opts = {sys.argv[i][2:]: sys.argv[i + 1]
            for i, a in enumerate(sys.argv) if a.startswith("--")}
    if len(args) != 2:
        sys.exit(__doc__)
    src, dst = args
    min_cents = float(opts.get("min-cents", 15))
    strength = float(opts.get("strength", 1.0))
    scale = parse_scale(opts.get("scale", ""))

    data, sr = sf.read(src, dtype="float64")
    if data.ndim > 1:
        data = data.mean(axis=1)  # vocal processing in mono

    frame_period = 5.0  # ms
    f0, t = pw.harvest(data, sr, frame_period=frame_period,
                       f0_floor=60.0, f0_ceil=900.0)
    sp = pw.cheaptrick(data, f0, t, sr)
    ap = pw.d4c(data, f0, t, sr)
    hop_s = frame_period / 1000.0
    print(f"WORLD analysis: {len(f0)} frames @ {frame_period}ms, "
          f"{(f0 > 0).mean() * 100:.0f}% voiced")

    f0_new = f0.copy()
    notes = segment_notes(f0, t, hop_s)
    fixed = 0
    print(f"{'span':<18}{'median':>9}{'cents off':>11}{'->':>5}{'shift':>8}")
    for s, e in notes:
        med = np.median(f0[s:e][f0[s:e] > 0])
        if med <= 0:
            continue
        m = hz_to_midi(med)
        target = snap_midi(m, scale)
        cents = (m - target) * 100
        if abs(cents) < min_cents:
            continue
        shift = -cents * strength  # cents to apply to the whole note
        f0_new[s:e] = f0[s:e] * 2 ** (shift / 1200.0)
        fixed += 1
        print(f"{t[s]:6.2f}-{t[e - 1]:6.2f}s {note_name(m):>6}({med:6.1f}Hz)"
              f"{cents:>+9.0f}c{note_name(target):>5}{shift:>+7.0f}c")
    print(f"corrected {fixed}/{len(notes)} notes "
          f"(min {min_cents:.0f}c, strength {strength}, "
          f"scale={'chromatic' if scale is None else opts.get('scale')})")

    y = pw.synthesize(f0_new, sp, ap, sr, frame_period)
    sf.write(dst, y, sr, subtype="PCM_16")
    print(f"-> {dst}")


if __name__ == "__main__":
    main()
