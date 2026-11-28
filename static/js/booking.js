/* Resource detail page: interactive calendar, day schedule strip, live availability
   checker and AJAX reservation submit. All server text is inserted with textContent. */
(function () {
  'use strict';
  var root = document.getElementById('booking');
  if (!root) return;

  var cfg = {
    resource: root.dataset.resource, open: +root.dataset.open, close: +root.dataset.close,
    maxHours: +root.dataset.maxHours, capacity: +root.dataset.capacity,
    equipment: root.dataset.equipment === '1', manager: root.dataset.manager === '1',
    urlCalendar: root.dataset.urlCalendar, urlDay: root.dataset.urlDay, urlCheck: root.dataset.urlCheck,
    urlCreate: root.dataset.urlCreate, urlMine: root.dataset.urlMine
  };
  var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  var DOW = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
  function pad(n) { return (n < 10 ? '0' : '') + n; }
  function isoDate(y, m, d) { return y + '-' + pad(m) + '-' + pad(d); }
  function hourLabel(h) { var s = h >= 12 ? 'PM' : 'AM', x = h % 12 === 0 ? 12 : h % 12; return x + ' ' + s; }

  var now = new Date();
  var todayIso = isoDate(now.getFullYear(), now.getMonth() + 1, now.getDate());
  var state = { year: now.getFullYear(), month: now.getMonth() + 1, selected: todayIso, blocks: [], lastOk: null };

  var calGrid = document.getElementById('calGrid'), calTitle = document.getElementById('calTitle');
  var track = document.getElementById('stripTrack'), scale = document.getElementById('stripScale');
  var dayLabel = document.getElementById('dayLabel'), dayList = document.getElementById('dayList');
  var form = document.getElementById('bookingForm');
  var startIn = form && form.elements.start_time, endIn = form && form.elements.end_time;
  var attIn = form && form.elements.attendees;
  var result = document.getElementById('checkResult'), alertBox = document.getElementById('formAlert'), submitBtn = document.getElementById('submitBtn');

  /* ------------------------------ Calendar ------------------------------ */
  var calSeq = 0;
  async function loadCalendar() {
    var mine = ++calSeq;
    try {
      var d = await SC.api(cfg.urlCalendar + '?resource=' + cfg.resource + '&year=' + state.year + '&month=' + state.month);
      if (mine !== calSeq) return;
      renderCalendar(d);
    } catch (e) { SC.toast(e.message, 'error'); }
  }

  function renderCalendar(d) {
    calTitle.textContent = d.month_label;
    calGrid.textContent = '';
    DOW.forEach(function (n) { calGrid.appendChild(SC.el('div', { 'class': 'cal-dow', text: n })); });
    for (var b = 0; b < d.first_weekday; b++) calGrid.appendChild(SC.el('div', { 'class': 'cal-blank', 'aria-hidden': 'true' }));
    for (var day = 1; day <= d.days_in_month; day++) {
      var key = isoDate(d.year, d.month, day), info = d.days[key];
      var past = key < d.today;
      var cls = 'cal-day';
      if (info) cls += info.hours >= 8 ? ' busy-3' : info.hours >= 4 ? ' busy-2' : ' busy-1';
      if (key === d.today) cls += ' is-today';
      if (key === state.selected) cls += ' is-selected';
      var btn = SC.el('button', { type: 'button', 'class': cls, 'data-date': key,
        'aria-pressed': key === state.selected ? 'true' : 'false',
        'aria-label': MONTHS[d.month - 1] + ' ' + day + (info ? ', ' + info.count + ' booking' + (info.count > 1 ? 's' : '') : ', no bookings') },
        String(day), info ? SC.el('small', { text: info.count + ' booked' }) : null);
      if (past) btn.disabled = true;
      calGrid.appendChild(btn);
    }
  }

  calGrid.addEventListener('click', function (e) {
    var btn = e.target.closest('button[data-date]');
    if (!btn || btn.disabled) return;
    selectDate(btn.dataset.date);
  });
  document.getElementById('calPrev').addEventListener('click', function () { shiftMonth(-1); });
  document.getElementById('calNext').addEventListener('click', function () { shiftMonth(1); });
  function shiftMonth(delta) {
    state.month += delta;
    if (state.month < 1) { state.month = 12; state.year--; }
    if (state.month > 12) { state.month = 1; state.year++; }
    loadCalendar();
  }

  function selectDate(dateStr) {
    state.selected = dateStr;
    calGrid.querySelectorAll('button[data-date]').forEach(function (b) {
      var on = b.dataset.date === dateStr; b.classList.toggle('is-selected', on); b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    if (form) {
      setDatePart(startIn, dateStr, '09:00'); setDatePart(endIn, dateStr, '10:00');
      check();
    }
    loadDay();
  }
  function setDatePart(input, dateStr, fallbackTime) {
    var time = input.value ? input.value.split('T')[1] : fallbackTime;
    input.value = dateStr + 'T' + time;
  }

  /* --------------------------- Day schedule strip --------------------------- */
  var daySeq = 0;
  async function loadDay() {
    var mine = ++daySeq;
    try {
      var d = await SC.api(cfg.urlDay + '?resource=' + cfg.resource + '&date=' + state.selected);
      if (mine !== daySeq) return;
      state.blocks = d.blocks; dayLabel.textContent = d.date_label;
      renderStrip(d);
    } catch (e) { SC.toast(e.message, 'error'); }
  }

  function pct(hour) { return Math.max(0, Math.min(100, (hour - cfg.open) / (cfg.close - cfg.open) * 100)); }

  function renderStrip(d) {
    var span = cfg.close - cfg.open;
    track.style.setProperty('--hours', span);
    track.textContent = ''; scale.textContent = ''; dayList.textContent = '';
    d.blocks.forEach(function (b) {
      var left = pct(b.start), width = pct(b.end) - left;
      var label = b.who ? b.who : b.time;
      var node = SC.el('div', { 'class': 'strip-block is-' + b.status + (b.mine ? ' is-mine' : ''),
        style: 'left:' + left + '%;width:' + width + '%', title: b.time + ' (' + b.status_label + ')' }, width > 11 ? label : '');
      track.appendChild(node);
      dayList.appendChild(SC.el('li', { 'class': 'py-1' },
        SC.el('span', { 'class': 'status status-' + b.status, text: b.status_label }), ' ',
        SC.el('span', { text: b.time + (b.who ? ' - ' + b.who : '') + (b.mine ? ' (yours)' : '') })));
    });
    if (!d.blocks.length) dayList.appendChild(SC.el('li', { 'class': 'text-muted', text: 'No bookings on this day. The whole day is free.' }));
    track.setAttribute('aria-label', d.blocks.length ? d.blocks.length + ' booking(s) on ' + d.date_label : 'No bookings on ' + d.date_label);
    for (var h = cfg.open; h <= cfg.close; h += 2) scale.appendChild(SC.el('span', { style: 'left:' + pct(h) + '%', text: hourLabel(h) }));
    drawPick();
  }

  function parts(value) {              // 'YYYY-MM-DDTHH:MM' -> {date, hour}
    if (!value || value.indexOf('T') < 0) return null;
    var p = value.split('T'), t = p[1].split(':');
    return { date: p[0], hour: +t[0] + (+t[1]) / 60 };
  }
  function drawPick() {
    var old = track.querySelector('.strip-pick'); if (old) old.remove();
    if (!form) return;
    var s = parts(startIn.value), e = parts(endIn.value);
    if (!s || !e || s.date !== state.selected || e.date !== state.selected || e.hour <= s.hour) return;
    var left = pct(s.hour), width = pct(e.hour) - left;
    track.appendChild(SC.el('div', { 'class': 'strip-pick' + (state.lastOk === false ? ' is-bad' : ''), style: 'left:' + left + '%;width:' + width + '%' }));
  }

  if (!form) {                          // managers only browse
    loadCalendar(); loadDay(); return;
  }

  /* --------------------------- Client-side rules --------------------------- */
  function localErrors() {
    var errs = { start: '', end: '', attendees: '' };
    var s = parts(startIn.value), e = parts(endIn.value);
    if (!s || !e) return errs;
    if (new Date(startIn.value) < new Date()) errs.start = 'The start time must be in the future.';
    if (s.date !== e.date) errs.end = 'A reservation must start and end on the same day.';
    else if (e.hour <= s.hour) errs.end = 'The end time must be after the start time.';
    else if (s.hour < cfg.open || e.hour > cfg.close) errs.end = 'Bookings are only allowed between ' + hourLabel(cfg.open) + ' and ' + hourLabel(cfg.close) + '.';
    else if (e.hour - s.hour > cfg.maxHours) errs.end = 'A single reservation can last at most ' + cfg.maxHours + ' hours.';
    else if (e.hour - s.hour < 0.25) errs.end = 'The shortest reservation is 15 minutes.';
    if (!cfg.equipment && attIn && +attIn.value > cfg.capacity) errs.attendees = 'This room holds ' + cfg.capacity + ' people.';
    return errs;
  }
  form.dataset.ajax = '1';
  form.addEventListener('sc:prevalidate', function () {
    var errs = localErrors();
    startIn.setCustomValidity(errs.start); endIn.setCustomValidity(errs.end);
    if (attIn) attIn.setCustomValidity(errs.attendees);
  });

  /* ---------------------------- Availability check ---------------------------- */
  var checkSeq = 0;
  function showResult(kind, headline, items, suggestion) {
    result.className = 'check-result mb-3 ' + (kind === 'free' ? 'is-free' : kind === 'busy' ? 'is-busy' : '');
    result.textContent = '';
    result.appendChild(SC.el('strong', { text: headline }));
    if (items && items.length) result.appendChild(SC.el.apply(null, ['ul', {}].concat(items.map(function (t) { return SC.el('li', { text: t }); }))));
    if (suggestion) {
      var btn = SC.el('button', { type: 'button', 'class': 'btn btn-sm btn-outline-primary mt-2', text: 'Use ' + suggestion.label + ' instead' });
      btn.addEventListener('click', function () { startIn.value = suggestion.start; endIn.value = suggestion.end; check(); });
      result.appendChild(SC.el('div', {}, btn));
    }
  }

  var check = SC.debounce(async function () {
    drawPick();
    if (!startIn.value || !endIn.value) { state.lastOk = null; showResult('', 'Choose a start and end time to check this slot.'); return; }
    form.dispatchEvent(new CustomEvent('sc:prevalidate'));
    var errs = localErrors(), list = [errs.start, errs.end, errs.attendees].filter(Boolean);
    if (list.length) { state.lastOk = false; showResult('busy', 'Check the time you picked.', list); drawPick(); return; }
    var mine = ++checkSeq;
    showResult('', 'Checking availability...');
    try {
      var qs = '?resource=' + cfg.resource + '&start=' + encodeURIComponent(startIn.value) + '&end=' + encodeURIComponent(endIn.value) + (attIn ? '&attendees=' + encodeURIComponent(attIn.value) : '');
      var d = await SC.api(cfg.urlCheck + qs);
      if (mine !== checkSeq) return;
      state.lastOk = d.ok;
      if (d.ok) showResult('free', 'This slot is free. You can send the request.');
      else showResult('busy', 'This slot is not available.', d.messages.concat(d.conflicts.map(function (c) { return 'Taken: ' + c.time + ' (' + c.status_label.toLowerCase() + ')'; })), d.suggestion);
      drawPick();
    } catch (e) { state.lastOk = null; showResult('', e.message); }
  }, 350);

  ['input', 'change'].forEach(function (evt) {
    [startIn, endIn, attIn].forEach(function (c) { if (c) c.addEventListener(evt, function () {
      if (c === startIn && startIn.value && !endIn.value) { var s = parts(startIn.value); if (s) endIn.value = s.date + 'T' + pad(Math.min(23, Math.floor(s.hour) + 1)) + ':' + pad(Math.round((s.hour % 1) * 60)); }
      var s2 = parts(startIn.value); if (s2 && s2.date !== state.selected && s2.date.slice(0, 7) === state.year + '-' + pad(state.month)) { state.selected = s2.date; calGrid.querySelectorAll('button[data-date]').forEach(function (b) { var on = b.dataset.date === s2.date; b.classList.toggle('is-selected', on); b.setAttribute('aria-pressed', on ? 'true' : 'false'); }); loadDay(); }
      check();
    }); });
  });

  /* -------------------------------- Submit -------------------------------- */
  form.addEventListener('submit', async function (e) {
    e.preventDefault();
    alertBox.classList.add('d-none');
    if (!SCForms.validateForm(form)) return;
    submitBtn.disabled = true; var label = submitBtn.textContent; submitBtn.textContent = 'Sending...';
    try {
      var data = await SC.api(cfg.urlCreate, { method: 'POST', form: new FormData(form) });
      SC.toast(data.message);
      showResult('free', 'Request sent.', ['Status: waiting for review.']);
      var link = SC.el('a', { href: cfg.urlMine, text: 'View my reservations' });
      result.appendChild(SC.el('div', { 'class': 'mt-2' }, link));
      form.elements.purpose.value = '';
      form.querySelectorAll('.is-valid, .is-invalid').forEach(function (c) { c.classList.remove('is-valid', 'is-invalid'); });
      loadCalendar(); loadDay();
    } catch (err) {
      var general = [];
      if (err.data && err.data.errors) general = SCForms.showFieldErrors(form, err.data.errors);
      var msg = general.length ? general.join(' ') : err.message;
      alertBox.textContent = msg; alertBox.classList.remove('d-none');
      if (err.status === 409) { state.lastOk = false; loadDay(); loadCalendar(); drawPick(); }
    } finally {
      submitBtn.disabled = false; submitBtn.textContent = label;
    }
  });

  loadCalendar(); loadDay();
})();
