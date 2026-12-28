/* The six-month chart as a small 3D city.
 *
 * What it shows: every month is a tower in its own colour, as high as its number of contracts.
 * Solid floors are closed contracts, glass floors are open ones, grey floors without light are
 * cancelled ones. A crane works on the last tower, because that month is not over yet. The lorries
 * drive around the blocks on flat streets, keep to the right and give way to each other.
 *
 * It rests while nobody sees it, stands still for people who ask for less motion, and gives up
 * smoothly on a slow computer. home-chart.js starts it and hides it behind the line graph.
 */
const calm = matchMedia('(prefers-reduced-motion: reduce)');
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));
const ease = (t) => 1 - (1 - clamp(t, 0, 1)) ** 3;
const bounce = (t) => { const x = clamp(t, 0, 1); return 1 + 2.2 * (x - 1) ** 3 + 1.2 * (x - 1) ** 2; };
const any = (list) => list[Math.floor(Math.random() * list.length)];

const STEP = 0.05; // the distance between two points of a route
const SIGHT = 1.7; // how far a driver looks ahead
const CLOSE = 0.42; // nearer than this is an obstacle; the other lane is further away

/* A way through the streets as points, one every STEP. It grows ahead of the lorry and forgets what lies behind.
   `turnings` gives the next corner after the last two. */
class Route {
  constructor(from, corner, radius, turnings) {
    Object.assign(this, { here: from, corner, radius, turnings, points: [], gone: 0, length: 0, rest: 0, gates: [] });
  }

  walk(length, place) {
    let d = this.rest;
    for (; d <= length; d += STEP) this.points.push(place(d));
    this.rest = d - length;
    this.length += length;
  }

  grow() {
    const { here, corner, radius: r } = this;
    const after = this.turnings(corner, here);
    const way = (a, b) => ({ x: Math.sign(Math.round((b.x - a.x) * 1e4)), z: Math.sign(Math.round((b.z - a.z) * 1e4)) });
    const a = way(here, corner); const b = way(corner, after);
    this.walk(Math.abs(corner.x - here.x) + Math.abs(corner.z - here.z) - r, (d) => ({ x: here.x + a.x * d, z: here.z + a.z * d }));
    if (a.z) this.gates.push({ at: this.length, x: corner.x, z: corner.z, way: b.x }); // out of a side street
    const cx = corner.x + (b.x - a.x) * r; const cz = corner.z + (b.z - a.z) * r;
    this.walk((r * Math.PI) / 2, (d) => {
      const t = d / r;
      return { x: cx - b.x * r * Math.cos(t) + a.x * r * Math.sin(t), z: cz - b.z * r * Math.cos(t) + a.z * r * Math.sin(t), bend: true };
    });
    this.here = { x: corner.x + b.x * r, z: corner.z + b.z * r };
    this.corner = after;
  }

  at(distance) {
    while (this.length < distance + 1) this.grow();
    const n = Math.max(0, distance / STEP - this.gone);
    const i = Math.floor(n); const a = this.points[i]; const b = this.points[i + 1] || a; const t = n - i;
    return { x: a.x + (b.x - a.x) * t, z: a.z + (b.z - a.z) * t, bend: a.bend };
  }

  forget(distance) {
    const old = Math.floor(distance / STEP) - this.gone;
    if (old < 200) return;
    this.points.splice(0, old);
    this.gone += old;
    this.gates = this.gates.filter((gate) => gate.at > distance);
  }
}

export class CityChart {
  constructor(THREE, Lorries, host) {
    this.T = THREE;
    this.Lorries = Lorries;
    this.host = host;
    this.canvas = host.querySelector('canvas');
    this.columns = [...host.querySelectorAll('.column')];
    this.months = this.columns.map(({ dataset }) => {
      const [closed, open, canceled] = [dataset.closed, dataset.open, dataset.canceled].map(Number);
      return { closed, open, canceled, total: closed + open + canceled, look: Number(dataset.look) };
    });
    this.renderer = new THREE.WebGLRenderer({ canvas: this.canvas, antialias: true, alpha: true, powerPreference: 'low-power' });
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFShadowMap;
    this.camera = new THREE.PerspectiveCamera(13, 2, 5, 160); // from far away: equal towers look equally high
    this.pointer = { x: 0, y: 0, active: false };
    this.view = { x: 0, y: 0 };
    this.hovered = -1;
    this.clock = 0;
    this.labels();
    this.build();
    this.listen();
  }

  /* ---- Text stays HTML: always sharp and readable ---- */
  labels() {
    const names = [...this.host.querySelectorAll('.column-names span')].map((el) => el.textContent);
    const make = (name, text, look) => {
      const el = document.createElement('span');
      el.className = name;
      el.textContent = text;
      el.dataset.look = look;
      el.setAttribute('aria-hidden', 'true');
      this.host.append(el);
      return el;
    };
    this.numberEls = this.months.map((m) => make('chart-number num', window.RS.money(m.total), m.look));
    this.nameEls = this.months.map((m, i) => make('chart-month', names[i], m.look));
  }

  colour(name) { return getComputedStyle(this.host).getPropertyValue(name).trim(); }

  mix(a, b, share) { return `#${new this.T.Color(a).lerp(new this.T.Color(b), share).getHexString()}`; }

  /* ---- The plan of the city: x to the right, z towards the person ---- */
  plan() {
    const { clientWidth: width, clientHeight: height } = this.host;
    this.narrow = width < 560;
    const plan = this.narrow
      ? { gap: 1.72, alley: 0.66, road: 1.12, depth: 1.3, high: 5.2, lorry: 0.84 }
      : { gap: clamp((width / height) * 1.18, 2.2, 3.1), alley: 0.78, road: 1.24, depth: 1.55, high: 4.4, lorry: 1 };
    return { ...plan, block: plan.gap - plan.alley };
  }

