import { describe, expect, it } from 'vitest';

import { changeCount, updateMessage, versionIcon, versionLines, versionTitle, writerName } from './text-version-view.js';

const t = (key, params) => (params ? `${key}(${params.name})` : key);
const actor = (more = {}) => ({ kind: 'session', is_you: false, name: null, token: null, ...more });

describe('the writer of a version', () => {
    it('is you, a name, or somebody the viewer may not know', () => {
        expect(writerName(actor({ is_you: true, name: 'Olga' }), t)).toBe('textHistory.you');
        expect(writerName(actor({ name: 'Olga' }), t)).toBe('Olga');
        expect(writerName(actor(), t)).toBe('textHistory.somebody');
    });

    it('names an API token as far as the viewer may know it', () => {
        expect(writerName(actor({ kind: 'api_token', is_you: true, name: 'Olga', token: 'Claude' }), t)).toBe('Claude');
        expect(writerName(actor({ kind: 'api_token', name: 'Olga' }), t)).toBe('Olga (API)');
        expect(writerName(actor({ kind: 'sso_token' }), t)).toBe('API');
    });
});

describe('a version in the list', () => {
    it('names what Speakr made itself without a person', () => {
        const version = { origin: 'generated', actor: actor({ kind: 'system' }) };
        expect(versionTitle(version, 'transcript', t)).toBe('textHistory.generatedTranscript');
        expect(versionTitle(version, 'summary', t)).toBe('textHistory.generatedSummary');
        expect(versionIcon(version, 'summary')).toBe('fa-wand-magic-sparkles');
    });

    it('names the writer of the others', () => {
        const by = (origin) => versionTitle({ origin, actor: actor({ name: 'Olga' }) }, 'summary', t);
        expect(by('autosaved')).toBe('textHistory.editedBy(Olga)');
        expect(by('restored')).toBe('textHistory.restoredBy(Olga)');
        expect(by('unsaved')).toBe('textHistory.unsavedBy(Olga)');
        expect(by('original')).toBe('textHistory.original');
    });
});

describe('changeCount', () => {
    const count = (changes) => changeCount(changes, (key, params) => (params ? `${key}(${params.count})` : key));

    it('counts, and is empty when there is nothing to show', () => {
        expect(count({ count: 1 })).toBe('textHistory.oneChange');
        expect(count({ count: 3 })).toBe('textHistory.changeCount(3)');
        expect(count({ count: 0 })).toBe('');
        expect(count(null)).toBe('');
    });
});

describe('versionLines', () => {
    it('joins consecutive segments of one speaker', () => {
        const segments = [['A', 'One.'], ['A', 'Two.'], ['B', 'Three.']].map(([speaker, sentence]) => ({ speaker, sentence }));
        expect(versionLines(JSON.stringify(segments))).toEqual([{ speaker: 'A', text: 'One. Two.' }, { speaker: 'B', text: 'Three.' }]);
    });

    it('is null for a text without segments', () => {
        for (const text of [null, '', 'Plain text', '{"a":1}']) expect(versionLines(text)).toBeNull();
    });
});

describe('updateMessage', () => {
    const change = (field, origin, name) => ({ field, origin, actor: actor({ name }) });

    it('names who changed a text', () => {
        expect(updateMessage([change('transcript', 'edited', 'Olga')], t)).toBe('textUpdates.transcriptBy(Olga)');
        expect(updateMessage([change('summary', 'restored', 'Olga')], t)).toBe('textUpdates.summaryBy(Olga)');
    });

    it('tells what Speakr made itself without a name', () => {
        expect(updateMessage([change('summary', 'generated')], t)).toBe('textUpdates.newSummary');
        expect(updateMessage([change('summary', 'generated'), change('transcript', 'generated')], t)).toBe('textUpdates.transcribedAgain');
    });

    it('is one message for two texts', () => {
        const both = (first, second) => updateMessage([change('transcript', 'edited', first), change('summary', 'edited', second)], t);
        expect(both('Olga', 'Olga')).toBe('textUpdates.bothBy(Olga)');
        expect(both('Olga', 'Ben')).toBe('textUpdates.both');
        expect(updateMessage([change('transcript', 'edited', 'Olga'), change('summary', 'generated')], t)).toBe('textUpdates.both');
    });

    it('is empty for a cleared text or an error', () => {
        expect(updateMessage([change('summary', null)], t)).toBe('');
        expect(updateMessage([], t)).toBe('');
    });
});
