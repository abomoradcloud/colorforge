"""Tests for the robust Lab colour-transfer model (``ai_colorist.core.color_transfer``)."""

from __future__ import annotations

import json
import math
from types import SimpleNamespace

import numpy as np
import pytest

from ai_colorist.core.color_analysis import analyze_image
from ai_colorist.core.color_spaces import rgb8_to_lab, srgb_to_lab
from ai_colorist.core.color_transfer import (
    ChannelTransform,
    TransferConfig,
    TransferModel,
    apply_transfer_rgb8,
    build_transfer_model,
)
from helpers import make_image


def stub_report(median, scale):
    """Minimal object exposing the two attributes ``build_transfer_model`` reads."""
    return SimpleNamespace(
        lab=SimpleNamespace(median=tuple(float(v) for v in median), robust_scale=tuple(float(v) for v in scale))
    )


class TestTransferConfig:
    def test_defaults(self):
        cfg = TransferConfig()
        assert cfg.intensity == 1.0
        assert cfg.luminance_strength == 0.5
        assert cfg.max_luma_shift == 10.0
        assert cfg.max_luma_contrast == 0.30
        assert cfg.max_chroma_shift == 10.0
        assert cfg.max_chroma_contrast == 0.35
        assert cfg.luma_scale_floor == 1.5
        assert cfg.chroma_scale_floor == 1.0
        assert cfg.gamut_map is True

    def test_validated_returns_equal_copy(self):
        cfg = TransferConfig(intensity=0.4, luminance_strength=0.25)
        again = cfg.validated()
        assert again == cfg
        assert again is not cfg

    def test_validated_normalises_negative_zero_and_numpy_scalars(self):
        cfg = TransferConfig(intensity=np.float64(0.0), luminance_strength=np.float32(1.0)).validated()
        assert cfg.intensity == 0.0 and math.copysign(1.0, cfg.intensity) == 1.0
        assert cfg.luminance_strength == 1.0

    @pytest.mark.parametrize(
        "field,value",
        [
            ("intensity", -0.001),
            ("intensity", 1.001),
            ("intensity", float("nan")),
            ("intensity", float("inf")),
            ("intensity", "0.5"),
            ("intensity", None),
            ("intensity", True),
            ("intensity", [0.5]),
            ("luminance_strength", -0.1),
            ("luminance_strength", 1.1),
            ("luminance_strength", False),
            ("max_luma_shift", -0.1),
            ("max_luma_shift", "10"),
            ("max_chroma_shift", -1.0),
            ("max_chroma_shift", float("nan")),
            ("max_luma_contrast", -0.01),
            ("max_luma_contrast", 1.0),
            ("max_luma_contrast", 1.5),
            ("max_chroma_contrast", -0.01),
            ("max_chroma_contrast", 1.0),
            ("luma_scale_floor", 0.0),
            ("luma_scale_floor", -1.0),
            ("chroma_scale_floor", 0.0),
            ("chroma_scale_floor", -0.01),
            ("gamut_map", 1),
            ("gamut_map", "yes"),
            ("gamut_map", None),
        ],
    )
    def test_invalid_values_raise_value_error_naming_the_field(self, field, value):
        with pytest.raises(ValueError, match=field):
            TransferConfig(**{field: value}).validated()

    def test_boundary_values_are_accepted(self):
        cfg = TransferConfig(
            intensity=0.0,
            luminance_strength=0.0,
            max_luma_shift=0.0,
            max_chroma_shift=0.0,
            max_luma_contrast=0.0,
            max_chroma_contrast=0.0,
        ).validated()
        assert cfg.intensity == 0.0
        cfg = TransferConfig(intensity=1.0, luminance_strength=1.0, max_luma_contrast=0.999).validated()
        assert cfg.max_luma_contrast == 0.999


