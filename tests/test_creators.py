"""Creators of the private scenes: one record per original, rights that block, and only confirmed names in the caption."""
import base64
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from carlecool import approve, blur_club, captions, creators, licences, reel_delivery, review, scene_store
from carlecool.zernio import Zernio

SHA, OTHER = "a" * 64, "b" * 64
TRACK = SimpleNamespace(title="do ya", permalink_url="https://soundcloud.com/carlecool/do-ya")
DANCER = {"id": "CEC-HIP-024", "creator_name": "Ada", "creator_handle": "ada.moves", "creator_platform": "instagram",
          "creator_role": "dancer", "metadata_confidence": "confirmed", "usage_permission": "granted",
          "permission_scope": ["edit", "music", "promotion"]}
READ = {"creator_handle": "37.sena", "creator_platform": "instagram", "creator_role": "uploader", "metadata_confidence": "read"}


class Repo:
    """The private repository's one file, with GitHub's answer to a parallel edit."""
    repo = "owner/private"

    def __init__(self, records=None):
        self.version, self.records, self.race = 1, records, None

    def _json(self, method, path, body=None):
        assert path == "/repos/owner/private/contents/catalog/creators.json"
        if method == "GET":
            if self.records is None:
                raise RuntimeError("GitHub storage: HTTP 404 on GET")
            return {"sha": str(self.version), "content": base64.b64encode(json.dumps({"originals": self.records}).encode()).decode()}
        if self.race:
            self.records, self.race, self.version = self.race, None, self.version + 1
        if self.records is not None and body.get("sha") != str(self.version):
            raise RuntimeError("GitHub storage: HTTP 409 on PUT")
        self.records, self.version = json.loads(base64.b64decode(body["content"]))["originals"], self.version + 1


def scene(n=1, source=SHA, licence="Owner confirmed release", rights="licensed", **more):
    return {"id": f"scene-{n:032x}", "source": "upload", "source_hash": source, "camera_id": "CEC-HIP-024", "private_scene": True,
            "consent": True, "title": "Dancer", "theme": "hiphop_archive", "provenance": {"licence": licence, "rights": rights}, **more}


def reel(*records, used=(True, True, True), chapter="0x"):
    """Metadata of a finished Reel, as reel_delivery writes them, from one archive record per clip."""
    entries = {f"scene-{n:032x}": scene(n, source=str(n) * 64, **({"creators": r} if r else {})) for n, r in enumerate(records, 1)}
    copy = dict(captions.variant("lana", None, "1"), **blur_club.caption(chapter))
    meta = {"caption_parts": reel_delivery.caption_parts(TRACK, [], copy),
            "footage_sources": [{"id": cid, "provider": "upload", "used": on, "creators": creators.public(e.get("creators"))}
                                for (cid, e), on in zip(entries.items(), used)]}
    reel_delivery.write_captions(meta, entries)
    return meta


# ---- one record per original --------------------------------------------------------------------
def test_every_scene_inherits_the_record_of_its_original():
    clips = {"1": scene(1), "2": scene(2), "3": scene(3, source=OTHER)}
    creators.attach(clips, Repo({SHA: DANCER}))
    assert clips["1"]["creators"] == clips["2"]["creators"] == DANCER and "creators" not in clips["3"]
    assert all(c["consent"] for c in clips.values())        # older deliveries without a record stay usable


def test_an_unreadable_file_stops_the_archive_instead_of_forgetting_a_refusal():
    class Down(Repo):
        def _json(self, *a, **k):
            raise RuntimeError("GitHub storage: HTTP 500 on GET")
    with pytest.raises(RuntimeError, match="500"):
        creators.attach({"1": scene()}, Down())
    assert creators.read(Repo()) == ({}, None)              # no file yet


def test_a_parallel_edit_is_not_lost():
    repo = Repo({})
    repo.race = {OTHER: DANCER}
    assert creators.remember(repo, SHA, READ) == 1
    assert repo.records == {OTHER: DANCER, SHA: READ}


def test_a_new_reading_never_overwrites_what_was_confirmed():
    assert creators.merge(DANCER, READ) == DANCER
    assert creators.merge(READ, dict(READ, creator_handle="37.senna"))["creator_handle"] == "37.senna"
    assert creators.merge(dict(READ, usage_permission="denied"), dict(READ, usage_permission="granted"))["usage_permission"] == "denied"


# ---- rights -------------------------------------------------------------------------------------
@pytest.mark.parametrize("record, word", [
    ({"usage_permission": "unclear"}, "ungeklärt"), ({"usage_permission": "denied"}, "abgelehnt"), ({"usage_permission": "maybe"}, "ungeklärt"),
    ({"usage_permission": "granted", "permission_scope": ["edit", "music"]}, "Promotion"), ({"people_consent": False}, "Einwilligung"),
    ({"clean_original_needed": True}, "Originaldatei"), (dict(READ, credit_required=True), "Nennung")])
