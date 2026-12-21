"""Tests for image loading/normalisation and video probing/frame extraction."""

from __future__ import annotations

import math
from pathlib import Path
from types import SimpleNamespace

import imageio_ffmpeg
import numpy as np
import pytest
from PIL import Image, ImageCms

from ai_colorist.media import image_loader, video_extractor
from ai_colorist.media.image_loader import LoadedImage, load_image
from ai_colorist.media.video_extractor import (
    VideoInfo,
    extract_frame,
    format_timestamp,
    parse_timestamp,
    probe_video,
)
from ai_colorist.utils.errors import (
    FrameExtractionError,
    ImageLoadError,
    VideoLoadError,
    VideoTimestampError,
)
from helpers import make_image, save_rgb


@pytest.fixture(scope="module")
def rgb_image() -> np.ndarray:
    return make_image(64, 48, mode="colorful")


@pytest.fixture(scope="module")
def png_path(tmp_path_factory, rgb_image) -> Path:
    return save_rgb(tmp_path_factory.mktemp("images") / "sample.png", rgb_image)


# ---------------------------------------------------------------------------
# Image loader: successful loads and field metadata
# ---------------------------------------------------------------------------
class TestLoadImageBasics:
    def test_load_png_fields_and_pixels(self, png_path, rgb_image):
        loaded = load_image(png_path)
        assert isinstance(loaded, LoadedImage)
        assert loaded.rgb.shape == (48, 64, 3)
        assert loaded.rgb.dtype == np.uint8
        assert loaded.rgb.flags.c_contiguous and loaded.rgb.flags.owndata
        np.testing.assert_array_equal(loaded.rgb, rgb_image)
        assert (loaded.width, loaded.height) == (64, 48)
        assert loaded.source_path == png_path
        assert loaded.display_name == "sample.png"
        assert loaded.source_format == "PNG"
        assert loaded.file_size_bytes == png_path.stat().st_size
        assert loaded.original_mode == "RGB"
        assert loaded.has_alpha is False
        assert loaded.icc_profile_name is None
        assert loaded.warnings == ()
        assert loaded.source_kind == "image"
        assert loaded.source_note == ""

    def test_accepts_string_path(self, png_path):
        assert load_image(str(png_path)).width == 64

    def test_rgb_array_is_independent_of_file_and_pillow_cache(self, png_path, rgb_image):
        first = load_image(png_path)
        second = load_image(png_path)
        assert first.rgb is not second.rgb
        first.rgb[0, 0] = [1, 2, 3]
        np.testing.assert_array_equal(second.rgb, rgb_image)

    def test_preview_rgb_no_op_when_small(self, png_path, rgb_image):
        loaded = load_image(png_path)
        preview = loaded.preview_rgb(1280)
        np.testing.assert_array_equal(preview, rgb_image)
        assert preview is loaded.rgb  # resize helper returns the array unchanged when it fits

    def test_preview_rgb_downscales_to_max_dim(self, tmp_path):
        big = make_image(400, 200, mode="warm")
        path = save_rgb(tmp_path / "big.png", big)
        loaded = load_image(path)
        preview = loaded.preview_rgb(100)
        assert preview.shape == (50, 100, 3)
        assert preview.dtype == np.uint8
        # The full-resolution image is retained untouched.
        assert loaded.rgb.shape == (200, 400, 3)
        np.testing.assert_array_equal(loaded.rgb, big)

    @pytest.mark.parametrize(
        "suffix,format_name,kwargs,lossless",
        [
            (".png", "PNG", {}, True),
            (".bmp", "BMP", {}, True),
            (".tif", "TIFF", {}, True),
            (".tiff", "TIFF", {}, True),
            (".webp", "WEBP", {"lossless": True}, True),
            (".jpg", "JPEG", {"quality": 95}, False),
            (".jpeg", "JPEG", {"quality": 95}, False),
        ],
    )
    def test_supported_formats(self, tmp_path, rgb_image, suffix, format_name, kwargs, lossless):
        path = tmp_path / f"picture{suffix}"
        Image.fromarray(rgb_image, mode="RGB").save(path, **kwargs)
        loaded = load_image(path)
        assert loaded.source_format == format_name
        assert loaded.original_mode == "RGB"
        assert (loaded.width, loaded.height) == (64, 48)
        assert loaded.warnings == ()
        assert loaded.has_alpha is False
        diff = np.abs(loaded.rgb.astype(int) - rgb_image.astype(int))
        if lossless:
            np.testing.assert_array_equal(loaded.rgb, rgb_image)
        else:
            assert float(diff.mean()) < 4.0
            assert int(diff.max()) <= 40

    def test_uppercase_extension_is_accepted(self, tmp_path, rgb_image):
        path = tmp_path / "PHOTO.PNG"
        Image.fromarray(rgb_image).save(path, format="PNG")
        loaded = load_image(path)
        assert loaded.source_format == "PNG"


