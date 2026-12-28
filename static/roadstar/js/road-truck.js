/* The contract page: a lorry drives along the steps, stops at every finished one and parks at the
 * last. Where it stands is where the contract is. A failed message or a cancelled contract makes
 * it blink its hazard lights. A click on the lorry repeats the trip.
 */
(function () {
  'use strict';

  const road = document.querySelector('.road');
  const truck = road && road.querySelector('.road-truck');
  if (!truck || !truck.animate) return;

  const steps = [...road.children].filter((step) => step !== truck);
  const reached = (step) => step.matches('.is-done, .is-bad');
  const last = steps.reduce((at, step, i) => (reached(step) ? i : at), 0);
  const calm = matchMedia('(prefers-reduced-motion: reduce)');
  const phone = matchMedia('(max-width: 767.98px)');
  let trip = [];
  let timers = [];

  road.classList.add('has-truck');
  truck.classList.toggle('is-stuck', steps[last].classList.contains('is-bad'));

  /* Right after the dot of a step, so that the dot stays visible. */
  function spot(i) {
    const rem = parseFloat(getComputedStyle(document.documentElement).fontSize);
    const step = steps[i];
    if (phone.matches) return [step.offsetLeft - 0.075 * rem, step.offsetTop + 1.4 * rem];
    return [step.offsetLeft + 1.5 * rem, step.offsetTop - 2.02 * rem];
  }

  const at = ([x, y]) => `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;

  function park() {
    trip.forEach((animation) => animation.cancel());
    timers.forEach(clearTimeout);
    trip = []; timers = [];
    steps.forEach((step) => step.classList.remove('is-ahead', 'is-here'));
    truck.classList.remove('is-driving');
    truck.classList.add('is-parked');
    truck.style.transform = at(spot(last));
  }

  function drive() {
    park();
    if (calm.matches) return;
    const later = (ms, run) => timers.push(setTimeout(run, ms));
    const [x, y] = spot(0);
    const start = phone.matches ? [x, -truck.offsetHeight - 8] : [-truck.offsetWidth - 40, y];
    const stops = steps.map((_, i) => i).filter((i) => i <= last && (reached(steps[i]) || i === last));

    // one leg from stop to stop: speed up, slow down, wait
    let time = 0; let from = start;
    const frames = [{ t: 0, spot: start }];
    truck.classList.remove('is-parked');
    steps.slice(0, last + 1).forEach((step) => step.classList.add('is-ahead'));
    stops.forEach((i) => {
      const to = spot(i);
      const far = Math.hypot(to[0] - from[0], to[1] - from[1]);
      const leg = Math.min(1500, 480 + far * 2.6);
      later(time, () => truck.classList.add('is-driving'));
      time += leg;
      frames.push({ t: time, spot: to });
      later(time - 140, () => {
        steps.slice(0, i + 1).forEach((step) => step.classList.remove('is-ahead'));
        steps[i].classList.add('is-here');
        truck.classList.remove('is-driving');
      });
      if (i !== last) time += 420;
      frames.push({ t: time, spot: to });
      from = to;
    });
    const ease = 'cubic-bezier(.45, .05, .35, 1)';
    const timing = { duration: time, fill: 'backwards' };
    trip.push(truck.animate(frames.map((f) => ({ offset: f.t / time, transform: at(f.spot), easing: ease })), timing));
    // the wheels turn exactly as far as the lorry goes
    const radius = (truck.querySelector('svg').getBoundingClientRect().width / 126) * 6.2;
    if (radius) {
      truck.querySelectorAll('.truck-wheel').forEach((wheel) => trip.push(wheel.animate(
        frames.map((f) => ({ offset: f.t / time, transform: `rotate(${((f.spot[0] - start[0]) / radius).toFixed(2)}rad)`, easing: ease })), timing,
      )));
    }
    later(time, () => truck.classList.add('is-parked'));
  }

  // Bootstrap's own width change of the side menu, a rotated phone or loaded fonts move the steps
  let width = 0;
  new ResizeObserver(() => {
    if (Math.abs(road.clientWidth - width) < 1) return;
    const first = !width;
    width = road.clientWidth;
    if (first && !document.hidden) drive(); else park();
  }).observe(road);
  truck.addEventListener('click', drive);
}());
