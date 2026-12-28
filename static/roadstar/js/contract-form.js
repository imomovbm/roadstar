/* Contract form: product rows, running total, client search, and a draft that
   survives an error from the server. The form of an additional agreement uses
   the product rows too, see agreement-form.js. */
(function () {
  'use strict';

  const { money, toNumber, el, toast } = window.RS;
  const form = document.getElementById('contract-form');
  const container = document.getElementById('item-container');
  const template = document.getElementById('item-template');
  const products = JSON.parse(document.getElementById('products-data').textContent);
  const byId = new Map(products.map((product) => [String(product.id), product]));

  /* ---- Product rows ---- */
  const rows = () => Array.from(container.querySelectorAll('.item-row'));

  const extras = (row) => [...row.querySelectorAll('.item-extra input')]; // the table's own columns, contracts/columns.py

  function setCost(row, value) {
    const cost = row.querySelector('.cost-input');
    cost.value = value === null || value === undefined ? '' : String(value);
    cost.dispatchEvent(new Event('input', { bubbles: true }));
  }

  function prepare(row) {
    const select = row.querySelector('.product-select');
    new window.TomSelect(select, {
      options: products.map((product) => ({ ...product })), // Tom Select keeps its <option> in them, so rows must not share them
      items: select.value ? [select.value] : [],
      valueField: 'id',
      labelField: 'name',
      searchField: ['name', 'code'],
      sortField: [{ field: '$score' }, { field: '$order' }],
      maxOptions: 60,
      refreshThrottle: 0, // Enter right after typing must pick the product just typed
      placeholder: gettext('Mahsulotni tanlang'),
      onType(text) { this.wrapper.classList.toggle('is-typing', Boolean(text)); },
      onDropdownClose() { this.wrapper.classList.remove('is-typing'); },
      onBlur() { this.wrapper.classList.remove('is-typing'); },
      onItemAdd(id) {
        const cost = row.querySelector('.cost-input');
        const isEmpty = !cost.value;
        const isDefault = cost.dataset.filled === cost.value;
        if (!isEmpty && !isDefault) return; // a price typed by hand stays
        setCost(row, byId.get(String(id))?.cost);
        cost.dataset.filled = cost.value;
      },
      render: {
        option: (data, escape) => `<div class="d-flex justify-content-between gap-3"><span>${escape(data.name)}${data.code ? ` <small>${escape(data.code)}</small>` : ''}</span><span class="nowrap">${data.cost ? money(data.cost) : ''}</span></div>`,
        no_results: () => `<div class="no-results">${gettext('Mahsulot topilmadi')}</div>`,
      },
    });
  }

  function addRow(values) {
    const row = template.content.firstElementChild.cloneNode(true);
    if (values) {
      const product = byId.get(String(values.id));
      if (product) row.querySelector('.product-select').append(new Option(product.name, product.id, true, true));
    } else {
      row.classList.add('is-new');
    }
    container.append(row);
    prepare(row);
    if (values) {
      row.querySelector('.amount-input').value = values.amount;
      row.querySelector('.note-input').value = values.note || '';
      extras(row).forEach((input) => { input.value = values.extras?.[input.name] || ''; });
      setCost(row, values.cost);
    }
    refresh();
    return row;
  }

  function replaceRows(values) {
    rows().forEach((row) => { row.querySelector('.product-select').tomselect.destroy(); row.remove(); });
    values.forEach(addRow);
    refresh();
  }

  function refresh() {
    let total = 0;
    let count = 0;
    rows().forEach((row, index, all) => {
      const amount = toNumber(row.querySelector('.amount-input').value);
      const sum = toNumber(row.querySelector('.cost-input').value) * amount;
      row.querySelector('.item-index').textContent = index + 1;
      row.querySelector('.row-sum').textContent = money(sum);
      row.querySelector('.remove-item-btn').disabled = all.length === 1;
      if (row.querySelector('.product-select').value) count += amount;
      total += sum;
    });
    const net = total / 1.12;
    document.getElementById('sum-count').textContent = interpolate(gettext('%s ta'), [money(count)]);
    document.getElementById('sum-net').textContent = money(net);
    document.getElementById('sum-vat').textContent = money(total - net);
    document.getElementById('sum-total').textContent = money(total);
    form.dispatchEvent(new CustomEvent('goods', { detail: total })); // for agreement-form.js
  }

  rows().forEach(prepare);
  document.getElementById('add-item').addEventListener('click', () => {
    addRow().querySelector('.product-select').tomselect.focus();
  });
  container.addEventListener('click', (event) => {
    const button = event.target.closest('.remove-item-btn');
    if (!button || rows().length === 1) return;
    const row = button.closest('.item-row');
    row.querySelector('.product-select').tomselect.destroy();
    row.remove();
    refresh();
  });
  container.addEventListener('input', refresh);
  container.addEventListener('change', refresh);
  // Enter in a price, an amount or a note adds the next product instead of sending the form.
  container.addEventListener('keydown', (event) => {
    if (event.key !== 'Enter' || !event.target.matches('.cost-input, .amount-input, .item-more input')) return;
    event.preventDefault();
    if (event.target.closest('.item-row') === rows().at(-1)) document.getElementById('add-item').click();
  });

  /* ---- Finding an existing client ---- */
  const search = document.getElementById('client-search');
  const isEdit = Boolean(search?.dataset.clientUrl);
  const field = (id) => document.getElementById(id);

  function choose(client) {
    if (isEdit) {
      field(form.dataset.kind === 'person' ? 'person_id' : 'client_id').value = client.id;
      field('chosen-name').textContent = client.name;
      field('chosen-text').textContent = [client.tin && `${gettext('INN')} ${client.tin}`, client.phone].filter(Boolean).join(', ');
      field('chosen-link').href = search.dataset.clientUrl.replace('/0/', `/${client.id}/`);
      return;
    }
    // The lookup button finds the client by number and fills every field.
    const number = form.dataset.kind === 'company' ? 'tin_number' : 'pinfl_number';
    field(number).value = form.dataset.kind === 'company' ? client.tin : client.pinfl;
    field(number).dispatchEvent(new Event('input', { bubbles: true }));
    field('fetch-btn').click();
  }

  if (search) new window.TomSelect(search, { // an additional agreement keeps the client of its contract
    valueField: 'id',
    labelField: 'name',
    searchField: [], // the server has already searched
    maxItems: 1,
    placeholder: search?.getAttribute('placeholder'),
    shouldLoad: (query) => query.trim().length > 1,
    loadThrottle: 220,
    refreshThrottle: 0,
    onType() { this.clearOptions(); }, // never offer the clients of the previous search
    load(query, done) {
      fetch(`${search.dataset.url}?kind=${search.dataset.options}&q=${encodeURIComponent(query)}`)
        .then((response) => response.json()).then((data) => done(data.results)).catch(() => done());
    },
    onItemAdd(id) { choose(this.options[id]); this.blur(); },
    render: {
      option: (data, escape) => `<div class="with-kind"><span class="kind kind-${escape(data.kind)}"><i class="bi bi-${escape(data.icon)}" aria-hidden="true"></i></span>${escape(data.name)}<br><small>${escape([data.tin && `${gettext('INN')} ${data.tin}`, data.pinfl && `${gettext('JSHSHIR')} ${data.pinfl}`, data.phone].filter(Boolean).join(', '))}</small></div>`,
      no_results: () => `<div class="no-results">${gettext("Bunday mijoz topilmadi. Ma'lumotlarni quyida kiriting.")}</div>`,
      not_loading: () => null,
      loading: () => `<div class="spinner">${gettext('Qidirilmoqda…')}</div>`,
    },
  });

  /* ---- Draft: the server answers an error with an empty form, so put the values back ---- */
  const DRAFT = `rs-draft:${form.getAttribute('action')}`;
  const skipped = ['csrfmiddlewaretoken', 'department', 'product[]', 'cost[]', 'amount[]', 'note[]'];

  const readRows = () => rows().map((row) => ({
    id: row.querySelector('.product-select').value,
    cost: row.querySelector('.cost-input').value,
    amount: row.querySelector('.amount-input').value,
    note: row.querySelector('.note-input').value,
    extras: Object.fromEntries(extras(row).map((input) => [input.name, input.value])),
  }));

  function saveDraft() {
    const data = new FormData(form);
    const fields = Array.from(data.entries()).filter(([name]) => !skipped.includes(name) && !name.startsWith('extra-'));
    const items = readRows();
    try { sessionStorage.setItem(DRAFT, JSON.stringify({ fields, items })); } catch { /* storage is off */ }
  }
  function restoreDraft() {
    let draft;
    try { draft = JSON.parse(sessionStorage.getItem(DRAFT)); sessionStorage.removeItem(DRAFT); } catch { /* storage is off */ }
    if (!draft || !document.querySelector('[data-message="danger"]')) return;
    draft.fields.forEach(([name, value]) => {
      const input = form.elements[name];
      if (input && input.type !== 'checkbox') input.value = value;
    });
    const publicBox = form.elements.is_public;
    if (publicBox) publicBox.checked = draft.fields.some(([name]) => name === 'is_public');
    replaceRows(draft.items);
    toast(gettext("Kiritgan ma'lumotlaringiz tiklandi."), 'info');
  }
  form.addEventListener('submit', saveDraft);
  window.RS.goods = { read: readRows, replace: replaceRows };
  restoreDraft();
  refresh();

  document.getElementById('clear-form')?.addEventListener('click', async () => {
    if (await window.RS.ask({ title: gettext('Formani tozalash'), text: gettext("Kiritilgan barcha ma'lumotlar o'chadi."), button: gettext('Tozalash'), tone: 'danger' })) {
      window.RS.leaving = true;
      location.href = location.pathname;
    }
  });
}());
