"""The history of transcripts and summaries (src/services/text_history.py).

SHARED-DB: every assertion is scoped to the users and recordings the test made.
"""

import json
import os
import sys
import uuid
from datetime import timedelta

import pytest
from flask import g

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.app import app, db
from src.models import APIToken, InternalShare, Recording, RecordingTextVersion, SystemSetting, User
from src.services.recording_deletion import delete_recording_completely
from src.utils.token_auth import hash_token

from tests.support import login_client

app.config["WTF_CSRF_ENABLED"] = False


def _forget_user():
    """The test's own app context carries the user of the last request over."""
    for name in list(g):
        g.pop(name)


def _client(user):
    client = login_client(app, user)
    send = client.open

    def open_as_user(*args, **kwargs):
        _forget_user()
        return send(*args, **kwargs)
    client.open = open_as_user
    return client


def _segments(*sentences):
    return json.dumps([{"speaker": "SPEAKER_00", "sentence": s, "start_time": i, "end_time": i + 1}
                       for i, s in enumerate(sentences)])


@pytest.fixture()
def history(ctx, monkeypatch):
    """Turns the history on; call it with the number of versions to keep."""
    monkeypatch.setattr("src.app.ENABLE_INTERNAL_SHARING", True)
    def limit(count):
        SystemSetting.set_setting("text_history_limit", str(count), setting_type="integer")
    SystemSetting.set_setting("enable_text_history", "true", setting_type="boolean")
    yield limit
    for key in ("enable_text_history", "text_history_limit"):
        SystemSetting.query.filter_by(key=key).delete()
    db.session.commit()


def _user(name=None):
    suffix = uuid.uuid4().hex[:8]
    user = User(username=f"th_{suffix}", email=f"th_{suffix}@local.test", password="x", name=name)
    db.session.add(user)
    db.session.commit()
    return user


def _recording(user, **values):
    rec = Recording(user_id=user.id, title="r", status="COMPLETED", audio_path="local://recordings/x.mp3",
                    original_filename="x.mp3", **{"summary": "First", "transcription": _segments("First"), **values})
    db.session.add(rec)
    db.session.commit()
    return rec


def _rows(rec, field="summary"):
    """[(origin, text)] newest first."""
    return [(r.origin, r.content) for r in RecordingTextVersion.query.filter_by(recording_id=rec.id, field=field)
            .order_by(RecordingTextVersion.id.desc())]


def _save(client, rec, summary, **more):
    r = client.post("/save", json={"id": rec.id, "summary": summary, **more})
    assert r.status_code == 200
    return r


def _versions(client, rec, field="summary"):
    r = client.get(f"/api/recordings/{rec.id}/text_versions/{field}")
    assert r.status_code == 200, r.get_json()
    return r.get_json()["versions"]


def test_nothing_is_kept_while_the_setting_is_off(ctx):
    user = _user()
    rec = _recording(user)
    client = _client(user)
    _save(client, rec, "Second")
    assert _rows(rec) == []
    assert client.get(f"/api/recordings/{rec.id}/text_versions/summary").status_code == 404
    assert "text_history" not in client.get(f"/api/recordings/{rec.id}").get_json()


def test_the_text_from_before_the_history_is_kept_when_it_is_replaced(history):
    user = _user()
    rec = _recording(user)
    _save(_client(user), rec, "Second")
    assert _rows(rec) == [("edited", "Second"), ("original", "First")]
    assert _client(user).get(f"/api/recordings/{rec.id}").get_json()["text_history"] is True


def test_every_save_is_a_version_and_autosaves_are_folded(history):
    user = _user()
    rec = _recording(user)
    client = _client(user)
    _save(client, rec, "A")
    _save(client, rec, "A b", autosave=True)
    _save(client, rec, "A b c", autosave=True)
    _save(client, rec, "D")
    _save(client, rec, "D e", autosave=True)
    assert _rows(rec) == [("autosaved", "D e"), ("edited", "D"), ("autosaved", "A b c"), ("edited", "A"),
                          ("original", "First")]


def test_an_autosave_long_after_the_last_one_is_a_version_of_its_own(history):
    user = _user()
    rec = _recording(user)
    client = _client(user)
    _save(client, rec, "A", autosave=True)
    row = RecordingTextVersion.query.filter_by(recording_id=rec.id, origin="autosaved").one()
    row.created_at -= timedelta(minutes=11)
    db.session.commit()
    _save(client, rec, "B", autosave=True)
    assert _rows(rec)[:2] == [("autosaved", "B"), ("autosaved", "A")]


def test_autosaves_of_two_users_are_not_folded(history):
    owner, other = _user(), _user()
    rec = _recording(owner)
    db.session.add(InternalShare(recording_id=rec.id, owner_id=owner.id, shared_with_user_id=other.id, can_edit=True))
    db.session.commit()
    _save(_client(owner), rec, "Owner", autosave=True)
    _save(_client(other), rec, "Other", autosave=True)
    assert _rows(rec)[:2] == [("autosaved", "Other"), ("autosaved", "Owner")]


