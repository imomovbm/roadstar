/* The Road Star lorry on the sign-in page.
 *
 * The page arrives with a flat road drawn by the stylesheet and with a form that needs no script.
 * This file starts only after everything else is ready. It first looks straight down, exactly at
 * that flat road, then the camera comes down behind the lorry.
 *
 * The lorry tells what happens: it waits with blinking lights after a wrong password and on error
 * pages, drives on when the person types, and speeds away when the form is sent.
 * Without 3D, with "save data" or on a very slow computer the flat road simply stays.
 */
const panel = document.querySelector('.gate-road[data-three]');
const calm = matchMedia('(prefers-reduced-motion: reduce)');
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const smooth = (t) => { const x = clamp(t, 0, 1); return x * x * (3 - 2 * x); };

if (panel && !navigator.connection?.saveData) {
  const canDraw = () => {
    try { return Boolean(document.createElement('canvas').getContext('webgl2')); } catch { return false; }
  };
  const start = () => {
    if (!canDraw()) return;
    Promise.all([import(panel.dataset.three), import(panel.dataset.lorries)])
      .then(([THREE, { Lorries }]) => new Gate(THREE, Lorries, panel))
      .catch((error) => {
        panel.classList.remove('is-3d');
        panel.querySelector('canvas')?.remove();
        console.warn('3D lorry is off:', error);
      });
  };
  const whenIdle = window.requestIdleCallback || ((run) => setTimeout(run, 200));
  if (document.readyState === 'complete') whenIdle(start);
  else addEventListener('load', () => whenIdle(start), { once: true });
}

const ROAD = 1.6; // width of the road; one lane is half of it
const SIZE = 1.22; // the lorry, smaller where the road is short (phones)
const PERIOD = 1.25; // one yellow dash and the gap after it
const SPEED = 3.4;
const TILT = 0.78; // how steep the camera looks down in the end

class Gate {
  constructor(THREE, Lorries, host) {
    this.T = THREE;
    this.host = host;
    this.canvas = document.createElement('canvas');
    this.canvas.setAttribute('aria-hidden', 'true');
    host.prepend(this.canvas);
    this.renderer = new THREE.WebGLRenderer({ canvas: this.canvas, antialias: true, alpha: true, powerPreference: 'low-power' });
    this.camera = new THREE.PerspectiveCamera(26, 1, 0.5, 90);
    this.kit = new Lorries(THREE, { night: true, beams: false, logo: host.dataset.logo, changed: () => { if (!this.running) this.draw(); } });
    this.waiting = host.dataset.lorry === 'waits';
    this.speed = this.waiting ? 0 : SPEED;
    this.clock = 0;
    this.pointer = { x: 0, y: 0 };
    this.view = { x: 0, y: 0 };
    this.build();
    this.resize();
    host.classList.add('is-3d');
    this.listen();
    this.play();
  }

