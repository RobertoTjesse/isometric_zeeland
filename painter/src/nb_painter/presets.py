"""Stijlprompts en monument-presets voor Vlissingen en Middelburg (Gemini Nano Banana 3)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CityPreset:
    name: str
    title: str
    language: str
    style_prompt: str
    sea_hex: str
    paper_hex: str


@dataclass(frozen=True)
class LandmarkPreset:
    name: str
    city: str
    lon: float
    lat: float
    view_h_m: float
    prompt: str


GEOMETRY_LOCK_RULES = (
    "STRICT GEOMETRY RULES: Treat the input 3D render as an exact architectural blueprint. "
    "Do NOT move, add, remove, resize, rotate, or re-project any building, roof ridge, street, "
    "courtyard, tree, coastline, or cast shadow. Keep the exact orthographic isometric camera "
    "angle (35.264° elevation) and sun direction from the upper-left. "
    "Only enrich surfaces, materials, architectural facade details, windows, roof textures, "
    "foliage texture, street textures, and gentle hand-painted ink-and-watercolor illustration "
    "shading directly on top of the existing geometry."
)

CONTINUATION_RULES = (
    "SEAMLESS CONTINUATION RULES: The input image already contains a completed, illustrated "
    "border strip along one or more edges (copied from adjacent finished tiles) and a raw "
    "flat-shaded 3D render in the remaining area. "
    "Preserve the already-illustrated border strip PIXEL-FOR-PIXEL without shifting its colors, "
    "lighting, or line weight, and seamlessly repaint the raw 3D area so it continues the exact "
    "same palette, brush/ink texture, window density, and warmth with zero visible seam."
)

STYLE_REF_RULES = (
    "STYLE CONSISTENCY: Match the exact color temperature, ink line weight, watercolor/gouache "
    "paper grain, roof saturation, foliage style, and shadow warmth of the provided STYLE "
    "REFERENCE tile so all tiles stitch into one unified illustrated map."
)


CITY_PRESETS: dict[str, CityPreset] = {
    "vlissingen": CityPreset(
        name="vlissingen",
        title="Vlissingen · isometrische miniatuurkaart",
        language="nl",
        sea_hex="#6f9fb0",
        paper_hex="#efe6d3",
        style_prompt=(
            "Repaint this orthographic 3D isometric city tile of Vlissingen (Zeeland, the Netherlands) "
            "into a crisp, hand-crafted Dutch coastal architectural miniature illustration (Utrecht "
            "isometric panorama style, warm sepia ink linework and soft gouache/watercolor wash). "
            "Render authentic Dutch red, russet, and warm brown brick facades, coastal townhouses "
            "along the Boulevard, white wooden window frames, orange-red clay pantile roofs, harbor "
            "warehouses, stone sea-dike embankments, brick klinker streets, lush coastal trees with "
            "soft painterly foliage, marina piers, and calm slate-blue Westerschelde water with "
            "delicate shoreline ripples. Keep warm sepia ink outlines and consistent coastal sunlight."
        ),
    ),
    "middelburg": CityPreset(
        name="middelburg",
        title="Middelburg · isometrische miniatuurkaart",
        language="nl",
        sea_hex="#6f9fb0",
        paper_hex="#efe6d3",
        style_prompt=(
            "Repaint this orthographic 3D isometric city tile of Middelburg (Zeeland, the Netherlands) "
            "into a crisp, hand-crafted Dutch architectural miniature illustration (Utrecht isometric "
            "panorama style, warm sepia ink linework and soft gouache/watercolor wash). "
            "Render historic red and warm brown brick canal houses with stepped and bell gables "
            "(trapgevels/klokgevels), pale sandstone trim, crisp white divided-light window frames, "
            "orange-red clay pantile roofs, dark slate roofs on civic monuments, brick klinker "
            "streets, star-fortress moat embankments (vestinggrachten), stone bridges, lush elms "
            "and linden trees along the quays, and calm green-blue canal water with soft reflections. "
            "Keep warm sepia ink outlines and consistent soft Dutch sunlight."
        ),
    ),
}


LANDMARK_PRESETS: dict[str, LandmarkPreset] = {
    "lange_jan": LandmarkPreset(
        name="lange_jan",
        city="middelburg",
        lon=3.61430,
        lat=51.49956,
        view_h_m=260.0,
        prompt=(
            "Focus on the Middelburg Abbey complex (Abdij) and the Lange Jan tower (90.5 m). "
            "Keeping the exact orthographic isometric angle and footprint of the 3D render, "
            "faithfully illustrate the tall brick base, octagonal upper stone lantern with arched "
            "openings, ornate dark slate pear-shaped crown spire with gilded weathervane, and "
            "the surrounding medieval brick cloisters and slate-roofed Abbey churches."
        ),
    ),
    "stadhuis_middelburg": LandmarkPreset(
        name="stadhuis_middelburg",
        city="middelburg",
        lon=3.61142,
        lat=51.49878,
        view_h_m=200.0,
        prompt=(
            "Focus on the historic late-Gothic Stadhuis of Middelburg on the Markt square. "
            "Keeping the exact isometric footprint and projection, faithfully illustrate its "
            "pale natural stone Brabantine Gothic facade, red-and-white wooden shutters, ornate "
            "dormer windows on the steep slate roof, stone turrets, and central belfry spire."
        ),
    ),
    "sint_jacobskerk": LandmarkPreset(
        name="sint_jacobskerk",
        city="vlissingen",
        lon=3.57475,
        lat=51.44260,
        view_h_m=200.0,
        prompt=(
            "Focus on the Grote of Sint-Jacobskerk in historic Vlissingen. Keeping the exact "
            "isometric projection and footprint, faithfully illustrate the warm Dutch brick "
            "Gothic hall church, steep dark slate roofs, slender copper-patina spire, and "
            "surrounding historic Vlissingen gables."
        ),
    ),
    "arsenaal_vlissingen": LandmarkPreset(
        name="arsenaal_vlissingen",
        city="vlissingen",
        lon=3.57545,
        lat=51.44105,
        view_h_m=220.0,
        prompt=(
            "Focus on the historic Arsenaal and Keizersbolwerk harbor area in Vlissingen. "
            "Keeping the exact isometric projection and footprint, faithfully illustrate the "
            "historic maritime brick arsenal buildings, the distinctive lookout tower, the "
            "harbor basin, and the sea-dike promenade."
        ),
    ),
}


def build_tile_prompt(
    city_prompt: str,
    *,
    has_style_ref: bool = False,
    has_neighbor_strip: bool = False,
    extra_instructions: str | None = None,
) -> str:
    """Compose the final painting prompt for a map tile."""
    parts = [city_prompt.strip(), "", GEOMETRY_LOCK_RULES]
    if has_style_ref:
        parts.extend(["", STYLE_REF_RULES])
    if has_neighbor_strip:
        parts.extend(["", CONTINUATION_RULES])
    if extra_instructions:
        parts.extend(["", extra_instructions.strip()])
    return "\n".join(parts)
