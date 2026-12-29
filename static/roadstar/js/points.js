/* The points editor (contracts/context.html): add, remove and move the points of a contract, or of the
 * template that an organisation's new contracts start from (contracts/template.html).
 * The numbers follow from the order. Nothing is stored before "Saqlash" (contracts/sections.py).
 */
(function () {
  'use strict';

  const { el, icon, toast, ask } = window.RS;
  const form = document.getElementById('points');
  const sections = document.getElementById('sections');
  const data = (id) => JSON.parse(document.getElementById(id).textContent);
  const standard = data('standard');
  let saved = data('saved');
  // What the texts are compared with and can go back to: for a contract the template, for a template the first text of the site.
  const WORDS = form.hasAttribute('data-template') ? {
    back: gettext("%s-band boshlang'ich matnga qaytarildi."),
    allBack: gettext("Boshlang'ich matnga qaytarilsinmi?"),
    allBackText: gettext("Hamma bo'lim, band, jadval ustuni va oxirgi bo'lim qatorlari saytning boshlang'ich shartnomasidagidek bo'ladi. “Saqlash” tugmasini bosmaguningizcha shablon o'zgarmaydi."),
    missing: gettext("Shablondan olib tashlangan boshlang'ich bandlar"),
  } : {
    back: gettext('%s-band shablonga qaytarildi.'),
    allBack: gettext('Shablonga qaytarilsinmi?'),
    allBackText: gettext("Hamma bo'lim, band, jadval ustuni va oxirgi bo'lim qatorlari tashkilot shablonidagidek bo'ladi. “Saqlash” tugmasini bosmaguningizcha shartnoma o'zgarmaydi."),
    missing: gettext("Shablonda bor, bu shartnomada yo'q bandlar"),
  };
  const still = matchMedia('(prefers-reduced-motion: reduce)');

  const allSections = () => [...sections.querySelectorAll('[data-section]')];
  const allTitles = () => [...form.querySelectorAll('.section-title')]; // with that of the last section, rows.js
  const allPoints = (scope = sections) => [...scope.querySelectorAll('[data-point]')];
  const textOf = (point) => point.querySelector('.editor-text');
  const copyOf = (id) => document.getElementById(id).content.firstElementChild.cloneNode(true);
  const say = (words) => { document.getElementById('said').textContent = words; };
  const isEmpty = (text) => !text.textContent.trim();

  /* The browser writes "<br>" and "&nbsp;" in its own way, so compare what it makes of both texts. */
  const inBrowser = (html) => { const box = document.createElement('div'); box.innerHTML = html; return box.innerHTML; };
  const strip = (html) => html.replace(/(<br>|\s|&nbsp;)+$/, '').trim();
  const standardTexts = Object.fromEntries(Object.entries(standard.clauses).map(([key, html]) => [key, strip(inBrowser(html))]));

  /* ---- Numbers ---- */
  const FIRST = 2; // section 1 is the table of goods
  function number() {
    const rows = allSections();
    const points = allPoints();
    rows.forEach((section, i) => {
      const own = i + FIRST;
      section.dataset.no = own;
      section.querySelector('.section-no').textContent = `${own}.`;
      section.querySelector('.section-title').setAttribute('aria-label', interpolate(gettext("%s-bo'lim sarlavhasi"), [own]));
      section.querySelector('[data-do="section-up"]').disabled = i === 0;
      section.querySelector('[data-do="section-down"]').disabled = i === rows.length - 1;
      allPoints(section).forEach((point, k) => {
        point.dataset.no = `${own}.${k + 1}`;
        point.querySelector('.point-no').textContent = `${point.dataset.no}.`;
        textOf(point).setAttribute('aria-label', interpolate(gettext('%s-band matni'), [point.dataset.no]));
      });
    });
    points.forEach((point, i) => {
      point.querySelector('[data-do="up"]').disabled = i === 0 && point.closest('[data-section]') === rows[0];
      point.querySelector('[data-do="down"]').disabled = i === points.length - 1 && point.closest('[data-section]') === rows.at(-1);
    });
    document.getElementById('last-number').textContent = rows.length + FIRST;
  }

  /* ---- "2.1-банд" inside a text: remember which point it means ---- */
  const REFERENCE = /(?<![\d.])(\d+\.\d+)(?=[\s\u00a0]?-?[\s\u00a0]?(?:банд|band))/gi;
  const meant = new WeakMap(); // point -> [{ no, target }] in the order of the text
  const mentions = (point) => [...textOf(point).textContent.matchAll(REFERENCE)];
  const byNumber = (no) => allPoints().find((point) => point.dataset.no === no) || null;

  function readMentions(point) {
    const known = [...(meant.get(point) || [])];
    meant.set(point, mentions(point).map(([, no]) => {
      const at = known.findIndex((entry) => entry.no === no);
      return at < 0 ? { no, target: byNumber(no) } : known.splice(at, 1)[0];
    }));
  }

  function rangeOf(text, start, length) {
    const range = document.createRange();
    const walker = document.createTreeWalker(text, NodeFilter.SHOW_TEXT);
    let seen = 0;
    for (let node = walker.nextNode(), open = false; node; node = walker.nextNode()) {
      const end = seen + node.data.length;
      if (!open && start < end) { range.setStart(node, start - seen); open = true; }
      if (open && start + length <= end) { range.setEnd(node, start + length - seen); return range; }
      seen = end;
    }
    return null;
  }

  /* Texts that still name the old number of a point that moved, or a point that was removed. */
  function wrongMentions() {
    const wrong = [];
    allPoints().forEach((point) => {
      const found = mentions(point);
      (meant.get(point) || []).forEach((entry, i) => {
        if (!entry.target || !found[i]) return;
        if (!entry.target.isConnected && entry.target.dataset.std) { // the same standard point was put back
          const again = sections.querySelector(`[data-point][data-std="${entry.target.dataset.std}"]`);
          if (again) entry.target = again;
        }
        const now = entry.target.isConnected ? entry.target.dataset.no : null;
        if (now !== entry.no) wrong.push({ point, entry, now, match: found[i] });
      });
    });
    return wrong;
  }

  const refs = document.getElementById('refs');
  function showReferences() {
    const wrong = wrongMentions();
    refs.hidden = !wrong.length;
    if (window.CSS?.highlights) {
      CSS.highlights.set('old-number', new Highlight(...wrong.map(({ point, match }) => rangeOf(textOf(point), match.index, match[1].length)).filter(Boolean)));
    }
    if (!wrong.length) { refs.replaceChildren(); return; }
    const moved = wrong.filter(({ now }) => now);
    const list = el('ul', {}, ...wrong.map(({ point, entry, now }) => {
      const go = el('button', { type: 'button', textContent: interpolate(gettext('%s-band'), [point.dataset.no]) });
      go.addEventListener('click', () => show(point));
      // The point's own number is a button, so the sentence is cut at its place.
      const [before, after] = (now
        ? interpolate(gettext('{point} matnida %(old)s-band yozilgan, u endi %(now)s-band.'), { old: entry.no, now }, true)
        : interpolate(gettext("{point} matnida %(old)s-band yozilgan, u o'chirilgan."), { old: entry.no }, true)).split('{point}');
      return el('li', {}, before, go, after);
    }));
    const fix = moved.length ? el('button', { type: 'button', className: 'btn btn-primary btn-sm', textContent: gettext('Raqamlarni yangilash') }) : null;
    fix?.addEventListener('click', updateNumbers);
    refs.replaceChildren(el('div', {}, el('b', { textContent: gettext('Matn ichidagi band raqamlarini tekshiring') }), list), ...(fix ? [fix] : []));
  }

  function updateNumbers() {
    const wrong = wrongMentions().filter(({ now }) => now);
    // From the end of each text, so that the earlier places stay where they were found.
    [...wrong].reverse().forEach(({ point, entry, now, match }) => {
      const range = rangeOf(textOf(point), match.index, match[1].length);
      const node = range.startContainer;
      const at = range.startOffset;
      if (node === range.endContainer) node.replaceData(at, match[1].length, now);
      else { range.deleteContents(); range.insertNode(document.createTextNode(now)); }
      entry.no = now;
    });
    window.RS.touch();
    changed();
    toast(interpolate(gettext('%s ta joyda band raqami yangilandi.'), [wrong.length]), 'success');
  }

  /* ---- After every change ---- */
  function markChanged(point) {
    const own = standardTexts[point.dataset.std];
    const differs = own !== undefined && strip(textOf(point).innerHTML) !== own;
    point.classList.toggle('is-changed', differs);
    point.querySelector('[data-if-changed]').hidden = !differs;
  }
  function changed() {
    number();
    showReferences();
  }

  /* Move things smoothly from where they were. */
  function animate(change) {
    const parts = [...sections.querySelectorAll('.point, .section-head, .points-gone')];
    const places = still.matches ? null : new Map(parts.map((part) => [part, part.getBoundingClientRect().top]));
    change();
    window.RS.touch();
    changed();
    places?.forEach((top, part) => {
      if (!part.isConnected) return;
      const by = top - part.getBoundingClientRect().top;
      if (by && Math.abs(by) < 2000) part.animate([{ transform: `translateY(${by}px)` }, { transform: 'none' }], { duration: 260, easing: 'cubic-bezier(.2, .7, .2, 1)' });
    });
  }

  function show(point, cursor = true) {
    point.scrollIntoView({ block: 'center', behavior: still.matches ? 'auto' : 'smooth' });
    if (cursor) textOf(point).focus({ preventScroll: true });
  }

  function fit(title) { title.style.height = 'auto'; title.style.height = `${title.scrollHeight}px`; }

  function newPoint(html = '', std = '') {
    const point = copyOf('new-point');
    point.dataset.std = std;
    textOf(point).innerHTML = html;
    return point;
  }
  function insert(point, place) {
    animate(() => place(point));
    readMentions(point);
    markChanged(point);
    showReferences();
    show(point);
    say(interpolate(gettext("%s-band qo'shildi."), [point.dataset.no]));
  }

  /* A removed part leaves a line with a way back until the page is closed. */
  function remove(part, words) {
    const back = el('button', { type: 'button', className: 'btn btn-link btn-sm', textContent: gettext('Qaytarish') });
    const gone = el('div', { className: 'points-gone', lang: document.documentElement.lang }, icon('trash'), el('span', { textContent: words }), back);
    back.addEventListener('click', () => {
      animate(() => gone.replaceWith(part));
      (part.matches('[data-point]') ? textOf(part) : part.querySelector('.section-title')).focus();
    });
    animate(() => part.replaceWith(gone));
    back.focus();
    say(words);
  }

  const nowPoint = (point) => interpolate(gettext('Bu endi %s-band.'), [point.dataset.no]);
  const ACTIONS = {
    up(point) {
      const list = allPoints();
      const section = point.closest('[data-section]');
      const above = list[list.indexOf(point) - 1];
      if (above && above.closest('[data-section]') === section) above.before(point);
      else allSections()[allSections().indexOf(section) - 1].querySelector('[data-points]').append(point);
    },
    down(point) {
      const list = allPoints();
      const section = point.closest('[data-section]');
      const below = list[list.indexOf(point) + 1];
      if (below && below.closest('[data-section]') === section) below.after(point);
      else allSections()[allSections().indexOf(section) + 1].querySelector('[data-points]').prepend(point);
    },
    'section-up'(section) { allSections()[allSections().indexOf(section) - 1].before(section); },
    'section-down'(section) { allSections()[allSections().indexOf(section) + 1].after(section); },
  };

  form.addEventListener('click', (event) => {
    const button = event.target.closest('[data-do]');
    if (!button) return;
    const what = button.dataset.do;
    const point = button.closest('[data-point]');
    const section = button.closest('[data-section]');
    if (ACTIONS[what]) {
      const part = point || section;
      animate(() => ACTIONS[what](part));
      // Keep the button under the finger, so that it can be pressed again.
      (button.disabled ? button.parentElement.querySelector('button:not(:disabled)') : button).focus({ preventScroll: true });
      part.scrollIntoView({ block: 'nearest', behavior: still.matches ? 'auto' : 'smooth' });
      say(point ? nowPoint(point) : interpolate(gettext("Bu endi %s-bo'lim."), [section.dataset.no]));
    } else if (what === 'remove') {
      remove(point, interpolate(gettext("%s-band o'chirildi."), [point.dataset.no]));
    } else if (what === 'section-remove') {
      remove(section, interpolate(gettext("%s-bo'lim o'chirildi."), [section.dataset.no]));
    } else if (what === 'add') {
      insert(newPoint(), (fresh) => section.querySelector('[data-points]').append(fresh));
    } else if (what === 'add-below') {
      insert(newPoint(), (fresh) => point.after(fresh));
    } else if (what === 'add-section') {
      const fresh = copyOf('new-section');
      fresh.querySelector('[data-points]').append(newPoint());
      animate(() => sections.append(fresh));
      fresh.scrollIntoView({ block: 'center', behavior: still.matches ? 'auto' : 'smooth' });
      fresh.querySelector('.section-title').focus({ preventScroll: true });
    } else if (what === 'standard') {
      textOf(point).innerHTML = standard.clauses[point.dataset.std];
      window.RS.touch();
      readMentions(point);
      markChanged(point);
      showReferences();
      toast(interpolate(WORDS.back, [point.dataset.no]), 'success');
    } else if (what === 'keep') {
      keep(point);
    } else if (what === 'pick') {
      openPicker(section);
    }
  });

  form.addEventListener('input', (event) => {
    const point = event.target.closest('[data-point]');
    if (point) {
      point.classList.remove('is-empty');
      readMentions(point);
      markChanged(point);
      showReferences();
    } else if (event.target.matches('.section-title')) {
      event.target.value = event.target.value.replace(/\n+/g, ' ');
      event.target.classList.remove('is-empty');
      fit(event.target);
    }
  });
  form.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && event.target.matches('.section-title')) event.preventDefault();
    const point = event.target.closest('[data-point]');
    const what = event.altKey && { ArrowUp: 'up', ArrowDown: 'down' }[event.key];
    if (!point || !what) return;
    event.preventDefault();
    const button = point.querySelector(`[data-do="${what}"]`);
    if (button.disabled) return;
    animate(() => ACTIONS[what](point));
    show(point);
    say(nowPoint(point));
  });

  /* ---- The whole standard text ---- */
  document.getElementById('all-standard').addEventListener('click', async () => {
    const agreed = await ask({
      title: WORDS.allBack, button: gettext('Qaytarish'), text: WORDS.allBackText,
    });
    if (!agreed) return;
    animate(() => sections.replaceChildren(...standard.sections.map((row) => {
      const section = copyOf('new-section');
      section.dataset.std = row.std;
      section.querySelector('.section-title').value = row.header;
      section.querySelector('[data-points]').append(...row.clauses.map((key) => newPoint(standard.clauses[key], key)));
      return section;
    })));
    form.dispatchEvent(new Event('put-back')); // the table and the last section, rows.js
    start();
  });

  /* ---- Saved texts ---- */
  const token = () => form.elements.csrfmiddlewaretoken.value;
  async function send(url, fields = {}) {
    const body = new FormData();
    Object.entries(fields).forEach(([name, value]) => body.set(name, value));
    const response = await fetch(url, { method: 'POST', body, headers: { 'X-CSRFToken': token() } });
    if (response.redirected) throw new Error(gettext("Tizimga qayta kiring. Matnni yo'qotmaslik uchun buni yangi oynada qiling."));
    return response;
  }
  const failed = (error) => toast(error instanceof TypeError ? gettext("Server javob bermadi. Internetni tekshiring.") : error.message, 'danger');

  async function keep(point) {
    if (isEmpty(textOf(point))) { toast(gettext("Band bo'sh, avval matn yozing."), 'warning'); return; }
    try {
      const response = await send(form.dataset.keep, { text: textOf(point).innerHTML });
      const clause = await response.json();
      if (!response.ok) throw new Error(clause.message);
      saved = [clause, ...saved.filter(({ id }) => id !== clause.id)];
      toast(gettext("Tayyor bandlarga saqlandi. Uni boshqa shartnomaga ham qo'shishingiz mumkin."), 'success');
    } catch (error) { failed(error); }
  }

  const picker = document.getElementById('picker');
  const find = picker.querySelector('input');
  let pickFor = null;
  function openPicker(section) {
    pickFor = section;
    find.value = '';
    fillPicker();
    picker.showModal();
  }
  function choice(html, title, std, id) {
    const words = el('div', { lang: 'uz-Cyrl', className: 'choice-text' });
    words.innerHTML = html;
    const take = el('button', { type: 'button', className: 'choice' }, title ? el('b', { textContent: title }) : null, words);
    take.addEventListener('click', () => {
      picker.close();
      insert(newPoint(html, std), (fresh) => pickFor.querySelector('[data-points]').append(fresh));
    });
    const row = el('div', { className: 'choice-row' }, take);
    if (id) {
      const forget = el('button', { type: 'button', className: 'choice-forget', title: gettext("Ro'yxatdan o'chirish"), ariaLabel: gettext("Ro'yxatdan o'chirish") }, icon('trash'));
      forget.addEventListener('click', async () => {
        if (!forget.dataset.sure) { // the second press deletes
          forget.dataset.sure = '1';
          forget.replaceChildren(gettext("O'chirilsinmi?"));
          return;
        }
        try {
          const response = await send(form.dataset.forget.replace('/0/', `/${id}/`));
          if (!response.ok) throw new Error(gettext("O'chirib bo'lmadi. Qayta urinib ko'ring."));
          saved = saved.filter((clause) => clause.id !== id);
          fillPicker();
        } catch (error) { failed(error); }
      });
      row.append(forget);
    }
    return row;
  }
  function fillPicker() {
    const wanted = find.value.trim().toLowerCase();
    const used = new Set(allPoints().map((point) => point.dataset.std));
    const matches = (row) => row.textContent.toLowerCase().includes(wanted);
    const own = saved.map(({ id, html }) => choice(html, '', '', id)).filter(matches);
    const rest = Object.entries(standard.clauses).filter(([key]) => !used.has(key)).map(([key, html]) => choice(html, '', key)).filter(matches);
    const body = [];
    if (own.length) body.push(el('h3', { textContent: gettext('Saqlangan bandlar') }), ...own);
    if (rest.length) body.push(el('h3', { textContent: WORDS.missing }), ...rest);
    if (!body.length) {
      body.push(el('p', { className: 'muted', textContent: wanted ? gettext('Hech narsa topilmadi.')
        : gettext("Hali tayyor band yo'q. Band yonidagi uch nuqtani bosib, “Tayyor bandlarga saqlash”ni tanlang. Shunda uni boshqa shartnomalarga ham qo'sha olasiz.") }));
    }
    picker.querySelector('.sheet-body').replaceChildren(...body);
  }
  find.addEventListener('input', fillPicker);

  /* ---- Preview ---- */
  const preview = document.getElementById('preview-dialog');
  const previewButton = document.getElementById('preview');
  previewButton.addEventListener('click', async () => {
    if (!complete()) return;
    previewButton.disabled = true;
    try {
      const response = await send(form.dataset.preview, Object.fromEntries(new FormData(form))); // with the table and the last section, rows.js
      if (!response.ok) throw new Error((await response.json().catch(() => ({}))).message || gettext("Ko'rsatib bo'lmadi. Qayta urinib ko'ring."));
      const body = preview.querySelector('.sheet-body');
      body.innerHTML = await response.text(); // our own page part, cleaned by the server
      preview.showModal();
      body.scrollTop = 0;
    } catch (error) { failed(error); }
    previewButton.disabled = false;
  });
  [preview, picker].forEach((dialog) => dialog.addEventListener('click', (event) => {
    if (event.target === dialog || event.target.closest('[data-close]')) dialog.close();
  }));

  /* ---- Saving ---- */
  function collect() {
    return JSON.stringify(allSections().map((section) => ({
      header: section.querySelector('.section-title').value,
      std: section.dataset.std || null,
      clauses: allPoints(section).map((point) => ({ text: textOf(point).innerHTML, std: point.dataset.std || null })),
    })));
  }
  function complete() {
    const titles = allTitles().filter((title) => !title.value.trim());
    const texts = allPoints().map(textOf).filter(isEmpty);
    const bare = allSections().filter((section) => !allPoints(section).length);
    titles.forEach((title) => title.classList.add('is-empty'));
    texts.forEach((text) => text.closest('[data-point]').classList.add('is-empty'));
    const first = titles[0] || texts[0];
    if (first) {
      first.scrollIntoView({ block: 'center' });
      first.focus({ preventScroll: true });
      toast(titles[0] ? gettext("Bo'lim sarlavhasini yozing.")
        : interpolate(gettext("%s-band bo'sh. Matn yozing yoki bandni o'chiring."), [texts[0].closest('[data-point]').dataset.no]), 'danger');
      return false;
    }
    if (bare.length || !allSections().length) {
      bare[0]?.scrollIntoView({ block: 'center' });
      toast(bare.length ? interpolate(gettext("%s-bo'limda band yo'q. Band qo'shing yoki bo'limni o'chiring."), [bare[0].dataset.no])
        : gettext("Shartnomada kamida bitta bo'lim bo'lishi kerak."), 'danger');
      return false;
    }
    return window.RS.rowsComplete();
  }
  let sure = false;
  form.addEventListener('submit', async (event) => {
    if (!complete()) { event.preventDefault(); return; }
    if (sure || !wrongMentions().length) return;
    event.preventDefault();
    sure = await ask({
      title: gettext('Band raqamlari eski qolgan'), button: gettext('Baribir saqlash'),
      text: gettext("Ba'zi bandlarning matnida boshqa bandning eski raqami yozilgan. Ortga qaytib, “Raqamlarni yangilash” tugmasini bosishingiz mumkin."),
    });
    if (sure) form.requestSubmit();
  });
  form.addEventListener('formdata', (event) => event.formData.set('sections', collect()));

  function start() {
    number();
    allPoints().forEach((point) => { readMentions(point); markChanged(point); });
    showReferences();
    allTitles().forEach(fit);
  }
  start();
  document.fonts?.ready.then(() => allTitles().forEach(fit));
  if (form.hasAttribute('data-unsaved')) window.RS.touch();
}());
