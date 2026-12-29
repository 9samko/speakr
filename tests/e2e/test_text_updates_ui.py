"""Browser test of a recording that follows changes made elsewhere.

The meeting recording is open in the page while its texts are changed through
the API. A reader gets the new text in place, without losing the scroll
position or the player; somebody who edits gets a message at the top of the
editor. The texts and the settings are put back at the end.

It runs only with SPEAKR_BROWSER_SMOKE=1 against a running Speakr at
SPEAKR_BASE_URL, the instance of the browser smoke test.
"""

import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

pytestmark = pytest.mark.skipif(os.environ.get("SPEAKR_BROWSER_SMOKE") != "1",
                                reason="browser test; set SPEAKR_BROWSER_SMOKE=1 with Speakr running")

from browser_app_support import MEETING_TITLE, App, playwright_api  # noqa: E402
from browser_checks import en  # noqa: E402
from test_text_history_ui import EDITOR_TEXT, PHONE, WIDE, Elsewhere, _edit_first_segment  # noqa: E402

TOAST = "#toastContainer .toast-message"
NOTICE = "[data-text-update]"
TEXT = "#leftMainColumn"


@pytest.fixture(scope="module")
def browser():
    with playwright_api.sync_playwright() as p:
        # A sign-in kept from an earlier file may have ended
        App.signed_in = None
        instance = p.chromium.launch()
        yield instance
        instance.close()


@pytest.fixture()
def opened(browser, request):
    app = App(browser, viewport=getattr(request, "param", WIDE))
    app.open()
    other = Elsewhere(app)
    before = app.record(MEETING_TITLE)
    for key in ("enable_live_updates", "enable_text_history"):
        other.setting("true", key)
    app.open()
    yield app, other
    other.post("/save", {"id": other.id, "summary": before["summary"]})
    other.post(f"/recording/{other.id}/update_transcription", {"transcription": before["transcription"]})
    for key in ("enable_live_updates", "enable_text_history"):
        other.setting("false", key)
    app.close()


def _look(app):
    """The user comes back to the tab: the page asks at once."""
    app.page.evaluate("() => document.dispatchEvent(new Event('visibilitychange'))")


def test_a_reader_gets_the_new_transcript_in_place(opened):
    app, other = opened
    page = app.page
    scroller = """() => [...document.querySelectorAll('#leftMainColumn *')]
        .filter((el) => el.scrollHeight > el.clientHeight + 100 && /auto|scroll/.test(getComputedStyle(el).overflowY))
        .sort((a, b) => b.scrollHeight - a.scrollHeight)[0]"""
    page.evaluate(f"() => {{ ({scroller})().scrollTop = 160; document.querySelector('audio').currentTime = 12; }}")
    other.transcript(lambda s: s[4].update(sentence="Changed elsewhere."))
    _look(app)
    page.locator(TEXT).get_by_text("Changed elsewhere.").first.wait_for(state="visible")
    message = en("textUpdates.transcriptBy").replace("{{name}}", en("textHistory.you"))
    page.locator(TOAST, has_text=message).wait_for(state="visible")
    app.shot("text-updated")
    assert page.locator(TOAST).count() == 1
    page.locator(f"{TOAST} .toast__action").click()
    changes = page.locator("[data-text-version-changes]")
    changes.get_by_text("Changed elsewhere.").wait_for(state="visible")
    # A message that fades out still has the focus, and takes the key
    page.locator(TOAST).wait_for(state="detached")
    page.keyboard.press("Escape")
    page.locator("[data-text-history]").wait_for(state="detached")
    assert abs(page.evaluate(f"() => ({scroller})().scrollTop") - 160) < 5
    assert page.evaluate("() => document.querySelector('audio').currentTime") == pytest.approx(12, abs=0.5)
    app.check("a new transcript", utilities=False)


def test_a_reader_gets_a_new_summary_by_itself(opened):
    app, other = opened
    other.summary("Changed elsewhere.")
    app.page.locator("#rightMainColumn").get_by_text("Changed elsewhere.").wait_for(state="visible", timeout=20000)


def test_an_own_save_is_no_news(opened):
    app, _ = opened
    _edit_first_segment(app, "My sentence.")
    app.page.locator('[data-asr-action="save-close"]').click()
    app.page.locator(EDITOR_TEXT).first.wait_for(state="detached")
    _look(app)
    app.page.wait_for_timeout(3000)
    assert en("textUpdates.transcriptBy").split("{{")[0] not in app.page.locator("#toastContainer").inner_text()


def test_an_open_editor_offers_the_new_transcript(opened):
    app, other = opened
    page = app.page
    _edit_first_segment(app, "My sentence.")
    other.transcript(lambda s: s[0].update(sentence="Changed elsewhere."))
    _look(app)
    notice = page.locator(NOTICE)
    notice.wait_for(state="visible")
    app.shot("text-update-editor")
    assert page.locator(EDITOR_TEXT).first.input_value() == "My sentence."
    # The message covers no button of the editor
    save = page.locator('[data-asr-action="save"]').bounding_box()
    box = notice.bounding_box()
    assert box["y"] + box["height"] < save["y"]

    notice.get_by_role("button").click()
    page.locator(EDITOR_TEXT).first.wait_for(state="detached")
    page.locator(TEXT).get_by_text("Changed elsewhere.").first.wait_for(state="visible")
    versions = page.request.get(page.url.split("/recordings/")[0] + f"/api/recordings/{other.id}/text_versions/transcript").json()
    assert versions["versions"][0]["origin"] == "unsaved"
    app.check("the new transcript from the editor", utilities=False)


@pytest.mark.parametrize("opened", [WIDE, PHONE], indirect=True, ids=["desktop", "phone"])
def test_the_summary_editor_offers_the_new_summary(opened, request):
    app, other = opened
    page = app.page
    if page.viewport_size["width"] < 768:
        page.get_by_text(en("summary.title"), exact=True).locator("visible=true").first.click()
    page.locator(f'[title="{en("buttons.editSummary")}"]:visible').first.click()
    page.locator(".CodeMirror:visible").click()
    page.keyboard.type("Mine. ")
    other.summary("Changed elsewhere.")
    _look(app)
    page.locator(NOTICE).wait_for(state="visible")
    app.shot(f"text-update-summary-{request.node.callspec.id}")
    page.locator(NOTICE).get_by_role("button").click()
    page.get_by_text("Changed elsewhere.").locator("visible=true").first.wait_for(state="visible")
    assert app.record(MEETING_TITLE)["summary"] == "Changed elsewhere."
