"""Music analysis for beat-accurate, hook-first Reels.

Primary path: librosa beat tracking at 22.05 kHz, a bass-onset downbeat estimate,
per-beat energy and a bar-aligned 8–15 s excerpt whose hook arrives early.
Fallback path (librosa missing or tracking fails): the original numpy heuristic.
All results are estimates, not labelled musical ground truth.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import subprocess

import numpy as np

from . import song_markers, song_structure, sync_v4
from .music_structure import detect_structure

MIN_REEL = 6.0   # Creative Engine V3: windows 6–9 / over 9–13 / over 13–20 s (performance.LENGTHS)
ANALYSIS_VERSION = "3.0.0"  # recorded per Reel in production_manifest.json
MAX_REEL = 30.0
TARGET_REEL = 30.0  # legacy default when no window is given (whole musical phrases)


@dataclass(frozen=True)
class AudioFeatures:
    bpm: float
    energy: float
    excerpt_start: float
    mood: str
    seconds: float
    beat_phase: float = 0.0  # seconds to first estimated beat relative to excerpt
    structure_events: tuple[float, ...] = ()  # excerpt-relative energy transition candidates
    # Beat-level timeline (excerpt-relative seconds); empty for the legacy path.
    beats: tuple[float, ...] = ()
    downbeats: tuple[float, ...] = ()
    beat_energy: tuple[float, ...] = ()  # 0..1 per beat, same length as beats
    reel_length: float = 0.0  # bar-aligned excerpt length; 0 = caller decides
    hook_at: float = 0.0  # excerpt-relative time of the strongest energy lift
    analyzer: str = "heuristic"
    kicks: tuple[float, ...] = ()  # excerpt-relative audible onsets (cut snapping)
    # Sound character of the excerpt (style choice): spectral centroid in Hz (dark/warm vs
    # bright), share of percussive energy (HPSS) and loud/quiet ratio (space, dynamics).
    timbre_hz: float = 0.0
    percussive: float = 0.0
    dynamics: float = 0.0
    # Audit 13 Dec: snare and hi-hat hits (excerpt-relative), from band onsets (percussion_hits)
    snares: tuple[float, ...] = ()
    hats: tuple[float, ...] = ()
    # Audit 16 Dec: five properties of the chosen song part (part_scores), (name, 0..1) pairs
    part_scores: tuple = ()
    # Sync V4: song events in the excerpt (song_structure.py); empty while the switch is off
    song_events: tuple = ()
    beat_correction_ms: float = 0.0  # Creative Engine V3: median shift of the beats onto the attack


def _decode(path: str, rate: int) -> np.ndarray:
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"],
        capture_output=True, check=True,
    )
    return np.frombuffer(proc.stdout, dtype="<f4").astype(np.float32)


def _mood(genre: str, energy: float, bpm: float) -> str:
    genre_lower = genre.lower()
    if any(x in genre_lower for x in ("ambient", "chill", "downtempo", "lofi")) or energy < 0.12:
        return "calm"
    if any(x in genre_lower for x in ("house", "techno", "electronic", "dance", "trance")) or bpm >= 115:
        return "nightdrive"
    return "cinematic"


def _norm(values: np.ndarray) -> np.ndarray:
    values = np.asarray(values, dtype=np.float64)
    if values.size == 0:
        return values
    lo, hi = np.percentile(values, 5), np.percentile(values, 95)
    if not math.isfinite(hi - lo) or hi - lo < 1e-9:
        return np.full(values.shape, 0.5)
    return np.clip((values - lo) / (hi - lo), 0.0, 1.0)


def choose_reel_length(bpm: float, *, target: float = TARGET_REEL, minimum: float | None = None,
                       maximum: float | None = None) -> tuple[float, int]:
    """Whole-bar (4/4) length closest to `target`, preferring whole 4-bar phrases.

    Whole phrases make the end land on the "one" of the next phrase, so when TikTok /
    Instagram repeat the video the music continues seamlessly into the start.
    Window: target −10 s … +4 s, clamped to 15–30 s (20–30 s for the default 30 s, so a
    whole 4-bar phrase always fits).
    """
    minimum = max(15.0, target - 10.0) if minimum is None else minimum
    maximum = min(MAX_REEL, target + 4.0) if maximum is None else maximum
    bar = 4 * 60.0 / max(60.0, min(200.0, bpm))
    options = [n for n in range(1, 64) if minimum - 1e-6 <= n * bar <= maximum + 1e-6]
    if not options:
        # Extremely slow tempo: one bar is longer than the window; use the window.
        return float(maximum), 0
    phrases = [n for n in options if n % 4 == 0] or [n for n in options if n % 2 == 0] or options
    bars = min(phrases, key=lambda n: (abs(n * bar - target), -n))
    return round(bars * bar, 3), bars


def grid_length(beat_times, start: float, bars: int, estimate: float, track_seconds: float) -> float:
    """Audit 16 Dec: the loop length from the DETECTED beats, not from the rounded tempo.

    An exact 120 BPM signal was tracked at 117.5 BPM: 8 bars computed from the tempo gave
    16.347 s while the real 8 bars end at 16.000 s (detected: 16.022 s) — a 347 ms jump at
    every repeat. The excerpt now ends on the detected beat `bars × 4` beats after its start;
    the tempo estimate stays the fallback when the grid runs out (end of the track)."""
    if bars <= 0 or len(beat_times) == 0:
        return estimate
    i = int(np.argmin(np.abs(np.asarray(beat_times) - start)))
    if abs(float(beat_times[i]) - start) > 0.08:
        return estimate  # the start is not on a detected beat
    j = i + 4 * bars
    if j >= len(beat_times):
        # Creative Engine V3: the grid runs out (excerpt at the end of the track): extend it
        # with the median spacing of the excerpt's OWN detected beats, not the global tempo
        own = np.diff(np.asarray(beat_times[i:], dtype=float))
        if len(own) < 8:
            return estimate
        step = float(np.median(own))
        measured = float(beat_times[-1]) - float(beat_times[i]) + (j - (len(beat_times) - 1)) * step
        if 0.9 * estimate <= measured <= 1.1 * estimate and start + measured <= track_seconds:
            return round(measured, 3)
        return estimate
    spacing = np.diff(np.asarray(beat_times[i:j + 1], dtype=float))
    step = float(np.median(spacing))
    if np.any(np.abs(spacing[-2:] - step) > 0.1 * step):
        # Creative Engine V3: the tracker squeezes the last beats of a track (80 BPM sweep:
        # 0.750 → 0.604 s); an irregular end beat is replaced by the excerpt's own grid
        measured = 4 * bars * step
    else:
        measured = float(beat_times[j]) - float(beat_times[i])
    if not (0.9 * estimate <= measured <= 1.1 * estimate) or start + measured > track_seconds:
        return estimate  # the tracker lost the grid in between
    return round(measured, 3)


def _downbeat_offset(beat_frames: np.ndarray, bass_onset: np.ndarray) -> int:
    """Pick which of the four beat phases carries the strongest low-frequency onsets."""
    if len(beat_frames) < 8:
        return 0
    idx = np.clip(beat_frames, 0, len(bass_onset) - 1)
    strength = bass_onset[idx]
    scores = [float(np.mean(strength[k::4])) for k in range(4)]
    return int(np.argmax(scores))


EXCERPTS = ("hook", "second", "start")  # owner, 28 Nov: test different parts of a song


PART_FEATURES = ("recognisable", "rhythm", "surprise", "first_second", "loop")


def beat_profile(y22: np.ndarray, sr: int, beat_frames: np.ndarray, onset_env: np.ndarray, hop: int = 512) -> dict:
    """Per-beat musical description of the whole song (beat-synchronous chroma + MFCC, onset
    strength on and between the beats) for part_scores()."""
    import librosa
    chroma = librosa.feature.chroma_stft(y=y22, sr=sr, hop_length=hop)
    mfcc = librosa.feature.mfcc(y=y22, sr=sr, hop_length=hop, n_mfcc=13)
    frames = [int(f) for f in beat_frames]
    chroma_b = librosa.util.sync(chroma, frames, aggregate=np.median)[:, 1:len(frames)]
    mfcc_b = librosa.util.sync(mfcc, frames, aggregate=np.mean)[:, 1:len(frames)]
    on = [float(onset_env[min(f, len(onset_env) - 1)]) for f in frames]
    off = [float(np.mean(onset_env[a + 1:b])) if b > a + 1 else 0.0 for a, b in zip(frames, frames[1:] + [frames[-1]])]
    return {"chroma": chroma_b.T, "mfcc": mfcc_b.T, "on": np.array(on), "off": np.array(off),
            "median_onset": float(np.median(onset_env) + 1e-6)}


def _cos(a: np.ndarray, b: np.ndarray) -> float:
    a, b = a.ravel(), b.ravel()
    return float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))


def part_scores(profile: dict, start_beat: int, length_beats: int) -> dict:
    """Audit 16 Dec: five properties of a song part (each 0..1), beyond loudness.

    recognisable — its first two bars come back elsewhere in the song (a sample or melody
                   the listener will meet again: chroma similarity ≥ 0.9 at least once);
    rhythm       — beats clearly stronger than what lies between them (groove, ghost notes);
    surprise     — a sound change inside the first four bars (MFCC novelty);
    first_second — onset strength of the first beat(s) against the song's median;
    loop         — what the part ends on resembles how it begins (end flows into start)."""
    ch, mf = profile["chroma"], profile["mfcc"]
    n = min(len(ch), len(mf))
    a, z = start_beat, min(n, start_beat + length_beats)
    if z - a < 8:
        return {k: 0.0 for k in PART_FEATURES}
    head = ch[a:a + 8]
    matches = 0
    for b in range(0, n - 8, 4):
        if abs(b - a) >= 8 and _cos(head, ch[b:b + 8]) >= 0.9:
            matches += 1
    recognisable = min(1.0, matches / 3)
    on, off = profile["on"][a:z], profile["off"][a:z]
    rhythm = float(np.clip((np.mean(on) - np.mean(off)) / (np.mean(on) + 1e-6), 0, 1))
    seg = mf[a:min(z, a + 16)]
    jumps = np.linalg.norm(np.diff(seg, axis=0), axis=1) if len(seg) > 1 else np.zeros(1)
    surprise = float(np.clip((jumps.max() / (np.median(jumps) + 1e-6) - 1) / 3, 0, 1))
    first_second = float(np.clip(np.mean(profile["on"][a:a + 2]) / (2 * profile["median_onset"]), 0, 1))
    tail = ch[max(a, z - 4):z]
    loop = float(np.clip(_cos(tail, ch[a:a + len(tail)]), 0, 1)) if len(tail) else 0.0
    return {"recognisable": round(recognisable, 3), "rhythm": round(rhythm, 3), "surprise": round(surprise, 3),
            "first_second": round(first_second, 3), "loop": round(loop, 3)}


def _hook_start(beat_times: np.ndarray, downbeat_idx: list[int], beat_energy: np.ndarray,
                length: float, track_seconds: float, *, lead_bars: int = 0,
                excerpt: str = "hook", profile: dict | None = None) -> tuple[float, float]:
    """Return (start, hook_time) in song seconds.

    The hook is the downbeat with the biggest energy lift (next 2 bars vs previous 2 bars,
    weighted by absolute loudness). The excerpt starts ON it (lead_bars=0): TikTok data of
    the first 7 Reels showed ~2.4 s average watch time regardless of length, and one bar
    of lead-in at ~100 BPM is exactly those 2.4 s (owner, 25 Nov: hook in the first second).
    """
    best = None
    ranked = []
    for pos, beat_index in enumerate(downbeat_idx):
        start_index = downbeat_idx[pos - lead_bars] if pos >= lead_bars else None
        if start_index is None:
            continue
        start = float(beat_times[start_index])
        if start + length > track_seconds - 0.25:
            break
        before = beat_energy[max(0, beat_index - 8):beat_index]
        after = beat_energy[beat_index:beat_index + 8]
        if len(before) < 4 or len(after) < 4:
            continue
        window = beat_energy[(beat_times >= start) & (beat_times < start + length)]
        lift = float(np.mean(after) - np.mean(before))
        score = 0.6 * lift + 0.4 * float(np.mean(window)) if window.size else lift
        if profile is not None:
            # audit 16 Dec: the loudest lift alone did not beat the song start on TikTok —
            # half of the score now comes from the five musical properties of the part
            parts = part_scores(profile, start_index, int(round(length / max(1e-3, float(
                np.median(np.diff(beat_times)))))))
            score = 0.5 * score + 0.5 * float(np.mean(list(parts.values())))
        ranked.append((score, start, float(beat_times[beat_index])))
        if best is None or score > best[0]:
            best = (score, start, float(beat_times[beat_index]))
    if excerpt == "second" and best is not None:
        # the strongest lift in ANOTHER part of the song (at least ¾ of a Reel away)
        other = [r for r in sorted(ranked, key=lambda r: -r[0]) if abs(r[1] - best[1]) >= 0.75 * length]
        if other:
            best = other[0]
    if best is None:
        # No lift found: loudest whole-length window starting on a downbeat.
        candidates = [float(beat_times[i]) for i in downbeat_idx
                      if beat_times[i] + length <= track_seconds - 0.25] or [0.0]
        def loudness(s):
            sel = beat_energy[(beat_times >= s) & (beat_times < s + length)]
            return float(np.mean(sel)) if sel.size else 0.0
        start = max(candidates, key=loudness)
        return start, start
    return best[1], best[2]


def _sound_character(clip: np.ndarray, sr: int) -> tuple[float, float, float]:
    """(spectral centroid Hz, percussive energy share, 90/10 % loudness ratio); zeros on failure."""
    try:
        import librosa
        if clip.size < sr:
            return 0.0, 0.0, 0.0
        centroid = float(np.mean(librosa.feature.spectral_centroid(y=clip, sr=sr)))
        harmonic, percussive = librosa.effects.hpss(clip)
        perc = float(np.sum(percussive ** 2) / (np.sum(harmonic ** 2) + np.sum(percussive ** 2) + 1e-9))
        rms = librosa.feature.rms(y=clip)[0]
        dyn = float(np.percentile(rms, 90) / (np.percentile(rms, 10) + 1e-6))
        return round(centroid, 1), round(perc, 3), round(min(dyn, 99.0), 2)
    except Exception:
        return 0.0, 0.0, 0.0


def percussion_hits(clip: np.ndarray, sr: int, hop: int = 256) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """(snare times, hi-hat times) in seconds from the start of `clip`.

    Band onset strength on the magnitude spectrogram: a snare is a hit with a strong body
    (150–400 Hz) AND a strong noise crack (2–6 kHz) and no kick (< 120 Hz) at the same time;
    a hi-hat is a hit in the top band (≥ 6 kHz) without a snare body or kick. An estimate,
    not a drum transcription: dense mixes give fewer hits, never invented ones."""
    try:
        import librosa
        if clip.size < sr // 2:
            return (), ()
        spec = np.abs(librosa.stft(clip.astype(np.float32), n_fft=1024, hop_length=hop))
        freqs = librosa.fft_frequencies(sr=sr, n_fft=1024)

        def env(lo: float, hi: float) -> np.ndarray:
            band = spec[(freqs >= lo) & (freqs < hi)]
            if band.size == 0:
                return np.zeros(spec.shape[1])
            # linear magnitude flux: a band only "hits" with real energy (dB flux would turn
            # the leakage of a snare into the kick band into a kick)
            e = librosa.onset.onset_strength(S=band, sr=sr, hop_length=hop)
            return e / (np.percentile(e, 99) + 1e-9)
        kick, body, crack, top = env(30, 120), env(150, 400), env(2000, 6000), env(6000, sr / 2)
        level_snare = spec[(freqs >= 150) & (freqs < 6000)].sum(axis=0)
        level_top = spec[freqs >= 6000].sum(axis=0)

        def attack(i: int, level: np.ndarray) -> float:
            """Time of the hit itself: back from the flux peak to where the band level rose."""
            lo = max(0, i - 8)
            window = level[lo:i + 1]
            if window.size == 0:
                return round(float(times[min(i, len(times) - 1)]), 4)
            base, top_level = float(window.min()), float(window.max())
            j = lo + int(np.argmax(window >= base + 0.5 * (top_level - base)))
            return round(float(times[j]), 4)
        times = librosa.frames_to_time(np.arange(len(kick)), sr=sr, hop_length=hop)

        def peaks(e: np.ndarray) -> list[int]:
            return list(librosa.util.peak_pick(e, pre_max=3, post_max=3, pre_avg=8, post_avg=8,
                                               delta=0.12, wait=int(0.09 * sr / hop)))

        def near(e: np.ndarray, i: int) -> float:
            return float(e[max(0, i - 2):i + 3].max())
        snares, hats = [], []
        for i in peaks(body + crack):
            b, c, k = near(body, i), near(crack, i), near(kick, i)
            if c >= 0.25 and b >= 0.2 and k < b:
                snares.append(attack(i, level_snare))
        for i in peaks(top):
            t, c = near(top, i), near(crack, i)
            if t >= 0.08 and near(body, i) < 0.15 and near(kick, i) < 0.15 and c < max(0.15, t) \
                    and not any(abs(times[i] - s) < 0.05 for s in snares):
                hats.append(attack(i, level_top))
        return tuple(snares), tuple(hats)
    except Exception:
        return (), ()


ATTACK_BEFORE, ATTACK_AFTER = 0.08, 0.04   # search window around a tracked beat (s)
ATTACK_SNAP = 0.06                          # a beat moves onto its own clear attack within 60 ms of the median shift
ATTACK_MIN_BEATS, ATTACK_MAX_IQR = 8, 0.015  # correction only when it is measured on enough, consistent beats
# A whole song whose hits scatter more still shows ONE common lateness. Hits found at random in the 120 ms
# search window scatter by 60 ms (IQR); up to 35 ms on at least 100 beats the median is known to ~3 ms.
ATTACK_MANY_BEATS, ATTACK_MANY_IQR = 100, 0.035


def attack_correction(y: np.ndarray, sr: int, beats: np.ndarray) -> tuple[np.ndarray, dict]:
    """Creative Engine V3: the tracked beats onto the audible attack, sample-accurate.

    librosa's onset envelope peaks when the STFT window has passed the hit: on synthetic
    clicks every detected beat was 35–37 ms LATE at all 14 tested tempi (scripts/audio_sweep.py),
    so every cut and movement impulse sat ~1 frame behind the sound. Per beat, the attack is
    found on the percussive component's 1 ms envelope (half-rise point before the peak). The
    MEDIAN shift is applied to every beat, and a beat with its own clear attack within
    ATTACK_SNAP of that median moves onto it. No correction when fewer than ATTACK_MIN_BEATS
    beats show a clear attack or the shifts scatter (IQR > 15 ms, see below): real songs whose hits are
    soft must not be moved by noise (an earlier bass-only detector fired early on real songs).

    With many measured beats and a moderate scatter only the common shift is applied; no beat moves onto its
    own hit there. Measured on the ten songs, 24 Dec: all are 40-46 ms late, five were left uncorrected; a
    second detector heard 45-58 % of their audible beats within 40 ms before and 84-94 % after."""
    import librosa
    beats = np.asarray(beats, dtype=float)
    if len(beats) < ATTACK_MIN_BEATS:
        return beats, {"applied": False, "why": "too few beats"}
    try:
        perc = librosa.effects.percussive(y, margin=2.0)
    except Exception as exc:
        return beats, {"applied": False, "why": f"percussive split failed: {type(exc).__name__}"}
    step = max(1, sr // 1000)
    n = len(perc) // step
    env = np.sqrt(np.mean(perc[:n * step].reshape(n, step) ** 2, axis=1))
    attacks = []
    per_s = sr / step  # envelope points per second (step samples each: exact, no ms rounding)
    for t in beats:
        lo, hi = int((t - ATTACK_BEFORE) * per_s), int((t + ATTACK_AFTER) * per_s)
        if lo < 0 or hi >= n:
            attacks.append(None)
            continue
        seg = env[lo:hi]
        p = int(np.argmax(seg))
        base = float(seg[:p + 1].min()) if p > 0 else float(seg[0])
        peak = float(seg[p])
        if peak < 3.0 * base + 1e-4 or p == 0:
            attacks.append(None)
            continue
        j = int(np.argmax(seg[:p + 1] >= base + 0.5 * (peak - base)))
        attacks.append((lo + j) * step / sr)
    shifts = np.asarray([a - t for a, t in zip(attacks, beats) if a is not None])
    if len(shifts) < ATTACK_MIN_BEATS:
        return beats, {"applied": False, "why": f"clear attack on {len(shifts)} beats only"}
    med = float(np.median(shifts))
    iqr = float(np.percentile(shifts, 75) - np.percentile(shifts, 25))
    if iqr > ATTACK_MAX_IQR and len(shifts) >= ATTACK_MANY_BEATS and iqr <= ATTACK_MANY_IQR:
        return beats + med, {"applied": True, "median_ms": round(med * 1000, 1), "iqr_ms": round(iqr * 1000, 1),
                             "measured": int(len(shifts)), "snapped": 0}
    if iqr > ATTACK_MAX_IQR:
        return beats, {"applied": False, "why": f"shifts scatter (IQR {iqr * 1000:.0f} ms)",
                       "median_ms": round(med * 1000, 1)}
    out, snapped = [], 0
    for a, t in zip(attacks, beats):
        if a is not None and abs(a - (t + med)) <= ATTACK_SNAP:
            out.append(a)
            snapped += 1
        else:
            out.append(t + med)
    out = np.maximum.accumulate(np.asarray(out))
    return out, {"applied": True, "median_ms": round(med * 1000, 1), "iqr_ms": round(iqr * 1000, 1),
                 "measured": int(len(shifts)), "snapped": snapped}


def _librosa_features(y22: np.ndarray, sr: int, max_seconds: float, genre: str,
                      fixed_start: float | None, excerpt: str = "hook",
                      window: tuple[float, float] | None = None, markers: dict | None = None) -> AudioFeatures:
    """`markers` (Sync V4, None = off): the owner's song markers, they come before the analysis."""
    import librosa

    track_seconds = len(y22) / sr
    hop = 512
    onset_env = librosa.onset.onset_strength(y=y22, sr=sr, hop_length=hop, aggregate=np.median)
    tempo, beat_frames = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr, hop_length=hop,
                                                 start_bpm=120, tightness=100, trim=False)
    bpm = float(np.atleast_1d(tempo)[0])
    if len(beat_frames) < 16 or not math.isfinite(bpm) or bpm <= 0:
        raise ValueError("Too few beats for confident tracking")
    # Fold implausible octave errors into a typical Reel range. Creative Engine V3: the lower
    # bound is 65, not 70 — a true 70 BPM track is tracked at 69.85 and was doubled to 139.7,
    # so the bar length no longer matched the tracked beats (24 ms loop error, audio sweep).
    while bpm < 65:
        bpm *= 2
    while bpm > 180:
        bpm /= 2
    beat_times = librosa.frames_to_time(beat_frames, sr=sr, hop_length=hop)
    beat_times, correction = attack_correction(y22, sr, beat_times)
    print("Beat timing: " + (f"moved onto the attack by {correction['median_ms']} ms "
                             f"(IQR {correction['iqr_ms']} ms, {correction['snapped']} beats on their own hit)"
                             if correction["applied"] else f"unchanged ({correction['why']})"))
    marked = dict(markers or {})
    first_one = None
    if marked.get("steady"):
        from . import validation        # the ear the cuts are placed with, over the whole song
        exact = song_markers.steady_grid(validation.band_accents(y22, sr), marked["bpm"])
        print(f"One tempo: {exact[0]:.3f} BPM, first beat at {exact[1]:.3f} s, fit {exact[2]:.2f}" if exact else
              "One tempo: the accents do not stand on one grid, the tracked beats are used")
        if exact:
            marked.update(grid=exact, bpm=exact[0])
    if "bpm" in marked or "first_downbeat_s" in marked:
        beat_times, first_one = song_markers.beat_grid(beat_times, marked, track_seconds)
        beat_frames = librosa.time_to_frames(beat_times, sr=sr, hop_length=hop)
        bpm = marked.get("bpm", bpm)
        if "grid" in marked and "first_downbeat_s" not in marked:
            first_one = None            # the grid knows the beats; which of them is the "one" is heard in the bass
    shift_s = correction["median_ms"] / 1000.0 if correction["applied"] else 0.0
    # Kick/bass onsets (<150 Hz) mark the "one" in most electronic and pop music.
    mel = librosa.feature.melspectrogram(y=y22, sr=sr, hop_length=hop, n_mels=64, fmax=8000)
    low_bands = librosa.mel_frequencies(n_mels=64, fmax=8000) < 150
    bass = librosa.power_to_db(mel[low_bands].sum(axis=0, keepdims=True), ref=np.max)[0]
    bass_onset = np.maximum(0.0, np.diff(bass, prepend=bass[0]))
    offset = _downbeat_offset(beat_frames, bass_onset) if first_one is None else first_one
    downbeat_idx = list(range(offset, len(beat_frames), 4))
    rms = librosa.feature.rms(y=y22, hop_length=hop)[0]
    per_beat = np.array([float(np.mean(rms[a:b])) if b > a else float(rms[min(a, len(rms) - 1)])
                         for a, b in zip(beat_frames, list(beat_frames[1:]) + [len(rms)])])
    beat_energy = _norm(per_beat)
    if window:
        # whole bars INSIDE the requested window (audit 16 Dec: the phrase preference must not
        # push two different length tests onto the same 20.87 s)
        length, _bars = choose_reel_length(bpm, target=max_seconds, minimum=window[0], maximum=window[1])
    else:
        length, _bars = choose_reel_length(bpm, target=max_seconds)
    if length > track_seconds - 1.0:
        # Short track: the longest whole-phrase length that still fits.
        floor = window[0] if window else 15.0
        length, _bars = choose_reel_length(bpm, target=track_seconds - 2.0, minimum=floor,
                                           maximum=max(floor, track_seconds - 1.0))
        if length > track_seconds:
            raise ValueError(f"Track shorter than {length}s")
    try:
        profile = beat_profile(y22, sr, beat_frames, onset_env, hop)
    except Exception as exc:  # librosa feature failure → loudness-only choice, as before
        print("Song-part profile unavailable:", type(exc).__name__)
        profile = None
    if fixed_start is not None:
        # "Beginning" mode: first downbeat at/after the requested start.
        later = [float(beat_times[i]) for i in downbeat_idx if beat_times[i] >= fixed_start]
        start = later[0] if later and later[0] + length <= track_seconds else 0.0
        hook = start
    else:
        start, hook = _hook_start(beat_times, downbeat_idx, beat_energy, length, track_seconds,
                                  excerpt=excerpt, profile=profile)
    length = grid_length(beat_times, start, _bars, length, track_seconds)
    end = start + length
    start_beat = int(np.argmin(np.abs(beat_times - start)))
    chosen_parts = part_scores(profile, start_beat, int(round(length / max(1e-3, float(np.median(np.diff(beat_times)))))))\
        if profile is not None else {}
    inside = (beat_times >= start - 1e-6) & (beat_times < end - 1e-6)
    rel_beats = tuple(round(float(t - start), 4) for t in beat_times[inside])
    rel_downs = tuple(round(float(beat_times[i] - start), 4) for i in downbeat_idx
                      if start - 1e-6 <= beat_times[i] < end - 1e-6)
    rel_energy = tuple(round(float(e), 4) for e in beat_energy[inside])
    clip = y22[int(start * sr):int(end * sr)]
    energy = float(np.clip(np.mean(np.abs(clip)) * 8, 0, 1)) if clip.size else 0.0
    events = detect_structure(clip, sr)
    # Audible hits (excerpt-relative onsets, same envelope as the beat tracker): cuts snap
    # onto these when the tracked grid drifts a few ms. (A bass-only detector was tried and
    # fired 1–2 frames early on the real songs.)
    onset_frames = librosa.onset.onset_detect(onset_envelope=onset_env, sr=sr, hop_length=hop, backtrack=False)
    kick_times = librosa.frames_to_time(onset_frames, sr=sr, hop_length=hop) + shift_s  # same envelope, same lag
    kicks = tuple(round(float(t - start), 4) for t in kick_times if start - 0.05 <= t < end)
    timbre_hz, percussive, dynamics = _sound_character(clip, sr)
    snares, hats = percussion_hits(clip, sr)
    song_events = ()
    if markers is not None:
        found = song_markers.merge(song_structure.detect_events(y22, sr, beat_times), marked,
                                   float(np.median(np.diff(beat_times))))
        song_events = song_structure.in_excerpt(found, start, length)
        print(f"Song events: {len(found)} in the song, {len(song_events)} in the excerpt" + "".join(
            f"; {e['type']} {e['time_s']:.2f} s ({e['source']}, {e['confidence']:.2f}"
            f"{', uncertain' if e.get('uncertain') else ''})" for e in song_events))
    return AudioFeatures(
        bpm=round(bpm, 1), energy=round(energy, 3), excerpt_start=round(start, 3),
        mood=_mood(genre, energy, bpm), seconds=round(track_seconds, 3),
        beat_phase=rel_beats[0] if rel_beats else 0.0, structure_events=events,
        beats=rel_beats, downbeats=rel_downs, beat_energy=rel_energy,
        reel_length=length, hook_at=round(max(0.0, hook - start), 3), analyzer="librosa",
        kicks=kicks, timbre_hz=timbre_hz, percussive=percussive, dynamics=dynamics,
        snares=snares, hats=hats, part_scores=tuple(sorted(chosen_parts.items())),
        song_events=song_events,
        beat_correction_ms=round(shift_s * 1000, 1),
    )


