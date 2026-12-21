"""Grading controls and LUT export panel for Abomorad ColorForge.

``GradingControls`` owns the intensity slider, LUT grid-size selector and the
Analyze & Generate / Reset Controls buttons.  ``ExportPanel`` owns the
``Export .cube`` button, the generated-LUT summary, the export result state
(path, size, verification) and the short DaVinci Resolve 21 Free instructions.

Both panels are passive about threading: they only invoke the callbacks they
were given, and all widget mutation happens on the Tk main thread.
"""

from __future__ import annotations

import math
from pathlib import Path
import tkinter as tk
from typing import Any, Callable

import customtkinter as ctk

from ai_colorist.core.color_engine import ExportResult, GenerationResult
from ai_colorist.utils.config import (
    DEFAULT_INTENSITY,
    DEFAULT_LUT_SIZE,
    LUT_SIZES,
    format_file_size,
)
from ai_colorist.ui.theme import (
    ACCENT,
    ACCENT_DISABLED,
    ACCENT_DISABLED_TEXT,
    ACCENT_HOVER,
    ACCENT_TEXT,
    BG_INPUT,
    BG_PANEL,
    BG_RAISED,
    BG_RAISED_HOVER,
    BG_SUBCARD,
    BORDER,
    BORDER_STRONG,
    CORNER_RADIUS,
    CRITICAL,
    INPUT_RADIUS,
    RIGHT_WRAP,
    SLIDER_TRACK,
    SUBCARD_RADIUS,
    SUCCESS,
    SUCCESS_SOFT,
    TEAL,
    TEAL_SOFT,
    TEXT,
    TEXT_DISABLED,
    TEXT_FAINT,
    TEXT_MUTED,
    WARNING,
    font,
    mix_hex,
    tint,
)
from ai_colorist.ui.widgets import Badge, SubCard, clear_children

# Export button (strong secondary action: green-tinted, never competes with the amber primary).
_EXPORT_BG = mix_hex(SUCCESS, BG_PANEL, 0.22)
_EXPORT_BG_HOVER = mix_hex(SUCCESS, BG_PANEL, 0.34)
_EXPORT_BORDER = mix_hex(SUCCESS, BG_PANEL, 0.62)
_EXPORT_TEXT = "#bfe9d2"

_RESOLVE_INSTRUCTION = (
    "Color page \u2192 LUTs \u2192 Import LUT \u2192 choose the .cube file, then apply it to a node "
    "manually. Global look only: no masks, windows, keys, grain, glow or automatic node changes."
)


