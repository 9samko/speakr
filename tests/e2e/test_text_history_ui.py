"""Browser test of edits that meet a newer text, and of the history.

The meeting recording is opened in the page and its texts are then changed
through the API, as another tab or a program does. Saving the page's edit
asks which text to keep: the edits stay in the editor, are given up for the
new text (and kept in the history), or replace it. The history lists the
versions, shows one and restores it, on a desktop screen and on a phone. The
texts of the recording and the setting are put back at the end.

It runs only with SPEAKR_BROWSER_SMOKE=1 against a running Speakr at
SPEAKR_BASE_URL, the instance of the browser smoke test.
"""

import json
import os
import re
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

pytestmark = pytest.mark.skipif(os.environ.get("SPEAKR_BROWSER_SMOKE") != "1",
                                reason="browser test; set SPEAKR_BROWSER_SMOKE=1 with Speakr running")

from browser_app_support import BASE, DIALOG, MEETING_TITLE, App, playwright_api  # noqa: E402
from browser_checks import en  # noqa: E402

PHONE = {"width": 390, "height": 844}
# Wide enough for the buttons of a tab beside its name (utils/tabs-bar-fit.js)
WIDE = {"width": 1700, "height": 900}
HISTORY = "[data-text-history]"
ROWS = f"{HISTORY} [data-text-history-list]:not(.invisible) [data-text-version-row]"
LINE = "[data-text-change]"
CHANGES = f"{HISTORY} [data-text-version-changes]"
TOAST_ACTION = "#toastContainer .toast__action"
EDITOR_TEXT = ".asr-pane .asr-seg textarea"


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as p:
        # A sign-in kept from an earlier file may have ended
        App.signed_in = None
        instance = p.chromium.launch()
        yield instance
        instance.close()


class Elsewhere:
    """Changes made outside the page under test."""

    def __init__(self, app):
        self.app = app
        self.id = app.ids[MEETING_TITLE]

    def post(self, path, body):
        reply = self.app.page.request.post(f"{BASE}{path}", data=json.dumps(body), headers={
            "Content-Type": "application/json", "X-CSRFToken": self.app.csrf()})
        assert reply.ok, f"{path}: HTTP {reply.status} {reply.text()[:200]}"

    def setting(self, value, key="enable_text_history"):
        self.post("/admin/settings", {"key": key, "value": value, "setting_type": "boolean"})

    def summary(self, text):
        self.post("/save", {"id": self.id, "summary": text})

    def transcript(self, change):
        segments = json.loads(self.app.record(MEETING_TITLE)["transcription"])
        change(segments)
        self.post(f"/recording/{self.id}/update_transcription", {"transcription": json.dumps(segments)})


@pytest.fixture()
def opened(browser, request):
    app = App(browser, viewport=getattr(request, "param", WIDE))
    app.open()
    other = Elsewhere(app)
    before = app.record(MEETING_TITLE)
    other.setting("true")
    app.open()
    yield app, other
    other.post("/save", {"id": other.id, "summary": before["summary"]})
    other.post(f"/recording/{other.id}/update_transcription", {"transcription": before["transcription"]})
    other.setting("false")
    app.close()


def _first_sentence(app):
    return json.loads(app.record(MEETING_TITLE)["transcription"])[0]["sentence"]


def _edit_first_segment(app, text):
    app.page.locator(f'button:visible:has(> .fa-pen)[title="{en("tooltips.editTranscript")}"]').click()
    app.page.locator(EDITOR_TEXT).first.fill(text)


def _answer(app, which):
    app.page.locator(f"{DIALOG} [data-app-dialog-{which}]").click()


