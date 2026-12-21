"""End-to-end colour grading pipeline (UI-independent orchestration).

``GradingSession`` is the single stateful service the desktop UI talks to.  It
owns the loaded images, cached analyses, compatibility report, preview frames,
generated LUT, validation metrics and export.  It has **no Tk imports** so the
whole workflow can be tested headlessly.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from ai_colorist.core.color_analysis import ImageAnalysisReport, analyze_image
from ai_colorist.core.color_transfer import TransferConfig, TransferModel, build_transfer_model
from ai_colorist.core.compatibility import CompatibilityReport, analyze_compatibility
from ai_colorist.lut.cube_writer import sanitize_title, write_cube
from ai_colorist.lut.lut_generator import LUT3D, generate_lut
from ai_colorist.lut.lut_validator import apply_lut, read_cube_file, validate_lut
from ai_colorist.media.image_loader import LoadedImage
from ai_colorist.utils.config import (
    DEFAULT_LUT_TITLE,
    LUT_SIZES,
    PREVIEW_MAX_DIM,
    VALIDATION_MAX_SAMPLES,
)
from ai_colorist.utils.errors import LUTValidationError, PipelineError
from ai_colorist.utils.logging import get_logger

logger = get_logger(__name__)

#: Preview-vs-LUT tolerances used for ``LUTPreviewComparison.within_tolerance``.
VALIDATION_MAE_TOLERANCE = 1.0  # 8-bit levels
VALIDATION_P95_TOLERANCE = 2.0  # 8-bit levels

_EXPORT_ROUNDTRIP_TOLERANCE = 1e-5  # six-decimal cube rounding is <= 5e-7


@dataclass(frozen=True)
class LUTPreviewComparison:
    """Measurable difference between the preview image and the LUT applied to the original."""

    sample_count: int  # number of pixels sampled
    mae_levels: float  # mean absolute error over all channels, 8-bit levels (0..255)
    rmse_levels: float
    p95_levels: float
    p99_levels: float
    max_levels: float
    pct_within_1_level: float  # share of channel values with |error| <= 1.0 level
    pct_within_2_levels: float
    within_tolerance: bool  # mae_levels <= VALIDATION_MAE_TOLERANCE and p95_levels <= VALIDATION_P95_TOLERANCE

    def to_dict(self) -> dict[str, Any]:
        return {
            "sample_count": int(self.sample_count),
            "mae_levels": float(self.mae_levels),
            "rmse_levels": float(self.rmse_levels),
            "p95_levels": float(self.p95_levels),
            "p99_levels": float(self.p99_levels),
            "max_levels": float(self.max_levels),
            "pct_within_1_level": float(self.pct_within_1_level),
            "pct_within_2_levels": float(self.pct_within_2_levels),
            "within_tolerance": bool(self.within_tolerance),
        }

    def summary_line(self) -> str:
        """Short human-readable summary of the measured LUT-vs-preview error."""
        return (
            f"LUT vs preview: MAE {self.mae_levels:.2f} · P95 {self.p95_levels:.2f} · "
            f"max {self.max_levels:.2f} levels (n={self.sample_count})"
        )


@dataclass(frozen=True)
class GenerationResult:
    """Everything produced by one ``Analyze & Generate`` / regeneration run."""

    model: TransferModel
    intensity: float
    lut_size: int
    lut: LUT3D
    preview_original: np.ndarray  # (h, w, 3) uint8, working preview resolution
    preview_graded: np.ndarray  # (h, w, 3) uint8, same shape
    validation: LUTPreviewComparison
    elapsed_seconds: float
    analyzed_reference: bool  # True if the reference was (re)analysed during this run
    analyzed_target: bool


@dataclass(frozen=True)
class ExportResult:
    """Outcome of writing the generated LUT to disk and verifying it."""

    path: Path
    size: int
    entries: int
    file_size_bytes: int
    title: str
    verified: bool  # file re-read from disk and passed validation


def build_lut_title(intensity: float, lut_size: int) -> str:
    """Human-readable default LUT title, e.g. ``ColorForge Look 85% 33``."""
    percent = int(round(float(intensity) * 100.0))
    percent = max(0, min(100, percent))
    return f"{DEFAULT_LUT_TITLE} {percent}% {int(lut_size)}"


def render_preview(original_preview_rgb8: np.ndarray, model: TransferModel) -> np.ndarray:
    """Apply ``model`` to an 8-bit preview image and return 8-bit graded pixels.

    Identity models return an exact copy of the input.
    """
    rgb8 = np.asarray(original_preview_rgb8)
    if rgb8.dtype != np.uint8 or rgb8.ndim != 3 or rgb8.shape[2] != 3:
        raise ValueError("render_preview expects an HxWx3 uint8 RGB array")
    if model.is_identity:
        return np.array(rgb8, dtype=np.uint8, copy=True, order="C")

    graded_float = model.apply_srgb(rgb8.astype(np.float64) / 255.0)
    graded = np.rint(graded_float * 255.0)
    np.clip(graded, 0.0, 255.0, out=graded)
    return np.ascontiguousarray(graded.astype(np.uint8))


def compare_lut_to_preview(
    lut: LUT3D,
    original_rgb8: np.ndarray,
    graded_rgb8: np.ndarray,
    *,
    max_samples: int = VALIDATION_MAX_SAMPLES,
) -> LUTPreviewComparison:
    """Apply ``lut`` to a deterministic sample of ``original_rgb8`` and compare with ``graded_rgb8``.

    * Deterministic evenly spaced pixel indices, at most ``max_samples``.
    * Errors are measured on the 0..255 scale of 8-bit levels.
    * Raises ``ValueError`` for mismatched shapes / empty inputs.
    """
    original = np.asarray(original_rgb8)
    graded = np.asarray(graded_rgb8)
    if original.shape != graded.shape:
        raise ValueError(
            f"Original and graded images must have the same shape, got {original.shape} and {graded.shape}"
        )
    if original.ndim != 3 or original.shape[2] != 3:
        raise ValueError(f"Expected HxWx3 RGB arrays, got shape {original.shape}")
    total_pixels = int(original.shape[0] * original.shape[1])
    if total_pixels == 0:
        raise ValueError("Cannot validate a LUT against an empty image")
    if int(max_samples) < 1:
        raise ValueError("max_samples must be >= 1")

    flat_original = original.reshape(-1, 3)
    flat_graded = graded.reshape(-1, 3)

    count = min(total_pixels, int(max_samples))
    if count == total_pixels:
        indices = np.arange(total_pixels, dtype=np.int64)
    else:
        indices = np.linspace(0, total_pixels - 1, num=count, dtype=np.int64)
        indices = np.unique(indices)

    sampled_original = flat_original[indices].astype(np.float64) / 255.0
    lut_output = apply_lut(lut, sampled_original) * 255.0
    preview_output = flat_graded[indices].astype(np.float64)

    abs_errors = np.abs(lut_output - preview_output).reshape(-1)
    mae = float(abs_errors.mean())
    rmse = float(np.sqrt(np.mean(np.square(abs_errors))))
    p95 = float(np.percentile(abs_errors, 95))
    p99 = float(np.percentile(abs_errors, 99))
    max_error = float(abs_errors.max())
    pct_within_1 = float(np.mean(abs_errors <= 1.0))
    pct_within_2 = float(np.mean(abs_errors <= 2.0))
    within_tolerance = bool(
        mae <= VALIDATION_MAE_TOLERANCE and p95 <= VALIDATION_P95_TOLERANCE
    )

    return LUTPreviewComparison(
        sample_count=int(indices.size),
        mae_levels=mae,
        rmse_levels=rmse,
        p95_levels=p95,
        p99_levels=p99,
        max_levels=max_error,
        pct_within_1_level=pct_within_1,
        pct_within_2_levels=pct_within_2,
        within_tolerance=within_tolerance,
    )


class GradingSession:
    """Stateful, UI-independent orchestration of the look-transfer workflow."""

    def __init__(self) -> None:
        self.reference: LoadedImage | None = None
        self.target: LoadedImage | None = None
        self.reference_report: ImageAnalysisReport | None = None
        self.target_report: ImageAnalysisReport | None = None
        self.compatibility: CompatibilityReport | None = None
        self.last_result: GenerationResult | None = None

    # -- inputs ---------------------------------------------------------------
    def set_reference(self, image: LoadedImage) -> None:
        """Register the reference image; invalidates its analysis, compatibility and last result."""
        self.reference = image
        self.reference_report = None
        self.compatibility = None
        self.last_result = None
        logger.info(
            "Reference set: %s (%dx%d)",
            image.display_name or "<memory>",
            image.width,
            image.height,
        )

    def set_target(self, image: LoadedImage) -> None:
        """Register the target image; invalidates its analysis, compatibility and last result."""
        self.target = image
        self.target_report = None
        self.compatibility = None
        self.last_result = None
        logger.info(
            "Target set: %s (%dx%d)",
            image.display_name or "<memory>",
            image.width,
            image.height,
        )

    # -- analysis -------------------------------------------------------------
    def analyze_reference(self) -> ImageAnalysisReport:
        """Analyse the reference (always recomputes), refresh compatibility, return and cache the report."""
        if self.reference is None:
            raise PipelineError("No reference image is loaded. Import a reference image first.")
        started = time.perf_counter()
        report = analyze_image(self.reference.rgb)
        self.reference_report = report
        self.refresh_compatibility()
        logger.info(
            "Reference analysed in %.3f s: mean L* %.1f, median chroma %.1f, %d dominant colours",
            time.perf_counter() - started,
            report.lab.mean[0],
            report.chroma.median,
            len(report.dominant_colors),
        )
        return report

    def analyze_target(self) -> ImageAnalysisReport:
        """Analyse the target (always recomputes), refresh compatibility, return and cache the report."""
        if self.target is None:
            raise PipelineError("No target image is loaded. Import a target image or video frame first.")
        started = time.perf_counter()
        report = analyze_image(self.target.rgb)
        self.target_report = report
        self.refresh_compatibility()
        logger.info(
            "Target analysed in %.3f s: mean L* %.1f, median chroma %.1f, %d dominant colours",
            time.perf_counter() - started,
            report.lab.mean[0],
            report.chroma.median,
            len(report.dominant_colors),
        )
        return report

    def analyze_all(self) -> tuple[bool, bool]:
        """Analyse whichever side is missing/stale.  Returns ``(reference_was_analyzed, target_was_analyzed)``."""
        if self.reference is None or self.target is None:
            raise PipelineError(
                "Load both a reference image and a target image before analysing the pair."
            )
        analyzed_reference = False
        analyzed_target = False
        if self.reference_report is None:
            self.analyze_reference()
            analyzed_reference = True
        if self.target_report is None:
            self.analyze_target()
            analyzed_target = True
        if self.compatibility is None:
            self.refresh_compatibility()
        return analyzed_reference, analyzed_target

    def refresh_compatibility(self) -> CompatibilityReport | None:
        """Recompute ``self.compatibility`` when both reports exist, else set it to ``None``."""
        if self.reference_report is None or self.target_report is None:
            self.compatibility = None
            return None
        report = analyze_compatibility(self.reference_report, self.target_report)
        self.compatibility = report
        logger.info(
            "Compatibility: status=%s issues=%s",
            report.status,
            ", ".join(issue.code for issue in report.issues) or "none",
        )
        return report

    # -- generation / export --------------------------------------------------
    def generate(
        self,
        *,
        intensity: float,
        lut_size: int,
        title: str | None = None,
    ) -> GenerationResult:
        """Run analysis (if needed), build the model, render the preview, build + validate the LUT."""
        if self.reference is None or self.target is None:
            raise PipelineError(
                "Load both a reference image and a target image before generating a look."
            )
        try:
            intensity_value = float(intensity)
        except (TypeError, ValueError) as exc:
            raise PipelineError("Look intensity must be a number between 0 and 100%.") from exc
        if not np.isfinite(intensity_value) or not 0.0 <= intensity_value <= 1.0:
            raise PipelineError("Look intensity must be between 0 and 100%.")
        if isinstance(lut_size, bool) or not isinstance(lut_size, (int, np.integer)):
            raise PipelineError("Unsupported LUT size. Choose 17, 33 or 65.")
        lut_size_value = int(lut_size)
        if lut_size_value not in LUT_SIZES:
            raise PipelineError(
                f"Unsupported LUT size {lut_size_value}. Choose one of: 17, 33, 65."
            )

        started = time.perf_counter()
        analyzed_reference, analyzed_target = self.analyze_all()
        assert self.reference_report is not None and self.target_report is not None

        try:
            config = TransferConfig(intensity=intensity_value).validated()
        except ValueError as exc:  # defensive: validated above
            raise PipelineError(f"Invalid transfer settings: {exc}") from exc

        model = build_transfer_model(self.reference_report, self.target_report, config)

        preview_original = self.target.preview_rgb(PREVIEW_MAX_DIM)
        preview_graded = render_preview(preview_original, model)

        raw_title = title.strip() if isinstance(title, str) and title.strip() else build_lut_title(
            intensity_value, lut_size_value
        )
        lut_title = sanitize_title(raw_title)
        lut = generate_lut(model.apply_srgb, lut_size_value, title=lut_title)
        validation = compare_lut_to_preview(
            lut, preview_original, preview_graded, max_samples=VALIDATION_MAX_SAMPLES
        )
        elapsed = time.perf_counter() - started

        result = GenerationResult(
            model=model,
            intensity=intensity_value,
            lut_size=lut_size_value,
            lut=lut,
            preview_original=preview_original,
            preview_graded=preview_graded,
            validation=validation,
            elapsed_seconds=elapsed,
            analyzed_reference=analyzed_reference,
            analyzed_target=analyzed_target,
        )
        self.last_result = result
        logger.info(
            "Generated look: intensity=%.2f size=%d identity=%s elapsed=%.3f s | %s",
            intensity_value,
            lut_size_value,
            model.is_identity,
            elapsed,
            validation.summary_line(),
        )
        return result

    def export_lut(self, path: str | Path) -> ExportResult:
        """Write ``last_result.lut`` to ``path`` and verify the file by reading it back."""
        if self.last_result is None:
            raise PipelineError("No LUT has been generated yet. Click Analyze & Generate first.")
        lut = self.last_result.lut
        validate_lut(lut)
        written = write_cube(lut, path)
        written_path = Path(written)

        reloaded = read_cube_file(written_path)
        info = validate_lut(reloaded)
        max_difference = float(np.max(np.abs(reloaded.data.astype(np.float64) - lut.data.astype(np.float64))))
        if max_difference > _EXPORT_ROUNDTRIP_TOLERANCE:
            raise LUTValidationError(
                "Exported LUT did not round-trip correctly "
                f"(max difference {max_difference:.2e}); the file may be incomplete."
            )
        size_bytes = written_path.stat().st_size
        logger.info(
            "Exported LUT: %s (%d^3 = %d entries, %d bytes, verified round-trip %.2e)",
            written_path,
            info.size,
            info.entries,
            size_bytes,
            max_difference,
        )
        return ExportResult(
            path=written_path,
            size=info.size,
            entries=info.entries,
            file_size_bytes=size_bytes,
            title=info.title,
            verified=True,
        )
