"""Tests for reference/target compatibility warnings (``ai_colorist.core.compatibility``)."""

from __future__ import annotations

import json
from dataclasses import replace

import numpy as np
import pytest

from ai_colorist.core.color_analysis import analyze_image
from ai_colorist.core.compatibility import (
    CompatibilityIssue,
    CompatibilityReport,
    CompatibilityThresholds,
    Severity,
    analyze_compatibility,
)
from helpers import make_image


@pytest.fixture(scope="module")
def reports():
    return {
        mode: analyze_image(make_image(mode=mode), dominant_color_count=3)
        for mode in ("warm", "cool", "colorful", "bright", "dark", "gray", "flat", "low_contrast", "solid_color", "solid_gray")
    }


def codes(report: CompatibilityReport) -> list[str]:
    return [issue.code for issue in report.issues]


def by_code(report: CompatibilityReport) -> dict[str, CompatibilityIssue]:
    result: dict[str, CompatibilityIssue] = {}
    for issue in report.issues:
        result.setdefault(issue.code, issue)
    return result


class TestTypesAndThresholds:
    def test_severity_values(self):
        assert Severity.INFO.value == "info"
        assert Severity.WARNING.value == "warning"
        assert Severity.CRITICAL.value == "critical"

    def test_default_thresholds(self):
        t = CompatibilityThresholds()
        assert t.exposure_warning == 15.0
        assert t.exposure_critical == 35.0
        assert t.contrast_ratio_warning == 1.55
        assert t.contrast_ratio_critical == 2.4
        assert t.saturation_ratio_warning == 2.0
        assert t.clipping_warning == 0.08
        assert t.distribution_ab_info == 8.0
        assert t.distribution_ab_warning == 16.0
        assert t.distribution_l_warning == 22.0
        assert t.grayscale_chroma_median == 1.5
        assert t.small_image_side == 64

    def test_issue_and_report_to_dict(self):
        issue = CompatibilityIssue(code="x", severity=Severity.WARNING, title="T", message="M")
        assert issue.to_dict() == {"code": "x", "severity": "warning", "title": "T", "message": "M"}
        report = CompatibilityReport(status="caution", issues=(issue,), metrics={"a": 1.0})
        assert report.has_warnings is True
        payload = json.loads(json.dumps(report.to_dict()))
        assert payload["status"] == "caution"
        assert payload["issues"][0]["code"] == "x"
        assert CompatibilityReport(status="ok", issues=(), metrics={}).has_warnings is False

    def test_report_is_frozen(self):
        report = CompatibilityReport(status="ok", issues=(), metrics={})
        with pytest.raises(Exception):
            report.status = "poor"  # type: ignore[misc]


class TestMatchingPairs:
    def test_same_image_is_compatible(self, reports):
        report = analyze_compatibility(reports["warm"], reports["warm"])
        assert report.status == "ok"
        assert codes(report) == ["compatible"]
        assert report.has_warnings is False

    def test_solid_colour_pair_is_not_critical_contrast_or_saturation(self, reports):
        # Both images are a single flat colour with identical statistics:
        # zero L* spread and tiny chroma spread must NOT be reported as a
        # critical contrast/saturation mismatch.
        report = analyze_compatibility(reports["solid_color"], reports["solid_color"])
        assert report.status == "ok"
        assert "contrast_mismatch" not in codes(report)
        assert "saturation_mismatch" not in codes(report)
        assert codes(report) == ["compatible"]

    def test_two_different_flat_images_skip_contrast_but_report_exposure(self, reports):
        report = analyze_compatibility(reports["solid_gray"], reports["flat"])
        found = codes(report)
        assert "contrast_mismatch" not in found
        assert "exposure_mismatch" in found

    def test_two_flat_images_skip_contrast_and_saturation(self, reports):
        report = analyze_compatibility(reports["flat"], reports["flat"])
        found = codes(report)
        assert "contrast_mismatch" not in found
        assert "saturation_mismatch" not in found
        assert report.status == "ok"  # only INFO issues

    def test_grayscale_pair_reports_grayscale_info_only(self, reports):
        # Same gray ramp vs itself: both monochrome -> INFO, never warning, and no saturation warn.
        gray = analyze_image(make_image(mode="gray"))
        report = analyze_compatibility(gray, gray)
        assert report.status == "ok"
        found = codes(report)
        assert "grayscale_reference" in found and "grayscale_target" in found
        assert "saturation_mismatch" not in found
        assert "contrast_mismatch" not in found


