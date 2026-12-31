"""Frame-level cuts, portrait reframing, OCR and semantic routing for owner media."""

import csv
import io
import os
import itertools
import re
import subprocess
from functools import lru_cache

import cv2
import numpy as np

from . import directors, shot_analysis


MIN_SCENE = 3.2  # camera take long enough for a clip of at least 3.0 s (0.1 s trimmed each side)


def windows(src, duration):
    # Decode once at low resolution. Use timestamps, including for variable frame rate.
    result = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-i",
            str(src),
            "-an",
            "-vf",
            "scale=256:-2,select='gt(scene,0.28)',metadata=print:file=-",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        check=True,
        timeout=3600,
    )
    cuts = (
        [0.0]
        + [float(t) for t in re.findall(rb"pts_time:([0-9.]+)", result.stdout)]
        + [duration]
    )
    for a, b in itertools.pairwise(cuts):
        if b - a < MIN_SCENE:  # owner, 19 Dec: every clip 3–12 s
            yield None
            continue
        n = int(np.ceil((b - a) / 12))
        for x in range(n):
            start = a + x * (b - a) / n + 0.10
            yield round(start, 3), round((b - a) / n - 0.20, 3)


@lru_cache(maxsize=1)
def languages():
    result = subprocess.check_output(
        ["tesseract", "--list-langs"], text=True, timeout=15
    )
    return "eng+deu" if "deu" in result.split() else "eng"


def text_boxes(frame):
    """Readable text as (left, top, right, bottom), each a fraction of the frame."""
    for text, box in words(frame):
        if sum(c.isalnum() for c in text) >= 2:
            yield box


def words(frame, width=540, block=False):
    """Every readable word: (text, (left, top, right, bottom)), the box as fractions of the frame. `block`: the picture is
    one column of lines (single digits are only found that way)."""
    h, w = frame.shape[:2]
    img = cv2.resize(frame, (width, round(h * width / w)))
    result = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", languages(), "--psm", "6" if block else "11", "tsv"],
        input=cv2.imencode(".png", img)[1].tobytes(),
        capture_output=True,
        timeout=20,
        check=True,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"},    # several pictures are read at once; its own threads only get in the way
    )
    for row in csv.DictReader(
        io.StringIO(result.stdout.decode()), delimiter="\t", quoting=csv.QUOTE_NONE
    ):
        if float(row["conf"]) >= 45 and row["text"].strip():
            yield row["text"].strip(), (
                int(row["left"]) / img.shape[1],
                int(row["top"]) / len(img),
                (int(row["left"]) + int(row["width"])) / img.shape[1],
                (int(row["top"]) + int(row["height"])) / len(img),
            )


# Owner, 19 Dec: "entferne eingeblendete Schrift durch Zuschnitt oder Zoom". Many
# Creative Commons stage films carry a channel logo in a corner for the whole film;
# three quarters of all scenes were rejected for it. A logo is text at the same place
# in many frames across the film; the 9:16 crop is then placed around it.
LOGO_SAMPLES = 16
LOGO_SHARE = 0.4    # seen in at least this share of the samples
LOGO_PAD = 0.015


# Owner, 19 Dec: "entferne eingeblendete Schrift". One OCR hit anywhere in a scene used
# to reject it, so jersey numbers, bag brands and texture misreads threw away clean
# scenes (9 of 9 in a skate film). Overlaid text (titles, subtitles, banners, title
# cards) stays still in the frame; text is only overlay when the same box is read in
# OVERLAY_RUN consecutive samples (3 per second), or in the last two of a scene.
OVERLAY_RUN = 3
OVERLAY_IOU = 0.5


def _iou(a, b):
    w = min(a[2], b[2]) - max(a[0], b[0])
    h = min(a[3], b[3]) - max(a[1], b[1])
    if w <= 0 or h <= 0:
        return 0.0
    inter = w * h
    return inter / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter)


def still_text(samples, run=OVERLAY_RUN, iou=OVERLAY_IOU):
    """True if a box of the latest sample sits at the same place in the run before it."""
    if len(samples) < run:
        return False
    for box in samples[-1]:
        current, found = box, 1
        for earlier in reversed(samples[-run:-1]):
            match = max(earlier, key=lambda b: _iou(current, b), default=None)
            if match is None or _iou(current, match) < iou:
                break
            current, found = match, found + 1
        if found >= run:
            return True
    return False


def _overlap(a, b):
    return min(a[2], b[2]) > max(a[0], b[0]) and min(a[3], b[3]) > max(a[1], b[1])


