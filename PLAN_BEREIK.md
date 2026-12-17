# Plan — meer bereik voor Middelburg & Vlissingen (Isoswiss-niveau)

Datum: 2026-12-16 · Repo: `~/repos/isometric_zeeland`
Referentie: **Isoswiss** (isoswiss.sala.ch, Matthias Sala) — heel Zwitserland, live, meerdere looks, zomer/winter, deelbare links.

## 0. Waar we nu staan

| | Vlissingen | Middelburg |
|---|---|---|
| bbox | 4,5 × 5,0 km | 4,5 × 5,0 km |
| dekking | 22,5 km² | 22,5 km² |
| 3DBAG LoD2.2-tegels | 23 (±27 MB) | 26 (±29 MB) |
| captured tegels (2048 px, 0,5 m/px) | 112 (28 land, 3 water, 81 leeg) | 84 (29 land, 55 leeg) |
| painted (Nano Banana 3) | 31 tegels → site 40 MB | 29 tegels |
| live | `/vlissingen/` + `/vlissingen/painted/` | `/middelburg/` + `/middelburg/painted/` |

Pipeline: `painter/` (nb-paint capture → paint → stitch → WebP-piramide → painted.html). Repo op GitHub Pages, `main` = `25b2fad`.

## 1. De lat: wat Isoswiss doet

- **Heel Zwitserland**, regio's, overal inzoomen (niet één stadskern).
- **Live lagen**: trein/tram/bus/boot op de echte dienstregeling + vertragingen; verkeer per uur; politie/ongevallen; vliegtuigen.
- **Mensen overal**: zwemmers, kinderen op het plein, sporters, herders op de alpen.
- **"Any place, any look"**: 8 klassieke game-looks, zomer/winter, deelbare link per plek.
- **Tijdcursor**: 1× / 10× / 60× / +1u / nu.
- **Techniek**: realtime procedurele weergave van echte gebouwen (swisstopo) — géén bulk-AI-schilderwerk, dus gratis en schaalbaar.

## 2. Drie assen van "bereik"

1. **Geografisch** — van 2 × 22,5 km² naar heel Walcheren (±215 km²), dan Zeeland (±2.000 km² land).
2. **Beleving** — looks/styles, seizoen, live lagen, tijdcursor.
3. **Publiek** — vindbaarheid, deelbare links, socials, pers.

## 3. Strategie in drie sporen

- **A. Regiokaart (procedureel, schaalbaar) — de kern.** Eén viewer voor heel Walcheren (en later Zeeland) die 3DBAG-tegels + BGT + bomen + AHN streamt; AI alleen waar het nodig is.
- **B. Painted heroes (AI).** Nano Banana blijft voor de bestaande steden + geselecteerde hero-plekken; niet voor de hele regio.
- **C. Live & publiek.** 2–3 live lagen + deeplinks + pers/social.

## 4. Fasen (aanbevolen volgorde)

| # | Fase | Inhoud | Doorlooptijd | Kosten |
|---|---|---|---|---|
| 0 | Keuzes (jij) | scope, live ja/nee, budget, prioriteit live-laag | 0,5 dag | — |
| 1 | **Data Walcheren** | `fetch_data.py`/`prep_iso.py` generaliseren naar regio-bbox; 3DBAG-tegels (±220, ≈250 MB) + BGT/OSM + bomen + optioneel AHN-reliëf (duinen/dijken) | 1–2 dagen | gratis |
| 2 | **Regio-viewer** | één pagina met `?region=walcheren&lat=..&lon=..&zoom=..`; LOD: 3DBAG-tegels binnen view-bbox, fallback geëxtrudeerde voetafdrukken van afstand; hergebruik `iso.js`; deep links + OG-beeld | 3–5 dagen | gratis |
| 3 | **Looks** | `raw 3D` (bestaat), `painted` (bestaat), nieuw: `pixel/game` (toon+ink shader), `zomer/winter`, evt. `nacht` | 3–4 dagen | gratis |
| 4 | **Painted Walcheren** (optioneel) | capture 0,5 m/px (~270 landtegels) → Nano Banana 3 → kwaliteitscheck (structuurcorrelatie, zoals Palma) → WebP-piramide | ~1 dag + API-tijd | ~$30–40* |
| 5 | **Live lagen** | start met 2: OV Zeeland (trein Vlissingen–Middelburg–Goes, bussen) + voetveer Vlissingen–Breskens; daarna RWS verkeer (N57/A58), KNMI/Open-Meteo, scheepvaart; tijdcursor | ~1 week | gratis |
| 6 | **Publiek** | deeplinks per plek, EN-versie, pers (Spatialists, LinkedIn), embed bij SALTY Boulder/gemeenten, "kaart van de maand" | doorlopend | — |

\* AI-prijs: ~$0,10–0,15 per 2K-tegel (te verifiëren in AI Studio). 1 m/px in plaats van 0,5 m/px → ±70 tegels ≈ $7–10, maar half zo scherp.

### Schaalvergelijking

| | Walcheren | Zeeland | Nederland |
|---|---|---|---|
| land | ±215 km² | ±2.000 km² | ±41.500 km² |
| 3DBAG-tegels | ±220 (≈250 MB) | ±2.000 (≈2,2 GB) | ±40.000 (niet hosten) |
| painted tegels (0,5 m/px) | ±270 | ±2.500 | — |
| AI-kosten (schatting) | $30–40 | $300+ | — |
| WebP-piramide | ±380 MB | ±3,5 GB | — |

**GitHub Pages**: praktisch ≤1 GB → Walcheren past (mits we raw PNG's en painter-runs buiten git houden); Zeeland niet zonder CDN (Cloudflare R2 gratis tier 10 GB) of lagere resolutie.

## 5. Risico's & aandachtspunten

- **Credits**: nu op (402). Opladen vóór fase 4. Zonder credits kun je fase 1–3 en 5–6 al doen (gratis).
- **AI-geometrie**: hallucinatie op lege/randtegels (gezien bij Palma) → automatische check + fix, zoals daar.
- **Datavolume/rate limits**: 3DBAG-download, PDOK BGT-API, AHN-rasters.
- **Licenties**: 3DBAG CC BY 4.0, BGT CC0, Bomen Zeeland (bron vermelden), PDOK.
- **Animaties**: je had ze net uitgezet (PR #5) — Isoswiss-stijl betekent ze weer aan. Bewuste keuze nodig.
- **Scope creep**: eerst Walcheren; NL niet in één keer.

## 6. Beslissingen voor jou

1. **Scope**: Walcheren eerst (aanbevolen, ±215 km²) of meteen Zeeland?
2. **Live/animaties** (treinen, boten, mensen, tijdcursor): terug toevoegen of statisch houden?
3. **Budget**: hoeveel Gemini-credits (Walcheren ±$30–40)?
4. **Welke live-laag eerst**: OV / veerboot / verkeer / weer?
5. **Painted detail**: 0,5 m/px (±270 tegels) of 1 m/px (±70)?
6. **Publicatie**: pas na jouw expliciete akkoord (huidige regel).
