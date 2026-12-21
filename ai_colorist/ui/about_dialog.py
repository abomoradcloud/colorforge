"""In-app About dialog: product credit, author profile and third-party credits."""

from __future__ import annotations

import tkinter as tk
import webbrowser
from typing import Any, Callable

import customtkinter as ctk
from PIL import Image

from ai_colorist import branding
from ai_colorist.ui.theme import (
    ACCENT,
    BG_PANEL,
    BG_RAISED,
    BG_RAISED_HOVER,
    BG_SUBCARD,
    BG_WINDOW,
    BORDER,
    BORDER_STRONG,
    CORNER_RADIUS,
    TEXT,
    TEXT_FAINT,
    TEXT_MUTED,
    TEAL,
    font,
    init_theme,
)
from ai_colorist.utils.config import (
    APP_CREDIT,
    APP_EMAIL,
    APP_NAME,
    APP_TITLE,
    APP_WEBSITE,
    APP_WEBSITE_DISPLAY,
)
from ai_colorist.utils.resources import brand_logo_path


def _wrapped_label(master: Any, text: str, *, size: int = 11, color: str = TEXT_MUTED,
                   weight: str = "normal", wrap: int = 540) -> ctk.CTkLabel:
    return ctk.CTkLabel(
        master,
        text=text,
        font=font(size, weight),
        text_color=color,
        anchor="w",
        justify="left",
        wraplength=wrap,
    )


