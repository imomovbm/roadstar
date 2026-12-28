/* The 3D models on the product page (showroom.js). There is one for every kind in products/kinds.py.
 *
 * Built from the same parts as the lorries in lorries.js. Everything looks along +x and stands on y = 0.
 * models[kind](kit) gives { body, act, seconds, drives, size }:
 *   act(t)   shows what the thing does; t runs from 0 to 1 and ends in the pose it began with
 *   seconds  how long that takes
 *   drives   how far the wheels roll meanwhile
 *   size     length of the thing, so that the camera can fit it
 *   high     for a thing that rises while it works: how much higher the camera looks
 *   turn     the side to look at while it works, for things that are seen best from there
 */
const PI = Math.PI;
const wave = (t) => (1 - Math.cos(t * 2 * PI)) / 2; // 0, up to 1, back to 0
const ease = (t) => { const x = Math.min(1, Math.max(0, t)); return x * x * (3 - 2 * x); };
const between = (t, from, to) => ease((t - from) / (to - from));
/* up from a to b, stay, down from c to d */
const hold = (t, a, b, c, d) => between(t, a, b) - between(t, c, d);

/* ---- Shared parts ---- */
const group = (kit, ...children) => { const made = new kit.T.Group(); made.add(...children); return made; };
const at = (thing, x, y, z = 0) => { thing.position.set(x, y, z); return thing; };

function rod(kit, radius, length, material, axis, x, y, z = 0, end = radius, sides = 28) {
  const mesh = kit.mesh(new kit.T.CylinderGeometry(end, radius, length, sides), material, x, y, z);
  if (axis === 'x') mesh.rotation.z = -PI / 2;
  if (axis === 'z') mesh.rotation.x = PI / 2;
  return mesh;
}

function lorry(kit, paint, { tall = 0.46, wheels = [0.42, -0.2, -0.45] } = {}) {
  const body = group(kit, kit.block(1.22, 0.06, 0.3, kit.material('#2a323f'), -0.05, 0.15, 0), kit.cab(paint, 0.42, tall));
  kit.wheels(body, wheels, 0.115, 0.52);
  return body;
}

const drawn = (kit, w, h, draw) => new kit.T.MeshLambertMaterial({ map: kit.texture(w, h, draw) });

/* A closed box with pictures on both long sides and two doors that open at the back. */
function closed(kit, body, colour, side) {
  const plain = kit.material(colour);
  const sided = drawn(kit, 512, 320, (g, w, h) => { g.fillStyle = colour; g.fillRect(0, 0, w, h); side(g, w, h); });
  const inside = kit.material('#2a3a66');
  body.add(kit.mesh(new kit.T.BoxGeometry(0.8, 0.52, 0.5), [plain, inside, plain, plain, sided, sided], -0.22, 0.45, 0));
  body.add(kit.block(0.01, 0.3, 0.28, kit.material('#c79b62'), -0.622, 0.35, 0));
  return [-1, 1].map((s) => {
    const hinge = at(new kit.T.Group(), -0.635, 0.45, s * 0.25);
    hinge.add(kit.block(0.02, 0.5, 0.245, plain, 0, 0, -s * 0.1225), kit.block(0.015, 0.36, 0.02, kit.material('#7384a5'), -0.014, 0, -s * 0.2));
    body.add(hinge);
    return { hinge, s };
  });
}
const swing = (doors, open) => doors.forEach(({ hinge, s }) => { hinge.rotation.y = s * open * 1.9; });

