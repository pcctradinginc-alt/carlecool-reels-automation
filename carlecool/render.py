"""Video montage using FFmpeg: beat-driven cuts, cover-matched grade, 24 fps master.

Quality choices (and why):
* 24 fps: filmic motion and no judder from mixed 24/25/30 fps stock being forced to 30.
* Lanczos scaling: sharper 1080×1920 than the default bicubic when upscaling stock.
* Per-clip 3D LUT towards the album cover palette (see grading.py).
* x264 CRF 18 (`-tune grain` when grain is added) so the master survives Instagram's
  own re-encode; 256 kb/s AAC normalised to −14 LUFS / −1 dBTP (Reels loudness).
* Only when no external master storage is configured is the master squeezed under the
  Gmail attachment limit (legacy behaviour, visibly softer).
"""
from __future__ import annotations

from pathlib import Path
import os
import json
import subprocess
import zlib

from .analysis import AudioFeatures
from . import beat_zoom, song_structure, sync_v4
from .cinematic import FPS, build_storyboard, plan_cuts, plan_cuts_from_beats, snap_to_frames
from .music_structure import align_to_structure


FRAMED_UPSCALE_LIMIT = 3.0  # crop upscale beyond this → framed presentation
OPENING_WEIGHT = 0.2  # Creative Engine V3: share of the measured opening in the storyboard choice
OPENING_LOSS = 0.03   # Sync V4: the measured opening may lose this much when its movement goes on the music
NARRATIVE_WEIGHT = 0.3  # P1 13 Dec: share of the scene-function fit in the director part of the storyboard choice
# Picture clean-up and grain (see grain_filter).
CLEAN_UP = os.getenv("CARLECOOL_CLEANUP", "on").strip().lower() not in ("off", "false", "0", "no")
DENOISE = "hqdn3d=1.2:0.9:4:3"
SOFTEN = "gblur=sigma=0.7"
FILM_TEXTURE = os.getenv("CARLECOOL_FILM_TEXTURE", "on").strip().lower() not in ("off", "false", "0", "no")
SHARPEN = "unsharp=5:5:0.45:5:5:0.0"
def hdr_to_sdr(transfer: str = "smpte2084") -> str:
    """PQ / HLG BT.2020 → SDR BT.709 (input colourimetry given explicitly: stock files
    often carry incomplete metadata)."""
    return (f"setparams=color_primaries=bt2020:color_trc={transfer}:colorspace=bt2020nc:range=tv,"
            "format=yuv420p10le,zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
            "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")
LOOP_CROSSFADE = 0.25        # audio: the end blends into the bar just before the start
CARD_OUT = 0.4               # cover card fades out before the end → last frame = clean footage


def _run(args):
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def _ffprobe_json(path: Path, entries: str) -> dict | None:
    import shutil
    if not shutil.which("ffprobe"):
        return None
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", entries,
                        "-of", "json", str(path)], capture_output=True, text=True, check=True)
    return json.loads(p.stdout)


def count_frames(path: Path) -> int | None:
    """Creative Engine V3: decoded video frames of a file (stream copy to null), None if unknown."""
    import re
    try:
        p = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-map", "0:v:0", "-c", "copy",
                            "-f", "null", "-"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.findall(r"frame=\s*(\d+)", p.stderr)
    return int(found[-1]) if found else None


def probe_duration(path: Path) -> float:
    """Read duration via ffprobe where available, otherwise bundled FFmpeg metadata.

    imageio-ffmpeg bundles FFmpeg but not ffprobe. The Duration field is read from
    FFmpeg's input inspection; no media is transcoded during this check.
    """
    import shutil
    import re

    if shutil.which("ffprobe"):
        p = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
            capture_output=True, text=True, check=True,
        )
        return float(json.loads(p.stdout)["format"]["duration"])
    p = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", str(path)],
        capture_output=True, text=True,
    )
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", p.stderr)
    if not match:
        raise RuntimeError(f"Cannot determine media duration: {path.name}")
    hours, minutes, seconds = match.groups()
    duration = int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    if duration <= 0:
        raise RuntimeError(f"Invalid media duration: {path.name}")
    return duration


def probe_dimensions(path: Path) -> tuple[int, int]:
    """(width, height) after rotation metadata, via ffprobe or FFmpeg's stream line."""
    import re
    data = _ffprobe_json(path, "stream=width,height:stream_side_data=rotation:stream_tags=rotate")
    if data is not None:
        stream = (data.get("streams") or [{}])[0]
        w, h = int(stream.get("width") or 0), int(stream.get("height") or 0)
        rotation = str((stream.get("tags") or {}).get("rotate", ""))
        for side in stream.get("side_data_list") or []:
            rotation = str(side.get("rotation", rotation))
        if rotation.lstrip("-") in ("90", "270"):
            w, h = h, w
        return w, h
    p = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    match = re.search(r"Video:.*?(?<![0-9a-fA-Fx])(\d{2,5})x(\d{2,5})(?![0-9])", p.stderr)
    if not match:
        raise RuntimeError(f"Cannot determine video size: {path.name}")
    w, h = int(match.group(1)), int(match.group(2))
    if re.search(r"rotate\s*:\s*-?(90|270)", p.stderr) or re.search(r"rotation of -?90", p.stderr):
        w, h = h, w
    return w, h


def is_portrait(path: Path) -> bool:
    w, h = probe_dimensions(path)
    return h > w > 0


def _filter_path(path: Path) -> str:
    """Quote a file path for use inside an FFmpeg filter argument."""
    text = str(path).replace("\\", "/").replace("'", "")
    return "'" + text.replace(":", "\\:") + "'"


LOUDNESS = "I=-14:TP=-1.0:LRA=11"


def loudness_filter(audio: Path, start: float, length: float) -> str:
    """Two-pass EBU R128: measure the excerpt, then apply a linear gain to −14 LUFS.

    Linear mode keeps the track's own dynamics (no pumping); falls back to one-pass.
    """
    import re
    proc = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{start:.3f}", "-t", f"{length:.3f}",
                           "-i", str(audio), "-af", f"loudnorm={LOUDNESS}:print_format=json",
                           "-f", "null", "-"], capture_output=True, text=True)
    match = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", proc.stderr)
    try:
        data = json.loads(match.group(0)) if match else {}
        values = [float(data[k]) for k in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")]
    except (KeyError, ValueError, TypeError):
        return f"loudnorm={LOUDNESS}"
    if not all(map(lambda v: v == v and abs(v) < 1e6, values)):
        return f"loudnorm={LOUDNESS}"
    i, tp, lra, thresh, offset = values
    return (f"loudnorm={LOUDNESS}:measured_I={i}:measured_TP={tp}:measured_LRA={lra}:"
            f"measured_thresh={thresh}:offset={offset}:linear=true")


def halation_filter(index: int, opacity: float = 0.18) -> str:
    """Film halation: a warm glow bleeding around bright highlights, the same on every
    clip (25 Nov, homogeneous look) — digital and archive footage share one emulsion."""
    return (f"split=2[hs{index}][hb{index}];"
            f"[hb{index}]format=gbrp,colorlevels=rimin=0.72:gimin=0.72:bimin=0.72,"
            f"gblur=sigma=14,colorchannelmixer=rr=1.0:gg=0.45:bb=0.2[hg{index}];"
            # blend in RGB: a screen blend on YUV chroma planes tints everything magenta
            f"[hs{index}]format=gbrp[hh{index}];"
            f"[hh{index}][hg{index}]blend=all_mode=screen:all_opacity={opacity:.2f},format=yuv420p")


def grain_filter(level: int, index: int) -> str:
    """Coarse, weak 35 mm-style grain.

    Fine per-pixel noise (the old `noise=alls=N`) is exactly what Instagram's and TikTok's
    re-encode smear into block patterns. Here the grain is generated at half resolution
    (≈ 2 px grains), scaled up softly and laid over the picture in overlay mode at low
    opacity — it survives the platform encode as texture instead of turning into blocks.
    """
    opacity = min(0.2, 0.02 * max(0, int(level)))
    return (f"split=2[gb{index}][gn{index}];"
            f"[gn{index}]scale=iw/2:ih/2,format=gray,lutyuv=y=128,noise=c0s=70:c0f=t,"
            f"scale=iw*2:ih*2:flags=bicubic,format=yuv420p[gg{index}];"
            f"[gb{index}]format=yuv420p[gp{index}];"
            f"[gp{index}][gg{index}]blend=all_mode=overlay:all_opacity={opacity:.3f}:c1_opacity=0:c2_opacity=0")


REEL_AAC = ("-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2")


def loop_audio_graph(audio: Path, start: float, length: float) -> str:
    """Excerpt audio whose end flows straight back into its start (seamless loop).

    The last LOOP_CROSSFADE s are an equal-power crossfade from the music's continuation
    into the audio just BEFORE the excerpt start. When the platform jumps back to 0:00,
    the song therefore continues exactly as it would have — no fade-out dip, no click,
    no gap. Loudness is normalised afterwards (two-pass, −14 LUFS).
    """
    norm = loudness_filter(audio, start, length)
    samples = int(round(length * 48000))  # sample-exact: 2000 samples per 24 fps frame
    fade = min(LOOP_CROSSFADE, start, length / 4)
    end = start + length
    if fade < 0.02:  # excerpt starts at 0:00 — nothing before it; just avoid clicks
        return (f"[1:a]atrim=start={start:.4f}:end={end:.4f},asetpts=PTS-STARTPTS,aresample=48000,"
                f"afade=t=in:d=0.005,afade=t=out:st={length - 0.01:.4f}:d=0.01,{norm},"
                f"aresample=48000,apad=whole_len={samples},atrim=end_sample={samples}[a]")
    return (f"[1:a]aresample=48000,asplit=2[s1][s2];"
            f"[s1]atrim=start={start:.4f}:end={end:.4f},asetpts=PTS-STARTPTS,asplit=2[m1][m2];"
            f"[m1]atrim=end={length - fade:.4f}[head];"
            f"[m2]atrim=start={length - fade:.4f},asetpts=PTS-STARTPTS,afade=t=out:d={fade:.4f}:curve=qsin[tail];"
            f"[s2]atrim=start={start - fade:.4f}:end={start:.4f},asetpts=PTS-STARTPTS,"
            f"afade=t=in:d={fade:.4f}:curve=qsin[pre];"
            f"[tail][pre]amix=inputs=2:normalize=0:duration=first[seam];"
            f"[head][seam]concat=n=2:v=0:a=1,{norm},aresample=48000,apad=whole_len={samples},atrim=end_sample={samples}[a]")


def shot_match(dna: list, prev_src: int, src: int) -> list[str]:
    """Owner, 28 Nov: neighbouring shots matched in exposure and warmth (half way towards
    the previous shot's last frame, from the Shot DNA), BEFORE the creative grade."""
    a = ((dna[prev_src] or {}).get("edge_out") or {}) if prev_src < len(dna) else {}
    b = ((dna[src] or {}).get("edge_in") or {}) if src < len(dna) else {}
    if not a.get("lab") or not b.get("lab") or prev_src == src:
        return []
    d_l = (a["lab"][0] - b["lab"][0]) / 100.0
    d_b = a["lab"][2] - b["lab"][2]  # + = previous shot warmer (more yellow)
    bright = max(-0.06, min(0.06, 0.5 * d_l))
    bm = max(-0.05, min(0.05, -0.5 * d_b / 120.0))
    rm = max(-0.03, min(0.03, 0.5 * d_b / 240.0))
    if abs(bright) < 0.005 and abs(bm) < 0.004:
        return []
    return [f"eq=brightness={bright:.4f}", f"colorbalance=rm={rm:.4f}:bm={bm:.4f}"]


def _motion_matches(storyboard, dna):
    from .direction import motion_matches
    return motion_matches(storyboard, dna)


def action_mode() -> bool:
    """Sports Reel on a wild song (set by main: CARLECOOL_ACTION)."""
    return os.getenv("CARLECOOL_ACTION", "").strip().lower() in ("1", "true", "yes", "on")


def plan_intervals(features: AudioFeatures, length: float, pace: str, density: float = 1.0) -> list[float]:
    beats = getattr(features, "beats", ())
    if beats and getattr(features, "beat_energy", ()):
        intervals = plan_cuts_from_beats(length, beats, features.downbeats, features.beat_energy,
                                         pace=pace, hook_at=getattr(features, "hook_at", 0.0),
                                         kicks=getattr(features, "kicks", ()),
                                         sections=os.getenv("CARLECOOL_PIPELINE", "").strip().lower() == "cinematic",
                                         density=density, action=action_mode(),
                                         turns=getattr(features, "structure_events", ()) or ())
    else:
        intervals = plan_cuts(float(length), float(features.bpm), pace=pace,
                              beat_phase=getattr(features, "beat_phase", 0.0))
        intervals = align_to_structure(intervals, getattr(features, "structure_events", ()))
    out = snap_to_frames(intervals, float(length))
    cuts, t = [], 0.0
    for d in out[:-1]:
        t += d
        cuts.append(round(t, 2))
    print(f"Cut plan ({pace}): {len(out)} shots, cuts at {cuts}")
    hits = sorted(float(x) for x in (getattr(features, "kicks", ()) or beats or ()))
    if cuts and hits:
        # owner, 12 Dec: sync made visible: share of cuts within 80 ms of a beat / kick
        on = sum(1 for c in cuts if min(abs(c - h) for h in hits) <= 0.08)
        print(f"Music sync: {on}/{len(cuts)} cuts on a beat/kick, longest shot {max(out):.2f} s")
    return out


def closer_to_beats(intervals, hits, strength):
    """Nudge only nearby cuts. Keep the same total length and frame grid."""
    if not hits or not strength:
        return intervals
    frames = [round(x * FPS) for x in intervals]
    start = 0
    for i in range(len(frames) - 1):
        cut = start + frames[i]
        target = round(min(hits, key=lambda x: abs(x * FPS - cut)) * FPS)
        delta = target - cut
        if abs(delta) <= 2 + strength and min(frames[i] + delta, frames[i+1] - delta) >= round(.42 * FPS):
            frames[i] += delta
            frames[i+1] -= delta
        start += frames[i]
    return [x / FPS for x in frames]


def include_person(board, people, durations, locked):
    """Use one eligible named shot if the board missed all of them. Preserve the music grid."""
    from .cinematic import Shot
    if not people or any(sh.source_index in people for sh in board):
        return board, None
    for src in people:
        for i in range(1, len(board) - 1):
            length = board[i].duration
            if i not in locked and .5 <= length <= min(2.5, durations[src]):
                result = list(board)
                result[i] = Shot(src, (durations[src] - length) / 2, length)
                return result, src
    return board, None


def _text_free(crop, source, text_range, src_w: int, src_h: int, out_h: int, index: int,
               report: list[dict]):
    """Owner, 15 Dec: burned-in subtitles / captions must not be readable — zoom or pan them
    out of the 9:16 window (burnin.py); what cannot be removed is reported."""
    from . import burnin, reframe
    if os.getenv("CARLECOOL_TEXT_AVOID", "on").lower() in ("off", "false", "0", "no"):
        return crop
    try:
        found = burnin.shot_bands(burnin.decode(source, *text_range))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"Text check shot {index + 1} unavailable: {type(exc).__name__}")
        return crop
    left = min(crop.x_start, crop.x_end) / src_w
    right = (max(crop.x_start, crop.x_end) + crop.width) / src_w
    fix = burnin.plan(found, left, right, crop.width / src_w, src_h, out_h, FRAMED_UPSCALE_LIMIT)
    if fix.action == "none":
        return crop
    report.append({"shot": index + 1, "source": Path(source).name, "action": fix.action,
                   "kept_height": round(fix.height, 3)})
    print(f"Text in picture, shot {index + 1}: {fix.action}"
          + (f" (keeps {fix.height:.0%} of the height)" if fix.action.startswith("zoom") else ""))
    return reframe.avoid_text(crop, fix, src_w, src_h)


