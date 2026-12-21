"""End-to-end tests of the UI-independent grading pipeline (``ai_colorist.core.color_engine``)."""

from __future__ import annotations

import json
from dataclasses import fields, is_dataclass
from pathlib import Path

import numpy as np
import pytest

from ai_colorist.core.color_engine import (
    VALIDATION_MAE_TOLERANCE,
    VALIDATION_P95_TOLERANCE,
    ExportResult,
    GenerationResult,
    GradingSession,
    LUTPreviewComparison,
    build_lut_title,
    compare_lut_to_preview,
    render_preview,
)
from ai_colorist.core.color_spaces import rgb8_to_lab
from ai_colorist.core.color_transfer import TransferConfig, build_transfer_model
from ai_colorist.lut.cube_writer import build_cube_text, write_cube
from ai_colorist.lut.lut_generator import identity_lut
from ai_colorist.lut.lut_validator import apply_lut, read_cube_file, validate_lut
from ai_colorist.media.image_loader import LoadedImage, load_image
from ai_colorist.utils.config import (
    PREVIEW_MAX_DIM,
    VALIDATION_MAX_SAMPLES,
)
from ai_colorist.utils.errors import (
    LUTExportError,
    LUTValidationError,
    PipelineError,
)
from helpers import make_image, save_rgb


def loaded_from_array(rgb: np.ndarray, name: str = "memory") -> LoadedImage:
    height, width = rgb.shape[:2]
    return LoadedImage(
        rgb=np.ascontiguousarray(rgb, dtype=np.uint8),
        width=width,
        height=height,
        source_path=Path(name),
        source_format="PNG",
        file_size_bytes=int(rgb.size),
        original_mode="RGB",
        has_alpha=False,
        icc_profile_name=None,
        warnings=(),
        source_kind="image",
        source_note="",
    )


@pytest.fixture()
def warm_loaded() -> LoadedImage:
    return loaded_from_array(make_image(96, 72, mode="warm"), "warm.png")


@pytest.fixture()
def cool_loaded() -> LoadedImage:
    return loaded_from_array(make_image(96, 72, mode="cool"), "cool.png")


@pytest.fixture()
def ready_session(warm_loaded, cool_loaded) -> GradingSession:
    session = GradingSession()
    session.set_reference(warm_loaded)
    session.set_target(cool_loaded)
    return session


# ---------------------------------------------------------------------------
# Titles and preview rendering helpers
# ---------------------------------------------------------------------------
class TestBuildLutTitle:
    @pytest.mark.parametrize(
        "intensity,size,expected",
        [
            (1.0, 33, "ColorForge Look 100% 33"),
            (0.85, 33, "ColorForge Look 85% 33"),
            (0.0, 17, "ColorForge Look 0% 17"),
            (0.5, 65, "ColorForge Look 50% 65"),
            (0.125, 17, "ColorForge Look 12% 17"),  # round-half-even
            (0.876, 65, "ColorForge Look 88% 65"),
            (1.5, 33, "ColorForge Look 100% 33"),  # clamped
            (-0.2, 17, "ColorForge Look 0% 17"),  # clamped
        ],
    )
    def test_format(self, intensity, size, expected):
        assert build_lut_title(intensity, size) == expected


class TestRenderPreview:
    def test_identity_returns_exact_copy(self, warm_loaded):
        ref = loaded_from_array(make_image(96, 72, mode="warm"))
        model = build_transfer_model(
            __import__("ai_colorist.core.color_analysis", fromlist=["analyze_image"]).analyze_image(ref.rgb),
            __import__("ai_colorist.core.color_analysis", fromlist=["analyze_image"]).analyze_image(ref.rgb),
        )
        assert model.is_identity
        original = make_image(40, 30, mode="cool")
        out = render_preview(original, model)
        np.testing.assert_array_equal(out, original)
        assert out is not original
        out[0, 0] = 0
        assert not np.array_equal(out, original)

    def test_non_identity_output_shape_and_dtype(self, warm_loaded, cool_loaded):
        from ai_colorist.core.color_analysis import analyze_image

        model = build_transfer_model(analyze_image(warm_loaded.rgb), analyze_image(cool_loaded.rgb), TransferConfig(intensity=0.8))
        out = render_preview(cool_loaded.rgb, model)
        assert out.shape == cool_loaded.rgb.shape
        assert out.dtype == np.uint8
        assert out.flags.c_contiguous
        assert not np.array_equal(out, cool_loaded.rgb)

    @pytest.mark.parametrize(
        "bad",
        [
            np.zeros((4, 4, 3), dtype=np.float32),
            np.zeros((4, 4, 4), dtype=np.uint8),
            np.zeros((4, 4), dtype=np.uint8),
        ],
    )
    def test_invalid_inputs(self, warm_loaded, bad):
        from ai_colorist.core.color_analysis import analyze_image

        ref_report = analyze_image(warm_loaded.rgb)
        model = build_transfer_model(ref_report, ref_report, TransferConfig(intensity=0.5))
        with pytest.raises(ValueError):
            render_preview(bad, model)


