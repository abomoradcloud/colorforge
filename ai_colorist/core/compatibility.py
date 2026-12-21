"""Reference/target compatibility checks and user-facing grading warnings.

Pure functions over two :class:`ImageAnalysisReport` objects.  The report is
shown in the UI *before* the user commits to a look, so that mismatched
exposure, clipping, monochrome sources, flat/Log-like inputs and strongly
different colour distributions are surfaced explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from ai_colorist.core.color_analysis import (
    A_RANGE,
    B_RANGE,
    L_RANGE,
    ImageAnalysisReport,
    histogram_intersection,
    wasserstein_1d,
)


# Below this robust L* spread an image is effectively flat, so the ratio between two
# such spreads is not a meaningful contrast mismatch (see analyze_compatibility).
_MIN_MEANINGFUL_LUMA_SPREAD = 1.0


class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


@dataclass(frozen=True)
class CompatibilityThresholds:
    """Thresholds for the compatibility checks (defaults are product tuned)."""

    exposure_warning: float = 15.0  # |mean L* difference|
    exposure_critical: float = 35.0
    contrast_ratio_warning: float = 1.55  # robust L* sigma ratio outside [1/x, x]
    contrast_ratio_critical: float = 2.4
    saturation_ratio_warning: float = 2.0  # chroma median ratio outside [1/x, x]
    clipping_warning: float = 0.08  # pure black or pure white fraction
    distribution_ab_info: float = 8.0  # Wasserstein-1 on a* or b* (Lab units)
    distribution_ab_warning: float = 16.0
    distribution_l_warning: float = 22.0
    grayscale_chroma_median: float = 1.5
    small_image_side: int = 64


@dataclass(frozen=True)
class CompatibilityIssue:
    """One finding.  ``code`` is a stable machine-readable identifier."""

    code: str
    severity: Severity
    title: str
    message: str

    def to_dict(self) -> dict[str, str]:
        severity = (
            self.severity.value
            if isinstance(self.severity, Severity)
            else str(self.severity)
        )
        return {
            "code": str(self.code),
            "severity": severity,
            "title": str(self.title),
            "message": str(self.message),
        }


@dataclass(frozen=True)
class CompatibilityReport:
    """Result of comparing a reference and a target analysis.

    ``status`` is ``"ok"`` (no warnings/criticals), ``"caution"`` (at least one
    WARNING) or ``"poor"`` (at least one CRITICAL).
    """

    status: str
    issues: tuple[CompatibilityIssue, ...]
    metrics: dict[str, float]

    @property
    def has_warnings(self) -> bool:
        return self.status != "ok"

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": str(self.status),
            "issues": [issue.to_dict() for issue in self.issues],
            "metrics": {str(key): float(value) for key, value in self.metrics.items()},
        }


def analyze_compatibility(
    reference: ImageAnalysisReport,
    target: ImageAnalysisReport,
    thresholds: CompatibilityThresholds | None = None,
) -> CompatibilityReport:
    """Compare reference and target analyses and produce issues + metrics.

    Implemented checks (codes)
    --------------------------
    * ``exposure_mismatch`` - |mean L* difference| > warning / critical threshold.
      The message must explain that luminance transfer is clamped for safety.
    * ``contrast_mismatch`` - robust L* sigma ratio outside the warning / critical band.
      Skipped when both images have negligible L* spread (both < 1.0 L*): comparing two
      essentially flat images must not be reported as a contrast mismatch.
    * ``saturation_mismatch`` - chroma median ratio outside [1/x, x] for the warning threshold.
      Skipped when both images are essentially monochrome (both below the grayscale threshold).
    * ``reference_clipping`` / ``target_clipping`` - black_fraction or white_fraction
      exceeds ``clipping_warning``.  When both images clip, emit one issue per image.
    * ``small_reference`` / ``small_target`` - image's shorter side < ``small_image_side``.
    * ``grayscale_reference`` / ``grayscale_target`` - chroma median < threshold (INFO).
    * ``flat_or_log_reference`` / ``flat_or_log_target`` - report.looks_flat (INFO):
      mention that Log footage must be normalised to Rec.709 before applying the LUT.
    * ``color_distribution_shift`` (INFO) / ``large_color_distribution_shift`` (WARNING) -
      Wasserstein-1 distance on a* or b* above the info / warning thresholds, or
      L* distance above ``distribution_l_warning``.  Message: content differs
      strongly, global transfer is clamped for stability.
    * ``compatible`` (INFO) - emitted only when no other issue was found.

    Metrics (all finite floats): ``mean_luma_delta`` (reference - target),
    ``luma_scale_ratio``, ``chroma_median_ratio``, ``wasserstein_L``,
    ``wasserstein_a``, ``wasserstein_b``, ``histogram_intersection_L``,
    ``histogram_intersection_a``, ``histogram_intersection_b``,
    ``reference_black_fraction``, ``reference_white_fraction``,
    ``target_black_fraction``, ``target_white_fraction``.

    Ratios use safe floors so that zero-variance / greyscale inputs never
    produce ``inf`` or ``nan``.
    """
    t = thresholds if thresholds is not None else CompatibilityThresholds()

    # --- Metrics (always finite) ---------------------------------------------
    mean_luma_delta = float(reference.lab.mean[0] - target.lab.mean[0])
    luma_scale_ratio = float(
        reference.lab.robust_scale[0] / max(float(target.lab.robust_scale[0]), 0.1)
    )
    chroma_median_ratio = float(
        reference.chroma.median / max(float(target.chroma.median), 0.1)
    )
    wasserstein_L = float(
        wasserstein_1d(reference.histograms["L"], target.histograms["L"], L_RANGE)
    )
    wasserstein_a = float(
        wasserstein_1d(reference.histograms["a"], target.histograms["a"], A_RANGE)
    )
    wasserstein_b = float(
        wasserstein_1d(reference.histograms["b"], target.histograms["b"], B_RANGE)
    )
    hist_intersection_L = float(
        histogram_intersection(reference.histograms["L"], target.histograms["L"])
    )
    hist_intersection_a = float(
        histogram_intersection(reference.histograms["a"], target.histograms["a"])
    )
    hist_intersection_b = float(
        histogram_intersection(reference.histograms["b"], target.histograms["b"])
    )
    ref_black = float(reference.clipping.black_fraction)
    ref_white = float(reference.clipping.white_fraction)
    tgt_black = float(target.clipping.black_fraction)
    tgt_white = float(target.clipping.white_fraction)

    metrics: dict[str, float] = {
        "mean_luma_delta": mean_luma_delta,
        "luma_scale_ratio": luma_scale_ratio,
        "chroma_median_ratio": chroma_median_ratio,
        "wasserstein_L": wasserstein_L,
        "wasserstein_a": wasserstein_a,
        "wasserstein_b": wasserstein_b,
        "histogram_intersection_L": hist_intersection_L,
        "histogram_intersection_a": hist_intersection_a,
        "histogram_intersection_b": hist_intersection_b,
        "reference_black_fraction": ref_black,
        "reference_white_fraction": ref_white,
        "target_black_fraction": tgt_black,
        "target_white_fraction": tgt_white,
    }

    issues: list[CompatibilityIssue] = []

    # --- 1. Exposure / mean luminance mismatch -------------------------------
    abs_luma_delta = abs(mean_luma_delta)
    if abs_luma_delta > float(t.exposure_warning):
        severity = (
            Severity.CRITICAL
            if abs_luma_delta > float(t.exposure_critical)
            else Severity.WARNING
        )
        direction = "brighter" if mean_luma_delta > 0.0 else "darker"
        issues.append(
            CompatibilityIssue(
                code="exposure_mismatch",
                severity=severity,
                title="Exposure mismatch",
                message=(
                    f"The reference is {abs_luma_delta:.1f} L* units {direction} than the "
                    f"target (mean L* difference {mean_luma_delta:+.1f}). Luminance transfer "
                    "is clamped and limited to protect the target's exposure, so the look "
                    "will not fully match the reference brightness."
                ),
            )
        )

    # --- 2. Contrast / tonal spread mismatch ---------------------------------
    contrast_warn_hi = float(t.contrast_ratio_warning)
    contrast_warn_lo = (
        1.0 / contrast_warn_hi if contrast_warn_hi > 0.0 else float("inf")
    )
    contrast_crit_hi = float(t.contrast_ratio_critical)
    contrast_crit_lo = (
        1.0 / contrast_crit_hi if contrast_crit_hi > 0.0 else float("inf")
    )
    # Degenerate pairs: two essentially flat images have no meaningful contrast
    # ratio, and two essentially monochrome images have no meaningful saturation
    # ratio.  Without these guards a solid-colour pair would be reported as a
    # CRITICAL contrast mismatch simply because both spreads are near zero.
    reference_luma_spread = float(reference.lab.robust_scale[0])
    target_luma_spread = float(target.lab.robust_scale[0])
    contrast_is_meaningful = max(reference_luma_spread, target_luma_spread) >= _MIN_MEANINGFUL_LUMA_SPREAD
    if contrast_is_meaningful and (
        luma_scale_ratio > contrast_warn_hi or luma_scale_ratio < contrast_warn_lo
    ):
        severity = (
            Severity.CRITICAL
            if (
                luma_scale_ratio > contrast_crit_hi
                or luma_scale_ratio < contrast_crit_lo
            )
            else Severity.WARNING
        )
        if luma_scale_ratio > 1.0:
            comparison = "much less tonal contrast than the reference"
        else:
            comparison = "much more tonal contrast than the reference"
        issues.append(
            CompatibilityIssue(
                code="contrast_mismatch",
                severity=severity,
                title="Contrast mismatch",
                message=(
                    f"The target has {comparison} (robust L* spread ratio "
                    f"{luma_scale_ratio:.2f}x). The contrast transfer is clamped to avoid "
                    "over-stretching or flattening the target."
                ),
            )
        )

    # --- 3. Saturation / chroma level mismatch -------------------------------
    saturation_warn = float(t.saturation_ratio_warning)
    saturation_warn_lo = (
        1.0 / saturation_warn if saturation_warn > 0.0 else float("inf")
    )
    reference_chroma_level = float(reference.chroma.median)
    target_chroma_level = float(target.chroma.median)
    saturation_is_meaningful = max(reference_chroma_level, target_chroma_level) >= float(
        t.grayscale_chroma_median
    )
    if saturation_is_meaningful and (
        chroma_median_ratio > saturation_warn
        or chroma_median_ratio < saturation_warn_lo
    ):
        if chroma_median_ratio > 1.0:
            comparison = "much less saturated than the reference"
        else:
            comparison = "much more saturated than the reference"
        issues.append(
            CompatibilityIssue(
                code="saturation_mismatch",
                severity=Severity.WARNING,
                title="Saturation mismatch",
                message=(
                    f"The target is {comparison} (median chroma ratio "
                    f"{chroma_median_ratio:.2f}x). Saturation transfer will be limited to "
                    "keep the result natural."
                ),
            )
        )

    # --- 4. Heavy clipping in either image -----------------------------------
    for side, label, report, code in (
        ("reference", "Reference", reference, "reference_clipping"),
        ("target", "Target", target, "target_clipping"),
    ):
        black_fraction = float(report.clipping.black_fraction)
        white_fraction = float(report.clipping.white_fraction)
        if (
            black_fraction > float(t.clipping_warning)
            or white_fraction > float(t.clipping_warning)
        ):
            issues.append(
                CompatibilityIssue(
                    code=code,
                    severity=Severity.WARNING,
                    title=f"{label} is heavily clipped",
                    message=(
                        f"{label} has {black_fraction * 100.0:.1f}% crushed black and "
                        f"{white_fraction * 100.0:.1f}% blown-out white pixels. Look "
                        "estimation and colour transfer may be less reliable on clipped "
                        "areas."
                    ),
                )
            )

    # --- 5. Very small images -------------------------------------------------
    for side, label, report, code in (
        ("reference", "Reference", reference, "small_reference"),
        ("target", "Target", target, "small_target"),
    ):
        width = int(report.width)
        height = int(report.height)
        short_side = min(width, height)
        if short_side < int(t.small_image_side):
            issues.append(
                CompatibilityIssue(
                    code=code,
                    severity=Severity.WARNING,
                    title=f"{label} image is very small",
                    message=(
                        f"The {side} image is {width}x{height} pixels (shorter side "
                        f"{short_side} px, below {int(t.small_image_side)} px). Use a "
                        "larger image for more stable statistics."
                    ),
                )
            )

    # --- 6. Essentially monochrome inputs ------------------------------------
    if float(reference.chroma.median) < float(t.grayscale_chroma_median):
        issues.append(
            CompatibilityIssue(
                code="grayscale_reference",
                severity=Severity.INFO,
                title="Reference is essentially monochrome",
                message=(
                    "The reference is essentially monochrome (very low chroma), so its "
                    "hue tendencies are limited; colour tint shifts still apply."
                ),
            )
        )
    if float(target.chroma.median) < float(t.grayscale_chroma_median):
        issues.append(
            CompatibilityIssue(
                code="grayscale_target",
                severity=Severity.INFO,
                title="Target is essentially monochrome",
                message=(
                    "The target is essentially monochrome (very low chroma); the look can "
                    "add a colour tint but cannot create colour variation from the target."
                ),
            )
        )

    # --- 7. Flat / washed-out / Log-like inputs ------------------------------
    if bool(reference.looks_flat):
        issues.append(
            CompatibilityIssue(
                code="flat_or_log_reference",
                severity=Severity.INFO,
                title="Reference looks flat or Log-like",
                message=(
                    "The reference looks flat/low-contrast (washed-out, Log-like). If it "
                    "is Log footage, it must be normalised to Rec.709 before applying the "
                    "LUT; otherwise the generated look may be misleading."
                ),
            )
        )
    if bool(target.looks_flat):
        issues.append(
            CompatibilityIssue(
                code="flat_or_log_target",
                severity=Severity.INFO,
                title="Target looks flat or Log-like",
                message=(
                    "The target looks flat/low-contrast (washed-out, Log-like). If it is "
                    "Log footage, it must be normalised to Rec.709 before applying the LUT; "
                    "otherwise the generated look may be misleading."
                ),
            )
        )

    # --- 8. Colour distribution shift ----------------------------------------
    distribution_ab = max(wasserstein_a, wasserstein_b)
    if (
        distribution_ab > float(t.distribution_ab_warning)
        or wasserstein_L > float(t.distribution_l_warning)
    ):
        issues.append(
            CompatibilityIssue(
                code="large_color_distribution_shift",
                severity=Severity.WARNING,
                title="Large colour distribution gap",
                message=(
                    "The colour distributions of reference and target differ strongly "
                    "(different content or lighting). The global transfer is clamped for "
                    "stability."
                ),
            )
        )
    elif distribution_ab > float(t.distribution_ab_info):
        issues.append(
            CompatibilityIssue(
                code="color_distribution_shift",
                severity=Severity.INFO,
                title="Colour distribution gap",
                message=(
                    "The colour distributions of reference and target differ (different "
                    "content or lighting). The global transfer is clamped for stability."
                ),
            )
        )

    # --- 9. Clean bill of health ----------------------------------------------
    if not issues:
        issues.append(
            CompatibilityIssue(
                code="compatible",
                severity=Severity.INFO,
                title="Compatible",
                message=(
                    "The reference and target are well matched for a global look transfer."
                ),
            )
        )

    # --- Status ----------------------------------------------------------------
    if any(issue.severity == Severity.CRITICAL for issue in issues):
        status = "poor"
    elif any(issue.severity == Severity.WARNING for issue in issues):
        status = "caution"
    else:
        status = "ok"

    return CompatibilityReport(status=status, issues=tuple(issues), metrics=metrics)
