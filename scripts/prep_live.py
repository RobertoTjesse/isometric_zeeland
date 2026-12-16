#!/usr/bin/env python3
"""Prepare compact live-animation datasets for Vlissingen and Middelburg.

Stdlib-only. Fetches OSM road/cycle/rail/rural centerlines and bus routes via
Overpass API, extracts farmland tractor rows from local BGT `landuse.geojson`,
and writes compact JSON files into `<city>/data/live/network.json`.

Usage:
    python3 scripts/prep_live.py vlissingen
    python3 scripts/prep_live.py middelburg
    python3 scripts/prep_live.py all
"""

from __future__ import annotations

import json
import math
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
UA = {"User-Agent": "isometric-zeeland-live/1.0 (open data, non-commercial)"}


def _rd_to_wgs84(x: float, y: float) -> tuple[float, float]:
    """Approximate EPSG:28992 -> WGS84 (~0.3 m accuracy in Zeeland)."""
    dx = (x - 155000.0) * 1e-5
    dy = (y - 463000.0) * 1e-5
    dx2, dy2 = dx * dx, dy * dy
    sn = (
        3235.65389 * dy - 32.58297 * dx2 - 0.2475 * dy2 - 0.84978 * dx2 * dy
        - 0.0655 * dy2 * dy - 0.01709 * dx2 * dy2 - 0.00738 * dx + 0.0053 * dx2 * dx2
        - 0.00039 * dx2 * dy2 * dy + 0.00033 * dx2 * dx2 * dy - 0.00012 * dx * dy
    )
    se = (
        5260.52916 * dx + 105.94684 * dx * dy + 2.45656 * dx * dy2 - 0.81885 * dx2 * dx
        + 0.05594 * dx * dy2 * dy - 0.05607 * dx2 * dx * dy + 0.01199 * dy
        - 0.00256 * dx2 * dx * dy2 + 0.00128 * dx * dy2 * dy2 + 0.00022 * dy2
        - 0.00022 * dx2 + 0.00026 * dx2 * dx2 * dx
    )
    return (5.38720621 + se / 3600.0, 52.1551744 + sn / 3600.0)


def _to_wgs(pt: list[float]) -> tuple[float, float]:
    if abs(pt[0]) > 360 or abs(pt[1]) > 360:
        return _rd_to_wgs84(pt[0], pt[1])
    return (float(pt[0]), float(pt[1]))


def _query_overpass(query: str) -> dict[str, Any]:
    data = urllib.parse.urlencode({"data": query}).encode("utf-8")
    last_err: Exception | None = None
    for attempt in range(4):
        url = OVERPASS_URLS[attempt % len(OVERPASS_URLS)]
        try:
            req = urllib.request.Request(url, data=data, headers=UA)
            with urllib.request.urlopen(req, timeout=90) as resp:
                return json.load(resp)
        except Exception as exc:  # noqa: BLE001
            last_err = exc
            time.sleep(2.5 * (attempt + 1))
    raise RuntimeError(f"Overpass query failed: {last_err}") from last_err


def _dist_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat_m = (b[1] - a[1]) * 111320.0
    lon_m = (b[0] - a[0]) * 111320.0 * math.cos(math.radians((a[1] + b[1]) * 0.5))
    return math.hypot(lon_m, lat_m)


def _simplify_line(pts: list[tuple[float, float]], tol_m: float = 3.5) -> list[list[float]]:
    """Keep endpoints and vertices spaced >= tol_m with 5-decimal rounding (~1 m)."""
    if len(pts) < 2:
        return []
    out = [pts[0]]
    for p in pts[1:-1]:
        if _dist_m(out[-1], p) >= tol_m:
            out.append(p)
    if _dist_m(out[-1], pts[-1]) >= 0.5 or len(out) == 1:
        out.append(pts[-1])
    return [[round(p[0], 5), round(p[1], 5)] for p in out]


def _poly_len_m(line: list[list[float]]) -> float:
    return sum(_dist_m((line[i][0], line[i][1]), (line[i + 1][0], line[i + 1][1])) for i in range(len(line) - 1))


