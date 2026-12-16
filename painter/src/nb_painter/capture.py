"""Deterministic orthographic WebGL tile capture for isometric Three.js maps.

Serves a static isometric viewer directory (e.g. vlissingen/ or middelburg/) on an
ephemeral localhost port, opens it in Playwright Chromium, locks camera/shadow
parameters so adjacent tiles match pixel-for-pixel, and exports overlapping
square tiles plus a tile manifest and visual grid preview.
"""

from __future__ import annotations

import base64
import functools
import http.server
import io
import json
import math
import socketserver
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from .presets import CITY_PRESETS


@dataclass
class TileRecord:
    row: int
    col: int
    x_px: int
    y_px: int
    width: int
    height: int
    raw_file: str
    kind: str  # "paint" | "water" | "empty"
    detail_score: float
    content_ratio: float
    cam_u: float
    cam_v: float


def _hex_to_rgb(hex_color: str) -> np.ndarray:
    h = hex_color.lstrip("#")
    return np.array([int(h[i : i + 2], 16) for i in (0, 2, 4)], dtype=np.float32)


def classify_tile(
    img: Image.Image,
    *,
    paper_hex: str = "#efe6d3",
    sea_hex: str = "#6fa8b8",
    color_tol: float = 26.0,
    min_content_ratio: float = 0.008,
) -> tuple[str, float, float]:
    """Classify a captured tile as 'paint', 'water', or 'empty' and score its detail.

    Downsamples to 256x256 for speed. Returns (kind, detail_score, content_ratio).
    """
    small = np.asarray(img.convert("RGB").resize((256, 256), Image.Resampling.BILINEAR), dtype=np.float32)
    paper = _hex_to_rgb(paper_hex)
    sea = _hex_to_rgb(sea_hex)

    d_paper = np.linalg.norm(small - paper, axis=-1)
    d_sea = np.linalg.norm(small - sea, axis=-1)

    is_paper = d_paper < color_tol
    is_sea = d_sea < (color_tol * 1.45)
    is_content = ~(is_paper | is_sea)

    paper_ratio = float(np.mean(is_paper))
    content_ratio = float(np.mean(is_content))

    # Edge energy (Sobel-like finite differences on luminance) as a density proxy
    gray = 0.299 * small[..., 0] + 0.587 * small[..., 1] + 0.114 * small[..., 2]
    gx = np.abs(np.diff(gray, axis=1))
    gy = np.abs(np.diff(gray, axis=0))
    detail_score = float(np.mean(gx) + np.mean(gy))

    if paper_ratio > 0.992:
        return "empty", round(detail_score, 4), round(content_ratio, 5)
    if content_ratio < min_content_ratio and detail_score < 2.5:
        return "water", round(detail_score, 4), round(content_ratio, 5)
    return "paint", round(detail_score, 4), round(content_ratio, 5)


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return


class _LocalStaticServer:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        handler = functools.partial(_QuietHandler, directory=str(directory))
        self._httpd = socketserver.TCPServer(("127.0.0.1", 0), handler)
        self.port = self._httpd.server_address[1]
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def __enter__(self) -> str:
        self._thread.start()
        return f"http://127.0.0.1:{self.port}"

    def __exit__(self, *_: Any) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