def _safe_intensity(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Intensity must be a number between 0 and 1, got {value!r}") from exc
    if math.isnan(number):
        number = 0.0
    return min(1.0, max(0.0, number))


class GradingControls(ctk.CTkFrame):
    """Card with intensity slider, LUT size selector, Generate and Reset buttons."""

    def __init__(
        self,
        master: Any,
        *,
        on_generate: Callable[[], Any] | None = None,
        on_reset: Callable[[], Any] | None = None,
        on_intensity_release: Callable[[float], Any] | None = None,
        on_lut_size_change: Callable[[int], Any] | None = None,
        initial_intensity: float = DEFAULT_INTENSITY,
        initial_lut_size: int = DEFAULT_LUT_SIZE,
    ) -> None:
        super().__init__(
            master,
            fg_color=BG_PANEL,
            corner_radius=CORNER_RADIUS,
            border_width=1,
            border_color=BORDER,
        )
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._on_generate = on_generate
        self._on_reset = on_reset
        self._on_intensity_release = on_intensity_release
        self._on_lut_size_change = on_lut_size_change
        self._busy = False
        self._lut_size = int(initial_lut_size) if int(initial_lut_size) in LUT_SIZES else DEFAULT_LUT_SIZE

        # -- header ----------------------------------------------------------
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=14, pady=(11, 8))
        header.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(header, text="Grade", font=font(15, "bold"), text_color=TEXT, anchor="w").grid(
            row=0, column=0, sticky="w"
        )
        ctk.CTkLabel(
            header, text="Global look settings", font=font(11), text_color=TEXT_MUTED, anchor="e"
        ).grid(row=0, column=1, sticky="e")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 14))
        body.grid_columnconfigure(0, weight=1)

        # -- intensity -------------------------------------------------------
        intensity_head = ctk.CTkFrame(body, fg_color="transparent")
        intensity_head.grid(row=0, column=0, sticky="ew")
        intensity_head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            intensity_head, text="Intensity", font=font(13), text_color=TEXT, anchor="w"
        ).grid(row=0, column=0, sticky="w")
        self.intensity_value_label = ctk.CTkLabel(
            intensity_head,
            text="100%",
            font=font(15, "bold", mono=True),
            text_color=ACCENT,
            anchor="e",
            width=58,
        )
        self.intensity_value_label.grid(row=0, column=1, sticky="e")

        self.intensity_slider = ctk.CTkSlider(
            body,
            from_=0,
            to=100,
            height=18,
            corner_radius=9,
            button_corner_radius=9,
            button_length=14,
            fg_color=SLIDER_TRACK,
            progress_color=ACCENT,
            button_color=ACCENT,
            button_hover_color=ACCENT_HOVER,
            command=self._on_slider_move,
        )
        self.intensity_slider.grid(row=1, column=0, sticky="ew", pady=(4, 2))
        self.intensity_slider.bind("<ButtonRelease-1>", self._on_slider_release)
        ctk.CTkLabel(
            body,
            text="0% = no change  \u00b7  100% = full look",
            font=font(11),
            text_color=TEXT_FAINT,
            anchor="w",
        ).grid(row=2, column=0, sticky="w", pady=(0, 12))

        # -- LUT size --------------------------------------------------------
        size_head = ctk.CTkFrame(body, fg_color="transparent")
        size_head.grid(row=3, column=0, sticky="ew")
        size_head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(size_head, text="LUT size", font=font(13), text_color=TEXT, anchor="w").grid(
            row=0, column=0, sticky="w"
        )
        self.lut_nodes_label = ctk.CTkLabel(
            size_head, text="", font=font(11, mono=True), text_color=TEXT_MUTED, anchor="e"
        )
        self.lut_nodes_label.grid(row=0, column=1, sticky="e")

        self.lut_selector = ctk.CTkSegmentedButton(
            body,
            values=[str(size) for size in LUT_SIZES],
            command=self._on_size_selected,
            height=32,
            corner_radius=INPUT_RADIUS,
            border_width=2,
            font=font(12, "bold"),
            fg_color="#262b34",
            selected_color="#3c4656",
            selected_hover_color="#475266",
            unselected_color="#1c1f25",
            unselected_hover_color="#262a33",
            text_color=TEXT,
            text_color_disabled=TEXT_FAINT,
        )
        self.lut_selector.grid(row=4, column=0, sticky="ew", pady=(6, 0))

        # -- actions ---------------------------------------------------------
        self.generate_button = ctk.CTkButton(
            body,
            text="Analyze & Generate",
            command=self._handle_generate,
            height=40,
            corner_radius=INPUT_RADIUS,
            border_width=0,
            fg_color=ACCENT,
            hover_color=ACCENT_HOVER,
            text_color=ACCENT_TEXT,
            text_color_disabled=ACCENT_DISABLED_TEXT,
            font=font(13, "bold"),
        )
        self.generate_button.grid(row=5, column=0, sticky="ew", pady=(14, 8))

        self.reset_button = ctk.CTkButton(
            body,
            text="Reset Controls",
            command=self._handle_reset,
            height=32,
            corner_radius=INPUT_RADIUS,
            border_width=1,
            border_color=BORDER_STRONG,
            fg_color=BG_RAISED,
            hover_color=BG_RAISED_HOVER,
            text_color=TEXT,
            text_color_disabled=TEXT_DISABLED,
            font=font(12, "bold"),
        )
        self.reset_button.grid(row=6, column=0, sticky="ew")

        # Initial values (no callbacks fired).
        self.set_intensity(initial_intensity)
        self.set_lut_size(self._lut_size)

    # -- properties / public setters ----------------------------------------
    @property
    def intensity(self) -> float:
        """Current intensity in ``[0, 1]``."""
        return _safe_intensity(self.intensity_slider.get() / 100.0)

    @property
    def lut_size(self) -> int:
        """Current LUT grid size (17, 33 or 65)."""
        return int(self._lut_size)

    def set_intensity(self, value: float) -> float:
        """Clamp to ``[0, 1]``; updates the slider and the % label only."""
        clamped = _safe_intensity(value)
        self.intensity_slider.set(clamped * 100.0)
        self.intensity_value_label.configure(text=f"{int(round(clamped * 100.0))}%")
        return clamped

    def set_lut_size(self, size: int) -> None:
        """Select a LUT size (must be in ``LUT_SIZES``); updates the selector only."""
        if isinstance(size, bool) or not isinstance(size, (int,)):
            raise ValueError(f"LUT size must be one of {LUT_SIZES}, got {size!r}")
        if size not in LUT_SIZES:
            raise ValueError(f"LUT size must be one of {LUT_SIZES}, got {size!r}")
        self._lut_size = int(size)
        self.lut_selector.set(str(self._lut_size))
        self.lut_nodes_label.configure(text=f"{self._lut_size}\u00b3 \u00b7 {self._lut_size ** 3:,} nodes")

    def set_busy(self, busy: bool) -> None:
        """Disable the action buttons while a background job is running.

        The intensity slider and the LUT size selector deliberately stay active:
        changes made during a job are queued by ``MainWindow`` as a single
        pending regeneration with the latest values.
        """
        busy = bool(busy)
        self._busy = busy
        self._apply_button_states()

    def _apply_button_states(self) -> None:
        if self._busy:
            self.generate_button.configure(
                state="disabled", fg_color=ACCENT_DISABLED, hover_color=ACCENT_DISABLED
            )
            self.reset_button.configure(
                state="disabled", fg_color="#1b1d22", hover_color="#1b1d22"
            )
        else:
            self.generate_button.configure(state="normal", fg_color=ACCENT, hover_color=ACCENT_HOVER)
            self.reset_button.configure(state="normal", fg_color=BG_RAISED, hover_color=BG_RAISED_HOVER)

    # -- event handlers ------------------------------------------------------
    def _on_slider_move(self, value: float) -> None:
        # Live % label during drag; regeneration waits for <ButtonRelease-1>.
        try:
            number = float(value)
        except (TypeError, ValueError):
            return
        self.intensity_value_label.configure(text=f"{int(round(max(0.0, min(100.0, number))))}%")

    def _on_slider_release(self, _event: Any = None) -> None:
        if self._on_intensity_release is not None:
            self._on_intensity_release(self.intensity)

    def _on_size_selected(self, value: str) -> None:
        try:
            size = int(value)
        except (TypeError, ValueError):
            return
        if size not in LUT_SIZES:
            return
        self._lut_size = size
        self.lut_nodes_label.configure(text=f"{size}\u00b3 \u00b7 {size ** 3:,} nodes")
        if self._on_lut_size_change is not None:
            self._on_lut_size_change(size)

    def _handle_generate(self) -> None:
        if self._on_generate is not None:
            self._on_generate()

    def _handle_reset(self) -> None:
        if self._on_reset is not None:
            self._on_reset()