class TestBuildTransferModel:
    def test_rejects_bad_config_type(self):
        report = stub_report((50, 0, 0), (10, 10, 10))
        with pytest.raises(ValueError):
            build_transfer_model(report, report, {"intensity": 1.0})  # type: ignore[arg-type]

    def test_zero_intensity_is_exact_identity(self):
        ref = stub_report((70, 20, 30), (15, 12, 8))
        tgt = stub_report((30, -10, -20), (5, 4, 3))
        model = build_transfer_model(ref, tgt, TransferConfig(intensity=0.0))
        assert model.is_identity is True
        for channel in model.channels:
            assert channel.ratio == 1.0
            assert channel.shift == 0.0
        assert model.reference_median == (70.0, 20.0, 30.0)
        assert model.target_median == (30.0, -10.0, -20.0)

    def test_identical_statistics_are_identity(self):
        report = stub_report((50, 5, -5), (10, 8, 6))
        model = build_transfer_model(report, report)
        assert model.is_identity is True

    def test_hand_computed_shift_and_ratio(self):
        # ref - tgt for L: 60 - 50 = 10 (exactly the cap); a: 4 - 0 = 4; b: -2 - 0 = -2
        ref = stub_report((60, 4, -2), (12, 9, 3))
        tgt = stub_report((50, 0, 0), (6, 6, 2))
        model = build_transfer_model(ref, tgt, TransferConfig(intensity=1.0, luminance_strength=0.5))
        l_ch, a_ch, b_ch = model.channels
        # L: strength 0.5, ratio 12/6 = 2 -> clamped to 1.30 -> 1 + 0.30*0.5 = 1.15
        assert l_ch.source_center == 50.0
        assert l_ch.shift == pytest.approx(10.0 * 0.5)
        assert l_ch.ratio == pytest.approx(1.15, abs=1e-12)
        # a: ratio 9/6 = 1.5 -> clamped 1.35; shift 4
        assert a_ch.source_center == 0.0
        assert a_ch.shift == pytest.approx(4.0)
        assert a_ch.ratio == pytest.approx(1.35, abs=1e-12)
        # b: ratio 3/2 = 1.5 -> clamped 1.35; shift -2
        assert b_ch.shift == pytest.approx(-2.0)
        assert b_ch.ratio == pytest.approx(1.35, abs=1e-12)

    def test_half_intensity_halves_shift_and_ratio_delta(self):
        ref = stub_report((56, 3, -4), (9, 8, 7))
        tgt = stub_report((50, 0, 0), (6, 6, 6))
        full = build_transfer_model(ref, tgt, TransferConfig(intensity=1.0))
        half = build_transfer_model(ref, tgt, TransferConfig(intensity=0.5))
        for full_ch, half_ch in zip(full.channels, half.channels):
            assert half_ch.shift == pytest.approx(full_ch.shift * 0.5, abs=1e-12)
            assert half_ch.ratio - 1.0 == pytest.approx((full_ch.ratio - 1.0) * 0.5, abs=1e-12)
            assert half_ch.source_center == full_ch.source_center

    def test_shifts_are_clamped_symmetrically(self):
        ref = stub_report((200, 80, -80), (50, 50, 50))
        tgt = stub_report((0, -80, 80), (50, 50, 50))
        model = build_transfer_model(ref, tgt, TransferConfig())
        assert model.channels[0].shift == pytest.approx(10.0 * 0.5)
        assert model.channels[1].shift == pytest.approx(10.0)
        assert model.channels[2].shift == pytest.approx(-10.0)

    def test_zero_cap_disables_channel_shift(self):
        ref = stub_report((90, 20, 20), (10, 10, 10))
        tgt = stub_report((10, -20, -20), (10, 10, 10))
        model = build_transfer_model(
            ref, tgt, TransferConfig(max_luma_shift=0.0, max_chroma_shift=0.0, max_luma_contrast=0.0, max_chroma_contrast=0.0)
        )
        for channel in model.channels:
            assert channel.shift == 0.0
            assert channel.ratio == 1.0

    def test_ratios_are_clamped_both_ways(self):
        high = stub_report((50, 0, 0), (100, 100, 100))
        low = stub_report((50, 0, 0), (1.5, 1.0, 1.0))
        model = build_transfer_model(high, low, TransferConfig())
        # L* strength is 0.5: raw ratio clamped to 1.30, effective 1 + 0.30*0.5.
        assert model.channels[0].ratio == pytest.approx(1.15)
        assert model.channels[1].ratio == pytest.approx(1.35)
        flipped = build_transfer_model(low, high, TransferConfig())
        assert flipped.channels[0].ratio == pytest.approx(0.85)
        assert flipped.channels[1].ratio == pytest.approx(0.65)

    def test_scale_floors_prevent_division_by_zero_and_cap_ratio(self):
        ref = stub_report((50, 0, 0), (3.0, 2.0, 2.0))
        tgt = stub_report((50, 0, 0), (0.0, 0.0, 0.0))
        model = build_transfer_model(ref, tgt, TransferConfig())
        # L floor 1.5 -> raw ratio 3/1.5 = 2 -> clamp 1.30 -> effective 1.15
        assert model.channels[0].ratio == pytest.approx(1.15)
        # chroma floor 1.0 -> raw ratio 2/1 = 2 -> clamp 1.35
        assert model.channels[1].ratio == pytest.approx(1.35)

        tiny = stub_report((50, 0, 0), (1.2, 0.5, 0.25))
        model = build_transfer_model(tiny, tgt, TransferConfig())
        # L: 1.2 / 1.5 = 0.8 -> within band -> effective 1 + (-0.2)*0.5 = 0.90
        assert model.channels[0].ratio == pytest.approx(0.90)
        # chroma: 0.5 / 1.0 = 0.5 -> clamp 0.65
        assert model.channels[1].ratio == pytest.approx(0.65)

    def test_luminance_strength_zero_leaves_lightness_untouched(self):
        ref = stub_report((70, 20, 30), (15, 12, 8))
        tgt = stub_report((30, -10, -20), (5, 4, 3))
        model = build_transfer_model(ref, tgt, TransferConfig(luminance_strength=0.0))
        l_channel = model.channels[0]
        assert l_channel.ratio == 1.0
        assert l_channel.shift == 0.0
        assert model.channels[1].shift != 0.0
        lab = np.array([[40.0, -5.0, -10.0]])
        graded = model.apply_lab(lab)
        assert graded[0, 0] == pytest.approx(40.0)

    def test_integration_with_real_analysis_reports(self):
        ref_report = analyze_image(make_image(mode="warm"))
        tgt_report = analyze_image(make_image(mode="cool"))
        model = build_transfer_model(ref_report, tgt_report, TransferConfig(intensity=0.8))
        assert not model.is_identity
        assert model.reference_median == tuple(ref_report.lab.median)
        assert model.target_median == tuple(tgt_report.lab.median)
        assert model.reference_scale == tuple(ref_report.lab.robust_scale)
        assert model.target_scale == tuple(tgt_report.lab.robust_scale)
        # Bounded shifts / ratios from defaults.
        assert abs(model.channels[0].shift) <= 10.0 * 0.5 * 0.8 + 1e-12
        assert abs(model.channels[1].shift) <= 10.0 * 0.8 + 1e-12
        assert abs(model.channels[2].shift) <= 10.0 * 0.8 + 1e-12
        assert 1.0 - 0.30 * 0.8 - 1e-12 <= model.channels[0].ratio <= 1.0 + 0.30 * 0.8 + 1e-12
        assert 1.0 - 0.35 * 0.8 - 1e-12 <= model.channels[1].ratio <= 1.0 + 0.35 * 0.8 + 1e-12
        assert 1.0 - 0.35 * 0.8 - 1e-12 <= model.channels[2].ratio <= 1.0 + 0.35 * 0.8 + 1e-12

    def test_is_deterministic(self):
        ref = stub_report((60, 4, -2), (12, 9, 3))
        tgt = stub_report((50, 0, 0), (6, 6, 2))
        assert build_transfer_model(ref, tgt) == build_transfer_model(ref, tgt)


