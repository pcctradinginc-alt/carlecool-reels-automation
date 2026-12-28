"""FFmpeg basics shared by the edit, the renderer and the checks: facts about a file, and the sound of a Reel.

Clips are measured in many places (private archive, cover, duplicates, quality gate). None of them needs the
renderer for that.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

LOUDNESS = "I=-14:TP=-1.0:LRA=11"
LOOP_CROSSFADE = 0.25        # audio: the end blends into the bar just before the start
REEL_AAC = ("-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2")


def run(args):
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def _ffprobe_json(path: Path, entries: str) -> dict | None:
    if not shutil.which("ffprobe"):
        return None
    p = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", entries,
                        "-of", "json", str(path)], capture_output=True, text=True, check=True)
    return json.loads(p.stdout)


def count_frames(path: Path) -> int | None:
    """Creative Engine V3: decoded video frames of a file (stream copy to null), None if unknown."""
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


def filter_path(path: Path) -> str:
    """Quote a file path for use inside an FFmpeg filter argument."""
    text = str(path).replace("\\", "/").replace("'", "")
    return "'" + text.replace(":", "\\:") + "'"


def loudness_filter(audio: Path, start: float, length: float) -> str:
    """Two-pass EBU R128: measure the excerpt, then apply a linear gain to −14 LUFS.

    Linear mode keeps the track's own dynamics (no pumping); falls back to one-pass.
    """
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