_SETUP_HARNESS_JS = r"""
({ tileSize, overlap, mpp, azimuthDeg, borders, shadows, trees }) => {
  const iso = window.__iso;
  if (!iso || !iso.ready) throw new Error("window.__iso is not ready");

  // Hide UI overlays so only the WebGL canvas is rendered
  for (const id of ["hud", "vineta", "brujula", "creditos", "carga"]) {
    const el = document.getElementById(id);
    if (el) el.style.display = "none";
  }

  // Toggle layers if buttons exist
  const setToggle = (id, want) => {
    const btn = document.getElementById(id);
    if (!btn || want === null || want === undefined) return;
    const isOn = btn.classList.contains("on");
    if (isOn !== want) btn.click();
  };
  setToggle("bArboles", trees);
  setToggle("bBordes", borders);
  setToggle("bSombras", shadows);

  const { scene, cam, renderer, view, sun } = iso;

  // Lock 1:1 pixel ratio and exact square tile canvas
  renderer.setPixelRatio(1);
  renderer.setSize(tileSize, tileSize, false);
  renderer.domElement.style.width = tileSize + "px";
  renderer.domElement.style.height = tileSize + "px";

  // Lock isometric orientation
  const D2R = Math.PI / 180;
  const ISO_EL = Math.atan(1 / Math.SQRT2);
  const az = azimuthDeg * D2R;
  view.az = az;
  view.azGoal = az;

  const ce = Math.cos(ISO_EL);
  const fwd = { x: ce * Math.sin(az), y: -ce * Math.cos(az), z: Math.sin(ISO_EL) }; // target -> cam
  const DIST = 25000;
  const tileSpan = tileSize * mpp;

  // Compute camera basis vectors at target (0,0,0)
  cam.position.set(fwd.x * DIST, fwd.y * DIST, fwd.z * DIST);
  cam.lookAt(0, 0, 0);
  cam.left = -tileSpan / 2;
  cam.right = tileSpan / 2;
  cam.top = tileSpan / 2;
  cam.bottom = -tileSpan / 2;
  cam.near = 1;
  cam.far = DIST * 2;
  cam.updateProjectionMatrix();
  cam.updateMatrixWorld(true);

  const m = cam.matrixWorld.elements;
  const right = { x: m[0], y: m[1], z: m[2] };
  const up = { x: m[4], y: m[5], z: m[6] };
  const dir = { x: -fwd.x, y: -fwd.y, z: -fwd.z }; // cam -> target

  // Compute tight bounding box of all visible meshes in scene
  let minX = Infinity, minY = Infinity, minZ = Infinity;
  let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
  scene.updateMatrixWorld(true);
  scene.traverse((obj) => {
    if (!obj.isMesh || !obj.visible || !obj.geometry) return;
    obj.geometry.computeBoundingBox();
    const bb = obj.geometry.boundingBox;
    if (!bb || bb.isEmpty()) return;
    const pts = [
      [bb.min.x, bb.min.y, bb.min.z], [bb.max.x, bb.min.y, bb.min.z],
      [bb.min.x, bb.max.y, bb.min.z], [bb.max.x, bb.max.y, bb.min.z],
      [bb.min.x, bb.min.y, bb.max.z], [bb.max.x, bb.min.y, bb.max.z],
      [bb.min.x, bb.max.y, bb.max.z], [bb.max.x, bb.max.y, bb.max.z],
    ];
    const wm = obj.matrixWorld.elements;
    for (const [x, y, z] of pts) {
      const wx = wm[0]*x + wm[4]*y + wm[8]*z + wm[12];
      const wy = wm[1]*x + wm[5]*y + wm[9]*z + wm[13];
      const wz = wm[2]*x + wm[6]*y + wm[10]*z + wm[14];
      if (wx < minX) minX = wx; if (wx > maxX) maxX = wx;
      if (wy < minY) minY = wy; if (wy > maxY) maxY = wy;
      if (wz < minZ) minZ = wz; if (wz > maxZ) maxZ = wz;
    }
  });

  // Project the 8 world bounding box corners into camera (u, v) plane
  const inv = cam.matrixWorldInverse.elements;
  let minU = Infinity, maxU = -Infinity, minV = Infinity, maxV = -Infinity;
  for (const x of [minX, maxX]) {
    for (const y of [minY, maxY]) {
      for (const z of [minZ, maxZ]) {
        const u = inv[0]*x + inv[4]*y + inv[8]*z + inv[12];
        const v = inv[1]*x + inv[5]*y + inv[9]*z + inv[13];
        if (u < minU) minU = u; if (u > maxU) maxU = u;
        if (v < minV) minV = v; if (v > maxV) maxV = v;
      }
    }
  }

  // Constant ink outline opacity matching mpp
  scene.traverse((obj) => {
    if (obj.isLineSegments && obj.material) {
      obj.material.opacity = Math.max(0, Math.min(0.42, (1.9 - mpp) / 1.5));
      obj.material.visible = obj.material.opacity > 0.02;
    }
  });

  // Precompute light basis for texel-snapped shadow frustum (eliminates tile seam shadow shifts)
  let sunDir = { x: -0.62, y: 0.55, z: 0.72 };
  const sLen = Math.hypot(sunDir.x, sunDir.y, sunDir.z);
  sunDir = { x: sunDir.x / sLen, y: sunDir.y / sLen, z: sunDir.z / sLen };
  if (sun && sun.position && sun.target) {
    const dx = sun.position.x - sun.target.position.x;
    const dy = sun.position.y - sun.target.position.y;
    const dz = sun.position.z - sun.target.position.z;
    const l = Math.hypot(dx, dy, dz);
    if (l > 1e-3) sunDir = { x: dx / l, y: dy / l, z: dz / l };
  }

  // Light right/up basis (Z-up)
  const lRx = -sunDir.y, lRy = sunDir.x, lRz = 0;
  const lRL = Math.hypot(lRx, lRy) || 1;
  const lRight = { x: lRx / lRL, y: lRy / lRL, z: 0 };
  const lUp = {
    x: sunDir.y * lRight.z - sunDir.z * lRight.y,
    y: sunDir.z * lRight.x - sunDir.x * lRight.z,
    z: sunDir.x * lRight.y - sunDir.y * lRight.x,
  };

  window.__nbCapture = {
    tileSize,
    tileSpan,
    mpp,
    fwd,
    dir,
    right,
    up,
    DIST,
    sunDir,
    lRight,
    lUp,
    bounds: { minU, maxU, minV, maxV, minX, maxX, minY, maxY, minZ, maxZ },
    renderAtUV(u, v) {
      // Shift target in camera (right, up) plane and project onto z=0 along view ray
      const cx = right.x * u + up.x * v;
      const cy = right.y * u + up.y * v;
      const cz = right.z * u + up.z * v;
      const t = -cz / dir.z;
      const tx = cx + dir.x * t;
      const ty = cy + dir.y * t;

      view.target.set(tx, ty, 0);
      cam.position.set(tx + fwd.x * DIST, ty + fwd.y * DIST, fwd.z * DIST);
      cam.lookAt(tx, ty, 0);
      cam.left = -tileSpan / 2;
      cam.right = tileSpan / 2;
      cam.top = tileSpan / 2;
      cam.bottom = -tileSpan / 2;
      cam.updateProjectionMatrix();
      cam.updateMatrixWorld(true);

      // Fixed-size, world-texel-snapped shadow frustum so shadows match across tile edges
      if (sun && sun.castShadow) {
        const shadowHalf = tileSpan * 1.1;
        const mapW = sun.shadow.mapSize.x || 4096;
        const texel = (2 * shadowHalf) / mapW;

        const lu = tx * lRight.x + ty * lRight.y;
        const lv = tx * lUp.x + ty * lUp.y;
        const snapU = Math.round(lu / texel) * texel;
        const snapV = Math.round(lv / texel) * texel;
        const dU = snapU - lu;
        const dV = snapV - lv;
        const stx = tx + lRight.x * dU + lUp.x * dV;
        const sty = ty + lRight.y * dU + lUp.y * dV;
        const stz = lRight.z * dU + lUp.z * dV;

        sun.target.position.set(stx, sty, stz);
        sun.position.set(stx + sunDir.x * 6000, sty + sunDir.y * 6000, stz + sunDir.z * 6000);
        sun.target.updateMatrixWorld(true);
        sun.updateMatrixWorld(true);

        const sc = sun.shadow.camera;
        sc.left = -shadowHalf;
        sc.right = shadowHalf;
        sc.bottom = -shadowHalf;
        sc.top = shadowHalf;
        sc.near = 100;
        sc.far = 12000;
        sc.updateProjectionMatrix();
        sun.shadow.normalBias = texel * 0.6;
        renderer.shadowMap.needsUpdate = true;
      }

      renderer.render(scene, cam);
      return renderer.domElement.toDataURL("image/png");
    },
  };

  return window.__nbCapture.bounds;
}
"""


