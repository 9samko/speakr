"""An edit made on an older transcript or summary does not replace the newer one.

The page sends the version its edit was made on; the save routes answer 409
when another text is stored, and store nothing. Requests without a version,
such as those of older pages and API clients, are saved as before.

SHARED-DB: every assertion is scoped to the user and recording the test made.
"""

import json
import os
import sys
import uuid
from functools import partial

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.app import app, db
from src.models import Recording, User
from src.services.text_edit_conflicts import text_version

from tests.support import login_client

app.config["WTF_CSRF_ENABLED"] = False
_client = partial(login_client, app)

OLD = [{"speaker": "SPEAKER_00", "sentence": "The old text.", "start_time": 0.0, "end_time": 3.0}]
NEW = [{"speaker": "SPEAKER_00", "sentence": "The new text.", "start_time": 0.0, "end_time": 3.0}]
MINE = [{"speaker": "SPEAKER_00", "sentence": "My text.", "start_time": 0.0, "end_time": 3.0}]


@pytest.fixture()
def opened(ctx):
    """A recording opened in a page, whose texts were then replaced elsewhere."""
    suffix = uuid.uuid4().hex[:8]
    user = User(username=f"tec_{suffix}", email=f"tec_{suffix}@local.test", password="x")
    db.session.add(user)
    db.session.commit()
    rec = Recording(user_id=user.id, title="r", status="COMPLETED", audio_path="local://recordings/x.mp3",
                    original_filename="x.mp3", transcription=json.dumps(OLD), summary="Old summary", notes="Old note")
    db.session.add(rec)
    db.session.commit()
    client = _client(user)
    page = client.get(f"/api/recordings/{rec.id}").get_json()
    rec.transcription = json.dumps(NEW)
    rec.summary = "New summary"
    db.session.commit()
    return client, rec.id, page


def _save(client, recording_id, route, version):
    body = {"transcript_data": MINE} if route == "update_transcript" else {"transcription": json.dumps(MINE)}
    if version is not None:
        body["transcription_version"] = version
    return client.post(f"/recording/{recording_id}/{route}", json=body)


def _stored(recording_id):
    db.session.expire_all()
    return db.session.get(Recording, recording_id)


ROUTES = pytest.mark.parametrize("route", ["update_transcript", "update_transcription"])


@ROUTES
def test_an_edit_of_an_older_transcript_is_refused_and_stores_nothing(opened, route):
    client, rid, page = opened
    r = _save(client, rid, route, page["transcription_version"])
    assert r.status_code == 409
    assert r.get_json()["code"] == "transcript_changed"
    assert json.loads(_stored(rid).transcription) == NEW


@ROUTES
def test_saving_anyway_is_checked_against_the_version_of_the_refusal(opened, route):
    client, rid, page = opened
    current = _save(client, rid, route, page["transcription_version"]).get_json()["current_version"]
    # Changed once more while the user was deciding
    _stored(rid).transcription = json.dumps(OLD + NEW)
    db.session.commit()
    again = _save(client, rid, route, current)
    assert again.status_code == 409
    saved = _save(client, rid, route, again.get_json()["current_version"])
    assert saved.status_code == 200
    stored = _stored(rid).transcription
    assert json.loads(stored)[0]["sentence"] == "My text."
    # The next edit of the same page goes on from here
    assert saved.get_json()["recording"]["transcription_version"] == text_version(stored)


@ROUTES
def test_a_request_without_a_version_is_saved(opened, route):
    client, rid, _page = opened
    assert _save(client, rid, route, None).status_code == 200
    assert json.loads(_stored(rid).transcription)[0]["sentence"] == "My text."


def test_an_edited_translation_is_not_checked(opened):
    client, rid, page = opened
    r = client.post(f"/recording/{rid}/update_transcription", json={
        "transcription_translation": "Text", "transcription_version": page["transcription_version"]})
    assert r.status_code == 200


def test_an_older_summary_is_refused_with_everything_sent_along(opened):
    client, rid, page = opened
    r = client.post("/save", json={"id": rid, "summary": "Mine", "notes": "Mine",
                                   "summary_version": page["summary_version"]})
    assert r.status_code == 409
    body = r.get_json()
    assert body["code"] == "summary_changed"
    assert (_stored(rid).summary, _stored(rid).notes) == ("New summary", "Old note")
    r = client.post("/save", json={"id": rid, "summary": "Mine", "summary_version": body["current_version"]})
    assert r.status_code == 200
    assert r.get_json()["recording"]["summary_version"] == text_version("Mine")
    assert _stored(rid).summary == "Mine"


def test_a_summary_made_after_an_empty_one_was_opened_is_kept(ctx, opened):
    client, rid, _page = opened
    r = client.post("/save", json={"id": rid, "summary": "Mine", "summary_version": text_version(None)})
    assert r.status_code == 409
    assert _stored(rid).summary == "New summary"


def test_the_stored_text_sent_again_is_no_conflict(opened):
    client, rid, page = opened
    r = client.post("/save", json={"id": rid, "summary": "New summary", "summary_version": page["summary_version"]})
    assert r.status_code == 200


def test_text_version():
    assert text_version(None) == text_version("") == ""
    assert text_version("a") != text_version("b")
    assert text_version("Žltý kôň \ud800")  # a lone surrogate does not fail
