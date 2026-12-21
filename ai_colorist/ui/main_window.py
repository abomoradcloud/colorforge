"""Main application window: sources, preview, grading controls and export.

The window is a thin, stateful shell around :class:`~ai_colorist.core.color_engine.GradingSession`.
All grading work happens in one background worker at a time; results are handed
back to the Tk main thread through a queue polled with ``after``.  The ``*_sync``
methods documented in ``docs/architecture.md`` §5.8 run entirely on the calling
(main) thread and raise :class:`ColoristError` subclasses instead of showing
dialogs, which keeps them usable from automated UI tests.
"""

from __future__ import annotations

import queue
import threading
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any, Callable

import customtkinter as ctk

from ai_colorist import __version__
from ai_colorist.core.color_engine import (
    ExportResult,
    GenerationResult,
    GradingSession,
)
from ai_colorist.media.image_loader import LoadedImage, load_image
from ai_colorist.media.video_extractor import (
    VideoInfo,
    extract_frame,
    format_timestamp,
    parse_timestamp,
    probe_video,
)
from ai_colorist.ui.about_dialog import AboutDialog
from ai_colorist.ui.analysis_panel import AnalysisPanel
from ai_colorist.ui.controls import ExportPanel, GradingControls
from ai_colorist.ui.image_viewer import ImageViewer, Thumbnail
from ai_colorist.ui.theme import (
    BG_PANEL,
    BG_RAISED,
    BG_RAISED_HOVER,
    BG_STATUS,
    BG_SUBCARD,
    BG_WINDOW,
    BORDER,
    BORDER_STRONG,
    COLUMN_GAP,
    CORNER_RADIUS,
    CRITICAL,
    HEADER_PAD_X,
    LEFT_COLUMN_WIDTH,
    LEFT_WRAP,
    MIN_WINDOW_HEIGHT,
    MIN_WINDOW_WIDTH,
    RIGHT_COLUMN_WIDTH,
    RIGHT_WRAP,
    SECTION_GAP,
    SUCCESS,
    TEAL,
    TEXT,
    TEXT_DISABLED,
    TEXT_FAINT,
    TEXT_MUTED,
    WARNING,
    WINDOW_SIZE,
    WORKSPACE_PAD,
    font,
    init_theme,
)
from ai_colorist.ui.widgets import Badge, SectionCard, SubCard
from ai_colorist.utils.config import (
    APP_CREDIT_LINE,
    APP_NAME,
    APP_TITLE,
    APP_WEBSITE,
    COLOR_SPACE_NOTE,
    DEFAULT_INTENSITY,
    DEFAULT_LUT_SIZE,
    LUT_SIZES,
    LUT_SCOPE_NOTE,
    SUPPORTED_IMAGE_EXTENSIONS,
    SUPPORTED_VIDEO_EXTENSIONS,
    default_export_dir,
    format_file_size,
)
from ai_colorist.utils.errors import ColoristError, PipelineError
from ai_colorist.utils.logging import get_logger
from ai_colorist.utils.resources import brand_icon_path

logger = get_logger(__name__)

_BUTTON_BG_DISABLED = "#1b1d22"

_STATUS_COLOURS = {
    "info": TEXT_MUTED,
    "busy": TEAL,
    "success": SUCCESS,
    "warning": WARNING,
    "error": CRITICAL,
}

_PLACEHOLDER_INITIAL = (
    "No preview yet.\n"
    "Import a reference image and a target image or video frame, then click Analyze & Generate."
)
_PLACEHOLDER_REFERENCE = (
    "Reference loaded.\n"
    "Import a target image or video frame, then click Analyze & Generate."
)


def _image_filetypes() -> list[tuple[str, str]]:
    patterns = " ".join(f"*{extension}" for extension in SUPPORTED_IMAGE_EXTENSIONS)
    return [("Image files", patterns), ("All files", "*.*")]


def _video_filetypes() -> list[tuple[str, str]]:
    patterns = " ".join(f"*{extension}" for extension in SUPPORTED_VIDEO_EXTENSIONS)
    return [("Video files", patterns), ("All files", "*.*")]


def _display_name(image: LoadedImage) -> str:
    return image.display_name or "Untitled image"


