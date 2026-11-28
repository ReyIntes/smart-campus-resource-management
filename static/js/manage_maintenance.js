/* Maintenance status buttons update through fetch() without a page reload. */
(function () {
  'use strict';
  var table = document.getElementById('mTable');
  if (!table) return;
  table.addEventListener('click', async function (e) {
    var btn = e.target.closest('[data-set-status]'); if (!btn) return;
    var row = btn.closest('tr'), group = btn.parentElement;
    if (btn.getAttribute('aria-pressed') === 'true') return;
    group.querySelectorAll('button').forEach(function (b) { b.disabled = true; });
    try {
      var url = table.dataset.urlTemplate.replace('/0/', '/' + row.dataset.id + '/');
      var d = await SC.api(url, { method: 'POST', json: { status: btn.dataset.setStatus } });
      group.querySelectorAll('button').forEach(function (b) {
        var on = b.dataset.setStatus === d.status;
        b.className = 'btn ' + (on ? 'btn-primary' : 'btn-outline-primary'); b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
      if (d.assigned_to) row.querySelector('[data-slot="assigned"]').textContent = d.assigned_to;
      SC.toast(d.message + ' Resource is now ' + d.resource_status.toLowerCase() + '.');
    } catch (err) { SC.toast(err.message, 'error'); }
    finally { group.querySelectorAll('button').forEach(function (b) { b.disabled = false; }); }
  });
})();
