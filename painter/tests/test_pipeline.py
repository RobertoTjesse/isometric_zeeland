"""End-to-end and unit tests for the nano-banana-painter pipeline."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from nb_painter.capture import classify_tile
from nb_painter.cli import main as cli_main
from nb_painter.landmark import composite_landmark_patch
from nb_painter.paint import bfs_tile_order, composite_neighbor_overlaps
from nb_painter.stitch import stitch_multiband


def _make_synthetic_tile(seed_color: tuple[int, int, int], size: int = 256) -> Image.Image:
    im = Image.new("RGB", (size, size), seed_color)
    draw = ImageDraw.Draw(im)
    for k in range(16, size - 24, 48):
        draw.rectangle([k, k, k + 28, k + 22], fill=(200, 110, 75), outline=(65, 45, 30))
        draw.ellipse([size - k - 22, k, size - k, k + 22], fill=(110, 155, 85))
    return im


class TestPipeline(unittest.TestCase):
    def test_classify_tile_categories(self) -> None:
        paper = Image.new("RGB", (256, 256), (239, 230, 211))
        sea = Image.new("RGB", (256, 256), (111, 168, 184))
        city = _make_synthetic_tile((239, 228, 207))

        self.assertEqual(classify_tile(paper)[0], "empty")
        self.assertEqual(classify_tile(sea)[0], "water")
        self.assertEqual(classify_tile(city)[0], "paint")

    def test_bfs_tile_order_expands_from_anchor_and_handles_islands(self) -> None:
        coords = {(0, 0), (0, 1), (1, 0), (1, 1), (4, 4), (4, 5)}
        order = bfs_tile_order(coords, anchors=[(1, 1)])
        self.assertEqual(order[0], (1, 1))
        self.assertEqual(set(order), coords)
        # First 4 tiles must be the connected component containing (1,1)
        self.assertEqual(set(order[:4]), {(0, 0), (0, 1), (1, 0), (1, 1)})

    def test_composite_neighbor_overlaps_copies_strips_and_averages_corner(self) -> None:
        raw = Image.new("RGB", (128, 128), (10, 10, 10))
        top_nb = Image.new("RGB", (128, 128), (200, 0, 0))
        left_nb = Image.new("RGB", (128, 128), (0, 200, 0))

        comp, has_strip = composite_neighbor_overlaps(raw, {"top": top_nb, "left": left_nb}, overlap=32)
        self.assertTrue(has_strip)
        arr = np.asarray(comp)
        # Top-only strip
        self.assertTrue(np.allclose(arr[10, 80], [200, 0, 0]))
        # Left-only strip
        self.assertTrue(np.allclose(arr[80, 10], [0, 200, 0]))
        # Corner intersection averaged
        self.assertTrue(np.allclose(arr[10, 10], [100, 100, 0]))
        # Interior untouched raw
        self.assertTrue(np.allclose(arr[90, 90], [10, 10, 10]))

    def test_multiband_stitch_exact_on_identical_source(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            raw_dir = work / "raw"
            raw_dir.mkdir()

            # Build a 448x448 source scene and slice into 2x2 overlapping 256x256 tiles (overlap=64)
            scene = _make_synthetic_tile((235, 224, 200), size=448)
            tile_size, overlap = 256, 64
            stride = tile_size - overlap
            tiles = []
            for r in range(2):
                for c in range(2):
                    x, y = c * stride, r * stride
                    crop = scene.crop((x, y, x + tile_size, y + tile_size))
                    rel = f"raw/r{r:03d}_c{c:03d}.png"
                    crop.save(work / rel)
                    tiles.append(
                        {
                            "row": r,
                            "col": c,
                            "x_px": x,
                            "y_px": y,
                            "width": tile_size,
                            "height": tile_size,
                            "raw_file": rel,
                            "kind": "paint",
                            "detail_score": 10.0,
                            "content_ratio": 0.5,
                            "cam_u": float(c),
                            "cam_v": float(-r),
                        }
                    )

            manifest = {
                "city": "middelburg",
                "tile_size": tile_size,
                "overlap": overlap,
                "stride": stride,
                "rows": 2,
                "cols": 2,
                "canvas_width": 448,
                "canvas_height": 448,
                "recommended_pilots": [[0, 0]],
                "tiles": tiles,
            }
            (work / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

            stitched = stitch_multiband(work, manifest, use_painted=False)
            diff = np.abs(np.asarray(stitched, dtype=np.float32) - np.asarray(scene, dtype=np.float32))
            self.assertLess(float(diff.mean()), 0.5)

    def test_landmark_composite_feathers_cleanly(self) -> None:
        canvas = Image.new("RGB", (300, 300), (200, 190, 175))
        patch = Image.new("RGB", (120, 120), (140, 95, 70))
        out = composite_landmark_patch(canvas, patch, x=90, y=90, width=120, height=120, feather_px=30)
        arr = np.asarray(out)
        # Outside box untouched
        self.assertEqual(tuple(arr[10, 10]), (200, 190, 175))
        # Center modified
        self.assertNotEqual(tuple(arr[150, 150]), (200, 190, 175))

    def test_cli_end_to_end_mock_flow(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            raw_dir = work / "raw"
            raw_dir.mkdir()

            tile_size, overlap = 256, 64
            stride = tile_size - overlap
            tiles = []
            for r in range(2):
                for c in range(2):
                    im = (
                        Image.new("RGB", (tile_size, tile_size), (111, 168, 184))
                        if (r == 1 and c == 1)
                        else _make_synthetic_tile((238, 226, 204), size=tile_size)
                    )
                    rel = f"raw/r{r:03d}_c{c:03d}.png"
                    im.save(work / rel)
                    kind, detail, content = classify_tile(im)
                    tiles.append(
                        {
                            "row": r,
                            "col": c,
                            "x_px": c * stride,
                            "y_px": r * stride,
                            "width": tile_size,
                            "height": tile_size,
                            "raw_file": rel,
                            "kind": kind,
                            "detail_score": detail,
                            "content_ratio": content,
                            "cam_u": float(c),
                            "cam_v": float(-r),
                        }
                    )

            manifest = {
                "city": "middelburg",
                "tile_size": tile_size,
                "overlap": overlap,
                "stride": stride,
                "rows": 2,
                "cols": 2,
                "canvas_width": stride + tile_size,
                "canvas_height": stride + tile_size,
                "recommended_pilots": [[0, 0]],
                "tiles": tiles,
            }
            (work / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

            # 1) Pilot dry-run
            cli_main(["paint", "--work", str(work), "--pilot", "1", "--dry-run"])
            # 2) Pilot mock paint
            cli_main(["paint", "--work", str(work), "--pilot", "1", "--api", "mock", "--delay", "0"])
            self.assertTrue((work / "painted" / "r000_c000.png").exists())
            self.assertTrue((work / "pilot_review" / "r000_c000_compare.png").exists())

            # 3) Paint remaining tiles (should skip pure-water tile r001_c001)
            cli_main(["paint", "--work", str(work), "--api", "mock", "--delay", "0"])
            self.assertTrue((work / "painted" / "r000_c001.png").exists())
            self.assertTrue((work / "painted" / "r001_c000.png").exists())
            self.assertFalse((work / "painted" / "r001_c001.png").exists())
            self.assertTrue((work / "conditioned" / "r000_c001.png").exists())

            # 4) Stitch + WebP tile pyramid + static painted.html
            site_dir = work / "site"
            cli_main(["stitch", "--work", str(work), "--site-dir", str(site_dir), "--tile-px", "256"])
            self.assertTrue((work / "stitched_painted.png").exists())
            self.assertTrue((site_dir / "painted.html").exists())
            self.assertTrue((site_dir / "pyramid.json").exists())
            self.assertTrue((site_dir / "tiles_painted" / "0" / "0" / "0.webp").exists())
            self.assertTrue((site_dir / "tiles_raw" / "0" / "0" / "0.webp").exists())

            # 5) Landmark close-up mock pass + pyramid-only refresh
            cli_main(
                [
                    "landmark",
                    "--work",
                    str(work),
                    "--name",
                    "lange_jan",
                    "--box",
                    "80,80,160,160",
                    "--size",
                    "256",
                    "--feather",
                    "32",
                    "--api",
                    "mock",
                ]
            )
            self.assertTrue((work / "landmarks" / "lange_jan" / "repainted_crop.png").exists())
            cli_main(["stitch", "--work", str(work), "--site-dir", str(site_dir), "--tile-px", "256", "--pyramid-only"])


if __name__ == "__main__":
    unittest.main()
