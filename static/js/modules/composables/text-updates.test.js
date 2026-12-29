import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { POLL_MS, SETTLE_MS, useTextUpdates } from './text-updates.js';

const t = (key, params) => (params ? `${key}(${params.name})` : key);
const actor = { kind: 'session', is_you: false, name: 'Olga', token: null };

let server, page, toasts, editor, listeners, updates, asked;

const ok = (body) => ({ ok: true, status: 200, json: async () => structuredClone(body) });
const elsewhere = (version, origin = 'edited') => {
    server.recording.summary_version = version;
    server.texts = { summary: { version, origin, actor } };
};
const poll = () => vi.advanceTimersByTimeAsync(POLL_MS + SETTLE_MS);

beforeEach(() => {
    vi.useFakeTimers();
    const recording = { id: 7, status: 'COMPLETED', live_updates: true, transcription_version: 't1', summary_version: 's1' };
    server = { recording: { ...recording }, texts: {}, status: 'COMPLETED' };
    asked = [];
    globalThis.fetch = vi.fn(async (url) => {
        asked.push(url);
        if (server.refuse) return { ok: false, status: server.refuse };
        return ok(url.endsWith('/status/texts') ? { status: server.status, texts: server.texts } : server.recording);
    });
    listeners = {};
    globalThis.document = { hidden: false, addEventListener: (name, fn) => { listeners[name] = fn; } };
    const watched = [];
    globalThis.Vue = {
        ref: (value) => ({ value }),
        computed: (get) => ({ get value() { return get(); } }),
        watch: (source, fn) => watched.push(fn),
    };
    page = { selectedRecording: { value: recording }, recordings: { value: [recording] } };
    toasts = [];
    editor = { field: 'summary', open: false, isOpen: () => editor.open, hold: vi.fn(), leave: vi.fn(async () => { editor.open = false; return true; }) };
    updates = useTextUpdates(page, { t, showToast: (message) => toasts.push(message) }, [editor]);
    updates.editorClosed = () => watched[1](false);
});

afterEach(() => {
    vi.useRealTimers();
    delete globalThis.Vue; delete globalThis.document; delete globalThis.fetch;
});

describe('a text changed elsewhere', () => {
    it('is loaded in place with one message', async () => {
        await poll();
        expect(toasts).toEqual([]);
        elsewhere('s2');
        await poll();
        expect(page.selectedRecording.value.summary_version).toBe('s2');
        await poll();
        expect(toasts).toEqual(['textUpdates.summaryBy(Olga)']);
    });

    it('is no news when this page saved it', async () => {
        elsewhere('s2');
        await vi.advanceTimersByTimeAsync(POLL_MS);
        page.selectedRecording.value.summary_version = 's2';
        await poll();
        expect(toasts).toEqual([]);
        expect(asked).not.toContain('/api/recordings/7');
    });

    it('waits for the end of the processing', async () => {
        elsewhere('s2', 'generated');
        server.status = 'SUMMARIZING';
        await poll();
        expect(toasts).toEqual([]);
        server.status = 'COMPLETED';
        await poll();
        expect(toasts).toEqual(['textUpdates.newSummary']);
    });

    it('is offered in the editor of that text, which stays as it is', async () => {
        editor.open = true;
        elsewhere('s2');
        await poll();
        expect(page.selectedRecording.value.summary_version).toBe('s1');
        expect(updates.textUpdateNotice('summary')).toBe('textUpdates.summaryBy(Olga)');
        expect(updates.textUpdateNotice('transcript')).toBe('');
        expect(editor.hold).toHaveBeenCalled();

        await updates.loadTextUpdate('summary');
        expect(editor.leave).toHaveBeenCalled();
        expect(page.selectedRecording.value.summary_version).toBe('s2');
        expect(updates.textUpdateNotice('summary')).toBe('');
        expect(toasts).toEqual([]);
    });

    it('is not loaded when the user keeps the edits', async () => {
        editor.open = true;
        editor.leave = async () => false;
        elsewhere('s2');
        await poll();
        await updates.loadTextUpdate('summary');
        expect(page.selectedRecording.value.summary_version).toBe('s1');
        expect(updates.textUpdateNotice('summary')).not.toBe('');
        // Saved anyway: the page has a version of its own now
        page.selectedRecording.value.summary_version = 's3';
        expect(updates.textUpdateNotice('summary')).toBe('');
    });

    it('waits without a message while something else is edited', async () => {
        editor.open = true;
        editor.field = null;
        elsewhere('s2');
        await poll();
        expect(page.selectedRecording.value.summary_version).toBe('s1');
        expect(updates.textUpdateNotice('summary')).toBe('');
        editor.open = false;
        updates.editorClosed();
        await vi.advanceTimersByTimeAsync(SETTLE_MS);
        expect(toasts).toEqual(['textUpdates.summaryBy(Olga)']);
    });
});

describe('asking the server', () => {
    it('stops in a hidden tab and goes on at once when it is shown', async () => {
        document.hidden = true;
        await poll();
        expect(asked).toEqual([]);
        document.hidden = false;
        await listeners.visibilitychange();
        expect(asked).toHaveLength(1);
    });

    it('stops when the setting was turned off', async () => {
        server.refuse = 404;
        await poll();
        await poll();
        expect(asked).toHaveLength(1);
    });

    it('loads once for a note from before the setting was last turned off', async () => {
        server.texts = { summary: { version: 'old', origin: 'edited', actor } };
        await poll();
        await poll();
        expect(asked.filter((url) => url === '/api/recordings/7')).toHaveLength(1);
        expect(toasts).toEqual([]);
    });
});
