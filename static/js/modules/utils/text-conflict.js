/**
 * A save of the transcript or the summary that meets a newer text: the server
 * answers 409 (src/services/text_edit_conflicts.py) and stores nothing. The
 * user then decides; the edits stay in the editor until they do.
 */

import { confirmDialog } from './dialogs.js';

const CHANGED = ['transcript_changed', 'summary_changed'];

/** The Error of a refused save, with the code and the current version. */
export function saveError(data, fallbackMessage) {
    const error = new Error((data && data.error) || fallbackMessage);
    error.code = data && data.code;
    error.currentVersion = data && data.current_version;
    return error;
}

export const isTextChanged = (error) => !!error && CHANGED.includes(error.code);

/**
 * Run `save(version)`, which rejects with a saveError when it is refused.
 * Resolves to { outcome, data }:
 *   saved   stored; data is what save resolved to
 *   keep    not stored, the user goes on editing
 *   load    not stored, the user wants the new text instead of the edits
 * Saving anyway sends the version the user was asked about, so a text that
 * changed again in the meantime is asked about again. Any other error is
 * thrown. With `ask: false` (autosave) a conflict is 'keep' without a question.
 */
export async function saveOrAsk(save, version, { t, ask = true }) {
    let base = version;
    for (;;) {
        try {
            return { outcome: 'saved', data: await save(base) };
        } catch (error) {
            if (!isTextChanged(error)) throw error;
            if (!ask) return { outcome: 'keep' };
            const answer = await confirmDialog({
                title: t('textConflict.title'),
                message: error.message,
                warning: t('textConflict.saveAnywayWarning'),
                cancelLabel: t('textConflict.keepEditing'),
                alternateLabel: t('textConflict.loadNew'),
                confirmLabel: t('textConflict.saveAnyway'),
                danger: true,
                focusCancel: true,
            });
            if (answer === 'alternate') return { outcome: 'load' };
            if (!answer) return { outcome: 'keep' };
            base = error.currentVersion;
        }
    }
}

/**
 * Keep edits that are given up for a newer text in the history of the
 * recording, when it has one. Rejects when they could not be kept, so that
 * the caller leaves them in the editor. field: 'transcript' or 'summary'.
 */
export async function keepUnsaved(recording, field, content, fallbackMessage) {
    if (!recording || !recording.text_history || !content) return;
    const csrfToken = document.querySelector('meta[name="csrf-token"]')?.getAttribute('content');
    const response = await fetch(`/api/recordings/${recording.id}/text_versions/${field}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken },
        body: JSON.stringify({ content }),
    });
    if (!response.ok) throw saveError(await response.json(), fallbackMessage);
}

/**
 * Whether unsaved edits may go for a newer text: they are kept in the history
 * of the recording, or without one the user agrees to discard them.
 */
export async function giveUpEdits(recording, field, content, { t, fallbackMessage }) {
    if (recording.text_history) {
        await keepUnsaved(recording, field, content, fallbackMessage);
        return true;
    }
    return !!(await confirmDialog({ message: t('asrEditor.discardConfirm'), confirmLabel: t('common.discard'), danger: true }));
}

/** Load the stored recording again and show it on the page. Resolves to it, or null. */
export async function reloadRecording({ recordings, selectedRecording }, recordingId) {
    const response = await fetch(`/api/recordings/${recordingId}`);
    if (!response.ok) return null;
    const full = await response.json();
    const index = recordings.value.findIndex((r) => r.id === recordingId);
    if (index !== -1) recordings.value[index] = { ...recordings.value[index], ...full };
    if (selectedRecording.value && selectedRecording.value.id === recordingId) selectedRecording.value = full;
    return full;
}