  build() {
    const { T } = this;
    this.scene?.traverse((o) => { o.geometry?.dispose(); [].concat(o.material || []).forEach((m) => { m.map?.dispose(); m.dispose(); }); });
    this.scene = new T.Scene();
    this.night = document.documentElement.dataset.bsTheme === 'dark';
    this.kit = new this.Lorries(T, { night: this.night, logo: this.host.dataset.logo, changed: () => { if (!this.running) this.draw(); } });
    this.p = this.plan();
    const { gap, block, road, depth, high } = this.p;
    const count = this.months.length;
    const scale = high / Math.max(6, ...this.months.map((m) => m.total)); // one contract alone is not a skyscraper
    this.xs = this.months.map((m, i) => (i - (count - 1) / 2) * gap);
    this.hs = this.months.map((m) => m.total * scale);
    this.side = this.xs[count - 1] + block / 2 + road / 2; // the middle of the streets at both ends
    this.front = depth / 2 + road / 2; // the middle of the avenues in front and behind

    this.lamps = []; // everything that blinks
    this.light();
    this.land();
    this.streets();
    this.towers = this.months.map((month, i) => this.tower(month, i, scale));
    this.crane(this.towers[count - 1]);
    this.traffic();
    this.opened = false;
    this.resize();
  }

  light() {
    const { T, night } = this;
    this.scene.add(new T.HemisphereLight(night ? '#c3cffb' : '#ffffff', night ? '#3a4677' : '#c9d6ee', night ? 2.2 : 2.1));
    const sun = new T.DirectionalLight(night ? '#dbe3ff' : '#fff3dd', night ? 1.5 : 2.1);
    sun.position.set(-7, 11, 8);
    sun.castShadow = true;
    sun.shadow.mapSize.set(2048, 1024);
    Object.assign(sun.shadow.camera, { left: -12, right: 12, top: 7, bottom: -6, near: 1, far: 32 });
    sun.shadow.bias = -0.0006;
    sun.shadow.normalBias = 0.02;
    sun.shadow.radius = 4;
    this.scene.add(sun);
  }

  /* What lies around the city. Pale, so that it never competes with the towers. */
  land() {
    const { T, night, kit } = this;
    this.grass = night ? '#1b2850' : '#dbe7fb';
    const horizon = -this.front - this.p.road / 2 - 4.2; // behind it is the sky
    const ground = kit.block(80, 0.3, 40, kit.material(this.grass), 0, -0.19, horizon + 20);
    ground.castShadow = false;
    this.scene.add(ground);

    const hill = kit.material(night ? '#222f5e' : '#c9d8f4'); const snow = kit.material(night ? '#5d6da6' : '#f7faff');
    [[-10, 1.7, 2.6], [-6.6, 1.2, 2.2], [-2.6, 1.6, 2.7], [1.6, 1.1, 2.2], [5.4, 1.8, 2.8], [9, 1.2, 2.3], [12.4, 1.6, 2.6], [-13.4, 1.3, 2.4]].forEach(([x, h, r], i) => {
      const cone = kit.mesh(new T.ConeGeometry(r, h, 5 + (i % 3)), hill, x, h / 2 - 0.05, horizon, false);
      const cap = kit.mesh(new T.ConeGeometry(r * 0.3, h * 0.3, 5 + (i % 3)), snow, x, h * 0.85 - 0.02, horizon, false);
      cone.rotation.y = cap.rotation.y = i;
      this.scene.add(cone, cap);
    });

    // low houses behind the back avenue
    const houses = new T.InstancedMesh(new T.BoxGeometry(1, 1, 1), kit.material(night ? '#26346a' : '#cddbf6'), 34);
    const place = new T.Matrix4();
    const from = -this.front - this.p.road / 2;
    for (let i = 0; i < houses.count; i += 1) {
      const h = 0.3 + ((i * 53) % 17) / 22; const w = 0.5 + ((i * 29) % 11) / 26;
      place.makeScale(w, h, 0.55).setPosition((i % 17) * 1.12 - 9 + ((i * 31) % 7) / 16, h / 2 - 0.04, from - 1.25 - Math.floor(i / 17) * 1.1);
      houses.setMatrixAt(i, place);
    }
    this.scene.add(houses);

    const { block, depth, road } = this.p;
    this.scene.add(...this.trees([
      ...Array.from({ length: 11 }, (_, i) => [(i - 5) * 1.75 + ((i * 7) % 5) / 9, 0, from - 0.55, 0.7 + ((i * 37) % 10) / 24]),
      ...[-1, 1].flatMap((s) => [0, 1, 2].map((i) => [s * (this.side + road / 2 + 0.6 + (i % 2) * 0.55), 0, -1.5 + i * 1.25, 0.8 + (i % 2) * 0.25])),
      ...this.xs.flatMap((x) => [-1, 1].map((s) => [x + s * (block / 2 - 0.17), 0.05, depth / 2 - 0.18, 0.42])),
    ]));

    this.airship(horizon);
    this.clouds = [];
    if (night) return;
    const white = kit.material('#ffffff');
    [-7, 1.6, 8.6].forEach((x) => {
      const cloud = new T.Group();
      [[0, 0, 0.42], [0.45, -0.06, 0.32], [-0.45, -0.08, 0.3], [0.15, 0.2, 0.3]].forEach(([cx, cy, r]) => cloud.add(kit.mesh(new T.SphereGeometry(r, 10, 8), white, cx, cy, 0, false)));
      cloud.scale.y = 0.75;
      cloud.position.set(x, 0, horizon - 1);
      this.clouds.push(cloud);
      this.scene.add(cloud);
    });
  }

