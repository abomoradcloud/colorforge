"""Analysis panel: per-image statistics, compatibility findings and LUT validation.

``AnalysisPanel`` is a passive view.  ``MainWindow`` feeds it the reports held
by :class:`~ai_colorist.core.color_engine.GradingSession` through
``set_reference_report``, ``set_target_report``, ``set_compatibility`` and
``set_validation``.  Each update rebuilds only the affected block.
"""

from __future__ import annotations

import math
import tkinter as tk
from typing import Any, Callable

import customtkinter as ctk

from ai_colorist.core.color_analysis import ImageAnalysisReport
from ai_colorist.core.color_engine import LUTPreviewComparison
from ai_colorist.core.compatibility import CompatibilityReport
from ai_colorist.ui.theme import (
    BG_PANEL,
    BG_RAISED,
    BG_SUBCARD,
    BORDER,
    CORNER_RADIUS,
    CRITICAL,
    ISSUE_INFO,
    SUBCARD_RADIUS,
    SUBCARD_WRAP,
    SUCCESS,
    TEAL,
    TEXT,
    TEXT_DISABLED,
    TEXT_FAINT,
    TEXT_MUTED,
    WARNING,
    ZONE_HIGHLIGHTS,
    ZONE_MIDS,
    ZONE_SHADOWS,
    font,
    mix_hex,
    tint,
)
from ai_colorist.ui.widgets import Badge, SubCard, clear_children, severity_colour, swatch

_BUTTON_BG = "#21242b"
_BUTTON_BG_HOVER = "#2a2e37"
_BUTTON_BG_DISABLED = "#1b1d22"


def _pct(fraction: float, digits: int = 1) -> str:
    try:
        value = float(fraction) * 100.0
    except (TypeError, ValueError):
        value = 0.0
    if not math.isfinite(value):
        value = 0.0
    return f"{value:.{digits}f}%"


def _num(value: Any, digits: int = 1, signed: bool = False) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = 0.0
    if not math.isfinite(number):
        number = 0.0
    if signed:
        return f"{number:+.{digits}f}" if abs(number) >= 0.5 * 10 ** (-digits) else f"{0.0:.{digits}f}"
    return f"{number:.{digits}f}"


def _format_lab(triple: Any) -> str:
    values = list(triple)
    return f"{_num(values[0], 1)} / {_num(values[1], 1, True)} / {_num(values[2], 1, True)}"


class _ToneBar(tk.Canvas):
    """Stacked shadows / midtones / highlights bar."""

    def __init__(self, master: Any, fractions: list[float], height: int = 8) -> None:
        super().__init__(
            master, height=height, bg=BG_RAISED, highlightthickness=0, bd=0, takefocus=0
        )
        self._fractions = [max(0.0, float(f)) for f in fractions]
        self._colors = (ZONE_SHADOWS, ZONE_MIDS, ZONE_HIGHLIGHTS)
        self.bind("<Configure>", self._draw)

    def _draw(self, _event: Any = None) -> None:
        try:
            width = int(self.winfo_width())
            height = int(self.winfo_height())
        except tk.TclError:  # pragma: no cover
            return
        self.delete("all")
        if width <= 2 or height <= 0:
            return
        total = sum(self._fractions)
        if total <= 0:
            return
        position = 0.0
        for fraction, color in zip(self._fractions, self._colors):
            span = width * (fraction / total)
            start = int(round(position))
            end = int(round(position + span))
            if end > start:
                self.create_rectangle(start, 0, end, height, fill=color, outline="")
            position += span


