#!/usr/bin/env python3
"""Prepare compact layers for one viewer of isometric_zeeland (vlissingen | middelburg).

Inputs (build inputs, gitignored, fetched by scripts/fetch_data.py, bbox covers both cities):
  data/raw/bgt/*.geojson (PDOK BGT, EPSG:28992)
  data/raw/bomen.geojson (Bomen Zeeland, EPSG:28992)
  data/3dbag/tiles/*.glb + data/3dbag/tiles.json (3DBAG LoD2.2 3D Tiles)

Outputs for the chosen city -> <city>/data/:
  iso/water.geojson    {k: zee|haven|kanaal|gracht|vijver|water}
  iso/roads.geojson    {k: motorway|trunk|primary|road|service|parking|ped|steps|cycle|path|rail}
  iso/landuse.geojson  {k: grass|forest|scrub|orchard|farmland|sand|green}
  iso/land.geojson     bbox rectangle (ground plate)
  iso/trees.json       [[lon, lat, h], ...]
  iso/meta.json        bbox, center, counts, tile manifest pointer
  3dbag/tiles/*.glb    only the 3DBAG tiles that cover this city
  3dbag/tiles.json     manifest [{file, uri, lon, lat}]

Run (needs pyproj + GDAL/ogr2ogr):
  ~/repos/tree-canopy-spain/.venv/bin/python scripts/prep_iso.py vlissingen
  ~/repos/tree-canopy-spain/.venv/bin/python scripts/prep_iso.py middelburg
"""
import json, math, os, shutil, subprocess, sys
from collections import Counter

from pyproj import Transformer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
TILES_SRC = os.path.join(ROOT, "data", "3dbag")
TMP = os.path.expanduser("~/.hermes/cache/scratch/zee_prep")

CITIES = {
    "vlissingen": {"rd": (26800, 383080, 31300, 388320),
                   "wgs84": (3.5439, 51.4233, 3.6068, 51.4693)},
    "middelburg": {"rd": (29700, 388890, 34200, 394110),
                   "wgs84": (3.5835, 51.4761, 3.6465, 51.5220)},
}

TR = Transformer.from_crs("EPSG:28992", "EPSG:4326", always_xy=True)


# --------------------------------------------------------------------------- helpers
def iter_polys(geom):
    if geom is None:
        return
    t = geom["type"]
    if t == "Polygon":
        yield geom["coordinates"]
    elif t == "MultiPolygon":
        yield from geom["coordinates"]


def rnd(coords, nd=5):
    if isinstance(coords[0], (int, float)):
        return [round(coords[0], nd), round(coords[1], nd)]
    return [rnd(c, nd) for c in coords]


def write_fc(path, features):
    with open(path, "w") as f:
        json.dump({"type": "FeatureCollection", "features": features}, f, separators=(",", ":"))
    print(f"  -> {os.path.relpath(path, ROOT)}: {len(features)} features, {os.path.getsize(path)//1024} KB",
          flush=True)