def _make_grid_preview(
    out_dir: Path,
    tiles: list[TileRecord],
    n_rows: int,
    n_cols: int,
    tile_size: int,
    overlap: int,
    thumb: int = 160,
) -> Path:
    """Render a compact labeled contact sheet showing (row, col) and tile classification."""
    stride_px = tile_size - overlap
    scale = thumb / tile_size
    stride_t = max(1, int(round(stride_px * scale)))
    canvas_w = (n_cols - 1) * stride_t + thumb
    canvas_h = (n_rows - 1) * stride_t + thumb

    sheet = Image.new("RGB", (canvas_w, canvas_h), (239, 230, 211))
    draw = ImageDraw.Draw(sheet)

    outline_colors = {
        "paint": (40, 140, 70),
        "water": (50, 120, 180),
        "empty": (170, 160, 145),
    }

    for rec in tiles:
        im = Image.open(out_dir / rec.raw_file).convert("RGB").resize((thumb, thumb), Image.Resampling.BILINEAR)
        x = rec.col * stride_t
        y = rec.row * stride_t
        sheet.paste(im, (x, y))

    for rec in tiles:
        x = rec.col * stride_t
        y = rec.row * stride_t
        col = outline_colors.get(rec.kind, (120, 120, 120))
        draw.rectangle([x, y, x + thumb - 1, y + thumb - 1], outline=col, width=2)
        label = f"{rec.row},{rec.col} ({rec.kind[0].upper()})"
        draw.rectangle([x + 3, y + 3, x + 92, y + 18], fill=(255, 251, 243))
        draw.text((x + 6, y + 5), label, fill=col)

    preview_path = out_dir / "capture_grid.png"
    sheet.save(preview_path)
    return preview_path


