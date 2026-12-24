"""Temporary probe: is the common beat shift of scattered songs real? Prints numbers only."""
import json, os, sys, tempfile
from pathlib import Path
import numpy as np
sys.path.insert(0, ".")
os.environ["CARLECOOL_SYNC_V4"] = "on"
import librosa
from carlecool import validation as v, songpool, analysis
from carlecool.analysis import _decode
from carlecool.audio import locate_original
from carlecool.config import Settings
from carlecool.soundcloud import fetch_tracks
for n, t in enumerate(fetch_tracks(Settings(), pool=songpool.load())):
    with tempfile.TemporaryDirectory() as td:
        try:
            path = locate_original(t, Path(td) / "o.mp3"); y = _decode(str(path), 22050)
        except Exception as e:
            print("skip", n, type(e).__name__); continue
        env = librosa.onset.onset_strength(y=y, sr=22050, hop_length=512, aggregate=np.median)
        _, fr = librosa.beat.beat_track(onset_envelope=env, sr=22050, hop_length=512, start_bpm=120, tightness=100, trim=False)
        beats = librosa.frames_to_time(fr, sr=22050, hop_length=512)
        _, off = analysis.attack_correction(y, 22050, beats); new, on = analysis.attack_correction(y, 22050, beats, many=True)
        heard = np.array([a for a, _ in v.band_accents(y)])
        def dist(b):
            d = np.array([heard[np.argmin(abs(heard - x))] - x for x in b]); d = d[abs(d) <= .15]
            return {"near": int(len(d)), "median_ms": round(float(np.median(d)) * 1000, 1), "within40": round(float(np.mean(abs(d) <= .04)), 2)}
        print("PROBE " + json.dumps({"song": t.title[:18], "beats": len(beats), "off": off, "on": on, "before": dist(beats), "after": dist(new)}), flush=True)
