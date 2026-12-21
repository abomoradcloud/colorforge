"""Generate the Abomorad ColorForge brand icon (``assets/colorforge.ico`` + ``.png``).

The mark is an isometric 3D-LUT cube: an amber top face, teal left face and
coral right face, each subdivided into an interpolated lattice of nodes, on a
dark rounded tile.  It is drawn procedurally so the assets can be rebuilt at
any time with ``python tools/make_brand_assets.py``.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"

DESIGN = 1024
SS = 2  # supersampling factor
S = DESIGN * SS


def _px(point: tuple[float, float]) -> tuple[float, float]:
    return (point[0] * SS, point[1] * SS)


def _gradient_box(c0: tuple[int, int, int], c1: tuple[int, int, int],
                  vector: tuple[float, float]) -> Image.Image:
    """Linear gradient over the whole canvas between ``c0`` and ``c1``."""
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32)
    vx, vy = vector
    length = max(1e-6, vx * vx + vy * vy)
    t = ((xx - S / 2) * vx + (yy - S / 2) * vy) / length
    t = (t - t.min()) / max(1e-6, t.max() - t.min())
    t = np.clip(t, 0.0, 1.0)[..., None]
    rgb = np.array(c0, dtype=np.float32) * (1.0 - t) + np.array(c1, dtype=np.float32) * t
    rgba = np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), np.full((S, S), 255, dtype=np.uint8)])
    return Image.fromarray(rgba, "RGBA")


def _polygon_mask(points: list[tuple[float, float]]) -> Image.Image:
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).polygon([_px(p) for p in points], fill=255)
    return mask


def _bilinear(quad: tuple[tuple[float, float], ...], u: float, v: float) -> tuple[float, float]:
    """Point on the parallelogram (A, B, C, D) with A + u*(B-A) + v*(D-A)."""
    a, b, _c, d = quad
    return (a[0] + u * (b[0] - a[0]) + v * (d[0] - a[0]),
            a[1] + u * (b[1] - a[1]) + v * (d[1] - a[1]))


def build_master() -> Image.Image:
    """Draw the 2048x2048 master RGBA image."""
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float32)
    # Dark tile gradient.
    t = np.clip(yy / (S - 1), 0.0, 1.0)[..., None]
    top = np.array((27, 30, 38), dtype=np.float32)
    bottom = np.array((9, 10, 14), dtype=np.float32)
    rgb = top * (1.0 - t) + bottom * t
    # Faint warm/cool ambient lights behind the cube.
    for (cx, cy, radius, colour, strength) in (
        (0.32 * S, 0.30 * S, 0.50 * S, (240, 162, 59), 0.20),
        (0.72 * S, 0.66 * S, 0.48 * S, (77, 182, 196), 0.16),
    ):
        dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2) / radius
        glow = np.clip(1.0 - dist, 0.0, 1.0) ** 2 * strength
        rgb = rgb + np.array(colour, dtype=np.float32) * glow[..., None]
    tile = Image.fromarray(
        np.dstack([np.clip(rgb, 0, 255).astype(np.uint8), np.full((S, S), 255, dtype=np.uint8)]),
        "RGBA",
    )

    # Rounded-square mask for the tile.
    tile_mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(tile_mask).rounded_rectangle(
        [_px((36, 36)), _px((988, 988))], radius=230 * SS, fill=255
    )

    canvas = Image.new("RGBA", (S, S), (0, 0, 0, 0))

    # Soft shadow under the cube.
    shadow = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).ellipse(
        [_px((250, 800)), _px((800, 930))], fill=(0, 0, 0, 190)
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(34 * SS))
    canvas.alpha_composite(Image.composite(shadow, Image.new("RGBA", (S, S), (0, 0, 0, 0)), tile_mask))

    # Cube vertices (design coordinates).
    T = (512.0, 190.0)
    UR = (812.0, 365.0)
    LR = (812.0, 690.0)
    B = (512.0, 865.0)
    LL = (212.0, 690.0)
    UL = (212.0, 365.0)
    C = (512.0, 540.0)

    faces = (
        # name, polygon, quad (A=origin, B=u, C, D=v), colour start, colour end, gradient vector
        ("top", [T, UR, C, UL], (T, UR, C, UL), (255, 222, 140), (232, 148, 46), (0.6, 1.0)),
        ("left", [UL, C, B, LL], (UL, C, B, LL), (72, 208, 224), (18, 96, 118), (0.35, 1.0)),
        ("right", [C, UR, LR, B], (C, UR, LR, B), (255, 150, 118), (176, 52, 92), (0.6, 1.0)),
    )

    line_layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    node_layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    line_draw = ImageDraw.Draw(line_layer)
    node_draw = ImageDraw.Draw(node_layer)
    lattice = 4  # 4 cells per edge -> 5 nodes per edge

    for _name, polygon, quad, c0, c1, vector in faces:
        grad = _gradient_box(c0, c1, vector)
        canvas.paste(grad, (0, 0), _polygon_mask(polygon))

        for i in range(1, lattice):
            f = i / lattice
            # Lines parallel to the two edge directions.
            a1 = _bilinear(quad, f, 0.0)
            b1 = _bilinear(quad, f, 1.0)
            a2 = _bilinear(quad, 0.0, f)
            b2 = _bilinear(quad, 1.0, f)
            line_draw.line([_px(a1), _px(b1)], fill=(10, 12, 16, 105), width=3 * SS)
            line_draw.line([_px(a2), _px(b2)], fill=(10, 12, 16, 105), width=3 * SS)
        for i in range(1, lattice):
            for j in range(1, lattice):
                p = _px(_bilinear(quad, i / lattice, j / lattice))
                r = 9 * SS
                node_draw.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=(255, 255, 255, 205))

    # Clip lattice layers to the cube silhouette.
    cube_mask = Image.new("L", (S, S), 0)
    cube_draw = ImageDraw.Draw(cube_mask)
    cube_draw.polygon([_px(p) for p in (T, UR, LR, B, LL, UL)], fill=255)
    for layer in (line_layer, node_layer):
        canvas.alpha_composite(
            Image.composite(layer, Image.new("RGBA", (S, S), (0, 0, 0, 0)), cube_mask)
        )

    # Crisp bright corner nodes and dark structural edges.
    edge_layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    edge_draw = ImageDraw.Draw(edge_layer)
    inner = (C, UR, UL, B)
    for a, b in ((T, UR), (UR, LR), (LR, B), (B, LL), (LL, UL), (UL, T), (C, UR), (C, UL), (C, B)):
        edge_draw.line([_px(a), _px(b)], fill=(10, 11, 15, 170), width=7 * SS)
    canvas.alpha_composite(Image.composite(edge_layer, Image.new("RGBA", (S, S), (0, 0, 0, 0)), cube_mask))

    vertex_layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    vertex_draw = ImageDraw.Draw(vertex_layer)
    for p in (T, UR, LR, B, LL, UL, C):
        x, y = _px(p)
        r = 13 * SS
        vertex_draw.ellipse([x - r, y - r, x + r, y + r], fill=(250, 250, 252, 255))
    canvas.alpha_composite(vertex_layer)

    # Subtle amber rim inside the tile edge.
    rim_layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    rim_draw = ImageDraw.Draw(rim_layer)
    rim_draw.rounded_rectangle(
        [_px((52, 52)), _px((972, 972))], radius=216 * SS, outline=(240, 162, 59, 80), width=5 * SS
    )
    rim_layer.putalpha(Image.composite(rim_layer.getchannel("A"), Image.new("L", (S, S), 0), tile_mask))
    canvas.alpha_composite(rim_layer)

    # Compose the tile over transparent corners.
    result = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    result.paste(tile, (0, 0), tile_mask)
    result.alpha_composite(canvas)
    # Re-apply the rounded mask so glow/layers never bleed past the tile edge.
    final = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    final.paste(result, (0, 0), tile_mask)
    return final


def main() -> None:
    ASSETS.mkdir(parents=True, exist_ok=True)
    master = build_master().resize((DESIGN, DESIGN), Image.Resampling.LANCZOS)
    png_path = ASSETS / "colorforge.png"
    ico_path = ASSETS / "colorforge.ico"
    master.resize((256, 256), Image.Resampling.LANCZOS).save(png_path, format="PNG", optimize=True)
    master.save(
        ico_path,
        format="ICO",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )
    print(f"Wrote {png_path} ({png_path.stat().st_size} bytes)")
    print(f"Wrote {ico_path} ({ico_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
