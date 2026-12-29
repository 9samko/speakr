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
    // The dialog that is being loaded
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

    const urlOf = (recordingId) => `/api/recordings/${recordingId}/text_versions`;

    const answer = async (request) => {
        const response = await request;
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || t('textHistory.failed'));
        return data;
    };

    /** Resolves to null when the work failed; the error is shown here. */
    const orToast = async (work) => {
        try {
            return await work;
        } catch (error) {
            showToast(error.message, 'fa-exclamation-circle', 5000, 'error');
            return null;
        }
    };

    /** A request of the open dialog. Also resolves to null when the dialog was closed meanwhile. */
    const ask = async (request) => {
        const dialog = textHistory.value;
        dialog.busy = true;
        const data = await orToast(answer(request));
        dialog.busy = false;
        return textHistory.value === dialog ? data : null;
    };

    const closeTextHistory = () => {
        opening = null;
        textHistory.value = null;
    };
    watch(() => selectedRecording.value?.id, closeTextHistory);

    const versionView = (version, { content, changes }) => ({ version, content, changes, view: changes ? 'changes' : 'text' });

    const showTextVersion = async (version) => {
        const data = await ask(api.get(`${urlOf(textHistory.value.recordingId)}/${version.id}`));
        if (data) Object.assign(textHistory.value, versionView(version, data));
    };

    /** The lists of both texts and, with lastChange, the current version of the field. */
    const loadHistory = async (recordingId, field, lastChange) => {
        const url = urlOf(recordingId);
        const [transcript, summary] = await Promise.all(
            ['transcript', 'summary'].map((name) => answer(api.get(`${url}/${name}`))));
        const versions = { transcript: transcript.versions, summary: summary.versions };
        const current = lastChange && versions[field].find((version) => version.current);
        if (!current) return { versions };
        return { versions, field, ...versionView(current, await answer(api.get(`${url}/${current.id}`))) };
    };

    /**
     * field: 'transcript' or 'summary'. With lastChange it opens at what the stored text changed.
     * The dialog is shown once it is loaded, so that its height does not change; with a spinner
     * only when that takes long.
     */
    const openTextHistory = async (field, { lastChange = false } = {}) => {
        if (!canOpenTextHistory.value) return;
        const recordingId = selectedRecording.value.id;
        const dialog = reactive({
            recordingId, field, versions: null, version: null, content: null, changes: null, view: 'text', busy: false,
        });
        opening = dialog;
        const slow = setTimeout(() => { if (opening === dialog) textHistory.value = dialog; }, SPINNER_AFTER_MS);
        const loaded = await orToast(loadHistory(recordingId, field, lastChange));
        clearTimeout(slow);
        // Closed, or opened again, in the meantime
        if (opening !== dialog) return;
        opening = null;
        textHistory.value = loaded && Object.assign(dialog, loaded);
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
        const data = await orToast(answer(api.post(`${urlOf(recordingId)}/${undo}/restore`, { stored_version })));
        if (!data) return;
        await reload(recordingId);
        showToast(t('textHistory.undoneToast'), 'fa-check-circle', 3000, 'success');
    };

    const restoreTextVersion = async () => {
        const { recordingId, version, busy } = textHistory.value;
        if (busy) return;
        const data = await ask(api.post(`${urlOf(recordingId)}/${version.id}/restore`));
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