  build() {
    const { T, kit } = this;
    this.scene = new T.Scene();
    this.scene.add(new T.HemisphereLight('#dfe7ff', '#3c4a5c', 2.3));
    const moon = new T.DirectionalLight('#ffffff', 1.9);
    moon.position.set(-4, 7, 5);
    this.scene.add(moon);

    // the same colours and widths as the flat road in app.css
    this.lane = kit.texture(512, 256, (g, w, h) => {
      g.fillStyle = '#121b23'; g.fillRect(0, 0, w, h);
      g.fillStyle = '#e8edf1'; g.fillRect(0, 0, w * 0.029, h); g.fillRect(w * 0.971, 0, w * 0.03, h);
      g.fillStyle = '#ffc21a'; g.fillRect(w / 2 - w * 0.024, 0, w * 0.048, h * 0.56);
    });
    this.lane.wrapS = this.lane.wrapT = T.RepeatWrapping;
    this.lane.anisotropy = 8;
    const long = 60 * PERIOD;
    this.lane.repeat.set(1, 60);
    const road = kit.mesh(new T.PlaneGeometry(ROAD, long), new T.MeshBasicMaterial({ map: this.lane }), 0, 0, -long * 0.3, false);
    road.rotation.x = -Math.PI / 2;
    this.scene.add(road);

    // reflector posts and low trees beside the road make the speed visible
    this.passing = [];
    const post = kit.material('#c9d3dc'); const glow = new T.MeshBasicMaterial({ color: '#ffb52e' });
    const leaf = kit.material('#2c4a4c'); const leaf2 = kit.material('#27424a'); const trunk = kit.material('#3b4650');
    const pass = (thing, x, z, every) => {
      thing.position.set(x, 0, z);
      this.scene.add(thing);
      this.passing.push({ thing, every });
    };
    const step = 1.9; const posts = 14;
    for (let i = 0; i < posts; i += 1) {
      [-1, 1].forEach((side) => {
        const group = new T.Group();
        group.add(kit.block(0.045, 0.3, 0.045, post, 0, 0.15, 0), kit.block(0.05, 0.05, 0.05, glow, 0, 0.27, 0));
        pass(group, side * (ROAD / 2 + 0.13), 6 - i * step, step * posts);
      });
    }
    const trees = 9; // on the right only: the text is on the left
    for (let i = 0; i < trees; i += 1) {
      const group = new T.Group();
      const r = 0.24 + ((i * 7) % 5) * 0.025; const h = 0.75 + ((i * 11) % 6) * 0.07;
      group.add(kit.block(0.07, 0.2, 0.07, trunk, 0, 0.1, 0), kit.mesh(new T.ConeGeometry(r, h, 8), i % 2 ? leaf : leaf2, 0, 0.18 + h / 2, 0), kit.mesh(new T.ConeGeometry(r * 0.7, h * 0.7, 8), i % 2 ? leaf2 : leaf, 0, 0.45 + h / 2, 0));
      pass(group, (ROAD / 2 + 0.47 + ((i * 5) % 3) * 0.12), 6 - i * 3 - (i % 2) * 0.9, trees * 3);
    }

    // light on the asphalt: in front of the lamps, and red behind the lorry
    const spot = kit.texture(128, 128, (g) => {
      const fade = g.createRadialGradient(64, 64, 4, 64, 64, 62);
      fade.addColorStop(0, 'rgba(255,255,255,1)'); fade.addColorStop(0.5, 'rgba(255,255,255,.42)'); fade.addColorStop(1, 'rgba(255,255,255,0)');
      g.fillStyle = fade; g.fillRect(0, 0, 128, 128);
    });
    const pool = (colour, opacity, long2, wide, x) => {
      const patch = kit.mesh(new T.PlaneGeometry(long2, wide), new T.MeshBasicMaterial({ map: spot, color: colour, transparent: true, opacity, depthWrite: false }), x, 0.012, 0, false);
      patch.rotation.x = -Math.PI / 2;
      return patch;
    };

    const own = (make) => { const from = kit.rolling.length; const made = make(); return [made, kit.rolling.slice(from)]; };
    const [star, wheels] = own(() => kit.roadStar({ close: true }));
    this.star = { ...star, wheels, z: 0, push: 0 };
    star.tractor.add(pool('#ffe7a6', 0.5, 1.9, 0.85, 1.25));
    this.red = pool('#ff3b2e', 0.4, 0.8, 0.8, -0.98);
    this.amber = pool('#ffb01f', 0, 1.1, 1.3, -0.85);
    star.trailer.add(this.red, this.amber);
    [star.tractor, star.trailer].forEach((part) => { part.rotation.y = Math.PI / 2; this.scene.add(part); });

    this.others = [() => kit.tipper(), () => kit.flatbed()].map((make) => {
      const [body, rolling] = own(make);
      body.add(pool('#ffe7a6', 0.42, 1.6, 0.8, 1.25));
      body.rotation.y = -Math.PI / 2;
      body.visible = false;
      this.scene.add(body);
      return { body, wheels: rolling, z: 99 };
    });
    this.next = 2.6;
    this.turn = 0;
  }

  /* ---- Size: the road must lie where the flat road lies ---- */
  resize() {
    const width = this.host.clientWidth; const height = this.host.clientHeight;
    if (!width || !height) return;
    const flat = getComputedStyle(this.host, '::before');
    const road = parseFloat(flat.width) || 160;
    const middle = width - (parseFloat(flat.right) || 0) - road / 2;
    this.renderer.setPixelRatio(Math.min(devicePixelRatio || 1, this.weak ? 1 : 2));
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.setViewOffset(width, height, width / 2 - middle, 0, width, height);
    const half = Math.tan((this.camera.fov * Math.PI) / 360);
    this.distance = (ROAD * height) / (2 * half * road);
    this.seen = (ROAD * height) / road; // how much of the road fits from top to bottom
    this.size = clamp(this.seen / 3.1, 0.9, SIZE);
    [this.star.tractor, this.star.trailer, ...this.others.map((other) => other.body)].forEach((part) => part.scale.setScalar(this.size));
    if (!this.running) { this.drive(0); this.draw(); }
  }

  look() {
    const down = calm.matches ? 1 : smooth(this.clock / 2.4);
    const tilt = 1.565 + (TILT - this.view.y * 0.05 - 1.565) * down;
    const turn = this.view.x * 0.06 * down;
    const d = this.distance;
    this.camera.position.set(Math.sin(turn) * Math.cos(tilt) * d, Math.sin(tilt) * d, Math.cos(turn) * Math.cos(tilt) * d);
    this.camera.lookAt(0, 0, 0);
  }

  draw() {
    this.look();
    this.renderer.render(this.scene, this.camera);
  }

