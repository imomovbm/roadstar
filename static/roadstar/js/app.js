/* Behaviour shared by every page. No libraries except Bootstrap (menus, modals). */
(function () {
  'use strict';

  // The texts of the chosen language come from /texts/….js. Without that file they stay Uzbek.
  if (!window.gettext) {
    window.gettext = (text) => text;
    window.ngettext = (one, many, count) => (count === 1 ? one : many);
    window.interpolate = (text, values, named) => (named ? text.replace(/%\((\w+)\)s/g, (all, name) => values[name])
      : values.reduce((result, value) => result.replace('%s', () => value), text));
  }

  const root = document.documentElement;
  const $ = (selector, scope) => (scope || document).querySelector(selector);
  const $$ = (selector, scope) => Array.from((scope || document).querySelectorAll(selector));

  function el(tag, props, ...children) {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children.filter((child) => child !== null && child !== undefined));
    return node;
  }
  const icon = (name) => el('i', { className: `bi bi-${name}`, ariaHidden: 'true' });

  /* ---- Toasts ---- */
  const ICONS = { success: 'check-circle-fill', danger: 'exclamation-octagon-fill', warning: 'exclamation-triangle-fill', info: 'info-circle-fill' };

  function dismiss(note) {
    note.classList.add('is-leaving');
    setTimeout(() => note.remove(), 220);
  }
  function arm(note) {
    $('button', note).addEventListener('click', () => dismiss(note));
    let timer;
    const start = () => { timer = setTimeout(() => dismiss(note), 6000); };
    note.addEventListener('mouseenter', () => clearTimeout(timer));
    note.addEventListener('mouseleave', start);
    start();
  }
  function toast(text, type) {
    type = ICONS[type] ? type : 'info';
    const close = el('button', { type: 'button', ariaLabel: gettext('Yopish') }, icon('x-lg'));
    const note = el('div', { className: `toast-note toast-${type}` }, icon(ICONS[type]), el('div', { textContent: text }), close);
    $('#toasts').append(note);
    arm(note);
    return note;
  }

  /* ---- Confirmation. <form data-confirm="question" data-confirm-title data-confirm-button data-confirm-tone="danger"> ---- */
  function ask(options) {
    const dialog = $('#ask');
    $('h2', dialog).textContent = options.title || gettext('Tasdiqlaysizmi?');
    $('p', dialog).textContent = options.text;
    const yes = $('[value="yes"]', dialog);
    yes.textContent = options.button || gettext('Tasdiqlash');
    yes.className = `btn ${options.tone === 'danger' ? 'btn-bad' : options.tone === 'good' ? 'btn-good' : 'btn-primary'}`;
    dialog.returnValue = '';
    dialog.showModal();
    return new Promise((resolve) => {
      dialog.addEventListener('close', () => resolve(dialog.returnValue === 'yes'), { once: true });
    });
  }

  /* ---- Money: "1 234 567" ---- */
  const NBSP = '\u00a0';
  const toNumber = (text) => {
    const value = parseFloat(String(text ?? '').replace(/\s/g, '').replace(',', '.'));
    return Number.isFinite(value) ? value : 0;
  };
  const money = (number) => String(Math.round(number)).replace(/\B(?=(\d{3})+(?!\d))/g, NBSP);

  /* ---- Input masks: <input data-mask="phone|money|digits|passport"> ---- */
  const MASKS = {
    digits: (text) => text.replace(/\D/g, ''),
    passport: (text) => text.toUpperCase().replace(/[^A-Z0-9]/g, '').slice(0, 9),
    money: (text) => {
      const [whole, part] = text.replace(/[^\d.,]/g, '').replace(',', '.').split('.');
      const grouped = whole.replace(/^0+(?=\d)/, '').replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
      return part === undefined ? grouped : `${grouped}.${part.slice(0, 2)}`;
    },
    // Accepts 901234567, 998901234567 and +998 90 123-45-67. The form keeps +998XXXXXXXXX.
    phone: (text) => {
      let digits = text.replace(/\D/g, '');
      if (!digits) return text.trim().startsWith('+') ? '+' : '';
      if (!'998'.startsWith(digits.slice(0, 3))) digits = `998${digits}`;
      return `+${digits.slice(0, 12)}`;
    },
  };
  function applyMask(input, event) {
    const mask = MASKS[input.dataset.mask];
    if (!mask) return;
    if (input.dataset.mask === 'phone' && event && event.inputType && event.inputType.startsWith('delete')) return;
    const before = input.value;
    const after = mask(before);
    if (after === before) return;
    // Keep the cursor after the same character it was after before.
    const kept = before.slice(0, input.selectionStart ?? before.length).replace(/[^\dA-Za-z]/g, '').length;
    const atEnd = input.selectionStart === before.length;
    input.value = after;
    if (document.activeElement !== input) return;
    let position = after.length;
    if (!atEnd) {
      for (let seen = 0, i = 0; i <= after.length; i += 1) {
        if (seen >= kept) { position = i; break; }
        if (/[\dA-Za-z]/.test(after[i] || '')) seen += 1;
      }
    }
    input.setSelectionRange(position, position);
  }
  document.addEventListener('input', (event) => {
    if (event.target.matches?.('input[data-mask]')) applyMask(event.target, event);
  }, true);
  document.addEventListener('change', (event) => {
    if (event.target.dataset?.mask !== 'phone') return;
    const digits = event.target.value.replace(/\D/g, '');
    if (digits.length === 9) event.target.value = `+998${digits}`;
  }, true);
  $$('input[data-mask="money"]').forEach((input) => applyMask(input));

  /* ---- The new password typed twice: <input data-same-as="id of the first"> ---- */
  $$('input[data-same-as]').forEach((again) => {
    const first = document.getElementById(again.dataset.sameAs);
    const compare = () => again.setCustomValidity(again.value && again.value !== first.value ? gettext('Parollar bir xil emas') : '');
    first.addEventListener('input', compare);
    again.addEventListener('input', compare);
  });

  /* ---- File drop area: shows the chosen file name ---- */
  $$('[data-drop]').forEach((area) => {
    const input = $('input[type="file"]', area);
    const name = $('[data-drop-name]', area);
    const hint = name.textContent;
    input.addEventListener('change', () => { name.textContent = input.files[0]?.name || hint; });
    ['dragenter', 'dragover'].forEach((type) => area.addEventListener(type, () => area.classList.add('is-over')));
    ['dragleave', 'drop'].forEach((type) => area.addEventListener(type, () => area.classList.remove('is-over')));
  });

  /* ---- Validation in the page's language, next to the field: <form data-validate> ---- */
  function problem(field) {
    const v = field.validity;
    if (v.valid) return '';
    if (v.valueMissing) return field.tagName === 'SELECT' ? gettext("Ro'yxatdan tanlang") : gettext("Bu maydonni to'ldiring");
    if (v.typeMismatch && field.type === 'email') return gettext("Email noto'g'ri. Masalan: ism@mail.uz");
    if (v.patternMismatch) return field.dataset.error || field.title || gettext("Format noto'g'ri");
    if (v.customError) return field.validationMessage;
    return gettext("Qiymat noto'g'ri");
  }
  function showProblem(field) {
    const text = problem(field);
    const visible = field.tomselect ? field.tomselect.wrapper : field;
    const holder = field.closest('[data-field]') || field.parentElement;
    let note = $(':scope > .invalid-feedback', holder);
    visible.classList.toggle('is-invalid', Boolean(text));
    field.setAttribute('aria-invalid', text ? 'true' : 'false');
    if (!text) { note?.remove(); return true; }
    if (!note) {
      note = el('div', { className: 'invalid-feedback d-block', id: `${field.id || field.name}-error` });
      holder.append(note);
    }
    note.textContent = text;
    field.setAttribute('aria-describedby', note.id);
    return false;
  }
  function validate(form) {
    const wrong = Array.from(form.elements).filter((field) => field.willValidate && !showProblem(field));
    if (!wrong.length) return true;
    const first = wrong[0];
    (first.tomselect ? first.tomselect.control_input : first).focus();
    first.closest('[data-field]')?.scrollIntoView({ block: 'center' });
    toast(interpolate(gettext('%s ta maydonni tekshiring.'), [wrong.length]), 'danger');
    return false;
  }
  $$('form[data-validate]').forEach((form) => { form.noValidate = true; });
  document.addEventListener('change', (event) => {
    if (event.target.form?.noValidate && event.target.willValidate) showProblem(event.target);
  });
  document.addEventListener('input', (event) => {
    if (event.target.getAttribute?.('aria-invalid') === 'true') showProblem(event.target);
  });

  /* ---- Submitting: validate, confirm, then block a second click ---- */
  const bar = $('.load-bar');
  function release() {
    bar.classList.remove('is-on');
    $$('.btn.is-busy').forEach((button) => { button.classList.remove('is-busy'); button.disabled = false; });
    $$('form[data-sent]').forEach((form) => { delete form.dataset.sent; });
  }
  document.addEventListener('submit', async (event) => {
    const form = event.target;
    if (event.defaultPrevented || form.method === 'dialog') return;
    if ('language' in form.dataset) return; // unsaved changes elsewhere on the page still ask first
    if (form.dataset.sent) { event.preventDefault(); return; }
    if (form.hasAttribute('data-validate') && !validate(form)) {
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }
    if (form.dataset.confirm && !form.dataset.agreed) {
      event.preventDefault();
      const data = form.dataset;
      const agreed = await ask({ text: data.confirm, title: data.confirmTitle, button: data.confirmButton, tone: data.confirmTone });
      if (!agreed) return;
      form.dataset.agreed = '1';
      form.requestSubmit();
      return;
    }
    delete form.dataset.agreed;
    form.dataset.sent = '1';
    const button = event.submitter || $(`button[type="submit"]`, form);
    // Disable after the browser has collected the form data.
    setTimeout(() => {
      if (button?.classList.contains('btn')) { button.classList.add('is-busy'); button.disabled = true; }
      bar.classList.add('is-on');
    });
    if (form.method === 'post') window.RS.leaving = true;
  });
  window.addEventListener('pageshow', () => { release(); window.RS.leaving = false; });

  document.addEventListener('click', (event) => {
    const link = event.target.closest('a[href]');
    if (!link || event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey || link.target
      || link.origin !== location.origin || link.hasAttribute('data-download')
      || link.getAttribute('href').startsWith('#')) return;
    bar.classList.add('is-on');
    setTimeout(release, 9000);
  });

  /* ---- Downloads: say that the file is being prepared ---- */
  document.addEventListener('click', (event) => {
    const link = event.target.closest('a[data-download]');
    if (link) toast(link.dataset.download || gettext('Fayl tayyorlanmoqda…'), 'info');
  });

  /* ---- Leaving a form with unsaved changes: <form data-guard> ---- */
  let dirty = false;
  $$('form[data-guard]').forEach((form) => {
    const mark = (event) => { if (event.isTrusted) dirty = true; };
    form.addEventListener('input', mark);
    form.addEventListener('change', mark);
    form.addEventListener('reset', () => { dirty = false; });
  });
  window.addEventListener('beforeunload', (event) => {
    if (dirty && !window.RS.leaving) event.preventDefault();
  });

  /* ---- Rows and small controls ---- */
  document.addEventListener('click', (event) => {
    const row = event.target.closest('tr[data-href]');
    if (row && !event.target.closest('a, button, input, label') && !getSelection().toString()) {
      if (event.ctrlKey || event.metaKey) window.open(row.dataset.href); else { bar.classList.add('is-on'); location.href = row.dataset.href; }
    }
  });
  document.addEventListener('click', async (event) => {
    const button = event.target.closest('[data-copy]');
    if (!button) return;
    try {
      await navigator.clipboard.writeText(button.dataset.copy);
      toast(button.dataset.copied || gettext('Havola nusxalandi. Uni mijozga yuborishingiz mumkin.'), 'success');
    } catch {
      prompt(gettext('Matnni nusxalang:'), button.dataset.copy);
    }
  });
  document.addEventListener('click', (event) => {
    const button = event.target.closest('[data-show-password]');
    if (!button) return;
    const input = $('input', button.parentElement);
    const show = input.type === 'password';
    input.type = show ? 'text' : 'password';
    button.ariaLabel = show ? gettext('Parolni yashirish') : gettext("Parolni ko'rsatish");
    button.firstElementChild.className = `bi bi-eye${show ? '-slash' : ''}`;
  });
  /* ---- Lists: load `url` and replace every [data-live] part of this page. Gives the loaded page. ---- */
  async function reload(url, signal) {
    bar.classList.add('is-on');
    const response = await fetch(url, { signal });
    const page = new DOMParser().parseFromString(await response.text(), 'text/html');
    const fresh = $$('[data-live]', page);
    const old = $$('[data-live]');
    if (!response.ok || response.redirected || fresh.length !== old.length) throw new Error('not the same page');
    document.documentElement.classList.add('is-settled');
    old.forEach((part, index) => part.replaceWith(fresh[index]));
    release();
    return page;
  }

  /* ---- A message is being sent: show its result here without a refresh. Looks for a minute at most. ---- */
  async function watchMessages() {
    for (let look = 0; look < 20 && $('[data-waiting]'); look += 1) {
      await new Promise((resolve) => { setTimeout(resolve, 3000); });
      if (document.hidden) continue;
      const response = await fetch(location.href);
      if (!response.ok || response.redirected) return;
      const page = new DOMParser().parseFromString(await response.text(), 'text/html');
      $$('[data-waiting]').forEach((part) => {
        const fresh = page.getElementById(part.id);
        if (fresh) part.replaceWith(fresh);
      });
    }
  }
  watchMessages().catch(() => { /* offline: the page stays as it is */ });

  /* ---- Two ticks on a failed message: <form data-read>. The answer is the new list for the bell. ---- */
  document.addEventListener('submit', async (event) => {
    const form = event.target;
    if (!form.matches('form[data-read]')) return;
    event.preventDefault();
    const button = $('button', form);
    if (button.disabled) return;
    button.disabled = true;
    button.classList.toggle('is-read');
    const bell = $('#bell');
    const mine = bell.contains(form) && (form.closest('.bell-row') || bell);
    try {
      const response = await fetch(form.action, { method: 'POST', body: new FormData(form), headers: { 'X-Requested-With': 'fetch' } });
      if (!response.ok || response.redirected) throw new Error('not saved');
      const list = await response.text();
      if (mine) {
        (mine === bell ? $$('.bell-row', bell) : [mine]).forEach((row) => row.classList.add('is-leaving'));
        await new Promise((resolve) => { setTimeout(resolve, 260); });
      }
      bell.innerHTML = list;
      const badge = $('#bell-count');
      badge.textContent = $('[data-count]', bell).dataset.count;
      badge.hidden = badge.textContent === '0';
      if (mine) ($('.tick', bell) || $('.bell-foot', bell)).focus();
      if ($('[data-live]')) await reload(location.href); // the same message can be on the page too
    } catch {
      form.submit(); // the usual way, with a new page
    }
  }, true);

  /* ---- Filters above a list: <form data-live-list> reloads the list while typing ---- */
  $$('form[data-live-list]').forEach((form) => {
    let request;
    let timer;
    async function update() {
      clearTimeout(timer);
      request?.abort();
      request = new AbortController();
      const url = `${location.pathname}?${new URLSearchParams(new FormData(form))}`;
      try {
        await reload(url, request.signal);
        history.replaceState(null, '', url);
      } catch (error) {
        if (error.name !== 'AbortError') location.assign(url);
      }
    }
    form.addEventListener('submit', (event) => { event.preventDefault(); update(); });
    form.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(update, 300); });
    // Do not put empty filters into the address.
    form.addEventListener('formdata', (event) => {
      Array.from(event.formData.entries()).forEach(([name, value]) => { if (!value) event.formData.delete(name); });
    });
  });
  $$('.alert .btn-close').forEach((button) => button.addEventListener('click', () => button.closest('.alert').remove()));
  $$('#toasts .toast-note').forEach(arm);

  /* ---- Theme and phone menu ---- */
  $$('[data-theme-toggle]').forEach((button) => button.addEventListener('click', () => {
    const next = root.dataset.bsTheme === 'dark' ? 'light' : 'dark';
    root.dataset.bsTheme = next;
    try { localStorage.setItem('rs-theme', next); } catch { /* private window */ }
  }));
  // Wide screens hide or show the menu and remember it. On phones it slides over the page.
  const menu = $('.menu-btn');
  const wide = matchMedia('(min-width: 992px)');
  const menuShown = () => (wide.matches ? !root.classList.contains('menu-closed') : root.classList.contains('nav-open'));
  function showMenu(show) {
    if (wide.matches) {
      root.classList.toggle('menu-closed', !show);
      try { localStorage.setItem('rs-menu', show ? 'open' : 'closed'); } catch { /* private window */ }
    } else {
      root.classList.toggle('nav-open', show);
      if (show) $('.sidebar a').focus({ preventScroll: true });
    }
    menu.setAttribute('aria-expanded', String(show));
  }
  if (menu) {
    menu.setAttribute('aria-expanded', String(menuShown()));
    menu.addEventListener('click', () => showMenu(!menuShown()));
    wide.addEventListener('change', () => { root.classList.remove('nav-open'); menu.setAttribute('aria-expanded', String(menuShown())); });
  }
  $('.backdrop')?.addEventListener('click', () => showMenu(false));

  /* ---- Search at the top ---- */
  const search = $('#global-search');
  if (search) {
    const input = $('input', search);
    const list = $('.search-results', search);
    let timer; let request; let active = -1;

    const close = () => { list.hidden = true; input.setAttribute('aria-expanded', 'false'); active = -1; };
    const hits = () => $$('.search-hit', list);
    const move = (step) => {
      const all = hits();
      if (!all.length) return;
      active = (active + step + all.length) % all.length;
      all.forEach((hit, index) => hit.classList.toggle('is-active', index === active));
      all[active].scrollIntoView({ block: 'nearest' });
      input.setAttribute('aria-activedescendant', all[active].id);
    };
    const show = (results, query) => {
      list.replaceChildren();
      let group;
      results.forEach((result, index) => {
        if (result.group !== group) {
          group = result.group;
          list.append(el('div', { className: 'search-group', textContent: group }));
        }
        const text = el('span', {}, el('b', { textContent: result.title }), el('small', { textContent: result.text }));
        const hit = el('a', { className: `search-hit${result.kind ? ` is-${result.kind}` : ''}`, href: result.url, id: `hit-${index}`, role: 'option' }, icon(result.icon), text, el('small', { textContent: result.note }));
        list.append(hit);
      });
      if (!results.length) list.append(el('div', { className: 'search-empty', textContent: interpolate(gettext("“%s” bo'yicha hech narsa topilmadi."), [query]) }));
      list.hidden = false;
      active = -1;
      input.setAttribute('aria-expanded', 'true');
    };
    input.addEventListener('input', () => {
      clearTimeout(timer);
      const query = input.value.trim();
      if (!query) { close(); return; }
      timer = setTimeout(async () => {
        request?.abort();
        request = new AbortController();
        try {
          const response = await fetch(`${search.dataset.url}?q=${encodeURIComponent(query)}`, { signal: request.signal });
          if (response.ok && !response.redirected) show((await response.json()).results, query);
        } catch (error) {
          if (error.name !== 'AbortError') close();
        }
      }, 180);
    });
    input.addEventListener('keydown', (event) => {
      if (event.key === 'ArrowDown') { event.preventDefault(); move(1); }
      else if (event.key === 'ArrowUp') { event.preventDefault(); move(-1); }
      else if (event.key === 'Escape') { close(); input.blur(); }
      else if (event.key === 'Enter') {
        event.preventDefault();
        const all = hits();
        (all[active] || all[0])?.click();
      }
    });
    input.addEventListener('focus', () => { if (list.children.length && input.value.trim()) list.hidden = false; });
    document.addEventListener('click', (event) => { if (!search.contains(event.target)) close(); });
  }
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && !wide.matches && menuShown()) showMenu(false);
    const typing = event.target.closest?.('input, textarea, select, [contenteditable="true"]');
    if ((event.key === '/' && !typing) || (event.key.toLowerCase() === 'k' && (event.ctrlKey || event.metaKey))) {
      if (!search) return;
      event.preventDefault();
      $('input', search).focus();
    }
  });

  // A contract that was saved no longer needs its draft (see contract-form.js). A login on the way to the form keeps it.
  if (!$('#contract-form') && !$('input[name="next"]')) {
    try {
      Object.keys(sessionStorage).filter((key) => key.startsWith('rs-draft:')).forEach((key) => sessionStorage.removeItem(key));
    } catch (error) { /* storage is off */ }
  }

  window.RS = { reload, toast, ask, money, toNumber, el, icon, validate, showProblem, leaving: false, touch: () => { dirty = true; } };
}());