class ExportPanel(ctk.CTkFrame):
    """Card with the Export .cube button, LUT info, export status and Resolve steps."""

    def __init__(
        self,
        master: Any,
        *,
        on_export: Callable[[], Any] | None = None,
    ) -> None:
        super().__init__(
            master,
            fg_color=BG_PANEL,
            corner_radius=CORNER_RADIUS,
            border_width=1,
            border_color=BORDER,
        )
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._on_export = on_export
        self._busy = False
        self._result: GenerationResult | None = None
        self._lut_available = False
        self.last_export: ExportResult | None = None

        # -- header ----------------------------------------------------------
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=14, pady=(11, 8))
        header.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(header, text="Export", font=font(15, "bold"), text_color=TEXT, anchor="w").grid(
            row=0, column=0, sticky="w"
        )
        ctk.CTkLabel(
            header, text="DaVinci Resolve .cube", font=font(11), text_color=TEXT_MUTED, anchor="e"
        ).grid(row=0, column=1, sticky="e")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.grid(row=1, column=0, sticky="ew", padx=14, pady=(0, 14))
        body.grid_columnconfigure(0, weight=1)

        self.export_button = ctk.CTkButton(
            body,
            text="Export .cube",
            command=self._handle_export,
            height=36,
            corner_radius=INPUT_RADIUS,
            border_width=1,
            border_color=_EXPORT_BORDER,
            fg_color=_EXPORT_BG,
            hover_color=_EXPORT_BG_HOVER,
            text_color=_EXPORT_TEXT,
            text_color_disabled=TEXT_DISABLED,
            font=font(13, "bold"),
        )
        self.export_button.grid(row=0, column=0, sticky="ew")

        # Generated-LUT summary (rebuilt on each generation).
        self.info_frame = ctk.CTkFrame(body, fg_color="transparent")
        self.info_frame.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        self.info_frame.grid_columnconfigure(0, weight=1)

        # Export outcome (idle / verified / failed), rebuilt on changes.
        self.status_frame = ctk.CTkFrame(body, fg_color="transparent")
        self.status_frame.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        self.status_frame.grid_columnconfigure(0, weight=1)

        # Resolve instructions.
        resolve = SubCard(body)
        resolve.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        ctk.CTkLabel(
            resolve,
            text="IN DAVINCI RESOLVE 21 FREE",
            font=font(10, "bold"),
            text_color=TEAL_SOFT,
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=10, pady=(8, 2))
        ctk.CTkLabel(
            resolve,
            text=_RESOLVE_INSTRUCTION,
            font=font(11),
            text_color=TEXT_MUTED,
            justify="left",
            anchor="w",
            wraplength=RIGHT_WRAP - 8,
        ).grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 9))

        self._apply_button_state()
        self._render_status_idle()

    # -- public API ----------------------------------------------------------
    @property
    def can_export(self) -> bool:
        """True when a LUT exists and no job is blocking the button."""
        return self._lut_available and not self._busy

    def set_lut_info(self, result: GenerationResult | None) -> None:
        """Show info about the generated LUT and enable/disable Export accordingly."""
        self._result = result
        self._lut_available = result is not None
        self.last_export = None
        self._render_info()
        self._render_status_idle()
        self._apply_button_state()

    def set_export_result(self, result: ExportResult) -> None:
        """Show the verified export path, file size and verification state."""
        self.last_export = result
        self._render_status_success(result)

    def set_export_error(self, message: str) -> None:
        """Show an export failure clearly without discarding the LUT info."""
        self.last_export = None
        self._render_status_error(message or "The LUT file could not be written.")

    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self._apply_button_state()

    # -- button state --------------------------------------------------------
    def _apply_button_state(self) -> None:
        if self._lut_available and not self._busy:
            self.export_button.configure(
                state="normal",
                fg_color=_EXPORT_BG,
                hover_color=_EXPORT_BG_HOVER,
                border_color=_EXPORT_BORDER,
            )
        else:
            self.export_button.configure(
                state="disabled",
                fg_color="#1b1d22",
                hover_color="#1b1d22",
                border_color=BORDER,
            )

    def _handle_export(self) -> None:
        if not self.can_export:
            return
        if self._on_export is not None:
            self._on_export()

    # -- rendering -----------------------------------------------------------
    def _render_info(self) -> None:
        clear_children(self.info_frame)
        result = self._result
        if result is None:
            ctk.CTkLabel(
                self.info_frame,
                text="No LUT yet \u2014 run Analyze & Generate to create one.",
                font=font(12),
                text_color=TEXT_MUTED,
                anchor="w",
                justify="left",
                wraplength=RIGHT_WRAP,
            ).grid(row=0, column=0, sticky="w")
            return

        card = SubCard(self.info_frame)
        card.grid(row=0, column=0, sticky="ew")
        card.grid_columnconfigure(0, weight=1)

        lut = result.lut
        size = int(result.lut_size)
        entries = size ** 3
        title = str(getattr(lut, "title", "") or "").strip() or "Untitled LUT"

        title_label = ctk.CTkLabel(
            card,
            text=title,
            font=font(13, "bold"),
            text_color=TEXT,
            anchor="w",
            justify="left",
            wraplength=RIGHT_WRAP - 70,
        )
        title_label.grid(row=0, column=0, sticky="w", padx=(10, 6), pady=(9, 6))
        Badge(card, f"{size}\u00b3", color=TEAL, base=BG_SUBCARD).grid(
            row=0, column=1, sticky="e", padx=(0, 10), pady=(9, 6)
        )

        rows = ctk.CTkFrame(card, fg_color="transparent")
        rows.grid(row=1, column=0, columnspan=2, sticky="ew", padx=10, pady=(0, 9))
        rows.grid_columnconfigure(1, weight=1)

        def add_row(row: int, name: str, value: str, color: str = TEXT) -> None:
            ctk.CTkLabel(rows, text=name, font=font(12), text_color=TEXT_MUTED, anchor="w").grid(
                row=row, column=0, sticky="w", pady=1
            )
            ctk.CTkLabel(
                rows,
                text=value,
                font=font(12, mono=True),
                text_color=color,
                anchor="e",
                justify="right",
                wraplength=RIGHT_WRAP - 110,
            ).grid(row=row, column=1, sticky="e", padx=(8, 0), pady=1)

        add_row(0, "Grid", f"{entries:,} nodes ({size}\u00b3)")
        add_row(1, "Intensity", f"{int(round(float(result.intensity) * 100.0))}%")
        validation = getattr(result, "validation", None)
        within = bool(getattr(validation, "within_tolerance", False))
        add_row(
            2,
            "Validation",
            "within tolerance" if within else "outside tolerance",
            SUCCESS if within else CRITICAL,
        )

    def _render_status_idle(self) -> None:
        clear_children(self.status_frame)
        if self._result is None:
            text = "Export unlocks after a LUT has been generated."
            color = TEXT_FAINT
        else:
            text = "Not exported yet \u2014 the file is written, then re-read to verify it."
            color = TEXT_MUTED
        ctk.CTkLabel(
            self.status_frame,
            text=text,
            font=font(11),
            text_color=color,
            anchor="w",
            justify="left",
            wraplength=RIGHT_WRAP,
        ).grid(row=0, column=0, sticky="w")

    def _render_status_success(self, result: ExportResult) -> None:
        clear_children(self.status_frame)
        verified = bool(result.verified)
        accent = SUCCESS if verified else CRITICAL
        box = ctk.CTkFrame(
            self.status_frame,
            fg_color=tint(accent, BG_PANEL, 0.10),
            corner_radius=SUBCARD_RADIUS,
            border_width=1,
            border_color=mix_hex(accent, BG_PANEL, 0.55),
        )
        box.grid(row=0, column=0, sticky="ew")
        box.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            box,
            text="Exported & verified" if verified else "Written \u2014 verification failed",
            font=font(12, "bold"),
            text_color=accent,
            anchor="w",
        ).grid(row=0, column=0, sticky="w", padx=10, pady=(8, 2))
        ctk.CTkLabel(
            box,
            text=str(result.path),
            font=font(11, mono=True),
            text_color=TEXT,
            anchor="w",
            justify="left",
            wraplength=RIGHT_WRAP - 12,
        ).grid(row=1, column=0, sticky="ew", padx=10, pady=1)
        meta = (
            f"{format_file_size(int(result.file_size_bytes))}  \u00b7  "
            f"{int(result.entries):,} entries  \u00b7  {int(result.size)}\u00b3"
        )
        ctk.CTkLabel(
            box,
            text=meta,
            font=font(11, mono=True),
            text_color=TEXT_MUTED,
            anchor="w",
            justify="left",
            wraplength=RIGHT_WRAP - 12,
        ).grid(row=2, column=0, sticky="ew", padx=10, pady=(1, 8))

    def _render_status_error(self, message: str) -> None:
        clear_children(self.status_frame)
        box = ctk.CTkFrame(
            self.status_frame,
            fg_color=tint(CRITICAL, BG_PANEL, 0.10),
            corner_radius=SUBCARD_RADIUS,
            border_width=1,
            border_color=mix_hex(CRITICAL, BG_PANEL, 0.55),
        )
        box.grid(row=0, column=0, sticky="ew")
        box.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            box, text="Export failed", font=font(12, "bold"), text_color=CRITICAL, anchor="w"
        ).grid(row=0, column=0, sticky="w", padx=10, pady=(8, 2))
        ctk.CTkLabel(
            box,
            text=message,
            font=font(11),
            text_color=TEXT,
            anchor="w",
            justify="left",
            wraplength=RIGHT_WRAP - 12,
        ).grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 8))


__all__ = ["GradingControls", "ExportPanel"]
