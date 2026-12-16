# isometric_zeeland — plan

Twee isometrische miniatuurkaarten (Utrecht-stijl, AI-geschilderd) uit open data, in **één repo**:
- **vlissingen/** → viewer voor Vlissingen
- **middelburg/** → viewer voor Middelburg

Repo: `github.com/RobertoTjesse/isometric_zeeland` (public). Lokaal: `~/repos/isometric_zeeland`.

## Randvoorwaarden

- **Volledig onafhankelijk** van eerdere projecten (`palma-330300-viewer`, `tree-canopy-spain`):
  geen imports, links of gedeelde bestanden daaruit. three.js via CDN-importmap (of lokaal gevendord).
- **Taal van de kaarten: Nederlands** (plaats = Zeeland), incl. README.
- **Niets pushen zonder expliciet akkoord** van Roberto.
- Review door een tweede agent (Claude Code / Gemini) op de commits vóór publicatie.
- AI-schilderen met `gemini-nano-banana-3` (Google AI Studio key in `~/.hermes/.env` als
  `GEMINI_API_KEY`; key nooit in de repo of git).

## Databronnen (al binnen)

| Laag | Bron | Locatie |
|---|---|---|
| Gebouwen LoD2.2 (daken + muren) | 3DBAG v2025.09.03 3D Tiles LoD2.2, CC BY 4.0 | bouwinput `data/3dbag/` (48 tegels, 55 MB) → per stad `data/3dbag/` |
| Water, wegen, groen | PDOK BGT OGC API v1, CC0 (EPSG:28992) | bouwinput `data/raw/bgt/*.geojson` |
| Bomen | Bomen Zeeland, ArcGIS FeatureServer/61 (33 928 punten) | bouwinput `data/raw/bomen.geojson` |

Acquisitie: `python3 scripts/fetch_data.py` (stdlib-only, idempotent).
Prep per stad: `~/repos/tree-canopy-spain/.venv/bin/python scripts/prep_iso.py vlissingen|middelburg`
(pyproj + ogr2ogr; clipt op de stads-bbox, vereenvoudigt ~0.8–1.2 m, schrijft `data/iso/`).

| Stad | Bbox WGS84 | RD-bbox | Tegels | Wegen | Groen | Bomen |
|---|---|---|---|---|---|---|
| Vlissingen | 3.5439, 51.4233 → 3.6068, 51.4693 | 26800,383200 → 31300,388200 | 23 | 31 007 | 16 991 | 2 479 |
| Middelburg | 3.5835, 51.4761 → 3.6465, 51.5220 | 29700,389000 → 34200,394000 | 26 | 40 706 | 20 075 | 28 172 |

### Databestandsindeling per stad (`<stad>/data/`)

```
iso/water.geojson    {k: zee|haven|kanaal|gracht|vijver|water}
iso/roads.geojson    {k: motorway|trunk|primary|road|service|parking|ped|steps|cycle|path|rail}
iso/landuse.geojson  {k: grass|forest|scrub|orchard|farmland|sand|green}
iso/land.geojson     bbox-rechthoek (grondplaat)
iso/trees.json       [[lon, lat, h], ...]   (h = deterministische schatting 4.5–10 m; bron heeft geen hoogte)
iso/meta.json        bbox, center, n_trees, n_tiles
3dbag/tiles/*.glb    de 3DBAG-tegels die de stad dekken
3dbag/tiles.json     manifest [{file, uri, lon, lat, w, h}]
```

### 3DBAG 3D Tiles — feiten die de front-end moet kennen

- 3D Tiles 1.1, `.glb`-bladeren, geen `transform` op nodes. Elke glb heeft **één node met `matrix`**
  die lokaal gequantiseerde posities naar ECEF brengt (kolom-major; translatie bv.
  `(3972330, 4967182.5, -250295.6)`). Volgorde: `v_ecef = rotX(+90°) · node.matrix · v_local`, dan
  ECEF → ENU rond de kaart-origin. Eindvorm: `final = ENU · TILT(rotX 90°) · node.matrixWorld`.
- Extensies: `EXT_meshopt_compression` (→ `GLTFLoader.setMeshoptDecoder(MeshoptDecoder)` uit
  `three/addons/libs/meshopt_decoder.module.js`) en `KHR_mesh_quantization`.
- Attributen: `POSITION` (genorm. int16), `NORMAL`, `_FEATURE_ID_0` (per-pand id → kleur per pand).
- Hoogte is NAP/ellipsoïde (geoid ≈ +42 m): na ENU het grondniveau nulpunt-kalibreren (mediaan van
  de laagste punten) zodat het grondvlak op z ≈ 0 valt.
- Tegels zijn 0.6–4.8 km; overlappen niet in oppervlak.

## Fasen

1. ~~Data-acquisitie~~ — klaar (3DBAG 48 tegels, BGT 7 lagen, 33 928 bomen).
2. ~~Prep per stad~~ — klaar (`vlissingen/`, `middelburg/` hierboven).
3. **3D-pagina's** (Claude Code, sr. programmeur) — per stad `index.html` + `iso.js` (three.js,
   orthografische iso-camera azimut −45°, elevatie 35.264°, Z-up; pannen/zoomen/45°-roteren, PNG-export,
   lagen bomen/randen/schaduwen), laden van de 3DBAG-glb's + BGT-lagen, warm palet a la Utrecht,
   hero-render `docs/hero.png`. Daarnaast een root `index.html` die naar beide viewers linkt.
4. **Review** — Claude Code reviewt de commits (data-prep + pagina's) vóór verder werk.
5. **Schilderpass** — vaste iso-camera, tegels 2048×2048 px met 256 px overlap renderen, per tegel
   `gemini-nano-banana-3` ("repaint als illustratie, verplaats niets"), **eerst 1–2 proeftegels tonen**,
   daarna de rest; stikken + tegelpiramide → statische painted viewer (geen key nodig).
6. **Publiceren** — pas na akkoord: pushen, GitHub Pages aanzetten, live URL verifiëren.

## Palma de Mallorca (zelfde proces, daarna)

- Repo: `github.com/RobertoTjesse/isometric_palma` (public, gevuld: `isometric.html`, `iso/iso.js`,
  `data/lod2/` 470 glb, `data/iso/`, hero, Spaanse README; standalone getest).
- Zelfde schilderpass met `gemini-nano-banana-3`; **extra aandacht voor de kathedraal (La Seu)**:
  eigen close-up render + aparte schilderpass met referentiebeeld (zoals Utrecht met de Domtoren).

## Verificatie

- Data: aantallen per laag ✓; prep herhaalbaar ✓.
- Pagina's: in een echte browser — canvas gerenderd, laad-overlay weg, 0 console-errors, screenshot
  bekijken; hero-PNG in chat.
- Gepubliceerd: Pages-URL + Range-check op de tiles.
