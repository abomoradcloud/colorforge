# Colour Pipeline — Abomorad ColorForge v1.0.0

This document describes what the application does to pixels, in order, with the exact math and the assumptions behind it. Source of truth for signatures is the code; this file explains the *why* and the *how much*.

---

## 1. What kind of transformation this is

v1.0 (unchanged from the v0.1 pipeline) computes a **single global colour transformation**: one function `f: RGB -> RGB` applied identically to every pixel, independent of position, neighbours or time. That is exactly the class of operation a 3D LUT can represent.

It is **not**:

- a local adjustment (masks, power windows, qualifiers, tracked shapes),
- a spatial effect (blur, glow, halation, film grain, sharpening, lens flare),
- a temporal effect (flicker, transitions, motion-dependent grade),
- an automatic DaVinci Resolve operation (no node graph is created or edited).

The reference image therefore contributes only its **statistical colour signature**: overall colour balance (a*/b*), saturation spread, brightness level, contrast and luminance distribution. Composition, objects and lighting direction in the reference are not transferred.

## 2. Input assumptions (Stage 1 — validation, Stage 2 — normalisation)

| Item | Behaviour |
| --- | --- |
| Input colour space | **Rec.709 / sRGB display-referred, 8-bit**. Treated identically because the primaries match and the transfer curves are close. |
| Output of the LUT | Rec.709 / sRGB display-referred encoded RGB in `[0, 1]`. |
| Log footage | **Not decoded.** A LUT built for Rec.709 must be applied *after* Log footage has been normalised (e.g. Resolve colour-space transform or camera LUT to Rec.709). The UI states this persistently and warns on flat/Log-like images (`looks_flat` heuristic). |
| HDR / wide gamut | Not supported. Video probe adds a warning if ffmpeg reports bt2020 / PQ / HLG. |
| Embedded ICC profiles | Detected via Pillow `ImageCms`; sRGB profiles are noted, non-sRGB or unreadable profiles produce a warning that pixels are interpreted as sRGB **without** colour management. |
| Still formats | PNG, JPEG, BMP, TIFF, WebP (first frame for multi-frame files). |
| Video | Any format the bundled ffmpeg decodes; one frame is exported as PNG through ffmpeg's default YUV→RGB conversion. |
| Alpha | Dropped with a warning. |
| 16-bit grayscale | Scaled to 8-bit with a warning. Floating-point TIFF (`F`) is rejected. |
| EXIF orientation | Applied on load. |
| Size limit | 100 megapixels per image. |

Analysis and preview run on bounded copies (longest side ≤ 1024 px for analysis, ≤ 1280 px for preview) so 24 MP photos do not exhaust memory. The LUT is resolution-independent and applies to the full-resolution clip in Resolve.

## 3. Colour-space math (`core/color_spaces.py`)

1. **sRGB decode** (IEC 61966-2-1), input clipped to `[0, 1]`:

   `linear = c / 12.92` if `c <= 0.04045`, else `((c + 0.055) / 1.055) ** 2.4`

2. **Linear sRGB → XYZ (D65)** with the IEC 61966-2-1 matrix:

   ```
   [0.4124564  0.3575761  0.1804375]
   [0.2126729  0.7151522  0.0721750]
   [0.0193339  0.1191920  0.9503041]
   ```

3. **XYZ → CIELAB** (D65 white `(0.95047, 1.0, 1.08883)`, 2° observer):

   `f(t) = t^(1/3)` for `t > (6/29)^3 ≈ 0.008856`, else `t / (3*(6/29)^2) + 4/29`
   `L* = 116 f(Y/Yn) - 16`, `a* = 500 (f(X/Xn) - f(Y/Yn))`, `b* = 200 (f(Y/Yn) - f(Z/Zn))`

4. **Inverse**: Lab → XYZ → linear sRGB (raw, unclipped) → sRGB encode with clipping.

Reference values (D65): sRGB white → `(100, 0, 0)`; sRGB red → `(53.2408, 80.0925, 67.2032)`; sRGB 50 % grey → `L* = 76.0693, a* = b* = 0`.

5. **Gamut mapping** (`map_lab_to_srgb(..., gamut_map=True)`): clamp L* to `[0, 100]`; for out-of-gamut colours keep L* and hue and binary-search a chroma scale `t ∈ [0, 1]` (20 iterations) until the raw linear RGB lies in `[0, 1]^3`; then encode. This avoids hard per-channel clipping that would shift hue.

## 4. Image analysis (`core/color_analysis.py`)

Computed per image on the ≤ 1024 px working copy:

- **RGB channel statistics** (0–255): mean, standard deviation, min, max.
- **Lab distribution**: mean, standard deviation, median, MAD, **robust sigma = 1.4826 × MAD**, percentiles (1, 5, 25, 50, 75, 95, 99) for L*, a*, b*.
- **Chroma** `C*ab = hypot(a*, b*)`: mean, std, median, p90, p99, MAD, robust sigma.
- **Tone zones**: shadows `L* < 33.33`, midtones `33.33 ≤ L* < 66.67`, highlights `L* ≥ 66.67`; per zone: pixel share, mean Lab, mean chroma.
- **Dominant colours**: deterministic k-means in Lab (k = 5, k-means++ seeded with 0, at most 6 000 evenly spaced samples, up to 30 iterations, empty clusters dropped), reported as Lab, sRGB, hex and weight.
- **Clipping**: black fraction (all channels ≤ 2), white fraction (all channels ≥ 253), any-channel shadow/highlight clip fractions.
- **Histograms**: 32 bins each for L* `[0, 100]`, a* `[-80, 80]`, b* `[-80, 80]`.
- **`looks_flat` heuristic**: `std(L*) < 15` and `chroma p90 < 28` — flags washed-out images that may be Log footage.

Why robust statistics? A few percent of clipped specular highlights or deep shadows should not move the estimated look. Median and MAD have a 50 % breakdown point, whereas mean and standard deviation can be dragged arbitrarily by outliers.

## 5. Colour transfer (`core/color_transfer.py`)

### 5.1 Model

For each Lab channel `c ∈ {L*, a*, b*}`:

```
c' = center_c + ratio_c * (c - center_c) + shift_c
```

with `center_c` = **target median**, and:

```
raw_shift_c   = clamp(ref_median_c - tgt_median_c, -max_shift_c, +max_shift_c)
raw_ratio_c   = ref_sigma_c / max(tgt_sigma_c, scale_floor_c)
clamped_ratio = clamp(raw_ratio_c, 1 - max_contrast_c, 1 + max_contrast_c)

shift_c = raw_shift_c   * strength_c * intensity
ratio_c = 1 + (clamped_ratio - 1) * strength_c * intensity
```

`strength_c` is `luminance_strength` for L* and `1.0` for a*/b*. `ref_sigma`/`tgt_sigma` are the robust sigmas from §4.

### 5.2 Defaults and safety limits (`TransferConfig`)

| Parameter | Default | Effect |
| --- | --- | --- |
| `intensity` | 1.0 | Global blend: 0 → exact identity, 1 → full look. |
| `luminance_strength` | 0.5 | How strongly brightness and contrast follow the reference. |
| `max_luma_shift` | 10 L* | Cap on mean brightness shift (≈ ±10 L* before the 0.5 strength → ≈ ±5). |
| `max_luma_contrast` | 0.30 | L* contrast ratio limited to `[0.70, 1.30]` (before strength → `[0.85, 1.15]`). |
| `max_chroma_shift` | 10 (a*/b*) | Cap on colour-balance shift (warm/cool, green/magenta). |
| `max_chroma_contrast` | 0.35 | a*/b* spread ratio limited to `[0.65, 1.35]`. |
| `luma_scale_floor` | 1.5 L* | Prevents division by near-zero contrast. |
| `chroma_scale_floor` | 1.0 | Stable behaviour for greyscale targets. |
| `gamut_map` | True | Chroma-preserving out-of-gamut handling. |

### 5.3 Properties

- **Identity at intensity 0**: `ratio = 1`, `shift = 0` for every channel → the preview returns the original pixels exactly and the LUT is an identity LUT.
- **Linear in intensity**: at `k = 0.5` the Lab delta is exactly half of the full look, so the slider behaves predictably.
- **Bounded**: brightness shift ≤ `max_luma_shift × luminance_strength × intensity`; colour balance shift ≤ `max_chroma_shift × intensity`; contrast ratios stay inside the configured bands. Images with extreme exposure or saturation differences cannot produce extreme corrections.
- **Detail-preserving**: the transform is an affine map per channel in Lab — no blur, no resampling, no histogram equalisation. Local contrast is only scaled by the clamped ratio.
- **Outlier-resistant**: built from medians and MADs; ±1 % extreme pixels barely move the model.
- **Deterministic and continuous**: no randomness, no iteration at runtime; a smooth function of the input pixel — exactly what a 3D LUT interpolates.
- **Exposure mismatch is handled cautiously**: a dim reference never forces the target to be dim, because the L* shift is clamped and attenuated by `luminance_strength`, and the UI warns in addition.

