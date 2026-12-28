/* The product page: the picture beside the form follows the name, the category and the price while they
 * are typed. A picture chosen by hand stays. When the page is idle, a 3D model on a turntable takes the
 * place of the flat picture. It turns with the mouse or a finger, and a click shows what the thing does
 * (models.js).
 *
 * It only draws while something moves. Without 3D, with "save data" or on a very slow computer the
 * flat picture stays, and it moves with the same button.
 */
const room = document.querySelector('[data-showroom]');
const { RS } = window;
const calm = matchMedia('(prefers-reduced-motion: reduce)');
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const $ = (selector) => room.querySelector(selector);

/* ---- The kind of product: the same rules as products/kinds.py ---- */
const kinds = JSON.parse(document.getElementById('product-kinds').textContent)
  .map((kind) => ({ ...kind, words: kind.pattern && new RegExp(kind.pattern) }));
const form = document.querySelector('form[data-validate]');
const field = (name) => form.elements[name];
const choices = new Map([...form.querySelectorAll('.picture')].map((el) => [el.dataset.thing || '', el]));

/* Only the pictures of the chosen category. Back to "automatic" when the chosen one is not among them. */
function offer() {
  const category = field('category').value;
  kinds.forEach((kind) => { choices.get(kind.slug).hidden = !kind.categories.includes(category); });
  if (choices.get(field('picture').value).hidden) choices.get('').querySelector('input').checked = true;
}

