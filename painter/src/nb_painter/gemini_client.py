"""Gemini Nano Banana 3 image-repainting client with Batch JSONL helpers and mock mode."""

from __future__ import annotations

import base64
import io
import json
import os
import random
import time
from pathlib import Path
from typing import Any, Literal

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

ApiMode = Literal["auto", "interactions", "generate_content", "mock"]


def load_api_key(env_file: Path | None = None) -> str | None:
    """Resolve GEMINI_API_KEY from environment or an optional .env file (never logged)."""
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if key:
        return key.strip()
    if env_file and env_file.exists():
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k = k.strip().removeprefix("export ").strip()
            if k in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
                val = v.strip().strip('"').strip("'")
                if val:
                    return val
    return None


def _image_to_png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()


def _size_bucket(px: int) -> str:
    if px <= 1024:
        return "1K"
    if px <= 2048:
        return "2K"
    return "4K"


def build_batch_request_entry(
    *,
    key: str,
    input_image: Image.Image,
    prompt: str,
    reference_images: list[tuple[str, Image.Image]] | None = None,
    target_size: tuple[int, int] | None = None,
    aspect_ratio: str = "1:1",
) -> dict[str, Any]:
    """Build one JSONL line for the Gemini Batch API (50% cost for teacher tile generation)."""
    w, h = target_size or input_image.size
    parts: list[dict[str, Any]] = [{"text": prompt}]
    for label, ref_img in reference_images or []:
        parts.append({"text": label})
        parts.append(
            {
                "inlineData": {
                    "mimeType": "image/png",
                    "data": base64.b64encode(_image_to_png_bytes(ref_img)).decode("ascii"),
                }
            }
        )
    parts.append({"text": "INPUT TILE TO REPAINT:"})
    parts.append(
        {
            "inlineData": {
                "mimeType": "image/png",
                "data": base64.b64encode(_image_to_png_bytes(input_image)).decode("ascii"),
            }
        }
    )

    return {
        "key": key,
        "request": {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseModalities": ["IMAGE"],
                "imageConfig": {
                    "aspectRatio": aspect_ratio,
                    "imageSize": _size_bucket(max(w, h)),
                },
            },
        },
    }


def extract_image_from_batch_response(entry: dict[str, Any]) -> Image.Image | None:
    """Extract the returned PNG/JPEG image from a single Gemini Batch JSONL response entry."""
    resp = entry.get("response") or {}
    for cand in resp.get("candidates") or []:
        parts = (cand.get("content") or {}).get("parts") or []
        for part in parts:
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                raw = base64.b64decode(inline["data"])
                return Image.open(io.BytesIO(raw)).convert("RGB")
    return None


def _mock_paint(base_image: Image.Image) -> Image.Image:
    """Fast deterministic painterly filter for zero-cost end-to-end pipeline testing."""
    rgb = base_image.convert("RGB")
    smooth = rgb.filter(ImageFilter.MedianFilter(size=3))
    smooth = ImageEnhance.Color(smooth).enhance(1.18)
    smooth = ImageEnhance.Contrast(smooth).enhance(1.06)

    arr = np.asarray(smooth, dtype=np.float32)
    arr[..., 0] = np.clip(arr[..., 0] * 1.03 + 2.0, 0, 255)
    arr[..., 1] = np.clip(arr[..., 1] * 1.01, 0, 255)
    arr[..., 2] = np.clip(arr[..., 2] * 0.96, 0, 255)

    gray = 0.299 * arr[..., 0] + 0.587 * arr[..., 1] + 0.114 * arr[..., 2]
    gx = np.abs(np.pad(np.diff(gray, axis=1), ((0, 0), (0, 1))))
    gy = np.abs(np.pad(np.diff(gray, axis=0), ((0, 1), (0, 0))))
    edge = np.clip((gx + gy - 14.0) / 48.0, 0.0, 1.0) * 0.35
    ink = np.array([72.0, 52.0, 38.0], dtype=np.float32)
    out = arr * (1.0 - edge[..., None]) + ink * edge[..., None]
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), mode="RGB")


