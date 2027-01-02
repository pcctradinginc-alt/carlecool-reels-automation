"""Screen recordings of Instagram, TikTok and YouTube Shorts: where the app's own surface lies, whose post it is, and the
largest clean 9:16 picture beside it.

The original stays as it is; this module only measures. The cut is made by scene_vision.portrait inside `area`.

How the surface is found: text recognition reads the same frames as scene_vision; buttons and icons are edges that stay
where they are while the film behind them changes. Both are only looked for where the apps put them (top bar, column on
the right, name and caption at the bottom), so a sign or a lamp in the film is not taken for a button.

Marks inside the film are something else: a creator's signature, a TikTok or CapCut mark. They are never cut away. Such a
video needs a clean original file (owner, 31 Dec: "Urheberhinweise ... dürfen nicht unbefugt entfernt werden").
Nothing is painted over or invented; what cannot be framed cleanly is left out.
"""
from __future__ import annotations

import re
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher

import cv2
import numpy as np

from . import scene_vision

SAMPLES = 14            # frames looked at across the recording
READ_WIDTH = 1080       # text recognition: the numbers under the icons are small
EDGE_WIDTH = 270
SEEN = 0.6              # read in at least this share of the frames
MIN_SIDE = 480          # smaller cuts look soft in a Reel (1080 wide)
MIN_SMALL = 360         # ... and this one for single recordings the owner wants all the same ("small_cut_ok" in the delivery list)
MIN_MOTION = 0.5        # share of the film's movement a cut has to keep
MIN_DANCE = 0.7         # dance is only shown whole: no scene without the legs
WARN_MOTION = 0.8
DANCE = {"ballet_dance", "hiphop_archive"}
PAD = 0.012
STATUS_BAR = 0.05       # clock and battery stand above this line
PLACES = 0.85           # a cut that much smaller is taken when it keeps the head or the legs

APP_WORDS = {
    "instagram": {"reels", "freunde", "friends", "folgen", "follow", "gefolgt", "kommentar", "mehr", "edits"},
    "tiktok": {"entdecken", "explore", "following", "you", "dich", "posteingang", "inbox", "profil", "profile", "shop", "live"},
    "youtube": {"shorts", "abonnieren", "subscribe", "remix"},
}
SURE_WORDS = set().union(*APP_WORDS.values()) - {"you", "live", "mehr", "shop", "friends", "freunde"}     # these are said in films too
FOLLOW = {"folgen", "follow", "gefolgt", "following", "abonnieren", "subscribe", "abonniert", "subscribed"}
CLOCK = re.compile(r"\d{1,2}[:.]\d{2}")
COUNT = re.compile(r"(\d{1,3}(?:[.,]\d{3})+|\d+(?:[.,]\d+)?)\s*(tsd|mio|k|m|b)?\.?", re.I)
MARK = re.compile(r"tiktok|capcut|kwai|snapchat|likee|©|\(c\)|copyright|www\.|\.com\b|^@[a-z0-9._]{3,}$|filmed|shot\s?by|edit(ed)?\s?by|"
                  r"prod\.", re.I)
NAME = re.compile(r"[a-z0-9._-]{3,30}")
NOT_A_NAME = FOLLOW | {"mehr", "more", "reels", "original", "audio", "originalton", "original-audio", "anzeige", "gesponsert", "sponsored"}
LABELS = {("instagram", 5): ("likes", "comments", "reposts", "shares", "saves"), ("tiktok", 4): ("likes", "comments", "saves", "shares")}
ICON = 0.014            # taller than this is no letter of the surface
COLUMN = (0.06, 0.38)   # the column of buttons: half its width with the widest number, and where it starts at the latest
NAME_LINE = 0.782       # Instagram on the whole screen of a phone: picture, name and follow button stand from here on (six recordings)
PHONE = 1.95            # as narrow as the whole screen of a phone
# Instagram on the whole screen of a phone, for recordings nothing could be read from: clock, battery and heading, and one of
# the buttons (24 recordings of 1 Jan: their middle always at 0.92 of the width, to a hundredth)
STANDARD = {"top": (0.0, 0.0, 1.0, 0.125), "button": (0.887, 0.582, 0.957, 0.607)}
FILM_WIDTH = 0.8        # right of this stands the column of buttons: white icons on a black bar are no film
CUT = 4                 # version of the clean cut; an older one of the same recording makes room for a new one
CLEAN = 2               # the oldest version whose cuts may be shown (four with a rest are in data/blocked-clips.json)
STRIPS = ((0.0, 0.74, 0.86, 0.93), (0.8, 0.4, 1.0, 0.92))       # name and caption; the column of buttons


# ---- looking ------------------------------------------------------------------------------------
def pictures(src, n: int = SAMPLES) -> list[np.ndarray]:
    cap = cv2.VideoCapture(str(src))
    try:
        total, out = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)), []
        for k in range(n):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * (k + 0.5) / n))
            ok, frame = cap.read()
            if ok:
                out.append(frame)
        return out
    finally:
        cap.release()


def still_edges(frames) -> np.ndarray:
    """Edges that stay in place: buttons, icons, bars (and whatever stands still in the film)."""
    maps = []
    for f in frames:
        g = cv2.cvtColor(cv2.resize(f, (EDGE_WIDTH, round(f.shape[0] * EDGE_WIDTH / f.shape[1])), interpolation=cv2.INTER_AREA),
                         cv2.COLOR_BGR2GRAY).astype(np.float32)
        maps.append(np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1)))
    maps = np.array(maps)
    return (np.percentile(maps, 20, axis=0) > 60).astype(np.uint8)


