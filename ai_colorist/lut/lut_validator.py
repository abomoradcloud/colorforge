"""Validation, parsing and application of 3D LUTs (unit domain ``[0, 1]``).

The validator is deliberately strict: it accepts what this application writes
plus any well-formed unit-domain 3D ``.cube`` file, and rejects everything else
with an actionable :class:`LUTValidationError`.
"""

from __future__ import annotations

import math
import numbers
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ai_colorist.lut.lut_generator import LUT3D, MAX_LUT_SIZE, MIN_LUT_SIZE
from ai_colorist.utils.errors import LUTValidationError

UNIT_DOMAIN: tuple[tuple[float, float, float], tuple[float, float, float]] = (
    (0.0, 0.0, 0.0),
    (1.0, 1.0, 1.0),
)
VALUE_TOLERANCE = 1e-6
DOMAIN_TOLERANCE = 1e-9
_APPLY_CHUNK = 200_000

_KEYWORDS = frozenset({"TITLE", "LUT_3D_SIZE", "DOMAIN_MIN", "DOMAIN_MAX"})
_INTEGER_TOKEN_RE = re.compile(r"^[+-]?[0-9]+$")
_FAST_DATA_BLOCK_RE = re.compile(r"[0-9eE+\-.\s]+")


def _try_parse_data_fast(
    data_lines: list[str], expected_entries: int
) -> np.ndarray | None:
    """Bulk-parse already token-counted data lines.

    Returns a clipped ``(expected_entries, 3)`` array when every line is a plain
    decimal RGB triple in range, or ``None`` when the precise per-line parser
    must run to produce an exact error message.
    """
    block = "\n".join(data_lines)
    # Only plain decimal/scientific characters are allowed on the fast path;
    # anything else (nan, inf, underscores, hex, junk) uses the slow parser.
    if _FAST_DATA_BLOCK_RE.fullmatch(block) is None:
        return None
    try:
        values = np.array(block.split(), dtype=np.float64)
    except (TypeError, ValueError):
        return None
    if values.size != expected_entries * 3:
        return None
    if not np.all(np.isfinite(values)):
        return None
    if float(values.min()) < -VALUE_TOLERANCE or float(values.max()) > 1.0 + VALUE_TOLERANCE:
        return None
    return np.clip(values, 0.0, 1.0).reshape(expected_entries, 3)


def _parse_data_lines_slow(
    numbered_lines: list[tuple[int, str]], source: str
) -> np.ndarray:
    """Parse data lines one by one with exact, line-numbered error messages."""
    rows: list[tuple[float, float, float]] = []
    for line_number, line in numbered_lines:
        tokens = line.split()
        if len(tokens) != 3:
            raise LUTValidationError(
                f"{source}: line {line_number}: each LUT data line must contain exactly 3 "
                f"numbers; got {len(tokens)} ({line!r})."
            )
        values: list[float] = []
        for token in tokens:
            try:
                value = _parse_float_token(token)
            except ValueError:
                raise LUTValidationError(
                    f"{source}: line {line_number}: malformed number {token!r} in LUT data line."
                ) from None
            if not math.isfinite(value):
                raise LUTValidationError(
                    f"{source}: line {line_number}: non-finite value {token!r} in LUT data line."
                )
            if value < -VALUE_TOLERANCE or value > 1.0 + VALUE_TOLERANCE:
                raise LUTValidationError(
                    f"{source}: line {line_number}: LUT value {value:.9g} is outside the "
                    f"unit range [0, 1] (tolerance {VALUE_TOLERANCE:g})."
                )
            values.append(min(1.0, max(0.0, value)))
        rows.append((values[0], values[1], values[2]))
    return np.asarray(rows, dtype=np.float64).reshape(-1, 3)


@dataclass(frozen=True)
class CubeValidation:
    """Summary of a structurally valid 3D LUT."""

    size: int
    entries: int
    title: str
    domain_min: tuple[float, float, float]
    domain_max: tuple[float, float, float]
    value_min: float
    value_max: float


def _checked_size(size: object) -> int:
    """Validate a LUT size and return it as ``int``."""
    if isinstance(size, (bool, np.bool_)) or not isinstance(size, numbers.Integral):
        raise LUTValidationError(
            f"LUT size must be an integer between {MIN_LUT_SIZE} and {MAX_LUT_SIZE}; "
            f"got {size!r} ({type(size).__name__})."
        )
    value = int(size)
    if value < MIN_LUT_SIZE or value > MAX_LUT_SIZE:
        raise LUTValidationError(
            f"LUT size {value} is outside the supported range "
            f"{MIN_LUT_SIZE}..{MAX_LUT_SIZE}."
        )
    return value