# ---------------------------------------------------------------------------
# compare_lut_to_preview
# ---------------------------------------------------------------------------
class TestCompareLutToPreview:
    def test_identity_lut_against_itself(self):
        lut = identity_lut(17)
        rgb = make_image(32, 24, mode="colorful")
        comparison = compare_lut_to_preview(lut, rgb, rgb)
        assert comparison.sample_count == 32 * 24
        assert comparison.mae_levels < 1e-9
        assert comparison.p95_levels < 1e-9
        assert comparison.max_levels < 1e-9
        assert comparison.within_tolerance is True
        assert comparison.pct_within_1_level == 1.0
        assert comparison.pct_within_2_levels == 1.0
        payload = json.loads(json.dumps(comparison.to_dict()))
        assert payload["within_tolerance"] is True
        assert "LUT vs preview" in comparison.summary_line()
        assert "MAE 0.00" in comparison.summary_line()

    def test_tolerances_are_exposed(self):
        assert VALIDATION_MAE_TOLERANCE == 1.0
        assert VALIDATION_P95_TOLERANCE == 2.0

    def test_one_level_error_is_within_tolerance(self):
        lut = identity_lut(17)
        original = np.full((20, 20, 3), 100, dtype=np.uint8)
        graded = np.full((20, 20, 3), 101, dtype=np.uint8)
        comparison = compare_lut_to_preview(lut, original, graded)
        assert comparison.mae_levels == pytest.approx(1.0, abs=1e-9)
        assert comparison.p95_levels == pytest.approx(1.0, abs=1e-9)
        assert comparison.p99_levels == pytest.approx(1.0, abs=1e-9)
        assert comparison.max_levels == pytest.approx(1.0, abs=1e-9)
        assert comparison.within_tolerance is True
        assert comparison.pct_within_1_level == 1.0
        assert comparison.pct_within_2_levels == 1.0

    def test_two_level_error_fails_mae_tolerance(self):
        lut = identity_lut(17)
        original = np.full((20, 20, 3), 100, dtype=np.uint8)
        graded = np.full((20, 20, 3), 102, dtype=np.uint8)
        comparison = compare_lut_to_preview(lut, original, graded)
        assert comparison.mae_levels == pytest.approx(2.0, abs=1e-9)
        assert comparison.within_tolerance is False
        assert comparison.pct_within_1_level == 0.0
        assert comparison.pct_within_2_levels == 1.0

    def test_outliers_can_pass_mae_but_fail_p95(self):
        lut = identity_lut(17)
        original = np.full((100, 100, 3), 50, dtype=np.uint8)
        graded = original.copy()
        # 6 % of pixels are off by 10 levels: MAE 0.6 (<= 1.0) but P95 = 10 (> 2.0).
        graded.reshape(-1, 3)[:600] = 60
        comparison = compare_lut_to_preview(lut, original, graded)
        assert comparison.mae_levels == pytest.approx(0.6, abs=1e-9)
        assert comparison.p95_levels == pytest.approx(10.0, abs=1e-9)
        assert comparison.within_tolerance is False
        assert comparison.pct_within_1_level == pytest.approx(0.94, abs=1e-9)
        assert comparison.pct_within_2_levels == pytest.approx(0.94, abs=1e-9)
        assert comparison.max_levels == pytest.approx(10.0, abs=1e-9)

    def test_sampling_is_bounded_deterministic_and_evenly_spaced(self):
        lut = identity_lut(17)
        original = make_image(400, 300, mode="colorful")  # 120 000 pixels
        graded = original.copy()
        # Mark the first pixel as wrong; deterministic sampling starts at index 0.
        graded[0, 0] = np.array([255, 0, 255], dtype=np.uint8) - original[0, 0]
        graded[0, 0] = (original[0, 0].astype(int) + 50) % 256
        graded[0, 0] = graded[0, 0].astype(np.uint8)
        capped = compare_lut_to_preview(lut, original, graded, max_samples=1000)
        full = compare_lut_to_preview(lut, original, graded)
        assert capped.sample_count == 1000
        assert full.sample_count == 120_000
        again = compare_lut_to_preview(lut, original, graded, max_samples=1000)
        assert capped == again
        # The last sampled pixel is index 119999 (evenly spaced, endpoints kept).
        tail = original.copy()
        flat_tail = tail.reshape(-1, 3)
        flat_tail[-1] = [255, 128, 64]
        expected_tail_error = float(
            np.max(np.abs(flat_tail[-1].astype(np.float64) - original.reshape(-1, 3)[-1].astype(np.float64)))
        )
        assert expected_tail_error > 0.0
        tail_comparison = compare_lut_to_preview(lut, original, tail, max_samples=1000)
        assert tail_comparison.max_levels == pytest.approx(expected_tail_error, abs=1e-9)
        assert tail_comparison.mae_levels > 0.0

    def test_max_samples_larger_than_image_uses_all_pixels(self):
        lut = identity_lut(17)
        rgb = make_image(10, 8, mode="warm")
        comparison = compare_lut_to_preview(lut, rgb, rgb, max_samples=VALIDATION_MAX_SAMPLES)
        assert comparison.sample_count == 80

    def test_input_validation(self):
        lut = identity_lut(17)
        rgb = make_image(8, 8)
        with pytest.raises(ValueError, match="same shape"):
            compare_lut_to_preview(lut, rgb, make_image(9, 8))
        with pytest.raises(ValueError, match="Expected HxWx3"):
            compare_lut_to_preview(lut, rgb[..., 0], rgb[..., 0])
        with pytest.raises(ValueError, match="empty image"):
            compare_lut_to_preview(lut, np.zeros((0, 8, 3), dtype=np.uint8), np.zeros((0, 8, 3), dtype=np.uint8))
        with pytest.raises(ValueError, match="max_samples"):
            compare_lut_to_preview(lut, rgb, rgb, max_samples=0)

    def test_lut_preview_dataclass_is_frozen(self):
        comparison = compare_lut_to_preview(identity_lut(17), make_image(4, 4), make_image(4, 4))
        with pytest.raises(Exception):
            comparison.mae_levels = 1.0  # type: ignore[misc]


