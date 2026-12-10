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


def test_diagnosis_and_learned_floor(tmp_path, monkeypatch):
    monkeypatch.setattr(replaced, "PATH", tmp_path / "r.json")
    kept = {"sharpness": 2000.0, "ref_score": 0.45, "quality": 0.6, "noise": 5.0, "luma": 0.4}
    dnas = {"k1": kept, "k2": dict(kept, sharpness=2200.0), "k3": dict(kept, sharpness=1900.0),
            "bad": dict(kept, sharpness=300.0, ref_score=0.30), "bad2": dict(kept, sharpness=500.0)}
    monkeypatch.setattr(replaced, "_dna", lambda cid: dnas.get(cid, {}))
    old = {"reel_facts": {}, "footage_sources": [{"id": c, "motif": "m"} for c in ("bad", "k1", "k2", "k3")]}
    data = replaced.record(old, ["bad"], 1)
    traits = [d["trait"] for d in data["clips"][0]["diagnosis"]]
    assert set(traits[:2]) == {"blurry", "off_look"} and "brightness" not in traits
    assert replaced.learned_floors() == {}           # one case is no rule yet
    old["footage_sources"][0]["id"] = "bad2"
    replaced.record(old, ["bad2"], 2)
    floors = replaced.learned_floors()
    assert floors == {"blurry": 400.0}
    assert replaced.trait_penalty({"sharpness": 350.0}, floors) == replaced.TRAIT_PENALTY
    assert replaced.trait_penalty({"sharpness": 1500.0}, floors) == 0.0
    assert "unscharf" in replaced.summary()
