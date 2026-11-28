"""Auto-accompany an improvised a-cappella vocal: no score, no tempo map.

The singer sang freely (rubato, no lyrics), so instead of forcing a beat grid
the accompaniment *follows* the sung notes:

  1. WORLD f0 analysis -> note list (start, end, median midi)
  2. Key detection: Krumhansl-Schmuckler over duration-weighted pitch classes
  3. Scale-aware autotune (reuses autotune_vocal.note logic, snapped to the
     detected key's scale instead of blind chromatic)
  4. Phrase segmentation (unvoiced gaps), then chord assignment by dynamic
     programming: duration-weighted melody-chord tone match + functional
     harmony transition priors (V->I etc.), ending on tonic
  5. Synthesis (numpy, 48 kHz):
       - warm string pad: detuned band-limited saws -> one-pole lowpass,
         triggered at each chord segment exactly when the singer sings it
       - soft bass root under each segment
       - music-box pluck on chord tones one octave under the melody,
         triggered by the singer's own onsets (this is what makes it follow
         the rubato)
  6. Vocal runs through the same enhancement chain as enhance_vocal.py, is
     loudness-balanced over the pad, and both accompaniment-only and mixed
     outputs are written.

Usage:
    uv run --no-project --with numpy --with soundfile --with scipy --with pyworld \
        --with pedalboard --with pyloudnorm auto_accompaniment.py <vocal.wav> <outdir>
"""

import os
import subprocess
import sys

import numpy as np
import pyworld as pw
import soundfile as sf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from autotune_vocal import (  # noqa: E402
    MAJOR_STEPS,
    MINOR_STEPS,
    NOTE_NAMES,
    hz_to_midi,
    midi_to_hz,
    note_name,
    segment_notes,
)
from enhance_vocal import CLEAN_CHAIN, normalize_loudness, report  # noqa: E402

APP_VERSION = "v1.1.261128-1"
SR = 48000

KS_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09,
                   2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KS_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53,
                   2.54, 4.75, 3.98, 2.69, 3.34, 3.17])

# diatonic triads per mode: name -> scale-degree offsets of chord tones
CHORDS_MAJ = {"I": [0, 4, 7], "ii": [2, 5, 9], "iii": [4, 7, 11],
              "IV": [5, 9, 0], "V": [7, 11, 2], "vi": [9, 0, 4],
              "V7": [7, 11, 2, 5]}
CHORDS_MIN = {"i": [0, 3, 7], "III": [3, 7, 10], "iv": [5, 8, 0],
              "V": [7, 11, 2], "VI": [8, 0, 3], "VII": [10, 2, 5],
              "V7": [7, 11, 2, 5]}

# functional transition preference (rough common-practice weights)
TRANS = {("V", "I"): 1.0, ("V7", "I"): 1.2, ("V", "vi"): 0.5,
         ("V7", "vi"): 0.4, ("ii", "V"): 0.9, ("ii", "V7"): 1.0,
         ("IV", "V"): 0.7, ("IV", "I"): 0.5, ("IV", "V7"): 0.7,
         ("vi", "ii"): 0.6, ("vi", "IV"): 0.5, ("iii", "vi"): 0.6,
         ("ii", "IV"): 0.2, ("I", "V"): 0.2, ("I", "IV"): 0.3,
         ("I", "vi"): 0.2, ("I", "ii"): 0.2, ("i", "V"): 0.3,
         ("i", "iv"): 0.3, ("i", "VI"): 0.2, ("iv", "V"): 0.7,
         ("VI", "VII"): 0.3, ("VII", "III"): 0.4, ("VII", "i"): 0.4,
         }


def krumhansl_key(pc_hist: np.ndarray) -> tuple[int, str]:
    scores = []
    for mode, prof in (("maj", KS_MAJ), ("min", KS_MIN)):
        p = prof / prof.sum()
        for root in range(12):
            scores.append((float(np.corrcoef(pc_hist, np.roll(p, root))[0, 1]),
                           root, mode))
    return max(scores)[1:]


