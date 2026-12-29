/* The two lists of the points editor: the columns of the product table (contracts/_columns.html) and the lines
 * of the last section, with the details of the two sides (contracts/_sides.html). Both are added, removed,
 * moved and named, and each row shows a kind of data of its own. Above each list is a sample of the result.
 * Nothing is stored before "Saqlash" (contracts/columns.py, contracts/parties.py).
 */
(function () {
  'use strict';

  const { el, icon, toast } = window.RS;
  const form = document.getElementById('points');
  const data = (id) => JSON.parse(document.getElementById(id).textContent);

  function button(what, name, label) {
    return el('button', { type: 'button', title: label, ariaLabel: label, value: what }, icon(name));
  }

  /* One list. `kinds` is what a row can show, each once: [{ key, name, title }]. `keep` can't be removed or changed. */
  function editor({ list, add, kinds, keep, words, draw }) {
    const byKey = Object.fromEntries(kinds.map((kind) => [kind.key, kind]));
    const rows = () => [...list.children];
    const keyOf = (row) => row.querySelector('select').value;
    const read = () => rows().map((row) => ({ data: keyOf(row), title: row.querySelector('input').value.trim() }));

    function newRow({ data: key, title }) {
      const row = el('li', { className: 'column-row' });
      const input = el('input', { type: 'text', className: 'form-control form-control-sm', value: title, maxLength: 100, lang: 'uz-Cyrl', placeholder: words.name, autocomplete: 'off' });
      const select = el('select', { className: 'form-select form-select-sm' }, ...kinds.map((kind) => el('option', { value: kind.key, textContent: kind.name })));
      select.value = key;
      row.append(el('span', { className: 'column-no', ariaHidden: 'true' }), input, select, el('div', { className: 'point-tools' },
        button('up', 'arrow-up', words.up), button('down', 'arrow-down', words.down), button('remove', 'trash', words.remove)));
      row.dataset.was = key;
      return row;
    }

    function refresh() {
      const all = rows();
      const used = new Set(all.map(keyOf));
      all.forEach((row, i) => {
        const [up, down, remove] = row.querySelectorAll('.point-tools button');
        const select = row.querySelector('select');
        const kept = keyOf(row) === keep;
        row.querySelector('.column-no').textContent = `${i + 1}.`;
        row.querySelector('input').setAttribute('aria-label', interpolate(words.nameOf, [i + 1]));
        select.setAttribute('aria-label', interpolate(words.shows, [i + 1]));
        select.disabled = kept;
        [...select.options].forEach((option) => { option.disabled = option.value !== select.value && used.has(option.value); });
        up.disabled = i === 0;
        down.disabled = i === all.length - 1;
        remove.disabled = kept || all.length === 1;
        if (kept) remove.title = words.kept;
      });
      add.disabled = all.length === kinds.length;
      draw(read());
    }

    function show(next) {
      list.replaceChildren(...next.map(newRow));
      refresh();
    }

    function changed() {
      window.RS.touch();
      refresh();
    }

    list.addEventListener('click', (event) => {
      const pressed = event.target.closest('.point-tools button');
      if (!pressed) return;
      const row = pressed.closest('.column-row');
      if (pressed.value === 'remove') {
        const next = row.nextElementSibling || row.previousElementSibling;
        row.remove();
        changed();
        next.querySelector('input').focus();
        return;
      }
      if (pressed.value === 'up') row.previousElementSibling.before(row);
      else row.nextElementSibling.after(row);
      changed();
      (pressed.disabled ? row.querySelector('.point-tools button:not(:disabled)') : pressed).focus({ preventScroll: true });
    });
    list.addEventListener('input', (event) => {
      event.target.classList.remove('is-invalid');
      if (event.target.matches('input')) draw(read());
    });
    list.addEventListener('change', (event) => {
      if (!event.target.matches('select')) return;
      const row = event.target.closest('.column-row');
      const input = row.querySelector('input');
      // A title that nobody typed follows the choice.
      if (!input.value.trim() || input.value === byKey[row.dataset.was].title) input.value = byKey[keyOf(row)].title;
      row.dataset.was = keyOf(row);
      changed();
    });
    add.addEventListener('click', () => {
      const used = new Set(rows().map(keyOf));
      const { key, title } = kinds.find((kind) => !used.has(kind.key));
      const row = newRow({ data: key, title });
      list.append(row);
      changed();
      row.querySelector('select').focus();
    });

    function complete() {
      const empty = rows().map((row) => row.querySelector('input')).filter((input) => !input.value.trim());
      if (!empty.length) return true;
      list.closest('details').open = true;
      empty.forEach((input) => input.classList.add('is-invalid'));
      empty[0].scrollIntoView({ block: 'center' });
      empty[0].focus({ preventScroll: true });
      toast(words.missing, 'danger');
      return false;
    }

    return { show, read, complete };
  }

  /* ---- The table of products ---- */
  const table = data('columns-data');
  const kindOf = Object.fromEntries(table.data.map((kind) => [kind.key, kind]));
  const columns = editor({
    list: document.getElementById('columns'),
    add: document.getElementById('add-column'),
    kinds: table.data,
    keep: 'name', // every table names its products
    words: {
      name: gettext('Ustun nomi'), nameOf: gettext('%s-ustun nomi'), shows: gettext('%s-ustunda nima chiqadi'),
      up: gettext('Ustunni oldinga surish'), down: gettext('Ustunni keyinga surish'), remove: gettext("Ustunni o'chirish"),
      kept: gettext("Mahsulot nomi har doim bo'ladi"), missing: gettext('Jadval ustuniga nom yozing.'),
    },
    draw(now) {
      document.getElementById('columns-sample').replaceChildren(
        el('thead', {}, el('tr', {}, ...now.map(({ title }) => el('th', { textContent: title || '…' })))),
        el('tbody', {}, el('tr', {}, ...now.map(({ data: key }) => el('td', { textContent: kindOf[key].sample, className: `is-${key} to-${kindOf[key].align}` })))));
    },
  });

  /* ---- The last section ---- */
  const parties = data('parties-data');
  const heading = document.getElementById('parties-heading');
  const lines = editor({
    list: document.getElementById('party-lines'),
    add: document.getElementById('add-party-line'),
    kinds: parties.data,
    words: {
      name: gettext('Qator nomi'), nameOf: gettext('%s-qator nomi'), shows: gettext('%s-qatorda nima chiqadi'),
      up: gettext('Qatorni yuqoriga surish'), down: gettext('Qatorni pastga surish'), remove: gettext("Qatorni o'chirish"),
      missing: gettext('Qatorga nom yozing.'),
    },
    draw(now) {
      document.getElementById('parties-sample').replaceChildren(...parties.sides.map((side) => el('div', {},
        el('strong', { textContent: side.title }), el('strong', { textContent: side.name }),
        ...now.filter(({ data: key }) => key in side.values)
          .map(({ data: key, title }) => el('div', {}, el('b', { textContent: `${title || '…'}: ` }), side.values[key])))));
    },
  });

  /* The other half of the page, points.js, sends the form and puts the standard back. */
  form.addEventListener('put-back', () => {
    columns.show(table.standard);
    lines.show(parties.standard.lines);
    heading.value = parties.standard.heading;
    heading.classList.remove('is-empty');
  });
  form.addEventListener('formdata', (event) => {
    event.formData.set('columns', JSON.stringify(columns.read()));
    event.formData.set('parties', JSON.stringify({ heading: heading.value, lines: lines.read() }));
  });
  window.RS.rowsComplete = () => columns.complete() && lines.complete();

  columns.show(table.now);
  lines.show(parties.now.lines);
}());
