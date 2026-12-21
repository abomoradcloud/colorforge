"""Computer-vision style image analysis and colour statistics.

All statistics are computed from a bounded working copy of the image
(downscaled so the longest side is <= ``max_dim``, default
``ANALYSIS_MAX_DIM``) so that very large files stay fast and memory-safe.

Every report is a frozen dataclass tree that converts to JSON-friendly Python
objects through ``to_dict()``.
"""

from __future__ import annotations

from dataclasses import dataclass, fields, is_dataclass
from typing import Any

import numpy as np

from ai_colorist.core.color_spaces import chroma, lab_to_rgb8, rgb8_to_lab
from ai_colorist.utils.config import ANALYSIS_MAX_DIM
from ai_colorist.utils.errors import AnalysisError
from ai_colorist.utils.image_utils import resize_rgb_max

# --- Fixed analysis parameters (CONTRACT) -----------------------------------
HISTOGRAM_BINS = 32
L_RANGE: tuple[float, float] = (0.0, 100.0)
A_RANGE: tuple[float, float] = (-80.0, 80.0)
B_RANGE: tuple[float, float] = (-80.0, 80.0)
TONE_SHADOW_MAX = 100.0 / 3.0  # L* < 33.33 -> shadows
TONE_HIGHLIGHT_MIN = 200.0 / 3.0  # L* >= 66.67 -> highlights
PERCENTILES: tuple[int, ...] = (1, 5, 25, 50, 75, 95, 99)
ROBUST_SIGMA_FACTOR = 1.4826
CLIP_LOW = 2  # 8-bit level at or below which a channel counts as crushed
CLIP_HIGH = 253  # 8-bit level at or above which a channel counts as blown
DOMINANT_COLOR_COUNT = 5
MAX_PIXELS_FOR_CLUSTERING = 6000
FLAT_LUMA_STD_MAX = 15.0  # heuristic for washed-out / Log-like images
FLAT_CHROMA_P90_MAX = 28.0


# --- Private helpers --------------------------------------------------------
def _to_jsonable(value: Any) -> Any:
    """Recursively convert dataclasses, tuples, arrays and NumPy scalars."""
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: _to_jsonable(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, dict):
        return {str(key): _to_jsonable(item) for key, item in value.items()}
    if isinstance(value, np.ndarray):
        return _to_jsonable(value.tolist())
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(item) for item in value]
    if isinstance(value, np.generic):
        return value.item()
    return value


def _channel_stats(values: np.ndarray) -> ChannelStats:
    """Mean / standard deviation / min / max of one 0..255 channel."""
    data = np.asarray(values, dtype=np.float64).reshape(-1)
    return ChannelStats(
        mean=float(np.mean(data)),
        std=float(np.std(data)),
        minimum=float(np.min(data)),
        maximum=float(np.max(data)),
    )


def _lab_stats(lab_pixels: np.ndarray) -> LabStats:
    """Per-channel Lab statistics with robust MAD-based scale."""
    means: list[float] = []
    stds: list[float] = []
    medians: list[float] = []
    mads: list[float] = []
    robust_scales: list[float] = []
    percentiles: list[tuple[float, ...]] = []
    for channel_index in range(3):
        channel = np.asarray(lab_pixels[:, channel_index], dtype=np.float64)
        mean = float(np.mean(channel))
        median = float(np.median(channel))
        mad = float(np.median(np.abs(channel - median)))
        means.append(mean)
        stds.append(float(np.std(channel)))
        medians.append(median)
        mads.append(mad)
        robust_scales.append(ROBUST_SIGMA_FACTOR * mad)
        percentiles.append(tuple(float(v) for v in np.percentile(channel, PERCENTILES)))
    return LabStats(
        mean=(means[0], means[1], means[2]),
        std=(stds[0], stds[1], stds[2]),
        median=(medians[0], medians[1], medians[2]),
        mad=(mads[0], mads[1], mads[2]),
        robust_scale=(robust_scales[0], robust_scales[1], robust_scales[2]),
        percentiles=(percentiles[0], percentiles[1], percentiles[2]),
    )