def _chain_segments(segments: list[list[list[float]]], max_gap_m: float = 28.0) -> list[list[list[float]]]:
    """Merge connected end-to-end polylines into longer continuous routes for smooth movement."""
    pool = [list(s) for s in segments if len(s) >= 2]
    merged: list[list[list[float]]] = []
    while pool:
        cur = pool.pop(0)
        changed = True
        while changed:
            changed = False
            best_i = -1
            best_mode = 0
            best_d = max_gap_m
            for i, cand in enumerate(pool):
                d_ee = _dist_m(tuple(cur[-1]), tuple(cand[0]))
                d_er = _dist_m(tuple(cur[-1]), tuple(cand[-1]))
                d_se = _dist_m(tuple(cur[0]), tuple(cand[-1]))
                d_sr = _dist_m(tuple(cur[0]), tuple(cand[0]))
                for d, mode in ((d_ee, 1), (d_er, 2), (d_se, 3), (d_sr, 4)):
                    if d < best_d:
                        best_d, best_i, best_mode = d, i, mode
            if best_i >= 0:
                cand = pool.pop(best_i)
                if best_mode == 1:
                    cur = cur + cand[1:]
                elif best_mode == 2:
                    cur = cur + list(reversed(cand))[1:]
                elif best_mode == 3:
                    cur = cand[:-1] + cur
                else:
                    cur = list(reversed(cand))[:-1] + cur
                changed = True
        merged.append(cur)
    merged.sort(key=_poly_len_m, reverse=True)
    return merged


def _extract_farmland_rows(city_dir: Path, max_fields: int = 8) -> list[dict[str, Any]]:
    """Build back-and-forth tractor field rows inside real BGT `farmland` polygons."""
    lu_path = city_dir / "data/iso/landuse.geojson"
    if not lu_path.exists():
        return []
    fc = json.loads(lu_path.read_text(encoding="utf-8"))
    candidates: list[tuple[float, list[tuple[float, float]]]] = []

    for feat in fc.get("features", []):
        if (feat.get("properties") or {}).get("k") != "farmland":
            continue
        geom = feat.get("geometry") or {}
        polys = [geom["coordinates"]] if geom.get("type") == "Polygon" else (geom.get("coordinates") if geom.get("type") == "MultiPolygon" else [])
        for rings in polys:
            if not rings or len(rings[0]) < 4:
                continue
            outer = [_to_wgs(c) for c in rings[0]]
            lons = [p[0] for p in outer]
            lats = [p[1] for p in outer]
            w_m = _dist_m((min(lons), sum(lats) / len(lats)), (max(lons), sum(lats) / len(lats)))
            h_m = _dist_m((sum(lons) / len(lons), min(lats)), (sum(lons) / len(lons), max(lats)))
            area = w_m * h_m
            if area > 12000 and w_m > 90 and h_m > 70:
                candidates.append((area, outer))

    candidates.sort(key=lambda x: x[0], reverse=True)
    fields: list[dict[str, Any]] = []

    def _point_in_poly(lon: float, lat: float, poly: list[tuple[float, float]]) -> bool:
        inside = False
        j = len(poly) - 1
        for i in range(len(poly)):
            xi, yi = poly[i]
            xj, yj = poly[j]
            if ((yi > lat) != (yj > lat)) and (lon < (xj - xi) * (lat - yi) / (yj - yi + 1e-12) + xi):
                inside = not inside
            j = i
        return inside

    for _, poly in candidates[: max_fields * 2]:
        if len(fields) >= max_fields:
            break
        lons = [p[0] for p in poly]
        lats = [p[1] for p in poly]
        min_lo, max_lo = min(lons), max(lons)
        min_la, max_la = min(lats), max(lats)
        # Generate 5 parallel boustrophedon passes strictly inside the polygon
        rows: list[list[float]] = []
        for idx in range(5):
            f = 0.22 + idx * 0.14
            lat = min_la + f * (max_la - min_la)
            inside_lons = []
            for s in range(25):
                lo = min_lo + (0.08 + 0.84 * (s / 24.0)) * (max_lo - min_lo)
                if _point_in_poly(lo, lat, poly):
                    inside_lons.append(lo)
            if len(inside_lons) >= 5:
                a_lo, b_lo = inside_lons[1], inside_lons[-2]
                seg = [[round(a_lo, 5), round(lat, 5)], [round(b_lo, 5), round(lat, 5)]]
                if idx % 2 == 1:
                    seg.reverse()
                rows.extend(seg)
        if len(rows) >= 6 and _poly_len_m(rows) >= 180:
            fields.append({"path": rows})
    return fields


