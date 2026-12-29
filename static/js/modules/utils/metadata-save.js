/**
 * Save details of a recording through the inline-edit / meeting-date
 * endpoint. Only the named `fields` are sent: the page may hold an older copy
 * of the others, and sending the summary along with a note would put the older
 * summary back. `summaryVersion` is the summary_version an edited summary was
 * made on. Returns the parsed response data; throws the server's message (or
 * the caller's translated failure message) when the request is refused.
 */
import { saveError } from './text-conflict.js';

export async function saveRecordingMetadata(recording, fields, failureMessage, { summaryVersion } = {}) {
    const payload = { id: recording.id };
    for (const field of fields) payload[field] = recording[field];
    if (fields.includes('summary') && summaryVersion != null) payload.summary_version = summaryVersion;

    const csrfTokenValue = document.querySelector('meta[name="csrf-token"]')?.getAttribute('content');
    const response = await fetch('/save', {
        method: 'POST',
        headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': csrfTokenValue
        },
        body: JSON.stringify(payload)
    });

    const data = await response.json();
    if (!response.ok) throw saveError(data, failureMessage);
    return data;
}
