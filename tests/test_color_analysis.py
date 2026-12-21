"""Tests for image analysis statistics (``ai_colorist.core.color_analysis``)."""

from __future__ import annotations

import json
import math

import numpy as np
import pytest

from ai_colorist.core.color_analysis import (
    A_RANGE,
    B_RANGE,
    DOMINANT_COLOR_COUNT,
    HISTOGRAM_BINS,
    L_RANGE,
    analyze_image,
    find_dominant_colors,
    histogram_intersection,
    wasserstein_1d,
)
from ai_colorist.utils.errors import AnalysisError
from helpers import delta_histogram, make_image


@pytest.fixture(scope="module")
def warm_report():
    return analyze_image(make_image(mode="warm"))


class TestReportStructure:
    def test_basic_fields_and_dimensions(self, warm_report):
        assert warm_report.width == 160
        assert warm_report.height == 120
        assert warm_report.sample_count == 160 * 120
        assert len(warm_report.rgb_channels) == 3
        for channel in warm_report.rgb_channels:
            assert channel.minimum >= 0.0
            assert channel.maximum <= 255.0
            assert channel.minimum <= channel.mean <= channel.maximum
            assert channel.std >= 0.0

    def test_all_lab_statistics_are_finite(self, warm_report):
        for label in ("mean", "std", "median", "mad", "robust_scale"):
            values = getattr(warm_report.lab, label)
            assert len(values) == 3
            assert all(math.isfinite(v) for v in values)
        for channel_percentiles in warm_report.lab.percentiles:
            assert len(channel_percentiles) == 7
            assert list(channel_percentiles) == sorted(channel_percentiles)
        for channel in range(3):
            assert warm_report.lab.robust_scale[channel] == pytest.approx(
                1.4826 * warm_report.lab.mad[channel], rel=1e-12, abs=1e-12
            )

    def test_chroma_fields(self, warm_report):
        c = warm_report.chroma
        assert 0.0 <= c.median <= c.p90 <= c.p99
        assert c.robust_scale == pytest.approx(1.4826 * c.mad, abs=1e-12)
        assert c.mean >= 0.0 and c.std >= 0.0

    def test_histograms_cover_l_a_b_and_sum_to_one(self, warm_report):
        assert set(warm_report.histograms) == {"L", "a", "b"}
        for name, hist in warm_report.histograms.items():
            assert len(hist) == HISTOGRAM_BINS
            assert all(0.0 <= value <= 1.0 for value in hist)
            assert sum(hist) == pytest.approx(1.0, abs=1e-9), name

    def test_dominant_colours_are_valid_and_sorted(self, warm_report):
        dominant = warm_report.dominant_colors
        assert 1 <= len(dominant) <= DOMINANT_COLOR_COUNT
        assert [c.weight for c in dominant] == sorted((c.weight for c in dominant), reverse=True)
        assert sum(c.weight for c in dominant) == pytest.approx(1.0, abs=1e-9)
        for colour in dominant:
            assert len(colour.hex) == 7 and colour.hex.startswith("#")
            assert all(0 <= component <= 255 for component in colour.srgb)
            int(colour.hex[1:], 16)

    def test_to_dict_is_json_serialisable(self, warm_report):
        payload = json.loads(json.dumps(warm_report.to_dict()))
        assert payload["width"] == 160
        assert set(payload["histograms"]) == {"L", "a", "b"}
        assert len(payload["tone_zones"]) == 3

    def test_analysis_is_deterministic(self, warm_report):
        again = analyze_image(make_image(mode="warm"))
        assert again.to_dict() == warm_report.to_dict()