def test_a_transcript_edit_that_meets_a_newer_one(opened):
    app, other = opened
    page = app.page
    _edit_first_segment(app, "My sentence.")
    other.transcript(lambda s: s[0].update(sentence="Changed elsewhere."))
    save = page.locator('[data-asr-action="save"]')

    save.click()
    page.locator(DIALOG).wait_for(state="visible")
    app.shot("text-conflict")
    # Enter keeps everything as it is
    assert page.evaluate("() => document.activeElement.hasAttribute('data-app-dialog-cancel')")
    page.keyboard.press("Enter")
    page.locator(DIALOG).wait_for(state="detached")
    assert page.locator(EDITOR_TEXT).first.input_value() == "My sentence."
    assert _first_sentence(app) == "Changed elsewhere."

    save.click()
    _answer(app, "alternate")
    page.locator(EDITOR_TEXT).first.wait_for(state="detached")
    page.locator("#leftMainColumn").get_by_text("Changed elsewhere.").first.wait_for(state="visible")

    # The edits that were given up are in the history, and come back from there
    page.locator('[data-history="transcript"]').click()
    unsaved = page.locator(ROWS).first
    assert en("textHistory.notSaved") in unsaved.inner_text()
    app.shot("text-history")
    unsaved.click()
    page.locator(f"{HISTORY} [data-text-version]").get_by_text("My sentence.").wait_for(state="visible")
    app.shot("text-history-version")
    page.locator("[data-text-version-restore]").click()
    page.locator(HISTORY).wait_for(state="detached")
    page.locator("#leftMainColumn").get_by_text("My sentence.").first.wait_for(state="visible")
    assert _first_sentence(app) == "My sentence."
    # Refused saves are answers of the server, not failures of the page
    app.problems.reset()


def test_saving_anyway_replaces_the_newer_transcript(opened):
    app, other = opened
    _edit_first_segment(app, "Mine wins.")
    other.transcript(lambda s: s[0].update(sentence="Changed elsewhere."))
    app.page.locator('[data-asr-action="save-close"]').click()
    _answer(app, "confirm")
    app.page.locator(EDITOR_TEXT).first.wait_for(state="detached")
    assert _first_sentence(app) == "Mine wins."
    app.problems.reset()


def test_a_summary_edit_that_meets_a_newer_one(opened):
    app, other = opened
    page = app.page
    page.locator(f'[title="{en("buttons.editSummary")}"]:visible').first.click()
    page.locator("#rightMainColumn .CodeMirror").click()
    page.keyboard.type("Mine. ")
    other.summary("Changed elsewhere.")
    page.get_by_role("button", name=en("buttons.save"), exact=True).click()
    _answer(app, "cancel")
    assert "Mine." in page.locator("#rightMainColumn .CodeMirror").inner_text()
    page.get_by_role("button", name=en("buttons.save"), exact=True).click()
    _answer(app, "alternate")
    page.locator("#rightMainColumn").get_by_text("Changed elsewhere.").wait_for(state="visible")
    assert app.record(MEETING_TITLE)["summary"] == "Changed elsewhere."
    app.problems.reset()


def test_a_note_does_not_put_an_older_summary_back(opened):
    app, other = opened
    page = app.page
    other.summary("Changed elsewhere.")
    page.get_by_role("button", name=re.compile(rf"^{en('notes.title')}")).first.click()
    page.locator(f'[title="{en("buttons.editNotes")}"]:visible').first.click()
    page.locator("#rightMainColumn .CodeMirror").click()
    page.keyboard.type("A note")
    with page.expect_response(re.compile(r"/save$")):
        page.get_by_role("button", name=en("buttons.save"), exact=True).click()
    record = app.record(MEETING_TITLE)
    assert "A note" in record["notes"]
    assert record["summary"] == "Changed elsewhere."
    other.post("/save", {"id": other.id, "notes": ""})


@pytest.mark.parametrize("opened", [PHONE], indirect=True)
def test_the_history_on_a_phone(opened):
    app, other = opened
    page = app.page
    other.summary("Changed elsewhere.")
    page.locator(f'[aria-label="{en("headerActions.more")}"]:visible').first.click()
    page.locator('[data-phone-action="history"]').click()
    # One entry for both texts, with a switch
    pressed = page.locator(f'{HISTORY} [data-text-history-field][aria-pressed="true"]')
    assert pressed.get_attribute("data-text-history-field") == "summary"
    # which does not move the sheet, not even for a moment
    page.evaluate("""() => {
        const panel = document.querySelector('[data-text-history] .modal-panel');
        window.heights = new Set();
        new ResizeObserver(() => window.heights.add(panel.offsetHeight)).observe(panel);
    }""")
    for field in ("transcript", "summary"):
        page.locator(f'[data-text-history-field="{field}"]').click()
        page.locator(f'[data-text-history-list="{field}"]').wait_for(state="visible")
    page.wait_for_timeout(300)
    assert page.evaluate("() => window.heights.size") == 1
    page.locator(ROWS).nth(1).wait_for(state="visible")
    app.shot("text-history-phone")
    page.locator(ROWS).nth(1).click()
    page.locator("[data-text-version-restore]").click()
    page.locator(HISTORY).wait_for(state="detached")
    assert app.record(MEETING_TITLE)["summary"] != "Changed elsewhere."
    app.check("history on a phone", utilities=False)