  /* An airship with the company's name drifts over the hills. */
  airship(horizon) {
    const { T, kit } = this;
    this.ship = new T.Group();
    const skin = kit.material('#f4f6fb'); const blue = kit.material('#22376b');
    const hull = kit.mesh(new T.SphereGeometry(0.42, 24, 16), skin, 0, 0, 0, false);
    hull.scale.set(2.3, 1, 1);
    const name = new T.MeshLambertMaterial({ map: kit.branded(512, 312, (g, image, w, h) => g.drawImage(image, 0, 0, w, h)) });
    this.ship.add(hull, kit.block(0.62, 0.38, 0.02, name, 0.05, 0, 0.42, false), kit.block(0.34, 0.11, 0.16, blue, 0.06, -0.47, 0, false));
    [[0.34, 0.02], [0.02, 0.34]].forEach(([h, d]) => [-1, 1].forEach((s) => this.ship.add(kit.block(0.3, h, d, blue, -0.84, h > d ? s * 0.26 : 0, h > d ? 0 : s * 0.26, false))));
    this.ship.position.set(-4, 0, horizon + 0.6);
    this.scene.add(this.ship);
  }

  /* Many equal things are drawn at once: `places` are [x, y, z, size]. */
  many(geometry, material, places, shadow = true) {
    const all = new this.T.InstancedMesh(geometry, material, places.length);
    const place = new this.T.Matrix4();
    places.forEach(([x, y, z, size = 1], i) => all.setMatrixAt(i, place.makeScale(size, size, size).setPosition(x, y, z)));
    all.castShadow = all.receiveShadow = shadow;
    return all;
  }

  trees(places) {
    const { T, night, kit } = this;
    const at = (height) => places.map(([x, y, z, size]) => [x, y + height * size, z, size]);
    return [this.many(new T.BoxGeometry(0.07, 0.24, 0.07), kit.material('#8a6b4f'), at(0.12)), this.many(new T.ConeGeometry(0.2, 0.8, 7), kit.material(night ? '#23604a' : '#4fa873'), at(0.6))];
  }

  /* ---- Streets: one picture on the ground, and a pavement for every block ---- */
  streets() {
    const { T, night, kit, side, front } = this;
    const { gap, alley, road, block, depth } = this.p;
    const wide = side + road / 2 + 0.5; const deep = front + road / 2 + 0.5;
    const k = Math.min(112, 2048 / (2 * wide));
    this.alleys = this.xs.slice(1).map((x) => x - gap / 2);
    const map = kit.texture(Math.round(2 * wide * k), Math.round(2 * deep * k), (g, w, h) => {
      const x = (v) => (v + wide) * k; const z = (v) => (v + deep) * k;
      const loop = (grow, r) => { g.beginPath(); g.roundRect(x(-side - grow), z(-front - grow), 2 * (side + grow) * k, 2 * (front + grow) * k, Math.max(0, r) * k); };
      g.fillStyle = this.grass; g.fillRect(0, 0, w, h);
      g.fillStyle = night ? '#2a3768' : '#eef3fd'; loop(road / 2 + 0.24, 1.2); g.fill(); // pavement
      g.fillStyle = night ? '#222b49' : '#404a58'; loop(road / 2, 1); g.fill();
      if (night) this.xs.concat(this.alleys).forEach((cx) => [-front, front].forEach((cz) => { // light under the street lamps
        const glow = g.createRadialGradient(x(cx), z(cz), 0, x(cx), z(cz), 1.1 * k);
        glow.addColorStop(0, 'rgba(255,214,140,.3)'); glow.addColorStop(1, 'rgba(255,214,140,0)');
        g.fillStyle = glow; g.fillRect(x(cx - 1.1), z(cz - 1.1), 2.2 * k, 2.2 * k);
      }));
      g.strokeStyle = '#e9eef6'; g.lineWidth = 0.035 * k; loop(road / 2 - 0.07, 0.93); g.stroke();
      g.strokeStyle = '#ffc21a'; g.lineWidth = 0.045 * k; g.setLineDash([0.3 * k, 0.22 * k]); loop(0, 0.5); g.stroke(); g.setLineDash([]);
      g.fillStyle = '#e9eef6';
      this.alleys.forEach((cx, n) => {
        [-1, 1].forEach((s) => { // a zebra crossing at both ends
          for (let i = 0; i < 5; i += 1) g.fillRect(x(cx - alley / 2 + 0.07 + i * ((alley - 0.14) / 5)), z(s * (depth / 2 - 0.2) - 0.11), ((alley - 0.14) / 5) * 0.58 * k, 0.22 * k);
        });
        const up = n % 2 ? -1 : 1; // an arrow: every side street goes one way
        g.beginPath();
        [[-0.03, -0.2], [0.03, -0.2], [0.03, 0.02], [0.1, 0.02], [0, 0.2], [-0.1, 0.02], [-0.03, 0.02]].forEach(([ax, az]) => g.lineTo(x(cx + ax), z(az * up)));
        g.fill();
      });
    });
    const plane = kit.mesh(new T.PlaneGeometry(2 * wide, 2 * deep), new T.MeshLambertMaterial({ map }), 0, 0, 0);
    plane.rotation.x = -Math.PI / 2;
    plane.castShadow = false;
    this.scene.add(plane);

    const stone = kit.material(night ? '#34427a' : '#f1f5fd'); const lawn = kit.material(night ? '#23604a' : '#a9d9bb');
    this.scene.add(
      this.many(new T.BoxGeometry(block, 0.05, depth), stone, this.xs.map((x) => [x, 0.025, 0])),
      this.many(new T.BoxGeometry(block - 0.2, 0.02, 0.2), lawn, this.xs.map((x) => [x, 0.055, depth / 2 - 0.18])),
    );
    // street lamps, their arms over the road
    const pole = kit.material(night ? '#7683b8' : '#8c9ab8');
    const bulb = new T.MeshBasicMaterial({ color: night ? '#ffe2a0' : '#ffffff' });
    const lamps = (y, reach) => this.alleys.flatMap((x) => [-1, 1].map((s) => [x, y, s * (front + road / 2 + 0.12 - reach)]));
    this.scene.add(this.many(new T.BoxGeometry(0.03, 0.72, 0.03), pole, lamps(0.36, 0)), this.many(new T.BoxGeometry(0.03, 0.03, 0.26), pole, lamps(0.71, 0.12)), this.many(new T.BoxGeometry(0.07, 0.03, 0.12), bulb, lamps(0.69, 0.24), false));
  }

