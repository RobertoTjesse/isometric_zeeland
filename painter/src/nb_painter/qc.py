"""Automated zero-hand-labelling quality checks for AI-painted isometric tiles.

Inspired by Tiny London, Isometric Toronto, and Basel/Zürich isomap pipelines:
- Sub-pixel registration check via FFT phase correlation (rejects >max_shift_px drift)
- Structural edge alignment against the raw 3D render and optional 16-bit depth map
- Open-water hallucination detector (catches invented buildings/islands/boats on sea)
- Color / exposure drift check
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter


@dataclass(frozen=True)
class QCThresholds:
    max_shift_px: float = 1.5
    min_edge_corr: float = 0.28
    max_water_edge_ratio: float = 3.5
    max_luma_drift: float = 42.0


@dataclass
class QCResult:
    passed: bool
    shift_x: float
    shift_y: float
    shift_px: float
    edge_corr: float
    water_edge_ratio: float
    luma_drift: float
    reasons: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _hex_to_rgb(hex_color: str) -> np.ndarray:
    h = hex_color.lstrip("#")
    return np.array([int(h[i : i + 2], 16) for i in (0, 2, 4)], dtype=np.float32)


def _gray(img: Image.Image, size: int = 512) -> np.ndarray:
    im = img.convert("RGB").resize((size, size), Image.Resampling.BILINEAR)
    arr = np.asarray(im, dtype=np.float32)
    return 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]


def _grad_mag(gray: np.ndarray) -> np.ndarray:
    gx = np.zeros_like(gray)
    gy = np.zeros_like(gray)
    gx[:, 1:-1] = (gray[:, 2:] - gray[:, :-2]) * 0.5
    gy[1:-1, :] = (gray[2:, :] - gray[:-2, :]) * 0.5
    return np.hypot(gx, gy)


def measure_shift_px(raw: Image.Image, painted: Image.Image, analysis_size: int = 512) -> tuple[float, float]:
    """Estimate (dx, dy) pixel translation of `painted` relative to `raw` via FFT phase correlation."""
    w_orig, h_orig = raw.size
    g0 = _grad_mag(_gray(raw, analysis_size))
    g1 = _grad_mag(_gray(painted, analysis_size))

    # Apply Hann window to avoid FFT edge wraparound bias
    win = np.hanning(analysis_size).astype(np.float32)
    w2d = np.outer(win, win)
    f0 = np.fft.fft2((g0 - g0.mean()) * w2d)
    f1 = np.fft.fft2((g1 - g1.mean()) * w2d)

    cross = f0 * np.conj(f1)
    denom = np.abs(cross) + 1e-8
    corr = np.real(np.fft.ifft2(cross / denom))

    peak_y, peak_x = np.unravel_index(int(np.argmax(corr)), corr.shape)
    if peak_y > analysis_size // 2:
        peak_y -= analysis_size
    if peak_x > analysis_size // 2:
        peak_x -= analysis_size

    # Scale shift back to full-tile pixels
    sx = float(-peak_x) * (w_orig / analysis_size)
    sy = float(-peak_y) * (h_orig / analysis_size)
    return round(sx, 2), round(sy, 2)


def measure_edge_correlation(
    raw: Image.Image,
    painted: Image.Image,
    depth: Image.Image | None = None,
    analysis_size: int = 512,
) -> float:
    """Normalized Pearson correlation between blurred gradient magnitudes of raw/depth vs painted."""
    g_raw = _grad_mag(_gray(raw, analysis_size))
    if depth is not None:
        d_small = np.asarray(
            depth.resize((analysis_size, analysis_size), Image.Resampling.BILINEAR),
            dtype=np.float32,
        )
        if d_small.ndim == 3:
            d_small = d_small[..., 0]
        # Normalize depth gradient and fuse with raw RGB edge map
        d_grad = _grad_mag(d_small)
        d_std = float(d_grad.std()) + 1e-6
        r_std = float(g_raw.std()) + 1e-6
        ref_edges = 0.6 * (g_raw / r_std) + 0.4 * (d_grad / d_std)
    else:
        ref_edges = g_raw

    g_paint = _grad_mag(_gray(painted, analysis_size))

    # Light Gaussian smoothing (sigma ~2 px) allows painterly ink thickness differences
    def _smooth(a: np.ndarray) -> np.ndarray:
        lo, hi = float(a.min()), float(a.max())
        if hi - lo < 1e-6:
            return np.zeros_like(a)
        norm = ((a - lo) / (hi - lo) * 255.0).astype(np.uint8)
        bl = Image.fromarray(norm, mode="L").filter(ImageFilter.GaussianBlur(radius=2.0))
        return np.asarray(bl, dtype=np.float32)

    a = _smooth(ref_edges)
    b = _smooth(g_paint)
    a -= a.mean()
    b -= b.mean()
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom < 1e-6:
        return 1.0
    return round(float(np.sum(a * b) / denom), 4)


def measure_water_hallucination(
    raw: Image.Image,
    painted: Image.Image,
    *,
    sea_hex: str = "#6fa8b8",
    analysis_size: int = 512,
) -> float:
    """Detect hallucinated objects on interior open-water regions.

    Returns painted_edge_energy / (raw_edge_energy + 2.0) over eroded sea pixels.
    """
    r_arr = np.asarray(
        raw.convert("RGB").resize((analysis_size, analysis_size), Image.Resampling.BILINEAR),
        dtype=np.float32,
    )
    sea = _hex_to_rgb(sea_hex)
    sea_mask = np.linalg.norm(r_arr - sea, axis=-1) < 34.0
    if float(np.mean(sea_mask)) < 0.04:
        return 0.0

    # Erode inward to stay away from shorelines, piers, and bridges
    mask_im = Image.fromarray((sea_mask.astype(np.uint8) * 255), mode="L")
    eroded = np.asarray(mask_im.filter(ImageFilter.MinFilter(size=9)), dtype=np.uint8) > 128
    if int(np.sum(eroded)) < 400:
        return 0.0

    raw_edges = _grad_mag(0.299 * r_arr[..., 0] + 0.587 * r_arr[..., 1] + 0.114 * r_arr[..., 2])
    paint_edges = _grad_mag(_gray(painted, analysis_size))

    raw_val = float(np.percentile(raw_edges[eroded], 95))
    paint_val = float(np.percentile(paint_edges[eroded], 95))
    return round(paint_val / (raw_val + 2.5), 3)


def check_painted_tile(
    raw: Image.Image,
    painted: Image.Image,
    *,
    depth: Image.Image | None = None,
    sea_hex: str = "#6fa8b8",
    thresholds: QCThresholds | None = None,
) -> QCResult:
    """Run all automated fidelity checks on a painted tile against its raw 3D render."""
    th = thresholds or QCThresholds()
    reasons: list[str] = []

    dx, dy = measure_shift_px(raw, painted)
    shift_px = round(float(np.hypot(dx, dy)), 2)
    if shift_px > th.max_shift_px:
        reasons.append(f"shift={shift_px:.2f}px (dx={dx}, dy={dy}) > {th.max_shift_px}px")

    edge_corr = measure_edge_correlation(raw, painted, depth=depth)
    if edge_corr < th.min_edge_corr:
        reasons.append(f"edge_corr={edge_corr:.3f} < {th.min_edge_corr}")

    water_ratio = measure_water_hallucination(raw, painted, sea_hex=sea_hex)
    if water_ratio > th.max_water_edge_ratio:
        reasons.append(f"water_hallucination={water_ratio:.2f} > {th.max_water_edge_ratio}")

    luma_drift = round(abs(float(_gray(painted, 256).mean() - _gray(raw, 256).mean())), 2)
    if luma_drift > th.max_luma_drift:
        reasons.append(f"luma_drift={luma_drift:.1f} > {th.max_luma_drift}")

    return QCResult(
        passed=len(reasons) == 0,
        shift_x=dx,
        shift_y=dy,
        shift_px=shift_px,
        edge_corr=edge_corr,
        water_edge_ratio=water_ratio,
        luma_drift=luma_drift,
        reasons=reasons,
    )


def save_rejected_contact_sheet(rejects: list[tuple[str, Path, str]], dst: Path, thumb: int = 256) -> Path | None:
    """Build a visual contact sheet of QC-rejected tiles for quick inspection."""
    if not rejects:
        return None
    cols = min(4, len(rejects))
    rows = (len(rejects) + cols - 1) // cols
    header = 34
    sheet = Image.new("RGB", (cols * thumb, rows * (thumb + header)), (239, 230, 211))
    draw = ImageDraw.Draw(sheet)

    for idx, (label, path, reason) in enumerate(rejects):
        if not path.exists():
            continue
        r, c = divmod(idx, cols)
        x, y = c * thumb, r * (thumb + header)
        im = Image.open(path).convert("RGB").resize((thumb, thumb), Image.Resampling.BILINEAR)
        sheet.paste(im, (x, y + header))
        draw.rectangle([x, y, x + thumb - 1, y + header - 1], fill=(248, 236, 224))
        draw.text((x + 6, y + 4), label[:32], fill=(150, 40, 30))
        draw.text((x + 6, y + 18), reason[:36], fill=(90, 60, 45))

    dst.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dst)
    return dst
