// Walcheren tractors moving on rural polder roads and working back-and-forth on farmland fields.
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

const TRACTOR_COLORS = ["#447a3f", "#b83b2e", "#2d6a82", "#518548"];

export function createGroundAgents(network, projector) {
  const rand = mulberry32(network.city === "vlissingen" ? 4381 : 4331);

  const ruralPolys = (network.roads?.rural || [])
    .map((c) => preparePolyline(c, projector))
    .filter((p) => p && p.totalM >= 160);

  const fieldPolys = (network.farmland_fields || [])
    .map((f) => preparePolyline(f.path, projector))
    .filter((p) => p && p.totalM >= 150);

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
      speedMs: 2.6 + rand() * 0.8, // ~10 km/h plowing/mowing
      color: TRACTOR_COLORS[(i + 1) % TRACTOR_COLORS.length],
      hasTrailer: false,
    });
  }

  function advancePingPong(agent, timeSec) {
    const L = agent.poly.totalM;
    const raw = (agent.offsetM + timeSec * agent.speedMs) % (2 * L);
    if (raw <= L) return { distM: agent.dir > 0 ? raw : L - raw, dir: agent.dir };
    const back = 2 * L - raw;
    return { distM: agent.dir > 0 ? back : L - back, dir: -agent.dir };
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

      if (tr.mode === "field") {
        for (let k = 1; k <= 3; k++) {
          const drift = (timeSec * 12 + k * 5) % 15;
          ctx.fillStyle = `rgba(218, 200, 164, ${(0.34 - k * 0.08).toFixed(2)})`;
          ctx.beginPath();
          ctx.arc(-w * 0.6 - drift * 0.7 * scale, (k - 2) * 1.4, (2.2 + k * 0.7) * Math.max(0.5, scale), 0, Math.PI * 2);
          ctx.fill();
        }
      }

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

      ctx.fillStyle = "rgba(48, 36, 24, 0.28)";
      ctx.fillRect(-w * 0.5 + 1.4, -h * 0.5 + 1.6, w, h);

      ctx.fillStyle = "#2b2622";
      ctx.fillRect(-w * 0.48, -h * 0.58, w * 0.34, h * 1.16);
      ctx.fillRect(w * 0.16, -h * 0.48, w * 0.24, h * 0.96);

      ctx.fillStyle = tr.color;
      ctx.strokeStyle = "#3a2c20";
      ctx.lineWidth = Math.max(0.6, 0.8 * scale);
      ctx.beginPath();
      ctx.roundRect(-w * 0.42, -h * 0.40, w * 0.88, h * 0.80, 1.2);
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = isNight ? "#ffdf88" : "#dce8ee";
      ctx.fillRect(-w * 0.36, -h * 0.30, w * 0.34, h * 0.60);

      ctx.restore();
    }
  }

  return {
    drawTractors,
    counts: { tractors: tractors.length },
  };
}
