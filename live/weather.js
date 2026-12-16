// Live wind & weather fetcher for Walcheren (Open-Meteo / KNMI HARMONIE, CORS-enabled, no key).
const DIRS_NL = ["N", "NNO", "NO", "ONO", "O", "OZO", "ZO", "ZZO", "Z", "ZZW", "ZW", "WZW", "W", "WNW", "NW", "NNW"];

export function degToCompassNL(deg) {
  const idx = Math.round((((deg % 360) + 360) % 360) / 22.5) % 16;
  return DIRS_NL[idx];
}

export function createWeatherState(centerLonLat, projector) {
  const state = {
    windSpeedKmh: 22,
    windFromDeg: 235, // realistic Zeeland SW sea breeze fallback
    cloudCover: 35,
    rainMm: 0,
    live: false,
    updatedAt: null,
    // Blowing-TO vector in canvas px (windFromDeg + 180)
    blowVec: projector.compassToCanvasVec(55),
    label() {
      const dir = degToCompassNL(state.windFromDeg);
      const kmh = Math.round(state.windSpeedKmh);
      return `${dir} ${kmh} km/u${state.live ? "" : " (simul.)"}`;
    },
  };

  async function refresh() {
    const [lon, lat] = centerLonLat;
    const url =
      `https://api.open-meteo.com/v1/forecast?latitude=${lat.toFixed(4)}&longitude=${lon.toFixed(4)}` +
      `&current=wind_speed_10m,wind_direction_10m,cloud_cover,rain&timezone=Europe%2FAmsterdam`;
    try {
      const r = await fetch(url);
      if (!r.ok) return;
      const d = await r.json();
      const cur = d.current;
      if (!cur) return;
      if (typeof cur.wind_speed_10m === "number") state.windSpeedKmh = cur.wind_speed_10m;
      if (typeof cur.wind_direction_10m === "number") {
        state.windFromDeg = cur.wind_direction_10m;
        state.blowVec = projector.compassToCanvasVec((state.windFromDeg + 180) % 360);
      }
      if (typeof cur.cloud_cover === "number") state.cloudCover = cur.cloud_cover;
      if (typeof cur.rain === "number") state.rainMm = cur.rain;
      state.live = true;
      state.updatedAt = new Date();
    } catch {
      // Offline / blocked: keep realistic Zeeland SW fallback
    }
  }

  refresh();
  const timer = setInterval(refresh, 10 * 60 * 1000);
  state.dispose = () => clearInterval(timer);
  return state;
}
