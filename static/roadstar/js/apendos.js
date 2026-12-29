/* The panel at /apendos/: lists that change without a new page, the quick look at a record, the live list. */
(function () {
  'use strict';

  const { reload, toast, el, icon } = window.RS;
  const $ = (selector, scope) => (scope || document).querySelector(selector);
  const $$ = (selector, scope) => Array.from((scope || document).querySelectorAll(selector));
  const remembered = (key, value) => {
    try {
      if (value === undefined) return localStorage.getItem(key);
      localStorage.setItem(key, value);
    } catch { /* private window */ }
    return null;
  };
  const plainClick = (event) => event.button === 0 && !(event.ctrlKey || event.metaKey || event.shiftKey || event.altKey);

  /* ---- Lists: filters, sorting, pages and search load only the list ---- */
  const search = $('#list-search');
  let request;
  async function go(address, how) {
    request?.abort();
    request = new AbortController();
    const url = new URL(address, location.href);
    const open = $$('.finding[open]').map((row) => row.dataset.key);
    try {
      await reload(url.href, request.signal);
      if (how === 'push' && url.href !== location.href) history.pushState(null, '', url);
      if (how === 'replace') history.replaceState(null, '', url);
      else if (search) $('input', search).value = url.searchParams.get('q') || '';
      open.forEach((key) => { const row = $(`.finding[data-key="${key}"]`); if (row) row.open = true; });
      settle();
      return true;
    } catch (error) {
      if (error.name !== 'AbortError') location.assign(url);
      return false;
    }
  }

  document.addEventListener('change', (event) => {
    if (event.target.matches('select[data-go]')) go(event.target.value, 'push');
  });
  document.addEventListener('click', (event) => {
    const link = event.target.closest('a[href^="?"]');
    if (!link || !plainClick(event) || !link.closest('[data-live]')) return;
    event.preventDefault();
    go(link.getAttribute('href') === '?' ? location.pathname : link.href, 'push').then((done) => {
      if (done && link.closest('.pager')) $('#list')?.scrollIntoView({ block: 'start' });
    });
  }, true);
  if (search) {
    const input = $('input', search);
    let timer;
    const find = () => {
      clearTimeout(timer);
      const url = new URL(location.href);
      url.searchParams.delete('p');
      if (input.value.trim()) url.searchParams.set('q', input.value.trim()); else url.searchParams.delete('q');
      go(url.href, 'replace');
    };
    input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(find, 300); });
    search.addEventListener('submit', (event) => { event.preventDefault(); find(); });
  }
  window.addEventListener('popstate', () => go(location.href));

  /* ---- The quick look at a record, beside the list ---- */
  const look = $('#look');
  const body = $('.look-body', look);
  let trail = []; // the records opened one from another
  let from;       // the link in the page that the look began with
  let lookRequest;

  const lookLinks = () => $$('.records tbody th a, #findings details[open] a[data-look], .people a[data-look], .feed a[data-look]')
    .filter((link) => link.offsetParent);
  const neighbours = () => { // the same kind of link as the one that was opened
    const scope = from?.closest('.records, .finding, .people, .feed');
    return scope ? lookLinks().filter((link) => scope.contains(link)) : [];
  };

  async function show(href) {
    lookRequest?.abort();
    lookRequest = new AbortController();
    const url = new URL(href, location.href);
    url.searchParams.set('_look', '1');
    look.classList.add('is-loading');
    try {
      const response = await fetch(url, { signal: lookRequest.signal });
      if (!response.ok || response.redirected) throw new Error('no such record');
      body.innerHTML = await response.text();
    } catch (error) {
      if (error.name === 'AbortError') return;
      location.assign(href);
      return;
    }
    look.classList.remove('is-loading');
    body.scrollTop = 0;
    $('[data-look-open]', look).href = href;
    $('[data-look-back]', look).hidden = trail.length < 2;
    const all = neighbours();
    const index = all.indexOf(from);
    $('[data-look-step="-1"]', look).disabled = trail.length > 1 || index <= 0;
    $('[data-look-step="1"]', look).disabled = trail.length > 1 || index < 0 || index >= all.length - 1;
    if (look.hidden) {
      look.hidden = false;
      document.documentElement.classList.add('is-looking');
      look.focus({ preventScroll: true });
    }
  }
  function mark(link) {
    $$('.is-looked').forEach((row) => row.classList.remove('is-looked'));
    from = link;
    const row = link?.closest('tr, li');
    row?.classList.add('is-looked');
    row?.scrollIntoView({ block: 'nearest' });
  }
  function begin(link) {
    mark(link);
    trail = [link.href];
    show(link.href);
  }
  function close() {
    lookRequest?.abort();
    look.hidden = true;
    look.classList.remove('is-loading');
    document.documentElement.classList.remove('is-looking');
    const link = from;
    mark(null);
    link?.focus({ preventScroll: true });
  }
  function step(by) {
    if (trail.length > 1) return;
    const all = neighbours();
    const next = all[all.indexOf(from) + by];
    if (next && all.includes(from)) begin(next);
  }

  document.addEventListener('click', (event) => {
    if (!plainClick(event)) return;
    const link = event.target.closest('a[data-look], .records tbody th a, .search-hit');
    if (link) {
      event.preventDefault();
      event.stopPropagation(); // app.js would show that a page is loading
      $('#global-results').hidden = true;
      if (look.contains(link)) {
        trail.push(link.href);
        show(link.href);
      } else begin(link);
      return;
    }
    const row = event.target.closest('.records tbody tr');
    if (row && !event.target.closest('a, button, input, label, summary') && !getSelection().toString()) begin($('th a', row));
  }, true);
  look.addEventListener('click', (event) => {
    const button = event.target.closest('button');
    if (!button) return;
    if ('lookClose' in button.dataset) close();
    if ('lookBack' in button.dataset) { trail.pop(); show(trail[trail.length - 1]); }
    if (button.dataset.lookStep) step(Number(button.dataset.lookStep));
  });
  // A button of the look leads back to the list as it is now, with its filters.
  look.addEventListener('submit', (event) => {
    const form = event.target; // its buttons are named "action", so form.action is not the address
    if (form.getAttribute('action') === location.pathname) form.setAttribute('action', location.href);
  });
  document.addEventListener('keydown', (event) => {
    if (look.hidden || event.target.closest('input, textarea, select, [contenteditable="true"], dialog')) return;
    if (event.key === 'Escape') close();
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      event.preventDefault();
      step(event.key === 'ArrowDown' ? 1 : -1);
    }
  });

  /* ---- Choosing rows for an action ---- */
  const list = $('#list');
  const chosen = $('#chosen');
  const boxes = () => $$('input[name="_selected_action"]', list);
  let lastBox;
  function count(everywhere) {
    if (!chosen) return;
    const all = boxes();
    const ticked = all.filter((box) => box.checked);
    const total = Number($('.pager', list)?.dataset.total || 0);
    list.elements.select_across.value = everywhere ? '1' : '0';
    $('[data-chosen-count]', chosen).textContent = window.RS.money(everywhere ? total : ticked.length);
    $('[data-choose-all]', chosen).hidden = everywhere || !all.length || ticked.length < all.length || total <= all.length;
    chosen.hidden = !ticked.length;
    all.forEach((box) => box.closest('tr').classList.toggle('is-ticked', box.checked));
    const toggle = $('#action-toggle', list);
    if (toggle) {
      toggle.checked = all.length > 0 && ticked.length === all.length;
      toggle.indeterminate = ticked.length > 0 && ticked.length < all.length;
    }
  }
  list?.addEventListener('click', (event) => {
    const box = event.target;
    if (box.name === '_selected_action') {
      const all = boxes();
      if (event.shiftKey && all.includes(lastBox)) {
        const [first, last] = [all.indexOf(lastBox), all.indexOf(box)].sort((a, b) => a - b);
        all.slice(first, last + 1).forEach((other) => { other.checked = box.checked; });
      }
      lastBox = box;
      count();
    }
    if (box.id === 'action-toggle') { boxes().forEach((other) => { other.checked = box.checked; }); count(); }
    if (box.closest('[data-choose-all]')) count(true);
    if (box.closest('[data-choose-none]')) { boxes().forEach((other) => { other.checked = false; }); count(); }
  });

  /* ---- What happens now: asks every 15 seconds while somebody looks at the page ---- */
  const feed = $('#feed');
  if (feed) {
    const rows = $('ol', feed);
    const button = $('[data-live-switch]', feed);
    const newest = () => Number($('li', rows)?.dataset.id || 0);
    let on = remembered('apendos-live') !== 'off';
    let asking = false;
    const ask = async () => {
      if (!on || asking || document.hidden) return;
      asking = true;
      try {
        const response = await fetch(`${feed.dataset.url}?after=${newest()}`);
        if (response.redirected || (!response.ok && response.status !== 204)) { on = false; paint(); return; } // signed out
        if (response.status === 200) {
          const before = newest();
          rows.innerHTML = await response.text();
          $$('li', rows).forEach((row) => row.classList.toggle('is-new', Number(row.dataset.id) > before));
        }
      } catch { /* offline: the next time */ } finally { asking = false; }
    };
    const paint = () => button.setAttribute('aria-pressed', String(on));
    button.addEventListener('click', () => { on = !on; remembered('apendos-live', on ? 'on' : 'off'); paint(); ask(); });
    document.addEventListener('visibilitychange', ask);
    paint();
    setInterval(ask, 15000);
  }

  /* ---- Findings: "seen" hides one until something new is found ---- */
  const seen = () => { try { return JSON.parse(remembered('apendos-seen')) || {}; } catch { return {}; } };
  function sortFindings() {
    const known = seen();
    $$('.finding').forEach((row) => {
      const old = known[row.dataset.key] === row.dataset.mark;
      row.classList.toggle('is-seen', old);
      $('[data-seen] span', row).textContent = old ? gettext('Yana ko\'rsatish') : gettext('Ko\'rdim');
    });
    $$('.finding-list').forEach((box) => box.append(...$$('.finding.is-seen', box)));
    const number = $('[data-new-count]');
    if (number) number.textContent = $$('.finding:not(.is-seen)').length;
  }
  document.addEventListener('click', (event) => {
    const button = event.target.closest('[data-seen]');
    if (button) {
      const row = button.closest('.finding');
      const known = seen();
      if (row.classList.contains('is-seen')) delete known[row.dataset.key]; else known[row.dataset.key] = row.dataset.mark;
      remembered('apendos-seen', JSON.stringify(known));
      row.open = false;
      sortFindings();
    }
    const again = event.target.closest('[data-check-again]');
    if (again) {
      again.classList.add('is-busy');
      go(location.href).then((done) => {
        again.classList.remove('is-busy');
        if (done) toast(gettext('Hammasi qayta tekshirildi.'), 'success');
      });
    }
  });

  /* ---- The map of hours: how many, for the cell under the pointer ---- */
  const tip = el('div', { className: 'hour-tip', role: 'status', hidden: true });
  document.body.append(tip);
  const point = (event) => {
    const cell = event.target.closest?.('a.hour');
    tip.hidden = !cell;
    if (!cell) return;
    tip.replaceChildren(el('b', { textContent: interpolate(gettext('%s ta harakat'), [cell.dataset.count]) }), el('span', { textContent: cell.dataset.tip }));
    const box = cell.getBoundingClientRect();
    tip.style.left = `${Math.min(Math.max(box.left + box.width / 2, tip.offsetWidth / 2 + 8), document.documentElement.clientWidth - tip.offsetWidth / 2 - 8)}px`;
    tip.style.top = `${box.top}px`;
  };
  document.addEventListener('mouseover', point);
  document.addEventListener('focusin', point);
  document.addEventListener('scroll', () => { tip.hidden = true; }, { passive: true, capture: true });

  /* ---- Fields that search among thousands of records ---- */
  $$('select.admin-autocomplete').forEach((select) => {
    const place = new URLSearchParams({ app_label: select.dataset.appLabel, model_name: select.dataset.modelName, field_name: select.dataset.fieldName });
    new window.TomSelect(select, { // eslint-disable-line no-new
      valueField: 'id', labelField: 'text', searchField: [], preload: 'focus', maxOptions: null, plugins: ['clear_button'],
      placeholder: gettext('Qidirish…'), wrapperClass: 'ts-wrapper form-select',
      shouldLoad: () => true,
      load(query, done) {
        fetch(`${select.getAttribute('data-ajax--url')}?${place}&term=${encodeURIComponent(query)}`)
          .then((response) => response.json())
          .then((answer) => { this.clearOptions((option) => this.items.includes(String(option.id))); done(answer.results); })
          .catch(() => done());
      },
      render: { no_results: () => el('div', { className: 'no-results', textContent: gettext('Topilmadi') }) },
    });
  });

  /* ---- After the page or a part of it has loaded ---- */
  function settle() {
    // On phones every row is a card: each value needs the name of its column.
    $$('.records').forEach((table) => {
      const names = $$('thead th', table).map((cell) => cell.textContent.trim());
      $$('tbody tr', table).forEach((row) => Array.from(row.cells).forEach((cell, index) => {
        if (names[index] && cell.tagName === 'TD') cell.dataset.label = names[index];
      }));
    });
    sortFindings();
    count();
    if (from && !from.isConnected && !look.hidden && trail.length < 2) close();
  }
  settle();
}());