def _fetch_city_osm(bbox: list[float]) -> dict[str, Any]:
    w, s, e, n = bbox
    q = f"""
[out:json][timeout:60];
(
  way["highway"~"^(primary|secondary|tertiary|unclassified|residential|living_street|cycleway|track)$"]({s},{w},{n},{e});
  way["railway"="rail"]["service"!~"^(yard|siding|spur)$"]({s},{w},{n},{e});
  relation["type"="route"]["route"="bus"]({s},{w},{n},{e});
  node["railway"~"^(station|halt)$"]({s},{w},{n},{e});
  node["highway"="bus_stop"]({s},{w},{n},{e});
);
out body;
>;
out skel qt;
"""
    return _query_overpass(q)


def prep_city(city: str) -> Path:
    city_dir = ROOT / city
    meta = json.loads((city_dir / "data/iso/meta.json").read_text(encoding="utf-8"))
    bbox = meta["bbox"]  # [min_lon, min_lat, max_lon, max_lat]
    w, s, e, n = bbox
    print(f"[prep_live] Fetching OSM network for {city} bbox={bbox}...", flush=True)
    osm = _fetch_city_osm(bbox)

    nodes: dict[int, tuple[float, float]] = {}
    ways: dict[int, dict[str, Any]] = {}
    stations: list[dict[str, Any]] = []
    bus_stops: list[dict[str, Any]] = []
    bus_relations: list[dict[str, Any]] = []

    for el in osm.get("elements", []):
        t = el.get("type")
        if t == "node":
            nodes[el["id"]] = (float(el["lon"]), float(el["lat"]))
            tags = el.get("tags") or {}
            if tags.get("railway") in ("station", "halt"):
                stations.append({"name": tags.get("name", "Station"), "lon": round(el["lon"], 5), "lat": round(el["lat"], 5)})
            elif tags.get("highway") == "bus_stop" and tags.get("name"):
                bus_stops.append({"name": tags["name"], "lon": round(el["lon"], 5), "lat": round(el["lat"], 5)})
        elif t == "way":
            ways[el["id"]] = el
        elif t == "relation":
            bus_relations.append(el)

    def _way_line(way_id: int, tol_m: float = 3.5) -> list[list[float]]:
        way = ways.get(way_id)
        if not way:
            return []
        pts = [nodes[nid] for nid in way.get("nodes", []) if nid in nodes]
        # Keep only points inside bbox with small margin
        m = 0.002
        pts = [p for p in pts if (w - m) <= p[0] <= (e + m) and (s - m) <= p[1] <= (n + m)]
        return _simplify_line(pts, tol_m=tol_m)

    cars_major: list[list[list[float]]] = []
    cars_local: list[list[list[float]]] = []
    cycles: list[list[list[float]]] = []
    rurals: list[list[list[float]]] = []
    rails: list[list[list[float]]] = []

    for wid, way in ways.items():
        tags = way.get("tags") or {}
        hw = tags.get("highway")
        rw = tags.get("railway")
        if rw == "rail":
            line = _way_line(wid, tol_m=4.0)
            if len(line) >= 2:
                rails.append(line)
        elif hw in ("primary", "secondary", "tertiary"):
            line = _way_line(wid, tol_m=4.0)
            if len(line) >= 2:
                cars_major.append(line)
        elif hw in ("residential", "living_street"):
            line = _way_line(wid, tol_m=5.0)
            if len(line) >= 2 and _poly_len_m(line) >= 60:
                cars_local.append(line)
                if hw == "living_street" or tags.get("bicycle") in ("yes", "designated"):
                    cycles.append(line)
        elif hw == "cycleway":
            line = _way_line(wid, tol_m=4.0)
            if len(line) >= 2:
                cycles.append(line)
        elif hw in ("track", "unclassified"):
            line = _way_line(wid, tol_m=5.0)
            if len(line) >= 2 and _poly_len_m(line) >= 90:
                rurals.append(line)

    # Extract distinct named bus routes from OSM relations (lines 56, 57, 58, etc.)
    bus_routes_by_ref: dict[str, list[list[list[float]]]] = {}
    for rel in bus_relations:
        tags = rel.get("tags") or {}
        ref = (tags.get("ref") or "").strip()
        if not ref or ref in bus_routes_by_ref:
            continue
        segs: list[list[list[float]]] = []
        for mem in rel.get("members", []):
            if mem.get("type") == "way" and mem.get("role", "") in ("", "forward", "backward"):
                ln = _way_line(mem["ref"], tol_m=5.0)
                if len(ln) >= 2:
                    segs.append(ln)
        chained = _chain_segments(segs, max_gap_m=35.0)
        if chained and _poly_len_m(chained[0]) >= 500:
            bus_routes_by_ref[ref] = chained[:2]

    # Chain and cap each layer for fast browser load
    rail_paths = [p for p in _chain_segments(rails, max_gap_m=30.0) if _poly_len_m(p) >= 400][:4]
    car_major_paths = [p for p in _chain_segments(cars_major, max_gap_m=24.0) if _poly_len_m(p) >= 200][:55]
    car_local_paths = [p for p in _chain_segments(cars_local, max_gap_m=18.0) if _poly_len_m(p) >= 160][:65]
    cycle_paths = [p for p in _chain_segments(cycles, max_gap_m=24.0) if _poly_len_m(p) >= 180][:75]
    rural_paths = [p for p in _chain_segments(rurals, max_gap_m=28.0) if _poly_len_m(p) >= 200][:24]
    farmland_fields = _extract_farmland_rows(city_dir, max_fields=7)

    bus_lines = [
        {"ref": ref, "paths": paths}
        for ref, paths in sorted(bus_routes_by_ref.items())[:10]
    ]

    # City-specific coastal/aerial presets (exact real WGS84 coordinates)
    aerial: dict[str, Any] = {}
    if city == "vlissingen":
        aerial = {
            "paragliders": {
                "enabled": True,
                "count": 5,
                # Nollestrand -> Badstrand dune ridge (SW coast of Vlissingen)
                "ridge": [
                    [3.5498, 51.4545],
                    [3.5558, 51.4514],
                    [3.5612, 51.4488],
                    [3.5665, 51.4463],
                    [3.5712, 51.4442],
                ],
                "min_alt_m": 22.0,
                "max_alt_m": 48.0,
            },
            "hot_air_balloon": {
                "enabled": True,
                # Industrial docks / Buitenhaven east of Kanaal door Walcheren
                "center": [3.5915, 51.4508],
                "drift_x_m": 150.0,
                "drift_y_m": 95.0,
                "alt_m": 95.0,
            },
            "ferry": {
                "name": "Westerschelde Ferry",
                # Vlissingen Buitenhaven ferry terminal heading SW across Westerschelde
                "path": [
                    [3.5960, 51.4426],
                    [3.5935, 51.4396],
                    [3.5880, 51.4355],
                    [3.5800, 51.4305],
                    [3.5700, 51.4250],
                ],
                "headway_min": 30,
            },
        }
    else:
        aerial = {
            "paragliders": {"enabled": False},
            "hot_air_balloon": {"enabled": False},
        }

    # Real NS Intercity / Sprinter corridor cadence (every 30 min both ways on Vlissingen-Middelburg)
    ov_schedule = {
        "rail_lines": [
            {"ref": "IC 2200", "operator": "NS", "headway_min": 30, "offset_min": 4, "speed_kmh": 85},
            {"ref": "SPR", "operator": "NS", "headway_min": 30, "offset_min": 19, "speed_kmh": 72},
        ],
        "bus_lines": [
            {
                "ref": b["ref"],
                "operator": "Connexxion",
                "headway_min": 20 if i < 4 else 30,
                "offset_min": (i * 5) % 20,
                "speed_kmh": 34,
                "paths": b["paths"],
            }
            for i, b in enumerate(bus_lines)
        ],
        "stations": stations[:8],
        "bus_stops": bus_stops[:120],
    }

    payload = {
        "city": city,
        "center": meta["center"],
        "bbox": bbox,
        "roads": {
            "car_major": car_major_paths,
            "car_local": car_local_paths,
            "cycle": cycle_paths,
            "rural": rural_paths,
            "rail": rail_paths,
        },
        "farmland_fields": farmland_fields,
        "ov": ov_schedule,
        "aerial": aerial,
    }

    out_path = city_dir / "data/live/network.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_suffix(".tmp.json")
    tmp.write_text(json.dumps(payload, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, out_path)
    sz_kb = out_path.stat().st_size / 1024.0
    print(
        f"[prep_live] Saved {out_path} ({sz_kb:.1f} KB): "
        f"rail={len(rail_paths)}, bus_lines={len(bus_lines)}, "
        f"car_major={len(car_major_paths)}, car_local={len(car_local_paths)}, "
        f"cycle={len(cycle_paths)}, rural={len(rural_paths)}, fields={len(farmland_fields)}"
    )
    return out_path


def main() -> None:
    targets = sys.argv[1:] or ["all"]
    cities = ["vlissingen", "middelburg"] if "all" in targets else targets
    for c in cities:
        prep_city(c)


if __name__ == "__main__":
    main()