class TestExposure:
    def test_exposure_direction_and_sign(self, reports):
        report = analyze_compatibility(reports["bright"], reports["dark"])
        issue = by_code(report)["exposure_mismatch"]
        assert issue.severity == Severity.WARNING or issue.severity == Severity.CRITICAL
        delta = report.metrics["mean_luma_delta"]
        assert delta == pytest.approx(reports["bright"].lab.mean[0] - reports["dark"].lab.mean[0])
        assert delta > 35.0
        assert issue.severity == Severity.CRITICAL
        assert "brighter" in issue.message
        assert "clamped" in issue.message
        assert report.status == "poor"

    def test_exposure_warning_band(self, reports):
        # warm vs bright: delta ~ 19.8 -> warning (> 15, <= 35)
        report = analyze_compatibility(reports["warm"], reports["bright"])
        issue = by_code(report)["exposure_mismatch"]
        assert issue.severity == Severity.WARNING
        assert "darker" in issue.message
        assert report.status == "caution"

    def test_exposure_threshold_boundaries(self, reports):
        ref = reports["warm"]
        tgt = reports["warm"]
        # 15.0 exactly is not > 15.0 -> no issue; 15.1 triggers a warning.
        for delta, expect in ((15.0, False), (15.01, True)):
            shifted = replace(
                tgt,
                lab=replace(tgt.lab, mean=(ref.lab.mean[0] + delta, tgt.lab.mean[1], tgt.lab.mean[2])),
            )
            report = analyze_compatibility(ref, shifted)
            assert ("exposure_mismatch" in codes(report)) is expect
            if expect:
                assert by_code(report)["exposure_mismatch"].severity == Severity.WARNING
        # 35.0 exactly stays warning; 35.01 becomes critical.
        for delta, severity in ((35.0, Severity.WARNING), (35.01, Severity.CRITICAL)):
            shifted = replace(
                tgt,
                lab=replace(tgt.lab, mean=(ref.lab.mean[0] + delta, tgt.lab.mean[1], tgt.lab.mean[2])),
            )
            report = analyze_compatibility(ref, shifted)
            assert by_code(report)["exposure_mismatch"].severity == severity

    def test_custom_thresholds_are_respected(self, reports):
        strict = CompatibilityThresholds(exposure_warning=1.0, exposure_critical=2.0, distribution_ab_warning=1000.0)
        report = analyze_compatibility(reports["warm"], reports["bright"], strict)
        assert by_code(report)["exposure_mismatch"].severity == Severity.CRITICAL


