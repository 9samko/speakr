/**
 * The history of a recording's transcript and summary: the line above a text
 * that names its last change, a list of versions, what one of them changed
 * and its text, and Restore. The server keeps the versions while the admin
 * setting enable_text_history is on (src/services/text_history.py) and then
 * marks the recording with text_history and text_changed.
 */
import { createApiClient } from '../utils/api.js';
import { canEditRecording } from '../utils/recording-rules.js';
import { reloadRecording } from '../utils/text-conflict.js';
import { speakerChanges, speakerTurns, transcriptLines, turnColors, versionIcon, versionTitle } from '../utils/text-version-view.js';

// Time to notice and use the Undo button
const UNDO_MS = 10000;
const SPINNER_AFTER_MS = 400;

/** utils.isEditingText, set by the app, tells whether an editor of the recording is open. */
export function useTextVersions(state, utils) {
    const { ref, reactive, computed, watch } = Vue;
    const { t, showToast } = utils;
    const { selectedRecording, csrfToken, speakerColorMap } = state;
    const api = createApiClient(csrfToken);

    // { recordingId, field, versions, version, content, changes, view, busy } or null (closed).
    // versions has the lists of both texts. view is 'changes' or 'text'; changes is null for the first version.
    const textHistory = ref(null);
    let opening = null;
    const canOpenTextHistory = computed(() => {
        const recording = selectedRecording.value;
        return !!(recording && recording.text_history && !recording.incognito && canEditRecording(recording));
    });
    // A transcript in the turns its page has, its changes or all of it; null for another text
    const textVersionTurns = computed(() => {
        const { field, content, changes, view } = textHistory.value || {};
        const lines = field === 'transcript' ? transcriptLines(content) : null;
        if (!lines) return null;
        const turns = speakerTurns(view === 'changes' ? changes : lines);
        const colors = turnColors(turns, speakerColorMap.value);
        return turns.map((turn) => ({ ...turn, color: colors[turn.speaker], oldColor: colors[turn.oldSpeaker] }));
    });
    const textVersionHtml = computed(() => (textHistory.value?.field === 'summary' && textHistory.value.content
        ? window.renderMarkdownSafe(textHistory.value.content) : ''));

    // Counts the minutes, so that "5 minutes ago" goes on
    const minutes = ref(0);
    setInterval(() => { minutes.value += 1; }, 60000);

    /** The line above a text, such as "Updated by Olga · 5 minutes ago"; '' for a text that was never changed. */
    const textChangeLine = (field) => {
        const change = canOpenTextHistory.value && selectedRecording.value.text_changed?.[field];
        if (!change) return '';
        void minutes.value;
        return `${versionTitle(change, field, t)} · ${window.i18n.formatRelativeTime(change.created_at)}`;
    };

    /** Send a request about the versions of a recording. Resolves to null when it failed; the error is shown here. */
    const send = async (recordingId, request, quiet = false) => {
        try {
            const response = await request(`/api/recordings/${recordingId}/text_versions`);
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || t('textHistory.failed'));
            return data;
        } catch (error) {
            if (!quiet) showToast(error.message, 'fa-exclamation-circle', 5000, 'error');
            return null;
        }
    };

    /** The same for the open dialog. Also resolves to null when the dialog was closed meanwhile. */
    const ask = async (request) => {
        const dialog = textHistory.value;
        dialog.busy = true;
        const data = await send(dialog.recordingId, request);
        dialog.busy = false;
        return textHistory.value === dialog ? data : null;
    };

    const closeTextHistory = () => {
        opening = null;
        textHistory.value = null;
    };

    const versionView = (version, { content, changes }) => ({ version, content, changes, view: changes ? 'changes' : 'text' });

    const showTextVersion = async (version) => {
        const data = await ask((url) => api.get(`${url}/${version.id}`));
        if (data) Object.assign(textHistory.value, versionView(version, data));
    };

    /**
     * field: 'transcript' or 'summary'. With lastChange it opens at what the stored text changed.
     * Both lists are loaded before the dialog is shown, so that it never changes its height under
     * the finger; only when that takes long, it is shown with a spinner.
     */
    const openTextHistory = async (field, { lastChange = false } = {}) => {
        if (!canOpenTextHistory.value) return;
        const recordingId = selectedRecording.value.id;
        const dialog = reactive({
            recordingId, field, versions: null, version: null, content: null, changes: null, view: 'text', busy: false,
        });
        opening = dialog;
        // Not after another recording or another history was opened
        const wanted = () => opening === dialog && selectedRecording.value?.id === recordingId;
        const slow = setTimeout(() => { if (wanted()) textHistory.value = dialog; }, SPINNER_AFTER_MS);
        const list = (name, quiet) => send(recordingId, (url) => api.get(`${url}/${name}`), quiet);
        const [transcript, summary] = await Promise.all([list('transcript'), list('summary', true)]);
        let shown = {};
        if (transcript && summary) {
            shown.versions = { transcript: transcript.versions, summary: summary.versions };
            const current = lastChange && shown.versions[field].find((version) => version.current);
            const data = current && await send(recordingId, (url) => api.get(`${url}/${current.id}`));
            if (data) Object.assign(shown, versionView(current, data));
        } else {
            shown = null;
            if (transcript) showToast(t('textHistory.failed'), 'fa-exclamation-circle', 5000, 'error');
        }
        clearTimeout(slow);
        if (!wanted()) return;
        opening = null;
        if (shown) textHistory.value = Object.assign(dialog, shown);
        else closeTextHistory();
    };
    const openLastTextChange = (field) => openTextHistory(field, { lastChange: true });

    const backToTextHistory = () => Object.assign(textHistory.value, { version: null, content: null, changes: null });

    /** Show the stored text, at once or as soon as no editor would lose what is typed in it. */
    const reload = async (recordingId) => {
        if (!utils.isEditingText?.()) {
            await reloadRecording(state, recordingId);
            return;
        }
        const stop = watch(() => utils.isEditingText(), (editing) => {
            if (editing) return;
            stop();
            reloadRecording(state, recordingId);
        });
    };

    const undoRestore = async (recordingId, { undo, stored_version }) => {
        const data = await send(recordingId, (url) => api.post(`${url}/${undo}/restore`, { stored_version }));
        if (!data) return;
        await reload(recordingId);
        showToast(t('textHistory.undoneToast'), 'fa-check-circle', 3000, 'success');
    };

    const restoreTextVersion = async () => {
        const { recordingId, version, busy } = textHistory.value;
        if (busy) return;
        const data = await ask((url) => api.post(`${url}/${version.id}/restore`));
        if (!data) return;
        closeTextHistory();
        await reload(recordingId);
        const text = t('textHistory.restoredToast');
        if (data.undo) {
            showToast({ text, actionLabel: t('asrEditor.undoAction') }, 'fa-check-circle', UNDO_MS, 'success',
                () => undoRestore(recordingId, data));
        } else {
            showToast(text, 'fa-check-circle', 3000, 'success');
        }
    };

    return {
        textHistory, canOpenTextHistory, textVersionTurns, textVersionHtml, textChangeLine,
        openTextHistory, openLastTextChange, closeTextHistory, showTextVersion, backToTextHistory, restoreTextVersion,
        textVersionTitle: (version) => versionTitle(version, textHistory.value?.field, t),
        textVersionIcon: (version) => versionIcon(version, textHistory.value?.field),
        textVersionSpeakerChanges: (version) => speakerChanges(version.changes, t),
    };
}
