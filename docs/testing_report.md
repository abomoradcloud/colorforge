# Testing Report — Abomorad ColorForge v1.0.0

**Date:** 2026-12-21
**Build under test:** `Abomorad ColorForge` v1.0.0 (source tree + `dist/ColorForge-v1.0.0-windows-x64.exe`)
**Report owner:** QA & Testing
**Credited author:** Ahmed Wael (Abomorad) · AhmedMediaWorkx · <https://ahmedmediaworkx.me>

---

## 1. Environment

| Component | Version / value |
| --- | --- |
| OS | Windows 11 (10.0.26300-SP0), 64-bit |
| Python | 3.15.2 (satisfies requirement Python ≥ 3.11) |
| Tk | 9.0.4 (real display available; UI tests run against the real window, withdrawn to avoid focus stealing) |
| numpy | 2.5.5 |
| Pillow | 13.0.0 (LittleCMS available) |
| customtkinter | 6.0.0 |
| imageio-ffmpeg | 0.8.2 (bundled ffmpeg 9.0.2, win-x86_64) |
| pytest | 9.2.0 |
| PyInstaller | 6.22.3 (one-file, windowed build with Python 3.15.2) |
| Interpreters | global `python` (3.15.2) and the project's clean `.venv` (Python 3.15.2, created for the project) |

No network access is used by the application or by the test suite (ffmpeg is the bundled static binary; all media is local).

---

## 2. Automated test suite

### 2.1 Commands and results

