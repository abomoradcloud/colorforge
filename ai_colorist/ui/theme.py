"""Visual theme for Abomorad ColorForge (palette, fonts, layout constants).

A professional colourist workstation look: neutral dark surfaces, one amber
accent for the primary action, semantic colours for status (teal = info/busy,
green = success, amber = warning, red = critical) and monospace type for
measured values.  Nothing here imports Tk or creates widgets, so the module can
be imported from anywhere (including headless tests).
"""

from __future__ import annotations

import sys

# ---------------------------------------------------------------------------
# Palette
# ---------------------------------------------------------------------------
BG_WINDOW = "#101114"
BG_PANEL = "#181a1f"
BG_RAISED = "#21242b"
BG_RAISED_HOVER = "#2a2e37"
BG_INPUT = "#121418"
BG_SUBCARD = "#1c1f25"
BG_SUBCARD_BORDER = "#272b33"
BG_CANVAS = "#0a0b0d"
BG_STATUS = "#14161a"

BORDER = "#2c3038"
BORDER_STRONG = "#3a3f4a"

TEXT = "#e9ecf1"
TEXT_MUTED = "#98a0ad"
TEXT_FAINT = "#6f7785"
TEXT_DISABLED = "#5c6472"

ACCENT = "#f0a23b"  # primary action (amber)
ACCENT_HOVER = "#f7b45a"
ACCENT_DISABLED = "#55452c"
ACCENT_TEXT = "#1a1206"  # dark ink on amber
ACCENT_DISABLED_TEXT = "#9a8a72"

TEAL = "#4db6c4"  # info / busy
TEAL_SOFT = "#8fd5df"
SUCCESS = "#5fbf85"
SUCCESS_SOFT = "#a8e0bf"
WARNING = "#e6b450"
CRITICAL = "#e06c6c"
ISSUE_INFO = "#93b4c6"  # informational issue rows: blue-grey

# Segmented controls
SEG_FG = "#232730"
SEG_SELECTED = "#3b4453"
SEG_SELECTED_HOVER = "#465062"
SEG_UNSELECTED = "#1c1f25"
SEG_UNSELECTED_HOVER = "#262a33"

# Slider (disabled look)
SLIDER_TRACK = "#2a2e37"
SLIDER_DISABLED_PROGRESS = "#3a3f4a"
SLIDER_DISABLED_BUTTON = "#555d6b"

# Section accents used in the tone-zone bar
ZONE_SHADOWS = "#5b667c"
ZONE_MIDS = TEAL
ZONE_HIGHLIGHTS = ACCENT

# ---------------------------------------------------------------------------
# Typography
# ---------------------------------------------------------------------------
IS_WINDOWS = sys.platform.startswith("win")
UI_FAMILY = "Segoe UI" if IS_WINDOWS else "Helvetica"
MONO_FAMILY = "Consolas" if IS_WINDOWS else "Courier New"


def font(size: int = 12, weight: str = "normal", *, mono: bool = False, slant: str = "roman"):
    """Return a Tk/CustomTkinter font tuple (``(family, size[, style])``)."""
    family = MONO_FAMILY if mono else UI_FAMILY
    styles: list[str] = []
    if weight == "bold":
        styles.append("bold")
    if slant == "italic":
        styles.append("italic")
    if styles:
        return (family, int(size), " ".join(styles))
    return (family, int(size))


# ---------------------------------------------------------------------------
# Layout constants
# ---------------------------------------------------------------------------
CORNER_RADIUS = 10
SUBCARD_RADIUS = 8
INPUT_RADIUS = 8

WINDOW_SIZE = "1480x920"
MIN_WINDOW_WIDTH = 1240
MIN_WINDOW_HEIGHT = 780

HEADER_PAD_X = 18
WORKSPACE_PAD = 14
LEFT_COLUMN_WIDTH = 350
RIGHT_COLUMN_WIDTH = 398
COLUMN_GAP = 12
CARD_PAD = 14
SECTION_GAP = 12
THUMBNAIL_HEIGHT = 172

#: Wrap lengths (pixels) for wrapped labels inside the side columns.
LEFT_WRAP = 276
RIGHT_WRAP = 300
SUBCARD_WRAP = 292

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _hex_to_rgb(color: str) -> tuple[int, int, int]:
    value = color.lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*(max(0, min(255, int(round(c)))) for c in rgb))


def mix_hex(color: str, base: str = BG_PANEL, alpha: float = 0.5) -> str:
    """Blend ``color`` over ``base`` with weight ``alpha`` (0 = base, 1 = color)."""
    a = max(0.0, min(1.0, float(alpha)))
    cr, cg, cb = _hex_to_rgb(color)
    br, bg, bb = _hex_to_rgb(base)
    return _rgb_to_hex((cr * a + br * (1.0 - a), cg * a + bg * (1.0 - a), cb * a + bb * (1.0 - a)))


def tint(color: str, base: str = BG_PANEL, alpha: float = 0.16) -> str:
    """Subtle tinted background for badges and pills."""
    return mix_hex(color, base, alpha)


def init_theme() -> None:
    """Force the dark appearance mode (call once at startup)."""
    import customtkinter as ctk

    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("dark-blue")


__all__ = [name for name in dir() if not name.startswith("_")]
