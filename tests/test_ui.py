"""Tk smoke tests for ``MainWindow``: sync API, async worker plumbing, errors.

These tests construct the real CustomTkinter window, so they need a working Tk
display.  On a machine without one they are skipped rather than failed.  The
window is withdrawn to avoid stealing focus while tests run.
"""

from __future__ import annotations

import time
import tkinter as tk
from pathlib import Path

import numpy as np
import pytest

ctk = pytest.importorskip("customtkinter")

from ai_colorist.core.color_engine import ExportResult, GenerationResult, GradingSession  # noqa: E402
from ai_colorist.lut.lut_validator import read_cube_file  # noqa: E402
from ai_colorist.media.image_loader import LoadedImage  # noqa: E402
from ai_colorist.ui import main_window as main_window_module  # noqa: E402
from ai_colorist.ui.main_window import MainWindow  # noqa: E402
from ai_colorist.utils.config import (  # noqa: E402
    APP_TITLE,
    DEFAULT_INTENSITY,
    DEFAULT_LUT_SIZE,
    LUT_SIZES,
)
from ai_colorist.utils.errors import (  # noqa: E402
    ColoristError,
    FrameExtractionError,
    ImageLoadError,
    LUTExportError,
    PipelineError,
    VideoLoadError,
    VideoTimestampError,
)
from helpers import make_image, save_rgb  # noqa: E402