def _chroma_stats(chroma_values: np.ndarray) -> ChromaStats:
    """Statistics of per-pixel chroma C*ab."""
    values = np.asarray(chroma_values, dtype=np.float64).reshape(-1)
    median = float(np.median(values))
    mad = float(np.median(np.abs(values - median)))
    return ChromaStats(
        mean=float(np.mean(values)),
        std=float(np.std(values)),
        median=median,
        p90=float(np.percentile(values, 90.0)),
        p99=float(np.percentile(values, 99.0)),
        mad=mad,
        robust_scale=ROBUST_SIGMA_FACTOR * mad,
    )


def _tone_zone_stats(
    name: str,
    l_range: tuple[float, float],
    zone_mask: np.ndarray,
    lab_pixels: np.ndarray,
    chroma_values: np.ndarray,
    total_pixels: int,
) -> ToneZoneStats:
    """Colour tendency and population share for one luminance zone."""
    count = int(np.count_nonzero(zone_mask))
    if count == 0 or total_pixels <= 0:
        return ToneZoneStats(
            name=name,
            l_range=l_range,
            fraction=0.0,
            mean_lab=None,
            mean_chroma=None,
        )
    zone_mean = np.mean(lab_pixels[zone_mask], axis=0)
    return ToneZoneStats(
        name=name,
        l_range=l_range,
        fraction=float(count) / float(total_pixels),
        mean_lab=(float(zone_mean[0]), float(zone_mean[1]), float(zone_mean[2])),
        mean_chroma=float(np.mean(chroma_values[zone_mask])),
    )


def _normalised_histogram(
    values: np.ndarray,
    value_range: tuple[float, float],
) -> tuple[float, ...]:
    """32-bin probability histogram over ``value_range`` (floats summing to 1)."""
    counts, _ = np.histogram(
        np.asarray(values, dtype=np.float64).reshape(-1),
        bins=HISTOGRAM_BINS,
        range=(float(value_range[0]), float(value_range[1])),
    )
    counts = counts.astype(np.float64)
    total = float(np.sum(counts))
    if not np.isfinite(total) or total <= 0.0:
        counts = np.full(HISTOGRAM_BINS, 1.0 / HISTOGRAM_BINS, dtype=np.float64)
    else:
        counts /= total
    return tuple(float(v) for v in counts)