class MainWindow(ctk.CTk):
    """Desktop window for importing sources, previewing and exporting a LUT."""

    def __init__(self, session: GradingSession | None = None) -> None:
        init_theme()
        super().__init__()

        self.title(APP_TITLE)
        self._apply_window_icon()
        self.geometry(WINDOW_SIZE)
        self.minsize(MIN_WINDOW_WIDTH, MIN_WINDOW_HEIGHT)
        self.configure(fg_color=BG_WINDOW)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        # -- session / window state -----------------------------------------
        self._about_dialog: AboutDialog | None = None
        self.session: GradingSession = session if session is not None else GradingSession()
        self.video_info: VideoInfo | None = None
        self.export_result: ExportResult | None = None

        self._closing = False
        self._busy = False
        self._pending_regenerate = False
        self._job_queue: queue.Queue[Callable[[], None]] = queue.Queue()
        self._poll_after_id: str | None = None

        # -- construction ----------------------------------------------------
        self._build_header()
        self._build_workspace()
        self._build_status_bar()
        self._reset_source_displays()
        self._refresh_source_buttons()
        self._update_preview_meta()
        self._set_status(
            "Ready \u2014 import a reference image and a target image or video frame.",
            "info",
        )

        self.protocol("WM_DELETE_WINDOW", self.on_close)
        self._start_polling()

    # ==================================================================
    # Layout
    # ==================================================================
    def _apply_window_icon(self) -> None:
        icon = brand_icon_path()
        if not icon.is_file():
            return
        try:
            self.iconbitmap(default=str(icon))
        except tk.TclError:  # pragma: no cover - platform without .ico support
            try:
                self.iconbitmap(str(icon))
            except tk.TclError:
                pass

    def _open_about(self) -> None:
        """Open (or raise) the non-modal About dialog with author credits."""
        if self._closing:
            return
        if self._about_dialog is not None:
            try:
                if self._about_dialog.winfo_exists():
                    self._about_dialog.deiconify()
                    self._about_dialog.lift()
                    self._about_dialog.focus_force()
                    return
            except tk.TclError:  # pragma: no cover - dialog being destroyed
                pass
            self._about_dialog = None
        self._about_dialog = AboutDialog(self, on_close=self._on_about_closed)

    def _on_about_closed(self) -> None:
        self._about_dialog = None

    def _open_external(self, url: str) -> None:
        """Open a link in the user's default browser (no in-app networking)."""
        try:
            webbrowser.open(url, new=2)
        except Exception:  # pragma: no cover - browser unavailable
            pass

    def _build_header(self) -> None:
        header = ctk.CTkFrame(self, fg_color=BG_PANEL, corner_radius=0)
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(1, weight=1)

        left = ctk.CTkFrame(header, fg_color="transparent")
        left.grid(row=0, column=0, sticky="w", padx=(HEADER_PAD_X, 0), pady=(11, 11))
        ctk.CTkLabel(
            left,
            text=APP_NAME,
            font=font(21, "bold"),
            text_color=TEXT,
            anchor="w",
        ).grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(
            left,
            text="Reference look transfer \u2192 editable 3D LUT \u00b7 DaVinci Resolve 21 Free",
            font=font(11),
            text_color=TEXT_MUTED,
            anchor="w",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        right = ctk.CTkFrame(header, fg_color="transparent")
        right.grid(row=0, column=2, sticky="e", padx=(0, HEADER_PAD_X), pady=11)
        self.about_button = ctk.CTkButton(
            right,
            text="About",
            command=self._open_about,
            width=62,
            height=26,
            corner_radius=8,
            border_width=1,
            border_color=BORDER_STRONG,
            fg_color=BG_RAISED,
            hover_color=BG_RAISED_HOVER,
            text_color=TEXT,
            font=font(11, "bold"),
        )
        self.about_button.pack(side="left", padx=(0, 10))
        Badge(right, "Offline \u00b7 local only", color=TEAL, base=BG_PANEL).pack(
            side="left", padx=(0, 10)
        )
        ctk.CTkLabel(
            right,
            text=f"v{__version__}",
            font=font(11, mono=True),
            text_color=TEXT_FAINT,
        ).pack(side="left")

        tk.Frame(self, height=1, bg=BORDER, bd=0, highlightthickness=0).grid(
            row=1, column=0, sticky="ew"
        )

    def _build_workspace(self) -> None:
        workspace = ctk.CTkFrame(self, fg_color=BG_WINDOW, corner_radius=0)
        workspace.grid(row=2, column=0, sticky="nsew")
        workspace.grid_rowconfigure(0, weight=1)
        workspace.grid_columnconfigure(0, weight=0, minsize=LEFT_COLUMN_WIDTH)
        workspace.grid_columnconfigure(1, weight=1, minsize=560)
        workspace.grid_columnconfigure(2, weight=0, minsize=RIGHT_COLUMN_WIDTH)

        self._build_left_column(workspace)
        self._build_center_column(workspace)
        self._build_right_column(workspace)

    # -- left column: sources + analysis ---------------------------------
    def _build_left_column(self, master: Any) -> None:
        column = ctk.CTkScrollableFrame(
            master,
            fg_color=BG_WINDOW,
            corner_radius=0,
            width=LEFT_COLUMN_WIDTH,
            scrollbar_button_color=BORDER_STRONG,
            scrollbar_button_hover_color=TEXT_FAINT,
        )
        column.grid(
            row=0,
            column=0,
            sticky="nsew",
            padx=(WORKSPACE_PAD, 0),
            pady=WORKSPACE_PAD,
        )
        column.grid_columnconfigure(0, weight=1)

        sources = SectionCard(column, title="Sources", hint="Step 1")
        sources.grid(row=0, column=0, sticky="ew", pady=(0, SECTION_GAP))
        sources.grid_columnconfigure(0, weight=1)
        self._build_reference_card(sources)
        self._build_target_card(sources)
        self._build_video_card(sources)

        self.analysis_panel = AnalysisPanel(
            column,
            on_analyze_reference=self._start_analyze_reference,
            on_analyze_target=self._start_analyze_target,
        )
        self.analysis_panel.grid(row=1, column=0, sticky="ew", pady=(0, SECTION_GAP))

    def _build_reference_card(self, master: Any) -> None:
        card = SubCard(master)
        card.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 10))
        card.grid_columnconfigure(0, weight=1)

        head = ctk.CTkFrame(card, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=10, pady=(9, 6))
        head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            head, text="REFERENCE", font=font(10, "bold"), text_color=TEXT_MUTED, anchor="w"
        ).grid(row=0, column=0, sticky="w")
        self.reference_badge = Badge(head, "Not set", color=TEXT_FAINT, base=BG_SUBCARD)
        self.reference_badge.grid(row=0, column=1, sticky="e")

        self.reference_thumb = Thumbnail(
            card,
            placeholder="Import a reference image\nto borrow its look",
            height=140,
            width=200,
        )
        self.reference_thumb.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 8))

        self.reference_name_label = ctk.CTkLabel(
            card,
            text="No reference image",
            font=font(12, "bold"),
            text_color=TEXT,
            anchor="w",
            justify="left",
            wraplength=LEFT_WRAP,
        )
        self.reference_name_label.grid(row=2, column=0, sticky="w", padx=10)

        self.reference_meta_label = ctk.CTkLabel(
            card,
            text="The look you want to borrow.",
            font=font(11, mono=True),
            text_color=TEXT_MUTED,
            anchor="w",
            justify="left",
            wraplength=LEFT_WRAP,
        )
        self.reference_meta_label.grid(row=3, column=0, sticky="w", padx=10, pady=(2, 0))

        self.reference_warning_label = ctk.CTkLabel(
            card,
            text="",
            font=font(11),
            text_color=WARNING,
            anchor="w",
            justify="left",
            wraplength=LEFT_WRAP,
        )
        self.reference_warning_label.grid(row=4, column=0, sticky="w", padx=10, pady=(4, 0))
        self.reference_warning_label.grid_remove()

        self.import_reference_button = self._make_secondary_button(
            card, "Import Reference Image\u2026", self._browse_reference
        )
        self.import_reference_button.grid(row=5, column=0, sticky="ew", padx=10, pady=(9, 10))

    def _build_target_card(self, master: Any) -> None:
        card = SubCard(master)
        card.grid(row=2, column=0, sticky="ew", padx=12, pady=(0, 10))
        card.grid_columnconfigure(0, weight=1)

        head = ctk.CTkFrame(card, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=10, pady=(9, 6))
        head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            head, text="TARGET", font=font(10, "bold"), text_color=TEXT_MUTED, anchor="w"
        ).grid(row=0, column=0, sticky="w")
        self.target_badge = Badge(head, "Not set", color=TEXT_FAINT, base=BG_SUBCARD)
        self.target_badge.grid(row=0, column=1, sticky="e")

        self.target_thumb = Thumbnail(
            card,
            placeholder="Import a target image\nor extract a video frame",
            height=140,
            width=200,
        )
        self.target_thumb.grid(row=1, column=0, sticky="ew", padx=10, pady=(0, 8))

        self.target_name_label = ctk.CTkLabel(
            card,
            text="No target image",
            font=font(12, "bold"),
            text_color=TEXT,
            anchor="w",
            justify="left",
            wraplength=LEFT_WRAP,
        )
        self.target_name_label.grid(row=2, column=0, sticky="w", padx=10)

        self.target_meta_label = ctk.CTkLabel(
            card,
            text="The image or video frame to grade.",
            font=font(11, mono=True),
            text_color=TEXT_MUTED,
            anchor="w",
            justify="left",
            wraplength=LEFT_WRAP,
        )
        self.target_meta_label.grid(row=3, column=0, sticky="w", padx=10, pady=(2, 0))

        self.target_warning_label = ctk.CTkLabel(
            card,
            text="",
            font=font(11),
            text_color=WARNING,
            anchor="w",
            justify="left",
            wraplength=LEFT_WRAP,
        )
        self.target_warning_label.grid(row=4, column=0, sticky="w", padx=10, pady=(4, 0))
        self.target_warning_label.grid_remove()

        self.import_target_button = self._make_secondary_button(
            card, "Import Target Image\u2026", self._browse_target
        )
        self.import_target_button.grid(row=5, column=0, sticky="ew", padx=10, pady=(9, 10))

    def _build_video_card(self, master: Any) -> None:
        card = SubCard(master)
        card.grid(row=3, column=0, sticky="ew", padx=12, pady=(0, 12))
        card.grid_columnconfigure(0, weight=1)

        head = ctk.CTkFrame(card, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=10, pady=(9, 6))
        head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(
            head, text="VIDEO FRAME", font=font(10, "bold"), text_color=TEXT_MUTED, anchor="w"
        ).grid(row=0, column=0, sticky="w")
        self.video_badge = Badge(head, "Not set", color=TEXT_FAINT, base=BG_SUBCARD)
        self.video_badge.grid(row=0, column=1, sticky="e")

        self.video_info_label = ctk.CTkLabel(
            card,
            text="No video imported yet.",
            font=font(11, mono=True),
            text_color=TEXT_MUTED,
            anchor="w",
            justify="left",
            wraplength=LEFT_WRAP,
        )
        self.video_info_label.grid(row=1, column=0, sticky="w", padx=10)

        self.video_warning_label = ctk.CTkLabel(
            card,
            text="",
            font=font(11),
            text_color=WARNING,
            anchor="w",
            justify="left",
            wraplength=LEFT_WRAP,
        )
        self.video_warning_label.grid(row=2, column=0, sticky="w", padx=10, pady=(4, 0))
        self.video_warning_label.grid_remove()

        self.import_video_button = self._make_secondary_button(
            card, "Import Video\u2026", self._browse_video
        )
        self.import_video_button.grid(row=3, column=0, sticky="ew", padx=10, pady=(8, 8))

        timestamp_row = ctk.CTkFrame(card, fg_color="transparent")
        timestamp_row.grid(row=4, column=0, sticky="ew", padx=10, pady=(0, 10))
        timestamp_row.grid_columnconfigure(0, weight=1)

        self.timestamp_entry = ctk.CTkEntry(
            timestamp_row,
            height=32,
            corner_radius=8,
            border_width=1,
            border_color=BORDER_STRONG,
            fg_color="#121418",
            text_color=TEXT,
            placeholder_text="00:00:00.000",
            font=font(12, mono=True),
        )
        self.timestamp_entry.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.timestamp_entry.insert(0, "00:00:00.000")

        self.extract_button = ctk.CTkButton(
            timestamp_row,
            text="Extract Frame",
            command=self._start_extract,
            width=104,
            height=32,
            corner_radius=8,
            border_width=1,
            border_color=BORDER_STRONG,
            fg_color=BG_RAISED,
            hover_color=BG_RAISED_HOVER,
            text_color=TEXT,
            text_color_disabled=TEXT_DISABLED,
            font=font(12, "bold"),
        )
        self.extract_button.grid(row=0, column=1, sticky="e")

        ctk.CTkLabel(
            card,
            text="Accepts seconds (12.5), MM:SS or HH:MM:SS.mmm.",
            font=font(10),
            text_color=TEXT_FAINT,
            anchor="w",
        ).grid(row=5, column=0, sticky="w", padx=10, pady=(0, 9))

    # -- center column: preview ------------------------------------------
    def _build_center_column(self, master: Any) -> None:
        column = ctk.CTkFrame(master, fg_color=BG_WINDOW, corner_radius=0)
        column.grid(
            row=0,
            column=1,
            sticky="nsew",
            padx=COLUMN_GAP,
            pady=WORKSPACE_PAD,
        )
        column.grid_rowconfigure(0, weight=1)
        column.grid_columnconfigure(0, weight=1)

        card = SectionCard(column, title="Preview", hint="Rec.709 / sRGB display-referred")
        card.grid(row=0, column=0, sticky="nsew")
        card.grid_rowconfigure(1, weight=1)
        card.grid_columnconfigure(0, weight=1)

        body = ctk.CTkFrame(card, fg_color="transparent")
        body.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 10))
        body.grid_rowconfigure(1, weight=1)
        body.grid_columnconfigure(0, weight=1)

        toolbar = ctk.CTkFrame(body, fg_color="transparent")
        toolbar.grid(row=0, column=0, sticky="ew")
        toolbar.grid_columnconfigure(1, weight=1)

        self.mode_selector = ctk.CTkSegmentedButton(
            toolbar,
            values=["Before", "After", "Split"],
            command=self._on_mode_selected,
            height=30,
            corner_radius=8,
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
        self.mode_selector.grid(row=0, column=0, sticky="w")
        self.mode_selector.set("After")

        self.split_label = ctk.CTkLabel(
            toolbar, text="Split", font=font(11), text_color=TEXT_FAINT, anchor="e"
        )
        self.split_label.grid(row=0, column=2, sticky="e", padx=(10, 6))

        self.split_slider = ctk.CTkSlider(
            toolbar,
            from_=0,
            to=100,
            width=170,
            height=18,
            corner_radius=9,
            button_corner_radius=9,
            button_length=12,
            fg_color="#2a2e37",
            progress_color=TEAL,
            button_color=TEAL,
            button_hover_color="#6ec6d2",
            command=self._on_split_move,
        )
        self.split_slider.set(50)
        self.split_slider.grid(row=0, column=3, sticky="e")
        self.split_slider.configure(state="disabled")

        self.split_value_label = ctk.CTkLabel(
            toolbar,
            text="50%",
            font=font(11, mono=True),
            text_color=TEXT_FAINT,
            anchor="e",
            width=42,
        )
        self.split_value_label.grid(row=0, column=4, sticky="e", padx=(6, 0))

        self.viewer = ImageViewer(body, placeholder=_PLACEHOLDER_INITIAL)
        self.viewer.grid(row=1, column=0, sticky="nsew", pady=(10, 8))

        footer = ctk.CTkFrame(body, fg_color="transparent")
        footer.grid(row=2, column=0, sticky="ew")
        footer.grid_columnconfigure(0, weight=1)

        self.preview_info_label = ctk.CTkLabel(
            footer,
            text="No preview yet.",
            font=font(11),
            text_color=TEXT_MUTED,
            anchor="w",
            justify="left",
            wraplength=520,
        )
        self.preview_info_label.grid(row=0, column=0, sticky="w")

        self.preview_validation_label = ctk.CTkLabel(
            footer,
            text="No LUT yet",
            font=font(11, mono=True),
            text_color=TEXT_FAINT,
            anchor="e",
        )
        self.preview_validation_label.grid(row=0, column=1, sticky="e", padx=(10, 0))

    # -- right column: controls + export + scope -------------------------
    def _build_right_column(self, master: Any) -> None:
        column = ctk.CTkScrollableFrame(
            master,
            fg_color=BG_WINDOW,
            corner_radius=0,
            width=RIGHT_COLUMN_WIDTH,
            scrollbar_button_color=BORDER_STRONG,
            scrollbar_button_hover_color=TEXT_FAINT,
        )
        column.grid(
            row=0,
            column=2,
            sticky="nsew",
            padx=(0, WORKSPACE_PAD),
            pady=WORKSPACE_PAD,
        )
        column.grid_columnconfigure(0, weight=1)

        self.controls = GradingControls(
            column,
            on_generate=self._start_generate,
            on_reset=self._start_reset,
            on_intensity_release=self._on_intensity_released,
            on_lut_size_change=self._on_lut_size_changed,
            initial_intensity=DEFAULT_INTENSITY,
            initial_lut_size=DEFAULT_LUT_SIZE,
        )
        self.controls.grid(row=0, column=0, sticky="ew", pady=(0, SECTION_GAP))

        self.export_panel = ExportPanel(column, on_export=self._start_export)
        self.export_panel.grid(row=1, column=0, sticky="ew", pady=(0, SECTION_GAP))

        self._build_scope_card(column)

    def _build_scope_card(self, master: Any) -> None:
        card = SectionCard(master, title="Scope & colour space", hint="v1.0 limits")
        card.grid(row=2, column=0, sticky="ew", pady=(0, SECTION_GAP))
        card.grid_columnconfigure(0, weight=1)

        body = ctk.CTkFrame(card, fg_color="transparent")
        body.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 12))
        body.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(
            body,
            text=COLOR_SPACE_NOTE,
            font=font(11),
            text_color=TEXT_MUTED,
            anchor="w",
            justify="left",
            wraplength=RIGHT_WRAP,
        ).grid(row=0, column=0, sticky="ew")

        ctk.CTkLabel(
            body,
            text=LUT_SCOPE_NOTE,
            font=font(11),
            text_color=TEXT_MUTED,
            anchor="w",
            justify="left",
            wraplength=RIGHT_WRAP,
        ).grid(row=1, column=0, sticky="ew", pady=(7, 0))

        ctk.CTkLabel(
            body,
            text=(
                "Resolve 21 Free has no scripting API: importing the .cube and "
                "building the node graph stay manual."
            ),
            font=font(11),
            text_color=TEXT_FAINT,
            anchor="w",
            justify="left",
            wraplength=RIGHT_WRAP,
        ).grid(row=2, column=0, sticky="ew", pady=(7, 0))

    # -- status bar -------------------------------------------------------
    def _build_status_bar(self) -> None:
        bar = ctk.CTkFrame(self, fg_color=BG_STATUS, corner_radius=0)
        bar.grid(row=3, column=0, sticky="ew")
        bar.grid_columnconfigure(0, weight=1)

        tk.Frame(bar, height=1, bg=BORDER, bd=0, highlightthickness=0).grid(
            row=0, column=0, sticky="ew"
        )

        content = ctk.CTkFrame(bar, fg_color="transparent")
        content.grid(row=1, column=0, sticky="ew", padx=16, pady=(5, 5))
        content.grid_columnconfigure(1, weight=1)

        self.status_dot = tk.Label(
            content,
            text="\u25cf",
            fg=TEXT_MUTED,
            bg=BG_STATUS,
            font=font(11),
            bd=0,
            highlightthickness=0,
        )
        self.status_dot.grid(row=0, column=0, sticky="w", padx=(0, 7))

        self.status_label = ctk.CTkLabel(
            content,
            text="Ready",
            font=font(11),
            text_color=TEXT_MUTED,
            anchor="w",
            justify="left",
        )
        self.status_label.grid(row=0, column=1, sticky="ew")

        self.progress = ctk.CTkProgressBar(
            content,
            mode="indeterminate",
            width=120,
            height=4,
            corner_radius=2,
            fg_color="#242832",
            progress_color=TEAL,
        )
        self.progress.grid(row=0, column=2, sticky="e", padx=(12, 14))
        self.progress.grid_remove()

        self.credit_button = ctk.CTkButton(
            content,
            text=APP_CREDIT_LINE,
            command=lambda: self._open_external(APP_WEBSITE),
            height=20,
            width=10,
            corner_radius=4,
            border_width=0,
            fg_color="transparent",
            hover_color=BG_RAISED,
            text_color=TEXT_FAINT,
            font=font(10),
        )
        self.credit_button.grid(row=0, column=3, sticky="e", padx=(12, 14))

        ctk.CTkLabel(
            content,
            text="Local processing \u00b7 no uploads",
            font=font(10),
            text_color=TEXT_FAINT,
            anchor="e",
        ).grid(row=0, column=4, sticky="e")

    def _make_secondary_button(
        self, master: Any, text: str, command: Callable[[], Any]
    ) -> ctk.CTkButton:
        return ctk.CTkButton(
            master,
            text=text,
            command=command,
            height=32,
            corner_radius=8,
            border_width=1,
            border_color=BORDER_STRONG,
            fg_color=BG_RAISED,
            hover_color=BG_RAISED_HOVER,
            text_color=TEXT,
            text_color_disabled=TEXT_DISABLED,
            font=font(12, "bold"),
        )

    # ==================================================================
    # Public control surface (architecture §5.8)
    # ==================================================================
    @property
    def intensity(self) -> float:
        return self.controls.intensity

    @property
    def lut_size(self) -> int:
        return self.controls.lut_size

    def set_intensity(self, value: float) -> None:
        """Clamp to ``[0, 1]`` and update the slider + label only."""
        self.controls.set_intensity(value)
        self._update_preview_meta()

    def set_lut_size(self, size: int) -> None:
        """Select a LUT size from ``LUT_SIZES`` and update the selector only."""
        self.controls.set_lut_size(size)
        self._update_preview_meta()

    def set_preview_mode(self, mode: str) -> None:
        """Select ``"before"``, ``"after"`` or ``"split"``."""
        normalised = str(mode).strip().lower()
        if normalised not in ("before", "after", "split"):
            raise ValueError(f"Unknown preview mode {mode!r}; expected before, after or split")
        self.viewer.set_mode(normalised)
        self.mode_selector.set(normalised.capitalize())
        is_split = normalised == "split"
        self.split_slider.configure(state="normal" if is_split else "disabled")
        self.split_label.configure(text_color=TEXT_MUTED if is_split else TEXT_FAINT)
        self.split_value_label.configure(text_color=TEXT_MUTED if is_split else TEXT_FAINT)

    # ==================================================================
    # Synchronous workflow (main thread; raises ColoristError)
    # ==================================================================
    def load_reference_sync(self, path: str | Path) -> LoadedImage:
        image = load_image(path)
        self._apply_reference(image)
        return image

    def load_target_sync(self, path: str | Path) -> LoadedImage:
        image = load_image(path)
        self._apply_target(image)
        return image

    def import_video_sync(
        self, path: str | Path, timestamp_text: str = "00:00:00.000"
    ) -> LoadedImage:
        info = probe_video(path)
        seconds = parse_timestamp(timestamp_text)
        frame = extract_frame(info.path, seconds, info=info)
        self._apply_video_target(info, frame, seconds)
        return frame

    def extract_frame_sync(self, timestamp_text: str | None = None) -> LoadedImage:
        if self.video_info is None:
            raise PipelineError(
                "No video is imported. Import a video before extracting a frame."
            )
        text = timestamp_text if timestamp_text is not None else self.timestamp_entry.get()
        seconds = parse_timestamp(text)
        frame = extract_frame(self.video_info.path, seconds, info=self.video_info)
        self._apply_video_target(self.video_info, frame, seconds)
        return frame

    def analyze_reference_sync(self):
        report = self.session.analyze_reference()
        self._apply_reference_analysis(report)
        return report

    def analyze_target_sync(self):
        report = self.session.analyze_target()
        self._apply_target_analysis(report)
        return report

    def generate_sync(self) -> GenerationResult:
        result = self.session.generate(intensity=self.intensity, lut_size=self.lut_size)
        self._apply_generation(result)
        return result

    def regenerate_sync(self) -> GenerationResult | None:
        if (
            self.session.last_result is None
            or self.session.reference is None
            or self.session.target is None
        ):
            return None
        result = self.session.generate(intensity=self.intensity, lut_size=self.lut_size)
        self._apply_generation(result)
        return result

    def reset_controls_sync(self) -> None:
        self.controls.set_intensity(DEFAULT_INTENSITY)
        self.controls.set_lut_size(DEFAULT_LUT_SIZE)
        self.set_preview_mode("after")
        self._set_split_position(50)
        self._update_preview_meta()
        if self.session.last_result is not None:
            self.regenerate_sync()
        self._set_status("Controls reset to defaults.", "info")

    def export_lut_sync(self, path: str | Path) -> ExportResult:
        result = self.session.export_lut(path)
        self._apply_export(result)
        return result

    def on_close(self) -> None:
        """Cancel pending callbacks and destroy the window exactly once."""
        if self._closing:
            return
        self._closing = True
        self._pending_regenerate = False
        if self._about_dialog is not None:
            dialog, self._about_dialog = self._about_dialog, None
            try:
                dialog.close()
            except Exception:  # pragma: no cover - teardown best effort
                pass
        if self._poll_after_id is not None:
            try:
                self.after_cancel(self._poll_after_id)
            except Exception:  # pragma: no cover - Tcl teardown race
                pass
            self._poll_after_id = None
        try:
            self.destroy()
        except tk.TclError:  # pragma: no cover - already destroyed
            pass

    # ==================================================================
    # State application (main thread)
    # ==================================================================
    def _reset_source_displays(self) -> None:
        self.reference_badge.set("Not set", TEXT_FAINT)
        self.reference_name_label.configure(text="No reference image")
        self.reference_meta_label.configure(text="The look you want to borrow.")
        self.reference_warning_label.configure(text="")
        self.reference_warning_label.grid_remove()

        self.target_badge.set("Not set", TEXT_FAINT)
        self.target_name_label.configure(text="No target image")
        self.target_meta_label.configure(text="The image or video frame to grade.")
        self.target_warning_label.configure(text="")
        self.target_warning_label.grid_remove()

        self.video_badge.set("Not set", TEXT_FAINT)
        self.video_info_label.configure(text="No video imported yet.")
        self.video_warning_label.configure(text="")
        self.video_warning_label.grid_remove()

    def _apply_reference(self, image: LoadedImage) -> None:
        self.session.set_reference(image)
        self.reference_thumb.set_image(image.preview_rgb(512))
        self.reference_badge.set("Loaded", SUCCESS)
        self.reference_name_label.configure(text=_display_name(image))
        self.reference_meta_label.configure(
            text=(
                f"{image.width}\u00d7{image.height} \u00b7 {image.source_format} \u00b7 "
                f"{format_file_size(image.file_size_bytes)}"
            )
        )
        self._set_warning(
            self.reference_warning_label,
            image.warnings,
            prefix="Note: ",
        )
        self.analysis_panel.set_reference_report(None)
        self.analysis_panel.set_compatibility(None)
        self._clear_result_visuals(self._sources_placeholder())
        self._set_status(
            f"Reference loaded: {_display_name(image)} ({image.width}\u00d7{image.height}).",
            "success",
        )

    def _apply_target(self, image: LoadedImage) -> None:
        self.session.set_target(image)
        self._reset_video_state()
        self.target_thumb.set_image(image.preview_rgb(512))
        self.target_badge.set("Loaded", SUCCESS)
        self.target_name_label.configure(text=_display_name(image))
        self.target_meta_label.configure(
            text=(
                f"{image.width}\u00d7{image.height} \u00b7 {image.source_format} \u00b7 "
                f"{format_file_size(image.file_size_bytes)}"
            )
        )
        self._set_warning(self.target_warning_label, image.warnings, prefix="Note: ")
        self.analysis_panel.set_target_report(None)
        self.analysis_panel.set_compatibility(None)
        self._clear_result_visuals(self._sources_placeholder())
        self._set_status(
            f"Target loaded: {_display_name(image)} ({image.width}\u00d7{image.height}).",
            "success",
        )

    def _apply_video_payload(self, payload: tuple[VideoInfo, LoadedImage, float]) -> None:
        info, frame, seconds = payload
        self._apply_video_target(info, frame, seconds)

    def _apply_video_target(
        self, info: VideoInfo, frame: LoadedImage, timestamp_seconds: float
    ) -> None:
        self.video_info = info
        self.session.set_target(frame)

        self.video_badge.set("Loaded", TEAL)
        fps_text = f"{info.fps:.2f} fps" if info.fps > 0 else "fps n/a"
        self.video_info_label.configure(
            text=(
                f"{format_timestamp(info.duration_seconds)} \u00b7 {fps_text} \u00b7 "
                f"{info.width}\u00d7{info.height} \u00b7 {info.codec}"
            )
        )
        self._set_warning(self.video_warning_label, info.warnings, prefix="")

        timestamp = format_timestamp(timestamp_seconds)
        self.timestamp_entry.delete(0, "end")
        self.timestamp_entry.insert(0, timestamp)

        self.target_thumb.set_image(frame.preview_rgb(512))
        self.target_badge.set("Video frame", TEAL)
        self.target_name_label.configure(text=info.path.name)
        self.target_meta_label.configure(
            text=(
                f"{frame.width}\u00d7{frame.height} \u00b7 {info.codec} \u00b7 "
                f"frame @ {timestamp}"
            )
        )
        self._set_warning(self.target_warning_label, frame.warnings, prefix="Note: ")

        self.analysis_panel.set_target_report(None)
        self.analysis_panel.set_compatibility(None)
        self._clear_result_visuals(self._sources_placeholder())
        self._refresh_source_buttons()
        self._set_status(
            f"Video frame loaded: {info.path.name} @ {timestamp}.", "success"
        )

    def _reset_video_state(self) -> None:
        self.video_info = None
        self.video_badge.set("Not set", TEXT_FAINT)
        self.video_info_label.configure(text="No video imported yet.")
        self.video_warning_label.configure(text="")
        self.video_warning_label.grid_remove()
        self._refresh_source_buttons()

    def _apply_reference_analysis(self, report: Any) -> None:
        self.analysis_panel.set_reference_report(report)
        self.analysis_panel.set_compatibility(self.session.compatibility)
        self._set_status(
            f"Reference analysed: mean L* {report.lab.mean[0]:.1f}, "
            f"median chroma {report.chroma.median:.1f}.",
            "success",
        )

    def _apply_target_analysis(self, report: Any) -> None:
        self.analysis_panel.set_target_report(report)
        self.analysis_panel.set_compatibility(self.session.compatibility)
        self._set_status(
            f"Target analysed: mean L* {report.lab.mean[0]:.1f}, "
            f"median chroma {report.chroma.median:.1f}.",
            "success",
        )

    def _apply_generation(self, result: GenerationResult) -> None:
        self.export_result = None
        self.viewer.set_images(result.preview_original, result.preview_graded)

        self.analysis_panel.set_reference_report(self.session.reference_report)
        self.analysis_panel.set_target_report(self.session.target_report)
        self.analysis_panel.set_compatibility(self.session.compatibility)
        self.analysis_panel.set_validation(result.validation, result.lut_size)
        self.export_panel.set_lut_info(result)
        self._update_preview_meta()

        validation = result.validation
        self.preview_validation_label.configure(
            text=(
                f"MAE {validation.mae_levels:.2f} \u00b7 P95 {validation.p95_levels:.2f} levels"
            ),
            text_color=SUCCESS if validation.within_tolerance else CRITICAL,
        )
        if validation.within_tolerance:
            self._set_status(
                f"Look generated in {result.elapsed_seconds:.2f} s \u00b7 "
                f"{result.lut_size}\u00b3 LUT \u00b7 validation within tolerance.",
                "success",
            )
        else:
            self._set_status(
                "Look generated, but LUT validation is outside tolerance "
                f"(MAE {validation.mae_levels:.2f}, P95 {validation.p95_levels:.2f} levels).",
                "warning",
            )

        if (
            abs(float(result.intensity) - self.intensity) > 1e-9
            or int(result.lut_size) != self.lut_size
        ):
            self._pending_regenerate = True

    def _apply_export(self, result: ExportResult) -> None:
        self.export_result = result
        self.export_panel.set_export_result(result)
        self._set_status(
            f"LUT exported and verified: {result.path.name} "
            f"({format_file_size(result.file_size_bytes)}).",
            "success",
        )

    def _clear_result_visuals(self, placeholder: str) -> None:
        """Drop preview, validation and export state after the inputs change."""
        self.export_result = None
        self.export_panel.set_lut_info(None)
        self.analysis_panel.set_validation(None)
        self.viewer.show_placeholder(placeholder)
        self.preview_validation_label.configure(text="No LUT yet", text_color=TEXT_FAINT)
        self._update_preview_meta()

    def _sources_placeholder(self) -> str:
        """Contextual placeholder for the viewer after an input changes."""
        if self.session.reference is not None and self.session.target is not None:
            return (
                "Sources ready.\n"
                "Click Analyze & Generate to see the look."
            )
        if self.session.reference is not None:
            return _PLACEHOLDER_REFERENCE
        if self.session.target is not None:
            return (
                "Target loaded.\n"
                "Import a reference image, then click Analyze & Generate."
            )
        return _PLACEHOLDER_INITIAL

    def _set_warning(self, label: ctk.CTkLabel, warnings: Any, *, prefix: str) -> None:
        messages = [str(message) for message in (warnings or ()) if str(message).strip()]
        if not messages:
            label.configure(text="")
            label.grid_remove()
            return
        label.configure(text="\n".join(prefix + message for message in messages))
        label.grid()

    # ==================================================================
    # Async actions (worker thread + main-thread completion)
    # ==================================================================
    def _browse_reference(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="Import reference image",
            filetypes=_image_filetypes(),
        )
        if not path:
            return
        self._run_async(
            lambda: load_image(path),
            self._apply_reference,
            f"Loading reference {Path(path).name}",
        )

    def _browse_target(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="Import target image",
            filetypes=_image_filetypes(),
        )
        if not path:
            return
        self._run_async(
            lambda: load_image(path),
            self._apply_target,
            f"Loading target {Path(path).name}",
        )

    def _browse_video(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="Import target video",
            filetypes=_video_filetypes(),
        )
        if not path:
            return
        timestamp_text = self.timestamp_entry.get() or "00:00:00.000"
        self._run_async(
            lambda: self._import_video_work(path, timestamp_text),
            self._apply_video_payload,
            f"Importing video {Path(path).name}",
        )

    @staticmethod
    def _import_video_work(
        path: str | Path, timestamp_text: str
    ) -> tuple[VideoInfo, LoadedImage, float]:
        info = probe_video(path)
        seconds = parse_timestamp(timestamp_text)
        frame = extract_frame(info.path, seconds, info=info)
        return info, frame, seconds

    def _start_extract(self) -> None:
        if self.video_info is None or self._busy:
            return
        info = self.video_info
        timestamp_text = self.timestamp_entry.get()
        self._run_async(
            lambda: self._extract_work(info, timestamp_text),
            self._apply_video_payload,
            "Extracting video frame",
        )

    @staticmethod
    def _extract_work(
        info: VideoInfo, timestamp_text: str
    ) -> tuple[VideoInfo, LoadedImage, float]:
        seconds = parse_timestamp(timestamp_text)
        frame = extract_frame(info.path, seconds, info=info)
        return info, frame, seconds

    def _start_analyze_reference(self) -> None:
        self._run_async(
            self.session.analyze_reference,
            self._apply_reference_analysis,
            "Analysing reference",
        )

    def _start_analyze_target(self) -> None:
        self._run_async(
            self.session.analyze_target,
            self._apply_target_analysis,
            "Analysing target",
        )

    def _start_generate(self) -> None:
        if self._busy:
            self._pending_regenerate = True
            return
        intensity = self.intensity
        lut_size = self.lut_size
        self._run_async(
            lambda: self.session.generate(intensity=intensity, lut_size=lut_size),
            self._apply_generation,
            "Analyzing and generating look",
        )

    def _request_regenerate(self, *, force: bool = False) -> None:
        if (
            self.session.last_result is None
            or self.session.reference is None
            or self.session.target is None
        ):
            return
        if self._busy:
            self._pending_regenerate = True
            return
        last = self.session.last_result
        if (
            not force
            and abs(float(last.intensity) - self.intensity) < 1e-9
            and int(last.lut_size) == self.lut_size
        ):
            return
        intensity = self.intensity
        lut_size = self.lut_size
        self._run_async(
            lambda: self.session.generate(intensity=intensity, lut_size=lut_size),
            self._apply_generation,
            "Regenerating look",
        )

    def _start_reset(self) -> None:
        if self._busy:
            return
        self.controls.set_intensity(DEFAULT_INTENSITY)
        self.controls.set_lut_size(DEFAULT_LUT_SIZE)
        self.set_preview_mode("after")
        self._set_split_position(50)
        if self.session.last_result is not None:
            self._request_regenerate(force=True)
        else:
            self._update_preview_meta()
            self._set_status("Controls reset to defaults.", "info")

    def _start_export(self) -> None:
        if not self.export_panel.can_export or self._busy:
            return
        initial_name = (
            f"AI_Colorist_Look_{int(round(self.intensity * 100.0))}pct_"
            f"{self.lut_size}.cube"
        )
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Export 3D LUT",
            defaultextension=".cube",
            initialdir=str(default_export_dir()),
            initialfile=initial_name,
            filetypes=[("3D LUT (.cube)", "*.cube"), ("All files", "*.*")],
        )
        if not path:
            return
        self._run_async(
            lambda: self.session.export_lut(path),
            self._apply_export,
            "Exporting LUT",
        )

    # -- callbacks from child panels -------------------------------------
    def _on_mode_selected(self, value: str) -> None:
        try:
            self.set_preview_mode(str(value).lower())
        except ValueError as exc:  # pragma: no cover - segmented values are fixed
            self._report_error(exc, "Changing preview mode")

    def _on_split_move(self, value: float) -> None:
        try:
            fraction = max(0.0, min(1.0, float(value) / 100.0))
        except (TypeError, ValueError):  # pragma: no cover - slider is numeric
            return
        self.viewer.set_split_position(fraction)
        self.split_value_label.configure(text=f"{int(round(fraction * 100.0))}%")

    def _on_intensity_released(self, _value: float) -> None:
        self._update_preview_meta()
        if self.session.last_result is not None:
            self._request_regenerate()

    def _on_lut_size_changed(self, _size: int) -> None:
        self._update_preview_meta()
        if self.session.last_result is not None:
            self._request_regenerate()

    def _set_split_position(self, percent: float) -> None:
        value = max(0.0, min(100.0, float(percent)))
        self.split_slider.set(value)
        self.split_value_label.configure(text=f"{int(round(value))}%")
        self.viewer.set_split_position(value / 100.0)

    # ==================================================================
    # Worker plumbing
    # ==================================================================
    def _run_async(
        self,
        work: Callable[[], Any],
        on_success: Callable[[Any], None],
        description: str,
    ) -> bool:
        """Run ``work`` in a daemon thread; deliver the result on the main thread."""
        if self._busy or self._closing:
            return False
        self._set_busy(True)
        self._set_status(f"{description}\u2026", "busy")

        def runner() -> None:
            try:
                result = work()
            except BaseException as exc:  # noqa: BLE001 - reported to the user
                self._job_queue.put(
                    lambda error=exc: self._finish_job_error(error, description)
                )
            else:
                self._job_queue.put(
                    lambda value=result: self._finish_job_success(
                        value, on_success, description
                    )
                )

        threading.Thread(target=runner, daemon=True, name="colorist-worker").start()
        return True

    def _start_polling(self) -> None:
        if self._closing:
            return
        try:
            self._poll_after_id = self.after(60, self._poll_jobs)
        except (tk.TclError, RuntimeError):  # pragma: no cover - window closing
            self._poll_after_id = None

    def _poll_jobs(self) -> None:
        self._poll_after_id = None
        if self._closing:
            return
        while True:
            try:
                callback = self._job_queue.get_nowait()
            except queue.Empty:
                break
            try:
                callback()
            except Exception as exc:  # pragma: no cover - defensive
                self._report_error(exc, "Processing a background result")
        self._start_polling()

    def _finish_job_success(
        self,
        result: Any,
        on_success: Callable[[Any], None],
        description: str,
    ) -> None:
        if self._closing:
            return
        self._set_busy(False)
        try:
            on_success(result)
        except Exception as exc:  # pragma: no cover - defensive UI error path
            self._report_error(exc, description)
        finally:
            self._drain_pending()

    def _finish_job_error(self, exc: BaseException, description: str) -> None:
        if self._closing:
            return
        self._set_busy(False)
        self._report_error(exc, description)
        self._drain_pending()

    def _drain_pending(self) -> None:
        if self._closing or not self._pending_regenerate:
            return
        self._pending_regenerate = False
        try:
            self.after(20, lambda: self._request_regenerate(force=True))
        except (tk.TclError, RuntimeError):  # pragma: no cover - closing
            pass

    # ==================================================================
    # Busy / status / error presentation
    # ==================================================================
    def _set_busy(self, busy: bool) -> None:
        self._busy = bool(busy)
        self.controls.set_busy(self._busy)
        self.analysis_panel.set_busy(self._busy)
        self.export_panel.set_busy(self._busy)
        self._refresh_source_buttons()
        if self._busy:
            self.progress.grid()
            try:
                self.progress.start()
            except (tk.TclError, RuntimeError):  # pragma: no cover
                pass
        else:
            try:
                self.progress.stop()
            except (tk.TclError, RuntimeError):  # pragma: no cover
                pass
            self.progress.grid_remove()

    def _refresh_source_buttons(self) -> None:
        state = "disabled" if self._busy else "normal"
        background = _BUTTON_BG_DISABLED if self._busy else BG_RAISED
        hover = _BUTTON_BG_DISABLED if self._busy else BG_RAISED_HOVER
        for button in (
            self.import_reference_button,
            self.import_target_button,
            self.import_video_button,
        ):
            button.configure(state=state, fg_color=background, hover_color=hover)

        extract_state = "normal" if (not self._busy and self.video_info is not None) else "disabled"
        self.extract_button.configure(
            state=extract_state,
            fg_color=BG_RAISED if extract_state == "normal" else _BUTTON_BG_DISABLED,
            hover_color=BG_RAISED_HOVER if extract_state == "normal" else _BUTTON_BG_DISABLED,
        )

    def _set_status(self, text: str, kind: str = "info") -> None:
        colour = _STATUS_COLOURS.get(kind, TEXT_MUTED)
        try:
            self.status_dot.configure(fg=colour)
            self.status_label.configure(
                text=text, text_color=TEXT if kind != "info" else TEXT_MUTED
            )
        except tk.TclError:  # pragma: no cover - window closing
            pass

    def _report_error(self, exc: BaseException, context: str) -> None:
        if self._closing:
            return
        message = str(exc) if isinstance(exc, ColoristError) else f"Unexpected error: {exc}"
        logger.error(
            "%s failed: %s",
            context,
            exc,
            exc_info=(type(exc), exc, exc.__traceback__),
        )
        self._set_status(f"{context} failed: {message}", "error")
        try:
            messagebox.showerror(APP_TITLE, message, parent=self)
        except tk.TclError:  # pragma: no cover - no display
            pass

    def _update_preview_meta(self) -> None:
        if self._closing:
            return
        result = self.session.last_result
        if result is not None:
            height, width = result.preview_original.shape[0], result.preview_original.shape[1]
            text = (
                f"{width}\u00d7{height} preview \u00b7 intensity "
                f"{int(round(self.intensity * 100.0))}% \u00b7 {self.lut_size}\u00b3 LUT"
            )
        elif self.session.target is not None:
            text = (
                "Target ready \u2014 generate a look to compare before and after."
            )
        elif self.session.reference is not None:
            text = "Reference ready \u2014 import a target image or video frame."
        else:
            text = "No preview yet."
        try:
            self.preview_info_label.configure(text=text)
        except tk.TclError:  # pragma: no cover - window closing
            pass


__all__ = ["MainWindow"]
