# Abomorad ColorForge v1.0.0 — Software Architecture

**Author:** Ahmed Wael (Abomorad) · AhmedMediaWorkx · <https://ahmedmediaworkx.me>
**Status:** v1.0.0 production release (branded, packaged as a standalone Windows EXE, CI/CD workflows included). Evolved from the v0.1 architecture; all module contracts remain intact.
**Source of truth for interfaces:** the docstrings and dataclasses in each module. This document explains the design and the contracts between modules.

---

## 1. Product scope

Abomorad ColorForge is a **local-first Windows desktop tool** that turns a reference image ("the look") and a target image or video frame into an editable, global 3D LUT (`.cube`) for DaVinci Resolve 21 Free. It is distributed both as Python source and as a standalone, windowed Windows executable (`ColorForge-v1.0.0-windows-x64.exe`).

In scope (v1.0):

- Import reference image, target image, or a target video frame extracted at a user timestamp.
- Analyze both images (Lab/RGB statistics, tone zones, dominant colours, clipping, histograms).
- Report compatibility warnings for the pair (exposure, contrast, saturation, clipping, monochrome, flat/Log-like inputs, distribution mismatch).
- Robust Lab-based **global** colour transfer with adjustable intensity and safety clamps.
- Before/after/split preview and measurable preview-vs-LUT validation.
- Generate and export `.cube` 3D LUTs of size 17, 33 and 65.
- 100 % offline operation after installation; no telemetry, no network, no API keys.

Explicit non-goals / honest limitations (communicated in the UI and docs):

| Not implemented | Why / what we say instead |
| --- | --- |
| Local adjustments (masks, windows, qualifiers, keys) | A global 3D LUT cannot represent them. |
| Spatial effects (grain, glow, halation, blur, sharpening) | Outside a colour-only point transform. |
| Automatic Resolve integration / node graph editing | Resolve 21 Free has no scripting API. The user imports the LUT manually. |
| ICC colour management, HDR/Log decoding | Inputs are interpreted as Rec.709 / sRGB display-referred 8-bit. Log/HDR must be normalised to Rec.709 before applying the LUT. Embedded non-sRGB ICC profiles produce a warning. |
| Colour appearance modelling / 3D LUT smoothing | Not required in v1.0; the transform is continuous by construction. |

## 2. Delivery roles

| Role | Owned files / deliverables |
| --- | --- |
| Software Architect (lead) | `docs/architecture.md`, contracts, `core/color_engine.py`, `app.py`, integration, release |
| Color Science Engineer | `core/color_spaces.py`, `core/color_transfer.py`, `docs/color_pipeline.md` (co-author) |
| Computer Vision Engineer | `core/color_analysis.py`, `core/compatibility.py` |
| LUT Pipeline Engineer | `lut/lut_generator.py`, `lut/cube_writer.py`, `lut/lut_validator.py` |
| Desktop UI/UX Engineer | `ui/theme.py`, `ui/image_viewer.py`, `ui/analysis_panel.py`, `ui/controls.py`, `ui/about_dialog.py`, `ui/main_window.py` |
| QA & Testing Engineer | `tests/*`, `docs/testing_report.md` |
| Integration & Release Engineer (lead) | bat scripts, `requirements*.txt`, `README.md`, `docs/release_checklist.md`, `docs/ci_cd.md`, `tools/make_demo_assets.py`, packaging |

Shared support code: `utils/config.py`, `utils/errors.py`, `utils/logging.py`, `utils/image_utils.py`, `utils/resources.py`, `branding.py`, `assets/*`, `tools/make_brand_assets.py`, `tools/build_windows_exe.py`, `.github/workflows/*`.

## 3. Technology choices

| Concern | Choice | Rationale |
| --- | --- | --- |
| Language | Python 3.11+ (verified on 3.15.2) | Required by brief; type hints throughout. |
| Numerics | NumPy | Vectorised float64 colour math, no SciPy dependency. |
| Image I/O | Pillow | Robust decoding, EXIF orientation, ICC detection. |
| Video | imageio-ffmpeg | Wheel bundles a static ffmpeg binary → offline frame extraction without system install. |
| GUI | CustomTkinter 6 (`tkinter` backend) | Dark, modern, pure-Python; no web runtime. |
| Tests | pytest | Standard, fast. |
| Packaging | PyInstaller 6 (windowed, one-file) + `.venv` + `.bat` launchers | Double-click EXE for end users; zero-admin scripted setup for contributors. |
| Brand assets | Procedural Pillow/NumPy drawing (`tools/make_brand_assets.py`) | Reproducible icon (multi-size `.ico` + 256 px PNG) with no binary source files. |
| CI/CD | GitHub Actions (`windows-latest`) | Tests, EXE build, frozen self-test and GitHub Release publishing. |

