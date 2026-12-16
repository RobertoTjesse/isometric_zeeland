// Isometrische 3D-kaart (Zeeland) — three.js 0.170, geen build-stap.
// Gebouwen: 3DBAG LoD2.2 3D Tiles (glb) · water/wegen/groen: PDOK BGT · bomen: Bomen Zeeland.
// Dit bestand is identiek voor vlissingen/ en middelburg/; de stad komt uit data/iso/meta.json.
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { MeshoptDecoder } from "three/addons/libs/meshopt_decoder.module.js";

const $ = (id) => document.getElementById(id);
const D2R = Math.PI / 180;
const ISO_EL = Math.atan(1 / Math.SQRT2); // 35.264°
const CAM_DIST = 12000;
const COARSE = window.matchMedia && window.matchMedia("(pointer: coarse)").matches;

// ───────────────────────────────────────────────────────────── geodesie
const WGS_A = 6378137, WGS_F = 1 / 298.257223563, WGS_E2 = WGS_F * (2 - WGS_F);

function geoToEcef(lon, lat, h = 0) {
  const L = lon * D2R, P = lat * D2R;
  const sP = Math.sin(P), cP = Math.cos(P);
  const N = WGS_A / Math.sqrt(1 - WGS_E2 * sP * sP);
  return [(N + h) * cP * Math.cos(L), (N + h) * cP * Math.sin(L), (N * (1 - WGS_E2) + h) * sP];
}

// RD New (EPSG:28992) → WGS84, benaderingsformules (Schreutelaar); ~0.3 m in dit gebied.
function rdToWgs(x, y) {
  const dX = (x - 155000) * 1e-5, dY = (y - 463000) * 1e-5;
  const dX2 = dX * dX, dY2 = dY * dY;
  const sN = 3235.65389 * dY - 32.58297 * dX2 - 0.2475 * dY2 - 0.84978 * dX2 * dY - 0.0655 * dY2 * dY -
    0.01709 * dX2 * dY2 - 0.00738 * dX + 0.0053 * dX2 * dX2 - 0.00039 * dX2 * dY2 * dY +
    0.00033 * dX2 * dX2 * dY - 0.00012 * dX * dY;
  const sE = 5260.52916 * dX + 105.94684 * dX * dY + 2.45656 * dX * dY2 - 0.81885 * dX2 * dX +
    0.05594 * dX * dY2 * dY - 0.05607 * dX2 * dX * dY + 0.01199 * dY - 0.00256 * dX2 * dX * dY2 +
    0.00128 * dX * dY2 * dY2 + 0.00022 * dY2 - 0.00022 * dX2 + 0.00026 * dX2 * dX2 * dX;
  return [5.38720621 + sE / 3600, 52.1551744 + sN / 3600];
}

// ENU rond de kaart-origin: local = Rᵀ·(ECEF − O)
const ENU = { O: [0, 0, 0], e: [1, 0, 0], n: [0, 1, 0], u: [0, 0, 1], M: new THREE.Matrix4() };
function setOrigin(lon0, lat0) {
  const L = lon0 * D2R, P = lat0 * D2R;
  const sL = Math.sin(L), cL = Math.cos(L), sP = Math.sin(P), cP = Math.cos(P);
  ENU.O = geoToEcef(lon0, lat0, 0);
  ENU.e = [-sL, cL, 0];
  ENU.n = [-sP * cL, -sP * sL, cP];
  ENU.u = [cP * cL, cP * sL, sP];
  const { e, n, u, O } = ENU;
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
  ENU.M.set(
    e[0], e[1], e[2], -dot(e, O),
    n[0], n[1], n[2], -dot(n, O),
    u[0], u[1], u[2], -dot(u, O),
    0, 0, 0, 1,
  );
}
function lonLatToLocal(lon, lat) {
  const p = geoToEcef(lon, lat, 0);
  const d0 = p[0] - ENU.O[0], d1 = p[1] - ENU.O[1], d2 = p[2] - ENU.O[2];
  return [ENU.e[0] * d0 + ENU.e[1] * d1 + ENU.e[2] * d2, ENU.n[0] * d0 + ENU.n[1] * d1 + ENU.n[2] * d2];
}
// GeoJSON-coördinaat (WGS84 of RD New, automatisch herkend) → lokaal xy
const isRD = (c) => Math.abs(c[0]) > 360 || Math.abs(c[1]) > 360;
function coordToLocal(c) {
  if (isRD(c)) { const g = rdToWgs(c[0], c[1]); return lonLatToLocal(g[0], g[1]); }
  return lonLatToLocal(c[0], c[1]);
}
// glTF is Y-up: v_ecef = rotX(+90°)·node.matrix·v
const TILT = new THREE.Matrix4().makeRotationX(Math.PI / 2);