class NanoBananaClient:
    """Wrapper over google-genai for isometric tile repainting."""

    def __init__(
        self,
        *,
        model: str = "gemini-nano-banana-3",
        api_mode: ApiMode = "auto",
        api_key: str | None = None,
        env_file: Path | None = None,
        max_retries: int = 5,
        base_backoff_s: float = 2.5,
    ) -> None:
        self.model = model
        self.api_mode: ApiMode = api_mode
        self.max_retries = max_retries
        self.base_backoff_s = base_backoff_s
        self._client = None

        if api_mode != "mock":
            resolved = api_key or load_api_key(env_file)
            if not resolved:
                raise RuntimeError(
                    "GEMINI_API_KEY not found. Set GEMINI_API_KEY in your environment, "
                    "pass --env-file /path/to/.env, or use --api mock for offline testing."
                )
            from google import genai

            self._client = genai.Client(api_key=resolved)

    def repaint(
        self,
        *,
        input_image: Image.Image,
        prompt: str,
        reference_images: list[tuple[str, Image.Image]] | None = None,
        target_size: tuple[int, int] | None = None,
        aspect_ratio: str = "1:1",
    ) -> Image.Image:
        """Repaint an input image with optional labeled reference images."""
        w, h = target_size or input_image.size
        if self.api_mode == "mock":
            out = _mock_paint(input_image)
            return out if out.size == (w, h) else out.resize((w, h), Image.Resampling.LANCZOS)

        image_size = _size_bucket(max(w, h))
        refs = reference_images or []

        # Default to generate_content in 'auto' mode (Interactions API v1 rejects image/png response_format);
        # use 'interactions' only when explicitly requested.
        use_interactions = self.api_mode == "interactions"

        last_err: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                if use_interactions:
                    img = self._call_interactions(
                        input_image=input_image,
                        prompt=prompt,
                        reference_images=refs,
                        image_size=image_size,
                        aspect_ratio=aspect_ratio,
                    )
                else:
                    img = self._call_generate_content(
                        input_image=input_image,
                        prompt=prompt,
                        reference_images=refs,
                        image_size=image_size,
                        aspect_ratio=aspect_ratio,
                    )

                img = img.convert("RGB")
                if img.size != (w, h):
                    img = img.resize((w, h), Image.Resampling.LANCZOS)
                return img
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                if attempt + 1 >= self.max_retries:
                    break
                delay = self.base_backoff_s * (2**attempt) + random.uniform(0.2, 1.0)
                print(
                    f"  [retry {attempt + 1}/{self.max_retries - 1}] "
                    f"{exc.__class__.__name__}: {str(exc)[:180]} (sleeping {delay:.1f}s)"
                )
                time.sleep(delay)

        raise RuntimeError(f"Gemini repaint failed after {self.max_retries} attempts: {last_err}") from last_err

    def _call_interactions(
        self,
        *,
        input_image: Image.Image,
        prompt: str,
        reference_images: list[tuple[str, Image.Image]],
        image_size: str,
        aspect_ratio: str,
    ) -> Image.Image:
        items: list[dict[str, str]] = [{"type": "text", "text": prompt}]
        for label, ref_img in reference_images:
            items.append({"type": "text", "text": label})
            items.append(
                {
                    "type": "image",
                    "mime_type": "image/png",
                    "data": base64.b64encode(_image_to_png_bytes(ref_img)).decode("ascii"),
                }
            )
        items.append({"type": "text", "text": "INPUT TILE TO REPAINT:"})
        items.append(
            {
                "type": "image",
                "mime_type": "image/png",
                "data": base64.b64encode(_image_to_png_bytes(input_image)).decode("ascii"),
            }
        )

        resp = self._client.interactions.create(
            model=self.model,
            input=items,
            response_format={
                "type": "image",
                "mime_type": "image/png",
                "aspect_ratio": aspect_ratio,
                "image_size": image_size,
            },
        )

        out_img = getattr(resp, "output_image", None)
        if out_img is None and hasattr(resp, "interaction"):
            out_img = getattr(resp.interaction, "output_image", None)
        if out_img is not None and getattr(out_img, "data", None):
            raw = out_img.data
            img_bytes = base64.b64decode(raw) if isinstance(raw, str) else bytes(raw)
            return Image.open(io.BytesIO(img_bytes))

        outputs = getattr(resp, "outputs", None) or []
        for item in outputs:
            data = getattr(item, "data", None)
            if data:
                img_bytes = base64.b64decode(data) if isinstance(data, str) else bytes(data)
                return Image.open(io.BytesIO(img_bytes))

        raise RuntimeError("Interactions API response contained no output image")

    def _call_generate_content(
        self,
        *,
        input_image: Image.Image,
        prompt: str,
        reference_images: list[tuple[str, Image.Image]],
        image_size: str,
        aspect_ratio: str,
    ) -> Image.Image:
        from google.genai import types

        contents: list[object] = [prompt]
        for label, ref_img in reference_images:
            contents.append(label)
            contents.append(ref_img.convert("RGB"))
        contents.append("INPUT TILE TO REPAINT:")
        contents.append(input_image.convert("RGB"))

        cfg = types.GenerateContentConfig(
            response_modalities=["IMAGE"],
            image_config=types.ImageConfig(
                aspect_ratio=aspect_ratio,
                image_size=image_size,
            ),
        )
        resp = self._client.models.generate_content(
            model=self.model,
            contents=contents,
            config=cfg,
        )

        for cand in getattr(resp, "candidates", None) or []:
            content = getattr(cand, "content", None)
            for part in getattr(content, "parts", None) or []:
                inline = getattr(part, "inline_data", None)
                if inline and getattr(inline, "data", None):
                    data = inline.data
                    img_bytes = base64.b64decode(data) if isinstance(data, str) else bytes(data)
                    return Image.open(io.BytesIO(img_bytes))

        raise RuntimeError("generate_content response contained no inline image data")


def write_batch_jsonl(entries: list[dict[str, Any]], dst: Path) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with dst.open("w", encoding="utf-8") as fh:
        for entry in entries:
            fh.write(json.dumps(entry) + "\n")
    return dst