def persistent_boxes(samples, share=LOGO_SHARE, pad=LOGO_PAD):
    """Boxes (per sampled frame) that recur at the same place -> merged, padded zones."""
    flat = [(k, b) for k, boxes in enumerate(samples) for b in boxes]
    zones = []
    for k, box in flat:
        grown = (box[0] - pad, box[1] - pad, box[2] + pad, box[3] + pad)
        seen = {j for j, other in flat if _overlap(grown, other)}
        if len(seen) >= max(3, share * len(samples)):
            zones.append(grown)
    merged = []
    for z in zones:
        for i, m in enumerate(merged):
            if _overlap(z, m):
                merged[i] = (min(z[0], m[0]), min(z[1], m[1]), max(z[2], m[2]), max(z[3], m[3]))
                break
        else:
            merged.append(z)
    return [tuple(round(min(1, max(0, v)), 4) for v in m) for m in merged]


def watermarks(src, duration, samples=LOGO_SAMPLES, *, offset=0.0):
    cap = cv2.VideoCapture(str(src))
    found = []
    try:
        for k in range(samples):
            cap.set(cv2.CAP_PROP_POS_MSEC, (offset + duration * (k + 0.5) / samples) * 1000)
            ok, frame = cap.read()
            found.append(list(text_boxes(frame)) if ok else [])
    finally:
        cap.release()
    return persistent_boxes(found)


def placements(w, h, cw, ch, avoid):
    """(y, allowed x intervals) for a crop of cw x ch that never covers an avoided zone,
    vertical positions ordered from centred to the edges."""
    out = []
    for y in sorted({(h - ch) // 2, 0, h - ch}, key=lambda v: abs(v - (h - ch) // 2)):
        free = [(0, w - cw)]
        for x0, y0, x1, y1 in avoid:
            if y1 * h <= y or y0 * h >= y + ch:
                continue
            lo, hi = x0 * w - cw, x1 * w  # crop left edge in (lo, hi) would cover the zone
            free = [part for a, b in free
                    for part in ((a, min(b, int(np.floor(lo)))), (max(a, int(np.ceil(hi))), b))
                    if part[0] <= part[1]]
        if free:
            out.append((y, free))
    return out


def nearest(x, free):
    return min((min(max(x, a), b) for a, b in free), key=lambda v: abs(v - x))


def frames(src, start, length, area=None):
    """(number, fps, picture); with `area` (px: x0, y0, x1, y1) only that part of the picture."""
    x0, y0, x1, y1 = area or (0, 0, None, None)
    cap = cv2.VideoCapture(str(src))
    try:
        cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000)
        fps = cap.get(cv2.CAP_PROP_FPS)
        for i in range(round(fps * length)):
            ok, frame = cap.read()
            if not ok:
                break
            yield i, fps, frame[y0:y1, x0:x1]
    finally:
        cap.release()


def track(src, start, length, area=None):
    # Follow coherent foreground movement. A temporal median suppresses sudden camera jumps.
    xs, prev = [], None
    for i, fps, frame in frames(src, start, length, area):
        h, w = frame.shape[:2]
        if i % max(1, round(fps / 6)):
            continue
        g = cv2.cvtColor(cv2.resize(frame, (160, 90)), cv2.COLOR_BGR2GRAY)
        x = 0.5
        if prev is not None:
            weights = np.maximum(
                cv2.absdiff(prev, g)[10:80].astype(float) - 24, 0
            ).mean(axis=0)
            if weights.sum() > 25:
                x = np.average(np.linspace(0, 1, len(weights)), weights=weights)
            elif xs:
                x = xs[-1][1]
        xs.append((i, x))
        prev = g
    if not xs:
        raise ValueError("No frames")
    smoothed = np.array(
        [np.median([v for _, v in xs[max(0, j - 3) : j + 4]]) for j in range(len(xs))]
    )
    return np.array(xs)[:, 0], smoothed, h, w, min(fps, 60)


def free_columns(avoid):
    """Widest upright strip (left, right as shares of the width) beside every overlay zone."""
    edges = [0.0]
    strips = []
    for x0, x1 in sorted((z[0], z[2]) for z in avoid):
        strips.append((edges[-1], x0))
        edges.append(max(edges[-1], x1))
    strips.append((edges[-1], 1.0))
    left, right = max(strips, key=lambda s: s[1] - s[0])
    if right - left < 0.5:
        raise ValueError("Overlay covers the active image")
    return left, right


def fit_letterbox(src, start, length, dest, rows, avoid=()):
    """Retain the complete active image on a blurred portrait background; app buttons at a side
    (``avoid``) are cut off, for recordings too small for the reviewed 9:16 crop."""
    top, height = rows
    left, right = free_columns(avoid)
    if not (type(top) is int and type(height) is int and top >= 0 and height >= 300):
        raise ValueError("Invalid active image")
    columns = (f"crop=iw:{height}:0:{top}" if (left, right) == (0.0, 1.0) else
               f"crop=trunc(iw*{right - left:.4f}/2)*2:{height}:trunc(iw*{left:.4f}/2)*2:{top}")
    filters = (f"{columns},fps=30,split=2[base][shot];"
               "[base]scale=180:320:force_original_aspect_ratio=increase,"
               "crop=180:320,gblur=sigma=12,scale=720:1280,setsar=1[bg];"
               "[shot]scale=720:1280:force_original_aspect_ratio=decrease:"
               "force_divisible_by=2,setsar=1[fg];"
               "[bg][fg]overlay=(W-w)/2:(H-h)/2:shortest=1,setsar=1")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", str(start),
                    "-t", str(length), "-i", str(src), "-an", "-filter_complex", filters,
                    "-c:v", "libx264", "-threads", "2", "-preset", "veryfast",
                    "-crf", "17", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                    str(dest)], check=True, timeout=180)


