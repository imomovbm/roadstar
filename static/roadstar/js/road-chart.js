/* The six-month chart as a small 3D scene.
 *
 * What it shows: every month is a stack of shipping containers. Its height is the number of
 * contracts, its colours are their status. The road behind runs at the height of the totals,
 * so it is the line graph, and the trucks drive along it.
 *
 * The page arrives with plain columns (users/index.html). This file replaces them only when the
 * browser can draw 3D, and only after the page is ready. It rests while nobody sees it, stands
 * still for people who ask for less motion, and gives up smoothly on a slow computer.
 */
const box = document.getElementById('road-chart');
const calm = matchMedia('(prefers-reduced-motion: reduce)');

if (box) {
  const canDraw = () => {
    try { return Boolean(document.createElement('canvas').getContext('webgl2')); } catch { return false; }
  };
  const start = () => {
    if (!canDraw()) return;
    import(box.dataset.three).then((THREE) => new RoadChart(THREE, box)).catch((error) => {
      box.classList.remove('is-3d');
      console.warn('3D chart is off:', error);
    });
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

const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const ease = (t) => 1 - (1 - clamp(t, 0, 1)) ** 3;
const bounce = (t) => { const x = clamp(t, 0, 1); return 1 + 2.2 * (x - 1) ** 3 + 1.2 * (x - 1) ** 2; };

class RoadChart {
  constructor(THREE, host) {
    this.T = THREE;
    this.host = host;
    this.canvas = host.querySelector('canvas');
    this.columns = [...host.querySelectorAll('.column')];
    this.names = [...host.querySelectorAll('.column-names span')].map((el) => el.textContent);
    this.months = this.columns.map((el) => ({
      closed: Number(el.dataset.closed), open: Number(el.dataset.open), canceled: Number(el.dataset.canceled),
    }));
    this.months.forEach((m) => { m.total = m.closed + m.open + m.canceled; });
    this.renderer = new THREE.WebGLRenderer({ canvas: this.canvas, antialias: true, alpha: true, powerPreference: 'low-power' });
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFShadowMap;
    this.camera = new THREE.PerspectiveCamera(24, 2, 1, 120);
    this.pointer = { x: 0, y: 0, active: false };
    this.view = { x: 0, y: 0 };
    this.hovered = -1;
    this.clock = 0;
    this.labels();
    this.build();
    host.classList.add('is-3d');
    this.listen();
    this.play();
  }

  /* ---- Text stays HTML: always sharp and readable ---- */
  labels() {
    const make = (name, text) => {
      const el = document.createElement('span');
      el.className = name;
      el.textContent = text;
      el.setAttribute('aria-hidden', 'true');
      this.host.append(el);
      return el;
    };
    this.numberEls = this.months.map((m) => make('chart-number num', String(m.total)));
    this.nameEls = this.names.map((name) => make('chart-month', name));
  }

  colour(name) { return new this.T.Color(getComputedStyle(this.host).getPropertyValue(name).trim()); }

  material(colour, options = {}) { return new this.T.MeshLambertMaterial({ color: colour, ...options }); }

  mesh(geometry, material, x = 0, y = 0, z = 0, shadow = true) {
    const mesh = new this.T.Mesh(geometry, material);
    mesh.position.set(x, y, z);
    mesh.castShadow = shadow;
    mesh.receiveShadow = shadow;
    return mesh;
  }

  block(w, h, d, material, x, y, z, shadow = true) { return this.mesh(new this.T.BoxGeometry(w, h, d), material, x, y, z, shadow); }

  texture(width, height, draw) {
    const canvas = document.createElement('canvas');
    canvas.width = width; canvas.height = height;
    draw(canvas.getContext('2d'), width, height);
    const texture = new this.T.CanvasTexture(canvas);
    texture.colorSpace = this.T.SRGBColorSpace;
    texture.anisotropy = 4;
    return texture;
  }

  /* ---- The scene ---- */
  build() {
    const { T } = this;
    this.scene?.traverse((o) => { o.geometry?.dispose(); [].concat(o.material || []).forEach((m) => { m.map?.dispose(); m.dispose(); }); });
    this.scene = new T.Scene();
    this.night = document.documentElement.dataset.bsTheme === 'dark';
    this.narrow = this.host.clientWidth < 560;
    this.gap = this.narrow ? 1.75 : 2.4;
    this.high = this.narrow ? 4.2 : 3.3;
    const count = this.months.length;
    const tallest = Math.max(1, ...this.months.map((m) => m.total));
    this.xs = this.months.map((m, i) => (i - (count - 1) / 2) * this.gap);
    this.hs = this.months.map((m) => (m.total / tallest) * this.high);
    this.edge = this.xs[count - 1] + (this.narrow ? 1.6 : 2.6);
    this.roadZ = -1.25;

    this.light();
    this.land();
    this.makeRoad();
    this.makeStacks(tallest);
    this.makeTrucks();
    this.resize();
  }

  light() {
    const { T, night } = this;
    this.scene.add(new T.HemisphereLight(night ? '#c3cffb' : '#ffffff', night ? '#3a4677' : '#c9d6ee', night ? 2.5 : 2.1));
    const sun = new T.DirectionalLight(night ? '#dbe3ff' : '#fff3dd', night ? 1.7 : 2.1);
    sun.position.set(-5, 11, 8);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 1024);
    Object.assign(sun.shadow.camera, { left: -11, right: 11, top: 7, bottom: -6, near: 1, far: 30 });
    sun.shadow.bias = -0.0006;
    sun.shadow.normalBias = 0.02;
    sun.shadow.radius = 5;
    this.scene.add(sun);
  }

  land() {
    const { T, night, edge } = this;
    const grass = this.material(night ? '#1b2850' : '#dbe7fb');
    const ground = this.block(60, 0.3, 24, grass, 0, -0.15, 3.4);
    ground.castShadow = false;
    this.scene.add(ground);

    const hill = this.material(night ? '#222f5e' : '#c4d4f2');
    const snow = this.material(night ? '#5d6da6' : '#f4f8ff');
    [[-9, 3.2, 3.4], [-5.6, 2.2, 2.8], [-1.8, 2.9, 3.6], [2.6, 2.1, 3], [6.2, 3.4, 3.8], [10, 2.5, 3.2], [-12.6, 2.4, 3], [13.4, 3, 3.4]].forEach(([x, h, r], i) => {
      const cone = this.mesh(new T.ConeGeometry(r, h, 5 + (i % 3)), hill, x, h / 2 - 0.05, -6.4 - (i % 2), false);
      const cap = this.mesh(new T.ConeGeometry(r * 0.3, h * 0.3, 5 + (i % 3)), snow, x, h * 0.85 - 0.02, -6.4 - (i % 2), false);
      cone.rotation.y = cap.rotation.y = i;
      this.scene.add(cone, cap);
    });

    const trunk = this.material('#8a6b4f');
    const leaf = this.material(night ? '#23604a' : '#4fa873');
    const spots = [];
    for (let i = 0; i <= this.months.length; i += 1) spots.push(-edge + 0.55 + i * ((2 * edge - 1.1) / this.months.length));
    spots.forEach((x, i) => {
      const size = 0.75 + ((i * 37) % 10) / 22;
      const tree = new T.Group();
      tree.add(this.block(0.07, 0.24, 0.07, trunk, 0, 0.12, 0), this.mesh(new T.ConeGeometry(0.2, 0.8, 7), leaf, 0, 0.6, 0));
      tree.scale.setScalar(size);
      tree.position.set(x + (i % 2 ? 0.2 : -0.15), 0, -2.75 - (i % 3) * 0.35);
      this.scene.add(tree);
    });

    this.clouds = [];
    if (night) return;
    const white = this.material('#ffffff');
    [[-6, 4.9, -6], [0.8, 5.5, -7], [6.8, 4.7, -6]].forEach(([x, y, z]) => {
      const cloud = new T.Group();
      [[0, 0, 0.42], [0.45, -0.06, 0.32], [-0.45, -0.08, 0.3], [0.15, 0.2, 0.3]].forEach(([cx, cy, r]) => cloud.add(this.mesh(new T.SphereGeometry(r, 10, 8), white, cx, cy, 0, false)));
      cloud.scale.y = 0.75;
      cloud.position.set(x, y, z);
      this.clouds.push(cloud);
      this.scene.add(cloud);
    });
  }

  /* Height of the road at x. It passes exactly through every total and never overshoots them. */
  height(x) {
    const { points } = this;
    if (x <= points[0].x) return points[0].y;
    if (x >= points[points.length - 1].x) return points[points.length - 1].y;
    let i = 1;
    while (points[i].x < x) i += 1;
    const a = points[i - 1]; const b = points[i];
    const w = b.x - a.x; const t = (x - a.x) / w;
    const t2 = t * t; const t3 = t2 * t;
    return (2 * t3 - 3 * t2 + 1) * a.y + (t3 - 2 * t2 + t) * w * a.m + (3 * t2 - 2 * t3) * b.y + (t3 - t2) * w * b.m;
  }

  makeRoad() {
    const { T, edge, night } = this;
    const far = edge + 7;
    const p = [{ x: -far, y: 0 }, { x: -edge, y: 0 }, ...this.xs.map((x, i) => ({ x, y: this.hs[i] })), { x: edge, y: 0 }, { x: far, y: 0 }];
    const slope = p.slice(1).map((b, i) => (b.y - p[i].y) / (b.x - p[i].x));
    p.forEach((point, i) => { // monotone tangents: flat on every peak and in every valley
      const l = slope[i - 1]; const r = slope[i];
      point.m = l === undefined || r === undefined || l * r <= 0 ? 0 : (2 * l * r) / (l + r);
    });
    this.points = p;

    const steps = 420; const width = 1.16; const thick = 0.13; const lift = 0.06;
    const strip = (z0, z1, top, material, from = 0) => {
      const vertices = []; const uv = []; const index = [];
      for (let i = 0; i <= steps; i += 1) {
        const x = -far + (2 * far * i) / steps;
        const y = this.height(x) + lift;
        vertices.push(x, y + top[0], z0, x, y + top[1], z1);
        uv.push(x, 0, x, 1);
        if (i < steps) { const k = i * 2; index.push(k, k + 1, k + 2, k + 1, k + 3, k + 2); }
      }
      const geometry = new T.BufferGeometry();
      geometry.setAttribute('position', new T.Float32BufferAttribute(vertices, 3));
      geometry.setAttribute('uv', new T.Float32BufferAttribute(uv, 2));
      geometry.setIndex(index);
      geometry.computeVertexNormals();
      const mesh = this.mesh(geometry, material);
      mesh.userData.count = index.length;
      this.scene.add(mesh);
      this.roadParts.push(mesh);
      return mesh;
    };
    this.roadParts = [];
    const lane = this.texture(256, 256, (g, w, h) => {
      g.fillStyle = night ? '#2a3350' : '#39434f'; g.fillRect(0, 0, w, h);
      g.fillStyle = '#eef2f6'; g.fillRect(0, 12, w, 9); g.fillRect(0, h - 21, w, 9);
      g.fillStyle = '#ffc21a'; g.fillRect(0, h / 2 - 7, w * 0.55, 14);
    });
    lane.wrapS = T.RepeatWrapping;
    lane.repeat.set(1.35, 1);
    const z = this.roadZ; const half = width / 2;
    strip(z - half, z + half, [0, 0], new T.MeshLambertMaterial({ map: lane, side: T.DoubleSide }));
    const side = this.material(night ? '#7683b8' : '#9fb0cf', { side: T.DoubleSide });
    strip(z + half, z + half, [0, -thick], side);
    // a rail in the accent colour makes the line of the graph easy to follow
    const rail = new T.MeshBasicMaterial({ color: night ? '#97a3ff' : '#4154f1', side: T.DoubleSide });
    strip(z + half + 0.012, z + half + 0.012, [0.05, -0.035], rail);

    this.pillars = [];
    const concrete = this.material(night ? '#4d5a8c' : '#b9c6de');
    for (let i = 0; i < this.xs.length; i += 1) {
      const next = i + 1 < this.xs.length ? (this.xs[i] + this.xs[i + 1]) / 2 : null;
      [this.xs[i], next].forEach((x) => {
        if (x === null) return;
        const h = this.height(x) - 0.05;
        if (h < 0.2) return;
        const pillar = this.mesh(new T.CylinderGeometry(0.085, 0.11, 1, 10), concrete, x, h / 2, z);
        pillar.scale.y = h;
        this.pillars.push(pillar);
        this.scene.add(pillar);
      });
    }
  }

  makeStacks(tallest) {
    const { T, night } = this;
    const ribs = this.texture(256, 64, (g, w, h) => {
      g.fillStyle = '#ffffff'; g.fillRect(0, 0, w, h);
      for (let x = 0; x < w; x += 16) { g.fillStyle = 'rgba(0,0,0,.13)'; g.fillRect(x, 0, 5, h); g.fillStyle = 'rgba(0,0,0,.05)'; g.fillRect(x + 5, 0, 3, h); }
      g.fillStyle = 'rgba(0,0,0,.16)'; g.fillRect(0, 0, w, 4); g.fillRect(0, h - 4, w, 4); g.fillRect(0, 0, 7, h); g.fillRect(w - 7, 0, 7, h);
    });
    const paint = ['closed', 'open', 'canceled'].map((name) => [name, this.colour(`--chart-${name}`)]);
    const unit = Math.max(1, Math.ceil(tallest / 9)); // at most nine containers in the tallest stack
    const width = this.narrow ? 1.02 : 1.3;
    const depth = 0.72;
    const geometry = new T.BoxGeometry(1, 1, 1);
    const pole = this.material(night ? '#aab6e0' : '#7d8cab');
    const board = new T.MeshBasicMaterial({ color: '#4154f1' });
    this.stacks = this.months.map((month, i) => {
      const group = new T.Group();
      group.position.x = this.xs[i];
      const parts = [];
      let y = 0;
      paint.forEach(([name, colour]) => {
        let left = month[name];
        while (left > 0) {
          const size = Math.min(unit, left);
          const h = (size / tallest) * this.high;
          const crate = this.mesh(geometry, this.material(colour, { map: ribs }), 0, y + h / 2, 0);
          crate.scale.set(width, Math.max(h - 0.035, 0.03), depth);
          crate.userData = { y: y + h / 2, tone: colour };
          group.add(crate);
          parts.push(crate);
          y += h;
          left -= size;
        }
      });
      // the total hangs over the road like a motorway sign
      const sign = new T.Group();
      const top = this.hs[i] + 1.32;
      sign.add(this.block(0.05, 1.34, 0.05, pole, -0.44, top - 0.61, this.roadZ - 0.66), this.block(0.05, 1.34, 0.05, pole, 0.44, top - 0.61, this.roadZ - 0.66), this.block(1.02, 0.5, 0.07, board, 0, top, this.roadZ - 0.6));
      group.add(sign);
      this.scene.add(group);
      return { group, parts, sign, top, lift: 0 };
    });
  }

  /* ---- Trucks ---- */
  wheels(group, xs, radius, width) {
    const { T } = this;
    const tyre = this.material('#1c222c'); const rim = this.material('#d5dbe6');
    const round = new T.CylinderGeometry(radius, radius, 0.09, 16); const hub = new T.CylinderGeometry(radius * 0.5, radius * 0.5, 0.1, 6);
    xs.forEach((x) => [-1, 1].forEach((sideways) => {
      const wheel = new T.Group();
      const a = this.mesh(round, tyre); const b = this.mesh(hub, rim);
      a.rotation.x = b.rotation.x = Math.PI / 2;
      wheel.add(a, b);
      wheel.position.set(x, radius, sideways * (width / 2 - 0.03));
      group.add(wheel);
      this.rolling.push({ wheel, radius });
    }));
  }

  cab(colour, x, tall) {
    const { T } = this;
    const cab = new T.Group();
    const paint = this.material(colour); const glass = this.material('#1d3a63'); const dark = this.material('#2a323f');
    cab.add(
      this.block(0.36, tall, 0.46, paint, 0, 0.13 + tall / 2, 0),
      this.block(0.02, tall * 0.4, 0.4, glass, 0.182, 0.13 + tall * 0.68, 0),
      this.block(0.17, tall * 0.32, 0.47, glass, 0.06, 0.13 + tall * 0.7, 0),
      this.block(0.05, 0.1, 0.48, dark, 0.19, 0.15, 0),
      this.block(0.02, 0.1, 0.3, dark, 0.182, 0.27, 0),
    );
    const lamp = new T.MeshBasicMaterial({ color: this.night ? '#fff6d0' : '#ffffff' });
    [-0.17, 0.17].forEach((z) => cab.add(this.block(0.03, 0.05, 0.08, lamp, 0.205, 0.21, z, false)));
    if (this.night) { // a soft beam instead of a real spotlight: the same look, much cheaper
      const beam = this.mesh(new T.ConeGeometry(0.2, 0.95, 20, 1, true), new T.MeshBasicMaterial({ color: '#ffe9a8', transparent: true, opacity: 0.17, depthWrite: false, side: T.DoubleSide }), 0.69, 0.17, 0, false);
      beam.rotation.z = Math.PI / 2;
      cab.add(beam);
    }
    cab.position.x = x;
    return cab;
  }

  makeTrucks() {
    const { T } = this;
    this.rolling = [];
    const brand = '#22376b';
    const logo = this.texture(1024, 330, (g, w, h) => { g.fillStyle = brand; g.fillRect(0, 0, w, h); });
    const image = new Image();
    image.onload = () => {
      const g = logo.image.getContext('2d');
      g.drawImage(image, 280, 24, 463, 282);
      g.fillStyle = '#e8a660'; g.fillRect(0, 0, 210, 18); g.fillRect(0, 312, 210, 18); g.fillRect(814, 0, 210, 18); g.fillRect(814, 312, 210, 18);
      logo.needsUpdate = true;
      if (!this.running) this.draw();
    };
    image.src = this.host.dataset.logo;

    const chassis = this.material('#2a323f');
    // 1. the Road Star lorry: a tractor and a trailer that bends over every hill
    const tractor = new T.Group();
    tractor.add(this.block(0.72, 0.06, 0.3, chassis, 0, 0.14, 0), this.cab('#f4f6fb', 0.2, 0.5), this.block(0.3, 0.12, 0.42, this.material('#e8a660'), 0.17, 0.68, 0));
    this.wheels(tractor, [0.22, -0.22], 0.105, 0.48);
    const trailer = new T.Group();
    const plain = this.material(brand);
    const sided = new T.MeshLambertMaterial({ map: logo });
    trailer.add(this.mesh(new T.BoxGeometry(1.5, 0.54, 0.5), [plain, plain, this.material('#2f4785'), plain, sided, sided], 0, 0.49, 0), this.block(1.4, 0.05, 0.3, chassis, 0, 0.19, 0));
    this.wheels(trailer, [-0.32, -0.55], 0.105, 0.48);
    // 2. a tipper with a load of sand
    const tipper = new T.Group();
    const orange = this.material('#f08a24');
    const sand = this.mesh(new T.SphereGeometry(0.3, 12, 8), this.material('#d9b777'), -0.2, 0.52, 0);
    sand.scale.set(1.25, 0.55, 0.72);
    tipper.add(this.block(1.05, 0.06, 0.3, chassis, 0, 0.14, 0), this.cab('#f08a24', 0.4, 0.44), this.block(0.8, 0.32, 0.48, orange, -0.2, 0.37, 0), sand, this.block(0.84, 0.04, 0.5, this.material('#c96d10'), -0.2, 0.53, 0));
    this.wheels(tipper, [0.4, -0.15, -0.4], 0.105, 0.48);
    // 3. a small flatbed carrying boxes
    const flat = new T.Group();
    const wood = this.material('#c79b62');
    flat.add(this.block(1, 0.06, 0.3, chassis, 0, 0.14, 0), this.cab('#2fa36b', 0.36, 0.4), this.block(0.74, 0.05, 0.48, this.material('#e8ecf4'), -0.18, 0.24, 0), this.block(0.26, 0.24, 0.3, wood, -0.36, 0.38, 0), this.block(0.24, 0.17, 0.34, wood, -0.04, 0.35, 0));
    this.wheels(flat, [0.36, -0.32], 0.095, 0.48);

    const size = this.narrow ? 0.92 : 1.12;
    const near = this.roadZ + 0.29; const far = this.roadZ - 0.29;
    this.trucks = [
      { parts: [{ body: tractor, at: 0, axles: [0.22, -0.22] }, { body: trailer, at: -0.98, axles: [0.62, -0.44] }], z: near, way: 1, phase: 0.3 },
      { parts: [{ body: flat, at: 0, axles: [0.36, -0.32] }], z: near, way: 1, phase: 0.8 },
      { parts: [{ body: tipper, at: 0, axles: [0.4, -0.28] }], z: far, way: -1, phase: 0.62 },
    ];
    this.trucks.forEach((truck) => {
      truck.size = size; truck.hop = -1;
      truck.parts.forEach(({ body }) => {
        body.scale.setScalar(size);
        if (truck.way < 0) body.rotation.order = 'YXZ';
        this.scene.add(body);
      });
    });
    this.timetable();

    this.puffs = Array.from({ length: 14 }, () => {
      const puff = this.mesh(new T.SphereGeometry(0.07, 8, 6), new T.MeshBasicMaterial({ color: this.night ? '#8d99c9' : '#9aa7bf', transparent: true, opacity: 0, depthWrite: false }), 0, -5, 0, false);
      puff.userData.age = 9;
      this.scene.add(puff);
      return puff;
    });
    this.puffIn = 0;
  }

  /* Trucks slow down uphill and speed up downhill. Everyone in a lane follows the same table, so nobody collides. */
  timetable() {
    const from = -this.edge - 3.4; const to = this.edge + 3.4; const steps = 500;
    const run = (way) => {
      const rows = [{ t: 0, x: way > 0 ? from : to }];
      for (let i = 1; i <= steps; i += 1) {
        const x = way > 0 ? from + ((to - from) * i) / steps : to - ((to - from) * i) / steps;
        const last = rows[i - 1];
        const climb = (this.height(x) - this.height(last.x)) / Math.abs(x - last.x);
        const speed = clamp(1.25 - climb * 0.42, 0.55, 1.75) / Math.hypot(1, climb);
        rows.push({ t: last.t + Math.abs(x - last.x) / speed, x });
      }
      return rows;
    };
    this.routes = { 1: run(1), '-1': run(-1) };
  }

  place(truck, time) {
    const rows = this.routes[truck.way];
    const whole = rows[rows.length - 1].t;
    const t = (time + truck.phase * whole) % whole;
    let low = 0; let high = rows.length - 1;
    while (high - low > 1) { const middle = (low + high) >> 1; if (rows[middle].t < t) low = middle; else high = middle; }
    const a = rows[low]; const b = rows[high];
    return a.x + (b.x - a.x) * ((t - a.t) / (b.t - a.t || 1));
  }

  drive(time, dt) {
    this.trucks.forEach((truck, n) => {
      const x = this.place(truck, time);
      const travelled = Math.abs(x - (truck.x ?? x));
      if (truck.hop >= 0) { truck.hop += dt * 1.9; if (truck.hop > 1) truck.hop = -1; }
      const jump = truck.hop >= 0 ? Math.sin(truck.hop * Math.PI) * 0.75 : 0;
      // walk back along the road from the front, so that the trailer stays on it
      let behind = x; let climb = 0;
      truck.parts.forEach((part, k) => {
        let rest = Math.abs(part.at) * truck.size;
        behind = x;
        while (rest > 0) {
          const step = Math.min(0.05, rest);
          const s = (this.height(behind) - this.height(behind - 0.05)) / 0.05;
          behind -= (truck.way * step) / Math.hypot(1, s);
          rest -= step;
        }
        const tilt = Math.atan((this.height(behind + 0.12) - this.height(behind - 0.12)) / 0.24);
        const reach = Math.cos(tilt) * truck.size;
        const front = behind + truck.way * part.axles[0] * reach; const back = behind + truck.way * part.axles[1] * reach;
        const yf = this.height(front); const yb = this.height(back);
        const angle = Math.atan2(yf - yb, Math.abs(front - back));
        const { body } = part;
        const shake = this.running ? Math.sin(time * 23 + n * 2 + k) * 0.004 : 0;
        // the axles stand on the road, the origin of the body is between them
        const share = part.axles[1] / (part.axles[1] - part.axles[0]);
        body.position.set(behind, yb + (yf - yb) * share + 0.06 + shake + jump, truck.z);
        body.rotation.y = truck.way > 0 ? 0 : Math.PI;
        body.rotation.z = angle + (jump ? Math.sin(truck.hop * Math.PI * 2) * 0.16 : 0);
        if (!k) climb = angle;
      });
      truck.x = x;
      truck.climb = climb;
      if (travelled < 1) truck.spin = travelled / Math.max(0.3, Math.cos(climb));
      else truck.spin = 0;
    });
    const spin = this.trucks[0].spin;
    this.rolling.forEach(({ wheel, radius }) => { wheel.rotation.z -= spin / radius; });

    this.puffIn -= dt;
    if (this.puffIn <= 0) {
      this.puffIn = 0.16;
      const truck = this.trucks.filter((t) => t.climb > 0.16 && Math.abs(t.x) < this.edge)[Math.floor(Math.random() * 3)];
      const puff = truck && this.puffs.find((p) => p.userData.age > 1);
      if (puff) { puff.userData.age = 0; puff.position.set(truck.x - truck.way * 0.12, this.height(truck.x) + 0.85 * truck.size, truck.z - 0.1); }
    }
    this.puffs.forEach((puff) => {
      const data = puff.userData;
      data.age += dt * 1.1;
      const live = data.age < 1;
      puff.visible = live;
      if (!live) return;
      puff.position.y += dt * 0.45;
      puff.scale.setScalar(0.6 + data.age * 1.7);
      puff.material.opacity = 0.5 * (1 - data.age);
    });
    this.clouds.forEach((cloud, i) => { cloud.position.x += dt * (0.1 + i * 0.03); if (cloud.position.x > 12) cloud.position.x = -12; });
  }

  /* ---- Opening: the road rolls out and the containers land one by one ---- */
  open(time) {
    const road = ease(time / 1.3);
    this.roadParts.forEach((part) => part.geometry.setDrawRange(0, Math.floor((part.userData.count * road) / 6) * 6));
    const reach = -this.edge - 7 + 2 * (this.edge + 7) * road;
    this.pillars.forEach((pillar) => { pillar.visible = pillar.position.x < reach; });
    let done = road >= 1;
    this.stacks.forEach((stack, i) => {
      stack.parts.forEach((crate, k) => {
        const t = (time - 0.25 - i * 0.1 - k * 0.07) / 0.5;
        crate.visible = t > 0;
        crate.position.y = crate.userData.y + (1 - ease(t)) * 3.2;
        if (t < 1) done = false;
      });
      const t = (time - 0.9 - i * 0.1) / 0.45;
      stack.sign.visible = t > 0;
      stack.sign.scale.y = Math.max(0.01, bounce(t));
      this.numberEls[i].style.opacity = clamp(t * 2 - 1, 0, 1);
      if (t < 1) done = false;
    });
    this.opened = done;
  }

  /* ---- Size, camera and labels ---- */
  resize() {
    const width = this.host.clientWidth; const height = this.host.clientHeight;
    if (!width || !height) return;
    if ((width < 560) !== this.narrow) { this.build(); return; }
    this.width = width; this.height2d = height;
    this.renderer.setPixelRatio(Math.min(devicePixelRatio || 1, this.weak ? 1 : 2));
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    const half = Math.tan((this.camera.fov * Math.PI) / 360);
    const wide = (this.edge + (this.narrow ? -0.4 : -0.45)) / (half * this.camera.aspect);
    const tall = (this.high + 2.9) / 2 / half;
    this.distance = Math.max(wide, tall) + 0.6;
    this.middle = (this.high + 0.95) / 2;
    if (!this.running) this.draw();
  }

  look() {
    const turn = 0.05 + this.view.x * 0.34; const tilt = 0.3 - this.view.y * 0.14;
    const d = this.distance;
    this.camera.position.set(Math.sin(turn) * Math.cos(tilt) * d, this.middle + Math.sin(tilt) * d, Math.cos(turn) * Math.cos(tilt) * d - 0.4);
    this.camera.lookAt(0, this.middle, -0.4);
    this.camera.updateMatrixWorld();
  }

  spot(x, y, z) {
    const v = (this.vector ||= new this.T.Vector3()).set(x, y, z).project(this.camera);
    return [((v.x + 1) / 2) * this.width, ((1 - v.y) / 2) * this.height2d];
  }

  write() {
    this.stacks.forEach((stack, i) => {
      const x = this.xs[i];
      const [nx, ny] = this.spot(x, stack.top, this.roadZ - 0.56);
      this.numberEls[i].style.transform = `translate(-50%, -50%) translate(${nx.toFixed(1)}px, ${ny.toFixed(1)}px)`;
      const [mx, my] = this.spot(x, 0, 0.62);
      this.nameEls[i].style.transform = `translate(-50%, 0) translate(${mx.toFixed(1)}px, ${my.toFixed(1)}px)`;
      const [left] = this.spot(x - this.gap / 2.3, 0, 0); const [right] = this.spot(x + this.gap / 2.3, 0, 0);
      Object.assign(this.columns[i].style, { left: `${left.toFixed(1)}px`, width: `${(right - left).toFixed(1)}px`, top: `${(ny - 14).toFixed(1)}px`, height: `${(my + 20 - ny + 14).toFixed(1)}px` });
    });
  }

  draw() {
    this.look();
    this.write();
    this.renderer.render(this.scene, this.camera);
  }

  /* ---- Life ---- */
  listen() {
    new ResizeObserver(() => this.resize()).observe(this.host);
    new MutationObserver(() => {
      this.build();
      this.open(99);
      this.drive(this.clock, 0);
      this.draw();
    }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-bs-theme'] });
    new IntersectionObserver((entries) => { this.inView = entries[entries.length - 1].isIntersecting; this.play(); }).observe(this.host);
    document.addEventListener('visibilitychange', () => this.play());
    calm.addEventListener('change', () => this.play());
    this.host.addEventListener('pointermove', (event) => {
      if (event.pointerType === 'touch') return;
      const area = this.host.getBoundingClientRect();
      this.pointer = { x: ((event.clientX - area.left) / area.width) * 2 - 1, y: ((event.clientY - area.top) / area.height) * 2 - 1, active: true };
    });
    this.host.addEventListener('pointerleave', () => { this.pointer.active = false; });
    this.columns.forEach((column, i) => {
      ['pointerenter', 'focus'].forEach((name) => column.addEventListener(name, () => { this.hovered = i; }));
      ['pointerleave', 'blur'].forEach((name) => column.addEventListener(name, () => { if (this.hovered === i) this.hovered = -1; }));
    });
    // a tap on a truck makes it jump
    this.canvas.addEventListener('click', (event) => {
      const area = this.host.getBoundingClientRect();
      const x = event.clientX - area.left; const y = event.clientY - area.top;
      this.trucks.forEach((truck) => {
        const [tx, ty] = this.spot(truck.x, this.height(truck.x) + 0.4, truck.z);
        if (Math.hypot(tx - x, ty - y) < 46 && truck.hop < 0) truck.hop = 0;
      });
    });
    this.canvas.addEventListener('webglcontextlost', () => { this.stop(); this.host.classList.remove('is-3d'); });
  }

  stop() { cancelAnimationFrame(this.frame); this.running = false; }

  play() {
    if (calm.matches) {
      this.stop();
      this.open(99);
      this.drive(6, 0);
      this.draw();
      return;
    }
    if (this.inView === false || document.hidden || this.tired) { this.stop(); return; }
    if (this.running) return;
    this.running = true;
    this.last = performance.now();
    this.slow = [];
    this.frame = requestAnimationFrame((now) => this.tick(now));
  }

  tick(now) {
    if (!this.running) return;
    const passed = now - this.last;
    const dt = Math.min(0.05, passed / 1000);
    this.last = now;
    this.clock += dt;
    if (!this.opened) this.open(this.clock);
    const aim = this.pointer.active ? this.pointer : { x: Math.sin(this.clock * 0.35) * 0.45, y: 0 };
    this.view.x += (aim.x - this.view.x) * Math.min(1, dt * 2.6);
    this.view.y += (aim.y - this.view.y) * Math.min(1, dt * 2.6);
    this.stacks.forEach((stack, i) => {
      stack.lift += ((i === this.hovered ? 1 : 0) - stack.lift) * Math.min(1, dt * 10);
      stack.parts.forEach((crate) => {
        crate.position.z = stack.lift * 0.34;
        crate.material.emissive.copy(crate.userData.tone).multiplyScalar(stack.lift * 0.28);
      });
    });
    this.drive(this.clock, dt);
    this.draw();
    if (this.opened) this.pace(passed);
    this.frame = requestAnimationFrame((time) => this.tick(time));
  }

  /* On a weak computer first draw fewer pixels and no shadows, then stand still. */
  pace(passed) {
    this.slow.push(passed);
    if (this.slow.length < 40) return;
    const typical = this.slow.sort((a, b) => a - b)[20];
    this.slow = [];
    if (typical < 45) return;
    if (!this.weak) {
      this.weak = true;
      this.renderer.shadowMap.enabled = false;
      this.build();
      this.open(99);
    } else if (typical > 90) {
      this.tired = true;
      this.stop();
    }
  }
}
