// Hero 3D scene (Three.js): a glowing "grab" portal. Video cards orbit it and a stream of
// warm particles is pulled into it. main.js calls start(), then setProgress(0..1) while the hero
// scrolls away and setActive(false) when the hero is off screen.
// Deep imports from three/src keep the bundle small (only what this scene uses).
import { WebGLRenderer } from "three/src/renderers/WebGLRenderer.js";
import { Scene } from "three/src/scenes/Scene.js";
import { PerspectiveCamera } from "three/src/cameras/PerspectiveCamera.js";
import { Group } from "three/src/objects/Group.js";
import { Mesh } from "three/src/objects/Mesh.js";
import { Points } from "three/src/objects/Points.js";
import { Sprite } from "three/src/objects/Sprite.js";
import { PlaneGeometry } from "three/src/geometries/PlaneGeometry.js";
import { TorusGeometry } from "three/src/geometries/TorusGeometry.js";
import { BufferGeometry } from "three/src/core/BufferGeometry.js";
import { BufferAttribute } from "three/src/core/BufferAttribute.js";
import { ShaderMaterial } from "three/src/materials/ShaderMaterial.js";
import { MeshBasicMaterial } from "three/src/materials/MeshBasicMaterial.js";
import { SpriteMaterial } from "three/src/materials/SpriteMaterial.js";
import { TextureLoader } from "three/src/loaders/TextureLoader.js";
import { CanvasTexture } from "three/src/textures/CanvasTexture.js";
import { Color } from "three/src/math/Color.js";
import { Vector2 } from "three/src/math/Vector2.js";
import * as MathUtils from "three/src/math/MathUtils.js";
import { AdditiveBlending, SRGBColorSpace } from "three/src/constants.js";

const CARD_VERT = /* glsl */`
  varying vec2 vUv;
  void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0); }`;
const CARD_FRAG = /* glsl */`
  uniform sampler2D map; uniform vec2 size; uniform float radius; uniform float opacity; uniform float glow;
  varying vec2 vUv;
  float box(vec2 p, vec2 b, float r){ vec2 q = abs(p) - b + r; return length(max(q,0.0)) + min(max(q.x,q.y),0.0) - r; }
  void main(){
    vec2 p = (vUv - .5) * size;
    float d = box(p, size * .5, radius);
    float aa = fwidth(d);
    float inside = 1.0 - smoothstep(-aa, aa, d);
    vec3 col = texture2D(map, vUv).rgb;
    float sheen = smoothstep(.0, 1.0, 1.0 - abs(vUv.x + vUv.y - 1.15) * 2.2) * .10;
    float rim = (1.0 - smoothstep(0.0, .045 * size.y, -d)) * inside;
    col = col * 1.1 + sheen + vec3(1.0, .42, .16) * rim * glow;
    gl_FragColor = vec4(col, inside * opacity);
    #include <colorspace_fragment>
  }`;
const DOT_VERT = /* glsl */`
  attribute float seed; uniform float time; uniform float pull; uniform float px;
  varying float vA; varying vec3 vC;
  void main(){
    // Each dot spirals in toward the portal and starts again at the edge.
    float life = fract(seed * 7.13 + time * (.035 + seed * .03) * (1.0 + pull * 2.5));
    float ang = seed * 6.2831 * 9.0 + life * (2.6 + seed * 2.0);
    float r = mix(15.0, .6, pow(life, 1.35));
    vec3 p = vec3(cos(ang) * r, sin(ang) * r * .62 + (seed - .5) * 2.0, mix(-2.0, -9.0, life) + position.z);
    vec4 mv = modelViewMatrix * vec4(p, 1.0);
    gl_Position = projectionMatrix * mv;
    gl_PointSize = (1.2 + seed * 2.6) * px * (14.0 / -mv.z);
    vA = smoothstep(0.0, .12, life) * (1.0 - smoothstep(.82, 1.0, life));
    vC = mix(vec3(1.0, .52, .22), vec3(1.0, .86, .62), seed);
  }`;
const DOT_FRAG = /* glsl */`
  varying float vA; varying vec3 vC;
  void main(){ float d = length(gl_PointCoord - .5); float a = smoothstep(.5, .0, d); gl_FragColor = vec4(vC, a * vA * .9); }`;

