"""What differs between two versions of a transcript or summary, for the
history (src/services/text_history.py).

A transcript is compared segment by segment and a summary line by line. A
replaced segment is paired with the one spoken at the same time and a replaced
line with the most similar one, and the words of a pair are compared.
"""

import json
import re
from collections import namedtuple
from difflib import SequenceMatcher

# block: what a line of a summary is in Markdown, 'h3', 'li' or 'p'
Line = namedtuple('Line', 'speaker text start end block', defaults=(None, None, None))

# Unchanged lines shown around a change
CONTEXT = 1
# Above these numbers of comparisons a text is replaced as a whole
_MAX_PAIRS, _MAX_WORDS = 10_000, 4_000_000
_SIMILAR = 0.4


def _number(value):
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _plain(line):
    """A line of Markdown as it reads on the page, without the marks of headings, lists and bold text."""
    mark = re.match(r'(#+|[-*+])\s+', line.strip())
    text = line.strip()[mark.end() if mark else 0:].replace('**', '').strip()
    return Line('', text, block='p' if not mark else 'h3' if mark[1].startswith('#') else 'li')


def lines(content):
    """The segments of a stored transcript, or the lines of any other text. Empty lines are left out."""
    try:
        segments = json.loads(content or '')
    except ValueError:
        segments = None
    if isinstance(segments, list) and all(isinstance(s, dict) for s in segments):
        found = [Line(str(s.get('speaker') or ''), str(s.get('sentence') or s.get('text') or '').strip(),
                      _number(s.get('start_time')), _number(s.get('end_time'))) for s in segments]
    else:
        found = [_plain(text) for text in (content or '').splitlines()]
    return [line for line in found if line.text]


def _similarity(old, new):
    a, b = set(old.text.lower().split()), set(new.text.lower().split())
    return len(a & b) / max(len(a), len(b))


def _belong(old, new):
    """Whether two lines are versions of each other."""
    if None in (old.start, old.end, new.start, new.end):
        return _similarity(old, new) >= _SIMILAR
    shorter = min(old.end - old.start, new.end - new.start)
    return min(old.end, new.end) - max(old.start, new.start) >= max(shorter, 0.01) / 2


def _pairs(old, new):
    """[(old line or None, new line or None)] of a replaced part, in reading order."""
    if len(old) == len(new) == 1:
        return [(old[0], new[0])]
    if len(old) * len(new) > _MAX_PAIRS and old[0].start is None:
        return [(line, None) for line in old] + [(None, line) for line in new]
    pairs, i = [], 0
    for line in new:
        # In time order only the next lines can belong together; a summary has no times
        last = len(old) if line.start is None else min(len(old), i + 50)
        match = next((k for k in range(i, last) if _belong(old[k], line)), None)
        if match is None:
            pairs.append((None, line))
            continue
        pairs += [(gone, None) for gone in old[i:match]] + [(old[match], line)]
        i = match + 1
    return pairs + [(gone, None) for gone in old[i:]]


def compare(old, new):
    """[(old line or None, new line or None)] of two texts. Unchanged lines are the same on both sides."""
    a, b = lines(old), lines(new)
    out = []
    # In a long text SequenceMatcher does not look for its most frequent lines, which would
    # take minutes; _pairs finds those of a transcript by their time
    matcher = SequenceMatcher(None, [line[:2] for line in a], [line[:2] for line in b])
    for op, i1, i2, j1, j2 in matcher.get_opcodes():
        if op == 'equal':
            out += [(line, line) for line in b[j1:j2]]
        elif op == 'replace':
            out += _pairs(a[i1:i2], b[j1:j2])
        else:
            out += [(line, None) for line in a[i1:i2]] + [(None, line) for line in b[j1:j2]]
    return out


def _is_changed(pair):
    old, new = pair
    return old is None or new is None or old[:2] != new[:2]


def words(old, new):
    """[{'op': 'same', 'removed' or 'added', 'text'}] that turns one line into the other."""
    if old == new:
        return [{'op': 'same', 'text': new}] if new else []
    a, b = re.findall(r'\S+\s*', old), re.findall(r'\S+\s*', new)
    parts = []

    def add(op, tokens):
        text = ''.join(tokens)
        if not text:
            return
        if parts and parts[-1]['op'] == op:
            parts[-1]['text'] += text
        else:
            parts.append({'op': op, 'text': text})

    if len(a) * len(b) > _MAX_WORDS:
        add('removed', a)
        add('added', b)
        return parts
    codes = SequenceMatcher(None, [t.strip() for t in a], [t.strip() for t in b]).get_opcodes()
    removed, added = [], []
    for index, (op, i1, i2, j1, j2) in enumerate(codes):
        # A short word that stayed between two changes reads better as part of them
        between = 0 < index < len(codes) - 1
        if op == 'equal' and not (between and len(''.join(b[j1:j2]).strip()) <= 3):
            add('removed', removed)
            add('added', added)
            removed, added = [], []
            add('same', b[j1:j2])
        else:
            removed += a[i1:i2]
            added += b[j1:j2]
    add('removed', removed)
    add('added', added)
    return parts


def _parts(pair):
    old, new = pair
    return words(old.text if old else '', new.text if new else '')


def overview(old, new):
    """{'added', 'removed', 'speakers'}: the words that came and went, and the lines that got another speaker."""
    count = {'added': 0, 'removed': 0, 'speakers': 0}
    for pair in compare(old, new):
        if not _is_changed(pair):
            continue
        before, after = pair
        count['speakers'] += bool(before and after and before.speaker != after.speaker)
        for part in _parts(pair):
            if part['op'] != 'same':
                count[part['op']] += len(part['text'].split())
    return count


def details(old, new):
    """The changed lines with their surroundings: [{'speaker', 'old_speaker', 'block', 'parts'} or {'skipped': lines}]."""
    pairs = compare(old, new)
    shown = set()
    for i, pair in enumerate(pairs):
        if _is_changed(pair):
            shown.update(range(i - CONTEXT, i + CONTEXT + 1))
    out = []
    for i, pair in enumerate(pairs) if shown else ():
        if i not in shown:
            if out and 'skipped' in out[-1]:
                out[-1]['skipped'] += 1
            else:
                out.append({'skipped': 1})
            continue
        before, after = pair
        line = after or before
        out.append({'speaker': line.speaker, 'block': line.block, 'parts': _parts(pair),
                    'old_speaker': before.speaker if before and before.speaker != line.speaker else None})
    return out
