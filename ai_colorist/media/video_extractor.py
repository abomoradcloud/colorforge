"""Video probing and still-frame extraction using the bundled ffmpeg binary.

``imageio-ffmpeg`` ships a static ffmpeg executable inside the wheel, so frame
extraction works fully offline without a system ffmpeg installation.  Decoded
frames are returned as ordinary :class:`LoadedImage` objects (sRGB-encoded
8-bit RGB, as produced by ffmpeg's default YUV -> RGB conversion).
"""

from __future__ import annotations

import io
import math
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import imageio_ffmpeg
import numpy as np
from PIL import Image

from ai_colorist.media.image_loader import LoadedImage
from ai_colorist.utils.errors import (
    FrameExtractionError,
    VideoLoadError,
    VideoTimestampError,
)
from ai_colorist.utils.logging import get_logger

_LOGGER = get_logger(__name__)

_CREATE_NO_WINDOW = (
    getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
)

_INT_FIELD_RE = re.compile(r"[0-9]+")
_SECONDS_FIELD_RE = re.compile(r"[0-9]+(?:\.[0-9]+)?")

_HDR_PATTERN = re.compile(r"\b(bt2020\w*|smpte2084|arib-std-b67|hlg|hdr10|pq)\b")
_HDR_WARNING = (
    "Video looks like HDR / wide-gamut footage; frames are decoded to 8-bit "
    "sRGB. Convert HDR or Log footage to Rec.709 before applying the LUT."
)


@dataclass(frozen=True)
class VideoInfo:
    """Basic metadata of a video file."""

    path: Path
    duration_seconds: float
    fps: float
    width: int
    height: int
    codec: str
    warnings: tuple[str, ...] = ()


def _invalid_timestamp(text: str, reason: str | None = None) -> VideoTimestampError:
    """Build a consistent, actionable timestamp error."""
    if reason:
        message = f"Invalid timestamp {text!r}: {reason}."
    else:
        message = f"Invalid timestamp {text!r}."
    return VideoTimestampError(
        f"{message} Use seconds (12.5), MM:SS or HH:MM:SS."
    )


def _parse_int_field(part: str, original: str) -> int:
    try:
        return int(part)
    except (TypeError, ValueError, OverflowError) as exc:
        raise _invalid_timestamp(original, "the value is too large") from exc


def parse_timestamp(text: str) -> float:
    """Parse a user-entered timestamp into seconds.

    Accepted forms (whitespace around the input is ignored):

    * ``"12.5"`` or ``"12"`` (seconds)
    * ``"MM:SS"`` / ``"MM:SS.mmm"``
    * ``"HH:MM:SS"`` / ``"HH:MM:SS.mmm"``

    Rejects empty text, signs, non-numeric text, ``nan``/``inf``, more than
    three colon-separated parts, and minute/second fields >= 60.  Raises
    :class:`VideoTimestampError` with an actionable message.
    """
    if not isinstance(text, str):
        raise VideoTimestampError(
            f"Invalid timestamp: expected text, got {type(text).__name__}. "
            "Use seconds (12.5), MM:SS or HH:MM:SS."
        )

    stripped = text.strip()
    if not stripped:
        raise _invalid_timestamp(stripped, "it is empty")
    if stripped[0] in "+-":
        raise _invalid_timestamp(stripped, "signs are not allowed")

    parts = stripped.split(":")
    if len(parts) > 3:
        raise _invalid_timestamp(stripped, "too many ':' separated fields")
    if any(part == "" for part in parts):
        raise _invalid_timestamp(stripped, "a field is empty")

    last = parts[-1]
    if _SECONDS_FIELD_RE.fullmatch(last) is None:
        if "." in last:
            raise _invalid_timestamp(
                stripped,
                "the last field must be digits with an optional decimal part "
                "(for example 1.5)",
            )
        raise _invalid_timestamp(
            stripped, "only digits, ':' and one decimal point are allowed"
        )

    for part in parts[:-1]:
        if _INT_FIELD_RE.fullmatch(part) is None:
            if "." in part:
                raise _invalid_timestamp(
                    stripped,
                    "fractional seconds are only allowed in the last field",
                )
            raise _invalid_timestamp(
                stripped, "hours and minutes must be whole numbers"
            )

    try:
        seconds = float(last)
    except (TypeError, ValueError, OverflowError) as exc:
        raise _invalid_timestamp(stripped, "the value is too large") from exc

    if len(parts) == 1:
        value = seconds
    elif len(parts) == 2:
        # With two fields the first one counts total minutes, so "60:00" is a
        # valid 60-minute timestamp while "1:60" is not (seconds must be < 60).
        minutes = _parse_int_field(parts[0], stripped)
        if seconds >= 60.0:
            raise _invalid_timestamp(stripped, "seconds must be less than 60")
        value = minutes * 60.0 + seconds
    else:
        hours = _parse_int_field(parts[0], stripped)
        minutes = _parse_int_field(parts[1], stripped)
        if minutes >= 60:
            raise _invalid_timestamp(stripped, "minutes must be less than 60")
        if seconds >= 60.0:
            raise _invalid_timestamp(stripped, "seconds must be less than 60")
        value = hours * 3600.0 + minutes * 60.0 + seconds

    if not math.isfinite(value):
        raise _invalid_timestamp(stripped, "the value is too large")
    return float(value)


