"""3D LUT construction on a regular RGB grid.

Indexing contract
-----------------
``LUT3D.data`` has shape ``(N, N, N, 3)`` and is indexed ``data[r, g, b]``:
the output RGB for the input node ``(r/(N-1), g/(N-1), b/(N-1))``.

``.cube`` file ordering (Adobe Cube LUT Specification 1.0) puts **red as the
fastest changing component**: flat index ``k = r_index + N * g_index + N^2 * b_index``.
``LUT3D.flat_cube_order()`` and :func:`sample_grid` both use that order.
"""

from __future__ import annotations

import numbers
from dataclasses import dataclass
from typing import Callable

import numpy as np

from ai_colorist.utils.config import DEFAULT_LUT_TITLE, LUT_SIZES
from ai_colorist.utils.errors import LUTGenerationError

MIN_LUT_SIZE = 2
MAX_LUT_SIZE = 256
SUPPORTED_LUT_SIZES: tuple[int, ...] = LUT_SIZES

#: Callable mapping ``(M, 3)`` RGB floats in ``[0, 1]`` to ``(M, 3)`` RGB floats in ``[0, 1]``.
TransformFn = Callable[[np.ndarray], np.ndarray]


@dataclass(frozen=True)
class LUT3D:
    """A 3D colour lookup table."""

    size: int
    data: np.ndarray  # (size, size, size, 3) float64, indexed [r, g, b], values in [0, 1]
    title: str = DEFAULT_LUT_TITLE

    @property
    def entries(self) -> int:
        """Number of nodes (``size ** 3``)."""
        return int(self.size) ** 3

    def flat_cube_order(self) -> np.ndarray:
        """Return a ``(size**3, 3)`` float64 array in ``.cube`` file order (R fastest)."""
        data = np.asarray(self.data)
        # data is [r, g, b, c]; transposing to [b, g, r, c] and flattening makes
        # the r index vary fastest (k = r + N*g + N^2*b).
        flattened = data.transpose(2, 1, 0, 3).reshape(-1, 3)
        return np.ascontiguousarray(flattened, dtype=np.float64)


def _coerce_size(size: object, *, error_type: type[Exception]) -> int:
    """Validate a LUT size, raising ``error_type`` with an actionable message."""
    if isinstance(size, (bool, np.bool_)) or not isinstance(size, numbers.Integral):
        raise error_type(
            f"LUT size must be an integer between {MIN_LUT_SIZE} and {MAX_LUT_SIZE}; "
            f"got {size!r} ({type(size).__name__})."
        )
    value = int(size)
    if value < MIN_LUT_SIZE or value > MAX_LUT_SIZE:
        raise error_type(
            f"LUT size {value} is outside the supported range "
            f"{MIN_LUT_SIZE}..{MAX_LUT_SIZE}."
        )
    return value


def grid_axes(size: int) -> np.ndarray:
    """Return ``linspace(0.0, 1.0, size)`` as float64."""
    return np.linspace(0.0, 1.0, size, dtype=np.float64)


def sample_grid(size: int) -> np.ndarray:
    """Return the ``(size**3, 3)`` input nodes in ``.cube`` order (R fastest), values in ``[0, 1]``."""
    validated_size = _coerce_size(size, error_type=ValueError)
    axis = grid_axes(validated_size)
    plane = validated_size * validated_size
    total = validated_size * plane

    # Within one blue plane, flat index j = r + N*g: r varies fastest, then g.
    red_values = np.tile(axis, validated_size)
    green_values = np.repeat(axis, validated_size)

    grid = np.empty((total, 3), dtype=np.float64)
    for blue_index in range(validated_size):
        section = grid[blue_index * plane : (blue_index + 1) * plane]
        section[:, 0] = red_values
        section[:, 1] = green_values
        section[:, 2] = axis[blue_index]
    return grid


def generate_lut(transform: TransformFn, size: int, title: str = DEFAULT_LUT_TITLE) -> LUT3D:
    """Evaluate ``transform`` on every node of the ``size`` grid and return a :class:`LUT3D`.

    * ``size`` must be an integer in ``[MIN_LUT_SIZE, MAX_LUT_SIZE]``.
    * The transform receives the ``(size**3, 3)`` nodes in ``.cube`` order.
    * Output must be shape ``(size**3, 3)`` and finite; values are clipped to
      ``[0, 1]``.
    * Raises :class:`LUTGenerationError` for an invalid size, malformed
      transform output or non-finite values.
    """
    validated_size = _coerce_size(size, error_type=LUTGenerationError)
    if not callable(transform):
        raise LUTGenerationError("LUT transform must be callable.")

    grid = sample_grid(validated_size)
    expected_entries = validated_size**3

    try:
        raw_output = transform(grid)
    except Exception as exc:
        raise LUTGenerationError(
            f"LUT transform failed while evaluating the {validated_size}^3 grid: {exc}",
            details=f"{type(exc).__name__}: {exc}",
        ) from exc

    try:
        raw_array = np.asarray(raw_output)
    except Exception as exc:
        raise LUTGenerationError(
            "LUT transform output could not be converted to an array."
        ) from exc
    if raw_array.dtype.kind == "c":
        raise LUTGenerationError(
            "LUT transform output must contain real RGB values, not complex numbers."
        )
    try:
        output = np.asarray(raw_array, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise LUTGenerationError(
            "LUT transform output must be a real numeric array of shape "
            f"({expected_entries}, 3)."
        ) from exc

    expected_shape = (expected_entries, 3)
    if output.shape != expected_shape:
        raise LUTGenerationError(
            f"LUT transform returned shape {output.shape}; expected {expected_shape} "
            f"for LUT size {validated_size}."
        )
    if not np.all(np.isfinite(output)):
        raise LUTGenerationError(
            "LUT transform returned non-finite values (NaN or infinity); "
            "the transform must produce finite RGB values."
        )

    output = np.clip(output, 0.0, 1.0)
    # Output rows are in .cube order [b, g, r, c]; transpose to data[r, g, b, c].
    data = output.reshape(validated_size, validated_size, validated_size, 3).transpose(2, 1, 0, 3)
    data = np.ascontiguousarray(data, dtype=np.float64)
    return LUT3D(size=validated_size, data=data, title=title)


def identity_lut(size: int, title: str = "Identity") -> LUT3D:
    """Return the identity LUT: every node maps to itself."""
    return generate_lut(lambda rgb: rgb, size, title)
