/* The building beside the organisation form. Its sign shows the name while it is typed, "Nima sotadi"
 * chooses the building, and the gate opens step by step as the required fields are filled in.
 */
(function () {
  'use strict';
  const card = document.querySelector('[data-building]');
  const form = document.querySelector('form[data-client-lookup="department"]');
  if (!card || !form) return;
  const plot = card.querySelector('.plot');
  const sign = card.querySelector('.plot-sign');
  const shop = card.querySelector('.plot-shop');
  const text = card.querySelector('[data-filled]');
  const noName = sign.dataset.empty;
  const needed = Array.from(form.elements).filter((field) => field.required);
  let shown = card.dataset.building;

  function look() {
    sign.textContent = form.elements.department.value.trim() || noName;
    const wanted = form.elements.category.value === '2' ? 'parts-shop' : 'salon';
    if (wanted !== shown) {
      shown = wanted;
      shop.replaceChildren(document.querySelector(`template[data-thing="${wanted}"]`).content.cloneNode(true));
      plot.classList.toggle('plot-parts', wanted === 'parts-shop');
    }
    const done = needed.filter((field) => field.value.trim() && field.validity.valid).length;
    card.style.setProperty('--open', done / needed.length);
    plot.classList.toggle('is-ready', done === needed.length);
    text.textContent = done === needed.length
      ? gettext("Hamma kerakli maydonlar to'ldirilgan.")
      : interpolate(gettext("%(total)s ta kerakli maydondan %(done)s tasi to'ldirilgan."), { total: needed.length, done }, true);
  }

  // The soliq.uz lookup sends the same event for every field it fills (client-lookup.js).
  form.addEventListener('input', look);
  form.addEventListener('change', look);
  look();
}());
