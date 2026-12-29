/** How a version of a transcript or summary is named and shown. */

/** Who wrote it: "you", a name, the name of an API token, "API", or somebody the viewer may not know by name. */
export function writerName(actor, t) {
    if (actor.kind === 'api_token' || actor.kind === 'sso_token') {
        return actor.token || (actor.name && !actor.is_you ? `${actor.name} (API)` : 'API');
    }
    if (actor.is_you) return t('textHistory.you');
    return actor.name || t('textHistory.somebody');
}

const WRITTEN = { edited: 'editedBy', autosaved: 'editedBy', restored: 'restoredBy', unsaved: 'unsavedBy' };

export function versionTitle(version, field, t) {
    if (version.origin === 'original') return t('textHistory.original');
    if (version.origin === 'generated') {
        return t(field === 'summary' ? 'textHistory.generatedSummary' : 'textHistory.generatedTranscript');
    }
    return t(`textHistory.${WRITTEN[version.origin] || 'editedBy'}`, { name: writerName(version.actor, t) });
}

export function versionIcon(version, field) {
    if (version.origin === 'original') return 'fa-clock';
    if (version.origin === 'generated') return field === 'summary' ? 'fa-wand-magic-sparkles' : 'fa-rotate';
    if (version.origin === 'restored') return 'fa-clock-rotate-left';
    if (version.origin === 'unsaved') return 'fa-pen-to-square';
    return version.actor.kind === 'session' ? 'fa-pen' : 'fa-robot';
}

/** "13 speaker names changed" of a version; '' without one. */
export function speakerChanges(changes, t) {
    if (!changes || !changes.speakers) return '';
    return changes.speakers === 1 ? t('textHistory.oneSpeaker') : t('textHistory.speakerCount', { count: changes.speakers });
}

/** The segments of a stored transcript as unchanged lines, or null for a text without segments. */
export function transcriptLines(content) {
    if (!content) return null;
    let segments;
    try { segments = JSON.parse(content); } catch (e) { return null; }
    if (!Array.isArray(segments)) return null;
    return segments.map((segment) => ({ speaker: segment.speaker || '', parts: [{ op: 'same', text: segment.sentence || '' }] }));
}

/**
 * The turns of a transcript, as its page shows them: [{ speaker, oldSpeaker,
 * lines } or { skipped }]. Consecutive lines of one speaker are one turn; a
 * line that got another speaker starts a turn of its own.
 */
export function speakerTurns(lines) {
    const turns = [];
    for (const line of lines) {
        const last = turns[turns.length - 1];
        const oldSpeaker = line.old_speaker || '';
        if (line.skipped) turns.push({ skipped: line.skipped });
        else if (last && !last.skipped && last.speaker === line.speaker && last.oldSpeaker === oldSpeaker) last.lines.push(line);
        else turns.push({ speaker: line.speaker, oldSpeaker, lines: [line] });
    }
    return turns;
}

const SPEAKER_COLORS = 16;

/** The color class of each speaker: that of the open transcript, else the next free one. */
export function turnColors(turns, known) {
    const colors = { ...known };
    for (const { speaker, oldSpeaker } of turns) {
        for (const name of [speaker, oldSpeaker]) {
            if (name && !colors[name]) colors[name] = `speaker-color-${(Object.keys(colors).length % SPEAKER_COLORS) + 1}`;
        }
    }
    return colors;
}

/** One message for the changes ({ field, origin, actor }) an open page takes over; '' when there is none to tell. */
export function updateMessage(changes, t) {
    // Without an origin the text was cleared, or holds an error the page shows itself
    const told = changes.filter((change) => change.origin);
    if (!told.length) return '';
    const transcript = told.find((change) => change.field === 'transcript');
    if (told.every((change) => change.origin === 'generated')) {
        return t(transcript ? 'textUpdates.transcribedAgain' : 'textUpdates.newSummary');
    }
    if (told.length === 1) {
        return t(transcript ? 'textUpdates.transcriptBy' : 'textUpdates.summaryBy', { name: writerName(told[0].actor, t) });
    }
    const names = new Set(told.map((change) => (change.origin === 'generated' ? null : writerName(change.actor, t))));
    return names.size === 1 ? t('textUpdates.bothBy', { name: [...names][0] }) : t('textUpdates.both');
}