function glowTexture() {
  const c = document.createElement("canvas"); c.width = c.height = 256;
  const g = c.getContext("2d"), r = g.createRadialGradient(128, 128, 0, 128, 128, 128);
  r.addColorStop(0, "rgba(255,190,140,1)"); r.addColorStop(.25, "rgba(255,110,50,.55)"); r.addColorStop(.6, "rgba(255,70,30,.12)"); r.addColorStop(1, "rgba(255,60,20,0)");
  g.fillStyle = r; g.fillRect(0, 0, 256, 256);
  const t = new CanvasTexture(c); t.colorSpace = SRGBColorSpace; return t;
}

export function start(host) {
  const small = Math.min(innerWidth, innerHeight) < 700 || matchMedia("(pointer: coarse)").matches;
  let renderer;
  try { renderer = new WebGLRenderer({ alpha: true, antialias: !small, powerPreference: "high-performance" }); }
  catch { return null; }
  const dpr = Math.min(small ? 1.25 : 1.75, devicePixelRatio || 1);
  renderer.setPixelRatio(dpr);
  renderer.outputColorSpace = SRGBColorSpace;
  renderer.domElement.setAttribute("aria-hidden", "true");
  host.appendChild(renderer.domElement);

  const scene = new Scene();
  const cam = new PerspectiveCamera(42, 1, .1, 80);
  cam.position.set(0, 0, 16);
  const world = new Group(); scene.add(world);
  const PY = -3.9;   // the portal sits low, at the top edge of the app window, so everything flows into the app

  // Portal: a soft glow, two thin rings and a faint outer halo ring.
  const portal = new Group(); world.add(portal); portal.position.set(0, PY, -6);
  const glow = new Sprite(new SpriteMaterial({ map: glowTexture(), blending: AdditiveBlending, depthWrite: false, transparent: true, opacity: .85 }));
  glow.scale.set(9, 9, 1); portal.add(glow);
  const ringMat = (o, c) => new MeshBasicMaterial({ color: new Color(c), transparent: true, opacity: o, blending: AdditiveBlending, depthWrite: false });
  const ring1 = new Mesh(new TorusGeometry(2.6, .035, 12, 160), ringMat(.95, "#ff6a2e"));
  const ring2 = new Mesh(new TorusGeometry(3.25, .015, 8, 160), ringMat(.55, "#ffb27a"));
  const ring3 = new Mesh(new TorusGeometry(5.4, .01, 8, 200), ringMat(.22, "#ff8a52"));
  ring1.rotation.x = 1.15; ring2.rotation.x = 1.25; ring2.rotation.y = .3; ring3.rotation.x = 1.35;
  portal.add(ring1, ring2, ring3);

  // Particles pulled into the portal.
  const N = small ? 700 : 1800;
  const dotGeo = new BufferGeometry();
  const pos = new Float32Array(N * 3), seed = new Float32Array(N);
  for (let i = 0; i < N; i++) { seed[i] = Math.random(); pos[i * 3 + 2] = (Math.random() - .5) * 3; }
  dotGeo.setAttribute("position", new BufferAttribute(pos, 3));
  dotGeo.setAttribute("seed", new BufferAttribute(seed, 1));
  const dotU = { time: { value: 0 }, pull: { value: 0 }, px: { value: dpr } };
  const dots = new Points(dotGeo, new ShaderMaterial({ uniforms: dotU, vertexShader: DOT_VERT, fragmentShader: DOT_FRAG, transparent: true, depthWrite: false, blending: AdditiveBlending }));
  dots.frustumCulled = false;
  dots.position.y = PY;
  world.add(dots);

  // Video cards on a wide, tilted orbit: wide app shots and tall Shorts.
  const loader = new TextureLoader();
  const pics = [
    ["short-one", .9, 1.6], ["app-download", 2.6, 1.625], ["short-game", .9, 1.6], ["source", 2.2, 1.24],
    ["app-clips", 2.6, 1.625], ["short-two", .9, 1.6], ["app-subtitles", 2.6, 1.625], ["short-one", .9, 1.6],
    ["app-convert", 2.6, 1.625], ["short-game", .9, 1.6], ["app-home", 2.6, 1.625], ["short-two", .9, 1.6],
  ].slice(0, small ? 8 : 12);
  const orbit = new Group(); world.add(orbit); orbit.position.set(0, .9, -6); orbit.rotation.x = -.16;
  const cards = [];
  const tex = {};
  pics.forEach(([name, w, h], i) => {
    if (!tex[name]) { tex[name] = loader.load((window.OG_TEX && window.OG_TEX[name]) || `img/3d/${name}.jpg`); tex[name].colorSpace = SRGBColorSpace; tex[name].anisotropy = 4; }
    const s = small ? 1.1 : 1.3;
    const mat = new ShaderMaterial({
      uniforms: { map: { value: tex[name] }, size: { value: new Vector2(w * s, h * s) }, radius: { value: .12 }, opacity: { value: 0 }, glow: { value: 0 } },
      vertexShader: CARD_VERT, fragmentShader: CARD_FRAG, transparent: true, depthWrite: false,
    });
    const m = new Mesh(new PlaneGeometry(w * s, h * s), mat);
    const a = (i / pics.length) * Math.PI * 2;
    m.userData = { a, r: (small ? 5.4 : 9.2) + (i % 3) * (small ? .5 : .9), y: ((i * 37) % 7 - 3) * .55, spin: (i % 2 ? 1 : -1) * .15, bob: Math.random() * 6.28 };
    orbit.add(m); cards.push(m);
  });

  const mouse = { x: 0, y: 0, tx: 0, ty: 0 };
  addEventListener("pointermove", e => { mouse.tx = e.clientX / innerWidth - .5; mouse.ty = e.clientY / innerHeight - .5; }, { passive: true });

  let W = 0, H = 0;
  const size = () => {
    W = host.clientWidth; H = host.clientHeight;
    renderer.setSize(W, H, false);
    cam.aspect = W / H; cam.updateProjectionMatrix();
    // Narrow screens: pull the camera back so the orbit still frames the headline.
    cam.position.z = W < 700 ? 24 : W < 1100 ? 19 : 16;
    base = cam.position.z;
  };
  let base = 16; size();
  addEventListener("resize", size);

  let progress = 0, active = true, raf = 0, t0 = performance.now(), born = 1;   // starts fully in: a still picture of this frame is already on screen
  function frame(now) {
    raf = 0;
    if (!active) return;
    const t = (now - t0) / 1000;
    born = Math.min(1, born + .035);
    mouse.x += (mouse.tx - mouse.x) * .05; mouse.y += (mouse.ty - mouse.y) * .05;
    const p = progress, e = p * p;

    dotU.time.value = t; dotU.pull.value = p;
    portal.rotation.z = t * .12;
    ring1.rotation.z = t * .5; ring2.rotation.z = -t * .35; ring3.rotation.z = t * .08;
    const beat = 1 + Math.sin(t * 1.6) * .03;
    portal.scale.setScalar((.55 + .45 * born) * beat * (1 + e * 2.2));
    glow.material.opacity = .85 - p * .3;

    orbit.rotation.y = t * .06 + p * 1.8;
    cards.forEach(m => {
      const u = m.userData, a = u.a;
      const r = u.r * (1 + e * .9);
      m.position.set(Math.sin(a) * r, u.y + Math.sin(t * .8 + u.bob) * .18, Math.cos(a) * r * .55);
      // Face the camera a little, with a slow personal tilt.
      m.rotation.y = -orbit.rotation.y + Math.sin(t * .3 + u.bob) * u.spin;
      m.rotation.z = Math.sin(t * .4 + u.bob) * .04;
      // Cards behind the portal fade so the headline stays clean.
      const z = Math.cos(a + orbit.rotation.y);
      // ...and so do cards passing right behind the headline.
      const th = orbit.rotation.y, sx = Math.abs(Math.sin(a) * r * Math.cos(th) + Math.cos(a) * r * .55 * Math.sin(th));
      const side = small ? MathUtils.smoothstep(sx, 1.6, 4.6) : MathUtils.smoothstep(sx, 2.2, 6.5);
      m.material.uniforms.opacity.value = born * MathUtils.clamp(.6 + (z + 1) * .25, 0, 1) * (.1 + .9 * side) * (1 - p * .6);
      m.material.uniforms.glow.value = .25 + Math.max(0, z) * .55;
    });

    world.rotation.y = mouse.x * .35;
    world.rotation.x = mouse.y * .12;
    cam.position.z = base - e * 7;
    cam.position.y = -p * 2.5;
    cam.lookAt(0, -p * 2.2, -6);

    renderer.render(scene, cam);
    raf = requestAnimationFrame(frame);
  }
  raf = requestAnimationFrame(frame);
  document.addEventListener("visibilitychange", () => api.setActive(!document.hidden));

  const api = {
    setProgress(p) { progress = MathUtils.clamp(p, 0, 1); },
    setActive(on) { active = on; if (on && !raf) { raf = requestAnimationFrame(frame); } },
  };
  return api;
}
