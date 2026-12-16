"""End-to-end and unit tests for the nano-banana-painter v2 pipeline."""

from __future__ import annotations

import base64
import io
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw

from nb_painter.capture import classify_tile, decode_rg16_depth_png
from nb_painter.cli import main as cli_main
from nb_painter.joint import build_shifted_grids, joint_denoise, make_tent_weight
from nb_painter.landmark import composite_landmark_patch
from nb_painter.paint import bfs_tile_order, composite_neighbor_overlaps
from nb_painter.qc import check_painted_tile
from nb_painter.stitch import stitch_multiband


def _make_synthetic_tile(seed_color: tuple[int, int, int], size: int = 256) -> Image.Image:
    im = Image.new("RGB", (size, size), seed_color)
    draw = ImageDraw.Draw(im)
    for k in range(16, size - 24, 48):
        draw.rectangle([k, k, k + 28, k + 22], fill=(200, 110, 75), outline=(65, 45, 30))
        draw.ellipse([size - k - 22, k, size - k, k + 22], fill=(110, 155, 85))
    return im


def _make_synthetic_depth(size: int = 256) -> Image.Image:
    arr = np.full((size, size), 40000, dtype=np.uint16)
    for k in range(16, size - 24, 48):
        arr[k : k + 22, k : k + 28] = 28000
    return Image.fromarray(arr)


