// Shared live-animation overlay controller for Vlissingen & Middelburg painted maps.
import { createProjector } from "./geo.js";
import { createWeatherState } from "./weather.js";
import { createOVSystem } from "./ov.js";
import { createGroundAgents } from "./agents.js";
import { createAerialSystem } from "./aerial.js";

export async function attachLiveLayer(map, meta, options = {}) {
  const networkUrl = options.networkUrl || "../data/live/network.json";
  const ovRealtimeUrl = options.ovRealtimeUrl || null;
  if (!meta?.projection) {
    console.warn("[live] pyramid.json mist 'projection'; live-laag overgeslagen.");
    return null;
  }

  let network;
  try {
    const r = await fetch(networkUrl);
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    network = await r.json();
  } catch (err) {
    console.warn("[live] Kon live-netwerk niet laden:", networkUrl, err);
    return null;
  }

  const projector = createProjector(meta.projection, meta.max_zoom);
  const weather = createWeatherState(meta.projection.origin, projector);
  const ov = createOVSystem(network, projector, ovRealtimeUrl);
  const agents = createGroundAgents(network, projector);
  const aerial = createAerialSystem(network, projector);

  const canvas = document.createElement("canvas");
  canvas.style.cssText = "position:absolute;inset:0;width:100%;height:100%;pointer-events:none;z-index:450;";
  map.getContainer().appendChild(canvas);
  const ctx = canvas.getContext("2d");

  const toggles = {
    ov: true,
    tractors: true,
    aerial: aerial.hasAerial,
  };

  const hud = document.querySelector(".hud");
  let statusEl = null;
  if (hud) {
    const row = document.createElement("div");
    row.className = "controls";
    row.style.marginTop = "6px";
    const mkBtn = (key, label) => {
      const b = document.createElement("button");
      b.textContent = label;
      b.className = toggles[key] ? "on" : "";
      b.onclick = () => {
        toggles[key] = !toggles[key];
        b.classList.toggle("on", toggles[key]);
      };
      row.appendChild(b);
    };
    mkBtn("ov", "OV");
    mkBtn("tractors", "Trekkers");
    if (aerial.hasAerial) mkBtn("aerial", "Paragliders");
    hud.appendChild(row);

    statusEl = document.createElement("div");
    statusEl.style.cssText = "margin-top:6px;font-size:11px;color:var(--dim);font-variant-numeric:tabular-nums;";
    hud.appendChild(statusEl);
  }

  let dpr = Math.min(window.devicePixelRatio || 1, 2);
  function resize() {
    const rect = map.getContainer().getBoundingClientRect();
    dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = Math.max(1, Math.round(rect.width * dpr));
    const h = Math.max(1, Math.round(rect.height * dpr));
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
  }
  resize();
  map.on("resize", resize);

  const startMs = performance.now();
  let lastStatusMs = 0;

  function frame(now) {
    requestAnimationFrame(frame);
    if (document.hidden) return;
    resize();

    const wCss = canvas.width / dpr;
    const hCss = canvas.height / dpr;
    const tSec = (now - startMs) / 1000;
    const isNight = document.body.classList.contains("mood-night");

    const p0 = map.latLngToContainerPoint(projector.toLatLng(window.L, 0, 0));
    const p1 = map.latLngToContainerPoint(projector.toLatLng(window.L, 1000, 0));
    const scale = (p1.x - p0.x) / 1000;
    const ox = p0.x, oy = p0.y;
    const toScreen = (px, py) => [ox + px * scale, oy + py * scale];

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, wCss, hCss);

    if (toggles.tractors) {
      agents.drawTractors(ctx, tSec, toScreen, scale, isNight);
    }

    if (toggles.ov) {
      ov.draw(ctx, tSec, toScreen, scale, isNight);
    }

    if (toggles.aerial && aerial.hasAerial) {
      aerial.drawParagliders(ctx, tSec, toScreen, scale, weather);
    }

    if (statusEl && now - lastStatusMs > 1500) {
      lastStatusMs = now;
      statusEl.textContent = `OV: ${ov.summary()} · ${agents.counts.tractors} trekkers`;
    }
  }

  requestAnimationFrame(frame);
  return { weather, ov, agents, aerial, toggles };
}