def test_a_transcription_again_keeps_the_text_it_clears(history):
    user = _user()
    rec = _recording(user)
    first = rec.transcription
    rec.transcription = None
    db.session.commit()
    # Processing stores the transcript, then the names of recognized voices
    rec.transcription = _segments("raw")
    db.session.commit()
    rec.transcription = _segments("with names")
    db.session.commit()
    assert _rows(rec, "transcript") == [("generated", _segments("with names")), ("original", first)]


def test_a_cancelled_transcription_adds_no_version(history):
    user = _user()
    rec = _recording(user)
    first = rec.transcription
    for text in (None, first):
        rec.transcription = text
        db.session.commit()
    assert _rows(rec, "transcript") == [("original", first)]


def test_an_error_card_is_not_a_version(history):
    from src.utils.error_formatting import is_transcription_error
    card = "ERROR_JSON:{}"
    assert is_transcription_error(card)
    rec = _recording(_user())
    first = rec.transcription
    rec.transcription = card
    db.session.commit()
    assert _rows(rec, "transcript") == [("original", first)]


def test_only_the_newest_versions_are_kept_of_each_text(history):
    history(3)
    user = _user()
    rec = _recording(user)
    client = _client(user)
    for text in "abcde":
        _save(client, rec, text)
    rec.transcription = _segments("again")
    db.session.commit()
    assert [text for _origin, text in _rows(rec)] == ["e", "d", "c"]
    assert len(_rows(rec, "transcript")) == 2


def test_restoring_is_a_new_version_and_can_be_undone(history):
    user = _user()
    rec = _recording(user)
    client = _client(user)
    _save(client, rec, "Second")
    first = _versions(client, rec)[-1]
    text = client.get(f"/api/recordings/{rec.id}/text_versions/{first['id']}").get_json()
    assert (text["field"], text["content"]) == ("summary", "First")
    r = client.post(f"/api/recordings/{rec.id}/text_versions/{first['id']}/restore")
    assert r.status_code == 200
    assert client.get(f"/api/recordings/{rec.id}").get_json()["summary"] == "First"
    assert _rows(rec) == [("restored", "First"), ("edited", "Second"), ("original", "First")]
    assert [v["current"] for v in _versions(client, rec)] == [True, False, False]


def test_restoring_a_transcript_sets_the_participants_again(history):
    user = _user()
    named = json.dumps([{"speaker": "Anna", "sentence": "Hi", "start_time": 0, "end_time": 1}])
    rec = _recording(user, transcription=named, participants="Anna")
    client = _client(user)
    client.post(f"/recording/{rec.id}/update_transcription", json={"transcription": _segments("Hi")})
    version = _versions(client, rec, "transcript")[-1]
    r = client.post(f"/api/recordings/{rec.id}/text_versions/{version['id']}/restore")
    assert r.status_code == 200
    db.session.expire_all()
    assert json.loads(rec.transcription)[0]["speaker"] == "Anna"
    assert rec.participants == "Anna"


def test_a_text_is_not_restored_while_the_recording_is_processed(history):
    user = _user()
    rec = _recording(user)
    client = _client(user)
    client.post(f"/recording/{rec.id}/update_transcription", json={"transcription": _segments("Second")})
    version = _versions(client, rec, "transcript")[-1]
    rec.status = "PROCESSING"
    db.session.commit()
    r = client.post(f"/api/recordings/{rec.id}/text_versions/{version['id']}/restore")
    assert r.status_code == 400


def test_edits_that_were_given_up_are_kept_and_the_stored_text_stays_current(history):
    user = _user()
    rec = _recording(user)
    client = _client(user)
    _save(client, rec, "Second")
    url = f"/api/recordings/{rec.id}/text_versions/summary"
    assert client.post(url, json={"content": "Mine"}).status_code == 201
    assert client.post(url, json={"content": " "}).status_code == 400
    versions = _versions(client, rec)
    assert [(v["origin"], v["current"]) for v in versions] == \
        [("unsaved", False), ("edited", True), ("original", False)]
    # The next save continues from the stored text, not from the kept one
    _save(client, rec, "Third")
    assert _rows(rec)[0] == ("edited", "Third")
    assert len(_rows(rec)) == 4


def test_who_may_use_the_history(history):
    owner, editor, viewer, stranger = (_user() for _ in range(4))
    rec, other = _recording(owner), _recording(owner)
    db.session.add_all([
        InternalShare(recording_id=rec.id, owner_id=owner.id, shared_with_user_id=editor.id, can_edit=True),
        InternalShare(recording_id=rec.id, owner_id=owner.id, shared_with_user_id=viewer.id, can_edit=False)])
    db.session.commit()
    _save(_client(owner), rec, "Second")
    version = _versions(_client(owner), rec)[-1]["id"]
    base = f"/api/recordings/{rec.id}/text_versions"
    for user, allowed in ((editor, True), (viewer, False), (stranger, False)):
        client = _client(user)
        for method, path, body in (("get", "/summary", None), ("get", f"/{version}", None),
                                   ("post", "/summary", {"content": "x"}), ("post", f"/{version}/restore", {})):
            status = getattr(client, method)(base + path, json=body).status_code
            assert (status < 300) is allowed, (path, status)
    # A version belongs to its recording
    assert _client(owner).get(f"/api/recordings/{other.id}/text_versions/{version}").status_code == 404


