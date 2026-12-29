/**
 * Shows a transcript or summary that was changed elsewhere. While the admin
 * setting enable_live_updates is on (recording.live_updates), the page asks
 * every few seconds for the version of each text and who stored it
 * (src/services/text_updates.py), only while it is visible.
 *
 * - The user reads: the recording is loaded again in place, with one toast
 *   that leads to what changed when the recording has a history.
 * - The user edits that text: nothing changes under their hands. A message at
 *   the top of the editor offers the new version, and autosave waits.
 * - The user edits something else: it is loaded when they are done.
 */
import { reloadRecording } from '../utils/text-conflict.js';
import { updateMessage } from '../utils/text-version-view.js';

export const POLL_MS = 10000;
// A save of this page can be stored before its answer has arrived here
export const SETTLE_MS = 2000;
const VERSION = { transcript: 'transcription_version', summary: 'summary_version' };

/**
 * editors: [{ field, isOpen, hold, leave }]. field is the text it edits, or
 * null; hold pauses its autosave; leave closes it, or resolves to false.
 */
export function useTextUpdates(state, { t, showToast, openLastTextChange }, editors) {
    const { ref, computed, watch } = Vue;
    const { selectedRecording } = state;

    // { recordingId, changes, shown: { field: the version on the page } }
    const waiting = ref(null);
    const anyEditorOpen = computed(() => editors.some((editor) => editor.isOpen()));
    // Changes that a reload did not show: noted before the setting was last turned off
    const outdated = new Set();
    let checking = false;

    const followed = () => {
        const recording = selectedRecording.value;
        return recording && recording.live_updates && !recording.incognito && recording.status === 'COMPLETED' ? recording : null;
    };

    /** The changes the page does not show yet, or null when there is nothing to compare. */
    const newChanges = async (recordingId) => {
        const response = await fetch(`/api/recordings/${recordingId}/status/texts`);
        const recording = followed();
        if (!recording || recording.id !== recordingId) return null;
        if (response.status === 403 || response.status === 404) recording.live_updates = false;
        if (!response.ok) return null;
        const data = await response.json();
        if (data.status !== 'COMPLETED') return null;
        return Object.entries(data.texts).map(([field, change]) => ({ field, ...change }))
            .filter((c) => c.version !== recording[VERSION[c.field]] && !outdated.has(`${recordingId}:${c.field}:${c.version}`));
    };

    const load = async (recordingId, changes) => {
        const before = { ...selectedRecording.value };
        const full = await reloadRecording(state, recordingId);
        if (!full) return;
        const shown = changes.filter((c) => full[VERSION[c.field]] !== before[VERSION[c.field]]);
        for (const c of changes) if (!shown.includes(c)) outdated.add(`${recordingId}:${c.field}:${c.version}`);
        const message = updateMessage(shown, t);
        if (!message || selectedRecording.value?.id !== recordingId) return;
        const change = shown.find((c) => full.text_changed?.[c.field]);
        if (change) {
            showToast({ text: message, actionLabel: t('textHistory.seeChanges') }, 'fa-info-circle', 8000, 'info', () => {
                if (selectedRecording.value?.id === recordingId) openLastTextChange(change.field);
            });
        } else {
            showToast(message, 'fa-info-circle', 5000, 'info');
        }
    };

    const checkTextUpdates = async () => {
        if (checking || document.hidden || !followed()) return;
        checking = true;
        try {
            const recordingId = followed().id;
            if (!(await newChanges(recordingId))?.length) return;
            await new Promise((done) => setTimeout(done, SETTLE_MS));
            const changes = followed()?.id === recordingId ? await newChanges(recordingId) : null;
            if (!changes?.length) return;
            if (!anyEditorOpen.value) {
                await load(recordingId, changes);
                return;
            }
            const recording = selectedRecording.value;
            const open = editors.filter((editor) => editor.isOpen() && changes.some((c) => c.field === editor.field));
            for (const editor of open) editor.hold?.();
            waiting.value = open.length ? {
                recordingId, changes,
                shown: Object.fromEntries(changes.map((c) => [c.field, recording[VERSION[c.field]]])),
            } : null;
        } catch (error) {
            // Offline or the server restarts: asked again at the next turn
            console.debug('Could not ask for text updates:', error);
        } finally {
            checking = false;
        }
    };

    /** The message for the editor of a field; '' once its text was saved or loaded. */
    const textUpdateNotice = (field) => {
        const recording = selectedRecording.value;
        const known = waiting.value;
        if (!known || !recording || known.recordingId !== recording.id
            || known.shown[field] === undefined || known.shown[field] !== recording[VERSION[field]]) return '';
        return updateMessage(known.changes.filter((c) => c.field === field), t) || t('textUpdates.changed');
    };

    const loadTextUpdate = async (field) => {
        const recordingId = selectedRecording.value.id;
        try {
            for (const editor of editors) {
                if (editor.field === field && editor.isOpen() && await editor.leave() === false) return;
            }
            waiting.value = null;
            await reloadRecording(state, recordingId);
        } catch (error) {
            showToast(error.message, 'fa-exclamation-circle', 5000, 'error');
        }
    };

    watch(() => selectedRecording.value?.id, () => { waiting.value = null; });
    // What was changed during an edit is loaded as soon as it ends
    watch(anyEditorOpen, (open) => { if (!open) checkTextUpdates(); });
    setInterval(checkTextUpdates, POLL_MS);
    document.addEventListener('visibilitychange', checkTextUpdates);

    return { textUpdateNotice, loadTextUpdate, checkTextUpdates, isEditingText: () => anyEditorOpen.value };
}