def _accent_strengths(features) -> dict[float, float]:
    """Musical accents with a strength: beat energy, +0.2 on a downbeat, +0.3 on a section change."""
    beats = [float(b) for b in (getattr(features, "beats", ()) or ())]
    energy = [float(e) for e in (getattr(features, "beat_energy", ()) or ())]
    downs = {round(float(d), 3) for d in (getattr(features, "downbeats", ()) or ())}
    events = [float(e) for e in (getattr(features, "structure_events", ()) or ())]
    kicks = [float(k) for k in (getattr(features, "kicks", ()) or ())]
    out: dict[float, float] = {}
    for t in sorted(set(beats) | set(kicks)):
        near = min(range(len(beats)), key=lambda i: abs(beats[i] - t)) if beats else None
        e = energy[near] if near is not None and near < len(energy) else 0.5
        bonus = 0.2 if round(t, 3) in downs else 0.0
        if any(abs(t - ev) <= 0.12 for ev in events):
            bonus += 0.3
        out[round(t, 4)] = round(e + bonus, 4)
    return out


def _apply_format(name, storyboard, payoff_info, features, videos, source_durations, timelines, locked,
                  sync_points, impulses=None):
    """Audit 16 Dec: realise the Reel's story format on the storyboard (formats.py). Returns
    (storyboard, info, sync_points); info["applied"] False = the material did not allow it.
    `impulses` (Sync V4): measured movement per sync point, see sync_v4.recheck."""
    from . import formats, look as look_mod
    info = {"format": name, "applied": False}
    if name == "unfinished_action":
        clip = payoff_info.get("clip")
        if clip is None:
            info["why_not"] = "no action payoff in this material"
            print(f"Format {name}: not possible ({info['why_not']})")
            return storyboard, info, sync_points
        slot = payoff_info["slot"]
        shot = storyboard[slot]
        start = sum(sh.duration for sh in storyboard[:slot])
        if payoff_info.get("motion_accent_s") is not None:
            impulse = shot.source_offset + (float(payoff_info["motion_accent_s"]) - start)
            clear = (impulses or {}).get(sync_v4.key(payoff_info["motion_accent_s"]))
        else:
            tl = timelines.get(clip)
            if tl is None:
                tl = look_mod.motion_timeline(videos[clip])
            if tl is None or len(tl) < 4:
                info["why_not"] = "action clip not measurable"
                return storyboard, info, sync_points
            import numpy as np
            lo = int(max(0, shot.source_offset - 0.5) * look_mod.TIMELINE_FPS)
            hi = int((shot.source_offset + shot.duration + 0.5) * look_mod.TIMELINE_FPS)
            window = np.asarray(tl[lo:hi]) if hi > lo else np.asarray(tl)
            impulse = look_mod.impulse_time(lo + int(np.argmax(window)))
            exact = look_mod.refine_impulse(videos[clip], impulse)
            clear = None if exact is None else (clip, exact)
            impulse = exact or impulse
        planned = formats.unfinished_action(storyboard, source_durations, clip, impulse,
                                            _accent_strengths(features),
                                            locked=set(locked) - {slot, 0})
        if planned is None:
            info["why_not"] = "no strong late accent / not enough footage around the action"
            print(f"Format {name}: not possible ({info['why_not']})")
            return storyboard, info, sync_points
        storyboard, detail = planned
        info.update(detail, applied=True)
        payoff_info.update(slot=detail["resolution_slot"], motion_accent_s=detail["accent_s"])
        if impulses is not None:
            impulses.pop(sync_v4.key(detail["accent_s"]), None)
            if clear is not None:
                impulses[sync_v4.key(detail["accent_s"])] = clear
        sync_points = [p for p in sync_points if not (
            sum(sh.duration for sh in storyboard[:detail["resolution_slot"]]) <= p
            < sum(sh.duration for sh in storyboard[:detail["resolution_slot"] + 1]))] + [detail["accent_s"]]
        print(f"Format Unfinished Action: opens on the action {formats.TEASE_GAP:.2f} s before it "
              f"resolves; resolution in shot {detail['resolution_slot'] + 1} on the accent at {detail['accent_s']:.2f} s")
    elif name == "impossible_loop":
        for sh in storyboard:
            if sh.source_index not in timelines:
                timelines[sh.source_index] = look_mod.motion_timeline(videos[sh.source_index])
        planned = formats.loop_opener(
            storyboard, source_durations, timelines,
            locked=set(locked) | ({payoff_info["slot"]} if payoff_info.get("slot") is not None else set()),
            synced={w[0] for p in sync_points if (w := sync_v4.slot_at(storyboard, p)) is not None} if impulses else set())
        if planned is None:
            info["why_not"] = "no clip long and steady enough for both loop halves"
            print(f"Format {name}: not possible ({info['why_not']})")
            return storyboard, info, sync_points
        storyboard, clip = planned
        info.update(applied=True, clip=clip)
        print(f"Format Impossible Loop: steady clip {clip} opens and closes the Reel")
    elif name == "perfect_sync":
        info.update(applied=bool(sync_points), sync_points=len(sync_points))
        print(f"Format Perfect Sync: {len(sync_points)} movement impulses placed on the music")
    return storyboard, info, sync_points