def _validate_histogram(hist: np.ndarray, name: str) -> np.ndarray:
    """Validate a 1-D histogram and return a defensive probability copy."""
    arr = np.asarray(hist, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError(f"{name} must be a 1-D histogram array; got shape {arr.shape!r}.")
    if arr.size == 0:
        raise ValueError(f"{name} must contain at least one bin.")
    if not np.all(np.isfinite(arr)):
        raise ValueError(f"{name} contains non-finite values.")
    if np.any(arr < 0.0):
        raise ValueError(f"{name} contains negative values.")
    total = float(np.sum(arr))
    if not np.isfinite(total) or total <= 0.0:
        raise ValueError(f"{name} must have a positive sum.")
    return arr / total


@dataclass(frozen=True)
class ChannelStats:
    """Statistics of one 8-bit sRGB channel in 0..255 units."""

    mean: float
    std: float
    minimum: float
    maximum: float


@dataclass(frozen=True)
class LabStats:
    """Per-channel statistics of CIELAB over the analysed sample.

    Attributes
    ----------
    mean, std : 3-tuples (L*, a*, b*)
    median, mad, robust_scale : 3-tuples; ``robust_scale = 1.4826 * mad``
    percentiles : tuple of 3 tuples, one per channel, ordered like
        ``PERCENTILES`` (1, 5, 25, 50, 75, 95, 99).
    """

    mean: tuple[float, float, float]
    std: tuple[float, float, float]
    median: tuple[float, float, float]
    mad: tuple[float, float, float]
    robust_scale: tuple[float, float, float]
    percentiles: tuple[tuple[float, ...], tuple[float, ...], tuple[float, ...]]


@dataclass(frozen=True)
class ChromaStats:
    """Distribution of chroma C*ab = hypot(a*, b*)."""

    mean: float
    std: float
    median: float
    p90: float
    p99: float
    mad: float
    robust_scale: float


@dataclass(frozen=True)
class ToneZoneStats:
    """Colour tendency inside one luminance zone."""

    name: str  # "shadows" | "midtones" | "highlights"
    l_range: tuple[float, float]  # [low, high) in L*, high may be 100.0 for highlights (inclusive)
    fraction: float  # share of analysed pixels in this zone, 0..1
    mean_lab: tuple[float, float, float] | None  # None when the zone is empty
    mean_chroma: float | None  # None when the zone is empty


@dataclass(frozen=True)
class DominantColor:
    """One dominant colour cluster (k-means in Lab)."""

    lab: tuple[float, float, float]
    srgb: tuple[int, int, int]
    hex: str  # "#rrggbb"
    weight: float  # share of sampled pixels, 0..1


@dataclass(frozen=True)
class ClippingStats:
    """Channel clipping indicators, all fractions of analysed pixels in 0..1.

    * ``black_fraction``: all three channels <= CLIP_LOW (visually black)
    * ``white_fraction``: all three channels >= CLIP_HIGH (visually white)
    * ``shadow_clip_fraction``: any channel <= CLIP_LOW
    * ``highlight_clip_fraction``: any channel >= CLIP_HIGH
    """

    black_fraction: float
    white_fraction: float
    shadow_clip_fraction: float
    highlight_clip_fraction: float


@dataclass(frozen=True)
class ImageAnalysisReport:
    """Complete structured analysis of one image."""

    width: int  # original image dimensions
    height: int
    sample_count: int  # pixels actually analysed after downscaling
    rgb_channels: tuple[ChannelStats, ChannelStats, ChannelStats]  # R, G, B in 0..255
    lab: LabStats
    chroma: ChromaStats
    tone_zones: tuple[ToneZoneStats, ToneZoneStats, ToneZoneStats]  # shadows, midtones, highlights
    dominant_colors: tuple[DominantColor, ...]
    clipping: ClippingStats
    histograms: dict[str, tuple[float, ...]]  # keys "L", "a", "b"; each HISTOGRAM_BINS floats summing to ~1
    looks_flat: bool  # heuristic: washed-out / Log-like (std L* low and chroma p90 low)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable dictionary (tuples become lists)."""
        return _to_jsonable(self)


def analyze_image(
    rgb: np.ndarray,
    *,
    max_dim: int = ANALYSIS_MAX_DIM,
    dominant_color_count: int = DOMINANT_COLOR_COUNT,
    seed: int = 0,
) -> ImageAnalysisReport:
    """Analyse a ``uint8`` RGB image ``(H, W, 3)``.

    Raises :class:`ai_colorist.utils.errors.AnalysisError` for empty, mis-shaped
    or non-uint8 input.  Downscales with :func:`ai_colorist.utils.image_utils.resize_rgb_max`
    before computing statistics.  Deterministic for a given input image.
    """
    if not isinstance(rgb, np.ndarray):
        raise AnalysisError(
            "Image data must be a NumPy uint8 array with shape (height, width, 3); "
            f"got {type(rgb).__name__}."
        )
    if rgb.dtype != np.uint8:
        raise AnalysisError(
            f"Image data must be 8-bit uint8 RGB (got dtype {rgb.dtype}). "
            "Convert the image to uint8 sRGB before analysing it."
        )
    if rgb.ndim != 3 or rgb.shape[2] != 3:
        raise AnalysisError(
            f"Image data must have shape (height, width, 3) for RGB; got {rgb.shape!r}. "
            "Drop any alpha channel or convert greyscale images to RGB first."
        )
    if rgb.shape[0] <= 0 or rgb.shape[1] <= 0:
        raise AnalysisError(
            f"The image is empty (shape {rgb.shape!r}); load an image with at least one pixel."
        )
    if max_dim < 1:
        raise AnalysisError(f"max_dim must be at least 1 pixel; got {max_dim!r}.")

    height, width = int(rgb.shape[0]), int(rgb.shape[1])
    working = resize_rgb_max(rgb, max_dim)
    pixels = np.ascontiguousarray(working).reshape(-1, 3)
    sample_count = int(pixels.shape[0])
    if sample_count == 0:
        raise AnalysisError("The image contains no pixels to analyse.")

    lab_pixels = np.asarray(rgb8_to_lab(pixels), dtype=np.float64)
    if lab_pixels.shape != (sample_count, 3):
        raise AnalysisError(
            "Colour conversion returned unexpected Lab data while analysing the image "
            f"(expected {(sample_count, 3)}, got {lab_pixels.shape!r})."
        )

    # --- 8-bit sRGB channel statistics (0..255 units) ------------------------
    rgb_channels = (
        _channel_stats(pixels[:, 0]),
        _channel_stats(pixels[:, 1]),
        _channel_stats(pixels[:, 2]),
    )

    # --- CIELAB statistics and chroma ----------------------------------------
    lab_stats = _lab_stats(lab_pixels)
    chroma_values = np.asarray(chroma(lab_pixels), dtype=np.float64).reshape(-1)
    if chroma_values.shape[0] != sample_count:
        raise AnalysisError(
            "Chroma computation returned unexpected data while analysing the image."
        )
    chroma_stats = _chroma_stats(chroma_values)

    # --- Tone zones ----------------------------------------------------------
    luma = lab_pixels[:, 0]
    shadow_mask = luma < TONE_SHADOW_MAX
    midtone_mask = (luma >= TONE_SHADOW_MAX) & (luma < TONE_HIGHLIGHT_MIN)
    highlight_mask = luma >= TONE_HIGHLIGHT_MIN
    tone_zones = (
        _tone_zone_stats(
            "shadows",
            (0.0, TONE_SHADOW_MAX),
            shadow_mask,
            lab_pixels,
            chroma_values,
            sample_count,
        ),
        _tone_zone_stats(
            "midtones",
            (TONE_SHADOW_MAX, TONE_HIGHLIGHT_MIN),
            midtone_mask,
            lab_pixels,
            chroma_values,
            sample_count,
        ),
        _tone_zone_stats(
            "highlights",
            (TONE_HIGHLIGHT_MIN, float(L_RANGE[1])),
            highlight_mask,
            lab_pixels,
            chroma_values,
            sample_count,
        ),
    )

    # --- Clipping indicators -------------------------------------------------
    black_mask = np.all(pixels <= CLIP_LOW, axis=1)
    white_mask = np.all(pixels >= CLIP_HIGH, axis=1)
    shadow_clip_mask = np.any(pixels <= CLIP_LOW, axis=1)
    highlight_clip_mask = np.any(pixels >= CLIP_HIGH, axis=1)
    inv_count = 1.0 / float(sample_count)
    clipping = ClippingStats(
        black_fraction=float(np.count_nonzero(black_mask)) * inv_count,
        white_fraction=float(np.count_nonzero(white_mask)) * inv_count,
        shadow_clip_fraction=float(np.count_nonzero(shadow_clip_mask)) * inv_count,
        highlight_clip_fraction=float(np.count_nonzero(highlight_clip_mask)) * inv_count,
    )

    # --- Normalised Lab histograms -------------------------------------------
    histograms: dict[str, tuple[float, ...]] = {
        "L": _normalised_histogram(luma, L_RANGE),
        "a": _normalised_histogram(lab_pixels[:, 1], A_RANGE),
        "b": _normalised_histogram(lab_pixels[:, 2], B_RANGE),
    }

    # --- Flat / washed-out heuristic -----------------------------------------
    looks_flat = bool(
        lab_stats.std[0] < FLAT_LUMA_STD_MAX and chroma_stats.p90 < FLAT_CHROMA_P90_MAX
    )

    # --- Deterministic dominant colours --------------------------------------
    dominant_colors = find_dominant_colors(
        lab_pixels,
        k=int(dominant_color_count),
        seed=int(seed),
    )

    return ImageAnalysisReport(
        width=width,
        height=height,
        sample_count=sample_count,
        rgb_channels=rgb_channels,
        lab=lab_stats,
        chroma=chroma_stats,
        tone_zones=tone_zones,
        dominant_colors=dominant_colors,
        clipping=clipping,
        histograms=histograms,
        looks_flat=looks_flat,
    )


def find_dominant_colors(
    lab_pixels: np.ndarray,
    *,
    k: int = DOMINANT_COLOR_COUNT,
    seed: int = 0,
) -> tuple[DominantColor, ...]:
    """Deterministic k-means (Lab) palette extraction.

    ``lab_pixels`` is ``(N, 3)``.  Uses k-means++ initialisation with a fixed
    NumPy ``Generator`` seeded with ``seed`` and a bounded number of iterations.
    Duplicate/empty clusters are dropped.  Returns colours sorted by descending
    weight (ties broken by centroid order).  Weights sum to ~1.0.
    """
    points = np.asarray(lab_pixels, dtype=np.float64)
    if points.size == 0:
        return ()
    if points.ndim != 2 or points.shape[1] != 3:
        raise ValueError(f"lab_pixels must have shape (N, 3); got {points.shape!r}.")
    if k <= 0:
        return ()
    k_int = int(k)
    if k_int <= 0:
        return ()

    # Ignore non-finite rows defensively; they cannot be clustered meaningfully.
    finite_mask = np.all(np.isfinite(points), axis=1)
    if not np.all(finite_mask):
        points = points[finite_mask]
        if points.shape[0] == 0:
            return ()

    # Deterministic evenly-spaced subsample for bounded cost.
    if points.shape[0] > MAX_PIXELS_FOR_CLUSTERING:
        indices = np.rint(
            np.linspace(0.0, float(points.shape[0] - 1), MAX_PIXELS_FOR_CLUSTERING)
        ).astype(np.intp)
        samples = points[indices]
    else:
        samples = points
    samples = np.ascontiguousarray(samples, dtype=np.float64)
    n_samples = int(samples.shape[0])
    if n_samples == 0:
        return ()

    # Never request more clusters than there are distinct colours.
    unique_points = np.unique(samples, axis=0)
    n_unique = int(unique_points.shape[0])
    if n_unique == 0:
        return ()
    n_clusters = min(k_int, n_unique)

    # --- k-means++ initialisation on the distinct colours --------------------
    rng = np.random.default_rng(seed)
    centroids = np.empty((n_clusters, 3), dtype=np.float64)
    first_index = int(rng.integers(0, n_unique))
    centroids[0] = unique_points[first_index]
    closest_sq = np.sum((unique_points - centroids[0]) ** 2, axis=1)
    chosen = 1
    while chosen < n_clusters:
        total_distance = float(np.sum(closest_sq))
        if not np.isfinite(total_distance) or total_distance <= 0.0:
            break
        cdf = np.cumsum(closest_sq / total_distance)
        cdf[-1] = 1.0
        index = int(np.searchsorted(cdf, float(rng.random()), side="right"))
        if index >= n_unique:
            index = n_unique - 1
        if closest_sq[index] <= 0.0:
            positive = np.flatnonzero(closest_sq > 0.0)
            if positive.size == 0:
                break
            index = int(positive[0])
        centroids[chosen] = unique_points[index]
        distance_to_new = np.sum((unique_points - centroids[chosen]) ** 2, axis=1)
        closest_sq = np.minimum(closest_sq, distance_to_new)
        chosen += 1
    centroids = centroids[:chosen]
    n_clusters = chosen
    if n_clusters == 0:
        return ()

    # --- Lloyd iterations (bounded) ------------------------------------------
    max_iterations = 30
    labels = np.full(n_samples, -1, dtype=np.int64)
    for _ in range(max_iterations):
        dist_sq = np.sum((samples[:, None, :] - centroids[None, :, :]) ** 2, axis=2)
        new_labels = np.argmin(dist_sq, axis=1).astype(np.int64)
        if np.array_equal(new_labels, labels):
            labels = new_labels
            break
        labels = new_labels
        updated = centroids.copy()
        for cluster_index in range(n_clusters):
            member_mask = labels == cluster_index
            if np.any(member_mask):
                updated[cluster_index] = np.mean(samples[member_mask], axis=0)
        shift = float(np.max(np.abs(updated - centroids)))
        centroids = updated
        if shift <= 1e-12:
            break

    # Final assignment against the final centroids, then per-cluster means.
    dist_sq = np.sum((samples[:, None, :] - centroids[None, :, :]) ** 2, axis=2)
    labels = np.argmin(dist_sq, axis=1).astype(np.int64)
    clusters: list[tuple[np.ndarray, int]] = []
    for cluster_index in range(n_clusters):
        member_mask = labels == cluster_index
        count = int(np.count_nonzero(member_mask))
        if count == 0:
            # Empty clusters are dropped rather than reported as phantom colours.
            continue
        center = np.mean(samples[member_mask], axis=0)
        merged = False
        for existing_index, (existing_center, existing_count) in enumerate(clusters):
            if np.allclose(center, existing_center, rtol=0.0, atol=1e-9):
                total_count = existing_count + count
                merged_center = (
                    existing_center * float(existing_count) + center * float(count)
                ) / float(total_count)
                clusters[existing_index] = (merged_center, total_count)
                merged = True
                break
        if not merged:
            clusters.append((center, count))

    # Descending weight; Python's stable sort keeps centroid order on ties.
    clusters.sort(key=lambda item: -item[1])

    result: list[DominantColor] = []
    for center, count in clusters:
        rgb8 = np.asarray(
            lab_to_rgb8(center.reshape(1, 3)),
            dtype=np.int64,
        ).reshape(-1)
        r = int(np.clip(int(rgb8[0]), 0, 255))
        g = int(np.clip(int(rgb8[1]), 0, 255))
        b = int(np.clip(int(rgb8[2]), 0, 255))
        result.append(
            DominantColor(
                lab=(float(center[0]), float(center[1]), float(center[2])),
                srgb=(r, g, b),
                hex=f"#{r:02x}{g:02x}{b:02x}",
                weight=float(count) / float(n_samples),
            )
        )
    return tuple(result)


def wasserstein_1d(hist_a: np.ndarray, hist_b: np.ndarray, value_range: tuple[float, float]) -> float:
    """1D Wasserstein-1 (earth mover's) distance between two normalised histograms.

    Returned in channel units (e.g. L* points) assuming uniform bins spanning
    ``value_range``.
    """
    a = _validate_histogram(hist_a, "hist_a")
    b = _validate_histogram(hist_b, "hist_b")
    if a.shape[0] != b.shape[0]:
        raise ValueError(
            "hist_a and hist_b must have the same number of bins; "
            f"got {a.shape[0]} and {b.shape[0]}."
        )
    try:
        low, high = value_range
        low_f = float(low)
        high_f = float(high)
    except (TypeError, ValueError) as exc:
        raise ValueError("value_range must be a (low, high) pair of numbers.") from exc
    if not (np.isfinite(low_f) and np.isfinite(high_f)) or high_f <= low_f:
        raise ValueError(
            "value_range must have finite increasing bounds with high > low; "
            f"got {value_range!r}."
        )
    bin_width = (high_f - low_f) / float(a.shape[0])
    return float(np.sum(np.abs(np.cumsum(a) - np.cumsum(b))) * bin_width)


def histogram_intersection(hist_a: np.ndarray, hist_b: np.ndarray) -> float:
    """Histogram intersection ``sum(min(a, b))`` in ``[0, 1]`` for normalised histograms."""
    a = _validate_histogram(hist_a, "hist_a")
    b = _validate_histogram(hist_b, "hist_b")
    if a.shape[0] != b.shape[0]:
        raise ValueError(
            "hist_a and hist_b must have the same number of bins; "
            f"got {a.shape[0]} and {b.shape[0]}."
        )
    overlap = float(np.sum(np.minimum(a, b)))
    return float(min(1.0, max(0.0, overlap)))