def film_rows(frames) -> tuple[float, float]:
    """Top and bottom of the moving picture; bars and the app's empty areas are flat in every frame."""
    small = np.array([cv2.cvtColor(cv2.resize(f, (90, 200), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY) for f in frames],
                     dtype=np.float32)[:, :, :round(90 * FILM_WIDTH)]
    alive = (small.std(axis=0).mean(axis=1) > 1.5) | (small.mean(axis=0).std(axis=1) > 12)
    best, start = (0, 0), None
    for y, on in enumerate([*alive, False]):
        if on and start is None:
            start = y
        elif not on and start is not None:
            gap = next((k for k in range(y, min(y + 6, 200)) if alive[k]), None)      # a dark strip inside the film
            if gap is not None:
                continue
            best, start = max(best, (start, y), key=lambda b: b[1] - b[0]), None
    return best[0] / 200, best[1] / 200


def surface_words(frames, groups: int = 3) -> list[list[tuple[str, tuple]]]:
    """The app's own words, freed from the film: it stands still in front of a moving picture, so only what is bright in
    every picture of a group stays. One reading per group; what the groups agree on is taken as read."""
    out = []
    for k in range(groups):
        still = np.min([cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in frames[k::groups]], axis=0).astype(np.int32)
        ink = np.clip(255 - (still - 110) * 255 // 110, 0, 255).astype(np.uint8)       # dark letters on white
        h, w = ink.shape
        seen = []
        for x0, y0, x1, y1 in STRIPS:
            part = ink[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)].copy()
            # everything taller than a letter is an icon or the profile picture; never the flat "_" of a user name
            n, shapes, stats, _ = cv2.connectedComponentsWithStats((part < 160).astype(np.uint8))
            drop = [i for i in range(1, n) if stats[i, 3] > ICON * h]
            part[cv2.dilate(np.isin(shapes, drop).astype(np.uint8), np.ones((5, 5), np.uint8)) > 0] = 255
            part = cv2.cvtColor(part, cv2.COLOR_GRAY2BGR)
            part = cv2.copyMakeBorder(part, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=(255, 255, 255))
            ph, pw = part.shape[:2]
            for text, (a, b, c, d) in scene_vision.words(part, 2 * pw, x0 > 0.5):
                seen.append((text, (x0 + (a * pw - 20) / w, y0 + (b * ph - 20) / h, x0 + (c * pw - 20) / w, y0 + (d * ph - 20) / h)))
        out.append(seen)
    return out


# ---- reading ------------------------------------------------------------------------------------
def number(text: str) -> int | None:
    """"636", "15,3 Tsd.", "1.204", "2,1 Mio.", "12.4K" as a number."""
    m = COUNT.fullmatch(text.strip())
    if not m:
        return None
    digits, unit = m[1], (m[2] or "").lower()
    if unit:
        return round(float(digits.replace(",", ".")) * {"tsd": 1e3, "k": 1e3, "mio": 1e6, "m": 1e6, "b": 1e9}[unit])
    return int(re.sub(r"[.,]", "", digits)) if re.fullmatch(r"\d+|\d{1,3}([.,]\d{3})+", digits) else None


def rows_of(words) -> list[tuple[str, tuple]]:
    """Words on one line, close together, joined: (text, box)."""
    out: list[list] = []
    for text, box in sorted(words, key=lambda w: (round((w[1][1] + w[1][3]) / 2, 2), w[1][0])):
        for row in out:
            b = row[1]
            if abs((b[1] + b[3]) / 2 - (box[1] + box[3]) / 2) < 0.008 and -0.01 <= box[0] - b[2] < 0.025:
                row[0] += " " + text
                row[1] = (min(b[0], box[0]), min(b[1], box[1]), max(b[2], box[2]), max(b[3], box[3]))
                break
        else:
            out.append([text, box])
    return [tuple(r) for r in out]


def steady(per_frame, share: float = SEEN) -> str:
    """The value read in most frames, or "" when the readings do not agree."""
    values = Counter(v for v in per_frame if v)
    if not values:
        return ""
    value, n = values.most_common(1)[0]
    return value if n >= share * len(per_frame) else ""


def counts(per_frame) -> list[int]:
    """The numbers under the buttons on the right, from the top; [] when they are not read reliably."""
    found = Counter()
    for words in per_frame:
        column = rows_of([w for w in words if w[1][0] > 0.8 and w[1][1] > 0.25])
        read = sorted((box[1], number(text)) for text, box in column if number(text) is not None)
        found[tuple(n for _, n in read)] += 1
    value, n = found.most_common(1)[0] if found else ((), 0)
    return list(value) if value and n >= SEEN * len(per_frame) else []


def poster(per_frame, platform: str) -> dict:
    """Who posted the video: the user name beside the follow button, or the line with "@"; only what most frames agree on."""
    names = []
    for words in per_frame:
        low = [(t, b) for t, b in words if b[1] > 0.6 and b[0] < 0.7]
        button = next((b for t, b in low if t.lower().strip("•· ") in FOLLOW), None)
        at = next((t for t, b in low if re.fullmatch(r"@[\w.\-]{3,30}", t)), None)
        beside = [(b[0], t) for t, b in low if button and b[2] <= button[0] + 0.01 and abs(b[1] + b[3] - button[1] - button[3]) < 0.045
                  and t.lower() not in NOT_A_NAME and NAME.fullmatch(t.lower().rstrip(".,•·"))] if button else []
        # on Instagram the name is the upper of two lines beside the button
        if button and beside:
            top = min(b[1] for t, b in low if (b[0], t) in beside)
            beside = [(x, t) for (x, t) in beside if any(t == t2 and b[0] == x and b[1] < top + 0.012 for t2, b in low)]
        raw = at or (min(beside)[1] if beside else "")
        if beside and not at:       # a name has no gap: another word right beside it means that it was read in pieces
            mine = next(b for t, b in low if (b[0], t) == min(beside))
            if any(b is not mine and abs(b[1] + b[3] - mine[1] - mine[3]) < 0.01 and -0.005 < b[0] - mine[2] < 0.03
                   and sum(c.isalnum() for c in t) >= 2 for t, b in low if t.lower() not in NOT_A_NAME):
                raw = ""
        text = raw.lstrip("@").lower().rstrip(".,•·")
        names.append(text if NAME.fullmatch(text) and not text.isdigit() else "")
    name = steady(names)
    if not name:
        return {}
    return {"creator_handle": name, "creator_platform": platform, "creator_role": "uploader", "metadata_confidence": "read",
            "read_share": round(names.count(name) / len(names), 2)}


def app_of(per_frame, column=()) -> str:
    """Which app this is, or "" when the recording shows none. With its column of buttons in the picture, two words are
    enough: a post opened from a profile shows no headings, and small words in front of a busy picture are often missed."""
    seen = Counter()
    for words in per_frame:
        texts = {t.lower().strip(".,!•· ") for t, b in words if b[1] < 0.16 or b[1] > 0.7}
        for app, own in APP_WORDS.items():
            seen[app] += len(texts & own)
    app, n = seen.most_common(1)[0] if seen else ("", 0)
    return app if n >= (min(2, len(per_frame)) if column else len(per_frame)) else ""       # else one word per frame on average


def marks(per_frame, inside) -> list[str]:
    """Signs of authorship or of another app inside the clean picture, read in at least two frames."""
    x0, y0, x1, y1 = inside
    found = Counter()
    for words in per_frame:
        hits = {MARK.search(t)[0].lower() for t, b in rows_of([w for w in words if x0 <= (w[1][0] + w[1][2]) / 2 <= x1
                                                               and y0 <= (w[1][1] + w[1][3]) / 2 <= y1]) if MARK.search(t)}
        hits |= {MARK.search(t)[0].lower() for t, b in words if MARK.search(t) and x0 <= (b[0] + b[2]) / 2 <= x1
                 and y0 <= (b[1] + b[3]) / 2 <= y1}
        found.update(hits)
    return sorted(m for m, n in found.items() if n >= 2)


# ---- the surface --------------------------------------------------------------------------------
def _boxes(mask, x0, y0, x1, y1) -> list[tuple]:
    """Connected still shapes inside a region, as shares of the picture."""
    h, w = mask.shape
    part = mask[int(y0 * h):int(y1 * h), int(x0 * w):int(x1 * w)]
    n, _, stats, _ = cv2.connectedComponentsWithStats(cv2.dilate(part, np.ones((3, 3), np.uint8)))
    return [((x0 * w + a) / w, (y0 * h + b) / h, (x0 * w + a + c) / w, (y0 * h + b + d) / h)
            for a, b, c, d, size in stats[1:n] if size >= 12]


def zones(per_frame, mask, rows, surface=(), column_of=(), fields=(), name_line=None) -> list[tuple]:
    """The areas of the app: top bar, column of buttons (`column_of`: as `buttons` saw it), name and caption with everything
    below, from the badge above them on (`fields`: as `badges` saw it), from `name_line` on at the latest: a white name on a
    light floor is not read, and then only the caption below it was taken for the surface."""
    stay = scene_vision.persistent_boxes([[b for _, b in words] for words in per_frame])
    out = []
    # top: clock and battery, then the app's own heading (back arrow, "Reels")
    top = [b for b in stay if b[3] < 0.16] + [b for b in _boxes(mask, 0, 0, 0.16, 0.16) if b[3] < 0.13]
    if top:
        out.append((0.0, 0.0, 1.0, max([b[3] for b in top if b[1] < STATUS_BAR] or [0.0]) + PAD))
        out += [(max(0.0, b[0] - PAD), 0.0, min(1.0, b[2] + PAD), b[3] + PAD) for b in top if b[1] >= STATUS_BAR]
    # column on the right: at least three numbers or icons above each other
    column = [b for b in stay if b[0] >= 0.8 and b[1] >= 0.25 and b[3] - b[1] < 0.09]
    icons = [b for b in _boxes(mask, 0.8, 0.25, 1, 0.97) if b[3] - b[1] < 0.06 and b[2] - b[0] < 0.12]
    middle = float(np.median([(b[0] + b[2]) / 2 for b in column or icons])) if column or icons else 0.0
    column += [b for b in icons if abs((b[0] + b[2]) / 2 - middle) < 0.03]      # what stands above or below the numbers
    if column_of:       # seen as shapes: no number has to be read
        middle = float(np.median([(b[0] + b[2]) / 2 for b in column_of]))
        column = [b for b in column if abs((b[0] + b[2]) / 2 - middle) < 0.03]
        column += [*column_of, (middle - COLUMN[0], COLUMN[1], middle, COLUMN[1])]
    if column_of or len({round((b[1] + b[3]) / 2, 1) for b in column}) >= 3:
        out.append((max(0.0, min(b[0] for b in column) - PAD), max(0.0, min(b[1] for b in column) - PAD), 1.0, 1.0))
    # bottom: from the line with the follow button (or the first lasting text) down
    def line(words):
        return min((b[1] for t, b in words if b[1] > 0.6 and b[0] < 0.75 and (t.lower().strip("•· ") in FOLLOW or t.startswith("@"))),
                   default=None)
    low = [y for y in map(line, list(per_frame) + list(surface)) if y is not None]
    y = float(np.median(low)) - 0.012 if len(low) >= 3 else min((b[1] for b in stay if b[1] > 0.7 and b[0] < 0.6), default=None)
    if fields:
        y = min([b[1] for b in fields] + ([y] if y is not None else []))
    if name_line is not None:
        y = min(name_line, name_line if y is None else y)
    if y is not None:
        out.append((0.0, max(0.0, y - PAD), 1.0, 1.0))
    # what is no film at all
    if rows[0] > 0.02:
        out.append((0.0, 0.0, 1.0, rows[0]))
    if rows[1] < 0.98:
        out.append((0.0, rows[1], 1.0, 1.0))
    return [tuple(round(v, 4) for v in z) for z in out]


def places(w: int, h: int, avoid) -> list[tuple[int, int, int, int]]:
    """Clean 9:16 pictures (px: x0, y0, x1, y1) that touch no zone, the largest first, then others further up or down of
    nearly the same size. Each is widened to the free width at its height, so that the cut can follow the movement."""
    full, found = min(h, w * 16 / 9), []
    for y in np.arange(0, h * 0.6, h * 0.01):
        for size in np.arange(1.0, 0.2, -0.01):
            ch = full * size
            cw = ch * 9 / 16
            if y + ch > h:
                continue
            free = [(0.0, float(w))]
            for x0, y0, x1, y1 in avoid:
                if y1 * h > y and y0 * h < y + ch:
                    free = [p for a, b in free for p in ((a, min(b, x0 * w)), (max(a, x1 * w), b)) if p[1] - p[0] >= cw]
            if free:
                a, b = max(free, key=lambda p: p[1] - p[0])
                found.append((ch, (int(np.ceil(a)), int(np.ceil(y)), int(b), int(y + ch))))
                break
    found.sort(key=lambda f: (-round(f[0]), abs(f[1][1] + f[0] / 2 - h / 2)))
    found = [area for ch, area in found if ch >= PLACES * found[0][0]]
    out: list[tuple[int, int, int, int]] = []
    # the largest, the highest and the lowest are always offered
    for area in found[:1] + sorted(found, key=lambda a: a[1])[:1] + sorted(found, key=lambda a: -a[3])[:1] + found:
        if all(abs(area[1] - o[1]) >= 0.03 * h for o in out):
            out.append(area)
    return out


def moved(frames_pairs, area) -> float:
    """Share of the film's movement that lies inside the area."""
    x0, y0, x1, y1 = area
    inside = total = 0.0
    for a, b in frames_pairs:
        d = np.maximum(cv2.absdiff(a, b).astype(np.float32) - 12, 0)
        h, w = d.shape
        total += float(d.sum())
        inside += float(d[int(y0 * h):int(np.ceil(y1 * h)), int(x0 * w):int(np.ceil(x1 * w))].sum())
    return round(inside / total, 3) if total else 1.0


def pairs(src, rows, start: float = 0.0, length: float | None = None, n: int = 24):
    """Neighbouring small frames, only the film's own rows (empty bars of the app are no movement)."""
    cap, out = cv2.VideoCapture(str(src)), []
    try:
        total, fps = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)), cap.get(cv2.CAP_PROP_FPS) or 30
        first, count = start * fps, (length * fps if length else total)
        for k in range(n):
            two = []
            at = int(first + count * (k + 0.5) / n)
            for f in (at, at + round(fps / 10)):
                cap.set(cv2.CAP_PROP_POS_FRAMES, min(f, total - 1))
                ok, im = cap.read()
                if ok:
                    g = cv2.cvtColor(cv2.resize(im, (108, 234), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
                    g[:int(rows[0] * 234)] = 0
                    g[int(rows[1] * 234):] = 0
                    two.append(g)
            if len(two) == 2:
                out.append(two)
    finally:
        cap.release()
    return out


def faces(frame) -> list[tuple[float, float, float, float]]:
    """Faces from the front and from both sides, as shares of the picture."""
    front, side = (cv2.CascadeClassifier(cv2.data.haarcascades + f"haarcascade_{n}.xml") for n in ("frontalface_default", "profileface"))
    g = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    g = cv2.resize(g, (540, round(g.shape[0] * 540 / g.shape[1])), interpolation=cv2.INTER_AREA)
    h, w = g.shape
    found = [tuple(r) for finder in (front, side) for r in finder.detectMultiScale(g, 1.1, 4, minSize=(44, 44))]
    found += [(w - x - a, y, a, b) for x, y, a, b in side.detectMultiScale(cv2.flip(g, 1), 1.1, 4, minSize=(44, 44))]
    return [(float(x / w), float(y / h), float((x + a) / w), float((y + b) / h)) for x, y, a, b in found]


def heads_cut(found, area) -> float:
    """Share of the pictures with a face in which the area cuts into it (or leaves it out)."""
    with_face = [f for f in found if f]
    if len(with_face) < 2:          # one picture alone can be a wrong find
        return 0.0
    x0, y0, x1, y1 = area

    def kept(b):
        # a face needs a little room above it: the finder starts at the forehead
        top = b[1] - 0.25 * (b[3] - b[1])
        return max(0.0, min(b[2], x1) - max(b[0], x0)) * max(0.0, min(b[3], y1) - max(top, y0)) / ((b[2] - b[0]) * (b[3] - top))
    return sum(any(kept(b) < 0.8 for b in f) for f in with_face) / len(with_face)


def framing(src, areas, rows, theme: str = "", start: float = 0.0, length: float | None = None) -> dict:
    """The place for one scene that keeps heads and movement: {area, width, motion, warnings, refused}."""
    cap = cv2.VideoCapture(str(src))
    w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    fps, total = cap.get(cv2.CAP_PROP_FPS) or 30, int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    seen = []
    for k in range(10):
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(start * fps + (length * fps if length else total) * (k + 0.5) / 10))
        ok, frame = cap.read()
        if ok:
            seen.append(faces(frame))
    cap.release()
    moving = pairs(src, rows, start, length)

    def judge(area):
        share = (area[0] / w, area[1] / h, area[2] / w, area[3] / h)
        return moved(moving, share), heads_cut(seen, share)
    judged = [(area, *judge(tuple(area))) for area in areas]
    # the first (largest) place wins unless another one clearly keeps more
    area, motion, cut = max(judged, key=lambda j: (round(j[1] - 0.6 * j[2], 1), j[0] == judged[0][0]))
    out = {"area": [int(v) for v in area], "width": int((area[3] - area[1]) * 9 / 16), "motion": motion, "warnings": [], "refused": ""}
    if motion < (MIN_DANCE if theme in DANCE else MIN_MOTION):
        out["refused"] = "movement cut off"
    if motion < WARN_MOTION:
        out["warnings"].append(f"Bewegung angeschnitten ({round(100 * motion)} % im Bild)")
    if cut > 0.25:
        out["warnings"].append("Kopf teilweise angeschnitten")
    if out["width"] < 720:
        out["warnings"].append(f"geringe Auflösung nach dem Zuschnitt ({out['width']} px breit)")
    return out


def phone_screen(src) -> bool:
    """A picture as narrow as the whole screen of a phone: a screen recording, whatever its delivery list says."""
    cap = cv2.VideoCapture(str(src))
    w, h = cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)
    cap.release()
    return w > 0 and h / w >= PHONE


