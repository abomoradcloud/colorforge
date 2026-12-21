# Release Checklist — Abomorad ColorForge v1.0.0

**Product:** Abomorad ColorForge v1.0.0 — crafted by Ahmed Wael (Abomorad) · AhmedMediaWorkx · <https://ahmedmediaworkx.me>
**Release date:** 2026-12-21
**Local release artefacts:** `dist/ColorForge-v1.0.0-windows-x64.exe` + `dist/SHA256SUMS.txt`; source archive delivered beside the project (`Abomorad_ColorForge_v1.0.0.zip` with sidecar `.sha256`; final sizes/digests are in the delivery report because a digest cannot be embedded inside the file it describes)
**Build environment:** Windows 11 (10.0.26300), Python 3.15.2, Tk 9.0.4, numpy 2.5.5, Pillow 13.0.0, customtkinter 6.0.0, imageio-ffmpeg 0.8.2 (bundled ffmpeg 9.0.2), pytest 9.2.0, PyInstaller 6.22.3
**Status legend:** `[x]` verified in this build · `[ ]` not verified (reason stated in §5)

---

## 1. Source and contract completeness

- [x] All contract stubs replaced: no `NotImplementedError`, `TODO`, `FIXME` or `XXX` markers in `ai_colorist/`; no placeholder handlers (grep over shipped package returned no matches).
- [x] Shipped: `app.py`, `ai_colorist/**`, `assets/colorforge.ico`, `assets/colorforge.png`, `tests/**` (9 test modules + helpers/conftest), `docs/**` (architecture, color pipeline, testing report, release checklist, CI/CD), `tools/make_demo_assets.py`, `tools/make_brand_assets.py`, `tools/build_windows_exe.py`, `samples/**`, `.github/workflows/ci.yml`, `.github/workflows/release.yml`, `app.py` CLI (`--version`, `--self-test`, `--report`), `README.md`, `CHANGELOG.md`, `LICENSE` (MIT), `.gitignore`, `requirements.txt`, `requirements-dev.txt`, `requirements-build.txt`, `pytest.ini`, `setup_windows.bat`, `run_windows.bat`, `build_exe.bat`.
- [x] Interfaces match `docs/architecture.md` and module docstrings; `MainWindow`'s existing public surface is preserved and extended with `about_button` and `credit_button`.
- [x] No network, cloud or telemetry libraries in the application: grep over `ai_colorist/` for `requests`, `urllib`, `http.client`, `socket`, `aiohttp`, `httpx`, `sentry`, `openai`, `websocket`, `ftplib`, `smtplib` returned no matches. The only `telemetry` text is the "no telemetry" privacy sentence in the About dialog. `webbrowser` is used only to open links the user explicitly clicks (status-bar credit, About dialog links).
- [x] User-facing failures are `ColoristError` subclasses with actionable messages; UI worker exceptions are logged with stack trace and shown via status line + dialog, never a raw traceback.
- [x] Branding and credits: `ai_colorist/__init__.py` (`__version__ = "1.0.0"`, author/company/website), `utils/config.py` (single product identity, `ColorForge Look` default LUT title, `%LOCALAPPDATA%\ColorForge\logs\colorforge.log`), `branding.py` (profile facts summarised from ahmedmediaworkx.me, December 2026), `ui/about_dialog.py`, `utils/resources.py` (source + `sys._MEIPASS` resolution).

## 2. Automated quality gates

