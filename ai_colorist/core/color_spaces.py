"""Colour-space conversions used by the grading pipeline.

Working space
-------------
* Input / output pixels are **8-bit sRGB-encoded RGB** (sRGB IEC 61966-2-1,
  display-referred, D65 white).  Rec.709 display-referred footage shares the
  same primaries and transfer curve to within a small tolerance, so it is
  treated as sRGB throughout v1.0.
* Statistical analysis and the colour transfer itself run in **CIELAB (D65,
  2 degree observer)** on **linear-light** RGB values.

All functions are vectorised over any leading dimensions whose last axis has
length 3, e.g. ``(3,)``, ``(N, 3)`` or ``(H, W, 3)``.  Float math is done in
``float64``.  Importing this module must not fail if a caller has not validated
shapes; functions raise ``ValueError`` for malformed arrays.
"""

from __future__ import annotations

import numpy as np

# --- Constants (CONTRACT: values are fixed and covered by tests) ------------
D65_WHITE: tuple[float, float, float] = (0.95047, 1.0, 1.08883)

# Linear sRGB (D65) -> CIE XYZ, IEC 61966-2-1 / Bruce Lindbloom matrix.
SRGB_TO_XYZ_D65: np.ndarray = np.array(
    [
        [0.4124564, 0.3575761, 0.1804375],
        [0.2126729, 0.7151522, 0.0721750],
        [0.0193339, 0.1191920, 0.9503041],
    ],
    dtype=np.float64,
)
XYZ_TO_SRGB_D65: np.ndarray = np.array(
    [
        [3.2404542, -1.5371385, -0.4985314],
        [-0.9692660, 1.8760108, 0.0415560],
        [0.0556434, -0.2040259, 1.0572252],
    ],
    dtype=np.float64,
)
LAB_EPSILON: float = 216.0 / 24389.0  # (6/29)^3
LAB_KAPPA: float = 24389.0 / 27.0  # (29/3)^3

# --- Private implementation constants ---------------------------------------
_SRGB_DECODE_THRESHOLD: float = 0.04045
_SRGB_ENCODE_THRESHOLD: float = 0.0031308
_SRGB_LINEAR_SLOPE: float = 12.92
_SRGB_DECODE_OFFSET: float = 0.055
_SRGB_DECODE_DIVISOR: float = 1.055
_SRGB_DECODE_EXPONENT: float = 2.4
_SRGB_ENCODE_SCALE: float = 1.055
_SRGB_ENCODE_OFFSET: float = 0.055
_SRGB_ENCODE_EXPONENT: float = 1.0 / 2.4
_LAB_DELTA: float = 6.0 / 29.0  # linear/cubic branch threshold for f^-1
_LAB_WHITE: np.ndarray = np.asarray(D65_WHITE, dtype=np.float64)
_GAMUT_SEARCH_ITERATIONS: int = 24
# The fixed sRGB <-> XYZ matrices are rounded inverses of each other (residual
# up to ~1.9e-7 in linear RGB), so an in-gamut sRGB colour can land a hair
# outside [0, 1] after an sRGB -> Lab -> linear round-trip.  Treat such
# round-off as in gamut and simply clip it after encoding; without this,
# perfectly representable colours near the gamut surface would be needlessly
# desaturated by the binary search.
_GAMUT_TOLERANCE: float = 1e-6


# --- Shape / dtype validation helpers ---------------------------------------
def _as_float_rgb(value: object, name: str) -> np.ndarray:
    """Return ``value`` as a float64 array whose last axis has length 3."""
    try:
        arr = np.asarray(value, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"{name} must be a numeric array with shape (..., 3)"
        ) from exc
    if arr.ndim == 0 or arr.shape[-1] != 3:
        raise ValueError(f"{name} must have shape (..., 3); got {arr.shape}")
    return arr


