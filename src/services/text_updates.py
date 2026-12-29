"""The latest change of a recording's transcript and summary, for open pages.

While the admin setting enable_live_updates is on, the listener of
src/services/recording_changes.py notes for every text that is stored which
version it has and who stored it (RecordingTextChange, one row per text). An
open page asks for these rows every few seconds with latest(), which reads no
text, and loads the recording again when the version it shows is another one
(static/js/modules/composables/text-updates.js).
"""

from sqlalchemy import select

from src.models.text_version import RecordingTextChange
from src.services.text_edit_conflicts import text_version
from src.utils import system_settings


def enabled():
    return bool(system_settings.get('enable_live_updates'))


def _rows(session, recording_id):
    # Two first changes at the same moment add two rows; the last one counts.
    # A unique constraint would refuse the save of one of the users instead.
    return session.execute(select(RecordingTextChange).where(RecordingTextChange.recording_id == recording_id)
                           .order_by(RecordingTextChange.id)).scalars().all()


def note(session, recording_id, field, text, actor, origin):
    """Note the text a flush stores. origin None: cleared, or an error in its place."""
    row = next((r for r in reversed(_rows(session, recording_id)) if r.field == field), None)
    if row is None:
        row = RecordingTextChange(recording_id=recording_id, field=field)
        session.add(row)
    row.version, row.origin = text_version(text), origin
    row.actor_kind, row.actor_user_id, row.actor_token_id = actor


def latest(session, recording, viewer):
    """{field: {'version', 'origin', 'actor'}} of the texts changed since the setting is on."""
    from src.services.text_history import actor_names
    rows = list({row.field: row for row in _rows(session, recording.id)}.values())
    names = actor_names(session, recording, rows, viewer)
    return {row.field: {'version': row.version, 'origin': row.origin, 'actor': names[row.id]} for row in rows}
