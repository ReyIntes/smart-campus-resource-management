/* My reservations: cancel via fetch + live status refresh (polling). */
(function () {
  'use strict';
  var table = document.getElementById('myTable');
  if (!table) return;
  var modalEl = document.getElementById('cancelModal');
  var modal = new bootstrap.Modal(modalEl);
  var nameBox = document.getElementById('cancelName'), errBox = document.getElementById('cancelError'), confirmBtn = document.getElementById('cancelConfirm');
  var current = null;

  function applyStatus(row, status, label, remarks) {
    row.dataset.status = status;
    SC.setBadge(row.querySelector('[data-slot="badge"]'), status, label);
    var r = row.querySelector('[data-slot="remarks"]'); if (r && remarks !== undefined) r.textContent = remarks || '';
    if (status !== 'PENDING' && status !== 'APPROVED') { var b = row.querySelector('[data-cancel]'); if (b) b.remove(); }
  }

  table.addEventListener('click', function (e) {
    var btn = e.target.closest('[data-cancel]'); if (!btn) return;
    current = btn.closest('tr'); nameBox.textContent = current.dataset.name;
    errBox.classList.add('d-none'); modal.show();
  });

  confirmBtn.addEventListener('click', async function () {
    if (!current) return;
    confirmBtn.disabled = true;
    try {
      var d = await SC.api('/api/reservations/' + current.dataset.id + '/cancel/', { method: 'POST' });
      applyStatus(current, 'CANCELLED', 'Cancelled');
      modal.hide(); SC.toast(d.message);
    } catch (e) { errBox.textContent = e.message; errBox.classList.remove('d-none'); }
    finally { confirmBtn.disabled = false; }
  });

  // Live updates: poll every 15 seconds while the tab is visible
  async function poll() {
    if (document.hidden) return;
    try {
      var d = await SC.api(table.dataset.urlPoll);
      d.results.forEach(function (r) {
        var row = table.querySelector('tr[data-id="' + r.id + '"]');
        if (!row || row.dataset.status === r.status) return;
        applyStatus(row, r.status, r.status_label, r.remarks);
        if (r.status === 'APPROVED') SC.toast('Approved: ' + r.resource + ' on ' + r.date + '.');
        else if (r.status === 'REJECTED') SC.toast('Rejected: ' + r.resource + (r.remarks ? ' - ' + r.remarks : '') + '.', 'warning');
      });
    } catch (e) { /* stay quiet; next poll retries */ }
  }
  setInterval(poll, 15000);
  document.addEventListener('visibilitychange', function () { if (!document.hidden) poll(); });
})();
