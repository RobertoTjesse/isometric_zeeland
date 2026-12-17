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

## 0b. Referenties (spatialists.ch/posts/2026/11/30-isomaps, 30 nov 2026)

- **Spatialists «Isomaps»** — https://spatialists.ch/posts/2026/11/30-isomaps/
- **Basel, isometrisch** (Alejandro Garcia) — https://basel.isomap.app/ · info: https://basel.isomap.app/info/
  - 23,9 km²; **8 kijkrichtingen** (elke richting opnieuw gerenderd én getekend); 25 cm/px (binnenstad 12,5 cm/px).
  - Live: dag/nacht op zonsstand, weer (MeteoSchweiz), trams/bussen/treinen op dienstregeling, veerponten, AIS-schepen, voetgangers/auto's/velos, geluid, events (kerstmarkt, Fasnacht, …), «Rundflug», share → beeld/video.
  - Werkwijze: ortho-camera, 1024-px tegels met 768 stride (overlap 25%), dieptebeeld per tegel; leraar **GPT Image 2.6** tekende ~600 frames; automatische checks tegen render + hoogte + ambtelijke data (verschuiving ≤1 px, 87% randen, water, kleur, bomen, tekst); 367/593 aanvaard (62%); **LoRA op Qwen-Image-2.1-Turbo** (rank 32, lr 1e-4, 3000 steps, ~2 u op H100, 159 MB) leerde de stijl; de stad zelf **als één latent** (MultiDiffusion, 1024-px vensters/768 stride, om de beurt een half verschoven raster, blokken 3072 px met 768 px pinned context) → **geen naden**; ~1 u per richting op H100.
  - Kosten: **$117,87** totaal ($35 leraar, $25 opruimen ingebakken voertuigen, $11 reparaties, ~$55 GPU-huur). Hosting: Cloudflare gratis (static, ~18 400 WebP-tegels).
- **Isoswiss** (Matthias Sala) — http://isoswiss.sala.ch/ — heel Zwitserland, procedureel (swisstopo), 8 klassieke game-looks, zomer/winter, deelbare links, game, live OV/verkeer/vliegtuigen/mensen.
- **Tiny London** (Boris Starkov) — https://tiny.london/how/ — 1.591 km², 221 184×135 168 px, 10 zoomniveaus, 432×264 tegels van 512 px. Methode: één ortho-camera voor de hele stad; leraar Gemini 3 Pro Image op 1024-px renderframes (2 542 bruikbare paren uit 3 456 pogingen → 31% afgekeurd); **LoRA Qwen-Image-2.1-Turbo rank 32, 8 000 steps, 3 u 50 op 1 H100**; **joint denoise / MultiDiffusion** over één latent → *seams are a sampling problem, not a model problem*; blokken 12 288 px met 1 024 px pinned neighbours (RePaint); LoRA-trainingsset gebalanceerd via DINOv2-clustering in 64 «looks»; reparaties met Poisson-solve (naadloos by construction); leraar-prompt beschrijft **hoe** te tekenen, nooit **wat** (anders verzint hij steden op weiland); water-sentence per frame uit OSM.
- **isometric.nyc** (Andy Coenen) — de voorloper (LoRA op ~40 paren, tegel per tegel → naden) en **Isometric Toronto** — stap-voor-stap-verslag.

### Wat wij hieruit overnemen
1. **Naden zijn een sampling-probleem.** Onze huidige tegel-voor-tegel Nano Banana-aanpak (2048 px, overlap 256) maakt precies de naden die Tiny London beschrijft (en die we bij y=7168 met de hand moesten repareren). Structurele route: **één latent over het canvas** (MultiDiffusion) + **LoRA als kunstenaar**; de leraar (Gemini/GPT) levert enkel de 1 000–3 000 trainingsparen (1024 px, pixel-gekoppeld aan onze raw render).
2. **Onze raw renders zijn al pixel-gekoppeld** (eigen three.js ortho-camera, 0,5 m/px) → de «camera eerst»-voorwaarde halen we al. Voor de LoRA-route hebben we wel een **1024-px frame-grid** (stride 768) op de raw renders nodig (nu: 2048 px, stride 1792).
3. **Budget**: Basel $118, Tiny London ~70 H100-uur (≈ $30–50 GPU). Voor Walcheren (±215 km²) is dat kleiner: ~150–400 trainingsframes + LoRA ~2–4 u GPU + één latent per regio.
4. **Isoswiss bewijst dat «bereik» ook zonder AI kan**: procedurele 3DBAG-viewer voor heel Walcheren + 8 looks + live lagen + deeplinks. Dat blijft de snelste weg voor geografische groei.
5. **Leraar-prompt**: beschrijf tekenwijze (lijn, vlak, kleur), niet de inhoud; voeg per frame een OSM-waterzin toe; keur af met objectieve checks tegen render (verschuiving/zoom/rotatie, randdekking, water, kleur, bomen, tekst) — wij hebben de structuurcorrelatie-check al.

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
| 4 | **Painted Walcheren** (optioneel) | **Twee routes**: (a) zoals nu — capture 0,5 m/px (~270 landtegels) → Nano Banana 3 per tegel → check → WebP-piramide (~$30–40*; geeft naden, blijven handwerk); (b) **Tiny-London-route**: 1024-px frame-grid (stride 768) uit de raw renders → leraar (Gemini/GPT) tekent 200–400 frames → checks → LoRA op Qwen-Image-2.1-Turbo (1 H100, ~2–4 u) → joint denoise (MultiDiffusion) over één latent per regio → WebP-piramide. **Geen naden**; ~$30–60 GPU + leraar-calls | (a) ~1 dag + API-tijd · (b) 2–4 dagen | (a) ~$30–40* · (b) ~$40–70 |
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
6. **Painted-route**: (a) door met tegel-voor-tegel Nano Banana (snel, maar naden blijven handwerk) of (b) Tiny-London-route met LoRA + één latent (geen naden, ±$40–70 en 2–4 dagen opzet)?
7. **Kijkrichtingen**: 1 vaste (−45°, zoals nu) of meerdere (2/4/8 richtingen vraagt per richting render + tekenwerk)?
8. **Publicatie**: pas na jouw expliciete akkoord (huidige regel).
