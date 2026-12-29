"""The latest change of a text, for open pages (src/services/text_updates.py).

SHARED-DB: every assertion is scoped to the users and recordings the test made.
"""

import pytest

from src.app import db
from src.models import InternalShare, Recording, RecordingTextChange, RecordingTextVersion, SystemSetting
from src.services.recording_deletion import delete_recording_completely
from src.services.text_edit_conflicts import text_version

from tests.test_text_history import _client, _recording, _save, _user


@pytest.fixture()
def live(ctx, monkeypatch):
    monkeypatch.setattr("src.app.ENABLE_INTERNAL_SHARING", True)
    SystemSetting.set_setting("enable_live_updates", "true", setting_type="boolean")
    yield
    SystemSetting.query.filter_by(key="enable_live_updates").delete()
    db.session.commit()


def _share(rec, user):
    db.session.add(InternalShare(recording_id=rec.id, owner_id=rec.user_id, shared_with_user_id=user.id, can_edit=False))
    db.session.commit()


def _status(client, rec):
    r = client.get(f"/api/recordings/{rec.id}/status/texts")
    assert r.status_code == 200, r.get_json()
    return r.get_json()


def test_nothing_is_noted_while_the_setting_is_off(ctx):
    user = _user()
    rec = _recording(user)
    client = _client(user)
    _save(client, rec, "Second")
    assert RecordingTextChange.query.filter_by(recording_id=rec.id).count() == 0
    assert client.get(f"/api/recordings/{rec.id}/status/texts").status_code == 404
    assert "live_updates" not in client.get(f"/api/recordings/{rec.id}").get_json()


def test_the_latest_change_has_the_version_the_page_compares(live):
    user = _user()
    rec = _recording(user)
    client = _client(user)
    assert _status(client, rec) == {"status": "COMPLETED", "texts": {}}
    _save(client, rec, "Second")
    _save(client, rec, "Third")
    page = client.get(f"/api/recordings/{rec.id}").get_json()
    assert page["live_updates"] is True
    texts = _status(client, rec)["texts"]
    assert list(texts) == ["summary"]
    assert texts["summary"]["version"] == page["summary_version"] == text_version("Third")
    assert texts["summary"]["origin"] == "edited" and texts["summary"]["actor"]["is_you"]
    assert RecordingTextChange.query.filter_by(recording_id=rec.id).count() == 1
    # The history is another setting
    assert RecordingTextVersion.query.filter_by(recording_id=rec.id).count() == 0


def test_a_viewer_learns_the_name_of_the_owner_and_a_stranger_nothing(live):
    owner, viewer = _user("Olga"), _user()
    rec = _recording(owner)
    _share(rec, viewer)
    _save(_client(owner), rec, "Second")
    actor = _status(_client(viewer), rec)["texts"]["summary"]["actor"]
    assert actor == {"kind": "session", "is_you": False, "name": "Olga", "token": None}
    assert _client(_user()).get(f"/api/recordings/{rec.id}/status/texts").status_code in (403, 404)


def test_processing_is_generated_and_an_error_has_no_origin(live):
    user = _user()
    rec = _recording(user)
    client = _client(user)
    rec.summary = "Made by the model"
    db.session.commit()
    assert _status(client, rec)["texts"]["summary"]["origin"] == "generated"
    rec = db.session.get(Recording, rec.id)
    rec.summary = "[Summary generation failed: no answer]"
    db.session.commit()
    summary = _status(client, rec)["texts"]["summary"]
    assert summary["origin"] is None and summary["version"] == text_version(rec.summary)


def test_the_rows_go_with_the_recording(live):
    user = _user()
    rec = _recording(user)
    _save(_client(user), rec, "Second")
    rec_id = rec.id
    delete_recording_completely(db.session.get(Recording, rec_id))
    db.session.commit()
    assert RecordingTextChange.query.filter_by(recording_id=rec_id).count() == 0