class AboutDialog(ctk.CTkToplevel):
    """Non-modal About window with clickable links (opens the system browser)."""

    def __init__(self, master: Any, *, on_close: Callable[[], None] | None = None) -> None:
        init_theme()
        super().__init__(master)
        self._on_close = on_close
        self._logo_image: ctk.CTkImage | None = None
        self.link_buttons: dict[str, ctk.CTkButton] = {}
        self._closed = False

        self.title(f"About {APP_NAME}")
        self.configure(fg_color=BG_WINDOW)
        self.geometry(self._centred_geometry(master, 640, 720))
        self.minsize(560, 560)
        self.transient(master)
        self.protocol("WM_DELETE_WINDOW", self.close)

        self._build()

    @staticmethod
    def _centred_geometry(master: Any, width: int, height: int) -> str:
        try:
            mx, my = master.winfo_rootx(), master.winfo_rooty()
            mw, mh = master.winfo_width(), master.winfo_height()
            x = mx + max(0, (mw - width) // 2)
            y = my + max(0, (mh - height) // 2)
        except (tk.TclError, AttributeError):  # pragma: no cover - headless guard
            x = y = 80
        return f"{width}x{height}+{max(20, x)}+{max(20, y)}"

    # -- layout -------------------------------------------------------------
    def _build(self) -> None:
        body = ctk.CTkScrollableFrame(
            self,
            fg_color=BG_WINDOW,
            corner_radius=0,
            scrollbar_button_color=BORDER_STRONG,
            scrollbar_button_hover_color=TEXT_FAINT,
        )
        body.pack(fill="both", expand=True, padx=6, pady=(10, 4))
        body.grid_columnconfigure(0, weight=1)
        row = 0

        # Header: logo + product + credit.
        header = ctk.CTkFrame(body, fg_color=BG_PANEL, corner_radius=CORNER_RADIUS,
                              border_width=1, border_color=BORDER)
        header.grid(row=row, column=0, sticky="ew", padx=10, pady=(4, 10))
        header.grid_columnconfigure(1, weight=1)
        row += 1

        logo_path = brand_logo_path()
        if logo_path.is_file():
            try:
                image = Image.open(logo_path).convert("RGBA")
                self._logo_image = ctk.CTkImage(light_image=image, dark_image=image, size=(64, 64))
                ctk.CTkLabel(header, text="", image=self._logo_image, width=64).grid(
                    row=0, column=0, rowspan=4, sticky="nw", padx=(14, 12), pady=14
                )
            except Exception:  # pragma: no cover - optional decoration
                self._logo_image = None

        ctk.CTkLabel(
            header, text=APP_NAME, font=font(20, "bold"), text_color=TEXT, anchor="w"
        ).grid(row=0, column=1, sticky="w", padx=(0, 14), pady=(14, 0))
        ctk.CTkLabel(
            header,
            text=f"{APP_TITLE} \u00b7 {APP_WEBSITE_DISPLAY}",
            font=font(11, mono=True),
            text_color=TEXT_FAINT,
            anchor="w",
        ).grid(row=1, column=1, sticky="w", padx=(0, 14), pady=(1, 0))
        ctk.CTkLabel(
            header, text=APP_CREDIT, font=font(13, "bold"), text_color=ACCENT, anchor="w"
        ).grid(row=2, column=1, sticky="w", padx=(0, 14), pady=(6, 0))
        _wrapped_label(
            header,
            "Reference-look transfer and editable 3D LUT (.cube) generator for DaVinci Resolve 21 Free.",
            size=11,
            wrap=480,
        ).grid(row=3, column=1, sticky="w", padx=(0, 14), pady=(2, 14))

        # Author profile.
        row = self._section(body, row, "THE COLORIST BEHIND THE FORGE")
        profile = ctk.CTkFrame(body, fg_color=BG_SUBCARD, corner_radius=CORNER_RADIUS)
        profile.grid(row=row, column=0, sticky="ew", padx=10, pady=(0, 10))
        profile.grid_columnconfigure(0, weight=1)
        row += 1

        _wrapped_label(
            profile,
            f"{branding.AUTHOR_NAME} ({branding.AUTHOR_ALIAS})",
            size=15, color=TEXT, weight="bold",
        ).grid(row=0, column=0, sticky="w", padx=14, pady=(12, 0))
        _wrapped_label(
            profile,
            f"{branding.ROLE} \u00b7 Founder, {branding.COMPANY} \u2014 {branding.COMPANY_SUBTITLE}",
            size=11, color=ACCENT,
        ).grid(row=1, column=0, sticky="w", padx=14, pady=(2, 0))
        _wrapped_label(profile, branding.TAGLINE, size=11, color=TEXT, weight="bold").grid(
            row=2, column=0, sticky="w", padx=14, pady=(9, 0)
        )
        _wrapped_label(profile, branding.BIO, size=11, color=TEXT_MUTED).grid(
            row=3, column=0, sticky="w", padx=14, pady=(6, 0)
        )
        _wrapped_label(profile, branding.LOCATION, size=11, color=TEXT_MUTED).grid(
            row=4, column=0, sticky="w", padx=14, pady=(6, 0)
        )

        stats = ctk.CTkFrame(profile, fg_color="transparent")
        stats.grid(row=5, column=0, sticky="ew", padx=10, pady=(10, 12))
        for index, (value, label) in enumerate(branding.STATS):
            stats.grid_columnconfigure(index, weight=1, uniform="stat")
            cell = ctk.CTkFrame(stats, fg_color=BG_PANEL, corner_radius=8)
            cell.grid(row=0, column=index, sticky="ew", padx=4)
            ctk.CTkLabel(cell, text=value, font=font(18, "bold"), text_color=ACCENT).pack(
                padx=6, pady=(8, 0)
            )
            ctk.CTkLabel(
                cell,
                text=label,
                font=font(9),
                text_color=TEXT_MUTED,
                wraplength=110,
                justify="center",
            ).pack(padx=6, pady=(0, 8))

        # Highlights from the portfolio.
        row = self._section(body, row, "WHAT I DO")
        highlights = ctk.CTkFrame(body, fg_color="transparent")
        highlights.grid(row=row, column=0, sticky="ew", padx=10, pady=(0, 10))
        highlights.grid_columnconfigure(0, weight=1, uniform="hl")
        highlights.grid_columnconfigure(1, weight=1, uniform="hl")
        row += 1
        for index, (title, description) in enumerate(branding.HIGHLIGHTS):
            box = ctk.CTkFrame(highlights, fg_color=BG_SUBCARD, corner_radius=8)
            box.grid(row=index // 2, column=index % 2, sticky="nsew", padx=4, pady=4)
            _wrapped_label(box, title, size=11, color=TEXT, weight="bold", wrap=230).pack(
                anchor="w", padx=10, pady=(8, 1)
            )
            _wrapped_label(box, description, size=10, color=TEXT_MUTED, wrap=230).pack(
                anchor="w", padx=10, pady=(0, 8)
            )
        _wrapped_label(
            highlights,
            "Services: " + " \u00b7 ".join(branding.SERVICES) + "\nTools: " + " \u00b7 ".join(branding.TOOLS),
            size=10, color=TEXT_FAINT,
        ).grid(row=2, column=0, columnspan=2, sticky="w", padx=4, pady=(6, 0))

        # Links.
        row = self._section(body, row, "CONNECT")
        links = ctk.CTkFrame(body, fg_color="transparent")
        links.grid(row=row, column=0, sticky="ew", padx=10, pady=(0, 10))
        row += 1
        link_specs = (
            ("website", f"Website \u00b7 {APP_WEBSITE_DISPLAY}", APP_WEBSITE),
            ("email", f"Email \u00b7 {APP_EMAIL}", f"mailto:{APP_EMAIL}"),
            ("whatsapp", f"WhatsApp \u00b7 {branding.WHATSAPP_DISPLAY}", branding.WHATSAPP_URL),
        )
        for index, (key, label, url) in enumerate(link_specs):
            button = self._link_button(links, label, url)
            button.grid(row=index, column=0, sticky="ew", pady=3)
            self.link_buttons[key] = button
        social_row = ctk.CTkFrame(links, fg_color="transparent")
        social_row.grid(row=len(link_specs), column=0, sticky="w", pady=(5, 0))
        for index, (name, url) in enumerate(branding.SOCIALS):
            button = ctk.CTkButton(
                social_row,
                text=name,
                command=lambda u=url: self._open_url(u),
                height=26,
                width=78,
                corner_radius=8,
                border_width=1,
                border_color=BORDER_STRONG,
                fg_color=BG_RAISED,
                hover_color=BG_RAISED_HOVER,
                text_color=TEXT,
                font=font(10, "bold"),
            )
            button.grid(row=0, column=index, padx=(0, 6))
            self.link_buttons[name.lower()] = button
        _wrapped_label(links, branding.PROFILE_SOURCE, size=10, color=TEXT_FAINT).grid(
            row=len(link_specs) + 1, column=0, sticky="w", pady=(8, 0)
        )

        # Product and credits.
        row = self._section(body, row, "ABOUT COLORFORGE")
        _wrapped_label(
            body,
            "Abomorad ColorForge borrows the colour signature of a reference image and applies "
            "it as one robust, bounded global colour transform. Preview the before/after/split "
            "result, tune intensity, and export a validated 17\u00b3, 33\u00b3 or 65\u00b3 "
            ".cube LUT for manual use in DaVinci Resolve 21 Free.\n"
            "Local-first: no uploads, no accounts, no telemetry. v1.0 is a global colour tool "
            "\u2014 no masks, windows, grain, glow or automatic Resolve node changes.",
            size=11, color=TEXT_MUTED,
        ).grid(row=row, column=0, sticky="ew", padx=14, pady=(0, 10))
        row += 1

        row = self._section(body, row, "THIRD-PARTY CREDITS")
        credits_text = "\n".join(f"{name} \u2014 {licence}" for name, licence in branding.THIRD_PARTY_CREDITS)
        _wrapped_label(body, credits_text, size=10, color=TEXT_FAINT).grid(
            row=row, column=0, sticky="ew", padx=14, pady=(0, 12)
        )

        # Footer.
        footer = ctk.CTkFrame(self, fg_color=BG_PANEL, corner_radius=0)
        footer.pack(fill="x", side="bottom")
        tk.Frame(footer, height=1, bg=BORDER, bd=0, highlightthickness=0).pack(fill="x")
        inner = ctk.CTkFrame(footer, fg_color="transparent")
        inner.pack(fill="x", padx=16, pady=10)
        ctk.CTkLabel(
            inner,
            text=f"{APP_TITLE} \u00b7 {APP_CREDIT}",
            font=font(10),
            text_color=TEXT_FAINT,
        ).pack(side="left")
        self.close_button = ctk.CTkButton(
            inner,
            text="Close",
            command=self.close,
            width=88,
            height=30,
            corner_radius=8,
            fg_color=BG_RAISED,
            hover_color=BG_RAISED_HOVER,
            border_width=1,
            border_color=BORDER_STRONG,
            text_color=TEXT,
            font=font(12, "bold"),
        )
        self.close_button.pack(side="right")

    def _section(self, master: Any, row: int, title: str) -> int:
        ctk.CTkLabel(
            master, text=title, font=font(10, "bold"), text_color=TEAL, anchor="w"
        ).grid(row=row, column=0, sticky="w", padx=14, pady=(6, 5))
        return row + 1

    def _link_button(self, master: Any, label: str, url: str) -> ctk.CTkButton:
        return ctk.CTkButton(
            master,
            text=label,
            command=lambda u=url: self._open_url(u),
            height=30,
            corner_radius=8,
            border_width=1,
            border_color=BORDER,
            fg_color=BG_PANEL,
            hover_color=BG_RAISED_HOVER,
            text_color=TEXT,
            font=font(11),
            anchor="w",
        )

    def _open_url(self, url: str) -> None:
        try:
            webbrowser.open(url, new=2)
        except Exception:  # pragma: no cover - browser unavailable
            pass

    # -- helpers ------------------------------------------------------------
    def collect_texts(self) -> list[str]:
        """Return every visible label/button text (used by tests and accessibility)."""
        texts: list[str] = []

        def visit(widget: Any) -> None:
            try:
                value = widget.cget("text")
            except Exception:
                value = None
            if isinstance(value, str) and value.strip():
                texts.append(value)
            for child in widget.winfo_children():
                visit(child)

        visit(self)
        return texts

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.destroy()
        except tk.TclError:  # pragma: no cover - already destroyed
            pass
        if self._on_close is not None:
            self._on_close()


__all__ = ["AboutDialog"]
