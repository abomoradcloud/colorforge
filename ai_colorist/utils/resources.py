"""Locate bundled resources in both source checkouts and frozen (PyInstaller) builds."""

from __future__ import annotations

import sys
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parents[2]


def resource_path(*parts: str) -> Path:
    """Return the absolute path of a bundled resource.

    When running from source the project root is used.  In a PyInstaller
    one-file build the extracted bundle directory (``sys._MEIPASS``) is used.
    """
    bundle_dir = getattr(sys, "_MEIPASS", None)
    base = Path(bundle_dir) if bundle_dir else _PROJECT_ROOT
    return base.joinpath(*parts)


def brand_icon_path() -> Path:
    """Multi-resolution Windows icon used for the window and the EXE."""
    return resource_path("assets", "colorforge.ico")


def brand_logo_path() -> Path:
    """Square PNG monogram shown in the About dialog."""
    return resource_path("assets", "colorforge.png")