# ---------------------------------------------------------------------------
# GradingSession state and errors
# ---------------------------------------------------------------------------
class TestGradingSessionState:
    def test_fresh_session(self):
        session = GradingSession()
        assert session.reference is None and session.target is None
        assert session.reference_report is None and session.target_report is None
        assert session.compatibility is None and session.last_result is None

    def test_set_inputs_invalidates_dependent_state(self, ready_session, warm_loaded, cool_loaded):
        ready_session.analyze_all()
        result = ready_session.generate(intensity=0.8, lut_size=17)
        assert ready_session.compatibility is not None and ready_session.last_result is result

        ready_session.set_target(loaded_from_array(make_image(96, 72, mode="bright"), "bright.png"))
        assert ready_session.target_report is None
        assert ready_session.compatibility is None
        assert ready_session.last_result is None
        assert ready_session.reference_report is not None  # untouched

        ready_session.analyze_all()
        assert len(ready_session.compatibility.issues) > 0
        ready_session.set_reference(loaded_from_array(make_image(96, 72, mode="dark"), "dark.png"))
        assert ready_session.reference_report is None
        assert ready_session.compatibility is None
        assert ready_session.last_result is None
        assert ready_session.target_report is not None

    def test_analyze_requires_each_input(self, warm_loaded, cool_loaded):
        session = GradingSession()
        with pytest.raises(PipelineError, match="No reference image"):
            session.analyze_reference()
        with pytest.raises(PipelineError, match="No target image"):
            session.analyze_target()
        with pytest.raises(PipelineError, match="Load both"):
            session.analyze_all()
        session.set_reference(warm_loaded)
        with pytest.raises(PipelineError, match="No target image"):
            session.analyze_target()
        with pytest.raises(PipelineError, match="Load both"):
            session.analyze_all()
        assert session.analyze_reference() is session.reference_report
        assert session.compatibility is None  # target report still missing

        # With only a target set, reference analysis and analysis of the pair fail.
        target_only = GradingSession()
        target_only.set_target(cool_loaded)
        with pytest.raises(PipelineError, match="No reference image"):
            target_only.analyze_reference()
        with pytest.raises(PipelineError, match="Load both"):
            target_only.analyze_all()
        assert target_only.analyze_target() is target_only.target_report
        assert target_only.compatibility is None

    def test_analyze_all_caching_flags(self, ready_session, warm_loaded):
        assert ready_session.analyze_all() == (True, True)
        assert ready_session.reference_report is not None
        assert ready_session.target_report is not None
        assert ready_session.compatibility is not None
        assert ready_session.analyze_all() == (False, False)
        # Same object identity -> not recomputed.
        report = ready_session.reference_report
        assert ready_session.analyze_all() == (False, False)
        assert ready_session.reference_report is report
        # Replacing one input only re-analyses that side.
        ready_session.set_reference(warm_loaded)
        assert ready_session.analyze_all() == (True, False)
        ready_session.set_target(loaded_from_array(make_image(96, 72, mode="bright")))
        assert ready_session.analyze_all() == (False, True)

    def test_analyze_reference_always_recomputes(self, ready_session):
        first = ready_session.analyze_reference()
        second = ready_session.analyze_reference()
        assert second is not first
        assert second.to_dict() == first.to_dict()

    def test_refresh_compatibility(self, ready_session):
        assert ready_session.refresh_compatibility() is None
        ready_session.analyze_reference()
        assert ready_session.refresh_compatibility() is None
        ready_session.analyze_target()
        report = ready_session.refresh_compatibility()
        assert report is not None and report is ready_session.compatibility
        assert [issue.code for issue in report.issues][-1] == "large_color_distribution_shift" or report.issues
        # Stale reports produce None.
        ready_session.reference_report = None
        assert ready_session.refresh_compatibility() is None
        assert ready_session.compatibility is None


