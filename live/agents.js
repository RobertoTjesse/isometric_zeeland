// Simulated ground movement: cars on real OSM streets, Dutch cyclists on cycleways,
// and Walcheren tractors on rural polder roads & farmland fields.
import { preparePolyline, samplePolyline } from "./geo.js";

function mulberry32(seed) {
  let a = seed >>> 0;
  return () => {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const CAR_PALETTE = ["#d8cfb8", "#6d8494", "#a95543", "#798c6f", "#cfa054", "#5d5a54", "#e8dec8", "#8f6f58"];
const BIKE_JACKETS = ["#c9533b", "#2e6f8e", "#d89432", "#4e7a56", "#8c4a6b", "#e07a3c", "#3c5870"];
const TRACTOR_COLORS = ["#447a3f", "#b83b2e", "#2d6a82", "#518548"];

export function createGroundAgents(network, projector) {
  const rand = mulberry32(network.city === "vlissingen" ? 4381 : 4331);

  const carPolys = [
    ...(network.roads?.car_major || []),
    ...(network.roads?.car_local || []),
  ]
    .map((c) => preparePolyline(c, projector))
    .filter((p) => p && p.totalM >= 140);

  const cyclePolys = [
    ...(network.roads?.cycle || []),
    ...(network.roads?.car_local || []).slice(0, 20),
  ]
    .map((c) => preparePolyline(c, projector))
    .filter((p) => p && p.totalM >= 120);

  const ruralPolys = (network.roads?.rural || [])
    .map((c) => preparePolyline(c, projector))
    .filter((p) => p && p.totalM >= 160);

  const fieldPolys = (network.farmland_fields || [])
    .map((f) => preparePolyline(f.path, projector))
    .filter((p) => p && p.totalM >= 150);

  // Spawn cars
  const cars = [];
  const nCars = Math.min(54, Math.max(24, carPolys.length));
  for (let i = 0; i < nCars && carPolys.length; i++) {
    const poly = carPolys[i % carPolys.length];
    cars.push({
      poly,
      dir: rand() < 0.5 ? 1 : -1,
      offsetM: rand() * poly.totalM,
      speedMs: 7.5 + rand() * 5.5, // ~27-47 km/h
      color: CAR_PALETTE[Math.floor(rand() * CAR_PALETTE.length)],
      laneM: 1.5,
    });
  }

  // Spawn Dutch cyclists
  const bikers = [];
  const nBikers = Math.min(68, Math.max(30, cyclePolys.length));
  for (let i = 0; i < nBikers && cyclePolys.length; i++) {
    const poly = cyclePolys[i % cyclePolys.length];
    bikers.push({
      poly,
      dir: rand() < 0.5 ? 1 : -1,
      offsetM: rand() * poly.totalM,
      speedMs: 4.1 + rand() * 1.7, // ~15-21 km/h
      jacket: BIKE_JACKETS[Math.floor(rand() * BIKE_JACKETS.length)],
      phase: rand() * Math.PI * 2,
      laneM: 0.9,
    });
  }

  // Spawn Walcheren tractors (both on rural polder lanes and working inside farmland polygons)
  const tractors = [];
  for (let i = 0; i < Math.min(4, ruralPolys.length); i++) {
    const poly = ruralPolys[i];
    tractors.push({
      poly,
      mode: "road",
      dir: i % 2 === 0 ? 1 : -1,
      offsetM: rand() * poly.totalM,
      speedMs: 4.8 + rand() * 1.4, // ~17-22 km/h
      color: TRACTOR_COLORS[i % TRACTOR_COLORS.length],
      hasTrailer: i % 2 === 0,
    });
  }
  for (let i = 0; i < Math.min(3, fieldPolys.length); i++) {
    const poly = fieldPolys[i];
    tractors.push({
      poly,
      mode: "field",
      dir: 1,
      offsetM: rand() * poly.totalM,
      speedMs: 2.6 + rand() * 0.8, // slow plowing/mowing ~10 km/h
      color: TRACTOR_COLORS[(i + 1) % TRACTOR_COLORS.length],
      hasTrailer: false,
    });
  }

  function advancePingPong(agent, timeSec, speedScale = 1.0) {
    const L = agent.poly.totalM;
    const raw = (agent.offsetM + timeSec * agent.speedMs * speedScale) % (2 * L);
    if (raw <= L) return { distM: agent.dir > 0 ? raw : L - raw, dir: agent.dir };
    const back = 2 * L - raw;
    return { distM: agent.dir > 0 ? back : L - back, dir: -agent.dir };
  }

  function drawCars(ctx, timeSec, toScreen, scale, isNight) {
    const w = Math.max(3.6, 8.2 * scale);
    const h = Math.max(2.0, 4.1 * scale);
    for (const car of cars) {
      const { distM, dir } = advancePingPong(car, timeSec);
      const s = samplePolyline(car.poly, distM);
      const ang = dir > 0 ? s.angle : s.angle + Math.PI;
      const nx = -Math.sin(ang), ny = Math.cos(ang);
      const lanePx = car.laneM / projector.mpp;
      const [sx, sy] = toScreen(s.px + nx * lanePx, s.py + ny * lanePx);

      ctx.save();
      ctx.translate(sx, sy);
      ctx.rotate(ang);

      // Shadow
      ctx.fillStyle = "rgba(48, 36, 24, 0.26)";
      ctx.fillRect(-w * 0.5 + 1.0, -h * 0.5 + 1.2, w, h);

      // Car body
      ctx.fillStyle = car.color;
      ctx.strokeStyle = "rgba(55, 42, 30, 0.72)";
      ctx.lineWidth = Math.max(0.5, 0.65 * scale);
      ctx.beginPath();
      ctx.roundRect(-w * 0.5, -h * 0.5, w, h, 1.1);
      ctx.fill();
      ctx.stroke();

      // Windshield
      ctx.fillStyle = "rgba(62, 78, 92, 0.55)";
      ctx.fillRect(0.05 * w, -h * 0.36, w * 0.24, h * 0.72);

      // Warm headlights at night
      if (isNight) {
        const lg = ctx.createRadialGradient(w * 0.52, 0, 0.4, w * 0.52, 0, w * 1.15);
        lg.addColorStop(0, "rgba(255, 242, 185, 0.75)");
        lg.addColorStop(1, "rgba(255, 242, 185, 0)");
        ctx.fillStyle = lg;
        ctx.beginPath();
        ctx.arc(w * 0.52, 0, w * 1.15, -0.55, 0.55);
        ctx.lineTo(w * 0.52, 0);
        ctx.fill();
      }
      ctx.restore();
    }
  }

  function drawBikers(ctx, timeSec, toScreen, scale, isNight, weather) {
    const bw = Math.max(2.6, 5.2 * scale);
    const windVec = weather?.blowVec || [0.7, -0.5];
    for (const bk of bikers) {
      const { distM, dir } = advancePingPong(bk, timeSec);
      const s = samplePolyline(bk.poly, distM);
      const ang = dir > 0 ? s.angle : s.angle + Math.PI;
      const nx = -Math.sin(ang), ny = Math.cos(ang);
      const lanePx = bk.laneM / projector.mpp;
      const bob = Math.sin(timeSec * 8.5 + bk.phase) * 0.55 * Math.min(1.4, scale);
      const [sx, sy] = toScreen(s.px + nx * lanePx, s.py + ny * lanePx);

      ctx.save();
      ctx.translate(sx, sy);

      // Tiny bike shadow
      ctx.fillStyle = "rgba(48, 36, 24, 0.24)";
      ctx.beginPath();
      ctx.ellipse(1.0, 1.4, bw * 0.55, bw * 0.26, ang, 0, Math.PI * 2);
      ctx.fill();

      // Bicycle wheels/frame line
      ctx.save();
      ctx.rotate(ang);
      ctx.strokeStyle = "#3c332b";
      ctx.lineWidth = Math.max(0.8, 1.1 * scale);
      ctx.beginPath();
      ctx.moveTo(-bw * 0.45, 0);
      ctx.lineTo(bw * 0.45, 0);
      ctx.stroke();

      if (isNight) {
        ctx.fillStyle = "rgba(255, 248, 200, 0.9)";
        ctx.beginPath();
        ctx.arc(bw * 0.55, 0, Math.max(1.2, 1.8 * scale), 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();

      // Upright Dutch rider silhouette (colored jacket + tiny head, subtle wind lean)
      const lean = (windVec[0] * 0.35);
      const r = Math.max(1.4, 2.3 * scale);
      ctx.fillStyle = bk.jacket;
      ctx.beginPath();
      ctx.arc(lean, -r * 1.1 + bob, r, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "#e6cfa9";
      ctx.beginPath();
      ctx.arc(lean, -r * 2.25 + bob, r * 0.62, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();
    }
  }

  function drawTractors(ctx, timeSec, toScreen, scale, isNight) {
    const w = Math.max(5.2, 11.2 * scale);
    const h = Math.max(3.2, 6.4 * scale);
    for (const tr of tractors) {
      const { distM, dir } = advancePingPong(tr, timeSec);
      const s = samplePolyline(tr.poly, distM);
      const ang = dir > 0 ? s.angle : s.angle + Math.PI;
      const [sx, sy] = toScreen(s.px, s.py);

      ctx.save();
      ctx.translate(sx, sy);
      ctx.rotate(ang);

      // Subtle dust puffs when working farmland
      if (tr.mode === "field") {
        for (let k = 1; k <= 3; k++) {
          const drift = ((timeSec * 12 + k * 5) % 15);
          ctx.fillStyle = `rgba(218, 200, 164, ${(0.34 - k * 0.08).toFixed(2)})`;
          ctx.beginPath();
          ctx.arc(-w * 0.6 - drift * 0.7 * scale, (k - 2) * 1.4, (2.2 + k * 0.7) * Math.max(0.5, scale), 0, Math.PI * 2);
          ctx.fill();
        }
      }

      // Optional farm trailer pulled behind road tractors
      if (tr.hasTrailer) {
        const tw = w * 1.05;
        ctx.fillStyle = "rgba(48, 36, 24, 0.25)";
        ctx.fillRect(-w * 0.65 - tw + 1.2, -h * 0.45 + 1.4, tw, h * 0.9);
        ctx.fillStyle = "#b8894d";
        ctx.strokeStyle = "#4c3824";
        ctx.lineWidth = Math.max(0.6, 0.75 * scale);
        ctx.fillRect(-w * 0.65 - tw, -h * 0.44, tw, h * 0.88);
        ctx.strokeRect(-w * 0.65 - tw, -h * 0.44, tw, h * 0.88);
      }

      // Tractor shadow
      ctx.fillStyle = "rgba(48, 36, 24, 0.28)";
      ctx.fillRect(-w * 0.5 + 1.4, -h * 0.5 + 1.6, w, h);

      // Big rear wheels + smaller front wheels
      ctx.fillStyle = "#2b2622";
      ctx.fillRect(-w * 0.48, -h * 0.58, w * 0.34, h * 1.16);
      ctx.fillRect(w * 0.16, -h * 0.48, w * 0.24, h * 0.96);

      // Hood & chassis
      ctx.fillStyle = tr.color;
      ctx.strokeStyle = "#3a2c20";
      ctx.lineWidth = Math.max(0.6, 0.8 * scale);
      ctx.beginPath();
      ctx.roundRect(-w * 0.42, -h * 0.40, w * 0.88, h * 0.80, 1.2);
      ctx.fill();
      ctx.stroke();

      // Glass cab at rear
      ctx.fillStyle = isNight ? "#ffdf88" : "#dce8ee";
      ctx.fillRect(-w * 0.36, -h * 0.30, w * 0.34, h * 0.60);

      ctx.restore();
    }
  }

  return {
    drawCars,
    drawBikers,
    drawTractors,
    counts: { cars: cars.length, bikers: bikers.length, tractors: tractors.length },
  };
}
