"""Techniek-gerichte stijlprompts en monument-presets voor Vlissingen & Middelburg (Tiny London / Toronto stijl)."""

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
    "STRICT FIDELITY RULES: Redraw EXACTLY what the input 3D render shows, pixel for pixel. "
    "Do NOT shift, zoom, rotate, add, remove, or invent any object, building, roofline, path, "
    "tree, shoreline, text label, or vehicle. Leave all streets and plazas completely free of "
    "cars, buses, or people (animated traffic is layered separately). Keep the exact orthographic "
    "isometric projection and upper-left sunlight direction."
)

CONTINUATION_RULES = (
    "SEAMLESS CONTINUATION RULES: The input image already contains a completed, illustrated "
    "border strip along one or more edges (copied from adjacent finished tiles) and a raw "
    "flat-shaded 3D render in the remaining area. "
    "Preserve the already-illustrated border strip PIXEL-FOR-PIXEL without shifting its colors, "
    "lighting, or line weight, and seamlessly repaint the raw 3D area using the exact same "
    "drawing technique and warmth with zero visible seam."
)

STYLE_REF_RULES = (
    "STYLE CONSISTENCY: Match the exact color temperature, sepia ink line weight, gouache "
    "brush texture, roof saturation, shadow warmth, and paper grain of the provided STYLE "
    "REFERENCE tile so all tiles read as one unified hand-drawn map."
)


CITY_PRESETS: dict[str, CityPreset] = {
    "vlissingen": CityPreset(
        name="vlissingen",
        title="Vlissingen · isometrische miniatuurkaart",
        language="nl",
        sea_hex="#6f9fb0",
        paper_hex="#efe6d3",
        style_prompt=(
            "Translate this orthographic 3D city render into a crisp, hand-drawn coastal Dutch "
            "architectural miniature illustration using fine warm sepia ink outlines and flat "
            "gouache-and-watercolor washes on subtle cream paper. "
            "Use a cohesive coastal Dutch palette: warm red-brown brick tones, pale trim accents, "
            "crisp light window rhythm, muted orange-red clay and dark slate roof shading, soft "
            "verdant foliage brushwork, muted warm paving tones, and calm slate-blue water with "
            "gentle flat tonal variation. Keep linework clean and uniform; render soft coastal "
            "sunlight from the upper-left. Focus purely on surface texture and drawing technique "
            "without inventing extra objects, vehicles, or text."
        ),
    ),
    "middelburg": CityPreset(
        name="middelburg",
        title="Middelburg · isometrische miniatuurkaart",
        language="nl",
        sea_hex="#6f9fb0",
        paper_hex="#efe6d3",
        style_prompt=(
            "Translate this orthographic 3D city render into a crisp, hand-drawn historic Dutch "
            "architectural miniature illustration using fine warm sepia ink outlines and flat "
            "gouache-and-watercolor washes on subtle cream paper. "
            "Use a cohesive historic Zeeland palette: warm red and russet brick tones, soft pale "
            "stone accents, crisp light window rhythm, muted terracotta-orange and dark slate roof "
            "textures, lush soft green foliage brushwork, warm muted paving tones, and calm "
            "green-blue canal water with subtle flat shading. Keep linework clean and uniform; "
            "render soft sunlight from the upper-left. Focus purely on surface rendering and "
            "drawing technique without inventing extra objects, vehicles, or text."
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
            "Gothic hall church, steep dark slate roofs, and slender copper-patina spire."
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
            "historic maritime brick arsenal buildings and lookout tower."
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
    """Compose the final painting prompt for a map tile (fidelity first, technique second)."""
    parts = [GEOMETRY_LOCK_RULES, "", city_prompt.strip()]
    if has_style_ref:
        parts.extend(["", STYLE_REF_RULES])
    if has_neighbor_strip:
        parts.extend(["", CONTINUATION_RULES])
    if extra_instructions:
        parts.extend(["", extra_instructions.strip()])
    return "\n".join(parts)
