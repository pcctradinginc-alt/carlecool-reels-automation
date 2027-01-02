"""Video montage using FFmpeg: the edit plan becomes picture and sound, cover-matched, 24 fps.

What is shown when is decided before (edit.py → EditPlan) and checked afterwards (reel_check.py); nothing here
chooses a clip, a cut or an effect. The only question asked while rendering is whether a finished shot shows its
movement (`retake`), and the answer comes from the edit.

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

import os
from dataclasses import dataclass, field
from pathlib import Path

from . import art_cuts, beat_zoom, look as look_mod, reach, reel_check, reframe, sampling, sync_v4
from .cinematic import FPS
from .edit import plan_edit
from .edit_plan import Brief, EditPlan
from .media import LOOP_CROSSFADE, REEL_AAC, count_frames, filter_path, loop_audio_graph, loop_gain, probe_duration, run as _run

# Picture clean-up and grain (see grain_filter).
CLEAN_UP = os.getenv("CARLECOOL_CLEANUP", "on").strip().lower() not in ("off", "false", "0", "no")
DENOISE = "hqdn3d=1.2:0.9:4:3"
SOFTEN = "gblur=sigma=0.7"
FILM_TEXTURE = os.getenv("CARLECOOL_FILM_TEXTURE", "on").strip().lower() not in ("off", "false", "0", "no")
SHARPEN = "unsharp=5:5:0.45:5:5:0.0"
CARD_SOLID = 200             # opacity (0–255) of the cover and its lines; the dark around them stays below (titlecard)
CARD_OUT = 0.4               # cover card fades out before the end → last frame = clean footage
QUIET = ("ffmpeg", "-hide_banner", "-loglevel", "error", "-y")
# Lossless intermediate (unified bible, 27 Nov): the only lossy H.264 encode is the join, so grain and fine
# texture are not compressed twice.
LOSSLESS = ("-an", "-c:v", "libx264", "-preset", "ultrafast", "-qp", "0", "-g", str(FPS * 2), "-r", str(FPS),
            "-video_track_timescale", str(FPS * 1000))


def hdr_to_sdr(transfer: str = "smpte2084") -> str:
    """PQ / HLG BT.2020 → SDR BT.709 (input colourimetry given explicitly: stock files
    often carry incomplete metadata)."""
    return (f"setparams=color_primaries=bt2020:color_trc={transfer}:colorspace=bt2020nc:range=tv,"
            "format=yuv420p10le,zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,"
            "tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


def halation_filter(index: int, opacity: float = 0.18, start: float = 0.72, tint=(1.0, 0.45, 0.2)) -> str:
    """Film halation: a warm glow bleeding around bright highlights, the same on every
    clip (25 Nov, homogeneous look) — digital and archive footage share one emulsion.
    `start`: brightness a light needs to glow; `tint`: colour of the glow (red, green, blue)."""
    red, green, blue = tint
    return (f"split=2[hs{index}][hb{index}];"
            f"[hb{index}]format=gbrp,colorlevels=rimin={start:.2f}:gimin={start:.2f}:bimin={start:.2f},"
            f"gblur=sigma=14,colorchannelmixer=rr={red}:gg={green}:bb={blue}[hg{index}];"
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


def render_reel(audio: Path, videos: list[Path], features, output: Path, length: float = 30, **wishes) -> dict:
    """One Reel: plan, picture, sound, check. `wishes` are the fields of edit_plan.Brief."""
    brief = Brief.of(audio, videos, features, output, length, **wishes)
    plan, retake = plan_edit(brief)
    layers = Layers.of(brief, plan)
    shots = ShotFacts(len(plan.shots))
    parts = [_shot(brief, plan, layers, shots, i, retake) for i in range(len(plan.shots))]
    picture = _join(brief, plan, parts, layers.grain, shots)

    small = []

    def mux(start: float, trim: float = 0.0) -> None:
        _mux(picture, brief.audio, start, brief.length, brief.output, trim)
        small[:] = [brief.fit_email and _fit_email(brief.output)]
    mux(features.excerpt_start)
    checked = reel_check.check(brief, plan, retake, shots, brief.output, mux, layers.card_start)
    return _report(brief, plan, retake, layers, shots, bool(small[0]), checked)


def _mux(picture: Path, audio: Path, start: float, length: float, output: Path, trim: float = 0.0) -> None:
    """The finished picture and its sound in one file, both to their own end. The sound is the song and nothing else:
    clips are joined without theirs. `trim` (dB): the correction after a true peak that was too high.

    No "-t" and no "-frames:v" here: `_join` gives the picture its exact number of frames and the audio graph is cut
    to the same length. A rounded -t dropped the last frame (a hitch at the loop point); a frame limit on the copied
    picture made FFmpeg drop the last sound of quiet song parts (dry run 52380739788: 99 ms of silence at the loop).
    """
    _run([*QUIET, "-i", str(picture), "-i", str(audio),
          "-filter_complex", loop_audio_graph(audio, start, length, round(loop_gain(audio, start, length) + trim, 2)),
          "-map", "0:v:0", "-map", "[a]", "-c:v", "copy", *REEL_AAC, "-movflags", "+faststart", str(output)])


def _full_colour(plan: EditPlan) -> set[int]:
    """Clips that show a colour world at full strength: the payoff and every third clip, in the order they appear."""
    order = list(dict.fromkeys(shot.source_index for shot in plan.shots))
    return set(order[::3]) | {k for k in (plan.payoff.get("clip"),) if k is not None}


# ---------------------------------------------------------------- what lies over and on the pictures
@dataclass
class Layers:
    """Everything that is made once for the whole Reel: grade, grain, cards, text and light."""
    luts: list
    saturation: float
    contrast: float
    grain: int
    halation: dict = field(default_factory=dict)         # of a theme with its own film (halation_filter)
    card: Path | None = None
    card_start: float | None = None
    card_until: float = 0.0
    cover_frame_ms: int = 0
    hook_until: float = 0.0
    words: list = field(default_factory=list)            # (picture, from, to)
    signature: Path | None = None
    hook: Path | None = None
    leak: Path | None = None
    gate: Path | None = None
    art_lut: Path | None = None                          # the colours of this Reel on its art cuts

    @classmethod
    def of(cls, brief: Brief, plan: EditPlan) -> "Layers":
        from .grading import cover_luts, reference_stats, zone_luts
        look, level = brief.look, brief.analog / 100.0
        grain = int(round(6 * level))
        if look and grain:
            grain += int(look.get("grain_boost") or 0)  # 35 mm texture is part of both style worlds
        if brief.grain_extra:
            grain = max(0, grain + int(brief.grain_extra))  # trend variant B recipe (e.g. warm grain)
        zones = (look or {}).get("zones")   # a theme with its own colour world instead of the cover match
        layers = cls(zone_luts(zones, brief.videos, brief.work, _full_colour(plan)) if zones else
                     cover_luts(brief.cover, brief.videos, brief.work, reference=reference_stats(brief.ref_world)),
                     1.0 - 0.25 * level, 1.0 - 0.07 * level, grain)
        if zones:       # one film for the whole EP: tone, colour and texture come from its look and nowhere else
            film = zones["film"]
            layers.saturation = layers.contrast = 1.0
            layers.grain = film["grain"]
            layers.halation = {"opacity": film["halation"], "start": film["halation_from"], "tint": film["halation_tint"]}
        if plan.art and zones:
            (own := brief.work / "art").mkdir(exist_ok=True)
            layers.art_lut = zone_luts(zones, [Path(brief.story["art"]["path"])], own, {0})[0]
        layers._end_card(brief)
        layers._text(brief)
        if any(item["leak"] for item in plan.look):
            layers.leak = look_mod.make_light_leak(brief.width, brief.height, brief.work / "light_leak.png", (zones or {}).get("leak", ()))
        if look_mod.film_gate_on(look, f"{brief.features.excerpt_start}|{os.getenv('GITHUB_RUN_ID', '')}"):
            layers.gate = look_mod.make_film_gate(brief.width, brief.height, brief.work / "film_gate.png")
            print("Look: Super 8 film gate")
        return layers

    def own_text(self) -> list[tuple]:
        """(box as shares of the picture, until second) of the lines this Reel carries itself, and (box, until, from) of the
        cover at its end; the check of the finished picture (social_ui.finished) does not take them for text left in the
        film. Of the card only the cover and its lines: what shines through the dark around them is checked like the rest."""
        from . import hooktext
        from PIL import Image
        out = []
        for png, *when in [(self.signature, hooktext.SIGNATURE_UNTIL), (self.hook, self.hook_until), *((p, off) for p, _, off in self.words),
                           (self.card, self.card_until, self.card_start)]:
            if png is not None:
                with Image.open(png) as image:
                    alpha, (w, h) = image.getchannel("A"), image.size
                box = (alpha.point(lambda a: 255 * (a >= CARD_SOLID)) if len(when) > 1 else alpha).getbbox()
                if box:
                    out.append((tuple(round(v / s, 4) for v, s in zip(box, (w, h, w, h))), *(round(t, 3) for t in when)))
        return out

    def _end_card(self, brief: Brief) -> None:
        """Owner feedback: the cover belongs at the END only. The loop stays seamless through the audio crossfade
        and a hard cut on the downbeat back to shot 1."""
        if brief.title_card is None or not brief.end_card:
            return
        from .titlecard import COVER_CARD_SECONDS, TITLE_SECONDS, make_cover_card, make_title_card
        title, artist = brief.title_card
        seconds = 0.0
        if brief.cover is not None and os.getenv("CARLECOOL_COVER_ENDCARD", "true").lower() in ("true", "1", "yes", "on"):
            self.card = make_cover_card(Path(brief.cover), title, artist, brief.width, brief.height,
                                        brief.work / "cover_card.png")
            seconds = COVER_CARD_SECONDS
        if self.card is None:
            self.card = make_title_card(title, artist, brief.width, brief.height, brief.work / "title_card.png")
            seconds = TITLE_SECONDS
        if self.card is not None:
            self.card_start, self.card_until = max(0.0, brief.length - seconds), brief.length
            # Preview image on Instagram/TikTok. Owner feedback: with the cover frame as preview the
            # platforms showed the cover BEFORE the video started. Default: the first image.
            if os.getenv("CARLECOOL_THUMBNAIL", "start").strip().lower() == "cover":
                self.cover_frame_ms = int(round(max(0.0, brief.length - CARD_OUT - 0.6) * 1000))

    def _text(self, brief: Brief) -> None:
        from . import hooktext
        features, sport, size = brief.features, bool(brief.story.get("sport_scores")), (brief.width, brief.height)
        # Owner, 28 Nov: the text line leaves on a musical "one" (the first downbeat after 2 s)
        self.hook_until = hooktext.HOOK_SECONDS
        if brief.cinematic:
            downs = [float(d) for d in (getattr(features, "downbeats", ()) or ()) if 2.0 <= float(d) <= 3.4]
            if downs:
                self.hook_until = downs[0]
        cues = hooktext.word_cues(brief.hook_text, features.beats, self.hook_until) if sport else []
        for number, (word, start, end) in enumerate(cues):
            png = hooktext.make_png(word, *size, brief.work / f"word_{number}.png", sport=True)
            if png is None:
                self.words.clear()
                break
            self.words.append((png, start, end))
        if brief.title_card and hooktext.signature_enabled():
            self.signature = hooktext.make_signature_png(brief.title_card[0], brief.title_card[1], *size,
                                                         brief.work / "signature.png",
                                                         ((brief.look or {}).get("zones") or {}).get("sign", ""))
        if brief.hook_text and not self.words:
            self.hook = hooktext.make_png(brief.hook_text, *size, brief.work / "hook_text.png", sport=sport)


# ---------------------------------------------------------------- one shot
class ShotFacts:
    """What every rendered shot really got. A shot that is rendered again overwrites its own facts."""

    def __init__(self, count: int):
        self.applied: list[dict] = [{} for _ in range(count)]
        self.effects: list[dict] = []                    # sampling effects, checked on the rendered shot
        self.corrections: list[dict] = []                # of shots, the joined picture and the sound
        self.art: dict[int, int] = {}                    # shot → frames of the art cut that really lies over it

    def start(self, i: int, **facts) -> dict:
        self.corrections = [c for c in self.corrections if c.get("shot") != i + 1]
        self.applied[i] = facts
        return facts

    def count(self, name: str) -> int:
        return sum(bool(a.get(name)) for a in self.applied)


def _shot(brief: Brief, plan: EditPlan, layers: Layers, facts: ShotFacts, i: int, retake) -> Path:
    """Shot i as a lossless file; again with another moment of its clip while the edit asks for it."""
    while True:
        part = _render_shot(brief, plan, layers, facts, i)
        if not retake(i, part):
            return _with_card(brief, plan, layers, i, _with_art(brief, plan, layers, facts, i, part))


def _with_art(brief: Brief, plan: EditPlan, layers: Layers, facts: ShotFacts, i: int, part: Path) -> Path:
    """The art cut over the start of the finished shot, still lossless. Like the cover it comes after the check of the shot."""
    art = plan.art.get(i)
    if not art:
        return part
    if art_cuts.hides(art, plan.starts[i], plan.points_in(i)):
        print(f"Art cuts: none over shot {i + 1}, its new moment has a movement on the music there")
        return part
    bare = part.replace(part.with_name(f"film_{i:03}.mp4"))
    finish = [f"lut3d=file={filter_path(layers.art_lut)}:interp=tetrahedral"] if layers.art_lut else []
    if layers.grain:
        finish.append(grain_filter(layers.grain, len(plan.shots) + i))
    _run([*QUIET, *art_cuts.lay_over(bare, part, Path(brief.story["art"]["path"]), art, brief.width, brief.height, finish, LOSSLESS)])
    bare.unlink()
    facts.art[i] = art["frames"]
    return part


def _with_card(brief: Brief, plan: EditPlan, layers: Layers, i: int, part: Path) -> Path:
    """The cover (or title) over the end of the finished shot, still lossless. It comes last: the edit is checked on the
    film alone, so a Reel is cut in the same way with and without it."""
    start, length = plan.starts[i], plan.shots[i].duration + plan.tail(i)
    if layers.card_start is None or start + length <= layers.card_start + 1e-3:
        return part
    on = max(0.0, layers.card_start - start)
    fade = "" if layers.card_start < start - 1e-3 else f",fade=t=in:st={on:.3f}:d=0.35:alpha=1"
    out_at = brief.length - CARD_OUT - start
    if out_at < length and brief.length > 6:
        # Cover only at the end, and gone again by the last frame: the final image is
        # the footage that continues straight into 0:00.
        fade += f",fade=t=out:st={max(0.0, out_at):.3f}:d={CARD_OUT - 0.05:.3f}:alpha=1"
    bare = part.replace(part.with_name(f"bare_{i:03}.mp4"))
    _run([*QUIET, "-i", str(bare), "-loop", "1", "-framerate", str(FPS), "-i", str(layers.card), "-filter_complex",
          f"[1:v]format=rgba{fade}[c];[0:v][c]overlay=0:0:shortest=1:enable='gte(t,{on:.3f})',format=yuv420p[out]",
          "-map", "[out]", *LOSSLESS, str(part)])
    bare.unlink()
    return part


def _render_shot(brief: Brief, plan: EditPlan, layers: Layers, facts: ShotFacts, i: int) -> Path:
    shot, tail, tempo = plan.shots[i], plan.tail(i), plan.tempo[i]
    source, styling, effect = brief.videos[shot.source_index], plan.look[i], plan.effects.get(i)
    slowed = tempo != sync_v4.REAL_TIME and i not in plan.nudged
    got = facts.start(i, slowmo=slowed and not tempo[1], speed_ramp=slowed and tempo[1], slowed=slowed,
                      bw=bool(styling.get("bw")), framed=plan.framing[i].kind == "whole", cropped=plan.framing[i].smart)
    chain = _picture(brief, plan, layers, i, got)
    overlays = _overlays(brief, plan, layers, i, got)
    part = brief.work / f"clip_{i:03}.mp4"
    frames = max(1, round((shot.duration + tail) * FPS))   # it runs on under the next shot's dissolve
    # Seek before input; -stream_loop is only a last resort for sources shorter than the shot.
    needed = (shot.duration + tail) / tempo[0]
    loop = ["-stream_loop", "-1"] if plan.durations[shot.source_index] - shot.source_offset < needed else []
    inputs = [*loop, "-ss", f"{shot.source_offset:.3f}", "-i", str(source)]
    if overlays:
        graph = [f"[0:v]{','.join(chain)}[b0]"]
        for k, (args, prep, how) in enumerate(overlays, start=1):
            inputs += args
            graph.append(f"[{k}:v]{prep}[o{k}]")
            graph.append(f"[b{k - 1}][o{k}]{how}[b{k}]")
        graph.append(f"[b{len(overlays)}]format=yuv420p[out]")
        filters = ["-filter_complex", ";".join(graph), "-map", "[out]"]
    else:
        filters = ["-vf", ",".join(chain + ["format=yuv420p"])]
    _run([*QUIET, *inputs, "-frames:v", str(frames), *filters, *LOSSLESS, str(part)])
    _full_length(part, frames, i, facts)
    if effect:
        facts.effects.append({"shot": i + 1, **effect,
                              **sampling.verify_part(effect, part, source, shot.source_offset, frames, FPS,
                                                     brief.videos[effect["partner"]] if "partner" in effect else None)})
    return part


def _full_length(part: Path, want: int, i: int, facts: ShotFacts) -> None:
    """Creative Engine V3 correction pass: a part that came out short (source ended early, a decoder dropped
    frames) would shorten the whole video against the music (smoke audit: The Blaze 11.875 s for a 12.000 s plan,
    A/V 125 ms apart). Measured, then padded with its own last frame and logged — never silently."""
    have = count_frames(part)
    if have is None or have >= want:
        return
    padded = part.with_name(part.stem + "_pad.mp4")
    _run([*QUIET, "-i", str(part), "-vf", f"tpad=stop_mode=clone:stop={want - have}", "-frames:v", str(want),
          *LOSSLESS, str(padded)])
    padded.replace(part)
    facts.corrections.append({"shot": i + 1, "frames_planned": want, "frames_rendered": have, "fix": "last frame held"})
    print(f"Correction pass, shot {i + 1}: {have} of {want} frames rendered — last frame held for {want - have}")


def _window(brief: Brief, plan: EditPlan, i: int) -> list[str]:
    """The 9:16 window of the plan as filters."""
    width, height, framing = brief.width, brief.height, plan.framing[i]
    if framing.kind == "whole":
        return [f"split=2[fa{i}][fb{i}];"
                f"[fa{i}]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},boxblur=24:2,eq=brightness=-0.12:saturation=0.8[bg{i}];"
                f"[fb{i}]scale={width}:-2:flags=lanczos[fg{i}];"
                f"[bg{i}][fg{i}]overlay=(W-w)/2:(H-h)/2"]
    if framing.kind == "crop":
        return [reframe.crop_filter(framing.crop, framing.source_height, plan.shots[i].duration),
                f"scale={width}:{height}:flags=lanczos"]
    return [f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos", f"crop={width}:{height}"]


def _picture(brief: Brief, plan: EditPlan, layers: Layers, i: int, got: dict) -> list[str]:
    """Window, movement, time, grade and texture of one shot, in this order."""
    shot, styling, fx, look, effect = plan.shots[i], plan.look[i], plan.moves[i], brief.look or {}, plan.effects.get(i)
    k, n, width, height, tempo = shot.source_index, len(plan.shots), brief.width, brief.height, plan.tempo[i]
    chain = _window(brief, plan, i)
    if k in brief.hdr_sources:
        # Phase 4: HDR (PQ / HLG) stock → SDR BT.709 before any grade (else washed-out colour)
        chain = [hdr_to_sdr(brief.hdr_sources[k])] + chain
    punch = got["punched"] = bool(styling["punch_in"] and plan.framing[i].kind != "whole")   # peaks get closer, not busier
    axial = look.get("axial_framing") and fx["zoom"] and not punch
    if not axial and (fx["zoom"] or punch):
        # Phase 4 (audit E2): punch-in and push / drift are ONE per-frame scale + crop
        # (the punch-in no longer adds its own crop + rescale).
        chain += reach.zoom_filters(fx["zoom"] or ("hold", 0.0), shot.duration, width, height, base=1.111 if punch else 1.0)
    got["zoomed"] = bool(fx["zoom"])
    chain.append("setsar=1")
    if tempo != sync_v4.REAL_TIME:
        chain.append(sync_v4.tempo_filter(tempo))
    if effect and effect["kind"] == "impact_ramp":
        chain.append(sampling.time_filter(effect))
        got["speed_ramp"] = True
    if look.get("step_print") and i % 3 == 2 and 0 < i < n - 1 and not plan.real_time(i):
        chain.append("fps=12")  # step-printing: every frame held twice
    # A shot that starts between two source frames began one frame too late in ffmpeg: everything in
    # it was shown up to 47 ms early. start_time=0 keeps the clock (Sync V4 only).
    chain.append(f"fps={FPS}:start_time=0" if sync_v4.enabled() else f"fps={FPS}")
    zooms = plan.beat.get(i, ())
    if axial or zooms:
        chain.append(reframe.axial_filter(fx["zoom"] if axial else None, shot.duration, FPS, beat_zoom.expression(zooms)))
    if CLEAN_UP:
        # Light spatial + temporal denoise BEFORE the look: removes the stock clips'
        # compression noise/blocking, so the film grain is not stacked on artefacts.
        chain.append(DENOISE)
    if effect:
        chain += sampling.lens(effect, FPS, max(1, round((shot.duration + plan.tail(i)) * FPS)), width)
    chain += _grade(brief, plan, layers, i)
    if k in brief.soft_sources:
        # 25 Nov: modern digital stock is much crisper than the archive films; a slight
        # softening puts both on the same "film" (no extra sharpening for it).
        chain.append(SOFTEN)
    elif CLEAN_UP:
        chain.append(SHARPEN)  # gentle, luma only, after the grade
    if FILM_TEXTURE:
        chain.append(halation_filter(i, **layers.halation))
    if fx["flash"]:
        chain += reach.flash_filter(fx["flash"])  # film-splice flash on the beat
    if styling.get("whip_in"):
        chain += reach.whip_filter(width, height, plan.pans.get(i - 1, 1))  # Dexter: whip pan into the shot
    got.update(flash=bool(fx["flash"]), whip=bool(styling.get("whip_in")))
    if layers.grain:
        chain.append(grain_filter(layers.grain, i))
    if effect and effect["kind"] != "split_screen":
        # Creative Engine V3: the finished frames (grade, grain, flash) are sampled, so a
        # stutter repeats the exact picture and a freeze holds it; text overlays stay steady
        chain += sampling.filters(effect, FPS, max(1, round((shot.duration + plan.tail(i)) * FPS)), width, height)
    return chain


def _grade(brief: Brief, plan: EditPlan, layers: Layers, i: int) -> list[str]:
    """Colour: cover palette, neighbouring shots matched, the director's grade, film faults of the look."""
    shot, styling, look = plan.shots[i], plan.look[i], brief.look or {}
    width, height, chain = brief.width, brief.height, []
    lut = layers.luts[shot.source_index]
    if lut is not None:
        chain.append(f"lut3d=file={filter_path(lut)}:interp=tetrahedral")
    if brief.cinematic and brief.dna and i > 0 and not look.get("zones"):   # zones even out the exposure themselves
        chain += shot_match(brief.dna, plan.shots[i - 1].source_index, shot.source_index)
    chain.append(f"eq=saturation={layers.saturation:.3f}:contrast={layers.contrast:.3f}:gamma={'1' if look.get('zones') else '1.015'}"
                 + (f":brightness={styling['brightness']:.4f}" if styling["brightness"] else ""))
    if not look.get("zones"):        # a theme with its own look takes no second grade from a style, scene or trend
        chain.extend(brief.style_grade)
    if look.get("gate_weave") and not (plan.loop_sealed and i in (0, len(plan.shots) - 1)):
        # Super 8 gate weave: the frame drifts by a few pixels (crop + rescale).
        ph = i * 2.3
        chain += [f"crop=iw*0.985:ih*0.985:'(iw-ow)/2+(iw-ow)/2*sin(t*5.3+{ph:.1f})*0.8'"
                  f":'(ih-oh)/2+(ih-oh)/2*sin(t*3.7+{ph:.1f})*0.8'",
                  f"scale={width}:{height}:flags=lanczos", "setsar=1"]
    if look.get("home_movie_flicker") and not styling.get("bw"):
        # Gentle Super 8 exposure flicker (two incommensurate sines, phase per shot).
        ph = i * 1.7
        chain.append(f"eq=brightness='0.012*sin(t*37+{ph:.1f})+0.008*sin(t*13.7+{ph:.1f})':eval=frame")
    if styling.get("bw"):
        # Documentary black-and-white moment (Lana references): neutral grey, a touch of contrast.
        chain += ["hue=s=0", f"eq=contrast={styling.get('bw_contrast', 1.08):.2f}:brightness=0.01"]
    if look.get("chroma_shift") and not styling.get("bw"):
        # Owner's guide (27 Nov): slight chromatic aberration of old lenses / VHS.
        px = int(look["chroma_shift"]) * width // 1080 or 1
        chain.append(f"rgbashift=rh={px}:bh=-{px}:edge=smear")
    return chain


