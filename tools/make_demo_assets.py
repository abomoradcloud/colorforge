"""Generate synthetic demo assets for Abomorad ColorForge v1.0.

Creates, deterministically and fully offline:
  * samples/demo_reference.png  - warm/teal "golden hour" look reference
  * samples/demo_target.png     - neutral daylight target scene
  * samples/demo_clip.mp4       - short animated version of the target scene

Usage:  python tools/make_demo_assets.py [--out-dir samples] [--skip-video]
"""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np
from PIL import Image

import imageio_ffmpeg


def _coords(width: int, height: int) -> tuple[np.ndarray, np.ndarray]:
    ys, xs = np.mgrid[0:height, 0:width].astype(np.float64)
    return xs / max(1, width - 1), ys / max(1, height - 1)


def _smoothstep(edge0: float, edge1: float, x: np.ndarray) -> np.ndarray:
    t = np.clip((x - edge0) / (edge1 - edge0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def _blend(base: np.ndarray, color: tuple[float, float, float], alpha: np.ndarray) -> np.ndarray:
    a = np.clip(alpha, 0.0, 1.0)[..., None]
    return base * (1.0 - a) + np.asarray(color, dtype=np.float64) * a


def _to_uint8(rgb: np.ndarray) -> np.ndarray:
    return np.clip(np.rint(rgb * 255.0), 0, 255).astype(np.uint8)


def make_reference(width: int = 960, height: int = 540) -> np.ndarray:
    """Warm highlights over deep teal shadows: a cinematic golden-hour seascape."""
    u, v = _coords(width, height)
    horizon = 0.60
    img = np.zeros((height, width, 3), dtype=np.float64)

    # Sky: deep teal at the top -> warm amber glow at the horizon.
    sky_t = np.clip(v / horizon, 0.0, 1.0)
    top = np.array([0.060, 0.190, 0.275])
    middle = np.array([0.130, 0.390, 0.455])
    low = np.array([0.930, 0.560, 0.270])
    upper = top[None, None, :] * (1.0 - _smoothstep(0.0, 0.65, sky_t))[..., None] + middle[None, None, :] * _smoothstep(
        0.0, 0.65, sky_t
    )[..., None]
    sky = upper * (1.0 - _smoothstep(0.55, 1.0, sky_t))[..., None] + low[None, None, :] * _smoothstep(
        0.55, 1.0, sky_t
    )[..., None]
    img[:] = sky

    # Sun disc + wide warm glow.
    sun_u, sun_v = 0.66, 0.47
    dist = np.sqrt(((u - sun_u) * (width / height)) ** 2 + (v - sun_v) ** 2)
    glow = np.exp(-((dist / 0.28) ** 2))
    img += glow[..., None] * np.array([0.46, 0.25, 0.06])
    disc = 1.0 - _smoothstep(0.062, 0.072, dist)
    img = _blend(img, (1.0, 0.86, 0.55), disc * 0.95)

    # Sea below the horizon with a warm reflection column under the sun.
    sea_mask = v >= horizon
    depth = np.clip((v - horizon) / (1.0 - horizon), 0.0, 1.0)
    sea = np.array([0.085, 0.200, 0.250])[None, None, :] * (1.0 - depth[..., None]) + np.array(
        [0.020, 0.060, 0.090]
    )[None, None, :] * depth[..., None]
    img = np.where(sea_mask[..., None], sea, img)
    reflection = (
        np.exp(-(((u - sun_u) / 0.075) ** 2))
        * np.exp(-depth * 3.2)
        * (0.55 + 0.45 * np.sin(v * 260.0) ** 2)
    )
    img += (reflection * sea_mask)[..., None] * np.array([0.70, 0.38, 0.12])

    # Foreground hills: dark teal silhouettes with a thin warm rim.
    hill_a = horizon - 0.045 - 0.050 * np.sin(u * 5.6 + 0.4) - 0.018 * np.sin(u * 15.0 + 1.3)
    hill_b = horizon + 0.015 - 0.030 * np.sin(u * 3.3 + 2.1) - 0.012 * np.sin(u * 11.0 + 0.2)
    for hill, color in ((hill_b, (0.035, 0.105, 0.130)), (hill_a, (0.022, 0.070, 0.090))):
        inside = _smoothstep(hill - 0.0025, hill + 0.0025, v)
        rim = np.exp(-(((v - hill) / 0.007) ** 2))
        img = _blend(img, color, inside)
        img += (rim * inside)[..., None] * np.array([0.22, 0.11, 0.035])

    # Gentle vignette for a filmic feel.
    vignette = 1.0 - 0.28 * (((u - 0.5) * 1.35) ** 2 + ((v - 0.5) * 1.15) ** 2)
    img *= np.clip(vignette, 0.0, 1.0)[..., None]
    return _to_uint8(np.clip(img, 0.0, 1.0))


def make_target(width: int = 960, height: int = 540, phase: float = 0.0) -> np.ndarray:
    """Neutral, slightly muted daylight scene (moving elements animated by ``phase`` in [0, 1))."""
    u, v = _coords(width, height)
    aspect = width / height
    img = np.zeros((height, width, 3), dtype=np.float64)

    # Cool-neutral wall and a slightly warm floor.
    wall_top = np.array([0.47, 0.50, 0.54])
    wall_low = np.array([0.57, 0.58, 0.59])
    t = _smoothstep(0.0, 0.70, v)
    img[:] = wall_top[None, None, :] * (1.0 - t[..., None]) + wall_low[None, None, :] * t[..., None]
    floor_t = np.clip((v - 0.68) / 0.32, 0.0, 1.0)
    floor = np.array([0.46, 0.44, 0.41])[None, None, :] * (1.0 - floor_t[..., None]) + np.array(
        [0.27, 0.26, 0.25]
    )[None, None, :] * floor_t[..., None]
    img = np.where((v >= 0.68)[..., None], floor, img)

    # Tall neutral building / cabinet on the left with window grid.
    x0, x1, y0, y1 = 0.06, 0.36, 0.20, 0.74
    box = _smoothstep(x0 - 0.004, x0 + 0.004, u) * (1.0 - _smoothstep(x1 - 0.004, x1 + 0.004, u))
    box *= _smoothstep(y0 - 0.006, y0 + 0.006, v) * (1.0 - _smoothstep(y1 - 0.006, y1 + 0.006, v))
    img = _blend(img, (0.62, 0.61, 0.58), box)
    for row in range(5):
        for col in range(3):
            cx0 = x0 + 0.035 + col * 0.085
            cy0 = y0 + 0.055 + row * 0.095
            win = _smoothstep(cx0, cx0 + 0.008, u) * (1.0 - _smoothstep(cx0 + 0.050, cx0 + 0.058, u))
            win *= _smoothstep(cy0, cy0 + 0.010, v) * (1.0 - _smoothstep(cy0 + 0.050, cy0 + 0.060, v))
            lit = (row + col) % 3 != 1
            img = _blend(img, (0.83, 0.80, 0.72) if lit else (0.24, 0.26, 0.30), win * box)

    # Pale sun and soft glow drifting with the animation phase.
    sun_u = 0.70 + 0.06 * np.sin(2.0 * np.pi * phase)
    sun_v = 0.30 + 0.03 * np.cos(2.0 * np.pi * phase)
    dist = np.sqrt(((u - sun_u) * aspect) ** 2 + (v - sun_v) ** 2)
    img += np.exp(-((dist / 0.30) ** 2))[..., None] * np.array([0.10, 0.09, 0.07])
    img = _blend(img, (0.93, 0.91, 0.84), 1.0 - _smoothstep(0.050, 0.060, dist))

    # Muted terracotta ball bouncing gently on the floor.
    bounce = 0.035 * abs(np.sin(np.pi * phase))
    ball_u, ball_v, ball_r = 0.55, 0.63 - bounce, 0.072
    ball_d = np.sqrt(((u - ball_u) * aspect) ** 2 + (v - ball_v) ** 2)
    ball = 1.0 - _smoothstep(ball_r - 0.004, ball_r + 0.004, ball_d)
    shade = np.clip(1.0 - ((u - (ball_u - 0.02)) ** 2 + (v - (ball_v - 0.03)) ** 2) / (ball_r**2 * 1.6), 0.45, 1.25)
    img = _blend(img, (0.64, 0.42, 0.34), ball)
    img *= (1.0 - (ball * (1.0 - shade) * 0.9))[..., None]
    shadow = 1.0 - _smoothstep(ball_r * 0.6, ball_r * 1.5, np.sqrt(((u - ball_u) * aspect) ** 2 + (v - 0.705) ** 2) * 1.5)
    img *= (1.0 - 0.35 * shadow * (v > 0.68))[..., None]

    # Blue-slate crate on the right.
    bx0, bx1, by0, by1 = 0.76, 0.91, 0.44, 0.72
    crate = _smoothstep(bx0, bx0 + 0.006, u) * (1.0 - _smoothstep(bx1 - 0.006, bx1, u))
    crate *= _smoothstep(by0, by0 + 0.010, v) * (1.0 - _smoothstep(by1 - 0.010, by1, v))
    img = _blend(img, (0.33, 0.41, 0.50), crate)
    lid = crate * _smoothstep(by0 + 0.03, by0 + 0.045, v)
    img = _blend(img, (0.28, 0.35, 0.43), lid * 0.8)

    # Soft vignette and slight film-like shoulder so nothing clips hard.
    vignette = 1.0 - 0.16 * (((u - 0.5) * 1.3) ** 2 + ((v - 0.5) * 1.1) ** 2)
    img *= np.clip(vignette, 0.0, 1.0)[..., None]
    return _to_uint8(np.clip(img, 0.0, 1.0))


def write_png(path: Path, rgb: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(rgb, mode="RGB").save(path, format="PNG", optimize=True)


def write_video(path: Path, frames: list[np.ndarray], fps: int = 12) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    height, width = frames[0].shape[:2]
    writer = imageio_ffmpeg.write_frames(
        str(path),
        (width, height),
        fps=fps,
        codec="libx264",
        quality=7,
        macro_block_size=1,
        output_params=["-movflags", "+faststart"],
    )
    writer.send(None)  # prime the ffmpeg generator
    try:
        for frame in frames:
            writer.send(np.ascontiguousarray(frame, dtype=np.uint8))
    finally:
        writer.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out-dir", default=str(Path(__file__).resolve().parent.parent / "samples"))
    parser.add_argument("--skip-video", action="store_true")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    write_png(out_dir / "demo_reference.png", make_reference())
    print(f"wrote {out_dir / 'demo_reference.png'}")

    write_png(out_dir / "demo_target.png", make_target())
    print(f"wrote {out_dir / 'demo_target.png'}")

    if not args.skip_video:
        frames = [make_target(480, 270, phase=i / 36.0) for i in range(36)]
        write_video(out_dir / "demo_clip.mp4", frames, fps=12)
        print(f"wrote {out_dir / 'demo_clip.mp4'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
