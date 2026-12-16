// Wind streaks, drifting cloud shadows, and Vlissingen ridge-soaring paragliders.
import { preparePolyline, samplePolyline } from "./geo.js";

const GLIDER_STYLES = [
  { uMin: 0.04, uMax: 0.44, speed: 0.145, phase: 0.2, altF: 0.25, lateralM: -18, colors: ["#c9533b", "#f4ead5", "#d98841"], scale: 1.08 },
  { uMin: 0.20, uMax: 0.64, speed: 0.125, phase: 2.1, altF: 0.55, lateralM: 12,  colors: ["#2e6f8e", "#f7f1e3", "#e2a23b"], scale: 1.00 },
  { uMin: 0.36, uMax: 0.80, speed: 0.155, phase: 4.0, altF: 0.18, lateralM: -24, colors: ["#d89432", "#fff6e5", "#9f3d2f"], scale: 0.96 },
  { uMin: 0.52, uMax: 0.94, speed: 0.130, phase: 1.1, altF: 0.45, lateralM: 6,   colors: ["#b54434", "#e9c675", "#4c7a62"], scale: 1.02 },
  { uMin: 0.10, uMax: 0.56, speed: 0.110, phase: 5.1, altF: 0.82, lateralM: 22,  colors: ["#3c5f78", "#d46a47", "#f5ebd8"], scale: 0.92 },
];

