// Live OV layer: clock-synced NS trains, Zeeland regional buses, Westerschelde Ferry,
// plus optional live GTFS-RT GPS overrides via a Cloudflare Worker URL.
import { preparePolyline, samplePolyline } from "./geo.js";

function dutchMinutesOfDay() {
  try {
    const parts = new Intl.DateTimeFormat("en-GB", {
      timeZone: "Europe/Amsterdam",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
      hour12: false,
    }).formatToParts(new Date());
    const h = Number(parts.find((p) => p.type === "hour")?.value || 0);
    const m = Number(parts.find((p) => p.type === "minute")?.value || 0);
    const s = Number(parts.find((p) => p.type === "second")?.value || 0);
    return h * 60 + m + s / 60;
  } catch {
    const d = new Date();
    return d.getHours() * 60 + d.getMinutes() + d.getSeconds() / 60;
  }
}

export function createOVSystem(network, projector, realtimeUrl = null) {
  const railPolys = (network.roads?.rail || [])
    .map((coords) => preparePolyline(coords, projector))
    .filter(Boolean);

  // Pick main rail corridor (longest line)
  const mainRail = railPolys[0] || null;
  const railLines = network.ov?.rail_lines || [];

  // Regional Zeeland bus routes (fall back to major car arteries if OSM relation absent)
  let busEntries = (network.ov?.bus_lines || [])
    .map((b) => ({
      ref: b.ref,
      headway: b.headway_min || 20,
      offset: b.offset_min || 0,
      speedMs: ((b.speed_kmh || 34) * 1000) / 3600,
      poly: preparePolyline((b.paths || [])[0], projector),
    }))
    .filter((b) => b.poly && b.poly.totalM > 350);

  if (!busEntries.length) {
    const fallbacks = (network.roads?.car_major || []).slice(0, 4);
    busEntries = fallbacks
      .map((coords, i) => ({
        ref: ["56", "57", "58", "52"][i] || String(50 + i),
        headway: 16,
        offset: i * 4,
        speedMs: 9.5,
        poly: preparePolyline(coords, projector),
      }))
      .filter((b) => b.poly);
  }

  const ferryCfg = network.aerial?.ferry;
  const ferryPoly = ferryCfg?.path ? preparePolyline(ferryCfg.path, projector) : null;

  // Optional live GTFS-RT vehicles from Cloudflare Worker proxy
  let liveVehicles = [];
  let rtTimer = null;
  if (realtimeUrl) {
    const poll = async () => {
      try {
        const r = await fetch(realtimeUrl);
        if (!r.ok) return;
        const d = await r.json();
        if (Array.isArray(d.vehicles)) liveVehicles = d.vehicles;
      } catch {
        // Keep schedule fallback smoothly
      }
    };
    poll();
    rtTimer = setInterval(poll, 15000);
  }

  // Smooth periodic round-trip with station dwell at ends
  function pingPongProgress(nowMin, headwayMin, offsetMin, speedMs, totalM) {
    const tripMin = Math.max(1.2, totalM / speedMs / 60);
    const dwellMin = 0.6;
    const cycleMin = Math.max(headwayMin / 3, 2 * (tripMin + dwellMin));
    const t = (((nowMin + offsetMin) % cycleMin) + cycleMin) % cycleMin;
    if (t < tripMin) return { frac: t / tripMin, dir: 1, moving: true };
    if (t < tripMin + dwellMin) return { frac: 1, dir: 1, moving: false };
    const t2 = t - tripMin - dwellMin;
    if (t2 < tripMin) return { frac: 1 - t2 / tripMin, dir: -1, moving: true };
    return { frac: 0, dir: -1, moving: false };
  }

  function drawNSTrain(ctx, poly, distM, dir, toScreen, scale, isNight, label) {
    // 4-car articulated yellow-and-blue NS Intercity train
    const cars = 4;
    const carLenM = 24;
    const gapM = 2.5;
    for (let c = 0; c < cars; c++) {
      const cd = distM - dir * c * (carLenM + gapM);
      if (cd < 0 || cd > poly.totalM) continue;
      const s = samplePolyline(poly, cd);
      const [sx, sy] = toScreen(s.px, s.py);
      const ang = dir > 0 ? s.angle : s.angle + Math.PI;
      const w = Math.max(7, (carLenM / projector.mpp) * scale * 0.65);
      const h = Math.max(3.2, 6.2 * scale);

      ctx.save();
      ctx.translate(sx, sy);
      ctx.rotate(ang);

      // Ground shadow
      ctx.fillStyle = "rgba(45, 34, 24, 0.30)";
      ctx.fillRect(-w * 0.5 + 1.8, -h * 0.5 + 2.0, w, h);

      // NS iconic golden yellow body + royal blue window stripe
      ctx.fillStyle = "#f2c324";
      ctx.strokeStyle = "#4b3926";
      ctx.lineWidth = Math.max(0.6, 0.85 * scale);
      ctx.beginPath();
      ctx.roundRect(-w * 0.5, -h * 0.5, w, h, Math.min(2.2, h * 0.35));
      ctx.fill();
      ctx.stroke();

      // Blue band + warm windows at night
      ctx.fillStyle = isNight ? "#ffe28a" : "#1f4e8c";
      ctx.fillRect(-w * 0.42, -h * 0.22, w * 0.84, h * 0.44);

      // Lead car headlight cone in Night mode
      if (c === 0 && isNight) {
        const lg = ctx.createRadialGradient(w * 0.55, 0, 0.5, w * 0.55, 0, w * 0.9);
        lg.addColorStop(0, "rgba(255, 244, 196, 0.72)");
        lg.addColorStop(1, "rgba(255, 244, 196, 0)");
        ctx.fillStyle = lg;
        ctx.beginPath();
        ctx.arc(w * 0.55, 0, w * 0.9, -0.5, 0.5);
        ctx.lineTo(w * 0.55, 0);
        ctx.fill();
      }
      ctx.restore();

      // Subtle route badge on lead car when zoomed in
      if (c === 0 && scale > 0.32 && label) {
        ctx.save();
        ctx.font = `600 ${Math.max(9, Math.min(11, 10 * scale))}px ui-sans-serif, system-ui, sans-serif`;
        ctx.fillStyle = "rgba(31, 78, 140, 0.92)";
        ctx.fillText(label, sx + 7, sy - 6);
        ctx.restore();
      }
    }
  }

  function drawBus(ctx, poly, distM, dir, toScreen, scale, isNight, ref) {
    const s = samplePolyline(poly, distM);
    const ang = dir > 0 ? s.angle : s.angle + Math.PI;
    // Slight right-hand lane offset (~1.8 m)
    const nx = -Math.sin(ang), ny = Math.cos(ang);
    const lanePx = (1.8 / projector.mpp);
    const [sx, sy] = toScreen(s.px + nx * lanePx, s.py + ny * lanePx);
    const w = Math.max(5.5, 13.5 * scale);
    const h = Math.max(2.8, 5.2 * scale);

    ctx.save();
    ctx.translate(sx, sy);
    ctx.rotate(ang);

    ctx.fillStyle = "rgba(45, 34, 24, 0.28)";
    ctx.fillRect(-w * 0.5 + 1.4, -h * 0.5 + 1.6, w, h);

    // Coastal Zeeland bus: cream roof + teal-green body
    ctx.fillStyle = "#fbf6ea";
    ctx.strokeStyle = "#3f3225";
    ctx.lineWidth = Math.max(0.6, 0.8 * scale);
    ctx.beginPath();
    ctx.roundRect(-w * 0.5, -h * 0.5, w, h, 1.4);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = "#2b7a78";
    ctx.fillRect(-w * 0.44, -h * 0.46, w * 0.88, h * 0.28);

    if (isNight) {
      ctx.fillStyle = "rgba(255, 236, 170, 0.85)";
      ctx.fillRect(w * 0.42, -h * 0.32, 2.2, h * 0.64);
    }
    ctx.restore();

    if (scale > 0.36 && ref) {
      ctx.save();
      ctx.font = `600 ${Math.max(9, Math.min(11, 10 * scale))}px ui-sans-serif, system-ui, sans-serif`;
      ctx.fillStyle = "rgba(43, 122, 120, 0.92)";
      ctx.fillText(`Bus ${ref}`, sx + 6, sy - 5);
      ctx.restore();
    }
  }

  function drawFerry(ctx, poly, distM, dir, toScreen, scale, isNight) {
    const s = samplePolyline(poly, distM);
    const ang = dir > 0 ? s.angle : s.angle + Math.PI;
    const [sx, sy] = toScreen(s.px, s.py);
    const w = Math.max(9, 24 * scale);
    const h = Math.max(4, 9 * scale);

    ctx.save();
    ctx.translate(sx, sy);
    ctx.rotate(ang);

    // Soft V-shaped water wake trailing behind stern
    ctx.strokeStyle = "rgba(255, 252, 244, 0.48)";
    ctx.lineWidth = Math.max(0.9, 1.4 * scale);
    ctx.beginPath();
    ctx.moveTo(-w * 0.5, -h * 0.2);
    ctx.lineTo(-w * 1.9, -h * 0.95);
    ctx.moveTo(-w * 0.5, h * 0.2);
    ctx.lineTo(-w * 1.9, h * 0.95);
    ctx.stroke();

    // Catamaran hull (white deck + blue Zeeland stripe)
    ctx.fillStyle = "#f7f3ea";
    ctx.strokeStyle = "#3a454d";
    ctx.lineWidth = Math.max(0.7, 0.9 * scale);
    ctx.beginPath();
    ctx.moveTo(w * 0.55, 0);
    ctx.lineTo(w * 0.2, -h * 0.48);
    ctx.lineTo(-w * 0.5, -h * 0.44);
    ctx.lineTo(-w * 0.5, h * 0.44);
    ctx.lineTo(w * 0.2, h * 0.48);
    ctx.closePath();
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = isNight ? "#ffe596" : "#2e6f8e";
    ctx.fillRect(-w * 0.25, -h * 0.25, w * 0.52, h * 0.5);
    ctx.restore();
  }

  function draw(ctx, timeSec, toScreen, scale, isNight) {
    const nowMin = dutchMinutesOfDay();
    // Advance smoothly at real clock speed (plus gentle visual motion so a visitor immediately sees OV moving)
    const clockMin = nowMin + (timeSec * 0.0) / 60;

    // 1. NS Trains along Vlissingen <-> Middelburg railway
    if (mainRail) {
      const trains = railLines.length ? railLines : [{ ref: "NS IC", headway_min: 18, offset_min: 2, speed_kmh: 78 }];
      for (let i = 0; i < trains.length; i++) {
        const tr = trains[i];
        const speedMs = ((tr.speed_kmh || 78) * 1000) / 3600;
        const p = pingPongProgress(clockMin, tr.headway_min || 20, (tr.offset_min || 0) + i * 7, speedMs, mainRail.totalM);
        drawNSTrain(ctx, mainRail, p.frac * mainRail.totalM, p.dir, toScreen, scale, isNight, tr.ref || "NS");
      }
    }

    // 2. Zeeland regional buses (2 buses per route in opposite directions)
    for (let i = 0; i < busEntries.length; i++) {
      const b = busEntries[i];
      for (const phaseShift of [0, b.headway * 0.5]) {
        const p = pingPongProgress(clockMin, b.headway, b.offset + phaseShift, b.speedMs, b.poly.totalM);
        drawBus(ctx, b.poly, p.frac * b.poly.totalM, p.dir, toScreen, scale, isNight, b.ref);
      }
    }

    // 3. Westerschelde Ferry (Vlissingen)
    if (ferryPoly) {
      const p = pingPongProgress(clockMin, ferryCfg.headway_min || 30, 5, 7.2, ferryPoly.totalM);
      drawFerry(ctx, ferryPoly, p.frac * ferryPoly.totalM, p.dir, toScreen, scale, isNight);
    }

    // 4. Optional live GTFS-RT vehicle beacons from Cloudflare Worker
    for (const v of liveVehicles) {
      if (typeof v.lon !== "number" || typeof v.lat !== "number") continue;
      const [px, py] = projector.toCanvasPx(v.lon, v.lat, 1.5);
      const [sx, sy] = toScreen(px, py);
      ctx.save();
      ctx.fillStyle = "#e05a33";
      ctx.strokeStyle = "#fffaf0";
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      ctx.arc(sx, sy, Math.max(3.2, 4.8 * scale), 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.restore();
    }
  }

  return {
    draw,
    summary() {
      const nTrains = mainRail ? Math.max(1, railLines.length) : 0;
      const nBuses = busEntries.length * 2;
      return `${nTrains} NS · ${nBuses} bussen${ferryPoly ? " · Ferry" : ""}`;
    },
    dispose() {
      if (rtTimer) clearInterval(rtTimer);
    },
  };
}