def analyze_notes(y: np.ndarray) -> tuple[np.ndarray, np.ndarray, list[tuple[float, float, float]]]:
    f0, t = pw.harvest(y, SR, frame_period=5.0, f0_floor=60.0, f0_ceil=900.0)
    notes = []
    for s, e in segment_notes(f0, t, 0.005):
        seg = f0[s:e][f0[s:e] > 0]
        if len(seg) == 0:
            continue
        notes.append((t[s], t[e - 1], float(np.median(seg))))
    return f0, t, notes


def scale_autotune(y: np.ndarray, f0: np.ndarray, t: np.ndarray,
                   root: int, mode: str) -> np.ndarray:
    """Snap note centers to the detected scale; keep vibrato and timbre."""
    sp = pw.cheaptrick(y, f0, t, SR)
    ap = pw.d4c(y, f0, t, SR)
    steps = MAJOR_STEPS if mode == "maj" else MINOR_STEPS
    allowed = {(root + s) % 12 for s in steps}
    f0_new = f0.copy()
    for s, e in segment_notes(f0, t, 0.005):
        seg = f0[s:e][f0[s:e] > 0]
        if len(seg) == 0:
            continue
        m = hz_to_midi(float(np.median(seg)))
        cands = [c for c in (np.floor(m), np.ceil(m)) if int(c) % 12 in allowed]
        if not cands:
            continue
        target = min(cands, key=lambda c: abs(m - c))
        cents = (m - target) * 100
        if abs(cents) < 15:
            continue
        f0_new[s:e] = f0[s:e] * 2 ** (-cents / 1200.0)
    return pw.synthesize(f0_new, sp, ap, SR, 5.0)


def phrase_segments(notes: list[tuple[float, float, float]],
                    max_len: float = 3.5) -> list[tuple[float, float, list]]:
    """Split the note list into chord segments at rests; cap segment length."""
    segs: list[tuple[float, float, list]] = []
    cur: list[tuple[float, float, float]] = []
    for n in notes:
        if cur and n[0] - cur[-1][1] > 0.35:
            segs.append((cur[0][0], cur[-1][1], cur))
            cur = []
        cur.append(n)
    if cur:
        segs.append((cur[0][0], cur[-1][1], cur))
    # cap lengths by splitting at internal rests / biggest jump
    out = []
    for s, e, ns in segs:
        while e - s > max_len and len(ns) > 1:
            best_i, best_gap = 1, -1
            for i in range(1, len(ns)):
                gap = ns[i][0] - ns[i - 1][1]
                jump = abs(ns[i][2] - ns[i - 1][2])
                score = gap * 2 + jump * 0.02
                if score > best_gap:
                    best_i, best_gap = i, score
            out.append((s, ns[best_i - 1][1], ns[:best_i]))
            s, ns = ns[best_i][0], ns[best_i:]
        out.append((s, ns[-1][1] if ns else e, ns))
    # merge segments shorter than 0.9 s into the previous one to avoid
    # rapid chord churn on short melodic fragments
    merged: list[tuple[float, float, list]] = []
    for s, e, ns in out:
        if merged and (e - s < 0.9 or len(ns) < 2):
            ps, pe, pns = merged[-1]
            merged[-1] = (ps, max(pe, e), pns + ns)
        else:
            merged.append((s, e, ns))
    return [x for x in merged if x[2]]