def test_open_rights_keep_a_scene_out_of_every_selection(record, word, monkeypatch):
    clips = {scene(1)["id"]: scene(1), scene(2)["id"]: scene(2, source=OTHER)}
    creators.attach(clips, Repo({SHA: record}))
    assert word in creators.blocked(scene(creators=record))
    assert [c["consent"] for c in clips.values()] == [False, True]
    monkeypatch.setattr(scene_store, "runtime", lambda: (None, "", clips))
    monkeypatch.setattr(scene_store, "fetch", lambda *a: None)
    with pytest.raises(ValueError):
        scene_store.hydrate_ids({}, [scene(1)["id"]])
    with pytest.raises(RuntimeError, match="cleared rights"):       # and a Reel that already holds it is never finished
        reel(DANCER, record)
    assert reel(DANCER, record, used=(True, False, True))           # a clip that is not shown does no harm


def test_the_owners_word_and_a_licence_are_told_apart():
    assert creators.permission(scene()) == "owner_attested" and creators.permission(scene(rights="own-recording")) == "own"
    cc = scene(licence="Creative Commons Attribution 3.0")
    assert creators.permission(cc) == "licensed" and "Urheber" in creators.blocked(cc)
    creators.attach({"1": cc}, Repo({SHA: {"creator_name": "Film My Run"}}))
    assert cc["creator_name"] == "Film My Run" and cc["consent"] and not creators.blocked(cc)


# ---- caption ------------------------------------------------------------------------------------
def test_the_ep_caption_names_the_shown_creators_before_the_hashtags():
    film = {"creator_handle": "kino_k", "creator_platform": "instagram", "creator_role": "filmmaker", "metadata_confidence": "confirmed",
            "additional_creators": [{"handle": "ada.moves", "platform": "instagram", "role": "dancer"}]}
    text = reel(DANCER, film, dict(DANCER, creator_handle="not.shown"), used=(True, True, False))["caption"]
    assert text == ("BLUR CLUB [0x] — System Overload\nGrace against chaos.\n\n🎧 Music by @carl_e_cool\n"
                    "🟠 on SoundCloud: soundcloud.com/carlecool/do-ya\n🎬 Film: @kino_k · Dance: @ada.moves\n\n"
                    "#carlecool #blurclub #undergroundballet #experimentaldance #jerseyclub")


@pytest.mark.parametrize("record", [None, READ, dict(READ, creator_role="dancer"), dict(DANCER, creator_role="uploader"),
                                    dict(DANCER, metadata_confidence="unknown"), dict(DANCER, creator_role="")])
def test_nobody_unconfirmed_and_no_mere_uploader_is_named(record):
    meta = reel(record)
    assert "🎬" not in meta["caption"] and meta["footage_sources"][0]["creators"] == []


def test_each_platform_gets_its_own_user_name():
    only_ig, both = reel(DANCER), reel(dict(DANCER, creator_handles={"tiktok": "@Ada_Dance"}))
    assert "@ada.moves" in only_ig["caption"] and "🎬 Dance: Ada\n" in only_ig["caption_tiktok"] + "\n"
    assert "@ada_dance" in both["caption_tiktok"] and "@ada.moves" not in both["caption_tiktok"]
    assert "ada.moves (Instagram)" in reel(dict(DANCER, creator_name=""))["caption_tiktok"]
    assert reel(None)["caption_tiktok"] is None


def test_a_wrong_or_missing_mention_stops_the_reel():
    meta = reel(DANCER)
    for wrong in (meta["caption"].replace("@ada.moves", "@ada.movez"), meta["caption"].replace("🎬 Dance: @ada.moves", ""),
                  meta["caption"].replace("#carlecool", "@famous.person\n#carlecool")):
        with pytest.raises(RuntimeError, match="Mentions"):
            creators.check(dict(meta, caption=wrong))


def test_other_directors_keep_their_caption():
    copy = captions.variant("lana", None, "7")
    before = reel_delivery.caption_for(TRACK, [SimpleNamespace(source="nasa", creator_name="")], copy)
    assert before.startswith("🟢 on Spotify: ") and before.endswith("🎬 NASA (images.nasa.gov)") and "@" not in before


