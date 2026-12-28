/* The 3D lorries, shared by the city on the home page (city-chart.js) and the sign-in page (gate-truck.js).
 *
 * Every lorry looks along +x and stands on y = 0. `rolling` collects the wheels, so that the page
 * can turn them by the distance driven. The three.js classes are handed in as `T`.
 */
export class Lorries {
  constructor(T, { night = false, beams = night, logo = '', changed = () => {} } = {}) {
    Object.assign(this, { T, night, beams, logo, changed });
    this.rolling = [];
  }

  /* ---- Small helpers ---- */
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

  /* A picture with the company logo, drawn as soon as the logo file is here. */
  branded(width, height, draw) {
    const texture = this.texture(width, height, (g, w, h) => { g.fillStyle = '#22376b'; g.fillRect(0, 0, w, h); });
    const image = new Image();
    image.onload = () => {
      draw(texture.image.getContext('2d'), image, width, height);
      texture.needsUpdate = true;
      this.changed();
    };
    image.src = this.logo;
    return texture;
  }

  /* ---- Parts ---- */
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
    if (this.beams) { // a soft beam instead of a real spotlight: the same look, much cheaper
      const beam = this.mesh(new T.ConeGeometry(0.2, 0.95, 20, 1, true), new T.MeshBasicMaterial({ color: '#ffe9a8', transparent: true, opacity: 0.17, depthWrite: false, side: T.DoubleSide }), 0.69, 0.17, 0, false);
      beam.rotation.z = Math.PI / 2;
      cab.add(beam);
    }
    cab.position.x = x;
    return cab;
  }

  /* ---- Lorries ---- */

  /* The Road Star lorry in two parts, so that the trailer can bend behind the tractor.
     `close` adds what is seen from behind and above: roof sign, doors, tail lights, mirrors. */
  roadStar({ close = false } = {}) {
    const { T } = this;
    const brand = '#22376b'; const orange = '#e8a660';
    const chassis = this.material('#2a323f');
    const side = this.branded(1024, 330, (g, image) => {
      g.drawImage(image, 280, 24, 463, 282);
      g.fillStyle = orange;
      g.fillRect(0, 0, 210, 18); g.fillRect(0, 312, 210, 18); g.fillRect(814, 0, 210, 18); g.fillRect(814, 312, 210, 18);
    });
    const tractor = new T.Group();
    tractor.add(this.block(0.72, 0.06, 0.3, chassis, 0, 0.14, 0), this.cab('#f4f6fb', 0.2, 0.5), this.block(0.3, 0.12, 0.42, this.material(orange), 0.17, 0.68, 0));
    this.wheels(tractor, [0.22, -0.22], 0.105, 0.48);
    const trailer = new T.Group();
    const plain = this.material(brand); const sided = new T.MeshLambertMaterial({ map: side });
    let roof = this.material('#2f4785'); let doors = plain;
    if (close) {
      roof = new T.MeshLambertMaterial({ map: this.branded(1024, 342, (g, image, w, h) => {
        g.fillStyle = '#2f4785'; g.fillRect(0, 0, w, h);
        g.fillStyle = '#28407b';
        for (let x = 64; x < w; x += 64) g.fillRect(x, 0, 6, h);
        g.fillStyle = orange; g.fillRect(0, 0, w, 14); g.fillRect(0, h - 14, w, 14);
        g.save();
        g.translate(w * 0.47, h / 2); g.rotate(Math.PI / 2); // upright for someone driving behind
        g.drawImage(image, -151, -92, 302, 184);
        g.restore();
      }) });
      doors = new T.MeshLambertMaterial({ map: this.texture(320, 346, (g, w, h) => {
        g.fillStyle = brand; g.fillRect(0, 0, w, h);
        g.fillStyle = orange; g.fillRect(0, 0, w, 16);
        g.fillStyle = '#121d3c'; g.fillRect(w / 2 - 3, 16, 6, h);
        g.fillStyle = '#b9c4dd'; [56, 116, 198, 258].forEach((x) => { g.fillRect(x, 30, 6, h - 60); g.fillRect(x - 5, h * 0.62, 16, 14); });
        for (let x = 0; x < w; x += 40) { g.fillStyle = x % 80 ? '#ffffff' : '#d5342b'; g.fillRect(x, h - 18, 40, 18); }
      }) });
    }
    trailer.add(this.mesh(new T.BoxGeometry(1.5, 0.54, 0.5), [plain, doors, roof, plain, sided, sided], 0, 0.49, 0), this.block(1.4, 0.05, 0.3, chassis, 0, 0.19, 0));
    this.wheels(trailer, close ? [-0.2, -0.42, -0.64] : [-0.32, -0.55], 0.105, 0.48);
    const lamps = { brake: null, blink: null };
    if (close) {
      const chrome = this.material('#dfe5f0'); const dark = this.material('#2a323f');
      [-1, 1].forEach((s) => tractor.add(
        this.block(0.05, 0.12, 0.04, dark, 0.33, 0.45, s * 0.28), this.block(0.03, 0.02, 0.08, dark, 0.33, 0.5, s * 0.25),
        this.mesh(new T.CylinderGeometry(0.022, 0.022, 0.52, 10), chrome, -0.05, 0.42, s * 0.2),
      ));
      lamps.brake = new T.MeshBasicMaterial({ color: '#ff4a3d' });
      lamps.blink = new T.MeshBasicMaterial({ color: '#7a4a12' });
      trailer.add(this.block(0.03, 0.07, 0.5, dark, -0.755, 0.17, 0));
      [-1, 1].forEach((s) => trailer.add(
        this.block(0.03, 0.05, 0.09, lamps.brake, -0.77, 0.17, s * 0.19, false),
        this.block(0.03, 0.05, 0.05, lamps.blink, -0.77, 0.17, s * 0.1, false),
      ));
    }
    return { tractor, trailer, lamps };
  }

  tipper() {
    const { T } = this;
    const tipper = new T.Group();
    const sand = this.mesh(new T.SphereGeometry(0.3, 12, 8), this.material('#d9b777'), -0.2, 0.52, 0);
    sand.scale.set(1.25, 0.55, 0.72);
    tipper.add(this.block(1.05, 0.06, 0.3, this.material('#2a323f'), 0, 0.14, 0), this.cab('#f08a24', 0.4, 0.44), this.block(0.8, 0.32, 0.48, this.material('#f08a24'), -0.2, 0.37, 0), sand, this.block(0.84, 0.04, 0.5, this.material('#c96d10'), -0.2, 0.53, 0));
    this.wheels(tipper, [0.4, -0.15, -0.4], 0.105, 0.48);
    return tipper;
  }

  flatbed() {
    const flat = new this.T.Group();
    const wood = this.material('#c79b62');
    flat.add(this.block(1, 0.06, 0.3, this.material('#2a323f'), 0, 0.14, 0), this.cab('#2fa36b', 0.36, 0.4), this.block(0.74, 0.05, 0.48, this.material('#e8ecf4'), -0.18, 0.24, 0), this.block(0.26, 0.24, 0.3, wood, -0.36, 0.38, 0), this.block(0.24, 0.17, 0.34, wood, -0.04, 0.35, 0));
    this.wheels(flat, [0.36, -0.32], 0.095, 0.48);
    return flat;
  }
}