class TestToneZonesAndClipping:
    def test_tone_zones_split_into_three_bands(self):
        # Three equal vertical stripes at roughly L* 10, 53 and 91.
        stripes = np.empty((40, 90, 3), dtype=np.uint8)
        stripes[:, :30] = 30
        stripes[:, 30:60] = 128
        stripes[:, 60:] = 230
        report = analyze_image(stripes, dominant_color_count=2)
        shadows, midtones, highlights = report.tone_zones
        assert [zone.name for zone in report.tone_zones] == ["shadows", "midtones", "highlights"]
        assert shadows.fraction == pytest.approx(1 / 3, abs=1e-6)
        assert midtones.fraction == pytest.approx(1 / 3, abs=1e-6)
        assert highlights.fraction == pytest.approx(1 / 3, abs=1e-6)
        for zone in report.tone_zones:
            assert zone.mean_lab is not None and len(zone.mean_lab) == 3
            assert zone.mean_chroma is not None
        assert shadows.mean_lab[0] < midtones.mean_lab[0] < highlights.mean_lab[0]

    def test_empty_zones_report_none_means(self):
        dark = np.full((20, 20, 3), 20, dtype=np.uint8)
        report = analyze_image(dark)
        shadows, midtones, highlights = report.tone_zones
        assert shadows.fraction == 1.0
        assert midtones.fraction == 0.0 and highlights.fraction == 0.0
        assert midtones.mean_lab is None and midtones.mean_chroma is None
        assert highlights.mean_lab is None and highlights.mean_chroma is None
        assert sum(zone.fraction for zone in report.tone_zones) == pytest.approx(1.0)

    def test_clipping_fractions(self):
        image = np.zeros((20, 20, 3), dtype=np.uint8)
        image[:, 10:] = 255
        report = analyze_image(image)
        clip = report.clipping
        assert clip.black_fraction == pytest.approx(0.5)
        assert clip.white_fraction == pytest.approx(0.5)
        assert clip.shadow_clip_fraction == pytest.approx(0.5)
        assert clip.highlight_clip_fraction == pytest.approx(0.5)

    def test_partial_channel_clipping_counts_as_shadow_or_highlight_clip(self):
        image = np.full((10, 10, 3), 128, dtype=np.uint8)
        image[:, :5, 0] = 0  # only red is crushed in half of the image
        report = analyze_image(image)
        assert report.clipping.shadow_clip_fraction == pytest.approx(0.5)
        assert report.clipping.black_fraction == 0.0
        assert report.clipping.highlight_clip_fraction == 0.0

    def test_no_clipping_in_midtones(self, warm_report):
        assert warm_report.clipping.black_fraction == 0.0
        assert warm_report.clipping.white_fraction == 0.0


class TestFlatHeuristic:
    def test_flat_solid_image_looks_flat(self):
        report = analyze_image(make_image(mode="flat"))
        assert report.looks_flat is True
        assert report.lab.std[0] == pytest.approx(0.0, abs=1e-9)
        assert report.chroma.p90 == pytest.approx(0.0, abs=1e-3)

    def test_low_contrast_image_looks_flat(self):
        assert analyze_image(make_image(mode="low_contrast")).looks_flat is True

    def test_colourful_image_is_not_flat(self, warm_report):
        assert warm_report.looks_flat is False
        assert analyze_image(make_image(mode="colorful")).looks_flat is False


class TestDownscalingAndSampling:
    def test_large_image_is_downscaled_for_analysis_but_original_size_kept(self):
        big = make_image(300, 150, mode="colorful")
        report = analyze_image(big, max_dim=100)
        assert report.width == 300 and report.height == 150
        assert report.sample_count == 100 * 50

    def test_image_within_max_dim_is_not_resized(self):
        rgb = make_image(64, 48)
        report = analyze_image(rgb, max_dim=1024)
        assert report.sample_count == 64 * 48

    def test_single_colour_images_have_one_dominant_colour(self):
        report = analyze_image(make_image(mode="solid_color"), dominant_color_count=5)
        assert len(report.dominant_colors) == 1
        colour = report.dominant_colors[0]
        assert colour.hex == "#c83c28"
        assert colour.weight == pytest.approx(1.0)
        assert colour.srgb == (200, 60, 40)