| Gate | Command | Result |
| --- | --- | --- |
| Byte-compile all sources, tests and tools | `python -m compileall -q ai_colorist app.py tools tests` | Pass (exit code 0) |
| Full test suite — global environment | `python -m pytest -q` | **599 passed, 0 failed, 0 skipped** in 127.98 s, exit code 0 (6 third-party `ResourceWarning`s) |
| Full test suite — clean project `.venv` | `.venv\Scripts\python.exe -m pytest -q` | **599 passed, 0 failed, 0 skipped** in 136.36 s, exit code 0 (4 third-party `ResourceWarning`s) |
| Stub / marker scan | grep `ai_colorist/` for `NotImplementedError`, `TODO`, `FIXME`, `XXX` | No matches |
| Network / telemetry library scan | grep `ai_colorist/` for network/cloud client identifiers | No matches (privacy copy only) |
| Source self-test | `python app.py --self-test` and `run_windows.bat --check` | Pass — Python 3.15.2, numpy 2.5.5, Pillow 13.0.0 (LittleCMS), customtkinter 6.0.0, imageio-ffmpeg 0.8.2 (ffmpeg 9.0.2), brand assets OK, Tk 9.0.4, LUT pipeline OK; title `Abomorad ColorForge v1.0.0` |
| Self-test report | `python app.py --self-test --report <file>` | Report mirrored to UTF-8 text; unit-tested in `tests/test_branding.py` |
| Windows EXE build | `build_exe.bat --nopause` (also `.venv\Scripts\python -m pip install -r requirements-build.txt` and `tools/build_windows_exe.py`) | Pass — exit code 0 in 68.6 s; PyInstaller 6.22.3, Python 3.15.2; `dist/ColorForge-v1.0.0-windows-x64.exe` = `dist/ColorForge.exe` = **71,271,504 bytes** |
| EXE checksum | `Get-FileHash ... -Algorithm SHA256` vs `dist/SHA256SUMS.txt` | Match — `1dfe8001215df52605549a44ae0b69ab31d6d17543109e2e8f3842c2bc737e08` |
| Frozen EXE self-test | `Start-Process dist\ColorForge-v1.0.0-windows-x64.exe --self-test --report <file>` | Exit code 0 (cold first run 38.42 s, warm 7.31 s); `Frozen build: True`; 9/9 checks OK; report ends `Self-test passed: Abomorad ColorForge is ready to launch.` |
| EXE version resource | PowerShell `(Get-Item exe).VersionInfo` | CompanyName `AhmedMediaWorkx`, ProductName `Abomorad ColorForge`, FileDescription `Abomorad ColorForge - Reference Look Transfer & 3D LUT Generator`, FileVersion/ProductVersion `1.0.0`, LegalCopyright `Copyright (c) 2026 Ahmed Wael (Abomorad) - AhmedMediaWorkx`, OriginalFilename `ColorForge.exe`, Comments `https://ahmedmediaworkx.me \| Ahmed Wael (Abomorad)` |
| Embedded icon | `System.Drawing.Icon.ExtractAssociatedIcon` | Icon extracted from EXE (32×32 shell view; source `.ico` contains 16–256 px) |

The only test-run warnings are `ResourceWarning: unclosed file` messages from third-party `imageio_ffmpeg` generator cleanup when deliberately corrupt video inputs are probed; counts vary with GC timing (2–6 observed). They are documented in `docs/testing_report.md` §6.2. No test failed or was skipped.

## 3. Functional definition of done

