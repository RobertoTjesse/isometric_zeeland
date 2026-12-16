"""Seam-conditioned Nano Banana painting loop with pilot review and resumable state."""

from __future__ import annotations

import collections
import json
import os
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from .gemini_client import ApiMode, NanoBananaClient
from .presets import CITY_PRESETS, build_tile_prompt


def composite_neighbor_overlaps(
    raw_tile: Image.Image,
    neighbors: dict[str, Image.Image],
    overlap: int,
) -> tuple[Image.Image, bool]:
    """Overlay already-painted neighbor strips onto the raw tile's overlap borders.

    `neighbors` maps cardinal direction ("top", "bottom", "left", "right") to the
    already-painted adjacent tile. Overlapping corners (e.g. top + left) are
    smoothly averaged so there is no hard corner jump in the conditioned input.
    """
    if not neighbors or overlap <= 0:
        return raw_tile.convert("RGB"), False

    raw_arr = np.asarray(raw_tile.convert("RGB"), dtype=np.float32)
    h, w, _ = raw_arr.shape
    ov = min(overlap, h, w)

    acc = np.zeros_like(raw_arr)
    weight = np.zeros((h, w, 1), dtype=np.float32)

    if "top" in neighbors:
        nb = np.asarray(neighbors["top"].convert("RGB"), dtype=np.float32)
        acc[:ov, :, :] += nb[h - ov :, :, :]
        weight[:ov, :, :] += 1.0
    if "bottom" in neighbors:
        nb = np.asarray(neighbors["bottom"].convert("RGB"), dtype=np.float32)
        acc[h - ov :, :, :] += nb[:ov, :, :]
        weight[h - ov :, :, :] += 1.0
    if "left" in neighbors:
        nb = np.asarray(neighbors["left"].convert("RGB"), dtype=np.float32)
        acc[:, :ov, :] += nb[:, w - ov :, :]
        weight[:, :ov, :] += 1.0
    if "right" in neighbors:
        nb = np.asarray(neighbors["right"].convert("RGB"), dtype=np.float32)
        acc[:, w - ov :, :] += nb[:, :ov, :]
        weight[:, w - ov :, :] += 1.0

    has_strip = bool(np.any(weight > 0))
    if not has_strip:
        return raw_tile.convert("RGB"), False

    out = np.where(weight > 0, acc / np.maximum(weight, 1.0), raw_arr)
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), mode="RGB"), True


def bfs_tile_order(
    coords: set[tuple[int, int]],
    anchors: list[tuple[int, int]],
) -> list[tuple[int, int]]:
    """Order tiles radially outward (BFS) from anchor tiles to maximize painted neighbors."""
    remaining = set(coords)
    order: list[tuple[int, int]] = []
    seen: set[tuple[int, int]] = set()

    def _expand(starts: list[tuple[int, int]]) -> None:
        q = collections.deque(s for s in starts if s in remaining and s not in seen)
        for s in q:
            seen.add(s)
        while q:
            r, c = q.popleft()
            order.append((r, c))
            remaining.discard((r, c))
            for dr, dc in ((-1, 0), (0, -1), (1, 0), (0, 1)):
                nxt = (r + dr, c + dc)
                if nxt in remaining and nxt not in seen:
                    seen.add(nxt)
                    q.append(nxt)

    _expand(anchors)
    # Any disconnected land islands (e.g., across a bay) are expanded from their top-left tile
    while remaining:
        nxt_seed = min(remaining)
        _expand([nxt_seed])
    return order


def save_comparison(raw_img: Image.Image, painted_img: Image.Image, dst: Path) -> None:
    """Save a side-by-side Raw vs. Nano Banana Painted review sheet."""
    w, h = raw_img.size
    scale = min(1.0, 1024 / max(w, h))
    tw, th = int(round(w * scale)), int(round(h * scale))
    left = raw_img.convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)
    right = painted_img.convert("RGB").resize((tw, th), Image.Resampling.LANCZOS)

    banner = 36
    comp = Image.new("RGB", (tw * 2 + 12, th + banner), (239, 230, 211))
    comp.paste(left, (0, banner))
    comp.paste(right, (tw + 12, banner))
    draw = ImageDraw.Draw(comp)
    draw.text((12, 10), "RAW 3D WEBGL TILE", fill=(59, 47, 37))
    draw.text((tw + 24, 10), "NANO BANANA PAINTED", fill=(140, 62, 32))

    dst.parent.mkdir(parents=True, exist_ok=True)
    comp.save(dst)


