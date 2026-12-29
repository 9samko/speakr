"""The history of a recording's transcript and summary.

While the admin setting enable_text_history is on, every text that is stored
becomes a RecordingTextVersion, whichever way it is written: the listener of
src/services/recording_changes.py calls record_changes for every changed
recording. A text that was stored before the history was on is added when it
is replaced, so it is not lost either.

- Each save is a version of its own. Only autosaves of one user, and the steps
  in which processing builds one transcript, are folded into one while they
  follow each other within FOLD_MINUTES.
- An error in place of a transcript or summary is not a version.
- The newest text_history_limit versions of each text are kept.
- Restoring stores the text again as a new version, so it can be undone.

Everyone who may edit the recording may read and restore versions. A version
is deleted with its recording. Incognito recordings are never stored, so they
have none.
"""

from datetime import datetime, timedelta

from flask import has_request_context, request
from sqlalchemy import delete, inspect as sa_inspect, select
from sqlalchemy.orm import undefer

from src.models.text_version import RecordingTextVersion
from src.services.text_changes import overview
from src.services.text_edit_conflicts import text_version
from src.utils import system_settings

FIELDS = {'transcript': 'transcription', 'summary': 'summary'}
FOLD_MINUTES = 10
# What processing stores in place of a summary (src/tasks/processing.py)
_NO_SUMMARY = ('[Summary generation failed', '[Summary skipped')
_ORIGIN = 'speakr.text_version_origin'
_FOLDED = {'autosaved', 'generated'}


def enabled():
    return bool(system_settings.get('enable_text_history'))


def set_origin(origin):
    """Name the origin ('autosaved', 'restored') of the texts this request stores."""
    request.environ[_ORIGIN] = origin


def _actor_and_origin():
    from src.services.audit import request_actor
    actor = request_actor()
    if actor[0] == 'system':
        return actor, 'generated'
    return actor, (request.environ.get(_ORIGIN) if has_request_context() else None) or 'edited'


def _is_text(value):
    from src.utils.error_formatting import is_transcription_error
    return bool(value) and not is_transcription_error(value) and not value.startswith(_NO_SUMMARY)


def _previous(session, recording, column):
    """The stored value a flush is about to replace."""
    history = sa_inspect(recording).attrs[column].history
    if history.deleted:
        return history.deleted[0]
    # The old value was expired; the row still holds it until this flush.
    model = type(recording)
    return session.execute(select(getattr(model, column)).where(model.id == recording.id)).scalar()


def _rows(recording_id, field):
    return select(RecordingTextVersion).where(RecordingTextVersion.recording_id == recording_id,
                                              RecordingTextVersion.field == field)


def _newest(session, recording_id, field):
    """The version of the stored text, or None."""
    return session.execute(_rows(recording_id, field).where(RecordingTextVersion.origin != 'unsaved')
                           .order_by(RecordingTextVersion.id.desc()).limit(1)).scalar()


def _version(recording_id, field, content, origin, actor=(None, None, None)):
    return RecordingTextVersion(recording_id=recording_id, field=field, content=content, origin=origin,
                                version=text_version(content), actor_kind=actor[0], actor_user_id=actor[1],
                                actor_token_id=actor[2], created_at=datetime.utcnow())


def record_changes(session, recording):
    """Add the versions of a changed recording to the flush that stores it,
    and note the change for open pages (src/services/text_updates.py)."""
    from src.services import text_updates
    attrs = sa_inspect(recording).attrs
    changed = [(field, column) for field, column in FIELDS.items()
               if column in attrs.keys() and attrs[column].history.has_changes()]
    if not changed:
        return
    with session.no_autoflush:
        history, live = enabled(), text_updates.enabled()
        if not (history or live):
            return
        for field, column in changed:
            old, new = _previous(session, recording, column), getattr(recording, column)
            if new == old:
                continue
            if history:
                _record(session, recording.id, field, old, new)
            if live:
                actor, origin = _actor_and_origin()
                text_updates.note(session, recording.id, field, new, actor, origin if _is_text(new) else None)


def _record(session, recording_id, field, old, new):
    newest = _newest(session, recording_id, field)
    added = []
    known = newest is not None and newest.version == text_version(old)
    if _is_text(old) and not known:
        added.append(_version(recording_id, field, old, 'original'))
    # A cancelled reprocessing puts the text it had cleared back: nothing new
    put_back = not added and newest is not None and newest.version == text_version(new)
    if _is_text(new) and not put_back:
        actor, origin = _actor_and_origin()
        if known and _folds(newest, actor, origin):
            newest.content, newest.version = new, text_version(new)
        else:
            added.append(_version(recording_id, field, new, origin, actor))
    _add(session, recording_id, field, added)