| Capability | Evidence | Status |
| --- | --- | --- |
| Application launches on Windows (source) | `run_windows.bat` launched a real `pythonw.exe` window; for v1.0 the window title is `Abomorad ColorForge v1.0.0` and the header/status bar carry the author credit; `run_windows.bat --check` and `app.py --self-test` passed; window title/credit asserted in `tests/test_branding.py::TestBrandedWindow`. | [x] |
| Application launches on Windows (standalone EXE) | `Start-Process dist\ColorForge-v1.0.0-windows-x64.exe`: window `Abomorad ColorForge v1.0.0` appeared in 6.1 s on the final build (6.4 s on the prior build; child process owning the window handle; responding = True); `CloseMainWindow()` closed it gracefully; bootloader and child exited; log at `%LOCALAPPDATA%\ColorForge\logs\colorforge.log` recorded `Starting Abomorad ColorForge v1.0.0 … frozen=True` and `Application closed normally`; no leftover `ColorForge*` processes. | [x] |
| Branding, author profile and About credits | `tests/test_branding.py` (15 tests): identity/version consistency, author/company/website/email, site-derived profile facts, branded LUT title (`ColorForge Look`), log dir, `sys._MEIPASS` resource resolution, icon/PNG validity, `--version`, `--self-test --report`, Windows version metadata helpers; real About dialog opens from the header About button, shows profile/stats/highlights/links/credits, links open the right URLs, reuses one dialog, closes and reopens. Screenshot-reviewed main window and About dialog during development. | [x] |
| Reference image import | `tests/test_media.py::TestLoadImageBasics/ModesAndWarnings/Errors` (formats, modes, warnings, corrupt/unsupported inputs); `tests/test_ui.py::TestSyncLoading` (real window load, badges/labels, warnings, error propagation). | [x] |
| Target image import | Same media tests; `tests/test_ui.py::TestSyncLoading::test_load_target_clears_video_state`; engine tests with independent reference/target inputs. | [x] |
| Video probe and frame extraction at timestamp | `tests/test_media.py::TestProbeVideo`, `TestExtractFrame`, `TestHdrDetection`, timestamp parse/format tests; `tests/test_ui.py::TestSyncVideo`, `TestAsyncWorkers::test_async_extract_frame_worker`; `tests/test_engine.py::TestDemoAssetsEndToEnd::test_demo_frame_pipeline`. Demo clip: 480×270, 12 fps, 3.0 s, h264; probe 0.50 s, extract 0.23 s; frozen EXE self-test launches bundled ffmpeg 9.0.2 OK. | [x] |
| Reference and target analysis | `tests/test_color_analysis.py` (31 tests); `tests/test_ui.py::TestSyncAnalysisAndGenerate`; `tests/test_engine.py::TestGradingSessionState` (caching/invalidation). Demo `analyze_all()` 1.494 s. | [x] |
| Compatibility warnings shown | `tests/test_compatibility.py` (35 tests incl. identical solid-colour and low-spread skip rules); `tests/test_ui.py` (panel receives compatibility report); demo pair reports `caution` with 4 findings. | [x] |
| Robust global colour transfer works | `tests/test_color_transfer.py` (57 tests); `tests/test_engine.py::TestGenerate::test_look_moves_target_towards_reference`. Demo MAE 0.25–0.28 levels / P95 0.48–0.55 levels across sizes. | [x] |
| Intensity control works (preview + LUT) | `tests/test_color_transfer.py`; `tests/test_engine.py::TestGenerate::test_zero_intensity_is_exact_identity_end_to_end`, `test_intensity_is_monotonic_between_identity_and_full`; `tests/test_ui.py::TestControls`, `TestSyncAnalysisAndGenerate::test_reset_controls_regenerates_with_defaults`. Intensity 0 is bit-identical preview + identity LUT. | [x] |
| Before / after / split preview works | `tests/test_ui.py::TestPreviewComposition` (pixel-level before/after selection, split left=before / right=after with 2 px accent divider, slider cache invalidation, extremes, single image, clear); `TestControls` mode switching; live-window screenshot inspection during build. | [x] |
| LUT sizes 17, 33, 65 export | `tests/test_lut.py` (154 tests); `tests/test_engine.py::TestGenerate::test_all_supported_sizes_validate_within_tolerance`, `TestExport`; demo exports: 132 774 B / 970 422 B / 7 414 998 B, verified from disk. Frozen EXE self-test round-trips a 17³ `.cube` (max error 0.0000). | [x] |
| Exported `.cube` passes validation and independent parsing | `validate_lut`, `write_cube`, `parse_cube_text`, `read_cube_file`, `validate_cube_file` tests; export performs atomic write + re-read + comparison; independent ffmpeg 9.0.2 `lut3d` consumer applied the exported LUT (33³ synthetic: MAE 0.429 / max 1 level; exported demo LUT vs preview: MAE 0.516 / P95 1.000 / max 2 levels, tetrahedral-vs-trilinear difference). | [x] |
| Preview vs LUT consistency | `LUTPreviewComparison` (MAE ≤ 1.0, P95 ≤ 2.0 levels, 120 000-sample cap) asserted in `test_engine.py` and `test_lut.py`; measured demo MAE 0.25–0.28 / P95 0.48–0.55; reloaded exported 33³ cube vs preview MAE 0.257 / P95 0.482. | [x] |
| UI remains responsive | `tests/test_ui.py::TestAsyncWorkers`: worker thread completion marshalled on main thread, busy locks and disabled buttons, second job refused while busy, changes during generation coalesce to one queued regeneration with latest values, error dialogs and recovery, cancelled export, graceful close with late callbacks ignored. | [x] |
| Processing stays local | No network library imports in `ai_colorist/` (grep); bundled ffmpeg only; logs written locally; About/profile data is static constants with no runtime fetch; verified by code review and grep. | [x] |