## 4. Directory layout

```text
Abomorad_ColorForge/
├── app.py                     # entry point: GUI, --version, --self-test [--report PATH]
├── requirements.txt           # runtime dependencies
├── requirements-dev.txt       # + pytest
├── requirements-build.txt     # + PyInstaller (Windows EXE)
├── setup_windows.bat          # creates .venv, installs requirements (optional --dev)
├── run_windows.bat            # dependency check + pythonw launch (--check supported)
├── build_exe.bat              # builds dist/ColorForge-v<ver>-windows-x64.exe
├── LICENSE, CHANGELOG.md, README.md
├── assets/                    # colorforge.ico (16-256 px) + colorforge.png (256 px)
├── .github/workflows/         # ci.yml, release.yml
├── ai_colorist/
│   ├── branding.py            # author profile, credits and social links (static data)
│   ├── ui/                    theme.py, image_viewer.py, controls.py, analysis_panel.py,
│   │                          about_dialog.py, main_window.py
│   ├── core/                  color_spaces.py, color_analysis.py, color_transfer.py,
│   │                          compatibility.py, color_engine.py
│   ├── lut/                   lut_generator.py, cube_writer.py, lut_validator.py
│   ├── media/                 image_loader.py, video_extractor.py
│   └── utils/                 config.py, errors.py, logging.py, image_utils.py, resources.py
├── tests/                     pytest suite (unit, integration, branding, UI smoke)
├── docs/                      architecture.md, color_pipeline.md, testing_report.md,
│                              release_checklist.md, ci_cd.md
├── tools/                     make_demo_assets.py, make_brand_assets.py,
│                              build_windows_exe.py
└── samples/                   generated demo media (produced by make_demo_assets.py)
```

Dependency direction (no cycles):

```text
utils  <──  core.color_spaces ──> core.color_analysis ──> core.color_transfer ──> core.color_engine
utils  <──  core.compatibility (uses core.color_analysis)
utils  <──  lut.*   (lut_validator/cube_writer use lut_generator; core.color_engine uses lut.*)
utils  <──  media.* (media.video_extractor uses media.image_loader)
ui  ──> core.color_engine, core.*, lut.*, media.*, utils.*      (nothing imports ui)
```

## 5. Module contracts (summary)

The exact signatures, dataclasses, constants and behavioural rules live in the **module docstrings of the contract files** and are enforced by tests.

### 5.1 `core/color_spaces.py` (Agent 2)

- sRGB decode/encode (exact IEC 61966-2-1 piecewise curves, inputs clipped to `[0,1]`).
- Linear sRGB ↔ XYZ (D65, fixed matrices) ↔ CIELAB (D65, `LAB_EPSILON`, `LAB_KAPPA`).
- `srgb_to_lab`, `lab_to_linear` (raw, unclipped), `lab_to_srgb` (hard clip), `map_lab_to_srgb(..., gamut_map=True)` (binary-search chroma reduction at constant L* and hue).
- 8-bit helpers `rgb8_to_lab`, `lab_to_rgb8`, plus `chroma`, `hue_angle`, `delta_e_76`.
- All functions accept `(..., 3)` arrays and operate in float64.

### 5.2 `core/color_analysis.py` (Agent 3)

- `analyze_image(rgb, max_dim=1024, dominant_color_count=5, seed=0) -> ImageAnalysisReport`.
- Working copy downscaled with `resize_rgb_max` (Lanczos) before statistics, so cost is bounded (~1 MP).
- Report contains: original width/height, sample count, per-channel RGB stats (0..255), Lab mean/std/median/MAD/robust_scale/percentiles, chroma stats, three tone zones (L* < 33.33, 33.33–66.67, ≥ 66.67), deterministic k-means dominant colours (Lab + sRGB + hex + weight), clipping fractions, 32-bin normalised Lab histograms, `looks_flat` heuristic.
- Helpers: `find_dominant_colors`, `wasserstein_1d`, `histogram_intersection`.
- Robust statistics rule: `robust_scale = 1.4826 * MAD`, computed independently per Lab channel.