class TestGenerateValidation:
    @pytest.mark.parametrize("intensity", [-0.01, 1.01, 2, float("nan"), float("inf"), float("-inf"), "abc", None, [0.5]])
    def test_invalid_intensity_raises_before_analysis(self, ready_session, intensity):
        with pytest.raises(PipelineError, match="intensity|Intensity"):
            ready_session.generate(intensity=intensity, lut_size=17)  # type: ignore[arg-type]
        assert ready_session.reference_report is None
        assert ready_session.last_result is None

    @pytest.mark.parametrize("size", [16, 64, 0, 17.0, "17", True, False, None, -17])
    def test_invalid_lut_size_raises_before_analysis(self, ready_session, size):
        with pytest.raises(PipelineError, match="Unsupported LUT size"):
            ready_session.generate(intensity=1.0, lut_size=size)  # type: ignore[arg-type]
        assert ready_session.reference_report is None
        assert ready_session.last_result is None

    def test_missing_inputs(self, warm_loaded, cool_loaded):
        session = GradingSession()
        with pytest.raises(PipelineError, match="Load both"):
            session.generate(intensity=0.5, lut_size=17)
        session.set_reference(warm_loaded)
        with pytest.raises(PipelineError, match="Load both"):
            session.generate(intensity=0.5, lut_size=17)
        target_only = GradingSession()
        target_only.set_target(cool_loaded)
        with pytest.raises(PipelineError, match="Load both"):
            target_only.generate(intensity=0.5, lut_size=17)
        assert target_only.last_result is None

    def test_export_without_generation(self, ready_session, tmp_path):
        with pytest.raises(PipelineError, match="No LUT has been generated yet"):
            ready_session.export_lut(tmp_path / "look.cube")
        assert not (tmp_path / "look.cube").exists()