## 4. Packaging and archive verification

### 4.1 Standalone Windows EXE

- [x] Built with PyInstaller 6.22.3 (`--onefile --windowed --name ColorForge --icon assets/colorforge.ico`, bundled `assets/`, `--collect-all customtkinter`, `--collect-all imageio_ffmpeg`, hidden import `PIL._tkinter_finder`, generated `VSVersionInfo` with version 1.0.0).
- [x] `dist/ColorForge-v1.0.0-windows-x64.exe` (release asset name) and `dist/ColorForge.exe` are byte-identical, **71,271,504 bytes**, SHA-256 `1dfe8001215df52605549a44ae0b69ab31d6d17543109e2e8f3842c2bc737e08`; `dist/SHA256SUMS.txt` contains that digest + two spaces + filename. PyInstaller rebuilds are not byte-reproducible across runs on this host, so the checksum file generated with the final binary is authoritative.
- [x] Frozen EXE self-test passed (exit 0, `Frozen build: True`, ffmpeg, brand assets, Tk display, 17³ LUT round-trip).
- [x] Frozen EXE real launch, visible window title `Abomorad ColorForge v1.0.0`, graceful close, normal log, no leftover processes.
- [x] VersionInfo resource verified (company/product/description/version/copyright/original filename/comments) and icon extractable.
- [ ] EXE code-signed — not done (no certificate in this environment); SmartScreen reputation warning expected until signed. Documented in README and `docs/ci_cd.md` §6.

### 4.2 Source archive

- [x] Archive created beside the project as `Abomorad_ColorForge_v1.0.0.zip` containing the top-level `Abomorad_ColorForge/` folder; SHA-256 in sidecar `Abomorad_ColorForge_v1.0.0.zip.sha256`.
- [x] Excluded: `.venv/`, `build/`, `dist/`, `__pycache__/`, `*.pyc`/`*.pyo`/`*.pyd`, `.pytest_cache/`, `.mypy_cache/`, `.ruff_cache/`, `.git/`, logs, `*.spec`, `*.tmp`/`*.bak`, temp files and local user data. Archive entry scan confirms no excluded directories or suffixes.
- [x] Zip integrity checked with `zipfile.ZipFile.testzip()` (no corrupt entries); archive byte size, entry count and SHA-256 are recorded in the delivery report and sidecar; the sidecar digest was recomputed after packaging to confirm it matches.
- [x] Archive extracted to a fresh temporary directory and verified from the extracted copy: no excluded directories/files present; `python app.py --self-test` passed; byte-compilation passed; the full test suite passed from the extracted copy (`python -m pytest -q`: **599 passed, 0 failed, 0 skipped**).
- [x] The EXE + `SHA256SUMS.txt` are separate release assets (not inside the source archive); the GitHub Release workflow attaches both when a version tag is pushed.

## 4.3 GitHub repository, Actions and Release (pushed 2026-12-21)

