# CI/CD — Abomorad ColorForge

**Workflow files:** `.github/workflows/ci.yml` (continuous integration) and `.github/workflows/release.yml` (release delivery)
**Runner:** GitHub-hosted `windows-latest` (64-bit Windows)
**Verification status:** executed successfully on GitHub for v1.0.0 on 2026-12-21 — **CI run [`50879949737`](https://github.com/abomoradcloud/colorforge/actions/runs/50879949737) green** (all jobs/steps) and **Release run [`50879978242`](https://github.com/abomoradcloud/colorforge/actions/runs/50879978242) green**, publishing [`v1.0.0`](https://github.com/abomoradcloud/colorforge/releases/tag/v1.0.0). See §5 and §6 for the evidence.

---

## 1. Pipeline overview

```text
push / PR to main ──► ci.yml
                      ├─ tests (Python 3.11)   ─┐
                      ├─ tests (Python 3.13)   ─┴─► build-windows-exe ─► artifact: EXE + SHA256SUMS.txt
                      └─ workflow_dispatch ────────► same pipeline

push tag v*.*.* ────► release.yml
                      ├─ tag == ai_colorist.__version__ ?
                      ├─ byte-compile + full pytest suite
                      ├─ build EXE (PyInstaller one-file, windowed)
                      ├─ frozen EXE --self-test --report (must be healthy)
                      └─ GitHub Release (EXE + SHA256SUMS.txt + generated notes)
```

No repository secrets are required. The release job uses the automatically provided `GITHUB_TOKEN` through the `gh` CLI, with `permissions: contents: write` declared in the workflow.

---

## 2. `ci.yml` — continuous integration

**Triggers:** `push` to `main`, `pull_request` targeting `main`, manual `workflow_dispatch`.
**Permissions:** `contents: read` only. **Concurrency:** one run per ref, cancel in progress.

### Job `tests` — matrix `python-version: ["3.11", "3.13"]`

1. `actions/checkout@v4`
2. `actions/setup-python@v5` with pip cache keyed on `requirements.txt` and `requirements-dev.txt`
3. `python -m pip install --upgrade pip` and `python -m pip install -r requirements-dev.txt`
4. `python -m compileall -q app.py ai_colorist tools tests`
5. `python app.py --self-test`
6. `python -m pytest -q`

`fail-fast: false` means both Python versions report independently.

### Job `build-windows-exe` — needs `tests`

1. Checkout and Python 3.13 with pip cache keyed on `requirements-build.txt`
2. `python -m pip install -r requirements-build.txt` (adds PyInstaller 6)
3. `python tools/build_windows_exe.py` → `dist/ColorForge.exe`, `dist/ColorForge-v1.0.0-windows-x64.exe`, `dist/SHA256SUMS.txt`
4. Run the release EXE with `--self-test --report <temp file>` through `Start-Process -Wait -PassThru` (required for a GUI-subsystem EXE) and assert:
   - the report file exists, exit code is `0`;
   - the report contains `Frozen build: True` (proves the frozen bundle is under test);
   - the report contains `Self-test passed`.
5. `actions/upload-artifact@v4` uploads `dist/ColorForge-v*-windows-x64.exe` and `dist/SHA256SUMS.txt` as `ColorForge-<sha>-windows-x64` (14-day retention).

---

## 3. `release.yml` — tag-triggered GitHub Release

**Trigger:** pushing a tag matching `v*.*.*` (for example `v1.0.0`).
**Permissions:** `contents: write`. **Concurrency:** one per tag, never cancel in progress.

1. **Checkout** and **Python 3.13** with pip cache keyed on all three requirements files.
2. **Verify tag matches package version**
   ```powershell
   $version = python -c "import ai_colorist; print(ai_colorist.__version__)"
   $expected = "${{ github.ref_name }}".TrimStart("v")
   if ($version -ne $expected) { throw "..." }
   ```
   The job stops before building if `v1.0.1` is pushed while `ai_colorist/__init__.py` still says `1.0.0` (and `config.APP_VERSION`, the window title and EXE version all derive from that single value).
3. Install `requirements-dev.txt` + `requirements-build.txt`, byte-compile, run the full pytest suite.
4. Build the EXE with `python tools/build_windows_exe.py`.
5. Run the frozen EXE self-test with `--report`, requiring exit code 0, `Frozen build: True` and `Self-test passed`.
6. **Publish the GitHub Release** with the pre-installed `gh` CLI (`GH_TOKEN: ${{ github.token }}`):
   - if release `v1.0.0` does not exist:
     `gh release create v1.0.0 <exe> dist/SHA256SUMS.txt --title "Abomorad ColorForge v1.0.0" --generate-notes --verify-tag`
   - if it already exists (workflow re-run): `gh release upload v1.0.0 <exe> dist/SHA256SUMS.txt --clobber`
   - fails the job if `gh` returns a non-zero exit code.
7. The SHA-256 line is appended to the workflow step summary.

**Release assets:** `ColorForge-v1.0.0-windows-x64.exe` and `SHA256SUMS.txt`, whose single line has the form

```text
1dfe8001215df52605549a44ae0b69ab31d6d17543109e2e8f3842c2bc737e08  ColorForge-v1.0.0-windows-x64.exe
```

(hash of the local build described in `README.md` and `docs/release_checklist.md`; a GitHub rebuild is deterministic in inputs but byte-level reproducibility across PyInstaller bootloader/build environments is not guaranteed, so `SHA256SUMS.txt` is always generated from the actual uploaded binary).

---

## 4. Release procedure (when git is enabled)

```bat
:: 1. Pre-flight locally (optional but recommended)
setup_windows.bat --dev
.venv\Scripts\python -m compileall -q app.py ai_colorist tools tests
.venv\Scripts\python app.py --self-test
.venv\Scripts\python -m pytest -q
build_exe.bat --nopause

:: 2. Update the version in ONE place, then CHANGELOG.md
::    ai_colorist\__init__.py  ->  __version__ = "1.0.0"

:: 3. Commit, tag, push
git init -b main
git add .
git commit -m "Abomorad ColorForge v1.0.0"
git remote add origin https://github.com/<account>/<repository>.git
git push -u origin main
git tag v1.0.0
git push origin v1.0.0
```

Pushing the tag is the only action needed to produce the release. Watch the run at **Actions → Release**. When it is green, the release appears at **Releases** with the EXE and checksum attached.

A later version is the same flow with the version bumped in `ai_colorist/__init__.py` (for example `1.1.0`), a new `CHANGELOG.md` entry, and tag `v1.1.0`. Never move a published tag; create a new patch version instead.

---

## 5. Local equivalents of every CI step

Every command the workflows run was executed locally on 2026-12-21 against this source tree:

| Workflow step | Local equivalent | Result |
| --- | --- | --- |
| Byte-compile | `python -m compileall -q ai_colorist app.py tools tests` | exit 0 |
| Source self-test | `python app.py --self-test` | all checks OK, exit 0 |
| Test suite | `python -m pytest -q` (global) and `.venv\Scripts\python.exe -m pytest -q` | 599 passed, 0 failed, 0 skipped (both) |
| Install build deps | `.venv\Scripts\python -m pip install -r requirements-build.txt` | PyInstaller 6.22.3 installed |
| Build EXE | `build_exe.bat --nopause` / `.venv\Scripts\python tools\build_windows_exe.py` | exit code 0; `dist/ColorForge-v1.0.0-windows-x64.exe`, 71,271,504 bytes |
| Frozen EXE self-test | `Start-Process ... --self-test --report <file>` | exit 0, `Frozen build: True`, `Self-test passed` in report |
| Real EXE launch | `Start-Process dist\ColorForge-v1.0.0-windows-x64.exe`, wait for window, `CloseMainWindow()` | window `Abomorad ColorForge v1.0.0` appeared in 6.1 s, responding, closed gracefully, log normal, no leftover processes |
| Version resource | PowerShell `(Get-Item exe).VersionInfo` | CompanyName `AhmedMediaWorkx`, ProductName `Abomorad ColorForge`, FileVersion/ProductVersion `1.0.0` |
| Checksum | `Get-FileHash ... -Algorithm SHA256` vs `dist/SHA256SUMS.txt` | match (`1dfe8001…737e08`) |
| Release publish | `gh release create/upload` (workflow `release.yml` on runner) | **executed** — Release run 50879978242 published `v1.0.0` with the EXE + `SHA256SUMS.txt`; asset digests verified via GitHub API |

`docs/testing_report.md` records the full results and `docs/release_checklist.md` the release sign-off.

---

## 6. GitHub execution results (2026-12-21)

The repository was pushed to **<https://github.com/abomoradcloud/colorforge>** (public, default branch `main`):

- **Commit `64704bbee911f2decff399019c28943f319a9d36`** — `Abomorad ColorForge v1.0.0` on `main`.
- **Annotated tag `v1.0.0`** (tag object `3c4d3c1d86d78fe9892e56273ad88ad8333121af`) pointing at `64704bb`.
- **CI run [`50879949737`](https://github.com/abomoradcloud/colorforge/actions/runs/50879949737)** — `success`:
  - `Tests (Python 3.11)` — success, every step (checkout, setup, install, byte-compile, source self-test, pytest).
  - `Tests (Python 3.13)` — success, every step.
  - `Build Windows EXE` — success, every step (install build deps, `tools/build_windows_exe.py`, frozen EXE self-test with report assertions, artifact upload).
- **Release run [`50879978242`](https://github.com/abomoradcloud/colorforge/actions/runs/50879978242)** — `success`:
  - single job `Build & publish v1.0.0`, every step succeeded: tag/version match, install, byte-compile, pytest, EXE build, frozen EXE self-test, `gh release create` publish.
- **Published release:** <https://github.com/abomoradcloud/colorforge/releases/tag/v1.0.0> (`Abomorad ColorForge v1.0.0`, published 2026-12-21T19:26:53Z, not draft/prerelease):

  | Asset | Size | SHA-256 (GitHub API `digest` and `SHA256SUMS.txt`) |
  | --- | ---: | --- |
  | `ColorForge-v1.0.0-windows-x64.exe` | 70,560,322 bytes | `1502e35b99379a89af0f978ed173f8236536065c1a4d68172927f6b487606c28` |
  | `SHA256SUMS.txt` | 101 bytes | file digest `f0cf39b8cbb95089064a94afa1fbdd0ded9621e553d32fd97f3a08ba1e896b41`; its line matches the EXE digest above |

- **Environment difference:** the runner built the EXE with Python 3.13 on `windows-latest` (70,560,322 bytes), while the local build used Python 3.15.2 on Windows 11 (71,271,504 bytes, SHA-256 `1dfe8001…737e08`). PyInstaller output is not byte-reproducible across environments, so each binary is accompanied by its own `SHA256SUMS.txt`; the release asset hash is the one above. The frozen EXE self-test passed on the runner; the interactive real-window launch check was performed on the local build.

**Remaining caveats:** the EXE is not code-signed (SmartScreen reputation warning expected); if an organisation read-only token policy is applied later, allow `contents: write` as described in §7. The tests jobs succeeded; the workflow logs were not inspected line-by-line for the number of Tk tests skipped, though the documented `pytest.skip` guard remains in place if a runner ever lacks a desktop session.

---

## 7. Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| Release job fails at "Verify tag matches package version" | Tag and `ai_colorist/__init__.py` (`__version__`) differ. Bump the version, commit, delete the bad tag locally and remotely, re-tag. |
| Release job fails at "Self-test the built EXE" with exit code ≠ 0 | Open the printed report. Common causes: missing asset in the bundle, antivirus blocking the one-file unpack, or ffmpeg missing (`--collect-all imageio_ffmpeg`). Run `python tools/build_windows_exe.py` locally and inspect `--self-test --report`. |
| `gh release create` fails with 403/404 | Check repository permissions: the workflow needs `contents: write` and Actions enabled; ensure the tag was pushed to the repository that owns the workflow. |
| `gh release view` / existing release | The workflow calls `gh release upload --clobber` when the release exists, so re-running a failed release job is safe. |
| CI artifact missing | The build job uploads `dist/ColorForge-v*-windows-x64.exe` and `dist/SHA256SUMS.txt`; a failing self-test step prevents upload by design. |
| UI tests skipped on CI | Look for `Tk display unavailable` in the pytest summary; the runner had no desktop session. The rest of the suite and the EXE build/self-test still validate the product. |
| Build slow on CI | PyInstaller one-file packaging takes roughly 1–2 minutes on `windows-latest`; the first EXE launch adds ~10–40 s while the bundle unpacks to the temporary folder. Both are normal. |