class AnalysisPanel(ctk.CTkFrame):
    """Card showing reference/target analyses, compatibility and LUT validation."""

    def __init__(
        self,
        master: Any,
        *,
        on_analyze_reference: Callable[[], Any] | None = None,
        on_analyze_target: Callable[[], Any] | None = None,
    ) -> None:
        super().__init__(
            master,
            fg_color=BG_PANEL,
            corner_radius=CORNER_RADIUS,
            border_width=1,
            border_color=BORDER,
        )
        self.grid_columnconfigure(0, weight=1)

        self._on_analyze_reference = on_analyze_reference
        self._on_analyze_target = on_analyze_target
        self._busy = False

        self._reference_report: ImageAnalysisReport | None = None
        self._target_report: ImageAnalysisReport | None = None
        self._compatibility: CompatibilityReport | None = None
        self._validation: LUTPreviewComparison | None = None
        self._validation_lut_size: int | None = None

        # -- header ----------------------------------------------------------
        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=14, pady=(11, 8))
        header.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(header, text="Analysis", font=font(15, "bold"), text_color=TEXT, anchor="w").grid(
            row=0, column=0, sticky="w"
        )
        ctk.CTkLabel(
            header, text="Statistics \u00b7 compatibility \u00b7 validation", font=font(11), text_color=TEXT_MUTED, anchor="e"
        ).grid(row=0, column=1, sticky="e")

        # -- analyze buttons -------------------------------------------------
        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 10))
        buttons.grid_columnconfigure(0, weight=1)
        buttons.grid_columnconfigure(1, weight=1)
        self.analyze_reference_button = ctk.CTkButton(
            buttons,
            text="Analyze Reference",
            command=self._handle_analyze_reference,
            height=32,
            corner_radius=8,
            border_width=1,
            border_color="#3a3f4a",
            fg_color=_BUTTON_BG,
            hover_color=_BUTTON_BG_HOVER,
            text_color=TEXT,
            text_color_disabled=TEXT_DISABLED,
            font=font(12, "bold"),
        )
        self.analyze_reference_button.grid(row=0, column=0, sticky="ew", padx=(0, 4))
        self.analyze_target_button = ctk.CTkButton(
            buttons,
            text="Analyze Target",
            command=self._handle_analyze_target,
            height=32,
            corner_radius=8,
            border_width=1,
            border_color="#3a3f4a",
            fg_color=_BUTTON_BG,
            hover_color=_BUTTON_BG_HOVER,
            text_color=TEXT,
            text_color_disabled=TEXT_DISABLED,
            font=font(12, "bold"),
        )
        self.analyze_target_button.grid(row=0, column=1, sticky="ew", padx=(4, 0))

        # -- blocks ----------------------------------------------------------
        self.reference_block, self._reference_right, self._reference_body = self._make_block(
            2, "REFERENCE"
        )
        self.target_block, self._target_right, self._target_body = self._make_block(3, "TARGET")
        self.compatibility_block, self._compatibility_right, self._compatibility_body = self._make_block(
            4, "COMPATIBILITY"
        )
        self.validation_block, self._validation_right, self._validation_body = self._make_block(
            5, "LUT VALIDATION"
        )

        self._rebuild_reference()
        self._rebuild_target()
        self._rebuild_compatibility()
        self._rebuild_validation()

    # -- construction helpers ------------------------------------------------
    def _make_block(self, row: int, title_text: str) -> tuple[SubCard, ctk.CTkFrame, ctk.CTkFrame]:
        block = SubCard(self)
        block.grid(row=row, column=0, sticky="ew", padx=12, pady=(0, 10))
        header = ctk.CTkFrame(block, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=10, pady=(9, 6))
        header.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            header, text=title_text, font=font(10, "bold"), text_color=TEXT_MUTED, anchor="w"
        ).grid(row=0, column=0, sticky="w")
        right = ctk.CTkFrame(header, fg_color="transparent")
        right.grid(row=0, column=1, sticky="e")
        body = ctk.CTkFrame(block, fg_color="transparent")
        body.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 10))
        body.grid_columnconfigure(0, weight=1)
        return block, right, body

    # -- public setters ------------------------------------------------------
    def set_reference_report(self, report: ImageAnalysisReport | None) -> None:
        self._reference_report = report
        self._rebuild_reference()

    def set_target_report(self, report: ImageAnalysisReport | None) -> None:
        self._target_report = report
        self._rebuild_target()

    def set_compatibility(self, report: CompatibilityReport | None) -> None:
        self._compatibility = report
        self._rebuild_compatibility()

    def set_validation(
        self, comparison: LUTPreviewComparison | None, lut_size: int | None = None
    ) -> None:
        self._validation = comparison
        self._validation_lut_size = lut_size if comparison is not None else None
        self._rebuild_validation()

    def set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        state = "disabled" if self._busy else "normal"
        background = _BUTTON_BG_DISABLED if self._busy else _BUTTON_BG
        hover = _BUTTON_BG_DISABLED if self._busy else _BUTTON_BG_HOVER
        for button in (self.analyze_reference_button, self.analyze_target_button):
            button.configure(state=state, fg_color=background, hover_color=hover)

    # -- report blocks -------------------------------------------------------
    def _rebuild_reference(self) -> None:
        self._render_report(
            self._reference_body, self._reference_right, self._reference_report, "Reference"
        )

    def _rebuild_target(self) -> None:
        self._render_report(
            self._target_body, self._target_right, self._target_report, "Target"
        )

    def _render_report(
        self,
        body: ctk.CTkFrame,
        right: ctk.CTkFrame,
        report: ImageAnalysisReport | None,
        side: str,
    ) -> None:
        clear_children(body)
        clear_children(right)
        if report is None:
            ctk.CTkLabel(
                right, text="Not analyzed", font=font(10, "bold"), text_color=TEXT_FAINT
            ).pack(side="right")
            ctk.CTkLabel(
                body, text="No analysis yet", font=font(12), text_color=TEXT_MUTED, anchor="w"
            ).grid(row=0, column=0, sticky="w")
            ctk.CTkLabel(
                body,
                text=f"Click Analyze {side} to measure Lab statistics, tone zones and palette.",
                font=font(11),
                text_color=TEXT_FAINT,
                anchor="w",
                justify="left",
                wraplength=SUBCARD_WRAP,
            ).grid(row=1, column=0, sticky="w", pady=(2, 0))
            return

        if report.looks_flat:
            Badge(right, "Flat / Log-like", color=WARNING, base=BG_SUBCARD).pack(side="right")
        else:
            Badge(right, "Analyzed", color=SUCCESS, base=BG_SUBCARD).pack(side="right")

        lab = report.lab
        chroma = report.chroma

        metrics = ctk.CTkFrame(body, fg_color="transparent")
        metrics.grid(row=0, column=0, sticky="ew")
        metrics.grid_columnconfigure(0, weight=1)

        def metric(row: int, name: str, value: str) -> None:
            ctk.CTkLabel(metrics, text=name, font=font(12), text_color=TEXT_MUTED, anchor="w").grid(
                row=row, column=0, sticky="w", pady=1
            )
            ctk.CTkLabel(
                metrics, text=value, font=font(12, mono=True), text_color=TEXT, anchor="e"
            ).grid(row=row, column=1, sticky="e", padx=(8, 0), pady=1)

        metric(0, "Mean L* / a* / b*", _format_lab(lab.mean))
        metric(1, "Median L* / a* / b*", _format_lab(lab.median))
        metric(2, "Chroma median", _num(chroma.median, 1))
        metric(3, "Contrast (L* \u03c3)", _num(lab.robust_scale[0], 1))

        # Tone zones ---------------------------------------------------------
        zones = list(report.tone_zones)
        fractions = [float(zone.fraction) for zone in zones]
        ctk.CTkLabel(
            body, text="Tone zones", font=font(11), text_color=TEXT_MUTED, anchor="w"
        ).grid(row=1, column=0, sticky="w", pady=(9, 3))
        bar = _ToneBar(body, fractions, height=8)
        bar.grid(row=2, column=0, sticky="ew")
        zone_text = "  \u00b7  ".join(
            f"{zone.name.capitalize()} {_pct(zone.fraction)}" for zone in zones
        )
        ctk.CTkLabel(
            body,
            text=zone_text,
            font=font(11),
            text_color=TEXT_MUTED,
            anchor="w",
            justify="left",
            wraplength=SUBCARD_WRAP,
        ).grid(row=3, column=0, sticky="w", pady=(3, 0))

        # Dominant colours ---------------------------------------------------
        ctk.CTkLabel(
            body, text="Dominant colours", font=font(11), text_color=TEXT_MUTED, anchor="w"
        ).grid(row=4, column=0, sticky="w", pady=(9, 3))
        palette = ctk.CTkFrame(body, fg_color="transparent")
        palette.grid(row=5, column=0, sticky="ew")
        palette.grid_columnconfigure(1, weight=1)
        dominant = list(report.dominant_colors)
        if not dominant:
            ctk.CTkLabel(
                palette, text="No dominant colours reported.", font=font(11), text_color=TEXT_FAINT, anchor="w"
            ).grid(row=0, column=0, columnspan=3, sticky="w")
        else:
            for index, colour in enumerate(dominant):
                hex_value = str(colour.hex or "#000000").lower()
                tile = swatch(palette, hex_value if _is_hex(hex_value) else "#000000", 18)
                tile.grid(row=index, column=0, sticky="w", pady=2)
                ctk.CTkLabel(
                    palette,
                    text=hex_value,
                    font=font(11, mono=True),
                    text_color=TEXT,
                    anchor="w",
                ).grid(row=index, column=1, sticky="w", padx=(8, 0), pady=2)
                ctk.CTkLabel(
                    palette,
                    text=_pct(colour.weight),
                    font=font(11, mono=True),
                    text_color=TEXT_MUTED,
                    anchor="e",
                ).grid(row=index, column=2, sticky="e", padx=(8, 0), pady=2)

        # Clipping -----------------------------------------------------------
        clipping = report.clipping
        clip_parts: list[str] = []
        if clipping.shadow_clip_fraction > 0.0005:
            clip_parts.append(f"shadow clip {_pct(clipping.shadow_clip_fraction)}")
        if clipping.highlight_clip_fraction > 0.0005:
            clip_parts.append(f"highlight clip {_pct(clipping.highlight_clip_fraction)}")
        if clip_parts:
            clip_text = "Clipping: " + " \u00b7 ".join(clip_parts)
        else:
            clip_text = "Clipping: none detected"
        if clipping.black_fraction > 0.0005 or clipping.white_fraction > 0.0005:
            clip_text += (
                f"\nPure black {_pct(clipping.black_fraction)} \u00b7 "
                f"pure white {_pct(clipping.white_fraction)}"
            )
        severe_clip = max(
            clipping.shadow_clip_fraction, clipping.highlight_clip_fraction
        ) > 0.08
        ctk.CTkLabel(
            body,
            text=clip_text,
            font=font(11),
            text_color=WARNING if severe_clip else TEXT_MUTED,
            anchor="w",
            justify="left",
            wraplength=SUBCARD_WRAP,
        ).grid(row=6, column=0, sticky="w", pady=(9, 0))

        # Flat / Log warning -------------------------------------------------
        if report.looks_flat:
            warning_box = ctk.CTkFrame(
                body,
                fg_color=tint(WARNING, BG_SUBCARD, 0.12),
                corner_radius=6,
                border_width=1,
                border_color=mix_hex(WARNING, BG_SUBCARD, 0.45),
            )
            warning_box.grid(row=7, column=0, sticky="ew", pady=(8, 0))
            warning_box.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(
                warning_box,
                text=(
                    "Flat / Log-like input: low contrast and chroma detected. "
                    "Log footage must be normalised to Rec.709 before applying the LUT."
                ),
                font=font(11),
                text_color=WARNING,
                anchor="w",
                justify="left",
                wraplength=SUBCARD_WRAP - 12,
            ).grid(row=0, column=0, sticky="ew", padx=8, pady=6)

    # -- compatibility block -------------------------------------------------
    def _rebuild_compatibility(self) -> None:
        body, right = self._compatibility_body, self._compatibility_right
        clear_children(body)
        clear_children(right)
        report = self._compatibility
        if report is None:
            ctk.CTkLabel(
                body, text="No compatibility report yet", font=font(12), text_color=TEXT_MUTED, anchor="w"
            ).grid(row=0, column=0, sticky="w")
            ctk.CTkLabel(
                body,
                text="Analyze both the reference and the target to see whether the pair is compatible.",
                font=font(11),
                text_color=TEXT_FAINT,
                anchor="w",
                justify="left",
                wraplength=SUBCARD_WRAP,
            ).grid(row=1, column=0, sticky="w", pady=(2, 0))
            return

        status = str(report.status or "").lower()
        if status == "ok":
            colour, badge_text = SUCCESS, "OK"
            descriptor = "Compatible pair \u2014 no compatibility warnings."
        elif status == "caution":
            colour, badge_text = WARNING, "CAUTION"
            descriptor = "Usable, but review the warnings before trusting the look."
        elif status == "poor":
            colour, badge_text = CRITICAL, "POOR"
            descriptor = "Poor match \u2014 the look transfer is clamped for safety."
        else:
            colour, badge_text = ISSUE_INFO, status.upper() or "UNKNOWN"
            descriptor = "Compatibility status reported by the analysis."
        Badge(right, badge_text, color=colour, base=BG_SUBCARD).pack(side="right")
        ctk.CTkLabel(
            body,
            text=descriptor,
            font=font(11),
            text_color=TEXT_MUTED,
            anchor="w",
            justify="left",
            wraplength=SUBCARD_WRAP,
        ).grid(row=0, column=0, sticky="w", pady=(0, 6))

        issues = list(report.issues)
        if not issues:
            ctk.CTkLabel(
                body, text="No issues reported.", font=font(11), text_color=TEXT_FAINT, anchor="w"
            ).grid(row=1, column=0, sticky="w")
            return
        for index, issue in enumerate(issues):
            issue_colour = severity_colour(issue.severity)
            row = ctk.CTkFrame(body, fg_color="transparent")
            row.grid(row=index + 1, column=0, sticky="ew", pady=(0, 7 if index < len(issues) - 1 else 0))
            row.grid_columnconfigure(1, weight=1)
            bar = tk.Frame(row, width=3, bg=issue_colour, highlightthickness=0, bd=0)
            bar.grid(row=0, column=0, sticky="ns", padx=(0, 8))
            bar.grid_propagate(False)
            text_col = ctk.CTkFrame(row, fg_color="transparent")
            text_col.grid(row=0, column=1, sticky="ew")
            text_col.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(
                text_col,
                text=str(issue.title),
                font=font(12, "bold"),
                text_color=issue_colour,
                anchor="w",
                justify="left",
                wraplength=SUBCARD_WRAP - 14,
            ).grid(row=0, column=0, sticky="w")
            ctk.CTkLabel(
                text_col,
                text=str(issue.message),
                font=font(11),
                text_color=TEXT_MUTED,
                anchor="w",
                justify="left",
                wraplength=SUBCARD_WRAP - 14,
            ).grid(row=1, column=0, sticky="w", pady=(1, 0))

    # -- validation block ----------------------------------------------------
    def _rebuild_validation(self) -> None:
        body, right = self._validation_body, self._validation_right
        clear_children(body)
        clear_children(right)
        comparison = self._validation
        if comparison is None:
            ctk.CTkLabel(
                body, text="No LUT generated yet", font=font(12), text_color=TEXT_MUTED, anchor="w"
            ).grid(row=0, column=0, sticky="w")
            ctk.CTkLabel(
                body,
                text="Generate a look to compare the 3D LUT against the rendered preview.",
                font=font(11),
                text_color=TEXT_FAINT,
                anchor="w",
                justify="left",
                wraplength=SUBCARD_WRAP,
            ).grid(row=1, column=0, sticky="w", pady=(2, 0))
            return

        within = bool(comparison.within_tolerance)
        Badge(
            right,
            "Within tolerance" if within else "Out of tolerance",
            color=SUCCESS if within else CRITICAL,
            base=BG_SUBCARD,
        ).pack(side="right")

        try:
            summary = str(comparison.summary_line())
        except Exception:  # pragma: no cover - defensive if summary helper is unavailable
            summary = (
                f"LUT vs preview: MAE {_num(comparison.mae_levels, 2)} \u00b7 "
                f"P95 {_num(comparison.p95_levels, 2)} \u00b7 max {_num(comparison.max_levels, 2)} levels"
            )
        summary_box = ctk.CTkFrame(
            body,
            fg_color=BG_RAISED,
            corner_radius=6,
            border_width=0,
        )
        summary_box.grid(row=0, column=0, sticky="ew", pady=(0, 6))
        summary_box.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            summary_box,
            text=summary,
            font=font(12, mono=True),
            text_color=TEXT,
            anchor="w",
            justify="left",
            wraplength=SUBCARD_WRAP - 12,
        ).grid(row=0, column=0, sticky="ew", padx=8, pady=6)

        details = [
            ("MAE", f"{_num(comparison.mae_levels, 2)} levels"),
            ("P95", f"{_num(comparison.p95_levels, 2)} levels"),
            ("Max", f"{_num(comparison.max_levels, 2)} levels"),
        ]
        grid = ctk.CTkFrame(body, fg_color="transparent")
        grid.grid(row=1, column=0, sticky="ew")
        for column in range(3):
            grid.grid_columnconfigure(column, weight=1, uniform="val")
        for column, (name, value) in enumerate(details):
            cell = ctk.CTkFrame(grid, fg_color="transparent")
            cell.grid(row=0, column=column, sticky="w", padx=(0 if column == 0 else 8, 0))
            ctk.CTkLabel(cell, text=name, font=font(10, "bold"), text_color=TEXT_FAINT, anchor="w").grid(
                row=0, column=0, sticky="w"
            )
            ctk.CTkLabel(
                cell, text=value, font=font(11, mono=True), text_color=TEXT, anchor="w"
            ).grid(row=1, column=0, sticky="w")

        size_text = f"{int(self._validation_lut_size)}\u00b3 LUT \u00b7 " if self._validation_lut_size else ""
        ctk.CTkLabel(
            body,
            text=(
                f"{size_text}{int(comparison.sample_count):,} sampled pixels \u00b7 "
                "tolerance MAE \u2264 1.0, P95 \u2264 2.0 levels"
            ),
            font=font(11),
            text_color=TEXT_FAINT,
            anchor="w",
            justify="left",
            wraplength=SUBCARD_WRAP,
        ).grid(row=2, column=0, sticky="w", pady=(7, 0))

    # -- button handlers -----------------------------------------------------
    def _handle_analyze_reference(self) -> None:
        if self._on_analyze_reference is not None:
            self._on_analyze_reference()

    def _handle_analyze_target(self) -> None:
        if self._on_analyze_target is not None:
            self._on_analyze_target()


def _is_hex(value: str) -> bool:
    if len(value) != 7 or not value.startswith("#"):
        return False
    try:
        int(value[1:], 16)
    except ValueError:
        return False
    return True


__all__ = ["AnalysisPanel"]
