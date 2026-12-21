"""Tests for sRGB / XYZ / CIELAB conversions (``ai_colorist.core.color_spaces``)."""

from __future__ import annotations

import numpy as np
import pytest

from ai_colorist.core import color_spaces as cs


class TestConstantsAndMatrices:
    def test_d65_white_and_constants(self):
        assert cs.D65_WHITE == (0.95047, 1.0, 1.08883)
        assert cs.LAB_EPSILON == pytest.approx(216.0 / 24389.0)
        assert cs.LAB_KAPPA == pytest.approx(24389.0 / 27.0)
        assert cs.SRGB_TO_XYZ_D65.shape == (3, 3)
        assert cs.XYZ_TO_SRGB_D65.shape == (3, 3)
        assert cs.SRGB_TO_XYZ_D65.dtype == np.float64

    def test_matrices_are_approximate_inverses(self):
        product = cs.SRGB_TO_XYZ_D65 @ cs.XYZ_TO_SRGB_D65
        np.testing.assert_allclose(product, np.eye(3), atol=1e-6)

    def test_matrix_white_point_matches_d65(self):
        white_xyz = cs.SRGB_TO_XYZ_D65 @ np.ones(3)
        np.testing.assert_allclose(white_xyz, np.asarray(cs.D65_WHITE), atol=1e-5)


class TestSrgbCurve:
    def test_known_endpoints_and_mid_gray(self):
        encoded = cs.linear_to_srgb(np.array([0.0, 1.0, 0.5]))
        np.testing.assert_allclose(encoded, [0.0, 1.0, 0.7353569], atol=1e-6)
        decoded = cs.srgb_to_linear(np.array([0.0, 1.0, 0.5]))
        np.testing.assert_allclose(decoded, [0.0, 1.0, 0.2140411], atol=1e-6)

    def test_decode_threshold_branches_join(self):
        t = 0.04045
        linear = cs.srgb_to_linear(np.array([t, t - 1e-9, t + 1e-9]))
        np.testing.assert_allclose(linear[0], t / 12.92, atol=1e-12)
        assert linear[1] < linear[0] < linear[2]
        assert abs(linear[2] - linear[0]) < 1e-6

    def test_encode_threshold_branches_join(self):
        t = 0.0031308
        encoded = cs.linear_to_srgb(np.array([t, t - 1e-9, t + 1e-9]))
        np.testing.assert_allclose(encoded[0], 12.92 * t, atol=1e-12)
        # The IEC constants are not exact inverses, so the two branches agree
        # to within ~1e-7 rather than bit-for-bit.
        np.testing.assert_allclose(encoded[1], encoded[0], atol=1e-6)
        np.testing.assert_allclose(encoded[2], encoded[0], atol=1e-6)

    def test_round_trip_random_values(self):
        rng = np.random.default_rng(42)
        values = rng.random((256, 3))
        np.testing.assert_allclose(cs.linear_to_srgb(cs.srgb_to_linear(values)), values, atol=1e-12)
        np.testing.assert_allclose(cs.srgb_to_linear(cs.linear_to_srgb(values)), values, atol=1e-12)

    def test_inputs_are_clipped(self):
        np.testing.assert_allclose(
            cs.srgb_to_linear(np.array([[-0.5, 2.0, 0.5]])), [[0.0, 1.0, 0.21404114]], atol=1e-6
        )
        np.testing.assert_allclose(
            cs.linear_to_srgb(np.array([[-1.0, 3.0, 0.5]])), [[0.0, 1.0, 0.73535698]], atol=1e-6
        )

    def test_preserves_leading_dimensions(self):
        rgb = np.zeros((4, 5, 3))
        assert cs.srgb_to_linear(rgb).shape == (4, 5, 3)
        assert cs.linear_to_srgb(rgb).shape == (4, 5, 3)

    @pytest.mark.parametrize("bad", [np.zeros(4), np.zeros((2, 2)), np.zeros((2, 2, 4)), np.array(0.5), ["a", "b", "c"]])
    def test_invalid_shape_or_type_raises(self, bad):
        with pytest.raises(ValueError):
            cs.srgb_to_linear(bad)