class TestLoadImageModesAndWarnings:
    def test_rgba_drops_alpha_with_warning(self, tmp_path):
        rgba = np.zeros((10, 12, 4), dtype=np.uint8)
        rgba[..., :3] = (10, 20, 30)
        rgba[..., 3] = 0  # fully transparent: RGB values must still be kept
        rgba[5:, :, 3] = 255
        path = tmp_path / "alpha.png"
        Image.fromarray(rgba, mode="RGBA").save(path)
        loaded = load_image(path)
        assert loaded.original_mode == "RGBA"
        assert loaded.has_alpha is True
        assert loaded.rgb.shape == (10, 12, 3)
        np.testing.assert_array_equal(loaded.rgb, np.broadcast_to(np.array([10, 20, 30], dtype=np.uint8), (10, 12, 3)))
        assert len(loaded.warnings) == 1
        assert "alpha channel was dropped" in loaded.warnings[0]

    def test_la_drops_alpha_with_warning(self, tmp_path):
        path = tmp_path / "gray_alpha.png"
        Image.new("LA", (6, 4), (100, 128)).save(path)
        loaded = load_image(path)
        assert loaded.original_mode == "LA"
        assert loaded.has_alpha is True
        np.testing.assert_array_equal(loaded.rgb, np.full((4, 6, 3), 100, dtype=np.uint8))
        assert len(loaded.warnings) == 1 and "alpha channel was dropped" in loaded.warnings[0]

    def test_grayscale_l_and_one_bit(self, tmp_path):
        la_path = tmp_path / "l.png"
        Image.new("L", (5, 3), 77).save(la_path)
        loaded = load_image(la_path)
        assert loaded.original_mode == "L"
        assert loaded.has_alpha is False and loaded.warnings == ()
        np.testing.assert_array_equal(loaded.rgb, np.full((3, 5, 3), 77, dtype=np.uint8))

        one_path = tmp_path / "one.png"
        Image.new("1", (5, 3), 1).save(one_path)
        loaded = load_image(one_path)
        assert loaded.original_mode == "1"
        assert loaded.warnings == ()
        np.testing.assert_array_equal(loaded.rgb, np.full((3, 5, 3), 255, dtype=np.uint8))

    def test_palette_without_and_with_transparency(self, tmp_path):
        palette = [255, 0, 0, 0, 255, 0] + [0] * 762
        plain = Image.new("P", (8, 8), 0)
        plain.putpalette(palette)
        plain_path = tmp_path / "plain_p.png"
        plain.save(plain_path)
        loaded = load_image(plain_path)
        assert loaded.original_mode == "P"
        assert loaded.has_alpha is False and loaded.warnings == ()
        np.testing.assert_array_equal(loaded.rgb[0, 0], [255, 0, 0])

        transparent = Image.new("P", (8, 8), 0)
        transparent.putpalette(palette)
        trans_path = tmp_path / "transparent_p.png"
        transparent.save(trans_path, transparency=0)
        loaded = load_image(trans_path)
        assert loaded.original_mode == "P"
        assert loaded.has_alpha is True
        assert len(loaded.warnings) == 1
        assert "palette image contains transparency" in loaded.warnings[0]

    def test_cmyk_converted_with_warning(self, tmp_path):
        path = tmp_path / "cmyk.tif"
        Image.new("CMYK", (8, 8), (0, 255, 255, 0)).save(path)
        loaded = load_image(path)
        assert loaded.original_mode == "CMYK"
        assert loaded.source_format == "TIFF"
        assert loaded.has_alpha is False
        assert len(loaded.warnings) == 1 and "CMYK" in loaded.warnings[0]
        np.testing.assert_array_equal(loaded.rgb[0, 0], [255, 0, 0])

    def test_16bit_grayscale_scaled_with_warning(self, tmp_path):
        values = np.linspace(0, 65535, 64).astype(np.uint16).reshape(8, 8)
        path = tmp_path / "g16.png"
        Image.fromarray(values).save(path)
        loaded = load_image(path)
        assert loaded.original_mode == "I;16"
        assert loaded.has_alpha is False
        assert len(loaded.warnings) == 1
        assert "16-bit grayscale" in loaded.warnings[0] and "scaled to 8-bit RGB" in loaded.warnings[0]
        expected = np.rint(values.astype(np.float64) * 255.0 / 65535.0).astype(np.uint8)
        np.testing.assert_array_equal(loaded.rgb[..., 0], expected)
        np.testing.assert_array_equal(loaded.rgb[..., 0], loaded.rgb[..., 1])
        np.testing.assert_array_equal(loaded.rgb[..., 0], loaded.rgb[..., 2])
        assert loaded.rgb[0, 0, 0] == 0 and loaded.rgb[-1, -1, 0] == 255

    def test_32bit_integer_grayscale_scaled_with_warning(self, tmp_path):
        path = tmp_path / "g32.tif"
        Image.fromarray(np.array([[0, 32768, 65535, 100000]], dtype=np.int32)).save(path)
        loaded = load_image(path)
        assert loaded.original_mode == "I"
        assert len(loaded.warnings) == 1 and "32-bit grayscale" in loaded.warnings[0]
        np.testing.assert_array_equal(loaded.rgb[0, :, 0], [0, 128, 255, 255])

    def test_float_mode_is_rejected(self, tmp_path):
        path = tmp_path / "float.tif"
        Image.fromarray(np.ones((4, 4), dtype=np.float32)).save(path)
        with pytest.raises(ImageLoadError, match="floating-point image"):
            load_image(path)

    def test_multipage_tiff_uses_first_frame_with_warning(self, tmp_path):
        first = Image.new("RGB", (8, 8), (255, 0, 0))
        second = Image.new("RGB", (8, 8), (0, 255, 0))
        path = tmp_path / "multi.tif"
        first.save(path, save_all=True, append_images=[second])
        loaded = load_image(path)
        assert loaded.warnings == ("File contains 2 frames; only the first frame is used.",)
        np.testing.assert_array_equal(loaded.rgb, np.full((8, 8, 3), [255, 0, 0], dtype=np.uint8))

    def test_animated_webp_uses_first_frame_with_warning(self, tmp_path):
        first = Image.new("RGB", (8, 8), (255, 0, 0))
        second = Image.new("RGB", (8, 8), (0, 0, 255))
        path = tmp_path / "anim.webp"
        first.save(path, save_all=True, append_images=[second], duration=100, loop=0)
        loaded = load_image(path)
        assert loaded.source_format == "WEBP"
        assert loaded.warnings == ("File contains 2 frames; only the first frame is used.",)
        assert loaded.rgb[0, 0, 0] > 200 and loaded.rgb[0, 0, 2] < 60

    def test_exif_orientation_is_applied(self, tmp_path):
        # 20 high x 40 wide source: left half red, right half blue. Orientation 6
        # means "rotate 90 degrees clockwise" -> 40 high x 20 wide, red on top.
        source = np.zeros((20, 40, 3), dtype=np.uint8)
        source[:, :20] = (255, 0, 0)
        source[:, 20:] = (0, 0, 255)
        exif = Image.Exif()
        exif[0x0112] = 6
        path = tmp_path / "rotated.jpg"
        Image.fromarray(source, mode="RGB").save(path, exif=exif, quality=100, subsampling=0)
        loaded = load_image(path)
        assert (loaded.width, loaded.height) == (20, 40)
        assert loaded.rgb.shape == (40, 20, 3)
        top = loaded.rgb[0].astype(int)
        bottom = loaded.rgb[-1].astype(int)
        assert top[:, 0].mean() > 200 and top[:, 2].mean() < 60
        assert bottom[:, 2].mean() > 200 and bottom[:, 0].mean() < 60

    def test_icc_profile_handling(self, tmp_path):
        if ImageCms is None:
            pytest.skip("Pillow was built without LittleCMS")
        # Readable sRGB profile: recorded, no warning.
        srgb_bytes = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        srgb_path = tmp_path / "srgb.png"
        Image.new("RGB", (8, 8), (10, 20, 30)).save(srgb_path, icc_profile=srgb_bytes)
        loaded = load_image(srgb_path)
        assert loaded.icc_profile_name is not None and "srgb" in loaded.icc_profile_name.lower()
        assert loaded.warnings == ()

        # Readable non-sRGB profile: recorded and warned about.
        lab_bytes = ImageCms.ImageCmsProfile(ImageCms.createProfile("LAB")).tobytes()
        lab_path = tmp_path / "lab.png"
        Image.new("RGB", (8, 8), (10, 20, 30)).save(lab_path, icc_profile=lab_bytes)
        loaded = load_image(lab_path)
        assert loaded.icc_profile_name is not None and "Lab" in loaded.icc_profile_name
        assert len(loaded.warnings) == 1
        assert "non-sRGB ICC profile" in loaded.warnings[0]
        assert "interpreted as sRGB" in loaded.warnings[0]
        np.testing.assert_array_equal(loaded.rgb[0, 0], [10, 20, 30])

        # Unreadable profile bytes: None and warned about.
        bad_path = tmp_path / "badicc.png"
        Image.new("RGB", (8, 8), (10, 20, 30)).save(bad_path, icc_profile=b"definitely not an ICC profile")
        loaded = load_image(bad_path)
        assert loaded.icc_profile_name is None
        assert len(loaded.warnings) == 1
        assert "could not be read" in loaded.warnings[0]
        np.testing.assert_array_equal(loaded.rgb[0, 0], [10, 20, 30])


