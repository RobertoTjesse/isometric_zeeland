#!/usr/bin/env python3
"""Acquire open geodata for the Vlissingen + Middelburg isometric 3D scene.

Sources:
  3DBAG LoD2.2 3D Tiles (CC BY 4.0)   -> data/3dbag/tiles/*.glb  (real roofs + walls)
  PDOK BGT OGC API v1 (CC0)            -> data/raw/bgt/<layer>.geojson (water, wegdeel, groen)
  Bomen Zeeland (ArcGIS FeatureServer) -> data/raw/bomen.geojson

Reproducible:  python3 scripts/fetch_data.py [--tiles-only|--bgt-only|--trees-only]
All RD coordinates are EPSG:28992 (3DBAG glb are RD+NAP via the tile node matrix, ECEF).
"""
import json, math, os, sys, time, urllib.request, urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
TILES = os.path.join(ROOT, "data", "3dbag")

# page bbox in WGS84 (covers Vlissingen [3.545..3.605] and Middelburg [3.588..3.648] + margin)
LON0, LAT0, LON1, LAT1 = 3.536, 51.418, 3.655, 51.523
# acquisition bbox in RD New (widened so rotated RD corners strictly enclose WGS84 bbox)
XMIN, YMIN, XMAX, YMAX = 26000, 382200, 35000, 395000

UA = {"User-Agent": "zeeland-isometric/1.0 (open data, research)"}

def dump_json_atomic(obj, dst, **kwargs):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".part"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, **kwargs)
    os.replace(tmp, dst)

def get(url, timeout=120, retries=4):
    last = None
    for a in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            return urllib.request.urlopen(req, timeout=timeout)
        except Exception as e:  # noqa
            last = e
            time.sleep(2 * (a + 1))
    raise last

def get_json(url, timeout=120):
    with get(url, timeout) as r:
        return json.load(r)

def save(url, dst, timeout=180):
    if os.path.exists(dst) and os.path.getsize(dst) > 1000:
        return os.path.getsize(dst)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".part"
    with get(url, timeout) as r, open(tmp, "wb") as f:
        while True:
            b = r.read(1 << 16)
            if not b:
                break
            f.write(b)
    os.replace(tmp, dst)
    return os.path.getsize(dst)

# --------------------------------------------------------------------------- 3DBAG
TILESET = "tileset.json"
BASE = "https://3dbag.fsn1.your-objectstorage.com/v20250903/cesium3dtiles/lod22/"

def ecef_center_to_lonlat(x, y, z):
    a, f, e2 = 6378137.0, 1 / 298.257223563, (1 / 298.257223563) * (2 - 1 / 298.257223563)
    lon = math.degrees(math.atan2(y, x)); p = math.hypot(x, y); lat = math.atan2(z, p * (1 - e2))
    for _ in range(6):
        N = a / math.sqrt(1 - e2 * math.sin(lat) ** 2)
        lat = math.atan2(z + e2 * N * math.sin(lat), p)
    return lon, math.degrees(lat)

def norm(v):
    return math.sqrt(sum(t * t for t in v))

def fetch_3dbag():
    os.makedirs(os.path.join(TILES, "tiles"), exist_ok=True)
    cache = os.path.join(TILES, "_tilesets")
    os.makedirs(cache, exist_ok=True)

    def load_ts(uri):
        fn = os.path.join(cache, uri.replace("/", "_"))
        if not os.path.exists(fn) or os.path.getsize(fn) < 100:
            save(BASE + uri, fn)
        with open(fn, encoding="utf-8") as f:
            return json.load(f)

    leaves = []

    def walk(n):
        c = n.get("content")
        kids = n.get("children", [])
        uri = c.get("uri", "") if c else ""
        if uri.endswith(".glb") and not kids:
            box = n["boundingVolume"]["box"]
            lon, lat = ecef_center_to_lonlat(*box[:3])
            leaves.append(dict(uri=uri, lon=lon, lat=lat,
                               w=2 * norm(box[3:6]), h=2 * norm(box[6:9])))
        elif uri.endswith(".json"):
            walk(load_ts(uri)["root"])  # walk() recurses into root.children itself
        for ch in kids:
            walk(ch)

    ts = load_ts(TILESET)
    walk(ts["root"])
    os.makedirs(cache, exist_ok=True)
    dump_json_atomic(ts, os.path.join(cache, "root.json"))

    def inside(l):
        # Rectangle overlap using actual tile footprint (levels 6-7 span 2.5-5 km)
        half_lat = (l["h"] / 2.0) / 111320.0
        half_lon = (l["w"] / 2.0) / (111320.0 * math.cos(math.radians(l["lat"])))
        m = 0.002
        return (
            l["lon"] + half_lon >= LON0 - m
            and l["lon"] - half_lon <= LON1 + m
            and l["lat"] + half_lat >= LAT0 - m
            and l["lat"] - half_lat <= LAT1 + m
        )

    sel = [l for l in leaves if inside(l)]
    print(f"3dbag: {len(leaves)} leaf tiles in NL, {len(sel)} in bbox", flush=True)
    manifest, total = [], 0
    for k, l in enumerate(sel):
        name = l["uri"].replace("/", "_")
        dst = os.path.join(TILES, "tiles", name)
        sz = save(BASE + l["uri"], dst)
        total += sz
        manifest.append(dict(file=name, uri=l["uri"], lon=round(l["lon"], 5), lat=round(l["lat"], 5),
                             w=round(l["w"], 1), h=round(l["h"], 1)))
        if k % 10 == 0:
            print(f"  {k+1}/{len(sel)} {name} {sz//1024} KB", flush=True)
    dump_json_atomic(manifest, os.path.join(TILES, "tiles.json"))
    print(f"3dbag: {len(manifest)} glb tiles, {total/1e6:.1f} MB", flush=True)
    return len(manifest)

