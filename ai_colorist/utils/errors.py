"""User-facing error hierarchy.

Every exception in this module derives from :class:`ColoristError` and carries a
message that is safe to display directly to the user (no stack traces, no raw
library jargon).  Technical detail belongs in the log, not in the message.
"""

from __future__ import annotations


class ColoristError(Exception):
    """Base class for all expected, user-facing failures."""

    def __init__(self, message: str, *, details: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details

    def __str__(self) -> str:  # pragma: no cover - trivial
        return self.message


class ImageLoadError(ColoristError):
    """An image file is missing, unreadable, unsupported or invalid."""


class VideoLoadError(ColoristError):
    """A video file is missing, unreadable or cannot be probed."""


class VideoTimestampError(ColoristError):
    """A user supplied timestamp is malformed or outside the video."""


class FrameExtractionError(VideoLoadError):
    """A video frame could not be decoded at the requested timestamp."""


class AnalysisError(ColoristError):
    """An image could not be analysed (invalid pixel data)."""


class PipelineError(ColoristError):
    """The grading pipeline was invoked with missing or invalid inputs."""


class LUTGenerationError(ColoristError):
    """A LUT could not be generated from the supplied transform or size."""


class LUTExportError(ColoristError):
    """A generated LUT could not be written to disk."""


class LUTValidationError(ColoristError):
    """A LUT object or ``.cube`` file failed validation."""