def _click_line(app, field):
    app.page.locator(f'[data-text-change="{field}"] button:visible').click()
    app.page.locator(CHANGES).wait_for(state="visible")


@pytest.mark.parametrize("opened", [WIDE, PHONE], indirect=True, ids=["desktop", "phone"])
def test_the_page_leads_to_the_last_change_and_a_restore_can_be_undone(opened, request):
    app, other = opened
    page, name = app.page, request.node.callspec.id
    other.summary("## Plan\n\nWe start in January.\n\nThe client sends the texts.")
    other.summary("## Plan\n\nWe start in March.\n\nThe client sends the texts.")
    app.open()
    if name == "phone":
        page.get_by_text(en("summary.title"), exact=True).locator("visible=true").first.click()
    line = page.locator('[data-text-change="summary"]:visible')
    assert en("textHistory.editedBy").replace("{{name}}", en("textHistory.you")) in line.inner_text()
    app.shot(f"text-change-line-{name}")
    app.check(f"the last change, {name}", utilities=False)

    _click_line(app, "summary")
    assert page.locator(f"{CHANGES} del").all_text_contents() == ["January."]
    assert page.locator(f"{CHANGES} ins").all_text_contents() == ["March."]
    app.shot(f"text-changes-{name}")
    app.check(f"what changed, {name}", utilities=False)
    page.locator('[data-text-version-view="text"]').click()
    page.locator(f"{HISTORY} [data-text-version] h2").wait_for(state="visible")

    page.locator(HISTORY).get_by_role("button", name=en("common.back")).first.click()
    rows = page.locator(ROWS)
    assert rows.first.locator("[data-text-change-size]").inner_text().split() == ["+1", "−1"]
    app.shot(f"text-history-list-{name}")
    app.check(f"the list, {name}", utilities=False)
    rows.nth(1).click()
    page.locator("[data-text-version-restore]").click()
    page.get_by_text("We start in January.").locator("visible=true").first.wait_for(state="visible")
    app.shot(f"text-restore-undo-{name}")
    page.locator(TOAST_ACTION).click()
    page.get_by_text("We start in March.").locator("visible=true").first.wait_for(state="visible")
    assert "March" in app.record(MEETING_TITLE)["summary"]


@pytest.mark.parametrize("opened", [WIDE, PHONE], indirect=True, ids=["desktop", "phone"])
def test_only_the_changed_lines_of_a_transcript(opened, request):
    app, other = opened
    page, name = app.page, request.node.callspec.id
    other.transcript(lambda s: (s[1].update(sentence=s[1]["sentence"] + " Added words."), s[3].update(speaker="Somebody new")))
    app.open()
    if name == "phone":
        page.get_by_text(en("transcription.title"), exact=True).locator("visible=true").first.click()
    _click_line(app, "transcript")
    assert page.locator(f"{CHANGES} ins").all_text_contents() == ["Added words.", "Somebody new"]
    # The turns look as on the page: the speaker has the same color there
    tablet = page.locator(f"{CHANGES} .speaker-tablet").first
    color = "(el) => [...el.classList].find((name) => name.startsWith('speaker-color-'))"
    name_there = tablet.inner_text().split()[-1]
    on_page = page.locator(".speaker-run:not([data-text-history] *) .speaker-tablet", has_text=name_there).first
    assert tablet.evaluate(color) == on_page.evaluate(color)
    size = page.locator("[data-text-version] [data-text-change-size]").inner_text()
    assert "+2" in size and en("textHistory.oneSpeaker") in size
    segments = json.loads(app.record(MEETING_TITLE)["transcription"])
    assert page.locator(f"{CHANGES} .speaker-text").count() < len(segments)
    app.shot(f"text-changes-transcript-{name}")
    app.check(f"changes of a transcript, {name}", utilities=False)


