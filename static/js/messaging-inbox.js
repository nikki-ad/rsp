/* Refresh only the visible inbox/thread; never reload drafts or file inputs. */
(() => {
    const target = document.querySelector('[data-rsp-refresh]');
    if (!target) return;
    const scroller = document.getElementById('rsp-chat-scroll');
    if (scroller) scroller.scrollTop = scroller.scrollHeight;
    let pending = false;
    async function refresh() {
        if (document.hidden || pending || target.contains(document.activeElement) ||
            target.querySelector('details[open]')) return;
        pending = true;
        try {
            const url = new URL(location.href);
            url.searchParams.set('fragment', target.dataset.rspRefresh);
            if (target.dataset.revision) url.searchParams.set('revision', target.dataset.revision);
            const response = await fetch(url, {cache: 'no-store', credentials: 'same-origin'});
            if (response.status === 204 || !response.ok || response.redirected || document.hidden) return;
            const html = await response.text();
            const next = new DOMParser().parseFromString(html, 'text/html').getElementById(target.id);
            if (!next || target.contains(document.activeElement) ||
                target.querySelector('details[open]')) return;
            if (next.dataset.revision) target.dataset.revision = next.dataset.revision;
            if (next.innerHTML === target.innerHTML) return;
            const atBottom = !scroller || scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight < 70;
            const oldTop = scroller?.scrollTop;
            target.innerHTML = next.innerHTML;
            if (scroller) scroller.scrollTop = atBottom ? scroller.scrollHeight : oldTop;
        } catch (_) {
            // A temporary connection failure must not disturb the current chat.
        } finally {
            pending = false;
        }
    }
    window.setInterval(refresh, 20000);
    document.addEventListener('visibilitychange', () => { if (!document.hidden) refresh(); });
})();