### 5.3 `core/color_transfer.py` (Agent 2)

- `TransferConfig` (validated ranges) → `build_transfer_model(reference, target, config) -> TransferModel`.
- Model: per channel `c' = center + ratio * (c - center) + shift` with `center = target median`, ratios/shift clamped by config and scaled by `intensity` (and `luminance_strength` for L*).
- `TransferModel.apply_lab`, `apply_srgb` (via Lab + gamut mapping), `apply_rgb8`, `is_identity`, `summary`.
- **Mathematical guarantees:** identity at intensity 0; continuous and point-wise (LUT-representable); mean L* shift ≤ `max_luma_shift * luminance_strength * intensity`; chroma balance shift ≤ `max_chroma_shift * intensity`; contrast ratios within `1 ± max_*_contrast`; robust to outliers by construction (median/MAD).

### 5.4 `core/compatibility.py` (Agent 3)

- `analyze_compatibility(reference, target, thresholds=None) -> CompatibilityReport`.
- Issue codes: `exposure_mismatch`, `contrast_mismatch`, `saturation_mismatch`, `reference_clipping`, `target_clipping`, `small_reference`, `small_target`, `grayscale_reference`, `grayscale_target`, `flat_or_log_reference`, `flat_or_log_target`, `color_distribution_shift`, `large_color_distribution_shift`, `compatible`.
- Status: `ok` / `caution` (any warning) / `poor` (any critical). Deterministic issue order (checks in a fixed sequence).
- Metrics dict always finite (safe floors for ratios).

### 5.5 `lut/*` (Agent 4)

- `LUT3D(size, data, title)` with `data[r, g, b]` → output RGB; `flat_cube_order()` gives R-fastest ordering.
- `sample_grid(size)`, `generate_lut(transform, size, title)`, `identity_lut(size)`; size validated in `[2, 256]` (UI restricts to 17/33/65).
- `write_cube(lut, path)` → `TITLE`, `LUT_3D_SIZE`, `DOMAIN_MIN 0 0 0`, `DOMAIN_MAX 1 1 1`, then `size³` lines `%.6f %.6f %.6f`; title sanitised to ASCII, ≤ 64 chars; atomic write via temp file + `os.replace`; filesystem failures → `LUTExportError`.
- `parse_cube_text`, `read_cube_file`, `validate_lut`, `validate_cube_file`; strict unit-domain validation, full error messages.
- `apply_lut` trilinear interpolation in `[0,1]`, chunked; `apply_lut_rgb8` uint8 wrapper.

### 5.6 `media/*` (Agent 4-second wave / Media owner)

- `LoadedImage` (uint8 RGB sRGB array + provenance, warnings, ICC name, `preview_rgb()`).
- `load_image(path)`: normalisation rules, alpha dropping + warning, ICC detection, EXIF transpose, pixel limit.
- `parse_timestamp`, `format_timestamp`, `probe_video`, `extract_frame`; all errors are `VideoTimestampError` / `VideoLoadError` / `FrameExtractionError`.

### 5.7 `core/color_engine.py` (Agent 1)

- `GradingSession`: owns `reference`, `target`, `reference_report`, `target_report`, `compatibility`, `last_result`.
- `set_reference` / `set_target` invalidate the corresponding report, compatibility and `last_result`.
- `analyze_reference`, `analyze_target`, `analyze_all` (only missing reports), `refresh_compatibility`.
- `generate(intensity, lut_size, title=None)`:
  1. validate inputs (`PipelineError` when images missing, intensity outside `[0,1]`, size not in `LUT_SIZES`);
  2. `analyze_all()`;
  3. build model;
  4. `preview_original = target.preview_rgb()` (≤ 1280 px), `preview_graded = render_preview(...)`;
  5. `lut = generate_lut(model.apply_srgb, lut_size, title or build_lut_title(...))`;
  6. `validation = compare_lut_to_preview(lut, preview_original, preview_graded)` on ≤ 120 000 evenly spaced pixels;
  7. store and return `GenerationResult`.