# ---------------------------------------------------------------------------
# Fixtures and helpers
# ---------------------------------------------------------------------------
def _pump(window: MainWindow, timeout: float = 45.0, predicate=None) -> None:
    """Process Tk events (including ``after`` polls) until ``predicate`` holds."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            window.update()
        except tk.TclError:
            break
        if predicate is None or predicate():
            return
        time.sleep(0.01)
    if predicate is not None and predicate():
        return
    raise AssertionError("Timed out waiting for the Tk event loop / worker job")


@pytest.fixture()
def window():
    try:
        win = MainWindow()
    except tk.TclError as exc:  # pragma: no cover - headless CI only
        pytest.skip(f"Tk display unavailable: {exc}")
    win.withdraw()
    win.update_idletasks()
    try:
        yield win
    finally:
        try:
            win.on_close()
        except Exception:  # pragma: no cover - teardown best effort
            pass


@pytest.fixture()
def small_sources(tmp_path):
    """Small synthetic warm reference / cool target PNG files for fast UI tests."""
    ref = save_rgb(tmp_path / "reference.png", make_image(96, 72, mode="warm"))
    tgt = save_rgb(tmp_path / "target.png", make_image(96, 72, mode="cool"))
    return ref, tgt


@pytest.fixture()
def loaded_window(window, small_sources):
    ref, tgt = small_sources
    window.load_reference_sync(ref)
    window.load_target_sync(tgt)
    return window


@pytest.fixture()
def generated_window(loaded_window):
    loaded_window.set_intensity(0.6)
    loaded_window.set_lut_size(17)
    loaded_window.generate_sync()
    return loaded_window


@pytest.fixture()
def error_dialogs(monkeypatch):
    """Capture ``messagebox.showerror`` calls made from the main window."""
    calls: list[tuple[str, str]] = []

    def record(title, message, **kwargs):
        calls.append((title, message))

    monkeypatch.setattr(main_window_module.messagebox, "showerror", record)
    return calls


# ---------------------------------------------------------------------------
# Construction and passive controls
# ---------------------------------------------------------------------------
class TestWindowConstruction:
    def test_initial_state(self, window):
        assert window.title() == APP_TITLE
        assert isinstance(window.session, GradingSession)
        assert window.session.last_result is None
        assert window.video_info is None
        assert window.export_result is None
        assert window.intensity == pytest.approx(DEFAULT_INTENSITY)
        assert window.lut_size == DEFAULT_LUT_SIZE == 33
        assert window.viewer.mode == "after"
        assert window.viewer.has_preview is False
        assert window.export_panel.can_export is False
        assert window.mode_selector.get() == "After"
        assert "Ready" in window.status_label.cget("text")
        assert "Generate" in window.controls.generate_button.cget("text")
        assert "Export" in window.export_panel.export_button.cget("text")

    def test_accepts_injected_session(self):
        session = GradingSession()
        try:
            win = MainWindow(session=session)
        except tk.TclError as exc:  # pragma: no cover - headless CI only
            pytest.skip(f"Tk display unavailable: {exc}")
        try:
            assert win.session is session
            assert session.last_result is None
        finally:
            win.on_close()

    def test_preview_slider_is_disabled_until_split_mode(self, window):
        assert window.split_slider.cget("state") == "disabled"
        window.set_preview_mode("split")
        assert window.split_slider.cget("state") == "normal"
        window.set_preview_mode("before")
        assert window.split_slider.cget("state") == "disabled"


class TestControls:
    def test_set_intensity_clamps_and_updates_label(self, window):
        window.set_intensity(0.42)
        assert window.intensity == pytest.approx(0.42, abs=1e-6)
        assert window.controls.intensity_value_label.cget("text") == "42%"
        # Without a generated result the viewer meta line stays result-agnostic.
        assert window.preview_info_label.cget("text") == "No preview yet."

        window.set_intensity(-0.5)
        assert window.intensity == 0.0
        assert window.controls.intensity_value_label.cget("text") == "0%"

        window.set_intensity(2.0)
        assert window.intensity == 1.0
        assert window.controls.intensity_value_label.cget("text") == "100%"

        window.set_intensity(float("nan"))
        assert window.intensity == 0.0

    def test_set_intensity_rejects_non_numeric(self, window):
        with pytest.raises(ValueError):
            window.set_intensity("bright")  # type: ignore[arg-type]
        assert window.intensity == pytest.approx(DEFAULT_INTENSITY)

    @pytest.mark.parametrize("size", LUT_SIZES)
    def test_set_lut_size_accepts_supported_sizes(self, window, size):
        window.set_lut_size(size)
        assert window.lut_size == size
        assert window.controls.lut_selector.get() == str(size)
        nodes_label = window.controls.lut_nodes_label.cget("text")
        assert f"{size}\u00b3" in nodes_label and f"{size ** 3:,}" in nodes_label

    @pytest.mark.parametrize("bad", [16, 32, 64, 0, -17, 33.0, "33", True, False, None])
    def test_set_lut_size_rejects_invalid(self, window, bad):
        window.set_lut_size(65)
        with pytest.raises(ValueError):
            window.set_lut_size(bad)  # type: ignore[arg-type]
        assert window.lut_size == 65

    def test_set_preview_mode_updates_viewer_and_selector(self, window):
        for mode in ("before", "split", "after"):
            window.set_preview_mode(mode)
            assert window.viewer.mode == mode
            assert window.mode_selector.get() == mode.capitalize()

        window.set_preview_mode("  SPLIT ")
        assert window.viewer.mode == "split"

    @pytest.mark.parametrize("bad", ["", "side-by-side", "AFTER! ", None])
    def test_set_preview_mode_rejects_unknown(self, window, bad):
        window.set_preview_mode("before")
        with pytest.raises(ValueError):
            window.set_preview_mode(bad)  # type: ignore[arg-type]
        assert window.viewer.mode == "before"


# ---------------------------------------------------------------------------
# Synchronous workflow
# ---------------------------------------------------------------------------
class TestSyncLoading:
    def test_load_reference_clears_analysis_and_preview(self, window, small_sources):
        ref, _ = small_sources
        loaded = window.load_reference_sync(ref)
        assert isinstance(loaded, LoadedImage)
        assert window.session.reference is loaded
        assert window.reference_badge.cget("text") == "LOADED"
        assert window.reference_name_label.cget("text") == "reference.png"
        assert "96\u00d772" in window.reference_meta_label.cget("text")
        assert window.session.reference_report is None
        assert window.analysis_panel._reference_report is None
        assert window.viewer.has_preview is False
        assert window.export_panel.can_export is False
        assert "Reference loaded" in window.status_label.cget("text")

    def test_load_target_clears_video_state(self, loaded_window, small_sources, tmp_path):
        window = loaded_window
        window.generate_sync()
        assert window.session.last_result is not None and window.viewer.has_preview

        new_target = save_rgb(tmp_path / "other.png", make_image(80, 60, mode="bright"))
        loaded = window.load_target_sync(new_target)
        assert window.session.target is loaded
        assert window.target_badge.cget("text") == "LOADED"
        assert window.target_name_label.cget("text") == "other.png"
        assert window.video_info is None
        assert window.video_badge.cget("text") == "NOT SET"
        assert window.video_info_label.cget("text") == "No video imported yet."
        # Stale analysis, preview and export availability are cleared.
        assert window.session.target_report is None
        assert window.session.last_result is None
        assert window.analysis_panel._target_report is None
        assert window.viewer.has_preview is False
        assert window.export_panel.can_export is False
        assert window.export_result is None
        assert "Target loaded" in window.status_label.cget("text")

    def test_loading_warning_is_shown(self, window, tmp_path):
        rgba = np.zeros((12, 10, 4), dtype=np.uint8)
        rgba[..., :3] = (200, 100, 50)
        path = tmp_path / "alpha.png"
        from PIL import Image

        Image.fromarray(rgba, mode="RGBA").save(path)
        loaded = window.load_reference_sync(path)
        assert loaded.warnings and "alpha" in loaded.warnings[0].lower()
        warning_text = window.reference_warning_label.cget("text")
        assert "alpha" in warning_text.lower()

    def test_invalid_loads_raise_colorist_errors_without_changing_state(self, window, tmp_path):
        missing = tmp_path / "ghost.png"
        with pytest.raises(ImageLoadError):
            window.load_reference_sync(missing)
        assert window.session.reference is None
        assert window.reference_badge.cget("text") == "NOT SET"

        corrupt = tmp_path / "corrupt.png"
        corrupt.write_bytes(b"not an image")
        with pytest.raises(ImageLoadError):
            window.load_target_sync(corrupt)
        assert window.session.target is None
        assert window.target_badge.cget("text") == "NOT SET"

        unsupported = tmp_path / "notes.txt"
        unsupported.write_text("hello", encoding="utf-8")
        with pytest.raises(ImageLoadError):
            window.load_reference_sync(unsupported)


class TestSyncAnalysisAndGenerate:
    def test_analyze_single_sides(self, loaded_window):
        window = loaded_window
        ref_report = window.analyze_reference_sync()
        assert window.session.reference_report is ref_report
        assert window.analysis_panel._reference_report is ref_report
        assert window.session.compatibility is None
        assert "Reference analysed" in window.status_label.cget("text")

        target_report = window.analyze_target_sync()
        assert window.session.target_report is target_report
        assert window.analysis_panel._target_report is target_report
        assert window.analysis_panel._compatibility is window.session.compatibility
        assert window.session.compatibility is not None
        assert "Target analysed" in window.status_label.cget("text")

    def test_single_analysis_requires_input(self, window):
        with pytest.raises(PipelineError):
            window.analyze_reference_sync()
        with pytest.raises(PipelineError):
            window.analyze_target_sync()
        assert window.analysis_panel._reference_report is None
        assert window.analysis_panel._target_report is None

    def test_generate_updates_preview_panels_and_export_state(self, generated_window, small_sources):
        window = generated_window
        result = window.session.last_result
        assert isinstance(result, GenerationResult)
        assert result.intensity == pytest.approx(0.6)
        assert result.lut_size == 17
        assert result.lut.title == "ColorForge Look 60% 17"

        # Viewer now holds the before/after pair and renders the selected mode.
        assert window.viewer.has_preview is True
        np.testing.assert_array_equal(window.viewer.before, result.preview_original)
        np.testing.assert_array_equal(window.viewer.after, result.preview_graded)
        assert window.viewer.mode == "after"

        # Analysis panel reflects cached session reports plus validation.
        assert window.analysis_panel._reference_report is window.session.reference_report
        assert window.analysis_panel._target_report is window.session.target_report
        assert window.analysis_panel._compatibility is window.session.compatibility
        assert window.analysis_panel._validation is result.validation
        assert window.analysis_panel._validation_lut_size == 17
        validation_text = window.preview_validation_label.cget("text")
        assert "MAE" in validation_text and "P95" in validation_text

        # Export becomes available and generation is announced.
        assert window.export_panel.can_export is True
        assert window.export_panel._result is result
        assert window.export_result is None
        assert window.lut_size == 17  # generation does not change the controls
        status = window.status_label.cget("text")
        assert "Look generated" in status and "17\u00b3 LUT" in status
        assert "validation within tolerance" in status

    def test_generate_without_inputs_raises_and_leaves_ui_empty(self, window, error_dialogs):
        with pytest.raises(PipelineError):
            window.generate_sync()
        assert window.session.last_result is None
        assert window.viewer.has_preview is False
        assert window.export_panel.can_export is False
        assert error_dialogs == []  # sync callers handle the exception themselves

    def test_generate_invalid_controls_raises(self, loaded_window):
        window = loaded_window
        window.controls._lut_size = 32  # bypass setter validation to reach the engine
        with pytest.raises(PipelineError):
            window.generate_sync()
        assert window.session.last_result is None
        assert window.viewer.has_preview is False

    def test_regenerate_sync_requires_previous_result(self, loaded_window):
        window = loaded_window
        assert window.regenerate_sync() is None
        assert window.session.last_result is None

    def test_regenerate_sync_applies_new_controls(self, generated_window):
        window = generated_window
        first = window.session.last_result
        window.set_intensity(0.25)
        window.set_lut_size(33)
        # Passive setters do not regenerate on their own.
        assert window.session.last_result is first

        second = window.regenerate_sync()
        assert isinstance(second, GenerationResult)
        assert second is not first
        assert second.intensity == pytest.approx(0.25)
        assert second.lut_size == 33
        assert second.lut.title == "ColorForge Look 25% 33"
        assert window.session.last_result is second
        assert window.analysis_panel._validation is second.validation
        np.testing.assert_array_equal(window.viewer.after, second.preview_graded)

    def test_regenerate_sync_returns_none_when_inputs_missing(self, generated_window):
        window = generated_window
        window.session.target = None
        try:
            assert window.regenerate_sync() is None
        finally:
            window.session.target = None  # fixture teardown only destroys the window

    def test_reset_controls_without_result(self, window):
        window.set_intensity(0.2)
        window.set_lut_size(65)
        window.set_preview_mode("split")
        window.reset_controls_sync()
        assert window.intensity == pytest.approx(DEFAULT_INTENSITY)
        assert window.lut_size == DEFAULT_LUT_SIZE == 33
        assert window.viewer.mode == "after"
        assert window.viewer.split_position == pytest.approx(0.5)
        assert window.session.last_result is None
        assert "reset" in window.status_label.cget("text").lower()

    def test_reset_controls_regenerates_with_defaults(self, generated_window):
        window = generated_window
        window.set_preview_mode("split")
        window.reset_controls_sync()
        result = window.session.last_result
        assert result.intensity == pytest.approx(1.0)
        assert result.lut_size == 33
        assert result.lut.title == "ColorForge Look 100% 33"
        assert window.viewer.mode == "after"
        assert window.viewer.split_position == pytest.approx(0.5)
        assert window.analysis_panel._validation is result.validation
        assert window.export_panel.can_export is True


class TestSyncExport:
    def test_export_lut_sync_writes_verified_file(self, generated_window, tmp_path):
        window = generated_window
        target = tmp_path / "out" / "ui_look.cube"
        exported = window.export_lut_sync(target)
        assert isinstance(exported, ExportResult)
        assert exported.verified is True
        assert exported.path == target
        assert exported.size == 17
        assert exported.entries == 17**3
        assert window.export_result is exported
        assert window.export_panel.last_export is exported
        assert window.export_panel.can_export is True
        assert target.is_file() and target.stat().st_size == exported.file_size_bytes
        reloaded = read_cube_file(target)
        assert reloaded.size == 17 and reloaded.title == "ColorForge Look 60% 17"
        status = window.status_label.cget("text")
        assert "exported and verified" in status and "ui_look.cube" in status

    def test_export_accepts_string_path(self, generated_window, tmp_path):
        target = tmp_path / "as_string.cube"
        exported = generated_window.export_lut_sync(str(target))
        assert exported.verified and exported.path == target

    def test_export_without_result_raises(self, window, tmp_path):
        target = tmp_path / "nothing.cube"
        with pytest.raises(PipelineError):
            window.export_lut_sync(target)
        assert not target.exists()
        assert window.export_result is None

    def test_export_failure_raises_lut_export_error(self, generated_window, tmp_path):
        folder = tmp_path / "folder.cube"
        folder.mkdir()
        with pytest.raises(LUTExportError):
            generated_window.export_lut_sync(folder)
        assert generated_window.export_result is None
        assert generated_window.export_panel._result is generated_window.session.last_result


# ---------------------------------------------------------------------------
# Video import / frame extraction (synchronous)
# ---------------------------------------------------------------------------
class TestSyncVideo:
    def test_import_video_sync_sets_target_and_metadata(self, window, demo_video_path):
        frame = window.import_video_sync(demo_video_path, "00:00:01.500")
        assert isinstance(frame, LoadedImage)
        assert frame.source_kind == "video_frame"
        assert frame.source_note == "demo_clip.mp4 @ 00:00:01.500"
        assert window.video_info is not None
        assert window.video_info.path == demo_video_path
        assert window.session.target is frame
        assert window.target_badge.cget("text") == "VIDEO FRAME"
        assert window.target_name_label.cget("text") == "demo_clip.mp4"
        assert window.video_badge.cget("text") == "LOADED"
        assert "480\u00d7270" in window.target_meta_label.cget("text")
        assert "00:00:01.500" in window.target_meta_label.cget("text")
        assert window.timestamp_entry.get() == "00:00:01.500"
        assert window.viewer.has_preview is False
        assert "Video frame loaded" in window.status_label.cget("text")
        assert window.extract_button.cget("state") == "normal"

    def test_extract_frame_sync_uses_entry_and_explicit_timestamp(self, window, demo_video_path):
        window.import_video_sync(demo_video_path, "00:00:01.500")
        first = window.session.target

        window.timestamp_entry.delete(0, "end")
        window.timestamp_entry.insert(0, "00:00:00.500")
        second = window.extract_frame_sync()
        assert second is not first
        assert second.source_note == "demo_clip.mp4 @ 00:00:00.500"
        assert window.session.target is second
        assert window.timestamp_entry.get() == "00:00:00.500"

        third = window.extract_frame_sync("00:00:02.000")
        assert third.source_note == "demo_clip.mp4 @ 00:00:02.000"
        assert window.session.target is third
        assert window.timestamp_entry.get() == "00:00:02.000"

    def test_extract_frame_sync_requires_imported_video(self, window):
        with pytest.raises(PipelineError):
            window.extract_frame_sync("00:00:00.500")

    def test_import_video_sync_invalid_inputs(self, window, demo_video_path, tmp_path):
        with pytest.raises(VideoLoadError):
            window.import_video_sync(tmp_path / "missing.mp4")
        fake = tmp_path / "fake.mp4"
        fake.write_bytes(b"not a video")
        with pytest.raises(VideoLoadError):
            window.import_video_sync(fake)
        with pytest.raises(VideoTimestampError):
            window.import_video_sync(demo_video_path, "not-a-time")
        with pytest.raises(FrameExtractionError):
            window.import_video_sync(demo_video_path, "00:00:10.000")
        assert window.video_info is None
        assert window.session.target is None
        assert window.target_badge.cget("text") == "NOT SET"
        assert window.timestamp_entry.get() == "00:00:00.000"

    def test_load_target_video_replaces_frame_and_hides_video_metadata(
        self, window, demo_video_path, small_sources
    ):
        window.import_video_sync(demo_video_path, "00:00:01.500")
        assert window.video_info is not None
        _, target_path = small_sources
        image = window.load_target_sync(target_path)
        assert window.session.target is image
        assert window.video_info is None
        assert window.video_badge.cget("text") == "NOT SET"
        assert window.target_badge.cget("text") == "LOADED"
        assert window.extract_button.cget("state") == "disabled"


# ---------------------------------------------------------------------------
# Asynchronous worker plumbing
# ---------------------------------------------------------------------------
class TestAsyncWorkers:
    def test_async_generate_completion_on_main_thread(self, loaded_window):
        window = loaded_window
        window.set_intensity(0.6)
        window.set_lut_size(17)
        applied: list[GenerationResult] = []
        original_apply = window._apply_generation

        def spy(result):
            applied.append(result)
            original_apply(result)

        window._apply_generation = spy  # type: ignore[method-assign]
        window.controls.generate_button.invoke()
        # The button dispatched a background job and busy state was applied.
        assert window._busy is True
        assert window.controls.generate_button.cget("state") == "disabled"
        assert window.export_panel.can_export is False

        _pump(
            window,
            predicate=lambda: (not window._busy) and window.session.last_result is not None,
        )
        result = window.session.last_result
        assert applied == [result]
        assert window.viewer.has_preview is True
        assert window.export_panel.can_export is True
        assert window.controls.generate_button.cget("state") == "normal"
        assert window.controls.reset_button.cget("state") == "normal"

    def test_async_analyze_reference_updates_panel(self, loaded_window):
        window = loaded_window
        window.analysis_panel.analyze_reference_button.invoke()
        assert window._busy is True
        _pump(window, predicate=lambda: (not window._busy) and window.session.reference_report is not None)
        assert window.analysis_panel._reference_report is window.session.reference_report
        assert "Reference analysed" in window.status_label.cget("text")

    def test_async_error_shows_dialog_and_recovers(self, window, error_dialogs):
        # No inputs loaded: the generate job raises PipelineError in the worker.
        window.controls.generate_button.invoke()
        _pump(window, predicate=lambda: (not window._busy) and len(error_dialogs) == 1)
        title, message = error_dialogs[0]
        assert title == APP_TITLE
        assert "Load both" in message or "No reference image" in message
        assert "Traceback" not in message
        assert "failed" in window.status_label.cget("text").lower()
        # Busy state is released and the UI remains usable afterwards.
        assert window.controls.generate_button.cget("state") == "normal"
        assert window.export_panel.can_export is False
        assert window.session.last_result is None

    def test_async_unexpected_exception_is_wrapped(self, window, error_dialogs):
        def boom():
            raise ZeroDivisionError("division by zero")

        assert window._run_async(boom, lambda value: None, "Testing failure") is True
        _pump(window, predicate=lambda: (not window._busy) and len(error_dialogs) == 1)
        title, message = error_dialogs[0]
        assert title == APP_TITLE
        assert message.startswith("Unexpected error:")
        assert "division by zero" in message
        assert "Testing failure failed" in window.status_label.cget("text")

    def test_second_job_is_refused_while_busy(self, window, error_dialogs):
        gate = {"release": False}

        def slow():
            deadline = time.monotonic() + 10.0
            while not gate["release"] and time.monotonic() < deadline:
                time.sleep(0.005)
            return "done"

        delivered = []
        assert window._run_async(slow, delivered.append, "Slow job") is True
        assert window._run_async(lambda: "other", delivered.append, "Second job") is False
        assert window._busy is True
        gate["release"] = True
        _pump(window, predicate=lambda: (not window._busy) and delivered == ["done"])
        assert delivered == ["done"]
        assert error_dialogs == []

    def test_changes_during_generation_queue_single_regeneration(self, loaded_window):
        window = loaded_window
        window.set_intensity(0.6)
        window.set_lut_size(17)
        window.generate_sync()
        initial = window.session.last_result
        assert initial.intensity == pytest.approx(0.6)

        applied: list[tuple[float, int, str]] = []
        original_apply = window._apply_generation

        def spy(result):
            applied.append((result.intensity, result.lut_size, result.lut.title))
            original_apply(result)

        window._apply_generation = spy  # type: ignore[method-assign]

        submitted: list[str] = []
        real_run_async = window._run_async

        def counting_run_async(work, on_success, description):
            submitted.append(description)
            return real_run_async(work, on_success, description)

        window._run_async = counting_run_async  # type: ignore[method-assign]

        window._start_generate()  # async job at 0.6 / 17
        assert window._busy is True
        # While that job runs, change both controls repeatedly.
        window.set_intensity(0.25)
        window._request_regenerate()
        window.set_intensity(0.75)
        window._request_regenerate()
        window.set_lut_size(33)
        window._request_regenerate()

        def settled():
            return (
                not window._busy
                and window.session.last_result is not None
                and window.session.last_result.intensity == pytest.approx(0.75)
                and window.session.last_result.lut_size == 33
                and not window._pending_regenerate
            )

        _pump(window, predicate=settled)
        # One initial job + exactly one queued regeneration with the latest values.
        assert submitted == ["Analyzing and generating look", "Regenerating look"]
        assert applied[-1] == (0.75, 33, "ColorForge Look 75% 33")
        final = window.session.last_result
        assert final is not initial
        assert window.viewer.after is not None
        np.testing.assert_array_equal(window.viewer.after, final.preview_graded)
        assert window.export_panel.can_export is True

    def test_async_export_via_dialog(self, generated_window, tmp_path, monkeypatch):
        window = generated_window
        target = tmp_path / "async_export.cube"
        monkeypatch.setattr(
            main_window_module.filedialog,
            "asksaveasfilename",
            lambda **kwargs: str(target),
        )
        monkeypatch.setattr(main_window_module.messagebox, "showerror", lambda *a, **k: None)
        window._start_export()
        assert window._busy is True
        _pump(window, predicate=lambda: (not window._busy) and window.export_result is not None)
        exported = window.export_result
        assert exported.verified is True
        assert exported.path == target and target.is_file()
        assert window.export_panel.last_export is exported
        assert window.export_panel.can_export is True
        assert "exported and verified" in window.status_label.cget("text")

    def test_async_export_cancel_does_nothing(self, generated_window, monkeypatch):
        window = generated_window
        monkeypatch.setattr(main_window_module.filedialog, "asksaveasfilename", lambda **kwargs: "")
        window._start_export()
        assert window._busy is False
        assert window.export_result is None

    def test_async_export_failure_shows_error_and_keeps_lut(
        self, generated_window, tmp_path, monkeypatch, error_dialogs
    ):
        window = generated_window
        folder = tmp_path / "is_a_folder.cube"
        folder.mkdir()
        monkeypatch.setattr(
            main_window_module.filedialog,
            "asksaveasfilename",
            lambda **kwargs: str(folder),
        )
        window._start_export()
        _pump(window, predicate=lambda: (not window._busy) and len(error_dialogs) >= 1)
        assert any("directory" in message.lower() for _, message in error_dialogs)
        assert window.export_result is None
        assert window.export_panel.can_export is True
        assert window.session.last_result is not None

    def test_async_extract_frame_worker(self, window, demo_video_path, error_dialogs):
        window.import_video_sync(demo_video_path, "00:00:01.500")
        window.timestamp_entry.delete(0, "end")
        window.timestamp_entry.insert(0, "00:00:00.500")
        window.extract_button.invoke()
        assert window._busy is True
        _pump(
            window,
            predicate=lambda: (not window._busy)
            and window.session.target is not None
            and window.session.target.source_note == "demo_clip.mp4 @ 00:00:00.500",
        )
        assert window.timestamp_entry.get() == "00:00:00.500"
        assert error_dialogs == []

    def test_async_extract_frame_bad_timestamp_reports_error(
        self, window, demo_video_path, error_dialogs
    ):
        window.import_video_sync(demo_video_path, "00:00:01.500")
        window.timestamp_entry.delete(0, "end")
        window.timestamp_entry.insert(0, "99:99")
        window.extract_button.invoke()
        _pump(window, predicate=lambda: (not window._busy) and len(error_dialogs) == 1)
        title, message = error_dialogs[0]
        assert title == APP_TITLE
        assert "99:99" in message
        # The previous frame stays the active target after a failed extraction.
        assert window.session.target is not None
        assert window.session.target.source_note == "demo_clip.mp4 @ 00:00:01.500"


# ---------------------------------------------------------------------------
# Preview composition (before / after / split)
# ---------------------------------------------------------------------------
class TestPreviewComposition:
    def test_before_and_after_modes_select_matching_image(self, window):
        before = np.full((20, 40, 3), (200, 30, 10), dtype=np.uint8)
        after = np.full((20, 40, 3), (10, 30, 200), dtype=np.uint8)
        window.viewer.set_images(before, after)

        window.set_preview_mode("before")
        np.testing.assert_array_equal(window.viewer._compose(), before)
        window.set_preview_mode("after")
        np.testing.assert_array_equal(window.viewer._compose(), after)

    def test_split_composes_left_before_right_after_with_divider(self, window):
        from ai_colorist.ui.image_viewer import DIVIDER_RGB

        before = np.full((20, 40, 3), (200, 30, 10), dtype=np.uint8)
        after = np.full((20, 40, 3), (10, 30, 200), dtype=np.uint8)
        window.viewer.set_images(before, after)
        window.set_preview_mode("split")
        window._on_split_move(50)

        composed = window.viewer._compose()
        assert composed.shape == before.shape and composed.dtype == np.uint8
        divider = np.asarray(DIVIDER_RGB, dtype=np.uint8)
        # 50 % of 40 = cut at column 20; the 2 px divider covers columns 19-20.
        np.testing.assert_array_equal(composed[:, :19], before[:, :19])
        np.testing.assert_array_equal(composed[:, 19:21], np.broadcast_to(divider, (20, 2, 3)))
        np.testing.assert_array_equal(composed[:, 21:], after[:, 21:])

        # Moving the split slider invalidates the cache and moves the divider.
        window._on_split_move(25)
        moved = window.viewer._compose()
        np.testing.assert_array_equal(moved[:, :9], before[:, :9])
        np.testing.assert_array_equal(moved[:, 9:11], np.broadcast_to(divider, (20, 2, 3)))
        np.testing.assert_array_equal(moved[:, 11:], after[:, 11:])
        assert window.split_value_label.cget("text") == "25%"

    def test_split_extremes_and_single_image(self, window):
        before = np.full((12, 20, 3), (180, 40, 20), dtype=np.uint8)
        after = np.full((12, 20, 3), (20, 40, 180), dtype=np.uint8)
        window.viewer.set_images(before, after)
        window.set_preview_mode("split")

        window.viewer.set_split_position(0.0)
        np.testing.assert_array_equal(window.viewer._compose(), after)
        window.viewer.set_split_position(1.0)
        np.testing.assert_array_equal(window.viewer._compose(), before)

        window.viewer.set_images(None, after)
        window.viewer.set_split_position(0.5)
        np.testing.assert_array_equal(window.viewer._compose(), after)

    def test_clear_hides_preview_and_composition(self, window):
        before = np.full((12, 20, 3), (180, 40, 20), dtype=np.uint8)
        after = np.full((12, 20, 3), (20, 40, 180), dtype=np.uint8)
        window.viewer.set_images(before, after)
        assert window.viewer.has_preview is True
        assert window.viewer._compose() is not None
        window.viewer.clear()
        assert window.viewer.has_preview is False
        assert window.viewer._compose() is None
        assert window.viewer.before is None and window.viewer.after is None


# ---------------------------------------------------------------------------
# Closing
# ---------------------------------------------------------------------------
class TestClose:
    def test_on_close_is_idempotent_and_cancels_polling(self):
        try:
            win = MainWindow()
        except tk.TclError as exc:  # pragma: no cover - headless CI only
            pytest.skip(f"Tk display unavailable: {exc}")
        try:
            assert win._poll_after_id is not None
            win.on_close()
            assert win._closing is True
            assert win._poll_after_id is None
            # Repeated close and late worker callbacks must be harmless.
            win.on_close()
            assert win._run_async(lambda: 1, lambda value: None, "Late job") is False
            win._poll_jobs()
            win._finish_job_error(RuntimeError("late"), "Late job")
            assert win._closing is True
        finally:
            win.on_close()

    def test_callbacks_after_close_do_not_touch_widgets_or_show_dialogs(self, error_dialogs):
        try:
            win = MainWindow()
        except tk.TclError as exc:  # pragma: no cover - headless CI only
            pytest.skip(f"Tk display unavailable: {exc}")
        win.on_close()
        # Worker completions that arrive after close are dropped silently.
        win._finish_job_error(RuntimeError("after close"), "Closing job")
        win._finish_job_success("late", lambda value: error_dialogs.append(("bad", value)), "Closing job")
        assert error_dialogs == []
