# Abomorad ColorForge v1.0.0

**Local-first reference-look transfer and editable 3D LUT (`.cube`) generator for DaVinci Resolve 21 Free.**

Crafted by **Ahmed Wael (Abomorad)** · **AhmedMediaWorkx** · [ahmedmediaworkx.me](https://ahmedmediaworkx.me)

Abomorad ColorForge analyses a reference image ("the look you want") and a target image or video frame, measures both in CIELAB, and builds a robust, bounded **global** colour transformation that moves the target's colour statistics toward the reference. You can preview the result before/after, adjust the look intensity, and export a standard 3D LUT (17³, 33³ or 65³) that you import manually into DaVinci Resolve 21 Free.

Everything runs offline on your machine. No cloud services, no API keys, no telemetry, no uploads, no machine-learning model — the colour transfer is deterministic colour science.

---

## About the author

**Ahmed Wael (Abomorad)** is a video editor and the founder of **AhmedMediaWorkx**, a visual production studio. Over **8+ years** of hands-on work with brands and content creators in Egypt and the Gulf, he has specialised in turning raw footage into commercials, YouTube videos and reels that capture viewers from the first second. His work balances editing rhythm, cinematic colour grading, clean sound engineering and motion graphics.

| | |
| --- | --- |
| Role | Video Editor & Media Producer · Founder, AhmedMediaWorkx |
| Based | Egypt · available for projects across Egypt, the Gulf and worldwide |
| Experience | 8+ years · 240+ projects delivered · 92 % client retention |
| Services | Video Editing · Reels & Shorts · Motion Graphics · Color Grading |
| Tools | DaVinci Resolve · Adobe Premiere Pro · After Effects · Adobe Audition |
| Website | [ahmedmediaworkx.me](https://ahmedmediaworkx.me) |
| Email | [ahmedmediaworkx.freelance@gmail.com](mailto:ahmedmediaworkx.freelance@gmail.com) |
| WhatsApp | [+20 112 876 3737](https://wa.me/201128763737) |
| Social | [YouTube](https://www.youtube.com/@ahmedmediaworkx) · [Instagram](https://www.instagram.com/ahmed.visualgrowth) · [TikTok](https://www.tiktok.com/@ahmedmediaworkx) · [LinkedIn](https://www.linkedin.com/in/ahmedmediaworkx/) |

The same profile, links and third-party credits are available inside the application from the **About** button in the header. Profile facts are summarised from the public portfolio at ahmedmediaworkx.me (reviewed December 2026); the app itself makes no network requests.

**Why "ColorForge"?** A forge shapes raw material into a finished instrument. ColorForge shapes the colour signature of a reference into a reusable, validated LUT — and it is built by a colourist/editor, for colourists and editors.

---

## What is — and is not — in v1.0

| Implemented | Not implemented (by design in v1.0) |
| --- | --- |
| Reference + target image import (PNG, JPEG, BMP, TIFF, WebP) | Local adjustments: masks, power windows, qualifiers, keys |
| Video import with frame extraction at a timestamp (bundled ffmpeg) | Spatial effects: film grain, glow, halation, blur, sharpen |
| RGB / Lab / luminance / chroma / tone-zone / dominant-colour / clipping / histogram analysis | Automatic DaVinci Resolve integration or node-graph editing (not available in Resolve Free) |
| Compatibility warnings (exposure, contrast, saturation, clipping, monochrome, flat/Log-like, distribution mismatch) | ICC colour-managed conversion, HDR/Log decoding |
| Robust Lab statistical colour transfer with safety clamps | Temporal or motion-aware grading |
| Intensity slider (0–100 %), LUT size 17 / 33 / 65 | Colour appearance models / 3D LUT smoothing |
| Before / After / Split preview with zoom-to-fit | |
| Measurable LUT-vs-preview validation | |
| Exported `.cube` re-read and verified from disk | |
| Standalone Windows EXE, in-app credits, CI/CD build pipeline | |

**Colour space:** all inputs are interpreted as **Rec.709 / sRGB display-referred 8-bit RGB** and the LUT expects the same at its input. **Log or HDR footage must be normalised to Rec.709 before the LUT is applied** (for example with a Colour Space Transform or camera LUT in Resolve). The app warns about non-sRGB ICC profiles and flat/Log-like images, but it does not convert them.

**Scope of the LUT:** it is one global 3D colour transformation. It cannot reproduce local masks, tracked windows, film grain, glow, halation or other spatial effects, and it never creates or modifies Resolve nodes automatically.

---

## Requirements

**Standalone Windows EXE (recommended):**

- Windows 10 / 11, 64-bit.
- No Python installation, no admin rights, no installer. The EXE bundles Python, Tk, NumPy, Pillow, CustomTkinter, imageio-ffmpeg and the ffmpeg binary.
- First launch takes a few seconds while the single-file bundle unpacks to a temporary folder.

**From source:**

- Windows 10 / 11 (64-bit). The code is plain Python and also runs on other desktop OSes with Tk, but only Windows launchers are shipped.
- Python **3.11 or newer** (verified with Python 3.15.2) on `PATH` or via the `py` launcher.
- Internet access **only once**, during `setup_windows.bat`, to download Python packages into a local `.venv`.
- No GPU required.

---

## Quick start

### Option A — run the standalone EXE

```bat
ColorForge-v1.0.0-windows-x64.exe
```

Double-click it, or run it from a terminal. The window title is `Abomorad ColorForge v1.0.0`.

Because the EXE is built with the Windows GUI subsystem it has no console, so diagnostics are written to a report file:

```bat
ColorForge-v1.0.0-windows-x64.exe --self-test --report "%TEMP%\colorforge-selftest.txt"
type "%TEMP%\colorforge-selftest.txt"
```

Exit code `0` and `Self-test passed` mean Python, Tk, NumPy, Pillow, CustomTkinter, ffmpeg, the brand assets and a 17³ LUT write/re-read/apply round-trip all work. The report also records `Frozen build: True`.

### Option B — run from source

```bat
setup_windows.bat
run_windows.bat
```

- `setup_windows.bat` finds Python 3.11+, creates a local virtual environment in `.venv`, installs the dependencies from `requirements.txt`, and runs a self-test. Add `--dev` (`setup_windows.bat --dev`) to also install `pytest` for the test suite.
- `run_windows.bat` checks the environment and launches the app without a console window.
- `run_windows.bat --check` runs the environment self-test in the current console.
- `python app.py --self-test` prints the same environment diagnostics; `python app.py --version` prints the version and credit line.

Manual alternative (any OS):

```bat
py -3 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python app.py
```

---

## Workflow in the application

1. **Import Reference Image** (left column) — the look you want to borrow.
2. **Import Target Image** or **Import Video…** (left column). Importing a video probes it, shows duration/fps/resolution/codec, and extracts the frame at the timestamp in the entry (initially `00:00:00.000`). Edit the timestamp (`12.5`, `MM:SS`, `HH:MM:SS.mmm`) and click **Extract Frame** to pick a different frame.
3. Click **Analyze Reference** / **Analyze Target** (or go straight to Analyze & Generate). The analysis panel shows Lab statistics, tone-zone split, dominant colours, clipping, a compatibility status badge (`ok` / `caution` / `poor`) and the list of warnings/metrics. The histogram comparison, exposure delta, contrast/saturation ratios and distribution distances are part of that report.
4. Choose **Intensity** (0–100 %) and **LUT size** (17 / 33 / 65), then click **Analyze & Generate**. Analysis runs for any missing side, the preview is rendered and a LUT is generated and validated against the preview.
5. Review the large preview in **Before**, **After** or **Split** mode (left = original target, right = graded result; the split slider moves the divider). Dragging the intensity slider and releasing it regenerates the preview and LUT from cached analyses.
6. Read the validation line (`LUT vs preview: MAE … P95 … max … levels`). MAE ≤ 1.0 and P95 ≤ 2.0 8-bit levels count as within tolerance.
7. Click **Export .cube…** in the Export panel, choose a destination, and confirm the success message shows the full path, size, entries and "verified". Export is atomic; a failed write never leaves a partial file. The default LUT title is `ColorForge Look <intensity>% <size>`.
8. Import the LUT into DaVinci Resolve manually (below).

**Reset Controls** restores intensity 100 %, LUT size 33, preview mode After and split 50 %, and regenerates if a result exists. Loading a new reference or target/Frame invalidates stale analysis, preview and LUT until you generate again.

### About dialog

Click **About** in the header (or the credit line in the status bar to open the website) to see:

- product name, version and website;
- the author profile, experience, services and tools;
- clickable **Website / Email / WhatsApp / YouTube / Instagram / TikTok / LinkedIn** buttons;
- the product scope statement and third-party licence credits.

The dialog is non-modal; closing it never interrupts a render or export.

### Applying the exported LUT in DaVinci Resolve 21 Free

1. Put the clip in a Rec.709 timeline. If the source is Log/HDR, normalise it to Rec.709 first (CST or camera LUT) so the LUT receives display-referred Rec.709/sRGB.
2. Open the **Color** page → **LUTs** panel → right-click → **Import LUT…** → select the exported `.cube` file (or copy it into Resolve's LUT folder and refresh).
3. Apply it manually on a dedicated node (for example after primary balance). Reduce the node's Key Output Gain or opacity to taste.
4. The LUT is a global look; masks, windows, grain or glow remain manual Resolve work.

---

## Demo assets

The `samples/` folder contains synthetic, offline-generated demo media:

| File | Description |
| --- | --- |
| `samples/demo_reference.png` | Warm "golden hour" teal-and-orange seascape (the look) |
| `samples/demo_target.png` | Neutral, muted daylight scene (the target) |
| `samples/demo_clip.mp4` | 3-second 480×270 animated version of the target scene (12 fps) for testing frame extraction |

Regenerate them at any time with `python tools/make_demo_assets.py`.

A typical demo run: import `demo_reference.png` as reference, import `demo_clip.mp4` as video, extract a frame around `00:00:01.500`, click **Analyze & Generate**, compare Before/After, export a 33³ LUT. Because the synthetic target is intentionally flat and neutral, the compatibility panel reports warnings (dark reference, low saturation, flat/Log-like target, distribution gap) — this demonstrates the safety messaging, and the transfer stays clamped.

---

## Building the Windows EXE

The standalone executable is built with **PyInstaller 6** (windowed, one-file) and carries a Windows version resource plus the brand icon.

```bat
setup_windows.bat --dev
build_exe.bat
```

or, without the batch wrapper:

```bat
.venv\Scripts\python -m pip install -r requirements-build.txt
.venv\Scripts\python tools\build_windows_exe.py
```

Outputs:

| File | Description |
| --- | --- |
| `dist/ColorForge.exe` | Windowed one-file executable |
| `dist/ColorForge-v1.0.0-windows-x64.exe` | Same binary under its release-asset name |
| `dist/SHA256SUMS.txt` | SHA-256 of the release-named EXE |

The build script regenerates `assets/colorforge.ico` and `assets/colorforge.png` first (via `tools/make_brand_assets.py`), writes `build/windows_version_info.txt`, bundles the `assets/` folder, and embeds:

- `CompanyName = AhmedMediaWorkx`
- `ProductName = Abomorad ColorForge`
- `FileDescription = Abomorad ColorForge - Reference Look Transfer & 3D LUT Generator`
- `LegalCopyright = Copyright (c) 2026 Ahmed Wael (Abomorad) - AhmedMediaWorkx`
- `Comments = https://ahmedmediaworkx.me | Ahmed Wael (Abomorad)`

Build artefacts (`build/`, `dist/`, `*.spec`) are git-ignored and can be deleted at any time. The EXE is unsigned; Windows SmartScreen may show a first-run warning until the binary earns reputation or is code-signed.

### Verified v1.0.0 local build (2026-12-21)

| Check | Result |
| --- | --- |
| Build command | `build_exe.bat --nopause` (exit code 0 in 68.6 s; PyInstaller 6.22.3, Python 3.15.2, Windows 11) |
| Release EXE size | **71,271,504 bytes** (`ColorForge-v1.0.0-windows-x64.exe`) |
| SHA-256 | `1dfe8001215df52605549a44ae0b69ab31d6d17543109e2e8f3842c2bc737e08` |
| `--self-test --report` | Exit code 0, `Frozen build: True`, all 9 checks OK, LUT round-trip max error 0.0000 (7.3 s on a warm run; the first cold run took 38.4 s including bundle unpack and antivirus scan) |
| Real GUI launch | Window `Abomorad ColorForge v1.0.0` appeared in 6.1 s, responding; `CloseMainWindow` closed it gracefully (window process and bootloader both exited) and the log recorded `Application closed normally` |
| Version resource | CompanyName, ProductName, FileVersion 1.0.0, LegalCopyright, OriginalFilename and Comments all correct |

`ColorForge.exe` and `ColorForge-v1.0.0-windows-x64.exe` are byte-identical, as shown by the matching hashes. PyInstaller builds are not byte-reproducible across rebuilds on this host (a prior build produced a different hash), so always distribute the hash from the `SHA256SUMS.txt` generated next to the binary.

---

## CI/CD (GitHub Actions)

Two workflows are included in `.github/workflows/` and **have been executed successfully on GitHub for v1.0.0** (repository [`abomoradcloud/colorforge`](https://github.com/abomoradcloud/colorforge)):

- **CI run [`50879949737`](https://github.com/abomoradcloud/colorforge/actions/runs/50879949737)** (push to `main`, commit `64704bb`): Tests on Python 3.11, Tests on Python 3.13, Build Windows EXE (including frozen EXE self-test and artifact upload) — all green.
- **Release run [`50879978242`](https://github.com/abomoradcloud/colorforge/actions/runs/50879978242)** (tag `v1.0.0`): version/tag check, tests, EXE build, frozen EXE self-test and GitHub Release publish — all green.
- **Published release:** [Abomorad ColorForge v1.0.0](https://github.com/abomoradcloud/colorforge/releases/tag/v1.0.0) with `ColorForge-v1.0.0-windows-x64.exe` (70,560,322 bytes, SHA-256 `1502e35b99379a89af0f978ed173f8236536065c1a4d68172927f6b487606c28`) and `SHA256SUMS.txt`.

The GitHub release binary is built on the runner with Python 3.13 and is not byte-identical to the local Python 3.15.2 build in the table above; `SHA256SUMS.txt` attached to each release is authoritative for that binary. The first delivery had git skipped at the author's request; the repository, tag and release were pushed afterwards.

### `ci.yml` — continuous integration

Triggers: pushes and pull requests to `main`, plus manual `workflow_dispatch`.

1. **Tests** on `windows-latest` with Python **3.11** and **3.13** (matrix, fail-fast off):
   installs `requirements-dev.txt`, byte-compiles `app.py`, `ai_colorist`, `tools` and `tests`, runs `python app.py --self-test`, then the full `pytest` suite.
2. **Build Windows EXE** (after tests pass):
   installs `requirements-build.txt`, builds `dist/ColorForge-v1.0.0-windows-x64.exe`, runs the EXE with `--self-test --report`, verifies `Frozen build: True` and `Self-test passed` in the report, prints the SHA-256, and uploads the EXE + `SHA256SUMS.txt` as a workflow artifact (14-day retention).

### `release.yml` — continuous delivery

Trigger: pushing a tag matching `v*.*.*` (for example `v1.0.0`).

1. Verifies the tag matches `ai_colorist.__version__` and fails loudly if they differ.
2. Installs dependencies and runs the byte-compile check and the full test suite.
3. Builds the EXE and runs the frozen EXE self-test, requiring `Frozen build: True` and `Self-test passed`.
4. Publishes a **GitHub Release** named `Abomorad ColorForge v1.0.0` with generated release notes, attaching:
   - `ColorForge-v1.0.0-windows-x64.exe`
   - `SHA256SUMS.txt`

   Re-running the workflow updates the existing release assets with `--clobber`.

### Enabling CI/CD later

```bat
git init -b main
git add .
git commit -m "Abomorad ColorForge v1.0.0"
git remote add origin https://github.com/<account>/<repository>.git
git push -u origin main
git tag v1.0.0
git push origin v1.0.0
```

The tag push starts `release.yml`; the release appears at `https://github.com/<account>/<repository>/releases`. The repository needs **Actions enabled** (the default) and the workflow token needs `contents: write` for the release job, which `release.yml` already declares. No secrets are required. Keep `ai_colorist/__init__.py` and the tag in sync for every release, and update `CHANGELOG.md` before tagging.

See [`docs/ci_cd.md`](docs/ci_cd.md) for the full workflow contract, local equivalents and troubleshooting.

---

## Testing

```bat
setup_windows.bat --dev
.venv\Scripts\python -m pytest -q
```

or with an environment that already has `requirements-dev.txt` installed: `python -m pytest -q`.

**v1.0.0 result: 599 tests passed** (584 original colour/LUT/media/UI tests + 15 branding, credits, About-dialog, self-test and Windows-metadata tests), 0 failed, 0 skipped, 4 third-party `ResourceWarning`s from `imageio_ffmpeg` cleanup of deliberately corrupt test videos. The suite covers colour-space maths, analysis, compatibility, transfer math and clamps, LUT format/ordering/validation/application, image and video loading/extraction, the end-to-end `GradingSession` pipeline, export failure handling, the real desktop window through a complete workflow, and the branded About dialog and build metadata. See [`docs/testing_report.md`](docs/testing_report.md) for results and coverage mapping.

---

## Project structure

```text
Abomorad_ColorForge/
├── app.py                     Entry point (GUI, --version, --self-test, --report)
├── requirements.txt           Runtime dependencies
├── requirements-dev.txt       + pytest
├── requirements-build.txt     + PyInstaller
├── setup_windows.bat          Creates .venv and installs dependencies (--dev)
├── run_windows.bat            Launches the GUI (pythonw) or runs --check
├── build_exe.bat              Builds the standalone Windows EXE
├── assets/                    colorforge.ico, colorforge.png (generated brand mark)
├── ai_colorist/
│   ├── branding.py            Author profile, credits and social links
│   ├── ui/                    theme, image_viewer, controls, analysis_panel,
│   │                          about_dialog, main_window
│   ├── core/                  color_spaces, color_analysis, color_transfer,
│   │                          compatibility, color_engine
│   ├── lut/                   lut_generator, cube_writer, lut_validator
│   ├── media/                 image_loader, video_extractor
│   └── utils/                 config, errors, logging, image_utils, resources
├── tests/                     pytest suite (including test_branding.py)
├── docs/                      architecture, color_pipeline, testing_report,
│                              release_checklist, ci_cd
├── tools/
│   ├── make_demo_assets.py    Synthetic demo images + test video
│   ├── make_brand_assets.py   Procedural 3D-LUT-cube brand icon
│   └── build_windows_exe.py   PyInstaller build + version resource + checksum
├── .github/workflows/         ci.yml, release.yml
├── samples/                   demo_reference.png, demo_target.png, demo_clip.mp4
├── CHANGELOG.md
├── LICENSE                    MIT (Ahmed Wael / AhmedMediaWorkx)
└── README.md
```

## Documentation

- [`docs/architecture.md`](docs/architecture.md) — design, module contracts, branding/credits layer, threading, state model, packaging, limitations.
- [`docs/color_pipeline.md`](docs/color_pipeline.md) — colour science, transfer equations, safety clamps, compatibility thresholds, LUT validation, Resolve usage.
- [`docs/testing_report.md`](docs/testing_report.md) — automated test results, coverage mapping, defects, unresolved items.
- [`docs/release_checklist.md`](docs/release_checklist.md) — clean-install, launch, EXE and packaging verification.
- [`docs/ci_cd.md`](docs/ci_cd.md) — GitHub Actions workflows, local equivalents, release procedure.
- [`CHANGELOG.md`](CHANGELOG.md) — version history.

## Troubleshooting

| Symptom | What to do |
| --- | --- |
| `setup_windows.bat` says Python 3.11+ was not found | Install 64-bit Python 3.11+ from python.org and enable "Add python.exe to PATH", or install the `py` launcher. |
| `run_windows.bat` says the virtual environment was not found / dependencies broken | Run `setup_windows.bat` again, then `run_windows.bat --check`. |
| App does not open | Run `run_windows.bat --check`, or `ColorForge-v1.0.0-windows-x64.exe --self-test --report report.txt`, and read the log at `%LOCALAPPDATA%\ColorForge\logs\colorforge.log`. |
| EXE shows a SmartScreen warning | The binary is not code-signed. Verify the SHA-256 against `SHA256SUMS.txt` and choose "More info → Run anyway" only if you trust the source. |
| "No frame could be decoded at …" | The timestamp is at/after the end or the codec is unsupported by the bundled ffmpeg. Try an earlier timestamp. |
| Non-sRGB ICC profile warning | Convert the image to sRGB in your editor before importing; v1.0 does not colour-manage ICC profiles. |
| Flat/Log-like warning | If the image is Log footage, normalise it to Rec.709 first. |
| Export failed | Choose a folder you can write to (not a protected system folder) and make sure the target is not open/locked by another program. |
| LUT looks different in Resolve than in the preview | Check the node order: the LUT expects Rec.709/sRGB display-referred input; Log/HDR or wide-gamut intermediate output will not match. Also confirm Resolve is using the full-range Rec.709 signal. |
| Build fails with "PyInstaller is not installed" | Run `setup_windows.bat --dev`, then `build_exe.bat`; or `python -m pip install -r requirements-build.txt`. |
| GitHub Release job fails on the tag check | The tag must equal `ai_colorist.__version__` (for example tag `v1.0.0` ↔ version `1.0.0`). |

## Privacy and logs

Images and videos are processed only in memory on this machine. Logs are written locally to `%LOCALAPPDATA%\ColorForge\logs\colorforge.log` (rotating, 1 MB × 4 files ≈ 4 MB maximum). No network calls are made by the application after installation; the About dialog only opens links in your default browser when you click them.

## License and credits

The application source is released under the **MIT License** — Copyright © 2026 **Ahmed Wael (Abomorad) — AhmedMediaWorkx** ([ahmedmediaworkx.me](https://ahmedmediaworkx.me)). See [`LICENSE`](LICENSE).

Bundled third-party components retain their own licences:

| Component | Licence |
| --- | --- |
| Python | PSF License |
| NumPy | BSD-3-Clause |
| Pillow | MIT-CMU |
| CustomTkinter | MIT |
| imageio-ffmpeg / FFmpeg | BSD / LGPL or GPL (the bundled static ffmpeg build's terms apply) |

DaVinci Resolve is a trademark of Blackmagic Design Pty Ltd. Abomorad ColorForge is an independent tool, not affiliated with or endorsed by Blackmagic Design.

## Version

**v1.0.0** — first production release: rebranded as Abomorad ColorForge, in-app author credits and About dialog, standalone Windows EXE with version metadata and icon, and GitHub Actions CI/CD workflows. Architecture, contracts and limitations are documented in `docs/`.