- `export_lut(path)`: requires `last_result`; writes via `write_cube`; re-reads with `read_cube_file` and returns `ExportResult(verified=True)`.

### 5.8 `ui/*` (Agent 5)

Public surface of `MainWindow` (used by `app.py` and UI smoke tests; **all `*_sync` methods run on the Tk main thread and raise `ColoristError` subclasses**):

| Member | Behaviour |
| --- | --- |
| `MainWindow(session: GradingSession | None = None)` | Builds the full window; `self.session`, `self.video_info`, `self.export_result` attributes. |
| `intensity` / `lut_size` properties | Current control values (float 0..1, int). |
| `set_intensity(value)` | Clamp to `[0,1]`, update slider + label only. |
| `set_lut_size(size)` | Must be in `LUT_SIZES`, update selector only. |
| `set_preview_mode(mode)` | `"before"`, `"after"` or `"split"`. |
| `load_reference_sync(path)` | Load image, `session.set_reference`, refresh reference card + clear stale analysis/preview. |
| `load_target_sync(path)` | Same for target, clears video state. |
| `import_video_sync(path, timestamp_text="00:00:00.000")` | Probe, store `video_info`, extract frame, `session.set_target(frame)`, refresh target card. |
| `extract_frame_sync(timestamp_text=None)` | Re-extract from current video (reads timestamp entry when `None`), set as target. |
| `analyze_reference_sync()` / `analyze_target_sync()` | Run single analysis, refresh analysis panel + compatibility. |
| `generate_sync()` | `session.generate(intensity, lut_size)`, then update preview viewer, analysis panel, validation, export panel. |
| `regenerate_sync()` | Returns `None` if no previous result or images missing; otherwise regenerates with cached analyses and updates UI. |
| `reset_controls_sync()` | Intensity → 1.0, LUT size → 33, preview mode → `"after"`, split → 50 %; regenerates if a result exists. |
| `export_lut_sync(path)` | `session.export_lut`, update export status, return result. |
| `on_close()` | Set closing flag, cancel pending `after` callbacks, close an open About dialog, destroy window. |

Additional v1.0 UI attributes (additive; existing surface unchanged):

| Member | Behaviour |
| --- | --- |
| `about_button` | Header button that opens (or raises) the non-modal `AboutDialog`. |
| `credit_button` | Status-bar credit `Crafted by Ahmed Wael (Abomorad) · ahmedmediaworkx.me`; opens `https://ahmedmediaworkx.me` in the system browser. |
| `_about_dialog` | `AboutDialog | None`; cleared when the dialog closes. Closing the main window closes the dialog first. |

Window title is `Abomorad ColorForge v1.0.0`; the icon is loaded from `assets/colorforge.ico` via `utils.resources` (PyInstaller-aware). Button callbacks wrap the heavy part of these operations in worker threads and marshal results back with `self.after(0, ...)`; Tk widgets are only touched on the main thread.

### 5.9 Branding, credits and resources (`branding.py`, `utils/resources.py`, `ui/about_dialog.py`)

