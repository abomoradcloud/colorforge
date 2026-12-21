"""Preview widgets: the large before/after/split viewer and small thumbnails.

``ImageViewer`` composes one RGB frame (before, after, or a split wipe with a
2 px divider) and zoom-fits it into its canvas while preserving aspect ratio.
Only NumPy + Pillow are used for the image path; Tk widgets are touched on the
main thread only.

Note on naming: the public contract requires attributes named ``before`` and
``after`` on :class:`ImageViewer`.  ``after`` shadows ``tkinter.Misc.after`` on
the instance, so internal scheduling calls ``tkinter.Misc.after(self, ...)``
explicitly.
"""

from __future__ import annotations

import math
import tkinter as tk
from typing import Any

import customtkinter as ctk
import numpy as np
from PIL import Image, ImageTk

from ai_colorist.ui.theme import (
    ACCENT,
    BG_CANVAS,
    BORDER,
    CORNER_RADIUS,
    TEXT_FAINT,
    TEXT_MUTED,
    font,
)

PREVIEW_MODES: tuple[str, ...] = ("before", "after", "split")
DEFAULT_PLACEHOLDER = (
    "No preview yet.\n"
    "Import a reference image and a target image, then click Analyze & Generate."
)

#: Divider colour drawn into the composed split image (accent amber, RGB).
DIVIDER_RGB: tuple[int, int, int] = (240, 162, 59)
DIVIDER_WIDTH = 2

_FIT_PADDING = 10
_CONFIGURE_DEBOUNCE_MS = 35
_SPLIT_DEBOUNCE_MS = 25
_MAX_SIZE_RETRIES = 8


def _coerce_rgb8(value: Any, *, name: str = "image") -> np.ndarray:
    """Validate/normalise an RGB preview array to uint8 ``(H, W, 3)``.

    Arrays that already are C-contiguous uint8 RGB are returned unchanged
    (no copy) so callers can rely on object identity where it matters.
    """
    array = np.asarray(value)
    if array.ndim != 3 or array.shape[2] != 3 or array.shape[0] < 1 or array.shape[1] < 1:
        raise ValueError(f"{name} must be an (H, W, 3) RGB array, got shape {array.shape!r}")
    if array.dtype == np.uint8 and array.flags["C_CONTIGUOUS"]:
        return array
    if array.dtype != np.uint8:
        array = np.clip(np.nan_to_num(array.astype(np.float64, copy=False)), 0.0, 255.0).round().astype(np.uint8)
    return np.ascontiguousarray(array, dtype=np.uint8)


def _resize_array(rgb: np.ndarray, width: int, height: int) -> np.ndarray:
    image = Image.fromarray(rgb, mode="RGB").resize((max(1, width), max(1, height)), Image.Resampling.LANCZOS)
    return np.asarray(image, dtype=np.uint8)


