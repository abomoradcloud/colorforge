"""Abomorad ColorForge - application entry point.

Usage
-----
    python app.py                         Launch the desktop application.
    python app.py --version               Print the application title/version.
    python app.py --self-test             Check Python, dependencies, Tk, ffmpeg and
                                          the LUT pipeline without opening the GUI
                                          (exit code 0 = healthy).
    python app.py --self-test --report F  Also write the self-test report to file F
                                          (used by CI and the frozen EXE, which has
                                          no console to print to).

Crafted by Ahmed Wael (Abomorad) - AhmedMediaWorkx - https://ahmedmediaworkx.me
"""

from __future__ import annotations

import argparse
import platform
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path
from typing import Sequence

from ai_colorist import __version__
from ai_colorist.utils.config import (
    APP_CREDIT,
    APP_NAME,
    APP_TITLE,
    APP_USER_MODEL_ID,
    APP_WEBSITE,
)
from ai_colorist.utils.logging import configure_logging, get_logger

_MIN_PYTHON = (3, 11)


def _write(text: str) -> None:
    """Write to stdout when one exists (pythonw/frozen windowed launches have none)."""
    if sys.stdout is not None:
        try:
            print(text)
            sys.stdout.flush()
        except Exception:  # pragma: no cover - broken console streams
            pass


