"""Four isolated test productions — one per Creative Director, same theme family (motorsport),
same synthetic song and the same song part — run through the REAL pipeline (carlecool.main,
preview mode, offline: no network, no mail, no publication).

Proves with measurements (not with configuration) that the directors edit differently:
shot count and lengths, slow motion and black-and-white screen time, special transitions,
colour of the rendered frames (mean saturation / luma / hue from ffmpeg signalstats).

Usage: python scripts/director_comparison.py [output.json]
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

DIRECTORS = {"dexter_navy": "motorsport", "woodkid": "motorsport",
             "anthony_mandler": "vintage_motorsport", "the_blaze": "motorsport_team"}

# Synthetic "motorsport" clips with different motion / colour / brightness. The titles name the
# topic so the binding theme gate admits them; nothing here is real footage.
CLIPS = [
    ("race_car_track", "testsrc2=size=480x854:rate=30", "Race car on the track (synthetic test clip)"),
    ("pit_crew", "mandelbrot=size=480x854:rate=30", "Pit crew at the pit stop (synthetic test clip)"),
    ("grand_prix_start", "life=size=480x854:rate=30:mold=10:ratio=0.2:death_color=#101030:life_color=#e04020",
     "Grand prix start (synthetic test clip)"),
    ("race_driver_helmet", "gradients=size=480x854:rate=30:speed=0.04:c0=#c02020:c1=#202060",
     "Race driver with racing helmet (synthetic test clip)"),
    ("racetrack_night", "cellauto=size=480x854:rate=30:rule=110", "Racetrack at night (synthetic test clip)"),
    ("formula_1_pit_lane", "testsrc=size=480x854:rate=30", "Formula 1 pit lane (synthetic test clip)"),
    ("motor_racing_crowd", "gradients=size=480x854:rate=30:speed=0.1:c0=#f0c040:c1=#2080c0:c2=#40c060",
     "Motor racing crowd (synthetic test clip)"),
    ("rally_car_dust", "mandelbrot=size=480x854:rate=30:start_scale=1.5:end_scale=0.2:outer=normalized_iteration_count",
     "Rally car in the dust (synthetic test clip)"),
    ("race_car_mono", "testsrc2=size=480x854:rate=30,hue=s=0", "Race car 1960s (synthetic black-and-white test clip)"),
    ("chequered_flag", "smptehdbars=size=480x854:rate=30,rotate=0.3*t:fillcolor=black",
     "Chequered flag at the race track (synthetic test clip)"),
    ("speedway_lights", "life=size=480x854:rate=30:mold=25:ratio=0.5:life_color=#40e0ff:death_color=#000000",
     "Speedway lights (synthetic test clip)"),
    ("paddock_mechanic", "gradients=size=480x854:rate=30:speed=0.02:c0=#303030:c1=#c08040",
     "Race mechanic in the paddock (synthetic test clip)"),
]


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


def frame_stats(video: Path) -> dict:
    """Mean saturation, luma and hue of the rendered frames (ffmpeg signalstats)."""
    out = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(video), "-vf",
                          "fps=4,signalstats,metadata=print:file=-", "-f", "null", "-"],
                         capture_output=True, text=True, check=True).stdout
    vals: dict[str, list[float]] = {"SATAVG": [], "YAVG": [], "HUEAVG": []}
    for line in out.splitlines():
        for key in vals:
            if f"lavfi.signalstats.{key}=" in line:
                vals[key].append(float(line.split("=")[-1]))
    return {k.lower(): round(sum(v) / len(v), 2) if v else None for k, v in vals.items()}


def make_assets(root: Path) -> None:
    (root / "assets/audio").mkdir(parents=True)
    (root / "assets/stock").mkdir(parents=True)
    (root / "data").mkdir()
    expr = ("(0.25+0.75*gte(t,12))*(0.8*sin(2*PI*55*t)*exp(-25*mod(t,0.5))"
            "+0.15*sin(2*PI*330*t)+0.1*sin(2*PI*880*t)*gte(mod(t,1),0.5))")
    ffmpeg("-f", "lavfi", "-i", f"aevalsrc='{expr}':s=44100:d=40",
           "-c:a", "libmp3lame", str(root / "assets/audio/1000.mp3"))
    manifest = []
    for cid, src, title in CLIPS:
        ffmpeg("-f", "lavfi", "-i", src, "-t", "8", "-pix_fmt", "yuv420p", str(root / f"assets/stock/{cid}.mp4"))
        manifest.append({"id": cid, "file": f"{cid}.mp4", "title": title,
                         "license_confirmed": True, "commercial_social_allowed": True})
    (root / "assets/stock/manifest.json").write_text(json.dumps({"clips": manifest}))
    (root / "data/tracks.json").write_text(json.dumps([{
        "id": "1000", "title": "TEST AUDIO ONLY – NOT A REAL SONG",
        "permalink_url": "https://soundcloud.com/carlecool",
        "created_at": "2026-11-15T00:00:00Z", "genre": "Electronic"}]))


def produce(assets: Path, director: str, theme: str) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        subprocess.run(["cp", "-R", str(assets / "assets"), str(root / "assets")], check=True)
        (root / "data").mkdir()
        (root / "data/tracks.json").write_text((assets / "data/tracks.json").read_text())
        (root / "data/state.json").write_text(json.dumps({"published": [], "pending": None}))
        (root / "data/preview-history.json").write_text(json.dumps({"version": 1, "previews": []}))
        env = os.environ.copy()
        env.update({"CARLECOOL_OFFLINE_SMOKE": "1", "CARLECOOL_WIKIMEDIA": "off", "CARLECOOL_PEERTUBE": "off",
                    "CARLECOOL_OPENVERSE": "off", "CARLECOOL_ARCHIVES": "off", "CARLECOOL_SEMANTIC": "off",
                    "CARLECOOL_MIN_QUALITY": "off", "REEL_SECONDS": "20", "REEL_WIDTH": "270",
                    "REEL_HEIGHT": "480", "COVERR_API_KEY": "", "PIXABAY_API_KEY": "", "SOUNDCLOUD_CLIENT_ID": "",
                    "SOUNDCLOUD_CLIENT_SECRET": "", "PUBLISH_ENABLED": "false",
                    # the same song part for all four (isolates the director)
                    "CARLECOOL_STYLE": director, "CARLECOOL_THEME": theme, "CARLECOOL_EXCERPT": "start",
                    "CARLECOOL_LENGTH": "long", "CARLECOOL_TREND_VARIANT": "off", "CARLECOOL_TITLE_CARD": "off",
                    "GITHUB_RUN_ID": "4242", "PYTHONPATH": str(Path(__file__).resolve().parents[1])})
        env.pop("CARLECOOL_DIRECTORS", None)
        log = subprocess.run([sys.executable, "-m", "carlecool.main", "--mode", "preview"],
                             cwd=root, env=env, capture_output=True, text=True)
        if log.returncode:
            raise SystemExit(f"{director}: pipeline failed\n{log.stdout[-4000:]}\n{log.stderr[-4000:]}")
        meta = json.loads((root / "output/reel_metadata.json").read_text())
        video = root / "output/carlecool_1000.mp4"
        facts = meta.get("reel_facts") or {}
        direction = facts.get("direction") or {}
        comp = direction.get("compliance") or {}
        shots = [s for s in meta.get("edit_plan") or [] if isinstance(s, dict)]
        return {
            "director": director, "theme": facts.get("theme"), "excerpt": facts.get("excerpt"),
            "excerpt_start": facts.get("excerpt_start"), "length_s": facts.get("length_s"),
            "bildwelt": direction.get("bildwelt"), "dominant_colour": direction.get("dominant_colour"),
            "shots": len(shots), "avg_shot_s": comp.get("avg_shot_s"), "min_shot_s": comp.get("min_shot_s"),
            "max_shot_s": comp.get("max_shot_s"), "slowmo_share": comp.get("slowmo_share"),
            "bw_share": comp.get("bw_share"), "special_transitions": comp.get("special_transitions"),
            "rules": {k: v for k, v in comp.items() if k.endswith("_ok")},
            "frames": frame_stats(video), "sha256": meta.get("sha256"),
            "per_shot": [{"source": (meta.get("video_ids") or [])[s["source_index"]] if s.get("source_index") is not None
                          and s["source_index"] < len(meta.get("video_ids") or []) else None,
                          "s": round(float(s.get("duration") or 0), 3), **(meta.get("shot_look") or [{}] * len(shots))[k]}
                         for k, s in enumerate(shots)],
            "log_lines": [ln for ln in log.stdout.splitlines() if ln.startswith(("Director", "Direction"))][:12],
        }


def main():
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("output/director-comparison.json")
    with tempfile.TemporaryDirectory() as tmp:
        assets = Path(tmp)
        make_assets(assets)
        rows = [produce(assets, d, t) for d, t in DIRECTORS.items()]
    excerpts = {r["excerpt_start"] for r in rows}
    assert len(excerpts) == 1, f"song part differs: {excerpts}"
    signature = {r["director"]: (r["shots"], r["avg_shot_s"], r["slowmo_share"], r["bw_share"],
                                 r["frames"]["satavg"]) for r in rows}
    assert len(set(signature.values())) == 4, f"two directors rendered the same edit: {signature}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"rows": rows}, indent=2, ensure_ascii=False) + "\n")
    for r in rows:
        print(f"{r['director']:16} {r['theme']:20} shots {r['shots']:2}  avg {r['avg_shot_s']} s  "
              f"slowmo {r['slowmo_share']}  bw {r['bw_share']}  specials {r['special_transitions']}  "
              f"sat {r['frames']['satavg']}  luma {r['frames']['yavg']}  rules {r['rules']}")
    print(f"PASS: four isolated productions, same song part, four measurably different edits → {target}")


if __name__ == "__main__":
    main()
