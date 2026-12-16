// Exact orthographic WGS84 -> ENU -> stitched canvas pixel projection (matches plate.py & iso.js).
const D2R = Math.PI / 180;
const WGS_A = 6378137.0;
const WGS_F = 1 / 298.257223563;
const WGS_E2 = WGS_F * (2 - WGS_F);
const ISO_EL = Math.atan(1 / Math.SQRT2); // 35.264 deg

function ecef(lonDeg, latDeg, h = 0) {
  const lon = lonDeg * D2R;
  const lat = latDeg * D2R;
  const sl = Math.sin(lon), cl = Math.cos(lon);
  const sp = Math.sin(lat), cp = Math.cos(lat);
  const N = WGS_A / Math.sqrt(1 - WGS_E2 * sp * sp);
  return [(N + h) * cp * cl, (N + h) * cp * sl, (N * (1 - WGS_E2) + h) * sp];
}

function cross(a, b) {
  return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
}

function norm(v) {
  const l = Math.hypot(v[0], v[1], v[2]) || 1;
  return [v[0] / l, v[1] / l, v[2] / l];
}

export function createProjector(proj, maxZoom) {
  const [lon0, lat0] = proj.origin;
  const az = (proj.azimuth_deg ?? -45.0) * D2R;
  const mpp = proj.mpp || 0.5;
  const aPx = proj.a_px;
  const bPx = proj.b_px;

  const l = lon0 * D2R, p = lat0 * D2R;
  const sl = Math.sin(l), cl = Math.cos(l), sp = Math.sin(p), cp = Math.cos(p);
  const eVec = [-sl, cl, 0];
  const nVec = [-sp * cl, -sp * sl, cp];
  const O = ecef(lon0, lat0, 0);

  const ce = Math.cos(ISO_EL), se = Math.sin(ISO_EL);
  const fwd = [ce * Math.sin(az), -ce * Math.cos(az), se]; // target -> cam
  const xcam = norm(cross([0, 0, 1], fwd));
  const ycam = cross(fwd, xcam);

  // Sun direction matching iso.js (-0.62, 0.55, 0.72) -> cast shadow offset per meter altitude
  const sunLen = Math.hypot(-0.62, 0.55, 0.72);
  const sun = [-0.62 / sunLen, 0.55 / sunLen, 0.72 / sunLen];
  // Moving from (0,0,z) along -sun until z=0 gives ground shadow shift (-sun.x/sun.z*z, -sun.y/sun.z*z, 0)
  const shEx = -sun[0] / sun[2];
  const shNy = -sun[1] / sun[2];
  const shDuPerM = (shEx * xcam[0] + shNy * xcam[1]) / mpp;
  const shDvPerM = -(shEx * ycam[0] + shNy * ycam[1]) / mpp;
  const upPxPerM = -ycam[2] / mpp; // negative screen Y (upward) per meter altitude

  function toLocal(lon, lat) {
    const q = ecef(lon, lat, 0);
    const dx = q[0] - O[0], dy = q[1] - O[1], dz = q[2] - O[2];
    return [
      eVec[0] * dx + eVec[1] * dy + eVec[2] * dz,
      nVec[0] * dx + nVec[1] * dy + nVec[2] * dz,
    ];
  }

  function toCanvasPx(lon, lat, altM = 0) {
    const [x, y] = toLocal(lon, lat);
    const u = x * xcam[0] + y * xcam[1] + altM * xcam[2];
    const v = x * ycam[0] + y * ycam[1] + altM * ycam[2];
    return [aPx + u / mpp, bPx - v / mpp];
  }

  // Project a compass direction (0=N, 90=E, 180=S, 270=W) into normalized canvas (dx, dy)
  function compassToCanvasVec(deg) {
    const r = deg * D2R;
    const ex = Math.sin(r), ny = Math.cos(r);
    const du = ex * xcam[0] + ny * xcam[1];
    const dv = -(ex * ycam[0] + ny * ycam[1]);
    const len = Math.hypot(du, dv) || 1;
    return [du / len, dv / len];
  }

  function toLatLng(L, px, py) {
    return L.CRS.Simple.pointToLatLng(L.point(px, py), maxZoom);
  }

  function shadowOffsetPx(altM) {
    return [shDuPerM * altM, shDvPerM * altM];
  }

  return {
    mpp,
    maxZoom,
    upPxPerM,
    toLocal,
    toCanvasPx,
    compassToCanvasVec,
    toLatLng,
    shadowOffsetPx,
  };
}

// Precompute cumulative metric lengths + canvas coordinates along a WGS84 polyline
export function preparePolyline(coords, projector) {
  if (!coords || coords.length < 2) return null;
  const pts = [];
  const cumM = [0];
  let totalM = 0;
  let prevLocal = null;
  for (let i = 0; i < coords.length; i++) {
    const [lon, lat] = coords[i];
    const loc = projector.toLocal(lon, lat);
    const [px, py] = projector.toCanvasPx(lon, lat, 0);
    if (prevLocal) {
      totalM += Math.hypot(loc[0] - prevLocal[0], loc[1] - prevLocal[1]);
      cumM.push(totalM);
    }
    pts.push({ lon, lat, px, py, lx: loc[0], ly: loc[1] });
    prevLocal = loc;
  }
  if (totalM < 5) return null;
  return { pts, cumM, totalM };
}

// Sample position + tangent in canvas px at distance distM along a prepared polyline
export function samplePolyline(poly, distM) {
  const d = Math.max(0, Math.min(poly.totalM, distM));
  const cum = poly.cumM;
  let lo = 0, hi = cum.length - 1;
  while (lo + 1 < hi) {
    const mid = (lo + hi) >> 1;
    if (cum[mid] <= d) lo = mid;
    else hi = mid;
  }
  const segLen = Math.max(1e-4, cum[hi] - cum[lo]);
  const f = (d - cum[lo]) / segLen;
  const a = poly.pts[lo], b = poly.pts[hi];
  const px = a.px + (b.px - a.px) * f;
  const py = a.py + (b.py - a.py) * f;
  const tx = b.px - a.px;
  const ty = b.py - a.py;
  const tlen = Math.hypot(tx, ty) || 1;
  return { px, py, ux: tx / tlen, uy: ty / tlen, angle: Math.atan2(ty, tx) };
}