  /* ---- Towers ---- */

  /* Four by four windows as a picture. Every look has other windows, every status another wall. */
  facade(status, look, paint) {
    const { night } = this;
    const pane = (g, x, y) => {
      if (look === 1) { g.fillRect(x, y + 17, 64, 30); return; } // ribbons
      if (look === 2) { g.fillRect(x + 18, y + 3, 28, 58); return; } // tall strips
      if (look === 3) { g.fillRect(x + 9, y + 14, 19, 37); g.fillRect(x + 36, y + 14, 19, 37); return; } // pairs
      if (look === 4) { g.beginPath(); g.roundRect(x + 16, y + 12, 32, 42, [16, 16, 0, 0]); g.fill(); return; } // arches
      g.fillRect(x + (look ? 7 : 14), y + 13, look ? 50 : 36, 36);
    };
    const wall = { closed: paint, open: this.mix(paint, night ? '#0b1330' : '#ffffff', night ? 0.38 : 0.6), canceled: night ? '#3b4568' : '#a7b1c4' }[status];
    const map = this.kit.texture(256, 256, (g, w, h) => {
      g.fillStyle = wall; g.fillRect(0, 0, w, h);
      for (let n = 0; n < 16; n += 1) {
        const x = (n % 4) * 64; const y = Math.floor(n / 4) * 64; const odd = (n * 7 + look * 3) % 5;
        if (status === 'open') { // glass from floor to ceiling
          g.fillStyle = night ? `rgba(255,226,150,${odd < 2 ? 0.5 : 0.12})` : `rgba(255,255,255,${odd < 2 ? 0.5 : 0.16})`; g.fillRect(x, y, 64, 64);
          g.fillStyle = night ? this.mix(paint, '#ffffff', 0.35) : '#ffffff';
          g.fillRect(x, y, 64, 6); g.fillRect(x, y, 5, 64); g.fillRect(x + 32, y, 3, 64);
        } else {
          if (status === 'canceled') g.fillStyle = night ? '#232b4a' : '#7c879d';
          else if (night) g.fillStyle = odd < 3 ? '#ffdf8c' : this.mix(paint, '#0b1330', 0.72);
          else g.fillStyle = odd < 3 ? '#eef5ff' : '#c3d6f4';
          pane(g, x, y);
        }
      }
    });
    map.wrapS = map.wrapT = this.T.RepeatWrapping;
    return new this.T.MeshLambertMaterial({ map });
  }

  tower(month, i, scale) {
    const { T, kit, night } = this;
    const { block, depth, narrow = this.narrow } = this.p;
    const { look } = month;
    const paint = this.colour(`--tower-${look}`);
    const w = block - 0.26; const d = depth - 0.62; const z = -0.12; const top = this.hs[i];
    const group = new T.Group(); // stands on the pavement
    group.position.set(this.xs[i], 0.05, z);
    const body = new T.Group();
    const tones = [];
    const ledge = kit.material(night ? this.mix(paint, '#ffffff', 0.25) : '#ffffff');
    let y = 0;
    ['closed', 'open', 'canceled'].filter((status) => month[status]).forEach((status) => {
      const h = month[status] * scale;
      const box = new T.BoxGeometry(w, h, d);
      const floors = Math.max(1, Math.round(h / 0.3)) / 4;
      const uv = box.attributes.uv;
      for (let n = 0; n < uv.count; n += 1) {
        const face = Math.floor(n / 4); // right, left, top, bottom, front, back
        const columns = Math.round((face < 2 ? d : w) / 0.3) / 4;
        if (face === 2 || face === 3) uv.setXY(n, 0.005, 0.005);
        else uv.setXY(n, uv.getX(n) * columns, uv.getY(n) * floors);
      }
      const wall = this.facade(status, look, paint);
      wall.userData.tone = new T.Color(paint);
      tones.push(wall);
      body.add(kit.mesh(box, wall, 0, y + h / 2, 0));
      y += h;
      body.add(kit.block(w + 0.07, 0.045, d + 0.07, ledge, 0, y - 0.022, 0)); // a white edge between the parts
    });
    if (top > 0.3) {
      body.add(kit.block(0.26, 0.24, 0.02, kit.material('#24324f'), 0, 0.12, d / 2 + 0.006), kit.block(0.36, 0.03, 0.14, ledge, 0, 0.26, d / 2 + 0.06));
      this.roof(body, look, top, w, d);
    } else if (!month.total) { // an empty plot in the colour of the month
      body.add(kit.block(w, 0.05, d, kit.material(paint), 0, 0.025, 0));
    }
    group.add(body);

    // the total stands on the roof like an advertisement
    const sign = new T.Group();
    const pole = kit.material(night ? '#aab6e0' : '#7d8cab');
    const wide = narrow ? 0.86 : 1.02;
    sign.add(kit.block(0.04, 0.32, 0.04, pole, -wide * 0.32, 0.16, 0), kit.block(0.04, 0.32, 0.04, pole, wide * 0.32, 0.16, 0), kit.block(wide, 0.46, 0.06, new T.MeshBasicMaterial({ color: '#22376b' }), 0, 0.53, 0));
    sign.position.set(0, top, -d / 2 + 0.12);
    group.add(sign);
    this.scene.add(group);
    return { group, body, sign, tones, top, w, d, lift: 0, board: new T.Vector3(this.xs[i], 0.05 + top + 0.53, z - d / 2 + 0.16) };
  }