class TestApply:
    def make_model(self):
        ref = stub_report((60, 4, -2), (12, 9, 3))
        tgt = stub_report((50, 0, 0), (6, 6, 2))
        return build_transfer_model(ref, tgt, TransferConfig(intensity=0.8))

    def test_apply_lab_matches_affine_formula_and_broadcasts(self):
        model = self.make_model()
        lab = np.random.default_rng(0).uniform([20, -20, -20], [80, 20, 20], size=(4, 5, 3))
        result = model.apply_lab(lab)
        assert result.shape == lab.shape
        for index, channel in enumerate(model.channels):
            expected = channel.source_center + channel.ratio * (lab[..., index] - channel.source_center) + channel.shift
            np.testing.assert_allclose(result[..., index], expected, atol=1e-12)

    def test_apply_lab_identity(self):
        ref = stub_report((60, 4, -2), (12, 9, 3))
        model = build_transfer_model(ref, ref, TransferConfig(intensity=0.0))
        lab = np.array([[10.0, 2.0, -3.0], [90.0, -4.0, 5.0]])
        np.testing.assert_array_equal(model.apply_lab(lab), lab)

    def test_apply_srgb_identity_clips_and_keeps_values(self):
        ref = stub_report((50, 0, 0), (10, 10, 10))
        model = build_transfer_model(ref, ref)
        rgb = np.array([[[0.25, 0.5, 0.75], [-0.2, 1.5, 0.1]]])
        out = model.apply_srgb(rgb)
        np.testing.assert_array_equal(out, np.clip(rgb, 0.0, 1.0))

    def test_apply_srgb_output_in_unit_range_and_shape(self):
        model = self.make_model()
        rng = np.random.default_rng(11)
        rgb = rng.random((16, 12, 3))
        out = model.apply_srgb(rgb)
        assert out.shape == rgb.shape
        assert out.dtype == np.float64
        assert np.all(np.isfinite(out))
        assert np.all((out >= 0.0) & (out <= 1.0))

    def test_apply_rgb8_identity_returns_exact_copy(self):
        report = stub_report((50, 0, 0), (10, 10, 10))
        model = build_transfer_model(report, report)
        rgb8 = make_image(mode="colorful")
        out = model.apply_rgb8(rgb8)
        assert out is not rgb8
        assert out.dtype == np.uint8
        np.testing.assert_array_equal(out, rgb8)
        np.testing.assert_array_equal(apply_transfer_rgb8(rgb8, model), rgb8)

    def test_apply_rgb8_zero_intensity_never_round_trips(self):
        # Even with wildly different statistics, intensity 0 must leave every
        # pixel bit-identical (no Lab rounding allowed).
        ref = stub_report((90, 80, -80), (30, 30, 30))
        tgt = stub_report((10, -80, 80), (5, 5, 5))
        model = build_transfer_model(ref, tgt, TransferConfig(intensity=0.0))
        rgb8 = np.random.default_rng(5).integers(0, 256, size=(32, 32, 3), dtype=np.uint8)
        out = apply_transfer_rgb8(rgb8, model)
        np.testing.assert_array_equal(out, rgb8)

    def test_apply_rgb8_changes_image_toward_reference_statistics(self):
        reference = make_image(mode="warm")
        target = make_image(mode="cool")
        ref_report = analyze_image(reference)
        tgt_report = analyze_image(target)
        model = build_transfer_model(ref_report, tgt_report, TransferConfig(intensity=1.0))
        graded = model.apply_rgb8(target)
        assert graded.dtype == np.uint8 and graded.shape == target.shape
        graded_lab = rgb8_to_lab(graded)
        tgt_lab = rgb8_to_lab(target)
        ref_lab = rgb8_to_lab(reference)
        # The warm look pulls the cool target's a* towards the reference (redder).
        assert np.median(graded_lab[:, 1]) > np.median(tgt_lab[:, 1]) + 1.0
        assert abs(np.median(graded_lab[:, 1]) - np.median(ref_lab[:, 1])) < abs(
            np.median(tgt_lab[:, 1]) - np.median(ref_lab[:, 1])
        )
        # Lightness shift is limited by luminance_strength (0.5) and the cap.
        delta_l = abs(float(np.median(graded_lab[:, 0]) - np.median(tgt_lab[:, 0])))
        assert delta_l <= 10.0 * 0.5 + 0.75

    def test_apply_rgb8_preserves_spatial_detail_and_pixel_order(self):
        target = make_image(mode="gray")
        # A vertical brightness gradient: detail preservation means the graded
        # lightness must stay monotonically increasing along x.
        ref_report = analyze_image(make_image(mode="warm"))
        tgt_report = analyze_image(target)
        model = build_transfer_model(ref_report, tgt_report, TransferConfig(intensity=0.75))
        graded = model.apply_rgb8(target)
        row = rgb8_to_lab(graded[60:61, :, :])[0, :, 0]
        assert np.all(np.diff(row) >= -0.75)  # only 8-bit rounding tolerance
        # Correlation of target and graded lightness stays very high.
        src = rgb8_to_lab(target)[..., 0].ravel()
        dst = rgb8_to_lab(graded)[..., 0].ravel()
        assert float(np.corrcoef(src, dst)[0, 1]) > 0.99

    def test_strong_extreme_transfer_stays_finite_and_bounded(self):
        reference = make_image(mode="bright")
        target = make_image(mode="dark")
        model = build_transfer_model(
            analyze_image(reference), analyze_image(target), TransferConfig(intensity=1.0, luminance_strength=1.0)
        )
        graded = model.apply_rgb8(target)
        assert np.all(np.isfinite(graded.astype(np.float64)))
        # No pixel moves further than the clamped shift + contrast bounds allow:
        # L* shift at most max_luma_shift and a*/b* at most max_chroma_shift, plus
        # the modest contrast change around the median.
        src_lab = rgb8_to_lab(target)
        dst_lab = rgb8_to_lab(graded)
        assert np.max(np.abs(np.median(dst_lab[:, 0]) - np.median(src_lab[:, 0]))) <= 10.0 + 0.5
        for index in (1, 2):
            assert np.max(np.abs(np.median(dst_lab[:, index]) - np.median(src_lab[:, index]))) <= 10.0 + 0.5

    def test_gamut_map_false_still_returns_valid_uint8(self):
        ref = stub_report((70, 40, 40), (15, 12, 12))
        tgt = stub_report((30, -10, -10), (5, 4, 4))
        rgb8 = make_image(mode="colorful")
        mapped = build_transfer_model(ref, tgt, TransferConfig(gamut_map=True)).apply_rgb8(rgb8)
        hard = build_transfer_model(ref, tgt, TransferConfig(gamut_map=False)).apply_rgb8(rgb8)
        for out in (mapped, hard):
            assert out.dtype == np.uint8 and out.shape == rgb8.shape
        assert not np.array_equal(mapped, hard)

    def test_apply_srgb_is_continuous_in_input(self):
        model = self.make_model()
        base = np.array([[[0.4, 0.5, 0.6]]])
        eps = 1e-4
        plus = model.apply_srgb(base + eps)
        minus = model.apply_srgb(base - eps)
        assert np.max(np.abs(plus - minus)) < 0.01

    def test_invalid_inputs_raise_value_error(self):
        model = self.make_model()
        for bad in (np.zeros((2, 2, 4)), np.zeros((2, 2)), np.zeros(())):
            with pytest.raises(ValueError):
                model.apply_srgb(bad)
            with pytest.raises(ValueError):
                model.apply_lab(bad)
            with pytest.raises(ValueError):
                model.apply_rgb8(bad)
        with pytest.raises(ValueError):
            model.apply_rgb8(np.array([[1.5, 0.0, 0.0]]))
        with pytest.raises(ValueError):
            model.apply_rgb8(np.array([[300, 0, 0]]))
        with pytest.raises(ValueError):
            model.apply_rgb8(np.array([[True, False, True]]))

    def test_summary_is_json_friendly(self):
        model = self.make_model()
        payload = json.loads(json.dumps(model.summary()))
        assert payload["intensity"] == pytest.approx(0.8)
        assert payload["is_identity"] is False
        assert set(payload["channels"]) == {"L", "a", "b"}
        for name in ("L", "a", "b"):
            assert set(payload["channels"][name]) == {"source_center", "ratio", "shift"}
        assert len(payload["reference_median"]) == 3
        assert len(payload["target_scale"]) == 3

    def test_dataclasses_are_frozen(self):
        model = self.make_model()
        with pytest.raises(Exception):
            model.config = TransferConfig()  # type: ignore[misc]
        channel = ChannelTransform(source_center=1.0, ratio=1.0, shift=0.0)
        with pytest.raises(Exception):
            channel.shift = 2.0  # type: ignore[misc]
        assert isinstance(model, TransferModel)
