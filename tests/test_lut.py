"""Tests for 3D LUT generation, .cube writing/parsing, validation and application."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from ai_colorist.lut.cube_writer import (
    DECIMALS,
    TITLE_MAX_LENGTH,
    build_cube_text,
    sanitize_title,
    write_cube,
)
from ai_colorist.lut.lut_generator import (
    MAX_LUT_SIZE,
    MIN_LUT_SIZE,
    LUT3D,
    generate_lut,
    grid_axes,
    identity_lut,
    sample_grid,
)
from ai_colorist.lut.lut_validator import (
    DOMAIN_TOLERANCE,
    UNIT_DOMAIN,
    VALUE_TOLERANCE,
    CubeValidation,
    apply_lut,
    apply_lut_rgb8,
    parse_cube_text,
    read_cube_file,
    validate_cube_file,
    validate_lut,
)
from ai_colorist.utils.config import DEFAULT_LUT_TITLE
from ai_colorist.utils.errors import (
    LUTExportError,
    LUTGenerationError,
    LUTValidationError,
)

SMALL_SIZES = (2, 3, 5)


def make_lut(size: int = 5, title: str = "Test Look") -> LUT3D:
    """A non-trivial, smooth LUT: channel rotation + red lift, clipped to [0, 1]."""
    return generate_lut(
        lambda rgb: np.clip(np.stack((rgb[:, 1], rgb[:, 2], rgb[:, 0] * 0.5 + 0.25), axis=-1), 0.0, 1.0),
        size,
        title=title,
    )


def minimal_cube(rows: list[str], size: int = 2, header: str | None = None) -> str:
    if header is None:
        header = f"LUT_3D_SIZE {size}\n"
    return header + "\n".join(rows) + "\n"


IDENTITY_2_ROWS = [
    "0 0 0",
    "1 0 0",
    "0 1 0",
    "1 1 0",
    "0 0 1",
    "1 0 1",
    "0 1 1",
    "1 1 1",
]


# ---------------------------------------------------------------------------
# Grid sampling and LUT3D container
# ---------------------------------------------------------------------------
class TestGridAndSampling:
    @pytest.mark.parametrize("size", [17, 33, 65])
    def test_grid_axes(self, size):
        axis = grid_axes(size)
        assert axis.shape == (size,)
        assert axis.dtype == np.float64
        assert axis[0] == 0.0 and axis[-1] == 1.0
        np.testing.assert_allclose(axis, np.linspace(0.0, 1.0, size), atol=1e-15)

    @pytest.mark.parametrize("size", [2, 17, 33])
    def test_sample_grid_cube_order_red_varies_fastest(self, size):
        grid = sample_grid(size)
        assert grid.shape == (size**3, 3)
        assert grid.dtype == np.float64
        axis = np.linspace(0.0, 1.0, size)
        np.testing.assert_array_equal(grid[0], [0.0, 0.0, 0.0])
        np.testing.assert_array_equal(grid[-1], [1.0, 1.0, 1.0])
        # Second row: red increments, green/blue stay 0.
        np.testing.assert_allclose(grid[1], [1.0 / (size - 1), 0.0, 0.0])
        # Row after one full red run: green increments.
        np.testing.assert_allclose(grid[size], [0.0, 1.0 / (size - 1), 0.0])
        # Row after one full red+green plane: blue increments.
        np.testing.assert_allclose(grid[size * size], [0.0, 0.0, 1.0 / (size - 1)])
        # Spot-check every node against its flat index k = r + N*g + N^2*b.
        rng = np.random.default_rng(0)
        for _ in range(50):
            r, g, b = (int(v) for v in rng.integers(0, size, size=3))
            k = r + size * g + size * size * b
            np.testing.assert_allclose(grid[k], [axis[r], axis[g], axis[b]], atol=1e-15)

    @pytest.mark.parametrize("bad", [1, 0, -2, 257, 33.0, 2.5, "33", True, False, None])
    def test_sample_grid_rejects_bad_sizes(self, bad):
        with pytest.raises(ValueError):
            sample_grid(bad)  # type: ignore[arg-type]

    def test_lut3d_entries_and_flat_order(self):
        lut = identity_lut(5)
        assert isinstance(lut, LUT3D)
        assert lut.size == 5
        assert lut.entries == 125
        assert lut.data.shape == (5, 5, 5, 3)
        assert lut.data.dtype == np.float64
        assert lut.title == "Identity"
        flat = lut.flat_cube_order()
        assert flat.shape == (125, 3)
        np.testing.assert_array_equal(flat, sample_grid(5))

    def test_lut3d_default_title_and_identity_title(self):
        default = LUT3D(size=2, data=np.zeros((2, 2, 2, 3)))
        assert DEFAULT_LUT_TITLE == "ColorForge Look"
        assert default.title == DEFAULT_LUT_TITLE
        assert identity_lut(2).title == "Identity"


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------
class TestGenerateLut:
    @pytest.mark.parametrize("size", list(SMALL_SIZES) + [17, 33])
    def test_identity_lut_nodes_match_cube_indexing(self, size):
        lut = identity_lut(size)
        assert lut.data.shape == (size, size, size, 3)
        axis = np.linspace(0.0, 1.0, size)
        # data[r, g, b] is the output for input (axis[r], axis[g], axis[b]).
        np.testing.assert_allclose(lut.data, np.stack(np.meshgrid(axis, axis, axis, indexing="ij"), axis=-1), atol=1e-15)
        # Flat .cube order is the sample grid multiplied by the identity transform.
        np.testing.assert_allclose(lut.flat_cube_order(), sample_grid(size), atol=1e-15)

    def test_transform_receives_cube_order_grid(self):
        seen = {}

        def transform(rgb):
            seen["grid"] = rgb.copy()
            return rgb

        lut = generate_lut(transform, 3, title="Capture")
        np.testing.assert_array_equal(seen["grid"], sample_grid(3))
        # data[r, g, b] holds the transform of node (axis[r], axis[g], axis[b]).
        axis = np.linspace(0.0, 1.0, 3)
        for r in range(3):
            for g in range(3):
                for b in range(3):
                    np.testing.assert_array_equal(lut.data[r, g, b], [axis[r], axis[g], axis[b]])
        np.testing.assert_array_equal(lut.flat_cube_order(), seen["grid"])
        assert lut.title == "Capture"

    def test_output_is_clipped_to_unit_range(self):
        lut = generate_lut(lambda rgb: rgb * 4.0 - 1.5, 3)
        assert lut.data.min() == 0.0 and lut.data.max() == 1.0
        assert np.all((lut.data >= 0.0) & (lut.data <= 1.0))

    def test_integer_and_list_outputs_are_accepted(self):
        lut = generate_lut(lambda rgb: np.zeros(rgb.shape, dtype=np.int64), 2, title="Zero")
        assert lut.data.dtype == np.float64
        assert np.all(lut.data == 0.0)

    @pytest.mark.parametrize("bad", [1, 0, -3, 257, 2.5, "5", True, None])
    def test_invalid_sizes_raise_generation_error(self, bad):
        with pytest.raises(LUTGenerationError):
            generate_lut(lambda rgb: rgb, bad)  # type: ignore[arg-type]

    def test_non_callable_transform(self):
        with pytest.raises(LUTGenerationError):
            generate_lut("not callable", 2)  # type: ignore[arg-type]

    def test_transform_exception_is_wrapped(self):
        def boom(rgb):
            raise RuntimeError("kaboom")

        with pytest.raises(LUTGenerationError, match="kaboom") as info:
            generate_lut(boom, 3)
        assert isinstance(info.value.__cause__, RuntimeError)

    @pytest.mark.parametrize(
        "output",
        [
            np.zeros((3, 3)),  # wrong entry count (9 instead of 27)
            np.zeros((27, 3)) * np.nan,  # right shape but NaN
            np.full((27, 3), np.inf),
            np.zeros((27, 3), dtype=complex),
            np.array([["a", "b", "c"]] * 27),
        ],
    )
    def test_malformed_transform_output_is_rejected(self, output):
        with pytest.raises(LUTGenerationError):
            generate_lut(lambda rgb: output, 3)

    def test_generation_is_deterministic(self):
        first = make_lut(7, "Look")
        second = make_lut(7, "Look")
        np.testing.assert_array_equal(first.data, second.data)
        assert first.title == second.title == "Look"


# ---------------------------------------------------------------------------
# .cube writer
# ---------------------------------------------------------------------------
class TestCubeWriterText:
    def test_header_and_line_layout(self):
        lut = identity_lut(3)
        text = build_cube_text(lut)
        assert "\r" not in text
        assert text.endswith("\n")
        lines = text.split("\n")
        assert lines[-1] == ""
        assert lines[0] == 'TITLE "Identity"'
        assert lines[1] == "LUT_3D_SIZE 3"
        assert lines[2] == "DOMAIN_MIN 0.000000 0.000000 0.000000"
        assert lines[3] == "DOMAIN_MAX 1.000000 1.000000 1.000000"
        # Default LUT3D title when none is supplied.
        assert build_cube_text(LUT3D(size=2, data=np.zeros((2, 2, 2, 3)))).splitlines()[0] == 'TITLE "ColorForge Look"'
        data_lines = lines[4:-1]
        assert len(data_lines) == 27
        assert data_lines[0] == "0.000000 0.000000 0.000000"
        assert data_lines[1] == "0.500000 0.000000 0.000000"  # red fastest
        assert data_lines[3] == "0.000000 0.500000 0.000000"
        assert data_lines[9] == "0.000000 0.000000 0.500000"
        assert data_lines[-1] == "1.000000 1.000000 1.000000"
        for line in data_lines:
            tokens = line.split(" ")
            assert len(tokens) == 3
            for token in tokens:
                assert len(token.split(".")[1]) == DECIMALS == 6

    def test_custom_title_is_sanitised_and_quoted(self):
        text = build_cube_text(identity_lut(2, title='  My "Look"\t 2026  '))
        assert text.splitlines()[0] == 'TITLE "My Look 2026"'

    def test_no_negative_zero_is_written(self):
        lut = generate_lut(lambda rgb: np.full_like(rgb, -0.0), 2, title="NegZero")
        data_lines = build_cube_text(lut).splitlines()[4:]
        assert all("-0.000000" not in line for line in data_lines)

    @pytest.mark.parametrize(
        "raw,expected",
        [
            ("Simple", "Simple"),
            ("  spaced \t out\n", "spaced out"),
            ('quote "inside"', "quote inside"),
            ("caf\u00e9 \u2013 look", "caf look"),
            ("ctrl\x00\x07chars", "ctrlchars"),
            ("a" * 100, "a" * TITLE_MAX_LENGTH),
            ("   ", "ColorForge Look"),
            ("", "ColorForge Look"),
            ('"""', "ColorForge Look"),
            ("\u4e2d\u6587", "ColorForge Look"),
            (None, "ColorForge Look"),
            (12345, "12345"),
        ],
    )
    def test_sanitize_title(self, raw, expected):
        result = sanitize_title(raw)  # type: ignore[arg-type]
        assert result == expected
        assert len(result) <= TITLE_MAX_LENGTH

    def test_invalid_lut_is_rejected(self):
        bad = LUT3D(size=2, data=np.full((2, 2, 2, 3), 2.0))
        with pytest.raises(LUTValidationError):
            build_cube_text(bad)


