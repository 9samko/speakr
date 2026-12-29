"""Earlier and current texts of a recording, its transcript and its summary, and who changed them last."""

from datetime import datetime

from src.database import db


class RecordingTextVersion(db.Model):
    """One text a recording had, with who stored it and when.

    Written by src/services/text_history.py. The newest row of a field that is
    not 'unsaved' is the stored text itself.
    """

    __tablename__ = 'recording_text_version'

    id = db.Column(db.Integer, primary_key=True)
    recording_id = db.Column(db.Integer, db.ForeignKey('recording.id', ondelete='CASCADE'),
                             nullable=False, index=True)
    field = db.Column(db.String(16), nullable=False)    # 'transcript' or 'summary'
    # original (stored before the history was on), generated, edited,
    # autosaved, restored or unsaved (given up for a newer text)
    origin = db.Column(db.String(16), nullable=False)
    content = db.deferred(db.Column(db.Text, nullable=False))
    version = db.Column(db.String(16), nullable=False)  # text_version(content)
    # As in audit_event: ids without a foreign key, so that a version outlives
    # the account or token that wrote it. None for an original.
    actor_kind = db.Column(db.String(12), nullable=True)
    actor_user_id = db.Column(db.Integer, nullable=True)
    actor_token_id = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    recording = db.relationship('Recording', backref=db.backref(
        'text_versions', lazy=True, cascade='all, delete-orphan'))


class RecordingTextChange(db.Model):
    """The latest change of one text of a recording. Written by src/services/text_updates.py."""

    __tablename__ = 'recording_text_change'

    id = db.Column(db.Integer, primary_key=True)
    recording_id = db.Column(db.Integer, db.ForeignKey('recording.id', ondelete='CASCADE'),
                             nullable=False, index=True)
    field = db.Column(db.String(16), nullable=False)
    version = db.Column(db.String(16), nullable=False)
    origin = db.Column(db.String(16), nullable=True)    # None: cleared, or an error in its place
    # As in RecordingTextVersion
    actor_kind = db.Column(db.String(12), nullable=True)
    actor_user_id = db.Column(db.Integer, nullable=True)
    actor_token_id = db.Column(db.Integer, nullable=True)

    recording = db.relationship('Recording', backref=db.backref(
        'text_changes', lazy=True, cascade='all, delete-orphan'))