export function createAerialSystem(network, projector, mapWidthPx, mapHeightPx) {
  const pgCfg = network.aerial?.paragliders;
  const ridgePoly = pgCfg?.enabled && pgCfg.ridge ? preparePolyline(pgCfg.ridge, projector) : null;

  // Deterministic viewport-space wind streaks + drifting cloud patches
  const streaks = Array.from({ length: 42 }, (_, i) => ({
    rx: ((i * 197 + 31) % 1000) / 1000,
    ry: ((i * 353 + 73) % 1000) / 1000,
    phase: (i * 0.618033) % 1,
    len: 36 + (i % 5) * 14,
    speed: 0.22 + (i % 4) * 0.05,
  }));

  const clouds = Array.from({ length: 5 }, (_, i) => ({
    rx: (i * 0.23 + 0.1) % 1,
    ry: (i * 0.37 + 0.15) % 1,
    rPx: 140 + (i % 3) * 65,
    speed: 0.008 + (i % 3) * 0.003,
  }));

  function drawWind(ctx, timeSec, viewportW, viewportH, weather, isNight) {
    const speedFactor = Math.max(0.35, Math.min(2.4, (weather?.windSpeedKmh || 20) / 22));
    const [bx, by] = weather?.blowVec || [0.75, -0.55];

    // 1. Soft drifting cloud shadows (scaled by real Open-Meteo cloud_cover)
    const cloudAlpha = Math.min(0.11, ((weather?.cloudCover ?? 35) / 100) * 0.10) * (isNight ? 0.3 : 1.0);
    if (cloudAlpha > 0.01) {
      ctx.save();
      for (const cl of clouds) {
        const cx = (((cl.rx + timeSec * cl.speed * speedFactor * bx * 1.4) % 1.4) + 1.4) % 1.4 - 0.2;
        const cy = (((cl.ry + timeSec * cl.speed * speedFactor * by * 1.4) % 1.4) + 1.4) % 1.4 - 0.2;
        const x = cx * viewportW;
        const y = cy * viewportH;
        const g = ctx.createRadialGradient(x, y, cl.rPx * 0.15, x, y, cl.rPx);
        g.addColorStop(0, `rgba(42, 50, 58, ${cloudAlpha.toFixed(3)})`);
        g.addColorStop(1, "rgba(42, 50, 58, 0)");
        ctx.fillStyle = g;
        ctx.beginPath();
        ctx.ellipse(x, y, cl.rPx * 1.3, cl.rPx * 0.72, -0.25, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.restore();
    }

    // 2. Crisp wind ribbons blowing in the live compass wind direction
    ctx.save();
    ctx.lineCap = "round";
    for (const st of streaks) {
      const prog = (timeSec * st.speed * speedFactor + st.phase) % 1;
      const alpha = Math.sin(prog * Math.PI) * (isNight ? 0.14 : 0.26) * Math.min(1.3, speedFactor);
      const travel = 95 * speedFactor;
      const x0 = st.rx * viewportW + (prog - 0.5) * travel * bx;
      const y0 = st.ry * viewportH + (prog - 0.5) * travel * by;
      const l = st.len * Math.min(1.5, 0.7 + speedFactor * 0.45);
      const x1 = x0 + l * bx;
      const y1 = y0 + l * by;
      const mx = (x0 + x1) * 0.5 - by * 4;
      const my = (y0 + y1) * 0.5 + bx * 4;

      ctx.strokeStyle = `rgba(255, 252, 244, ${alpha.toFixed(3)})`;
      ctx.lineWidth = 1.25;
      ctx.beginPath();
      ctx.moveTo(x0, y0);
      ctx.quadraticCurveTo(mx, my, x1, y1);
      ctx.stroke();
    }
    ctx.restore();
  }

  function drawParagliders(ctx, timeSec, toScreen, scale, weather) {
    if (!ridgePoly) return;
    const minAlt = pgCfg.min_alt_m ?? 22;
    const maxAlt = pgCfg.max_alt_m ?? 48;
    // Stronger onshore SW wind lifts gliders higher along the Nollestrand dunes
    const windBoost = Math.max(0.7, Math.min(1.35, (weather?.windSpeedKmh || 20) / 22));
    const count = Math.min(GLIDER_STYLES.length, pgCfg.count || 5);
    const spriteS = Math.max(0.55, Math.min(2.2, scale * 2.1));

    for (let i = 0; i < count; i++) {
      const g = GLIDER_STYLES[i];
      const osc = Math.sin(timeSec * g.speed * 1.9 * windBoost + g.phase);
      const dOsc = Math.cos(timeSec * g.speed * 1.9 * windBoost + g.phase);
      const u = g.uMin + (osc * 0.5 + 0.5) * (g.uMax - g.uMin);

      const s = samplePolyline(ridgePoly, u * ridgePoly.totalM);
      const headingDir = dOsc >= 0 ? 1 : -1;

      // Lateral seaward/landward oscillation in canvas px
      const crossM = Math.sin(timeSec * g.speed * 3.8 + g.phase * 1.7) * 14 + g.lateralM;
      const nx = -s.uy, ny = s.ux;
      const gx = s.px + nx * (crossM / projector.mpp);
      const gy = s.py + ny * (crossM / projector.mpp);

      const altM = (minAlt + g.altF * (maxAlt - minAlt) + Math.sin(timeSec * 0.8 + g.phase) * 6) * windBoost;
      const bank = Math.sign(osc) * Math.pow(Math.abs(osc), 3) * 0.30;

      // 1. Cast shadow on beach/dunes along map sun vector
      const [sdx, sdy] = projector.shadowOffsetPx(altM);
      const [shX, shY] = toScreen(gx + sdx, gy + sdy);
      ctx.save();
      ctx.translate(shX, shY);
      ctx.rotate(-0.18 + bank * 0.4);
      ctx.scale(spriteS * g.scale, spriteS * g.scale * 0.48);
      ctx.fillStyle = "rgba(62, 46, 32, 0.24)";
      ctx.beginPath();
      ctx.ellipse(0, 0, 11, 5.5, 0, 0, Math.PI * 2);
      ctx.fill();
      ctx.restore();

      // 2. Paraglider wing + suspension lines + pilot elevated along isometric +Z
      const [airX, airY] = toScreen(gx, gy + altM * projector.upPxPerM);
      ctx.save();
      ctx.translate(airX, airY);
      ctx.rotate(bank - 0.08 * headingDir);
      ctx.scale(spriteS * g.scale, spriteS * g.scale);

      const pilotY = 12.5;
      ctx.strokeStyle = "rgba(74, 58, 42, 0.45)";
      ctx.lineWidth = 0.65;
      for (const lx of [-10, -5, 5, 10]) {
        ctx.beginPath();
        ctx.moveTo(lx, 1.5);
        ctx.lineTo(0, pilotY - 1.5);
        ctx.stroke();
      }

      ctx.fillStyle = "#3f3227";
      ctx.beginPath();
      ctx.ellipse(0, pilotY, 1.7, 2.3, headingDir * 0.15, 0, Math.PI * 2);
      ctx.fill();
      ctx.fillStyle = "#d9c2a3";
      ctx.beginPath();
      ctx.arc(headingDir * 0.4, pilotY - 2.2, 1.15, 0, Math.PI * 2);
      ctx.fill();

      const [cOuter, cMid, cCenter] = g.colors;
      ctx.save();
      ctx.beginPath();
      ctx.moveTo(-13.5, 3.0);
      ctx.quadraticCurveTo(0, -6.5, 13.5, 3.0);
      ctx.quadraticCurveTo(0, -1.6, -13.5, 3.0);
      ctx.closePath();
      ctx.fillStyle = cOuter;
      ctx.fill();
      ctx.clip();
      ctx.fillStyle = cMid;
      ctx.fillRect(-7.5, -8, 15, 14);
      ctx.fillStyle = cCenter;
      ctx.fillRect(-3.4, -8, 6.8, 14);
      const wg = ctx.createLinearGradient(-12, -6, 10, 4);
      wg.addColorStop(0, "rgba(255, 250, 236, 0.34)");
      wg.addColorStop(0.6, "rgba(255, 250, 236, 0)");
      wg.addColorStop(1, "rgba(55, 38, 24, 0.22)");
      ctx.fillStyle = wg;
      ctx.fillRect(-15, -8, 30, 14);
      ctx.restore();

      ctx.strokeStyle = "rgba(68, 50, 35, 0.8)";
      ctx.lineWidth = 0.85;
      ctx.beginPath();
      ctx.moveTo(-13.5, 3.0);
      ctx.quadraticCurveTo(0, -6.5, 13.5, 3.0);
      ctx.quadraticCurveTo(0, -1.6, -13.5, 3.0);
      ctx.closePath();
      ctx.stroke();

      ctx.restore();
    }
  }

  return {
    hasAerial: Boolean(ridgePoly),
    drawWind,
    drawParagliders,
  };
}
