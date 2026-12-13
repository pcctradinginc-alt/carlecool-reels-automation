"""Build a reference profile (data/style-refs/<name>.json) from the owner's own stills.

Creative Director System V2 (audit 13 Dec, F15): the directors' reference films are only
names in directors/*.json. With 15–30 stills per director (screenshots the owner takes of
the reference videos, used for internal comparison only) this script stores what the
pipeline needs — and NOT the images:

  * neighbors: one OpenCLIP ViT-B-32 vector per still (float16), nearest-neighbour matching
    (stylegate.load_neighbors → ranking, library choice, Shot DNA ref_score)
  * embedding: the mean vector (stylegate.load_reference)
  * lab_stats: CIE Lab mean/std over all stills (grading.reference_stats → colour transfer)
  * palette_target: lightness / saturation summary for the report

The vectors are not reversible to the images. Once data/style-refs/<director>.json exists,
main._choose_style_and_theme uses it as the director's reference world.

Usage (locally, with open_clip installed; nothing is uploaded):
    PYTHONPATH=. python scripts/build_style_refs.py the_blaze ~/Desktop/blaze-stills
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
from datetime import date
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "style-refs"
IMAGE_TYPES = {".jpg", ".jpeg", ".png", ".webp"}
MIN_IMAGES = 8


def srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """(N, 3) sRGB 0..255 → (N, 3) CIE Lab (D65)."""
    c = rgb.astype(np.float64) / 255.0
    c = np.where(c > 0.04045, ((c + 0.055) / 1.055) ** 2.4, c / 12.92)
    m = np.array([[0.4124, 0.3576, 0.1805], [0.2126, 0.7152, 0.0722], [0.0193, 0.1192, 0.9505]])
    xyz = c @ m.T / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[:, 1] - 16, 500 * (f[:, 0] - f[:, 1]), 200 * (f[:, 1] - f[:, 2])], axis=1)


def colour_stats(images: list[Image.Image]) -> tuple[dict, dict]:
    labs, sats = [], []
    for img in images:
        small = np.asarray(img.convert("RGB").resize((64, 64)), dtype=np.float64).reshape(-1, 3)
        labs.append(srgb_to_lab(small))
        mx, mn = small.max(axis=1), small.min(axis=1)
        sats.append(np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0.0))
    lab = np.concatenate(labs)
    sat = np.concatenate(sats)
    chroma = np.hypot(lab[:, 1], lab[:, 2])
    stats = {"mean": [round(float(v), 3) for v in lab.mean(axis=0)],
             "std": [round(float(v), 3) for v in lab.std(axis=0)],
             "note": "CIE Lab mean/std over all reference stills (64x64 each): colour target per channel"}
    palette = {"L": round(float(lab[:, 0].mean()), 1), "black": round(float(np.percentile(lab[:, 0], 2)), 1),
               "white": round(float(np.percentile(lab[:, 0], 98)), 1), "saturation": round(float(sat.mean()), 2),
               "bw_share": round(float(np.mean([np.mean(np.hypot(x[:, 1], x[:, 2])) < 6 for x in labs])), 2),
               "warm_share": round(float(np.mean(lab[:, 2] > 8)), 2),
               "blue_share": round(float(np.mean(lab[:, 2] < -8)), 2),
               "mean_chroma": round(float(chroma.mean()), 1)}
    return stats, palette


def build(name: str, folder: Path, note: str = "") -> dict:
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in IMAGE_TYPES)
    if len(files) < MIN_IMAGES:
        raise SystemExit(f"{folder}: {len(files)} images — at least {MIN_IMAGES} stills are needed")
    from carlecool.semantic import load_clip
    clip = load_clip()
    if clip is None:
        raise SystemExit("OpenCLIP is not available (pip install open_clip_torch torch)")
    import torch
    model, preprocess, _tok = clip
    images = [Image.open(p).convert("RGB") for p in files]
    with torch.no_grad():
        vecs = torch.cat([torch.nn.functional.normalize(model.encode_image(preprocess(im).unsqueeze(0)), dim=-1)
                          for im in images]).numpy().astype(np.float32)
    mean = vecs.mean(axis=0)
    mean = mean / (np.linalg.norm(mean) or 1.0)
    lab_stats, palette = colour_stats(images)
    return {"version": 1, "world": name, "count": len(files), "created": date.today().isoformat(),
            "note": (note or f"Derived from the owner's {len(files)} reference stills of {name}") +
                    " (OpenCLIP ViT-B-32). The images themselves are not stored in the repository; "
                    "'neighbors': one vector per still (float16), not reversible to the images.",
            "palette_target": palette, "motifs": [],
            "embedding": [round(float(v), 5) for v in mean],
            "neighbors": {"dtype": "float16", "shape": list(vecs.shape),
                          "data": base64.b64encode(vecs.astype(np.float16).tobytes()).decode("ascii")},
            "lab_stats": lab_stats}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("name", help="profile name, e.g. dexter_navy, woodkid, anthony_mandler, the_blaze")
    ap.add_argument("folder", type=Path, help="folder with the owner's stills (jpg/png/webp)")
    ap.add_argument("--note", default="")
    args = ap.parse_args(argv)
    doc = build(args.name, args.folder.expanduser(), args.note)
    target = OUT_DIR / f"{args.name}.json"
    target.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{target}: {doc['count']} stills, palette {doc['palette_target']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
