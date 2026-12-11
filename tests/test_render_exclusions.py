import pytest

from carlecool.render import render_reel


def test_renderer_fails_before_using_excluded_regular_footage(tmp_path):
    clips = [tmp_path / "excluded.mp4", tmp_path / "signature.mp4"]
    with pytest.raises(ValueError, match="No eligible regular footage"):
        render_reel(tmp_path / "unused.wav", clips, None, tmp_path / "out.mp4",
                    signature_slots={"gear": 1}, exclude_sources={0})
    assert not (tmp_path / "parts").exists()


def test_hook_comparison_cannot_restore_an_excluded_clip(tmp_path):
    clips = [tmp_path / "opener.mp4", tmp_path / "excluded.mp4"]
    with pytest.raises(ValueError, match="Hook comparison contains excluded footage"):
        render_reel(tmp_path / "unused.wav", clips, None, tmp_path / "out.mp4",
                    exclude_sources={1}, hook_base=[{"source_index": 1}])