# ---------------------------------------------------------------------------
# Generation and export behaviour
# ---------------------------------------------------------------------------
class TestGenerate:
    def test_full_generation_contract(self, ready_session):
        result = ready_session.generate(intensity=0.85, lut_size=33)
        assert isinstance(result, GenerationResult)
        assert result is ready_session.last_result
        assert result.intensity == 0.85
        assert result.lut_size == 33
        assert (result.analyzed_reference, result.analyzed_target) == (True, True)
        assert result.elapsed_seconds >= 0.0 and np.isfinite(result.elapsed_seconds)

        # LUT
        assert result.lut.size == 33
        assert result.lut.data.shape == (33, 33, 33, 3)
        assert result.lut.title == "ColorForge Look 85% 33"
        info = validate_lut(result.lut)
        assert info.entries == 33**3

        # Previews
        target = ready_session.target.rgb
        np.testing.assert_array_equal(result.preview_original, target)  # 96x72 fits in preview budget
        assert result.preview_graded.shape == result.preview_original.shape
        assert result.preview_graded.dtype == np.uint8
        assert not np.array_equal(result.preview_graded, result.preview_original)
        # Re-rendering deterministically reproduces the stored preview.
        np.testing.assert_array_equal(render_preview(result.preview_original, result.model), result.preview_graded)

        # Validation
        validation = result.validation
        assert isinstance(validation, LUTPreviewComparison)
        assert validation.sample_count == 96 * 72
        assert validation.within_tolerance is True
        assert validation.mae_levels <= 1.0
        assert validation.p95_levels <= 2.0
        assert validation.max_levels < 3.0

        # A second generate reuses cached analyses.
        second = ready_session.generate(intensity=0.85, lut_size=33)
        assert second is not result
        assert (second.analyzed_reference, second.analyzed_target) == (False, False)
        np.testing.assert_array_equal(second.lut.data, result.lut.data)
        assert second.validation == validation

    def test_look_moves_target_towards_reference(self, ready_session):
        # Reference is warm (red/orange), target is cool (blue); the graded
        # preview must move measurably towards the reference in a*/b*.
        result = ready_session.generate(intensity=1.0, lut_size=33)
        before = rgb8_to_lab(result.preview_original).reshape(-1, 3).mean(axis=0)
        after = rgb8_to_lab(result.preview_graded).reshape(-1, 3).mean(axis=0)
        ref_median = np.array(ready_session.reference_report.lab.median)
        target_median = np.array(ready_session.target_report.lab.median)
        assert np.linalg.norm(after - before) > 1.0
        # a* (green-red) moves towards the warm reference.
        assert target_median[1] < ref_median[1]
        assert before[1] < after[1]
        # Lightness follows the reference to a bounded degree.
        assert abs(after[0] - before[0]) <= 10.0 * 0.5 + 1.0

    def test_zero_intensity_is_exact_identity_end_to_end(self, ready_session, tmp_path):
        result = ready_session.generate(intensity=0.0, lut_size=17)
        assert result.model.is_identity is True
        assert result.lut.title == "ColorForge Look 0% 17"
        np.testing.assert_array_equal(result.preview_graded, result.preview_original)
        # Identity LUT: data[r, g, b] = (r, g, b) / (N - 1).
        axis = np.linspace(0.0, 1.0, 17)
        expected = np.stack(np.meshgrid(axis, axis, axis, indexing="ij"), axis=-1)
        np.testing.assert_allclose(result.lut.data, expected, atol=1e-12)
        assert result.validation.mae_levels < 1e-9
        assert result.validation.p95_levels < 1e-9
        assert result.validation.max_levels < 1e-9
        assert result.validation.within_tolerance is True
        # Exporting the identity LUT round-trips as an exact identity file.
        path = tmp_path / "identity.cube"
        write_cube(result.lut, path)
        reloaded = read_cube_file(path)
        np.testing.assert_allclose(reloaded.data, expected, atol=5e-7)

    def test_intensity_is_monotonic_between_identity_and_full(self, ready_session):
        zero = ready_session.generate(intensity=0.0, lut_size=17)
        half = ready_session.generate(intensity=0.5, lut_size=17)
        full = ready_session.generate(intensity=1.0, lut_size=17)
        base = zero.preview_graded.astype(np.int32)
        dev_half = float(np.abs(half.preview_graded.astype(np.int32) - base).mean())
        dev_full = float(np.abs(full.preview_graded.astype(np.int32) - base).mean())
        assert 0.0 < dev_half < dev_full
        # Half intensity is roughly half the visual distance.
        assert dev_half == pytest.approx(dev_full * 0.5, rel=0.25)
        assert half.validation.within_tolerance is True
        assert full.validation.within_tolerance is True

    @pytest.mark.parametrize("size", [17, 33, 65])
    def test_all_supported_sizes_validate_within_tolerance(self, ready_session, size):
        result = ready_session.generate(intensity=0.85, lut_size=size)
        assert result.lut.size == size
        assert result.lut.data.shape == (size, size, size, 3)
        assert result.lut.title == f"ColorForge Look 85% {size}"
        validation = result.validation
        assert validation.within_tolerance is True, validation.summary_line()
        assert validation.mae_levels <= VALIDATION_MAE_TOLERANCE
        assert validation.p95_levels <= VALIDATION_P95_TOLERANCE
        assert validation.sample_count == 96 * 72
        # At least 99 % of channel samples are within 2 levels.
        assert validation.pct_within_2_levels > 0.99

    def test_custom_title_is_used_and_sanitised(self, ready_session):
        result = ready_session.generate(intensity=0.5, lut_size=17, title='  Golden   "Hour" \u2014 caf\u00e9  ')
        assert result.lut.title == "Golden Hour caf"
        assert len(result.lut.title) <= 64
        fallback = ready_session.generate(intensity=0.5, lut_size=17, title="   ")
        assert fallback.lut.title == "ColorForge Look 50% 17"
        non_string = ready_session.generate(intensity=0.5, lut_size=17, title=123)  # type: ignore[arg-type]
        assert non_string.lut.title == "ColorForge Look 50% 17"

    def test_preview_is_downscaled_for_large_targets(self, warm_loaded):
        big_target = loaded_from_array(make_image(1400, 700, mode="cool"), "big.png")
        session = GradingSession()
        session.set_reference(warm_loaded)
        session.set_target(big_target)
        result = session.generate(intensity=0.8, lut_size=17)
        expected = big_target.preview_rgb(PREVIEW_MAX_DIM)
        assert expected.shape == (640, 1280, 3)
        assert result.preview_original.shape == (640, 1280, 3)
        assert result.preview_graded.shape == (640, 1280, 3)
        # Validation is capped at VALIDATION_MAX_SAMPLES.
        assert result.validation.sample_count == VALIDATION_MAX_SAMPLES
        assert result.validation.within_tolerance is True
        # The full-resolution target is left untouched for export/session use.
        assert big_target.rgb.shape == (700, 1400, 3)

    def test_generation_with_identical_reference_and_target(self, warm_loaded):
        session = GradingSession()
        session.set_reference(warm_loaded)
        session.set_target(loaded_from_array(warm_loaded.rgb.copy(), "copy.png"))
        result = session.generate(intensity=1.0, lut_size=33)
        assert result.model.is_identity is True
        assert session.compatibility is not None and session.compatibility.status == "ok"
        np.testing.assert_array_equal(result.preview_graded, result.preview_original)
        assert result.validation.mae_levels < 1e-9
        assert result.validation.within_tolerance is True
        # Identity model -> exact identity LUT nodes.
        axis = np.linspace(0.0, 1.0, 33)
        np.testing.assert_allclose(result.lut.data, np.stack(np.meshgrid(axis, axis, axis, indexing="ij"), axis=-1), atol=1e-12)