# --------------------------------------------------------------------------- BGT
BGT = "https://api.pdok.nl/kadaster/bgt/ogc/v1/collections"
CRS = "http://www.opengis.net/def/crs/EPSG/0/28992"
LAYERS = ["waterdeel", "ondersteunendwaterdeel", "wegdeel", "ondersteunendwegdeel",
          "overbruggingsdeel", "begroeidterreindeel", "onbegroeidterreindeel"]

def fetch_bgt():
    out = os.path.join(RAW, "bgt"); os.makedirs(out, exist_ok=True)
    counts = {}
    for layer in LAYERS:
        dst = os.path.join(out, f"{layer}.geojson")
        if os.path.exists(dst) and os.path.getsize(dst) > 200:
            with open(dst, encoding="utf-8") as f:
                feats = json.load(f).get("features", [])
            counts[layer] = len(feats); print("bgt skip", layer, len(feats), flush=True); continue
        url = (f"{BGT}/{layer}/items?bbox={XMIN},{YMIN},{XMAX},{YMAX}")
        url += f"&bbox-crs={urllib.parse.quote(CRS, safe='')}&crs={urllib.parse.quote(CRS, safe='')}&limit=1000&f=json"
        feats, page = [], 0
        while url:
            d = get_json(url, timeout=180)
            fs = d.get("features", [])
            feats += fs; page += 1
            url = None
            for l in d.get("links", []):
                if l.get("rel") == "next":
                    url = l.get("href")
            if page % 5 == 0:
                print(f"  bgt {layer} page {page} total {len(feats)}", flush=True)
            if page > 2000:
                print("  ! page cap", layer); break
        dump_json_atomic({"type": "FeatureCollection", "features": feats}, dst)
        counts[layer] = len(feats)
        print(f"bgt {layer}: {len(feats)} features ({page} pages)", flush=True)
    return counts

# --------------------------------------------------------------------------- trees
BOMEN = ("https://services.arcgis.com/zmBQLV64TsFvEpV0/ArcGIS/rest/services/"
         "Bomen_zeeland/FeatureServer/61/query")

def fetch_trees():
    dst = os.path.join(RAW, "bomen.geojson")
    if os.path.exists(dst) and os.path.getsize(dst) > 2000:
        with open(dst, encoding="utf-8") as f:
            n = len(json.load(f)["features"])
        print("bomen skip", flush=True); return n
    # Let op: de Bomen_zeeland-laag (FeatureServer/61) heeft alleen de velden FID + gemeente —
    # geen hoogte, kroon of soort. De hoogte in trees.json is daarom een deterministische schatting.
    feats, offset = [], 0
    while True:
        q = (f"?where=1%3D1&geometry={XMIN},{YMIN},{XMAX},{YMAX}"
             f"&geometryType=esriGeometryEnvelope&inSR=28992&spatialRel=esriSpatialRelIntersects"
             f"&outFields=gemeente&returnGeometry=true&outSR=28992&f=json"
             f"&resultRecordCount=2000&resultOffset={offset}")
        d = get_json(BOMEN + q)
        if "error" in d:
            print("bomen error", json.dumps(d["error"])[:200]); break
        fs = d.get("features", [])
        for f in fs:
            g = f.get("geometry") or {}
            if "x" not in g:
                continue
            feats.append({"type": "Feature", "properties": {"gemeente": (f.get("attributes") or {}).get("gemeente")},
                          "geometry": {"type": "Point", "coordinates": [round(g["x"], 2), round(g["y"], 2)]}})
        print("  bomen", offset, len(feats), flush=True)
        if not d.get("exceededTransferLimit") or not fs:
            break
        offset += len(fs)
        if offset > 200000:
            break
    dump_json_atomic({"type": "FeatureCollection", "features": feats}, dst)
    print("bomen saved", len(feats), flush=True)
    return len(feats)

def main():
    os.makedirs(RAW, exist_ok=True)
    only = sys.argv[1:] or ["all"]
    res = {}
    if "all" in only or "--tiles-only" in only:
        res["3dbag_tiles"] = fetch_3dbag()
    if "all" in only or "--bgt-only" in only:
        res["bgt"] = fetch_bgt()
    if "all" in only or "--trees-only" in only:
        res["bomen"] = fetch_trees()
    meta_path = os.path.join(RAW, "acquisition_meta.json")
    if os.path.exists(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
    else:
        meta = {}
    meta.update(res)
    meta.update({"bbox_rd": [XMIN, YMIN, XMAX, YMAX], "bbox_wgs84": [LON0, LAT0, LON1, LAT1],
                 "sources": {"3dbag": "v2025.09.03 LoD2.2 3D Tiles, CC BY 4.0",
                             "bgt": "PDOK BGT OGC API v1, CC0",
                             "bomen": "Bomen Zeeland ArcGIS FeatureServer/61"}})
    dump_json_atomic(meta, meta_path, indent=1)
    print("DONE", json.dumps(res)[:400])

if __name__ == "__main__":
    main()
