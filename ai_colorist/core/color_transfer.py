"""Statistically robust, Lab-based global colour transfer.

The look of the reference image is summarised by robust location/scale
statistics (median and MAD-based sigma) per CIELAB channel.  The target is
summarised the same way.  A global, deterministic, point-wise transform is then
built that moves the target statistics towards the reference statistics:

    c' = target_center_c + ratio_c * (c - target_center_c) + shift_c

for c in {L*, a*, b*}, where

    raw_shift_c = clamp(ref_center_c - target_center_c, -max_shift_c, +max_shift_c)
    raw_ratio_c = ref_scale_c / max(target_scale_c, scale_floor_c)
    clamped_ratio_c = clamp(raw_ratio_c, 1 - max_contrast_c, 1 + max_contrast_c)

    shift_c = raw_shift_c * strength_c * intensity
    ratio_c = 1 + (clamped_ratio_c - 1) * strength_c * intensity

* ``strength_c`` is 1.0 for a*/b* and ``config.luminance_strength`` for L*.
* ``scale_c = 1.4826 * MAD_c`` is the outlier-resistant standard deviation.
* The transform is identity at ``intensity == 0`` and every value is
  continuous in the input pixel, which is what makes it representable by a
  3D LUT.
* Hue is never rotated explicitly; the LUT maps whatever comes out of Lab
  through the sRGB gamut mapper.

v1.0 is a **global** transformation only.  It cannot reproduce local masks,
power windows, qualifiers, film grain, glow, halation or other spatial look
effects.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ai_colorist.core.color_analysis import ImageAnalysisReport
from ai_colorist.core.color_spaces import (
    _as_float_rgb,
    _as_uint8_rgb,
    map_lab_to_srgb,
    srgb_to_lab,
)

#: Channels in CIELAB order; also the keys used by ``TransferModel.summary``.
_CHANNEL_NAMES: tuple[str, str, str] = ("L", "a", "b")
_IDENTITY_TOLERANCE: float = 1e-12


def _validated_number(name: str, value: object) -> float:
    """Return ``value`` as a finite Python float, rejecting bools and non-numbers."""
    if isinstance(value, (bool, np.bool_)):
        raise ValueError(f"{name} must be a number, not a boolean")
    if not isinstance(value, (int, float, np.integer, np.floating)):
        raise ValueError(
            f"{name} must be a finite number; got {type(value).__name__}"
        )
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be a finite number; got {value!r}")
    return result + 0.0  # normalise -0.0 to 0.0


@dataclass(frozen=True)
class TransferConfig:
    """User-tunable and safety parameters of the colour transfer.

    All fields have production-safe defaults.  :meth:`validated` enforces
    ranges and returns a normalised copy.
    """

    intensity: float = 1.0  # 0..1 overall look strength
    luminance_strength: float = 0.5  # 0..1 how much the L* shift/contrast follows the reference
    max_luma_shift: float = 10.0  # L* units; absolute cap on mean brightness shift
    max_luma_contrast: float = 0.30  # fractional cap on L* contrast ratio (0.30 -> 0.70..1.30)
    max_chroma_shift: float = 10.0  # a*/b* units; absolute cap on colour balance shift
    max_chroma_contrast: float = 0.35  # fractional cap on a*/b* spread ratio (0.65..1.35)
    luma_scale_floor: float = 1.5  # L* units; floor for the target robust sigma
    chroma_scale_floor: float = 1.0  # a*/b* units; floor for the target robust sigma
    gamut_map: bool = True  # chroma-reduction gamut mapping when converting back to sRGB

    def validated(self) -> "TransferConfig":
        """Return a copy with values checked (raises ``ValueError`` with an actionable message)."""
        intensity = _validated_number("intensity", self.intensity)
        if not 0.0 <= intensity <= 1.0:
            raise ValueError(f"intensity must be between 0 and 1; got {intensity}")

        luminance_strength = _validated_number(
            "luminance_strength", self.luminance_strength
        )
        if not 0.0 <= luminance_strength <= 1.0:
            raise ValueError(
                f"luminance_strength must be between 0 and 1; got {luminance_strength}"
            )

        max_luma_shift = _validated_number("max_luma_shift", self.max_luma_shift)
        if max_luma_shift < 0.0:
            raise ValueError(
                f"max_luma_shift must be 0 or greater; got {max_luma_shift}"
            )

        max_chroma_shift = _validated_number("max_chroma_shift", self.max_chroma_shift)
        if max_chroma_shift < 0.0:
            raise ValueError(
                f"max_chroma_shift must be 0 or greater; got {max_chroma_shift}"
            )

        max_luma_contrast = _validated_number(
            "max_luma_contrast", self.max_luma_contrast
        )
        if not 0.0 <= max_luma_contrast < 1.0:
            raise ValueError(
                "max_luma_contrast must be in [0, 1) so L* contrast ratios stay "
                f"positive; got {max_luma_contrast}"
            )

        max_chroma_contrast = _validated_number(
            "max_chroma_contrast", self.max_chroma_contrast
        )
        if not 0.0 <= max_chroma_contrast < 1.0:
            raise ValueError(
                "max_chroma_contrast must be in [0, 1) so a*/b* contrast ratios stay "
                f"positive; got {max_chroma_contrast}"
            )

        luma_scale_floor = _validated_number(
            "luma_scale_floor", self.luma_scale_floor
        )
        if luma_scale_floor <= 0.0:
            raise ValueError(
                f"luma_scale_floor must be greater than 0; got {luma_scale_floor}"
            )

        chroma_scale_floor = _validated_number(
            "chroma_scale_floor", self.chroma_scale_floor
        )
        if chroma_scale_floor <= 0.0:
            raise ValueError(
                f"chroma_scale_floor must be greater than 0; got {chroma_scale_floor}"
            )

        if not isinstance(self.gamut_map, (bool, np.bool_)):
            raise ValueError(
                f"gamut_map must be a boolean (True or False); got {type(self.gamut_map).__name__}"
            )

        return TransferConfig(
            intensity=intensity,
            luminance_strength=luminance_strength,
            max_luma_shift=max_luma_shift,
            max_luma_contrast=max_luma_contrast,
            max_chroma_shift=max_chroma_shift,
            max_chroma_contrast=max_chroma_contrast,
            luma_scale_floor=luma_scale_floor,
            chroma_scale_floor=chroma_scale_floor,
            gamut_map=bool(self.gamut_map),
        )


@dataclass(frozen=True)
class ChannelTransform:
    """Effective affine transform for one Lab channel: ``c' = center + ratio * (c - center) + shift``."""

    source_center: float  # target robust centre (median) of the channel
    ratio: float  # effective gain (1.0 at zero intensity)
    shift: float  # effective additive offset (0.0 at zero intensity)