class ImageViewer(ctk.CTkFrame):
    """Large preview surface with zoom-to-fit and before/after/split modes."""

    def __init__(
        self,
        master: Any,
        *,
        placeholder: str = DEFAULT_PLACEHOLDER,
        **kwargs: Any,
    ) -> None:
        kwargs.setdefault("fg_color", BG_CANVAS)
        kwargs.setdefault("corner_radius", CORNER_RADIUS)
        kwargs.setdefault("border_width", 1)
        kwargs.setdefault("border_color", BORDER)
        super().__init__(master, **kwargs)

        # Public state (contract).
        self.before: np.ndarray | None = None
        self.after: np.ndarray | None = None

        self._mode: str = "after"
        self._split_position: float = 0.5
        self._placeholder_text: str = placeholder or DEFAULT_PLACEHOLDER

        self._composed: np.ndarray | None = None
        self._photo: ImageTk.PhotoImage | None = None
        self._redraw_after: str | None = None
        self._destroyed: bool = False
        self._retries: int = 0

        self._canvas = tk.Canvas(self, bg=BG_CANVAS, highlightthickness=0, bd=0, takefocus=0)
        self._canvas.pack(fill="both", expand=True, padx=1, pady=1)
        self._image_item = self._canvas.create_image(0, 0, anchor="center", state="hidden")
        self._placeholder_item = self._canvas.create_text(
            0,
            0,
            anchor="center",
            text=self._placeholder_text,
            fill=TEXT_MUTED,
            font=font(14),
            justify="center",
            width=420,
        )
        self._canvas.bind("<Configure>", self._on_canvas_configure)

    # -- public API ---------------------------------------------------------
    @property
    def has_preview(self) -> bool:
        """True when at least one of ``before`` / ``after`` is available."""
        return self.before is not None or self.after is not None

    @property
    def mode(self) -> str:
        return self._mode

    @mode.setter
    def mode(self, value: str) -> None:
        self.set_mode(value)

    @property
    def split_position(self) -> float:
        return self._split_position

    @split_position.setter
    def split_position(self, value: float) -> None:
        self.set_split_position(value)

    def set_images(self, before: Any, after: Any) -> None:
        """Set the before (original) and after (graded) frames; either may be ``None``."""
        self.before = _coerce_rgb8(before, name="before") if before is not None else None
        self.after = _coerce_rgb8(after, name="after") if after is not None else None
        self._composed = None
        self._retries = 0
        self._schedule_redraw(0)

    def clear(self) -> None:
        """Remove both images; the current placeholder text is shown."""
        self.set_images(None, None)

    def show_placeholder(self, text: str) -> None:
        """Clear both images and show ``text`` in the canvas."""
        self._placeholder_text = text or DEFAULT_PLACEHOLDER
        self.before = None
        self.after = None
        self._composed = None
        self._photo = None
        self._retries = 0
        self._schedule_redraw(0)

    def set_mode(self, mode: str) -> None:
        """Select ``"before"``, ``"after"`` or ``"split"``."""
        if mode not in PREVIEW_MODES:
            raise ValueError(f"Unknown preview mode {mode!r}; expected one of {PREVIEW_MODES}")
        if mode == self._mode:
            return
        self._mode = mode
        self._composed = None
        self._schedule_redraw(0)

    def set_split_position(self, frac: float) -> None:
        """Set the split wipe position as a fraction in ``[0, 1]`` (clamped)."""
        try:
            value = float(frac)
        except (TypeError, ValueError) as exc:
            raise ValueError("split_position must be a number between 0 and 1") from exc
        if not math.isfinite(value):
            raise ValueError("split_position must be finite")
        value = min(1.0, max(0.0, value))
        if abs(value - self._split_position) < 1e-6:
            return
        self._split_position = value
        if self._mode == "split":
            self._composed = None
            self._schedule_redraw(_SPLIT_DEBOUNCE_MS)

    # -- scheduling ---------------------------------------------------------
    def _schedule_redraw(self, delay_ms: int = 0) -> None:
        if self._destroyed:
            return
        if self._redraw_after is not None:
            try:
                tk.Misc.after_cancel(self, self._redraw_after)
            except Exception:  # pragma: no cover - Tcl race during teardown
                pass
            self._redraw_after = None
        try:
            self._redraw_after = tk.Misc.after(self, max(0, int(delay_ms)), self._run_scheduled_redraw)
        except (tk.TclError, RuntimeError):  # pragma: no cover - window closing
            self._redraw_after = None

    def _on_canvas_configure(self, event: tk.Event) -> None:  # type: ignore[name-defined]
        self._retries = 0
        self._schedule_redraw(_CONFIGURE_DEBOUNCE_MS)

    def _run_scheduled_redraw(self) -> None:
        self._redraw_after = None
        if self._destroyed:
            return
        try:
            canvas_width = int(self._canvas.winfo_width())
            canvas_height = int(self._canvas.winfo_height())
        except tk.TclError:  # pragma: no cover - destroyed
            return
        if canvas_width <= 20 or canvas_height <= 20:
            if self._retries < _MAX_SIZE_RETRIES:
                self._retries += 1
                self._schedule_redraw(60)
            return
        self._retries = 0
        try:
            self._redraw(canvas_width, canvas_height)
        except tk.TclError:  # pragma: no cover - destroyed mid-draw
            pass

    # -- drawing ------------------------------------------------------------
    def _compose(self) -> np.ndarray | None:
        if self._composed is not None:
            return self._composed
        before, after = self.before, self.after
        image: np.ndarray | None
        if self._mode == "before":
            image = before if before is not None else after
        elif self._mode == "after":
            image = after if after is not None else before
        else:  # split
            if before is None:
                image = after
            elif after is None:
                image = before
            else:
                base = before
                other = after
                if other.shape != base.shape:
                    other = _resize_array(other, base.shape[1], base.shape[0])
                width = base.shape[1]
                cut = int(round(width * self._split_position))
                if cut <= 0:
                    image = other
                elif cut >= width:
                    image = base
                else:
                    composed = np.empty_like(base)
                    composed[:, :cut] = base[:, :cut]
                    composed[:, cut:] = other[:, cut:]
                    start = max(0, min(cut - DIVIDER_WIDTH // 2, max(0, width - DIVIDER_WIDTH)))
                    stop = min(width, start + DIVIDER_WIDTH)
                    composed[:, start:stop] = np.asarray(DIVIDER_RGB, dtype=np.uint8)
                    image = composed
        if image is not None and not image.flags["C_CONTIGUOUS"]:
            image = np.ascontiguousarray(image)
        self._composed = image
        return image

    def _redraw(self, canvas_width: int, canvas_height: int) -> None:
        if not self.has_preview:
            self._photo = None
            self._canvas.itemconfigure(self._image_item, state="hidden")
            self._canvas.itemconfigure(
                self._placeholder_item,
                state="normal",
                text=self._placeholder_text,
                width=max(140, canvas_width - 60),
            )
            self._canvas.coords(self._placeholder_item, canvas_width / 2.0, canvas_height / 2.0)
            return

        composed = self._compose()
        if composed is None:  # pragma: no cover - defensive
            return
        image_height, image_width = composed.shape[0], composed.shape[1]

        available_width = max(1, canvas_width - 2 * _FIT_PADDING)
        available_height = max(1, canvas_height - 2 * _FIT_PADDING)
        scale = min(available_width / float(image_width), available_height / float(image_height))
        target_width = max(1, int(round(image_width * scale)))
        target_height = max(1, int(round(image_height * scale)))

        pil_image = Image.fromarray(composed, mode="RGB")
        if (target_width, target_height) != (image_width, image_height):
            pil_image = pil_image.resize((target_width, target_height), Image.Resampling.LANCZOS)
        self._photo = ImageTk.PhotoImage(pil_image)

        self._canvas.itemconfigure(self._image_item, image=self._photo, state="normal")
        self._canvas.coords(self._image_item, canvas_width / 2.0, canvas_height / 2.0)
        self._canvas.itemconfigure(self._placeholder_item, state="hidden")

    # -- teardown -----------------------------------------------------------
    def destroy(self) -> None:  # pragma: no cover - teardown path
        self._destroyed = True
        if self._redraw_after is not None:
            try:
                tk.Misc.after_cancel(self, self._redraw_after)
            except Exception:
                pass
            self._redraw_after = None
        self._photo = None
        super().destroy()


class Thumbnail(tk.Canvas):
    """Small zoom-to-fit image preview used in the Reference and Target cards."""

    def __init__(
        self,
        master: Any,
        *,
        placeholder: str = "",
        bg: str = BG_CANVAS,
        height: int = 160,
        font_size: int = 12,
        **kwargs: Any,
    ) -> None:
        kwargs.setdefault("highlightthickness", 0)
        kwargs.setdefault("bd", 0)
        kwargs.setdefault("takefocus", 0)
        super().__init__(master, bg=bg, height=height, **kwargs)
        self._image: np.ndarray | None = None
        self._photo: ImageTk.PhotoImage | None = None
        self._placeholder = placeholder
        self._redraw_after: str | None = None
        self._destroyed = False
        self._image_item = self.create_image(0, 0, anchor="center", state="hidden")
        self._text_item = self.create_text(
            0,
            0,
            anchor="center",
            text=placeholder,
            fill=TEXT_FAINT,
            font=font(font_size),
            justify="center",
            width=200,
        )
        self.bind("<Configure>", self._on_configure)

    def set_image(self, rgb: Any, placeholder: str | None = None) -> None:
        self._image = _coerce_rgb8(rgb, name="thumbnail image") if rgb is not None else None
        if placeholder is not None:
            self._placeholder = placeholder
        self._schedule(0)

    def set_placeholder(self, text: str) -> None:
        self._image = None
        self._photo = None
        self._placeholder = text
        self._schedule(0)

    def _on_configure(self, _event: Any = None) -> None:
        self._schedule(30)

    def _schedule(self, delay_ms: int) -> None:
        if self._destroyed:
            return
        if self._redraw_after is not None:
            try:
                self.after_cancel(self._redraw_after)
            except Exception:  # pragma: no cover
                pass
            self._redraw_after = None
        try:
            self._redraw_after = self.after(max(0, int(delay_ms)), self._redraw)
        except (tk.TclError, RuntimeError):  # pragma: no cover
            self._redraw_after = None

    def _redraw(self) -> None:
        self._redraw_after = None
        if self._destroyed:
            return
        try:
            width = int(self.winfo_width())
            height = int(self.winfo_height())
        except tk.TclError:  # pragma: no cover
            return
        if width <= 8 or height <= 8:
            return
        if self._image is None:
            self._photo = None
            self.itemconfigure(self._image_item, state="hidden")
            self.itemconfigure(
                self._text_item, state="normal", text=self._placeholder, width=max(80, width - 16)
            )
            self.coords(self._text_item, width / 2.0, height / 2.0)
            return
        image = self._image
        image_height, image_width = image.shape[0], image.shape[1]
        padding = 4
        scale = min((width - 2 * padding) / float(image_width), (height - 2 * padding) / float(image_height))
        scale = max(scale, 0.001)
        target_width = max(1, int(round(image_width * scale)))
        target_height = max(1, int(round(image_height * scale)))
        pil_image = Image.fromarray(image, mode="RGB")
        if (target_width, target_height) != (image_width, image_height):
            pil_image = pil_image.resize((target_width, target_height), Image.Resampling.LANCZOS)
        self._photo = ImageTk.PhotoImage(pil_image)
        self.itemconfigure(self._image_item, image=self._photo, state="normal")
        self.coords(self._image_item, width / 2.0, height / 2.0)
        self.itemconfigure(self._text_item, state="hidden")

    def destroy(self) -> None:  # pragma: no cover - teardown path
        self._destroyed = True
        if self._redraw_after is not None:
            try:
                self.after_cancel(self._redraw_after)
            except Exception:
                pass
            self._redraw_after = None
        self._photo = None
        super().destroy()


__all__ = ["ImageViewer", "Thumbnail", "PREVIEW_MODES", "DEFAULT_PLACEHOLDER", "DIVIDER_RGB"]