def _atomic_save_png(img: Image.Image, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".tmp.png")
    img.save(tmp, format="PNG")
    os.replace(tmp, dst)


def _parse_tile_spec(spec: str) -> tuple[int, int]:
    parts = spec.replace(":", ",").split(",")
    if len(parts) != 2:
        raise ValueError(f"Invalid tile spec '{spec}'; expected 'row,col' (e.g. 3,4)")
    return int(parts[0]), int(parts[1])


def paint_tiles(
    work_dir: Path,
    *,
    city: str | None = None,
    prompt_file: Path | None = None,
    extra_instructions: str | None = None,
    model: str = "gemini-nano-banana-3",
    api_mode: ApiMode = "auto",
    env_file: Path | None = None,
    pilot_count: int | None = None,
    selected_tiles: list[str] | None = None,
    style_ref: Path | None = None,
    condition_neighbors: bool = True,
    paint_water: bool = False,
    force: bool = False,
    dry_run: bool = False,
    delay_s: float = 0.4,
) -> dict[str, Any]:
    """Paint captured tiles using Gemini Nano Banana 3 with seam conditioning."""
    work_dir = work_dir.resolve()
    manifest_path = work_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Missing {manifest_path}; run 'nb-paint capture' first.")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    tile_size: int = manifest["tile_size"]
    overlap: int = manifest["overlap"]
    city_name = city or manifest.get("city", "middelburg")

    if prompt_file:
        city_prompt = prompt_file.read_text(encoding="utf-8").strip()
    elif city_name in CITY_PRESETS:
        city_prompt = CITY_PRESETS[city_name].style_prompt
    else:
        raise ValueError(f"Unknown city preset '{city_name}'; pass --prompt-file or use one of {list(CITY_PRESETS)}")

    by_rc: dict[tuple[int, int], dict[str, Any]] = {
        (t["row"], t["col"]): t for t in manifest["tiles"]
    }

    eligible = {
        rc
        for rc, t in by_rc.items()
        if t["kind"] == "paint" or (paint_water and t["kind"] == "water")
    }

    # Resolve target tile list
    if selected_tiles:
        anchors = [_parse_tile_spec(s) for s in selected_tiles]
        missing = [rc for rc in anchors if rc not in by_rc]
        if missing:
            raise ValueError(f"Requested tile(s) not in manifest: {missing}")
        ordered = anchors
    elif pilot_count is not None:
        rec_pilots = [tuple(p) for p in manifest.get("recommended_pilots", [])]
        rec_pilots = [rc for rc in rec_pilots if rc in eligible]
        if len(rec_pilots) < pilot_count:
            ranked = sorted(eligible, key=lambda rc: by_rc[rc]["detail_score"], reverse=True)
            for rc in ranked:
                if rc not in rec_pilots:
                    rec_pilots.append(rc)
        ordered = rec_pilots[:pilot_count]
    else:
        # Anchor BFS at already-painted tiles (e.g. approved pilot) or densest tile
        painted_dir = work_dir / "painted"
        existing_painted = [
            rc for rc in eligible if (painted_dir / f"r{rc[0]:03d}_c{rc[1]:03d}.png").exists()
        ]
        if existing_painted:
            anchors = existing_painted
        else:
            rec = [tuple(p) for p in manifest.get("recommended_pilots", []) if tuple(p) in eligible]
            anchors = rec[:1] if rec else [max(eligible, key=lambda rc: by_rc[rc]["detail_score"])]
        ordered = bfs_tile_order(eligible, anchors)

    painted_dir = work_dir / "painted"
    cond_dir = work_dir / "conditioned"
    review_dir = work_dir / "pilot_review"
    painted_dir.mkdir(parents=True, exist_ok=True)

    state_path = work_dir / "paint_state.json"
    state: dict[str, Any] = (
        json.loads(state_path.read_text(encoding="utf-8"))
        if state_path.exists()
        else {"model": model, "api_mode": api_mode, "painted": {}}
    )

    # Auto-resolve style reference if not explicitly passed
    style_img: Image.Image | None = None
    if style_ref is not None:
        style_img = Image.open(style_ref).convert("RGB")
        print(f"[paint] Using explicit style reference: {style_ref}")
    elif state.get("style_ref") and Path(state["style_ref"]).exists():
        style_img = Image.open(state["style_ref"]).convert("RGB")
        print(f"[paint] Reusing recorded style reference: {state['style_ref']}")

    to_run = [
        rc
        for rc in ordered
        if force or not (painted_dir / f"r{rc[0]:03d}_c{rc[1]:03d}.png").exists()
    ]
    print(
        f"[paint] City={city_name}, model={model}, api={api_mode}, "
        f"planned={len(ordered)}, remaining={len(to_run)}, overlap={overlap}px, "
        f"neighbor_conditioning={condition_neighbors}"
    )

    if dry_run:
        sample_prompt = build_tile_prompt(
            city_prompt,
            has_style_ref=style_img is not None or len(to_run) > 1,
            has_neighbor_strip=condition_neighbors and len(ordered) > 1,
            extra_instructions=extra_instructions,
        )
        print("[paint] DRY RUN — no API calls will be made.")
        print(f"[paint] First 10 tiles in BFS order: {to_run[:10]}")
        print("--- SAMPLE PROMPT ---")
        print(sample_prompt)
        print("---------------------")
        return {"dry_run": True, "remaining": len(to_run), "order": [list(rc) for rc in to_run]}

    client = NanoBananaClient(
        model=model,
        api_mode=api_mode,
        env_file=env_file,
    )

    done_count = 0
    for idx, (r, c) in enumerate(to_run, start=1):
        rec = by_rc[(r, c)]
        raw_path = work_dir / rec["raw_file"]
        out_path = painted_dir / f"r{r:03d}_c{c:03d}.png"

        raw_img = Image.open(raw_path).convert("RGB")

        # Gather already-painted cardinal neighbors for overlap conditioning
        neighbors: dict[str, Image.Image] = {}
        if condition_neighbors:
            for direction, (nr, nc) in (
                ("top", (r - 1, c)),
                ("bottom", (r + 1, c)),
                ("left", (r, c - 1)),
                ("right", (r, c + 1)),
            ):
                nb_path = painted_dir / f"r{nr:03d}_c{nc:03d}.png"
                if nb_path.exists():
                    neighbors[direction] = Image.open(nb_path).convert("RGB")

        input_img, has_strip = composite_neighbor_overlaps(raw_img, neighbors, overlap)
        if has_strip:
            cond_dir.mkdir(parents=True, exist_ok=True)
            input_img.save(cond_dir / f"r{r:03d}_c{c:03d}.png")

        refs: list[tuple[str, Image.Image]] = []
        if style_img is not None:
            refs.append(("STYLE REFERENCE TILE (match this exact illustration style and palette):", style_img))

        prompt = build_tile_prompt(
            city_prompt,
            has_style_ref=style_img is not None,
            has_neighbor_strip=has_strip,
            extra_instructions=extra_instructions,
        )

        t0 = time.monotonic()
        print(
            f"  [{idx}/{len(to_run)}] Painting r{r:03d}_c{c:03d} "
            f"(neighbors={list(neighbors.keys()) or 'none'}, style_ref={'yes' if style_img else 'no'})..."
        )
        painted_img = client.repaint(
            input_image=input_img,
            prompt=prompt,
            reference_images=refs,
            target_size=(tile_size, tile_size),
            aspect_ratio="1:1",
        )
        _atomic_save_png(painted_img, out_path)
        elapsed = time.monotonic() - t0

        # Lock first painted tile as persistent style reference if none was set yet
        if style_img is None:
            style_img = painted_img.copy()
            state["style_ref"] = str(out_path)

        # Save side-by-side comparison during pilot runs or for the first 2 tiles
        if pilot_count is not None or selected_tiles is not None or idx <= 2:
            save_comparison(raw_img, painted_img, review_dir / f"r{r:03d}_c{c:03d}_compare.png")

        state["model"] = model
        state["api_mode"] = api_mode
        state["painted"][f"{r},{c}"] = {
            "file": str(out_path.relative_to(work_dir)),
            "neighbors": list(neighbors.keys()),
            "elapsed_s": round(elapsed, 2),
        }
        state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
        done_count += 1
        print(f"    -> saved {out_path.name} ({elapsed:.1f}s)")

        if delay_s > 0 and idx < len(to_run):
            time.sleep(delay_s)

    print(f"[paint] Complete: painted {done_count} tile(s). Total painted: {len(state['painted'])}.")
    if pilot_count is not None or selected_tiles is not None:
        print(f"[paint] Inspect side-by-side previews in: {review_dir}")
    return state