class TestExport:
    def test_export_writes_validated_cube_and_reports(self, ready_session, tmp_path):
        result = ready_session.generate(intensity=0.85, lut_size=33)
        target = tmp_path / "exports" / "sub" / "look_85.cube"
        exported = ready_session.export_lut(target)
        assert isinstance(exported, ExportResult)
        assert exported.path == target
        assert exported.size == 33
        assert exported.entries == 33**3
        assert exported.title == "ColorForge Look 85% 33"
        assert exported.verified is True
        assert exported.file_size_bytes == target.stat().st_size
        assert exported.file_size_bytes > 500_000

        text = target.read_text(encoding="utf-8")
        assert text.startswith('TITLE "ColorForge Look 85% 33"\nLUT_3D_SIZE 33\nDOMAIN_MIN 0.000000 0.000000 0.000000\nDOMAIN_MAX 1.000000 1.000000 1.000000\n')
        assert len(text.splitlines()) == 4 + 33**3
        # Independent re-read and comparison with the in-memory LUT.
        reloaded = read_cube_file(target)
        assert reloaded.size == 33 and reloaded.title == "ColorForge Look 85% 33"
        np.testing.assert_allclose(reloaded.data, result.lut.data, atol=5e-7)
        assert list(target.parent.glob("*.tmp")) == []
        # Exporting does not mutate the session result.
        assert ready_session.last_result is result

    def test_export_accepts_string_path_and_overwrites(self, ready_session, tmp_path):
        ready_session.generate(intensity=0.5, lut_size=17)
        target = tmp_path / "look.cube"
        target.write_text("junk", encoding="utf-8")
        exported = ready_session.export_lut(str(target))
        assert exported.path == target and exported.size == 17 and exported.entries == 17**3
        assert read_cube_file(target).size == 17
        # Re-export a different generation over the same file.
        ready_session.generate(intensity=0.75, lut_size=17)
        again = ready_session.export_lut(target)
        assert again.title == "ColorForge Look 75% 17"
        assert read_cube_file(target).title == "ColorForge Look 75% 17"

    def test_exported_lut_matches_preview(self, ready_session, tmp_path):
        # Apply the *file* (via its in-memory parsed form) to preview_original
        # and compare with preview_graded: proves preview and export agree.
        result = ready_session.generate(intensity=0.8, lut_size=65)
        path = tmp_path / "look65.cube"
        ready_session.export_lut(path)
        file_lut = read_cube_file(path)
        sampled = result.preview_original.astype(np.float64) / 255.0
        via_file = apply_lut(file_lut, sampled) * 255.0
        errors = np.abs(via_file - result.preview_graded.astype(np.float64))
        assert float(errors.mean()) <= 1.0
        assert float(np.percentile(errors, 95)) <= 2.0

    @pytest.mark.parametrize("size", [17, 33])
    def test_export_sizes(self, ready_session, tmp_path, size):
        ready_session.generate(intensity=1.0, lut_size=size)
        exported = ready_session.export_lut(tmp_path / f"look_{size}.cube")
        assert exported.size == size and exported.entries == size**3
        expected_lines = 4 + size**3
        assert len((tmp_path / f"look_{size}.cube").read_text(encoding="utf-8").splitlines()) == expected_lines

    def test_invalid_export_destinations_raise_export_error_and_keep_state(self, ready_session, tmp_path):
        result = ready_session.generate(intensity=0.8, lut_size=17)
        folder = tmp_path / "is_a_folder.cube"
        folder.mkdir()
        with pytest.raises(LUTExportError, match="directory"):
            ready_session.export_lut(folder)
        blocker = tmp_path / "blocker"
        blocker.write_text("file", encoding="utf-8")
        with pytest.raises(LUTExportError, match="Could not create the export folder"):
            ready_session.export_lut(blocker / "look.cube")
        with pytest.raises(LUTExportError):
            ready_session.export_lut(None)  # type: ignore[arg-type]
        assert ready_session.last_result is result
        assert blocker.read_text(encoding="utf-8") == "file"
        assert folder.is_dir() and list(folder.iterdir()) == []

    def test_export_revalidates_lut_before_writing(self, ready_session, tmp_path):
        # Corrupt the in-memory LUT data: export must refuse to write it.
        import dataclasses

        result = ready_session.generate(intensity=0.8, lut_size=17)
        bad_data = result.lut.data.copy()
        bad_data[0, 0, 0, 0] = 5.0
        ready_session.last_result = dataclasses.replace(result, lut=dataclasses.replace(result.lut, data=bad_data))
        target = tmp_path / "bad.cube"
        with pytest.raises(LUTValidationError):
            ready_session.export_lut(target)
        assert not target.exists()

    def test_export_detects_non_roundtripping_file(self, ready_session, tmp_path, monkeypatch):
        # If the writer were broken and produced truncated output, the read-back
        # verification must surface a LUTValidationError.
        import ai_colorist.core.color_engine as engine

        ready_session.generate(intensity=0.8, lut_size=17)
        monkeypatch.setattr(engine, "write_cube", lambda lut, path: build_cube_text(lut) and _write_truncated(lut, path))
        with pytest.raises(LUTValidationError):
            ready_session.export_lut(tmp_path / "broken.cube")