class TestContrastAndSaturation:
    def test_contrast_warning_and_critical(self, reports):
        report = analyze_compatibility(reports["warm"], reports["colorful"])
        issue = by_code(report)["contrast_mismatch"]
        assert issue.severity == Severity.WARNING
        assert "much more tonal contrast" in issue.message
        assert report.metrics["luma_scale_ratio"] < 1.0 / 1.55

    def test_contrast_is_skipped_when_both_spreads_are_negligible(self, reports):
        # solid_color has zero spread; flat also has zero spread; even with a
        # hand-tuned massive ratio the check must be suppressed.
        report = analyze_compatibility(reports["solid_color"], reports["flat"])
        assert "contrast_mismatch" not in codes(report)

    def test_contrast_still_applies_when_only_one_is_flat(self, reports):
        report = analyze_compatibility(reports["warm"], reports["flat"])
        issue = by_code(report)["contrast_mismatch"]
        assert issue.severity == Severity.CRITICAL
        assert "much less tonal contrast" in issue.message

    def test_contrast_thresholds_boundary(self, reports):
        ref = reports["warm"]
        tgt = reports["warm"]
        base_ratio = ref.lab.robust_scale[0] / tgt.lab.robust_scale[0]  # 1.0
        for ratio, expected in ((1.55, None), (1.56, Severity.WARNING), (2.4, Severity.WARNING), (2.41, Severity.CRITICAL)):
            scaled = replace(
                tgt,
                lab=replace(
                    tgt.lab,
                    robust_scale=(ref.lab.robust_scale[0] / ratio, tgt.lab.robust_scale[1], tgt.lab.robust_scale[2]),
                ),
            )
            report = analyze_compatibility(ref, scaled)
            issue = by_code(report).get("contrast_mismatch")
            assert (issue.severity if issue else None) == expected, ratio
        # Inverse direction (target has far more contrast than reference).
        report = analyze_compatibility(
            replace(ref, lab=replace(ref.lab, robust_scale=(ref.lab.robust_scale[0] / 2.0, 10.0, 10.0))),
            replace(tgt, lab=replace(tgt.lab, robust_scale=(ref.lab.robust_scale[0], 10.0, 10.0))),
        )
        issue = by_code(report)["contrast_mismatch"]
        assert issue.severity == Severity.WARNING
        assert "much more tonal contrast" in issue.message

    def test_saturation_mismatch_warning(self, reports):
        report = analyze_compatibility(reports["warm"], reports["colorful"])
        # warm chroma 70.4 vs colorful 54.3 -> ratio 1.30, no saturation warning
        assert "saturation_mismatch" not in codes(report)
        # One non-monochrome image is enough for the check to be meaningful.
        report = analyze_compatibility(reports["warm"], reports["solid_gray"])
        issue = by_code(report)["saturation_mismatch"]
        assert issue.severity == Severity.WARNING
        assert "much less saturated than the reference" in issue.message

        report = analyze_compatibility(reports["gray"], reports["warm"])
        issue = by_code(report)["saturation_mismatch"]
        assert issue.severity == Severity.WARNING
        assert "much more saturated than the reference" in issue.message

    def test_saturation_is_skipped_when_both_are_monochrome(self, reports):
        for left, right in (("flat", "flat"), ("flat", "solid_gray"), ("solid_gray", "flat")):
            report = analyze_compatibility(reports[left], reports[right])
            assert "saturation_mismatch" not in codes(report), (left, right)

    def test_saturation_ratio_threshold_boundaries(self, reports):
        ref = reports["warm"]
        tgt = reports["warm"]
        for ratio, expected in ((2.0, False), (2.01, True)):
            scaled = replace(tgt, chroma=replace(tgt.chroma, median=ref.chroma.median / ratio))
            report = analyze_compatibility(ref, scaled)
            issue = by_code(report).get("saturation_mismatch")
            assert (issue is not None) is expected, ratio
            if issue:
                assert issue.severity == Severity.WARNING