  /* A little something on every roof, so that each month has its own building. */
  roof(body, look, y, w, d) {
    const { T, kit, night } = this;
    const steel = kit.material(night ? '#8e9bd0' : '#c3cee2'); const front = d * 0.16;
    const lamp = (x, h, z) => {
      const red = new T.MeshBasicMaterial({ color: '#ff5548' });
      this.lamps.push(red);
      body.add(kit.mesh(new T.SphereGeometry(0.035, 8, 6), red, x, y + h, z, false));
    };
    if (look === 0) { // a water tank
      const tank = kit.material('#c08a5a');
      body.add(kit.mesh(new T.CylinderGeometry(0.13, 0.13, 0.2, 14), tank, -w * 0.27, y + 0.16, front), kit.mesh(new T.ConeGeometry(0.15, 0.09, 14), kit.material('#8d5f3b'), -w * 0.27, y + 0.3, front), kit.block(0.2, 0.1, 0.18, steel, w * 0.24, y + 0.05, front));
    } else if (look === 1) { // ventilation and an aerial
      body.add(kit.block(0.22, 0.12, 0.2, steel, -w * 0.26, y + 0.06, front), kit.block(0.22, 0.12, 0.2, steel, 0.02, y + 0.06, front), kit.block(0.018, 0.5, 0.018, steel, w * 0.34, y + 0.25, front));
      lamp(w * 0.34, 0.5, front);
    } else if (look === 2) { // a landing place for a helicopter
      const pad = kit.texture(128, 128, (g) => {
        g.fillStyle = '#4b566b'; g.fillRect(0, 0, 128, 128);
        g.strokeStyle = '#ffffff'; g.lineWidth = 9; g.beginPath(); g.arc(64, 64, 50, 0, 7); g.stroke();
        g.fillStyle = '#ffffff'; g.fillRect(42, 36, 11, 56); g.fillRect(75, 36, 11, 56); g.fillRect(48, 58, 32, 11);
      });
      const grey = kit.material('#4b566b');
      const disc = kit.mesh(new T.CylinderGeometry(0.29, 0.29, 0.03, 28), [grey, new T.MeshLambertMaterial({ map: pad }), grey], 0, y + 0.02, front);
      disc.rotation.y = Math.PI / 2;
      body.add(disc);
    } else if (look === 3) { // blue domes, as in Samarkand
      const tile = kit.material('#1fa7b8');
      [[-w * 0.24, 0.13], [w * 0.24, 0.13]].forEach(([x, r]) => {
        const dome = kit.mesh(new T.SphereGeometry(r, 16, 10, 0, 2 * Math.PI, 0, Math.PI / 2), tile, x, y + 0.08, front);
        dome.scale.y = 1.35;
        body.add(kit.mesh(new T.CylinderGeometry(r * 0.9, r * 0.9, 0.09, 16), kit.material('#f2e3c2'), x, y + 0.045, front), dome);
      });
    } else if (look === 4) { // a garden
      body.add(kit.block(w * 0.8, 0.03, d * 0.4, kit.material(night ? '#23604a' : '#7cc598'), 0, y + 0.015, front));
      body.add(...this.trees([-0.3, 0, 0.3].map((s, i) => [w * s, y + 0.02, front, 0.26 + (i % 2) * 0.08])));
    } else { // solar panels
      [-0.24, 0.24].forEach((s) => {
        const panel = kit.block(w * 0.38, 0.02, 0.26, kit.material('#27407c'), w * s, y + 0.09, front);
        panel.rotation.x = 0.5;
        body.add(panel);
      });
    }
  }

  /* The last month is not over: its tower is still being built. */
  crane(tower) {
    const { T, kit } = this;
    const yellow = kit.material('#f2b01e'); const grey = kit.material('#77839a');
    const crane = new T.Group();
    crane.position.set(tower.w / 2 - 0.08, tower.top, -tower.d / 2 + 0.1);
    this.arm = new T.Group();
    this.arm.position.y = 1.16;
    this.arm.add(kit.block(1.45, 0.05, 0.05, yellow, 0.42, 0, 0), kit.block(0.2, 0.15, 0.12, grey, -0.26, -0.05, 0), kit.block(0.13, 0.14, 0.13, kit.material('#ffffff'), 0.09, -0.09, 0), kit.block(0.04, 0.2, 0.04, yellow, 0, 0.1, 0));
    this.rope = kit.block(0.014, 1, 0.014, grey, 0.98, 0, 0);
    this.load = kit.block(0.3, 0.09, 0.2, tower.tones[0] ? kit.material(`#${tower.tones[0].userData.tone.getHexString()}`) : yellow, 0.98, 0, 0);
    this.arm.add(this.rope, this.load);
    const red = new T.MeshBasicMaterial({ color: '#ff5548' });
    this.lamps.push(red);
    crane.add(kit.block(0.07, 1.16, 0.07, yellow, 0, 0.58, 0), this.arm, kit.mesh(new T.SphereGeometry(0.04, 8, 6), red, 0, 1.38, 0, false));
    tower.sign.parent.add(crane);
    tower.crane = crane;
  }

