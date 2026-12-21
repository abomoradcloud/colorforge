"""Session-wide fixtures for the Abomorad ColorForge test-suite."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def project_root() -> Path:
    return Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def samples_dir(project_root: Path) -> Path:
    directory = project_root / "samples"
    if not directory.is_dir():
        pytest.skip("samples/ directory is missing (run tools/make_demo_assets.py)")
    return directory


@pytest.fixture(scope="session")
def demo_reference_path(samples_dir: Path) -> Path:
    path = samples_dir / "demo_reference.png"
    if not path.is_file():
        pytest.skip("samples/demo_reference.png is missing")
    return path


@pytest.fixture(scope="session")
def demo_target_path(samples_dir: Path) -> Path:
    path = samples_dir / "demo_target.png"
    if not path.is_file():
        pytest.skip("samples/demo_target.png is missing")
    return path


@pytest.fixture(scope="session")
def demo_video_path(samples_dir: Path) -> Path:
    path = samples_dir / "demo_clip.mp4"
    if not path.is_file():
        pytest.skip("samples/demo_clip.mp4 is missing")
    return path