  /* ---- One step of time ---- */
  drive(dt) {
    const { star } = this;
    const lane = ROAD / 4 - 0.02;
    const aim = this.waiting ? 0 : SPEED * (this.leaving ? 1.5 : 1 + 0.12 * Math.sin(this.clock * 0.4));
    const before = this.speed;
    this.speed += clamp(aim - this.speed, -4.5 * dt, 2.6 * dt);
    const braking = this.waiting || this.speed < before - 0.4 * dt;
    const way = this.speed * dt;

    this.lane.offset.y = (this.lane.offset.y + way / PERIOD) % 1;
    this.passing.forEach(({ thing, every }) => {
      thing.position.z += way;
      if (thing.position.z > 7) thing.position.z -= every;
    });

    // it drives in from below, then keeps its place; after "Kirish" it is quickly out of sight
    if (this.leaving) { star.push += 9 * dt; star.z -= star.push * dt; }
    const come = calm.matches ? 0 : (1 - smooth(this.clock / 2.6)) * (this.seen * 0.75 + 2.4);
    const drift = calm.matches ? 0 : Math.sin(this.clock * 0.27) * 0.16;
    const z = star.z + come + drift - 0.6 * this.size;
    const sway = (t) => (this.speed / SPEED) * (0.035 * Math.sin(t * 0.8) + 0.015 * Math.sin(t * 1.9));
    const shake = Math.sin(this.clock * 31) * 0.0035 * Math.min(1, this.speed);
    star.tractor.position.set(lane + sway(this.clock), shake, z);
    star.tractor.rotation.y = Math.PI / 2 - (sway(this.clock + 0.2) - sway(this.clock)) * 1.1;
    star.trailer.position.set(lane + sway(this.clock - 0.35), -shake, z + 0.98 * this.size);
    star.trailer.rotation.y = Math.PI / 2 - (sway(this.clock) - sway(this.clock - 0.35)) * 0.8;
    const rolled = way + (this.leaving ? star.push * dt : 0);
    star.wheels.forEach(({ wheel, radius }) => { wheel.rotation.z -= rolled / (radius * this.size); });

    const blink = this.waiting && this.clock % 0.9 < 0.45;
    star.lamps.blink.color.set(blink ? '#ffb01f' : '#7a4a12');
    this.amber.material.opacity = blink ? 0.55 : 0;
    star.lamps.brake.color.set(braking ? '#ff4a3d' : '#b3251c');
    this.red.material.opacity = braking ? 0.55 : 0.26;

    // now and then somebody comes the other way
    this.next -= dt;
    if (this.next <= 0) {
      const other = this.others[this.turn % this.others.length];
      if (other.z > 8) { other.z = -this.seen - 9; this.turn += 1; }
      this.next = 5 + (this.turn % 3) * 1.7;
    }
    this.others.forEach((other) => {
      if (other.z > 8) return;
      other.z += way + 2.7 * dt;
      other.body.visible = other.z < 8;
      other.body.position.set(-lane, 0, other.z);
      other.wheels.forEach(({ wheel, radius }) => { wheel.rotation.z -= (2.7 * dt) / radius; });
    });
  }

  /* ---- Life ---- */
  listen() {
    new ResizeObserver(() => this.resize()).observe(this.host);
    document.addEventListener('visibilitychange', () => this.play());
    calm.addEventListener('change', () => this.play());
    addEventListener('pointermove', (event) => {
      if (event.pointerType !== 'touch') this.pointer = { x: (event.clientX / innerWidth) * 2 - 1, y: (event.clientY / innerHeight) * 2 - 1 };
    }, { passive: true });
    addEventListener('pageshow', (event) => { // "Back" can show the page as it was left
      if (!event.persisted) return;
      this.leaving = false;
      Object.assign(this.star, { z: 0, push: 0 });
      this.play();
    });
    const form = document.querySelector('.gate-form form');
    if (form) {
      form.addEventListener('input', () => { this.waiting = false; });
      // after the other listeners: they may stop a form with an empty field
      form.addEventListener('submit', (event) => queueMicrotask(() => { if (!event.defaultPrevented) { this.waiting = false; this.leaving = true; } }));
    }
    this.canvas.addEventListener('webglcontextlost', () => { this.stop(); this.host.classList.remove('is-3d'); });
  }

  stop() { cancelAnimationFrame(this.frame); this.running = false; }

  play() {
    if (calm.matches) { // a still picture
      this.stop();
      this.drive(0);
      this.draw();
      return;
    }
    if (document.hidden || this.tired) { this.stop(); return; }
    if (this.running) return;
    this.running = true;
    this.last = performance.now();
    this.slow = [];
    this.frame = requestAnimationFrame((now) => this.tick(now));
  }

  tick(now) {
    if (!this.running) return;
    const passed = now - this.last;
    const dt = clamp(passed / 1000, 0, 0.05);
    this.last = now;
    this.clock += dt;
    this.view.x += (this.pointer.x - this.view.x) * Math.min(1, dt * 2.4);
    this.view.y += (this.pointer.y - this.view.y) * Math.min(1, dt * 2.4);
    this.drive(dt);
    this.draw();
    this.pace(passed);
    this.frame = requestAnimationFrame((time) => this.tick(time));
  }

  /* On a weak computer first draw fewer pixels, then stand still: typing must never feel slow. */
  pace(passed) {
    if (this.clock < 0.5) return;
    this.slow.push(passed);
    if (this.slow.length < 40) return;
    const typical = this.slow.sort((a, b) => a - b)[20];
    this.slow = [];
    if (typical < 45) return;
    if (!this.weak) { this.weak = true; this.resize(); return; }
    if (typical < 90) return;
    this.tired = true;
    this.clock = Math.max(this.clock, 3);
    this.drive(0);
    this.draw();
    this.stop();
  }
}