THEMES = ("default", "cards", "classic", "desk", "focus", "workspace")
# The colors and the place of a changed speaker name, and the page color of the theme
CHANGED_NAME = """() => {
    const body = document.querySelector('.text-version-body');
    const [gone, added] = ['del', 'ins'].map((tag) => body.querySelector(`.speaker-tablet ${tag}`));
    const text = body.querySelector('.speaker-text del');
    const color = (el) => getComputedStyle(el).backgroundColor;
    const probe = body.appendChild(document.createElement('i'));
    probe.style.background = 'var(--ph-page)';
    const page = color(probe);
    probe.remove();
    return { body: color(body), page, gone: color(gone), text: color(text), pieces: added.getClientRects().length };
}"""


def test_a_changed_speaker_name_in_every_theme(opened):
    app, other = opened
    page = app.page
    other.transcript(lambda s: (s[1].update(sentence="Something else."), s[3].update(speaker="Anna")))
    try:
        for theme, dark in ((theme, dark) for theme in THEMES for dark in (False, True)):
            app.set_prefs(ui_theme=theme, dark_mode=dark)
            app.open()
            _click_line(app, "transcript")
            page.locator(f"{CHANGES} .speaker-tablet ins").wait_for(state="visible")
            seen = page.evaluate(CHANGED_NAME)
            assert seen["body"] == seen["page"], f"{theme}, dark {dark}: not the page color of the theme"
            assert seen["gone"] == seen["text"], f"{theme}, dark {dark}: an old name looks unlike other removed text"
            assert seen["pieces"] == 1, f"{theme}, dark {dark}: the new name is broken into pieces"
    finally:
        app.set_prefs(ui_theme="default", dark_mode=False)


def test_an_edit_on_the_page_shows_the_line_at_once(opened):
    app, _ = opened
    _edit_first_segment(app, "My sentence.")
    app.page.locator('[data-asr-action="save-close"]').click()
    app.page.locator(EDITOR_TEXT).first.wait_for(state="detached")
    _click_line(app, "transcript")
    assert "My sentence." in app.page.locator(f"{CHANGES} ins").first.text_content()


def test_undo_does_not_disturb_an_editor_that_was_opened_meanwhile(opened):
    app, other = opened
    page = app.page
    other.summary("Second text.")
    page.locator('[data-history="summary"]').click()
    page.locator(ROWS).nth(1).click()
    page.locator("[data-text-version-restore]").click()
    page.locator(TOAST_ACTION).wait_for(state="visible")
    page.locator(f'[title="{en("buttons.editSummary")}"]:visible').first.click()
    editor = page.locator("#rightMainColumn .CodeMirror")
    editor.click()
    page.keyboard.type("Mine. ")
    page.locator(TOAST_ACTION).click()
    page.locator("#toastContainer").get_by_text(en("textHistory.undoneToast")).wait_for(state="visible")
    assert "Mine." in editor.inner_text()
    page.get_by_role("button", name=en("buttons.save"), exact=True).click()
    _answer(app, "alternate")
    page.locator("#rightMainColumn").get_by_text("Second text.").wait_for(state="visible")
    app.problems.reset()


def test_a_history_that_loads_slowly(opened):
    app, _ = opened
    page = app.page
    waiting = []
    page.route("**/text_versions/*", lambda route: waiting.append(route))
    page.locator('[data-history="summary"]').click()
    page.locator(f"{HISTORY} .spinner").wait_for(state="visible")
    # Closed while it loads, it does not come back
    page.keyboard.press("Escape")
    page.locator(HISTORY).wait_for(state="detached")
    for route in waiting:
        route.continue_()
    page.wait_for_timeout(600)
    assert page.locator(HISTORY).count() == 0


def test_without_the_setting_there_is_no_history(browser):
    app = App(browser)
    app.open()
    assert app.page.locator("[data-history]").count() == 0
    assert app.page.locator(LINE).count() == 0
    app.check("no history")
    app.close()
