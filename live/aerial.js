// Vlissingen ridge-soaring paragliders along Nollestrand / Nollebos dunes.
import { preparePolyline, samplePolyline } from "./geo.js";

const GLIDER_STYLES = [
  { uMin: 0.04, uMax: 0.44, speed: 0.145, phase: 0.2, altF: 0.25, lateralM: -18, colors: ["#c9533b", "#f4ead5", "#d98841"], scale: 1.08 },
  { uMin: 0.20, uMax: 0.64, speed: 0.125, phase: 2.1, altF: 0.55, lateralM: 12,  colors: ["#2e6f8e", "#f7f1e3", "#e2a23b"], scale: 1.00 },
  { uMin: 0.36, uMax: 0.80, speed: 0.155, phase: 4.0, altF: 0.18, lateralM: -24, colors: ["#d89432", "#fff6e5", "#9f3d2f"], scale: 0.96 },
  { uMin: 0.52, uMax: 0.94, speed: 0.130, phase: 1.1, altF: 0.45, lateralM: 6,   colors: ["#b54434", "#e9c675", "#4c7a62"], scale: 1.02 },
  { uMin: 0.10, uMax: 0.56, speed: 0.110, phase: 5.1, altF: 0.82, lateralM: 22,  colors: ["#3c5f78", "#d46a47", "#f5ebd8"], scale: 0.92 },
];

export function createAerialSystem(network, projector) {
  const pgCfg = network.aerial?.paragliders;
  const ridgePoly = pgCfg?.enabled && pgCfg.ridge ? preparePolyline(pgCfg.ridge, projector) : null;

  function drawParagliders(ctx, timeSec, toScreen, scale, weather) {
    if (!ridgePoly) return;
    const minAlt = pgCfg.min_alt_m ?? 22;
    const maxAlt = pgCfg.max_alt_m ?? 48;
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

      const crossM = Math.sin(timeSec * g.speed * 3.8 + g.phase * 1.7) * 14 + g.lateralM;
      const nx = -s.uy, ny = s.ux;
      const gx = s.px + nx * (crossM / projector.mpp);
      const gy = s.py + ny * (crossM / projector.mpp);

      const altM = (minAlt + g.altF * (maxAlt - minAlt) + Math.sin(timeSec * 0.8 + g.phase) * 6) * windBoost;
      const bank = Math.sign(osc) * Math.pow(Math.abs(osc), 3) * 0.30;

      // Cast shadow on beach/dunes along map sun vector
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

      // Paraglider wing + suspension lines + pilot elevated along isometric +Z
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
    drawParagliders,
  };
}