def known(told: str, whole: bool) -> bool:
    """The app the delivery list names, for a recording whose words could not be read: small white letters in front of a
    busy picture are missed (1 Jan: nine of 27 recordings). Only Instagram on the whole screen of a phone: there it is
    known where everything stands (STANDARD, NAME_LINE)."""
    return told == "instagram" and whole


def study(src, told: str = "", avoid=(), small: bool = False) -> dict:
    """What the import needs to know about one recording: app, creator, zones and the clean places. `refused` names why no
    clean scene can be cut from it. `told`: the app the delivery list names; `avoid`: places of the surface seen by eye;
    `small`: the owner wants this recording although its clean picture is smaller than MIN_SIDE."""
    frames = pictures(src)
    if len(frames) < 4:
        raise ValueError("No frames")
    h, w = frames[0].shape[:2]
    per_frame = [list(scene_vision.words(f, READ_WIDTH)) for f in frames]
    column, fields = buttons(frames), badges(frames)
    whole = h / w >= PHONE
    app = app_of(per_frame, column)
    if not app and known(told, whole):
        app, column = told, column or [STANDARD["button"]]
        if not any(z[1] == 0 for z in avoid):       # with or without a heading: who looked at it knows better
            avoid = [*avoid, STANDARD["top"]]
    rows = film_rows(frames)
    result = {"app": app, "size": [w, h], "creator": {}, "zones": [], "rows": list(rows), "areas": [], "marks": [], "refused": ""}
    if not app:
        return dict(result, refused="no app surface found")
    surface = surface_words(frames)
    result["creator"] = poster(surface, app)
    seen = counts(surface)
    names = LABELS.get((app, len(seen)))
    if names:       # one number missed would shift all the others: then none is kept
        result["creator"]["seen_counts"] = dict(zip(names, seen))
    result["zones"] = zones(per_frame, still_edges(frames), rows, surface, column, fields,
                            NAME_LINE if app == "instagram" and whole else None)
    result["zones"] += [tuple(z) for z in avoid]
    areas = places(w, h, result["zones"])
    if not areas or (areas[0][3] - areas[0][1]) * 9 / 16 < (MIN_SMALL if small else MIN_SIDE):
        return dict(result, refused="crop too small")
    result["areas"] = [list(a) for a in areas]
    result["marks"] = sorted({m for a in areas for m in marks(per_frame, (a[0] / w, a[1] / h, a[2] / w, a[3] / h))})
    if result["marks"]:
        result["refused"] = "mark in the film"
    return result