class TestDominantColours:
    def test_two_colour_quadrants_recover_weights_and_colours(self):
        image = np.zeros((40, 80, 3), dtype=np.uint8)
        image[:, :60] = (220, 40, 30)  # 75 %
        image[:, 60:] = (20, 60, 210)  # 25 %
        report = analyze_image(image, dominant_color_count=3)
        dominant = report.dominant_colors
        assert len(dominant) == 2
        assert dominant[0].weight == pytest.approx(0.75, abs=1e-6)
        assert dominant[1].weight == pytest.approx(0.25, abs=1e-6)
        for got, expected in zip(dominant, [(220, 40, 30), (20, 60, 210)]):
            assert np.max(np.abs(np.asarray(got.srgb) - np.asarray(expected))) <= 3

    def test_find_dominant_colors_empty_and_invalid(self):
        assert find_dominant_colors(np.empty((0, 3))) == ()
        assert find_dominant_colors(np.zeros((4, 3)), k=0) == ()
        with pytest.raises(ValueError):
            find_dominant_colors(np.zeros((4, 2)))
        with pytest.raises(ValueError):
            find_dominant_colors(np.zeros(3))

    def test_find_dominant_colors_ignores_non_finite_rows(self):
        points = np.array([[50.0, 0.0, 0.0], [np.nan, 0.0, 0.0], [50.0, 0.0, 0.0]])
        colours = find_dominant_colors(points, k=2)
        assert len(colours) == 1
        assert colours[0].weight == pytest.approx(1.0)


class TestHistogramMetrics:
    def test_wasserstein_identical_is_zero(self):
        hist = delta_histogram(32, 5)
        assert wasserstein_1d(hist, hist, L_RANGE) == pytest.approx(0.0)

    def test_wasserstein_shift_matches_bin_distance(self):
        a = delta_histogram(32, 2)
        b = delta_histogram(32, 5)
        # 3 bins * (100 / 32) L* units
        assert wasserstein_1d(a, b, L_RANGE) == pytest.approx(3 * 100.0 / 32.0)
        # Symmetric and scaled by range width.
        assert wasserstein_1d(b, a, L_RANGE) == pytest.approx(3 * 100.0 / 32.0)
        assert wasserstein_1d(a, b, A_RANGE) == pytest.approx(3 * 160.0 / 32.0)

    def test_histogram_intersection(self):
        a = delta_histogram(32, 1)
        assert histogram_intersection(a, a) == pytest.approx(1.0)
        assert histogram_intersection(a, delta_histogram(32, 2)) == pytest.approx(0.0)
        mixed = np.array([0.5, 0.5, 0.0, 0.0])
        other = np.array([0.25, 0.25, 0.25, 0.25])
        assert histogram_intersection(mixed, other) == pytest.approx(0.5)

    def test_histogram_functions_normalise_and_validate(self):
        unnormalised = np.array([2.0, 2.0, 0.0, 0.0])
        other = np.array([1.0, 1.0, 0.0, 0.0])
        assert histogram_intersection(unnormalised, other) == pytest.approx(1.0)
        assert wasserstein_1d(other, other, B_RANGE) == pytest.approx(0.0)
        with pytest.raises(ValueError):
            wasserstein_1d(np.zeros(0), other, B_RANGE)
        with pytest.raises(ValueError):
            wasserstein_1d(np.array([-1.0, 2.0]), other[:2], B_RANGE)
        with pytest.raises(ValueError):
            wasserstein_1d(np.zeros(3), np.zeros(3), B_RANGE)  # zero mass
        with pytest.raises(ValueError):
            wasserstein_1d(other, other[:3], B_RANGE)  # mismatched bins
        with pytest.raises(ValueError):
            wasserstein_1d(other, other, (5.0, 5.0))  # empty range


class TestAnalysisErrors:
    @pytest.mark.parametrize(
        "bad",
        [
            "not an array",
            np.zeros((10, 10, 3), dtype=np.float32),
            np.zeros((10, 10), dtype=np.uint8),
            np.zeros((10, 10, 4), dtype=np.uint8),
            np.zeros((0, 10, 3), dtype=np.uint8),
        ],
    )
    def test_invalid_inputs_raise_analysis_error(self, bad):
        with pytest.raises(AnalysisError):
            analyze_image(bad)

    def test_invalid_max_dim_raises(self):
        with pytest.raises(AnalysisError):
            analyze_image(make_image(16, 16), max_dim=0)
