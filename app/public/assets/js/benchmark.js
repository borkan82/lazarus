// Benchmark page: draws the score chart (grouped horizontal bars, one group per
// model, one bar per mode) from GET /api/benchmarks/{id}, and shows a tooltip
// on its bars and on the heatmap cells. The table under the chart has the same
// numbers, so nothing depends on this script. No framework, no build step.
'use strict';

(function () {
    const root = document.getElementById('benchmark');
    const figure = document.getElementById('score-chart');
    const tip = document.getElementById('chart-tip');
    if (!root || !figure || !tip) {
        return;
    }
    const SVG = 'http://www.w3.org/2000/svg';
    // Categorical slots in fixed order, one per mode in the benchmark's own order.
    const SERIES = ['var(--series-1)', 'var(--series-2)', 'var(--series-3)'];
    const BAR = 16;          // bar thickness
    const BAR_GAP = 2;       // surface gap between the bars of one model
    const GROUP_GAP = 14;    // between models
    const LABEL_W = 170;     // model names
    const VALUE_W = 44;      // room for the value at the bar end
    const AXIS_H = 22;
    const TICKS = [0, 25, 50, 75, 100];

    function el(name, attrs, text) {
        const node = document.createElementNS(SVG, name);
        for (const [key, value] of Object.entries(attrs)) {
            node.setAttribute(key, String(value));
        }
        if (text !== undefined) {
            node.textContent = text;
        }
        return node;
    }

    // A bar anchored at the baseline, with 4px rounded corners at its data end only.
    function barPath(x0, y, width, height) {
        const r = Math.min(4, width / 2, height / 2);
        if (width <= 0) {
            return '';
        }
        return 'M' + x0 + ',' + y
            + 'H' + (x0 + width - r)
            + 'A' + r + ',' + r + ' 0 0 1 ' + (x0 + width) + ',' + (y + r)
            + 'V' + (y + height - r)
            + 'A' + r + ',' + r + ' 0 0 1 ' + (x0 + width - r) + ',' + (y + height)
            + 'H' + x0 + 'Z';
    }

    function perRun(group) {
        return group.per_run.map(function (r) {
            return r.passed + '/' + r.done + (r.done < group.pairs_per_run ? ' (unfinished)' : '');
        }).join(' · ');
    }

    function draw(report) {
        const modes = report.run.modes;
        const models = [];
        for (const group of report.groups) {
            if (!models.includes(group.model)) {
                models.push(group.model);
            }
        }
        figure.replaceChildren();
        if (models.length === 0) {
            return;
        }

        const legend = document.createElement('ul');
        legend.className = 'legend';
        modes.forEach(function (mode, i) {
            const item = document.createElement('li');
            const swatch = document.createElement('span');
            swatch.className = 'swatch';
            swatch.style.background = SERIES[i % SERIES.length];
            item.append(swatch, mode);
            legend.append(item);
        });
        figure.append(legend);

        const width = Math.max(420, Math.min(figure.clientWidth || 720, 900));
        const plotW = width - LABEL_W - VALUE_W;
        const groupH = modes.length * BAR + (modes.length - 1) * BAR_GAP;
        const height = AXIS_H + models.length * groupH + (models.length - 1) * GROUP_GAP + 4;
        const x = function (score) {
            return LABEL_W + (plotW * Math.max(0, Math.min(100, score))) / 100;
        };
        const svg = el('svg', {
            viewBox: '0 0 ' + width + ' ' + height,
            width: width,
            height: height,
            role: 'img',
            'aria-label': 'Mean score per model and mode, 0 to 100; the table below has the numbers',
        });

        for (const tick of TICKS) {
            svg.append(el('line', {
                x1: x(tick), x2: x(tick), y1: AXIS_H - 4, y2: height,
                class: tick === 0 ? 'axis-base' : 'axis-grid',
            }));
            svg.append(el('text', { x: x(tick), y: AXIS_H - 8, class: 'axis-tick', 'text-anchor': 'middle' }, String(tick)));
        }

        models.forEach(function (model, m) {
            const top = AXIS_H + m * (groupH + GROUP_GAP);
            svg.append(el('text', {
                x: LABEL_W - 10, y: top + groupH / 2, class: 'axis-label', 'text-anchor': 'end', 'dominant-baseline': 'middle',
            }, model));
            modes.forEach(function (mode, i) {
                const group = report.groups.find(function (g) {
                    return g.model === model && g.mode === mode;
                });
                const y = top + i * (BAR + BAR_GAP);
                if (!group) {
                    svg.append(el('text', { x: x(0) + 6, y: y + BAR / 2, class: 'bar-value muted-ink', 'dominant-baseline': 'middle' }, 'not run'));
                    return;
                }
                const score = Number(group.mean_score);
                svg.append(el('path', { d: barPath(x(0), y, x(score) - x(0), BAR), fill: SERIES[i % SERIES.length] }));
                svg.append(el('text', { x: x(score) + 6, y: y + BAR / 2, class: 'bar-value', 'dominant-baseline': 'middle' }, group.mean_score));
                // The hit target is the whole row band, bigger than the bar.
                const hit = el('rect', {
                    x: LABEL_W, y: y - BAR_GAP / 2, width: plotW + VALUE_W, height: BAR + BAR_GAP,
                    class: 'hit', tabindex: 0,
                    'aria-label': model + ', ' + mode + ': score ' + group.mean_score,
                });
                hit.dataset.tip = model + ' · ' + mode + '\nscore ' + group.mean_score
                    + ', passed ' + group.passed + ' of ' + group.cells
                    + '\nper run: ' + perRun(group);
                svg.append(hit);
            });
        });
        figure.append(svg);
    }

    function show(target, clientX, clientY) {
        const text = target.dataset.tip;
        if (!text) {
            return;
        }
        tip.textContent = text;
        tip.hidden = false;
        const box = tip.getBoundingClientRect();
        let left = clientX + 14;
        let top = clientY + 14;
        if (left + box.width > window.innerWidth - 8) {
            left = clientX - box.width - 14;
        }
        if (top + box.height > window.innerHeight - 8) {
            top = clientY - box.height - 14;
        }
        tip.style.left = Math.max(8, left) + 'px';
        tip.style.top = Math.max(8, top) + 'px';
    }

    function hide() {
        tip.hidden = true;
    }

    root.addEventListener('mousemove', function (event) {
        const target = event.target instanceof Element ? event.target.closest('[data-tip]') : null;
        if (target) {
            show(target, event.clientX, event.clientY);
        } else {
            hide();
        }
    });
    root.addEventListener('mouseleave', hide);
    root.addEventListener('focusin', function (event) {
        const target = event.target instanceof Element ? event.target.closest('[data-tip]') : null;
        if (target) {
            const box = target.getBoundingClientRect();
            show(target, box.left + box.width / 2, box.top + box.height / 2);
        }
    });
    root.addEventListener('focusout', hide);

    let report = null;
    let resizeTimer = 0;
    window.addEventListener('resize', function () {
        window.clearTimeout(resizeTimer);
        resizeTimer = window.setTimeout(function () {
            if (report) {
                draw(report);
            }
        }, 150);
    });

    const url = '/api/benchmarks/' + encodeURIComponent(root.dataset.benchmarkId);
    fetch(url, { headers: { Accept: 'application/json' } })
        .then(function (response) {
            if (!response.ok) {
                throw new Error('HTTP ' + response.status);
            }
            return response.json();
        })
        .then(function (data) {
            report = data;
            draw(report);
        })
        .catch(function (error) {
            const note = document.createElement('p');
            note.className = 'muted';
            note.textContent = 'The chart could not be loaded (' + error.message + '); the table below has the numbers.';
            figure.replaceChildren(note);
        });
})();
