# Changelog

All notable changes to Abomorad ColorForge are documented in this file.

## [1.0.0] - 2026-12-21

First production release.

### Branding & credits
- Renamed the product to **Abomorad ColorForge**, crafted by **Ahmed Wael (Abomorad)** — **AhmedMediaWorkx** (https://ahmedmediaworkx.me).
- New procedurally generated 3D-LUT-cube brand icon embedded in the window and Windows EXE (`tools/make_brand_assets.py`).
- In-app **About** dialog with the author profile (sourced from ahmedmediaworkx.me), stats, services, tools, clickable links and third-party credits.
- Clickable author credit in the status bar; branded default LUT title `ColorForge Look`.
- New per-user log location `%LOCALAPPDATA%\ColorForge\logs\colorforge.log`.

### Packaging & delivery
- Standalone, windowed, single-file Windows executable built with PyInstaller (`build_exe.bat` / `tools/build_windows_exe.py`), bundling Python, Tk, NumPy, Pillow, CustomTkinter, imageio-ffmpeg and the ffmpeg binary.
- Windows EXE version resource (CompanyName, ProductName, FileDescription, Copyright, …).
- `--self-test --report PATH` gives the windowed EXE and CI a machine-checkable report; self-test now also runs ffmpeg and a 17³ LUT write/re-read/apply round-trip and checks the brand assets.
- GitHub Actions CI (`ci.yml`: tests on Python 3.11 & 3.13, compile check, EXE build + EXE self-test, artifact upload) and Release workflow (`release.yml`: tag `v*.*.*` → tests → EXE build → EXE self-test → SHA-256 → GitHub Release with the EXE attached).
- Published at <https://github.com/abomoradcloud/colorforge> — tag `v1.0.0`; CI run 50879949737 green, Release run 50879978242 green; release EXE 70,560,322 bytes, SHA-256 `1502e35b99379a89af0f978ed173f8236536065c1a4d68172927f6b487606c28` + `SHA256SUMS.txt`.
- MIT `LICENSE`, `.gitignore`, `requirements-build.txt`, `CHANGELOG.md`.

### Application
- All v0.1 colour science, LUT, media and UI functionality, including before/after/split preview and background workers.
- Global colour only by design: no masks, windows, qualifiers, grain, glow, halation or automatic Resolve node changes.

## [0.1.0] - 2026-12-21

- Initial local-first MVP: robust CIELAB statistical look transfer, before/after/split preview, 17³/33³/65³ `.cube` export with validation, image/video-frame import, compatibility warnings, Tk/CustomTkinter UI, 584 automated tests.