def format_timestamp(seconds: float) -> str:
    """Format seconds as ``HH:MM:SS.mmm`` (e.g. ``00:00:01.500``)."""
    try:
        value = float(seconds)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(
            f"Timestamp seconds must be a finite non-negative number, got {seconds!r}."
        ) from exc
    if not math.isfinite(value) or value < 0:
        raise ValueError(
            f"Timestamp seconds must be a finite non-negative number, got {seconds!r}."
        )

    total_ms = int(round(value * 1000.0))
    hours = total_ms // 3_600_000
    minutes = (total_ms // 60_000) % 60
    whole_seconds = (total_ms // 1000) % 60
    milliseconds = total_ms % 1000
    return f"{hours:02d}:{minutes:02d}:{whole_seconds:02d}.{milliseconds:03d}"


def _hdr_warnings(path: Path) -> tuple[str, ...]:
    """Return an HDR/wide-gamut warning when ffmpeg's banner mentions HDR.

    This is a best-effort probe: every failure (missing binary, timeout,
    unreadable file) simply produces no warning.
    """
    try:
        command = [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-hide_banner",
            "-i",
            str(path),
        ]
        completed = subprocess.run(
            command,
            capture_output=True,
            timeout=10,
            stdin=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
        )
        stderr = completed.stderr or b""
        if isinstance(stderr, (bytes, bytearray)):
            text = bytes(stderr).decode("utf-8", errors="replace")
        else:  # pragma: no cover - subprocess always returns bytes here
            text = str(stderr)
        if _HDR_PATTERN.search(text.lower()):
            return (_HDR_WARNING,)
    except Exception as exc:
        _LOGGER.debug("HDR probe failed for %s: %s", path, exc)
    return ()


def probe_video(path: str | Path) -> VideoInfo:
    """Probe a video file and return its metadata.

    * Missing files, unreadable/corrupt files and non-video inputs raise
      :class:`VideoLoadError`.
    * Uses ``imageio_ffmpeg.read_frames`` to obtain duration / fps / size /
      codec without decoding the whole file (the underlying ffmpeg process is
      always terminated).
    * Adds a warning when the video stream looks like HDR / wide gamut
      (bt2020, PQ/smpte2084, HLG/arib-std-b67), detected by scanning ffmpeg's
      ``-i`` banner output (best effort, never fatal).
    """
    path = Path(path)

    if not path.exists():
        raise VideoLoadError(f"Video file not found: {path}")
    if not path.is_file():
        raise VideoLoadError(f"Video path is not a file: {path}")

    generator = None
    try:
        generator = imageio_ffmpeg.read_frames(str(path))
        meta = next(generator)
    except StopIteration as exc:
        raise VideoLoadError(
            f"Could not read video '{path.name}': the file does not contain a "
            "readable video stream."
        ) from exc
    except Exception as exc:
        _LOGGER.warning("Could not read video metadata for %s: %s", path, exc)
        raise VideoLoadError(
            f"Could not read video '{path.name}'. The file may be unsupported or "
            "corrupt, or it may not contain a video stream."
        ) from exc
    finally:
        if generator is not None:
            try:
                generator.close()
            except Exception:
                _LOGGER.debug(
                    "Failed to close the video reader for %s", path, exc_info=True
                )

    if not isinstance(meta, dict):
        raise VideoLoadError(
            f"Could not read video '{path.name}': the decoder returned unexpected "
            "metadata."
        )

    raw_duration = meta.get("duration")
    try:
        duration = float(raw_duration) if raw_duration is not None else float("nan")
    except (TypeError, ValueError, OverflowError):
        duration = float("nan")
    if not math.isfinite(duration) or duration <= 0:
        raise VideoLoadError(
            f"Could not determine duration of video '{path.name}'. The file may be "
            "corrupt or use an unsupported container."
        )

    raw_fps = meta.get("fps")
    try:
        fps = float(raw_fps) if raw_fps is not None else 0.0
    except (TypeError, ValueError, OverflowError):
        fps = 0.0
    if not math.isfinite(fps) or fps <= 0:
        fps = 0.0

    raw_size = meta.get("size")
    if not isinstance(raw_size, (tuple, list)) or len(raw_size) != 2:
        raise VideoLoadError(
            f"Could not determine the frame size of video '{path.name}'. The file "
            "may be corrupt or use an unsupported video stream."
        )
    try:
        width = int(raw_size[0])
        height = int(raw_size[1])
    except (TypeError, ValueError, OverflowError) as exc:
        raise VideoLoadError(
            f"Could not determine the frame size of video '{path.name}'. The file "
            "may be corrupt or use an unsupported video stream."
        ) from exc
    if width <= 0 or height <= 0:
        raise VideoLoadError(
            f"Could not determine the frame size of video '{path.name}'. The file "
            "may be corrupt or use an unsupported video stream."
        )

    raw_codec = meta.get("codec")
    codec = str(raw_codec).strip() if raw_codec else "unknown"
    if not codec:
        codec = "unknown"

    warning_messages = _hdr_warnings(path)
    info = VideoInfo(
        path=Path(path),
        duration_seconds=float(duration),
        fps=float(fps),
        width=width,
        height=height,
        codec=codec,
        warnings=tuple(warning_messages),
    )
    _LOGGER.info(
        "Probed video %s: duration=%.3fs, fps=%.3f, size=%dx%d, codec=%s, warnings=%d",
        path,
        info.duration_seconds,
        info.fps,
        info.width,
        info.height,
        info.codec,
        len(info.warnings),
    )
    return info


def _stderr_tail(stderr: bytes | bytearray | str | None, limit: int = 300) -> str:
    if stderr is None:
        return ""
    if isinstance(stderr, (bytes, bytearray)):
        text = bytes(stderr).decode("utf-8", errors="replace")
    else:
        text = str(stderr)
    compact = " ".join(text.split())
    if len(compact) > limit:
        compact = compact[-limit:]
    return compact


def extract_frame(
    path: str | Path,
    timestamp_seconds: float,
    *,
    info: VideoInfo | None = None,
) -> LoadedImage:
    """Decode the frame at ``timestamp_seconds`` and return it as a :class:`LoadedImage`.

    * ``timestamp_seconds`` must be finite and >= 0, otherwise
      :class:`VideoTimestampError`.
    * Uses ``info`` when supplied, otherwise calls :func:`probe_video`.
    * A timestamp at or beyond the video duration raises
      :class:`FrameExtractionError` mentioning the duration.
    * Spawns the bundled ffmpeg (no console window on Windows, no stdin,
      timeout enforced) to seek and write one PNG frame to stdout; an empty or
      failed decode raises :class:`FrameExtractionError` with ffmpeg's message
      where available, and a missing video raises :class:`VideoLoadError`.
    * Result: ``source_kind="video_frame"``, ``source_format="VIDEO FRAME"``,
      ``source_note=f"{file name} @ {format_timestamp(timestamp_seconds)}"``,
      ``warnings=info.warnings``.
    """
    path = Path(path)

    if not path.exists():
        raise VideoLoadError(f"Video file not found: {path}")
    if not path.is_file():
        raise VideoLoadError(f"Video path is not a file: {path}")

    try:
        timestamp = float(timestamp_seconds)
    except (TypeError, ValueError, OverflowError) as exc:
        raise VideoTimestampError(
            f"Invalid timestamp {timestamp_seconds!r}: it must be a finite number "
            "of seconds (0 or greater)."
        ) from exc
    if not math.isfinite(timestamp) or timestamp < 0:
        raise VideoTimestampError(
            f"Invalid timestamp {timestamp_seconds!r}: it must be a finite number "
            "of seconds (0 or greater)."
        )

    if info is None:
        info = probe_video(path)

    if timestamp >= info.duration_seconds:
        raise FrameExtractionError(
            f"Timestamp {format_timestamp(timestamp)} is at or beyond the end of "
            f"the video (duration {format_timestamp(info.duration_seconds)})."
        )

    seek = round(timestamp, 3)
    try:
        ffmpeg_executable = imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise FrameExtractionError(
            "The bundled ffmpeg executable could not be located. Reinstall the "
            "application or the imageio-ffmpeg package."
        ) from exc

    command = [
        ffmpeg_executable,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-ss",
        f"{seek:.3f}",
        "-i",
        str(path),
        "-frames:v",
        "1",
        "-f",
        "image2pipe",
        "-vcodec",
        "png",
        "-",
    ]
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            timeout=45,
            stdin=subprocess.DEVNULL,
            creationflags=_CREATE_NO_WINDOW,
        )
    except subprocess.TimeoutExpired as exc:
        raise FrameExtractionError(
            f"Extracting a frame at {format_timestamp(timestamp)} from "
            f"'{path.name}' timed out. Try a shorter video or a different timestamp."
        ) from exc
    except (FileNotFoundError, OSError) as exc:
        raise FrameExtractionError(
            f"Could not run the bundled ffmpeg to extract a frame from "
            f"'{path.name}': {exc}"
        ) from exc

    stdout = completed.stdout or b""
    if completed.returncode != 0 or not stdout:
        tail = _stderr_tail(completed.stderr)
        if tail:
            reason = tail
        else:
            reason = (
                f"ffmpeg exited with code {completed.returncode} and returned no "
                "frame data"
            )
        raise FrameExtractionError(
            f"Could not extract a frame at {format_timestamp(timestamp)} from "
            f"'{path.name}': {reason}"
        )

    try:
        with Image.open(io.BytesIO(stdout)) as frame_image:
            rgb_image = frame_image.convert("RGB")
            rgb = np.asarray(rgb_image, dtype=np.uint8)
    except Exception as exc:
        raise FrameExtractionError(
            f"The frame extracted at {format_timestamp(timestamp)} from "
            f"'{path.name}' could not be decoded as an image: {exc}"
        ) from exc

    if rgb.ndim != 3 or rgb.shape[2] != 3 or rgb.shape[0] <= 0 or rgb.shape[1] <= 0:
        raise FrameExtractionError(
            f"The frame extracted at {format_timestamp(timestamp)} from "
            f"'{path.name}' has an unexpected shape {rgb.shape!r}."
        )
    rgb = np.array(rgb, dtype=np.uint8, order="C", copy=True)
    height, width = int(rgb.shape[0]), int(rgb.shape[1])

    try:
        file_size = int(path.stat().st_size)
    except OSError:
        file_size = 0

    frame = LoadedImage(
        rgb=rgb,
        width=width,
        height=height,
        source_path=path,
        source_format="VIDEO FRAME",
        file_size_bytes=file_size,
        original_mode="RGB",
        has_alpha=False,
        icc_profile_name=None,
        warnings=tuple(info.warnings or ()),
        source_kind="video_frame",
        source_note=f"{path.name} @ {format_timestamp(timestamp)}",
    )
    _LOGGER.info(
        "Extracted video frame from %s at %s (%dx%d)",
        path,
        format_timestamp(timestamp),
        width,
        height,
    )
    return frame