def clean(entry) -> bool:
    """Whether this cut of a recording of an app was made without the app around it."""
    return version(entry) >= CLEAN


def version(entry) -> int:
    """By which rules this cut was made; below CUT it makes room when its recording is delivered again."""
    return (entry.get("prep") or {}).get("v", 1)


def left_over(piece) -> str:
    """The finished cut once more: "app" when something of the surface is still there, "text" for other lasting text."""
    frames = pictures(piece, 6)
    per_frame = [list(scene_vision.words(f, READ_WIDTH)) for f in frames]
    if left_over_words(per_frame) or buttons(frames) or badges(frames):
        return "app"
    return "text" if scene_vision.persistent_boxes([[b for _, b in words] for words in per_frame], share=0.6) else ""


def left_over_words(per_frame) -> bool:
    """Words and numbers of an app's surface in at least two readings."""
    known = SURE_WORDS
    app = sum(any(t.lower().strip(".,•· ") in known or CLOCK.fullmatch(t) for t, _ in words) for words in per_frame)
    column = [sum(b[0] > 0.8 and number(t) is not None for t, b in words) for words in per_frame]
    return app >= 2 or sum(n >= 2 for n in column) >= 3


# ---- the finished Reel --------------------------------------------------------------------------
READS = 4               # readings per second of the finished Reel
STAYS = 0.006           # a laid-over line keeps its height this exactly (share of the picture); lettering in the film drifts
LASTS = 0.5             # ... in at least this share of the readings of a shot
OWN_PAD = 0.012
STRETCH_S = 2.0         # a clip is judged in stretches of this length before the edit
READERS = 4             # text recognition runs beside itself; the order of the readings stays


