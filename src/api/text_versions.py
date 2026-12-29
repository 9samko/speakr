"""The history of a transcript or summary (src/services/text_history.py), and
its latest change for open pages (src/services/text_updates.py)."""

import json

from flask import Blueprint, jsonify
from flask_login import current_user, login_required
from sqlalchemy.orm import load_only

from src.api.access_http import authorized_response
from src.database import db
from src.models import Recording, RecordingTextVersion
from src.services import audit, text_history, text_updates
from src.services.recording_access import EDIT, VIEW
from src.utils.localization import api_error
from src.utils.request_body import is_db_id, json_object_body

text_versions_bp = Blueprint('text_versions', __name__)
VERSIONS = '/api/recordings/<int:recording_id>/text_versions'


def _authorized(recording_id, field='transcript'):
    """The recording, or the refusal: who may edit the texts may use their history."""
    if not text_history.enabled() or not is_db_id(recording_id) or field not in text_history.FIELDS:
        return None, (jsonify(api_error('not_found')), 404)
    return authorized_response(recording_id, current_user, EDIT, 'recording_edit_denied')


def _version(recording, version_id):
    row = db.session.get(RecordingTextVersion, version_id) if is_db_id(version_id) else None
    return row if row is not None and row.recording_id == recording.id else None


@text_versions_bp.get(f'{VERSIONS}/<field>')
@login_required
def list_text_versions(recording_id, field):
    recording, error = _authorized(recording_id, field)
    if error:
        return error
    return jsonify(versions=text_history.listed(db.session, recording, field, current_user))


@text_versions_bp.get(f'{VERSIONS}/<int:text_version_id>')
@login_required
@audit.emits('recording.viewed')
def get_text_version(recording_id, text_version_id):
    recording, error = _authorized(recording_id)
    if error:
        return error
    row = _version(recording, text_version_id)
    if row is None:
        return jsonify(api_error('not_found')), 404
    audit.record('recording.viewed', recording=recording)
    return jsonify(id=row.id, field=row.field, content=row.content)


@text_versions_bp.post(f'{VERSIONS}/<field>')
@login_required
def keep_unsaved_text(recording_id, field):
    """Keep edits the user gives up for a newer text, so that they can come back to them."""
    recording, error = _authorized(recording_id, field)
    if error:
        return error
    data, error = json_object_body()
    if error:
        return error
    content = data.get('content')
    if not isinstance(content, str) or not content.strip():
        return jsonify(api_error('no_transcription_data')), 400
    text_history.keep_unsaved(db.session, recording, field, content)
    db.session.commit()
    return jsonify(success=True), 201


@text_versions_bp.post(f'{VERSIONS}/<int:text_version_id>/restore')
@login_required
@audit.emits('recording.edited')
def restore_text_version(recording_id, text_version_id):
    """Store the text of a version again. The text it replaces stays in the history."""
    from src.api.recordings import reindex_recording_chunks_async
    from src.file_exporter import export_recording
    from src.services.reprocessing import transcript_edit_error

    recording, error = _authorized(recording_id)
    if error:
        return error
    row = _version(recording, text_version_id)
    if row is None:
        return jsonify(api_error('not_found')), 404
    if (edit_error := transcript_edit_error(recording)):
        return jsonify(api_error(edit_error)), 400

    text_history.set_origin('restored')
    if row.field == 'summary':
        recording.summary = row.content
    else:
        _restore_transcript(recording, row.content)
    field = row.field
    audit.edited(recording, [field])
    db.session.commit()

    if field == 'transcript':
        reindex_recording_chunks_async(recording_id)
    export_recording(recording_id)
    return jsonify(success=True)


@text_versions_bp.get('/api/recordings/<int:recording_id>/status/texts')
@login_required
def get_text_updates(recording_id):
    """Asked for by every open recording on a timer, so it reads no text."""
    if not text_updates.enabled() or not is_db_id(recording_id):
        return jsonify(api_error('not_found')), 404
    recording, error = authorized_response(recording_id, current_user, VIEW,
                                           load_options=[load_only(Recording.id, Recording.user_id, Recording.status)])
    if error:
        return error
    return jsonify(status=recording.status, texts=text_updates.latest(db.session, recording, current_user))


def _restore_transcript(recording, content):
    try:
        segments = json.loads(content)
    except ValueError:
        segments = None
    if isinstance(segments, list):
        # A saved speaker may have been renamed or deleted since
        from src.services.speaker import participants_from_segments
        from src.services.speaker_links import link_list
        link_list(segments, recording)
        content = json.dumps(segments, ensure_ascii=False)
        recording.participants = participants_from_segments(segments)
    recording.transcription = content