class TestLab:
    def test_white_maps_to_lab_100_0_0(self):
        lab = cs.srgb_to_lab(np.array([1.0, 1.0, 1.0]))
        np.testing.assert_allclose(lab, [100.0, 0.0, 0.0], atol=1e-3)

    def test_black_maps_to_origin(self):
        lab = cs.srgb_to_lab(np.array([0.0, 0.0, 0.0]))
        np.testing.assert_allclose(lab, [0.0, 0.0, 0.0], atol=1e-9)

    def test_known_primaries(self):
        red = cs.srgb_to_lab(np.array([1.0, 0.0, 0.0]))
        green = cs.srgb_to_lab(np.array([0.0, 1.0, 0.0]))
        blue = cs.srgb_to_lab(np.array([0.0, 0.0, 1.0]))
        np.testing.assert_allclose(red, [53.2408, 80.0925, 67.2032], atol=2e-3)
        np.testing.assert_allclose(green, [87.7347, -86.1827, 83.1793], atol=3e-3)
        np.testing.assert_allclose(blue, [32.2970, 79.1875, -107.8602], atol=3e-3)

    def test_expected_lightness_of_mid_gray(self):
        lab = cs.srgb_to_lab(np.array([0.5, 0.5, 0.5]))
        assert lab[0] == pytest.approx(53.39, abs=0.05)
        np.testing.assert_allclose(lab[1:], [0.0, 0.0], atol=1e-2)

    def test_linear_lab_round_trip_in_gamut(self):
        rng = np.random.default_rng(1)
        linear = rng.random((200, 3))
        np.testing.assert_allclose(cs.lab_to_linear(cs.linear_to_lab(linear)), linear, atol=1e-6)

    def test_lab_to_linear_returns_raw_out_of_gamut_values(self):
        raw = cs.lab_to_linear(np.array([50.0, 120.0, 120.0]))
        assert raw.shape == (3,)
        assert np.any(raw < 0.0) or np.any(raw > 1.0)

    def test_srgb_lab_round_trip_via_gamut_mapper(self):
        rng = np.random.default_rng(7)
        srgb = rng.random((500, 3))
        lab = cs.srgb_to_lab(srgb)
        back = cs.map_lab_to_srgb(lab)
        # Near-black values amplify the ~1e-7 XYZ round-off through the steep
        # linear segment of the sRGB encoding curve.
        np.testing.assert_allclose(back, srgb, atol=1e-5)

    def test_lab_to_srgb_hard_clips(self):
        out = cs.lab_to_srgb(np.array([[50.0, 150.0, 150.0], [120.0, 0.0, 0.0], [-10.0, 0.0, 0.0]]))
        assert np.all((out >= 0.0) & (out <= 1.0))
        assert out[1, 0] == pytest.approx(1.0, abs=1e-9)
        assert out[2, 0] == 0.0

    def test_gamut_mapping_preserves_lightness_and_hue_while_reducing_chroma(self):
        lab = np.array([[65.0, 110.0, 90.0]])
        mapped = cs.map_lab_to_srgb(lab, gamut_map=True)
        assert np.all((mapped >= 0.0) & (mapped <= 1.0))
        back = cs.srgb_to_lab(mapped)
        assert back[0, 0] == pytest.approx(65.0, abs=0.5)
        hue_in = float(cs.hue_angle(lab)[0])
        hue_out = float(cs.hue_angle(back)[0])
        angular = abs((hue_out - hue_in + 180.0) % 360.0 - 180.0)
        assert angular < 3.0
        assert float(cs.chroma(back)[0]) < float(cs.chroma(lab)[0])

    def test_gamut_mapper_does_not_change_in_gamut_colours(self):
        lab = cs.srgb_to_lab(np.array([0.2, 0.5, 0.8]))
        mapped = cs.map_lab_to_srgb(lab, gamut_map=True)
        np.testing.assert_allclose(mapped, [0.2, 0.5, 0.8], atol=1e-6)
        np.testing.assert_allclose(mapped, cs.map_lab_to_srgb(lab, gamut_map=False), atol=1e-6)

    def test_gamut_map_false_matches_lab_to_srgb(self):
        lab = np.array([[65.0, 110.0, 90.0], [50.0, 0.0, 0.0]])
        np.testing.assert_allclose(
            cs.map_lab_to_srgb(lab, gamut_map=False), cs.lab_to_srgb(lab), atol=1e-12
        )

    def test_map_clamps_lightness_outside_range(self):
        bright = cs.map_lab_to_srgb(np.array([[150.0, 0.0, 0.0]]))
        dark = cs.map_lab_to_srgb(np.array([[-20.0, 0.0, 0.0]]))
        np.testing.assert_allclose(bright, [[1.0, 1.0, 1.0]], atol=1e-12)
        np.testing.assert_allclose(dark, [[0.0, 0.0, 0.0]], atol=1e-12)

    def test_empty_input(self):
        empty = np.empty((0, 3))
        assert cs.map_lab_to_srgb(empty).shape == (0, 3)
        assert cs.lab_to_srgb(empty).shape == (0, 3)

    def test_rgb8_helpers_round_trip(self):
        rng = np.random.default_rng(3)
        rgb8 = rng.integers(0, 256, size=(64, 3), dtype=np.uint8)
        lab = cs.rgb8_to_lab(rgb8)
        assert lab.dtype == np.float64
        np.testing.assert_allclose(lab, cs.srgb_to_lab(rgb8.astype(np.float64) / 255.0), atol=1e-12)
        back = cs.lab_to_rgb8(lab)
        assert back.dtype == np.uint8
        assert np.max(np.abs(back.astype(int) - rgb8.astype(int))) <= 1

    @pytest.mark.parametrize(
        "bad",
        [np.array([300, 0, 0]), np.array([-1, 0, 0]), np.array([1.5, 0, 0]), np.array([True, False, True])],
    )
    def test_rgb8_to_lab_rejects_non_uint8_values(self, bad):
        with pytest.raises(ValueError):
            cs.rgb8_to_lab(bad)

    def test_rgb8_to_lab_accepts_whole_number_float_arrays(self):
        as_float = np.array([[0.0, 127.0, 255.0]])
        as_uint8 = np.array([[0, 127, 255]], dtype=np.uint8)
        np.testing.assert_allclose(cs.rgb8_to_lab(as_float), cs.rgb8_to_lab(as_uint8), atol=1e-12)

    def test_lab_to_rgb8_clips_and_rounds(self):
        out = cs.lab_to_rgb8(np.array([[100.0, 0.0, 0.0], [0.0, 0.0, 0.0]]))
        np.testing.assert_array_equal(out, [[255, 255, 255], [0, 0, 0]])


