"""Seam-conditioned Nano Banana painter with automated QC, hard spend cap, and Batch API support."""

from __future__ import annotations

import collections
import json
import os
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

from .gemini_client import (
    ApiMode,
    NanoBananaClient,
    build_batch_request_entry,
    extract_image_from_batch_response,
    write_batch_jsonl,
)
from .presets import CITY_PRESETS, build_tile_prompt
from .qc import QCThresholds, check_painted_tile, save_rejected_contact_sheet


def composite_neighbor_overlaps(
    raw_tile: Image.Image,
    neighbors: dict[str, Image.Image],
    overlap: int,
) -> tuple[Image.Image, bool]:
    """Overlay already-painted neighbor strips onto the raw tile's overlap borders."""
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
    while remaining:
        _expand([min(remaining)])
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


def _resolve_city_prompt(
    city_name: str,
    prompt_file: Path | None,
) -> tuple[str, str]:
    preset = CITY_PRESETS.get(city_name)
    sea_hex = preset.sea_hex if preset else "#6fa8b8"
    if prompt_file:
        return prompt_file.read_text(encoding="utf-8").strip(), sea_hex
    if preset:
        return preset.style_prompt, sea_hex
    raise ValueError(f"Unknown city preset '{city_name}'; pass --prompt-file or use one of {list(CITY_PRESETS)}")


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
    enable_qc: bool = True,
    max_qc_retries: int = 3,
    qc_thresholds: QCThresholds | None = None,
    max_usd: float | None = None,
    cost_per_call: float = 0.14,
    force: bool = False,
    dry_run: bool = False,
    delay_s: float = 0.4,
) -> dict[str, Any]:
    """Paint captured tiles using Gemini Nano Banana 3 with automated QC and hard spend cap."""
    work_dir = work_dir.resolve()
    manifest_path = work_dir / "manifest.json"
    if not manifest_path.exists():
        raise FileNotFoundError(f"Missing {manifest_path}; run 'nb-paint capture' first.")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    tile_size: int = manifest["tile_size"]
    overlap: int = manifest["overlap"]
    city_name = city or manifest.get("city", "middelburg")
    city_prompt, sea_hex = _resolve_city_prompt(city_name, prompt_file)

    by_rc: dict[tuple[int, int], dict[str, Any]] = {(t["row"], t["col"]): t for t in manifest["tiles"]}
    eligible = {
        rc
        for rc, t in by_rc.items()
        if t["kind"] == "paint" or (paint_water and t["kind"] == "water")
    }

    painted_dir = work_dir / "painted"
    cond_dir = work_dir / "conditioned"
    review_dir = work_dir / "pilot_review"
    reject_dir = work_dir / "rejected"
    painted_dir.mkdir(parents=True, exist_ok=True)

    if selected_tiles:
        anchors = [_parse_tile_spec(s) for s in selected_tiles]
        missing = [rc for rc in anchors if rc not in by_rc]
        if missing:
            raise ValueError(f"Requested tile(s) not in manifest: {missing}")
        ordered = anchors
    elif pilot_count is not None:
        rec_pilots = [tuple(p) for p in manifest.get("recommended_pilots", []) if tuple(p) in eligible]
        if len(rec_pilots) < pilot_count:
            ranked = sorted(eligible, key=lambda rc: by_rc[rc]["detail_score"], reverse=True)
            for rc in ranked:
                if rc not in rec_pilots:
                    rec_pilots.append(rc)
        ordered = rec_pilots[:pilot_count]
    else:
        existing_painted = [
            rc for rc in eligible if (painted_dir / f"r{rc[0]:03d}_c{rc[1]:03d}.png").exists()
        ]
        if existing_painted:
            anchors = existing_painted
        else:
            rec = [tuple(p) for p in manifest.get("recommended_pilots", []) if tuple(p) in eligible]
            anchors = rec[:1] if rec else [max(eligible, key=lambda rc: by_rc[rc]["detail_score"])]
        ordered = bfs_tile_order(eligible, anchors)

    state_path = work_dir / "paint_state.json"
    state: dict[str, Any] = (
        json.loads(state_path.read_text(encoding="utf-8"))
        if state_path.exists()
        else {"model": model, "api_mode": api_mode, "calls": 0, "estimated_usd": 0.0, "painted": {}, "rejected": {}}
    )
    state.setdefault("calls", 0)
    state.setdefault("estimated_usd", 0.0)
    state.setdefault("rejected", {})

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
    est_run_usd = len(to_run) * (0.0 if api_mode == "mock" else cost_per_call)
    print(
        f"[paint] City={city_name}, model={model}, api={api_mode}, "
        f"planned={len(ordered)}, remaining={len(to_run)}, qc={enable_qc}, "
        f"est_cost=${est_run_usd:.2f}" + (f", cap=${max_usd:.2f}" if max_usd is not None else "")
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
        return {
            "dry_run": True,
            "remaining": len(to_run),
            "estimated_usd": round(est_run_usd, 2),
            "order": [list(rc) for rc in to_run],
        }

    client = NanoBananaClient(model=model, api_mode=api_mode, env_file=env_file)
    run_spent_usd = 0.0
    reject_sheet_entries: list[tuple[str, Path, str]] = []
    done_count = 0

    for idx, (r, c) in enumerate(to_run, start=1):
        rec = by_rc[(r, c)]
        raw_img = Image.open(work_dir / rec["raw_file"]).convert("RGB")
        depth_img = (
            Image.open(work_dir / rec["depth_file"])
            if rec.get("depth_file") and (work_dir / rec["depth_file"]).exists()
            else None
        )
        out_path = painted_dir / f"r{r:03d}_c{c:03d}.png"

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

        attempts = max(1, max_qc_retries) if enable_qc else 1
        accepted_img: Image.Image | None = None
        last_qc = None
        stopped_on_cap = False

        for attempt in range(1, attempts + 1):
            call_cost = 0.0 if api_mode == "mock" else cost_per_call
            if max_usd is not None and (run_spent_usd + call_cost) > max_usd + 1e-9:
                print(
                    f"[paint] HARD SPEND CAP reached (${run_spent_usd:.2f} / ${max_usd:.2f}). "
                    "Stopping cleanly; re-run later to resume."
                )
                stopped_on_cap = True
                break

            t0 = time.monotonic()
            print(
                f"  [{idx}/{len(to_run)}] Painting r{r:03d}_c{c:03d} attempt {attempt}/{attempts} "
                f"(neighbors={list(neighbors.keys()) or 'none'}, style_ref={'yes' if style_img else 'no'})..."
            )
            candidate = client.repaint(
                input_image=input_img,
                prompt=prompt,
                reference_images=refs,
                target_size=(tile_size, tile_size),
                aspect_ratio="1:1",
            )
            elapsed = time.monotonic() - t0
            run_spent_usd += call_cost
            state["calls"] = int(state.get("calls", 0)) + 1
            state["estimated_usd"] = round(float(state.get("estimated_usd", 0.0)) + call_cost, 4)

            if enable_qc:
                qc = check_painted_tile(
                    raw_img,
                    candidate,
                    depth=depth_img,
                    sea_hex=sea_hex,
                    thresholds=qc_thresholds,
                )
                last_qc = qc
                if qc.passed:
                    accepted_img = candidate
                    print(
                        f"    -> QC PASS (shift={qc.shift_px}px, edge_corr={qc.edge_corr:.3f}, "
                        f"water={qc.water_edge_ratio:.2f}, {elapsed:.1f}s)"
                    )
                    break
                rej_path = reject_dir / f"r{r:03d}_c{c:03d}_try{attempt}.png"
                _atomic_save_png(candidate, rej_path)
                reason_str = "; ".join(qc.reasons)
                reject_sheet_entries.append((f"r{r:03d}_c{c:03d} #{attempt}", rej_path, reason_str))
                state["rejected"].setdefault(f"{r},{c}", []).append(qc.to_dict())
                print(f"    -> QC REJECT ({reason_str}) [{elapsed:.1f}s]")
            else:
                accepted_img = candidate
                print(f"    -> saved {out_path.name} ({elapsed:.1f}s)")
                break

            if delay_s > 0:
                time.sleep(delay_s)

        if stopped_on_cap:
            state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
            break

        if accepted_img is not None:
            _atomic_save_png(accepted_img, out_path)
            if style_img is None:
                style_img = accepted_img.copy()
                state["style_ref"] = str(out_path)
            if pilot_count is not None or selected_tiles is not None or idx <= 2:
                save_comparison(raw_img, accepted_img, review_dir / f"r{r:03d}_c{c:03d}_compare.png")

            state["model"] = model
            state["api_mode"] = api_mode
            state["painted"][f"{r},{c}"] = {
                "file": str(out_path.relative_to(work_dir)),
                "neighbors": list(neighbors.keys()),
                "qc": last_qc.to_dict() if last_qc else None,
            }
            done_count += 1
        else:
            print(f"    -> DROPPED r{r:03d}_c{c:03d} after {attempts} failed QC attempts")

        state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
        if delay_s > 0 and idx < len(to_run):
            time.sleep(delay_s)

    if reject_sheet_entries:
        sheet_path = save_rejected_contact_sheet(reject_sheet_entries, reject_dir / "rejected_contact_sheet.png")
        print(f"[paint] Rejected contact sheet saved to {sheet_path}")

    print(
        f"[paint] Complete: accepted {done_count} tile(s), total accepted={len(state['painted'])}, "
        f"cumulative calls={state['calls']}, est_usd=${state['estimated_usd']:.2f}."
    )
    return state


def export_batch_requests(
    work_dir: Path,
    out_jsonl: Path,
    *,
    city: str | None = None,
    prompt_file: Path | None = None,
    style_ref: Path | None = None,
    max_tiles: int | None = None,
    seed_step: int = 1,
) -> dict[str, Any]:
    """Export independent teacher tiles as a Gemini Batch API JSONL file (50% cost)."""
    work_dir = work_dir.resolve()
    manifest = json.loads((work_dir / "manifest.json").read_text(encoding="utf-8"))
    tile_size: int = manifest["tile_size"]
    city_name = city or manifest.get("city", "middelburg")
    city_prompt, _ = _resolve_city_prompt(city_name, prompt_file)

    style_img = Image.open(style_ref).convert("RGB") if style_ref else None
    refs = (
        [("STYLE REFERENCE TILE (match this exact illustration style and palette):", style_img)]
        if style_img is not None
        else []
    )
    prompt = build_tile_prompt(city_prompt, has_style_ref=style_img is not None, has_neighbor_strip=False)

    candidates = [t for t in manifest["tiles"] if t["kind"] == "paint"]
    # Sort by detail_score descending and sample evenly so the teacher dataset covers dense + sparse areas
    candidates.sort(key=lambda t: t["detail_score"], reverse=True)
    if seed_step > 1:
        candidates = candidates[::seed_step]
    if max_tiles is not None:
        candidates = candidates[:max_tiles]

    entries = []
    for t in candidates:
        key = f"r{t['row']:03d}_c{t['col']:03d}"
        raw_img = Image.open(work_dir / t["raw_file"]).convert("RGB")
        entries.append(
            build_batch_request_entry(
                key=key,
                input_image=raw_img,
                prompt=prompt,
                reference_images=refs,
                target_size=(tile_size, tile_size),
                aspect_ratio="1:1",
            )
        )

    write_batch_jsonl(entries, out_jsonl)
    print(f"[batch] Wrote {len(entries)} Gemini Batch API requests to {out_jsonl}")
    return {"jsonl": str(out_jsonl), "count": len(entries)}


def import_batch_responses(
    work_dir: Path,
    responses_jsonl: Path,
    *,
    city: str | None = None,
    enable_qc: bool = True,
    qc_thresholds: QCThresholds | None = None,
) -> dict[str, Any]:
    """Import completed Gemini Batch API JSONL outputs into painted/ with automated QC."""
    work_dir = work_dir.resolve()
    manifest = json.loads((work_dir / "manifest.json").read_text(encoding="utf-8"))
    tile_size: int = manifest["tile_size"]
    city_name = city or manifest.get("city", "middelburg")
    preset = CITY_PRESETS.get(city_name)
    sea_hex = preset.sea_hex if preset else "#6fa8b8"

    by_key = {f"r{t['row']:03d}_c{t['col']:03d}": t for t in manifest["tiles"]}
    painted_dir = work_dir / "painted"
    reject_dir = work_dir / "rejected"
    painted_dir.mkdir(parents=True, exist_ok=True)

    accepted = 0
    rejected = 0
    reject_entries: list[tuple[str, Path, str]] = []

    for line in responses_jsonl.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        entry = json.loads(line)
        key = entry.get("key")
        if key not in by_key:
            continue
        img = extract_image_from_batch_response(entry)
        if img is None:
            rejected += 1
            continue
        if img.size != (tile_size, tile_size):
            img = img.resize((tile_size, tile_size), Image.Resampling.LANCZOS)

        rec = by_key[key]
        raw_img = Image.open(work_dir / rec["raw_file"]).convert("RGB")
        depth_img = (
            Image.open(work_dir / rec["depth_file"])
            if rec.get("depth_file") and (work_dir / rec["depth_file"]).exists()
            else None
        )

        if enable_qc:
            qc = check_painted_tile(raw_img, img, depth=depth_img, sea_hex=sea_hex, thresholds=qc_thresholds)
            if not qc.passed:
                rej_path = reject_dir / f"{key}_batch.png"
                _atomic_save_png(img, rej_path)
                reject_entries.append((key, rej_path, "; ".join(qc.reasons)))
                rejected += 1
                continue

        _atomic_save_png(img, painted_dir / f"{key}.png")
        accepted += 1

    if reject_entries:
        save_rejected_contact_sheet(reject_entries, reject_dir / "rejected_contact_sheet.png")

    print(f"[batch] Imported {accepted} accepted tiles, {rejected} rejected tiles from {responses_jsonl}")
    return {"accepted": accepted, "rejected": rejected}