def in_place(per_frame, wanted, times: int = 2) -> list[tuple]:
    """Lines and words that `wanted` accepts and that were read `times` times with the same text at the same place. An app
    stands still on the screen; what text recognition imagines in a moving picture is somewhere else every time."""
    seen: list[list] = []
    for n, words in enumerate(per_frame):
        for text, box in {(t.lower().strip(".,•· "), b) for t, b in [*rows_of(words), *words] if wanted(t)}:
            x, y = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
            same = next((s for s in seen if s[0] == text and abs(s[1] - x) <= 2 * STAYS and abs(s[2] - y) <= STAYS), None)
            if same is None:
                seen.append([text, x, y, {n}, box])
            else:
                same[3].add(n)
    return [(s[0], s[4]) for s in seen if len(s[3]) >= times]


def surface_in(per_frame) -> list[tuple]:
    """Words of an app, a clock at the top, or at least two numbers above each other at the right edge (their middles stand
    on one line; two branches read as "7" somewhere at the edge do not)."""
    out = in_place(per_frame, lambda t: t.lower().strip(".,•· ") in SURE_WORDS)
    out += [s for s in in_place(per_frame, lambda t: CLOCK.fullmatch(t.strip())) if s[1][3] < 0.12]
    column = [s for s in in_place(per_frame, lambda t: number(t) is not None, 3) if s[1][0] > 0.8]
    above = [s for s in column if any(round(s[1][1], 2) != round(o[1][1], 2) and
                                      abs(s[1][0] + s[1][2] - o[1][0] - o[1][2]) / 2 < COLUMN[0] for o in column)]
    return out + above


