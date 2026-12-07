/**
 * getNexiro — Universal PJAX / AJAX Router
 * Turns internal navigation links and forms into smooth, zero-reload
 * asynchronous server requests while preserving back/forward history,
 * active nav highlighting, hover-cart sync, and GTM virtual pageviews.
 */
(function () {
    'use strict';

    let activeAbort = null;

    function getMainEl() {
        return document.getElementById('main-content');
    }

    function setLoading(isLoading) {
        const loader = document.getElementById('pageLoader');
        if (loader) {
            loader.classList.toggle('is-ajax-loading', isLoading);
            loader.style.display = isLoading ? 'block' : '';
            loader.style.opacity = isLoading ? '1' : '';
        }
        document.body.classList.toggle('ajax-navigating', isLoading);
    }

    function closeOverlays() {
        const spotlight = document.getElementById('spotlightModal');
        if (spotlight && spotlight.classList.contains('active')) {
            spotlight.classList.remove('active');
            spotlight.setAttribute('aria-hidden', 'true');
            document.body.classList.remove('spotlight-open');
            document.body.style.overflow = '';
        }
        const navLinks = document.getElementById('navLinks');
        const navToggle = document.getElementById('navToggle');
        if (navLinks && navLinks.classList.contains('active')) {
            navLinks.classList.remove('active');
            if (navToggle) {
                navToggle.classList.remove('active');
                navToggle.setAttribute('aria-expanded', 'false');
            }
            document.body.classList.remove('menu-open');
        }
    }

    function updateActiveNavLinks(pathname) {
        const links = document.querySelectorAll('.navbar-links .nav-link');
        links.forEach((link) => {
            try {
                const linkPath = new URL(link.href, window.location.origin).pathname;
                const isHome = /^\/(en|fr|ar)\/?$/.test(linkPath);
                const active = isHome
                    ? pathname === linkPath
                    : pathname === linkPath || pathname.startsWith(linkPath);
                link.classList.toggle('active', active);
            } catch (e) {}
        });
    }

    function executeEmbeddedScripts(container) {
        if (!container) return;
        const scripts = Array.from(container.querySelectorAll('script'));
        scripts.forEach((oldScript) => {
            if (oldScript.type && oldScript.type.toLowerCase() === 'application/ld+json') {
                return;
            }
            const newScript = document.createElement('script');
            Array.from(oldScript.attributes).forEach((attr) => {
                newScript.setAttribute(attr.name, attr.value);
            });
            newScript.textContent = oldScript.textContent;
            oldScript.parentNode.replaceChild(newScript, oldScript);
        });
    }

    function syncHoverCartFromDoc(doc) {
        const newBody = doc.getElementById('hoverCartBody');
        const oldBody = document.getElementById('hoverCartBody');
        const newFooter = doc.getElementById('hoverCartFooter');
        const oldFooter = document.getElementById('hoverCartFooter');
        const newBadge = doc.getElementById('navCartCount');
        const oldBadge = document.getElementById('navCartCount');
        const newHeadCount = doc.getElementById('hoverCartHeaderCount');
        const oldHeadCount = document.getElementById('hoverCartHeaderCount');
        const newSub = doc.getElementById('hoverCartSubtotal');
        const oldSub = document.getElementById('hoverCartSubtotal');

        if (newBody && oldBody) oldBody.innerHTML = newBody.innerHTML;
        if (newFooter && oldFooter) {
            oldFooter.style.display = newFooter.style.display;
        }
        if (newBadge && oldBadge) {
            oldBadge.textContent = newBadge.textContent;
            oldBadge.style.display = newBadge.style.display;
        }
        if (newHeadCount && oldHeadCount) oldHeadCount.textContent = newHeadCount.textContent;
        if (newSub && oldSub) oldSub.textContent = newSub.textContent;
    }

    function applyHtmlDocument(html, finalUrl, { push = true, scrollTop = true } = {}) {
        const parser = new DOMParser();
        const doc = parser.parseFromString(html, 'text/html');
        const nextMain = doc.getElementById('main-content');
        const currMain = getMainEl();

        if (!nextMain || !currMain) {
            window.location.href = finalUrl;
            return false;
        }

        currMain.innerHTML = nextMain.innerHTML;

        const nextExtra = doc.getElementById('pjaxExtraScripts');
        const currExtra = document.getElementById('pjaxExtraScripts');
        if (nextExtra && currExtra) {
            currExtra.innerHTML = nextExtra.innerHTML;
            executeEmbeddedScripts(currExtra);
        }

        const nextTitle = doc.querySelector('title');
        if (nextTitle) document.title = nextTitle.textContent;

        const parsedUrl = new URL(finalUrl, window.location.origin);
        if (push && (parsedUrl.pathname + parsedUrl.search) !== (window.location.pathname + window.location.search)) {
            window.history.pushState({ pjaxUrl: parsedUrl.href }, '', parsedUrl.href);
        }

        updateActiveNavLinks(parsedUrl.pathname);
        syncHoverCartFromDoc(doc);
        executeEmbeddedScripts(currMain);

        if (typeof window.getNexiroInitPage === 'function') {
            window.getNexiroInitPage();
        }
        // Trigger DOMContentLoaded listeners inside newly injected page scripts
        document.dispatchEvent(new Event('nexiro:page-loaded'));

        if (scrollTop) {
            if (parsedUrl.hash) {
                const target = document.querySelector(parsedUrl.hash);
                if (target) {
                    target.scrollIntoView({ behavior: 'smooth', block: 'start' });
                } else {
                    window.scrollTo({ top: 0, behavior: 'smooth' });
                }
            } else {
                window.scrollTo({ top: 0, behavior: 'smooth' });
            }
        }

        window.dataLayer = window.dataLayer || [];
        window.dataLayer.push({
            event: 'virtual_pageview',
            page_path: parsedUrl.pathname + parsedUrl.search,
            page_title: document.title,
        });
        return true;
    }

    async function pjaxNavigate(url, opts = {}) {
        const { push = true, scrollTop = true, method = 'GET', body = null } = opts;
        if (activeAbort) {
            try { activeAbort.abort(); } catch (e) {}
        }
        activeAbort = new AbortController();
        setLoading(true);
        closeOverlays();

        try {
            const fetchOpts = {
                method,
                headers: {
                    'X-Requested-With': 'XMLHttpRequest',
                    'X-Nexiro-PJAX': '1',
                },
                credentials: 'same-origin',
                signal: activeAbort.signal,
            };
            if (body) fetchOpts.body = body;

            const resp = await fetch(url, fetchOpts);
            // If redirected to external gateway (e.g. PayPal), leave SPA cleanly
            const finalOrigin = new URL(resp.url, window.location.origin).origin;
            if (finalOrigin !== window.location.origin) {
                window.location.href = resp.url;
                return;
            }
            const ct = (resp.headers.get('Content-Type') || '').toLowerCase();
            if (!ct.includes('text/html')) {
                window.location.href = resp.url;
                return;
            }
            const html = await resp.text();
            applyHtmlDocument(html, resp.url, { push, scrollTop });
        } catch (err) {
            if (err && err.name === 'AbortError') return;
            window.location.href = url;
        } finally {
            setLoading(false);
            activeAbort = null;
        }
    }

    window.pjaxNavigate = pjaxNavigate;

    function shouldInterceptLink(anchor) {
        if (!anchor || !anchor.href) return false;
        if (anchor.hasAttribute('download') || anchor.hasAttribute('data-no-ajax')) return false;
        if (anchor.target && anchor.target !== '_self') return false;
        if (anchor.closest('.flag-switcher')) return false; // Language switch toggles LTR/RTL stylesheet

        const rawHref = anchor.getAttribute('href') || '';
        if (!rawHref || rawHref.startsWith('#') || rawHref.startsWith('mailto:') || rawHref.startsWith('tel:') || rawHref.startsWith('javascript:')) {
            return false;
        }

        let targetUrl;
        try {
            targetUrl = new URL(anchor.href, window.location.origin);
        } catch (e) {
            return false;
        }
        if (targetUrl.origin !== window.location.origin) return false;
        if (/^\/(admin|i18n|media|static)\//.test(targetUrl.pathname)) return false;
        if (targetUrl.pathname.indexOf('/store/payment/paypal/return') !== -1) return false;
        return true;
    }

    document.addEventListener('click', (e) => {
        if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
        const anchor = e.target.closest('a[href]');
        if (!shouldInterceptLink(anchor)) return;

        const targetUrl = new URL(anchor.href, window.location.origin);
        // Same-page hash link -> smooth scroll without fetch
        if (targetUrl.pathname === window.location.pathname && targetUrl.search === window.location.search && targetUrl.hash) {
            return;
        }

        e.preventDefault();
        pjaxNavigate(targetUrl.href, { push: true, scrollTop: true });
    });

    function shouldInterceptForm(form, submitter) {
        if (!form || form.hasAttribute('data-no-ajax')) return false;
        if (form.classList.contains('newsletter-form-ajax') || form.classList.contains('js-ajax-cart-form')) {
            return false;
        }
        if ((form.enctype || '').toLowerCase().includes('multipart/form-data')) return false;
        if (submitter && submitter.hasAttribute('data-no-ajax')) return false;

        const actionUrl = new URL(form.getAttribute('action') || window.location.href, window.location.origin);
        if (actionUrl.origin !== window.location.origin) return false;
        if (/^\/(admin|i18n)\//.test(actionUrl.pathname)) return false;
        return true;
    }

    document.addEventListener('submit', async (e) => {
        if (e.defaultPrevented) return;
        const form = e.target;
        if (!shouldInterceptForm(form, e.submitter)) return;

        e.preventDefault();
        const actionUrl = new URL(form.getAttribute('action') || window.location.href, window.location.origin);
        const method = (form.method || 'GET').toUpperCase();
        const formData = new FormData(form);
        if (e.submitter && e.submitter.name) {
            formData.append(e.submitter.name, e.submitter.value || '');
        }

        if (method === 'GET') {
            const params = new URLSearchParams();
            for (const [k, v] of formData.entries()) {
                params.append(k, String(v));
            }
            const qs = params.toString();
            const target = qs ? `${actionUrl.pathname}?${qs}` : actionUrl.pathname;
            pjaxNavigate(target, { push: true, scrollTop: false });
            return;
        }

        // POST forms (Contact, Booking, Quote Wizard, Cart Update, Currency Switch, Checkout, Track Order, etc.)
        const submitBtn = e.submitter || form.querySelector('button[type="submit"], input[type="submit"]');
        const prevDisabled = submitBtn ? submitBtn.disabled : false;
        if (submitBtn) submitBtn.disabled = true;

        try {
            await pjaxNavigate(actionUrl.href, {
                method: 'POST',
                body: formData,
                push: true,
                scrollTop: true,
            });
        } finally {
            if (submitBtn && document.body.contains(submitBtn)) {
                submitBtn.disabled = prevDisabled;
            }
        }
    });

    window.addEventListener('popstate', () => {
        pjaxNavigate(window.location.href, { push: false, scrollTop: false });
    });
})();