def _write_truncated(lut, path):
    target = Path(path)
    target.write_text(build_cube_text(lut).split("LUT_3D_SIZE")[0] + "LUT_3D_SIZE 2\n", encoding="utf-8")
    return target


# ---------------------------------------------------------------------------
# Full pipeline on the bundled demo assets through real loaders
# ---------------------------------------------------------------------------
class TestDemoAssetsEndToEnd:
    def test_demo_reference_and_target(self, demo_reference_path, demo_target_path, tmp_path):
        reference = load_image(demo_reference_path)
        target = load_image(demo_target_path)
        assert reference.warnings == () and target.warnings == ()
        assert (reference.width, reference.height) == (960, 540)
        assert (target.width, target.height) == (960, 540)

        session = GradingSession()
        session.set_reference(reference)
        session.set_target(target)
        assert session.analyze_all() == (True, True)
        compatibility = session.compatibility
        assert compatibility is not None
        codes = [issue.code for issue in compatibility.issues]
        # The neutral flat demo target triggers the documented warnings.
        assert "exposure_mismatch" in codes
        assert "flat_or_log_target" in codes
        assert "large_color_distribution_shift" in codes
        assert compatibility.status == "caution"

        result = session.generate(intensity=0.85, lut_size=33)
        assert result.analyzed_reference is False and result.analyzed_target is False
        assert result.lut.title == "ColorForge Look 85% 33"
        assert result.preview_original.shape == (540, 960, 3)
        assert result.validation.within_tolerance is True
        assert result.validation.mae_levels < 0.5
        assert result.validation.p95_levels < 1.0
        assert result.validation.sample_count == VALIDATION_MAX_SAMPLES == 120_000

        path = tmp_path / "demo_look.cube"
        exported = session.export_lut(path)
        assert exported.verified and exported.size == 33
        assert exported.file_size_bytes == path.stat().st_size
        reloaded = read_cube_file(path)
        assert reloaded.size == 33
        # The exported file applies to the original preview within tolerance.
        via_file = apply_lut(reloaded, result.preview_original.astype(np.float64) / 255.0) * 255.0
        errors = np.abs(via_file - result.preview_graded.astype(np.float64))
        assert float(errors.mean()) <= 1.0
        assert float(np.percentile(errors, 95)) <= 2.0

    def test_demo_frame_pipeline(self, demo_reference_path, demo_video_path, tmp_path):
        from ai_colorist.media.video_extractor import extract_frame

        reference = load_image(demo_reference_path)
        frame = extract_frame(demo_video_path, 1.5)
        assert frame.source_kind == "video_frame" and frame.source_note == "demo_clip.mp4 @ 00:00:01.500"

        session = GradingSession()
        session.set_reference(reference)
        session.set_target(frame)
        report = session.analyze_target()
        assert report.width == 480 and report.height == 270
        result = session.generate(intensity=0.7, lut_size=33)
        assert result.preview_original.shape == (270, 480, 3)
        assert result.validation.within_tolerance is True
        exported = session.export_lut(tmp_path / "frame_look.cube")
        assert exported.verified and exported.entries == 33**3


def test_dataclasses_are_frozen():
    import dataclasses

    from ai_colorist.core import color_engine

    for cls in (GenerationResult, ExportResult, LUTPreviewComparison):
        assert dataclasses.is_dataclass(cls)
        assert cls.__dataclass_params__.frozen is True
    assert color_engine.VALIDATION_MAE_TOLERANCE == 1.0
