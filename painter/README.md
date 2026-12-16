# Zeeland · schilderpipeline met Gemini Nano Banana 3

Deterministische WebGL-tegelcapture, geïllustreerde schilderpass met **`gemini-nano-banana-3`**,
aparte monumenten-pass (**Lange Jan**, **Stadhuis Middelburg**, **Sint-Jacobskerk**, **Arsenaal**),
multiband-stitcher en statische `painted.html`-viewer met WebP-tegelpiramide (zonder API-sleutel in
de browser).

## Installatie

```bash
cd painter
uv sync
uv run playwright install chromium
```

## Werkwijze (Middelburg of Vlissingen)

### 1. Deterministische 3D-tegels renderen (`2048×2048 px`, `256 px` overlap)

```bash
# Middelburg:
uv run nb-paint capture \
  --repo ../middelburg \
  --out ./runs/middelburg \
  --city middelburg \
  --tile-size 2048 --overlap 256 --mpp 0.5

# Vlissingen:
uv run nb-paint capture \
  --repo ../vlissingen \
  --out ./runs/vlissingen \
  --city vlissingen \
  --tile-size 2048 --overlap 256 --mpp 0.5
```

- Verbergt automatisch HUD en vignet.
- Zet het schaduw-frustum vast op een wereld-texelraster om schaduwnaden tussen tegels te voorkomen.
- Slaat puur water (zoals de Westerschelde) en lege marges automatisch over in `manifest.json` en
  maakt een overzichtskaart `capture_grid.png`.

### 2. Eerst 1–2 proeftegels schilderen en beoordelen

```bash
# Plan en prompt bekijken zonder API-calls:
uv run nb-paint paint --work ./runs/middelburg --pilot 2 --dry-run

# 2 proeftegels schilderen met Gemini Nano Banana 3:
GEMINI_API_KEY=... uv run nb-paint paint --work ./runs/middelburg --pilot 2
# (of met --env-file /pad/naar/.env)
```

Bekijk de vergelijkingen naast elkaar in `./runs/middelburg/pilot_review/*_compare.png`.

### 3. Overige landtegels schilderen (naad-geconditioneerd)

```bash
GEMINI_API_KEY=... uv run nb-paint paint \
  --work ./runs/middelburg \
  --style-ref ./runs/middelburg/painted/r00X_c00Y.png
```

Breidt via BFS uit vanaf de goedgekeurde proeftegel, plakt reeds geschilderde overlapstroken van
buurtegels direct op de invoertegel en houdt het palet gelijk met `--style-ref`. Volledig hervatbaar
via `paint_state.json`.

### 4. Stitchen + WebP-tegelpiramide + statische `painted.html`

```bash
uv run nb-paint stitch --work ./runs/middelburg --site-dir ./runs/middelburg/site
python3 -m http.server 8766 -d ./runs/middelburg/site
# open http://127.0.0.1:8766/painted.html
```

### 5. Aparte close-up voor monumenten (bv. Lange Jan of Stadhuis)

```bash
GEMINI_API_KEY=... uv run nb-paint landmark \
  --work ./runs/middelburg \
  --name lange_jan \
  --box 3200,2800,1200,1200 \
  --ref-photo ./refs/lange_jan.jpg \
  --style-ref ./runs/middelburg/painted/r00X_c00Y.png

# Tegelpiramide verversen:
uv run nb-paint stitch --work ./runs/middelburg --site-dir ./runs/middelburg/site --pyramid-only
```

## Lokale tests (zonder API-kosten)

```bash
uv run python -m unittest -v tests/test_pipeline.py
```
