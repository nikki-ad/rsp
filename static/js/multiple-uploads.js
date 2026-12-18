/*
 * Keep native file selections in separate, same-name multipart controls.
 * This works even when a mobile file provider only lets the user pick one
 * document. No DataTransfer/FileList mutation, no extra network requests.
 */
(() => {
    const selector = 'input[type="file"][data-multiple-uploads]';
    function enhance(primary) {
        if (primary.dataset.uploadEnhanced || !primary.form) return;
        primary.dataset.uploadEnhanced = '1';
        const initiallyRequired = primary.required;
        const form = primary.form;
        const panel = document.createElement('span');
        panel.className = 'rsp-multiple-uploads';
        panel.style.display = 'block';
        const rows = document.createElement('span');
        rows.style.display = 'block';
        const add = document.createElement('button');
        add.type = 'button';
        add.className = 'btn btn-ghost';
        add.textContent = 'افزودن فایل دیگر';
        const summary = document.createElement('span');
        summary.style.display = 'block';
        summary.setAttribute('role', 'status');
        summary.setAttribute('aria-live', 'polite');
        const clear = document.createElement('button');
        clear.type = 'button';
        clear.className = 'btn btn-ghost';
        clear.textContent = 'پاک‌کردن انتخاب اول';
        panel.append(rows, add, clear, summary);
        primary.insertAdjacentElement('afterend', panel);
        function inputs() {
            return [primary, ...rows.querySelectorAll('input[type="file"]')];
        }
        function refresh() {
            const files = inputs().flatMap(input => Array.from(input.files || []));
            primary.required = initiallyRequired && !files.length;
            clear.hidden = !primary.files.length;
            summary.textContent = files.length
                ? files.length.toLocaleString('fa-IR') + ' فایل آماده ارسال: ' + files.map(file => file.name).join('، ')
                : 'هنوز فایلی انتخاب نشده است.';
        }
        primary.addEventListener('change', refresh);
        clear.addEventListener('click', () => {
            primary.value = '';
            primary.dispatchEvent(new Event('change', {bubbles: true}));
        });
        add.addEventListener('click', () => {
            if (primary.disabled) return;
            const row = document.createElement('span');
            row.style.display = 'block';
            // Use a new element; never clone the selected FileList or its ID.
            const input = document.createElement('input');
            input.type = 'file';
            input.name = primary.name;
            input.multiple = true;
            input.accept = primary.accept;
            input.className = primary.className;
            input.setAttribute('aria-label', 'انتخاب فایل‌های دیگر');
            if (primary.hasAttribute('form')) input.setAttribute('form', primary.getAttribute('form'));
            const remove = document.createElement('button');
            remove.type = 'button';
            remove.className = 'btn btn-ghost';
            remove.textContent = 'حذف این انتخاب';
            remove.addEventListener('click', () => {
                row.remove();
                refresh();
            });
            input.addEventListener('change', refresh);
            row.append(input, remove);
            rows.appendChild(row);
            input.focus();
            // The new native input remains visible if opening the chooser is blocked.
            input.click();
            refresh();
        });
        form.addEventListener('reset', () => {
            rows.replaceChildren();
            // Reset is dispatched before the browser clears native inputs.
            setTimeout(refresh, 0);
        });
        refresh();
    }
    function init() {
        document.querySelectorAll(selector).forEach(enhance);
    }
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', init);
    } else {
        init();
    }
})();