class TestLoadImageErrors:
    def test_missing_file(self, tmp_path):
        with pytest.raises(ImageLoadError, match="not found"):
            load_image(tmp_path / "ghost.png")

    def test_directory(self, tmp_path):
        folder = tmp_path / "folder.png"
        folder.mkdir()
        with pytest.raises(ImageLoadError, match="folder"):
            load_image(folder)

    @pytest.mark.parametrize("name", ["notes.txt", "image.gif", "photo.heic", "clip.mp4", "no_extension"])
    def test_unsupported_extensions(self, tmp_path, name, rgb_image):
        path = tmp_path / name
        if name == "no_extension":
            save_rgb(tmp_path / "tmp.png", rgb_image).rename(path)
        else:
            path.write_bytes(b"whatever")
        with pytest.raises(ImageLoadError, match="Unsupported image file type"):
            load_image(path)

    def test_unsupported_extension_reports_missing_suffix(self, tmp_path, rgb_image):
        path = tmp_path / "no_extension"
        save_rgb(tmp_path / "tmp.png", rgb_image).rename(path)
        with pytest.raises(ImageLoadError, match=r"\(no extension\)"):
            load_image(path)

    def test_empty_file(self, tmp_path):
        path = tmp_path / "empty.png"
        path.write_bytes(b"")
        with pytest.raises(ImageLoadError, match="empty"):
            load_image(path)

    @pytest.mark.parametrize("content", [b"not an image at all", b"\x89PNG\r\n\x1a\n" + b"\x00" * 20, b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"])
    def test_corrupt_or_truncated_content(self, tmp_path, content):
        path = tmp_path / "broken.png"
        path.write_bytes(content)
        with pytest.raises(ImageLoadError, match="Could not (open|decode) image"):
            load_image(path)

    def test_valid_png_hidden_behind_wrong_extension_is_rejected(self, tmp_path, rgb_image):
        real = save_rgb(tmp_path / "real.png", rgb_image)
        mislabeled = tmp_path / "actually_png.txt"
        real.rename(mislabeled)
        with pytest.raises(ImageLoadError, match="Unsupported image file type"):
            load_image(mislabeled)

    def test_pixel_limit_is_enforced_and_pillow_limit_restored(self, tmp_path, monkeypatch):
        path = save_rgb(tmp_path / "small.png", make_image(12, 12))
        previous = Image.MAX_IMAGE_PIXELS
        monkeypatch.setattr(image_loader, "MAX_IMAGE_PIXELS", 100)
        with pytest.raises(ImageLoadError) as info:
            load_image(path)
        assert "too large" in str(info.value)
        assert "100 pixels" in str(info.value)
        assert Image.MAX_IMAGE_PIXELS == previous

        # Failures during opening must restore Pillow's global limit too.
        broken = tmp_path / "broken.png"
        broken.write_bytes(b"garbage")
        with pytest.raises(ImageLoadError):
            load_image(broken)
        assert Image.MAX_IMAGE_PIXELS == previous


# ---------------------------------------------------------------------------
# Timestamp parsing and formatting
# ---------------------------------------------------------------------------
class TestParseTimestamp:
    @pytest.mark.parametrize(
        "text,expected",
        [
            ("0", 0.0),
            ("12", 12.0),
            ("12.5", 12.5),
            ("0.001", 0.001),
            ("  12.5  ", 12.5),
            ("00:00", 0.0),
            ("01:30", 90.0),
            ("01:30.5", 90.5),
            ("60:00", 3600.0),
            ("123:45.678", 7425.678),
            ("00:00:00", 0.0),
            ("00:00:01.500", 1.5),
            ("1:02:03", 3723.0),
            ("01:02:03.250", 3723.25),
            ("100:00:00", 360000.0),
        ],
    )
    def test_valid(self, text, expected):
        assert parse_timestamp(text) == pytest.approx(expected, abs=1e-9)

    @pytest.mark.parametrize(
        "text",
        [
            "",
            "   ",
            "-1",
            "+1",
            "1:60",
            "1:99.5",
            "01:60:00",
            "00:60:00",
            "00:00:60",
            "00:00:60.0",
            "1:2:3:4",
            "1::02",
            ":12",
            "12:",
            ":",
            "1.5:00",
            "1:2.3.4",
            "1.2.3",
            "1,5",
            "abc",
            "12s",
            "1e3",
            "nan",
            "inf",
            "+inf",
            "12:ab",
            "ab:12",
            "0x10",
            "1 2",
            "1:2:",
            "：" + "30",
            "9" * 400,
        ],
    )
    def test_invalid(self, text):
        with pytest.raises(VideoTimestampError):
            parse_timestamp(text)

    @pytest.mark.parametrize("bad", [None, 12.5, b"12", ["12"]])
    def test_non_string_inputs(self, bad):
        with pytest.raises(VideoTimestampError, match="expected text"):
            parse_timestamp(bad)  # type: ignore[arg-type]

    def test_error_messages_are_actionable(self):
        with pytest.raises(VideoTimestampError) as info:
            parse_timestamp("1:75")
        message = str(info.value)
        assert "1:75" in message
        assert "seconds must be less than 60" in message
        assert "Use seconds" in message

        with pytest.raises(VideoTimestampError, match="it is empty"):
            parse_timestamp("  ")
        with pytest.raises(VideoTimestampError, match="signs are not allowed"):
            parse_timestamp("-2")
        with pytest.raises(VideoTimestampError, match="too many ':'"):
            parse_timestamp("1:2:3:4")
        with pytest.raises(VideoTimestampError, match="fractional seconds are only allowed in the last field"):
            parse_timestamp("1.5:00")
        with pytest.raises(VideoTimestampError, match="minutes must be less than 60"):
            parse_timestamp("00:60:00")


class TestFormatTimestamp:
    @pytest.mark.parametrize(
        "seconds,expected",
        [
            (0, "00:00:00.000"),
            (0.0, "00:00:00.000"),
            (1.5, "00:00:01.500"),
            (59.9999, "00:01:00.000"),
            (61.25, "00:01:01.250"),
            (3661.001, "01:01:01.001"),
            (360000.0, "100:00:00.000"),
            (359999.9996, "100:00:00.000"),
        ],
    )
    def test_valid(self, seconds, expected):
        assert format_timestamp(seconds) == expected

    @pytest.mark.parametrize("bad", [-0.001, -1, float("nan"), float("inf"), float("-inf"), "abc", None])
    def test_invalid(self, bad):
        with pytest.raises(ValueError, match="finite non-negative"):
            format_timestamp(bad)  # type: ignore[arg-type]

    def test_round_trip_through_parser(self):
        for seconds in (0.0, 1.5, 90.25, 3723.125, 360000.0):
            assert parse_timestamp(format_timestamp(seconds)) == pytest.approx(seconds)


# ---------------------------------------------------------------------------
# Video probing and frame extraction (uses the demo clip and bundled ffmpeg)
# ---------------------------------------------------------------------------
class TestProbeVideo:
    def test_demo_clip_metadata(self, demo_video_path, samples_dir):
        info = probe_video(demo_video_path)
        assert isinstance(info, VideoInfo)
        assert info.path == demo_video_path
        assert info.duration_seconds == pytest.approx(3.0, abs=0.25)
        assert info.fps == pytest.approx(12.0, abs=0.5)
        assert (info.width, info.height) == (480, 270)
        assert info.codec.lower() == "h264"
        assert info.warnings == ()
        # samples/ clips are small demo assets, not part of app data.
        assert demo_video_path.stat().st_size < 5 * 1024 * 1024

    def test_accepts_string_path(self, demo_video_path):
        assert probe_video(str(demo_video_path)).width == 480

    def test_missing_file(self, tmp_path):
        with pytest.raises(VideoLoadError, match="not found"):
            probe_video(tmp_path / "missing.mp4")

    def test_directory(self, tmp_path):
        folder = tmp_path / "folder.mp4"
        folder.mkdir()
        with pytest.raises(VideoLoadError, match="not a file"):
            probe_video(folder)

    @pytest.mark.parametrize("content", [b"", b"this is definitely not a video file" * 10, b"\x00" * 4096])
    def test_corrupt_or_empty_files(self, tmp_path, content):
        path = tmp_path / "fake.mp4"
        path.write_bytes(content)
        with pytest.raises(VideoLoadError):
            probe_video(path)

    def test_image_renamed_to_video_is_rejected(self, tmp_path, rgb_image):
        path = tmp_path / "still.mp4"
        save_rgb(tmp_path / "still.png", rgb_image).rename(path)
        with pytest.raises(VideoLoadError):
            probe_video(path)

    def test_probe_is_repeatable(self, demo_video_path):
        first = probe_video(demo_video_path)
        second = probe_video(demo_video_path)
        assert first == second


class TestExtractFrame:
    def test_extracts_frame_with_expected_metadata(self, demo_video_path):
        info = probe_video(demo_video_path)
        frame = extract_frame(demo_video_path, 1.5, info=info)
        assert isinstance(frame, LoadedImage)
        assert frame.rgb.dtype == np.uint8
        assert frame.rgb.shape == (270, 480, 3)
        assert frame.rgb.flags.c_contiguous and frame.rgb.flags.owndata
        assert (frame.width, frame.height) == (480, 270)
        assert frame.source_path == demo_video_path
        assert frame.display_name == "demo_clip.mp4"
        assert frame.source_format == "VIDEO FRAME"
        assert frame.source_kind == "video_frame"
        assert frame.source_note == "demo_clip.mp4 @ 00:00:01.500"
        assert frame.original_mode == "RGB"
        assert frame.has_alpha is False
        assert frame.icc_profile_name is None
        assert frame.file_size_bytes == demo_video_path.stat().st_size
        assert frame.warnings == ()
        # Decoded frames are real images, not blank placeholders.
        assert frame.rgb.min() < 40 and frame.rgb.max() > 200
        assert float(frame.rgb.std()) > 20.0

    def test_probes_automatically_when_info_omitted(self, demo_video_path):
        frame = extract_frame(demo_video_path, 0.5)
        assert frame.source_note == "demo_clip.mp4 @ 00:00:00.500"
        assert frame.width == 480

    def test_same_timestamp_is_deterministic_and_different_timestamps_differ(self, demo_video_path):
        info = probe_video(demo_video_path)
        first = extract_frame(demo_video_path, 1.5, info=info)
        again = extract_frame(demo_video_path, 1.5, info=info)
        other = extract_frame(demo_video_path, 2.0, info=info)
        np.testing.assert_array_equal(first.rgb, again.rgb)
        mean_diff = float(np.abs(first.rgb.astype(int) - other.rgb.astype(int)).mean())
        assert mean_diff > 0.2

    def test_zero_timestamp_and_sub_second_timestamp(self, demo_video_path):
        info = probe_video(demo_video_path)
        at_zero = extract_frame(demo_video_path, 0.0, info=info)
        assert at_zero.source_note == "demo_clip.mp4 @ 00:00:00.000"
        late = extract_frame(demo_video_path, info.duration_seconds - 0.2, info=info)
        assert late.width == 480 and late.height == 270
        assert late.source_note == "demo_clip.mp4 @ 00:00:02.800"

    def test_info_warnings_propagate_to_frame(self, demo_video_path):
        info = VideoInfo(
            path=demo_video_path,
            duration_seconds=3.0,
            fps=12.0,
            width=480,
            height=270,
            codec="h264",
            warnings=("Video looks like HDR / wide-gamut footage",),
        )
        frame = extract_frame(demo_video_path, 1.0, info=info)
        assert frame.warnings == ("Video looks like HDR / wide-gamut footage",)

    def test_timestamp_at_or_beyond_duration_raises(self, demo_video_path):
        info = probe_video(demo_video_path)
        for timestamp in (info.duration_seconds, info.duration_seconds + 0.001, 60.0):
            with pytest.raises(FrameExtractionError, match="at or beyond the end") as excinfo:
                extract_frame(demo_video_path, timestamp, info=info)
            assert "duration 00:00:03.000" in str(excinfo.value)

    @pytest.mark.parametrize("bad", [-0.5, -1, float("nan"), float("inf"), float("-inf"), "abc", None])
    def test_invalid_timestamps(self, demo_video_path, bad):
        info = VideoInfo(demo_video_path, 3.0, 12.0, 480, 270, "h264")
        with pytest.raises(VideoTimestampError):
            extract_frame(demo_video_path, bad, info=info)  # type: ignore[arg-type]

    def test_numeric_string_timestamp_is_accepted(self, demo_video_path):
        info = probe_video(demo_video_path)
        frame = extract_frame(demo_video_path, "1.5", info=info)  # type: ignore[arg-type]
        assert frame.source_note == "demo_clip.mp4 @ 00:00:01.500"

    def test_missing_or_directory_path(self, tmp_path):
        with pytest.raises(VideoLoadError, match="not found"):
            extract_frame(tmp_path / "missing.mp4", 1.0)
        folder = tmp_path / "folder.mp4"
        folder.mkdir()
        with pytest.raises(VideoLoadError, match="not a file"):
            extract_frame(folder, 1.0)

    def test_timestamp_validation_precedes_probe_for_existing_file(self, tmp_path):
        path = tmp_path / "fake.mp4"
        path.write_bytes(b"garbage")
        # Bad timestamp is reported even though the file is not a valid video.
        with pytest.raises(VideoTimestampError):
            extract_frame(path, -1)

    def test_missing_ffmpeg_binary_is_reported(self, demo_video_path, monkeypatch):
        info = VideoInfo(demo_video_path, 3.0, 12.0, 480, 270, "h264")

        def boom():
            raise RuntimeError("no bundled binary")

        monkeypatch.setattr(imageio_ffmpeg, "get_ffmpeg_exe", boom)
        with pytest.raises(FrameExtractionError, match="bundled ffmpeg executable could not be located"):
            extract_frame(demo_video_path, 1.0, info=info)


class TestHdrDetection:
    def test_hdr_banner_triggers_warning(self, demo_video_path, monkeypatch):
        class FakeCompleted:
            stderr = b"Stream #0:0: Video: hevc, yuv420p10le, bt2020nc/bt2020/smpte2084, 3840x2160"

        monkeypatch.setattr(video_extractor.subprocess, "run", lambda *a, **k: FakeCompleted())
        warnings = video_extractor._hdr_warnings(demo_video_path)
        assert len(warnings) == 1
        assert "HDR" in warnings[0] and "Rec.709" in warnings[0]

    def test_sdr_banner_has_no_warning(self, demo_video_path, monkeypatch):
        class FakeCompleted:
            stderr = b"Stream #0:0: Video: h264, yuv420p, bt709, 1920x1080"

        monkeypatch.setattr(video_extractor.subprocess, "run", lambda *a, **k: FakeCompleted())
        assert video_extractor._hdr_warnings(demo_video_path) == ()

    def test_probe_failures_are_never_fatal(self, demo_video_path, monkeypatch):
        def boom(*args, **kwargs):
            raise OSError("ffmpeg crashed")

        monkeypatch.setattr(video_extractor.subprocess, "run", boom)
        assert video_extractor._hdr_warnings(demo_video_path) == ()