### 5.4 Why not histogram matching?

Matching full RGB histograms (or per-channel histogram specification) forces the target's entire pixel distribution onto the reference's, which fails badly when content differs (e.g. a blue-sky frame as reference for a portrait), amplifies noise and outliers, and is not a smooth point-wise function unless rank-matched per image — a per-image rank remap cannot be exported as a single LUT. The robust Lab statistics model is stable, explainable, LUT-representable and bounded.

## 6. Compatibility checks (`core/compatibility.py`)

Computed from the two analyses before generation and shown in the UI:

| Code | Severity | Trigger (defaults) |
| --- | --- | --- |
| `exposure_mismatch` | warning / critical | `|mean L* ref − mean L* target|` > 15 / > 35 |
| `contrast_mismatch` | warning / critical | robust L* sigma ratio outside `[1/1.55, 1.55]` / `[1/2.4, 2.4]` |
| `saturation_mismatch` | warning | chroma median ratio outside `[0.5, 2.0]` |
| `reference_clipping`, `target_clipping` | warning | black or white fraction > 8 % |
| `small_reference`, `small_target` | warning | shorter side < 64 px |
| `grayscale_reference`, `grayscale_target` | info | chroma median < 1.5 |
| `flat_or_log_reference`, `flat_or_log_target` | info | `looks_flat` (reminder to normalise Log → Rec.709) |
| `color_distribution_shift` | info | Wasserstein-1 on a* or b* > 8 Lab units |
| `large_color_distribution_shift` | warning | Wasserstein-1 on a* or b* > 16, or on L* > 22 |
| `compatible` | info | no other issue |

Status: `ok` (no warnings), `caution` (≥ 1 warning), `poor` (≥ 1 critical). Warnings never block generation — the transfer clamps already protect the result.

## 7. Preview, LUT generation and validation (`core/color_engine.py`, `lut/*`)

1. **Preview**: `target.preview_rgb(1280)` (8-bit) → `apply_srgb` (Lab transfer + gamut map) → round to 8-bit. The same array is the "before" image and the sampled source for validation.
2. **LUT**: sample the transform `model.apply_srgb` on an `N × N × N` grid, `N ∈ {17, 33, 65}`, values `k/(N-1)` on each axis. `LUT3D.data[r, g, b]` stores the output; the `.cube` writer emits nodes with **red varying fastest**, 6 decimals, `DOMAIN_MIN 0 0 0`, `DOMAIN_MAX 1 1 1`.
3. **Validation**: apply the generated LUT (trilinear interpolation, as most LUT engines do) to up to 120 000 evenly spaced pixels of the original preview and compare with the direct preview output on the 0–255 scale:
   - MAE, RMSE, P95, P99, max absolute error (8-bit levels),
   - share of channel values within 1 and 2 levels,
   - `within_tolerance = MAE ≤ 1.0 and P95 ≤ 2.0`.

   Expected error: near zero at 33 and 65; 17-point LUTs are slightly coarser but still well under the tolerance for smooth transforms. Errors grow only where the transform changes rapidly (strong clipping / saturated colours).
4. **Export**: atomic write (temp file + `os.replace`), then the file is read back, validated again, and compared entry-by-entry with the in-memory LUT (tolerance 1e-5; 6-decimal rounding is ≤ 5e-7). Export reports the full path, size, entries and verification state.

## 8. Using the LUT in DaVinci Resolve 21 Free

1. Bring the clip into a **Rec.709 timeline**. If the source is Log or HDR, normalise it first with a Colour Space Transform or camera LUT so the signal entering the graded node is Rec.709 display-referred.
2. Colour page → open the **LUTs** panel → right-click → **Import LUT…** → choose the exported `.cube` file (or copy it to Resolve's LUT folder and refresh).
3. Apply it manually on a dedicated node (e.g. after primary balance). Reduce the node's Key Output Gain or blend opacity to taste.
4. The LUT is a **global look**. It contains no masks, windows, qualifiers, grain, glow or node graph. Those remain manual Resolve work.

## 9. Known limitations

- Global colour only; no spatial analysis or transfer.
- Rec.709/sRGB 8-bit interpretation only; no ICC-managed conversion, no Log/HDR decoding.
- Dominant-colour extraction is k-means in Lab; it is a summary, not semantic object recognition.
- The compatibility `looks_flat` heuristic can flag intentionally low-contrast images; it is informational.
- Preview is computed on a downscaled copy (≤ 1280 px); LUT validation therefore samples that working copy rather than every original pixel.
- An identity (0 % intensity) LUT is still exportable; it is a valid no-op LUT.