def _overlays(brief: Brief, plan: EditPlan, layers: Layers, i: int, got: dict) -> list[tuple]:
    """(input, its filter, how it lies over the picture) in their order from back to front."""
    from . import hooktext
    shot, styling, effect, tail = plan.shots[i], plan.look[i], plan.effects.get(i), plan.tail(i)
    start = plan.starts[i]
    end, still = start + shot.duration, lambda png: ["-loop", "1", "-framerate", str(FPS), "-i", str(png)]
    out = []
    if effect and effect["kind"] == "split_screen":
        out += sampling.split_overlays(
            effect, brief.videos[shot.source_index], brief.videos[effect["partner"]], shot.source_offset, FPS,
            brief.width, brief.height,
            [f"eq=saturation={layers.saturation:.3f}:contrast={layers.contrast:.3f}"] + list(brief.style_grade)
            + (["hue=s=0"] if styling.get("bw") else []))   # a black-and-white shot stays so in both bands
    if effect and effect["kind"] == "double_exposure":
        lut = layers.luts[effect["partner"]]
        out.append(sampling.second_exposure(
            effect, brief.videos[effect["partner"]], FPS, brief.width, brief.height,
            [f"lut3d=file={filter_path(lut)}:interp=tetrahedral"] if lut is not None else []))
    got["leak"] = bool(styling["leak"] and layers.leak is not None)
    if got["leak"]:
        # Warm light leak blooming in and out at the start of the shot (Lana).
        flip = "hflip," if i % 2 else ""
        out.append((still(layers.leak),
                    f"format=rgba,{flip}fade=t=in:st=0:d=0.25:alpha=1,fade=t=out:st=0.45:d=0.5:alpha=1", "overlay=0:0"))
    if layers.gate is not None:
        # Super 8 film gate (owner, 8 Dec): the picture sits in a rounded, vignetted
        # window on black; hook text and cover card stay full size above it.
        out.append((still(layers.gate), "format=rgba", "overlay=0:0"))
    for png, on, off in layers.words:
        if on < end and off > start:
            # The overlay clock restarts at each cut. Use half-open bounds at word changes.
            out.append((still(png), "format=rgba",
                        f"overlay=0:0:enable='gte(t,{max(0.0, on - start):.5f})*lt(t,{off - start:.5f})'"))
    if layers.signature is not None and start < hooktext.SIGNATURE_UNTIL - 0.05:
        # Carl E Cool signature (owner, 16 Dec) over the first ~2 s, across the first shots
        on, off = hooktext.SIGNATURE_FROM - start, hooktext.SIGNATURE_UNTIL - start
        fade = f",fade=t=in:st={max(0.0, on):.3f}:d=0.3:alpha=1" if on >= 0 else ""
        out.append((still(layers.signature),
                    f"format=rgba{fade},fade=t=out:st={max(0.0, off - 0.35):.3f}:d=0.35:alpha=1",
                    f"overlay=0:0:enable='lt(t,{off:.3f})'"))
    if layers.hook is not None and start < layers.hook_until - 0.05:
        # Text hook over the first ~2.6 s (A/B test, 25 Nov), across the first shots.
        off = layers.hook_until - start
        fade = ",fade=t=in:st=0.08:d=0.3:alpha=1" if i == 0 else ""
        out.append((still(layers.hook), f"format=rgba{fade},fade=t=out:st={max(0.0, off - 0.4):.3f}:d=0.4:alpha=1",
                    f"overlay=0:0:enable='lt(t,{off:.3f})'"))
    return out