@dataclass(frozen=True)
class TransferModel:
    """Global, point-wise look transform built from a reference/target pair."""

    config: TransferConfig
    channels: tuple[ChannelTransform, ChannelTransform, ChannelTransform]  # L*, a*, b*
    reference_median: tuple[float, float, float]
    target_median: tuple[float, float, float]
    reference_scale: tuple[float, float, float]
    target_scale: tuple[float, float, float]

    @property
    def is_identity(self) -> bool:
        """True when every channel has ratio == 1 and shift == 0 (e.g. zero intensity)."""
        return all(
            abs(channel.ratio - 1.0) < _IDENTITY_TOLERANCE
            and abs(channel.shift) < _IDENTITY_TOLERANCE
            for channel in self.channels
        )

    def apply_lab(self, lab: np.ndarray) -> np.ndarray:
        """Apply the per-channel affine transform to CIELAB ``(..., 3)`` values."""
        arr = _as_float_rgb(lab, "lab")
        result = np.empty(arr.shape, dtype=np.float64)
        for index, channel in enumerate(self.channels):
            values = arr[..., index]
            result[..., index] = (
                channel.source_center
                + channel.ratio * (values - channel.source_center)
                + channel.shift
            )
        return result

    def apply_srgb(self, rgb: np.ndarray) -> np.ndarray:
        """Apply the look to sRGB-encoded float RGB in ``[0, 1]``; returns encoded float RGB in ``[0, 1]``."""
        arr = _as_float_rgb(rgb, "rgb")
        if self.is_identity:
            # Exact identity: no Lab round-trip, just clip into the valid domain.
            return np.clip(arr, 0.0, 1.0)
        graded_lab = self.apply_lab(srgb_to_lab(arr))
        return map_lab_to_srgb(graded_lab, gamut_map=self.config.gamut_map)

    def apply_rgb8(self, rgb8: np.ndarray) -> np.ndarray:
        """Apply the look to ``uint8`` sRGB pixels; returns ``uint8`` of the same shape."""
        arr = _as_uint8_rgb(rgb8, "rgb8")
        if self.is_identity:
            # Exact identity: skip the float round-trip entirely.
            return arr.copy()
        encoded = self.apply_srgb(arr.astype(np.float64) / 255.0)
        return np.clip(np.rint(encoded * 255.0), 0.0, 255.0).astype(np.uint8)

    def summary(self) -> dict[str, object]:
        """JSON-friendly description of the model parameters (for logs / UI / reports)."""
        channels: dict[str, dict[str, float]] = {}
        for name, channel in zip(_CHANNEL_NAMES, self.channels):
            channels[name] = {
                "source_center": float(channel.source_center),
                "ratio": float(channel.ratio),
                "shift": float(channel.shift),
            }
        return {
            "intensity": float(self.config.intensity),
            "luminance_strength": float(self.config.luminance_strength),
            "is_identity": bool(self.is_identity),
            "channels": channels,
            "reference_median": [float(value) for value in self.reference_median],
            "target_median": [float(value) for value in self.target_median],
            "reference_scale": [float(value) for value in self.reference_scale],
            "target_scale": [float(value) for value in self.target_scale],
        }