def capture_tiles(
    repo_dir: Path,
    out_dir: Path,
    *,
    city: str = "middelburg",
    page_name: str = "index.html",
    tile_size: int = 2048,
    overlap: int = 256,
    mpp: float = 0.5,
    azimuth_deg: float = -45.0,
    borders: bool = True,
    shadows: bool = True,
    trees: bool = True,
    timeout_s: int = 120,
    max_tiles: int | None = None,
) -> dict[str, Any]:
    """Capture a deterministic grid of overlapping WebGL tiles from an isometric repo."""
    if overlap >= tile_size:
        raise ValueError("overlap must be strictly smaller than tile_size")

    from playwright.sync_api import sync_playwright

    repo_dir = repo_dir.resolve()
    out_dir = out_dir.resolve()
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)

    preset = CITY_PRESETS.get(city)
    paper_hex = preset.paper_hex if preset else "#efe6d3"
    sea_hex = preset.sea_hex if preset else "#6fa8b8"

    stride_px = tile_size - overlap
    tile_span = tile_size * mpp
    stride_span = stride_px * mpp

    with _LocalStaticServer(repo_dir) as base_url:
        url = f"{base_url}/{page_name}"
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=True,
                args=[
                    "--use-gl=angle",
                    "--enable-webgl",
                    "--ignore-gpu-blocklist",
                ],
            )
            context = browser.new_context(
                viewport={"width": tile_size, "height": tile_size},
                device_scale_factor=1,
            )
            page = context.new_page()
            console_errors: list[str] = []
            page.on("pageerror", lambda err: console_errors.append(str(err)))
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

            print(f"[capture] Loading {url} (timeout={timeout_s}s)...")
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_function("() => window.__iso && window.__iso.ready === true", timeout=timeout_s * 1000)

            if borders:
                # Wait briefly for background EdgesGeometry chunks to finish
                try:
                    page.wait_for_function(
                        "() => window.__iso.bordesListos === true",
                        timeout=30_000,
                    )
                except Exception:
                    pass

            bounds = page.evaluate(
                _SETUP_HARNESS_JS,
                {
                    "tileSize": tile_size,
                    "overlap": overlap,
                    "mpp": mpp,
                    "azimuthDeg": azimuth_deg,
                    "borders": borders,
                    "shadows": shadows,
                    "trees": trees,
                },
            )

            span_u = bounds["maxU"] - bounds["minU"]
            span_v = bounds["maxV"] - bounds["minV"]
            n_cols = max(1, math.ceil(max(0.0, span_u - tile_span) / stride_span) + 1)
            n_rows = max(1, math.ceil(max(0.0, span_v - tile_span) / stride_span) + 1)

            # Center the grid over the maquette in camera (u, v) space
            grid_span_u = (n_cols - 1) * stride_span + tile_span
            grid_span_v = (n_rows - 1) * stride_span + tile_span
            u0 = (bounds["minU"] + bounds["maxU"]) / 2 - grid_span_u / 2 + tile_span / 2
            # Row 0 is the TOP of the image (largest camera +v)
            v0 = (bounds["minV"] + bounds["maxV"]) / 2 + grid_span_v / 2 - tile_span / 2

            total_w_px = (n_cols - 1) * stride_px + tile_size
            total_h_px = (n_rows - 1) * stride_px + tile_size
            print(
                f"[capture] Grid: {n_rows}x{n_cols} = {n_rows * n_cols} tiles "
                f"({total_w_px}x{total_h_px} px, {mpp} m/px, overlap={overlap} px)"
            )

            records: list[TileRecord] = []
            captured = 0
            for r in range(n_rows):
                for c in range(n_cols):
                    if max_tiles is not None and captured >= max_tiles:
                        break
                    u = u0 + c * stride_span
                    v = v0 - r * stride_span
                    data_url: str = page.evaluate("([u, v]) => window.__nbCapture.renderAtUV(u, v)", [u, v])
                    _, b64 = data_url.split(",", 1)
                    png_bytes = base64.b64decode(b64)
                    rel_path = f"raw/r{r:03d}_c{c:03d}.png"
                    (out_dir / rel_path).write_bytes(png_bytes)

                    im = Image.open(io.BytesIO(png_bytes))
                    kind, detail_score, content_ratio = classify_tile(
                        im,
                        paper_hex=paper_hex,
                        sea_hex=sea_hex,
                    )
                    rec = TileRecord(
                        row=r,
                        col=c,
                        x_px=c * stride_px,
                        y_px=r * stride_px,
                        width=tile_size,
                        height=tile_size,
                        raw_file=rel_path,
                        kind=kind,
                        detail_score=detail_score,
                        content_ratio=content_ratio,
                        cam_u=round(u, 3),
                        cam_v=round(v, 3),
                    )
                    records.append(rec)
                    captured += 1
                    print(
                        f"  [{captured}/{n_rows * n_cols}] r{r:03d}_c{c:03d} "
                        f"kind={kind:5s} detail={detail_score:5.2f} content={content_ratio:.1%}"
                    )
                if max_tiles is not None and captured >= max_tiles:
                    break

            browser.close()

    # Recommend top 2 densest tiles as pilot candidates
    paint_tiles = [t for t in records if t.kind == "paint"]
    pilot_candidates = sorted(paint_tiles, key=lambda t: t.detail_score, reverse=True)[:4]

    manifest: dict[str, Any] = {
        "city": city,
        "repo_dir": str(repo_dir),
        "page_name": page_name,
        "tile_size": tile_size,
        "overlap": overlap,
        "stride": stride_px,
        "mpp": mpp,
        "azimuth_deg": azimuth_deg,
        "rows": n_rows,
        "cols": n_cols,
        "canvas_width": total_w_px,
        "canvas_height": total_h_px,
        "counts": {
            "total": len(records),
            "paint": len(paint_tiles),
            "water": sum(1 for t in records if t.kind == "water"),
            "empty": sum(1 for t in records if t.kind == "empty"),
        },
        "recommended_pilots": [[t.row, t.col] for t in pilot_candidates],
        "console_errors": console_errors,
        "tiles": [asdict(t) for t in records],
    }

    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if len(records) == n_rows * n_cols:
        preview = _make_grid_preview(out_dir, records, n_rows, n_cols, tile_size, overlap)
        print(f"[capture] Grid preview saved to {preview}")
    print(
        f"[capture] Done: {manifest['counts']['paint']} paint tiles, "
        f"{manifest['counts']['water']} water (skipped), {manifest['counts']['empty']} empty (skipped). "
        f"Recommended pilots: {manifest['recommended_pilots']}"
    )
    return manifest
