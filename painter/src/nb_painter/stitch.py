"""Multiband Laplacian tile stitching, WebP XYZ tile pyramid, and static painted.html viewer."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFilter

from .presets import CITY_PRESETS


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
    """Build (w_low, w_high) 2D weight masks for 2-band multiband blending.

    - w_low ramps smoothly (cosine) across the full overlap width so subtle color or
      exposure variations disappear seamlessly.
    - w_high transitions sharply across `high_band_px` at the center of the overlap so
      high-frequency ink lines, roofs, and windows never ghost or double-expose.
    """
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
                x0 = tx * tile_px
                y0 = ty * tile_px
                x1 = min(zw, x0 + tile_px)
                y1 = min(zh, y0 + tile_px)
                crop = level_img.crop((x0, y0, x1, y1))
                if crop.size != (tile_px, tile_px):
                    padded = Image.new("RGB", (tile_px, tile_px), bg_rgb)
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
  .hud {
    position:fixed; top:12px; left:12px; z-index:1000;
    background:var(--paper); border:1px solid var(--line); border-radius:14px;
    padding:10px 14px; box-shadow:0 6px 24px rgba(70,45,20,.14);
    backdrop-filter:blur(6px); max-width:min(360px, calc(100vw - 24px));
  }
  .hud h1 { margin:0 0 4px; font-size:15.5px; font-weight:680; }
  .hud p { margin:0 0 8px; font-size:11.5px; color:var(--dim); }
  .controls { display:flex; align-items:center; gap:8px; flex-wrap:wrap; font-size:12px; }
  .controls input[type=range] { accent-color:var(--accent); width:130px; }
  .controls button {
    font:inherit; font-size:12px; padding:4px 10px; border-radius:999px;
    border:1px solid var(--line); background:rgba(255,255,255,.75); color:var(--ink); cursor:pointer;
  }
  .controls button:hover { background:#fff; }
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
    <button id="btnFit">Reset view</button>
    __COMPARE_CTRL__
  </div>
</div>
<div class="credits">Static WebP pyramid · AI-painted with Gemini Nano Banana 3 · Open geodata</div>
<script src="https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js"></script>
<script>
const META = __META_JSON__;
const scale = Math.pow(2, META.max_zoom);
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

let rawLayer = null;
if (META.has_raw_pyramid) {
  rawLayer = L.tileLayer("tiles_raw/{z}/{x}/{y}.webp", {
    tileSize: META.tile_px,
    minZoom: 0,
    maxNativeZoom: META.max_zoom,
    maxZoom: META.max_zoom + 1,
    bounds: bounds,
    noWrap: true,
  }).addTo(map);
}

const paintedLayer = L.tileLayer("tiles_painted/{z}/{x}/{y}.webp", {
  tileSize: META.tile_px,
  minZoom: 0,
  maxNativeZoom: META.max_zoom,
  maxZoom: META.max_zoom + 1,
  bounds: bounds,
  noWrap: true,
}).addTo(map);

map.fitBounds(bounds);
document.getElementById("btnFit").onclick = () => map.fitBounds(bounds);

const slider = document.getElementById("opacitySlider");
if (slider) {
  slider.addEventListener("input", () => {
    paintedLayer.setOpacity(parseFloat(slider.value));
  });
}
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
) -> Path:
    """Write a zero-API-key static Leaflet CRS.Simple viewer (`painted.html`)."""
    preset = CITY_PRESETS.get(city)
    title = preset.title if preset else f"{city} · isometric illustrated map"
    lang = preset.language if preset else "en"
    subtitle = {
        "es": "Arrastra para explorar · rueda o pellizco para zoom",
        "nl": "Sleep om te verkennen · scroll of knijp om in te zoomen",
    }.get(lang, "Drag to pan · scroll or pinch to zoom")

    compare_ctrl = (
        '<label style="display:flex;align-items:center;gap:5px;">'
        '<span>3D</span><input id="opacitySlider" type="range" min="0" max="1" step="0.02" value="1"><span>Painted</span>'
        "</label>"
        if has_raw_pyramid
        else ""
    )

    meta_payload = {**pyramid_meta, "has_raw_pyramid": has_raw_pyramid}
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
    pyramid_only: bool = False,
) -> dict[str, Any]:
    """Stitch painted tiles, build WebP tile pyramid, and generate `painted.html`."""
    work_dir = work_dir.resolve()
    manifest = json.loads((work_dir / "manifest.json").read_text(encoding="utf-8"))
    city = manifest.get("city", "middelburg")

    out_site = (publish_dir or (work_dir / "site")).resolve()
    out_site.mkdir(parents=True, exist_ok=True)

    stitched_painted_path = work_dir / "stitched_painted.png"
    stitched_raw_path = work_dir / "stitched_raw.png"

    if pyramid_only and stitched_painted_path.exists():
        painted_img = Image.open(stitched_painted_path).convert("RGB")
    else:
        painted_img = stitch_multiband(work_dir, manifest, use_painted=True)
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
            raw_img = Image.open(stitched_raw_path).convert("RGB")
        else:
            raw_img = stitch_multiband(work_dir, manifest, use_painted=False)
            raw_img.save(stitched_raw_path)
        build_webp_pyramid(
            raw_img,
            out_site / "tiles_raw",
            tile_px=tile_px,
            quality=webp_quality,
        )
        has_raw = True

    viewer_path = write_static_viewer(
        out_site,
        pyramid_meta,
        city=city,
        has_raw_pyramid=has_raw,
    )
    return {
        "stitched_painted": str(stitched_painted_path),
        "site_dir": str(out_site),
        "viewer": str(viewer_path),
        "pyramid": pyramid_meta,
    }
