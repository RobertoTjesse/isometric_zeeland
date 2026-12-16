# isometric_zeeland

Isometrische 3D-miniatuurkaarten uit open data voor twee Zeeuwse steden, elk als eigen viewer:

| Stad | Map | Data |
|---|---|---|
| Vlissingen | `vlissingen/index.html` (volgt) | `vlissingen/data/` |
| Middelburg | `middelburg/index.html` (volgt) | `middelburg/data/` |

De 3D-viewers worden gebouwd op de voorbereide data in `data/iso/` en de 3DBAG LoD 2.2-tegels in
`data/3dbag/`. Daarna volgt optioneel een "geschilderde" versie (AI-hertekende tegels) met een
statische viewer.

## Bronnen en licenties

| Laag | Bron | Licentie |
|---|---|---|
| Gebouwen LoD 2.2 (daken + muren) — 48 tegels | [3DBAG](https://3dbag.nl) v2025.09.03, 3D Tiles LoD 2.2 | CC BY 4.0 — "3DBAG by the 3D geoinformation research group and 3DGI is licensed under CC BY 4.0" |
| Water, wegen, bruggen, groen, onbegroeid terrein | [PDOK BGT](https://www.pdok.nl) OGC API v1 (EPSG:28992) | CC0 1.0 |
| Bomen (punten, 33 928 in het studiegebied) | Bomen Zeeland, ArcGIS FeatureServer (zie `scripts/fetch_data.py`) | open data provincie Zeeland — zie de bronpagina |

De bron `Bomen_zeeland` levert alleen puntlocaties (en gemeente); hoogte/kroon/soort zitten niet in de
laag. De hoogte in `trees.json` is daarom een deterministische schatting van 4,5–10 m.

## Databestandsindeling per stad (`<stad>/data/`)

```
iso/water.geojson    {k: zee|haven|kanaal|gracht|vijver|water}
iso/roads.geojson    {k: motorway|trunk|primary|road|service|parking|ped|steps|cycle|path|rail}
iso/bridges.geojson  {k: bridge, z: -1..2}   (BGT overbruggingsdeel, alleen dekken; z = relatieve hoogteligging)
iso/landuse.geojson  {k: grass|forest|scrub|orchard|farmland|sand|green}
iso/land.geojson     bbox-rechthoek (grondplaat)
iso/trees.json       [[lon, lat, h], ...]
iso/meta.json        bbox, center, n_trees, n_tiles
3dbag/tiles/*.glb    de 3DBAG-tegels die de stad dekken
3dbag/tiles.json     manifest [{file, uri, lon, lat, w, h}]
```

Coördinaten in de GeoJSON zijn WGS84 (graderen, 5 decimalen); de BGT-bron is EPSG:28992 (RD New).
Alleen actuele BGT-objecten (`status = bestaand`, `eind_registratie` leeg) zijn meegenomen.

| Stad | Bbox WGS84 | Tegels | Wegvlakken | Groen/landuse | Bomen |
|---|---|---|---|---|---|
| Vlissingen | 3.5439, 51.4233 → 3.6068, 51.4693 | 23 | 13 717 | 8 058 | 2 479 |
| Middelburg | 3.5835, 51.4761 → 3.6465, 51.5220 | 26 | 15 564 | 10 545 | 28 172 |

## Data opnieuw opbouwen

Vereist: Python 3.10+ met `pyproj`, en GDAL (`ogr2ogr`) voor de prep.

```bash
python3 scripts/fetch_data.py                     # 3DBAG-tegels + BGT + bomen -> data/ (bouwinput)
python3 scripts/prep_iso.py vlissingen            # -> vlissingen/data/
python3 scripts/prep_iso.py middelburg            # -> middelburg/data/
```

`fetch_data.py` gebruikt alleen de Python-standaardbibliotheek en slaat bestaande bestanden over.
De bouwinput (`data/raw/`, `data/3dbag/`) staat niet in git.

## Technische notities bij de 3DBAG-tegels

- 3D Tiles 1.1, `.glb`-bladeren zonder `transform`; elke glb heeft één node met een `matrix` die
  lokaal gequantiseerde posities naar ECEF brengt (kolom-major).
  Volgorde: `v_ecef = rotX(+90°) · node.matrix · v_local`, dan ECEF → lokaal ENU rond de kaart-origin
  (`final = ENU · TILT(rotX 90°) · node.matrixWorld`).
- Benodigde glTF-extensies: `EXT_meshopt_compression` (MeshoptDecoder) en `KHR_mesh_quantization`.
- Attributen: `POSITION`, `NORMAL`, `_FEATURE_ID_0` (per-pand id, bruikbaar voor kleur per pand).
- De glb-coördinaten zijn RD+NAP (ECEF); de hoogte bevat de geoid-offset (~ +42 m) en het echte
  maaiveldniveau (polders onder NAP, duinen/dijken erboven). De viewer moet het grondvlak daarop
  kalibreren — bij voorkeur per pand de onderkant op het vlakke BGT-grondvlak zetten.
- Tegelgroottes lopen van ~0,6 km (niveau 9) tot ~4,8 km (niveau 6).

## Licentie

Code: MIT (zie `LICENSE`). De data houden hun eigen licenties (zie de tabel hierboven); bij hergebruik
van de kaart moeten de 3DBAG-vermelding (CC BY 4.0) en de bronvermeldingen behouden blijven.
