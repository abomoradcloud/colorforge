# CI/CD — Abomorad ColorForge

**Workflow files:** `.github/workflows/ci.yml` (continuous integration) and `.github/workflows/release.yml` (release delivery)
**Runner:** GitHub-hosted `windows-latest` (64-bit Windows)
**Verification status in this delivery:** workflows are written, YAML-validated and their steps were executed locally with the same commands and tools; **they have not yet run on GitHub** because git/GitHub operations were intentionally skipped for this delivery. See §6.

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
| Release publish | `gh release create/upload` | **not executed** — no GitHub repository was created or pushed |

`docs/testing_report.md` records the full results and `docs/release_checklist.md` the release sign-off.

---

## 6. Not yet verified on GitHub

- The workflows have not been executed by GitHub Actions, because this delivery intentionally skipped `git init`, commits, pushes, repository creation and releases at the author's request. The YAML is parsed/validated and the scripts inside the `run:` steps were exercised locally.
- GitHub-hosted runners are ephemeral Windows VMs. The UI tests construct real Tk windows; on `windows-latest` the interactive desktop session normally allows this. If a future runner image restricts desktop access, `tests/test_ui.py` and the two window tests in `tests/test_branding.py` call `pytest.skip("Tk display unavailable: …")` rather than fail; the frozen EXE self-test also checks `Tk display`. Watch the first CI run for skipped UI tests.
- If your organisation restricts `GITHUB_TOKEN` to read-only by default, the workflow-level `permissions: contents: write` still applies unless an organisation policy overrides it; in that case allow write for this repository under **Settings → Actions → General → Workflow permissions**.
- The EXE is not code-signed. Windows SmartScreen reputation is earned over downloads; for signed releases add a code-signing step (for example `signtool` with a certificate stored in repository secrets) before the release publish step.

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