def signed(per_frame) -> list[tuple]:
    """Names and marks of an author or of another app. A lone © is mostly a lamp or a wheel: it counts with words beside it."""
    def wanted(text):
        hit = MARK.search(text)
        return hit and (hit[0].lower() not in ("©", "(c)") or sum(c.isalnum() for c in text.replace(hit[0], "")) >= 4)
    return in_place(per_frame, wanted)


def lasting_lines(per_frame) -> list[tuple]:
    """Lines at one height in at least half of the readings: a title, a subtitle, also one whose words keep changing.
    Two readings with the same words, or three with others, are the least that counts."""
    rows = [[(t, b) for t, b in rows_of(words) if sum(c.isalpha() for c in t) >= 3 or number(t) is not None and len(t) >= 2]
            for words in per_frame]
    need, out = max(2, int(np.ceil(LASTS * len(per_frame)))), []
    for text, box in (r for frame in rows for r in frame):
        middle = (box[1] + box[3]) / 2
        same = [next(((t, b) for t, b in frame if abs((b[1] + b[3]) / 2 - middle) <= STAYS
                      and min(b[2], box[2]) > max(b[0], box[0])), None) for frame in rows]
        same = [s for s in same if s]
        alike = sum(SequenceMatcher(None, text.lower(), t.lower()).ratio() >= 0.6 for t, _ in same)
        if len(same) >= max(need, 3) or alike >= need:
            if not any(abs((b[1] + b[3]) / 2 - middle) <= 2 * STAYS for _, b in out):
                out.append((text, box))
    return out


