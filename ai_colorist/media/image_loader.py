"""Image loading and normalisation (Pillow + NumPy).

Every supported image is converted to a **uint8 RGB sRGB-encoded** array.
Embedded colour profiles are *detected* and reported; pixels are never silently
re-interpreted as anything other than sRGB.  Anything Pillow cannot decode, or
that exceeds the safety limits, raises :class:`ImageLoadError` with an
actionable message.
"""

from __future__ import annotations

import io
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

from ai_colorist.utils.config import (
    MAX_IMAGE_PIXELS,
    PREVIEW_MAX_DIM,
    SUPPORTED_IMAGE_EXTENSIONS,
)
from ai_colorist.utils.errors import ImageLoadError
from ai_colorist.utils.image_utils import resize_rgb_max
from ai_colorist.utils.logging import get_logger

try:  # Pillow builds compiled without LittleCMS do not provide this module.
    from PIL import ImageCms
except Exception:  # pragma: no cover - depends on the installed Pillow build
    ImageCms = None  # type: ignore[assignment]

_LOGGER = get_logger(__name__)

_ALPHA_WARNING = (
    "The image has an alpha channel; the alpha channel was dropped and the "
    "image is treated as opaque RGB."
)
_PALETTE_ALPHA_WARNING = (
    "The palette image contains transparency; the alpha channel was dropped and "
    "the image is treated as opaque RGB."
)
_CMYK_WARNING = (
    "The image uses the CMYK colour mode; it was converted to RGB without ICC "
    "colour management, so colours may shift."
)
_RGBX_WARNING = (
    "The image uses the RGBX colour mode; the extra channel was ignored and the "
    "image was converted to RGB."
)

_HIGH_BIT_MODES = ("I;16", "I;16B", "I;16L", "I;16N", "I")


@dataclass
class LoadedImage:
    """In-memory representation of a loaded still image or extracted video frame."""

    rgb: np.ndarray  # (H, W, 3) uint8, sRGB-encoded, always writable-owned
    width: int
    height: int
    source_path: Path | None
    source_format: str  # Pillow format name (e.g. "PNG", "JPEG") or "VIDEO FRAME"
    file_size_bytes: int
    original_mode: str  # original Pillow mode (e.g. "RGB", "RGBA", "L") or "RGB" for frames
    has_alpha: bool
    icc_profile_name: str | None
    warnings: tuple[str, ...]
    source_kind: str  # "image" | "video_frame"
    source_note: str  # "" for images; "<file name> @ HH:MM:SS.mmm" for extracted frames

    @property
    def display_name(self) -> str:
        """File name for display (empty string when no path is associated)."""
        if self.source_path is None:
            return ""
        return Path(self.source_path).name

    def preview_rgb(self, max_dim: int = PREVIEW_MAX_DIM) -> np.ndarray:
        """Return the image downscaled so the longest side is <= ``max_dim`` (no-op if it already fits)."""
        return resize_rgb_max(self.rgb, max_dim)


def _read_icc_profile_name(icc_bytes: object, warning_messages: list[str]) -> str | None:
    """Describe an embedded ICC profile and warn when it is not sRGB.

    Returns the profile description for readable profiles (sRGB or not) and
    ``None`` when there is no profile or it cannot be read.  Pixels are never
    colour-managed: the returned name is informational only.
    """
    if not icc_bytes:
        return None

    if ImageCms is None:
        warning_messages.append(
            "The image has an embedded ICC profile, but Pillow's colour "
            "management module is unavailable; the profile could not be read "
            "and the pixels are interpreted as sRGB."
        )
        return None

    try:
        profile = ImageCms.ImageCmsProfile(io.BytesIO(icc_bytes))  # type: ignore[arg-type]
        raw_name = ImageCms.getProfileDescription(profile)
        name = str(raw_name or "").strip()
        if not name:
            raise ValueError("empty ICC profile description")
    except Exception as exc:
        _LOGGER.debug("Could not read embedded ICC profile: %s", exc)
        warning_messages.append(
            "The image has an embedded ICC profile that could not be read; the "
            "pixels are interpreted as sRGB."
        )
        return None

    if "srgb" in name.lower():
        return name

    warning_messages.append(
        f"The image has an embedded non-sRGB ICC profile ('{name}') that is not "
        "colour-managed; the pixels are interpreted as sRGB. Convert the image "
        "to sRGB first for accurate results."
    )
    return name


