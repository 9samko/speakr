/**
 * The history of a recording's transcript and summary: a list of versions,
 * the text of one of them, and Restore. The server keeps the versions while
 * the admin setting enable_text_history is on (src/services/text_history.py)
 * and then marks the recording with text_history.
 */
import { createApiClient } from '../utils/api.js';
import { canEditRecording } from '../utils/recording-rules.js';
import { reloadRecording } from '../utils/text-conflict.js';
import { versionIcon, versionLines, versionTitle } from '../utils/text-version-view.js';

export function useTextVersions(state, { t, showToast }) {
    const { ref, computed } = Vue;
    const { selectedRecording, csrfToken } = state;
    const api = createApiClient(csrfToken);

    // { recordingId, field, versions, version, content, busy } or null (closed)
    const textHistory = ref(null);
    const canOpenTextHistory = computed(() => {
        const recording = selectedRecording.value;
        return !!(recording && recording.text_history && !recording.incognito && canEditRecording(recording));
    });
    const textVersionLines = computed(() => versionLines(textHistory.value?.content));
    const textVersionHtml = computed(() => (textHistory.value?.field === 'summary' && textHistory.value.content
        ? window.renderMarkdownSafe(textHistory.value.content) : ''));

    /** Send a request for the open dialog. Resolves to null when it failed or the dialog was closed meanwhile. */
    const ask = async (request) => {
        const dialog = textHistory.value;
        dialog.busy = true;
        try {
            const response = await request(`/api/recordings/${dialog.recordingId}/text_versions`);
            const data = await response.json();
            if (!response.ok) throw new Error(data.error || t('textHistory.failed'));
            return textHistory.value === dialog ? data : null;
        } catch (error) {
            showToast(error.message, 'fa-exclamation-circle', 5000, 'error');
            return null;
        } finally {
            dialog.busy = false;
        }
    };

    const closeTextHistory = () => { textHistory.value = null; };

    /** field: 'transcript' or 'summary' */
    const openTextHistory = async (field) => {
        if (!canOpenTextHistory.value) return;
        textHistory.value = { recordingId: selectedRecording.value.id, field, versions: null, version: null, content: null, busy: false };
        const data = await ask((url) => api.get(`${url}/${field}`));
        if (data) textHistory.value.versions = data.versions;
        else if (textHistory.value?.versions === null) closeTextHistory();
    };

    const showTextVersion = async (version) => {
        const data = await ask((url) => api.get(`${url}/${version.id}`));
        if (data) Object.assign(textHistory.value, { version, content: data.content });
    };

    const backToTextHistory = () => Object.assign(textHistory.value, { version: null, content: null });

    const restoreTextVersion = async () => {
        const { recordingId, version, busy } = textHistory.value;
        if (busy) return;
        const data = await ask((url) => api.post(`${url}/${version.id}/restore`));
        if (!data) return;
        closeTextHistory();
        await reloadRecording(state, recordingId);
        showToast(t('textHistory.restoredToast'), 'fa-check-circle', 3000, 'success');
    };

    return {
        textHistory, canOpenTextHistory, textVersionLines, textVersionHtml,
        openTextHistory, closeTextHistory, showTextVersion, backToTextHistory, restoreTextVersion,
        textVersionTitle: (version) => versionTitle(version, textHistory.value?.field, t),
        textVersionIcon: (version) => versionIcon(version, textHistory.value?.field),
    };
}
