/* Resource list: pause/reopen bookings and delete, both through fetch(). */
(function () {
  'use strict';
  var table = document.getElementById('resTable');
  if (!table) return;
  var delModalEl = document.getElementById('deleteModal');
  var delModal = delModalEl ? new bootstrap.Modal(delModalEl) : null;
  var current = null;

  function url(tpl, id) { return tpl.replace('/0/', '/' + id + '/'); }

  table.addEventListener('click', async function (e) {
    var toggle = e.target.closest('[data-toggle-status]');
    if (toggle) {
      var row = toggle.closest('tr');
      var next = row.dataset.status === 'AVAILABLE' ? 'MAINTENANCE' : 'AVAILABLE';
      toggle.disabled = true;
      try {
        var d = await SC.api(url(table.dataset.statusUrl, row.dataset.id), { method: 'POST', json: { status: next } });
        row.dataset.status = d.status;
        SC.setBadge(row.querySelector('[data-slot="badge"]'), d.status, d.status_label);
        toggle.textContent = d.status === 'AVAILABLE' ? 'Pause bookings' : 'Reopen';
        SC.toast(d.message);
      } catch (err) { SC.toast(err.message, 'error'); }
      finally { toggle.disabled = false; }
      return;
    }
    var del = e.target.closest('[data-delete]');
    if (del && delModal) {
      current = del.closest('tr');
      document.getElementById('deleteName').textContent = current.dataset.name;
      document.getElementById('deleteError').classList.add('d-none');
      delModal.show();
    }
  });

  var confirm = document.getElementById('deleteConfirm');
  if (confirm) confirm.addEventListener('click', async function () {
    confirm.disabled = true;
    var box = document.getElementById('deleteError');
    try {
      var d = await SC.api(url(table.dataset.deleteUrl, current.dataset.id), { method: 'DELETE' });
      delModal.hide(); current.classList.add('row-fade');
      var gone = current; setTimeout(function () { gone.remove(); }, 400);
      SC.toast(d.message);
    } catch (err) { box.textContent = err.message; box.classList.remove('d-none'); }
    finally { confirm.disabled = false; }
  });
})();