function kindNow() {
  const name = field('name').value.toLowerCase().replace(/[ʻʼ‘’`´]/g, "'");
  const category = field('category').value;
  const chosen = field('picture').value;
  if (chosen) return kinds.find((kind) => kind.slug === chosen);
  const found = kinds.find((kind) => kind.words && kind.categories.includes(category) && kind.words.test(name));
  if (found) return found;
  const usual = category === '2' ? (field('measurement').value === '2' ? 'oil' : 'part') : 'lorry';
  return kinds.find((kind) => kind.slug === usual);
}

/* ---- The flat picture and the price tag ---- */
const stage = $('.stage');
const picture = $('.pic');
const label = $('.stage-label');
const noName = $('[data-name]').dataset.name;
let shown = stage.dataset.kind;
let room3d = null;

function follow() {
  offer();
  $('[data-name]').textContent = field('name').value.trim() || noName;
  $('[data-price]').textContent = RS.money(RS.toNumber(field('cost').value));
  const kind = kindNow();
  if (kind.slug === shown) return;
  shown = kind.slug;
  label.textContent = kind.name;
  picture.replaceChildren(choices.get(kind.slug).querySelector('.thing').cloneNode(true));
  picture.classList.remove('is-new');
  void picture.offsetWidth; // start the animation again
  picture.classList.add('is-new');
  room3d?.show(kind.slug);
}
offer();
form.addEventListener('input', follow);
form.addEventListener('change', follow);

let resting;
$('.stage-play').addEventListener('click', () => {
  if (room3d) { room3d.play(); return; }
  picture.classList.add('is-awake');
  clearTimeout(resting);
  resting = setTimeout(() => picture.classList.remove('is-awake'), 5600);
});

/* ---- The 3D model ---- */
class Room {
  constructor(THREE, Lorries, models) {
    this.T = THREE;
    this.models = models;
    this.canvas = document.createElement('canvas');
    this.canvas.setAttribute('aria-hidden', 'true');
    stage.append(this.canvas);
    this.renderer = new THREE.WebGLRenderer({ canvas: this.canvas, antialias: true, alpha: true, powerPreference: 'low-power' });
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFShadowMap;
    this.camera = new THREE.PerspectiveCamera(24, 1, 0.5, 40);
    this.kit = new Lorries(THREE, { beams: false, logo: room.dataset.logo, changed: () => this.wake() });
    this.scene = new THREE.Scene();
    this.scene.add(new THREE.HemisphereLight('#f4f7ff', '#8d9ab8', 2.5));
    const lamp = new THREE.DirectionalLight('#ffffff', 2.1);
    lamp.position.set(2.2, 4.4, 3.2);
    lamp.castShadow = true;
    lamp.shadow.mapSize.set(1024, 1024);
    Object.assign(lamp.shadow.camera, { left: -1.6, right: 1.6, top: 1.6, bottom: -1.6, near: 1, far: 11 });
    lamp.shadow.radius = 3;
    this.scene.add(lamp);
    this.table = new THREE.Group();
    const marks = this.kit.texture(512, 512, (g) => { // marks along the rim make the turning visible
      g.fillStyle = '#dbe3f5'; g.fillRect(0, 0, 512, 512);
      g.translate(256, 256); g.fillStyle = '#a9b8de';
      for (let i = 0; i < 24; i += 1) { g.rotate(Math.PI / 12); g.fillRect(218, -3, 28, 6); }
    });
    const plain = this.kit.material('#dbe3f5');
    const top = this.kit.mesh(new THREE.CylinderGeometry(1, 1, 0.05, 72), [plain, new THREE.MeshLambertMaterial({ map: marks }), plain], 0, -0.025, 0);
    const rim = this.kit.mesh(new THREE.CylinderGeometry(1.03, 1.05, 0.05, 72), this.kit.material('#4154f1'), 0, -0.055, 0);
    this.floor = new THREE.Group();
    this.floor.add(top, rim);
    this.table.add(this.floor);
    this.scene.add(this.table);

    this.angle = -0.62; // the front looks to the right and towards the person
    this.speed = 0;
    this.fit = 1;
    this.show(shown, true);
    this.resize();
    this.listen();
    this.frame();
    stage.classList.add('is-3d');
  }

  /* Another model: the old one shrinks away, the new one grows on the turning table. */
  show(slug, first = false) {
    this.old = this.model;
    const from = this.kit.rolling.length;
    this.model = this.models[slug](this.kit);
    this.model.wheels = this.kit.rolling.splice(from);
    this.model.age = first || calm.matches ? 1 : 0;
    this.model.act(0);
    this.table.add(this.model.body);
    this.acting = 0;
    this.radius = Math.max(0.72, this.model.size * 0.62);
    if (first || calm.matches) { this.dropOld(); this.grow = this.radius; } else { this.speed = 7; this.wanted = null; }
    this.wake();
  }

  dropOld() {
    if (!this.old) return;
    this.table.remove(this.old.body);
    this.old.body.traverse((part) => {
      part.geometry?.dispose();
      [part.material].flat().forEach((material) => { material?.map?.dispose(); material?.dispose(); });
    });
    this.old = null;
  }

  play() {
    if (this.acting) return;
    this.acting = 1e-6;
    if (this.model.turn !== undefined && !calm.matches) this.wanted = this.nearest(-this.model.turn);
    this.wake();
  }

  /* The shortest way to look at the thing from `angle`. */
  nearest(angle) { return angle + Math.round((this.angle - angle) / (2 * Math.PI)) * 2 * Math.PI; }

  resize() {
    const { clientWidth: width, clientHeight: height } = stage;
    if (!width || !height) return;
    this.renderer.setPixelRatio(Math.min(devicePixelRatio || 1, this.weak ? 1 : 2));
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.wake();
  }

  listen() {
    new ResizeObserver(() => this.resize()).observe(stage);
    document.addEventListener('visibilitychange', () => this.wake());
    const { canvas } = this;
    let last = null;
    let moved = 0;
    canvas.addEventListener('pointerdown', (event) => {
      if (event.button) return;
      last = event.clientX; moved = 0;
      this.held = true; this.wanted = null; this.speed = 0;
      canvas.setPointerCapture(event.pointerId);
    });
    canvas.addEventListener('pointermove', (event) => {
      if (last === null) return;
      const way = (event.clientX - last) * 0.012;
      last = event.clientX;
      moved += Math.abs(way);
      this.angle += way;
      this.speed = clamp(way * 40, -9, 9);
      this.wake();
    });
    const drop = (event) => {
      if (last === null) return;
      last = null; this.held = false;
      if (event.type === 'pointerup' && moved < 0.05) { this.speed = 0; this.play(); }
      this.wake();
    };
    canvas.addEventListener('pointerup', drop);
    canvas.addEventListener('pointercancel', drop);
    canvas.addEventListener('webglcontextlost', () => { stage.classList.remove('is-3d'); canvas.remove(); room3d = null; });
  }

  /* ---- Drawing, only while something moves ---- */
  wake() {
    if (this.running || document.hidden || !this.model) return;
    this.running = true;
    this.last = performance.now();
    this.slow = [];
    requestAnimationFrame((now) => this.tick(now));
  }

  tick(now) {
    const passed = now - this.last;
    this.last = now;
    const moving = this.move(clamp(passed / 1000, 0, 0.05));
    this.frame();
    this.pace(passed);
    this.running = moving && !document.hidden;
    if (this.running) requestAnimationFrame((time) => this.tick(time));
  }

  move(dt) {
    const { model } = this;
    let moving = false;
    if (!this.held) {
      if (this.wanted !== null && this.wanted !== undefined) {
        this.angle += (this.wanted - this.angle) * Math.min(1, dt * 4);
        if (Math.abs(this.wanted - this.angle) < 0.004) this.wanted = null; else moving = true;
      } else if (Math.abs(this.speed) > 0.02) {
        this.angle += this.speed * dt;
        this.speed *= 0.12 ** dt; // rolls out softly
        moving = true;
      }
    }
    if (model.age < 1) {
      model.age = Math.min(1, model.age + dt / 0.55);
      moving = true;
      if (model.age === 1) { this.dropOld(); this.wanted = this.nearest(-0.62); this.speed = 0; }
    }
    if (Math.abs(this.radius - this.grow) > 0.002) { this.grow += (this.radius - this.grow) * Math.min(1, dt * 5); moving = true; }
    if (this.acting) {
      const before = this.acting;
      this.acting = Math.min(1, this.acting + dt / model.seconds);
      model.act(this.acting);
      const roll = (this.ease(this.acting) - this.ease(before)) * model.drives;
      model.wheels.forEach(({ wheel, radius }) => { wheel.rotation.z -= roll / radius; });
      model.body.position.y = model.drives && this.acting < 1 ? Math.abs(Math.sin(this.acting * 60)) * 0.006 : 0;
      if (this.acting === 1) { this.acting = 0; model.act(0); }
      moving = true;
    }
    return moving;
  }

  ease(t) { return t * t * (3 - 2 * t); }

  frame() {
    const { model, old } = this;
    const grown = this.ease(model.age);
    const bounce = grown + Math.sin(grown * Math.PI) * 0.12;
    model.body.scale.setScalar(Math.max(0.001, bounce));
    if (old) old.body.scale.setScalar(Math.max(0.001, 1 - this.ease(Math.min(1, model.age * 2))));
    this.table.rotation.y = this.angle;
    this.floor.scale.set(this.grow, 1, this.grow);
    const high = model.high || 0;
    // the whole table fits, with some air above it
    const half = Math.tan((this.camera.fov * Math.PI) / 360);
    const far = Math.max((this.grow * 1.1) / (half * this.camera.aspect), (this.grow * 0.62 + 0.18 + high) / half) + this.grow * 0.35;
    this.camera.position.set(0, 0.26 + high + far * 0.3, far * 0.954);
    this.camera.lookAt(0, 0.26 + high, 0);
    this.renderer.render(this.scene, this.camera);
  }

  /* On a weak computer draw fewer pixels and no shadows: typing must never feel slow. */
  pace(passed) {
    this.slow.push(passed);
    if (this.slow.length < 24 || this.weak) return;
    const typical = this.slow.sort((a, b) => a - b)[12];
    this.slow = [];
    if (typical < 45) return;
    this.weak = true;
    this.renderer.shadowMap.enabled = false;
    this.scene.traverse((part) => [part.material].flat().forEach((material) => { if (material) material.needsUpdate = true; }));
    this.resize();
  }
}

function canDraw() {
  try { return Boolean(document.createElement('canvas').getContext('webgl2')); } catch { return false; }
}

if (!navigator.connection?.saveData) {
  const start = () => {
    if (!canDraw()) return;
    Promise.all([import(room.dataset.three), import(room.dataset.lorries), import(room.dataset.models)])
      .then(([THREE, { Lorries }, { models }]) => {
        room3d = new Room(THREE, Lorries, models);
        // half a turn as a greeting: it shows that the model can be turned
        if (!calm.matches) { room3d.angle -= 2.4; room3d.wanted = -0.62; room3d.wake(); }
      })
      .catch((error) => {
        room3d = null;
        stage.classList.remove('is-3d');
        stage.querySelector('canvas')?.remove();
        console.warn('3D model is off:', error);
      });
  };
  const whenIdle = window.requestIdleCallback || ((run) => setTimeout(run, 200));
  if (document.readyState === 'complete') whenIdle(start);
  else addEventListener('load', () => whenIdle(start), { once: true });
}
