"""Snij de gestikte kaart bij op de grondplaat (platte silhouet incl. zijkant).

De geschilderde tegels zijn vierkant (2048 px) en liggen deels over de papieren
achtergrond; Nano Banana schildert die rand soms vol. Hierdoor ontstaan losse
tegelblokken en bleke rechthoeken buiten de kaart. Deze module projecteert de
grondplaat (het RD-clipvenster uit `land.geojson`, met de 22 m dikke zijkant) in
canvas-pixels en maakt alles buiten dat silhouet transparant. De viewer toont
daarachter zijn eigen papierkleur, dus de kaart houdt exact het silhouet van de
grondplaat.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFilter

WGS_A = 6378137.0
WGS_F = 1.0 / 298.257223563
WGS_E2 = WGS_F * (2.0 - WGS_F)
ISO_EL = math.atan(1.0 / math.sqrt(2.0))
SLAB_M = 22.0  # dikte van de grondplaat-zijkant in de viewers (iso.js: makePlate 0 .. -22)


def _ecef(lon_deg: float, lat_deg: float, h: float = 0.0) -> tuple[float, float, float]:
    lon, lat = math.radians(lon_deg), math.radians(lat_deg)
    sl, cl, sp, cp = math.sin(lon), math.cos(lon), math.sin(lat), math.cos(lat)
    n = WGS_A / math.sqrt(1.0 - WGS_E2 * sp * sp)
    return ((n + h) * cp * cl, (n + h) * cp * sl, (n * (1.0 - WGS_E2) + h) * sp)


def _lonlat_to_local(lon: float, lat: float, lon0: float, lat0: float) -> tuple[float, float]:
    """Zelfde ENU-conversie als iso.js: local = R^T (ECEF - O), h = 0."""
    l, p = math.radians(lon0), math.radians(lat0)
    sl, cl, sp, cp = math.sin(l), math.cos(l), math.sin(p), math.cos(p)
    e = (-sl, cl, 0.0)
    n = (-sp * cl, -sp * sl, cp)
    u = (cp * cl, cp * sl, sp)
    o = _ecef(lon0, lat0, 0.0)
    q = _ecef(lon, lat, 0.0)
    d = (q[0] - o[0], q[1] - o[1], q[2] - o[2])
    return (e[0] * d[0] + e[1] * d[1] + e[2] * d[2], n[0] * d[0] + n[1] * d[1] + n[2] * d[2])


def _cross(a: tuple[float, ...], b: tuple[float, ...]) -> tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _norm(v: tuple[float, ...]) -> tuple[float, float, float]:
    ln = math.sqrt(sum(x * x for x in v)) or 1.0
    return (v[0] / ln, v[1] / ln, v[2] / ln)


def _convex_hull(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    pts = sorted(set(pts))

    def half(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
        out: list[tuple[float, float]] = []
        for p in points:
            while len(out) >= 2 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                     - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out

    lower, upper = half(pts), half(list(reversed(pts)))
    return lower[:-1] + upper[:-1]


def plate_hull_pixels(manifest: dict[str, Any]) -> list[tuple[float, float]]:
    """Projecteer de grondplaat (boven- + onderrand) in canvas-pixelcoördinaten."""
    repo = Path(manifest["repo_dir"])
    meta = json.loads((repo / "data/iso/meta.json").read_text(encoding="utf-8"))
    land = json.loads((repo / "data/iso/land.geojson").read_text(encoding="utf-8"))
    lon0, lat0 = meta["center"]

    ring = land["features"][0]["geometry"]["coordinates"][0]
    corners: list[tuple[float, float]] = []
    for lon, lat in ring:
        x, y = _lonlat_to_local(lon, lat, lon0, lat0)
        if not corners or math.hypot(x - corners[-1][0], y - corners[-1][1]) > 0.01:
            corners.append((x, y))
    if len(corners) > 1 and math.hypot(corners[0][0] - corners[-1][0], corners[0][1] - corners[-1][1]) < 0.01:
        corners.pop()

    az = math.radians(float(manifest.get("azimuth_deg", -45.0)))
    ce, se = math.cos(ISO_EL), math.sin(ISO_EL)
    fwd = (ce * math.sin(az), -ce * math.cos(az), se)  # target -> camera (three.js z_cam)
    xcam = _norm(_cross((0.0, 0.0, 1.0), fwd))  # three.js lookAt: x = up x z
    ycam = _cross(fwd, xcam)

    mpp = float(manifest["mpp"])
    t0 = manifest["tiles"][0]
    a_px = t0["x_px"] + t0["width"] / 2.0 - t0["cam_u"] / mpp
    b_px = t0["y_px"] + t0["height"] / 2.0 + t0["cam_v"] / mpp

    pts: list[tuple[float, float]] = []
    for x, y in corners:
        for z in (0.0, -SLAB_M):
            u = x * xcam[0] + y * xcam[1] + z * xcam[2]
            v = x * ycam[0] + y * ycam[1] + z * ycam[2]
            pts.append((a_px + u / mpp, b_px - v / mpp))
    return _convex_hull(pts)


def apply_plate_alpha(image: Image.Image, hull: list[tuple[float, float]], *, feather_px: float = 0.9) -> Image.Image:
    """Geef terug: RGBA-kopie met alpha 0 buiten het grondplaat-silhouet."""
    mask = Image.new("L", image.size, 0)
    ImageDraw.Draw(mask).polygon(hull, fill=255)
    if feather_px > 0:
        mask = mask.filter(ImageFilter.GaussianBlur(feather_px))
    rgba = image.convert("RGBA")
    rgba.putalpha(mask)
    return rgba
