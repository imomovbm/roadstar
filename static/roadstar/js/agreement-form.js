/* Form of an additional agreement. contract-form.js runs the product rows; here the page says whether the table
 * differs from the one in force, and shows the text of a point once it is ticked. Only ticked points are sent.
 */
(function () {
  'use strict';

  const { money, toNumber } = window.RS;
  const form = document.getElementById('contract-form');
  const before = JSON.parse(document.getElementById('goods-before').textContent);
  const state = document.getElementById('goods-state');
  const back = document.getElementById('goods-back');
  const byId = (id) => document.getElementById(id);

  /* ---- The product table ---- */
  const same = (row, old) => String(row.id) === String(old.id) && toNumber(row.cost) === toNumber(old.cost ?? 0)
    && toNumber(row.amount) === toNumber(old.amount ?? 0) && row.note.trim() === (old.note || '')
    && Object.entries(row.extras).every(([name, text]) => text.trim() === (old.extras[name] || ''));

  function compare(total) {
    const rows = window.RS.goods.read();
    const changed = rows.length !== before.length || rows.some((row, index) => !same(row, before[index]));
    state.textContent = changed ? state.dataset.new : state.dataset.same;
    state.classList.toggle('is-new', changed);
    back.hidden = !changed || !before.length;
    const difference = total - Number(byId('sum-before').dataset.value);
    byId('sum-change').textContent = (difference > 0 ? '+' : '') + money(difference);
  }
  form.addEventListener('goods', (event) => compare(event.detail));
  back.addEventListener('click', () => {
    window.RS.goods.replace(before);
    byId('add-item').focus();
  });
  window.RS.goods.replace(window.RS.goods.read()); // compares once

  /* ---- The points ---- */
  const bar = byId('clause-bar');
  const showBar = () => { bar.hidden = !form.querySelector('.clause-change input:checked'); };
  form.addEventListener('change', (event) => {
    const box = event.target.closest('.clause-change input');
    if (!box) return;
    const text = byId(box.getAttribute('aria-controls'));
    text.hidden = !box.checked;
    if (box.checked) text.dataset.name = text.dataset.fieldName; else delete text.dataset.name;
    showBar();
    if (box.checked) text.focus();
  });
  showBar();
}());