def assign_chords(segs, root: int, mode: str) -> list[tuple[float, float, str]]:
    chords = CHORDS_MAJ if mode == "maj" else CHORDS_MIN
    names = list(chords)

    def match(name, ns):
        tones = {(root + iv) % 12 for iv in chords[name]}
        steps = MAJOR_STEPS if mode == "maj" else MINOR_STEPS
        scale = {(root + s) % 12 for s in steps}
        score = 0.0
        for st, en, f in ns:
            dur = max(0.05, en - st)
            pc = int(round(hz_to_midi(f))) % 12
            if pc in tones:
                score += dur * 1.0
            elif pc in scale:
                score += dur * 0.35
            else:
                score -= dur * 0.6
        return score

    n = len(segs)
    dp = np.full((n, len(names)), -1e9)
    back = np.zeros((n, len(names)), dtype=int)
    for j, nm in enumerate(names):
        dp[0, j] = match(nm, segs[0][2]) + (1.5 if nm in ("I", "i") else 0)
    for i in range(1, n):
        for j, nm in enumerate(names):
            best, bi = -1e9, 0
            for k, prev in enumerate(names):
                tr = TRANS.get((prev, nm), TRANS.get((nm, prev), 0.0))
                v = dp[i - 1, k] + tr
                if v > best:
                    best, bi = v, k
            dp[i, j] = best + match(nm, segs[i][2])
            back[i, j] = bi
    # prefer a stable ending: strong bonus for resolving the final segment
    # to the tonic (V->i/I cadence happens naturally via transition weights)
    end_bonus = 3.0 if n > 2 else 0
    j = int(np.argmax(dp[n - 1] + np.array([end_bonus if nm in ("I", "i") else 0
                                            for nm in names])))
    seq = [j]
    for i in range(n - 1, 0, -1):
        j = back[i, j]
        seq.append(j)
    seq.reverse()
    return [(segs[i][0], segs[i][1], names[seq[i]]) for i in range(n)]


# ---------------- synthesis ----------------

def additive_saw(f: float, dur: float, n_harm: int = 12,
                 detune_c: float = 0.0) -> np.ndarray:
    n = int(dur * SR)
    tvec = np.arange(n) / SR
    f = f * 2 ** (detune_c / 1200.0)
    out = np.zeros(n)
    for h in range(1, n_harm + 1):
        if f * h >= SR / 2 * 0.9:
            break
        out += np.sin(2 * np.pi * f * h * tvec + h) / h
    return out * (2 / np.pi)


def onepole_lp(x: np.ndarray, cutoff: float) -> np.ndarray:
    from scipy.signal import lfilter
    dt = 1.0 / SR
    a = dt / (dt + 1 / (2 * np.pi * cutoff))
    return lfilter([a], [1, -(1 - a)], x)


def adsr(n: int, a: float, r: float, level: float = 1.0) -> np.ndarray:
    na, nr = int(a * SR), int(r * SR)
    env = np.full(n, level)
    if na > 0:
        env[:na] *= np.linspace(0, 1, na)
    if nr > 0:
        env[-nr:] *= np.linspace(1, 0, nr)
    return env


def pluck(f: float, dur: float) -> np.ndarray:
    n = int(dur * SR)
    tvec = np.arange(n) / SR
    out = (np.sin(2 * np.pi * f * tvec)
           + 0.4 * np.sin(2 * np.pi * 2 * f * tvec + 0.5)
           + 0.2 * np.sin(2 * np.pi * 3 * f * tvec + 1.1))
    env = np.exp(-tvec / 0.45) * (1 - np.exp(-tvec / 0.002))
    return out * env


def add(buf: np.ndarray, sig: np.ndarray, start_s: float, gain: float,
        pan: float = 0.0) -> None:
    i = int(start_s * SR)
    j = min(len(buf[0]), i + len(sig))
    if j <= i:
        return
    seg = sig[: j - i] * gain
    buf[0, i:j] += seg * (1 - pan / 2)
    buf[1, i:j] += seg * (1 + pan / 2)


