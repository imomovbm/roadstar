/* The columns of the product table, in the points editor of a contract or a template (contracts/_columns.html):
 * add, remove, move and name them, and choose what each one shows. The table above the list is a sample of the
 * result. Nothing is stored before "Saqlash" (contracts/columns.py).
 */
(function () {
  'use strict';

  const { el, icon, toast } = window.RS;
  const form = document.getElementById('points');
  const list = document.getElementById('columns');
  const sample = document.getElementById('columns-sample');
  const addButton = document.getElementById('add-column');
  const { columns, standard, data, most } = JSON.parse(document.getElementById('columns-data').textContent);
  const TEXT = 'text'; // typed by staff for each product; the only one that a table can have more than once
  const NAME = 'name'; // every table names its products
  const byKey = Object.fromEntries(data.map((row) => [row.key, row]));

  const rows = () => [...list.children];
  const keyOf = (row) => row.querySelector('select').value;
  const titleOf = (row) => row.querySelector('input').value.trim();
  const read = () => rows().map((row) => ({ data: keyOf(row), title: titleOf(row), ...(row.dataset.id ? { id: row.dataset.id } : {}) }));

  function button(what, name, label) {
    return el('button', { type: 'button', title: label, ariaLabel: label, value: what }, icon(name));
  }

  function newRow({ data: key, title, id }) {
    const row = el('li', { className: 'column-row' });
    if (id) row.dataset.id = id;
    const input = el('input', { type: 'text', className: 'form-control form-control-sm', value: title, maxLength: 100, lang: 'uz-Cyrl', placeholder: gettext('Ustun nomi'), autocomplete: 'off' });
    const select = el('select', { className: 'form-select form-select-sm' }, ...data.map((option) => el('option', { value: option.key, textContent: option.name })));
    select.value = key;
    row.append(el('span', { className: 'column-no', ariaHidden: 'true' }), input, select, el('div', { className: 'point-tools' },
      button('up', 'arrow-up', gettext('Ustunni oldinga surish')),
      button('down', 'arrow-down', gettext('Ustunni keyinga surish')),
      button('remove', 'trash', gettext("Ustunni o'chirish"))));
    row.dataset.was = key;
    return row;
  }

  /* A product as it will stand in the contract. */
  function drawSample() {
    const now = read();
    sample.replaceChildren(
      el('thead', {}, el('tr', {}, ...now.map(({ title }) => el('th', { textContent: title || '…' })))),
      el('tbody', {}, el('tr', {}, ...now.map(({ data: key }) => el('td', { textContent: byKey[key].sample, className: `is-${key} to-${byKey[key].align}` })))));
  }

  function refresh() {
    const all = rows();
    const used = new Set(all.map(keyOf));
    all.forEach((row, i) => {
      const [up, down, remove] = row.querySelectorAll('.point-tools button');
      const select = row.querySelector('select');
      const isName = keyOf(row) === NAME;
      row.querySelector('.column-no').textContent = `${i + 1}.`;
      row.querySelector('input').setAttribute('aria-label', interpolate(gettext('%s-ustun nomi'), [i + 1]));
      select.setAttribute('aria-label', interpolate(gettext('%s-ustunda nima chiqadi'), [i + 1]));
      select.disabled = isName;
      [...select.options].forEach((option) => { option.disabled = option.value !== TEXT && option.value !== select.value && used.has(option.value); });
      up.disabled = i === 0;
      down.disabled = i === all.length - 1;
      remove.disabled = isName;
      if (isName) remove.title = gettext("Mahsulot nomi har doim bo'ladi");
    });
    addButton.disabled = all.length >= most;
    drawSample();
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
    if (event.target.matches('input')) drawSample();
  });
  list.addEventListener('change', (event) => {
    if (!event.target.matches('select')) return;
    const row = event.target.closest('.column-row');
    const input = row.querySelector('input');
    // A title that nobody typed follows the choice.
    if (!input.value.trim() || input.value === byKey[row.dataset.was].title) input.value = byKey[keyOf(row)].title;
    row.dataset.was = keyOf(row);
    changed();
    if (!input.value) input.focus();
  });
  addButton.addEventListener('click', () => {
    const used = new Set(rows().map(keyOf));
    const key = data.find((row) => row.key !== TEXT && !used.has(row.key))?.key || TEXT;
    const row = newRow({ data: key, title: byKey[key].title });
    list.append(row);
    changed();
    row.querySelector('select').focus();
  });

  /* The other half of the page, points.js, sends the form and puts the standard back. */
  form.addEventListener('put-back', () => show(standard));
  form.addEventListener('formdata', (event) => event.formData.set('columns', JSON.stringify(read())));
  window.RS.columnsComplete = () => {
    const empty = rows().map((row) => row.querySelector('input')).filter((input) => !input.value.trim());
    if (!empty.length) return true;
    list.closest('details').open = true;
    empty.forEach((input) => input.classList.add('is-invalid'));
    empty[0].scrollIntoView({ block: 'center' });
    empty[0].focus({ preventScroll: true });
    toast(gettext('Jadval ustuniga nom yozing.'), 'danger');
    return false;
  };

  show(columns);
}());
