"""Abomorad ColorForge - application-wide constants and path helpers.

No third-party imports here so this module can be imported from anywhere
(including early startup code and the Windows launcher self-checks).
"""

from __future__ import annotations

import os
from pathlib import Path

from ai_colorist import __version__ as APP_VERSION

# --- Product identity & credits ---------------------------------------------
APP_NAME = "Abomorad ColorForge"
APP_SHORT_NAME = "ColorForge"
APP_TITLE = f"{APP_NAME} v{APP_VERSION}"
APP_AUTHOR = "Ahmed Wael (Abomorad)"
APP_COMPANY = "AhmedMediaWorkx"
APP_AUTHOR_ROLE = "Video Editor & Media Producer"
APP_WEBSITE = "https://ahmedmediaworkx.me"
APP_WEBSITE_DISPLAY = "ahmedmediaworkx.me"
APP_EMAIL = "ahmedmediaworkx.freelance@gmail.com"
APP_CREDIT = f"{APP_AUTHOR} \u00b7 {APP_COMPANY}"
APP_CREDIT_LINE = f"Crafted by {APP_AUTHOR} \u00b7 {APP_WEBSITE_DISPLAY}"
APP_DESCRIPTION = (
    "Reference-look transfer and editable 3D LUT (.cube) generator for "
    "DaVinci Resolve 21 Free."
)
APP_USER_MODEL_ID = "AhmedMediaWorkx.AbmoradColorForge"
EXE_NAME = "ColorForge"
LOGO_APP_DIR = "ColorForge"
LOG_FILE_NAME = "colorforge.log"

# --- Grading defaults -------------------------------------------------------
LUT_SIZES: tuple[int, ...] = (17, 33, 65)
DEFAULT_LUT_SIZE = 33
DEFAULT_INTENSITY = 1.0
DEFAULT_LUT_TITLE = "ColorForge Look"

# --- Working resolution / performance budgets -------------------------------
PREVIEW_MAX_DIM = 1280
ANALYSIS_MAX_DIM = 1024
VALIDATION_MAX_SAMPLES = 120_000
MAX_IMAGE_PIXELS = 100_000_000
MIN_RECOMMENDED_IMAGE_SIDE = 64

# --- Media formats ----------------------------------------------------------
SUPPORTED_IMAGE_EXTENSIONS: tuple[str, ...] = (
    ".png",
    ".jpg",
    ".jpeg",
    ".bmp",
    ".tif",
    ".tiff",
    ".webp",
)
SUPPORTED_VIDEO_EXTENSIONS: tuple[str, ...] = (
    ".mp4",
    ".mov",
    ".mkv",
    ".avi",
    ".webm",
    ".m4v",
    ".mpg",
    ".mpeg",
    ".wmv",
)

# --- Messaging --------------------------------------------------------------
COLOR_SPACE_NOTE = (
    "Working space: Rec.709 / sRGB display-referred (8-bit). "
    "Normalize Log or HDR footage to Rec.709 before applying the LUT."
)
LUT_SCOPE_NOTE = (
    "Output: one global 3D LUT (.cube). No masks, windows, keys, grain, glow "
    "or automatic DaVinci Resolve node changes."
)


def default_log_dir() -> Path:
    """Return the per-user directory used for local log files."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / LOGO_APP_DIR / "logs"
    return Path.home() / ".colorforge" / "logs"


def default_export_dir() -> Path:
    """Return the default directory suggested when exporting a LUT."""
    documents = Path.home() / "Documents"
    return documents if documents.is_dir() else Path.home()


def format_file_size(num_bytes: int) -> str:
    """Format a byte count for display (e.g. ``1.4 MB``)."""
    size = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} GB"  # pragma: no cover - unreachable
