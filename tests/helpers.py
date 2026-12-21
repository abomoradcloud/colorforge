"""Shared synthetic test assets and small helpers (no third-party test plugins)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image


def make_image(width: int = 160, height: int = 120, *, mode: str = "warm", seed: int = 0) -> np.ndarray:
    """Return a deterministic uint8 RGB test image with a recognisable look."""
    x = np.linspace(0.0, 1.0, width, dtype=np.float64)[None, :]
    y = np.linspace(0.0, 1.0, height, dtype=np.float64)[:, None]
    xx = np.broadcast_to(x, (height, width))
    yy = np.broadcast_to(y, (height, width))

    if mode == "warm":
        r = 0.72 + 0.26 * xx
        g = 0.28 + 0.42 * (1.0 - yy)
        b = 0.06 + 0.22 * (1.0 - xx) * (1.0 - yy)
    elif mode == "cool":
        r = 0.08 + 0.22 * xx
        g = 0.36 + 0.30 * (1.0 - yy)
        b = 0.62 + 0.34 * xx
    elif mode == "colorful":
        r = 0.08 + 0.84 * xx
        g = 0.10 + 0.78 * yy
        b = 0.10 + 0.75 * (1.0 - 0.5 * (xx + yy))
    elif mode == "bright":
        r = 0.70 + 0.28 * xx
        g = 0.64 + 0.30 * yy
        b = 0.52 + 0.24 * (1.0 - xx)
    elif mode == "dark":
        r = 0.04 + 0.20 * xx
        g = 0.03 + 0.17 * yy
        b = 0.02 + 0.15 * (1.0 - xx)
    elif mode == "gray":
        value = 0.08 + 0.84 * xx
        r = g = b = value
    elif mode == "flat":
        return np.full((height, width, 3), 128, dtype=np.uint8)
    elif mode == "low_contrast":
        value = 0.42 + 0.16 * xx
        r = value
        g = value + 0.01
        b = value - 0.01
    elif mode == "solid_gray":
        return np.full((height, width, 3), (90, 90, 90), dtype=np.uint8)
    elif mode == "solid_color":
        return np.full((height, width, 3), (200, 60, 40), dtype=np.uint8)
    elif mode == "noise":
        rng = np.random.default_rng(seed)
        return rng.integers(0, 256, size=(height, width, 3), dtype=np.uint8)
    else:
        raise ValueError(f"Unknown synthetic image mode {mode!r}")

    rgb = np.stack((r, g, b), axis=-1)
    return np.clip(np.rint(rgb * 255.0), 0, 255).astype(np.uint8)


def save_rgb(path: Path, rgb: np.ndarray) -> Path:
    """Save an RGB uint8 array as PNG and return the path."""
    path = Path(path)
    Image.fromarray(np.asarray(rgb, dtype=np.uint8), mode="RGB").save(path, format="PNG")
    return path


def delta_histogram(bins: int = 32, index: int = 0) -> tuple[float, ...]:
    """A normalised histogram with all mass in one bin."""
    values = [0.0] * bins
    values[index] = 1.0
    return tuple(values)