def buttons(frames) -> list[tuple]:
    """A column of small white shapes of one size near the right edge. In the darkest picture over time only what is white in
    every reading stays bright: the buttons of an app, hardly ever anything of a film (measured on 86 real cuts: none taken
    for buttons; 82 of 86 columns drawn into them found)."""
    if len(frames) < 4:
        return []
    w, h = 540, 960
    grey = np.array([cv2.cvtColor(cv2.resize(f, (w, h), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY) for f in frames])
    darkest = np.percentile(grey, 10, axis=0).astype(np.uint8)
    white = ((cv2.morphologyEx(darkest, cv2.MORPH_TOPHAT, np.ones((25, 25), np.uint8)) >= 100) & (darkest >= 150)).astype(np.uint8)
    icons = sorted((b for b in _boxes(cv2.dilate(white, np.ones((3, 3), np.uint8)), 0.8, 0.25, 1, 0.97)
                    if 0.012 < b[3] - b[1] < 0.06 and 0.02 < b[2] - b[0] < 0.12), key=lambda b: b[1])
    best: list[tuple] = []
    for a in icons:
        line: list[tuple] = []
        for b in icons:
            if abs((b[0] + b[2]) - (a[0] + a[2])) / 2 < 0.015 and 0.5 < (b[3] - b[1]) / (a[3] - a[1]) < 2:
                if line and not 0.03 <= (b[1] + b[3] - line[-1][1] - line[-1][3]) / 2 <= 0.2:
                    line = []
                line.append(b)
            if len(line) > len(best):
                best = list(line)
    return best if len(best) >= 3 else []


def badges(frames) -> list[tuple]:
    """The field "Mit Edits erstellt" above the name: strongly coloured, still, always as wide and as flat (measured on 21
    recordings: found in the two that have it, at one place to a thousandth, and nothing else taken for it)."""
    if len(frames) < 4:
        return []
    w, h = 540, 960
    small = [cv2.resize(f, (w, h), interpolation=cv2.INTER_AREA) for f in frames]
    move = np.percentile(small, 85, axis=0) - np.percentile(small, 15, axis=0)
    _, colour, light = cv2.split(cv2.cvtColor(np.median(small, axis=0).astype(np.uint8), cv2.COLOR_BGR2HSV))
    field = ((move.max(axis=2) < 24) & (colour > 150) & (light > 120)).astype(np.uint8)
    n, _, stats, _ = cv2.connectedComponentsWithStats(cv2.morphologyEx(field, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8)))
    return [(a / w, b / h, (a + c) / w, (b + d) / h) for a, b, c, d, size in stats[1:n]
            if b > 0.6 * h and a < 0.2 * w and 0.2 < c / w < 0.45 and 0.02 < d / h < 0.06 and size > 0.85 * c * d]


def finished(path, cuts=(), own=(), tell=False, reads=READS) -> dict:
    """The delivered Reel, every shot over its whole length: text that lies over the film and anything of an app.

    `own`: (box, until_s) of the Reel's own lines, (box, until_s, from_s) of its cover at the end. {"clean", "found": [{"shot", "what", "from_s", "to_s"}], "readings"};
    clean is None when nothing could be read (no text recognition): that is never a pass. What was read is not kept,
    except with `tell`, for the private report of a trial."""
    cap = cv2.VideoCapture(str(path))
    try:
        fps, total = cap.get(cv2.CAP_PROP_FPS) or 24.0, int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if not total:
            return {"clean": None, "found": [], "readings": 0, "error": "no picture"}
        edges = [0, *(round(c * fps) for c in sorted(cuts)), total]
        wanted = {}
        for shot, (a, b) in enumerate(zip(edges, edges[1:]), 1):
            n = max(4, round((b - a) / fps * reads))
            for f in sorted({min(b - 1, a + int((b - a) * (k + 0.5) / n)) for k in range(n)}):
                wanted[f] = shot
        shots: dict[int, list] = {}
        for f in range(total):
            ok, frame = cap.read()
            if not ok:
                break
            if f in wanted:         # 4 K or not: read at one size, and only that is kept
                small = cv2.resize(frame, (READ_WIDTH, round(frame.shape[0] * READ_WIDTH / frame.shape[1])), interpolation=cv2.INTER_AREA)
                shots.setdefault(wanted[f], []).append((f / fps, small))
    finally:
        cap.release()
    found, readings = [], 0
    read = lambda picture: list(scene_vision.words(picture[1], READ_WIDTH))     # noqa: E731
    try:
        with ThreadPoolExecutor(READERS) as pool:
            read_of = {shot: list(pool.map(read, seen)) for shot, seen in sorted(shots.items())}
        for shot, pictures_ in sorted(shots.items()):
            per_frame = []
            for (at, _), words in zip(pictures_, read_of[shot]):
                mine = [box for box, until, *since in own if (since[0] if since else 0.0) - 0.1 <= at <= until + 0.1]
                per_frame.append([(t, b) for t, b in words if not any(
                    m[0] - OWN_PAD <= (b[0] + b[2]) / 2 <= m[2] + OWN_PAD and m[1] - OWN_PAD <= (b[1] + b[3]) / 2 <= m[3] + OWN_PAD
                    for m in mine)])
                readings += 1
            shown = [f for _, f in pictures_]
            hits = {"app": surface_in(per_frame) + [("button", b) for b in buttons(shown)] + [("badge", b) for b in badges(shown)],
                    "mark": signed(per_frame), "text": lasting_lines(per_frame)}
            what = next((k for k, v in hits.items() if v), "")
            if what:
                found.append({"shot": shot, "what": what, "from_s": round(pictures_[0][0], 2), "to_s": round(pictures_[-1][0], 2),
                              **({"read": {k: [[t, [round(float(x), 3) for x in b]] for t, b in v] for k, v in hits.items() if v}} if tell else {})})
    except (OSError, subprocess.SubprocessError, ValueError) as exc:        # no tesseract, or it did not answer
        return {"clean": None, "found": found, "readings": readings, "error": type(exc).__name__}
    return {"clean": not found, "found": found, "readings": readings}


