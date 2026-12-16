"""Multiband Laplacian stitching, WebP/Depth XYZ pyramids, and static painted.html v2 viewer."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFilter

from .presets import CITY_PRESETS


from .plate import apply_plate_alpha, plate_hull_pixels

# Het gestikte canvas kan honderden megapixels groot zijn (370 MP voor Vlissingen).
Image.MAX_IMAGE_PIXELS = None


def _make_tile_weights(
    width: int,
    height: int,
    overlap: int,
    *,
    has_left: bool,
    has_right: bool,
    has_top: bool,
    has_bottom: bool,
    high_band_px: int = 16,
) -> tuple[np.ndarray, np.ndarray]:
    """Build (w_low, w_high) 2D weight masks for 2-band multiband blending."""
    ov = max(2, min(overlap, width // 2, height // 2))
    low_ramp = 0.5 - 0.5 * np.cos(np.linspace(0.0, np.pi, ov, dtype=np.float32))

    hb = max(2, min(high_band_px, ov))
    mid = ov // 2
    h0 = max(0, mid - hb // 2)
    h1 = min(ov, h0 + hb)
    high_edge = np.zeros(ov, dtype=np.float32)
    high_edge[h0:h1] = 0.5 - 0.5 * np.cos(np.linspace(0.0, np.pi, h1 - h0, dtype=np.float32))
    high_edge[h1:] = 1.0

    def _axis_weights(length: int, ramp: np.ndarray, start: bool, end: bool) -> np.ndarray:
        w = np.ones(length, dtype=np.float32)
        if start:
            w[:ov] *= ramp
        if end:
            w[-ov:] *= ramp[::-1]
        return w

    wl = np.outer(
        _axis_weights(height, low_ramp, has_top, has_bottom),
        _axis_weights(width, low_ramp, has_left, has_right),
    )
    wh = np.outer(
        _axis_weights(height, high_edge, has_top, has_bottom),
        _axis_weights(width, high_edge, has_left, has_right),
    )
    return wl[..., None], wh[..., None]


def stitch_multiband(
    work_dir: Path,
    manifest: dict[str, Any],
    *,
    use_painted: bool = True,
    high_band_px: int = 16,
) -> Image.Image:
    """Stitch all tiles into a seamless full-resolution canvas using 2-band multiband blending."""
    cw = int(manifest["canvas_width"])
    ch = int(manifest["canvas_height"])
    overlap = int(manifest["overlap"])
    n_rows = int(manifest["rows"])
    n_cols = int(manifest["cols"])

    sum_low = np.zeros((ch, cw, 3), dtype=np.float32)
    sum_w_low = np.zeros((ch, cw, 1), dtype=np.float32)
    sum_high = np.zeros((ch, cw, 3), dtype=np.float32)
    sum_w_high = np.zeros((ch, cw, 1), dtype=np.float32)

    blur_radius = max(4.0, overlap / 6.0)
    painted_dir = work_dir / "painted"
    present = {(t["row"], t["col"]) for t in manifest["tiles"]}

    used_painted = 0
    used_raw = 0
    for t in manifest["tiles"]:
        r, c = t["row"], t["col"]
        x, y = t["x_px"], t["y_px"]
        tw, th = t["width"], t["height"]

        painted_path = painted_dir / f"r{r:03d}_c{c:03d}.png"
        if use_painted and painted_path.exists():
            im = Image.open(painted_path).convert("RGB")
            used_painted += 1
        else:
            im = Image.open(work_dir / t["raw_file"]).convert("RGB")
            used_raw += 1

        if im.size != (tw, th):
            im = im.resize((tw, th), Image.Resampling.LANCZOS)

        arr = np.asarray(im, dtype=np.float32)
        low_im = im.filter(ImageFilter.GaussianBlur(radius=blur_radius))
        low = np.asarray(low_im, dtype=np.float32)
        high = arr - low

        w_low, w_high = _make_tile_weights(
            tw,
            th,
            overlap,
            has_left=(r, c - 1) in present,
            has_right=(r, c + 1) in present,
            has_top=(r - 1, c) in present,
            has_bottom=(r + 1, c) in present,
            high_band_px=high_band_px,
        )

        sum_low[y : y + th, x : x + tw] += low * w_low
        sum_w_low[y : y + th, x : x + tw] += w_low
        sum_high[y : y + th, x : x + tw] += high * w_high
        sum_w_high[y : y + th, x : x + tw] += w_high

    valid_low = np.maximum(sum_w_low, 1e-6)
    valid_high = np.maximum(sum_w_high, 1e-6)
    out = (sum_low / valid_low) + (sum_high / valid_high)
    print(
        f"[stitch] Stitched {cw}x{ch} px ({n_rows}x{n_cols} grid; "
        f"painted={used_painted}, raw_fallback={used_raw}, blur_r={blur_radius:.1f}px)"
    )
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), mode="RGB")


def stitch_depth(work_dir: Path, manifest: dict[str, Any]) -> Image.Image | None:
    """Stitch 16-bit depth tiles using crisp central seams (no blur across building edges)."""
    has_any = any(
        t.get("depth_file") and (work_dir / t["depth_file"]).exists()
        for t in manifest["tiles"]
    )
    if not has_any:
        return None

    cw = int(manifest["canvas_width"])
    ch = int(manifest["canvas_height"])
    ov = int(manifest["overlap"])
    half = ov // 2

    canvas = np.full((ch, cw), 65535, dtype=np.uint16)
    present = {(t["row"], t["col"]) for t in manifest["tiles"]}

    for t in manifest["tiles"]:
        d_rel = t.get("depth_file")
        if not d_rel or not (work_dir / d_rel).exists():
            continue
        r, c = t["row"], t["col"]
        x, y = t["x_px"], t["y_px"]
        tw, th = t["width"], t["height"]

        arr = np.asarray(Image.open(work_dir / d_rel), dtype=np.uint16)
        if arr.ndim == 3:
            arr = arr[..., 0]
        if arr.shape != (th, tw):
            arr = np.asarray(Image.fromarray(arr).resize((tw, th), Image.Resampling.NEAREST), dtype=np.uint16)

        # Crop inner ownership box so overlapping depth values stay sharp
        x0 = half if (r, c - 1) in present else 0
        x1 = tw - half if (r, c + 1) in present else tw
        y0 = half if (r - 1, c) in present else 0
        y1 = th - half if (r + 1, c) in present else th
        canvas[y + y0 : y + y1, x + x0 : x + x1] = arr[y0:y1, x0:x1]

    print(f"[stitch] Stitched 16-bit depth map {cw}x{ch} px")
    return Image.fromarray(canvas)


def build_webp_pyramid(
    image: Image.Image,
    tiles_dir: Path,
    *,
    tile_px: int = 512,
    quality: int = 86,
    bg_rgb: tuple[int, int, int] = (239, 230, 211),
) -> dict[str, Any]:
    """Slice a stitched image into a standard XYZ WebP tile pyramid (`{z}/{x}/{y}.webp`)."""
    tiles_dir.mkdir(parents=True, exist_ok=True)
    w, h = image.size
    max_dim = max(w, h)
    max_zoom = max(0, math.ceil(math.log2(max(1.0, max_dim / tile_px))))

    total_tiles = 0
    for z in range(max_zoom, -1, -1):
        scale = 2 ** (max_zoom - z)
        zw = max(1, math.ceil(w / scale))
        zh = max(1, math.ceil(h / scale))
        level_img = image if z == max_zoom else image.resize((zw, zh), Image.Resampling.LANCZOS)

        nx = math.ceil(zw / tile_px)
        ny = math.ceil(zh / tile_px)
        for tx in range(nx):
            x_dir = tiles_dir / str(z) / str(tx)
            x_dir.mkdir(parents=True, exist_ok=True)
            for ty in range(ny):
                x0, y0 = tx * tile_px, ty * tile_px
                x1, y1 = min(zw, x0 + tile_px), min(zh, y0 + tile_px)
                crop = level_img.crop((x0, y0, x1, y1))
                if crop.size != (tile_px, tile_px):
                    if image.mode == "RGBA":
                        padded = Image.new("RGBA", (tile_px, tile_px), (0, 0, 0, 0))
                    else:
                        padded = Image.new(image.mode, (tile_px, tile_px), bg_rgb)
                    padded.paste(crop, (0, 0))
                    crop = padded
                crop.save(x_dir / f"{ty}.webp", format="WEBP", quality=quality, method=4)
                total_tiles += 1

    meta = {
        "width": w,
        "height": h,
        "tile_px": tile_px,
        "max_zoom": max_zoom,
        "format": "webp",
        "total_tiles": total_tiles,
    }
    print(f"[pyramid] Generated {total_tiles} WebP tiles across z=0..{max_zoom} in {tiles_dir}")
    return meta


def build_depth_pyramid(
    depth_image: Image.Image,
    tiles_dir: Path,
    *,
    tile_px: int = 512,
) -> dict[str, Any]:
    """Slice a 16-bit stitched depth map into a lossless PNG pyramid (`{z}/{x}/{y}.png`)."""
    tiles_dir.mkdir(parents=True, exist_ok=True)
    w, h = depth_image.size
    max_dim = max(w, h)
    max_zoom = max(0, math.ceil(math.log2(max(1.0, max_dim / tile_px))))

    total_tiles = 0
    for z in range(max_zoom, -1, -1):
        scale = 2 ** (max_zoom - z)
        zw = max(1, math.ceil(w / scale))
        zh = max(1, math.ceil(h / scale))
        level_img = depth_image if z == max_zoom else depth_image.resize((zw, zh), Image.Resampling.NEAREST)

        nx = math.ceil(zw / tile_px)
        ny = math.ceil(zh / tile_px)
        for tx in range(nx):
            x_dir = tiles_dir / str(z) / str(tx)
            x_dir.mkdir(parents=True, exist_ok=True)
            for ty in range(ny):
                x0, y0 = tx * tile_px, ty * tile_px
                x1, y1 = min(zw, x0 + tile_px), min(zh, y0 + tile_px)
                crop = level_img.crop((x0, y0, x1, y1))
                if crop.size != (tile_px, tile_px):
                    padded = Image.new("I;16", (tile_px, tile_px), 65535)
                    padded.paste(crop, (0, 0))
                    crop = padded
                crop.save(x_dir / f"{ty}.png", format="PNG")
                total_tiles += 1

    print(f"[pyramid] Generated {total_tiles} 16-bit depth PNG tiles across z=0..{max_zoom} in {tiles_dir}")
    return {"width": w, "height": h, "tile_px": tile_px, "max_zoom": max_zoom, "format": "png16", "total_tiles": total_tiles}


_VIEWER_HTML = r"""<!doctype html>
<html lang="__LANG__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<title>__TITLE__</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css">
<style>
  :root { --ink:#3b2f25; --dim:#7a6a58; --paper:rgba(255,251,243,.92); --line:rgba(80,60,40,.18); --accent:#b45f3c; }
  html, body, #map { margin:0; width:100%; height:100%; background:#efe6d3; font:14px/1.4 ui-sans-serif,-apple-system,"Segoe UI",Inter,sans-serif; color:var(--ink); }
  .leaflet-container { background:#efe6d3; }
  body.mood-golden #map .leaflet-tile-pane { filter: sepia(0.16) saturate(1.14) brightness(0.98) hue-rotate(-6deg); }
  body.mood-night #map .leaflet-tile-pane { filter: brightness(0.46) contrast(1.14) saturate(0.88) hue-rotate(192deg); }
  body.mood-night, body.mood-night .leaflet-container { background:#18202c; }
  .hud {
    position:fixed; top:12px; left:12px; z-index:1000;
    background:var(--paper); border:1px solid var(--line); border-radius:14px;
    padding:10px 14px; box-shadow:0 6px 24px rgba(70,45,20,.14);
    backdrop-filter:blur(6px); max-width:min(410px, calc(100vw - 24px));
  }
  .hud h1 { margin:0 0 4px; font-size:15.5px; font-weight:680; }
  .hud p { margin:0 0 8px; font-size:11.5px; color:var(--dim); }
  .controls { display:flex; align-items:center; gap:6px; flex-wrap:wrap; font-size:12px; }
  .controls input[type=range] { accent-color:var(--accent); width:110px; }
  .controls button, .controls a.nav {
    font:inherit; font-size:12px; padding:4px 10px; border-radius:999px; text-decoration:none;
    border:1px solid var(--line); background:rgba(255,255,255,.75); color:var(--ink); cursor:pointer;
  }
  .controls button:hover, .controls a.nav:hover { background:#fff; }
  .controls button.on { background:rgba(180,95,60,.16); border-color:rgba(180,95,60,.45); color:#7c3a20; }
  .credits {
    position:fixed; right:10px; bottom:10px; z-index:1000;
    background:var(--paper); border:1px solid var(--line); border-radius:8px;
    padding:4px 9px; font-size:10px; color:var(--dim);
  }
</style>
</head>
<body>
<div id="map"></div>
<div class="hud">
  <h1>__TITLE__</h1>
  <p>__SUBTITLE__</p>
  <div class="controls">
    <a class="nav" href="../../index.html">← Overzicht</a>
    <a class="nav" href="../index.html">3D-kaart</a>
    <button id="btnFit">Passend</button>
    <button id="mDay" class="on">Dag</button>
    <button id="mGolden">Gouden uur</button>
    <button id="mNight">Nacht</button>
    __COMPARE_CTRL__
  </div>
</div>
<div class="credits">Statische WebP-piramide · AI-geschilderd (Nano Banana 3) · 3DBAG (CC BY 4.0) · PDOK BGT (CC0)</div>
<script src="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
const META = __META_JSON__;
const sw = L.CRS.Simple.pointToLatLng(L.point(0, META.height), META.max_zoom);
const ne = L.CRS.Simple.pointToLatLng(L.point(META.width, 0), META.max_zoom);
const bounds = L.latLngBounds(sw, ne);

const map = L.map("map", {
  crs: L.CRS.Simple,
  minZoom: 0,
  maxZoom: META.max_zoom + 1,
  zoomSnap: 0.25,
  zoomControl: false,
  attributionControl: false,
  maxBounds: bounds.pad(0.15),
});
L.control.zoom({ position: "bottomleft" }).addTo(map);

if (META.has_raw_pyramid) {
  L.tileLayer("tiles_raw/{z}/{x}/{y}.webp", {
    tileSize: META.tile_px, minZoom: 0, maxNativeZoom: META.max_zoom,
    maxZoom: META.max_zoom + 1, bounds: bounds, noWrap: true,
  }).addTo(map);
}

const paintedLayer = L.tileLayer("tiles_painted/{z}/{x}/{y}.webp", {
  tileSize: META.tile_px, minZoom: 0, maxNativeZoom: META.max_zoom,
  maxZoom: META.max_zoom + 1, bounds: bounds, noWrap: true,
}).addTo(map);

// Restore view from URL hash (#z/lat/lng) if present
function restoreHash() {
  const m = location.hash.match(/^#([0-9.]+)\/(-?[0-9.]+)\/(-?[0-9.]+)/);
  if (m) { map.setView([parseFloat(m[2]), parseFloat(m[3])], parseFloat(m[1])); return true; }
  return false;
}
if (!restoreHash()) map.fitBounds(bounds);

map.on("moveend zoomend", () => {
  const c = map.getCenter();
  history.replaceState(null, "", `#${map.getZoom().toFixed(2)}/${c.lat.toFixed(2)}/${c.lng.toFixed(2)}`);
});

document.getElementById("btnFit").onclick = () => map.fitBounds(bounds);

const moodBtns = { day: document.getElementById("mDay"), golden: document.getElementById("mGolden"), night: document.getElementById("mNight") };
function setMood(mood) {
  document.body.classList.remove("mood-golden", "mood-night");
  if (mood !== "day") document.body.classList.add(`mood-${mood}`);
  for (const [k, btn] of Object.entries(moodBtns)) btn.classList.toggle("on", k === mood);
}
moodBtns.day.onclick = () => setMood("day");
moodBtns.golden.onclick = () => setMood("golden");
moodBtns.night.onclick = () => setMood("night");

const slider = document.getElementById("opacitySlider");
if (slider) {
  slider.addEventListener("input", () => paintedLayer.setOpacity(parseFloat(slider.value)));
}
window.__paintedMap = map;
window.__paintedMeta = META;
</script>
<script type="module">
import { attachLiveLayer } from "../../live/live-layer.js";
attachLiveLayer(window.__paintedMap, window.__paintedMeta, { networkUrl: "../data/live/network.json" }).catch(() => {});
</script>
</body>
</html>
"""


def write_static_viewer(
    out_dir: Path,
    pyramid_meta: dict[str, Any],
    *,
    city: str = "middelburg",
    has_raw_pyramid: bool = False,
    has_depth_pyramid: bool = False,
    projection: dict[str, Any] | None = None,
) -> Path:
    """Write a zero-API-key static Leaflet CRS.Simple viewer (`painted.html`)."""
    preset = CITY_PRESETS.get(city)
    title = preset.title if preset else f"{city} · isometric illustrated map"
    lang = preset.language if preset else "en"
    subtitle = {
        "es": "Arrastra para explorar · rueda o pellizco para zoom · URL guarda la vista",
        "nl": "Sleep om te verkennen · scroll of knijp om in te zoomen · URL bewaart de uitsnede",
    }.get(lang, "Drag to pan · scroll or pinch to zoom · URL remembers view")

    compare_ctrl = (
        '<label style="display:flex;align-items:center;gap:5px;">'
        '<span>3D</span><input id="opacitySlider" type="range" min="0" max="1" step="0.02" value="1"><span>Geschilderd</span>'
        "</label>"
        if has_raw_pyramid
        else ""
    )

    meta_payload = {
        **pyramid_meta,
        "has_raw_pyramid": has_raw_pyramid,
        "has_depth_pyramid": has_depth_pyramid,
    }
    if projection is not None:
        meta_payload["projection"] = projection
    html = (
        _VIEWER_HTML.replace("__LANG__", lang)
        .replace("__TITLE__", title)
        .replace("__SUBTITLE__", subtitle)
        .replace("__COMPARE_CTRL__", compare_ctrl)
        .replace("__META_JSON__", json.dumps(meta_payload))
    )

    viewer_path = out_dir / "painted.html"
    viewer_path.write_text(html, encoding="utf-8")
    (out_dir / "pyramid.json").write_text(json.dumps(meta_payload, indent=2), encoding="utf-8")
    print(f"[viewer] Static viewer written to {viewer_path}")
    return viewer_path


def stitch_and_publish(
    work_dir: Path,
    *,
    publish_dir: Path | None = None,
    tile_px: int = 512,
    webp_quality: int = 86,
    include_raw_layer: bool = True,
    include_depth_layer: bool = True,
    pyramid_only: bool = False,
    trim_to_plate: bool = True,
) -> dict[str, Any]:
    """Stitch painted (+ raw + depth) tiles, build pyramids, and generate `painted.html`.

    Met trim_to_plate=True wordt alles buiten het grondplaat-silhouet transparant gemaakt
    (geen losse geschilderde tegelblokken of bleke rechthoeken buiten de kaart).
    """
    work_dir = work_dir.resolve()
    manifest = json.loads((work_dir / "manifest.json").read_text(encoding="utf-8"))
    city = manifest.get("city", "middelburg")

    out_site = (publish_dir or (work_dir / "site")).resolve()
    out_site.mkdir(parents=True, exist_ok=True)

    stitched_painted_path = work_dir / "stitched_painted.png"
    stitched_raw_path = work_dir / "stitched_raw.png"
    stitched_depth_path = work_dir / "stitched_depth.png"

    hull = None
    if trim_to_plate:
        try:
            hull = plate_hull_pixels(manifest)
            print(f"[trim] grondplaat-silhouet: {len(hull)} punten in canvas-pixels")
        except Exception as exc:  # noqa: BLE001
            print(f"[trim] overgeslagen ({exc})")

    if pyramid_only and stitched_painted_path.exists():
        painted_img = Image.open(stitched_painted_path)
        if painted_img.mode not in ("RGB", "RGBA"):
            painted_img = painted_img.convert("RGB")
    else:
        painted_img = stitch_multiband(work_dir, manifest, use_painted=True)
        if hull:
            painted_img = apply_plate_alpha(painted_img, hull)
        painted_img.save(stitched_painted_path)
        print(f"[stitch] Saved master painted canvas: {stitched_painted_path}")

    pyramid_meta = build_webp_pyramid(
        painted_img,
        out_site / "tiles_painted",
        tile_px=tile_px,
        quality=webp_quality,
    )

    has_raw = False
    if include_raw_layer:
        if pyramid_only and stitched_raw_path.exists():
            raw_img = Image.open(stitched_raw_path)
            if raw_img.mode not in ("RGB", "RGBA"):
                raw_img = raw_img.convert("RGB")
        else:
            raw_img = stitch_multiband(work_dir, manifest, use_painted=False)
            if hull:
                raw_img = apply_plate_alpha(raw_img, hull)
            raw_img.save(stitched_raw_path)
        build_webp_pyramid(raw_img, out_site / "tiles_raw", tile_px=tile_px, quality=webp_quality)
        has_raw = True

    has_depth = False
    if include_depth_layer:
        depth_img = (
            Image.open(stitched_depth_path)
            if (pyramid_only and stitched_depth_path.exists())
            else stitch_depth(work_dir, manifest)
        )
        if depth_img is not None:
            if not (pyramid_only and stitched_depth_path.exists()):
                depth_img.save(stitched_depth_path)
            build_depth_pyramid(depth_img, out_site / "tiles_depth", tile_px=tile_px)
            has_depth = True

    projection = None
    if manifest.get("tiles") and manifest.get("repo_dir"):
        try:
            meta_city = json.loads((Path(manifest["repo_dir"]) / "data/iso/meta.json").read_text(encoding="utf-8"))
            t0 = manifest["tiles"][0]
            mpp = float(manifest["mpp"])
            projection = {
                "origin": meta_city["center"],
                "azimuth_deg": float(manifest.get("azimuth_deg", -45.0)),
                "mpp": mpp,
                "a_px": round(t0["x_px"] + t0["width"] / 2.0 - t0["cam_u"] / mpp, 4),
                "b_px": round(t0["y_px"] + t0["height"] / 2.0 + t0["cam_v"] / mpp, 4),
            }
        except Exception:  # noqa: BLE001
            projection = None

    viewer_path = write_static_viewer(
        out_site,
        pyramid_meta,
        city=city,
        has_raw_pyramid=has_raw,
        has_depth_pyramid=has_depth,
        projection=projection,
    )
    return {
        "stitched_painted": str(stitched_painted_path),
        "site_dir": str(out_site),
        "viewer": str(viewer_path),
        "pyramid": pyramid_meta,
        "has_depth_pyramid": has_depth,
    }