def portrait(src, start, length, dest, avoid=(), *, allow_text=False, area=None):
    """9:16 cut that follows the movement and leaves out the `avoid` zones; with `area` inside that part of the picture."""
    indices, centers, h, w, fps = track(src, start, length, area)
    for zoom in (1.0, 0.78, 0.64):
        ch = int(min(h, w * 16 / 9) * zoom) // 2 * 2
        cw = int(ch * 9 / 16) // 2 * 2
        if cw < 300:
            # a smaller zoom is only tried after text or a logo blocked the larger one
            return "text" if zoom < 1.0 else "crop too small"
        places = placements(w, h, cw, ch, avoid)
        if not places:
            continue  # zoom further so the crop fits beside the logo
        y, free = places[0]
        # one side of the logo for the whole scene: no jump across it mid-shot
        want = float(np.median(centers)) * w - cw / 2
        free = [min(free, key=lambda part: abs(min(max(want, part[0]), part[1]) - want))]
        cmd = [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "bgr24",
            "-s",
            f"{cw}x{ch}",
            "-r",
            str(fps),
            "-i",
            "-",
            "-an",
            "-vf",
            # an app recording keeps its full sharpness; all other imports stay at the size of the archive
            f"scale={'1080:1920' if area and cw > 720 else '720:1280'}:flags=lanczos,setsar=1",
            "-c:v",
            "libx264",
            "-threads",
            "2",
            "-preset",
            "veryfast",
            "-crf",
            "17",
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(dest),
        ]
        blocked = False
        count = 0
        seen = []
        with subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL
        ) as enc:
            for i, rate, frame in frames(src, start, length, area):
                if i / rate < count / fps - 0.00001:
                    continue
                x = nearest(int(np.clip(np.interp(i, indices, centers) * w - cw / 2, 0, w - cw)), free)
                crop = frame[y : y + ch, x : x + cw]
                sample = (
                    count % max(1, round(fps / 3)) == 0 or i == round(rate * length) - 1
                )
                if sample and not allow_text:
                    seen.append(list(text_boxes(crop)))
                    if still_text(seen):
                        blocked = True
                        break
                enc.stdin.write(crop.tobytes())
                count += 1
        blocked = blocked or still_text(seen, run=2)
        if blocked:
            dest.unlink(missing_ok=True)
            continue
        if enc.returncode or count < fps * (length - 0.15):
            raise ValueError("Incomplete scene")
        return None
    return "text"


def fingerprints(path):
    cap = cv2.VideoCapture(str(path))
    try:
        marks = []
        for f in (0.2, 0.5, 0.8):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(f * cap.get(cv2.CAP_PROP_FRAME_COUNT)))
            ok, img = cap.read()
            if not ok:
                raise ValueError("Cannot fingerprint")
            gray = cv2.resize(
                cv2.cvtColor(img, cv2.COLOR_BGR2GRAY),
                (9, 8),
                interpolation=cv2.INTER_AREA,
            )
            marks.append(np.packbits(gray[:, 1:] > gray[:, :-1]).tobytes().hex())
        return marks
    finally:
        cap.release()


def duplicate(marks, known):
    return any(
        len(other) == 3
        and all(
            (int(a, 16) ^ int(b, 16)).bit_count() <= 4 for a, b in zip(marks, other)
        )
        for other in known
    )