class TestClippingAndSize:
    def test_clipping_issues_for_each_image_independently(self):
        reference = np.zeros((100, 100, 3), dtype=np.uint8)
        target = np.full((100, 100, 3), 255, dtype=np.uint8)
        report = analyze_compatibility(analyze_image(reference), analyze_image(target))
        found = by_code(report)
        assert "reference_clipping" in found and "target_clipping" in found
        assert found["reference_clipping"].severity == Severity.WARNING
        assert found["target_clipping"].severity == Severity.WARNING
        assert "100.0%" in found["reference_clipping"].message

    def test_clipping_below_threshold_is_not_reported(self, reports):
        report = analyze_compatibility(reports["warm"], reports["cool"])
        assert "reference_clipping" not in codes(report)
        assert "target_clipping" not in codes(report)
        assert report.metrics["reference_black_fraction"] == 0.0
        assert report.metrics["reference_white_fraction"] == 0.0

    def test_clipping_threshold_is_strict(self):
        image = np.full((100, 100, 3), 128, dtype=np.uint8)
        image[:, :8] = 0  # exactly 8% pure black -> not above 0.08
        report = analyze_compatibility(analyze_image(image), analyze_image(make_image()))
        assert "reference_clipping" not in codes(report)
        image[:, :9] = 0
        report = analyze_compatibility(analyze_image(image), analyze_image(make_image()))
        assert "reference_clipping" in codes(report)

    def test_small_images(self):
        def small(w, h):
            return make_image(w, h, mode="warm")

        # 64 px short side is NOT small (strict <); 63 px is.
        report = analyze_compatibility(analyze_image(small(80, 64)), analyze_image(small(100, 100)))
        assert "small_reference" not in codes(report)
        assert "small_target" not in codes(report)
        report = analyze_compatibility(analyze_image(small(80, 63)), analyze_image(small(63, 63)))
        assert "small_reference" in codes(report)
        assert "small_target" in codes(report)
        issue = by_code(report)["small_reference"]
        assert issue.severity == Severity.WARNING
        assert "80x63" in issue.message


class TestColourDistribution:
    def test_large_distribution_shift_warning(self, reports):
        report = analyze_compatibility(reports["warm"], reports["cool"])
        issue = by_code(report)["large_color_distribution_shift"]
        assert issue.severity == Severity.WARNING
        assert "clamped" in issue.message
        assert max(report.metrics["wasserstein_a"], report.metrics["wasserstein_b"]) > 16.0

    def test_moderate_distribution_shift_is_info(self, reports):
        base = reports["warm"]
        zero = [0.0] * 32
        at_zero = list(zero)
        at_zero[0] = 1.0
        at_two = list(zero)
        at_two[2] = 1.0

        def with_hists(a_hist):
            hist = dict(base.histograms)
            hist["a"] = tuple(a_hist)
            hist["b"] = tuple(at_zero)
            hist["L"] = tuple(at_zero)
            return replace(base, histograms=hist)

        reference = with_hists(at_zero)
        target = with_hists(at_two)
        report = analyze_compatibility(reference, target)
        # 2 bins * (160 / 32) = 10 Lab units -> above info (8), below warning (16)
        assert "color_distribution_shift" in codes(report)
        assert "large_color_distribution_shift" not in codes(report)
        issue = by_code(report)["color_distribution_shift"]
        assert issue.severity == Severity.INFO
        assert "clamped" in issue.message

    def test_distribution_thresholds_boundary(self):
        base = analyze_image(make_image(mode="warm", width=120, height=90))
        # Shift only the histograms used for the distribution checks.
        def with_hists(lab_a, a_hist, b_hist, l_hist=None):
            hist = dict(base.histograms)
            hist["a"] = tuple(a_hist)
            hist["b"] = tuple(b_hist)
            if l_hist is not None:
                hist["L"] = tuple(l_hist)
            return replace(base, histograms=hist)

        def delta_bins(bin_index):
            values = [0.0] * 32
            values[bin_index] = 1.0
            return values

        # bin distance d on a* (range 160, 32 bins) = d * 5.0 units; b* likewise.
        # d = 2 -> 10 units (> 8 info, <= 16 warning).
        target = with_hists("a", delta_bins(2), delta_bins(0), delta_bins(0))
        reference = with_hists("a", delta_bins(0), delta_bins(0), delta_bins(0))
        report = analyze_compatibility(reference, target)
        assert "color_distribution_shift" in codes(report)
        assert "large_color_distribution_shift" not in codes(report)
        # d = 4 -> 20 units (> 16) -> warning.
        target = with_hists("a", delta_bins(4), delta_bins(0), delta_bins(0))
        report = analyze_compatibility(reference, target)
        assert "large_color_distribution_shift" in codes(report)
        # Exactly 16 units (d = 3.2 is impossible with delta bins) -> use 3 bins (15) + ...
        # L*: range 100 / 32 = 3.125 per bin; d = 8 -> 25 units > 22 -> warning.
        target = with_hists("a", delta_bins(0), delta_bins(0), delta_bins(8))
        report = analyze_compatibility(reference, target)
        assert "large_color_distribution_shift" in codes(report)
        assert report.metrics["wasserstein_L"] == pytest.approx(25.0)


