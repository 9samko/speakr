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

/** How many changes a version made; '' for the first one and when only times or formatting changed. */
export function changeCount(changes, t) {
    if (!changes || !changes.count) return '';
    return changes.count === 1 ? t('textHistory.oneChange') : t('textHistory.changeCount', { count: changes.count });
}

/** The segments of a stored transcript, or null for a text without speakers. */
export function versionLines(content) {
    if (!content) return null;
    let segments;
    try { segments = JSON.parse(content); } catch (e) { return null; }
    if (!Array.isArray(segments)) return null;
    const lines = [];
    for (const segment of segments) {
        const speaker = segment.speaker || '';
        const last = lines[lines.length - 1];
        // Consecutive segments of one speaker read as one paragraph
        if (last && last.speaker === speaker) last.text += ` ${segment.sentence || ''}`;
        else lines.push({ speaker, text: segment.sentence || '' });
    }
    return lines;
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