def classifier(clip, job):
    import torch

    model, _, tokenize = clip
    routes = []
    prompts = []
    for director, config in directors.load_all().items():
        if job.get("director") and job["director"] != director:
            continue
        for theme, info in (config.get("themes") or {}).items():
            if job.get("theme") and job["theme"] != theme:
                continue
            words = info.get("words") or info.get("search") or []
            if not isinstance(words, list):
                words = []
            routes.append((director, theme))
            prompts.append(
                "cinematic footage of "
                + theme.replace("_", " ")
                + ", "
                + ", ".join(map(str, words[:4]))
            )
    if not routes:
        raise ValueError("Unknown director or theme")
    if job.get("windows") and job.get("theme") == "ballet_dance" and job.get("director"):
        for prompt in (
            "black and white dancers practicing at a ballet barre in a crowded studio",
            "ballet students doing jumps and leg extensions in a dance class",
            "backstage ballet dancers stretching and warming up on the rehearsal floor",
        ):
            routes.append((job["director"], job["theme"]))
            prompts.append(prompt)
    prompts += [
        "a visible watermark or a large advertising logo",
        "a text title card with subtitles",
        "a blank background, out of focus, no subject",
        "a screenshot of a website",
        "a presenter speaking to the camera in a studio",
        # owner, 19 Dec ("nur relevante Szenen"): what long performance / dance films
        # also contain and the archive must not keep
        "a person being interviewed, a talking head",
        "an audience sitting in theatre seats",
        "performers bowing to applause at the curtain call",
        "end credits or a logo on a black screen",
        "an empty stage or an empty room with nobody in it",
    ]
    with torch.inference_mode():
        vectors = torch.cat(
            [model.encode_text(batch) for batch in tokenize(prompts).split(32)]
        )
        vectors = torch.nn.functional.normalize(vectors.float(), dim=-1).cpu().numpy()

    def predict(dna):
        if not dna.get("embedding"):
            raise ValueError("Missing visual embedding")
        scores = vectors @ shot_analysis.decode_embedding(dna["embedding"])
        idx = int(np.argmax(scores))
        if idx >= len(routes) or scores[idx] < 0.19:
            return None
        return (*routes[idx], round(float(scores[idx]), 4))

    return predict


# Owner, 19 Dec: every clip is catalogued with a concrete description, keywords and an
# emotion. Zero-shot against the clip's own visual embedding (OpenCLIP, local, no paid API):
# the labels are what the picture most resembles, not a free-text caption.
EMOTIONS = ("joy", "euphoria", "tenderness", "longing", "melancholy", "tension", "power",
            "calm", "triumph", "loneliness")
MOTIFS = ("a solo dancer", "two dancers in a duet", "a group of dancers", "a ballerina on pointe",
          "a leap in the air", "a fast spin", "a slow graceful movement", "hands and arms in close-up",
          "feet and shoes in close-up", "a face in close-up", "a silhouette against the light",
          "a dark stage with a spotlight", "a dance studio with mirrors", "an outdoor landscape",
          "a city street", "water or rain", "smoke or haze", "black and white footage",
          "warm golden light", "cold blue light", "a runner", "an athlete", "a crowd", "a car")
SHOTS = {"wide": "wide shot", "medium": "medium shot", "close": "close-up"}


def describer(clip):
    """dna -> {"description", "keywords", "emotion", "emotion_score"} from the embedding."""
    import torch

    model, _, tokenize = clip
    prompts = [f"footage with a feeling of {e}" for e in EMOTIONS] + [f"footage of {m}" for m in MOTIFS]
    with torch.inference_mode():
        vectors = torch.cat([model.encode_text(batch) for batch in tokenize(prompts).split(32)])
        vectors = torch.nn.functional.normalize(vectors.float(), dim=-1).cpu().numpy()
    emo_v, motif_v = vectors[: len(EMOTIONS)], vectors[len(EMOTIONS):]

    def describe(dna):
        emb = shot_analysis.decode_embedding(dna["embedding"])
        emo = emo_v @ emb
        mot = motif_v @ emb
        e = int(np.argmax(emo))
        top = [MOTIFS[i] for i in np.argsort(-mot)[:4]]
        shot = SHOTS.get(str(dna.get("shot_size") or ""), "shot")
        movement = ("fast movement" if (dna.get("motion") or 0) > 12
                    else "calm movement" if (dna.get("motion") or 0) > 3 else "little movement")
        light = ("dark" if (dna.get("luma") or 0.5) < 0.25 else "bright" if (dna.get("luma") or 0.5) > 0.65 else "")
        description = f"{shot.capitalize()} of {top[0]}, {top[1]}; {movement}{', ' + light if light else ''}, " \
                      f"mood: {EMOTIONS[e]}"
        keywords = [m.removeprefix("a ").removeprefix("an ").removeprefix("two ") for m in top] + [EMOTIONS[e]]
        return {"description": description, "keywords": keywords, "emotion": EMOTIONS[e],
                "emotion_score": round(float(emo[e]), 4)}

    return describe