class TestWriteCube:
    def test_writes_and_round_trips(self, tmp_path):
        lut = make_lut(5, "Roundtrip Look")
        target = tmp_path / "nested" / "dir" / "look.cube"
        written = write_cube(lut, target)
        assert written == target
        assert target.is_file()
        raw = target.read_bytes()
        assert b"\r" not in raw
        assert raw.startswith(b'TITLE "Roundtrip Look"\nLUT_3D_SIZE 5\n')
        reloaded = read_cube_file(target)
        assert reloaded.size == 5 and reloaded.title == "Roundtrip Look"
        np.testing.assert_allclose(reloaded.data, lut.data, atol=0.5 * 10**-DECIMALS)
        # No temporary files left behind.
        assert list(target.parent.glob("*.tmp")) == []

    def test_overwrites_existing_file_atomically(self, tmp_path):
        target = tmp_path / "look.cube"
        target.write_text("old junk that is much longer than a cube header " * 10, encoding="utf-8")
        lut = identity_lut(2, title="Fresh")
        write_cube(lut, target)
        reloaded = read_cube_file(target)
        assert reloaded.title == "Fresh"
        assert "old junk" not in target.read_text(encoding="utf-8")
        assert list(tmp_path.iterdir()) == [target]

    def test_accepts_string_paths(self, tmp_path):
        target = tmp_path / "as_string.cube"
        write_cube(identity_lut(2), str(target))
        assert target.is_file()

    def test_destination_directory_raises_export_error(self, tmp_path):
        folder = tmp_path / "a_folder.cube"
        folder.mkdir()
        with pytest.raises(LUTExportError, match="directory"):
            write_cube(identity_lut(2), folder)
        assert folder.is_dir() and list(folder.iterdir()) == []

    def test_unwritable_parent_raises_export_error_and_keeps_file(self, tmp_path):
        blocker = tmp_path / "blocker"
        blocker.write_text("I am a file", encoding="utf-8")
        target = blocker / "look.cube"
        with pytest.raises(LUTExportError, match="Could not create the export folder"):
            write_cube(identity_lut(2), target)
        assert blocker.read_text(encoding="utf-8") == "I am a file"
        assert list(tmp_path.iterdir()) == [blocker]

    def test_invalid_path_type_raises_export_error(self):
        with pytest.raises(LUTExportError):
            write_cube(identity_lut(2), None)  # type: ignore[arg-type]

    def test_invalid_lut_raises_validation_error_and_writes_nothing(self, tmp_path):
        target = tmp_path / "never.cube"
        bad = LUT3D(size=2, data=np.full((2, 2, 2, 3), np.nan))
        with pytest.raises(LUTValidationError):
            write_cube(bad, target)
        assert not target.exists()
        assert list(tmp_path.iterdir()) == []


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------
class TestParseCubeText:
    def test_minimal_file_with_defaults(self):
        lut = parse_cube_text(minimal_cube(IDENTITY_2_ROWS))
        assert lut.size == 2
        assert lut.title == "Untitled"
        assert lut.data.shape == (2, 2, 2, 3)
        # data[r, g, b] must map node (r, g, b) back to itself.
        np.testing.assert_array_equal(lut.data[0, 1, 0], [0, 1, 0])
        np.testing.assert_array_equal(lut.data[1, 0, 1], [1, 0, 1])

    def test_bom_comments_blank_lines_and_case_insensitive_keywords(self):
        text = (
            "\ufeff# exported by something\r\n"
            "title \"My Look\"\r\n"
            "\r\n"
            "lut_3d_size 2\r\n"
            "# another comment\r\n"
            "domain_min 0 0 0\r\n"
            "DOMAIN_MAX 1.0 1.0 1.0\r\n"
            + "\r\n".join(IDENTITY_2_ROWS)
            + "\r\n"
        )
        lut = parse_cube_text(text)
        assert lut.title == "My Look"
        assert lut.size == 2
        np.testing.assert_array_equal(lut.flat_cube_order(), np.array([[float(v) for v in row.split()] for row in IDENTITY_2_ROWS]))

    def test_unquoted_title_and_extra_internal_spaces(self):
        text = minimal_cube(IDENTITY_2_ROWS, header='TITLE   Warm Film   Look\nLUT_3D_SIZE 2\n')
        assert parse_cube_text(text).title == "Warm Film   Look"

    def test_empty_quoted_title_falls_back_to_untitled(self):
        text = minimal_cube(IDENTITY_2_ROWS, header='TITLE ""\nLUT_3D_SIZE 2\n')
        assert parse_cube_text(text).title == "Untitled"

    def test_scientific_notation_and_tolerance_values_are_accepted(self):
        rows = list(IDENTITY_2_ROWS)
        rows[0] = "-5e-7 1.0000005 0"
        lut = parse_cube_text(minimal_cube(rows))
        np.testing.assert_array_equal(lut.flat_cube_order()[0], [0.0, 1.0, 0.0])

    def test_round_trip_with_written_file(self, tmp_path):
        lut = make_lut(5, "Roundtrip")
        path = tmp_path / "round.cube"
        write_cube(lut, path)
        parsed = read_cube_file(path)
        np.testing.assert_allclose(parsed.data, lut.data, atol=0.5 * 10**-DECIMALS)
        assert parsed.title == "Roundtrip"

    def test_round_trip_large_size(self, tmp_path):
        # 33^3 with a smooth nonlinear transform, including values near the ends.
        lut = generate_lut(
            lambda rgb: np.clip(rgb ** 1.2 * np.array([1.0, 0.9, 0.8]) + 0.02 * rgb[:, ::-1], 0.0, 1.0),
            33,
            title="Gamma-ish",
        )
        path = tmp_path / "curve.cube"
        write_cube(lut, path)
        parsed = read_cube_file(path)
        assert parsed.size == 33
        np.testing.assert_allclose(parsed.flat_cube_order(), lut.flat_cube_order(), atol=0.5 * 10**-DECIMALS)

    def test_data_entry_order_is_preserved(self):
        # 2x2x2 LUT where each output equals the flat index of its node.
        rows = [f"{i / 7.0:.6f} 0 0" for i in range(8)]
        lut = parse_cube_text(minimal_cube(rows))
        flat = lut.flat_cube_order()
        expected = np.array([i / 7.0 for i in range(8)])
        # Rounding to 6 decimals then parsing float64.
        np.testing.assert_allclose(flat[:, 0], np.array([round(i / 7.0, 6) for i in range(8)]), atol=1e-12)
        # data[r, g, b] index k = r + 2g + 4b
        for r in range(2):
            for g in range(2):
                for b in range(2):
                    k = r + 2 * g + 4 * b
                    assert lut.data[r, g, b, 0] == pytest.approx(round(k / 7.0, 6), abs=1e-12)

    @pytest.mark.parametrize(
        "text,expected",
        [
            (None, "text"),
            ("", "missing required LUT_3D_SIZE"),
            ("# only comments\n", "missing required LUT_3D_SIZE"),
            ("TITLE \"x\"\n", "missing required LUT_3D_SIZE"),
            ("LUT_1D_SIZE 16\n0.0 0.0 0.0\n", "1D LUTs are not supported"),
            ("LUT_3D_SIZE 2\nFOO bar\n", "Unsupported keyword 'FOO'"),
            ("LUT_3D_SIZE 2\nLUT_3D_SIZE 2\n", "duplicate LUT_3D_SIZE"),
            ("LUT_3D_SIZE 2\nTITLE \"a\"\nTITLE \"b\"\n", "duplicate TITLE"),
            ("LUT_3D_SIZE 2\nDOMAIN_MIN 0 0 0\nDOMAIN_MIN 0 0 0\n", "duplicate DOMAIN_MIN"),
            ("LUT_3D_SIZE 2.0\n", "LUT_3D_SIZE must be a single integer"),
            ("LUT_3D_SIZE\n", "LUT_3D_SIZE must be a single integer"),
            ("LUT_3D_SIZE two\n", "LUT_3D_SIZE must be a single integer"),
            ("LUT_3D_SIZE 2 2\n", "LUT_3D_SIZE must be a single integer"),
            ("LUT_3D_SIZE 1\n", "outside the supported range"),
            ("LUT_3D_SIZE 257\n", "outside the supported range"),
            ("LUT_3D_SIZE -2\n", "outside the supported range"),
            ("0 0 0\nLUT_3D_SIZE 2\n", "data appears before LUT_3D_SIZE"),
        ],
    )
    def test_header_errors(self, text, expected):
        with pytest.raises(LUTValidationError, match=expected.replace("(", r"\(").replace(")", r"\)")):
            parse_cube_text(text, source="unit.cube")

    def test_error_messages_include_source_and_line_number(self):
        text = "LUT_3D_SIZE 2\n\nFOO bar\n"
        with pytest.raises(LUTValidationError) as info:
            parse_cube_text(text, source="clip.cube")
        assert "clip.cube" in str(info.value)
        assert "line 3" in str(info.value)

    @pytest.mark.parametrize(
        "header,expected",
        [
            ("LUT_3D_SIZE 2\nDOMAIN_MIN 0 0\n", "DOMAIN_MIN requires exactly 3 numbers"),
            ("LUT_3D_SIZE 2\nDOMAIN_MAX 1 1 1 1\n", "DOMAIN_MAX requires exactly 3 numbers"),
            ("LUT_3D_SIZE 2\nDOMAIN_MIN 0 zero 0\n", "malformed number 'zero'"),
            ("LUT_3D_SIZE 2\nDOMAIN_MAX 1 inf 1\n", "non-finite value"),
            ("LUT_3D_SIZE 2\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 2 2 2\n", "Only the unit domain"),
            ("LUT_3D_SIZE 2\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX 1_0 1 1\n", "malformed number"),
            ("LUT_3D_SIZE 2\nDOMAIN_MIN -0.1 0 0\nDOMAIN_MAX 1 1 1\n", "Only the unit domain"),
            ("LUT_3D_SIZE 2\nDOMAIN_MIN 0.1 0 0\n", "Only the unit domain"),
        ],
    )
    def test_domain_errors(self, header, expected):
        text = minimal_cube(IDENTITY_2_ROWS, header=header)
        with pytest.raises(LUTValidationError, match=expected):
            parse_cube_text(text)

    def test_domain_within_tolerance_is_accepted(self):
        header = f"LUT_3D_SIZE 2\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX {1.0 + DOMAIN_TOLERANCE / 2} 1 1\n"
        assert parse_cube_text(minimal_cube(IDENTITY_2_ROWS, header=header)).size == 2
        header = f"LUT_3D_SIZE 2\nDOMAIN_MIN 0 0 0\nDOMAIN_MAX {1.0 + DOMAIN_TOLERANCE * 10} 1 1\n"
        with pytest.raises(LUTValidationError, match="Only the unit domain"):
            parse_cube_text(minimal_cube(IDENTITY_2_ROWS, header=header))

    def test_data_count_errors(self):
        with pytest.raises(LUTValidationError, match="no LUT data found; expected 8 entries"):
            parse_cube_text("LUT_3D_SIZE 2\n")
        with pytest.raises(LUTValidationError, match="expected 8 LUT data entries.*found 7"):
            parse_cube_text(minimal_cube(IDENTITY_2_ROWS[:-1]))
        with pytest.raises(LUTValidationError, match="expected 8 LUT data entries.*found 9"):
            parse_cube_text(minimal_cube(IDENTITY_2_ROWS + ["1 1 1"]))

    @pytest.mark.parametrize(
        "bad_row,expected",
        [
            ("0 0", "line 2: each LUT data line must contain exactly 3 numbers; got 2"),
            ("0 0 0 0", "each LUT data line must contain exactly 3 numbers; got 4"),
            ("0 0 zero", "malformed number 'zero'"),
            ("0 0 1_0", "malformed number '1_0'"),
            ("0 0 nan", "non-finite value 'nan'"),
            ("0 0 inf", "non-finite value 'inf'"),
            ("0 0 1.00001", "outside the unit range"),
            ("0 0 1.01", "outside the unit range"),
            ("0 -0.01 0", "outside the unit range"),
            ("0 0 0x1", "malformed number '0x1'"),
        ],
    )
    def test_bad_data_rows_report_line_numbers(self, bad_row, expected):
        rows = list(IDENTITY_2_ROWS)
        rows[0] = bad_row
        with pytest.raises(LUTValidationError) as info:
            parse_cube_text(minimal_cube(rows), source="bad.cube")
        message = str(info.value)
        assert expected in message
        assert "bad.cube" in message and "line 2" in message

    def test_value_tolerance_boundary(self):
        # VALUE_TOLERANCE is the inclusive acceptance window before clamping.
        rows = list(IDENTITY_2_ROWS)
        rows[0] = f"0 0 {1.0 + VALUE_TOLERANCE:.7f}"
        lut = parse_cube_text(minimal_cube(rows))
        assert lut.flat_cube_order()[0, 2] == pytest.approx(1.0)
        rows[0] = f"0 0 {1.0 + 5 * VALUE_TOLERANCE:.7f}"
        with pytest.raises(LUTValidationError, match="outside the unit range"):
            parse_cube_text(minimal_cube(rows))


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------
class TestValidateLut:
    def test_valid_lut_summary(self):
        lut = make_lut(3, "Title")
        info = validate_lut(lut)
        assert isinstance(info, CubeValidation)
        assert info.size == 3 and info.entries == 27
        assert info.title == "Title"
        assert info.domain_min == (0.0, 0.0, 0.0)
        assert info.domain_max == (1.0, 1.0, 1.0)
        assert info.value_min == pytest.approx(float(lut.data.min()))
        assert info.value_max == pytest.approx(float(lut.data.max()))
        assert info.value_min >= 0.0 and info.value_max <= 1.0

    def test_integer_dtype_and_tolerance_values_are_valid(self):
        data = np.zeros((2, 2, 2, 3), dtype=np.uint8)
        info = validate_lut(LUT3D(size=2, data=data))
        assert info.value_min == 0.0 and info.value_max == 0.0
        tolerated = np.zeros((2, 2, 2, 3), dtype=np.float64)
        tolerated[0, 0, 0] = [1.0 + VALUE_TOLERANCE * 0.5, -VALUE_TOLERANCE * 0.5, 0.0]
        validate_lut(LUT3D(size=2, data=tolerated))

    @pytest.mark.parametrize("bad", [None, "lut", object()])
    def test_non_lut_object(self, bad):
        with pytest.raises(LUTValidationError, match="Expected a LUT3D object"):
            validate_lut(bad)  # type: ignore[arg-type]

    @pytest.mark.parametrize("bad_size", [1, 0, -1, MAX_LUT_SIZE + 1, 2.0, "2", True, None])
    def test_bad_sizes(self, bad_size):
        data = np.zeros((2, 2, 2, 3))
        with pytest.raises(LUTValidationError):
            validate_lut(LUT3D(size=bad_size, data=data))  # type: ignore[arg-type]

    def test_boundary_sizes_are_accepted_for_structure(self):
        assert MIN_LUT_SIZE == 2 and MAX_LUT_SIZE == 256
        info = validate_lut(LUT3D(size=2, data=np.zeros((2, 2, 2, 3), dtype=np.float32)))
        assert info.size == 2 and info.entries == 8

    def test_bad_data_shape_and_types(self):
        with pytest.raises(LUTValidationError, match="must be a numpy ndarray"):
            validate_lut(LUT3D(size=2, data=[[[[0, 0, 0]]]]))  # type: ignore[arg-type]
        with pytest.raises(LUTValidationError, match=r"shape \(2, 2, 2, 4\)"):
            validate_lut(LUT3D(size=2, data=np.zeros((2, 2, 2, 4))))
        with pytest.raises(LUTValidationError, match=r"expected \(3, 3, 3, 3\)"):
            validate_lut(LUT3D(size=3, data=np.zeros((2, 2, 2, 3))))
        with pytest.raises(LUTValidationError, match="real numeric dtype"):
            validate_lut(LUT3D(size=2, data=np.full((2, 2, 2, 3), "x")))
        with pytest.raises(LUTValidationError, match="real numeric dtype"):
            validate_lut(LUT3D(size=2, data=np.zeros((2, 2, 2, 3), dtype=np.complex128)))
        with pytest.raises(LUTValidationError, match="real numeric dtype"):
            validate_lut(LUT3D(size=2, data=np.zeros((2, 2, 2, 3), dtype=bool)))

    @pytest.mark.parametrize("value", [np.nan, np.inf, -np.inf])
    def test_non_finite_data(self, value):
        data = np.zeros((2, 2, 2, 3))
        data[1, 0, 1, 2] = value
        with pytest.raises(LUTValidationError, match="non-finite"):
            validate_lut(LUT3D(size=2, data=data))

    @pytest.mark.parametrize("value", [-0.001, 1.001, -VALUE_TOLERANCE * 2, 1.0 + VALUE_TOLERANCE * 2])
    def test_out_of_range_data(self, value):
        data = np.zeros((2, 2, 2, 3))
        data[0, 1, 0, 0] = value
        with pytest.raises(LUTValidationError, match=r"must lie within \[0, 1\]"):
            validate_lut(LUT3D(size=2, data=data))