- `utils/config.py`: single source of product identity — `APP_NAME = "Abomorad ColorForge"`, `APP_SHORT_NAME = "ColorForge"`, `APP_VERSION` re-exported from `ai_colorist.__version__` (`"1.0.0"`), `APP_AUTHOR = "Ahmed Wael (Abomorad)"`, `APP_COMPANY = "AhmedMediaWorkx"`, `APP_WEBSITE = "https://ahmedmediaworkx.me"`, `APP_EMAIL`, `APP_CREDIT`, `APP_CREDIT_LINE`, `EXE_NAME`, Windows `APP_USER_MODEL_ID`, `LOGO_APP_DIR = "ColorForge"`, `LOG_FILE_NAME = "colorforge.log"`, `DEFAULT_LUT_TITLE = "ColorForge Look"`.
- `ai_colorist/__init__.py`: `__version__`, `__author__`, `__company__`, `__website__`; `config.APP_VERSION` aliases `__version__` so the release tag check, UI title and EXE version resource cannot drift apart.
- `branding.py`: static, network-free profile facts summarised from ahmedmediaworkx.me (reviewed December 2026): role, 8+ years experience, tagline, bio, four highlight cards, four stats, services, tools, social links, WhatsApp and email, third-party licence credits, and `PROFILE_SOURCE` attribution. No network calls; pure constants so tests and the EXE can import it anywhere.
- `utils/resources.py`: `resource_path(*parts)` resolves against the project root in a source checkout and against PyInstaller's `sys._MEIPASS` in a frozen build; `brand_icon_path()` and `brand_logo_path()` expose the `.ico`/`.png`.
- `ui/about_dialog.py`: `AboutDialog(master, on_close=None)` — scrollable non-modal `CTkToplevel` with product header + logo, author profile, experience stats, highlight cards, clickable link/social buttons (`webbrowser.open`), product scope, third-party credits and footer. `collect_texts()` returns visible label/button text for tests/accessibility; `close()` is idempotent and invokes `on_close`.
- `tools/make_brand_assets.py`: procedurally draws the isometric 3D-LUT-cube mark (amber top, teal left, coral right, interpolated lattice nodes) and writes the multi-size icon + PNG. `tools/build_windows_exe.py` regenerates assets before every build so the EXE always embeds the current mark.

## 6. Data flow

```text
Reference file ──load_image──> LoadedImage ──analyze_image──> ImageAnalysisReport ─┐
                                                                                  ├─> analyze_compatibility ─> CompatibilityReport
Target file / video frame ─load_image/extract_frame─> LoadedImage ──analyze_image─┘
                                                                                  │
         (reference report, target report, TransferConfig) ──build_transfer_model─┴─> TransferModel
                                                                                         │
             target.preview_rgb() (≤1280) ──render_preview──> preview_original / preview_graded
                                                                                         │
             generate_lut(model.apply_srgb, 17|33|65) ──> LUT3D ──compare_lut_to_preview──> LUTPreviewComparison
                                                                                         │
                                                               write_cube ──> look.cube (validated, re-read)
```

## 7. Performance and memory strategy

| Stage | Working size | Complexity | Typical time |
| --- | --- | --- | --- |
| Analysis | longest side ≤ 1024 | O(pixels) vectorised + k-means on ≤ 6 000 samples | < 0.5 s |
| Preview render | longest side ≤ 1280 | O(pixels) float64 | < 0.5 s |
| LUT build | 17³ = 4 913 · 33³ = 35 937 · 65³ = 274 625 nodes | vectorised transform, chunked LUT apply | 0.05–1.5 s |
| Validation | ≤ 120 000 sampled pixels | trilinear LUT apply | < 0.15 s |
| Export | `size³` text lines | list join + atomic write | 0.05–0.5 s |

Full-resolution originals are kept in memory only as uint8 arrays; all float64 work uses bounded previews/samples.

## 8. Error handling

- All expected failures are `ColoristError` subclasses with user-safe messages (`utils/errors.py`).
- UI worker failures are caught, logged with stack trace, and shown via status line + `messagebox.showerror` (never a traceback dialog).
- Export is atomic: a failed write never leaves a partial `.cube` file.
- Validation of inputs happens at module boundaries: `analyze_image` rejects non-uint8/mis-shaped arrays; LUT functions reject wrong sizes/shapes/non-finite values.

## 9. Application state (UI)

The UI derives everything from `session`; no duplicated truth:

- `session.reference_report is None` → "not analyzed"; button "Analyze Reference" and "Analyze & Generate" both work.
- `session.last_result is None` → preview shows placeholder or original; Export disabled.
- `session.last_result` exists while controls changed → slider release / LUT-size change triggers `regenerate_sync` (debounced/queued via the single-job worker). Reset regenerates when a result exists.
- Editing an image invalidates `last_result`; the viewer returns to placeholder, export is disabled and stale analysis is cleared for that side.

## 10. Logging

`utils/logging.py` configures a rotating file handler at `%LOCALAPPDATA%\ColorForge\logs\colorforge.log` (1 MB × 4 files; console handler only when stderr exists and the app is not frozen). Logged events: startup/shutdown, file loads (path, dims, mode, warnings), analysis timings, generation parameters/timings, compatibility status, validation error, export path/size, errors with stack traces. Frozen EXE builds log `frozen=True` and the executable path in the log. Nothing leaves the machine.

