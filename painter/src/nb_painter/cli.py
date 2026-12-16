"""Command-line interface for the Nano Banana isometric map painting pipeline."""

from __future__ import annotations

import argparse
from pathlib import Path

from .capture import capture_tiles
from .joint import export_ai_toolkit_dataset
from .landmark import repaint_landmark
from .paint import export_batch_requests, import_batch_responses, paint_tiles
from .presets import CITY_PRESETS, LANDMARK_PRESETS
from .stitch import stitch_and_publish


def _parse_box(text: str) -> tuple[int, int, int, int]:
    parts = [int(p.strip()) for p in text.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("Expected 'x,y,width,height' in pixels")
    return parts[0], parts[1], parts[2], parts[3]


def _parse_angles(text: str) -> list[float]:
    return [float(p.strip()) for p in text.split(",") if p.strip()]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nb-paint",
        description="Deterministic WebGL RGB+depth capture, automated QC, Gemini Nano Banana 3 painting, LoRA export, and static viewer.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # 1) capture
    p_cap = sub.add_parser("capture", help="Capture overlapping WebGL RGB + 16-bit depth tiles")
    p_cap.add_argument("--repo", type=Path, required=True, help="Pad naar de stad-viewer (bv. ../vlissingen of ../middelburg)")
    p_cap.add_argument("--out", type=Path, required=True, help="Werkmap voor raw/depth-tegels en manifest")
    p_cap.add_argument("--city", default="middelburg", choices=sorted(CITY_PRESETS), help="Stads-preset")
    p_cap.add_argument("--page", default="index.html", help="HTML-startpagina binnen de viewer-map")
    p_cap.add_argument("--tile-size", type=int, default=2048, help="Square tile width/height in pixels")
    p_cap.add_argument("--overlap", type=int, default=256, help="Overlap in pixels between adjacent tiles")
    p_cap.add_argument("--mpp", type=float, default=0.25, help="Meters per pixel (0.25 => 25 cm/px)")
    p_cap.add_argument("--azimuth", type=float, default=-45.0, help="Single isometric azimuth angle in degrees")
    p_cap.add_argument("--angles", type=_parse_angles, default=None, help="Comma-separated angles for multi-view capture (e.g. -45,45,135,225)")
    p_cap.add_argument("--no-depth", action="store_true", help="Disable 16-bit depth map export")
    p_cap.add_argument("--no-borders", action="store_true", help="Disable WebGL ink outlines during capture")
    p_cap.add_argument("--no-shadows", action="store_true", help="Disable WebGL shadows during capture")
    p_cap.add_argument("--no-trees", action="store_true", help="Disable 3D trees during capture")
    p_cap.add_argument("--timeout", type=int, default=120, help="Seconds to wait for window.__iso.ready")
    p_cap.add_argument("--max-tiles", type=int, default=None, help="Optional cap on captured tiles")

    # 2) paint
    p_paint = sub.add_parser("paint", help="Repaint captured tiles with Gemini Nano Banana 3 + automated QC")
    p_paint.add_argument("--work", type=Path, required=True, help="Working directory containing manifest.json & raw/")
    p_paint.add_argument("--city", default=None, choices=sorted(CITY_PRESETS))
    p_paint.add_argument("--prompt-file", type=Path, default=None, help="Custom prompt text file")
    p_paint.add_argument("--extra", default=None, help="Extra instructions appended to the prompt")
    p_paint.add_argument("--model", default="gemini-nano-banana-3", help="Gemini image model ID")
    p_paint.add_argument("--api", default="auto", choices=["auto", "interactions", "generate_content", "mock"])
    p_paint.add_argument("--env-file", type=Path, default=None, help="Optional .env file containing GEMINI_API_KEY")
    p_paint.add_argument("--pilot", type=int, default=None, help="Paint only the top N recommended pilot tiles")
    p_paint.add_argument("--tiles", nargs="+", default=None, help="Explicit tile coordinates (e.g. 3,4 3,5)")
    p_paint.add_argument("--style-ref", type=Path, default=None, help="Approved pilot tile PNG used as style reference")
    p_paint.add_argument("--no-conditioning", action="store_true", help="Disable painted neighbor overlap conditioning")
    p_paint.add_argument("--paint-water", action="store_true", help="Also paint pure-water tiles")
    p_paint.add_argument("--no-qc", action="store_true", help="Disable automated shift/edge/water QC checks")
    p_paint.add_argument("--max-qc-retries", type=int, default=3, help="Max retries per tile when QC rejects an output")
    p_paint.add_argument("--max-usd", type=float, default=None, help="Hard spend cap in USD for this run")
    p_paint.add_argument("--cost-per-call", type=float, default=0.14, help="Estimated USD per API call for spend cap")
    p_paint.add_argument("--force", action="store_true", help="Re-paint tiles even if output PNG already exists")
    p_paint.add_argument("--dry-run", action="store_true", help="Print plan, cost estimate & sample prompt")
    p_paint.add_argument("--delay", type=float, default=0.4, help="Seconds to sleep between API calls")

    # 3) batch-export & batch-import (50% cost Gemini Batch API for teacher pairs)
    p_be = sub.add_parser("batch-export", help="Export teacher tiles to Gemini Batch API JSONL (half price)")
    p_be.add_argument("--work", type=Path, required=True)
    p_be.add_argument("--out", type=Path, required=True, help="Output JSONL path")
    p_be.add_argument("--city", default=None, choices=sorted(CITY_PRESETS))
    p_be.add_argument("--prompt-file", type=Path, default=None)
    p_be.add_argument("--style-ref", type=Path, default=None)
    p_be.add_argument("--max-tiles", type=int, default=None)
    p_be.add_argument("--step", type=int, default=1, help="Subsample stride across detail-ranked tiles")

    p_bi = sub.add_parser("batch-import", help="Import completed Gemini Batch API JSONL responses with QC")
    p_bi.add_argument("--work", type=Path, required=True)
    p_bi.add_argument("--responses", type=Path, required=True, help="Completed Batch API output JSONL")
    p_bi.add_argument("--city", default=None, choices=sorted(CITY_PRESETS))
    p_bi.add_argument("--no-qc", action="store_true")

    # 4) export-dataset (ostris/ai-toolkit Qwen-Image-2.1-Turbo LoRA)
    p_ds = sub.add_parser("export-dataset", help="Export QC-accepted pairs + config for ostris/ai-toolkit LoRA training")
    p_ds.add_argument("--work", type=Path, required=True)
    p_ds.add_argument("--out", type=Path, required=True, help="Output dataset directory")
    p_ds.add_argument("--city", default=None, choices=sorted(CITY_PRESETS))
    p_ds.add_argument("--resolution", type=int, default=1024)
    p_ds.add_argument("--steps", type=int, default=2500)
    p_ds.add_argument("--caption", default=None)

    # 5) landmark
    p_lm = sub.add_parser("landmark", help="Dedicated close-up Nano Banana pass for a landmark")
    p_lm.add_argument("--work", type=Path, required=True)
    p_lm.add_argument("--name", required=True, help=f"Landmark name (presets: {', '.join(sorted(LANDMARK_PRESETS))})")
    p_lm.add_argument("--box", type=_parse_box, required=True, help="Crop box 'x,y,width,height' in pixels")
    p_lm.add_argument("--ref-photo", type=Path, action="append", default=[])
    p_lm.add_argument("--style-ref", type=Path, default=None)
    p_lm.add_argument("--prompt", default=None)
    p_lm.add_argument("--city", default=None, choices=sorted(CITY_PRESETS))
    p_lm.add_argument("--model", default="gemini-nano-banana-3")
    p_lm.add_argument("--api", default="auto", choices=["auto", "interactions", "generate_content", "mock"])
    p_lm.add_argument("--env-file", type=Path, default=None)
    p_lm.add_argument("--feather", type=int, default=96)
    p_lm.add_argument("--size", type=int, default=2048)
    p_lm.add_argument("--no-apply", action="store_true")

    # 6) stitch
    p_st = sub.add_parser("stitch", help="Multiband-stitch tiles, generate WebP+depth pyramids, and write painted.html")
    p_st.add_argument("--work", type=Path, required=True)
    p_st.add_argument("--site-dir", type=Path, default=None)
    p_st.add_argument("--tile-px", type=int, default=512)
    p_st.add_argument("--quality", type=int, default=86)
    p_st.add_argument("--no-raw-layer", action="store_true")
    p_st.add_argument("--no-depth-layer", action="store_true")
    p_st.add_argument("--pyramid-only", action="store_true")

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "capture":
        capture_tiles(
            repo_dir=args.repo,
            out_dir=args.out,
            city=args.city,
            page_name=args.page,
            tile_size=args.tile_size,
            overlap=args.overlap,
            mpp=args.mpp,
            azimuth_deg=args.azimuth,
            angles=args.angles,
            export_depth=not args.no_depth,
            borders=not args.no_borders,
            shadows=not args.no_shadows,
            trees=not args.no_trees,
            timeout_s=args.timeout,
            max_tiles=args.max_tiles,
        )
    elif args.command == "paint":
        paint_tiles(
            work_dir=args.work,
            city=args.city,
            prompt_file=args.prompt_file,
            extra_instructions=args.extra,
            model=args.model,
            api_mode=args.api,
            env_file=args.env_file,
            pilot_count=args.pilot,
            selected_tiles=args.tiles,
            style_ref=args.style_ref,
            condition_neighbors=not args.no_conditioning,
            paint_water=args.paint_water,
            enable_qc=not args.no_qc,
            max_qc_retries=args.max_qc_retries,
            max_usd=args.max_usd,
            cost_per_call=args.cost_per_call,
            force=args.force,
            dry_run=args.dry_run,
            delay_s=args.delay,
        )
    elif args.command == "batch-export":
        export_batch_requests(
            work_dir=args.work,
            out_jsonl=args.out,
            city=args.city,
            prompt_file=args.prompt_file,
            style_ref=args.style_ref,
            max_tiles=args.max_tiles,
            seed_step=args.step,
        )
    elif args.command == "batch-import":
        import_batch_responses(
            work_dir=args.work,
            responses_jsonl=args.responses,
            city=args.city,
            enable_qc=not args.no_qc,
        )
    elif args.command == "export-dataset":
        export_ai_toolkit_dataset(
            work_dir=args.work,
            out_dir=args.out,
            city=args.city,
            resolution=args.resolution,
            steps=args.steps,
            trigger_caption=args.caption,
        )
    elif args.command == "landmark":
        repaint_landmark(
            work_dir=args.work,
            name=args.name,
            crop_box=args.box,
            ref_photos=args.ref_photo,
            style_ref=args.style_ref,
            custom_prompt=args.prompt,
            city=args.city,
            model=args.model,
            api_mode=args.api,
            env_file=args.env_file,
            feather_px=args.feather,
            render_size=args.size,
            apply_to_stitched=not args.no_apply,
        )
    elif args.command == "stitch":
        stitch_and_publish(
            work_dir=args.work,
            publish_dir=args.site_dir,
            tile_px=args.tile_px,
            webp_quality=args.quality,
            include_raw_layer=not args.no_raw_layer,
            include_depth_layer=not args.no_depth_layer,
            pyramid_only=args.pyramid_only,
        )


if __name__ == "__main__":
    main()