class TestPipelineV2(unittest.TestCase):
    def test_classify_tile_categories(self) -> None:
        paper = Image.new("RGB", (256, 256), (239, 230, 211))
        sea = Image.new("RGB", (256, 256), (111, 168, 184))
        city = _make_synthetic_tile((239, 228, 207))
        self.assertEqual(classify_tile(paper)[0], "empty")
        self.assertEqual(classify_tile(sea)[0], "water")
        self.assertEqual(classify_tile(city)[0], "paint")

    def test_decode_rg16_depth_png(self) -> None:
        rg = np.zeros((16, 16, 3), dtype=np.uint8)
        rg[..., 0] = 0x12  # high byte
        rg[..., 1] = 0x34  # low byte -> 0x1234 = 4660
        buf = io.BytesIO()
        Image.fromarray(rg, mode="RGB").save(buf, format="PNG")
        depth = decode_rg16_depth_png(buf.getvalue())
        self.assertEqual(depth.mode, "I;16")
        self.assertEqual(int(np.asarray(depth)[0, 0]), 0x1234)

    def test_qc_detects_shift_and_water_hallucination(self) -> None:
        raw = _make_synthetic_tile((235, 224, 200), size=256)
        depth = _make_synthetic_depth(256)
        ok_res = check_painted_tile(raw, raw, depth=depth)
        self.assertTrue(ok_res.passed)
        self.assertEqual(ok_res.shift_px, 0.0)

        # Shift painted output by 8 px -> must fail QC
        shifted = ImageChops.offset(raw, 8, -4)
        bad_shift = check_painted_tile(raw, shifted, depth=depth)
        self.assertFalse(bad_shift.passed)
        self.assertGreater(bad_shift.shift_px, 4.0)

        # Hallucinate noisy buildings onto open sea -> must fail water QC
        sea_raw = Image.new("RGB", (256, 256), (111, 168, 184))
        hallucinated = sea_raw.copy()
        draw = ImageDraw.Draw(hallucinated)
        for x in range(40, 210, 14):
            draw.rectangle([x, 40, x + 8, 210], fill=(220, 90, 60), outline=(20, 20, 20))
        bad_water = check_painted_tile(sea_raw, hallucinated, sea_hex="#6fa8b8")
        self.assertFalse(bad_water.passed)
        self.assertTrue(any("water_hallucination" in r for r in bad_water.reasons))

    def test_bfs_tile_order_and_overlap_compositing(self) -> None:
        coords = {(0, 0), (0, 1), (1, 0), (1, 1), (4, 4), (4, 5)}
        order = bfs_tile_order(coords, anchors=[(1, 1)])
        self.assertEqual(order[0], (1, 1))
        self.assertEqual(set(order[:4]), {(0, 0), (0, 1), (1, 0), (1, 1)})

        raw = Image.new("RGB", (128, 128), (10, 10, 10))
        top_nb = Image.new("RGB", (128, 128), (200, 0, 0))
        left_nb = Image.new("RGB", (128, 128), (0, 200, 0))
        comp, has_strip = composite_neighbor_overlaps(raw, {"top": top_nb, "left": left_nb}, overlap=32)
        self.assertTrue(has_strip)
        arr = np.asarray(comp)
        self.assertTrue(np.allclose(arr[10, 10], [100, 100, 0]))
        self.assertTrue(np.allclose(arr[90, 90], [10, 10, 10]))

    def test_multidiffusion_joint_denoise_and_repaint_pinning(self) -> None:
        # Target clean latent (4, 48, 48) denoised in 24x24 shifted windows (stride 16)
        rng = np.random.default_rng(42)
        target = rng.normal(0.0, 1.0, size=(4, 48, 48)).astype(np.float32)
        noise = rng.normal(0.0, 1.0, size=(4, 48, 48)).astype(np.float32)
        grids = list(build_shifted_grids(48, 48, window=24, stride=16))
        sigmas = np.linspace(1.0, 0.0, 9, dtype=np.float32)

        # Ideal flow-matching velocity v = noise - target
        def predict(patch: np.ndarray, pos: tuple[int, int], sigma: float) -> np.ndarray:
            y, x = pos
            return noise[:, y : y + 24, x : x + 24] - target[:, y : y + 24, x : x + 24]

        known = np.ones_like(target) * 3.0
        mask = np.zeros((1, 48, 48), dtype=np.float32)
        mask[:, :12, :12] = 1.0  # pin top-left corner

        out = joint_denoise(
            noise,
            sigmas,
            grids,
            predict,
            window=24,
            weight=make_tent_weight(24, flat_center=12),
            known=known,
            mask=mask,
        )
        # Pinned corner equals known exactly; unpinned region converges to target with zero seam
        self.assertTrue(np.allclose(out[:, :12, :12], 3.0, atol=1e-4))
        self.assertTrue(np.allclose(out[:, 12:, 12:], target[:, 12:, 12:], atol=1e-4))

    def test_multiband_stitch_and_landmark_composite(self) -> None:
        canvas = Image.new("RGB", (300, 300), (200, 190, 175))
        patch = Image.new("RGB", (120, 120), (140, 95, 70))
        out = composite_landmark_patch(canvas, patch, x=90, y=90, width=120, height=120, feather_px=30)
        arr = np.asarray(out)
        self.assertEqual(tuple(arr[10, 10]), (200, 190, 175))
        self.assertNotEqual(tuple(arr[150, 150]), (200, 190, 175))

        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            (work / "raw").mkdir()
            scene = _make_synthetic_tile((235, 224, 200), size=448)
            tile_size, overlap, stride = 256, 64, 192
            tiles = []
            for r in range(2):
                for c in range(2):
                    x, y = c * stride, r * stride
                    rel = f"raw/r{r:03d}_c{c:03d}.png"
                    scene.crop((x, y, x + tile_size, y + tile_size)).save(work / rel)
                    tiles.append(
                        {"row": r, "col": c, "x_px": x, "y_px": y, "width": tile_size, "height": tile_size,
                         "raw_file": rel, "depth_file": None, "kind": "paint", "detail_score": 10.0,
                         "content_ratio": 0.5, "cam_u": float(c), "cam_v": float(-r)}
                    )
            manifest = {
                "city": "middelburg", "tile_size": tile_size, "overlap": overlap, "stride": stride,
                "rows": 2, "cols": 2, "canvas_width": 448, "canvas_height": 448, "tiles": tiles,
            }
            stitched = stitch_multiband(work, manifest, use_painted=False)
            diff = np.abs(np.asarray(stitched, dtype=np.float32) - np.asarray(scene, dtype=np.float32))
            self.assertLess(float(diff.mean()), 0.5)

    def test_cli_end_to_end_v2_flow(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            work = Path(td)
            (work / "raw").mkdir()
            (work / "depth").mkdir()

            tile_size, overlap, stride = 256, 64, 192
            tiles = []
            for r in range(2):
                for c in range(2):
                    im = (
                        Image.new("RGB", (tile_size, tile_size), (111, 168, 184))
                        if (r == 1 and c == 1)
                        else _make_synthetic_tile((238, 226, 204), size=tile_size)
                    )
                    rel = f"raw/r{r:03d}_c{c:03d}.png"
                    d_rel = f"depth/r{r:03d}_c{c:03d}.png"
                    im.save(work / rel)
                    _make_synthetic_depth(tile_size).save(work / d_rel)
                    kind, detail, content = classify_tile(im)
                    tiles.append(
                        {"row": r, "col": c, "x_px": c * stride, "y_px": r * stride,
                         "width": tile_size, "height": tile_size, "raw_file": rel, "depth_file": d_rel,
                         "kind": kind, "detail_score": detail, "content_ratio": content,
                         "cam_u": float(c), "cam_v": float(-r)}
                    )

            manifest = {
                "city": "middelburg", "tile_size": tile_size, "overlap": overlap, "stride": stride,
                "rows": 2, "cols": 2, "canvas_width": stride + tile_size, "canvas_height": stride + tile_size,
                "recommended_pilots": [[0, 0]], "tiles": tiles,
            }
            (work / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

            # 1) Paint with QC + mock
            cli_main(["paint", "--work", str(work), "--pilot", "1", "--api", "mock", "--delay", "0"])
            cli_main(["paint", "--work", str(work), "--api", "mock", "--delay", "0", "--max-usd", "5.0"])
            self.assertTrue((work / "painted" / "r000_c000.png").exists())
            self.assertFalse((work / "painted" / "r001_c001.png").exists())

            # 2) Batch export + simulated batch import round-trip
            batch_in = work / "batch_in.jsonl"
            cli_main(["batch-export", "--work", str(work), "--out", str(batch_in), "--max-tiles", "2"])
            self.assertEqual(len(batch_in.read_text(encoding="utf-8").splitlines()), 2)

            buf = io.BytesIO()
            Image.open(work / "painted" / "r000_c000.png").save(buf, format="PNG")
            batch_out = work / "batch_out.jsonl"
            batch_out.write_text(
                json.dumps({
                    "key": "r000_c000",
                    "response": {"candidates": [{"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": base64.b64encode(buf.getvalue()).decode("ascii")}}]}}]},
                }) + "\n",
                encoding="utf-8",
            )
            cli_main(["batch-import", "--work", str(work), "--responses", str(batch_out)])

            # 3) Export ostris/ai-toolkit LoRA dataset
            ds_dir = work / "lora_ds"
            cli_main(["export-dataset", "--work", str(work), "--out", str(ds_dir), "--resolution", "256"])
            self.assertTrue((ds_dir / "ai_toolkit_config.yaml").exists())
            self.assertTrue((ds_dir / "control" / "r000_c000.png").exists())
            self.assertTrue((ds_dir / "target" / "r000_c000.txt").exists())

            # 4) Stitch WebP + depth pyramids + painted.html v2
            site_dir = work / "site"
            cli_main(["stitch", "--work", str(work), "--site-dir", str(site_dir), "--tile-px", "256"])
            self.assertTrue((site_dir / "painted.html").exists())
            self.assertTrue((site_dir / "tiles_painted" / "0" / "0" / "0.webp").exists())
            self.assertTrue((site_dir / "tiles_depth" / "0" / "0" / "0.png").exists())
            html = (site_dir / "painted.html").read_text(encoding="utf-8")
            self.assertIn("mood-night", html)
            self.assertIn("restoreHash", html)


if __name__ == "__main__":
    unittest.main()
