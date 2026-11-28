/* Live search and filtering for the resource catalogue (fetch + DOM templates). */
(function () {
  'use strict';
  var form = document.getElementById('filterForm');
  if (!form) return;
  var grid = document.getElementById('resultGrid');
  var count = document.getElementById('resultCount');
  var tpl = document.getElementById('cardTemplate');
  var seq = 0;

  function render(results) {
    grid.textContent = '';
    if (!results.length) {
      var col = SC.el('div', { 'class': 'col-12' }, SC.el('div', { 'class': 'empty' },
        SC.el('h3', { 'class': 'h5', text: 'Nothing matches those filters' }),
        SC.el('p', { text: 'Clear a filter or try a shorter search word.' })));
      grid.appendChild(col); return;
    }
    results.forEach(function (r) {
      var node = tpl.content.cloneNode(true);
      var slot = function (n) { return node.querySelector('[data-slot="' + n + '"]'); };
      slot('where').textContent = r.building + (r.location ? ' / ' + r.location : '');
      slot('kind').textContent = r.category;
      var link = slot('link'); link.textContent = r.name; link.setAttribute('href', r.url);
      slot('meta').textContent = r.building + (r.kind === 'ROOM' ? ' - holds ' + r.capacity : '');
      var d = slot('desc'); if (r.description) d.textContent = r.description; else d.remove();
      var st = slot('status'); st.textContent = r.status_label; st.className = 'status status-' + r.status;
      if (r.kind === 'EQUIPMENT') node.querySelector('.plaque').classList.add('is-equipment');
      grid.appendChild(node);
    });
  }

  async function search() {
    var mine = ++seq;
    var params = new URLSearchParams(new FormData(form));
    try {
      var data = await SC.api('/api/resources/?' + params.toString());
      if (mine !== seq) return;                       // ignore out-of-order responses
      render(data.results);
      count.textContent = data.count + ' resource' + (data.count === 1 ? '' : 's');
    } catch (e) { SC.toast(e.message, 'error'); }
  }
  var run = SC.debounce(search, 250);
  form.addEventListener('input', run);
  form.addEventListener('change', run);
  form.addEventListener('submit', function (e) { e.preventDefault(); search(); });
  form.addEventListener('reset', function () { setTimeout(search, 0); });
})();
