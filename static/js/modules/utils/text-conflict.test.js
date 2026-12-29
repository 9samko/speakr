import { afterEach, beforeEach, describe, expect, it } from 'vitest';

import { keepUnsaved, reloadRecording, saveError, saveOrAsk } from './text-conflict.js';
import { saveRecordingMetadata } from './metadata-save.js';

const t = (key) => key;
const ref = (value) => ({ value });
const changed = (current) => saveError({ error: 'Changed', code: 'transcript_changed', current_version: current });

let before;
beforeEach(() => { before = { window: globalThis.window, document: globalThis.document, fetch: globalThis.fetch }; });
afterEach(() => { Object.assign(globalThis, before); });

/** The dialog gives these answers in turn. */
function answers(...list) {
    const asked = [];
    globalThis.window = { confirmDialog: async (options) => { asked.push(options); return list.shift(); } };
    return asked;
}

describe('saveOrAsk', () => {
    it('saves without a question when nothing changed', async () => {
        const asked = answers();
        expect(await saveOrAsk(async (version) => version, 'v1', { t })).toEqual({ outcome: 'saved', data: 'v1' });
        expect(asked).toEqual([]);
    });

    it('stores nothing when the user goes on editing or loads the new text', async () => {
        const save = async () => { throw changed('v2'); };
        answers(false, 'alternate');
        expect(await saveOrAsk(save, 'v1', { t })).toEqual({ outcome: 'keep' });
        expect(await saveOrAsk(save, 'v1', { t })).toEqual({ outcome: 'load' });
    });

    it('asks again when the text changed while the user was deciding', async () => {
        const asked = answers(true, true);
        const sent = [];
        const save = async (version) => {
            sent.push(version);
            if (version === 'v1') throw changed('v2');
            if (version === 'v2') throw changed('v3');
            return 'done';
        };
        expect(await saveOrAsk(save, 'v1', { t })).toEqual({ outcome: 'saved', data: 'done' });
        expect(sent).toEqual(['v1', 'v2', 'v3']);
        expect(asked.length).toBe(2);
    });

    it('does not ask during an autosave', async () => {
        const asked = answers();
        expect(await saveOrAsk(async () => { throw changed('v2'); }, 'v1', { t, ask: false })).toEqual({ outcome: 'keep' });
        expect(asked).toEqual([]);
    });

    it('passes every other error on', async () => {
        await expect(saveOrAsk(async () => { throw saveError({}, 'No access'); }, 'v1', { t })).rejects.toThrow('No access');
    });
});

describe('reloadRecording', () => {
    it('replaces the open recording and keeps the fields of the list', async () => {
        globalThis.fetch = async () => ({ ok: true, json: async () => ({ id: 7, summary: 'New' }) });
        const recordings = ref([{ id: 7, summary: 'Old', listed: true }]);
        const selectedRecording = ref(recordings.value[0]);
        await reloadRecording({ recordings, selectedRecording }, 7);
        expect(recordings.value[0]).toEqual({ id: 7, summary: 'New', listed: true });
        expect(selectedRecording.value).toEqual({ id: 7, summary: 'New' });
    });

    it('does not touch another recording opened in the meantime', async () => {
        globalThis.fetch = async () => ({ ok: true, json: async () => ({ id: 7 }) });
        const selectedRecording = ref({ id: 8 });
        await reloadRecording({ recordings: ref([]), selectedRecording }, 7);
        expect(selectedRecording.value).toEqual({ id: 8 });
    });
});

describe('saveRecordingMetadata', () => {
    const recording = { id: 7, title: 'T', notes: 'N', summary: 'Old summary', meeting_date: null };
    const sent = async (...args) => {
        let body;
        globalThis.document = { querySelector: () => null };
        globalThis.fetch = async (url, options) => { body = JSON.parse(options.body); return { ok: true, json: async () => ({}) }; };
        await saveRecordingMetadata(recording, ...args);
        return body;
    };

    it('sends only what was edited: a note does not put an older summary back', async () => {
        expect(await sent(['notes'], 'Failed')).toEqual({ id: 7, notes: 'N' });
    });

    it('sends the version with a summary, also that of an empty one', async () => {
        expect(await sent(['summary'], 'Failed', { summaryVersion: '' }))
            .toEqual({ id: 7, summary: 'Old summary', summary_version: '' });
    });
});

describe('keepUnsaved', () => {
    const posts = [];
    const answer = (ok) => {
        posts.length = 0;
        globalThis.document = { querySelector: () => null };
        globalThis.fetch = async (url, options) => { posts.push([url, JSON.parse(options.body)]); return { ok, json: async () => ({ error: 'No' }) }; };
    };

    it('keeps edits in the history of the recording, when it has one', async () => {
        answer(true);
        await keepUnsaved({ id: 7 }, 'summary', 'Mine');
        expect(posts).toEqual([]);
        await keepUnsaved({ id: 7, text_history: true }, 'summary', 'Mine');
        expect(posts).toEqual([['/api/recordings/7/text_versions/summary', { content: 'Mine' }]]);
    });

    it('rejects when they were not kept, so that they stay in the editor', async () => {
        answer(false);
        await expect(keepUnsaved({ id: 7, text_history: true }, 'summary', 'Mine')).rejects.toThrow('No');
    });
});