function gear(kit, radius, teeth, colour) {
  const paint = kit.material(colour);
  const wheel = new kit.T.Group();
  wheel.add(rod(kit, radius * 0.82, 0.2, paint, 'z', 0, 0));
  for (let i = 0; i < teeth; i += 1) {
    const angle = (i / teeth) * 2 * PI;
    const tooth = kit.block(radius * 0.3, radius * 0.27, 0.2, paint, Math.cos(angle) * radius * 0.9, Math.sin(angle) * radius * 0.9, 0);
    tooth.rotation.z = angle;
    wheel.add(tooth);
  }
  wheel.add(rod(kit, radius * 0.4, 0.22, kit.material('#e6ebf5'), 'z', 0, 0), rod(kit, radius * 0.2, 0.24, kit.material('#2a323f'), 'z', 0, 0));
  return wheel;
}

/* A round thing whose flat faces carry a picture. */
function disc(kit, radius, thick, rim, face) {
  const faces = drawn(kit, 256, 256, face);
  const mesh = kit.mesh(new kit.T.CylinderGeometry(radius, radius, thick, 48), [rim, faces, faces]);
  mesh.rotation.x = PI / 2;
  const wheel = new kit.T.Group(); // turns around z
  wheel.add(mesh);
  return wheel;
}
const spot = (g, x, y, r, colour) => { g.fillStyle = colour; g.beginPath(); g.arc(x, y, r, 0, 2 * PI); g.fill(); };
const ring = (g, count, far, r, colour) => { for (let i = 0; i < count; i += 1) spot(g, 128 + far * Math.cos((i / count) * 2 * PI), 128 + far * Math.sin((i / count) * 2 * PI), r, colour); };