def build_transfer_model(
    reference: ImageAnalysisReport,
    target: ImageAnalysisReport,
    config: TransferConfig | None = None,
) -> TransferModel:
    """Build the robust Lab transfer model from two analysis reports.

    Uses ``report.lab.median`` as robust centre and ``report.lab.robust_scale``
    as robust sigma, applying the clamping and intensity rules from the module
    docstring.  Raises ``ValueError`` for an invalid config.
    """
    if config is None:
        cfg = TransferConfig()
    elif isinstance(config, TransferConfig):
        cfg = config
    else:
        raise ValueError(
            f"config must be a TransferConfig or None; got {type(config).__name__}"
        )
    cfg = cfg.validated()

    reference_median = tuple(float(value) for value in reference.lab.median)
    target_median = tuple(float(value) for value in target.lab.median)
    reference_scale = tuple(float(value) for value in reference.lab.robust_scale)
    target_scale = tuple(float(value) for value in target.lab.robust_scale)
    if not all(
        len(values) == 3
        for values in (reference_median, target_median, reference_scale, target_scale)
    ):
        raise ValueError(
            "analysis reports must provide three Lab channels (median and robust_scale)"
        )

    strengths = (cfg.luminance_strength, 1.0, 1.0)
    max_shifts = (cfg.max_luma_shift, cfg.max_chroma_shift, cfg.max_chroma_shift)
    max_contrasts = (
        cfg.max_luma_contrast,
        cfg.max_chroma_contrast,
        cfg.max_chroma_contrast,
    )
    scale_floors = (cfg.luma_scale_floor, cfg.chroma_scale_floor, cfg.chroma_scale_floor)

    channels: list[ChannelTransform] = []
    for index in range(3):
        strength = strengths[index]
        effective_strength = strength * cfg.intensity

        raw_shift = reference_median[index] - target_median[index]
        shift_limit = max_shifts[index]
        if raw_shift > shift_limit:
            raw_shift = shift_limit
        elif raw_shift < -shift_limit:
            raw_shift = -shift_limit
        shift = raw_shift * effective_strength

        raw_ratio = reference_scale[index] / max(
            target_scale[index], scale_floors[index]
        )
        contrast = max_contrasts[index]
        clamped_ratio = raw_ratio
        if clamped_ratio > 1.0 + contrast:
            clamped_ratio = 1.0 + contrast
        elif clamped_ratio < 1.0 - contrast:
            clamped_ratio = 1.0 - contrast
        ratio = 1.0 + (clamped_ratio - 1.0) * effective_strength

        channels.append(
            ChannelTransform(
                source_center=target_median[index],
                ratio=ratio,
                shift=shift,
            )
        )

    return TransferModel(
        config=cfg,
        channels=(channels[0], channels[1], channels[2]),
        reference_median=reference_median,
        target_median=target_median,
        reference_scale=reference_scale,
        target_scale=target_scale,
    )


def apply_transfer_rgb8(rgb8: np.ndarray, model: TransferModel) -> np.ndarray:
    """Convenience wrapper: apply a model to an 8-bit sRGB image array."""
    return model.apply_rgb8(rgb8)