# ---------------------------------------------------------------- the whole picture, the file, the report
def _join(brief: Brief, plan: EditPlan, parts: list[Path], grain: int, facts: ShotFacts) -> Path:
    """All shots as one picture with exactly the planned number of frames."""
    picture = brief.work / "joined.mp4"
    encode = ["-an", "-c:v", "libx264", "-preset", "medium", "-crf", "18"]
    rhythm = ["-g", str(FPS * 2), "-r", str(FPS), "-video_track_timescale", str(FPS * 1000)]
    film = [*encode, "-tune", "grain" if grain else "film", "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-maxrate", "16M", "-bufsize", "24M", *rhythm, str(picture)]
    dissolves = [item["dissolve_in"] for item in plan.look]
    if any(d > 0 for d in dissolves):
        graph, label = look_mod.join_graph([s.duration for s in plan.shots], dissolves)
        _run([*QUIET, *[arg for f in parts for arg in ("-i", str(f))], "-filter_complex", graph, "-map", f"[{label}]", *film])
    else:
        # FFmpeg concat demuxer does not parse shell quoting; the names are generated and simple.
        names = brief.work / "concat.txt"
        names.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
        _run([*QUIET, "-f", "concat", "-safe", "0", "-i", str(names), *film])
    # Audit 15 Dec: the joined picture must have EXACTLY the planned frame count, or the
    # loop wraps early and the beat lands off the bar at the seam (The Blaze smoke: 287 of 288).
    have = count_frames(picture)
    if have is not None and have != brief.frames:
        fixed = picture.with_name("joined_exact.mp4")
        _run([*QUIET, "-i", str(picture), "-vf", f"tpad=stop_mode=clone:stop={max(0, brief.frames - have)}",
              "-frames:v", str(brief.frames), *encode, "-pix_fmt", "yuv420p", *rhythm, str(fixed)])
        fixed.replace(picture)
        now = count_frames(picture)
        facts.corrections.append({"stage": "join", "frames_planned": brief.frames, "frames_rendered": have,
                            "fix": "joined picture set to the planned frame count", "frames_after": now})
        print(f"Correction pass, join: {have} of {brief.frames} frames — set to the planned count (now {now})")
    return picture