// ───────────────────────────────────────────────────────────── palet
const col = (hex) => new THREE.Color(hex); // lineair (ColorManagement)
const PAPIER = "#efe6d3";
const C_LAND = col("#efe4cf"), C_SLAB_TOP = col("#a8876a"), C_SLAB = col("#8a6b4e");
const WATER = { zee: "#6fa8b8", haven: "#79afbd", kanaal: "#7fb3c0", gracht: "#83b6c2", vijver: "#8bbcc4", water: "#83b6c2" };
const LANDUSE = {
  green: ["#bccf8f", 0.25], grass: ["#cfd9a3", 0.27], forest: ["#9fb977", 0.29], scrub: ["#b3c383", 0.28],
  orchard: ["#bacb8a", 0.28], farmland: ["#e5d3a3", 0.24], sand: ["#f4e2b4", 0.26],
};
const ROADS = {
  parking: ["#e9dcc4", 0.80], ped: ["#f3e7cf", 0.84], path: ["#e8d6b2", 0.85], steps: ["#d9c19c", 0.86],
  cycle: ["#9cb58a", 0.90], service: ["#e2d8c4", 0.93], road: ["#d8ccb5", 0.96], primary: ["#e9c48c", 1.0],
  trunk: ["#e2ae72", 1.04], motorway: ["#dc9f62", 1.06], rail: ["#8b7b69", 1.10],
};
const C_DECK = col("#d3c3a4"), C_DECK_SIDE = col("#9c7f60");
const MUREN = ["#f4ead8", "#efdfc0", "#f8f2e7", "#ead2a8", "#edcbb0", "#e4c89c", "#f2dcc3", "#e9ddca", "#f0e4cc",
  "#c96f4b", "#b25f43", "#d08a6a", "#e0c9a6"].map(col);
const DAK_PLAT = ["#c9c9c4", "#a9a9a3", "#bdbdb6"].map(col);
const DAK_SCHUIN = ["#c96f4b", "#b0603f", "#bb6646", "#9a7062"].map(col);
const KRUIN = ["#6f9a52", "#7da95b", "#5f8b47", "#8bb063", "#6b9446", "#7f9f4f", "#96b56a"].map(col);
const C_STAM = col("#7b5b40");

function hash32(a) {
  a = (a ^ 61) ^ (a >>> 16); a = Math.imul(a, 9); a ^= a >>> 4; a = Math.imul(a, 0x27d4eb2d); a ^= a >>> 15;
  return a >>> 0;
}

