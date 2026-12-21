"""Build the standalone Windows executable for Abomorad ColorForge.

Usage::

    python tools/build_windows_exe.py

Outputs
-------
``dist/ColorForge.exe``
    Windowed, single-file executable (bundles Python, Tk, NumPy, Pillow,
    CustomTkinter, imageio-ffmpeg + the ffmpeg binary and the brand assets).
``dist/ColorForge-v<version>-windows-x64.exe``
    The same executable under its release asset name.
``dist/SHA256SUMS.txt``
    SHA-256 of the release-named executable.

Requires ``pip install -r requirements-build.txt`` (adds PyInstaller).  The
generated ``.spec``, work files and version resource live under ``build/``.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai_colorist import __version__ as PACKAGE_VERSION  # noqa: E402
from ai_colorist.utils.config import (  # noqa: E402
    APP_AUTHOR,
    APP_COMPANY,
    APP_NAME,
    APP_WEBSITE,
    EXE_NAME,
)

DIST_DIR = ROOT / "dist"
BUILD_DIR = ROOT / "build"
ASSETS_DIR = ROOT / "assets"
ICON_FILE = ASSETS_DIR / "colorforge.ico"
LOGO_FILE = ASSETS_DIR / "colorforge.png"
ENTRY_SCRIPT = ROOT / "app.py"


def windows_version_tuple(version: str) -> tuple[int, int, int, int]:
    """Turn ``"1.2.3"`` (or ``"1.2.3.4"``) into the 4-int Windows version tuple."""
    parts = str(version).strip().split(".")
    if not 1 <= len(parts) <= 4 or any(not p.isdigit() for p in parts):
        raise ValueError(f"Unsupported version string: {version!r}")
    numbers = [int(p) for p in parts]
    while len(numbers) < 4:
        numbers.append(0)
    return tuple(numbers[:4])  # type: ignore[return-value]


def version_info_text(version: str) -> str:
    """Return the PyInstaller ``VSVersionInfo`` source for this build."""
    filevers = windows_version_tuple(version)
    dotted = ".".join(str(n) for n in filevers[:3])
    copyright_text = f"Copyright (c) 2026 {APP_AUTHOR} - {APP_COMPANY}"
    description = f"{APP_NAME} - Reference Look Transfer & 3D LUT Generator"
    strings = [
        ("CompanyName", APP_COMPANY),
        ("FileDescription", description),
        ("FileVersion", dotted),
        ("InternalName", EXE_NAME),
        ("LegalCopyright", copyright_text),
        ("OriginalFilename", f"{EXE_NAME}.exe"),
        ("ProductName", APP_NAME),
        ("ProductVersion", dotted),
        ("Comments", f"{APP_WEBSITE} | {APP_AUTHOR}"),
    ]
    string_block = ",\n".join(f"            StringStruct({k!r}, {v!r})" for k, v in strings)
    return (
        "# UTF-8\n"
        "VSVersionInfo(\n"
        f"    ffi=FixedFileInfo(filevers={filevers!r}, prodvers={filevers!r}, mask=0x3F, "
        "flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),\n"
        "    kids=[\n"
        "        StringFileInfo([\n"
        "            StringTable(\n"
        "                '040904B0',\n"
        "                [\n"
        f"{string_block},\n"
        "                ],\n"
        "            )\n"
        "        ]),\n"
        "        VarFileInfo([VarStruct('Translation', [1033, 1200])]),\n"
        "    ],\n"
        ")\n"
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ensure_assets() -> None:
    """Regenerate the brand assets so the EXE always embeds the current mark."""
    script = ROOT / "tools" / "make_brand_assets.py"
    done = subprocess.run([sys.executable, str(script)], cwd=str(ROOT), check=False)
    if done.returncode != 0:
        raise RuntimeError("Brand asset generation failed")
    for asset in (ICON_FILE, LOGO_FILE):
        if not asset.is_file():
            raise RuntimeError(f"Missing brand asset: {asset}")


def _check_pyinstaller() -> None:
    try:
        import PyInstaller  # noqa: F401
    except Exception as exc:  # pragma: no cover - depends on local env
        raise SystemExit(
            "PyInstaller is not installed. Run:\n"
            f"  {sys.executable} -m pip install -r requirements-build.txt\n"
            f"(import error: {exc})"
        )


def build(version: str | None = None) -> Path:
    """Run PyInstaller and return the path of the release-named executable."""
    _check_pyinstaller()
    version = version or PACKAGE_VERSION
    windows_version_tuple(version)  # validate early
    _ensure_assets()

    BUILD_DIR.mkdir(parents=True, exist_ok=True)
    DIST_DIR.mkdir(parents=True, exist_ok=True)
    version_file = BUILD_DIR / "windows_version_info.txt"
    version_file.write_text(version_info_text(version), encoding="utf-8")

    existing = DIST_DIR / f"{EXE_NAME}.exe"
    if existing.exists():
        existing.unlink()

    data_separator = ";" if os.name == "nt" else os.pathsep
    args = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        EXE_NAME,
        "--icon",
        str(ICON_FILE),
        "--version-file",
        str(version_file),
        "--add-data",
        f"{ASSETS_DIR}{data_separator}assets",
        "--collect-all",
        "customtkinter",
        "--collect-all",
        "imageio_ffmpeg",
        "--hidden-import",
        "PIL._tkinter_finder",
        "--distpath",
        str(DIST_DIR),
        "--workpath",
        str(BUILD_DIR / "pyinstaller"),
        "--specpath",
        str(BUILD_DIR),
        str(ENTRY_SCRIPT),
    ]
    print("Running PyInstaller ...")
    done = subprocess.run(args, cwd=str(ROOT), check=False)
    if done.returncode != 0:
        raise SystemExit(f"PyInstaller failed with exit code {done.returncode}")

    exe_path = DIST_DIR / f"{EXE_NAME}.exe"
    if not exe_path.is_file():
        raise SystemExit(f"Build finished but {exe_path} was not produced")

    release_name = f"{EXE_NAME}-v{version}-windows-x64.exe"
    release_path = DIST_DIR / release_name
    shutil.copy2(exe_path, release_path)

    digest = _sha256(release_path)
    checksums = DIST_DIR / "SHA256SUMS.txt"
    checksums.write_text(f"{digest}  {release_name}\n", encoding="utf-8")

    print("")
    print(f"Built:    {exe_path} ({exe_path.stat().st_size:,} bytes)")
    print(f"Release:  {release_path} ({release_path.stat().st_size:,} bytes)")
    print(f"SHA-256:  {digest}")
    print(f"Checksums {checksums}")
    return release_path


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    version = None
    if len(argv) == 2 and argv[0] == "--version":
        version = argv[1]
    elif argv:
        print("usage: python tools/build_windows_exe.py [--version X.Y.Z]")
        return 2
    try:
        build(version)
    except SystemExit as exc:
        print(str(exc), file=sys.stderr)
        return exc.code if isinstance(exc.code, int) else 1
    except Exception as exc:  # pragma: no cover - build environment failure
        print(f"Build failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