/* ---- The models ---- */
export const models = {
  lorry(kit) {
    const { tractor, trailer, lamps } = kit.roadStar({ close: true });
    const body = group(kit, at(tractor, 0.72, 0), at(trailer, -0.27, 0));
    return { body, size: 2.2, seconds: 2.6, drives: 5,
      act: (t) => {
        lamps.blink.color.set(t > 0 && t < 1 && (t * 6) % 1 < 0.5 ? '#ffb01f' : '#7a4a12');
        tractor.rotation.y = Math.sin(t * 2 * PI) * 0.14;
        trailer.rotation.y = -Math.sin(t * 2 * PI) * 0.05;
      } };
  },

  tractor(kit) {
    const { tractor } = kit.roadStar({ close: true });
    tractor.add(rod(kit, 0.13, 0.03, kit.material('#6b7689'), 'y', -0.22, 0.2));
    const smoke = [-1, 1].flatMap((s) => [0, 1, 2].map((i) => {
      const puff = kit.mesh(new kit.T.SphereGeometry(0.05, 10, 8), kit.material('#aeb8c9', { transparent: true, opacity: 0 }), -0.05, 0.7, s * 0.2, false);
      tractor.add(puff);
      return { puff, i };
    }));
    return { body: group(kit, tractor), size: 1.05, seconds: 2.6, drives: 4,
      act: (t) => smoke.forEach(({ puff, i }) => {
        const age = (t * 3 + i / 3) % 1;
        puff.material.opacity = t > 0 && t < 1 ? 0.7 * (1 - age) : 0;
        puff.position.set(-0.05 - age * 0.3, 0.7 + age * 0.28, puff.position.z);
        puff.scale.setScalar(0.6 + age * 1.6);
      }) };
  },

  trailer(kit) {
    const { trailer, lamps } = kit.roadStar({ close: true });
    const steel = kit.material('#8e9bb5');
    [-1, 1].forEach((s) => trailer.add(kit.block(0.04, 0.2, 0.04, steel, 0.42, 0.11, s * 0.17), kit.block(0.1, 0.02, 0.1, steel, 0.42, 0.01, s * 0.17)));
    return { body: group(kit, trailer), size: 1.55, seconds: 2.2, drives: 0,
      act: (t) => { lamps.blink.color.set(t > 0 && t < 1 && (t * 5) % 1 < 0.5 ? '#ffb01f' : '#7a4a12'); lamps.brake.color.set(t > 0 && t < 1 ? '#ff6a5d' : '#d23a2e'); } };
  },

  tipper(kit) {
    const body = lorry(kit, '#f08a24');
    const paint = kit.material('#f59b3c'); const edge = kit.material('#c96d10');
    const bed = at(new kit.T.Group(), -0.62, 0.21);
    bed.add(kit.block(0.8, 0.05, 0.5, paint, 0.4, 0.03, 0), kit.block(0.04, 0.32, 0.5, paint, 0.79, 0.19, 0));
    [-1, 1].forEach((s) => {
      bed.add(kit.block(0.8, 0.32, 0.03, paint, 0.4, 0.19, s * 0.245), kit.block(0.84, 0.035, 0.05, edge, 0.4, 0.36, s * 0.245));
      [0.14, 0.4, 0.66].forEach((x) => bed.add(kit.block(0.035, 0.3, 0.02, edge, x, 0.19, s * 0.265)));
    });
    const tail = at(new kit.T.Group(), 0.01, 0.35);
    tail.add(kit.block(0.03, 0.3, 0.46, edge, 0, -0.15, 0));
    const sand = kit.mesh(new kit.T.SphereGeometry(0.3, 18, 10), kit.material('#d9b777'), 0.4, 0.2, 0);
    sand.scale.set(1.2, 0.95, 0.74);
    bed.add(tail, sand);
    const heap = kit.mesh(new kit.T.ConeGeometry(0.26, 0.22, 18), kit.material('#d9b777'), -0.86, 0.01, 0);
    heap.scale.setScalar(0.001);
    body.add(bed, heap);
    return { body, size: 1.5, high: 0.16, seconds: 3.6, drives: 0,
      act: (t) => {
        const up = hold(t, 0, 0.3, 0.62, 0.88);
        const gone = hold(t, 0.22, 0.5, 0.9, 1);
        bed.rotation.z = up * 0.82;
        tail.rotation.z = -up * 1.0;
        sand.position.x = 0.4 - gone * 0.36;
        sand.scale.set(1.2 * (1 - gone * 0.9), 0.95 * (1 - gone * 0.95), 0.74 * (1 - gone * 0.6));
        heap.scale.setScalar(Math.max(0.001, gone));
        heap.position.y = 0.11 * gone;
      } };
  },

  flatbed(kit) {
    const body = lorry(kit, '#2fa36b', { tall: 0.42 });
    const steel = kit.material('#dfe6f2');
    body.add(kit.block(0.82, 0.05, 0.5, steel, -0.22, 0.21, 0));
    [-1, 1].forEach((s) => body.add(kit.block(0.82, 0.11, 0.02, steel, -0.22, 0.28, s * 0.245)));
    body.add(kit.block(0.02, 0.11, 0.5, steel, -0.63, 0.28, 0));
    const crate = (size, x, z) => {
      const wood = drawn(kit, 128, 128, (g) => { g.fillStyle = '#d0a469'; g.fillRect(0, 0, 128, 128); g.strokeStyle = '#a07238'; g.lineWidth = 12; g.strokeRect(6, 6, 116, 116); g.beginPath(); g.moveTo(10, 118); g.lineTo(118, 10); g.stroke(); });
      const box = kit.block(size, size, size, wood, x, 0.235 + size / 2, z);
      body.add(box);
      return { box, floor: box.position.y };
    };
    const load = [crate(0.27, -0.44, 0.05), crate(0.22, -0.14, -0.08), crate(0.17, 0.06, 0.1)];
    return { body, size: 1.35, seconds: 2.8, drives: 0,
      act: (t) => load.forEach(({ box, floor }, i) => {
        const away = 1 - (t === 0 || t === 1 ? 1 : between(t, 0.08 + i * 0.2, 0.34 + i * 0.2));
        box.position.y = floor + away * 0.75;
        box.rotation.y = away * 1.2;
        box.visible = away < 0.98;
      }) };
  },

  van(kit) {
    const body = lorry(kit, '#4154f1');
    const doors = closed(kit, body, '#dde5f6', (g, w, h) => { g.fillStyle = '#4154f1'; g.fillRect(0, h * 0.62, w, h * 0.16); });
    return { body, size: 1.35, seconds: 3, drives: 0, turn: 2.2, act: (t) => swing(doors, hold(t, 0.05, 0.35, 0.65, 0.95)) };
  },

  fridge(kit) {
    const body = lorry(kit, '#1f9bc1');
    const doors = closed(kit, body, '#d4eef7', (g, w, h) => {
      g.strokeStyle = '#1f9bc1'; g.lineWidth = 16; g.lineCap = 'round';
      for (let i = 0; i < 3; i += 1) {
        g.save(); g.translate(w / 2, h / 2); g.rotate((i * PI) / 3);
        g.beginPath(); g.moveTo(0, -105); g.lineTo(0, 105); [-1, 1].forEach((s) => { g.moveTo(-26, s * 92); g.lineTo(0, s * 64); g.lineTo(26, s * 92); }); g.stroke();
        g.restore();
      }
    });
    const fan = at(new kit.T.Group(), 0.265, 0.62);
    const blade = kit.material('#5f7486');
    [0, 1].forEach((i) => { const b = kit.block(0.02, 0.2, 0.05, blade, 0, 0, 0); b.rotation.x = (i * PI) / 2; fan.add(b); });
    body.add(kit.block(0.08, 0.2, 0.36, kit.material('#9db4c4'), 0.2, 0.62, 0), fan);
    return { body, size: 1.35, seconds: 3, drives: 3, act: (t) => { fan.rotation.x = t * 12 * PI; swing(doors, 0); } };
  },

  tanker(kit) {
    const body = lorry(kit, '#7a57d1');
    const skin = drawn(kit, 256, 256, (g) => { g.fillStyle = '#cfd8ea'; g.fillRect(0, 0, 256, 256); g.fillStyle = '#7a57d1'; g.fillRect(0, 118, 256, 20); });
    const steel = kit.material('#cfd8ea');
    const tank = at(new kit.T.Group(), -0.22, 0.46);
    tank.add(rod(kit, 0.25, 0.66, steel, 'x', 0, 0));
    [-1, 1].forEach((s) => { const end = kit.mesh(new kit.T.SphereGeometry(0.25, 24, 14), steel, s * 0.33, 0, 0); end.scale.x = 0.4; tank.add(end); });
    [-0.24, 0, 0.24].forEach((x) => tank.add(rod(kit, 0.256, 0.03, kit.material('#7a57d1'), 'x', x, 0)));
    const lid = at(new kit.T.Group(), -0.07, 0.27);
    lid.add(rod(kit, 0.075, 0.03, kit.material('#6b7689'), 'y', 0.07, 0.03));
    tank.add(rod(kit, 0.065, 0.07, kit.material('#8e9bb5'), 'y', 0, 0.26), lid);
    body.add(tank, kit.block(0.7, 0.02, 0.1, skin, -0.22, 0.215, 0.2));
    return { body, size: 1.35, seconds: 2.8, drives: 3, act: (t) => { lid.rotation.z = hold(t, 0.1, 0.35, 0.65, 0.9) * 1.7; } };
  },

  mixer(kit) {
    const body = lorry(kit, '#d9534f');
    const skin = drawn(kit, 512, 256, (g, w, h) => {
      g.fillStyle = '#e3e9f5'; g.fillRect(0, 0, w, h);
      g.fillStyle = '#d9534f';
      for (let i = -1; i < 4; i += 1) { g.beginPath(); g.moveTo(i * 170, 0); g.lineTo(i * 170 + 60, 0); g.lineTo(i * 170 + 230, h); g.lineTo(i * 170 + 170, h); g.fill(); }
    });
    const drum = new kit.T.Group();
    drum.add(rod(kit, 0.26, 0.26, skin, 'x', 0, 0), rod(kit, 0.26, 0.28, skin, 'x', 0.27, 0, 0, 0.12), rod(kit, 0.13, 0.32, skin, 'x', -0.29, 0, 0, 0.26));
    const tilt = at(group(kit, drum), -0.19, 0.5);
    tilt.rotation.z = -0.2;
    const steel = kit.material('#8e9bb5');
    body.add(tilt, kit.block(0.06, 0.26, 0.3, steel, 0.17, 0.3, 0), kit.block(0.05, 0.36, 0.3, steel, -0.6, 0.35, 0));
    const chute = kit.block(0.24, 0.03, 0.12, steel, -0.72, 0.4, 0);
    chute.rotation.z = 0.6;
    body.add(chute);
    return { body, size: 1.45, seconds: 3.2, drives: 3, act: (t) => { drum.rotation.x = ease(t) * 4 * PI; } };
  },

  crane(kit) {
    const body = lorry(kit, '#e0a100', { tall: 0.42 });
    const paint = kit.material('#e0a100'); const dark = kit.material('#2a323f');
    body.add(kit.block(0.82, 0.05, 0.5, kit.material('#dfe6f2'), -0.22, 0.21, 0));
    const mast = at(new kit.T.Group(), 0.08, 0.24);
    mast.add(rod(kit, 0.09, 0.08, dark, 'y', 0, 0.02), kit.block(0.12, 0.3, 0.14, paint, 0, 0.2, 0));
    const boom = at(new kit.T.Group(), 0, 0.34);
    boom.add(kit.block(0.72, 0.075, 0.075, paint, -0.36, 0, 0), kit.block(0.24, 0.05, 0.05, kit.material('#f3c33c'), -0.8, 0, 0));
    boom.rotation.z = -0.3;
    const load = new kit.T.Group();
    load.add(rod(kit, 0.008, 0.26, dark, 'y', 0, -0.13), kit.block(0.2, 0.18, 0.2, kit.material('#c79b62'), 0, -0.34, 0));
    mast.add(boom, load);
    body.add(mast);
    const hang = () => { const a = boom.rotation.z; load.position.set(-0.9 * Math.cos(a), 0.34 - 0.9 * Math.sin(a), 0); };
    hang();
    return { body, size: 1.6, seconds: 4, drives: 0,
      act: (t) => { mast.rotation.y = Math.sin(t * 2 * PI) * 0.85; boom.rotation.z = -0.3 - wave(t * 2) * 0.22; hang(); } };
  },

  bus(kit) {
    const paint = kit.material('#2f9e8f');
    const side = drawn(kit, 1024, 340, (g, w, h) => {
      g.fillStyle = '#2f9e8f'; g.fillRect(0, 0, w, h);
      g.fillStyle = '#ffffff'; g.fillRect(0, h * 0.66, w, 14);
      g.fillStyle = '#1d3a63'; for (let x = 26; x < w - 60; x += 166) g.fillRect(x, h * 0.16, 146, h * 0.36);
    });
    const glass = kit.material('#1d3a63');
    const body = group(kit, kit.mesh(new kit.T.BoxGeometry(1.5, 0.5, 0.5), [paint, paint, paint, paint, side, side], 0, 0.4, 0),
      kit.block(0.02, 0.26, 0.44, glass, 0.752, 0.48, 0), kit.block(0.02, 0.2, 0.4, glass, -0.752, 0.5, 0), kit.block(0.5, 0.06, 0.34, kit.material('#e6ebf5'), -0.2, 0.67, 0));
    const lamp = new kit.T.MeshBasicMaterial({ color: '#fff6d0' });
    [-0.18, 0.18].forEach((z) => body.add(kit.block(0.02, 0.05, 0.09, lamp, 0.755, 0.24, z, false)));
    const door = at(new kit.T.Group(), 0.6, 0.38, 0.256);
    door.add(kit.block(0.17, 0.42, 0.015, kit.material('#bfe0fb'), 0, 0, 0));
    body.add(kit.block(0.17, 0.42, 0.01, kit.material('#14302c'), 0.6, 0.38, 0.248), door);
    kit.wheels(body, [0.42, -0.45], 0.115, 0.52);
    return { body, size: 1.6, seconds: 3, drives: 3, act: (t) => { const open = hold(t, 0.1, 0.3, 0.7, 0.9); door.position.x = 0.6 - open * 0.18; door.position.z = 0.256 + Math.min(open * 4, 1) * 0.014; } };
  },

  service(kit) {
    const paper = kit.material('#ffffff');
    const sheet = drawn(kit, 256, 340, (g, w, h) => {
      g.fillStyle = '#ffffff'; g.fillRect(0, 0, w, h);
      g.fillStyle = '#22376b'; g.fillRect(70, 26, 116, 14);
      g.fillStyle = '#a9b7d6'; for (let y = 66; y < 230; y += 26) g.fillRect(28, y, y % 4 ? 200 : 168, 9);
    });
    const page = kit.mesh(new kit.T.BoxGeometry(0.62, 0.03, 0.84), [paper, paper, sheet, paper, paper, paper], 0, 0.03, 0);
    const ink = kit.mesh(new kit.T.PlaneGeometry(0.24, 0.24), new kit.T.MeshBasicMaterial({ transparent: true, map: kit.texture(128, 128, (g) => {
      g.strokeStyle = '#4154f1'; g.lineWidth = 9; [54, 38].forEach((r) => { g.beginPath(); g.arc(64, 64, r, 0, 2 * PI); g.stroke(); }); spot(g, 64, 64, 14, '#4154f1');
    }) }), 0.14, 0.047, 0.24, false);
    ink.rotation.x = -PI / 2;
    const blue = kit.material('#4154f1');
    const stamp = at(group(kit, rod(kit, 0.13, 0.06, kit.material('#22376b'), 'y', 0, 0.03), rod(kit, 0.075, 0.16, blue, 'y', 0, 0.13, 0, 0.045), kit.mesh(new kit.T.SphereGeometry(0.085, 20, 14), blue, 0, 0.27, 0)), 0.14, 0.36, 0.24);
    const body = group(kit, kit.block(0.7, 0.012, 0.92, kit.material('#e8a660'), 0, 0.006, 0), page, ink, stamp);
    ink.visible = false;
    return { body, size: 1.05, seconds: 2.4, drives: 0, turn: 1.1,
      act: (t) => { const down = hold(t, 0.1, 0.4, 0.5, 0.8); stamp.position.y = 0.36 - down * 0.31; ink.visible = t > 0.42; } };
  },

  tyre(kit) {
    const tread = drawn(kit, 1024, 128, (g, w, h) => { g.fillStyle = '#1c222c'; g.fillRect(0, 0, w, h); g.fillStyle = '#3a4352'; for (let x = 0; x < w; x += 32) { g.fillRect(x, 0, 14, h * 0.4); g.fillRect(x + 14, h * 0.6, 14, h * 0.4); } g.fillRect(0, h * 0.47, w, 7); });
    const wheel = disc(kit, 0.42, 0.28, tread, (g) => {
      g.fillStyle = '#1c222c'; g.fillRect(0, 0, 256, 256);
      g.strokeStyle = '#3a4352'; g.lineWidth = 4; g.beginPath(); g.arc(128, 128, 104, 0, 2 * PI); g.stroke();
      spot(g, 128, 128, 78, '#d5dbe6'); spot(g, 128, 128, 70, '#aeb8c9'); spot(g, 128, 128, 26, '#6b7689');
      ring(g, 8, 50, 7, '#4a5568');
    });
    const body = group(kit, at(wheel, 0, 0.42));
    return { body, size: 1, seconds: 2.8, drives: 0, turn: 0.5,
      act: (t) => { const x = Math.sin(ease(t) * 2 * PI) * 0.34; wheel.position.x = x; wheel.rotation.z = -x / 0.42; } };
  },

  brake(kit) {
    const steel = kit.material('#b9c4d8');
    const wheel = disc(kit, 0.4, 0.09, steel, (g) => { g.fillStyle = '#c4cede'; g.fillRect(0, 0, 256, 256); spot(g, 128, 128, 56, '#6b7689'); spot(g, 128, 128, 20, '#2a323f'); ring(g, 14, 104, 5, '#6f7c96'); ring(g, 14, 82, 5, '#6f7c96'); ring(g, 5, 38, 6, '#2a323f'); });
    const red = kit.material('#d5342b');
    const pads = [-1, 1].map((s) => { const pad = at(group(kit, kit.block(0.22, 0.4, 0.07, red, 0, 0, 0)), 0.31, 0.42, s * 0.12); return { pad, s }; });
    const body = group(kit, at(wheel, 0, 0.42), kit.block(0.08, 0.4, 0.31, red, 0.42, 0.42, 0), kit.block(0.3, 0.03, 0.3, kit.material('#2a323f'), 0, 0.015, 0), ...pads.map(({ pad }) => pad));
    return { body, size: 1, seconds: 3, drives: 0, turn: 0.5,
      act: (t) => { wheel.rotation.z = -(1 - (1 - t) ** 2.4) * 6 * PI; const grip = hold(t, 0.4, 0.6, 0.94, 1); pads.forEach(({ pad, s }) => { pad.position.z = s * (0.12 - grip * 0.036); }); } };
  },

  oil(kit) {
    const paint = kit.material('#e0a100');
    const label = drawn(kit, 256, 256, (g) => { g.fillStyle = '#e0a100'; g.fillRect(0, 0, 256, 256); g.fillStyle = '#fff4cf'; g.fillRect(34, 76, 188, 150); g.fillStyle = '#b57b00'; g.beginPath(); g.moveTo(128, 92); g.bezierCurveTo(158, 138, 170, 152, 170, 172); g.arc(128, 172, 42, 0, PI); g.bezierCurveTo(86, 152, 98, 138, 128, 92); g.fill(); });
    const can = new kit.T.Group();
    can.add(kit.mesh(new kit.T.BoxGeometry(0.46, 0.58, 0.26), [paint, paint, paint, paint, label, label], 0, 0.29, 0),
      kit.block(0.2, 0.06, 0.26, paint, 0.13, 0.61, 0), kit.block(0.24, 0.045, 0.06, paint, -0.08, 0.69, 0), kit.block(0.05, 0.12, 0.06, paint, -0.18, 0.63, 0),
      rod(kit, 0.06, 0.09, kit.material('#2a323f'), 'y', 0.14, 0.68));
    const drop = kit.mesh(new kit.T.SphereGeometry(0.05, 14, 12), kit.material('#d28f00'), 0.62, 0.5, 0);
    drop.visible = false;
    const hinge = at(group(kit, at(can, -0.23, 0)), 0.23, 0);
    const body = group(kit, hinge, drop);
    return { body, size: 1.05, seconds: 3, drives: 0, turn: 0.5,
      act: (t) => { hinge.rotation.z = -hold(t, 0, 0.3, 0.7, 1) * 0.62; const fall = ((t - 0.3) / 0.4) * 2; drop.visible = t > 0.3 && t < 0.7; drop.position.y = 0.46 - (fall % 1) ** 2 * 0.42; } };
  },

  battery(kit) {
    const dark = kit.material('#22376b');
    const body = group(kit, kit.block(0.86, 0.46, 0.44, dark, 0, 0.23, 0), kit.block(0.9, 0.06, 0.48, kit.material('#14213f'), 0, 0.49, 0),
      rod(kit, 0.055, 0.09, kit.material('#d5342b'), 'y', -0.28, 0.56), rod(kit, 0.055, 0.09, kit.material('#8e9bb5'), 'y', 0.28, 0.56));
    const cells = [0, 1, 2, 3].map((i) => {
      const light = new kit.T.MeshBasicMaterial({ color: '#38c172' });
      [-1, 1].forEach((s) => body.add(kit.block(0.13, 0.22, 0.01, light, -0.255 + i * 0.17, 0.24, s * 0.224, false)));
      return light;
    });
    return { body, size: 1.1, seconds: 3, drives: 0, turn: 0.5, act: (t) => cells.forEach((light, i) => light.color.set(t === 0 || t > 0.15 + i * 0.2 ? '#38c172' : '#1b3a3a')) };
  },

  filter(kit) {
    const paper = drawn(kit, 1024, 64, (g, w, h) => { g.fillStyle = '#f3dfae'; g.fillRect(0, 0, w, h); g.fillStyle = '#c99f45'; for (let x = 0; x < w; x += 24) g.fillRect(x, 0, 9, h); });
    const cap = kit.material('#2a323f');
    const can = group(kit, rod(kit, 0.29, 0.52, paper, 'y', 0, 0.34, 0, 0.29, 48), rod(kit, 0.32, 0.07, cap, 'y', 0, 0.04, 0, 0.32, 48), rod(kit, 0.32, 0.07, cap, 'y', 0, 0.63, 0, 0.32, 48), rod(kit, 0.15, 0.08, kit.material('#6b7689'), 'y', 0, 0.635));
    return { body: group(kit, can), size: 1, seconds: 2.4, drives: 0, turn: 0.5, act: (t) => { can.rotation.y = ease(t) * 2 * PI; can.position.y = Math.abs(Math.sin(t * 2 * PI)) * 0.1; } };
  },

  light(kit) {
    const { T } = kit;
    const glass = new T.MeshBasicMaterial({ color: '#ffe9a8' });
    const beam = kit.mesh(new T.ConeGeometry(0.3, 0.6, 28, 1, true), new T.MeshBasicMaterial({ color: '#ffd54a', transparent: true, opacity: 0.3, depthWrite: false, side: T.DoubleSide }), 0.5, 0.4, 0, false);
    beam.rotation.z = PI / 2;
    const face = kit.mesh(new T.SphereGeometry(0.26, 28, 18), glass, 0.12, 0.4, 0, false);
    face.scale.x = 0.36;
    const body = group(kit, rod(kit, 0.12, 0.3, kit.material('#8e9bb5'), 'x', -0.05, 0.4, 0, 0.29), rod(kit, 0.3, 0.06, kit.material('#2a323f'), 'x', 0.11, 0.4), face, beam,
      kit.block(0.05, 0.12, 0.05, kit.material('#6b7689'), 0, 0.08, 0), kit.block(0.26, 0.03, 0.26, kit.material('#2a323f'), 0, 0.015, 0));
    return { body, size: 1.25, seconds: 2.2, drives: 0, turn: 0.5,
      act: (t) => { const on = t === 0 || t === 1 || (t * 4) % 1 > 0.42; beam.visible = on; glass.color.set(on ? '#ffe9a8' : '#cfd8ea'); } };
  },

  part(kit) {
    const big = at(gear(kit, 0.36, 12, '#6b7ea8'), -0.14, 0.42);
    const small = at(gear(kit, 0.21, 7, '#e8a660'), 0.4, 0.56);
    return { body: group(kit, big, small, kit.block(0.5, 0.03, 0.3, kit.material('#2a323f'), 0, 0.015, 0)), size: 1.15, seconds: 3, drives: 0, turn: 0.45,
      act: (t) => { big.rotation.z = ease(t) * 2 * PI; small.rotation.z = -ease(t) * 2 * PI * (12 / 7) + 0.2; } };
  },
};
