/* Approve / reject requests through a Bootstrap modal and fetch(). */
(function () {
  'use strict';
  var table = document.getElementById('reviewTable');
  if (!table) return;
  var modal = new bootstrap.Modal(document.getElementById('reviewModal'));
  var form = document.getElementById('reviewForm');
  var remarks = document.getElementById('rvRemarks'), errBox = document.getElementById('rvError');
  var title = document.getElementById('reviewTitle'), confirmBtn = document.getElementById('rvConfirm');
  var labelEl = document.getElementById('rvRemarksLabel');
  var row = null, action = null;

  table.addEventListener('click', function (e) {
    var btn = e.target.closest('[data-review]'); if (!btn) return;
    row = btn.closest('tr'); action = btn.dataset.review;
    document.getElementById('rvResource').textContent = row.dataset.resource;
    document.getElementById('rvWho').textContent = row.dataset.who;
    document.getElementById('rvWhen').textContent = row.dataset.when;
    document.getElementById('rvPurpose').textContent = row.dataset.purpose;
    remarks.value = ''; remarks.classList.remove('is-invalid'); errBox.classList.add('d-none');
    if (action === 'approve') {
      title.textContent = 'Approve this request?'; labelEl.textContent = 'Note for the requester (optional)';
      confirmBtn.textContent = 'Approve'; confirmBtn.className = 'btn btn-success';
    } else {
      title.textContent = 'Reject this request?'; labelEl.textContent = 'Reason (required)';
      confirmBtn.textContent = 'Reject'; confirmBtn.className = 'btn btn-danger';
    }
    modal.show();
  });
  document.getElementById('reviewModal').addEventListener('shown.bs.modal', function () { remarks.focus(); });

  form.addEventListener('submit', async function (e) {
    e.preventDefault();
    if (action === 'reject' && remarks.value.trim().length < 5) { remarks.classList.add('is-invalid'); remarks.focus(); return; }
    remarks.classList.remove('is-invalid');
    confirmBtn.disabled = true;
    try {
      var url = table.dataset.urlTemplate.replace('/0/', '/' + row.dataset.id + '/');
      var d = await SC.api(url, { method: 'POST', json: { action: action, remarks: remarks.value.trim() } });
      modal.hide();
      SC.toast(d.message);
      SC.setPendingBadge(d.pending_count);
      var r = d.reservation, target = row;
      SC.setBadge(target.querySelector('[data-slot="badge"]'), r.status, r.status_label);
      target.querySelector('[data-slot="remarks"]').textContent = r.remarks || '';
      target.querySelector('[data-slot="actions"]').textContent = '';
      if (table.dataset.filter === 'PENDING') {               // it no longer belongs in this list
        target.classList.add('row-fade');
        setTimeout(function () {
          target.remove();
          if (!table.querySelector('tbody tr')) window.location.reload();
        }, 400);
      }
    } catch (err) { errBox.textContent = err.message; errBox.classList.remove('d-none'); }
    finally { confirmBtn.disabled = false; }
  });
})();