def _heuristic_features(y: np.ndarray, reel_seconds: float, genre: str) -> AudioFeatures:
    """Legacy 8 kHz RMS/autocorrelation estimate (used when librosa is unavailable)."""
    rate = 8000
    if len(y) < rate * reel_seconds:
        raise ValueError(f"Track shorter than {reel_seconds}s")
    seconds = len(y) / rate
    window_s = max(1, int(round(reel_seconds)))
    whole = y[:(len(y) // rate) * rate].reshape(-1, rate)
    rms = np.sqrt(np.mean(whole.astype(float) ** 2, axis=1))
    scores = np.convolve(rms, np.ones(window_s) / window_s, mode="valid")
    start = int(np.argmax(scores))
    start = min(start, max(0, int(seconds - reel_seconds)))
    clip = y[start * rate:int((start + reel_seconds) * rate)]
    hop = 200
    frames = clip[:(len(clip) // hop) * hop].reshape(-1, hop)
    env = np.sqrt(np.mean(frames.astype(float) ** 2, axis=1))
    onset = np.maximum(0, np.diff(env, prepend=env[0]))
    onset = onset - onset.mean()
    autocorr = np.correlate(onset, onset, mode="full")[len(onset) - 1:]
    fps = rate / hop
    minimum, maximum = int(fps * 60 / 160), int(fps * 60 / 65)
    if autocorr[minimum:maximum + 1].size and autocorr[minimum:maximum + 1].max() > 1e-9:
        best = int(np.argmax(autocorr[minimum:maximum + 1])) + minimum
        bpm = 60 * fps / best
        folded = np.bincount(np.arange(len(onset)) % best,
                             weights=np.maximum(onset, 0.0), minlength=best)
        phase = float(np.argmax(folded) / fps)
    else:
        bpm = 120.0
        phase = 0.0
    energy = float(np.clip(np.mean(np.abs(clip)) * 8, 0, 1))
    events = detect_structure(clip, rate)
    return AudioFeatures(round(float(bpm), 1), round(energy, 3), float(start),
                         _mood(genre, energy, bpm), seconds, round(phase, 3), events,
                         reel_length=float(reel_seconds))


def analyze_audio(path: str, reel_seconds: float, genre: str = "", *,
                  fixed_start: float | None = None, excerpt: str = "hook",
                  window: tuple[float, float] | None = None, track_id: str = "") -> AudioFeatures:
    """Analyze a track; `reel_seconds` is the TARGET Reel length (whole phrases around it).
    `track_id` selects the owner's song markers (Sync V4)."""
    markers = song_markers.load(track_id) if sync_v4.enabled() else None
    try:
        import librosa  # noqa: F401
    except ImportError:
        librosa = None
    if librosa is not None:
        try:
            y22 = _decode(path, 22050)
            if excerpt == "start" and fixed_start is None:
                fixed_start = 0.0  # the song's own opening (first downbeat)
            return _librosa_features(y22, 22050, max(window[0] if window else 15.0, float(reel_seconds)),
                                     genre, fixed_start, excerpt, window, markers)
        except ValueError as exc:
            if "shorter" in str(exc):
                raise
            print("Beat tracking low confidence; heuristic fallback:", type(exc).__name__)
    features = _heuristic_features(_decode(path, 8000), float(reel_seconds), genre)
    if fixed_start is not None:
        from dataclasses import replace
        features = replace(features, excerpt_start=float(fixed_start))
    if markers:  # no beats to search on: only what the owner wrote down
        from dataclasses import replace
        events = song_markers.merge([], markers, 60.0 / max(40.0, features.bpm))
        features = replace(features, song_events=song_structure.in_excerpt(
            events, features.excerpt_start, float(features.reel_length)))
    return features


def beat_cut_lengths(bpm: float, seconds: int) -> list[float]:
    """Align scene boundaries to 8-beat groupings; final segment fills remainder."""
    interval = min(6.0, max(3.0, 8 * 60 / max(65, bpm)))
    output = []
    remaining = float(seconds)
    while remaining > 0.1:
        step = min(interval, remaining)
        if remaining - step < 1.0:
            step = remaining
        output.append(round(step, 3))
        remaining -= step
    return output
