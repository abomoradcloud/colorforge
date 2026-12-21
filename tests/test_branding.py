"""Branding, credits, About dialog, self-test CLI and Windows build metadata tests."""

from __future__ import annotations

import importlib.util
import time
import tkinter as tk
from pathlib import Path

import pytest
from PIL import Image

import app as app_module
from ai_colorist import (
    __author__,
    __company__,
    __version__,
    __website__,
    branding,
)
from ai_colorist.core.color_engine import build_lut_title
from ai_colorist.utils import config, resources

APP_DIR = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# Identity, credits and profile facts
# ---------------------------------------------------------------------------
class TestIdentityAndCredits:
    def test_version_is_consistent_everywhere(self):
        assert __version__ == config.APP_VERSION == "1.0.0"
        assert config.APP_TITLE == f"{config.APP_NAME} v{config.APP_VERSION}"
        assert config.APP_NAME == "Abomorad ColorForge"
        assert config.APP_SHORT_NAME == "ColorForge"
        assert config.EXE_NAME == "ColorForge"
        assert config.APP_USER_MODEL_ID == "AhmedMediaWorkx.AbmoradColorForge"

    def test_author_company_and_website(self):
        assert __author__ == config.APP_AUTHOR == "Ahmed Wael (Abomorad)"
        assert __company__ == config.APP_COMPANY == "AhmedMediaWorkx"
        assert __website__ == config.APP_WEBSITE == "https://ahmedmediaworkx.me"
        assert config.APP_WEBSITE_DISPLAY == "ahmedmediaworkx.me"
        assert config.APP_CREDIT == "Ahmed Wael (Abomorad) \u00b7 AhmedMediaWorkx"
        assert config.APP_CREDIT_LINE == (
            "Crafted by Ahmed Wael (Abomorad) \u00b7 ahmedmediaworkx.me"
        )
        assert config.APP_EMAIL == "ahmedmediaworkx.freelance@gmail.com"

    def test_profile_facts_summarised_from_the_site(self):
        assert branding.AUTHOR == config.APP_AUTHOR
        assert branding.AUTHOR_NAME == "Ahmed Wael"
        assert branding.AUTHOR_ALIAS == "Abomorad"
        assert branding.ROLE == "Video Editor & Media Producer"
        assert branding.COMPANY == "AhmedMediaWorkx"
        assert branding.EXPERIENCE_YEARS == "8+"
        assert "8+ years" in branding.TAGLINE
        assert "8+ years" in branding.BIO
        assert "AhmedMediaWorkx" in branding.BIO
        assert len(branding.HIGHLIGHTS) == 4
        assert len(branding.STATS) == 4
        assert ("8+", "Years of cinematic editing") in branding.STATS
        assert "Color Grading" in branding.SERVICES
        assert "DaVinci Resolve" in branding.TOOLS
        assert branding.WHATSAPP_URL == "https://wa.me/201128763737"
        assert branding.PROFILE_SOURCE.startswith("Profile details summarised from ahmedmediaworkx.me")
        socials = dict(branding.SOCIALS)
        assert set(socials) == {"YouTube", "Instagram", "TikTok", "LinkedIn"}
        assert all(url.startswith("https://") for url in socials.values())
        assert "ahmedmediaworkx" in socials["YouTube"]
        credits = dict(branding.THIRD_PARTY_CREDITS)
        assert {"Python", "NumPy", "Pillow", "CustomTkinter", "imageio-ffmpeg / FFmpeg"} <= set(credits)

    def test_default_lut_title_is_branded(self):
        assert config.DEFAULT_LUT_TITLE == "ColorForge Look"
        assert build_lut_title(0.0, 17) == "ColorForge Look 0% 17"
        assert build_lut_title(0.85, 33) == "ColorForge Look 85% 33"
        assert build_lut_title(1.0, 65) == "ColorForge Look 100% 65"