def validate_lut(lut: LUT3D) -> CubeValidation:
    """Validate a :class:`LUT3D` in memory.

    Checks: size is an int in ``[2, 256]``, ``data`` has shape
    ``(size, size, size, 3)``, every value is finite and within ``[0, 1]``
    (tolerance ``VALUE_TOLERANCE``).  Raises ``LUTValidationError`` otherwise.
    """
    if not isinstance(lut, LUT3D):
        raise LUTValidationError(
            f"Expected a LUT3D object, got {type(lut).__name__}."
        )

    size = _checked_size(lut.size)
    data = lut.data
    expected_shape = (size, size, size, 3)
    if not isinstance(data, np.ndarray):
        raise LUTValidationError(
            f"LUT data must be a numpy ndarray of shape {expected_shape}; "
            f"got {type(data).__name__}."
        )
    if data.shape != expected_shape:
        raise LUTValidationError(
            f"LUT data has shape {data.shape}; expected {expected_shape} "
            f"for LUT size {size}."
        )
    if data.dtype.kind not in "iuf":
        raise LUTValidationError(
            f"LUT data must have a real numeric dtype (integer or float); got {data.dtype}."
        )

    try:
        values = np.asarray(data, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise LUTValidationError(
            f"LUT data could not be converted to float64: {exc}"
        ) from exc
    if not np.all(np.isfinite(values)):
        raise LUTValidationError(
            "LUT data contains non-finite values (NaN or infinity)."
        )

    value_min = float(values.min())
    value_max = float(values.max())
    if value_min < -VALUE_TOLERANCE or value_max > 1.0 + VALUE_TOLERANCE:
        raise LUTValidationError(
            f"LUT values must lie within [0, 1] (tolerance {VALUE_TOLERANCE:g}); "
            f"got min {value_min:.9g} and max {value_max:.9g}."
        )

    return CubeValidation(
        size=size,
        entries=size**3,
        title=str(lut.title),
        domain_min=UNIT_DOMAIN[0],
        domain_max=UNIT_DOMAIN[1],
        value_min=value_min,
        value_max=value_max,
    )


def _parse_float_token(token: str) -> float:
    """Parse a decimal float token strictly (no underscores; tokens come from ``str.split``)."""
    if not token or "_" in token:
        raise ValueError(f"invalid number token: {token!r}")
    return float(token)


def _is_float_token(token: str) -> bool:
    try:
        _parse_float_token(token)
    except ValueError:
        return False
    return True


def _format_triple(values: tuple[float, float, float]) -> str:
    return " ".join(f"{value:g}" for value in values)


def parse_cube_text(text: str, *, source: str = "<memory>") -> LUT3D:
    """Parse and validate ``.cube`` text (unit-domain 3D LUTs only).

    Rules
    -----
    * Blank lines and lines starting with ``#`` are ignored.
    * Recognised keywords (case-insensitive): ``TITLE``, ``LUT_3D_SIZE``,
      ``DOMAIN_MIN``, ``DOMAIN_MAX``.  Any other keyword (including
      ``LUT_1D_SIZE``) is an error with a clear message.
    * ``LUT_3D_SIZE`` is required; ``TITLE``, ``DOMAIN_MIN`` and ``DOMAIN_MAX``
      are optional (defaults: ``"Untitled"``, ``0 0 0``, ``1 1 1``).
    * Domain must be the unit domain ``[0, 1]^3``.
    * Exactly ``size**3`` data lines, each with three finite floats in
      ``[0, 1]`` (tolerance ``VALUE_TOLERANCE``), are required.
    * Entries are in ``.cube`` order (R fastest); the returned ``LUT3D`` is
      converted to ``data[r, g, b]`` indexing.
    * Data lines appearing before ``LUT_3D_SIZE``, duplicate keywords, wrong
      entry counts, malformed numbers and non-finite values are all errors.
    """
    if not isinstance(text, str):
        raise LUTValidationError(
            f"{source}: .cube content must be text, got {type(text).__name__}."
        )
    if text.startswith("\ufeff"):
        text = text[1:]

    size: int | None = None
    title: str | None = None
    domain_min: tuple[float, float, float] | None = None
    domain_max: tuple[float, float, float] | None = None
    seen: set[str] = set()
    data_lines: list[tuple[int, str]] = []

    for line_number, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        parts = line.split(None, 1)
        head = parts[0]
        remainder = parts[1].strip() if len(parts) > 1 else ""
        keyword = head.upper()

        if keyword in _KEYWORDS:
            if keyword in seen:
                raise LUTValidationError(
                    f"{source}: line {line_number}: duplicate {keyword} entry."
                )
            seen.add(keyword)

            if keyword == "TITLE":
                value = remainder
                if len(value) >= 2 and value.startswith('"') and value.endswith('"'):
                    value = value[1:-1]
                title = value
            elif keyword == "LUT_3D_SIZE":
                if not _INTEGER_TOKEN_RE.match(remainder):
                    raise LUTValidationError(
                        f"{source}: line {line_number}: LUT_3D_SIZE must be a single integer "
                        f"(e.g. 'LUT_3D_SIZE 33'); got {remainder!r}."
                    )
                parsed_size = int(remainder)
                if parsed_size < MIN_LUT_SIZE or parsed_size > MAX_LUT_SIZE:
                    raise LUTValidationError(
                        f"{source}: line {line_number}: LUT_3D_SIZE {parsed_size} is outside "
                        f"the supported range {MIN_LUT_SIZE}..{MAX_LUT_SIZE}."
                    )
                size = parsed_size
            else:
                # DOMAIN_MIN / DOMAIN_MAX: exactly three finite floats.
                tokens = remainder.split()
                if len(tokens) != 3:
                    raise LUTValidationError(
                        f"{source}: line {line_number}: {keyword} requires exactly 3 numbers; "
                        f"got {len(tokens)} ({remainder!r})."
                    )
                components: list[float] = []
                for token in tokens:
                    try:
                        component = _parse_float_token(token)
                    except ValueError:
                        raise LUTValidationError(
                            f"{source}: line {line_number}: {keyword} contains a malformed "
                            f"number {token!r}."
                        ) from None
                    if not math.isfinite(component):
                        raise LUTValidationError(
                            f"{source}: line {line_number}: {keyword} contains a non-finite "
                            f"value {token!r}."
                        )
                    components.append(component)
                triple = (components[0], components[1], components[2])
                if keyword == "DOMAIN_MIN":
                    domain_min = triple
                else:
                    domain_max = triple
            continue

        if keyword == "LUT_1D_SIZE":
            raise LUTValidationError(
                f"{source}: line {line_number}: 1D LUTs are not supported; only 3D .cube "
                "LUTs (LUT_3D_SIZE) are supported."
            )

        if not _is_float_token(head):
            raise LUTValidationError(
                f"{source}: line {line_number}: Unsupported keyword {head!r}; supported "
                "keywords are TITLE, LUT_3D_SIZE, DOMAIN_MIN and DOMAIN_MAX."
            )

        # Numeric leading token: this is a LUT data line.
        if size is None:
            raise LUTValidationError(
                f"{source}: line {line_number}: LUT data appears before LUT_3D_SIZE; "
                "LUT_3D_SIZE must be declared before the data lines."
            )

        tokens = line.split()
        if len(tokens) != 3:
            raise LUTValidationError(
                f"{source}: line {line_number}: each LUT data line must contain exactly 3 "
                f"numbers; got {len(tokens)} ({line!r})."
            )
        data_lines.append((line_number, line))

    if size is None:
        raise LUTValidationError(
            f"{source}: missing required LUT_3D_SIZE entry; only 3D .cube LUTs are supported."
        )

    actual_min = domain_min if domain_min is not None else UNIT_DOMAIN[0]
    actual_max = domain_max if domain_max is not None else UNIT_DOMAIN[1]
    unit_min, unit_max = UNIT_DOMAIN
    domain_ok = all(
        abs(actual - expected) <= DOMAIN_TOLERANCE
        for actual, expected in zip(actual_min, unit_min)
    ) and all(
        abs(actual - expected) <= DOMAIN_TOLERANCE
        for actual, expected in zip(actual_max, unit_max)
    )
    if not domain_ok:
        raise LUTValidationError(
            f"{source}: Only the unit domain [0,1] is supported "
            f"(DOMAIN_MIN {_format_triple(actual_min)}, "
            f"DOMAIN_MAX {_format_triple(actual_max)})."
        )

    expected_entries = size**3
    found_entries = len(data_lines)
    if found_entries == 0:
        raise LUTValidationError(
            f"{source}: no LUT data found; expected {expected_entries} entries for "
            f"LUT_3D_SIZE {size}, found 0."
        )
    if found_entries != expected_entries:
        raise LUTValidationError(
            f"{source}: expected {expected_entries} LUT data entries for LUT_3D_SIZE {size}, "
            f"found {found_entries}."
        )

    # Fast bulk path for clean files; falls back to the line-by-line parser for
    # exact error locations on malformed, non-finite or out-of-range values.
    flat = _try_parse_data_fast([line for _, line in data_lines], expected_entries)
    if flat is None:
        flat = _parse_data_lines_slow(data_lines, source)

    # File rows are in .cube order [b, g, r, c]; transpose to data[r, g, b, c].
    data = flat.reshape(size, size, size, 3).transpose(2, 1, 0, 3)
    data = np.ascontiguousarray(data, dtype=np.float64)

    lut = LUT3D(size=size, data=data, title=title if title else "Untitled")
    validate_lut(lut)
    return lut


def read_cube_file(path: str | Path) -> LUT3D:
    """Read, parse and validate a ``.cube`` file.  Raises ``LUTValidationError`` on any failure."""
    file_path = Path(path)
    try:
        text = file_path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise LUTValidationError(
            f"Could not read LUT file '{file_path}': the file is not valid UTF-8 text "
            f"({exc.reason}).",
            details=f"{type(exc).__name__}: {exc}",
        ) from exc
    except OSError as exc:
        reason = exc.strerror or str(exc) or type(exc).__name__
        raise LUTValidationError(
            f"Could not read LUT file '{file_path}': {reason}.",
            details=f"{type(exc).__name__}: {exc}",
        ) from exc
    return parse_cube_text(text, source=str(file_path))


def validate_cube_file(path: str | Path) -> CubeValidation:
    """Read a ``.cube`` file and return its validation summary."""
    return validate_lut(read_cube_file(path))


def apply_lut(lut: LUT3D, rgb: np.ndarray) -> np.ndarray:
    """Apply a LUT to float RGB values in ``[0, 1]`` using trilinear interpolation.

    Accepts any array whose last axis has length 3 (e.g. ``(M, 3)`` or
    ``(H, W, 3)``).  Inputs are clipped to ``[0, 1]``, processed in chunks to
    bound memory, and returned as ``float64`` in ``[0, 1]`` with the same shape.
    """
    try:
        rgb_array = np.asarray(rgb, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"apply_lut expects a numeric RGB array, got {type(rgb).__name__}."
        ) from exc
    if rgb_array.ndim == 0 or rgb_array.shape[-1] != 3:
        raise ValueError(
            "apply_lut expects an RGB array whose last dimension is 3; "
            f"got shape {rgb_array.shape}."
        )

    validation = validate_lut(lut)
    size = validation.size
    data = np.ascontiguousarray(lut.data, dtype=np.float64)

    original_shape = rgb_array.shape
    flat = rgb_array.reshape(-1, 3)
    total = flat.shape[0]
    if total == 0:
        return np.empty(original_shape, dtype=np.float64)

    result = np.empty((total, 3), dtype=np.float64)
    scale = float(size - 1)
    last_lower = size - 2

    for start in range(0, total, _APPLY_CHUNK):
        stop = min(start + _APPLY_CHUNK, total)
        chunk = np.clip(flat[start:stop], 0.0, 1.0)
        scaled = chunk * scale
        lower = np.minimum(np.floor(scaled).astype(np.intp), last_lower)
        frac = scaled - lower
        upper = lower + 1

        r0, g0, b0 = lower[:, 0], lower[:, 1], lower[:, 2]
        r1, g1, b1 = upper[:, 0], upper[:, 1], upper[:, 2]
        fr = frac[:, 0:1]
        fg = frac[:, 1:2]
        fb = frac[:, 2:3]

        c000 = data[r0, g0, b0]
        c001 = data[r0, g0, b1]
        c010 = data[r0, g1, b0]
        c011 = data[r0, g1, b1]
        c100 = data[r1, g0, b0]
        c101 = data[r1, g0, b1]
        c110 = data[r1, g1, b0]
        c111 = data[r1, g1, b1]

        c00 = c000 * (1.0 - fb) + c001 * fb
        c01 = c010 * (1.0 - fb) + c011 * fb
        c10 = c100 * (1.0 - fb) + c101 * fb
        c11 = c110 * (1.0 - fb) + c111 * fb
        c0 = c00 * (1.0 - fg) + c01 * fg
        c1 = c10 * (1.0 - fg) + c11 * fg
        out = c0 * (1.0 - fr) + c1 * fr
        result[start:stop] = np.clip(out, 0.0, 1.0)

    return result.reshape(original_shape)


def apply_lut_rgb8(lut: LUT3D, rgb8: np.ndarray) -> np.ndarray:
    """Apply a LUT to ``uint8`` RGB pixels and return rounded ``uint8`` RGB."""
    pixels = np.asarray(rgb8, dtype=np.float64)
    normalized = pixels / 255.0
    graded = apply_lut(lut, normalized)
    rounded = np.clip(np.rint(graded * 255.0), 0.0, 255.0)
    return rounded.astype(np.uint8)
