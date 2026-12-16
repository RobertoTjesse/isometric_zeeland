"""Deterministic orthographic WebGL RGB + 16-bit depth tile capture.

Upgrades inspired by Basel/Zürich/Toronto/London isomap pipelines:
- Pixel-stability wait (requires 2 consecutive byte-identical renders before saving)
- 16-bit linear camera-space depth map export (`depth/r{r}_c{c}.png`) alongside every RGB tile
- World-texel-snapped directional shadow frustum (eliminates shadow seams across tile borders)
- Multi-angle capture (`--angles -45,45,135,225`) for 4- or 8-direction rotatable maps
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
    depth_file: str | None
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
    """Classify a captured tile as 'paint', 'water', or 'empty' and score its detail."""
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

    gray = 0.299 * small[..., 0] + 0.587 * small[..., 1] + 0.114 * small[..., 2]
    gx = np.abs(np.diff(gray, axis=1))
    gy = np.abs(np.diff(gray, axis=0))
    detail_score = float(np.mean(gx) + np.mean(gy))

    if paper_ratio > 0.992:
        return "empty", round(detail_score, 4), round(content_ratio, 5)
    if content_ratio < min_content_ratio and detail_score < 2.5:
        return "water", round(detail_score, 4), round(content_ratio, 5)
    return "paint", round(detail_score, 4), round(content_ratio, 5)


def decode_rg16_depth_png(png_bytes: bytes) -> Image.Image:
    """Convert an RG-encoded 16-bit depth canvas PNG into a genuine 16-bit grayscale PNG."""
    rgb = np.asarray(Image.open(io.BytesIO(png_bytes)).convert("RGB"), dtype=np.uint16)
    depth_u16 = (rgb[..., 0] << 8) | rgb[..., 1]
    return Image.fromarray(depth_u16)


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
({ tileSize, overlap, mpp, azimuthDeg, borders, shadows, trees, exportDepth }) => {
  const iso = window.__iso;
  if (!iso || !iso.ready) throw new Error("window.__iso is not ready");

  for (const id of ["hud", "vineta", "brujula", "creditos", "carga"]) {
    const el = document.getElementById(id);
    if (el) el.style.display = "none";
  }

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

  renderer.setPixelRatio(1);
  renderer.setSize(tileSize, tileSize, false);
  renderer.domElement.style.width = tileSize + "px";
  renderer.domElement.style.height = tileSize + "px";

  const D2R = Math.PI / 180;
  const ISO_EL = Math.atan(1 / Math.SQRT2);
  const az = azimuthDeg * D2R;
  view.az = az;
  view.azGoal = az;

  const ce = Math.cos(ISO_EL);
  const fwd = { x: ce * Math.sin(az), y: -ce * Math.cos(az), z: Math.sin(ISO_EL) };
  const DIST = 25000;
  const tileSpan = tileSize * mpp;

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
  const dir = { x: -fwd.x, y: -fwd.y, z: -fwd.z };

  // Compute tight bounding box of all visible meshes in scene + collect clippingPlanes
  let minX = Infinity, minY = Infinity, minZ = Infinity;
  let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
  let clipPlanes = null;
  scene.updateMatrixWorld(true);
  scene.traverse((obj) => {
    if (!obj.isMesh || !obj.visible || !obj.geometry) return;
    if (!clipPlanes && obj.material && obj.material.clippingPlanes && obj.material.clippingPlanes.length) {
      clipPlanes = obj.material.clippingPlanes;
    }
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

  const inv = cam.matrixWorldInverse.elements;
  let minU = Infinity, maxU = -Infinity, minV = Infinity, maxV = -Infinity;
  let minCamZ = Infinity, maxCamZ = -Infinity;
  for (const x of [minX, maxX]) {
    for (const y of [minY, maxY]) {
      for (const z of [minZ, maxZ]) {
        const u = inv[0]*x + inv[4]*y + inv[8]*z + inv[12];
        const v = inv[1]*x + inv[5]*y + inv[9]*z + inv[13];
        const cz = -(inv[2]*x + inv[6]*y + inv[10]*z + inv[14]);
        if (u < minU) minU = u; if (u > maxU) maxU = u;
        if (v < minV) minV = v; if (v > maxV) maxV = v;
        if (cz < minCamZ) minCamZ = cz; if (cz > maxCamZ) maxCamZ = cz;
      }
    }
  }
  const depthMinM = Math.max(1, minCamZ - 200);
  const depthMaxM = maxCamZ + 200;

  // Build 16-bit RG-packed depth override material inheriting InstancedMesh + clippingPlanes
  let depthMat = null;
  if (exportDepth) {
    // Borrow MeshBasicMaterial constructor from an existing scene mesh without extra imports
    let sampleMat = null;
    scene.traverse((o) => { if (!sampleMat && o.isMesh && o.material) sampleMat = o.material; });
    if (sampleMat) {
      depthMat = sampleMat.clone();
      depthMat.vertexColors = false;
      depthMat.clippingPlanes = clipPlanes || [];
      depthMat.onBeforeCompile = (sh) => {
        sh.uniforms.uDepthMin = { value: depthMinM };
        sh.uniforms.uDepthMax = { value: depthMaxM };
        sh.vertexShader = sh.vertexShader
          .replace("#include <common>", "#include <common>\nvarying float vNbCamZ;")
          .replace("#include <project_vertex>", "#include <project_vertex>\nvNbCamZ = -mvPosition.z;");
        sh.fragmentShader = sh.fragmentShader
          .replace("#include <common>", "#include <common>\nvarying float vNbCamZ;\nuniform float uDepthMin, uDepthMax;")
          .replace("#include <dithering_fragment>", `
            float nbNorm = clamp((vNbCamZ - uDepthMin) / max(uDepthMax - uDepthMin, 1.0), 0.0, 1.0);
            float nbU16 = floor(nbNorm * 65535.0 + 0.5);
            float nbHi = floor(nbU16 / 256.0);
            float nbLo = nbU16 - nbHi * 256.0;
            gl_FragColor = vec4(nbHi / 255.0, nbLo / 255.0, 0.0, 1.0);
          `);
      };
      depthMat.customProgramCacheKey = () => "nb-rg16-depth-v1";
    }
  }

  scene.traverse((obj) => {
    if (obj.isLineSegments && obj.material) {
      obj.material.opacity = Math.max(0, Math.min(0.42, (1.9 - mpp) / 1.5));
      obj.material.visible = obj.material.opacity > 0.02;
    }
  });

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

  const lRx = -sunDir.y, lRy = sunDir.x;
  const lRL = Math.hypot(lRx, lRy) || 1;
  const lRight = { x: lRx / lRL, y: lRy / lRL, z: 0 };
  const lUp = {
    x: -sunDir.z * lRight.y,
    y: sunDir.z * lRight.x,
    z: sunDir.x * lRight.y - sunDir.y * lRight.x,
  };

  const clearColor = renderer.getClearColor(view.target.clone()).getHex ? renderer.getClearColor(view.target.clone()) : null;

  window.__nbCapture = {
    bounds: { minU, maxU, minV, maxV, minX, maxX, minY, maxY, minZ, maxZ, depthMinM, depthMaxM },
    renderAtUV(u, v) {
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

      // Pixel-stability wait (Basel trick): require 2 consecutive identical frames
      let prev = null, rgbUrl = null;
      for (let attempt = 0; attempt < 5; attempt++) {
        renderer.render(scene, cam);
        rgbUrl = renderer.domElement.toDataURL("image/png");
        if (rgbUrl === prev) break;
        prev = rgbUrl;
      }

      let depthUrl = null;
      if (depthMat) {
        const prevOverride = scene.overrideMaterial;
        const prevBg = renderer.getClearAlpha();
        // Hide ink line segments during depth pass
        const hiddenLines = [];
        scene.traverse((o) => {
          if (o.isLineSegments && o.visible) { o.visible = false; hiddenLines.push(o); }
        });
        scene.overrideMaterial = depthMat;
        renderer.setClearColor(0xffff00, 1); // max depth 65535 for sky/background
        renderer.render(scene, cam);
        depthUrl = renderer.domElement.toDataURL("image/png");
        scene.overrideMaterial = prevOverride;
        for (const l of hiddenLines) l.visible = true;
        if (clearColor) renderer.setClearColor(clearColor, prevBg);
        else renderer.setClearColor(0xefe6d3, 1);
      }

      return { rgbUrl, depthUrl };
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
        sheet.paste(im, (rec.col * stride_t, rec.row * stride_t))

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
    mpp: float = 0.25,
    azimuth_deg: float = -45.0,
    angles: list[float] | None = None,
    export_depth: bool = True,
    borders: bool = True,
    shadows: bool = True,
    trees: bool = True,
    timeout_s: int = 120,
    max_tiles: int | None = None,
) -> dict[str, Any]:
    """Capture a deterministic grid of overlapping WebGL RGB (+ 16-bit depth) tiles."""
    if overlap >= tile_size:
        raise ValueError("overlap must be strictly smaller than tile_size")

    if angles and len(angles) > 1:
        multi: dict[str, Any] = {"city": city, "angles": []}
        for deg in angles:
            sub_out = out_dir / f"angle_{int(round(deg))}"
            m = capture_tiles(
                repo_dir=repo_dir,
                out_dir=sub_out,
                city=city,
                page_name=page_name,
                tile_size=tile_size,
                overlap=overlap,
                mpp=mpp,
                azimuth_deg=deg,
                angles=None,
                export_depth=export_depth,
                borders=borders,
                shadows=shadows,
                trees=trees,
                timeout_s=timeout_s,
                max_tiles=max_tiles,
            )
            multi["angles"].append({"azimuth_deg": deg, "dir": str(sub_out), "counts": m["counts"]})
        (out_dir / "multi_angle_manifest.json").write_text(json.dumps(multi, indent=2), encoding="utf-8")
        return multi

    if angles and len(angles) == 1:
        azimuth_deg = angles[0]

    from playwright.sync_api import sync_playwright

    repo_dir = repo_dir.resolve()
    out_dir = out_dir.resolve()
    raw_dir = out_dir / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    depth_dir = out_dir / "depth"
    if export_depth:
        depth_dir.mkdir(parents=True, exist_ok=True)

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
                args=["--use-gl=angle", "--enable-webgl", "--ignore-gpu-blocklist"],
            )
            context = browser.new_context(
                viewport={"width": tile_size, "height": tile_size},
                device_scale_factor=1,
            )
            page = context.new_page()
            console_errors: list[str] = []
            page.on("pageerror", lambda err: console_errors.append(str(err)))
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)

            print(f"[capture] Loading {url} (azimuth={azimuth_deg}°, mpp={mpp}m/px, depth={export_depth})...")
            page.goto(url, wait_until="domcontentloaded")
            page.wait_for_function("() => window.__iso && window.__iso.ready === true", timeout=timeout_s * 1000)

            if borders:
                try:
                    page.wait_for_function("() => window.__iso.bordesListos === true", timeout=30_000)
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
                    "exportDepth": export_depth,
                },
            )

            span_u = bounds["maxU"] - bounds["minU"]
            span_v = bounds["maxV"] - bounds["minV"]
            n_cols = max(1, math.ceil(max(0.0, span_u - tile_span) / stride_span) + 1)
            n_rows = max(1, math.ceil(max(0.0, span_v - tile_span) / stride_span) + 1)

            grid_span_u = (n_cols - 1) * stride_span + tile_span
            grid_span_v = (n_rows - 1) * stride_span + tile_span
            u0 = (bounds["minU"] + bounds["maxU"]) / 2 - grid_span_u / 2 + tile_span / 2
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
                    payload: dict[str, Any] = page.evaluate(
                        "([u, v]) => window.__nbCapture.renderAtUV(u, v)",
                        [u, v],
                    )
                    _, b64 = payload["rgbUrl"].split(",", 1)
                    png_bytes = base64.b64decode(b64)
                    rel_path = f"raw/r{r:03d}_c{c:03d}.png"
                    (out_dir / rel_path).write_bytes(png_bytes)

                    depth_rel: str | None = None
                    if export_depth and payload.get("depthUrl"):
                        _, db64 = payload["depthUrl"].split(",", 1)
                        depth_im = decode_rg16_depth_png(base64.b64decode(db64))
                        depth_rel = f"depth/r{r:03d}_c{c:03d}.png"
                        depth_im.save(out_dir / depth_rel, format="PNG")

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
                        depth_file=depth_rel,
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
        "has_depth": export_depth,
        "depth_min_m": round(float(bounds["depthMinM"]), 2),
        "depth_max_m": round(float(bounds["depthMaxM"]), 2),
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

    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if len(records) == n_rows * n_cols:
        preview = _make_grid_preview(out_dir, records, n_rows, n_cols, tile_size, overlap)
        print(f"[capture] Grid preview saved to {preview}")
    print(
        f"[capture] Done: {manifest['counts']['paint']} paint tiles, "
        f"{manifest['counts']['water']} water (skipped), {manifest['counts']['empty']} empty (skipped)."
    )
    return manifest
