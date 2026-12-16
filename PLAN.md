# isometric_zeeland — plan

Isometrische miniatuurkaart (Utrecht-stijl, AI-geschilderd) van **Vlissingen + Middelburg**, uit open data.
Repo: `github.com/RobertoTjesse/isometric_zeeland` (public). Lokaal: `~/repos/isometric_zeeland`.

## Randvoorwaarden

- **Volledig onafhankelijk**: geen imports, links of gedeelde bestanden uit `palma-330300-viewer`,
  `tree-canopy-spain` of enig ander project. three.js komt van een CDN-importmap (of een lokaal
  gevendorde kopie in deze repo) — geen code uit andere repo's.
- **Taal van de kaart: Nederlands** (plaats = Zeeland), incl. README.
- **Niets pushen zonder expliciet akkoord** van Roberto; werk lokaal op een branch, commit lokaal.
- Review door een tweede agent (Claude Code) op de commit vóór publicatie.
- AI-schilderen met `gemini-nano-banana-3` (Google AI Studio key staat in `~/.hermes/.env` als
  `GEMINI_API_KEY`; de key komt niet in de repo of in git).

## Databronnen

| Laag | Bron | Bestand |
|---|---|---|
| Gebouwen LoD2.2 (daken + muren) | 3DBAG v2025.09.03 3D Tiles LoD2.2, CC BY 4.0 | `data/3dbag/tiles/*.glb` (48 tegels, 55 MB) + `data/3dbag/tiles.json` |
| Water, wegen, groen, verharding | PDOK BGT OGC API v1, CC0 (EPSG:28992) | `data/raw/bgt/*.geojson` |
| Bomen | Bomen Zeeland, ArcGIS FeatureServer/61 | `data/raw/bomen.geojson` |

Acquisitie: `python3 scripts/fetch_data.py` (stdlib-only; idempotent, slaat bestaande bestanden over).
BBox: WGS84 `3.536, 51.418 → 3.655, 51.523`; RD `26400, 382200 → 34600, 395000`.
Kerngebieden: Vlissingen rond RD (28876, 385225), Middelburg rond RD (31881, 391495).

### 3DBAG 3D Tiles — feiten die de front-end moet kennen

- `tileset.json` is 3D Tiles 1.1 met externe tilesets (`tileset-5-*.json`) en `.glb`-bladeren
  (`t/7/112/256.glb`, niveau 6–9, tegelgrootte 0.6–4.8 km). Geen `transform` op de nodes.
- Elke glb heeft **één node met een `matrix`** die de lokaal gequantiseerde posities naar ECEF brengt
  (kolom-major; translatie voorbeeld `(3972330, 4967182.5, -250295.6)`).
  Volgorde (3D Tiles spec): `v_ecef = rotX(+90°) · node.matrix · v_local`, dan ECEF → ENU rond de
  kaart-origin. Eindvorm: `final = ENU · TILT(rotX 90°) · node.matrixWorld`.
- Vereiste glTF-extensies: `EXT_meshopt_compression` (→ `GLTFLoader.setMeshoptDecoder(MeshoptDecoder)`
  uit `three/addons/libs/meshopt_decoder.module.js`) en `KHR_mesh_quantization`.
- Attributen: `POSITION` (genormaliseerde int16), `NORMAL`, `_FEATURE_ID_0` (per-pand id → kleur per pand).
- De hoogte in de tegels is NAP/ellipsoïde (geoid ≈ +42 m): na de ENU-conversie het grondniveau
  nulpunt-kalibreren (mediaan van de laagste punten) zodat het grondvlak op z ≈ 0 valt.
- Tegels overlappen niet in oppervlak: alle 48 tegels samen dekken beide steden.

## Fasen

1. **Data-acquisitie** (Hermes) — 3DBAG-tegels, BGT-lagen, bomen. *Bezig/af.*
2. **Prep** (Hermes) — `scripts/prep_iso.py` → `data/iso/`: RD→WGS84, clippen op bbox, vereenvoudigen
   (~1 m), compacte GeoJSON: `water.geojson`, `roads.geojson`, `landuse.geojson`, `land.geojson`,
   `trees.json` (`[[lon,lat,h],...]`), `meta.json`.
3. **3D-pagina** (Claude Code, sr. programmeur) — `isometric.html` + `iso/iso.js`, three.js orthografische
   iso-camera (azimuth −45°, elevatie 35.264°, Z-up), pannen/zoomen/45°-roteren, PNG-export, lagen
   (bomen, randen, schaduwen), laden van de 48 3DBAG-glb's + BGT-lagen, warm palet a la Utrecht.
   Hero-render `docs/isometric_hero.png`.
4. **Review** — Claude Code reviewt de commit (data-prep + pagina) vóór verder werk.
5. **Schilderpass** (Hermes) — vaste iso-camera, tegels 2048×2048 px met 256 px overlap renderen,
   per tegel `gemini-nano-banana-3` ("repaint als illustratie, verplaats niets"), **eerst 1–2
   proeftegels tonen aan Roberto**, daarna de rest; stikken tot één grote afbeelding + tegelpiramide
   → `painted.html` (statische viewer, geen key nodig).
6. **Publiceren** — pas na expliciet akkoord: branch/commit pushen, GitHub Pages aanzetten, live URL
   verifiëren.

## Palma de Mallorca (zelfde proces, daarna)

- Nieuwe repo: `github.com/RobertoTjesse/isometric_palma` (aangemaakt, nog leeg).
- Bestaand LoD2-werk (`~/repos/palma-330300-viewer`, branch `lod2-roofer`) is het vertrekpunt maar de
  nieuwe repo moet **op zichzelf staan** (geen verwijzingen naar de 3-30-300-viewer).
- Zelfde schilderpass met `gemini-nano-banana-3`; **extra aandacht voor de kathedraal (La Seu)**:
  eigen close-up render + aparte schilderpass met referentiebeeld, zoals Utrecht dat met de Domtoren deed.

## Verificatie

- Data: aantallen per laag, bbox, geen lege lagen; `prep_iso.py` herhaalbaar.
- Pagina: in een echte browser (niet alleen code lezen) — canvas gerenderd, laad-overlay weg,
  0 console-errors, screenshot bekijken; daarna hero-PNG in chat.
- Gepubliceerd: Pages-URL en een Range-check op de tiles.
