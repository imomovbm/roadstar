/* The six-month chart on the home page, as a small 3D city (city-chart.js) or as a line graph.
 *
 * The page arrives with plain columns (users/index.html). They stay when the browser cannot draw 3D.
 * The browser remembers the choice, and the 3D files are not loaded for the line graph.
 */
const KEY = 'rs-chart';
const box = document.getElementById('month-chart');
const card = box.closest('.card');
const buttons = [...card.querySelectorAll('[data-chart]')];
const columns = [...box.querySelectorAll('.column')];
let city = null;
let loading = false;
let view = 'city';

function choose(name) {
  view = name;
  buttons.forEach((button) => button.setAttribute('aria-pressed', String(button.dataset.chart === name)));
  if (name === 'line') drawLines(); else load();
  arrange();
}

function arrange() {
  const shown = view === 'line' ? 'line' : city ? 'city' : 'columns';
  card.dataset.view = shown;
  box.classList.toggle('is-3d', shown === 'city');
  box.classList.toggle('is-line', shown === 'line');
  city?.hide(shown !== 'city');
}

/* ---- The city: only when it is seen, and after everything else on the page ---- */
function canDraw() {
  try { return Boolean(document.createElement('canvas').getContext('webgl2')); } catch { return false; }
}

function flat(error) {
  city = null;
  const button = buttons.find((one) => one.dataset.chart === 'city');
  button.querySelector('span').textContent = button.dataset.plain; // no city here, so do not promise one
  arrange();
  if (error) console.warn('3D chart is off:', error);
}

function load() {
  if (loading) return;
  loading = true;
  const start = () => {
    if (!canDraw()) { flat(); return; }
    Promise.all([import(box.dataset.three), import(box.dataset.lorries), import(box.dataset.city)]).then(([THREE, { Lorries }, { CityChart }]) => {
      city = new CityChart(THREE, Lorries, box);
      city.lost = () => flat('the graphics card was taken away');
      arrange();
    }).catch(flat);
  };
  const whenIdle = window.requestIdleCallback || ((run) => setTimeout(run, 200));
  const seen = new IntersectionObserver((entries) => {
    if (!entries.some((entry) => entry.isIntersecting)) return;
    seen.disconnect();
    if (document.readyState === 'complete') whenIdle(start);
    else addEventListener('load', () => whenIdle(start), { once: true });
  }, { rootMargin: '200px' });
  seen.observe(box);
}

/* ---- The line graph: curves in an SVG, points and numbers as text on the same columns ---- */
const SERIES = ['canceled', 'open', 'closed', 'total'];

/* The first round number of 1, 2, 2.5 and 5 with which four steps reach the highest value. */
function stepFor(highest) {
  for (let ten = 1; ; ten *= 10) {
    const step = [1, 2, 2.5, 5].map((n) => n * ten).find((n) => Number.isInteger(n) && n * 4 >= highest);
    if (step) return step;
  }
}

/* A smooth curve through every point that never rises above a peak or falls below a valley. */
function curve(points) {
  const slope = points.slice(1).map((b, i) => (b.y - points[i].y) / (b.x - points[i].x));
  const bend = points.map((p, i) => {
    const l = slope[i - 1]; const r = slope[i];
    if (l === undefined || r === undefined) return l ?? r ?? 0;
    return l * r <= 0 ? 0 : (2 * l * r) / (l + r);
  });
  return points.slice(1).reduce((path, b, i) => {
    const a = points[i]; const third = (b.x - a.x) / 3;
    return `${path}C${a.x + third} ${a.y + bend[i] * third} ${b.x - third} ${b.y - bend[i + 1] * third} ${b.x} ${b.y}`;
  }, `M${points[0].x} ${points[0].y}`);
}

function drawLines() {
  if (box.querySelector('.lines')) return;
  const months = columns.map(({ dataset }) => {
    const [closed, open, canceled] = [dataset.closed, dataset.open, dataset.canceled].map(Number);
    return { closed, open, canceled, total: closed + open + canceled };
  });
  const step = stepFor(Math.max(1, ...months.map((month) => month.total)));
  const top = step * Math.max(1, Math.ceil(Math.max(...months.map((month) => month.total)) / step));
  const share = (value) => (value / top) * 100;
  const levels = Array.from({ length: top / step + 1 }, (_, n) => n * step);
  const across = months.length * 100;
  const path = (name) => curve(months.map((month, i) => ({ x: 50 + i * 100, y: 100 - share(month[name]) })));

  const lines = document.createElement('div');
  lines.className = 'lines';
  lines.setAttribute('aria-hidden', 'true');
  lines.innerHTML = `
    ${levels.map((level) => `<i class="level" style="bottom:${share(level)}%"><span class="num">${window.RS.money(level)}</span></i>`).join('')}
    <svg viewBox="0 0 ${across} 100" preserveAspectRatio="none">
      <path class="area" d="${path('total')}V100H50Z"></path>
      ${SERIES.map((name) => `<path class="k-${name}" d="${path(name)}"></path>`).join('')}
    </svg>`;
  box.querySelector('.columns').prepend(lines);

  columns.forEach((column, i) => {
    const month = months[i];
    const points = document.createElement('span');
    points.className = 'points';
    points.setAttribute('aria-hidden', 'true');
    points.innerHTML = `${SERIES.map((name) => `<i class="k-${name}" style="bottom:${share(month[name])}%"></i>`).join('')}<em class="num" style="bottom:${share(month.total)}%">${window.RS.money(month.total)}</em>`;
    column.append(points);
    column.style.setProperty('--at', `${share(month.total)}%`);
    column.style.setProperty('--turn', i);
  });
}

/* ---- The switch ---- */
buttons.forEach((button) => button.addEventListener('click', () => {
  choose(button.dataset.chart);
  try { localStorage.setItem(KEY, view); } catch { /* private window */ }
}));
let saved = null;
try { saved = localStorage.getItem(KEY); } catch { /* private window */ }
choose(saved === 'line' ? 'line' : 'city');