| Gate | Command | Result |
| --- | --- | --- |
| Full suite (global environment) | `python -m pytest -q` | **599 passed, 0 failed, 0 skipped** in **127.98 s**, exit code 0 (6 `ResourceWarning`s, see §6.2) |
| Full suite (clean project `.venv`) | `.venv\Scripts\python.exe -m pytest -q` | **599 passed, 0 failed, 0 skipped** in **136.36 s**, exit code 0 (4 `ResourceWarning`s, see §6.2) |
| Full suite from extracted release archive | `python -m pytest -q` inside the extracted `Abomorad_ColorForge/` folder | **599 passed, 0 failed, 0 skipped**, exit code 0 |
| Extracted-archive self-test and compile | `python app.py --self-test`, `python -m compileall -q ai_colorist app.py tools tests` (inside extracted copy) | Pass, exit code 0 |
| Byte-compile all sources and tests | `python -m compileall -q app.py ai_colorist tools tests` | exit code 0 (no output) |
| Stub / marker scan | grep `ai_colorist/` for `NotImplementedError`, `TODO`, `FIXME`, `XXX` | no matches |
| Network / cloud library scan | grep `ai_colorist/` for `requests`, `urllib`, `http.client`, `socket`, `aiohttp`, `httpx`, `sentry`, `openai`, `websocket`, `ftplib`, `smtplib` | no matches; the only `telemetry` text is the privacy sentence in the About dialog; `webbrowser` is used only to open links the user clicks (website credit, About links) |
| Frozen EXE self-test | `Start-Process dist\ColorForge-v1.0.0-windows-x64.exe --self-test --report <file>` | exit code 0 — **38.42 s** on the cold first run (includes one-file unpack and antivirus scan), **7.31 s** on a warm run; `Frozen build: True`; all 9 checks OK; report ends `Self-test passed` |
| Frozen EXE real launch | `Start-Process dist\ColorForge-v1.0.0-windows-x64.exe`, wait for window, `CloseMainWindow()` | window titled `Abomorad ColorForge v1.0.0` in **6.4 s** (final rebuild: 6.1 s), responding; closed gracefully; log recorded `Starting Abomorad ColorForge v1.0.0 … frozen=True` and `Application closed normally` |
| EXE version resource | PowerShell `(Get-Item exe).VersionInfo` | CompanyName `AhmedMediaWorkx`, ProductName `Abomorad ColorForge`, FileDescription `Abomorad ColorForge - Reference Look Transfer & 3D LUT Generator`, FileVersion/ProductVersion `1.0.0`, LegalCopyright `Copyright (c) 2026 Ahmed Wael (Abomorad) - AhmedMediaWorkx`, OriginalFilename `ColorForge.exe`, Comments `https://ahmedmediaworkx.me \| Ahmed Wael (Abomorad)` |
| GitHub Actions — CI run [`50879949737`](https://github.com/abomoradcloud/colorforge/actions/runs/50879949737) (`main`, commit `64704bb`) | GitHub API run + jobs status | `success` — `Tests (Python 3.11)`, `Tests (Python 3.13)` and `Build Windows EXE` (incl. frozen EXE self-test and artifact upload) all completed/success |
| GitHub Actions — Release run [`50879978242`](https://github.com/abomoradcloud/colorforge/actions/runs/50879978242) (tag `v1.0.0`) | GitHub API run + jobs status; release endpoint | `success` — all steps succeeded; release [`v1.0.0`](https://github.com/abomoradcloud/colorforge/releases/tag/v1.0.0) published with `ColorForge-v1.0.0-windows-x64.exe` (70,560,322 bytes, SHA-256 `1502e35b…606c28`) and `SHA256SUMS.txt` matching that digest |

The test suite is deterministic and offline. Runtime is dominated by the real-window UI tests (65 window-constructing tests: 63 in `test_ui.py` plus 2 in `test_branding.py`) and by ffmpeg subprocess tests. The two full-suite runs overlapped on the build host, so the wall times include some CPU contention.

### 2.2 Tests per file

| Test file | Tests | What it covers |
| --- | ---: | --- |
| `tests/test_color_spaces.py` | 39 | sRGB ↔ linear ↔ XYZ (D65) ↔ CIELAB matrices, reference white, transfer-function thresholds, round-trips, gamut/range handling, utility helpers. |
| `tests/test_color_analysis.py` | 31 | 8-bit uint8 RGB input contract, Lab statistics (mean/median/std/percentiles), light/dark zones, chroma stats, clipping fractions, tone distribution, dominant colours, histogram construction, analysis timings contract. |
| `tests/test_color_transfer.py` | 57 | TransferConfig validation, `build_transfer_model`, robust statistics (median + `1.4826·MAD`), identity path, intensity interpolation, contrast/saturation clamps, luminance-preservation weight, bounded L*/chroma shifts, model serialisation, determinism, shape handling. |
| `tests/test_compatibility.py` | 35 | Compatibility status thresholds, exposure/contrast/saturation/clipping/monochrome/flat-or-log/distribution findings, info-only issues, edge cases (identical solid-colour images, robust spreads < 1.0 skip rules) and reporting/`to_dict`. |
| `tests/test_lut.py` | 154 | `LUT3D` representation (`data[r,g,b]`, R-fastest file order), grid sampling, `generate_lut` ordering and clamping, identity/default titles (`ColorForge Look`), title sanitising, `.cube` text writer layout/precision/LF-only/6-decimal entries, parser success and every error category with source/line reporting, `validate_lut`, `apply_lut` trilinear interpolation, `write_cube` atomicity, `read_cube_file` round-trips, independent ffmpeg `lut3d` interoperability. |
| `tests/test_media.py` | 136 | `load_image` for PNG/JPEG/BMP/TIFF/WebP, RGBA/LA/P-with-transparency/CMYK/16-bit/1-bit handling and warnings, EXIF orientation, ICC profile detection/warnings, corrupt/empty/missing/directory/unsupported inputs, pixel-limit guard and restoration; video `parse_timestamp`/`format_timestamp` valid and invalid cases; `probe_video` metadata/corrupt handling; `extract_frame` metadata, timestamps, out-of-range and missing-ffmpeg errors; HDR banner detection. |
| `tests/test_engine.py` | 69 | `build_lut_title` (branded `ColorForge Look <pct>% <size>`), `render_preview`, `compare_lut_to_preview` (MAE/P95/max/percentile tolerances, deterministic bounded sampling), `GradingSession` state invalidation/caching, input validation before analysis, generation contract for 17/33/65, intensity 0 identity end-to-end, intensity monotonicity, preview downscaling and validation sampling cap, export round-trip/verification/atomic failure paths, full demo-asset pipeline. |
| `tests/test_ui.py` | 63 | Real `MainWindow` construction and initial state; intensity/LUT-size/preview-mode controls and validation; pixel-level before/after/split preview composition (divider placement, slider cache invalidation, extremes, single image, clear); synchronous load/analyze/generate/regenerate/reset/export flows; video import and frame extraction; asynchronous worker completion, busy-state locking, queued/coalesced regeneration while busy, dialog-driven export, cancelled export, worker error dialogs, close/idempotency. |
| `tests/test_branding.py` | **15** | Identity/version consistency (`__version__` ↔ `APP_VERSION` ↔ title ↔ EXE name); author, company, website, email and credit lines; profile facts summarised from ahmedmediaworkx.me (8+ years, 4 highlights, 4 stats, services, tools, socials, third-party credits); branded default LUT title; log directory under `%LOCALAPPDATA%\ColorForge\logs` and home fallback; resource resolution with `sys._MEIPASS`; icon/PNG validity and sizes; `--version` output; `--self-test --report` content and file mirroring; `--report` rejected without `--self-test`; Windows version tuple/version-resource text helpers; real window title and clickable status-bar credit; real About dialog content, link buttons, reuse while open, close and reopen. |
| **Total** | **599** | |

---

## 3. Requirement-to-evidence matrix

| Requirement | Evidence | Status |
| --- | --- | --- |
| Robust Lab-based statistical transfer (not naive RGB histogram matching) | `tests/test_color_transfer.py`; equations in `docs/color_pipeline.md` §3; `core/color_transfer.py` | Verified |
| Intensity control 0–100 % | `test_engine.py::TestGenerate::test_zero_intensity_is_exact_identity_end_to_end`, `test_intensity_is_monotonic_between_identity_and_full`; UI intensity tests | Verified |
| Detail/luminance preservation and bounded shifts | `test_color_transfer.py` clamps and luminance tests | Verified |
| LUT sizes 17 / 33 / 65, standard `.cube`, sufficient precision | `test_lut.py` writer/parser tests; `test_engine.py::TestGenerate::test_all_supported_sizes_validate_within_tolerance`; demo metrics §4 | Verified |
| Validate LUTs and preview-vs-LUT consistency | `validate_lut`, `compare_lut_to_preview`, `test_lut.py::TestValidateLut`, `test_engine.py::TestCompareLutToPreview`, export verification | Verified |
| Video frame extraction by timestamp; compatibility warnings | `test_media.py::TestExtractFrame`, `TestProbeVideo`, `TestHdrDetection`; `test_ui.py::TestSyncVideo`, `TestAsyncWorkers` | Verified |
| Before / after / split preview | `test_ui.py::TestPreviewComposition` (pixel-level before/after selection and split composition: left half original, right half graded, 2 px accent divider, slider cache invalidation, edge positions, single image, clear); `TestControls` mode switching; `test_engine.py::TestRenderPreview` | Verified (pixel composition + live-window visual inspection) |
| Responsive UI via background workers | `test_ui.py::TestAsyncWorkers` (worker completion on main thread, busy lock, queued regeneration, error recovery, dialog export) | Verified |
| LUT export validated, atomic, re-read from disk | `test_engine.py::TestExport`; `test_ui.py::TestSyncExport`, async export tests; `write_cube`/`read_cube_file` tests | Verified |
| Offline, local-only operation | Network-library scan (§2.1); architecture review; no API keys or cloud code paths | Verified |
| Global colour only in v1.0; no masks/windows/grain/glow/halation; no automatic Resolve graph changes | Scope statement in `README.md`, `docs/architecture.md`; UI copy; no spatial/effect modules in the codebase | Verified by design/scope review |
| Document Rec.709/sRGB display-referred assumptions and Log/HDR warnings | `README.md`, `docs/architecture.md`, `docs/color_pipeline.md`; UI colour-space note; loader warnings; HDR probe | Verified |
| Project named, credited to Ahmed Wael (Abomorad) / AhmedMediaWorkx with website `ahmedmediaworkx.me` and real profile information from the site | `ai_colorist/branding.py`, `utils/config.py`, `ui/about_dialog.py`, `ui/main_window.py` header/status bar, `tests/test_branding.py::TestIdentityAndCredits`, `test_profile_facts_summarised_from_the_site`, `TestBrandedWindow`; README author section | Verified |
| Production standalone Windows EXE with icon and version metadata | `tools/build_windows_exe.py`, `tools/make_brand_assets.py`, `build_exe.bat`; local build + frozen self-test + real launch + `VersionInfo` (§2.1) | Verified locally |
| CI/CD builds EXE and publishes it to GitHub Releases | `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `docs/ci_cd.md`; **executed on GitHub** — CI run 50879949737 green (Python 3.11/3.13 tests + Windows EXE build and frozen self-test); Release run 50879978242 green and published [v1.0.0](https://github.com/abomoradcloud/colorforge/releases/tag/v1.0.0) with the EXE + checksum | Verified on GitHub |

---

## 4. Measured end-to-end metrics (colour pipeline)

Measured on this build machine with the bundled demo assets (`samples/demo_reference.png` 960×540 warm reference, `samples/demo_target.png` 960×540 neutral target). The colour pipeline, LUT generator and validator code are unchanged from v0.1 apart from the branded LUT title; the numbers below are from that pipeline on the same host.

### 4.1 Analysis and compatibility

| Metric | Value |
| --- | --- |
| Image loading (both PNGs) | 0.038 s |
| `analyze_all()` (reference + target + compatibility) | 1.494 s |
| Compatibility result for demo pair | `caution` — `exposure_mismatch`, `saturation_mismatch`, `flat_or_log_target`, `large_color_distribution_shift` (intentional synthetic target properties) |

### 4.2 Generation, validation and export at intensity 0.85

Validation sample count is capped at 120 000 pixels (`VALIDATION_MAX_SAMPLES`); tolerances are MAE ≤ 1.0 and P95 ≤ 2.0 8-bit levels.

| LUT size | Generate time | Export time | `.cube` size | Entries | Reload max abs diff | MAE (levels) | P95 (levels) | Max (levels) | Within tolerance |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 17 | 0.89 s | 0.03 s | 132 774 B | 4 913 | 5.0e-07 | 0.2779 | 0.5531 | 1.5002 | yes |
| 33 | 0.94 s | 0.18 s | 970 422 B | 35 937 | 5.0e-07 | 0.2571 | 0.4817 | 0.9845 | yes |
| 65 | 2.03 s | 1.49 s | 7 414 998 B | 274 625 | 5.0e-07 | 0.2546 | 0.4790 | 0.5576 | yes |

- Each export was re-read from disk and verified; the largest difference between the reloaded LUT and the in-memory LUT is the 6-decimal text-precision limit (5e-7).
- Re-reading the exported 33³ file and applying it to `preview_original` reproduces `preview_graded` with MAE 0.2571, P95 0.4817, max 0.9845 levels.
- Intensity 0 (17³) produces an exact identity model and LUT: preview pixels are bit-identical to the original; MAE 3.49e-16 (floating-point noise). Title: `ColorForge Look 0% 17`.
- Intensity path on this pair: mean |I50 − I0| = 6.52 levels, mean |I100 − I0| = 13.06 levels (ratio 0.50), i.e. linear visual interpolation from identity.
- Export line count/format verified in `tests/test_lut.py` and by the frozen EXE self-test, which writes, re-reads and applies a 17³ LUT (`max error 0.0000`).

### 4.3 Video

| Metric | Value |
| --- | --- |
| `probe_video(samples/demo_clip.mp4)` | 0.50 s; 480×270, 12.0 fps, 3.0 s, codec `h264` |
| `extract_frame(..., 1.5 s)` | 0.23 s; result note `demo_clip.mp4 @ 00:00:01.500`, 480×270×3 uint8 |
| Frozen EXE ffmpeg | `imageio-ffmpeg 0.8.2` bundled ffmpeg 9.0.2 runs from the unpacked `_MEI*` directory (`[OK  ] imageio-ffmpeg` in self-test report) |

---

## 5. Independent LUT interoperability evidence (ffmpeg `lut3d`)

DaVinci Resolve 21 Free is not installed in the build environment, so the exported `.cube` was additionally validated by an **independent 3D-LUT engine**: the bundled ffmpeg 9.0.2 `lut3d` filter, reading the actual exported file from disk and rendering raw RGB frames.

| Test | MAE (levels) | Max error | Agreement |
| --- | ---: | ---: | --- |
| Synthetic smooth non-trivial grade (mixer + tone + cross terms), 33³, 64×48 frame incl. noise/patch extremes (`test_lut.py::TestFfmpegLut3dInterop`) | 0.429 | 1 | 100 % of channels within 1 level; 57.1 % bit-exact |
| Engine-exported demo LUT (intensity 0.85, 33³) applied to `demo_target.png` preview by ffmpeg `lut3d` vs. app preview | 0.516 | 2 | P95 = 1.000 level; 48.4 % bit-exact; ≥ 99.99 % within 1 level |

ffmpeg's `lut3d` filter interpolates tetrahedrally by default while this application uses trilinear interpolation, so off-node samples can legitimately differ by one level (rarely two). The test therefore asserts MAE ≤ 1.0, max ≤ 2, and > 99 % of channels within 1 level rather than bit-exact equality. The agreement confirms the `.cube` header, size declaration, R-fastest row ordering and 0–1 domain are interpreted as intended by an external consumer.

---

## 6. Quality notes and findings

### 6.1 Issues found and disposition during QA

- **Product code:** no open functional defects. One compatibility edge case was identified during integration review and fixed earlier in `core/compatibility.py`: contrast comparison is skipped when both robust L* spreads are below 1.0, and the saturation comparison is skipped when both median chroma values are below 1.5, so identical solid-colour pairs are not falsely flagged as critical. Regression tests cover both rules.
- **v1.0 rebrand:** test expectations containing the old default LUT title were updated to `ColorForge Look` (`test_engine.py`, `test_lut.py`, `test_ui.py`). No behavioural code changed outside branding, resources, the About dialog, logging path/name, LUT title and the self-test/CLI additions.
- **v1.0 frozen build findings (resolved before final build):**
  - A windowed EXE has no console, so self-test output would be invisible to CI and users. Added `--report PATH` to mirror the report to UTF-8 text while keeping stdout when present.
  - The one-file PyInstaller bootloader runs the Tk window in a child process; `Start-Process` without `-Wait` or calling `CloseMainWindow()` on the bootloader PID observes no window. Local launch checks and the CI script poll/close the process that owns the main window handle, or use `Start-Process -Wait -PassThru` for the self-test. Verified on the real EXE (`window pid` separate from bootloader pid).
  - `--collect-all customtkinter` and `--collect-all imageio_ffmpeg` are required so CustomTkinter's JSON theme files and the bundled ffmpeg binary are present; `PIL._tkinter_finder` is added as a hidden import. The frozen self-test confirms both (`customtkinter 6.0.0`, ffmpeg 9.0.2, brand assets, Tk, LUT round-trip).
- **LUT / media / UI test history (v0.1):** earlier authoring-time expectation corrections (LUT `data[r,g,b]` indexing vs R-fastest file order, `identity_lut()` titled `"Identity"`, parser error line numbers, float32 rounding boundary, ffmpeg tetrahedral tolerance) are documented in `tests/` and remain covered.
- **Title sanitisation:** `generate` falls back to the branded default title when a custom title is blank or non-string, and strips characters outside the safe ASCII range; covered by `test_engine.py::TestGenerate::test_custom_title_is_used_and_sanitised`.

### 6.2 Warnings

The full runs emit 4–6 Python `ResourceWarning`s ("unclosed file") from inside `imageio_ffmpeg.read_frames` when deliberately corrupt/empty/non-video files are probed (test media and UI invalid-input tests); the count varies with garbage-collection timing (observed range 2–6 across runs). `probe_video` closes the generator it creates in a `finally` block; the leaked pipe objects originate in third-party generator cleanup on early ffmpeg failure. All affected tests pass and the warnings do not occur for valid video files. They are recorded here rather than hidden.

### 6.3 Determinism and isolation

- All synthetic test inputs are generated deterministically (`tests/helpers.py`); video tests use the bundled 3-second demo clip.
- UI tests create and destroy their own `MainWindow` (via `on_close`), withdraw the window to avoid focus stealing, and monkeypatch `messagebox.showerror` so failures never block on a modal dialog. Branding UI tests monkeypatch `webbrowser.open` so no browser is launched.
- Asynchronous UI tests pump real Tk events (`window.update()`) while worker threads run, with bounded timeouts and clear failure messages.
- Self-test never writes outside `tempfile.TemporaryDirectory` except the explicitly requested `--report` file.

---

## 7. Limitations and items not covered by automation

1. **DaVinci Resolve 21 Free is not installed** on the build machine. Importing the exported `.cube` into Resolve, applying it to a node and visually comparing the Resolve viewer against the app preview were **not executed**. Mitigation: strict `.cube` specification compliance, parser/writer round-trip tests, preview-vs-export verification, and independent ffmpeg `lut3d` application (§5). This remains the primary unverified external integration and must be confirmed manually on a machine with Resolve.
2. **GitHub Actions ran successfully for v1.0.0.** The repository was pushed to `github.com/abomoradcloud/colorforge` (initial delivery had git skipped at the author's request; it was pushed afterwards with approval). CI run `50879949737` passed all three jobs and Release run `50879978242` passed every step, publishing `v1.0.0`. The runner-built EXE (Python 3.13, 70,560,322 bytes, SHA-256 `1502e35b…606c28`) differs in size/hash from the local build (Python 3.15.2, 71,271,504 bytes, SHA-256 `1dfe8001…737e08`), as expected for PyInstaller across environments; each has its own matching `SHA256SUMS.txt`. On the runner the EXE was verified by the frozen self-test; the interactive window launch was verified only on the local build. See `docs/ci_cd.md` §6.
3. **The EXE is not code-signed.** Windows SmartScreen may warn on first run on other machines until the binary earns reputation or is signed with an Authenticode certificate. Hash verification against `SHA256SUMS.txt` is the documented workaround.
4. **Frozen GUI workflow beyond launch was not automated end-to-end.** The EXE's self-test (bundled Python/NumPy/Pillow/CustomTkinter/ffmpeg/assets/Tk/LUT pipeline) passed, the real window launched, responded and closed gracefully; the complete import → analyze → generate → export workflow is covered by the source test suite (`test_ui.py`, `test_engine.py`), not by UI automation against the frozen window.
5. **Real colour-managed display profiling** and Resolve's viewer rendering are out of scope; the app assumes sRGB/Rec.709 display-referred 8-bit input as documented.
6. **Log/HDR footage** is not decoded or converted; the app only warns (ICC profile, flat/Log-like image heuristic, HDR metadata in the video banner). Normalising to Rec.709 before applying the LUT remains the user's responsibility.
7. **Interactive mouse gestures** (dragging the viewer split handle, OS file-picker dialogs, physical window resize) are covered by direct handler/API invocation and real window construction, not by an automated GUI driver. The real application launch and graceful window close were verified manually via `run_windows.bat` and the frozen EXE (see `docs/release_checklist.md`).
8. **Performance figures** (§4) are single-machine measurements on this Windows 11 build host and will vary with CPU and storage. The frozen self-test took 38.42 s on its cold first run (bundle unpack and antivirus scan) and 7.31 s warm; window launch took 6.1–6.4 s. CI runner timings will differ.
9. **Scope by design (v1.0):** global colour transformation only — no masks, windows, qualifiers, grain, glow, halation or other spatial effects; no automatic Resolve node-graph changes.
10. The synthetic demo target is intentionally flat and neutral, so the compatibility panel reports `caution` with several warnings for the demo pair. This is expected and exercises the warning UI; it is not a test failure.
11. **Author profile facts are static.** They were extracted from the live ahmedmediaworkx.me site (December 2026) and stored in `branding.py`; the app does not fetch the website at runtime, so future portfolio changes require editing `branding.py` (and the README table).

---

## 8. Release gate summary

| Gate | Outcome |
| --- | --- |
| All automated tests pass in global environment (599/599) | Pass |
| All automated tests pass in clean `.venv` (599/599) | Pass |
| Byte-compilation of all shipped Python | Pass |
| No stubs, TODOs or placeholder handlers in `ai_colorist/` | Pass |
| No network/cloud/telemetry libraries in `ai_colorist/` | Pass |
| `python app.py --self-test` (source, branded output) | Pass |
| Real Windows launch via `run_windows.bat`, responsive window, graceful close logged (v0.1 scripts; `run_windows.bat --check` re-verified for v1.0) | Pass |
| Standalone EXE built by `build_exe.bat` / `tools/build_windows_exe.py` | Pass — 71,271,504 bytes, SHA-256 `1dfe8001…737e08` |
| Frozen EXE `--self-test --report` (exit 0, `Frozen build: True`, 9/9 checks OK) | Pass |
| Frozen EXE real launch: window `Abomorad ColorForge v1.0.0`, responding, graceful close, log normal | Pass |
| EXE version resource and icon embedded | Pass |
| Exported `.cube` verified by independent ffmpeg `lut3d` consumer | Pass |
| GitHub Actions CI and Release workflows executed on GitHub | Pass — CI run 50879949737 green (Tests 3.11/3.13, Build Windows EXE); Release run 50879978242 green, published v1.0.0 with EXE + `SHA256SUMS.txt` (release asset 70,560,322 bytes, SHA-256 `1502e35b…606c28`) |
| Manual import into DaVinci Resolve 21 Free | **Not verified** — Resolve not installed (documented limitation) |
| Archive `Abomorad_ColorForge_v1.0.0.zip` created, extracted to a clean temp folder, self-test/compile/tests run from the extracted copy | Pass (599/599 tests from extracted copy; archive digest recorded in sidecar `.sha256`, see `docs/release_checklist.md` §4) |

**Conclusion:** the v1.0.0 build is functionally complete and passes its full 599-test automated suite, byte-compilation, offline/local-only checks, standalone Windows EXE build, frozen EXE self-test, real-window launch and independent LUT-consumer checks; GitHub Actions CI and Release both passed and published v1.0.0. The only external integration not executed in this environment is the manual import into DaVinci Resolve 21 Free (Resolve not installed). The exported LUT is spec-compliant and independently verified, but should be spot-checked in Resolve before relying on it in a production session.
