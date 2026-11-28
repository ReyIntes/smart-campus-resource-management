/* Facility utilization charts (Chart.js) fed by /api/manage/stats/. */
(function () {
  'use strict';
  var root = document.getElementById('dash');
  if (!root || typeof Chart === 'undefined') return;
  var NAVY = '#1d3b5c', COLORS = { PENDING: '#d9a21b', APPROVED: '#2d7a4f', REJECTED: '#b13f36', CANCELLED: '#8b98a2', COMPLETED: '#2c5f8a' };
  var LABELS = { PENDING: 'Pending', APPROVED: 'Approved', REJECTED: 'Rejected', CANCELLED: 'Cancelled', COMPLETED: 'Completed' };
  Chart.defaults.font.family = '"Atkinson Hyperlegible", system-ui, sans-serif';
  Chart.defaults.color = '#1c2b36';
  var charts = {};

  function draw(key, canvasId, config) {
    if (charts[key]) charts[key].destroy();
    charts[key] = new Chart(document.getElementById(canvasId), config);
  }

  function render(d) {
    var names = d.hours_by_resource.map(function (r) { return r.name; });
    var hours = d.hours_by_resource.map(function (r) { return r.hours; });
    document.getElementById('hoursTotal').textContent = d.total_hours + ' hours in the last ' + d.days + ' days';
    document.getElementById('hoursSummary').textContent = names.length ? names.map(function (n, i) { return n + ': ' + hours[i] + ' hours'; }).join('. ') : 'No approved bookings in this period.';
    draw('hours', 'hoursChart', { type: 'bar',
      data: { labels: names, datasets: [{ label: 'Hours used', data: hours, backgroundColor: NAVY, borderRadius: 3 }] },
      options: { indexAxis: 'y', responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { x: { beginAtZero: true, title: { display: true, text: 'Hours' } } } } });

    var keys = Object.keys(d.status_counts);
    var counts = keys.map(function (k) { return d.status_counts[k]; });
    document.getElementById('statusSummary').textContent = keys.map(function (k) { return LABELS[k] + ': ' + d.status_counts[k]; }).join('. ');
    draw('status', 'statusChart', { type: 'doughnut',
      data: { labels: keys.map(function (k) { return LABELS[k]; }), datasets: [{ data: counts, backgroundColor: keys.map(function (k) { return COLORS[k]; }), borderColor: '#fff', borderWidth: 2 }] },
      options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { position: 'bottom' } } } });

    var dates = d.daily.map(function (x) { return x.date.slice(5); });
    var vals = d.daily.map(function (x) { return x.count; });
    document.getElementById('dailySummary').textContent = 'Total requests in period: ' + vals.reduce(function (a, b) { return a + b; }, 0) + '.';
    draw('daily', 'dailyChart', { type: 'line',
      data: { labels: dates, datasets: [{ label: 'Requests', data: vals, borderColor: NAVY, backgroundColor: 'rgba(29,59,92,.12)', fill: true, tension: .25, pointRadius: d.days > 30 ? 0 : 3 }] },
      options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true, ticks: { precision: 0 } }, x: { ticks: { maxTicksLimit: 12 } } } } });
  }

  async function load() {
    var days = document.getElementById('period').value;
    try { render(await SC.api(root.dataset.urlStats + '?days=' + encodeURIComponent(days))); }
    catch (e) { SC.toast(e.message, 'error'); }
  }
  document.getElementById('period').addEventListener('change', load);
  load();
})();
