// Upload forms: each file input lies over its drop zone, so a click or a
// dropped file reaches the input itself. This script only marks the zone while
// a file is dragged over it and lists the chosen file names. No framework, no
// build step; without it the forms work the same.
'use strict';

(function () {
    for (const input of document.querySelectorAll('.drop-input')) {
        const zone = input.closest('.drop');
        const list = document.querySelector('[data-files-for="' + input.id + '"]');
        if (!zone) {
            continue;
        }
        const show = function () {
            if (!list) {
                return;
            }
            const names = Array.from(input.files || []).map(function (file) {
                return file.name;
            });
            list.textContent = names.length === 0 ? '' : 'Chosen: ' + names.join(', ');
            zone.classList.toggle('has-files', names.length > 0);
        };
        input.addEventListener('change', show);
        input.addEventListener('dragenter', function () {
            zone.classList.add('is-dragover');
        });
        for (const type of ['dragleave', 'drop']) {
            input.addEventListener(type, function () {
                zone.classList.remove('is-dragover');
            });
        }
        // After a refused upload the browser may keep the files it had chosen.
        show();
    }
}());
