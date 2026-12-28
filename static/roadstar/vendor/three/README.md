# three.js, only the parts city-chart.js, gate-truck.js and lorries.js use

Version 0.188.0. To build it again:

```
npm install esbuild three@0.188.0
npx esbuild entry.js --bundle --format=esm --minify --legal-comments=inline --outfile=three.slim.min.js
```

`entry.js`:

```js
export { WebGLRenderer, Scene, PerspectiveCamera, Color, Group, Mesh, InstancedMesh, BoxGeometry, CylinderGeometry, SphereGeometry, ConeGeometry, PlaneGeometry, BufferGeometry, Float32BufferAttribute,
  MeshLambertMaterial, MeshBasicMaterial, HemisphereLight, DirectionalLight, SpotLight, CanvasTexture, Vector3, Matrix4, Object3D, SRGBColorSpace, PCFShadowMap, RepeatWrapping, DoubleSide } from 'three';
```