// ───────────────────────────────────────────────────────────── renderer / scène
const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.domElement.id = "lienzo";
renderer.domElement.style.touchAction = "none";
document.body.prepend(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(PAPIER);
const cam = new THREE.OrthographicCamera(-1, 1, 1, -1, 1, CAM_DIST * 2);
cam.up.set(0, 0, 1);

const hemi = new THREE.HemisphereLight(0xfff4e2, 0xb8a78a, 1.6);
hemi.position.set(0, 0, 1);
scene.add(hemi);
const SUN_DIR = new THREE.Vector3(-0.62, 0.55, 0.72).normalize(); // van linksboven in de standaardweergave
const sun = new THREE.DirectionalLight(0xfff0d8, 2.7);
sun.castShadow = !COARSE;
sun.shadow.mapSize.set(4096, 4096);
sun.shadow.bias = -0.0002;
scene.add(sun, sun.target);
const edgeMat = new THREE.LineBasicMaterial({ color: 0x5a4330, transparent: true, opacity: 0.38, depthWrite: false });
const L_RIGHT =new THREE.Vector3(-SUN_DIR.y, SUN_DIR.x, 0).normalize();
const L_UP = new THREE.Vector3().crossVectors(SUN_DIR, L_RIGHT);

const view = { target: new THREE.Vector3(), az: -45 * D2R, azGoal: -45 * D2R, viewH: 2500 };
const groups = { suelo: new THREE.Group(), edificios: new THREE.Group(), arboles: new THREE.Group(), bordes: new THREE.Group() };
for (const g of Object.values(groups)) scene.add(g);

const iso = {
  ready: false, scene, cam, renderer, view, sun, bordesListos: false,
  updateCamera: () => updateCamera(), requestRender: () => requestRender(), encajar: () => encajar(),
  stats: {},
};
window.__iso = iso;

let plate = null; // {pts:[[x,y]x4], minX,maxX,minY,maxY}

// ───────────────────────────────────────────────────────────── camera
const _fwd = new THREE.Vector3(), _right = new THREE.Vector3(), _up = new THREE.Vector3();
function camBasis(az) {
  const ce = Math.cos(ISO_EL);
  _fwd.set(ce * Math.sin(az), -ce * Math.cos(az), Math.sin(ISO_EL)); // target → camera
  _right.crossVectors(new THREE.Vector3(0, 0, 1), _fwd).normalize();
  _up.crossVectors(_fwd, _right).normalize();
}
function viewSize() {
  const s = renderer.getSize(new THREE.Vector2());
  return { w: Math.max(1, s.x), h: Math.max(1, s.y) };
}
function toGround(v) { // schuif langs de kijkrichting tot z = 0 (onzichtbaar in ortho)
  const t = v.z / _fwd.z;
  v.x -= _fwd.x * t; v.y -= _fwd.y * t; v.z = 0;
  return v;
}
function clampTarget() {
  if (!plate) return;
  const m = 300;
  view.target.x = Math.min(plate.maxX + m, Math.max(plate.minX - m, view.target.x));
  view.target.y = Math.min(plate.maxY + m, Math.max(plate.minY - m, view.target.y));
}
function updateCamera() {
  camBasis(view.az);
  const { w, h } = viewSize();
  const a = w / h;
  cam.position.copy(view.target).addScaledVector(_fwd, CAM_DIST);
  cam.up.set(0, 0, 1);
  cam.lookAt(view.target);
  cam.left = -view.viewH * a; cam.right = view.viewH * a;
  cam.top = view.viewH; cam.bottom = -view.viewH;
  cam.near = 1; cam.far = CAM_DIST * 2;
  cam.updateProjectionMatrix();
  cam.updateMatrixWorld(true);
  // randen vervagen bij uitzoomen (meter per pixel), anders worden gebouwen donkere vlekken
  const mpp = (2 * view.viewH) / h;
  edgeMat.opacity = Math.max(0, Math.min(0.42, (1.9 - mpp) / 1.5));
  edgeMat.visible = edgeMat.opacity > 0.02;
  fitShadow();
  updateCompass();
  requestRender();
}

function fitShadow() {
  if (!sun.castShadow) return;
  const { w, h } = viewSize();
  const a = w / h;
  let u0 = Infinity, u1 = -Infinity, v0 = Infinity, v1 = -Infinity;
  const p = new THREE.Vector3();
  for (const sx of [-1, 1]) for (const sy of [-1, 1]) for (const zh of [0, 70]) {
    p.copy(view.target).addScaledVector(_right, sx * view.viewH * a).addScaledVector(_up, sy * view.viewH);
    const t = (p.z - zh) / _fwd.z;
    p.x -= _fwd.x * t; p.y -= _fwd.y * t; p.z = zh;
    if (plate) {
      p.x = Math.min(plate.maxX + 50, Math.max(plate.minX - 50, p.x));
      p.y = Math.min(plate.maxY + 50, Math.max(plate.minY - 50, p.y));
    }
    const u = p.dot(L_RIGHT), v = p.dot(L_UP);
    u0 = Math.min(u0, u); u1 = Math.max(u1, u); v0 = Math.min(v0, v); v1 = Math.max(v1, v);
  }
  let half = Math.max(u1 - u0, v1 - v0) / 2 + 90;
  half = Math.pow(2, Math.ceil(Math.log2(half) * 4) / 4); // gekwantiseerd → geen flikkering bij pannen
  const texel = (2 * half) / sun.shadow.mapSize.x;
  const cu = Math.round((u0 + u1) / 2 / texel) * texel, cv = Math.round((v0 + v1) / 2 / texel) * texel;
  const c = new THREE.Vector3().addScaledVector(L_RIGHT, cu).addScaledVector(L_UP, cv);
  c.addScaledVector(SUN_DIR, -c.z / SUN_DIR.z); // op de grond leggen (verandert u/v niet)
  sun.target.position.copy(c);
  sun.position.copy(c).addScaledVector(SUN_DIR, 6000);
  sun.target.updateMatrixWorld(true);
  sun.updateMatrixWorld(true);
  const sc = sun.shadow.camera;
  sc.left = -half; sc.right = half; sc.bottom = -half; sc.top = half;
  sc.near = 100; sc.far = 12000;
  sc.updateProjectionMatrix();
  sun.shadow.normalBias = texel * 0.8;
}

function encajar() {
  if (!plate) return;
  camBasis(view.az);
  const { w, h } = viewSize();
  const a = w / h;
  let u0 = Infinity, u1 = -Infinity, v0 = Infinity, v1 = -Infinity;
  for (const [x, y] of plate.pts) for (const z of [-20, 45]) {
    const u = x * _right.x + y * _right.y + z * _right.z, v = x * _up.x + y * _up.y + z * _up.z;
    u0 = Math.min(u0, u); u1 = Math.max(u1, u); v0 = Math.min(v0, v); v1 = Math.max(v1, v);
  }
  const cu = (u0 + u1) / 2, cv = (v0 + v1) / 2;
  view.target.set(0, 0, 0).addScaledVector(_right, cu).addScaledVector(_up, cv);
  toGround(view.target);
  view.viewH = Math.max((v1 - v0) / 2, (u1 - u0) / 2 / a) * 1.04;
  updateCamera();
}

function updateCompass() {
  const el = $("norte");
  if (!el) return;
  // richting van het noorden op het scherm
  const a = new THREE.Vector3(0, 0, 0).project(cam), b = new THREE.Vector3(0, 100, 0).project(cam);
  const { w, h } = viewSize();
  const dx = (b.x - a.x) * w, dy = (b.y - a.y) * h;
  el.style.transform = `rotate(${Math.atan2(dx, dy) / D2R}deg)`;
}

// ───────────────────────────────────────────────────────────── renderen op aanvraag
let rafId = 0, lastT = 0;
function requestRender() {
  if (!rafId) rafId = requestAnimationFrame(frame);
}
function stepRotation(now) {
  const d = view.azGoal - view.az;
  if (Math.abs(d) < 1e-4) { lastT = 0; return false; }
  const dt = lastT ? Math.min(0.05, (now - lastT) / 1000) : 1 / 60;
  lastT = now;
  view.az = Math.abs(d) < 2e-3 ? view.azGoal : view.az + d * Math.min(1, dt * 9);
  updateCamera();
  return view.az !== view.azGoal;
}
function frame(now) {
  const rotating = stepRotation(now);
  renderer.render(scene, cam);
  rafId = rotating ? requestAnimationFrame(frame) : 0;
}
function rotate(dir) {
  view.azGoal += dir * 45 * D2R;
  requestRender();
}

// ───────────────────────────────────────────────────────────── invoer
const pointers = new Map();
let pinch = null;
function zoomAt(f, clientX, clientY) {
  const { w, h } = viewSize();
  const r = renderer.domElement.getBoundingClientRect();
  const nx = ((clientX - r.left) / w) * 2 - 1, ny = -((clientY - r.top) / h) * 2 + 1;
  const newH = Math.min(7000, Math.max(25, view.viewH * f));
  const k = 1 - newH / view.viewH;
  camBasis(view.az);
  view.target.addScaledVector(_right, nx * view.viewH * (w / h) * k).addScaledVector(_up, ny * view.viewH * k);
  toGround(view.target);
  view.viewH = newH;
  clampTarget();
  updateCamera();
}
function panBy(dx, dy) {
  const { h } = viewSize();
  const s = (2 * view.viewH) / h;
  camBasis(view.az);
  view.target.addScaledVector(_right, -dx * s).addScaledVector(_up, dy * s);
  toGround(view.target);
  clampTarget();
  updateCamera();
}
function bindInput() {
  const el = renderer.domElement;
  el.addEventListener("pointerdown", (e) => {
    el.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    pinch = null;
  });
  el.addEventListener("pointermove", (e) => {
    const p = pointers.get(e.pointerId);
    if (!p) return;
    if (pointers.size === 1) {
      panBy(e.clientX - p.x, e.clientY - p.y);
      p.x = e.clientX; p.y = e.clientY;
      return;
    }
    p.x = e.clientX; p.y = e.clientY;
    const [a, b] = [...pointers.values()];
    const mx = (a.x + b.x) / 2, my = (a.y + b.y) / 2, d = Math.hypot(a.x - b.x, a.y - b.y);
    if (pinch && d > 0) {
      panBy(mx - pinch.mx, my - pinch.my);
      zoomAt(pinch.d / d, mx, my);
    }
    pinch = { mx, my, d };
  });
  const up = (e) => { pointers.delete(e.pointerId); pinch = null; };
  el.addEventListener("pointerup", up);
  el.addEventListener("pointercancel", up);
  el.addEventListener("wheel", (e) => {
    e.preventDefault();
    const dy = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaY;
    zoomAt(Math.exp(dy * 0.0015), e.clientX, e.clientY);
  }, { passive: false });
  window.addEventListener("keydown", (e) => {
    if (e.target && /INPUT|TEXTAREA/.test(e.target.tagName)) return;
    const k = e.key.toLowerCase();
    if (k === "q") rotate(-1);
    else if (k === "e") rotate(1);
    else if (k === "f") encajar();
  });
  window.addEventListener("resize", () => {
    renderer.setSize(window.innerWidth, window.innerHeight);
    updateCamera();
  });
}

// ───────────────────────────────────────────────────────────── UI
function setProgress(f, txt) {
  const bar = $("loadBar"), t = $("loadTxt");
  if (bar) bar.style.width = `${Math.round(Math.max(0, Math.min(1, f)) * 100)}%`;
  if (t && txt) t.textContent = txt;
}
function hideLoader() {
  const el = $("carga");
  if (!el) return;
  el.classList.add("weg");
  setTimeout(() => { const e2 = $("carga"); if (e2) e2.remove(); }, 700);
}
function setChip(txt) {
  const el = $("aviso");
  if (!el) return;
  el.textContent = txt || "";
  el.style.display = txt ? "block" : "none";
}
function toggle(id, on) {
  const b = $(id);
  if (b) b.classList.toggle("on", on);
}
function bindUI(city) {
  $("bIzq")?.addEventListener("click", () => rotate(-1));
  $("bDer")?.addEventListener("click", () => rotate(1));
  $("bEncajar")?.addEventListener("click", () => encajar());
  $("bArboles")?.addEventListener("click", () => {
    groups.arboles.visible = !groups.arboles.visible;
    toggle("bArboles", groups.arboles.visible);
    requestRender();
  });
  $("bBordes")?.addEventListener("click", () => {
    groups.bordes.visible = !groups.bordes.visible;
    toggle("bBordes", groups.bordes.visible);
    if (groups.bordes.visible) buildEdges();
    requestRender();
  });
  $("bSombras")?.addEventListener("click", () => {
    sun.castShadow = !sun.castShadow;
    toggle("bSombras", sun.castShadow);
    updateCamera();
  });
  $("bPNG")?.addEventListener("click", () => {
    renderer.render(scene, cam);
    renderer.domElement.toBlob((blob) => {
      if (!blob) return;
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `${city}-isometrico.png`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    }, "image/png");
  });
  groups.bordes.visible = !COARSE;
  toggle("bArboles", true);
  toggle("bBordes", groups.bordes.visible);
  toggle("bSombras", sun.castShadow);
}

// ───────────────────────────────────────────────────────────── polygonen → samengevoegde geometrie
class Acc {
  constructor() { this.p = []; this.c = []; }
  tri(a, b, c, z, color) {
    this.p.push(a[0], a[1], z, b[0], b[1], z, c[0], c[1], z);
    for (let i = 0; i < 3; i++) this.c.push(color.r, color.g, color.b);
  }
  quad(x0, y0, x1, y1, zt, zb, ct, cb) { // verticale wand
    this.p.push(x0, y0, zt, x0, y0, zb, x1, y1, zb, x0, y0, zt, x1, y1, zb, x1, y1, zt);
    for (const c of [ct, cb, cb, ct, cb, ct]) this.c.push(c.r, c.g, c.b);
  }
  geometry() {
    const g = new THREE.BufferGeometry();
    g.setAttribute("position", new THREE.Float32BufferAttribute(this.p, 3));
    g.setAttribute("color", new THREE.Float32BufferAttribute(this.c, 3));
    g.computeVertexNormals(); // niet-geïndexeerd → vlakke normalen per driehoek
    return g;
  }
}

function cleanRing(ring) {
  const out = [];
  let px = NaN, py = NaN;
  for (const c of ring) {
    const [x, y] = coordToLocal(c);
    if (Math.abs(x - px) < 1e-3 && Math.abs(y - py) < 1e-3) continue;
    out.push(new THREE.Vector2(x, y));
    px = x; py = y;
  }
  while (out.length > 1 && out[0].distanceToSquared(out[out.length - 1]) < 1e-6) out.pop();
  if (out.length < 3) return null;
  if (Math.abs(THREE.ShapeUtils.area(out)) < 0.02) return null;
  return out;
}
function* polygonsOf(geom) {
  if (!geom) return;
  if (geom.type === "Polygon") yield geom.coordinates;
  else if (geom.type === "MultiPolygon") yield* geom.coordinates;
}
// trianguleer één polygoon (met gaten); roept emit(a,b,c) aan met opwaartse winding
function triangulate(rings, emit, onOuter) {
  const outer = cleanRing(rings[0]);
  if (!outer) return 0;
  const holes = [];
  for (let i = 1; i < rings.length; i++) { const h = cleanRing(rings[i]); if (h) holes.push(h); }
  let faces;
  try { faces = THREE.ShapeUtils.triangulateShape(outer, holes); } catch { return 0; }
  const all = outer.concat(...holes);
  for (const [i, j, k] of faces) {
    const a = all[i], b = all[j], c = all[k];
    if (!a || !b || !c) continue;
    const cr = (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
    if (Math.abs(cr) < 1e-9) continue;
    if (cr > 0) emit([a.x, a.y], [b.x, b.y], [c.x, c.y]);
    else emit([a.x, a.y], [c.x, c.y], [b.x, b.y]);
  }
  if (onOuter) onOuter(outer, holes);
  return faces.length;
}

function addFlatLayer(acc, fc, styleFn) {
  let n = 0;
  for (const f of fc.features || []) {
    const st = styleFn(f.properties || {});
    if (!st) continue;
    const [color, z] = st;
    for (const rings of polygonsOf(f.geometry)) n += triangulate(rings, (a, b, c) => acc.tri(a, b, c, z, color));
  }
  return n;
}

function addBridges(acc, fc) {
  let n = 0;
  for (const f of fc.features || []) {
    const lvl = Number((f.properties || {}).z ?? 1);
    const top = lvl >= 2 ? 0.76 + (lvl - 1) * 4.5 : 0.76;
    const bot = top - (lvl >= 2 ? 1.4 : 1.6);
    for (const rings of polygonsOf(f.geometry)) {
      n += triangulate(rings, (a, b, c) => acc.tri(a, b, c, top, C_DECK), (outer) => {
        for (let i = 0; i < outer.length; i++) {
          const p = outer[i], q = outer[(i + 1) % outer.length];
          acc.quad(p.x, p.y, q.x, q.y, top, bot, C_DECK_SIDE, C_DECK_SIDE);
        }
      });
    }
  }
  return n;
}

function bboxOfRD(layers) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity, found = false;
  const visit = (c) => {
    if (typeof c[0] === "number") {
      if (!isRD(c)) return;
      found = true;
      if (c[0] < x0) x0 = c[0]; if (c[0] > x1) x1 = c[0];
      if (c[1] < y0) y0 = c[1]; if (c[1] > y1) y1 = c[1];
      return;
    }
    for (const s of c) visit(s);
  };
  for (const fc of layers) for (const f of fc?.features || []) if (f.geometry) visit(f.geometry.coordinates);
  return found ? [x0, y0, x1, y1] : null;
}

function makePlate(landFc, rdBox) {
  let ring;
  if (rdBox) { // de BGT-lagen zijn in RD geknipt → grondplaat = RD-rechthoek (licht gedraaid t.o.v. het noorden)
    const [x0, y0, x1, y1] = rdBox;
    ring = [[x0, y0], [x1, y0], [x1, y1], [x0, y1]].map(coordToLocal);
  } else {
    const c = landFc.features[0].geometry.coordinates[0];
    ring = c.slice(0, 4).map(coordToLocal);
  }
  const xs = ring.map((p) => p[0]), ys = ring.map((p) => p[1]);
  plate = { pts: ring, minX: Math.min(...xs), maxX: Math.max(...xs), minY: Math.min(...ys), maxY: Math.max(...ys) };
  const acc = new Acc();
  const [p0, p1, p2, p3] = ring;
  acc.tri(p0, p1, p2, 0, C_LAND); acc.tri(p0, p2, p3, 0, C_LAND);
  for (let i = 0; i < 4; i++) {
    const a = ring[i], b = ring[(i + 1) % 4];
    acc.quad(a[0], a[1], b[0], b[1], 0, -22, C_SLAB_TOP, C_SLAB);
  }
  // onderkant
  acc.tri(p0, p2, p1, -22, C_SLAB); acc.tri(p0, p3, p2, -22, C_SLAB);
  const mesh = new THREE.Mesh(acc.geometry(), new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide }));
  mesh.receiveShadow = true;
  mesh.name = "grondplaat";
  groups.suelo.add(mesh);
}
function insidePlate(x, y) {
  const r = plate.pts;
  let inside = false;
  for (let i = 0, j = r.length - 1; i < r.length; j = i++) {
    const [xi, yi] = r[i], [xj, yj] = r[j];
    if ((yi > y) !== (yj > y) && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

// ───────────────────────────────────────────────────────────── gebouwen (3DBAG)
function extractTile(gltf, tileIdx) {
  const parts = [];
  gltf.scene.updateMatrixWorld(true);
  gltf.scene.traverse((o) => {
    if (!o.isMesh || !o.geometry?.attributes?.position) return;
    const g = o.geometry;
    const M = new THREE.Matrix4().multiplyMatrices(ENU.M, TILT).multiply(o.matrixWorld);
    const e = M.elements;
    const NM = new THREE.Matrix3().getNormalMatrix(M).elements;
    const pos = g.attributes.position, nor = g.attributes.normal;
    const fidA = g.attributes._feature_id_0 || g.attributes._FEATURE_ID_0;
    const n = pos.count;
    const P = new Float32Array(n * 3), N = new Float32Array(n * 3), F = new Uint32Array(n);
    const feats = new Map(); // fid → {min, sx, sy, n}
    for (let i = 0; i < n; i++) {
      const x = pos.getX(i), y = pos.getY(i), z = pos.getZ(i);
      const X = e[0] * x + e[4] * y + e[8] * z + e[12];
      const Y = e[1] * x + e[5] * y + e[9] * z + e[13];
      const Z = e[2] * x + e[6] * y + e[10] * z + e[14];
      P[i * 3] = X; P[i * 3 + 1] = Y; P[i * 3 + 2] = Z;
      if (nor) {
        const a = nor.getX(i), b = nor.getY(i), c = nor.getZ(i);
        let nx = NM[0] * a + NM[3] * b + NM[6] * c, ny = NM[1] * a + NM[4] * b + NM[7] * c, nz = NM[2] * a + NM[5] * b + NM[8] * c;
        const l = Math.hypot(nx, ny, nz) || 1;
        N[i * 3] = nx / l; N[i * 3 + 1] = ny / l; N[i * 3 + 2] = nz / l;
      }
      const fid = fidA ? Math.round(fidA.getX(i)) : 0;
      F[i] = fid;
      let s = feats.get(fid);
      if (!s) { s = { min: Infinity, sx: 0, sy: 0, n: 0 }; feats.set(fid, s); }
      if (Z < s.min) s.min = Z;
      s.sx += X; s.sy += Y; s.n++;
    }
    let idx;
    if (g.index) idx = g.index.array;
    else { idx = new Uint32Array(n); for (let i = 0; i < n; i++) idx[i] = i; }
    parts.push({ P, N, F, idx, feats, hasNormals: !!nor, tileIdx });
  });
  return parts;
}

function buildBuildingMesh(part, zOff, material) {
  const { P, N, F, idx, feats, tileIdx } = part;
  const keep = new Map();
  for (const [fid, s] of feats) keep.set(fid, insidePlate(s.sx / s.n, s.sy / s.n));
  const n = F.length;
  const C = new Float32Array(n * 3);
  for (let i = 0; i < n; i++) {
    const fid = F[i];
    const s = feats.get(fid);
    const z = P[i * 3 + 2];
    const nz = N[i * 3 + 2];
    const hsh = hash32(fid * 131 + tileIdx * 7919 + 17);
    let c;
    if (nz > 0.97) c = DAK_PLAT[hsh % DAK_PLAT.length];
    else if (nz > 0.25) c = DAK_SCHUIN[(hsh >>> 8) % DAK_SCHUIN.length];
    else {
      c = MUREN[(hsh >>> 4) % MUREN.length];
      const k = 0.85 + 0.15 * Math.min(1, Math.max(0, (z - s.min) / 7));
      C[i * 3] = c.r * k; C[i * 3 + 1] = c.g * k; C[i * 3 + 2] = c.b * k;
      continue;
    }
    C[i * 3] = c.r; C[i * 3 + 1] = c.g; C[i * 3 + 2] = c.b;
  }
  for (let i = 0; i < n; i++) P[i * 3 + 2] -= zOff;
  const out = [];
  for (let t = 0; t < idx.length; t += 3) if (keep.get(F[idx[t]])) out.push(idx[t], idx[t + 1], idx[t + 2]);
  if (!out.length) return null;
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.BufferAttribute(P, 3));
  g.setAttribute("normal", new THREE.BufferAttribute(N, 3));
  g.setAttribute("color", new THREE.BufferAttribute(C, 3));
  g.setIndex(n > 65535 ? new THREE.Uint32BufferAttribute(out, 1) : new THREE.Uint16BufferAttribute(out, 1));
  if (!part.hasNormals) g.computeVertexNormals();
  g.computeBoundingSphere();
  const m = new THREE.Mesh(g, material);
  m.castShadow = true; m.receiveShadow = true;
  let nb = 0; for (const v of keep.values()) if (v) nb++;
  m.userData.nBuildings = nb;
  return m;
}

// ───────────────────────────────────────────────────────────── bomen
function buildTrees(list) {
  const pts = [];
  for (const [lon, lat, h] of list) {
    const [x, y] = lonLatToLocal(lon, lat);
    if (plate && !insidePlate(x, y)) continue;
    pts.push([x, y, h || 6]);
  }
  const n = pts.length;
  if (!n) return 0;
  const stamG = new THREE.CylinderGeometry(0.16, 0.24, 1, 6).rotateX(Math.PI / 2).translate(0, 0, 0.5);
  const kruinG = new THREE.IcosahedronGeometry(1, 0);
  const stam = new THREE.InstancedMesh(stamG, new THREE.MeshLambertMaterial({ color: C_STAM }), n);
  const kruin = new THREE.InstancedMesh(kruinG, new THREE.MeshLambertMaterial({ color: 0xffffff, flatShading: true }), n);
  const m = new THREE.Matrix4(), q = new THREE.Quaternion(), s = new THREE.Vector3(), p = new THREE.Vector3();
  const zAxis = new THREE.Vector3(0, 0, 1);
  for (let i = 0; i < n; i++) {
    const [x, y, h] = pts[i];
    const hs = hash32(i * 2654435761 + Math.round(x * 10));
    const th = h * 0.42, tr = h / 7;
    m.compose(p.set(x, y, 0), q.identity(), s.set(tr, tr, th));
    stam.setMatrixAt(i, m);
    const r = h * (0.3 + ((hs & 255) / 255) * 0.08);
    q.setFromAxisAngle(zAxis, ((hs >>> 8) % 360) * D2R);
    m.compose(p.set(x, y, h - r * 1.05), q, s.set(r, r, r * 1.12));
    kruin.setMatrixAt(i, m);
    kruin.setColorAt(i, KRUIN[(hs >>> 16) % KRUIN.length]);
  }
  for (const im of [stam, kruin]) {
    im.castShadow = true; im.receiveShadow = true;
    im.instanceMatrix.needsUpdate = true;
    im.computeBoundingSphere();
    groups.arboles.add(im);
  }
  kruin.instanceColor.needsUpdate = true;
  return n;
}

// ───────────────────────────────────────────────────────────── randen (lui, per tegel)
let edgesStarted = false;
const idle = () => new Promise((r) => setTimeout(r, 0));
async function buildEdges() {
  if (edgesStarted || !iso.ready) return;
  edgesStarted = true;
  const meshes = groups.edificios.children.filter((m) => m.isMesh);
  let i = 0;
  for (const m of meshes) {
    setChip(`Bezig met randen… ${++i}/${meshes.length}`);
    await idle();
    const eg = new THREE.EdgesGeometry(m.geometry, 28);
    const ls = new THREE.LineSegments(eg, edgeMat);
    ls.renderOrder = 2;
    groups.bordes.add(ls);
    requestRender();
  }
  setChip("");
  iso.bordesListos = true;
  requestRender();
}

// ───────────────────────────────────────────────────────────── laden
async function fetchJSON(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  return r.json();
}

async function main() {
  const city = document.body.dataset.city || "kaart";
  bindUI(city);
  bindInput();
  setTimeout(hideLoader, 25000); // vangnet

  setProgress(0.02, "Metadata laden…");
  const meta = await fetchJSON("data/iso/meta.json");
  setOrigin(meta.center[0], meta.center[1]);
  const manifest = await fetchJSON(meta.tiles_manifest || "data/3dbag/tiles.json");
  const cityName = meta.city || city;

  const total = manifest.length + 6;
  let done = 0;
  const tick = (label) => { done++; setProgress(0.05 + 0.8 * (done / total), label); };

  const layerNames = ["land", "landuse", "water", "roads", "bridges"];
  const layerP = Promise.all([
    ...layerNames.map((n) => fetchJSON(`data/iso/${n}.geojson`)
      .catch((e) => { console.warn("laag ontbreekt", n, e); return { features: [] }; })
      .then((d) => { tick(`Laag ${n} geladen`); return d; })),
    fetchJSON("data/iso/trees.json").catch(() => []).then((d) => { tick("Bomen geladen"); return d; }),
  ]);

  const loader = new GLTFLoader();
  loader.setMeshoptDecoder(MeshoptDecoder);
  let tilesOk = 0, tilesFail = 0;
  const tileP = Promise.all(manifest.map((t, i) =>
    loader.loadAsync(`data/3dbag/tiles/${t.file}`)
      .then((gltf) => { tilesOk++; tick(`Gebouwen: tegel ${tilesOk}/${manifest.length}`); return extractTile(gltf, i); })
      .catch((e) => { tilesFail++; tick(); console.warn("tegel mislukt", t.file, e); return []; })));

  const [[land, landuse, water, roads, bridges, trees], tileParts] = await Promise.all([layerP, tileP]);

  // grond
  setProgress(0.87, "Grond, water en wegen opbouwen…");
  await idle();
  makePlate(land, bboxOfRD([landuse, water, roads, bridges]));
  const acc = new Acc();
  const nLand = addFlatLayer(acc, landuse, (p) => { const s = LANDUSE[p.k]; return s ? [col(s[0]), s[1]] : null; });
  const nWater = addFlatLayer(acc, water, (p) => [col(WATER[p.k] || WATER.water), p.k === "zee" ? 0.5 : 0.55]);
  const nRoads = addFlatLayer(acc, roads, (p) => { const s = ROADS[p.k]; return s ? [col(s[0]), s[1]] : null; });
  const ground = new THREE.Mesh(acc.geometry(), new THREE.MeshLambertMaterial({ vertexColors: true }));
  ground.receiveShadow = true;
  ground.name = "bgt";
  groups.suelo.add(ground);
  const accB = new Acc();
  const nBridges = addBridges(accB, bridges);
  if (accB.p.length) {
    const br = new THREE.Mesh(accB.geometry(), new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide }));
    br.castShadow = true; br.receiveShadow = true; br.name = "bruggen";
    groups.suelo.add(br);
  }

  // gebouwen: grondniveau kalibreren (mediaan van de laagste z per pand)
  setProgress(0.93, "Gebouwen samenvoegen…");
  await idle();
  const parts = tileParts.flat();
  const bases = [];
  for (const p of parts) for (const s of p.feats.values()) if (isFinite(s.min) && insidePlate(s.sx / s.n, s.sy / s.n)) bases.push(s.min);
  bases.sort((a, b) => a - b);
  const zOff = bases.length ? bases[bases.length >> 1] : 0;
  const bMat = new THREE.MeshLambertMaterial({ vertexColors: true, polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
  let nBuildings = 0;
  for (const p of parts) {
    const m = buildBuildingMesh(p, zOff, bMat);
    if (m) { groups.edificios.add(m); nBuildings += m.userData.nBuildings; }
  }

  setProgress(0.97, "Bomen planten…");
  await idle();
  const nTrees = buildTrees(trees);

  encajar();
  renderer.render(scene, cam);
  let tris = 0;
  scene.traverse((o) => {
    if (!o.isMesh || !o.geometry) return;
    const g = o.geometry;
    const t = (g.index ? g.index.count : g.attributes.position.count) / 3;
    tris += o.isInstancedMesh ? t * o.count : t;
  });
  Object.assign(iso.stats, {
    city: cityName, tiles: manifest.length, tilesOk, tilesFail, buildings: nBuildings, trees: nTrees,
    groundTris: { landuse: nLand, water: nWater, roads: nRoads, bridges: nBridges }, zOffset: zOff, triangles: Math.round(tris),
  });
  iso.ready = true;
  setProgress(1, "Klaar");
  hideLoader();
  if (groups.bordes.visible) buildEdges();
  else iso.bordesListos = false;
}

main().catch((e) => {
  console.warn("Kaart laden mislukt:", e);
  setProgress(1, "Laden mislukt — zie console");
});