class TestDerivedQuantities:
    def test_chroma(self):
        lab = np.array([[50.0, 0.0, 0.0], [50.0, 3.0, 4.0], [50.0, -3.0, -4.0]])
        np.testing.assert_allclose(cs.chroma(lab), [0.0, 5.0, 5.0], atol=1e-12)

    def test_hue_angle_quadrants(self):
        lab = np.array(
            [[50.0, 0.0, 0.0], [50.0, 0.0, 10.0], [50.0, -10.0, 0.0], [50.0, 0.0, -10.0], [50.0, 10.0, -10.0]]
        )
        angles = cs.hue_angle(lab)
        np.testing.assert_allclose(angles, [0.0, 90.0, 180.0, 270.0, 315.0], atol=1e-9)
        assert np.all((angles >= 0.0) & (angles < 360.0))

    def test_delta_e_76(self):
        lab1 = np.array([[50.0, 0.0, 0.0], [50.0, 0.0, 0.0]])
        lab2 = np.array([[50.0, 3.0, 4.0], [50.0, 0.0, 0.0]])
        np.testing.assert_allclose(cs.delta_e_76(lab1, lab2), [5.0, 0.0], atol=1e-12)

    @pytest.mark.parametrize("func", [cs.chroma, cs.hue_angle])
    def test_invalid_shape_raises(self, func):
        with pytest.raises(ValueError):
            func(np.zeros((2, 4)))
