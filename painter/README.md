# Zeeland · schilderpipeline v2 (Gemini Nano Banana 3 + QC + MultiDiffusion/LoRA)

Bouwt voort op de best practices uit **Zürich (`zurich.isomap.app`)**, **Basel**, **Tiny London**
en **Isometric Toronto**:

- **Techniek-gerichte prompts** (beschrijven *hoe* er getekend wordt, geen object-zelfstandige
  naamwoorden die gehallucineerd worden, en geen stilstaande voertuigen).
- **Deterministische capture (RGB + 16-bit dieptekaart `depth/`)** met pixel-stabiliteitscheck,
  wereld-texel-gesnapte schaduwen en multi-hoek capture (`--angles -45,45,135,225`).
- **Automatische QC (`qc.py`)**: FFT-fasecorrelatie (verschuiving ≤ 1.5 px), rand-uitlijning t.o.v.
  RGB + dieptekaart, open-water hallucinatie-detectie (Westerschelde), helderheidsdrift en een
  overzicht van afgekeurde tegels (`rejected/rejected_contact_sheet.png`).
- **Harde uitgavenlimiet (`--max-usd`)** + **Gemini Batch API voor de halve prijs** (`batch-export`
  / `batch-import`).
- **LoRA-dataset export (`export-dataset`)** voor `ostris/ai-toolkit` (`Qwen-Image-2.1-Turbo`,
  rank 32 — één getrainde Zeeland-LoRA werkt voor zowel Vlissingen als Middelburg!) + **MultiDiffusion
  & RePaint (`nb_painter.joint.joint_denoise`)** voor nul naden per constructie.
- **Statische `painted.html` v2**: WebP- en dieptepiramide, URL-hash (`#z/lat/lng`), Dag / Gouden uur
  / Nacht-knoppen en 3D ↔ Geschilderd schuifregelaar.

## Installatie

```bash
cd painter
uv sync
uv run playwright install chromium
```

## Werkwijze (Middelburg of Vlissingen)

### 1. RGB + 16-bit dieptetegels renderen (`25 cm/px`)

```bash
uv run nb-paint capture \
  --repo ../middelburg \
  --out ./runs/middelburg \
  --city middelburg --tile-size 2048 --overlap 256 --mpp 0.25
# Of 4 kijkrichtingen tegelijk: --angles -45,45,135,225
```

### 2. Proeftegels schilderen met automatische QC & harde budgetlimiet

```bash
GEMINI_API_KEY=... uv run nb-paint paint \
  --work ./runs/middelburg --pilot 2 --max-usd 2.0
```

### 3. Overige tegels (direct of via Gemini Batch API tegen 50% kosten)

```bash
# Direct met buurtegel-conditionering + QC:
GEMINI_API_KEY=... uv run nb-paint paint \
  --work ./runs/middelburg \
  --style-ref ./runs/middelburg/painted/r00X_c00Y.png \
  --max-usd 15.0

# Of als Batch API JSONL voor docent-paren (halve prijs):
uv run nb-paint batch-export --work ./runs/middelburg --out ./runs/middelburg/batch_in.jsonl
uv run nb-paint batch-import --work ./runs/middelburg --responses ./runs/middelburg/batch_out.jsonl
```

### 4. (Optioneel) Export voor `ostris/ai-toolkit` LoRA + MultiDiffusion

```bash
uv run nb-paint export-dataset --work ./runs/middelburg --out ./runs/middelburg/lora_dataset
```

### 5. Stitchen + WebP/dieptepiramide + `painted.html`

```bash
uv run nb-paint stitch --work ./runs/middelburg --site-dir ./runs/middelburg/site
python3 -m http.server 8766 -d ./runs/middelburg/site
```

## Lokale tests

```bash
uv run python -m unittest -v tests/test_pipeline.py
```