class TestMonochromeAndFlat:
    def test_grayscale_info_messages(self, reports):
        report = analyze_compatibility(reports["gray"], reports["warm"])
        ref_issue = by_code(report)["grayscale_reference"]
        assert ref_issue.severity == Severity.INFO
        assert "monochrome" in ref_issue.message
        assert "grayscale_target" not in codes(report)

    def test_flat_or_log_info_mentions_normalisation(self, reports):
        report = analyze_compatibility(reports["warm"], reports["flat"])
        issue = by_code(report)["flat_or_log_target"]
        assert issue.severity == Severity.INFO
        assert "Rec.709" in issue.message
        assert "Log" in issue.message
        report = analyze_compatibility(reports["flat"], reports["warm"])
        assert by_code(report)["flat_or_log_reference"].severity == Severity.INFO

    def test_gray_ramp_has_no_chroma_but_is_not_looks_flat(self, reports):
        # A full-range ramp has strong L* spread -> not flat, yet monochrome.
        report = analyze_compatibility(reports["gray"], reports["gray"])
        assert "flat_or_log_reference" not in codes(report)
        assert "flat_or_log_target" not in codes(report)


class TestStatusAndMetrics:
    def test_status_priority(self, reports):
        # critical dominates warnings
        report = analyze_compatibility(reports["bright"], reports["dark"])
        assert any(i.severity == Severity.CRITICAL for i in report.issues)
        assert report.status == "poor"
        # warnings only
        report = analyze_compatibility(reports["warm"], reports["cool"])
        assert all(i.severity != Severity.CRITICAL for i in report.issues)
        assert any(i.severity == Severity.WARNING for i in report.issues)
        assert report.status == "caution"
        # info only
        report = analyze_compatibility(reports["solid_color"], reports["solid_color"])
        assert all(i.severity == Severity.INFO for i in report.issues)
        assert report.status == "ok"

    def test_metrics_keys_and_finiteness(self, reports):
        report = analyze_compatibility(reports["warm"], reports["cool"])
        expected_keys = {
            "mean_luma_delta",
            "luma_scale_ratio",
            "chroma_median_ratio",
            "wasserstein_L",
            "wasserstein_a",
            "wasserstein_b",
            "histogram_intersection_L",
            "histogram_intersection_a",
            "histogram_intersection_b",
            "reference_black_fraction",
            "reference_white_fraction",
            "target_black_fraction",
            "target_white_fraction",
        }
        assert set(report.metrics) == expected_keys
        assert all(isinstance(v, float) and np.isfinite(v) for v in report.metrics.values())

    def test_metrics_are_finite_even_for_flat_and_monochrome_pairs(self, reports):
        for left in ("flat", "solid_gray", "gray"):
            for right in ("flat", "solid_gray", "gray"):
                report = analyze_compatibility(reports[left], reports[right])
                assert all(np.isfinite(v) for v in report.metrics.values()), (left, right)
                assert report.metrics["luma_scale_ratio"] >= 0.0
                assert report.metrics["chroma_median_ratio"] >= 0.0

    def test_issue_severities_are_valid(self, reports):
        for left in reports:
            for right in reports:
                report = analyze_compatibility(reports[left], reports[right])
                for issue in report.issues:
                    assert isinstance(issue.severity, Severity)
                    assert issue.code and issue.title and issue.message
                if "compatible" in codes(report):
                    assert codes(report) == ["compatible"]

    def test_deterministic(self, reports):
        first = analyze_compatibility(reports["warm"], reports["cool"]).to_dict()
        second = analyze_compatibility(reports["warm"], reports["cool"]).to_dict()
        assert first == second
