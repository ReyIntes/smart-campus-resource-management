/* Client-side validation for every <form data-validate>.
   Uses the browser Constraint Validation API (required, minlength, min, max, type...)
   and shows Bootstrap feedback. The server validates everything again. */
(function () {
  'use strict';

  function feedbackFor(control) {
    var field = control.closest('.auth-form-field');
    var box;
    if (field) {
      for (var i = 0; i < field.children.length; i++) {
        if (field.children[i].classList.contains('invalid-feedback')) {
          box = field.children[i];
          break;
        }
      }
    } else {
      box = control.parentElement.querySelector('.invalid-feedback');
    }
    if (!box) {
      box = SC_el('div', { 'class': 'invalid-feedback' });
      var group = control.closest('.auth-input-wrap');
      (group || control).insertAdjacentElement('afterend', box);
    }
    return box;
  }
  function SC_el(tag, attrs) { var n = document.createElement(tag); n.className = attrs['class'] || ''; return n; }

  function friendlyMessage(control) {
    var v = control.validity, label = (control.labels && control.labels[0]) ? control.labels[0].textContent.replace('*', '').trim() : 'This field';
    if (control.validationMessage && v.customError) return control.validationMessage;
    if (v.valueMissing) return (control.tagName === 'SELECT' ? 'Choose an option for ' : 'Enter ') + label.toLowerCase() + '.';
    if (v.tooShort) return label + ' needs at least ' + control.minLength + ' characters.';
    if (v.typeMismatch) return 'Enter a valid ' + (control.type === 'email' ? 'email address' : control.type) + '.';
    if (v.rangeUnderflow) return label + ' must be at least ' + control.min + '.';
    if (v.rangeOverflow) return label + ' must be ' + control.max + ' or less.';
    if (v.stepMismatch) return 'Use 15-minute steps (for example 9:00 or 9:15).';
    if (v.badInput) return 'Enter a valid value for ' + label.toLowerCase() + '.';
    return control.validationMessage;
  }

  function validateControl(control) {
    if (!control.willValidate || control.type === 'hidden') return true;
    var ok = control.checkValidity();
    control.classList.toggle('is-invalid', !ok);
    control.classList.toggle('is-valid', ok && control.value !== '' && control.dataset.touched === '1');
    var box = feedbackFor(control);
    box.textContent = ok ? '' : friendlyMessage(control);
    box.classList.toggle('d-block', !ok);
    if (!ok) {
      box.id = (control.id || '') + '_fb';
      control.setAttribute('aria-describedby', box.id);
    } else if (control.getAttribute('aria-describedby') === box.id) {
      control.removeAttribute('aria-describedby');
    }
    return ok;
  }

  function validateForm(form) {
    var first = null, valid = true;
    form.dispatchEvent(new CustomEvent('sc:prevalidate'));     // pages may set custom validity here
    form.querySelectorAll('input, select, textarea').forEach(function (c) {
      c.dataset.touched = '1';
      if (!validateControl(c)) { valid = false; first = first || c; }
    });
    if (first) first.focus();
    return valid;
  }

  function init(form) {
    // Password confirmation (register page)
    var p1 = form.querySelector('[name="password1"]'), p2 = form.querySelector('[name="password2"]');
    if (p1 && p2) {
      form.addEventListener('sc:prevalidate', function () {
        p2.setCustomValidity(p2.value && p1.value !== p2.value ? 'The two passwords do not match.' : '');
        p1.setCustomValidity(p1.value && p1.value.length < 8 ? 'Use at least 8 characters.' : '');
      });
    }
    form.addEventListener('submit', function (e) {
      if (form.dataset.ajax === '1') return;                  // booking.js handles its own submit
      if (!validateForm(form)) e.preventDefault();
    });
    form.addEventListener('focusout', function (e) {
      var c = e.target;
      if (c.matches && c.matches('input, select, textarea')) { c.dataset.touched = '1'; form.dispatchEvent(new CustomEvent('sc:prevalidate')); validateControl(c); }
    });
    form.addEventListener('input', function (e) {
      var c = e.target;
      if (c.classList && c.classList.contains('is-invalid')) { form.dispatchEvent(new CustomEvent('sc:prevalidate')); validateControl(c); }
    });
  }

  /** Show server-side errors ({field: [msg]}) next to the matching inputs. */
  function showFieldErrors(form, errors) {
    var general = [];
    Object.keys(errors || {}).forEach(function (name) {
      var control = form.querySelector('[name="' + name + '"]');
      var text = errors[name].join(' ');
      if (control && control.type !== 'hidden') {
        control.classList.add('is-invalid');
        feedbackFor(control).textContent = text;
      } else general.push(text);
    });
    return general;
  }

  document.querySelectorAll('form[data-validate]').forEach(init);
  window.SCForms = { validateForm: validateForm, validateControl: validateControl, showFieldErrors: showFieldErrors };
})();
