# Zeeland · isometrische 3D-miniatuurkaarten (Vlissingen & Middelburg)

Twee zelfstandige isometrische 3D-miniatuurkaarten uit open geodata — **Vlissingen** (`vlissingen/`)
en **Middelburg** (`middelburg/`) — met echte LoD 2.2-daken uit 3DBAG, BGT-water/wegen/groen,
Bomen Zeeland en een schilderpipeline op basis van **Gemini Nano Banana 3**.

## Structuur

```
vlissingen/         data (3DBAG LoD2.2 + BGT + bomen) en viewer voor Vlissingen
middelburg/         data (3DBAG LoD2.2 + BGT + bomen) en viewer voor Middelburg
scripts/            data-acquisitie (fetch_data.py) en stads-prep (prep_iso.py)
painter/            Gemini Nano Banana 3 schilderpipeline (capture, paint, landmark, stitch)
```

## Databronnen & licenties

| Laag | Bron | Licentie |
|---|---|---|
| Gebouwen LoD 2.2 (daken + muren) | [3DBAG](https://3dbag.nl/) v2025.09.03 3D Tiles | CC BY 4.0 |
| Water, wegen, groen, kunstwerken | [PDOK BGT](https://www.pdok.nl/) OGC API v1 | CC0 |
| Bomen | Bomen Zeeland (ArcGIS FeatureServer/61) | Open data |

## Data ophalen & voorbereiden

```bash
python3 scripts/fetch_data.py
python3 scripts/prep_iso.py vlissingen
python3 scripts/prep_iso.py middelburg
```

## AI-schilderpass (`painter/`)

De pipeline in [`painter/`](painter/README.md) rendert overlappende orthografische tegels
(`2048×2048 px`, `256 px` overlap), schildert eerst 1–2 proeftegels met `gemini-nano-banana-3`,
verwerkt daarna de overige landtegels met naad-conditionering en aparte monumenten-passes
(**Lange Jan**, **Stadhuis Middelburg**, **Sint-Jacobskerk**, **Arsenaal**), en levert een
statische WebP-tegelpiramide met `painted.html` (zonder API-sleutel in de browser).