def test_names_and_tokens_are_shown_only_to_those_who_may_know_them(history):
    owner, editor, second = _user("Olga"), _user("Emil"), _user("Sam")
    rec = _recording(owner)
    db.session.add_all([InternalShare(recording_id=rec.id, owner_id=owner.id, shared_with_user_id=u.id, can_edit=True)
                        for u in (editor, second)])
    db.session.add(APIToken(user_id=owner.id, token_hash=hash_token("secret-of-olga"), name="Claude"))
    db.session.commit()
    _save(_client(editor), rec, "By Emil")
    _forget_user()
    with app.test_client() as api:
        r = api.post("/save", json={"id": rec.id, "summary": "By API"},
                     headers={"Authorization": "Bearer secret-of-olga"})
        assert r.status_code == 200

    def actors(user):
        return [(v["actor"]["kind"], v["actor"]["is_you"], v["actor"]["name"], v["actor"]["token"])
                for v in _versions(_client(user), rec)]

    unknown = (None, False, None, None)
    assert actors(owner) == [("api_token", True, "Olga", "Claude"), ("session", False, "Emil", None), unknown]
    assert actors(editor) == [("api_token", False, "Olga", None), ("session", True, "Emil", None), unknown]
    assert actors(second) == [("api_token", False, "Olga", None), ("session", False, None, None), unknown]


def test_the_versions_are_deleted_with_the_recording(history):
    user = _user()
    rec = _recording(user)
    _save(_client(user), rec, "Second")
    rid = rec.id
    assert RecordingTextVersion.query.filter_by(recording_id=rid).count() == 2
    delete_recording_completely(rec)
    assert RecordingTextVersion.query.filter_by(recording_id=rid).count() == 0


def test_the_list_tells_what_each_version_changed(history):
    user = _user()
    rec = _recording(user, summary="We start in January.")
    client = _client(user)
    _save(client, rec, "We start in March.")
    url = f"/api/recordings/{rec.id}/text_versions"
    assert client.post(f"{url}/summary", json={"content": "We start in May."}).status_code == 201
    unsaved, edited, original = _versions(client, rec)
    # Unsaved edits are compared with the text they were given up for
    assert unsaved["changes"] == {"count": 1, "removed": "March.", "added": "May."}
    assert edited["changes"] == {"count": 1, "removed": "January.", "added": "March."}
    assert original["changes"] is None
    parts = client.get(f"{url}/{edited['id']}").get_json()["changes"][0]["parts"]
    assert [p["op"] for p in parts] == ["same", "removed", "added"]
    assert client.get(f"{url}/{original['id']}").get_json()["changes"] is None


def test_an_open_recording_names_its_last_change(history):
    owner, viewer = _user("Olga"), _user()
    rec = _recording(owner)
    db.session.add(InternalShare(recording_id=rec.id, owner_id=owner.id, shared_with_user_id=viewer.id, can_edit=False))
    db.session.commit()

    def changed(user=owner):
        return _client(user).get(f"/api/recordings/{rec.id}").get_json().get("text_changed")

    assert changed() == {}
    _save(_client(owner), rec, "Second")
    last = changed()["summary"]
    assert set(changed()) == {"summary"}
    assert (last["origin"], last["actor"]["is_you"]) == ("edited", True)
    assert last["id"] == _versions(_client(owner), rec)[0]["id"]
    assert changed(viewer) is None
    # Changed while the history was off: the newest version is not the stored text
    SystemSetting.set_setting("enable_text_history", "false", setting_type="boolean")
    _save(_client(owner), rec, "Third")
    SystemSetting.set_setting("enable_text_history", "true", setting_type="boolean")
    assert changed() == {}


def test_a_restore_can_be_undone_until_the_text_changes_again(history):
    user = _user()
    rec = _recording(user)
    client = _client(user)
    _save(client, rec, "Second")
    first = _versions(client, rec)[-1]["id"]
    url = f"/api/recordings/{rec.id}/text_versions"

    done = client.post(f"{url}/{first}/restore").get_json()
    undone = client.post(f"{url}/{done['undo']}/restore", json={"stored_version": done["stored_version"]})
    assert undone.status_code == 200
    assert _rows(rec)[0] == ("restored", "Second")

    done = client.post(f"{url}/{first}/restore").get_json()
    _save(client, rec, "Third")
    refused = client.post(f"{url}/{done['undo']}/restore", json={"stored_version": done["stored_version"]})
    assert (refused.status_code, refused.get_json()["code"]) == (409, "summary_changed")
    assert _rows(rec)[0] == ("edited", "Third")
    # The stored text is restored already: nothing to undo
    current = _versions(client, rec)[0]["id"]
    assert client.post(f"{url}/{current}/restore").get_json()["undo"] is None