# ---------------------------------------------------------------------------
# Local paths & bundle resources
# ---------------------------------------------------------------------------
class TestPathsAndResources:
    def test_default_log_dir_uses_branded_local_app_data(self, tmp_path, monkeypatch):
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        assert config.default_log_dir() == tmp_path / "ColorForge" / "logs"
        assert config.LOG_FILE_NAME == "colorforge.log"
        assert config.LOGO_APP_DIR == "ColorForge"

    def test_default_log_dir_falls_back_to_home(self, monkeypatch):
        monkeypatch.delenv("LOCALAPPDATA", raising=False)
        assert config.default_log_dir() == Path.home() / ".colorforge" / "logs"

    def test_resource_path_supports_pyinstaller_bundle(self, tmp_path, monkeypatch):
        monkeypatch.setattr(resources.sys, "_MEIPASS", str(tmp_path), raising=False)
        assert resources.resource_path("assets", "colorforge.ico") == tmp_path / "assets" / "colorforge.ico"
        assert resources.brand_icon_path() == tmp_path / "assets" / "colorforge.ico"
        assert resources.brand_logo_path() == tmp_path / "assets" / "colorforge.png"

    def test_brand_assets_exist_and_are_valid(self):
        icon = resources.brand_icon_path()
        logo = resources.brand_logo_path()
        assert icon.is_file() and icon.suffix == ".ico"
        assert logo.is_file() and logo.suffix == ".png"
        with Image.open(icon) as ico:
            assert ico.format == "ICO"
            assert ico.size == (256, 256)
            assert ico.ico.sizes() >= {(16, 16), (32, 32), (48, 48), (256, 256)}
        with Image.open(logo) as png:
            assert png.format == "PNG"
            assert png.size == (256, 256)
            assert "A" in png.getbands()


# ---------------------------------------------------------------------------
# CLI: --version, --self-test and --report
# ---------------------------------------------------------------------------
class TestCli:
    def test_version_flag_prints_title_and_credit(self, capsys):
        assert app_module.main(["--version"]) == 0
        out = capsys.readouterr().out
        assert "Abomorad ColorForge v1.0.0 (1.0.0)" in out
        assert "Ahmed Wael (Abomorad) \u00b7 AhmedMediaWorkx | https://ahmedmediaworkx.me" in out

    def test_self_test_writes_report(self, tmp_path, capsys):
        report = tmp_path / "reports" / "self-test.txt"
        assert app_module.run_self_test(report) == 0
        text = report.read_text(encoding="utf-8")
        assert text == capsys.readouterr().out
        assert "Abomorad ColorForge v1.0.0 self-test" in text
        assert "Ahmed Wael (Abomorad) \u00b7 AhmedMediaWorkx | https://ahmedmediaworkx.me" in text
        assert "[OK  ] Brand assets: colorforge.ico" in text
        assert "[OK  ] Look pipeline:" in text
        assert "[FAIL]" not in text
        assert "Self-test passed: Abomorad ColorForge is ready to launch." in text

    def test_report_without_self_test_is_rejected(self, capsys):
        with pytest.raises(SystemExit) as exc:
            app_module.main(["--report", "unused.txt"])
        assert exc.value.code == 2
        assert "--report can only be used together with --self-test" in capsys.readouterr().err


