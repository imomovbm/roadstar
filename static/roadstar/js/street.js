/* Organisations page: the lorry on the street drives to the building that is pointed at, in the street or
 * in the table below, and its gate opens. Afterwards it goes back to the organisation the person works
 * for now. The buildings are ordinary links, so the page needs none of this.
 */
(function () {
  'use strict';
  const street = document.querySelector('[data-street]');
  if (!street) return;
  const lorry = street.querySelector('.street-lorry');
  const plots = Array.from(street.querySelectorAll('[data-plot]'));
  const home = plots.find((plot) => 'home' in plot.dataset) || plots[0];
  const rowOf = (plot) => document.querySelector(`tr[data-org="${plot.dataset.plot}"]`);
  let here = 0; // where the lorry is, or where it is going
  let aim = null;
  let arriving;
  let returning;

  const place = (plot) => plot.offsetLeft + plot.offsetWidth / 2 - lorry.offsetWidth / 2;
  /* where the lorry is seen right now, also in the middle of a drive */
  const seen = () => new DOMMatrixReadOnly(getComputedStyle(lorry).transform).m41;

  function arrive() {
    lorry.classList.remove('is-moving');
    plots.forEach((plot) => plot.classList.toggle('is-served', plot === aim));
  }

  function drive(plot, atOnce) {
    if (plot === aim && !atOnce) return;
    aim = plot;
    const from = seen();
    here = place(plot);
    const way = here - from;
    const seconds = atOnce ? 0 : Math.min(1.5, 0.35 + Math.abs(way) / 620);
    clearTimeout(arriving);
    if (Math.abs(way) > 1) lorry.classList.toggle('is-back', way < 0 && !atOnce);
    lorry.classList.toggle('is-moving', !atOnce && Math.abs(way) > 1);
    lorry.style.setProperty('--time', `${seconds}s`);
    lorry.style.setProperty('--x', `${here}px`);
    if (atOnce) { arrive(); return; }
    plots.forEach((other) => { if (other !== plot) other.classList.remove('is-served'); });
    arriving = setTimeout(arrive, seconds * 1000);
  }

  function call(plot, called) {
    clearTimeout(returning);
    plots.forEach((other) => {
      const on = called && other === plot;
      other.classList.toggle('is-called', on);
      rowOf(other)?.classList.toggle('is-called', on);
    });
    if (called) drive(plot); else returning = setTimeout(() => drive(home), 900);
  }

  plots.forEach((plot) => [plot, rowOf(plot)].forEach((part) => {
    if (!part) return;
    part.addEventListener('pointerenter', () => {
      call(plot, true);
      // from the table, bring a building into view that a narrow screen hides
      if (part !== plot && street.scrollWidth > street.clientWidth) {
        street.scrollTo({ left: place(plot) - street.clientWidth / 2 + lorry.offsetWidth / 2, behavior: 'smooth' });
      }
    });
    part.addEventListener('pointerleave', () => call(plot, false));
    part.addEventListener('focusin', () => call(plot, true));
    part.addEventListener('focusout', () => call(plot, false));
  }));

  drive(home, true);
  street.scrollLeft = place(home) - street.clientWidth / 2 + lorry.offsetWidth / 2;
  lorry.classList.add('is-on');
  new ResizeObserver(() => drive(aim, true)).observe(street);
}());
