"""Shared image helpers (NumPy + Pillow)."""

from __future__ import annotations

import numpy as np
from PIL import Image


def resize_rgb_max(rgb: np.ndarray, max_dim: int) -> np.ndarray:
    """Downscale a ``uint8`` RGB array so its longest side is at most ``max_dim``.

    Images that already fit are returned unchanged (no copy).  Callers must not
    mutate the returned array in place.  The aspect ratio is preserved and
    Pillow's Lanczos filter is used for high quality downscaling.
    """
    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise ValueError(f"Expected an HxWx3 RGB array, got shape {rgb.shape!r}")
    if rgb.dtype != np.uint8:
        raise ValueError(f"Expected uint8 RGB data, got dtype {rgb.dtype}")
    if max_dim < 1:
        raise ValueError("max_dim must be >= 1")

    height, width = rgb.shape[:2]
    longest = max(height, width)
    if longest <= max_dim:
        return rgb

    scale = max_dim / float(longest)
    new_width = max(1, int(round(width * scale)))
    new_height = max(1, int(round(height * scale)))
    image = Image.fromarray(rgb, mode="RGB")
    resized = image.resize((new_width, new_height), Image.Resampling.LANCZOS)
    return np.ascontiguousarray(np.asarray(resized, dtype=np.uint8))