def _as_uint8_rgb(value: object, name: str) -> np.ndarray:
    """Validate an 8-bit RGB array (``uint8``), safely casting other numeric dtypes.

    ``uint8`` arrays are returned as-is.  Integer or float arrays whose values
    are all whole numbers in ``[0, 255]`` are cast to ``uint8``; anything else
    raises ``ValueError``.
    """
    try:
        arr = np.asarray(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be an array of 8-bit RGB values") from exc
    if arr.ndim == 0 or arr.shape[-1] != 3:
        raise ValueError(f"{name} must have shape (..., 3); got {arr.shape}")
    if arr.dtype == np.uint8:
        return arr
    if not (
        np.issubdtype(arr.dtype, np.integer)
        or np.issubdtype(arr.dtype, np.floating)
    ):
        raise ValueError(
            f"{name} must be a uint8 RGB array; got dtype {arr.dtype}"
        )
    as_float = arr.astype(np.float64)
    if as_float.size:
        if not np.all(np.isfinite(as_float)):
            raise ValueError(f"{name} contains non-finite values")
        if (
            np.any(as_float < 0.0)
            or np.any(as_float > 255.0)
            or np.any(as_float != np.floor(as_float))
        ):
            raise ValueError(
                f"{name} values must be whole numbers in [0, 255]; got dtype {arr.dtype}"
            )
    return as_float.astype(np.uint8)


# --- sRGB transfer function --------------------------------------------------
def srgb_to_linear(rgb: np.ndarray) -> np.ndarray:
    """Decode sRGB-encoded values in ``[0, 1]`` to linear-light RGB in ``[0, 1]``.

    Inputs are clipped to ``[0, 1]`` first.  Exact IEC 61966-2-1 piecewise
    curve (threshold 0.04045, exponent 2.4).
    """
    arr = _as_float_rgb(rgb, "rgb")
    encoded = np.clip(arr, 0.0, 1.0)
    return np.where(
        encoded <= _SRGB_DECODE_THRESHOLD,
        encoded / _SRGB_LINEAR_SLOPE,
        np.power(
            (encoded + _SRGB_DECODE_OFFSET) / _SRGB_DECODE_DIVISOR,
            _SRGB_DECODE_EXPONENT,
        ),
    )


def linear_to_srgb(linear: np.ndarray) -> np.ndarray:
    """Encode linear-light RGB in ``[0, 1]`` to sRGB-encoded values in ``[0, 1]``.

    Inputs are clipped to ``[0, 1]`` first.  Exact inverse of
    :func:`srgb_to_linear` (threshold 0.0031308, exponent 1/2.4).
    """
    arr = _as_float_rgb(linear, "linear")
    value = np.clip(arr, 0.0, 1.0)
    return np.where(
        value <= _SRGB_ENCODE_THRESHOLD,
        value * _SRGB_LINEAR_SLOPE,
        _SRGB_ENCODE_SCALE * np.power(value, _SRGB_ENCODE_EXPONENT)
        - _SRGB_ENCODE_OFFSET,
    )


# --- CIE XYZ / CIELAB (D65) --------------------------------------------------
def linear_to_lab(linear_rgb: np.ndarray) -> np.ndarray:
    """Convert linear-light sRGB (any real values, no clipping) to CIELAB (D65).

    L* in ``[0, 100]`` for in-gamut colours, a*/b* roughly ``[-128, 127]``.
    """
    arr = _as_float_rgb(linear_rgb, "linear_rgb")
    xyz = arr @ SRGB_TO_XYZ_D65.T
    scaled = xyz / _LAB_WHITE
    f = np.where(
        scaled > LAB_EPSILON,
        np.cbrt(scaled),
        (LAB_KAPPA * scaled + 16.0) / 116.0,
    )
    fx = f[..., 0]
    fy = f[..., 1]
    fz = f[..., 2]
    return np.stack(
        (116.0 * fy - 16.0, 500.0 * (fx - fy), 200.0 * (fy - fz)),
        axis=-1,
    )


def lab_to_linear(lab: np.ndarray) -> np.ndarray:
    """Convert CIELAB (D65) to **raw** linear-light sRGB (no clipping).

    Out-of-gamut Lab colours return linear values outside ``[0, 1]`` (possibly
    negative).  Used by the gamut mapper.
    """
    arr = _as_float_rgb(lab, "lab")
    lightness = arr[..., 0]
    a_star = arr[..., 1]
    b_star = arr[..., 2]

    fy = (lightness + 16.0) / 116.0
    fx = fy + a_star / 500.0
    fz = fy - b_star / 200.0

    def _inverse_f(t: np.ndarray) -> np.ndarray:
        return np.where(
            t > _LAB_DELTA,
            t * t * t,
            (116.0 * t - 16.0) / LAB_KAPPA,
        )

    xyz = np.stack(
        (
            _inverse_f(fx) * _LAB_WHITE[0],
            _inverse_f(fy) * _LAB_WHITE[1],
            _inverse_f(fz) * _LAB_WHITE[2],
        ),
        axis=-1,
    )
    return xyz @ XYZ_TO_SRGB_D65.T


def srgb_to_lab(rgb: np.ndarray) -> np.ndarray:
    """sRGB-encoded ``[0, 1]`` RGB -> CIELAB (D65)."""
    return linear_to_lab(srgb_to_linear(rgb))


def lab_to_srgb(lab: np.ndarray) -> np.ndarray:
    """CIELAB (D65) -> sRGB-encoded ``[0, 1]`` with a plain hard clip.

    No gamut mapping is performed here (out-of-gamut colours are simply
    clipped per channel after encoding).  Prefer :func:`map_lab_to_srgb` when
    visual quality matters.
    """
    return linear_to_srgb(lab_to_linear(lab))


def map_lab_to_srgb(lab: np.ndarray, *, gamut_map: bool = True) -> np.ndarray:
    """CIELAB -> sRGB-encoded ``[0, 1]`` with optional chroma-preserving gamut mapping.

    ``gamut_map=True``: for out-of-gamut colours, keep L* and hue angle and
    reduce chroma (binary search towards the neutral axis) until the colour is
    representable in sRGB, then encode.  L* outside ``[0, 100]`` is clamped.
    ``gamut_map=False``: same as :func:`lab_to_srgb`.
    """
    arr = _as_float_rgb(lab, "lab")
    shape = arr.shape
    flat = arr.reshape(-1, 3)
    lightness = np.clip(flat[:, 0], 0.0, 100.0)
    a_star = flat[:, 1]
    b_star = flat[:, 2]

    clamped = np.stack((lightness, a_star, b_star), axis=-1)
    raw_linear = lab_to_linear(clamped)
    if not gamut_map:
        return linear_to_srgb(raw_linear).reshape(shape)

    count = flat.shape[0]
    if count == 0:
        return np.empty(shape, dtype=np.float64)

    finite = np.isfinite(raw_linear).all(axis=1)
    in_gamut = finite & np.all(
        (raw_linear >= -_GAMUT_TOLERANCE) & (raw_linear <= 1.0 + _GAMUT_TOLERANCE),
        axis=1,
    )

    result = np.empty((count, 3), dtype=np.float64)
    if np.any(in_gamut):
        result[in_gamut] = linear_to_srgb(raw_linear[in_gamut])

    # Non-finite Lab values have no meaningful gamut-mapped colour; encode the
    # raw result so NaN / infinity propagate instead of silently turning grey.
    non_finite = ~finite
    if np.any(non_finite):
        result[non_finite] = linear_to_srgb(raw_linear[non_finite])

    needs_mapping = finite & ~in_gamut
    if np.any(needs_mapping):
        out_l = lightness[needs_mapping]
        out_a = a_star[needs_mapping]
        out_b = b_star[needs_mapping]
        low = np.zeros(out_l.shape, dtype=np.float64)
        high = np.ones(out_l.shape, dtype=np.float64)
        for _ in range(_GAMUT_SEARCH_ITERATIONS):
            mid = 0.5 * (low + high)
            trial = lab_to_linear(
                np.stack((out_l, out_a * mid, out_b * mid), axis=-1)
            )
            inside = np.all((trial >= 0.0) & (trial <= 1.0), axis=1)
            low = np.where(inside, mid, low)
            high = np.where(inside, high, mid)
        reduced = lab_to_linear(
            np.stack((out_l, out_a * low, out_b * low), axis=-1)
        )
        result[needs_mapping] = linear_to_srgb(reduced)

    return result.reshape(shape)


# --- 8-bit convenience helpers ----------------------------------------------
def rgb8_to_lab(rgb8: np.ndarray) -> np.ndarray:
    """8-bit sRGB ``uint8`` array -> CIELAB (D65) ``float64``."""
    arr = _as_uint8_rgb(rgb8, "rgb8")
    return srgb_to_lab(arr.astype(np.float64) / 255.0)


def lab_to_rgb8(lab: np.ndarray, *, gamut_map: bool = True) -> np.ndarray:
    """CIELAB (D65) -> 8-bit sRGB ``uint8`` (rounded, clipped)."""
    encoded = map_lab_to_srgb(lab, gamut_map=gamut_map)
    return np.clip(np.rint(encoded * 255.0), 0.0, 255.0).astype(np.uint8)


# --- Derived quantities ------------------------------------------------------
def chroma(lab: np.ndarray) -> np.ndarray:
    """Chroma C*ab = hypot(a*, b*)."""
    arr = _as_float_rgb(lab, "lab")
    return np.hypot(arr[..., 1], arr[..., 2])


def hue_angle(lab: np.ndarray) -> np.ndarray:
    """Hue angle h_ab in degrees ``[0, 360)``."""
    arr = _as_float_rgb(lab, "lab")
    degrees = np.mod(np.degrees(np.arctan2(arr[..., 2], arr[..., 1])), 360.0)
    # Tiny negative angles can round to 360.0 when reduced modulo 360; map both
    # 360.0 and -0.0 to +0.0 so the result is strictly in [0, 360).
    return np.where((degrees >= 360.0) | (degrees == 0.0), 0.0, degrees)


def delta_e_76(lab1: np.ndarray, lab2: np.ndarray) -> np.ndarray:
    """Euclidean CIE76 colour difference between two Lab arrays."""
    first = _as_float_rgb(lab1, "lab1")
    second = _as_float_rgb(lab2, "lab2")
    difference = first - second
    return np.sqrt(np.sum(difference * difference, axis=-1))
