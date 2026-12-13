// Header pill: is Ollama up, with the model translations use? Asks
// GET /api/ollama after the page has loaded, so a slow or stopped Ollama never
// delays a page, and again every minute while the tab is visible. Without
// this script the pill stays hidden. No framework, no build step.
'use strict';

(function () {
    const pill = document.getElementById('ollama-status');
    const text = pill ? pill.querySelector('[data-field="text"]') : null;
    if (!pill || !text) {
        return;
    }
    const EVERY_MS = 60000;
    let timer = 0;

    function show(state, label, detail) {
        pill.dataset.state = state;
        text.textContent = label;
        pill.title = detail;
        pill.hidden = false;
    }

    async function check() {
        window.clearTimeout(timer);
        try {
            const response = await fetch('/api/ollama', { headers: { Accept: 'application/json' } });
            if (!response.ok) {
                throw new Error('HTTP ' + response.status);
            }
            const report = await response.json();
            if (report.state === 'connected') {
                show('connected', 'Ollama: connected (' + report.model + ')',
                    'Translations use ' + report.model + '. Pulled: ' + report.models.join(', '));
            } else if (report.state === 'model-missing') {
                show('warning', 'Ollama: ' + report.model + ' not pulled',
                    'Ollama is up, but translations would fail: run make pull-model. Pulled: '
                    + (report.models.length === 0 ? 'none' : report.models.join(', ')));
            } else {
                show('down', 'Ollama: unavailable', String(report.error || 'No answer from Ollama.')
                    + ' Jobs that need the model will fail until it is back (make up).');
            }
        } catch (error) {
            show('down', 'Ollama: unknown', 'Could not ask the app for the Ollama status (' + error.message + ').');
        }
        if (!document.hidden) {
            timer = window.setTimeout(check, EVERY_MS);
        }
    }

    document.addEventListener('visibilitychange', function () {
        if (!document.hidden) {
            check();
        }
    });
    check();
}());