## 11. LUT specification & Resolve usage

- File: UTF-8, LF newlines, six decimals, `size³` entries, red index fastest.
- Header: `TITLE`, `LUT_3D_SIZE`, `DOMAIN_MIN 0 0 0`, `DOMAIN_MAX 1 1 1`.
- Applying `model.apply_srgb` on the grid means the LUT expects **Rec.709/sRGB display-referred encoded** input and outputs encoded RGB. In Resolve: apply on a Rec.709 timeline clip (after primaries/CST if the source is Log/HDR) via Color page → LUTs → Import LUT, then adjust node key output gain/opacity if desired.
- Validation multiplies LUT output by 255 and compares with the preview pixels; tolerances: MAE ≤ 1.0 level, P95 ≤ 2.0 levels (expected actual values far smaller at 33/65).

## 12. Delivery phases (v0.1 history)

1. **Architecture** — this document + contract files (done).
2. **Parallel development** — Agents 2/3/4 + Media implement core, LUT, media; Agent 5 implements UI; lead implements `color_engine.py` and `app.py`.
3. **Integration** — lead wires everything, runs end-to-end pipeline on synthetic + realistic assets.
4. **QA** — pytest suite written and run; defects reported.
5. **Defect resolution** — owners fix, tests rerun.
6. **Release** — scripts, docs, zip, clean-install verification, live launch test.

## 13. v1.0 branding, packaging and CI/CD

- **Identity:** product renamed **Abomorad ColorForge** under author **Ahmed Wael (Abomorad) — AhmedMediaWorkx**; internal Python package stays `ai_colorist` for import compatibility. Version bumped to `1.0.0`.
- **Windows application identity:** `app.py` calls `SetCurrentProcessExplicitAppUserModelID("AhmedMediaWorkx.AbmoradColorForge")` before creating the window; the window loads `assets/colorforge.ico`.
- **CLI diagnostics:** `python app.py --self-test [--report PATH]` checks Python version, NumPy, Pillow (with LittleCMS), CustomTkinter, bundled ffmpeg (`-version`), brand assets, Tk display and a 17³ LUT write/re-read/apply round-trip. `--report PATH` mirrors every line to UTF-8 file, which is how the windowed EXE reports results to CI. `--report` without `--self-test` is rejected by argparse (exit 2).
- **EXE build (`tools/build_windows_exe.py`):** PyInstaller 6 one-file, windowed (`runw.exe` bootloader), name `ColorForge`, icon `assets/colorforge.ico`, `--add-data assets;assets`, `--collect-all customtkinter`, `--collect-all imageio_ffmpeg` (includes the ffmpeg binary), hidden import `PIL._tkinter_finder`, generated `VSVersionInfo` resource (company, product, description, file/product version, copyright, original filename, comments). Produces `dist/ColorForge.exe`, copies to `dist/ColorForge-v1.0.0-windows-x64.exe`, and writes `dist/SHA256SUMS.txt` (lowercase hex + two spaces + filename, sha256sum-compatible).
- **Frozen runtime:** resources are read from `sys._MEIPASS`; logs still go to `%LOCALAPPDATA%\ColorForge\logs\colorforge.log`; no console handler is attached.
- **CI/CD:** `.github/workflows/ci.yml` (PR/push to main, manual dispatch) runs tests on Python 3.11 & 3.13 then builds the EXE, runs its frozen self-test and uploads it as an artifact. `.github/workflows/release.yml` (tag `v*.*.*`) verifies tag == `ai_colorist.__version__`, runs tests, builds and self-tests the EXE, then creates/updates a GitHub Release with the EXE and `SHA256SUMS.txt`. See `docs/ci_cd.md`.
- **Limitations:** the Windows EXE is unsigned, so Windows SmartScreen reputation warnings are expected until it is code-signed. PyInstaller one-file startup extracts the bundle to a temporary directory (about 5–7 s to the first window on the build machine; ~6–7 s package self-test warm, up to ~38 s cold). GitHub-hosted builds (Python 3.13) and the local Python 3.15.2 build produce different binary bytes, so always use the `SHA256SUMS.txt` shipped beside that specific EXE. The v1.0.0 GitHub Actions runs were executed after the initial local delivery and are recorded in `docs/ci_cd.md` §6.