def _to_rgb_image(
    img: Image.Image,
    original_mode: str,
    palette_has_transparency: bool,
    warning_messages: list[str],
) -> tuple[Image.Image, bool]:
    """Convert a Pillow image to RGB, applying the documented mode rules.

    Returns the RGB image and whether an alpha channel was present (and dropped).
    """
    if original_mode == "RGB":
        return img, False

    if original_mode == "RGBA":
        warning_messages.append(_ALPHA_WARNING)
        return img.convert("RGB"), True

    if original_mode == "LA":
        warning_messages.append(_ALPHA_WARNING)
        return img.convert("L").convert("RGB"), True

    if original_mode in ("P", "PA"):
        if palette_has_transparency or original_mode == "PA":
            warning_messages.append(_PALETTE_ALPHA_WARNING)
            return img.convert("RGBA").convert("RGB"), True
        return img.convert("RGB"), False

    if original_mode in ("1", "L"):
        return img.convert("RGB"), False

    if original_mode == "CMYK":
        warning_messages.append(_CMYK_WARNING)
        return img.convert("RGB"), False

    if original_mode == "RGBX":
        warning_messages.append(_RGBX_WARNING)
        return img.convert("RGB"), False

    if original_mode in _HIGH_BIT_MODES or original_mode.startswith("I;16"):
        data = np.asarray(img)
        if data.ndim != 2:
            raise ValueError(
                f"unexpected array shape {data.shape!r} for mode '{original_mode}'"
            )
        is_16_bit = data.dtype.itemsize == 2 or original_mode.startswith("I;16")
        scaled = data.astype(np.float64)
        if not is_16_bit:
            # 32-bit "I" data is assumed to carry 16-bit samples in the 0..65535 range.
            scaled = np.clip(scaled, 0.0, 65535.0)
        scaled *= 255.0 / 65535.0
        grey = np.clip(np.rint(scaled), 0.0, 255.0).astype(np.uint8)
        rgb = np.repeat(grey[:, :, None], 3, axis=2)
        bit_depth = "16-bit" if is_16_bit else "32-bit"
        warning_messages.append(
            f"The image is a {bit_depth} grayscale image (mode '{original_mode}'); "
            "it was scaled to 8-bit RGB, which may reduce tonal precision."
        )
        return Image.fromarray(rgb), False

    # Unlisted modes (e.g. YCbCr, HSV, LAB) are converted best-effort to RGB.
    warning_messages.append(
        f"The image colour mode '{original_mode}' is not handled explicitly; it "
        "was converted to RGB."
    )
    return img.convert("RGB"), False