class TestCubeFile:
    def test_validate_cube_file(self, tmp_path):
        lut = make_lut(3, "Disk")
        path = tmp_path / "disk.cube"
        write_cube(lut, path)
        info = validate_cube_file(path)
        assert info.size == 3 and info.entries == 27 and info.title == "Disk"
        assert info.value_min == pytest.approx(0.0)
        assert info.value_max == pytest.approx(1.0)

    def test_missing_file(self, tmp_path):
        with pytest.raises(LUTValidationError, match="Could not read LUT file"):
            read_cube_file(tmp_path / "nope.cube")

    def test_directory_path(self, tmp_path):
        with pytest.raises(LUTValidationError, match="Could not read LUT file"):
            read_cube_file(tmp_path)

    def test_invalid_utf8(self, tmp_path):
        path = tmp_path / "binary.cube"
        path.write_bytes(b"LUT_3D_SIZE 2\n\xff\xfe\x00junk")
        with pytest.raises(LUTValidationError, match="not valid UTF-8"):
            read_cube_file(path)

    def test_invalid_content_reports_path(self, tmp_path):
        path = tmp_path / "broken.cube"
        path.write_text("LUT_3D_SIZE 2\n0 0 0\n", encoding="utf-8")
        with pytest.raises(LUTValidationError) as info:
            read_cube_file(path)
        assert "broken.cube" in str(info.value)
        assert "expected 8 LUT data entries" in str(info.value)


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------
class TestApplyLut:
    def test_identity_nodes_are_exact(self):
        size = 5
        lut = identity_lut(size)
        grid = sample_grid(size)
        out = apply_lut(lut, grid)
        np.testing.assert_allclose(out, grid, atol=1e-12)

    def test_affine_transform_is_reproduced_by_trilinear_interpolation(self):
        # A permutation/scale transform is affine, so trilinear interpolation is exact.
        lut = generate_lut(lambda rgb: np.clip(np.stack((rgb[:, 2], rgb[:, 0], 0.5 * rgb[:, 1] + 0.25 * rgb[:, 2]), axis=-1), 0, 1), 3)
        rng = np.random.default_rng(4)
        rgb = rng.random((300, 3))
        expected = np.stack((rgb[:, 2], rgb[:, 0], 0.5 * rgb[:, 1] + 0.25 * rgb[:, 2]), axis=-1)
        np.testing.assert_allclose(apply_lut(lut, rgb), expected, atol=1e-12)

    def test_constant_non_identity_lut(self):
        lut = generate_lut(lambda rgb: np.tile([0.25, 0.5, 0.75], (rgb.shape[0], 1)), 2)
        rgb = np.random.default_rng(1).random((20, 20, 3))
        out = apply_lut(lut, rgb)
        assert out.shape == (20, 20, 3)
        np.testing.assert_allclose(out, np.broadcast_to([0.25, 0.5, 0.75], out.shape), atol=1e-12)

    def test_inputs_are_clipped_and_output_stays_unit_range(self):
        lut = make_lut(3)
        rgb = np.array([[-5.0, -0.1, 0.5], [0.2, 0.3, 2.0], [-1.0, 3.0, 0.0], [0.0, 0.0, 1.0]])
        out = apply_lut(lut, rgb)
        assert np.all((out >= 0.0) & (out <= 1.0))
        np.testing.assert_allclose(out[0], apply_lut(lut, np.array([[0.0, 0.0, 0.5]]))[0], atol=1e-12)
        np.testing.assert_allclose(out[1], apply_lut(lut, np.array([[0.2, 0.3, 1.0]]))[0], atol=1e-12)

    @pytest.mark.parametrize("shape", [(3,), (1, 3), (7, 3), (4, 5, 3), (2, 3, 4, 3)])
    def test_preserves_arbitrary_leading_dimensions(self, shape):
        lut = make_lut(3)
        rgb = np.random.default_rng(2).random(shape)
        out = apply_lut(lut, rgb)
        assert out.shape == shape and out.dtype == np.float64
        flat = apply_lut(lut, rgb.reshape(-1, 3)).reshape(shape)
        np.testing.assert_array_equal(out, flat)

    def test_empty_input(self):
        lut = make_lut(2)
        out = apply_lut(lut, np.empty((0, 3)))
        assert out.shape == (0, 3) and out.dtype == np.float64

    def test_chunking_does_not_change_results(self, tmp_path, monkeypatch):
        module = __import__("ai_colorist.lut.lut_validator", fromlist=["x"])
        lut = make_lut(5)
        rgb = np.random.default_rng(9).random((2500, 3))
        full = apply_lut(lut, rgb)
        monkeypatch.setattr(module, "_APPLY_CHUNK", 97)
        chunked = apply_lut(lut, rgb)
        np.testing.assert_array_equal(full, chunked)

    def test_invalid_inputs(self):
        lut = make_lut(2)
        for bad in (np.zeros(4), np.zeros((2, 2)), np.zeros(2), "rgb"):
            with pytest.raises(ValueError):
                apply_lut(lut, bad)
        bad_lut = LUT3D(size=2, data=np.full((2, 2, 2, 3), 5.0))
        with pytest.raises(LUTValidationError):
            apply_lut(bad_lut, np.zeros((2, 3)))

    def test_apply_lut_rgb8_rounds_and_keeps_uint8(self):
        lut = make_lut(5)
        rgb8 = np.array([[[0, 0, 0], [255, 255, 255], [128, 64, 200], [10, 250, 30]]], dtype=np.uint8)
        float_result = apply_lut(lut, rgb8.astype(np.float64) / 255.0)
        expected = np.clip(np.rint(float_result * 255.0), 0.0, 255.0).astype(np.uint8)
        out = apply_lut_rgb8(lut, rgb8)
        assert out.dtype == np.uint8 and out.shape == rgb8.shape
        np.testing.assert_array_equal(out, expected)

    def test_apply_lut_rgb8_identity_matches_within_rounding(self):
        lut = identity_lut(65)
        values = np.arange(256, dtype=np.uint8).reshape(16, 16, 1)
        rgb8 = np.repeat(values, 3, axis=2)
        out = apply_lut_rgb8(lut, rgb8)
        assert np.max(np.abs(out.astype(int) - rgb8.astype(int))) <= 1
        assert np.mean(np.abs(out.astype(int) - rgb8.astype(int))) < 0.1