class Prep:
    def __init__(self, city):
        self.city = city
        cfg = CITIES[city]
        self.xmin, self.ymin, self.xmax, self.ymax = cfg["rd"]
        self.lon0, self.lat0, self.lon1, self.lat1 = cfg["wgs84"]
        self.out_iso = os.path.join(ROOT, city, "data", "iso")
        self.out_tiles = os.path.join(ROOT, city, "data", "3dbag")
        os.makedirs(self.out_iso, exist_ok=True)
        os.makedirs(self.out_tiles, exist_ok=True)
        os.makedirs(TMP, exist_ok=True)
        self.m_lat = 111320.0
        self.m_lon = 111320.0 * math.cos(math.radians((self.lat0 + self.lat1) / 2))

    def ring_area_m2(self, ring):
        a = 0.0
        for i in range(len(ring) - 1):
            a += ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1]
        return abs(a) * 0.5 * self.m_lon * self.m_lat

    def inside(self, lon, lat, m=0.0):
        return (self.lon0 - m <= lon <= self.lon1 + m) and (self.lat0 - m <= lat <= self.lat1 + m)

    def ogr(self, layer, tol, fields, where="eind_registratie IS NULL AND status = 'bestaand'"):
        """clip to the city bbox + simplify (m) + reproject raw BGT layer to a temp GeoJSON.
        PDOK BGT OGC API levert ook historische (beëindigde) objecten; die filteren we uit."""
        src = os.path.join(RAW, "bgt", layer + ".geojson")
        if not os.path.exists(src):
            print("  ! missing raw layer", layer); return []
        dst = os.path.join(TMP, f"{self.city}_{layer}.geojson")
        if os.path.exists(dst):
            os.remove(dst)  # anders faalt -overwrite op de GeoJSON-driver
        cmd = ["ogr2ogr", "-f", "GeoJSON", "-overwrite",
               "-s_srs", "EPSG:28992", "-t_srs", "EPSG:4326",
               "-simplify", str(tol),
               "-clipsrc", str(self.xmin), str(self.ymin), str(self.xmax), str(self.ymax),
               "-select", fields]
        if where:
            cmd += ["-where", where]
        cmd += ["-lco", "COORDINATE_PRECISION=5", dst, src]
        subprocess.run(cmd, check=True)
        return json.load(open(dst)).get("features", [])

    def emit_polys(self, out, feats, keyfn, min_area):
        cnt = Counter()
        for f in feats:
            p = f["properties"] or {}
            k = keyfn(p)
            if not k:
                cnt[f"skip:{list(p.values())[0] if p else '?'}"] += 1
                continue
            if k.startswith("skip"):
                cnt[k] += 1
                continue
            for rings in iter_polys(f.get("geometry")):
                if not rings or not rings[0]:
                    continue
                if self.ring_area_m2(rings[0]) < min_area:
                    cnt["tiny"] += 1
                    continue
                out.append({"type": "Feature", "properties": {"k": k},
                            "geometry": {"type": "Polygon", "coordinates": rnd(rings)}})
                cnt[k] += 1
        return cnt

    # ------------------------------------------------------------------ layers
    def water(self):
        print("water...", flush=True)
        out = []
        def key(p):
            t, pt = p.get("type"), p.get("plus_type")
            if t == "zee": return "zee"
            if t == "waterloop":
                return "kanaal" if pt == "kanaal" else "skip:waterloop"
            if pt == "haven": return "haven"
            if pt == "gracht": return "gracht"
            if pt == "kanaal": return "kanaal"
            if pt in ("meer, plas, ven, vijver",): return "vijver"
            if t == "watervlakte": return "water"
            return "skip:other"
        cnt = self.emit_polys(out, self.ogr("waterdeel", 0.8, "type,plus_type"), key, 25)
        print("  water:", dict(cnt.most_common(8)), flush=True)
        write_fc(os.path.join(self.out_iso, "water.geojson"), out)

    def roads(self):
        print("roads...", flush=True)
        WEG = {"rijbaan autosnelweg": "motorway", "rijbaan autoweg": "trunk",
               "rijbaan regionale weg": "primary", "rijbaan lokale weg": "road",
               "inrit": "service", "parkeervlak": "parking",
               "voetpad": "ped", "voetpad op trap": "steps", "fietspad": "cycle",
               "fietsstraat": "cycle", "ruiterpad": "path", "spoorbaan": "rail",
               "busbaan": "primary"}
        out, cnt = [], Counter()
        # alleen wegdeel; 'ondersteunendwegdeel' is vrijwel volledig berm/verkeerseiland
        def key(p):
            k = WEG.get(p.get("functie"))
            return k or f"skip:wegdeel:{p.get('functie')}"
        cnt.update(self.emit_polys(out, self.ogr("wegdeel", 0.8, "functie"), key, 6))
        print("  roads:", dict(cnt.most_common(14)), flush=True)
        write_fc(os.path.join(self.out_iso, "roads.geojson"), out)

    def landuse(self):
        print("landuse...", flush=True)
        # BGT: begroeidterreindeel / onbegroeidterreindeel dragen 'fysiek_voorkomen' (niet 'klasse')
        GREEN = {"groenvoorziening": "green", "grasland overig": "grass", "grasland agrarisch": "grass",
                 "bouwland": "farmland", "akkerbouw": "farmland", "bloembollen": "farmland",
                 "loofbos": "forest", "gemengd bos": "forest", "naaldbos": "forest",
                 "bosplantsoen": "forest", "houtwal": "forest", "bos": "forest",
                 "struiken": "scrub", "rietland": "scrub", "duin": "sand",
                 "fruitteelt": "orchard", "boomgaard": "orchard", "transitie": "grass"}
        SAND = {"zand": "sand", "open zand": "sand", "strand": "sand", "slik": "sand",
                "drijfzand": "sand", "duin": "sand"}
        out, cnt = [], Counter()
        def kg(p):
            k = GREEN.get(p.get("fysiek_voorkomen") or p.get("klasse"))
            return k or f"skip:green:{p.get('fysiek_voorkomen') or p.get('klasse')}"
        cnt.update(self.emit_polys(out, self.ogr("begroeidterreindeel", 1.2, "fysiek_voorkomen"), kg, 40))
        def ks(p):
            k = SAND.get(p.get("fysiek_voorkomen") or p.get("klasse"))
            return k or f"skip:bare:{p.get('fysiek_voorkomen') or p.get('klasse')}"
        cnt.update(self.emit_polys(out, self.ogr("onbegroeidterreindeel", 1.2, "fysiek_voorkomen"), ks, 40))
        print("  landuse:", dict(cnt.most_common(14)), flush=True)
        write_fc(os.path.join(self.out_iso, "landuse.geojson"), out)

    def bridges(self):
        print("bridges...", flush=True)
        out = []
        def key(p):
            if p.get("type_overbruggingsdeel") != "dek":
                return f"skip:overbrugging:{p.get('type_overbruggingsdeel')}"
            return "bridge"
        feats = self.ogr("overbruggingsdeel", 0.8, "type_overbruggingsdeel,relatieve_hoogteligging")
        cnt = Counter()
        for f in feats:
            p = f["properties"] or {}
            k = key(p)
            if k.startswith("skip"):
                cnt[k] += 1; continue
            z = p.get("relatieve_hoogteligging")
            z = int(z) if z is not None else 1
            for rings in iter_polys(f.get("geometry")):
                if not rings or not rings[0]:
                    continue
                if self.ring_area_m2(rings[0]) < 6:
                    continue
                out.append({"type": "Feature", "properties": {"k": "bridge", "z": z},
                            "geometry": {"type": "Polygon", "coordinates": rnd(rings)}})
                cnt["bridge"] += 1
        print("  bridges:", dict(cnt.most_common(6)), flush=True)
        write_fc(os.path.join(self.out_iso, "bridges.geojson"), out)

    def land(self):
        # grondplaat = het RD-clipvenster (iets gedraaid t.o.v. noord), in WGS84
        r = [TR.transform(x, y) for x, y in ((self.xmin, self.ymin), (self.xmax, self.ymin),
                                             (self.xmax, self.ymax), (self.xmin, self.ymax),
                                             (self.xmin, self.ymin))]
        r = [[round(lo, 5), round(la, 5)] for lo, la in r]
        write_fc(os.path.join(self.out_iso, "land.geojson"),
                 [{"type": "Feature", "properties": {"k": "land"},
                   "geometry": {"type": "Polygon", "coordinates": [r]}}])

    def trees(self):
        print("trees...", flush=True)
        src = os.path.join(RAW, "bomen.geojson")
        d = json.load(open(src)) if os.path.exists(src) else {"features": []}
        out = []
        for f in d.get("features", []):
            x, y = f["geometry"]["coordinates"][:2]
            lon, lat = TR.transform(x, y)
            if not self.inside(lon, lat):
                continue
            h = 4.5 + 5.5 * self.hash01(x, y, 7)  # geen hoogte in de bron: deterministische 4.5–10 m
            out.append([round(lon, 5), round(lat, 5), round(h, 1)])
        json.dump(out, open(os.path.join(self.out_iso, "trees.json"), "w"), separators=(",", ":"))
        print(f"  -> trees.json: {len(out)} trees, {os.path.getsize(os.path.join(self.out_iso, 'trees.json'))//1024} KB",
              flush=True)
        return len(out)

    @staticmethod
    def hash01(x, y, s=0):
        h = (int(x * 1000) * 374761393 + int(y * 1000) * 668265263 + s * 2246822519) & 0xFFFFFFFF
        h = ((h ^ (h >> 13)) * 1274126177) & 0xFFFFFFFF
        return ((h ^ (h >> 16)) & 0xFFFFFF) / float(0x1000000)

    def tiles(self):
        print("tiles...", flush=True)
        man = json.load(open(os.path.join(TILES_SRC, "tiles.json")))
        # selecteer op intersectie van de tegel-box (niet alleen het middelpunt): tegels zijn 0.6–4.8 km
        sel = []
        for t in man:
            hw = t.get("w", 0) / 2.0
            hh = t.get("h", 0) / 2.0
            dlon = hw / (111320.0 * math.cos(math.radians(t["lat"])))
            dlat = hh / 111320.0
            if (t["lon"] + dlon >= self.lon0 and t["lon"] - dlon <= self.lon1
                    and t["lat"] + dlat >= self.lat0 and t["lat"] - dlat <= self.lat1):
                sel.append(t)
        dst_tiles = os.path.join(self.out_tiles, "tiles")
        os.makedirs(dst_tiles, exist_ok=True)
        # verwijder eerder gekopieerde tegels die niet meer geselecteerd zijn
        keep = {t["file"] for t in sel}
        for fn in os.listdir(dst_tiles):
            if fn not in keep:
                os.remove(os.path.join(dst_tiles, fn))
        total = 0
        for t in sel:
            src = os.path.join(TILES_SRC, "tiles", t["file"])
            dst = os.path.join(dst_tiles, t["file"])
            if not os.path.exists(dst):
                shutil.copy2(src, dst)
            total += os.path.getsize(dst)
        json.dump(sel, open(os.path.join(self.out_tiles, "tiles.json"), "w"))
        print(f"  -> {len(sel)} tiles, {total/1e6:.1f} MB", flush=True)
        return len(sel)

    def run(self):
        print(f"=== {self.city} ===", flush=True)
        self.water()
        self.roads()
        self.bridges()
        self.landuse()
        self.land()
        nt = self.trees()
        ntl = self.tiles()
        meta = {"city": self.city, "bbox": [self.lon0, self.lat0, self.lon1, self.lat1],
                "center": [(self.lon0 + self.lon1) / 2, (self.lat0 + self.lat1) / 2],
                "n_trees": nt, "n_tiles": ntl,
                "tiles_manifest": "data/3dbag/tiles.json",
                "sources": {"3dbag": "v2025.09.03 LoD2.2 (CC BY 4.0)", "bgt": "PDOK BGT (CC0)",
                            "bomen": "Bomen Zeeland"}}
        json.dump(meta, open(os.path.join(self.out_iso, "meta.json"), "w"), indent=1)
        print("meta.json written", flush=True)


def main():
    city = sys.argv[1] if len(sys.argv) > 1 else None
    if city not in CITIES:
        print("usage: prep_iso.py <vlissingen|middelburg>"); sys.exit(2)
    Prep(city).run()


if __name__ == "__main__":
    main()