  /* Whatever moves on its own. */
  live(dt) {
    const { clock } = this;
    this.arm.rotation.y = -0.75 + Math.sin(clock * 0.33) * 0.75;
    const rope = 0.34 + (1 + Math.sin(clock * 0.47)) * 0.16;
    this.rope.scale.y = rope; this.rope.position.y = -rope / 2;
    this.load.position.y = -rope - 0.04;
    this.lamps.forEach((lamp, i) => lamp.color.set((clock * 0.8 + i * 0.37) % 1 < 0.55 ? '#ff5548' : '#7d2a2a'));
    this.ship.position.x += dt * 0.16;
    if (this.ship.position.x > 14) this.ship.position.x = -14;
    this.ship.position.y = this.shipHeight + Math.sin(clock * 0.5) * 0.06;
    this.clouds.forEach((cloud, i) => { cloud.position.x += dt * (0.1 + i * 0.03); if (cloud.position.x > 13) cloud.position.x = -13; });
  }

  /* ---- Lorries ---- */
  tanker() {
    const { T, kit } = this;
    const steel = kit.material('#dfe6f2');
    const tanker = new T.Group();
    const tank = kit.mesh(new T.CylinderGeometry(0.22, 0.22, 0.86, 20), steel, -0.2, 0.44, 0);
    tank.rotation.z = Math.PI / 2;
    tanker.add(kit.block(1.12, 0.06, 0.3, kit.material('#2a323f'), 0, 0.14, 0), kit.cab('#d8443f', 0.42, 0.42), tank, kit.block(0.05, 0.05, 0.47, kit.material('#d8443f'), -0.2, 0.66, 0), kit.block(0.1, 0.06, 0.1, kit.material('#8e9bb5'), 0.02, 0.68, 0));
    kit.wheels(tanker, [0.42, -0.18, -0.42], 0.105, 0.48);
    return tanker;
  }

  traffic() {
    const { kit, side, front } = this;
    const { road, lorry } = this.p;
    const outer = { x: side + road / 4, z: front + road / 4 }; const inner = { x: side - road / 4, z: front - road / 4 };
    // around the whole city, against the clock
    const round = [{ x: outer.x, z: outer.z }, { x: outer.x, z: -outer.z }, { x: -outer.x, z: -outer.z }, { x: -outer.x, z: outer.z }];
    const around = (corner) => round[(round.findIndex((c) => c.x === corner.x && c.z === corner.z) + 1) % 4];
    // through the side streets with right turns only, so nobody crosses the other lane
    const ups = [-inner.x, ...this.alleys.filter((x, k) => k % 2)]; const downs = [...this.alleys.filter((x, k) => !(k % 2)), inner.x];
    const roam = (corner, here) => {
      if (here.z === corner.z) return { x: corner.x, z: -corner.z }; // to the end of the side street
      const choice = corner.z > 0 ? ups.filter((x) => x < corner.x - 1) : downs.filter((x) => x > corner.x + 1);
      return { x: any(choice), z: corner.z };
    };
    this.inner = inner;

    const start = (route, parts, speed, at) => {
      const from = kit.rolling.length;
      const made = parts();
      const truck = { route, speed, parts: made, wheels: kit.rolling.splice(from), at, v: speed, wait: 0, rude: 0, stuck: 0, hop: -1 };
      truck.nose = Math.max(...made.map((p) => p.at + p.nose)) * lorry; truck.tail = Math.min(...made.map((p) => p.at - p.tail)) * lorry;
      made.forEach(({ body }) => { body.scale.setScalar(lorry); this.scene.add(body); });
      return truck;
    };
    const roadStar = () => {
      const { tractor, trailer } = kit.roadStar();
      return [{ body: tractor, at: 0, axles: [0.22, -0.22], nose: 0.4, tail: 0.36 }, { body: trailer, at: -0.98, axles: [0.62, -0.44], nose: 0.75, tail: 0.75 }];
    };
    const single = (make) => () => [{ body: make(), at: 0, axles: [0.4, -0.28], nose: 0.62, tail: 0.62 }];
    const loop = () => new Route({ x: -outer.x + 1, z: outer.z }, round[0], 0.8, around);
    const xs = this.xs; const last = xs.length - 1;
    this.trucks = [
      start(loop(), roadStar, 1.15, outer.x + xs[2] + 0.4),
      start(loop(), single(() => this.tanker()), 1.1, 2 * outer.x + 2 * outer.z + outer.x - 2),
      start(new Route({ x: xs[last], z: inner.z }, { x: ups[ups.length - 1], z: inner.z }, 0.46, roam), single(() => kit.tipper()), 1, 1),
      start(new Route({ x: xs[0], z: -inner.z }, { x: downs[1], z: -inner.z }, 0.46, roam), single(() => kit.flatbed()), 1.05, 1.2),
    ];
    if (!this.narrow) this.trucks.push(start(new Route({ x: xs[2], z: inner.z }, { x: ups[1], z: inner.z }, 0.5, roam), roadStar, 0.95, 2.1));
    this.trucks.forEach((truck) => this.put(truck));
  }

