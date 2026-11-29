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

  function notificationTime(value) {
    var date = new Date(value);
    return Number.isNaN(date.getTime()) ? '' : date.toLocaleString(undefined, { dateStyle: 'medium', timeStyle: 'short' });
  }

  function initializeNotifications() {
    var toggle = document.querySelector('[data-notifications-toggle]');
    var panel = document.querySelector('[data-notifications-panel]');
    if (!toggle || !panel) return;

    var list = panel.querySelector('[data-notifications-list]');
    var countBadge = toggle.querySelector('[data-notification-count]');
    var summary = panel.querySelector('[data-notification-summary]');
    var readAll = panel.querySelector('[data-notifications-read-all]');
    var listUrl = toggle.getAttribute('data-notifications-url');
    var readUrl = toggle.getAttribute('data-notifications-read-url');

    function showMessage(message, kind) {
      list.textContent = '';
      list.appendChild(el('p', { 'class': 'notification-empty' + (kind === 'error' ? ' is-error' : ''), role: kind === 'error' ? 'alert' : 'status', text: message }));
    }

    function updateUnreadCount(count) {
      count = Number.isFinite(count) ? Math.max(0, count) : 0;
      countBadge.hidden = count === 0;
      countBadge.textContent = count > 99 ? '99+' : String(count);
      toggle.setAttribute('aria-label', count ? 'Notifications, ' + count + ' unread' : 'Notifications');
      readAll.hidden = count === 0;
      summary.textContent = count ? count + ' unread update' + (count === 1 ? '' : 's') : 'You are all caught up';
    }

    function renderNotifications(items) {
      list.textContent = '';
      if (!items.length) {
        showMessage('You have no notifications yet.');
        return;
      }

      items.forEach(function (item) {
        var destination = new URL(item.url, window.location.origin);
        if (destination.origin !== window.location.origin) return;
        var link = el('a', { 'class': 'notification-item' + (item.read ? '' : ' is-unread'), href: destination.href });
        var content = el('span', { 'class': 'notification-item-content' });
        content.appendChild(el('strong', { text: item.title }));
        content.appendChild(el('span', { 'class': 'notification-message', text: item.message }));
        content.appendChild(el('time', { 'class': 'notification-time', datetime: item.created_at, text: notificationTime(item.created_at) }));
        link.appendChild(content);
        if (!item.read) link.appendChild(el('span', { 'class': 'notification-unread-dot', 'aria-label': 'Unread' }));
        link.addEventListener('click', function (event) {
          event.preventDefault();
          markRead({ id: item.id }).then(function () {
            window.location.assign(link.href);
          }).catch(function (error) {
            toast(error.message, 'error');
            window.location.assign(link.href);
          });
        });
        list.appendChild(link);
      });
    }

    async function loadNotifications() {
      try {
        var result = await api(listUrl);
        updateUnreadCount(result.unread_count);
        renderNotifications(result.notifications);
      } catch (error) {
        showMessage('Could not load notifications. ' + error.message, 'error');
      }
    }

    async function markRead(payload) {
      var result = await api(readUrl, { method: 'POST', json: payload });
      updateUnreadCount(result.unread_count);
      return result;
    }

    function closePanel() {
      panel.hidden = true;
      toggle.setAttribute('aria-expanded', 'false');
    }

    toggle.addEventListener('click', function () {
      var opening = panel.hidden;
      panel.hidden = !opening;
      toggle.setAttribute('aria-expanded', opening ? 'true' : 'false');
      if (opening) loadNotifications();
    });

    readAll.addEventListener('click', function () {
      readAll.disabled = true;
      markRead({ all: true }).then(loadNotifications).catch(function (error) {
        showMessage('Could not mark notifications as read. ' + error.message, 'error');
      }).finally(function () {
        readAll.disabled = false;
      });
    });

    document.addEventListener('pointerdown', function (event) {
      if (!panel.hidden && !panel.contains(event.target) && !toggle.contains(event.target)) closePanel();
    });
    document.addEventListener('keydown', function (event) {
      if (event.key === 'Escape' && !panel.hidden) {
        closePanel();
        toggle.focus();
      }
    });

    loadNotifications();
    window.setInterval(function () {
      if (!document.hidden) loadNotifications();
    }, 45000);
  }

  // Django messages rendered in the page become Bootstrap toasts
  document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('[data-sc-toast]').forEach(function (n) { new bootstrap.Toast(n).show(); });

    var themeButton = document.querySelector('[data-theme-toggle]');
    var sidebarButton = document.querySelector('[data-sidebar-toggle]');
    var passwordToggle = document.querySelector('[data-password-toggle]');
    var savedTheme = localStorage.getItem('smart-campus-theme');
    if (savedTheme === 'dark') document.body.classList.add('portal-dark');
    if (sidebarButton) {
      sidebarButton.setAttribute('aria-expanded', 'true');
      sidebarButton.setAttribute('aria-label', 'Collapse sidebar');
      sidebarButton.addEventListener('click', function () {
        document.body.classList.toggle('portal-sidebar-collapsed');
        var collapsed = document.body.classList.contains('portal-sidebar-collapsed');
        sidebarButton.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
        sidebarButton.setAttribute('aria-label', collapsed ? 'Expand sidebar' : 'Collapse sidebar');
      });
    }
    if (passwordToggle) {
      var passwordField = document.getElementById('id_password');
      if (passwordField) {
        passwordToggle.addEventListener('click', function () {
          var visible = passwordField.type === 'password';
          passwordField.type = visible ? 'text' : 'password';
          passwordToggle.setAttribute('aria-label', visible ? 'Hide password' : 'Show password');
          passwordToggle.setAttribute('aria-pressed', visible ? 'true' : 'false');
          passwordToggle.setAttribute('data-visible', visible ? 'true' : 'false');
        });
      }
    }
    if (themeButton) {
      themeButton.setAttribute('aria-label', document.body.classList.contains('portal-dark') ? 'Switch to light mode' : 'Switch to dark mode');
      themeButton.addEventListener('click', function () {
        document.body.classList.toggle('portal-dark');
        var dark = document.body.classList.contains('portal-dark');
        localStorage.setItem('smart-campus-theme', dark ? 'dark' : 'light');
        themeButton.setAttribute('aria-label', dark ? 'Switch to light mode' : 'Switch to dark mode');
        document.dispatchEvent(new CustomEvent('sc:themechange', { detail: { theme: dark ? 'dark' : 'light' } }));
      });
    }
    initializeNotifications();
  });

  window.SC = { api: api, el: el, toast: toast, setBadge: setBadge, debounce: debounce, setPendingBadge: setPendingBadge, csrfToken: csrfToken };
})();
