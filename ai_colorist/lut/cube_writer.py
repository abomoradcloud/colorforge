"""Writer for industry-standard Adobe ``.cube`` 3D LUT files (LUT_3D_SIZE, unit domain).

File layout written by :func:`write_cube`::

    TITLE "ColorForge Look"
    LUT_3D_SIZE 33
    DOMAIN_MIN 0.000000 0.000000 0.000000
    DOMAIN_MAX 1.000000 1.000000 1.000000
    0.000000 0.000000 0.000000
    ... (size**3 lines, red index varies fastest, 6 decimal places)

DaVinci Resolve 21 Free imports these files manually (Color page -> LUTs ->
Import LUT).  This application never modifies Resolve or its node graph.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import numpy as np

from ai_colorist.lut.lut_generator import LUT3D
from ai_colorist.lut.lut_validator import validate_lut
from ai_colorist.utils.config import DEFAULT_LUT_TITLE
from ai_colorist.utils.errors import LUTExportError

TITLE_MAX_LENGTH = 64
DECIMALS = 6

_FALLBACK_TITLE = DEFAULT_LUT_TITLE
_DATA_LINE_FORMAT = (
    f"%.{DECIMALS}f %.{DECIMALS}f %.{DECIMALS}f"
)
_DOMAIN_MIN_LINE = "DOMAIN_MIN " + " ".join(f"{0.0:.{DECIMALS}f}" for _ in range(3))
_DOMAIN_MAX_LINE = "DOMAIN_MAX " + " ".join(f"{1.0:.{DECIMALS}f}" for _ in range(3))


def sanitize_title(title: str) -> str:
    """Make a title safe for a single-line, quoted ``TITLE`` header field.

    Non-ASCII characters, double quotes and control characters are removed,
    whitespace is collapsed, the length is capped at ``TITLE_MAX_LENGTH`` and an
    empty result falls back to ``"ColorForge Look"``.
    """
    if not isinstance(title, str):
        title = "" if title is None else str(title)

    characters: list[str] = []
    for character in title:
        if character.isspace():
            characters.append(" ")
        elif character != '"' and 32 <= ord(character) <= 126:
            characters.append(character)

    cleaned = " ".join("".join(characters).split())
    cleaned = cleaned[:TITLE_MAX_LENGTH].strip()
    return cleaned or _FALLBACK_TITLE


def build_cube_text(lut: LUT3D) -> str:
    """Serialise a LUT to the complete ``.cube`` text (header + ``size**3`` data lines).

    Raises ``LUTValidationError`` if ``lut`` is structurally invalid.
    """
    validation = validate_lut(lut)
    size = validation.size
    title = sanitize_title(validation.title)

    flat = np.asarray(lut.flat_cube_order(), dtype=np.float64).reshape(-1, 3)
    # + 0.0 normalises negative zero so no line is ever written as "-0.000000".
    values = np.clip(flat, 0.0, 1.0) + 0.0

    header = [
        f'TITLE "{title}"',
        f"LUT_3D_SIZE {size}",
        _DOMAIN_MIN_LINE,
        _DOMAIN_MAX_LINE,
    ]
    rows = [_DATA_LINE_FORMAT % (red, green, blue) for red, green, blue in values.tolist()]
    return "\n".join(header + rows) + "\n"


def _describe_failure(exc: BaseException) -> str:
    """Return a user-safe reason for a write failure."""
    if isinstance(exc, OSError):
        return exc.strerror or str(exc) or type(exc).__name__
    message = str(exc)
    return f"{type(exc).__name__}: {message}" if message else type(exc).__name__


def write_cube(lut: LUT3D, path: str | Path) -> Path:
    """Atomically write ``lut`` to ``path`` as a ``.cube`` file and return the path.

    * Validates the LUT first (``LUTValidationError`` on invalid data).
    * Creates missing parent directories.
    * Writes UTF-8 with ``\\n`` newlines to a temporary file in the destination
      directory and replaces ``path`` atomically.
    * Raises :class:`ai_colorist.utils.errors.LUTExportError` with an
      actionable message on any filesystem failure (permission denied,
      destination is a directory, disk full, ...).  A failed write must never
      leave a partial ``.cube`` file at ``path``.
    """
    # Validates the LUT first (raises LUTValidationError) and builds the text.
    text = build_cube_text(lut)

    try:
        destination = Path(path)
    except TypeError as exc:
        raise LUTExportError(f"Invalid LUT export path: {path!r}.") from exc

    try:
        if destination.exists() and destination.is_dir():
            raise LUTExportError(
                f"Cannot export LUT to '{destination}': the path is a directory. "
                "Choose a file name ending in '.cube' inside that folder."
            )
    except OSError as exc:
        raise LUTExportError(
            f"Cannot export LUT to '{destination}': the destination could not be accessed "
            f"({_describe_failure(exc)}). Check the path and try again.",
            details=f"{type(exc).__name__}: {exc}",
        ) from exc

    parent = destination.parent
    try:
        parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise LUTExportError(
            f"Could not create the export folder '{parent}' for '{destination}': "
            f"{_describe_failure(exc)}. Check that the folder path is valid and writable.",
            details=f"{type(exc).__name__}: {exc}",
        ) from exc

    temp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            delete=False,
            dir=str(parent),
            prefix=destination.name + ".",
            suffix=".tmp",
        ) as handle:
            temp_path = Path(handle.name)
            handle.write(text)
            handle.flush()
        os.replace(temp_path, destination)
        temp_path = None
    except Exception as exc:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
        raise LUTExportError(
            f"Could not write LUT file to '{destination}': {_describe_failure(exc)}. "
            "Check that the destination is writable and the file is not open in another program.",
            details=f"{type(exc).__name__}: {exc}",
        ) from exc

    return destination