def _folds(newest, actor, origin):
    return (origin in _FOLDED and newest.origin == origin
            and (newest.actor_kind, newest.actor_user_id, newest.actor_token_id) == tuple(actor)
            and datetime.utcnow() - newest.created_at < timedelta(minutes=FOLD_MINUTES))


def _add(session, recording_id, field, added):
    """Add versions, and remove the oldest ones beyond the limit."""
    if not added:
        return
    session.add_all(added)
    kept = max(0, system_settings.get('text_history_limit') - len(added))
    surplus = session.execute(
        select(RecordingTextVersion.id).where(RecordingTextVersion.recording_id == recording_id,
                                              RecordingTextVersion.field == field)
        .order_by(RecordingTextVersion.id.desc()).offset(kept)).scalars().all()
    if surplus:
        session.execute(delete(RecordingTextVersion).where(RecordingTextVersion.id.in_(surplus))
                        .execution_options(synchronize_session='fetch'))


def keep_unsaved(session, recording, field, content):
    """Keep edits that were given up for a newer text. The caller commits."""
    from src.services.audit import request_actor
    with session.no_autoflush:
        _add(session, recording.id, field, [_version(recording.id, field, content, 'unsaved', request_actor())])


def previous_of(session, row):
    """The stored text a version replaced or, for unsaved edits, the one they were given up for. None for the first."""
    return session.execute(_rows(row.recording_id, row.field)
                           .where(RecordingTextVersion.id < row.id, RecordingTextVersion.origin != 'unsaved')
                           .order_by(RecordingTextVersion.id.desc()).limit(1)).scalar()


def version_with(session, recording, field, content):
    """The newest version that has this text, or None."""
    return session.execute(_rows(recording.id, field)
                           .where(RecordingTextVersion.version == text_version(content),
                                  RecordingTextVersion.origin != 'unsaved')
                           .order_by(RecordingTextVersion.id.desc()).limit(1)).scalar()


def _facts(row, actor):
    return {'id': row.id, 'origin': row.origin, 'created_at': row.created_at.strftime('%Y-%m-%dT%H:%M:%S.%fZ'),
            'actor': actor}


def last_changes(session, recording, viewer):
    """{field: version} of the texts that have an earlier version, for the line above an open text."""
    rows = session.execute(select(RecordingTextVersion).where(
        RecordingTextVersion.recording_id == recording.id, RecordingTextVersion.origin != 'unsaved')
        .order_by(RecordingTextVersion.id.desc())).scalars().all()
    changed = {}
    for field, column in FIELDS.items():
        versions = [row for row in rows if row.field == field]
        # Another text is stored when it was changed while the history was off
        if len(versions) > 1 and versions[0].version == text_version(getattr(recording, column)):
            changed[field] = versions[0]
    names = actor_names(session, recording, changed.values(), viewer)
    return {field: _facts(row, names[row.id]) for field, row in changed.items()}


def listed(session, recording, field, viewer):
    """The versions of a field for the page, newest first, with what each one changed but without the texts."""
    rows = session.execute(_rows(recording.id, field).options(undefer(RecordingTextVersion.content))
                           .order_by(RecordingTextVersion.id.desc())).scalars().all()
    current = text_version(getattr(recording, FIELDS[field]))
    names = actor_names(session, recording, rows, viewer)
    out, current_found = [], False
    for index, row in enumerate(rows):
        previous = next((r for r in rows[index + 1:] if r.origin != 'unsaved'), None)
        is_current = not current_found and row.origin != 'unsaved' and row.version == current
        current_found = current_found or is_current
        out.append({**_facts(row, names[row.id]), 'current': is_current,
                    'changes': overview(previous.content, row.content, by_line=field == 'transcript') if previous else None})
    return out


def actor_names(session, recording, rows, viewer):
    """{row id: {'kind', 'is_you', 'name', 'token'}} of the writers, as viewer may see them.

    The name of a user is given to the owner of the recording, and that of the
    owner to everybody. The name of an API token is given to its user only.
    """
    from src.models import APIToken, User
    from src.services.recording_access import is_owner

    def by_id(model, ids):
        ids = {i for i in ids if i is not None}
        return {o.id: o for o in session.execute(select(model).where(model.id.in_(ids))).scalars()} if ids else {}

    users = by_id(User, (r.actor_user_id for r in rows))
    tokens = by_id(APIToken, (r.actor_token_id for r in rows))
    out = {}
    for row in rows:
        user, token = users.get(row.actor_user_id), tokens.get(row.actor_token_id)
        named = user is not None and (user.id == viewer.id or is_owner(recording, viewer) or is_owner(recording, user))
        out[row.id] = {
            'kind': row.actor_kind,
            'is_you': user is not None and user.id == viewer.id,
            'name': (user.name or user.username) if named else None,
            'token': token.name if token is not None and token.user_id == viewer.id else None,
        }
    return out
