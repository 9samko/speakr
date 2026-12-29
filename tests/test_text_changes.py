"""What differs between two versions of a transcript or summary (src/services/text_changes.py)."""

import json
import time

from src.services.text_changes import details, overview, words


def _transcript(*rows):
    return json.dumps([{"speaker": speaker, "sentence": sentence, "start_time": start, "end_time": end}
                       for speaker, sentence, start, end in rows])


def _marked(parts):
    marks = {"same": "{}", "removed": "[-{}-]", "added": "[+{}+]"}
    return "".join(marks[p["op"]].format(p["text"].strip()) + " " for p in parts).strip()


def test_words_of_a_line():
    assert _marked(words("We start in January.", "We start on 15 January.")) == "We start [-in-] [+on 15+] January."
    assert _marked(words("Same", "Same")) == "Same"
    assert _marked(words("", "New line")) == "[+New line+]"


def test_a_short_word_between_two_changes_is_part_of_them():
    assert _marked(words("Send red a blue now", "Send green a white now")) == "Send [-red a blue-] [+green a white+] now"


def test_a_very_long_line_is_replaced_as_a_whole():
    old, new = "a " * 3000, "b " * 3000
    assert [p["op"] for p in words(old, new)] == ["removed", "added"]


def test_only_the_changed_segments_of_a_transcript_are_shown():
    rows = [("Anna", f"Sentence {i}", i, i + 1) for i in range(9)]
    changed = [*rows]
    changed[4] = ("Anna", "Sentence four", 4, 5)
    shown = details(_transcript(*rows), _transcript(*changed))
    assert [s.get("skipped") for s in shown] == [3, None, None, None, 3]
    assert _marked(shown[2]["parts"]) == "Sentence [-4-] [+four+]"
    assert overview(_transcript(*rows), _transcript(*changed), by_line=True) == {"count": 1, "removed": "4", "added": "four"}


def test_a_new_speaker_is_a_change():
    old, new = _transcript(("Anna", "Hi", 0, 1)), _transcript(("Ben", "Hi", 0, 1))
    assert details(old, new) == [{"speaker": "Ben", "old_speaker": "Anna", "parts": [{"op": "same", "text": "Hi"}]}]
    assert overview(old, new, by_line=True) == {"count": 1, "removed": "Anna", "added": "Ben"}


def test_segments_are_paired_by_time():
    old = _transcript(("A", "one two", 0, 2), ("A", "noise", 2, 3), ("B", "three four", 3, 6))
    new = _transcript(("A", "one too", 0, 2), ("B", "tree four", 3.2, 6))
    assert [_marked(s["parts"]) for s in details(old, new)] == \
        ["one [-two-] [+too+]", "[-noise-]", "[-three-] [+tree+] four"]


def test_lines_of_a_summary_are_paired_by_their_words():
    old = "# Plan\n\nThe site starts in January.\nThe client sends the texts soon."
    new = "# Plan\n\nA new first point.\nThe site starts in March.\n\nThe client sends the texts on Friday."
    assert [_marked(s["parts"]) for s in details(old, new)] == [
        "Plan", "[+A new first point.+]", "The site starts in [-January.-] [+March.+]",
        "The client sends the texts [-soon.-] [+on Friday.+]"]
    assert overview(old, new, by_line=False) == {"count": 3, "removed": "", "added": "A new first point."}


def test_nothing_to_show_when_only_times_or_formatting_changed():
    old, new = _transcript(("A", "Hi", 0, 1)), _transcript(("A", "Hi", 0, 2))
    assert details(old, new) == [] == details("One\n- Two", "# One\n\n* **Two**\n")
    assert overview(old, new, by_line=True) == {"count": 0, "removed": "", "added": ""}


def test_an_excerpt_is_short():
    assert len(overview("", "word " * 100, by_line=False)["added"]) <= 90


def test_a_transcript_from_plain_text_to_segments():
    assert overview("Hello there", _transcript(("A", "Hello there", 0, 1)), by_line=True)["added"] == "A"
    assert overview("not json [", "[1, 2]", by_line=True)["count"] == 1


def test_a_long_transcript_of_repeated_lines_is_compared_quickly():
    old = [("A", "Hm.", i, i + 1) for i in range(1500)]
    new = [("A", "Hm." if i % 2 else "Yes.", i, i + 1) for i in range(1500)]
    started = time.monotonic()
    assert overview(_transcript(*old), _transcript(*new), by_line=True) == {"count": 750, "removed": "Hm.", "added": "Yes."}
    assert time.monotonic() - started < 2