# ---------------------------------------------------------------------------
# Independent interoperability check with ffmpeg's own lut3d filter
# ---------------------------------------------------------------------------
def _ffmpeg_executable() -> str | None:
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


@pytest.mark.skipif(_ffmpeg_executable() is None, reason="bundled ffmpeg is not available")
class TestFfmpegLut3dInterop:
    """Proves the exported .cube is understood by an independent 3D-LUT engine."""

    def _run_ffmpeg_lut3d(self, tmp_path: Path, cube_name: str, rgb8: np.ndarray) -> np.ndarray:
        ffmpeg = _ffmpeg_executable()
        assert ffmpeg is not None
        height, width = rgb8.shape[:2]
        source = tmp_path / "source.rgb"
        rendered = tmp_path / "rendered.rgb"
        source.write_bytes(np.ascontiguousarray(rgb8, dtype=np.uint8).tobytes())
        if rendered.exists():
            rendered.unlink()
        # The .cube name is passed bare (relative to cwd) so the Windows drive
        # colon never conflicts with ffmpeg's filter option parser.
        command = [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-s",
            f"{width}x{height}",
            "-i",
            source.name,
            "-vf",
            f"lut3d=file={cube_name}",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            rendered.name,
        ]
        completed = subprocess.run(
            command, cwd=str(tmp_path), capture_output=True, timeout=60, stdin=subprocess.DEVNULL
        )
        assert completed.returncode == 0, completed.stderr.decode("utf-8", errors="replace")
        raw = rendered.read_bytes()
        assert len(raw) == height * width * 3
        return np.frombuffer(raw, dtype=np.uint8).reshape(height, width, 3)

    def test_written_cube_is_applied_identically_by_ffmpeg(self, tmp_path):
        # Smooth, non-trivial grade: tone curve + channel mixer + saturation-ish cross terms.
        def transform(rgb):
            r, g, b = rgb[:, 0], rgb[:, 1], rgb[:, 2]
            return np.clip(
                np.stack(
                    (
                        0.88 * r + 0.12 * g + 0.03,
                        0.80 * g + 0.15 * b + 0.04,
                        0.85 * b + 0.10 * r + 0.02,
                    ),
                    axis=-1,
                ),
                0.0,
                1.0,
            )

        size = 33
        lut = generate_lut(transform, size, title="FFmpeg interop")
        cube_path = tmp_path / "interop.cube"
        write_cube(lut, cube_path)

        rng = np.random.default_rng(2026)
        # Include smooth gradients and extremes, not just uniform noise.
        yy, xx = np.mgrid[0:48, 0:64]
        gradient = np.stack((xx / 63.0, yy / 47.0, 1.0 - xx / 63.0), axis=-1)
        rgb8 = np.rint(gradient * 255.0).astype(np.uint8)
        rgb8[:8, :16] = rng.integers(0, 256, size=(8, 16, 3), dtype=np.uint8)
        rgb8[:8, 16:32] = 0
        rgb8[:8, 32:48] = 255

        ffmpeg_out = self._run_ffmpeg_lut3d(tmp_path, cube_path.name, rgb8)

        ours_float = apply_lut(lut, rgb8.astype(np.float64) / 255.0)
        ours = np.clip(np.rint(ours_float * 255.0), 0.0, 255.0).astype(np.uint8)

        abs_diff = np.abs(ffmpeg_out.astype(np.int32) - ours.astype(np.int32))
        mae = float(abs_diff.mean())
        max_error = int(abs_diff.max())
        assert mae <= 1.0, f"ffmpeg lut3d MAE {mae:.3f} levels exceeds tolerance"
        assert max_error <= 2, f"ffmpeg lut3d max error {max_error} levels exceeds tolerance"
        # ffmpeg's lut3d uses tetrahedral interpolation by default while ours is
        # trilinear, so off-node samples may differ by one level; the two engines
        # must still agree on the look to within 1/255 essentially everywhere.
        within_one = float(np.mean(abs_diff <= 1))
        assert within_one > 0.99, f"only {within_one:.4%} of channels agree within 1 level"
        assert float(np.mean(abs_diff == 0)) > 0.5