def load_image(path: str | Path) -> LoadedImage:
    """Load and normalise a still image.

    Behaviour
    ---------
    * Missing path, directories, empty files and unsupported extensions raise
      :class:`ImageLoadError`.
    * EXIF orientation is applied (``ImageOps.exif_transpose``).
    * Multi-frame files (animated GIF/WebP, multi-page TIFF) use the first
      frame and add a warning.
    * Colour modes: RGB passthrough; RGBA/LA/P-with-transparency drop alpha and
      warn; L / 1 -> RGB; CMYK -> RGB with a warning (no ICC conversion);
      16-bit / 32-bit integer grayscale (``I;16*``, ``I``) are scaled to 8-bit
      with a warning; floating point ("F") raises ``ImageLoadError``.
    * Embedded ICC profiles: readable sRGB profiles are recorded without a
      warning; non-sRGB or unreadable profiles are recorded (or ``None``) and
      produce a warning that the pixels are interpreted as sRGB without
      conversion.
    * Images larger than ``MAX_IMAGE_PIXELS`` are rejected; Pillow decode errors
      and decompression bombs become ``ImageLoadError``.
    """
    path = Path(path)

    if not path.exists():
        raise ImageLoadError(f"Image file not found: {path}")
    if path.is_dir():
        raise ImageLoadError(f"Path is a folder, not an image file: {path}")

    suffix = path.suffix.lower()
    if suffix not in SUPPORTED_IMAGE_EXTENSIONS:
        supported = ", ".join(SUPPORTED_IMAGE_EXTENSIONS)
        shown_suffix = suffix or "(no extension)"
        raise ImageLoadError(
            f"Unsupported image file type '{shown_suffix}' for '{path.name}'. "
            f"Supported formats: {supported}."
        )

    try:
        file_size = int(path.stat().st_size)
    except OSError as exc:
        raise ImageLoadError(f"Could not read image file '{path}': {exc}") from exc
    if file_size == 0:
        raise ImageLoadError(f"Image file is empty (0 bytes): {path.name}")

    warning_messages: list[str] = []
    old_max_pixels = Image.MAX_IMAGE_PIXELS
    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        try:
            with warnings.catch_warnings():
                # The explicit pixel-count check below enforces our own limit.
                warnings.simplefilter("ignore", Image.DecompressionBombWarning)
                img = Image.open(path)
        except Image.DecompressionBombError as exc:
            raise ImageLoadError(
                f"Image '{path.name}' is too large to load safely: {exc}"
            ) from exc
        except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
            raise ImageLoadError(
                f"Could not open image '{path.name}': {exc}"
            ) from exc

        with img:
            width, height = img.size
            if width <= 0 or height <= 0:
                raise ImageLoadError(
                    f"Image '{path.name}' has invalid dimensions "
                    f"({width} x {height})."
                )
            pixel_count = width * height
            if pixel_count > MAX_IMAGE_PIXELS:
                raise ImageLoadError(
                    f"Image '{path.name}' is too large: {width} x {height} = "
                    f"{pixel_count:,} pixels exceeds the limit of "
                    f"{MAX_IMAGE_PIXELS:,} pixels. Downscale the image and try again."
                )

            source_format = (img.format or suffix.lstrip(".")).upper()
            original_mode = img.mode
            try:
                n_frames = int(getattr(img, "n_frames", 1) or 1)
            except Exception:
                n_frames = 1

            if n_frames > 1:
                warning_messages.append(
                    f"File contains {n_frames} frames; only the first frame is used."
                )
                try:
                    img.seek(0)
                except Exception:
                    _LOGGER.debug("Could not seek to the first frame of %s", path)

            icc_bytes = img.info.get("icc_profile") if hasattr(img, "info") else None
            palette_has_transparency = bool(
                "transparency" in img.info
            ) if hasattr(img, "info") else False

            try:
                img.load()
                if img.mode == "F":
                    raise ImageLoadError(
                        f"Image '{path.name}' is a floating-point image "
                        "(mode 'F'), which is not supported; export it as an "
                        "8-bit PNG or TIFF and try again."
                    )
                transposed = ImageOps.exif_transpose(img)
                try:
                    if transposed.mode == "F":
                        raise ImageLoadError(
                            f"Image '{path.name}' is a floating-point image "
                            "(mode 'F'), which is not supported; export it as an "
                            "8-bit PNG or TIFF and try again."
                        )
                    rgb_image, has_alpha = _to_rgb_image(
                        transposed,
                        transposed.mode,
                        palette_has_transparency,
                        warning_messages,
                    )
                    rgb = np.asarray(rgb_image, dtype=np.uint8)
                    if rgb.ndim != 3 or rgb.shape[2] != 3:
                        raise ImageLoadError(
                            f"Image '{path.name}' did not decode to a 3-channel "
                            f"RGB image (array shape {rgb.shape!r})."
                        )
                    if rgb.shape[0] <= 0 or rgb.shape[1] <= 0:
                        raise ImageLoadError(
                            f"Image '{path.name}' decoded to an empty image."
                        )
                    rgb = np.array(rgb, dtype=np.uint8, order="C", copy=True)
                finally:
                    if transposed is not img:
                        transposed.close()
            except ImageLoadError:
                raise
            except Image.DecompressionBombError as exc:
                raise ImageLoadError(
                    f"Image '{path.name}' is too large to load safely: {exc}"
                ) from exc
            except (UnidentifiedImageError, OSError, ValueError, SyntaxError, EOFError) as exc:
                raise ImageLoadError(
                    f"Could not decode image '{path.name}': {exc}"
                ) from exc

        icc_profile_name = _read_icc_profile_name(icc_bytes, warning_messages)

        loaded = LoadedImage(
            rgb=rgb,
            width=int(rgb.shape[1]),
            height=int(rgb.shape[0]),
            source_path=path,
            source_format=source_format,
            file_size_bytes=file_size,
            original_mode=original_mode,
            has_alpha=has_alpha,
            icc_profile_name=icc_profile_name,
            warnings=tuple(warning_messages),
            source_kind="image",
            source_note="",
        )
        _LOGGER.info(
            "Loaded image %s: %dx%d, mode=%s, format=%s, alpha=%s, warnings=%d",
            path,
            loaded.width,
            loaded.height,
            original_mode,
            source_format,
            has_alpha,
            len(loaded.warnings),
        )
        for message in loaded.warnings:
            _LOGGER.info("Image %s warning: %s", path.name, message)
        return loaded
    finally:
        Image.MAX_IMAGE_PIXELS = old_max_pixels