  /* How much free road lies ahead. */
  room(truck) {
    const nose = truck.at + truck.nose;
    let free = SIGHT;
    if (truck.stuck > 0) return free;
    const others = this.trucks.filter((other) => other !== truck);
    for (let d = 0.1; d < free; d += 0.2) {
      const spot = truck.route.at(nose + d);
      if (others.some((other) => other.line.some((p) => Math.hypot(p.x - spot.x, p.z - spot.z) < CLOSE))) { free = d; break; }
    }
    // at the end of a side street: wait until the avenue is empty
    if (truck.rude <= 0) truck.route.gates.forEach((gate) => {
      const d = gate.at - nose - 0.02;
      if (d < 0 || d > free) return;
      const busy = others.some(({ line }) => {
        const far = Math.abs(line[line.length - 1].z - gate.z) < 0.25 ? 2.4 : 0.7; // not for a lorry that is turning off
        return line.some((p) => {
          const before = (gate.x - p.x) * gate.way;
          return Math.abs(p.z - gate.z) < 0.25 && before > -0.9 && before < far;
        });
      });
      if (busy) free = d;
    });
    return free;
  }

  put(truck) {
    const { route, at } = truck;
    truck.line = [];
    for (let d = truck.tail; d <= truck.nose; d += 0.3) truck.line.push(route.at(at + d));
    const jump = truck.hop >= 0 ? Math.sin(truck.hop * Math.PI) * 0.7 : 0;
    truck.parts.forEach(({ body, at: place, axles }, k) => {
      const size = body.scale.x;
      const a = route.at(at + (place + axles[0]) * size); const b = route.at(at + (place + axles[1]) * size);
      const share = axles[1] / (axles[1] - axles[0]);
      body.position.set(b.x + (a.x - b.x) * share, 0.005 + jump + (truck.v > 0.05 ? Math.sin(this.clock * 23 + k) * 0.004 : 0), b.z + (a.z - b.z) * share);
      body.rotation.y = Math.atan2(b.z - a.z, a.x - b.x);
      body.rotation.z = jump ? Math.sin(truck.hop * Math.PI * 2) * 0.14 : 0;
    });
  }

  drive(dt) {
    this.trucks.forEach((truck) => {
      const bend = truck.route.at(truck.at + truck.nose + 0.1).bend || truck.route.at(truck.at + truck.tail * 0.5).bend;
      const wish = Math.min(truck.speed * (bend ? 0.66 : 1), Math.sqrt(3 * Math.max(0, this.room(truck) - 0.16)));
      truck.v = Math.max(0, truck.v + clamp(wish - truck.v, -3.4 * dt, 1.1 * dt));
      truck.wait = truck.v < 0.02 ? truck.wait + dt : 0;
      truck.rude = truck.wait > 8 ? 1.5 : truck.rude - dt; // whoever waits too long goes first
      truck.stuck = truck.wait > 14 ? 1.5 : truck.stuck - dt; // and drives on whatever happens
      if (truck.hop >= 0) { truck.hop += dt * 1.9; if (truck.hop > 1) truck.hop = -1; }
      const way = truck.v * dt;
      truck.at += way;
      truck.wheels.forEach(({ wheel, radius }) => { wheel.rotation.z -= way / (radius * this.p.lorry); });
      truck.route.forget(truck.at + truck.tail - 1);
      this.put(truck);
    });
  }

  /* ---- Opening: the towers rise one after another ---- */
  open(time) {
    let done = true;
    this.towers.forEach((tower, i) => {
      tower.body.scale.y = Math.max(0.001, bounce((time - 0.1 - i * 0.11) / 0.8));
      const t = (time - 0.75 - i * 0.11) / 0.4;
      [tower.sign, tower.crane].forEach((part) => { if (part) { part.visible = t > 0; part.scale.y = Math.max(0.01, bounce(t)); } });
      this.numberEls[i].style.opacity = clamp(t * 2 - 1, 0, 1);
      if (t < 1) done = false;
    });
    this.opened = done;
  }

  /* ---- Size, camera and labels ---- */
  resize() {
    const width = this.host.clientWidth; const height = this.host.clientHeight;
    if (!width || !height || this.hidden) return;
    const plan = this.plan();
    if (Math.abs(plan.gap - this.p.gap) > 0.1) { this.build(); if (!this.running) this.still(); return; }
    this.width = width; this.height2d = height;
    this.renderer.setPixelRatio(Math.min(devicePixelRatio || 1, this.weak ? 1 : 2));
    this.renderer.setSize(width, height, false);
    this.camera.aspect = width / height;
    this.fit();
    if (!this.running) this.draw();
  }

