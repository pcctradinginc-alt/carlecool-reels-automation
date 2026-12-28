"""End-to-end local-only smoke test with entirely synthetic audio and stock footage."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

# Direct execution from CI puts scripts/ on sys.path, not the package root.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def ffmpeg(*args):
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', *args], check=True)


# Independent audit 15 Dec: the old "moving" disc (drawbox with a t expression) stood still with
# some FFmpeg builds. The moving body is now drawn frame by frame with numpy, it JUMPS at known
# times (a clear movement impulse), and its movement is measured again before the test runs.
BODY_FPS, BODY_SECONDS, BODY_W, BODY_H = 24, 8, 270, 480
BODY_JUMPS = (1.0, 2.5, 4.0, 5.5, 7.0)   # seconds: the body moves to a new place within one frame


# Sync V4 measures movement, not picture change: a body in another place one frame later is a jump cut
# there. With V4 on the body really moves, for 0.2 s and fastest at the same times, and has the
# size of a person (a subject below a tenth of the picture is no clear movement, docs/sync-v4.md).
BODY_MOVE = 0.2 if os.getenv('CARLECOOL_SYNC_V4', '').strip().lower() in ('1', 'true', 'yes', 'on') else 0.0


def body_x(i: int) -> int:
    if BODY_MOVE:
        x = 30.0
        for n, t in enumerate(BODY_JUMPS):
            u = min(1.0, max(0.0, (i / BODY_FPS - t) / BODY_MOVE + 0.5))
            x += (140 if n % 2 == 0 else -140) * (3 * u * u - 2 * u ** 3)
        return round(x)
    k = sum(1 for t in BODY_JUMPS if i >= round(t * BODY_FPS))
    return 30 + (k % 2) * 140                # left ↔ right


def write_moving_body(path):
    import numpy as np
    rng = np.random.RandomState(7)
    bg = (rng.rand(BODY_H // 16 + 1, BODY_W // 16 + 1, 3) * 120 + 30).repeat(16, 0).repeat(16, 1)
    bg = bg[:BODY_H, :BODY_W].astype(np.uint8)
    frames = []
    for i in range(BODY_FPS * BODY_SECONDS):
        f = bg.copy()
        x = body_x(i)
        f[(120 if BODY_MOVE else 200):(400 if BODY_MOVE else 280), x:x + 80] = (224, 50, 43)
        frames.append(f.tobytes())
    subprocess.run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24',
                    '-s', f'{BODY_W}x{BODY_H}', '-r', str(BODY_FPS), '-i', '-', '-pix_fmt', 'yuv420p',
                    '-c:v', 'libx264', '-crf', '12', str(path)], input=b''.join(frames), check=True)


def verify_moving_body(path):
    """Decode the clip and check that the red body really is where it should be, frame by frame."""
    import numpy as np
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-'],
                         capture_output=True, check=True).stdout
    n = len(raw) // (BODY_W * BODY_H * 3)
    frames = np.frombuffer(raw[:n * BODY_W * BODY_H * 3], np.uint8).reshape(n, BODY_H, BODY_W, 3).astype(int)
    assert n == BODY_FPS * BODY_SECONDS, n
    xs = []
    for f in frames:
        red = (f[..., 0] > 180) & (f[..., 1] < 100) & (f[..., 2] < 100)
        cols = np.where(red.any(axis=0))[0]
        xs.append(int(cols.min()) if len(cols) else -1)
    if BODY_MOVE:
        assert max(abs(x - body_x(i)) for i, x in enumerate(xs)) <= 3, 'the body is not where it should be'
        return list(BODY_JUMPS)
    moves = [i for i in range(1, n) if abs(xs[i] - xs[i - 1]) > 40]
    want = [round(t * BODY_FPS) for t in BODY_JUMPS]
    assert moves == want, (moves, want)
    return [round((i - 0.5) / BODY_FPS, 4) for i in moves]  # impulse = between the two frames


# Creative Engine V3: one complete synthetic production per duo (SMOKE_DIRECTOR=<id> or "all")
DUOS = {
    'dexter_navy': ('motorsport', 'Race car on the track (synthetic only)'),
    'woodkid': ('ocean', 'Ocean waves at dusk (synthetic only)'),
    'anthony_mandler': ('road_trip', 'Desert highway road trip (synthetic only)'),
    'diamond_visuals': ('street_sports', 'Basketball players on a city court (synthetic only)'),
    'sport': ('running', 'Runner on the running track (synthetic only)'),
    'visual_sampling': ('mechanical_orchestra', 'Gears turning in a machine (synthetic only)'),
}


def main():
    wanted = os.getenv('SMOKE_DIRECTOR', 'dexter_navy').strip()
    for name in (list(DUOS) if wanted == 'all' else [wanted]):
        run_one(name, compare_variants=(name == 'dexter_navy'))


def run_one(director, compare_variants=True):
    theme, title = DUOS[director]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / 'assets/audio').mkdir(parents=True)
        (root / 'assets/stock').mkdir(parents=True)
        (root / 'data').mkdir()
        # Never touch the user's real accounts in this test.
        # 120 BPM synthetic kick + tone with an energy lift at 12 s (tests hook detection).
        expr = ('(0.25+0.75*gte(t,12))*(0.8*sin(2*PI*55*t)*exp(-25*mod(t,0.5))'
                '+0.15*sin(2*PI*330*t))')
        ffmpeg('-f', 'lavfi', '-i', f"aevalsrc='{expr}':s=44100:d=32",
               '-c:a', 'libmp3lame', str(root / 'assets/audio/1000.mp3'))
        ffmpeg('-f', 'lavfi', '-i', 'testsrc2=size=270x480:rate=10', '-t', '5',
               '-pix_fmt', 'yuv420p', str(root / 'assets/stock/synthetic.mp4'))
        # a second clip with a body that jumps at known times (motion, shape, loop material)
        write_moving_body(root / 'assets/stock/synthetic_disc.mp4')
        impulses = verify_moving_body(root / 'assets/stock/synthetic_disc.mp4')
        print(f"Test body verified: jumps at {impulses} s (decoded, before the run)")
        (root / 'data/tracks.json').write_text(json.dumps([{
            'id': '1000', 'title': 'TEST AUDIO ONLY – NOT A REAL SONG',
            'permalink_url': 'https://soundcloud.com/carlecool',
            'created_at': '2026-11-15T00:00:00Z', 'genre': 'Electronic'}]))
        (root / 'data/state.json').write_text(json.dumps({'published': [], 'pending': None}))
        (root / 'data/preview-history.json').write_text(json.dumps({
            'version': 1, 'previews': []
        }))
        (root / 'assets/stock/manifest.json').write_text(json.dumps({'clips': [{
            # Creative Director System V2: the binding theme rule admits only on-topic titles
            'id': 'synthetic', 'file': 'synthetic.mp4', 'title': title,
            'license_confirmed': True, 'commercial_social_allowed': True
        }, {'id': 'synthetic_disc', 'file': 'synthetic_disc.mp4', 'title': title.replace('(', '2 ('),
            'license_confirmed': True, 'commercial_social_allowed': True}]}))
        env = os.environ.copy()
        env.update({'CARLECOOL_OFFLINE_SMOKE': '1',
                    'CARLECOOL_WIKIMEDIA': 'off', 'CARLECOOL_PEERTUBE': 'off',
                    'CARLECOOL_OPENVERSE': 'off', 'CARLECOOL_ARCHIVES': 'off',
                    'CARLECOOL_SEMANTIC': 'off',
                    'CARLECOOL_MIN_QUALITY': 'off',  # one synthetic clip on purpose
                    'CARLECOOL_TEXT_HOOK': 'always',  # render path of the text hook (25 Nov)
                    'REEL_SECONDS': '15', 'REEL_WIDTH': '270', 'REEL_HEIGHT': '480',
                    'CARLECOOL_STYLE': director, 'CARLECOOL_THEME': theme,
                    'COVERR_API_KEY': '', 'SOUNDCLOUD_CLIENT_ID': '',
                    'SOUNDCLOUD_CLIENT_SECRET': '', 'PUBLISH_ENABLED': 'false',
                    'PYTHONPATH': str(Path(__file__).resolve().parents[1])})
        subprocess.run([sys.executable, '-m', 'carlecool.main', '--mode', 'preview'],
                       cwd=root, env=env, check=True)
        assert (root / 'output/carlecool_1000.mp4').is_file()
        meta = json.loads((root / 'output/reel_metadata.json').read_text())
        keep = os.getenv('SMOKE_KEEP')  # local debugging only: keep the synthetic output
        if keep:
            import shutil as _sh
            Path(keep).mkdir(parents=True, exist_ok=True)
            for _f in (root / 'output').iterdir():
                if _f.is_file():
                    _sh.copy(_f, Path(keep) / f"{director}_{_f.name}")
            if (root / 'output/parts').is_dir():
                _sh.copytree(root / 'output/parts', Path(keep) / f"{director}_parts", dirs_exist_ok=True)
        assert meta['track_id'] == '1000' and 7.9 <= meta['duration'] <= 19.6, meta['duration']  # REEL_SECONDS=15 is the target: whole phrases around it
        facts = meta.get('reel_facts') or {}
        if facts.get('style'):  # text hook only exists with a style world
            assert facts.get('text_hook') is True and facts.get('hook_line'), facts
        frame_out = os.getenv('SMOKE_FRAME_OUT')
        if frame_out:
            ffmpeg('-ss', '1.0', '-i', str(root / 'output/carlecool_1000.mp4'), '-frames:v', '1', frame_out)
        try:
            import librosa  # noqa: F401
            assert meta['music_analysis']['analyzer'] == 'librosa', meta['music_analysis']
        except ImportError:
            pass
        assert meta['fps'] == 24
        try:
            import PIL  # noqa: F401
            assert meta['title_card'] is True
        except ImportError:
            pass
        assert meta['resolution'] == '270x480'
        assert meta['final_quality']['errors'] == []
        assert meta['final_quality']['resolution'] == [270, 480]
        assert json.loads((root / 'data/state.json').read_text())['published'] == []
        # Creative Engine V3: brief, post-render validation and manifest exist for every duo
        assert meta.get('creative_brief', {}).get('director_id') == director, meta.get('creative_brief')
        v3 = meta.get('v3') or {}
        verdict = (v3.get('validation') or {}).get('verdict', {})
        # audit 15 Dec (P0.4): nothing is accepted blindly any more.
        # * A failure the PIPELINE causes (sync, A/V, audio vs plan, loop, black, freeze,
        #   clipping, silence) stops the smoke.
        # * A failure of the MATERIAL (the duo demands motion sync, the synthetic clips gave
        #   none on the grid) is allowed only if it reaches the owner: the mail must say
        #   "nicht bestanden" and name it. Every gap must be named in the mail too.
        assert verdict.get('technical') in ('passed', 'unverified', 'failed'), verdict
        material = ('motion sync required by the duo, no movement measured',)
        pipeline = [v for v in verdict.get('violations') or [] if not v.startswith(material)]
        assert not pipeline, (director, pipeline, verdict)
        from carlecool.review import review_html, review_plain_text, v3_rows
        # Exercise both real mail templates without SMTP, including older boolean signatures.
        for signature in (True, False, {"gear": 1}):
            preview = dict(meta, signature=signature)
            assert review_plain_text("", preview).strip()
            assert review_html("", preview).strip()
        tech_row = dict(v3_rows(meta)).get('TECHNIK', '')
        if verdict.get('technical') == 'failed':
            assert tech_row.startswith('nicht bestanden') and all(v in tech_row for v in verdict['violations']), tech_row
            print(f"V3 {director}: TECHNICAL FAIL passed through to the mail (material): {verdict['violations']}")
        for gap in verdict.get('unmeasured') or []:
            assert gap in tech_row, (gap, tech_row)
        if director == 'visual_sampling':
            # the controlled case: the verified moving body must be found and the reel pass
            assert verdict.get('technical') == 'passed', verdict
        assert (v3.get('opening') or {}).get('measured') is True
        manifest = json.loads((root / 'output/production_manifest.json').read_text())
        from carlecool.manifest import FIELDS
        assert set(FIELDS) <= set(manifest), sorted(set(FIELDS) - set(manifest))
        assert 'http' not in json.dumps(manifest)
        val = v3['validation']
        print(f"V3 {director}: duration {meta['duration']:.2f} s ({meta['reel_facts'].get('length_achieved')}), "
              f"cuts ±80 ms {val.get('cut_sync_within_80ms')}, coverage {val.get('cut_measurement_coverage')}, "
              f"technical {val['verdict'].get('technical')}, gaps {val['verdict'].get('unmeasured')}, "
              f"violations {val['verdict'].get('violations')}, effects {[(e['kind'], e.get('verified')) for e in v3['sampling']['effects']]}, "
              f"format {meta.get('story_format')}, twist {v3.get('twist')}")
        print(f"V3 {director} sync: median {val.get('median_sync_error_ms')} ms, p90 {val.get('p90_sync_error_ms')}, "
              f"max {val.get('max_sync_error_ms')}, bias {val.get('signed_sync_bias_ms')}, "
              f"motion ±80 {val.get('motion_sync_within_80ms')} ({val.get('motion_events_measured')}/"
              f"{val.get('motion_events_planned')}), motion errors {(meta.get('motion_sync') or {}).get('errors_ms')}, "
              f"A/V start {val.get('av_start_offset_ms')} end {val.get('av_end_offset_ms')}, "
              f"loop {val.get('loop_audio_error_ms')} ms, corrections {len(v3.get('corrections') or [])}, "
              f"cut bias {val.get('cut_sync_signed_bias_ms')} median {val.get('cut_sync_median_abs_ms')} n {val.get('cuts_checked_against_audio')}/{val.get('cuts_planned')}, "
              f"audio vs plan {val.get('audio_offset_vs_plan_ms')} ms drift {val.get('audio_drift_ms')}")
        if not compare_variants:
            print(f'PASS: {director} synthetic end-to-end render')
            return
        # Three filmic variants from synthetic music and synthetic licensed stock.
        # No emails, public media artifacts, API or real song required.
        from carlecool.variant_compare import compare
        import os as _os
        old_dims = {_name: _os.environ.get(_name) for _name in ('REEL_WIDTH', 'REEL_HEIGHT')}
        try:
            _os.environ['REEL_WIDTH'] = '270'
            _os.environ['REEL_HEIGHT'] = '480'
            variants = compare(root / 'assets/audio/1000.mp3',
                               [root / 'assets/stock/synthetic.mp4'],
                               root / 'variants', length=8)
        finally:
            for _name, _value in old_dims.items():
                if _value is None:
                    _os.environ.pop(_name, None)
                else:
                    _os.environ[_name] = _value
        assert len(variants['variants']) == 3
        assert all(Path(v['file']).is_file() for v in variants['variants'])
        assert (root / 'variants/comparison.json').is_file()
        print('PASS: Synthetic end-to-end render, SHA-256 metadata, zero social-media calls')


if __name__ == '__main__':
    main()