# ---- mail, approval, publication ----------------------------------------------------------------
def test_the_mail_links_profiles_and_names_what_is_open(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/public")
    meta = reel(dict(DANCER, original_post_url="https://www.instagram.com/p/x/"), READ, None)
    page, text = creators.mail_html(meta), creators.mail_text(meta)
    assert 'href="https://www.instagram.com/ada.moves/"' in page and 'href="https://www.instagram.com/p/x/"' in page
    for part in ("bestätigt", "nur aus dem Bild gelesen", "Creator unbekannt", "kein Nachweis des Creators", "creator-data.yml"):
        assert part in page and part in text
    assert "CAPTION AUF TIKTOK" in page
    assert "<script>" not in creators.mail_html(reel(dict(DANCER, creator_name="<script>x")))


def test_the_public_issue_holds_no_private_fact_and_notifies_nobody(monkeypatch):
    meta = reel(dict(DANCER, original_post_url="https://www.instagram.com/p/x/", note="Nachricht vom 3.12."), READ)
    sent = {}
    monkeypatch.setattr(review, "github_request", lambda m, p, **k: sent.update({p: k.get("json_body")}))
    review.create_review(dict(meta, sha256=SHA, track_id="1", title="x", video_ids=["1"]), run_id=5, token="t", repo="o/r")
    body = sent["issues"]["body"]
    assert "@ada" not in body and "\u0040ada.moves" not in body
    for private in ("instagram.com/p/x", "Nachricht", "37.sena", "granted", "attested"):
        assert private not in body
    approval = review.decode_issue_data(body)
    assert approval["caption"] == meta["caption"] and approval["caption_tiktok"] == meta["caption_tiktok"]


def test_a_changed_tiktok_caption_is_refused(tmp_path):
    import hashlib
    (tmp_path / "a.mp4").write_bytes(b"film")
    meta = dict(reel(DANCER), sha256=hashlib.sha256(b"film").hexdigest(), track_id="1", video_ids=["1"], run_id=5)
    issue = lambda m: {"state": "open", "labels": [{"name": "carlecool-review"}],     # noqa: E731
                       "body": review.encode_issue_data({k: m.get(k) for k in ("sha256", "track_id", "video_ids", "run_id", "caption", "caption_tiktok")})}
    assert approve.verify_artifact(issue(meta), meta, tmp_path / "a.mp4", run_id=5)["caption_tiktok"] == meta["caption_tiktok"]
    with pytest.raises(ValueError, match="TikTok caption"):
        approve.verify_artifact(issue(meta), dict(meta, caption_tiktok=None), tmp_path / "a.mp4", run_id=5)


def test_tiktok_gets_its_text_and_nobody_is_tagged_or_invited(monkeypatch):
    client, sent = Zernio("k" * 20), {}
    monkeypatch.setattr(client, "_post", lambda path, body, **k: sent.update(body) or {})
    monkeypatch.setattr("carlecool.zernio._check_media_url", lambda url, upload: url)
    client.publish(media_url="u", caption="ig", target="both", instagram_id="1", tiktok_id="2", ai_generated=False, sha256=SHA,
                   issue_number=1, tiktok_caption="tt")
    instagram, tiktok = sent["platforms"]
    assert sent["content"] == "ig" and "customContent" not in instagram and tiktok["customContent"] == "tt"
    assert "collaborators" not in json.dumps(sent) and "userTags" not in json.dumps(sent)     # only with the owner's own yes (P2)


# ---- correction by hand -------------------------------------------------------------------------
CLIPS = {"scene-1": scene(1), "scene-2": scene(2, source=OTHER, camera_id="CEC-HIP-025")}


def test_the_form_confirms_one_original_or_all_of_one_user_name():
    records = {SHA: dict(READ), OTHER: dict(READ)}
    assert creators.correct(records, CLIPS, "@37.Sena", {"role": "dancer (Tanz)", "platform": "unverändert"}) == 2
    assert all(creators.named(r)[0]["handles"] == {"instagram": "37.sena"} for r in records.values())
    assert creators.correct(records, CLIPS, "CEC-HIP-025", {"permission": "denied (abgelehnt, sperrt)"}) == 1
    assert creators.blocked(scene(creators=records[OTHER])) and not creators.blocked(scene(creators=records[SHA]))
    assert creators.correct({}, CLIPS, "CEC-HIP-024", {"handle": "@Ada", "platform": "instagram", "role": "dancer", "tiktok_handle": "ada_t",
                                                       "permission": "granted (Creator erlaubt …)"}) == 1


@pytest.mark.parametrize("which, given", [("CEC-XXX-999", {"role": "dancer"}), ("", {"role": "dancer"}), ("CEC-HIP-024", {}),
                                          ("CEC-HIP-024", {"handle": "not a name", "platform": "instagram"}),
                                          ("CEC-HIP-024", {"handle": "ada"}), ("CEC-HIP-024", {"role": "boss"})])
def test_the_form_refuses_what_it_cannot_place(which, given):
    records = {}
    with pytest.raises(ValueError):
        creators.correct(records, CLIPS, which, given)
    assert records == {}


def test_the_form_keeps_its_entries_out_of_the_public_log(monkeypatch, tmp_path, capsys):
    event = tmp_path / "event.json"
    event.write_text(json.dumps({"inputs": {"original": "CEC-HIP-024", "name": "Ada Secret", "role": "dancer"}}))
    repo = Repo({})
    monkeypatch.setenv("GITHUB_EVENT_PATH", str(event))
    monkeypatch.setattr(scene_store, "runtime", lambda: (repo, "", CLIPS))
    assert creators.main() == 0 and repo.records[SHA]["creator_name"] == "Ada Secret"
    assert "Ada" not in capsys.readouterr().out
    step = Path(".github/workflows/creator-data.yml").read_text(encoding="utf-8").split("jobs:")[1]
    assert "inputs." not in step and "github.repository_owner" in step