def _set_windows_app_user_model_id() -> None:
    """Give the process its own taskbar identity (icon/grouping) on Windows."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except Exception:  # pragma: no cover - non-Windows or restricted shell
        pass


def _pipeline_self_check() -> str:
    """Headless end-to-end check: build, write, re-read and apply a 17^3 LUT."""
    import numpy as np

    from ai_colorist.lut.cube_writer import write_cube
    from ai_colorist.lut.lut_generator import generate_lut
    from ai_colorist.lut.lut_validator import apply_lut, read_cube_file

    def transform(rgb: np.ndarray) -> np.ndarray:
        r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
        return np.clip(
            np.stack(
                (
                    0.90 * r + 0.08 * g + 0.02,
                    0.85 * g + 0.10 * b + 0.03,
                    0.92 * b + 0.05 * r,
                ),
                axis=-1,
            ),
            0.0,
            1.0,
        )

    lut = generate_lut(transform, 17, title="ColorForge self-test")
    yy, xx = np.mgrid[0:24, 0:32]
    rgb = np.stack((xx / 31.0, yy / 23.0, 1.0 - xx / 31.0), axis=-1).astype(np.float64)
    expected = transform(rgb)

    with tempfile.TemporaryDirectory(prefix="colorforge_selftest_") as tmp:
        path = Path(tmp) / "self_test.cube"
        write_cube(lut, path)
        reloaded = read_cube_file(path)
        actual = np.clip(apply_lut(reloaded, rgb), 0.0, 1.0)

    max_error = float(np.max(np.abs(actual - expected)))
    if reloaded.size != 17 or reloaded.title != "ColorForge self-test":
        raise RuntimeError(
            f"LUT round-trip mismatch (size={reloaded.size}, title={reloaded.title!r})"
        )
    if max_error > 0.02:
        raise RuntimeError(f"LUT interpolation error too large: {max_error:.4f}")
    return f"17^3 LUT write/re-read/apply OK (max error {max_error:.4f}, 768 samples)"


def run_self_test(report_path: Path | None = None) -> int:
    """Check the runtime environment and return a process exit code.

    When ``report_path`` is given the complete report is also written there;
    this is how the windowed Windows EXE reports its self-test result in CI.
    """
    lines: list[str] = []
    failures = 0

    def emit(text: str) -> None:
        lines.append(text)
        _write(text)

    def report(label: str, ok: bool, detail: str) -> None:
        nonlocal failures
        status = "OK  " if ok else "FAIL"
        if not ok:
            failures += 1
        emit(f"[{status}] {label}: {detail}")

    emit(f"{APP_TITLE} self-test")
    emit(f"       {APP_CREDIT} | {APP_WEBSITE}")
    report(
        "Python",
        sys.version_info >= _MIN_PYTHON,
        f"{platform.python_version()} ({sys.executable})",
    )
    emit(f"       OS: {platform.platform()}")
    emit(f"       Frozen build: {bool(getattr(sys, 'frozen', False))}")

    try:
        import numpy

        report("numpy", True, numpy.__version__)
    except Exception as exc:  # pragma: no cover - environment dependent
        report("numpy", False, repr(exc))

    try:
        import PIL
        from PIL import ImageCms  # noqa: F401

        report("Pillow", True, f"{PIL.__version__} (LittleCMS available)")
    except Exception as exc:  # pragma: no cover - environment dependent
        report("Pillow", False, repr(exc))

    try:
        import customtkinter

        report("customtkinter", True, getattr(customtkinter, "__version__", "installed"))
    except Exception as exc:  # pragma: no cover - environment dependent
        report("customtkinter", False, repr(exc))

    try:
        import imageio_ffmpeg

        ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        done = subprocess.run(
            [ffmpeg_exe, "-version"],
            capture_output=True,
            text=True,
            timeout=30,
            stdin=subprocess.DEVNULL,
            creationflags=creationflags,
            check=False,
        )
        first_line = (done.stdout.splitlines() or ["unknown version"])[0].strip()
        report(
            "imageio-ffmpeg",
            done.returncode == 0,
            f"{getattr(imageio_ffmpeg, '__version__', 'installed')} ({first_line}; {ffmpeg_exe})",
        )
    except Exception as exc:  # pragma: no cover - environment dependent
        report("imageio-ffmpeg", False, repr(exc))

    try:
        from ai_colorist.utils.resources import brand_icon_path, brand_logo_path

        icon, logo = brand_icon_path(), brand_logo_path()
        ok = icon.is_file() and logo.is_file()
        report(
            "Brand assets",
            ok,
            f"{icon.name} ({icon.stat().st_size if icon.is_file() else 0} B), "
            f"{logo.name} ({logo.stat().st_size if logo.is_file() else 0} B)",
        )
    except Exception as exc:  # pragma: no cover - bundle problem
        report("Brand assets", False, repr(exc))

    try:
        import tkinter

        root = tkinter.Tk()
        root.withdraw()
        tk_version = str(root.tk.call("info", "patchlevel"))
        root.destroy()
        report("Tk display", True, f"Tk {tk_version}")
    except Exception as exc:  # pragma: no cover - display dependent
        report("Tk display", False, repr(exc))

    try:
        report("Look pipeline", True, _pipeline_self_check())
    except Exception as exc:  # pragma: no cover - bundle problem
        report("Look pipeline", False, repr(exc))

    if failures == 0:
        emit(f"Self-test passed: {APP_NAME} is ready to launch.")
    else:
        emit(f"Self-test FAILED with {failures} problem(s).")

    if report_path is not None:
        target = Path(report_path)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        except OSError as exc:
            _write(f"[FAIL] Report: could not write {target}: {exc}")
            return 1
    return 0 if failures == 0 else 1


def _show_fatal_error(message: str) -> None:
    """Best-effort native error dialog for failures before/without the main window."""
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        messagebox.showerror(f"{APP_NAME} - Startup error", message)
        root.destroy()
    except Exception:  # pragma: no cover - display may be unavailable
        pass


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog=APP_NAME,
        description=(
            "Local-first reference look transfer and 3D LUT (.cube) generator. "
            "Crafted by Ahmed Wael (Abomorad) - AhmedMediaWorkx."
        ),
    )
    parser.add_argument("--version", action="store_true", help="print the application version and exit")
    parser.add_argument(
        "--self-test",
        action="store_true",
        help="verify Python, dependencies, Tk, ffmpeg and the LUT pipeline, then exit",
    )
    parser.add_argument(
        "--report",
        metavar="PATH",
        default=None,
        help="with --self-test, also write the report to PATH (useful for windowed EXE builds)",
    )
    args = parser.parse_args(list(argv) if argv is not None else None)

    if args.version:
        _write(f"{APP_TITLE} ({__version__})")
        _write(f"{APP_CREDIT} | {APP_WEBSITE}")
        return 0
    if args.self_test:
        return run_self_test(Path(args.report) if args.report else None)
    if args.report:
        parser.error("--report can only be used together with --self-test")

    _set_windows_app_user_model_id()
    log_path = configure_logging()
    logger = get_logger(__name__)
    logger.info(
        "Starting %s | Python %s | %s | frozen=%s | logs: %s",
        APP_TITLE,
        platform.python_version(),
        platform.platform(),
        bool(getattr(sys, "frozen", False)),
        log_path,
    )

    window = None
    try:
        from ai_colorist.ui.main_window import MainWindow

        window = MainWindow()
        window.mainloop()
        logger.info("Application closed normally")
        return 0
    except Exception as exc:  # pragma: no cover - GUI startup failure path
        logger.error("Fatal error: %s\n%s", exc, traceback.format_exc())
        _show_fatal_error(
            f"{APP_NAME} could not start or crashed unexpectedly.\n\n"
            f"{type(exc).__name__}: {exc}\n\n"
            f"Details were written to:\n{log_path}"
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
