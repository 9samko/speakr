"""An edit never replaces a newer transcript or summary unnoticed.

An editor sends the complete text. When the recording was transcribed again,
summarized again or edited elsewhere after the page loaded it, that text would
replace the newer one. The page therefore gets a version of each text with the
recording (text_version) and sends back the one its edit was made on. The save
routes answer 409 when another text is stored (changed_response), and the user
decides. A request without a version is not checked, so API clients are not
affected.
"""

import hashlib


def text_version(text):
    """A short value that changes with the text; '' without a text."""
    if not text:
        return ''
    return hashlib.sha256(text.encode('utf-8', 'surrogatepass')).hexdigest()[:16]


def changed_response(stored, version, code, new_text=None):
    """The 409 reply to an edit made on another version than the stored text,
    else None. Saving the text that is stored already is no conflict.

    code: transcript_changed or summary_changed. current_version lets the user
    save anyway, checked against the text they were told about.
    """
    from flask import jsonify
    from src.utils.localization import api_error

    current = text_version(stored)
    if version is None or version == current or (new_text is not None and new_text == stored):
        return None
    return jsonify(**api_error(code), current_version=current), 409
