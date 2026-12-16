"""Command-line interface for the Nano Banana isometric map painting pipeline."""

from __future__ import annotations

import argparse
from pathlib import Path

from .capture import capture_tiles
from .landmark import repaint_landmark
from .paint import paint_tiles
from .presets import CITY_PRESETS, LANDMARK_PRESETS
from .stitch import stitch_and_publish


def _parse_box(text: str) -> tuple[int, int, int, int]:
    parts = [int(p.strip()) for p in text.split(",")]
    if len(parts) != 4:
        raise argparse.ArgumentTypeError("Expected 'x,y,width,height' in pixels")
    return parts[0], parts[1], parts[2], parts[3]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nb-paint",
        description="Deterministic WebGL tile capture + Gemini Nano Banana 3 isometric map painting pipeline.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # 1) capture
    p_cap = sub.add_parser("capture", help="Capture overlapping WebGL tiles from an isometric map repo")
    p_cap.add_argument("--repo", type=Path, required=True, help="Pad naar de stad-viewer (bv. ../vlissingen of ../middelburg)")
    p_cap.add_argument("--out", type=Path, required=True, help="Werkmap voor ruwe tegels en manifest.json")
    p_cap.add_argument("--city", default="middelburg", choices=sorted(CITY_PRESETS), help="Stads-preset (vlissingen of middelburg)")
    p_cap.add_argument("--page", default="index.html", help="HTML-startpagina binnen de viewer-map")
    p_cap.add_argument("--tile-size", type=int, default=2048, help="Square tile width/height in pixels")
    p_cap.add_argument("--overlap", type=int, default=256, help="Overlap in pixels between adjacent tiles")
    p_cap.add_argument("--mpp", type=float, default=0.5, help="Meters per pixel (0.5 => 1024 m per 2048 px tile)")
    p_cap.add_argument("--azimuth", type=float, default=-45.0, help="Isometric azimuth angle in degrees")
    p_cap.add_argument("--no-borders", action="store_true", help="Disable WebGL ink outlines during capture")
    p_cap.add_argument("--no-shadows", action="store_true", help="Disable WebGL shadows during capture")
    p_cap.add_argument("--no-trees", action="store_true", help="Disable 3D trees during capture")
    p_cap.add_argument("--timeout", type=int, default=120, help="Seconds to wait for window.__iso.ready")
    p_cap.add_argument("--max-tiles", type=int, default=None, help="Optional cap on captured tiles (for quick tests)")

    # 2) paint
    p_paint = sub.add_parser("paint", help="Repaint captured tiles with Gemini Nano Banana 3")
    p_paint.add_argument("--work", type=Path, required=True, help="Working directory containing manifest.json & raw/")
    p_paint.add_argument("--city", default=None, choices=sorted(CITY_PRESETS), help="Override city style preset")
    p_paint.add_argument("--prompt-file", type=Path, default=None, help="Custom prompt text file")
    p_paint.add_argument("--extra", default=None, help="Extra instructions appended to the prompt")
    p_paint.add_argument("--model", default="gemini-nano-banana-3", help="Gemini image model ID")
    p_paint.add_argument(
        "--api",
        default="auto",
        choices=["auto", "interactions", "generate_content", "mock"],
        help="API surface (use 'mock' for zero-cost offline pipeline testing)",
    )
    p_paint.add_argument("--env-file", type=Path, default=None, help="Optional .env file containing GEMINI_API_KEY")
    p_paint.add_argument("--pilot", type=int, default=None, help="Paint only the top N recommended pilot tiles")
    p_paint.add_argument("--tiles", nargs="+", default=None, help="Explicit tile coordinates to paint (e.g. 3,4 3,5)")
    p_paint.add_argument("--style-ref", type=Path, default=None, help="Approved pilot tile PNG used as style reference")
    p_paint.add_argument("--no-conditioning", action="store_true", help="Disable painted neighbor overlap conditioning")
    p_paint.add_argument("--paint-water", action="store_true", help="Also paint pure-water tiles (skipped by default)")
    p_paint.add_argument("--force", action="store_true", help="Re-paint tiles even if output PNG already exists")
    p_paint.add_argument("--dry-run", action="store_true", help="Print plan & sample prompt without calling Gemini")
    p_paint.add_argument("--delay", type=float, default=0.4, help="Seconds to sleep between API calls")

    # 3) landmark
    p_lm = sub.add_parser("landmark", help="Dedicated close-up Nano Banana pass for a landmark (e.g. lange_jan, stadhuis_middelburg)")
    p_lm.add_argument("--work", type=Path, required=True, help="Working directory with stitched_painted.png")
    p_lm.add_argument("--name", required=True, help=f"Landmark name (built-in presets: {', '.join(sorted(LANDMARK_PRESETS))})")
    p_lm.add_argument("--box", type=_parse_box, required=True, help="Crop box 'x,y,width,height' in pixels on stitched canvas")
    p_lm.add_argument("--ref-photo", type=Path, action="append", default=[], help="Real-world photo reference (repeatable)")
    p_lm.add_argument("--style-ref", type=Path, default=None, help="Style reference tile PNG")
    p_lm.add_argument("--prompt", default=None, help="Custom landmark prompt (overrides built-in preset)")
    p_lm.add_argument("--city", default=None, choices=sorted(CITY_PRESETS))
    p_lm.add_argument("--model", default="gemini-nano-banana-3")
    p_lm.add_argument("--api", default="auto", choices=["auto", "interactions", "generate_content", "mock"])
    p_lm.add_argument("--env-file", type=Path, default=None)
    p_lm.add_argument("--feather", type=int, default=96, help="Feathered blend border in pixels")
    p_lm.add_argument("--size", type=int, default=2048, help="Repaint resolution in pixels")
    p_lm.add_argument("--no-apply", action="store_true", help="Save repainted crop without updating stitched_painted.png")

    # 4) stitch
    p_st = sub.add_parser("stitch", help="Multiband-stitch tiles, generate WebP pyramid, and write painted.html")
    p_st.add_argument("--work", type=Path, required=True, help="Working directory with manifest.json, raw/, painted/")
    p_st.add_argument("--site-dir", type=Path, default=None, help="Output directory for painted.html + WebP tiles")
    p_st.add_argument("--tile-px", type=int, default=512, help="Pyramid tile size in pixels")
    p_st.add_argument("--quality", type=int, default=86, help="WebP quality (1-100)")
    p_st.add_argument("--no-raw-layer", action="store_true", help="Skip generating raw 3D comparison pyramid")
    p_st.add_argument("--pyramid-only", action="store_true", help="Rebuild pyramid/viewer from existing stitched_painted.png")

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
            force=args.force,
            dry_run=args.dry_run,
            delay_s=args.delay,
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
            pyramid_only=args.pyramid_only,
        )


if __name__ == "__main__":
    main()