def with_text(paths: dict) -> dict:
    """{key: "app" | "mark" | "text"} of the clips (key → file) that show text somewhere, looked at in stretches as long as
    a shot. Read before the edit: then the finished Reel seldom needs its one repair for it, and its check stays the judge."""
    out = {}
    for key, path in paths.items():
        cap = cv2.VideoCapture(str(path))
        seconds = cap.get(cv2.CAP_PROP_FRAME_COUNT) / (cap.get(cv2.CAP_PROP_FPS) or 24.0)
        cap.release()
        found = finished(path, [STRETCH_S * k for k in range(1, max(1, int(seconds / STRETCH_S)))], reads=2)["found"]
        if found:
            out[key] = min((f["what"] for f in found), key=("app", "mark", "text").index)
    return out


# ---- trial on originals of the archive ----------------------------------------------------------
def sheet(src, found: dict) -> bytes:
    """Five frames with the zones (red) and the clean picture (green), for the eye."""
    out = []
    for im in pictures(src, 5):
        h, w = im.shape[:2]
        for z in found["zones"]:
            cv2.rectangle(im, (int(z[0] * w), int(z[1] * h)), (int(z[2] * w) - 1, int(z[3] * h) - 1), (0, 0, 255), 6)
        for a in [found["area"]] if found.get("area") else []:
            cv2.rectangle(im, (a[0], a[1]), (a[2], a[3]), (0, 255, 0), 8)
        out.append(cv2.resize(im, (360, round(360 * h / w)), interpolation=cv2.INTER_AREA))
    return cv2.imencode(".jpg", np.hstack(out), [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()


def main(ids) -> int:
    """Looks at originals that are already in the archive and changes nothing there. The public log only says what was
    found; names, numbers and pictures go into the private repository (catalog/ui-check/)."""
    import base64
    import json
    import tempfile
    import time
    from pathlib import Path

    from . import creators, scene_store
    client, bucket, clips = scene_store.runtime()
    known = {str(e.get("camera_id")): (e["source_hash"], str(e.get("theme") or "")) for e in clips.values() if e.get("camera_id")}
    theme_of = {name[:8]: theme for name, (_, theme) in known.items()}
    for sha, record in creators.read(client)[0].items():        # originals without a single usable cut
        known.setdefault(str(record.get("id")), (sha, theme_of.get(str(record.get("id"))[:8], "")))
    for name in ids:
        sha, theme = known[name]
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "original.mov"
            client.download_file(bucket, scene_store.PREFIX + "inbox/" + sha + ".mov", str(path))
            found = study(path)
            if found["areas"] and not found["refused"]:
                found.update(framing(path, found["areas"], found["rows"], theme))
            picture = sheet(path, found)
            # the check of the finished Reel (finished) on real material: the recording itself has to fail, its cuts to pass
            whole = finished(path, tell=True)
            made = None
            if found.get("area") and not found["refused"]:      # what the import makes of it today
                x0, y0, x1, y1 = (int(v) // 2 * 2 for v in found["area"])
                piece = Path(td) / "area.mp4"
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(path), "-an", "-vf", f"crop={x1 - x0}:{y1 - y0}:{x0}:{y0},scale=720:-2",
                                "-c:v", "libx264", "-crf", "18", "-preset", "veryfast", str(piece)], check=True)
                made = finished(piece, tell=True)
            cuts = []
            for cid in sorted(c for c, e in clips.items() if e["source_hash"] == sha)[:4]:
                cut = Path(td) / f"{cid}.mp4"
                client.download_file(bucket, scene_store.PREFIX + "clips/" + cid + ".mp4", str(cut))
                cuts.append(dict(finished(cut, tell=True), clip=cid))
            found["finished"] = {"recording": whole, "area": made, "cuts": cuts}
        for suffix, body in (("json", json.dumps(found, ensure_ascii=False, indent=1).encode()), ("jpg", picture)):
            url = f"/repos/{client.repo}/contents/catalog/ui-check/{name}.{suffix}"
            for attempt in range(6):        # trials side by side write into the same repository
                try:
                    old = {"sha": client._json("GET", url)["sha"]}
                except RuntimeError as exc:
                    if "HTTP 404" not in str(exc):
                        raise
                    old = {}
                try:
                    client._json("PUT", url, {"message": "Trial of the app surface detection",
                                              "content": base64.b64encode(body).decode(), **old})
                    break
                except RuntimeError as exc:
                    if attempt == 5 or "HTTP 409" not in str(exc):
                        raise
                    time.sleep(2 + 3 * attempt)
        who = found["creator"]
        print(f"{name}: app {found['app'] or 'none'}; user name {'read' if who.get('creator_handle') else 'not read'}"
              f" ({who.get('read_share', 0)}); numbers {'read' if who.get('seen_counts') else 'not read'}; clean picture "
              f"{found.get('width', 0)} px wide; movement kept {found.get('motion', '-')}; {found['refused'] or 'usable'}"
              + (f"; {len(found['warnings'])} remark(s)" if found.get("warnings") else "")
              + f"; final check: recording {'passes' if whole['clean'] else 'stopped'} ({'+'.join(sorted({f['what'] for f in whole['found']})) or '-'})"
              + (f", clean picture {'passes' if made['clean'] else 'stopped'} ({'+'.join(sorted({f['what'] for f in made['found']})) or '-'})" if made else "")
              + f", {sum(bool(c['clean']) for c in cuts)} of {len(cuts)} cuts pass", flush=True)
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main([x for a in sys.argv[1:] for x in re.split(r"[ ,]+", a) if re.fullmatch(r"[A-Z0-9-]{3,20}", x)]))