# ---------------------------------------------------------------------------
# Windows EXE build metadata (pure helpers, no PyInstaller required)
# ---------------------------------------------------------------------------
def _load_build_script():
    path = APP_DIR / "tools" / "build_windows_exe.py"
    spec = importlib.util.spec_from_file_location("colorforge_build_windows_exe", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestWindowsBuildMetadata:
    def test_windows_version_tuple(self):
        builder = _load_build_script()
        assert builder.windows_version_tuple("1.0.0") == (1, 0, 0, 0)
        assert builder.windows_version_tuple("1.2.3.4") == (1, 2, 3, 4)
        assert builder.windows_version_tuple("2.10.1") == (2, 10, 1, 0)
        for bad in ("", "v1.0.0", "1.2.x", "1.2.3.4.5"):
            with pytest.raises(ValueError):
                builder.windows_version_tuple(bad)

    def test_version_info_embeds_product_and_credits(self):
        builder = _load_build_script()
        text = builder.version_info_text(__version__)
        assert "filevers=(1, 0, 0, 0)" in text
        assert "prodvers=(1, 0, 0, 0)" in text
        for expected in (
            "'CompanyName', 'AhmedMediaWorkx'",
            "'ProductName', 'Abomorad ColorForge'",
            "'FileDescription', 'Abomorad ColorForge - Reference Look Transfer & 3D LUT Generator'",
            "'LegalCopyright', 'Copyright (c) 2026 Ahmed Wael (Abomorad) - AhmedMediaWorkx'",
            "'OriginalFilename', 'ColorForge.exe'",
            "'FileVersion', '1.0.0'",
            "'ProductVersion', '1.0.0'",
            "https://ahmedmediaworkx.me",
        ):
            assert expected in text
        compile(text, "windows_version_info.txt", "exec")


# ---------------------------------------------------------------------------
# GUI: title, credit link and About dialog
# ---------------------------------------------------------------------------
ctk = pytest.importorskip("customtkinter")
from ai_colorist.ui.about_dialog import AboutDialog  # noqa: E402
from ai_colorist.ui.main_window import MainWindow  # noqa: E402


def _pump(window, predicate, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            window.update()
        except tk.TclError:
            break
        if predicate():
            return
        time.sleep(0.01)
    assert predicate(), "Timed out waiting for the Tk event loop"


@pytest.fixture()
def window():
    try:
        win = MainWindow()
    except tk.TclError as exc:  # pragma: no cover - headless CI only
        pytest.skip(f"Tk display unavailable: {exc}")
    win.withdraw()
    win.update_idletasks()
    try:
        yield win
    finally:
        try:
            win.on_close()
        except Exception:  # pragma: no cover - teardown best effort
            pass


class TestBrandedWindow:
    def test_window_title_and_credit_button(self, window, monkeypatch):
        opened: list[str] = []
        monkeypatch.setattr("webbrowser.open", lambda url, new=0, autoraise=True: opened.append(url) or True)
        assert window.title() == config.APP_TITLE == "Abomorad ColorForge v1.0.0"
        assert window.credit_button.cget("text") == config.APP_CREDIT_LINE
        window.credit_button.invoke()
        assert opened == ["https://ahmedmediaworkx.me"]

    def test_about_dialog_shows_credits_links_and_closes(self, window, monkeypatch):
        opened: list[str] = []
        monkeypatch.setattr("webbrowser.open", lambda url, new=0, autoraise=True: opened.append(url) or True)

        window.about_button.invoke()
        _pump(window, lambda: isinstance(window._about_dialog, AboutDialog))
        dialog = window._about_dialog
        assert dialog is not None
        assert dialog.title() == "About Abomorad ColorForge"
        assert dialog.master is window

        # Re-clicking About while open raises the same dialog instead of duplicating it.
        window.about_button.invoke()
        assert window._about_dialog is dialog

        texts = dialog.collect_texts()
        joined = "\n".join(texts)
        assert "Abomorad ColorForge" in joined
        assert "Abomorad ColorForge v1.0.0 \u00b7 ahmedmediaworkx.me" in joined
        assert "Ahmed Wael (Abomorad) \u00b7 AhmedMediaWorkx" in joined
        assert "Video Editor & Media Producer" in joined
        assert "8+ years" in joined
        assert "Founder, AhmedMediaWorkx" in joined
        assert "THIRD-PARTY CREDITS" in joined
        assert "CustomTkinter" in joined and "imageio-ffmpeg / FFmpeg" in joined
        assert set(dialog.link_buttons) >= {"website", "email", "whatsapp", "youtube", "instagram", "tiktok", "linkedin"}

        dialog.link_buttons["website"].invoke()
        dialog.link_buttons["youtube"].invoke()
        dialog.link_buttons["email"].invoke()
        assert opened == [
            "https://ahmedmediaworkx.me",
            "https://www.youtube.com/@ahmedmediaworkx",
            "mailto:ahmedmediaworkx.freelance@gmail.com",
        ]

        dialog.close_button.invoke()
        _pump(window, lambda: window._about_dialog is None)
        assert window._about_dialog is None

        # It can be reopened after closing.
        window.about_button.invoke()
        _pump(window, lambda: isinstance(window._about_dialog, AboutDialog))
        reopened = window._about_dialog
        assert reopened is not None and reopened is not dialog
        reopened.close()
        _pump(window, lambda: window._about_dialog is None)
