"""Small shared helpers for the Abomorad ColorForge desktop UI.

Only lightweight, dependency-free widget helpers live here so the panels can
share consistent badges, section chrome and formatting without duplicating
code.
"""

from __future__ import annotations

import tkinter as tk
from typing import Any

import customtkinter as ctk

from ai_colorist.ui.theme import (
    BG_PANEL,
    BG_SUBCARD,
    BORDER,
    CORNER_RADIUS,
    CRITICAL,
    ISSUE_INFO,
    TEXT,
    TEXT_MUTED,
    WARNING,
    font,
    tint,
)


def clear_children(widget: Any) -> None:
    """Destroy every child widget of ``widget`` (used by rebuildable sections)."""
    for child in list(widget.winfo_children()):
        try:
            child.destroy()
        except tk.TclError:  # pragma: no cover - already gone
            pass


class Badge(tk.Label):
    """Compact uppercase status pill with a tinted background."""

    def __init__(
        self,
        master: Any,
        text: str = "",
        *,
        color: str = ISSUE_INFO,
        base: str = BG_PANEL,
        size: int = 10,
        **kwargs: Any,
    ) -> None:
        self._color = color
        self._base = base
        kwargs.setdefault("padx", 8)
        kwargs.setdefault("pady", 2)
        kwargs.setdefault("borderwidth", 0)
        kwargs.setdefault("highlightthickness", 0)
        super().__init__(
            master,
            text=text.upper(),
            bg=tint(color, base, 0.17),
            fg=color,
            font=font(size, "bold"),
            **kwargs,
        )

    def set(self, text: str, color: str | None = None, *, base: str | None = None) -> None:
        if color is not None:
            self._color = color
        if base is not None:
            self._base = base
        try:
            self.configure(text=text.upper(), fg=self._color, bg=tint(self._color, self._base, 0.17))
        except tk.TclError:  # pragma: no cover - widget destroyed
            pass


class SectionCard(ctk.CTkFrame):
    """Panel-styled card with a title row (title left, optional hint right)."""

    def __init__(
        self,
        master: Any,
        *,
        title: str = "",
        hint: str = "",
        base: str = BG_PANEL,
        **kwargs: Any,
    ) -> None:
        kwargs.setdefault("fg_color", base)
        kwargs.setdefault("corner_radius", CORNER_RADIUS)
        kwargs.setdefault("border_width", 1)
        kwargs.setdefault("border_color", BORDER)
        super().__init__(master, **kwargs)
        self.grid_columnconfigure(0, weight=1)
        self.header = ctk.CTkFrame(self, fg_color="transparent")
        self.header.grid(row=0, column=0, sticky="ew", padx=14, pady=(11, 8))
        self.header.grid_columnconfigure(1, weight=1)
        self.title_label = ctk.CTkLabel(
            self.header, text=title, font=font(15, "bold"), text_color=TEXT, anchor="w"
        )
        self.title_label.grid(row=0, column=0, sticky="w")
        self.hint_label = ctk.CTkLabel(
            self.header, text=hint, font=font(11), text_color=TEXT_MUTED, anchor="e"
        )
        self.hint_label.grid(row=0, column=1, sticky="e", padx=(8, 0))


class SubCard(ctk.CTkFrame):
    """Slightly raised inner block used inside analysis / export cards."""

    def __init__(self, master: Any, **kwargs: Any) -> None:
        kwargs.setdefault("fg_color", BG_SUBCARD)
        kwargs.setdefault("corner_radius", 8)
        kwargs.setdefault("border_width", 1)
        kwargs.setdefault("border_color", "#272b33")
        super().__init__(master, **kwargs)
        self.grid_columnconfigure(0, weight=1)


def fit_label(label: Any, text: str, *, color: str | None = None) -> None:
    """Configure a label with text (and optional colour), ignoring destroyed widgets."""
    options: dict[str, Any] = {"text": text}
    if color is not None:
        options["text_color"] = color
    try:
        label.configure(**options)
    except tk.TclError:  # pragma: no cover - widget destroyed
        pass


def format_duration(seconds: float) -> str:
    """Format seconds as ``HH:MM:SS.mmm`` for video metadata display."""
    try:
        value = max(0.0, float(seconds))
    except (TypeError, ValueError):
        value = 0.0
    total_ms = int(round(value * 1000.0))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}.{millis:03d}"


def severity_colour(severity: Any) -> str:
    """Map a compatibility ``Severity`` (or its string value) to a palette colour."""
    value = getattr(severity, "value", severity)
    value = str(value).lower()
    if value == "critical":
        return CRITICAL
    if value == "warning":
        return WARNING
    return ISSUE_INFO


def swatch(master: Any, hex_color: str, size: int = 18) -> tk.Canvas:
    """Small colour square with a subtle border."""
    canvas = tk.Canvas(
        master,
        width=size,
        height=size,
        bg=hex_color,
        highlightthickness=1,
        highlightbackground=BORDER,
        bd=0,
        takefocus=0,
    )
    return canvas


__all__ = [
    "Badge",
    "SectionCard",
    "SubCard",
    "clear_children",
    "fit_label",
    "format_duration",
    "severity_colour",
    "swatch",
]
