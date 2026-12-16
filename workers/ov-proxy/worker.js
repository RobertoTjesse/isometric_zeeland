// Optional Cloudflare Worker CORS proxy for live Dutch GTFS-RT OV positions (gtfs.ovapi.nl).
// Deploy on Cloudflare Workers free tier (100k req/day), then pass its URL as `ovRealtimeUrl`
// in attachLiveLayer(map, META, { ovRealtimeUrl: "https://your-worker.workers.dev/walcheren" }).

const GTFS_RT_URL = "https://gtfs.ovapi.nl/gtfs-rt/vehiclePositions.pb";
// Walcheren bbox (Vlissingen + Middelburg)
const MIN_LON = 3.52, MAX_LON = 3.68, MIN_LAT = 51.41, MAX_LAT = 51.54;

export default {
  async fetch(request) {
    if (request.method === "OPTIONS") {
      return new Response(null, {
        headers: {
          "Access-Control-Allow-Origin": "*",
          "Access-Control-Allow-Methods": "GET, OPTIONS",
        },
      });
    }

    const upstream = await fetch(GTFS_RT_URL, {
      cf: { cacheTtl: 15, cacheEverything: true },
      headers: { "User-Agent": "isometric-zeeland-ov-proxy/1.0" },
    });
    if (!upstream.ok) {
      return new Response(JSON.stringify({ error: `upstream ${upstream.status}`, vehicles: [] }), {
        status: 502,
        headers: { "Content-Type": "application/json", "Access-Control-Allow-Origin": "*" },
      });
    }

    // Minimal protobuf wire scan for GTFS-RT VehiclePosition lat/lon pairs inside Walcheren
    const bytes = new Uint8Array(await upstream.arrayBuffer());
    const vehicles = extractWalcherenPositions(bytes);
    return new Response(
      JSON.stringify({ updated_at: new Date().toISOString(), count: vehicles.length, vehicles }),
      {
        headers: {
          "Content-Type": "application/json",
          "Cache-Control": "public, max-age=15",
          "Access-Control-Allow-Origin": "*",
        },
      },
    );
  },
};

function extractWalcherenPositions(buf) {
  // Lightweight scan for GTFS-RT Position message (field 1=float32 lat [0x0d], field 2=float32 lon [0x15])
  const dv = new DataView(buf.buffer, buf.byteOffset, buf.byteLength);
  const out = [];
  for (let i = 0; i < buf.length - 10; i++) {
    if (buf[i] === 0x0d && buf[i + 5] === 0x15) {
      const lat = dv.getFloat32(i + 1, true);
      const lon = dv.getFloat32(i + 6, true);
      if (lat >= MIN_LAT && lat <= MAX_LAT && lon >= MIN_LON && lon <= MAX_LON) {
        out.push({ lon: Number(lon.toFixed(5)), lat: Number(lat.toFixed(5)) });
        i += 9;
      }
    }
  }
  return out;
}
