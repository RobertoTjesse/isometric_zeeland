"""Dedicated landmark close-up repaint pass (e.g. Middelburg's Lange Jan, Stadhuis, Sint-Jacobskerk)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageFilter

from .gemini_client import ApiMode, NanoBananaClient
from .presets import CITY_PRESETS, GEOMETRY_LOCK_RULES, LANDMARK_PRESETS, STYLE_REF_RULES


def _soft_box_mask(width: int, height: int, feather_px: int) -> np.ndarray:
    """Create a smooth [0, 1] alpha mask with cosine feathering along all 4 edges."""
    f = max(1, min(feather_px, width // 3, height // 3))
    ramp = 0.5 - 0.5 * np.cos(np.linspace(0.0, np.pi, f, dtype=np.float32))

    wx = np.ones(width, dtype=np.float32)
    wx[:f] = ramp
    wx[-f:] = ramp[::-1]

    wy = np.ones(height, dtype=np.float32)
    wy[:f] = ramp
    wy[-f:] = ramp[::-1]

    return np.outer(wy, wx)[..., None]


def composite_landmark_patch(
    canvas: Image.Image,
    patch: Image.Image,
    *,
    x: int,
    y: int,
    width: int,
    height: int,
    feather_px: int = 96,
) -> Image.Image:
    """Seamlessly blend a repainted landmark patch back onto the stitched canvas."""
    base = np.asarray(canvas.convert("RGB"), dtype=np.float32)
    ch, cw, _ = base.shape

    x0 = max(0, x)
    y0 = max(0, y)
    x1 = min(cw, x + width)
    y1 = min(ch, y + height)
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"Landmark box ({x},{y},{width},{height}) lies outside canvas ({cw}x{ch})")

    resized = patch.convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
    p_arr = np.asarray(resized, dtype=np.float32)
    mask = _soft_box_mask(width, height, feather_px)

    # Slice if box touched canvas borders
    px0, py0 = x0 - x, y0 - y
    px1, py1 = px0 + (x1 - x0), py0 + (y1 - y0)

    roi_base = base[y0:y1, x0:x1]
    roi_patch = p_arr[py0:py1, px0:px1]
    roi_mask = mask[py0:py1, px0:px1]

    # Match low-frequency border tone of patch to base along the feathered ring
    ring = (roi_mask > 0.05) & (roi_mask < 0.85)
    if np.any(ring):
        ring_2d = ring[..., 0]
        base_mean = roi_base[ring_2d].mean(axis=0)
        patch_mean = roi_patch[ring_2d].mean(axis=0)
        shift = np.clip(base_mean - patch_mean, -22.0, 22.0)
        roi_patch = np.clip(roi_patch + shift, 0.0, 255.0)

    blended = roi_base * (1.0 - roi_mask) + roi_patch * roi_mask
    out = base.copy()
    out[y0:y1, x0:x1] = blended
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), mode="RGB")


def repaint_landmark(
    work_dir: Path,
    *,
    name: str,
    crop_box: tuple[int, int, int, int],
    ref_photos: list[Path] | None = None,
    style_ref: Path | None = None,
    custom_prompt: str | None = None,
    city: str | None = None,
    model: str = "gemini-nano-banana-3",
    api_mode: ApiMode = "auto",
    env_file: Path | None = None,
    feather_px: int = 96,
    render_size: int = 2048,
    apply_to_stitched: bool = True,
) -> dict[str, Any]:
    """Run a dedicated Nano Banana pass on a landmark crop using real-world reference photos.

    `crop_box` is `(x, y, width, height)` in pixels on `stitched_painted.png` (or `stitched_raw.png`).
    """
    work_dir = work_dir.resolve()
    manifest = json.loads((work_dir / "manifest.json").read_text(encoding="utf-8"))
    city_name = city or manifest.get("city", "middelburg")

    stitched_painted = work_dir / "stitched_painted.png"
    stitched_raw = work_dir / "stitched_raw.png"
    source_canvas_path = stitched_painted if stitched_painted.exists() else stitched_raw
    if not source_canvas_path.exists():
        raise FileNotFoundError(
            f"Neither {stitched_painted} nor {stitched_raw} exists; run 'nb-paint stitch' first."
        )

    canvas = Image.open(source_canvas_path).convert("RGB")
    x, y, w, h = crop_box
    crop = canvas.crop((x, y, x + w, y + h))
    # Resize crop to square render_size for maximum Nano Banana detail
    input_tile = crop.resize((render_size, render_size), Image.Resampling.LANCZOS)

    city_prompt = CITY_PRESETS[city_name].style_prompt if city_name in CITY_PRESETS else ""
    lm_preset = LANDMARK_PRESETS.get(name)
    lm_prompt = custom_prompt or (lm_preset.prompt if lm_preset else f"Faithfully illustrate the landmark '{name}'.")

    prompt_parts = [
        city_prompt,
        "",
        lm_prompt,
        "",
        GEOMETRY_LOCK_RULES,
        "",
        STYLE_REF_RULES,
        "",
        "EDGE CONTINUITY: Keep the outer 10% border of this crop visually consistent with the "
        "surrounding already-illustrated city blocks so it blends seamlessly back into the map.",
    ]
    prompt = "\n".join(p for p in prompt_parts if p is not None).strip()

    refs: list[tuple[str, Image.Image]] = []
    if style_ref and style_ref.exists():
        refs.append(("STYLE REFERENCE TILE (match exact map palette and ink linework):", Image.open(style_ref)))
    for i, photo in enumerate(ref_photos or [], start=1):
        refs.append(
            (
                f"ARCHITECTURAL REFERENCE PHOTO #{i} (for true facade, roof, tower, and material details only — "
                "DO NOT copy the camera perspective of this photo; keep the orthographic isometric projection of the input):",
                Image.open(photo),
            )
        )

    client = NanoBananaClient(model=model, api_mode=api_mode, env_file=env_file)
    print(f"[landmark] Repainting '{name}' at box=({x},{y},{w},{h}) with {len(ref_photos or [])} photo ref(s)...")
    repainted = client.repaint(
        input_image=input_tile,
        prompt=prompt,
        reference_images=refs,
        target_size=(render_size, render_size),
        aspect_ratio="1:1",
    )

    lm_dir = work_dir / "landmarks" / name
    lm_dir.mkdir(parents=True, exist_ok=True)
    input_tile.save(lm_dir / "input_crop.png")
    repainted.save(lm_dir / "repainted_crop.png")

    result: dict[str, Any] = {
        "landmark": name,
        "crop_box": list(crop_box),
        "input_crop": str(lm_dir / "input_crop.png"),
        "repainted_crop": str(lm_dir / "repainted_crop.png"),
    }

    if apply_to_stitched:
        updated = composite_landmark_patch(
            canvas,
            repainted,
            x=x,
            y=y,
            width=w,
            height=h,
            feather_px=feather_px,
        )
        out_canvas = work_dir / "stitched_painted.png"
        # Save a subtle backup of pre-landmark stitched canvas once
        backup = work_dir / "stitched_painted_pre_landmarks.png"
        if out_canvas.exists() and not backup.exists():
            canvas.save(backup)
        updated.save(out_canvas)
        result["updated_canvas"] = str(out_canvas)
        print(f"[landmark] Composited '{name}' onto {out_canvas} (feather={feather_px}px).")
        print("[landmark] Re-run 'nb-paint stitch --pyramid-only' to refresh WebP tiles.")

    return result
