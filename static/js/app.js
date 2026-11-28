/* Shared helpers: CSRF-aware fetch, toasts, safe DOM building. Loaded on every page.
   Security note: server data is only ever inserted with textContent / setAttribute
   (never innerHTML), so injected markup is displayed as text and cannot run. */
(function () {
  'use strict';

  function csrfToken() {
    var meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.content : '';
  }

  /** fetch wrapper: JSON in/out, CSRF header on writes, login redirect handling. */
  async function api(url, opts) {
    opts = opts || {};
    var method = (opts.method || 'GET').toUpperCase();
    var headers = { 'Accept': 'application/json', 'X-Requested-With': 'XMLHttpRequest' };
    var init = { method: method, headers: headers, credentials: 'same-origin' };
    if (method !== 'GET') headers['X-CSRFToken'] = csrfToken();
    if (opts.json !== undefined) { headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(opts.json); }
    if (opts.form) init.body = opts.form;               // FormData: browser sets the content type

    var res;
    try { res = await fetch(url, init); }
    catch (e) { var netErr = new Error('Cannot reach the server. Check your connection and try again.'); netErr.network = true; throw netErr; }

    if (res.redirected && /\/login\//.test(res.url)) {   // session expired -> middleware redirected us
      window.location.href = res.url; throw new Error('Your session expired. Redirecting to sign in.');
    }
    var data;
    try { data = await res.json(); } catch (e) { data = { ok: false, error: 'The server sent an unexpected response.' }; }
    if (!res.ok) {
      var err = new Error(data.error || 'Something went wrong. Try again.');
      err.status = res.status; err.data = data; throw err;
    }
    return data;
  }

  /** Create an element; children may be strings (added as text) or nodes. */
  function el(tag, attrs) {
    var node = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === 'class') node.className = attrs[k];
      else if (k === 'text') node.textContent = attrs[k];
      else node.setAttribute(k, attrs[k]);
    });
    for (var i = 2; i < arguments.length; i++) {
      var c = arguments[i];
      if (c == null) continue;
      node.appendChild(typeof c === 'string' ? document.createTextNode(c) : c);
    }
    return node;
  }

  function toast(message, kind) {
    var region = document.getElementById('toastRegion');
    if (!region) return;
    var box = el('div', { 'class': 'toast' + (kind === 'error' ? ' is-error' : kind === 'warning' ? ' is-warning' : ''), role: kind === 'error' ? 'alert' : 'status' });
    var close = el('button', { type: 'button', 'class': 'btn-close', 'data-bs-dismiss': 'toast', 'aria-label': 'Dismiss message' });
    box.appendChild(el('div', { 'class': 'toast-body' }, el('span', { text: message }), close));
    region.appendChild(box);
    var t = new bootstrap.Toast(box, { autohide: kind !== 'error', delay: 6000 });
    box.addEventListener('hidden.bs.toast', function () { box.remove(); });
    t.show();
  }

  /** Replace the status badge markup inside a container with a new status. */
  function setBadge(container, status, label) {
    container.textContent = '';
    container.appendChild(el('span', { 'class': 'status status-' + status, 'data-status-badge': '' }, label));
  }

  function debounce(fn, ms) {
    var t; return function () { var a = arguments, self = this; clearTimeout(t); t = setTimeout(function () { fn.apply(self, a); }, ms); };
  }

  function setPendingBadge(count) {
    document.querySelectorAll('[data-pending-count]').forEach(function (b) {
      if (count > 0) b.textContent = count; else b.remove();
    });
  }

  // Django messages rendered in the page become Bootstrap toasts
  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('[data-sc-toast]').forEach(function (n) { new bootstrap.Toast(n).show(); });
  });

  window.SC = { api: api, el: el, toast: toast, setBadge: setBadge, debounce: debounce, setPendingBadge: setPendingBadge, csrfToken: csrfToken };
})();
