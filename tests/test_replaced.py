"""Owner, 10 Dec: learn from replaced clips (look-alikes rank lower, motif loses weight)."""
import base64

import numpy as np

from carlecool import replaced


def _emb(vec):
    return base64.b64encode(np.array(vec, dtype=np.float16).tobytes()).decode()


def test_record_penalty_and_motifs(tmp_path, monkeypatch):
    monkeypatch.setattr(replaced, "PATH", tmp_path / "r.json")
    monkeypatch.setattr(replaced, "_VECS", None)
    monkeypatch.setattr(replaced, "_embedding", lambda cid: _emb([1, 0, 0, 0]) if cid == "bad" else None)
    old = {"reel_facts": {"theme": "stadium", "director": "night"},
           "footage_sources": [{"id": "bad", "motif": "Boxing Gym"}, {"id": "ok1", "motif": "tennis"},
                               {"id": "ok2", "motif": "tennis"}, {"id": "ok3", "motif": "tennis"}]}
    data = replaced.record(old, ["bad"], 300)
    assert data["clips"][0]["motif"] == "boxing gym" and len(data["kept"]) == 3
    import torch
    near = torch.nn.functional.normalize(torch.tensor([1.0, 0.1, 0, 0]), dim=-1)
    far = torch.nn.functional.normalize(torch.tensor([0.0, 1.0, 0, 0]), dim=-1)
    assert replaced.look_alike_penalty(near) == replaced.PENALTY
    assert replaced.look_alike_penalty(far) == 0.0
    assert replaced.motif_scores() == {"boxing gym": -1, "tennis": 1}
