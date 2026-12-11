// Program page: while a job is queued or running, poll the JSON API and keep
// the status cells current; reload the page when a job finishes, so the new
// explanation or translation shows. No framework, no build step.
'use strict';

(function () {
    const root = document.getElementById('program');
    if (!root || root.dataset.poll !== '1') {
        return;
    }
    const url = '/api/programs/' + encodeURIComponent(root.dataset.programId) + '/jobs';
    const note = document.getElementById('poll-note');
    const ACTIVE = ['queued', 'running'];
    const BASE_DELAY_MS = 3000;
    const MAX_DELAY_MS = 30000;
    let delay = BASE_DELAY_MS;

    function rowOf(id) {
        return root.querySelector('tr[data-job-id="' + String(Number(id)) + '"]');
    }

    function showNote(text) {
        if (note) {
            note.textContent = text;
            note.hidden = text === '';
        }
    }

    function update(jobs) {
        let finished = false;
        let active = false;
        for (const job of jobs) {
            const row = rowOf(job.id);
            if (!row) {
                continue;
            }
            const before = row.dataset.status;
            if (ACTIVE.includes(before) && !ACTIVE.includes(job.status)) {
                finished = true;
            }
            if (ACTIVE.includes(job.status)) {
                active = true;
            }
            row.dataset.status = job.status;
            const cell = row.querySelector('[data-field="status"]');
            if (cell) {
                cell.textContent = job.status;
                cell.className = 'status status-' + job.status;
            }
        }
        return { finished, active };
    }

    async function poll() {
        try {
            const response = await fetch(url, { headers: { Accept: 'application/json' } });
            if (!response.ok) {
                throw new Error('HTTP ' + response.status);
            }
            const state = update(await response.json());
            if (state.finished) {
                window.location.reload();
                return;
            }
            if (!state.active) {
                showNote('');
                return;
            }
            delay = BASE_DELAY_MS;
            showNote('');
        } catch (error) {
            delay = Math.min(delay * 2, MAX_DELAY_MS);
            showNote('Could not get the job status (' + error.message + '). Trying again in '
                + Math.round(delay / 1000) + ' s.');
        }
        window.setTimeout(poll, delay);
    }

    window.setTimeout(poll, delay);
}());