- [x] Repository: **<https://github.com/abomoradcloud/colorforge>** (public, default branch `main`, remote `origin`); initial commit `64704bbee911f2decff399019c28943f319a9d36` — `Abomorad ColorForge v1.0.0` (67 tracked files, `build/`, `dist/`, `.venv/`, caches ignored).
- [x] Annotated tag `v1.0.0` (tag object `3c4d3c1d86d78fe9892e56273ad88ad8333121af`) pushed and verified by the workflow against `ai_colorist.__version__ = 1.0.0`.
- [x] **CI run [`50879949737`](https://github.com/abomoradcloud/colorforge/actions/runs/50879949737)** — `success`: `Tests (Python 3.11)` success, `Tests (Python 3.13)` success, `Build Windows EXE` success (PyInstaller build, frozen EXE `--self-test --report` assertions, artifact upload).
- [x] **Release run [`50879978242`](https://github.com/abomoradcloud/colorforge/actions/runs/50879978242)** — `success`: single job `Build & publish v1.0.0`, every step green (tag/version check, install, byte-compile, tests, EXE build, frozen self-test, `gh release create`).
- [x] **GitHub Release [`v1.0.0`](https://github.com/abomoradcloud/colorforge/releases/tag/v1.0.0)** — `Abomorad ColorForge v1.0.0`, published `2026-12-21T19:26:53Z`, not draft or prerelease:
  - `ColorForge-v1.0.0-windows-x64.exe` — **70,560,322 bytes**, SHA-256 `1502e35b99379a89af0f978ed173f8236536065c1a4d68172927f6b487606c28` (GitHub asset digest and `SHA256SUMS.txt` agree).
  - `SHA256SUMS.txt` — 101 bytes.
- Note: the runner-built EXE (Python 3.13 on `windows-latest`) is not byte-identical to the local EXE in §4.1 (Python 3.15.2); each binary has its own matching `SHA256SUMS.txt`. The runner verified the release EXE with the frozen self-test; the interactive window launch was verified on the local build.

## 5. Known limitations / not verified in this environment

- **Ubuntu/other-OS runtime, DaVinci Resolve 21 Free import** remain outside the Windows runner coverage; DaVinci Resolve 21 Free is not installed in the build environment, so manually importing and applying the exported `.cube` inside Resolve could not be executed. Mitigation: strict `.cube` spec compliance, internal parser/writer round-trip, and independent verification with ffmpeg's `lut3d` filter (see §3 and `docs/testing_report.md` §5). This remains the one external integration to spot-check on a machine with Resolve.
- **EXE signing:** the local and GitHub-built EXEs are unsigned; SmartScreen reputation warnings are expected until signed. See §4.1.
- **GitHub release GUI launch:** the release workflow runs the frozen EXE `--self-test --report` (all 9 checks + `Frozen build: True`) on the runner, not an interactive desktop session; real-window launch, responsiveness and graceful close were verified on the local build (§3).
- **Frozen GUI end-to-end automation:** the frozen EXE was verified by self-test, version resource, real launch, responding window and graceful close; the full interactive workflow is covered by the source UI tests, not by a frozen-window GUI driver.
- Visual appearance was inspected via automated window construction, the real launched window and screenshot review of the main window and About dialog; interactive mouse dragging of the viewer split handle and OS file-picker dialogs was exercised through handlers/API and monkeypatched dialogs rather than a physical GUI automation driver.
- Log/HDR footage is not decoded by design; the app warns (ICC profile, flat/Log-like heuristic, HDR banner) and requires the user to normalise to Rec.709/sRGB before applying the LUT.
- v1.0 is intentionally global colour only: no masks, windows, qualifiers, grain, glow, halation or other spatial effects, and no automatic Resolve node-graph changes.
- Performance figures are from this Windows 11 build machine and will vary with hardware. Profile facts are static (extracted from ahmedmediaworkx.me in December 2026); later portfolio changes need a `branding.py` edit.

## 6. Sign-off

- QA & Testing: automated suite (599/599), branding/About-dialog tests, frozen EXE self-test and launch, independent LUT interoperability, metrics and limitations documented in `docs/testing_report.md` — **passed with the Resolve manual-import limitation above**.
- Integration & Release: rebrand, EXE packaging, archive and extracted-copy verification complete; GitHub repository pushed, **CI run 50879949737 green**, **Release run 50879978242 green**, GitHub Release **v1.0.0** published with EXE + `SHA256SUMS.txt` — **approved and shipped**.
- Author credit: **Ahmed Wael (Abomorad) · AhmedMediaWorkx · https://ahmedmediaworkx.me**
- Date: 2026-12-21