def render_accompaniment(chord_segs, notes, root: int, mode: str,
                         total: float) -> np.ndarray:
    chords = CHORDS_MAJ if mode == "maj" else CHORDS_MIN
    buf = np.zeros((2, int((total + 2.5) * SR)))
    # note onsets for the music-box plucks
    onsets = [(st, f) for st, en, f in notes]

    def voiced_pcs(name):
        return [(root + iv) % 12 for iv in chords[name]]

    for s, e, name in chord_segs:
        pcs = voiced_pcs(name)
        dur = max(0.6, e - s + 0.45)
        # pad: triad around C3..B3
        for k, pc in enumerate(pcs[:3]):
            f = midi_to_hz(48 + (pc - 48) % 12)
            for dt_, pan in ((-6, -0.6), (+6, 0.6)):
                sig = onepole_lp(additive_saw(f, dur, 12, dt_), 2200)
                sig *= adsr(len(sig), 0.14, 0.5, 1.0 / len(pcs[:3]))
                add(buf, sig, s, 0.16, pan)
        # bass root
        bf = midi_to_hz(36 + (pcs[0] - 0) % 12)
        if bf > midi_to_hz(45):
            bf /= 2
        bn = int(dur * SR)
        tv = np.arange(bn) / SR
        bsig = (np.sin(2 * np.pi * bf * tv)
                + 0.3 * np.sin(2 * np.pi * 2 * bf * tv)) * adsr(bn, 0.03, 0.35)
        add(buf, bsig, s, 0.22, 0.0)
        # music-box plucks on the singer's onsets inside this segment
        pcs_set = voiced_pcs(name)
        for st, f in onsets:
            if not (s - 1e-3 <= st < e):
                continue
            m = hz_to_midi(f) - 12  # one octave below the melody
            for _ in range(13):  # walk down to the nearest chord tone
                if int(round(m)) % 12 in pcs_set:
                    break
                m -= 1
            if m < 40:
                continue
            add(buf, pluck(midi_to_hz(m), 1.4), st, 0.10)
    return buf


def to_lufs(x: np.ndarray, target: float) -> np.ndarray:
    import pyloudnorm as pyln
    meter = pyln.Meter(SR)
    lufs = meter.integrated_loudness(x.T)
    if np.isfinite(lufs):
        x = x * 10 ** ((target - lufs) / 20)
    peak = np.abs(x).max()
    if peak > 10 ** (-1 / 20):
        x = x * 10 ** (-1 / 20) / peak
    return x


def main() -> None:
    print(f"auto_accompaniment {APP_VERSION}")
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    src, outdir = sys.argv[1], sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(src))[0]

    y, sr = sf.read(src, dtype="float64")
    if y.ndim > 1:
        y = y.mean(axis=1)
    assert sr == SR, f"expect {SR} Hz input, got {sr}"

    f0, t, notes = analyze_notes(y)
    # key from duration-weighted pitch-class histogram
    hist = np.zeros(12)
    for st, en, f in notes:
        hist[int(round(hz_to_midi(f))) % 12] += max(0.05, en - st)
    root, mode = krumhansl_key(hist / hist.max())
    print(f"detected key: {NOTE_NAMES[root]} {'major' if mode == 'maj' else 'minor'} "
          f"({len(notes)} notes)")

    tuned = scale_autotune(y, f0, t, root, mode)
    segs = phrase_segments(notes)
    chord_segs = assign_chords(segs, root, mode)
    prog = " ".join(f"[{s:5.2f}-{e:5.2f}]{n}" for s, e, n in chord_segs)
    print(f"harmony ({len(segs)} segments): {prog}")

    acc = render_accompaniment(chord_segs, notes, root, mode, len(y) / SR)
    acc = to_lufs(acc, -21.0)
    sf.write(os.path.join(outdir, f"{stem}_accompaniment.wav"), acc.T, SR,
             subtype="PCM_16")

    # vocal: tuned -> enhancement chain -> loudness
    v = CLEAN_CHAIN(tuned[np.newaxis, :], SR)
    v = normalize_loudness(v, SR)
    mix = (v + acc[:, : v.shape[1]])
    # master the mix to streaming loudness, then true-peak protect
    import pyloudnorm as pyln
    meter = pyln.Meter(SR)
    lufs = meter.integrated_loudness(mix.T)
    if np.isfinite(lufs):
        mix = mix * 10 ** ((-14.0 - lufs) / 20)
    peak = np.abs(mix).max()
    if peak > 10 ** (-1 / 20):
        mix = mix * 10 ** (-1 / 20) / peak
    wav_path = os.path.join(outdir, f"{stem}_with_accompaniment.wav")
    sf.write(wav_path, mix.T, SR, subtype="PCM_16")
    report("mix", mix.T, SR)
    m4a = wav_path.replace(".wav", ".m4a")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-i", wav_path, "-c:a", "aac", "-b:a", "256k", m4a],
                   check=True)
    os.unlink(wav_path)
    print(f"-> {m4a}")
    print(f"-> {outdir}/{stem}_accompaniment.wav (accompaniment only)")


if __name__ == "__main__":
    main()