def _fit_email(output: Path) -> bool:
    """Legacy: no external master storage → the master must fit a Gmail attachment."""
    from .mailstore import MAX_ATTACHMENT_BYTES
    small = output.stat().st_size > MAX_ATTACHMENT_BYTES
    if small:
        seconds = max(1.0, probe_duration(output))
        kbps = int(MAX_ATTACHMENT_BYTES * 8 / seconds / 1000 * 0.9) - 256
        compressed = output.with_name("compressed_original.mp4")
        _run([*QUIET, "-i", str(output), "-map", "0:v:0", "-map", "0:a:0", "-c:v", "libx264", "-preset", "slow",
              "-b:v", f"{max(1500, kbps)}k", "-maxrate", f"{max(1800, int(kbps * 1.15))}k",
              "-bufsize", f"{max(3600, kbps * 2)}k", "-pix_fmt", "yuv420p",
              "-c:a", "copy", "-movflags", "+faststart", str(compressed)])
        os.replace(compressed, output)
    if output.stat().st_size > MAX_ATTACHMENT_BYTES:
        raise RuntimeError("Reel exceeds safe Gmail attachment limit after compression")
    return small


def _report(brief: Brief, plan: EditPlan, retake, layers: Layers, facts: ShotFacts, compressed: bool, checked: dict) -> dict:
    """What main.py, the critic, the mail and the learning read about this Reel."""
    from .direction import motion_matches
    sync, shots, notes = retake.sync, plan.shots, plan.facts
    return {
        "duration": probe_duration(brief.output), "scenes": len(shots), **checked, "story_format": dict(plan.format) if plan.format else plan.format,
        "sync_points": [round(p, 4) for p in plan.points], "song_structure": reel_check.song_report(plan, checked),
        "clip_windows": sync.windows or None,
        "sync_plan": dict(sync.report, tempo_used=sum(sh in sync.speeds for sh in shots),
                          again={i + 1: len(t) - 1 for i, t in retake.takes.items() if len(t) > 1}) if sync.report else None,
        "sync_engine": {"version": "v4" if sync.v4 else "v3", "dropped": sync.dropped,
                        "retimed_shots": [i + 1 for i, placed in sorted(sync.retimed.items()) if placed],
                        "realtime_shots": [i + 1 for i, placed in sorted(sync.retimed.items()) if not placed]},
        "cut_times": [round(c, 4) for c in plan.cut_times], "own_text": layers.own_text(),
        # which downloaded clips really appear in the Reel (26 Nov: licence log, memory)
        "used_sources": sorted({shot.source_index for shot in shots}),
        # pictures of a design video over the start of a shot (art_cuts.py); the scene below is in edit_plan as always
        "art_cuts": dict(notes["art"], shown=[{"shot": i + 1, "from_s": round(plan.starts[i], 3), "seconds": round(n / FPS, 3)}
                                              for i, n in sorted(facts.art.items())]) if notes.get("art") else None,
        "resolution": f"{brief.width}x{brief.height}", "fps": FPS, "pace": brief.pace, "analog": brief.analog,
        "cover_graded": sum(1 for lut in layers.luts if lut is not None),
        "title_card": layers.card is not None, "signature": layers.signature is not None,
        "cover_endcard": layers.card is not None and layers.card.name == "cover_card.png",
        "cover_frame_ms": layers.cover_frame_ms,
        "motion_matched": notes["motion_matched"], "loop_sealed": plan.loop_sealed, "opening_clip": plan.opening,
        "opening_peak": notes.get("opening_peak"),
        "payoff": dict(plan.payoff) or None,
        "seamless_loop": {"audio_crossfade": round(min(LOOP_CROSSFADE, brief.features.excerpt_start, brief.length / 4), 3)},
        "smart_cropped_shots": facts.count("cropped"), "text_in_picture": retake.framer.text_report(),
        "dissolves": sum(1 for item in plan.look if item["dissolve_in"] > 0), "slowmo_shots": facts.count("slowed"),
        "light_leaks": facts.count("leak"), "film_gate": layers.gate is not None, "punch_ins": facts.count("punched"),
        "moving_shots": facts.count("zoomed"), "hook_strategy": brief.hook_strategy,
        "coherence": notes.get("coherence"), "material_coherence": notes.get("material_coherence"),
        "storyboards": notes.get("storyboards", []), "variant_rank": brief.variant_rank,
        "slot_functions": list(plan.functions), "flash_cuts": facts.count("flash"), "bw_shots": facts.count("bw"),
        "hook_text": brief.hook_text if layers.hook is not None or layers.words else "",
        "word_cues": [round(start, 3) for _, start, _ in layers.words],
        "first_shot_s": round(shots[0].duration, 2), "framed_shots": facts.count("framed"),
        "signature_shots": {role: sum(1 for sh in shots if sh.source_index == idx)
                            for role, idx in brief.signature_slots.items()},
        "compressed_for_email": compressed,
        # Creative Director System V2: what each shot really got, the transitions and the
        # measured motion matches (direction.compliance reads them)
        "shot_look": [{"slowmo": a["slowmo"], "bw": a["bw"], "speed_ramp": bool(a["speed_ramp"])} for a in facts.applied],
        "specials": plan.specials, "whip_pans": facts.count("whip"), "ending_clip": plan.ending_clip,
        "motion_peaks_on_beat": sync.shifted,
        "motion_matches": motion_matches(shots, brief.dna) if brief.has_dna else None,
        "edit_plan": [{"source_index": s.source_index, "source_offset": s.source_offset, "duration": s.duration}
                      for s in shots],
        # how binding the plan was: weaknesses named at the hand-over, and every shot changed after it
        "edit_plan_notes": plan.notes, "edit_plan_changes": plan.changes}