  /* As near as possible while the signs, the streets and the names of the months stay in the picture, from every side. */
  fit() {
    const { xs, hs, p } = this;
    const edge = this.narrow ? xs[xs.length - 1] + p.block / 2 : this.side + p.road / 2;
    const near = this.front + p.road / 2;
    const seen = [[-edge, 0, near], [edge, 0, near], [-edge, 0, -near], [edge, 0, -near]];
    xs.forEach((x, i) => seen.push([x, hs[i] + (i === xs.length - 1 ? 1.5 : 0.95), -0.5]));
    const top = 1 - 16 / this.height2d; const bottom = -1 + 80 / this.height2d; // room for the names below
    const turns = [-1, 0, 1];
    this.distance = 40; this.middles = [1.5, 1.5, 1.5]; // the height in the middle of the picture, for each turn
    for (let n = 0; n < 5; n += 1) {
      let much = 0;
      this.middles = turns.map((turn, i) => {
        this.look({ x: turn, y: 0 });
        const spots = seen.map((spot) => { const { x, y } = this.project(...spot); return { x, y }; });
        const low = Math.min(...spots.map((v) => v.y)); const high = Math.max(...spots.map((v) => v.y));
        much = Math.max(much, Math.max(...spots.map((v) => Math.abs(v.x))) / 0.985, (high - low) / (top - bottom));
        return this.middles[i] + ((high + low - top - bottom) / 2) * this.distance * Math.tan((this.camera.fov * Math.PI) / 360) / Math.cos(0.42);
      });
      this.distance *= much;
    }
    // what flies stays in the upper part of the picture, however high the towers are
    this.look({ x: 0, y: 0 });
    const z = this.ship.position.z; const ground = this.project(0, 0, z).y; const unit = this.project(0, 1, z).y - ground;
    this.shipHeight = (0.66 - ground) / unit;
    this.clouds.forEach((cloud, i) => { cloud.position.y = ([0.72, 0.86, 0.6][i] - ground) / unit; });
  }

  look(view = this.view) {
    const turn = 0.16 + view.x * 0.2; const tilt = 0.42 - view.y * 0.1;
    const d = this.distance; const [left, straight, right] = this.middles;
    const middle = straight + (view.x < 0 ? left - straight : right - straight) * Math.abs(view.x);
    this.camera.position.set(Math.sin(turn) * Math.cos(tilt) * d, middle + Math.sin(tilt) * d, Math.cos(turn) * Math.cos(tilt) * d);
    this.camera.near = Math.max(1, d - 30); this.camera.far = d + 40;
    this.camera.updateProjectionMatrix();
    this.camera.lookAt(0, middle, 0);
    this.camera.updateMatrixWorld();
  }

  project(x, y, z) { return (this.vector ||= new this.T.Vector3()).set(x, y, z).project(this.camera); }

  spot(x, y, z) {
    const v = this.project(x, y, z);
    return [((v.x + 1) / 2) * this.width, ((1 - v.y) / 2) * this.height2d];
  }

  write() {
    const near = this.front + this.p.road / 2 + 0.16;
    this.towers.forEach((tower, i) => {
      const [nx, ny] = this.spot(tower.board.x, tower.board.y, tower.board.z);
      this.numberEls[i].style.transform = `translate(-50%, -50%) translate(${nx.toFixed(1)}px, ${ny.toFixed(1)}px)`;
      const [mx, my] = this.spot(this.xs[i], 0, near);
      this.nameEls[i].style.transform = `translate(-50%, 0) translate(${mx.toFixed(1)}px, ${my.toFixed(1)}px)`;
      const [left] = this.spot(this.xs[i] - tower.w / 2, 0, tower.d / 2); const [right] = this.spot(this.xs[i] + tower.w / 2, 0, tower.d / 2);
      const [, foot] = this.spot(this.xs[i], 0, this.p.depth / 2);
      Object.assign(this.columns[i].style, { left: `${(left - 6).toFixed(1)}px`, width: `${(right - left + 12).toFixed(1)}px`, top: `${(ny - 14).toFixed(1)}px`, height: `${(foot - ny + 14).toFixed(1)}px` });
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
      if (this.running) this.open(99); else this.still();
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
    // a tap on a lorry makes it jump
    this.canvas.addEventListener('click', (event) => {
      const area = this.host.getBoundingClientRect();
      const x = event.clientX - area.left; const y = event.clientY - area.top;
      this.trucks.forEach((truck) => {
        const hit = truck.line.some((p) => { const [tx, ty] = this.spot(p.x, 0.35, p.z); return Math.hypot(tx - x, ty - y) < 24; });
        if (hit && truck.hop < 0) truck.hop = 0;
      });
    });
    this.canvas.addEventListener('webglcontextlost', () => { this.stop(); this.lost?.(); });
  }

  /* Behind the line graph nothing is drawn. */
  hide(hidden) {
    this.hidden = hidden;
    if (hidden) this.columns.forEach((column) => ['left', 'top', 'width', 'height'].forEach((side) => { column.style[side] = ''; }));
    else this.resize();
    this.play();
  }

  stop() { cancelAnimationFrame(this.frame); this.running = false; }

  still() { this.open(99); this.live(0); this.draw(); }

  play() {
    if (this.hidden) { this.stop(); return; }
    if (calm.matches) { this.stop(); this.still(); return; }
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
    const dt = clamp(passed / 1000, 0, 0.05);
    this.last = now;
    this.clock += dt;
    if (!this.opened) this.open(this.clock);
    const aim = this.pointer.active ? this.pointer : { x: Math.sin(this.clock * 0.3) * 0.4, y: 0 };
    this.view.x += (aim.x - this.view.x) * Math.min(1, dt * 2.6);
    this.view.y += (aim.y - this.view.y) * Math.min(1, dt * 2.6);
    this.towers.forEach((tower, i) => {
      tower.lift += ((i === this.hovered ? 1 : 0) - tower.lift) * Math.min(1, dt * 10);
      tower.group.scale.set(1 + tower.lift * 0.07, 1, 1 + tower.lift * 0.07);
      tower.tones.forEach((wall) => wall.emissive.copy(wall.userData.tone).multiplyScalar(tower.lift * 0.3));
    });
    this.drive(dt);
    this.live(dt);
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