def measure_loop_seam(path: Path) -> float | None:
    """Movement across the loop seam of the finished Reel (formats.seam_ratio)."""
    import numpy as np
    from . import formats
    w, h, k = 96, 168, 4
    try:
        tail = subprocess.run(["ffmpeg", "-v", "error", "-sseof", f"-{(k + 1) / FPS:.4f}", "-i", str(path),
                               "-vf", f"scale={w}:{h},format=gray", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                              capture_output=True, timeout=60).stdout
        head = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-frames:v", str(k),
                               "-vf", f"scale={w}:{h},format=gray", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                              capture_output=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    size = w * h
    t_frames = [np.frombuffer(tail[i * size:(i + 1) * size], dtype=np.uint8).reshape(h, w)
                for i in range(len(tail) // size)][-k:]
    h_frames = [np.frombuffer(head[i * size:(i + 1) * size], dtype=np.uint8).reshape(h, w)
                for i in range(len(head) // size)][:k]
    if len(t_frames) < k or len(h_frames) < k:
        return None
    return formats.seam_ratio(t_frames + h_frames)


def _heard_accents(audio, start: float, length: float, work: Path) -> list[float] | None:
    """Accents audible in this song part (Sync V4), heard in the very sound the Reel will have: same
    crossfade at the loop, loudness and encoder as in the export. In the plain song part an accent near the
    threshold could be planned that nobody hears in the finished file (run 51575053178)."""
    from . import validation
    part = work / "reel_sound.m4a"
    try:
        _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-t", "0.1", "-i", "color=s=16x16",
              "-i", str(audio), "-filter_complex", loop_audio_graph(audio, start, length), "-map", "[a]", *REEL_AAC, str(part)])
        return [t for t, _ in validation.band_accents(validation.decode_audio(part))] or None
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        print("Sync V4: audible accents not measured:", type(exc).__name__)
        return None


def _coherence_of(board, dna, clips: int):
    from . import coherence
    return coherence.reel_coherence(board, dna) if dna and len(dna) == clips else None


def _refine_sync(shots, before, kicks, videos, durations, *, starts=None, indices=None, impulses=None):
    """Audit 16 Dec: an impulse placed on a kick from the 6 fps grid is moved to its exact frame
    (look.refine_impulse, full frame rate). Returns (shots, output times of the sync points).
    `videos` / `durations` are indexed by source_index unless `indices` maps shots to them.
    `impulses` (Sync V4) collects {accent: (source_index, time in the clip)} of each point."""
    from . import look as look_mod
    from .cinematic import Shot
    out, points, t = list(shots), [], 0.0
    for i, sh in enumerate(shots):
        start = starts[i] if starts else t
        t = start + sh.duration
        if before[i] is not None and before[i].source_offset == sh.source_offset:
            continue
        inside = [k for k in kicks if start + 0.15 < k < start + sh.duration - 0.1] if starts is None else kicks
        if not inside:
            continue
        kick = inside[0]
        k = indices[i] if indices else sh.source_index
        planned = sh.source_offset + (kick - start)
        exact = look_mod.refine_impulse(videos[k], planned)
        if exact is None or abs(exact - planned) > 0.25:
            # independent audit 15 Dec: without a clear impulse at the kick this shot is NOT a
            # sync point (it used to be counted, and then "measured" on an invented impulse)
            continue
        room = max(0.0, durations[k] - sh.duration)
        offset = min(max(0.0, sh.source_offset + (exact - planned)), room)
        out[i] = Shot(sh.source_index, round(offset, 4), sh.duration)
        points.append(kick)
        if impulses is not None:
            impulses[sync_v4.key(kick)] = (sh.source_index, exact)
    return out, points


def measure_sync(path: Path, points: list[float], fps: float, cuts: list[float] | None = None) -> dict | None:
    """Audit 16 Dec: after rendering, the REAL distance between each planned picture impulse
    and its music accent, measured in the finished video at full frame rate."""
    from . import look as look_mod
    if not points:
        return None
    errors, found_s = [], []
    cuts = sorted(cuts or [])
    for p in points:
        lo = max([c for c in cuts if c <= p] or [0.0]) + 1.5 / fps
        hi = min([c for c in cuts if c > p] or [p + 1.0]) - 1.5 / fps
        found = look_mod.refine_impulse(path, p, lo=lo, hi=hi)  # None without clear evidence
        if found is not None:
            errors.append(round((found - p) * 1000))
            found_s.append(found)
    if not errors:
        return None
    frame_ms = 1000 / fps
    import statistics
    # found_s: impulse times in the export; validation compares them with the HEARD accents
    return {"points": len(errors), "planned": len(points), "found_s": found_s,
            "median_abs_ms": int(statistics.median(abs(e) for e in errors)),
            "within_one_frame": sum(1 for e in errors if abs(e) <= frame_ms + 1), "errors_ms": errors}


def _text_free_moment(source, shot, source_duration: float, samples, src_w: int, src_h: int, out_h: int,
                      axial: bool, cache: dict, usable=None):
    """The nearest moment of the same clip whose window can be kept free of text (or None)."""
    from . import burnin, reframe
    from .cinematic import Shot
    try:
        if source not in cache:
            cache[source] = burnin.timeline(source)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    line = cache[source]
    latest = min(source_duration, burnin.TIMELINE_MAX_S) - shot.duration - 0.05
    steps = int(max(0.0, latest) / 0.5)
    for offset in sorted((k * 0.5 for k in range(steps + 1)), key=lambda o: abs(o - shot.source_offset)):
        if abs(offset - shot.source_offset) < shot.duration:
            continue  # the same troubled moment
        if usable is not None and not usable(offset):
            continue  # Sync V4: across a cut of the clip, or a poor stretch
        crop = reframe.plan_crop(samples, offset, shot.duration, axial=axial)
        left = min(crop.x_start, crop.x_end) / src_w
        right = (max(crop.x_start, crop.x_end) + crop.width) / src_w
        fix = burnin.plan(burnin.window(line, offset, shot.duration), left, right, crop.width / src_w,
                          src_h, out_h, FRAMED_UPSCALE_LIMIT)
        if fix.action != "unresolved":
            return Shot(shot.source_index, offset, shot.duration), reframe.avoid_text(crop, fix, src_w, src_h)
    return None


def render_reel(audio: Path, videos: list[Path], features: AudioFeatures, output: Path,
                length: float = 30, *, pace="medium", analog=65, cover: Path | None = None,
                no_bookend: set[int] | frozenset[int] = frozenset(),
                fit_email: bool = True, title_card: tuple[str, str] | None = None,
                style_grade: list[str] | None = None,
                signature_slots: dict[str, int] | None = None,
                look: dict | None = None, opening_pool: set[int] | None = None,
                opening_fit: dict[int, float] | None = None, hook_text: str = "",
                ref_world: str | None = None, soft_sources: set[int] | frozenset[int] = frozenset(),
                hook_strategy: str = "push", dna: list[dict | None] | None = None,
                hdr_sources: dict[int, str] | None = None,
                exclude_sources: set[int] | frozenset[int] = frozenset(),
                variant_rank: int = 0, cut_density: float = 1.0, grain_extra: int = 0,
                emotion: list[float | None] | None = None, story: dict | None = None,
                hook_base: list[dict] | None = None, hook_base_payoff: dict | None = None,
                story_format: str | None = None, v3_director: str | None = None,
                twist: dict | None = None) -> dict:
    if not videos:
        raise ValueError("No licensed videos available")
    # Exclusions apply to both the regular cut and reserved signature shots.
    signature_slots = {role: i for role, i in (signature_slots or {}).items() if i not in exclude_sources}
    reserved = set(signature_slots.values())
    from . import directors as _directors_mod, v3 as v3_mod
    v3_director = v3_director or _directors_mod.current()
    v3_cfg = v3_mod.block(v3_director)
    techniques = v3_mod.techniques(v3_director)
    twist = dict(twist or {"active": False, "reason": "not planned"})
    opening_report: list[dict] = []
    base = [i for i in range(len(videos)) if i not in reserved and i not in exclude_sources]
    if not base:
        raise ValueError("No eligible regular footage remains after exclusions")
    if hook_base and any(shot["source_index"] in exclude_sources for shot in hook_base):
        raise ValueError("Hook comparison contains excluded footage")
    output.parent.mkdir(parents=True, exist_ok=True)
    work = output.parent / "parts"
    work.mkdir(exist_ok=True)
    width = int(os.getenv('REEL_WIDTH', '1080'))
    height = int(os.getenv('REEL_HEIGHT', '1920'))
    if (width, height) not in ((1080, 1920), (270, 480)):
        raise ValueError('Only 1080x1920 production or 270x480 offline test rendering permitted')
    if pace not in ("slow", "medium", "fast") or type(analog) is not int or not 0 <= analog <= 100:
        raise ValueError("Invalid creative editing controls")
    # Frame-exact length: picture and sound end on the same sample (2000 samples/frame at
    # 48 kHz), so the loop point has no freeze and no silent gap.
    total_frames = max(1, int(round(float(length) * FPS)))
    length = total_frames / FPS
    feedback = (story or {}).get("feedback", {})
    intervals = plan_intervals(features, length, pace, cut_density * feedback.get("pace_factor", 1.))
    if feedback.get("sync"):
        hits = list(getattr(features, "kicks", ()) or ()) + list(getattr(features, "beats", ()) or ())
        intervals = closer_to_beats(intervals, hits, feedback["sync"])
    # Sync V4, phase 2: cuts on the end of a break and on a drop, kept by every later step
    song_events = tuple(getattr(features, "song_events", ()) or ()) if sync_v4.enabled() else ()
    limits = (look or {}).get("cut_rules") or {}
    shot_min, shot_max = float(limits.get("min") or 0.5), float(limits.get("max") or 4.5)
    protected = song_structure.pins(song_events, length, max(shot_min, 0.5)) if song_events else []
    structure_notes: list[dict] = []
    clip_limit = None
    if (story or {}).get("single_take"):
        song_events, protected = (), []
    if protected:
        intervals, protected = song_structure.add_pins(intervals, protected, shot_min, shot_max)
        print("Song structure: protected cuts at " + ", ".join(f"{p:.2f} s" for p in protected))
    source_durations = [probe_duration(path) for path in videos]
    if any(d < 1.0 for d in source_durations):
        raise ValueError("Video too short")
    moment = (story or {}).get("moment")
    moment_sources = {i for i, score in enumerate(emotion or []) if score is not None} if moment else set()
    background = [i for i in base if i not in moment_sources]
    if moment_sources:
        if len(background) >= 4:
            base = background
        no_bookend = set(no_bookend) | moment_sources
    if os.getenv("CARLECOOL_PIPELINE", "").strip().lower() == "cinematic":
        # fewer, longer shots instead of repeated clips (the loop seam may reuse the opener)
        from .cinematic import merge_to_count
        from .cinematic import cut_strengths
        available = len(base) + len(reserved) + 1
        if cut_density < 1.0:
            available = int(available * 1.5)  # trend B: glimpses may revisit a clip (other moment)
        if action_mode():
            # Owner, 11 Dec: a wild sports Reel keeps its fast cuts with few clips; a clip
            # returns with another (its most moving, not yet shown) stretch — look.most_active
            available = int(available * 2.5)
        clip_limit = available
        if len(intervals) > available:
            bars = sorted(float(d) for d in (getattr(features, "downbeats", ()) or ()))
            bar_len = (sorted(b - a for a, b in zip(bars, bars[1:]))[(len(bars) - 2) // 2]
                       if len(bars) > 2 else 2.0)
            # slow songs (owner, "donkey" 76 BPM): a two-bar shot is the natural phrase
            max_len = max(4.5, min(6.6, 2 * bar_len + 0.05))
            strengths = cut_strengths(intervals, bars, getattr(features, "kicks", ()),
                                      float(getattr(features, "hook_at", 0.0) or 0.0))
            merged = merge_to_count(intervals, available, max_len=max_len, strengths=strengths,
                                    protected=protected)
            print(f"Shots: {len(intervals)} planned, {len(merged)} after merging (only {available - 1} clips)")
            intervals = merged
    # Scene Reels (owner, 6 Dec): 4–6 shots over ~15 s instead of a stock collage; the
    # musically weakest cuts go first, the hook cut stays
    max_shots = int((story or {}).get("max_shots") or 0)
    if max_shots and len(intervals) > max_shots:
        from .cinematic import cut_strengths, merge_to_count
        bars = sorted(float(d) for d in (getattr(features, "downbeats", ()) or ()))
        strengths = cut_strengths(intervals, bars, getattr(features, "kicks", ()),
                                  float(getattr(features, "hook_at", 0.0) or 0.0))
        merged = merge_to_count(intervals, max_shots, max_len=float((story or {}).get("max_shot_s") or 5.0),
                                strengths=strengths, protected=protected)
        print(f"Scene Reel: {len(intervals)} cuts → {len(merged)} shots")
        intervals = merged
    cut_rules = (look or {}).get("cut_rules")
    if cut_rules:
        # Creative Director System V2: the director's shot lengths (min / max hard, average as
        # far as the clips allow) on the musical hits of the director's sync grid
        from .direction import shape_cuts
        sync = cut_rules.get("sync")
        # audit 13 Dec: Dexter's kick sync also cuts on the snare (backbeat)
        grid = (sorted(set(getattr(features, "kicks", ()) or ()) | set(getattr(features, "snares", ()) or ()))
                if sync == "kick" else
                getattr(features, "downbeats", ()) if sync in ("downbeat", "phrase") else ()) or getattr(features, "beats", ())
        if sync == "phrase":
            grid = list(grid) + list(getattr(features, "structure_events", ()) or ())
        before = len(intervals)
        from .direction import paced
        cut_rules = paced(cut_rules, feedback.get("pace_factor"))  # owner's pace feedback inside the range
        intervals = shape_cuts(intervals, cut_rules, grid, protected=protected)
        if look.get("burst_to_hold") and not action_mode():
            from .direction import burst_to_hold
            shaped = intervals
            intervals = burst_to_hold(
                intervals, cut_rules, getattr(features, "beats", ()) or (),
                getattr(features, "downbeats", ()) or (), float(getattr(features, "hook_at", 0.) or 0.),
                max((source_durations[i] for i in base), default=0.))
            intervals = song_structure.guard(shaped, intervals, protected)
        print(f"Director cut rules ({cut_rules.get('avg')} s avg, {cut_rules.get('min')}–{cut_rules.get('max')} s): "
              f"{before} → {len(intervals)} shots, avg {sum(intervals) / max(1, len(intervals)):.2f} s")
    if song_events:
        if (story or {}).get("max_shots"):
            clip_limit = min(clip_limit or 99, int(story["max_shots"]))
        longest = max((source_durations[i] for i in base), default=shot_max)
        intervals, structure_notes = song_structure.apply_rules(
            intervals, song_events, getattr(features, "beats", ()) or (), shot_min, min(shot_max, longest),
            protected, clip_limit)
        for note in structure_notes:
            print(f"Song structure, {note['rule']} {note['from_s']:.2f}–{note['to_s']:.2f} s: "
                  + ("applied" if note["applied"] else f"left out ({note['why']})"))
    if (story or {}).get("single_take"):
        intervals = [length]  # one-scene test (edit_test.py): exactly one shot, no cut
    from . import look as look_mod
    # Hook Intelligence (owner, 1 Dec): "music" moves only the first cut onto the first
    # musical accent (kick / bar) between 0.8 and 2.2 s — the pictures stay as they are.
    if hook_strategy == "music" and len(intervals) > 2:
        from .reach import music_entry_cut
        intervals = song_structure.guard(intervals, music_entry_cut(
            intervals, getattr(features, "kicks", ()) or (), getattr(features, "downbeats", ()) or (),
            max_len=float(cut_rules["max"]) if cut_rules else None), protected)
    # Emotional storytelling (owner, 30 Nov): the payoff slot on the hook / drop, held
    payoff_slot = None
    payoff_info: dict = {}
    if emotion and story and any(e is not None for e in emotion):
        from . import storytelling
        starts_i = [sum(intervals[:i]) for i in range(len(intervals))]
        energies_i = [look_mod.shot_energy(features, a, d) for a, d in zip(starts_i, intervals)]
        hook_at = float(getattr(features, "hook_at", 0.0) or 0.0)
        payoff_slot = storytelling.payoff_index(intervals, hook_at,
                                                energies_i, tuple(story.get("payoff") or storytelling.ARC["payoff"]))
        hold = float(story.get("hold") or storytelling.HOLD_S)
        if cut_rules:
            hold = min(hold, float(cut_rules["max"]))
        if action_mode():
            hold = min(hold, 1.2)  # owner, 11 Dec: the payoff on the peak must not swallow the fast cuts
        if story.get("continuous_payoff") and cut_rules and not action_mode():
            available = max((source_durations[i] for i in base
                             if i < len(emotion) and emotion[i] is not None), default=0.)
            intervals = song_structure.guard(intervals, storytelling.continuous_payoff(
                intervals, payoff_slot, min(hold, available), float(cut_rules["min"]), hook_at), protected)
        else:
            intervals, payoff_slot = storytelling.hold_payoff(
                intervals, payoff_slot, hold, cap=float(cut_rules["max"]) if cut_rules else None,
                protected=protected)
    heard: list[float] | None = None    # Sync V4: accents people really hear in this song part
    if sync_v4.enabled() and not hook_base:
        heard = _heard_accents(audio, features.excerpt_start, length, work)
    if heard and not (story or {}).get("single_take"):
        from . import sync_plan
        planned_cuts = intervals
        intervals = sync_plan.cuts_on_heard(
            intervals, heard, protected, shot_min,
            min(shot_max, max((source_durations[i] for i in base), default=shot_max)), sync_plan.beat_of(features))
        moved = sum(abs(sum(intervals[:i]) - sum(planned_cuts[:i])) > 0.5 / FPS for i in range(1, len(intervals)))
        print(f"Sync V4, cuts: {moved} of {len(intervals) - 1} moved onto an audible accent")
    motion: list[float] | None = None
    from .critic import reference_fit
    fit = reference_fit(dna or [], base)
    opening = None
    if opening_pool:
        # Strongest clip first: the first second decides whether people keep watching.
        motion = [look_mod.motion_score(p) for p in videos]
        early_dims = []
        for path in videos:
            try:
                early_dims.append(probe_dimensions(path))
            except (RuntimeError, ValueError, subprocess.SubprocessError):
                early_dims.append((0, 0))
        pool_open = [i for i in base if i in opening_pool and i not in moment_sources]
        hook_fit = reference_fit(dna or [], pool_open)
        if hook_fit:
            opening_fit = hook_fit
        elif opening_fit:
            from statistics import median
            known = [opening_fit[i] for i in pool_open if i in opening_fit]
            if known and max(known) > min(known):
                neutral = median(known)
                opening_fit = {i: opening_fit.get(i, neutral) for i in pool_open}
        from .reach import special_opening
        opening = special_opening(hook_strategy, pool_open, source_durations, emotion=emotion, dna=dna)
        if opening is None:
            opening = look_mod.strongest_opening(
                pool_open, motion, early_dims, source_durations,
                style_fit=opening_fit, prefer_motion=hook_strategy == "motion" or action_mode())
        if opening is not None:
            base = [opening] + [i for i in base if i != opening]
            no_bookend = set(no_bookend) - {opening}
    if cut_rules and (look or {}).get("group_interlude") and not action_mode():
        from .direction import group_interlude
        intervals = song_structure.guard(intervals, group_interlude(
            intervals, cut_rules, getattr(features, "beats", ()) or (),
            payoff_slot, min((source_durations[i] for i in base), default=0.)), protected)
    from .cinematic import Shot
    motion_on = os.getenv("CARLECOOL_MOTION_MATCH", "true").lower() in ("true", "1", "yes", "on")
    slot_plan: list[str] = []  # Phase 3: dramaturgic function of each slot (for the Creative Plan)
    cinematic = os.getenv("CARLECOOL_PIPELINE", "").strip().lower() == "cinematic"

    def make_board(seed: str, emphasis: dict | None = None):
        payoff_info.clear()
        board = build_storyboard(intervals, [source_durations[i] for i in base], seed=seed,
                                 no_bookend={base.index(i) for i in no_bookend if i in base})
        board = [Shot(base[s.source_index], s.source_offset, s.duration) for s in board]
        if signature_slots and len(base) < len(videos):
            from .signature import place_signature_shots
            board = place_signature_shots(board, source_durations, dict(signature_slots))
        matched_any = False
        # Picture follows the music: calm clips on quiet passages, moving clips on the loud ones.
        if motion_on and len(board) > 3:
            nonlocal motion
            if motion is None:
                motion = [look_mod.motion_score(p) for p in videos]
            starts0 = [sum(sh.duration for sh in board[:i]) for i in range(len(board))]
            energies = [look_mod.shot_energy(features, a, sh.duration) for a, sh in zip(starts0, board)]
            locked = {0, len(board) - 1} | {i for i, sh in enumerate(board) if sh.source_index in reserved}
            matched = None
            if dna and len(dna) == len(videos) and any(dna):
                # Package C (27 Nov): the whole order optimised for visual coherence + music.
                from . import coherence
                kicks = [float(k) for k in (getattr(features, "kicks", ()) or ())]
                hook_at = float(getattr(features, "hook_at", 0.0) or 0.0)
                accents = {i for i, a in enumerate(starts0)
                           if any(abs(a - k) < 0.06 for k in kicks) or (hook_at and abs(a - hook_at) < 0.15)}
                functions = coherence.slot_functions(energies, starts0, accents)
                slot_plan.clear()
                slot_plan.extend(functions)
                matched, _score = coherence.sequence(board, energies, dna, source_durations, locked,
                                                     emphasis=emphasis, accents=accents, functions=functions)
            if matched is None:
                matched = look_mod.match_motion(board, energies, motion, source_durations, locked)
            matched_any = matched != board
            board = matched
        if payoff_slot is not None:
            from . import storytelling
            locked = {0, len(board) - 1} | {i for i, shot in enumerate(board) if shot.source_index in reserved}
            place = storytelling.place_human_moment if moment else storytelling.place_payoff
            board, clip_at_payoff = place(board, payoff_slot, list(emotion or []), source_durations, locked)
            if moment and clip_at_payoff is not None:
                shot = board[payoff_slot]
                room = source_durations[clip_at_payoff] - shot.duration
                offset = room * (0.75 if moment == "gesture" else 0.5)
                board[payoff_slot] = Shot(clip_at_payoff, max(0.0, offset), shot.duration)
            payoff_info.update(slot=payoff_slot, clip=clip_at_payoff,
                               score=(emotion[clip_at_payoff] if clip_at_payoff is not None else None))
            if moment and clip_at_payoff is not None:
                payoff_info["moment"] = moment
        if (story or {}).get("anchor"):
            from . import storytelling
            locked = {0, len(board) - 1} | {i for i, shot in enumerate(board) if shot.source_index in reserved}
            board, anchor_slot = storytelling.anchor_moment(board, source_durations, locked, payoff_slot,
                                                            payoff_info.get("clip"), emotion=emotion)
            if anchor_slot is not None:
                payoff_info["anchor_slot"] = anchor_slot
        sport_scores = (story or {}).get("sport_scores")
        if sport_scores and len(board) >= 5:
            from .storytelling import place_payoff
            locked = {0, len(board) - 1} | {i for i, shot in enumerate(board)
                                           if shot.source_index in reserved}
            if payoff_slot is not None:
                locked.add(payoff_slot)
            board, establishing = place_payoff(board, 1, sport_scores["establishing"],
                                               source_durations, locked)
            if establishing is not None:
                payoff_info["establishing"] = establishing
                locked.add(1)
            resolution_slot = len(board) - 2
            if payoff_slot is None or resolution_slot > payoff_slot:
                board, resolution = place_payoff(board, resolution_slot, sport_scores["resolution"],
                                                 source_durations, locked)
                if resolution is not None:
                    payoff_info["resolution"] = resolution
        people = [i for i in (story or {}).get("people", []) if i in base and i not in moment_sources]
        if people:
            keep = {i for i, sh in enumerate(board) if sh.source_index in reserved}
            keep.update((payoff_slot, payoff_info.get("anchor_slot")))
            if sport_scores:
                keep.update((1, len(board) - 2))
            board, person = include_person(board, people, source_durations, keep)
            if person is not None:
                payoff_info["person_insert"] = person
        return board, matched_any

    seed0 = str(features.excerpt_start)
    storyboard_scores: list[dict] = []
    if dna and len(dna) == len(videos) and any(dna):
        # Package D (27 Nov): three storyboards, scored before rendering; the best is rendered
        # (variant_rank 1 = the second best, for the critic's one re-edit).
        from . import critic, coherence
        boards = []
        _open_tl: dict = {}
        for k, suffix in enumerate(("", "|b", "|c")):
            # three different edits: other clip rotation + another emphasis of the coherence engine
            board, matched_any = make_board(seed0 + suffix, coherence.VARIANTS[k])
            scored = critic.plan_score(board, dna, fit=fit, boost=feedback.get("boost"))
            clip_scores = (story or {}).get("clip_scores")
            if clip_scores:
                # V2 (critic audit 13 Dec: ROC-AUC 0.50 on 118 owner verdicts): an unvalidated
                # aesthetic score never decides alone; the director's measured clip scores
                # (director_scoring) take the rest of the weight.
                from .critic_audit import FEEDBACK_WEIGHT, critic_weight
                w = critic_weight()
                if not w and any(float(v) != 1.0 for v in (feedback.get("boost") or {}).values()):
                    # unvalidated storyboard score: it only carries the owner's own feedback levers
                    w = FEEDBACK_WEIGHT
                known = [(clip_scores[sh.source_index], sh.duration) for sh in board
                         if clip_scores.get(sh.source_index) is not None]
                director_part = (sum(v * d for v, d in known) / sum(d for _v, d in known)) if known else None
                # P1 13 Dec: narrative function of every scene (director_scoring.function_fit)
                from .director_scoring import narrative_score
                narrative = (narrative_score(board, list(slot_plan), story.get("clip_features") or {},
                                             story.get("clip_people"), dna, story.get("dramaturgy"))
                             if story.get("clip_features") and len(slot_plan) == len(board) else None)
                scored = dict(scored, narrative_total=narrative)
                if director_part is not None and narrative is not None:
                    director_part = (1 - NARRATIVE_WEIGHT) * director_part + NARRATIVE_WEIGHT * narrative
                scored = dict(scored, critic_total=scored["total"], director_total=None if director_part is None
                              else round(director_part, 4), critic_weight=w)
                if director_part is not None:
                    scored["total"] = round(w * scored["critic_total"] + (1 - w) * director_part, 4)
            if v3_cfg:
                # Creative Engine V3: the opening of each candidate, measured on its first frame
                from . import opening as opening_mod
                k0 = board[0].source_index
                if k0 not in _open_tl:
                    _open_tl[k0] = look_mod.motion_timeline(videos[k0])
                op = opening_mod.candidate_score(videos[k0], board[0].source_offset, _open_tl[k0])
                if op is not None:
                    opening_report.append({"variant": k, **op})
                    scored = dict(scored, opening=op["score"], before_opening=scored["total"])
                    scored["total"] = round((1 - OPENING_WEIGHT) * scored["total"] + OPENING_WEIGHT * op["score"], 4)
            boards.append((scored["total"], k, board, matched_any, scored, dict(payoff_info), list(slot_plan)))
        boards.sort(key=lambda x: (-x[0], x[1]))
        pick = boards[min(variant_rank, len(boards) - 1)]
        storyboard, motion_matched = pick[2], pick[3]
        payoff_info, slot_plan = pick[5], pick[6]
        storyboard_scores = [dict(b[4], variant=b[1]) for b in boards]
        print("Storyboards: " + ", ".join(f"#{b[1]} {b[0]:.3f}" for b in boards)
              + f" → rendering #{pick[1]}")
    else:
        storyboard, motion_matched = make_board(seed0)
    storyboard = look_mod.frame_exact(storyboard, total_frames, FPS)
    mix_groups = (story or {}).get("mix_groups")
    if mix_groups and not hook_base:
        from . import mixes
        mix = mixes.of((story or {}).get("mix_theme"))
        locked_mix = {0, len(storyboard) - 1}
        if payoff_info.get("slot") is not None:
            locked_mix.add(payoff_info["slot"])
        if hasattr(mix, "stage"):
            storyboard, clip = mix.stage(storyboard, source_durations, mix_groups, base,
                                         payoff_info.get("slot"), emotion or [])
            if clip is not None:
                payoff_info.update(clip=clip, score=emotion[clip])
        storyboard = mix.balance(storyboard, source_durations, mix_groups, base, locked_mix)
    planned_matches: list = []
    if v3_cfg and ("match_cut" in techniques or twist.get("means") == "match_cut") and len(storyboard) > 3:
        # Creative Engine V3: free shots reordered for shape / position / colour matches,
        # measured on decoded frames (vision.py); measured again in the finished Reel below
        from . import sampling
        locked_mc = {0, len(storyboard) - 1} | {i for i, sh in enumerate(storyboard) if sh.source_index in reserved}
        if payoff_info.get("slot") is not None:
            locked_mc.add(payoff_info["slot"])
        storyboard, planned_matches = sampling.match_order(storyboard, videos, source_durations, locked=locked_mc)
        print(f"Match cuts planned: {len(planned_matches)} "
              + ", ".join(f"cut {i + 1} ({s:.2f})" for i, s in planned_matches))
        if twist.get("means") == "match_cut":
            twist["realised"] = bool(planned_matches)
            if not planned_matches:
                twist["reason"] += "; no measured match in this material"
    v2_sync = bool((look or {}).get("cut_rules"))
    motion_on_beat = None
    sync_points: list[float] = []  # output times where a movement impulse was put on the music
    v4 = sync_v4.enabled()
    impulses: dict | None = {} if v4 else None  # Sync V4: accent → (clip, time in the clip)
    sync_dropped: list[dict] = []

    def recheck(stage: str) -> None:
        nonlocal sync_points
        if v4:
            sync_points = sync_v4.recheck(sync_points, impulses, storyboard, stage, sync_dropped,
                                          {i: sync_plan.tempo_of(sh, speeds) for i, sh in enumerate(storyboard)})
    records: dict[int, dict] = {}   # Sync V4: movement and cuts of every clip in the edit
    windows: dict = {}
    speeds: dict = {}               # Sync V4: shot → playback speed 0.92–1.08 (sync_plan.py)
    motion_plan: dict | None = None
    from . import sync_plan
    if v4 and not hook_base:
        from . import clip_motion, clip_windows
        records = {k: r for k in sorted({s.source_index for s in storyboard} | set(base))
                   if (r := clip_motion.for_file(videos[k])) is not None}
        keep = {i for i, sh in enumerate(storyboard) if sh.source_index in reserved}
        storyboard = clip_windows.settle(storyboard, videos, source_durations, records, dna, keep, windows, "plan")
    timelines: dict = {}
    if dna and (os.getenv("CARLECOOL_PIPELINE", "").strip().lower() == "cinematic" or v2_sync):
        # Owner, 28 Nov: movement impulses in the picture land on the kicks.
        # P1 13 Dec: for every V2 director too, on the director's own grid (Dexter kick +
        # snare, Woodkid phrase, Mandler / The Blaze downbeat)
        timelines = {i: look_mod.motion_timeline(p) for i, p in enumerate(videos)}
        if records:
            timelines = {i: clip_windows.without_cuts(tl, records.get(i)) for i, tl in timelines.items()}
        kicks = [float(k) for k in (getattr(features, "kicks", ()) or ())]
        if v2_sync:
            sync = (look.get("cut_rules") or {}).get("sync")
            kicks = sorted(float(k) for k in (
                (list(getattr(features, "kicks", ()) or ()) + list(getattr(features, "snares", ()) or ()))
                if sync == "kick" else
                (list(getattr(features, "downbeats", ()) or ()) + (list(getattr(features, "structure_events", ()) or ())
                                                                    if sync == "phrase" else []))
                or getattr(features, "beats", ()) or ()))
            if v4:  # the cut grid stays the director's; movements land inside the shot
                kicks = sync_v4.motion_grid(features, storyboard)
        locked_now = {0, len(storyboard) - 1} | {i for i, sh in enumerate(storyboard) if sh.source_index in reserved}
        if payoff_info.get("clip") is not None:
            locked_now.add(payoff_info["slot"])
        if action_mode():
            # Owner, 11 Dec: in action mode every free shot shows the most moving stretch of its clip
            storyboard = look_mod.most_active(storyboard, timelines, source_durations, locked_now)
        for drop in song_structure.sure(song_events, "drop"):
            slot = next((i for i in range(1, len(storyboard)) if song_structure.pinned(
                sum(sh.duration for sh in storyboard[:i]), [round(drop["time_s"] * FPS) / FPS])), None)
            if slot is not None:  # the strongest movement on the drop
                fixed = locked_now | {s for s in (payoff_info.get("anchor_slot"), payoff_info.get("slot")) if s is not None}
                if (story or {}).get("sport_scores"):
                    fixed |= {1, len(storyboard) - 2}
                storyboard = song_structure.strongest_at(storyboard, slot, timelines, source_durations, fixed,
                                                         swap=not mix_groups)
        before_align = list(storyboard)
        # keep 0.6 s of source after the shot for the next shot's dissolve tail / slow motion
        from . import formats as formats_mod
        planned_v4 = v4 and not hook_base
        if planned_v4:
            # Sync V4, phase 4: every clear impulse against every accent, for all directors' payoff too
            payoff_slot = payoff_info.get("slot") if payoff_info.get("clip") is not None else None
            tied = {i for i, sh in enumerate(storyboard) if sh.source_index in reserved} - {payoff_slot}
            matched = {k for i, _ in planned_matches for k in (i, i + 1)}
            roles = {s for s in (payoff_info.get("anchor_slot"), payoff_info.get("slot")) if s is not None}
            if (story or {}).get("sport_scores"):
                roles |= {1, len(storyboard) - 2}
            marks = [e["time_s"] for e in song_structure.sure(song_events, "break_end", "drop")]
            clip_views = {
                "samples": lambda k: clip_windows._samples(str(videos[k]), source_durations[k]),
                "best": lambda k: clip_windows.best_of(dna[k], source_durations[k]) if dna and k < len(dna) else None,
                "shown": lambda k, offset, span: clip_motion.shown(videos[k], offset, span),
                "preview": lambda k, offset, span, speed: clip_motion.preview(str(videos[k]), offset, span, speed)}
            music = lambda board: sync_plan.accents(  # noqa: E731
                features, board, _accent_strengths(features), marks,
                float(getattr(features, "hook_at", 0.0) or 0.0) or None, heard)
            plan_motion = lambda board, **how: sync_plan.plan(  # noqa: E731 - used again after format and ending
                board, music(board), records, source_durations, **how, **clip_views,
                calm=song_structure.calm_spans(song_events, length),
                spare=[k for k in base if k not in moment_sources],
                groups=mix_groups,
                coherence=lambda b: _coherence_of(b, dna, len(videos)))
            motion_plan = plan_motion(storyboard, fixed=({0, len(storyboard) - 1} | tied) - {payoff_slot},
                                      keep_clip=matched | roles, payoff=payoff_slot)
            storyboard, sync_points = motion_plan["board"], motion_plan["points"]
            impulses.update(motion_plan["impulses"])
            speeds = motion_plan["speeds"]
            if payoff_slot is not None:
                at = [p for p in sync_points if (w := sync_v4.slot_at(storyboard, p)) and w[0] == payoff_slot]
                if at:
                    payoff_info["motion_accent_s"] = round(at[0], 3)
            print(f"Sync plan: {len(motion_plan['report']['synced'])} shots with a movement on the music, "
                  f"{len(sync_points)} points, {len(speeds)} with a small tempo change, "
                  f"{len(motion_plan['report']['no_clear_impulse'])} without a clear movement (cut sync only)")
            print(f"Sync plan detail: {len(heard or ())} accents heard in {length:.1f} s, not placeable "
                  f"{motion_plan['report']['not_placeable']} (ways, previews: {motion_plan['report']['tried']}), "
                  f"no clear movement {motion_plan['report']['no_clear_impulse']}, exchanged {motion_plan['report']['exchanged']}")
            for slot, reasons in motion_plan["report"]["why"].items():
                print(f"Sync plan, shot {slot}: {reasons}")
        else:
            storyboard = look_mod.align_motion(storyboard, kicks, timelines,
                                               [max(0.0, d - 0.6) for d in source_durations] if v2_sync else source_durations,
                                               locked_now,
                                               gain=formats_mod.SYNC_GAIN if story_format == "perfect_sync" else 1.5)
        motion_on_beat = sum(1 for a, b in zip(before_align, storyboard) if a.source_offset != b.source_offset)
        print(f"Motion peaks on the beat grid: {motion_on_beat} of {len(storyboard)} shots moved")
        if not planned_v4:
            storyboard, sync_points = _refine_sync(storyboard, before_align, kicks, videos, source_durations,
                                                   impulses=impulses)
        if not planned_v4 and (story or {}).get("sport_scores") and payoff_info.get("clip") is not None:
            from .sport_edit import align_action
            slot = payoff_info["slot"]
            shot = storyboard[slot]
            start = sum(sh.duration for sh in storyboard[:slot])
            accents = kicks + list(getattr(features, "downbeats", ()) or ())
            hook = float(getattr(features, "hook_at", 0.0) or 0.0)
            aligned = align_action(shot, start, hook, accents, timelines.get(shot.source_index),
                                   source_durations[shot.source_index])
            if aligned:
                storyboard[slot], accent = aligned
                refined, points = _refine_sync([storyboard[slot]], [None], [accent], [videos[storyboard[slot].source_index]],
                                               [source_durations[storyboard[slot].source_index]], starts=[start],
                                               indices=[0], impulses=impulses)
                storyboard[slot] = Shot(storyboard[slot].source_index, refined[0].source_offset, refined[0].duration)
                sync_points = [p for p in sync_points if abs(p - accent) > 1e-3] + points
                payoff_info["motion_accent_s"] = round(accent, 3)
        recheck("alignment")
    if hook_base:
        # Keep the middle of the comparison edit fixed. Only the opening,
        # its leading cut, and the closing shot needed for the loop can change.
        base_board = [Shot(**item) for item in hook_base]
        first, second = base_board[:2]
        opener = storyboard[0]
        if hook_strategy == "music" and (hook_base_payoff or {}).get("slot") != 1:
            from .reach import music_entry_cut
            durations = music_entry_cut(
                [shot.duration for shot in base_board], getattr(features, "kicks", ()) or (),
                getattr(features, "downbeats", ()) or (),
                max_len=float(cut_rules["max"]) if cut_rules else None)
        else:
            durations = [first.duration, second.duration]
        first_duration = round(durations[0] * FPS) / FPS
        second_duration = first.duration + second.duration - first_duration
        storyboard = [
            Shot(opener.source_index, min(opener.source_offset, max(
                0.0, source_durations[opener.source_index] - first_duration)), first_duration),
            Shot(second.source_index, min(second.source_offset, max(
                0.0, source_durations[second.source_index] - second_duration)), second_duration),
            *base_board[2:],
        ]
        payoff_info = dict(hook_base_payoff or {})
        if payoff_info.get("clip") is not None and payoff_info["slot"] < len(storyboard):
            payoff_info["clip"] = storyboard[payoff_info["slot"]].source_index
        # The new hook may already be the penultimate shot. Reuse the old opening
        # there instead of letting seal_loop swap a shot in the fixed comparison middle.
        if (len(storyboard) >= 5 and storyboard[-2].source_index == opener.source_index
                and first.source_index not in (opener.source_index, storyboard[-3].source_index)
                and storyboard[-2].duration <= source_durations[first.source_index]
                and payoff_info.get("slot") != len(storyboard) - 2):
            storyboard[-2] = Shot(first.source_index, 0., storyboard[-2].duration)
        opening = opener.source_index
        recheck("hook comparison")
    final_coherence = None
    material_coherence = None
    if dna and len(dna) == len(videos):
        from . import coherence
        final_coherence = coherence.reel_coherence(storyboard, dna)
        material_coherence = coherence.pool_coherence(dna, {s.source_index for s in storyboard})
    format_info = {"format": story_format, "applied": False} if story_format else None
    if story_format and not hook_base:
        storyboard, format_info, sync_points = _apply_format(
            story_format, storyboard, payoff_info, features, videos, source_durations, timelines,
            {i for i, sh in enumerate(storyboard) if sh.source_index in reserved}, sync_points,
            impulses=impulses)
        recheck("story format")
    ending_clip = None
    if (story or {}).get("ending_fit"):
        from .direction import choose_ending
        locked_end = {0} | {i for i, sh in enumerate(storyboard) if sh.source_index in reserved}
        if payoff_info.get("slot") is not None:
            locked_end.add(payoff_info["slot"])
        on_music = {w[0] for p in sync_points if (w := sync_v4.slot_at(storyboard, p)) is not None} if v4 else set()
        storyboard, ending_clip = choose_ending(storyboard, story["ending_fit"], source_durations, locked_end, on_music)
        recheck("ending")
    before_seal = list(storyboard)
    storyboard, loop_sealed = look_mod.seal_loop(storyboard, source_durations)
    if (format_info or {}).get("format") == "unfinished_action" and format_info.get("applied"):
        from . import formats as formats_mod
        if not formats_mod.tease_intact(storyboard, format_info):
            # the loop seam would have moved the opening past the action: the open question
            # matters more than the seamless seam
            storyboard, loop_sealed = before_seal, False
            print("Format: loop seam left open so the opening keeps the action unresolved")
    recheck("loop seam")
    staged = storyboard
    if mix_groups and not hook_base and hasattr(mix, "stage"):
        # format, ending and loop seam may have moved the payoff or put a clip next to itself
        staged, clip = mix.stage(storyboard, source_durations, mix_groups, base, payoff_info.get("slot"),
                                 emotion or [], {(format_info or {}).get("resolution_slot")})
        if clip is not None:
            payoff_info.update(clip=clip, score=emotion[clip])
    if mix_groups and not hook_base and (staged != storyboard or not mix.ratio(storyboard, mix_groups)["ok"]):
        # The story format, the ending and the loop seam change clips after the first balance
        # (run 51162360283: 44 % ballet). Same cut times; opening, ending and payoff stay.
        locked_mix = {0, len(storyboard) - 1} | {s for s in (
            payoff_info.get("slot"), (format_info or {}).get("resolution_slot")) if s is not None}
        before_mix = list(storyboard)
        storyboard = mix.balance(staged, source_durations, mix_groups, base, locked_mix, reuse=True)
        t = 0.0
        for old, new in zip(before_mix, storyboard):
            if old != new:  # the movement placed on the music went with the old take
                sync_points = [p for p in sync_points if not t <= p < t + old.duration]
            t += old.duration
        print(f"{mix.LABEL} rebalanced after format and loop:", mix.ratio(storyboard, mix_groups))
        recheck("mix balance")
    if motion_plan and not hook_base:
        # The story format, the ending and the loop seam put other clips into some shots: those shots are
        # planned once more, with their clip as it is now. Everything already on the music stays.
        done = {w[0] for p in sync_points if (w := sync_v4.slot_at(storyboard, p)) is not None}
        stay = done | {0, len(storyboard) - 1} | {i for i, sh in enumerate(storyboard) if sh.source_index in reserved}
        stay |= {s for s in (payoff_info.get("slot"), (format_info or {}).get("resolution_slot")) if s is not None}
        again = plan_motion(storyboard, fixed=stay, keep_clip=set(range(len(storyboard))))
        storyboard = again["board"]
        sync_points = sorted(sync_points + again["points"])
        impulses.update(again["impulses"])
        speeds.update(again["speeds"])
        motion_plan["report"]["second_pass"] = again["report"]["synced"]
        recheck("second pass")
        # First and last shot last of all: their clips are final now. An opening that a format or a hook
        # moment has fixed stays as it is; the first picture must not get weaker than it was.
        if not ((format_info or {}).get("applied") and (format_info or {}).get("format") == "unfinished_action"):
            from . import opening as opening_mod
            first, tail = storyboard[0], len(storyboard) - 1
            free_ends = [i for i in (0, tail) if storyboard[i].source_index not in reserved and i not in done
                         and i != payoff_info.get("slot")]
            if loop_sealed and len(free_ends) < 2:
                free_ends = []
            seen_opening = lambda sh: (opening_mod.candidate_score(  # noqa: E731
                videos[sh.source_index], sh.source_offset, timelines.get(sh.source_index)) or {}).get("score", 0.0)
            before = seen_opening(first) if free_ends else 0.0
            outer = sync_plan.ends(storyboard, music(storyboard), records, source_durations, free_ends,
                                   sealed=loop_sealed, allow=lambda sh: seen_opening(sh) >= before - OPENING_LOSS,
                                   **clip_views)
            storyboard = outer["board"]
            sync_points = sorted(sync_points + outer["points"])
            impulses.update(outer["impulses"])
            motion_plan["report"]["ends"] = outer["synced"]
            print(f"Sync plan, first and last shot: {len(outer['synced'])} of {len(free_ends)} free ones on the music "
                  f"{outer['synced']}")
            recheck("first and last shot")
    if records:
        kept_slots = {i for i, sh in enumerate(storyboard) if sh.source_index in reserved}
        kept_slots |= {w[0] for p in sync_points if (w := sync_v4.slot_at(storyboard, p)) is not None}
        if (format_info or {}).get("applied"):   # the format chose these moments
            kept_slots |= {0, len(storyboard) - 1, payoff_info.get("slot")}
        storyboard = clip_windows.repair(storyboard, videos, source_durations, records, kept_slots, loop_sealed, windows)
        recheck("clip windows")
        if windows.get("moved") or windows["across_a_cut"]:
            print(f"Clip windows: {len(windows.get('moved') or [])} moved, "
                  f"{len(windows['across_a_cut'])} still across a cut of the clip")
    # Creative Engine V3: sampling techniques of the duo (and a twist that needs one). Never
    # on a shot whose movement was put on the music, never on the loop seam or the format's
    # tease / resolution: the measured sync cannot get worse.
    sampling_plan = {"effects": {}, "skipped": {}}
    force = twist.get("means") if twist.get("means") in ("reverse", "stutter") else None
    if v3_cfg and (set(techniques) - {"match_cut"} or force):
        from . import sampling
        st_now = [sum(sh.duration for sh in storyboard[:i]) for i in range(len(storyboard))]
        locked_fx = {0, len(storyboard) - 1} | {i for i, sh in enumerate(storyboard) if sh.source_index in reserved}
        anchors = {i: p for i in range(len(storyboard)) for p in sync_points
                   if st_now[i] - 1e-3 <= p < st_now[i] + storyboard[i].duration}
        if payoff_info.get("motion_accent_s") is not None and payoff_info.get("slot") is not None:
            locked_fx.add(payoff_info["slot"])
        if (format_info or {}).get("resolution_slot") is not None:
            locked_fx.add(format_info["resolution_slot"])
        locked_fx |= {i for i, sh in enumerate(storyboard) if sh in speeds}   # a frame plan needs real time
        if v4:   # run 51536777845: a stutter jumps back every 244 ms and hides the movement on the accent
            locked_fx |= set(anchors)
        for sh in storyboard:
            if sh.source_index not in timelines:
                timelines[sh.source_index] = look_mod.motion_timeline(videos[sh.source_index])
        sampling_plan = sampling.plan(storyboard, features, timelines, source_durations,
                                      [t for t in techniques if t != "match_cut"], fps=FPS, locked=locked_fx,
                                      max_share=float((v3_cfg.get("editing_grammar") or {}).get("max_effect_share") or 0.0),
                                      force=force, anchors=anchors,
                                      no_freeze={payoff_info["slot"]} if payoff_info.get("slot") is not None else set(),
                                      # the same Reel always gets the same turn, the next one another
                                      turn=zlib.crc32(repr([(sh.source_index, round(sh.source_offset, 2))
                                                            for sh in storyboard]).encode()),
                                      luma={i: float(d["luma"]) for i, d in enumerate(dna or [])
                                            if d and d.get("luma") is not None},
                                      source_fps=lambda k, at, span: look_mod.distinct_fps(videos[k], at, span))
        for i, eff in sorted(sampling_plan["effects"].items()):
            print(f"Sampling, shot {i + 1}: {eff['kind']} – {eff['reason']}")
        for t, why in sampling_plan["skipped"].items():
            print(f"Sampling {t}: not used ({why})")
        if force:
            twist["realised"] = any(e["kind"] == force for e in sampling_plan["effects"].values())
            if not twist["realised"]:
                twist["reason"] += f"; no shot for {force}"
    effects = sampling_plan["effects"]
    effect_checks: list[dict] = []
    corrections: list[dict] = []  # V3 correction passes (short parts), reported in the stats
    from .grading import cover_luts
    from .grading import reference_stats
    luts = cover_luts(cover, videos, work, reference=reference_stats(ref_world))
    level = analog / 100.0
    saturation = 1.0 - 0.25 * level
    contrast = 1.0 - 0.07 * level
    grain = int(round(6 * level))
    if look and grain:
        grain += int(look.get("grain_boost") or 0)  # 35 mm texture is part of both style worlds
    if grain_extra:
        grain = max(0, grain + int(grain_extra))  # trend variant B recipe (e.g. warm grain)
    card = None
    card_seconds = 0.0
    if title_card is not None:
        from .titlecard import (COVER_CARD_SECONDS, TITLE_SECONDS, make_cover_card,
                                make_title_card)
        if cover is not None and os.getenv("CARLECOOL_COVER_ENDCARD", "true").lower() in ("true", "1", "yes", "on"):
            card = make_cover_card(Path(cover), title_card[0], title_card[1], width, height,
                                   work / "cover_card.png")
            card_seconds = COVER_CARD_SECONDS if card is not None else 0.0
        if card is None:
            card = make_title_card(title_card[0], title_card[1], width, height, work / "title_card.png")
            card_seconds = TITLE_SECONDS
    card_start = max(0.0, length - card_seconds) if card is not None else None
    # Owner feedback: the cover belongs at the END only. The loop stays seamless through the
    # audio crossfade and a hard cut on the downbeat back to shot 1.
    # Preview image on Instagram/TikTok. Owner feedback: with the cover frame as preview the
    # platforms showed the cover BEFORE the video started. Default: the first image.
    thumbnail = os.getenv("CARLECOOL_THUMBNAIL", "start").strip().lower()
    if thumbnail == "cover" and card is not None:
        cover_frame_ms = int(round(max(0.0, length - CARD_OUT - 0.6) * 1000))
    else:
        cover_frame_ms = 0
    # Content-aware 9:16 reframing for landscape sources (decoded once per source).
    from . import reframe
    dims = []
    for path in videos:
        try:
            dims.append(probe_dimensions(path))
        except (RuntimeError, ValueError, subprocess.SubprocessError):
            dims.append((0, 0))
    samples: dict[int, object] = {}
    reframed = 0
    text_report: list[dict] = []  # burned-in text per shot (burnin.py)
    burn_cache: dict = {}
    framed = 0
    files = []
    shot_start = 0.0
    starts = [sum(s.duration for s in storyboard[:i]) for i in range(len(storyboard))]
    # The look (incl. the night director's 16mm B/W share and step-printing) comes from
    # the Creative Director file (directors/*.json), see style.look().
    from .direction import is_mono
    mono = [is_mono(dna[s.source_index]) if dna and s.source_index < len(dna) else None for s in storyboard]
    fps_cache: dict[int, float] = {}
    slowable = None
    if (look or {}).get("slowmo_share"):
        for s in storyboard:
            if s.source_index not in fps_cache:
                fps_cache[s.source_index] = look_mod.probe_fps(videos[s.source_index])
        slowable = [look_mod.slowmo_factor(float(look.get("slowmo") or 1.0), fps_cache[s.source_index], FPS) > 1.0
                    for s in storyboard]
        if (story or {}).get("mix_theme") == "blur_club":
            # slow motion stretches the way to the movement: a shot synced to the music stays in real time
            at = [sum(sh.duration for sh in storyboard[:k]) for k in range(len(storyboard))]
            slowable = [ok and not any(a <= p < a + sh.duration for p in sync_points)
                        for ok, a, sh in zip(slowable, at, storyboard)]
    shot_look = look_mod.plan_look(look, features, starts, [s.duration for s in storyboard],
                                   seed=f"{features.excerpt_start}|{os.getenv('GITHUB_RUN_ID', '')}", mono=mono,
                                   slowable=slowable)
    for item in shot_look:  # frame-exact transitions keep the cuts on the beat grid
        item["dissolve_in"] = round(item["dissolve_in"] * FPS) / FPS
    from . import reach
    if motion is None:
        motion = [look_mod.motion_score(p) for p in videos]
    reach_fx = reach.plan(ref_world, features, starts, [s.duration for s in storyboard], shot_look,
                          motion=[motion[s.source_index] for s in storyboard],
                          strategy=reach.picture_strategy(hook_strategy))
    if loop_sealed and len(storyboard) > 1:
        reach_fx[-1].update(zoom=None, flash=0.0)  # loop seam: last frame = first frame
    if motion_plan:
        # Sync V4: a push that starts fast adds its own speed to the shot and pulls the movement up to 0.1 s
        # forward; the same zoom at an even pace leaves it on its accent
        for i in {w[0] for p in sync_points if (w := sync_v4.slot_at(storyboard, p)) is not None}:
            if reach_fx[i]["zoom"] and reach_fx[i]["zoom"][0] == "push":
                reach_fx[i]["zoom"] = ("in", reach_fx[i]["zoom"][1])
    specials = None
    pan_signs = {}
    if look and look.get("transitions"):
        from .direction import cap_specials, whip_candidate as direction_whip
        whip_ok = {i for i, s in enumerate(storyboard)
                   if dna and s.source_index < len(dna) and direction_whip(dna[s.source_index])}
        dark_cuts = set()
        if look.get("match_transitions") and dna:
            from .direction import match_transitions
            pan_signs, dark_cuts = match_transitions(storyboard, dna, shot_look, reach_fx, look["transitions"])
            whip_ok = set(pan_signs)
        specials = cap_specials(shot_look, reach_fx, starts, [s.duration for s in storyboard], look,
                                float(getattr(features, "hook_at", 0.0) or 0.0),
                                snares=[float(t) for t in (getattr(features, "snares", ()) or ())],
                                kicks=[float(t) for t in (getattr(features, "kicks", ()) or ())],
                                whip_ok=whip_ok, dark_cuts=dark_cuts)
        if (v3_cfg.get("editing_grammar") or {}).get("freeze_flash") and "flash" in look["transitions"]:
            # a frozen picture lit like a flash photo; it counts as one of the director's special moments
            top = (look.get("special_per_20s") or [0, 99])[1]
            room = float(top) * length / 20.0 + 1e-6 - sum((specials or {}).values())
            for i, eff in effects.items():
                if eff["kind"] == "freeze" and eff.get("hit_s") is not None and room >= 1:
                    eff["flash"] = float((reach.FX.get(v3_director) or reach.DEFAULT).get("flash") or 0.12)
                    specials["flash"] = specials.get("flash", 0) + 1
                    room -= 1
        print(f"Director transitions: {specials or 'hard cuts only'} (cap {look.get('special_per_20s')} per 20 s)")
    for i in range(1, len(storyboard)):  # Sync V4: a hard cut on the end of a break and on the drop
        if song_structure.pinned(starts[i], protected) and shot_look[i]["dissolve_in"]:
            shot_look[i]["dissolve_in"] = 0.0
            if specials and specials.get("dissolve"):
                specials["dissolve"] -= 1
    if motion_plan:   # Sync V4: a movement near the end of its clip leaves no source for a dissolve
        for i in range(1, len(storyboard)):
            before = storyboard[i - 1]
            left = source_durations[before.source_index] - before.source_offset - before.duration * speeds.get(before, 1.0)
            if shot_look[i]["dissolve_in"] > max(0.0, left) + 1e-3:
                shot_look[i]["dissolve_in"] = 0.0
                if specials and specials.get("dissolve"):
                    specials["dissolve"] -= 1
    from . import hooktext
    sport_text = bool((story or {}).get("sport_scores"))
    # Owner, 28 Nov: the text line leaves on a musical "one" (the first downbeat after 2 s)
    hook_until = hooktext.HOOK_SECONDS
    if cinematic:
        downs = [float(d) for d in (getattr(features, "downbeats", ()) or ()) if 2.0 <= float(d) <= 3.4]
        if downs:
            hook_until = downs[0]
    cues = hooktext.word_cues(hook_text, features.beats, hook_until) if sport_text else []
    word_layers = []
    for number, (word, start, end) in enumerate(cues):
        png = hooktext.make_png(word, width, height, work / f"word_{number}.png", sport=True)
        if png is None:
            word_layers.clear()
            break
        word_layers.append((png, start, end))
    signature_png = None
    if title_card and hooktext.signature_enabled():
        signature_png = hooktext.make_signature_png(title_card[0], title_card[1], width, height,
                                                    work / "signature.png")
    hook_png = None
    if hook_text and not word_layers:
        hook_png = hooktext.make_png(hook_text, width, height, work / "hook_text.png", sport=sport_text)
    leak = None
    if any(item["leak"] for item in shot_look):
        leak = look_mod.make_light_leak(width, height, work / "light_leak.png")
    gate = None
    if look_mod.film_gate_on(look, f"{features.excerpt_start}|{os.getenv('GITHUB_RUN_ID', '')}"):
        gate = look_mod.make_film_gate(width, height, work / "film_gate.png")
        print("Look: Super 8 film gate")
    slowed = 0
    bw_shots = 0
    punched = 0
    leaks = 0
    zoomed = 0
    flashes = 0
    whips = 0
    applied: list[dict] = []
    sync_retimed: list[int] = []   # Sync V4: slowed shots whose offset was computed again
    sync_realtime: list[int] = []  # ... and shots kept in real time for their movement
    axial = bool((look or {}).get("axial_framing"))
    order = list(range(len(storyboard)))
    beat_zooms: list[dict] = []    # Sync V4: small zooms on the beat (beat_zoom.py)
    zoom_grid = music(storyboard) if motion_plan else {}
    calm_parts = song_structure.calm_spans(song_events, length)
    takes: dict[int, list] = {}    # Sync V4: per shot the placements rendered so far and what they showed
    for turn, index in enumerate(order):
        shot = storyboard[index]
        lists = (applied, text_report, corrections, effect_checks, sync_retimed, sync_realtime, sync_dropped, beat_zooms)
        undo = [len(x) for x in lists], (framed, reframed, punched, zoomed, slowed, bw_shots, flashes, leaks, whips)
        styling = shot_look[index]
        source = videos[shot.source_index]
        applied.append({"slowmo": False, "bw": bool(styling.get("bw"))})
        aligned_action = (payoff_info.get("motion_accent_s") is not None and index == payoff_info["slot"]) \
            or index in effects  # a sampling effect keeps real time (its frame plan is exact)
        tempo = small = sync_plan.tempo_of(shot, speeds)   # real time without a Sync V4 plan
        if small != sync_v4.REAL_TIME:
            pass   # two movements on two accents: neither slow motion nor a ramp
        elif styling["slowmo"] > 1.0 and not aligned_action:
            if shot.source_index not in fps_cache:
                fps_cache[shot.source_index] = look_mod.probe_fps(source)
            tempo = (look_mod.slowmo_factor(styling["slowmo"], fps_cache[shot.source_index], FPS), False)
        elif not aligned_action and cinematic and len(slot_plan) == len(storyboard) and slot_plan[index] in ("climax", "accent"):
            # Owner, 28 Nov: speed ramp on the accent — the first 0.4 s at half speed, then
            # real time; only real high-frame-rate footage (no duplicated frames).
            if shot.source_index not in fps_cache:
                fps_cache[shot.source_index] = look_mod.probe_fps(source)
            if fps_cache[shot.source_index] >= 47:
                tempo = sync_v4.RAMP
        if v4 and tempo != sync_v4.REAL_TIME and small == sync_v4.REAL_TIME:
            wanted = tempo
            shot, tempo = sync_v4.retime(shot, starts[index], sync_points, impulses, wanted,
                                         source_durations[shot.source_index],
                                         shot_look[index + 1]["dissolve_in"] if index + 1 < len(storyboard) else 0.0)
            if motion_plan and tempo == wanted and not sync_plan.clear_in_slow_motion(
                    shot, starts[index], sync_points, tempo,
                    lambda k, offset, span, speed: clip_motion.preview(str(videos[k]), offset, span, speed)):
                shot, tempo = storyboard[index], sync_v4.REAL_TIME
            if tempo != wanted:
                sync_realtime.append(index + 1)
                print(f"Sync, shot {index + 1}: kept in real time, the movement cannot be placed in slow motion")
            elif shot != storyboard[index]:
                sync_retimed.append(index + 1)
                print(f"Sync, shot {index + 1}: offset {storyboard[index].source_offset:.2f} → "
                      f"{shot.source_offset:.2f} s, the slowed movement stays on the accent")
            storyboard[index] = shot
        src_w, src_h = dims[shot.source_index]
        smart = None
        # Low-resolution landscape (e.g. 640x480 archive film): a 9:16 crop would be
        # upscaled ~4x and look mushy. Show it full-width over a blurred copy instead.
        if src_w > src_h > 0 and width / max(1.0, src_h * 9 / 16) > FRAMED_UPSCALE_LIMIT:
            smart = [f"split=2[fa{index}][fb{index}];"
                     f"[fa{index}]scale={width}:{height}:force_original_aspect_ratio=increase,"
                     f"crop={width}:{height},boxblur=24:2,eq=brightness=-0.12:saturation=0.8[bg{index}];"
                     f"[fb{index}]scale={width}:-2:flags=lanczos[fg{index}];"
                     f"[bg{index}][fg{index}]overlay=(W-w)/2:(H-h)/2"]
            framed += 1
        if smart is None and os.getenv("CARLECOOL_SMART_CROP", "true").lower() in ("true", "1", "yes", "on") \
                and reframe.needs_reframe(src_w, src_h):
            try:
                if shot.source_index not in samples:
                    samples[shot.source_index] = reframe.FrameSamples.decode(source, src_w, src_h)
                if loop_sealed and index in (0, len(storyboard) - 1):
                    # One fixed window for both halves of the loop seam (no jump in framing).
                    last, first = storyboard[-1], storyboard[0]
                    span = reframe.plan_crop(samples[shot.source_index], last.source_offset,
                                             last.duration + first.duration, axial=axial)
                    x = (span.x_start + span.x_end) // 2
                    crop = reframe.Crop(span.width, x, x)
                    text_range = (last.source_offset, last.duration + first.duration)
                else:
                    crop = reframe.plan_crop(samples[shot.source_index], shot.source_offset, shot.duration,
                                             axial=axial)
                    text_range = (shot.source_offset, shot.duration)
                crop = _text_free(crop, source, text_range, src_w, src_h, height, index, text_report)
                if text_report and text_report[-1]["shot"] == index + 1 \
                        and text_report[-1]["action"] == "unresolved" \
                        and not (loop_sealed and index in (0, len(storyboard) - 1)):
                    moved = _text_free_moment(source, shot, source_durations[shot.source_index],
                                              samples[shot.source_index], src_w, src_h, height, axial,
                                              burn_cache, None if not records else lambda o: clip_windows.acceptable(
                                                  o, shot.duration, records.get(shot.source_index),
                                                  clip_windows._samples(str(source), source_durations[shot.source_index])))
                    if moved is not None:
                        shot, crop = moved
                        storyboard[index] = shot
                        if small != sync_v4.REAL_TIME:
                            tempo = small = sync_v4.REAL_TIME   # the movement is gone, so is its tempo
                        text_report[-1].update(action="moved", offset=round(shot.source_offset, 2))
                        print(f"Text in picture, shot {index + 1}: moved to {shot.source_offset:.1f} s of the clip")
                        if v4:
                            here = [p for p in sync_points if starts[index] - 1e-3 <= p < starts[index] + shot.duration - 1e-3]
                            kept = sync_v4.recheck(here, impulses, storyboard, "text avoidance", sync_dropped, {index: tempo})
                            sync_points = [p for p in sync_points if p not in here or p in kept]
                smart = [reframe.crop_filter(crop, src_h, shot.duration),
                         f"scale={width}:{height}:flags=lanczos"]
                reframed += 1
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                print("Smart crop unavailable; centre crop:", type(exc).__name__)
        if smart is None and src_w > 0 and src_h > 0 and not reframe.needs_reframe(src_w, src_h):
            # portrait / near-9:16 sources get the same text check on their centre window
            cw = min(src_w - src_w % 2, int(round(src_h * reframe.TARGET_ASPECT / 2)) * 2)
            if cw >= 2:
                centre = reframe.Crop(cw, (src_w - cw) // 2, (src_w - cw) // 2)
                fixed = _text_free(centre, source, (shot.source_offset, shot.duration), src_w, src_h,
                                   height, index, text_report)
                if fixed != centre:
                    smart = [reframe.crop_filter(fixed, src_h, shot.duration),
                             f"scale={width}:{height}:flags=lanczos"]
        chain = list(smart or [f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos",
                               f"crop={width}:{height}"])
        if hdr_sources and shot.source_index in hdr_sources:
            # Phase 4: HDR (PQ / HLG) stock → SDR BT.709 before any grade (else washed-out colour)
            chain = [hdr_to_sdr(hdr_sources[shot.source_index])] + chain
        fx = reach_fx[index]
        punch = styling["punch_in"] and not (src_w > src_h > 0 and chain and chain[0].startswith("split"))
        if punch:
            punched += 1  # peaks get closer, not busier
        axial_move = axial and fx["zoom"] and not punch
        if not axial_move and (fx["zoom"] or punch):
            # Phase 4 (audit E2): punch-in and push / drift are ONE per-frame scale + crop
            # (the punch-in no longer adds its own crop + rescale).
            chain += reach.zoom_filters(fx["zoom"] or ("hold", 0.0), shot.duration, width, height,
                                        base=1.111 if punch else 1.0)
            zoomed += 1 if fx["zoom"] else 0
        chain.append("setsar=1")
        speed = tempo[0]
        if tempo != sync_v4.REAL_TIME:
            chain.append(sync_v4.tempo_filter(tempo))
            if small == sync_v4.REAL_TIME:
                slowed += 1
                applied[-1]["speed_ramp" if tempo[1] else "slowmo"] = True
        if index in effects and effects[index]["kind"] == "impact_ramp":
            from . import sampling
            chain.append(sampling.time_filter(effects[index]))
            applied[-1]["speed_ramp"] = True
        if not aligned_action and look and look.get("step_print") and index % 3 == 2 and 0 < index < len(storyboard) - 1:
            chain.append("fps=12")  # step-printing: every frame held twice
        # A shot that starts between two source frames began one frame too late in ffmpeg: everything in
        # it was shown up to 47 ms early. start_time=0 keeps the clock (Sync V4 only).
        chain.append(f"fps={FPS}:start_time=0" if v4 else f"fps={FPS}")
        pulses = []
        if motion_plan and index not in effects and not any(
                shot_start - 1e-3 <= p < shot_start + shot.duration - 1e-3 for p in sync_points):
            # Sync V4: the clip brings no movement onto the music here, so the picture itself does
            pulses = beat_zoom.plan(shot_start, shot.duration, zoom_grid, calm_parts, beat_zoom.amount_for(v3_director))
            beat_zooms.extend(dict(p, shot=index + 1) for p in pulses)
        if axial_move or pulses:
            chain.append(reframe.axial_filter(fx["zoom"] if axial_move else None, shot.duration, FPS,
                                              beat_zoom.expression(pulses)))
            zoomed += 1 if axial_move else 0
        if CLEAN_UP:
            # Light spatial + temporal denoise BEFORE the look: removes the stock clips'
            # compression noise/blocking, so the film grain is not stacked on artefacts.
            chain.append(DENOISE)
        lut = luts[shot.source_index]
        if lut is not None:
            chain.append(f"lut3d=file={_filter_path(lut)}:interp=tetrahedral")
        if cinematic and dna and index > 0:
            chain += shot_match(dna, storyboard[index - 1].source_index, shot.source_index)
        chain.append(f"eq=saturation={saturation:.3f}:contrast={contrast:.3f}:gamma=1.015"
                     + (f":brightness={styling['brightness']:.4f}" if styling["brightness"] else ""))
        chain.extend(style_grade or [])
        if look and look.get("gate_weave") and not (loop_sealed and index in (0, len(storyboard) - 1)):
            # Super 8 gate weave: the frame drifts by a few pixels (crop + rescale).
            ph = index * 2.3
            chain += [f"crop=iw*0.985:ih*0.985:'(iw-ow)/2+(iw-ow)/2*sin(t*5.3+{ph:.1f})*0.8'"
                      f":'(ih-oh)/2+(ih-oh)/2*sin(t*3.7+{ph:.1f})*0.8'",
                      f"scale={width}:{height}:flags=lanczos", "setsar=1"]
        if look and look.get("home_movie_flicker") and not styling.get("bw"):
            # Gentle Super 8 exposure flicker (two incommensurate sines, phase per shot).
            ph = index * 1.7
            chain.append(f"eq=brightness='0.012*sin(t*37+{ph:.1f})+0.008*sin(t*13.7+{ph:.1f})':eval=frame")
        if styling.get("bw"):
            # Documentary black-and-white moment (Lana references): neutral grey, a touch of contrast.
            chain += ["hue=s=0", f"eq=contrast={styling.get('bw_contrast', 1.08):.2f}:brightness=0.01"]
            bw_shots += 1
        if look and look.get("chroma_shift") and not styling.get("bw"):
            # Owner's guide (27 Nov): slight chromatic aberration of old lenses / VHS.
            px = int(look["chroma_shift"]) * width // 1080 or 1
            chain.append(f"rgbashift=rh={px}:bh=-{px}:edge=smear")
        if shot.source_index in soft_sources:
            # 25 Nov: modern digital stock is much crisper than the archive films; a slight
            # softening puts both on the same "film" (no extra sharpening for it).
            chain.append(SOFTEN)
        elif CLEAN_UP:
            chain.append(SHARPEN)  # gentle, luma only, after the grade
        if FILM_TEXTURE:
            chain.append(halation_filter(index))
        if fx["flash"]:
            chain += reach.flash_filter(fx["flash"])  # film-splice flash on the beat
            flashes += 1
        if styling.get("whip_in"):
            chain += reach.whip_filter(width, height, pan_signs.get(index - 1, 1))  # Dexter: whip pan into the shot
            whips += 1
        if grain:
            chain.append(grain_filter(grain, index))
        if index in effects and effects[index]["kind"] != "split_screen":
            # Creative Engine V3: the finished frames (grade, grain, flash) are sampled, so a
            # stutter repeats the exact picture and a freeze holds it; text overlays stay steady
            from . import sampling
            tail_n = shot_look[index + 1]["dissolve_in"] if index + 1 < len(storyboard) else 0.0
            chain += sampling.filters(effects[index], FPS, max(1, round((shot.duration + tail_n) * FPS)),
                                      width, height)
        # Outgoing shot runs on under the next shot's dissolve (total length unchanged).
        tail = shot_look[index + 1]["dissolve_in"] if index + 1 < len(storyboard) else 0.0
        part = work / f"clip_{index:03}.mp4"
        # Seek before input; -stream_loop is only a last resort for sources shorter than the shot.
        needed = (shot.duration + tail) / speed
        loop = ["-stream_loop", "-1"] if source_durations[shot.source_index] - shot.source_offset < needed else []
        inputs = [*loop, "-ss", f"{shot.source_offset:.3f}", "-i", str(source)]
        shot_end = shot_start + shot.duration
        overlays = []  # (input args, per-input filter, overlay options)
        if index in effects and effects[index]["kind"] == "split_screen":
            from . import sampling
            eff = effects[index]
            overlays += sampling.split_overlays(eff, source, videos[eff["partner"]], shot.source_offset, FPS,
                                                width, height,
                                                [f"eq=saturation={saturation:.3f}:contrast={contrast:.3f}"]
                                                + list(style_grade or [])
                                                # a black-and-white shot stays black and white in both bands
                                                + (["hue=s=0"] if styling.get("bw") else []))
        if styling["leak"] and leak is not None:
            # Warm light leak blooming in and out at the start of the shot (Lana).
            flip = "hflip," if index % 2 else ""
            overlays.append((["-loop", "1", "-framerate", str(FPS), "-i", str(leak)],
                             f"format=rgba,{flip}fade=t=in:st=0:d=0.25:alpha=1,fade=t=out:st=0.45:d=0.5:alpha=1",
                             "overlay=0:0"))
            leaks += 1
        if gate is not None:
            # Super 8 film gate (owner, 8 Dec): the picture sits in a rounded, vignetted
            # window on black; hook text and cover card stay full size above it.
            overlays.append((["-loop", "1", "-framerate", str(FPS), "-i", str(gate)], "format=rgba", "overlay=0:0"))
        for word_png, start, end in word_layers:
            if start < shot_end and end > shot_start:
                # The overlay clock restarts at each cut. Use half-open bounds at word changes.
                begin = max(0.0, start - shot_start)
                stop = end - shot_start
                overlays.append((["-loop", "1", "-framerate", str(FPS), "-i", str(word_png)],
                                 "format=rgba", f"overlay=0:0:enable='gte(t,{begin:.5f})*lt(t,{stop:.5f})'"))
        if signature_png is not None and shot_start < hooktext.SIGNATURE_UNTIL - 0.05:
            # Carl E Cool signature (owner, 16 Dec) over the first ~2 s, across the first shots
            sig_in = hooktext.SIGNATURE_FROM - shot_start
            sig_end = hooktext.SIGNATURE_UNTIL - shot_start
            fade_in = f",fade=t=in:st={max(0.0, sig_in):.3f}:d=0.3:alpha=1" if sig_in >= 0 else ""
            overlays.append((["-loop", "1", "-framerate", str(FPS), "-i", str(signature_png)],
                             f"format=rgba{fade_in},fade=t=out:st={max(0.0, sig_end - 0.35):.3f}:d=0.35:alpha=1",
                             f"overlay=0:0:enable='lt(t,{sig_end:.3f})'"))
        if hook_png is not None and shot_start < hook_until - 0.05:
            # Text hook over the first ~2.6 s (A/B test, 25 Nov), across the first shots.
            local_end = hook_until - shot_start
            fade_in = ",fade=t=in:st=0.08:d=0.3:alpha=1" if index == 0 else ""
            overlays.append((["-loop", "1", "-framerate", str(FPS), "-i", str(hook_png)],
                             f"format=rgba{fade_in},fade=t=out:st={max(0.0, local_end - 0.4):.3f}:d=0.4:alpha=1",
                             f"overlay=0:0:enable='lt(t,{local_end:.3f})'"))
        if card_start is not None and shot_end + tail > card_start + 1e-3:
            # Title card fades in over the last ~2 s, after grain so the text stays crisp.
            local = max(0.0, card_start - shot_start)
            fade = "" if card_start < shot_start - 1e-3 else f",fade=t=in:st={local:.3f}:d=0.35:alpha=1"
            out_at = length - CARD_OUT - shot_start
            if out_at < shot_end + tail - shot_start and length > 6:
                # Cover only at the end, and gone again by the last frame: the final image is
                # the footage that continues straight into 0:00.
                fade += f",fade=t=out:st={max(0.0, out_at):.3f}:d={CARD_OUT - 0.05:.3f}:alpha=1"
            overlays.append((["-loop", "1", "-framerate", str(FPS), "-i", str(card)],
                             f"format=rgba{fade}", f"overlay=0:0:enable='gte(t,{local:.3f})'"))
        if overlays:
            graph = [f"[0:v]{','.join(chain)}[b0]"]
            for k, (args, prep, how) in enumerate(overlays, start=1):
                inputs += args
                graph.append(f"[{k}:v]{prep}[o{k}]")
                graph.append(f"[b{k - 1}][o{k}]{how}[b{k}]")
            graph.append(f"[b{len(overlays)}]format=yuv420p[out]")
            video_args = ["-filter_complex", ";".join(graph), "-map", "[out]"]
        else:
            video_args = ["-vf", ",".join(chain + ["format=yuv420p"])]
        _run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *inputs,
            "-frames:v", str(max(1, round((shot.duration + tail) * FPS))),
            *video_args,
            # Lossless intermediate (unified bible, 27 Nov): the only lossy H.264 encode is
            # the join below, so grain and fine texture are not compressed twice.
            "-an", "-c:v", "libx264", "-preset", "ultrafast", "-qp", "0",
            "-g", str(FPS * 2), "-r", str(FPS), "-video_track_timescale", str(FPS * 1000), str(part),
        ])
        # Creative Engine V3 correction pass: a part that came out short (source ended early,
        # a decoder dropped frames) would shorten the whole video against the music (smoke
        # audit: The Blaze 11.875 s for a 12.000 s plan, A/V 125 ms apart). Measured, then
        # padded with its own last frame and logged — never silently.
        want = max(1, round((shot.duration + tail) * FPS))
        have = count_frames(part)
        if have is not None and have < want:
            padded = part.with_name(part.stem + "_pad.mp4")
            _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(part),
                  "-vf", f"tpad=stop_mode=clone:stop={want - have}", "-frames:v", str(want),
                  "-an", "-c:v", "libx264", "-preset", "ultrafast", "-qp", "0", "-g", str(FPS * 2),
                  "-r", str(FPS), "-video_track_timescale", str(FPS * 1000), str(padded)])
            padded.replace(part)
            corrections.append({"shot": index + 1, "frames_planned": want, "frames_rendered": have,
                                "fix": "last frame held"})
            print(f"Correction pass, shot {index + 1}: {have} of {want} frames rendered — "
                  f"last frame held for {want - have}")
        if index in effects:
            # Creative Engine V3: did the effect really render? (decoded lossless shot)
            from . import sampling, vision
            n_frames = max(1, round((shot.duration + tail) * FPS))
            part_frames = vision.frames(part, 0.0, n_frames, FPS)
            check = sampling.verify(effects[index], part_frames, FPS)
            if effects[index]["kind"] == "reverse":
                src_frames = vision.frames(source, shot.source_offset, n_frames, FPS)
                a, b = sampling.global_shift(src_frames), sampling.global_shift(part_frames)
                check = ({"verified": None, "why": "no measurable global movement"} if abs(a) < 0.05
                         else {"verified": bool(a * b < 0), "source_shift": round(a, 3), "rendered_shift": round(b, 3)})
            elif effects[index]["kind"] == "impact_ramp":
                check = sampling.verify_ramp(effects[index], part_frames,
                                             vision.frames(source, shot.source_offset, 2 * n_frames, 2 * FPS), FPS)
            effect_checks.append({"shot": index + 1, **effects[index], **check})
        here = [p for p in sync_points if shot_start - 1e-3 <= p < shot_end - 1e-3] if motion_plan else []
        if here:
            # Sync V4: crop, grade, grain and flash can hide a movement that was clear in the clip. If this
            # finished shot does not show it on its accent, another moment of the same clip is rendered.
            done = takes.setdefault(index, [])
            from . import validation
            seen, late = sync_plan.seen_in_shot(part, [p - shot_start for p in here], shot.duration)
            done.append({"shot": shot, "points": here, "slowmo": styling["slowmo"], "seen": seen,
                         "late": late if tempo == sync_v4.REAL_TIME else None, "still": validation.stands_still(part, FPS),
                         "impulses": {sync_v4.key(p): impulses[sync_v4.key(p)] for p in here if sync_v4.key(p) in impulses}})
            bound = (index in (0, len(storyboard) - 1) or index in effects or small != sync_v4.REAL_TIME
                     or shot.source_index in reserved or index == (format_info or {}).get("resolution_slot")
                     or (index == payoff_info.get("slot") and (format_info or {}).get("applied")))
            take = None if bound else sync_plan.next_take(done, lambda rendered: sync_plan.another(
                storyboard, index, music(storyboard), records, source_durations, rendered, tail=tail,
                payoff=payoff_info.get("slot"), **clip_views))
            if done[-1]["seen"] < len(here) or done[-1]["still"]:
                print(f"Sync check, shot {index + 1}: {done[-1]['seen']} of {len(here)} movements clear in the finished shot"
                      + (f", {late * 1000:+.0f} ms beside" if late is not None else "")
                      + (", picture stands still" if done[-1]["still"] else "")
                      + (f"; again from {take['shot'].source_offset:.2f} s of the clip" if take else ""))
            if take is not None:
                for items, count in zip(lists, undo[0]):
                    del items[count:]
                framed, reframed, punched, zoomed, slowed, bw_shots, flashes, leaks, whips = undo[1]
                storyboard[index], styling["slowmo"] = take["shot"], take["slowmo"]
                sync_points = sorted([p for p in sync_points if p not in here] + take["points"])
                impulses.update(take["impulses"])
                if index == payoff_info.get("slot") and payoff_info.get("motion_accent_s") is not None:
                    payoff_info["motion_accent_s"] = round(take["points"][0], 3)
                order.insert(turn + 1, index)
                continue
        shot_start = shot_end
        files.append(part)
    concat_path = work / "concat.txt"
    # FFmpeg concat demuxer does not parse shell quoting; enforce simple generated filenames.
    concat_path.write_text("".join(f"file '{p.name}'\n" for p in files), encoding="utf-8")
    video_only = work / "joined.mp4"
    dissolves = [item["dissolve_in"] for item in shot_look]
    if any(d > 0 for d in dissolves):
        graph, label = look_mod.join_graph([s.duration for s in storyboard], dissolves)
        _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
              *[arg for f in files for arg in ("-i", str(f))],
              "-filter_complex", graph, "-map", f"[{label}]", "-an",
              "-c:v", "libx264", "-preset", "medium", "-crf", "18",
              "-tune", "grain" if grain else "film", "-profile:v", "high", "-pix_fmt", "yuv420p",
              "-maxrate", "16M", "-bufsize", "24M", "-g", str(FPS * 2), "-r", str(FPS),
              "-video_track_timescale", str(FPS * 1000), str(video_only)])
    else:
        _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
              "-i", str(concat_path), "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
              "-tune", "grain" if grain else "film", "-profile:v", "high", "-pix_fmt", "yuv420p",
              "-maxrate", "16M", "-bufsize", "24M", "-g", str(FPS * 2), "-r", str(FPS),
              "-video_track_timescale", str(FPS * 1000), str(video_only)])
    # Audit 15 Dec: the joined picture must have EXACTLY the planned frame count, or the
    # loop wraps early and the beat lands off the bar at the seam (The Blaze smoke: 287 of 288).
    joined_frames = count_frames(video_only)
    if joined_frames is not None and joined_frames != total_frames:
        fixed = video_only.with_name("joined_exact.mp4")
        _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video_only),
              "-vf", f"tpad=stop_mode=clone:stop={max(0, total_frames - joined_frames)}",
              "-frames:v", str(total_frames), "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "18",
              "-pix_fmt", "yuv420p", "-g", str(FPS * 2), "-r", str(FPS),
              "-video_track_timescale", str(FPS * 1000), str(fixed)])
        fixed.replace(video_only)
        corrections.append({"stage": "join", "frames_planned": total_frames, "frames_rendered": joined_frames,
                            "fix": "joined picture set to the planned frame count",
                            "frames_after": count_frames(video_only)})
        print(f"Correction pass, join: {joined_frames} of {total_frames} frames — set to the planned count "
              f"(now {corrections[-1]['frames_after']})")

    def mux(excerpt_start: float) -> None:
        _run(mux_args(excerpt_start))

    def mux_args(excerpt_start: float) -> list:
        return [
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video_only), "-i", str(audio),
        "-filter_complex", loop_audio_graph(audio, excerpt_start, length),
        # Exact frame count, no "-t": a rounded -t dropped the last frame (video 1 frame
        # shorter than the audio → a hitch at the loop point). The audio graph is trimmed
        # to exactly the same length.
        "-map", "0:v:0", "-map", "[a]", "-frames:v", str(total_frames),
        "-c:v", "copy", *REEL_AAC,
        "-movflags", "+faststart", str(output),
        ]
    mux(features.excerpt_start)
    compressed_for_email = False
    if fit_email:
        # Legacy: no external master storage → the master must fit a Gmail attachment.
        from .mailstore import MAX_ATTACHMENT_BYTES
        if output.stat().st_size > MAX_ATTACHMENT_BYTES:
            seconds = max(1.0, probe_duration(output))
            kbps = int(MAX_ATTACHMENT_BYTES * 8 / seconds / 1000 * 0.9) - 256
            compressed = output.with_name("compressed_original.mp4")
            _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(output),
                  "-map", "0:v:0", "-map", "0:a:0", "-c:v", "libx264", "-preset", "slow",
                  "-b:v", f"{max(1500, kbps)}k", "-maxrate", f"{max(1800, int(kbps * 1.15))}k",
                  "-bufsize", f"{max(3600, kbps * 2)}k", "-pix_fmt", "yuv420p",
                  "-c:a", "copy", "-movflags", "+faststart", str(compressed)])
            os.replace(compressed, output)
            compressed_for_email = True
        if output.stat().st_size > MAX_ATTACHMENT_BYTES:
            raise RuntimeError("Reel exceeds safe Gmail attachment limit after compression")
    cut_times, acc = [], 0.0
    for sh in storyboard[:-1]:
        acc += sh.duration
        cut_times.append(acc)
    # Sync V4: the finished file is measured with the detector the movements were planned with
    sync_check = sync_plan.measure(output, sync_points, cut_times) if motion_plan else \
        measure_sync(output, sync_points, FPS, cut_times)
    if sync_check:
        print(f"Motion sync measured in the Reel: {sync_check['within_one_frame']}/{sync_check['points']} "
              f"impulses within one frame of the beat (median {sync_check['median_abs_ms']} ms)"
              + (f"; {len(sync_points)} planned, errors {sync_check['errors_ms']} ms" if motion_plan else ""))
    zoom_check = beat_zoom.measure(output, beat_zooms)
    if zoom_check:
        print(f"Zoom on the beat: {zoom_check['measured']} of {zoom_check['planned']} seen in the Reel, "
              f"{zoom_check['within_80ms']} within 80 ms (median {zoom_check['median_abs_ms']} ms), "
              f"shots {sorted({z['shot'] for z in beat_zooms})}")
    loop_seam = measure_loop_seam(output)
    v3_report = None
    if v3_cfg:
        # Creative Engine V3: the finished MP4 decoded again (validation.py, opening.py)
        from . import opening as opening_mod, sampling, validation
        holds = []
        for i, eff in effects.items():
            a0 = starts[i] if i < len(starts) else 0.0
            if eff["kind"] == "freeze":
                holds.append((a0 + eff["hold_from_frame"] / FPS, a0 + storyboard[i].duration))
            elif eff["kind"] == "stutter":
                holds.append((a0, a0 + storyboard[i].duration))
        music_events = sorted({round(float(t), 4) for t in list(getattr(features, "beats", ()) or ())
                               + list(getattr(features, "kicks", ()) or ())
                               + list(getattr(features, "downbeats", ()) or ())})
        dissolve_cuts = {k for k in range(len(cut_times)) if shot_look[k + 1]["dissolve_in"] > 0}
        # off-beat cuts are marked from the PLAN (> 120 ms from every planned music event),
        # before the export is looked at; only these are left out of the sync check
        marked = music_events + list(heard or ())    # Sync V4: a cut placed on a heard accent is checked too
        offbeat_cuts = {k for k, c in enumerate(cut_times)
                        if not marked or min(abs(c - e) for e in marked) > 0.12}
        part = work / "song_part.wav"   # the song as planned, not as muxed
        _run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{float(features.excerpt_start):.4f}", "-t",
              f"{length:.4f}", "-i", str(audio), "-vn", str(part)])
        song_part = validation.decode_audio(part)

        def check():
            return validation.measure(output, fps=FPS, planned_cuts=cut_times, music_events=music_events,
                                          motion=dict(sync_check or {}, planned=len(sync_points)),
                                          planned_holds=holds, planned_length=float(length),
                                          unmeasurable_cuts=dissolve_cuts, gate=v3_cfg.get("quality_gate"),
                                          loop_seam=loop_seam, offbeat_cuts=offbeat_cuts,
                                          beat_period=(60.0 / float(features.bpm)) if getattr(features, "bpm", 0) else None,
                                          motion_required=bool((v3_cfg.get("motion_sync") or {}).get("required")),
                                          loop_planned=bool((format_info or {}).get("format") == "impossible_loop"
                                                            or "loop" in str((story or {}).get("dramaturgy") or "")
                                                            or loop_sealed),
                                          loop_rendered=bool(loop_sealed), song=song_part, dense=v4)
        try:
            measured = check()
            # Independent audit (P0.4): at most two TARGETED corrections, each a new export of
            # the delivered file and a new check of it. Correctable here: the audio sitting
            # against the plan (global offset) or ending off the picture. Everything else stays
            # a reported failure for the owner — never smoothed over.
            excerpt_start = float(features.excerpt_start)
            for attempt in (1, 2):
                ver0 = measured.get("verdict") or {}
                fixable = [v for v in ver0.get("violations") or []
                           if v.startswith(("audio offset vs plan", "A/V end", "A/V start"))]
                # only a measurement against the song itself may move the sound; an estimate from the
                # accents heard stays a reported failure
                exact = measured.get("audio_offset_method") == "song"
                if not exact:
                    fixable = [v for v in fixable if not v.startswith("audio offset vs plan")]
                if not fixable:
                    break
                shift = (measured.get("audio_offset_vs_plan_ms") or 0.0) / 1000.0 if exact else 0.0
                before = {k: measured.get(k) for k in ("audio_offset_vs_plan_ms", "av_end_offset_ms",
                                                       "av_start_offset_ms")}
                excerpt_start = max(0.0, excerpt_start + shift)
                mux(excerpt_start)
                measured = check()
                after = {k: measured.get(k) for k in before}
                corrections.append({"pass": attempt, "reason": fixable, "fix": "audio re-muxed",
                                    "excerpt_start_shift_ms": round(shift * 1000, 1), "before": before,
                                    "after": after, "technical_after": (measured.get("verdict") or {}).get("technical")})
                print(f"Correction pass {attempt}: {', '.join(fixable)} → audio re-muxed "
                      f"({shift * 1000:+.0f} ms), new check: {(measured.get('verdict') or {}).get('technical')}")
            measured["render_attempts"] = 1 + sum(1 for c in corrections if c.get("fix") == "audio re-muxed")
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            measured = {"error": f"{type(exc).__name__}: {exc}"[:200], "verdict": {"status": "unmeasured",
                                                                                   "violations": [], "unmeasured": ["all"]}}
        first_cut = cut_times[0] if cut_times else None
        strategy = opening_mod.strategy_of((format_info or {}).get("format"), hook_strategy,
                                           bool(planned_matches and planned_matches[0][0] == 0))
        opened = opening_mod.measure(output, FPS, first_cut,
                                     (v3_cfg.get("hook_strategy") or {}).get("openings"), strategy)
        matches = sampling.measure_matches(output, [cut_times[i] for i, _ in planned_matches if i < len(cut_times)],
                                           FPS) if planned_matches else []
        v3_report = {"validation": measured, "opening": opened, "opening_candidates": opening_report,
                     "sampling": {"effects": effect_checks, "skipped": sampling_plan["skipped"]},
                     "corrections": corrections,
                     "match_cuts": {"planned": [{"cut": i + 1, "similarity": sc} for i, sc in planned_matches],
                                    "measured": matches},
                     "twist": twist}
        ver = measured.get("verdict") or {}
        print(f"Sound against the plan: {measured.get('audio_offset_vs_plan_ms')} ms, drift "
              f"{measured.get('audio_drift_ms')} ms (measured by: {measured.get('audio_offset_method')})")
        if v4:
            print("Sync V4, finished file: " + ", ".join(f"{k} {measured.get(k)}" for k in (
                "audio_offset_vs_plan_ms", "audio_drift_ms", "cut_sync_within_80ms", "cut_measurement_coverage",
                "cuts_not_found_in_picture", "cuts_without_audible_accent", "motion_sync_within_80ms",
                "motion_events_planned", "motion_events_measured", "median_sync_error_ms")))
        print(f"V3 validation: {ver.get('status')}; violations {ver.get('violations') or 'none'}; "
              f"unmeasured {ver.get('unmeasured') or 'none'}")
        print(f"Opening (first 2 s): score {opened.get('score')} {opened.get('flags') or ''}")
    if format_info is not None:
        print(f"Story format: {format_info['format']} ({'applied' if format_info.get('applied') else 'fallback'})"
              + (f"; loop seam {loop_seam}" if loop_seam is not None else ""))
    return {"duration": probe_duration(output), "scenes": len(files), "motion_sync": sync_check,
            "story_format": format_info, "loop_seam": loop_seam, "v3": v3_report,
            "sync_points": [round(p, 4) for p in sync_points],
            "song_structure": song_structure.report(
                song_events, protected, structure_notes, [0.0, *cut_times],
                ((v3_report or {}).get("validation") or {}).get("cuts_found_s")) if song_events else None,
            "clip_windows": windows or None,
            "sync_plan": dict(motion_plan["report"], tempo_used=sum(sh in speeds for sh in storyboard),
                              again={i + 1: len(t) - 1 for i, t in takes.items() if len(t) > 1})
            if motion_plan else None,
            "beat_zoom": dict(zoom_check, shots=[{k: z[k] for k in ("shot", "accent_s", "amount")} for z in beat_zooms])
            if zoom_check else None,
            "sync_engine": {"version": "v4" if v4 else "v3", "dropped": sync_dropped,
                            "retimed_shots": sync_retimed, "realtime_shots": sync_realtime},
            "cut_times": [round(c, 4) for c in cut_times],
            # which downloaded clips really appear in the Reel (26 Nov: licence log, memory)
            "used_sources": sorted({shot.source_index for shot in storyboard}),
            "resolution": f"{width}x{height}", "fps": FPS, "pace": pace, "analog": analog,
            "cover_graded": sum(1 for lut in luts if lut is not None),
            "title_card": card is not None, "signature": signature_png is not None,
            "cover_endcard": card is not None and card.name == "cover_card.png",
            "cover_frame_ms": cover_frame_ms,
            "motion_matched": motion_matched, "loop_sealed": loop_sealed, "opening_clip": opening,
            "payoff": payoff_info or None,
            "seamless_loop": {"audio_crossfade": round(min(LOOP_CROSSFADE, features.excerpt_start, length / 4), 3)},
            "smart_cropped_shots": reframed,
            "text_in_picture": text_report,
            "dissolves": sum(1 for d in dissolves if d > 0), "slowmo_shots": slowed,
            "light_leaks": leaks, "film_gate": gate is not None, "punch_ins": punched, "moving_shots": zoomed, "hook_strategy": hook_strategy,
            "coherence": final_coherence, "material_coherence": material_coherence,
            "storyboards": storyboard_scores, "variant_rank": variant_rank,
            "slot_functions": list(slot_plan), "flash_cuts": flashes, "bw_shots": bw_shots,
            "hook_text": hook_text if hook_png is not None or word_layers else "",
            "word_cues": [round(start, 3) for _, start, _ in word_layers],
            "first_shot_s": round(storyboard[0].duration, 2) if storyboard else None,
            "framed_shots": framed,
            "signature_shots": {role: sum(1 for sh in storyboard if sh.source_index == idx)
                                for role, idx in (signature_slots or {}).items()},
            "compressed_for_email": compressed_for_email,
            # Creative Director System V2: what each shot really got, the transitions and the
            # measured motion matches (direction.compliance reads them)
            "shot_look": [{"slowmo": a["slowmo"], "bw": a["bw"], "speed_ramp": bool(a.get("speed_ramp"))}
                          for a in applied],
            "specials": specials, "whip_pans": whips, "ending_clip": ending_clip,
            "motion_peaks_on_beat": motion_on_beat,
            "motion_matches": _motion_matches(storyboard, dna) if dna and len(dna) == len(videos) else None,
            "edit_plan": [{"source_index": s.source_index,
                           "source_offset": s.source_offset,
                           "duration": s.duration} for s in storyboard]}
