/**
 * Transcription editing composable
 * Handles the plain text editor and saving of transcript, summary and notes.
 * The segment editor lives in asr-editor.js (opened from here through
 * utils.openAsrEditorModal).
 */

// Guarded: the module can run before i18n.js has loaded.
import { isTranscriptNotReadyStatus } from '../utils/recording-status.js';
import { giveUpEdits, keepUnsaved, reloadRecording, saveError, saveOrAsk } from '../utils/text-conflict.js';

const t = (key, params) => (window.i18n ? window.i18n.t(key, params) : key);

export function useTranscription(state, utils) {
    const {
        showTextEditorModal, selectedRecording,
        viewingTranslation,
        editingTranscriptionContent,
        recordings
    } = state;

    const { showToast, setGlobalError } = utils;

    // The transcription_version the text editor was opened on.
    let textEditorVersion;

    // =========================================
    // Text Editor Modal
    // =========================================

    const displayedTranscription = () => viewingTranslation.value
        ? selectedRecording.value?.transcription_translation
        : selectedRecording.value?.transcription;

    const openTranscriptionEditor = () => {
        if (!selectedRecording.value) return;
        // This run's transcription will replace the transcript: no edit now.
        if (isTranscriptNotReadyStatus(selectedRecording.value?.status)) {
            showToast(t('messages.transcriptNotReadyForEdit'), 'fa-info-circle', 5000, 'info');
            return;
        }
        const source = displayedTranscription();
        if (!source) return;

        // Check if transcription is JSON (ASR format)
        try {
            const parsed = JSON.parse(source);
            if (Array.isArray(parsed)) {
                utils.openAsrEditorModal();
            } else {
                openTextEditorModal();
            }
        } catch (e) {
            // Not JSON, use text editor
            openTextEditorModal();
        }
    };

    const openTextEditorModal = () => {
        if (!selectedRecording.value) return;
        const source = displayedTranscription();
        editingTranscriptionContent.value = source || '';
        textEditorVersion = selectedRecording.value.transcription_version;
        showTextEditorModal.value = true;
    };

    const closeTextEditorModal = () => {
        showTextEditorModal.value = false;
        editingTranscriptionContent.value = '';
    };

    /** Close the editor for a newer transcript. Resolves to false when the user keeps editing. */
    const leaveTextEditor = async () => {
        const content = editingTranscriptionContent.value;
        const edited = content !== (selectedRecording.value?.transcription || '');
        if (edited && !await giveUpEdits(selectedRecording.value, 'transcript', content,
            { t, fallbackMessage: t('errors.updateTranscriptionFailed') })) return false;
        closeTextEditorModal();
        return true;
    };

    const saveTranscription = async () => {
        if (!selectedRecording.value) return;
        // A failed save keeps the editor open, so the text is not lost.
        const recordingId = selectedRecording.value.id;
        const outcome = await saveTranscriptionContent(editingTranscriptionContent.value, textEditorVersion);
        if (outcome) closeTextEditorModal();
        if (outcome === 'load') await reloadRecording(state, recordingId);
    };

    // =========================================
    // Save Transcription Content
    // =========================================

    // Resolves to true when the transcript was saved, false when it was not
    // (the error is shown here). version is the transcription_version the edit
    // was made on. When a newer transcript is stored the user is asked
    // (saveOrAsk): 'load' means they want that one instead of their edits. An
    // autosave does not ask (ask: false); it resolves to 'paused'.
    const saveTranscriptionContent = async (content, version, { ask = true } = {}) => {
        if (!selectedRecording.value) return false;

        const save = async (base) => {
            const csrfToken = document.querySelector('meta[name="csrf-token"]')?.getAttribute('content');
            const payload = viewingTranslation.value
                ? { transcription_translation: content }
                : { transcription: content, ...(base != null ? { transcription_version: base } : {}), ...(ask ? {} : { autosave: true }) };
            const response = await fetch(`/recording/${selectedRecording.value.id}/update_transcription`, {
                method: 'POST',
                headers: {
                    'Content-Type': 'application/json',
                    'X-CSRFToken': csrfToken
                },
                body: JSON.stringify(payload)
            });

            const reply = await response.json();
            if (!response.ok) throw saveError(reply, t('errors.updateTranscriptionFailed'));
            return reply;
        };

        try {
            const { outcome, data } = await saveOrAsk(save, version, { t, ask });
            if (outcome === 'load') {
                await keepUnsaved(selectedRecording.value, 'transcript', content, t('errors.updateTranscriptionFailed'));
                return 'load';
            }
            if (outcome !== 'saved') return ask ? false : 'paused';

            // Update recording
            if (viewingTranslation.value) {
                selectedRecording.value.transcription_translation = content;
                const index = recordings.value.findIndex(r => r.id === selectedRecording.value.id);
                if (index !== -1) {
                    recordings.value[index].transcription_translation = content;
                }
            } else {
                selectedRecording.value.transcription = content;
                selectedRecording.value.transcription_version = data.recording?.transcription_version;
                selectedRecording.value.text_changed = data.recording?.text_changed;
                const index = recordings.value.findIndex(r => r.id === selectedRecording.value.id);
                if (index !== -1) {
                    recordings.value[index].transcription = content;
                    recordings.value[index].transcription_version = data.recording?.transcription_version;
                }
            }

            showToast(t('messages.transcriptionUpdated'), 'fa-check-circle');
            return true;
        } catch (error) {
            setGlobalError(t('errors.saveTranscriptionFailedDetail', { error: error.message }));
            return false;
        }
    };

    return {
        // Text editor
        openTranscriptionEditor,
        openTextEditorModal,
        closeTextEditorModal,
        leaveTextEditor,
        saveTranscription,

        // Save
        saveTranscriptionContent
    };
}
