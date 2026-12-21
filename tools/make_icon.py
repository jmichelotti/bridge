"""Generate Bridge's original desktop icon (`bridge.ico` and `bridge.png`).

Uses Python's standard library only (no Pillow required) with 4x supersampled
anti-aliased SDF rendering of Bridge's command-deck arch mark from
`bridge/gui/index.html`, styled in the default `bridge` theme palette.

    uv run python tools/make_icon.py
"""
from __future__ import annotations

import math
import struct
import zlib
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
GUI_DIR = REPO / "bridge" / "gui"
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)

# Bridge default theme palette (original artwork)
BG_CENTER = (24, 30, 41)
BG_EDGE = (7, 9, 13)
RIM_COLOR = (220, 227, 236)
ARCH_COLOR = (236, 240, 246)
DECK_COLOR = (162, 174, 192)
RAY_COLOR = (205, 215, 228)
CORE_INNER = (255, 186, 88)
CORE_OUTER = (255, 138, 31)
GLOW_COLOR = (255, 138, 31)


def _clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if v < lo else (hi if v > hi else v)


def _lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def _smoothstep(edge0: float, edge1: float, x: float) -> float:
    t = _clamp((x - edge0) / (edge1 - edge0))
    return t * t * (3.0 - 2.0 * t)


def _sd_rounded_box(px: float, py: float, bx: float, by: float, r: float) -> float:
    qx = abs(px) - bx + r
    qy = abs(py) - by + r
    return math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - r


def _sd_segment(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> float:
    pax, pay = px - ax, py - ay
    bax, bay = bx - ax, by - ay
    denom = bax * bax + bay * bay
    if denom > 0.0:
        h = (pax * bax + pay * bay) / denom
        if h < 0.0:
            h = 0.0
        elif h > 1.0:
            h = 1.0
    else:
        h = 0.0
    return math.hypot(pax - bax * h, pay - bay * h)


def _bezier_points(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    p3: tuple[float, float],
    steps: int = 40,
) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for i in range(steps + 1):
        t = i / steps
        mt = 1.0 - t
        x = (
            mt * mt * mt * p0[0]
            + 3.0 * mt * mt * t * p1[0]
            + 3.0 * mt * t * t * p2[0]
            + t * t * t * p3[0]
        )
        y = (
            mt * mt * mt * p0[1]
            + 3.0 * mt * mt * t * p1[1]
            + 3.0 * mt * t * t * p2[1]
            + t * t * t * p3[1]
        )
        pts.append((x, y))
    return pts


# Command-deck arch polyline in normalized 0..28 viewBox coordinates (matches index.html brand-mark)
_ARCH_PTS = (
    _bezier_points((4.2, 18.2), (6.9, 11.4), (10.3, 8.3), (14.0, 8.3), 16)
    + _bezier_points((14.0, 8.3), (17.7, 8.3), (21.1, 11.4), (23.8, 18.2), 16)[1:]
)
_ARCH_SEGS = list(zip(_ARCH_PTS[:-1], _ARCH_PTS[1:]))

_RAY_SEGS = (
    ((14.0, 3.6), (14.0, 6.2)),
    ((7.8, 6.4), (9.5, 8.3)),
    ((20.2, 6.4), (18.5, 8.3)),
)


def _blend(
    dst: tuple[float, float, float, float],
    rgb: tuple[float, float, float],
    alpha: float,
) -> tuple[float, float, float, float]:
    a = _clamp(alpha)
    if a <= 0.0:
        return dst
    dr, dg, db, da = dst
    out_a = a + da * (1.0 - a)
    if out_a <= 1e-6:
        return (0.0, 0.0, 0.0, 0.0)
    out_r = (rgb[0] * a + dr * da * (1.0 - a)) / out_a
    out_g = (rgb[1] * a + dg * da * (1.0 - a)) / out_a
    out_b = (rgb[2] * a + db * da * (1.0 - a)) / out_a
    return (out_r, out_g, out_b, out_a)


def _sample(vx: float, vy: float, aa: float, stroke_boost: float) -> tuple[float, float, float, float]:
    # Centered coordinates for rounded square badge (viewBox 0..28)
    cx = vx - 14.0
    cy = vy - 14.0
    d_box = _sd_rounded_box(cx, cy, 13.3, 13.3, 5.8)
    box_alpha = 1.0 - _smoothstep(-aa, aa, d_box)
    if box_alpha <= 0.0:
        return (0.0, 0.0, 0.0, 0.0)

    # Deep-space radial gradient with subtle top-deck illumination
    dist_bg = _clamp(math.hypot(cx, cy + 2.5) / 18.0)
    bg_r = _lerp(BG_CENTER[0], BG_EDGE[0], dist_bg)
    bg_g = _lerp(BG_CENTER[1], BG_EDGE[1], dist_bg)
    bg_b = _lerp(BG_CENTER[2], BG_EDGE[2], dist_bg)
    px = (bg_r, bg_g, bg_b, box_alpha)

    # Subtle metallic inner border
    rim_width = 0.65 * stroke_boost
    rim_alpha = (1.0 - _smoothstep(0.0, aa, abs(d_box + rim_width * 0.6) - rim_width * 0.45)) * 0.24 * box_alpha
    px = _blend(px, RIM_COLOR, rim_alpha)

    # Soft amber glow behind the command beacon
    d_core = math.hypot(vx - 14.0, vy - 14.4)
    glow = math.exp(-(d_core * d_core) / 18.0) * 0.26 * box_alpha
    px = _blend(px, GLOW_COLOR, glow)

    # Horizon deck line
    d_deck = _sd_segment(vx, vy, 3.0, 21.1, 25.0, 21.1) - 0.92 * stroke_boost
    deck_a = (1.0 - _smoothstep(-aa, aa, d_deck)) * 0.78 * box_alpha
    px = _blend(px, DECK_COLOR, deck_a)

    # Three telemetry rays above the arch
    d_rays = min(
        _sd_segment(vx, vy, a[0], a[1], b[0], b[1])
        for a, b in _RAY_SEGS
    ) - 0.80 * stroke_boost
    ray_a = (1.0 - _smoothstep(-aa, aa, d_rays)) * 0.88 * box_alpha
    px = _blend(px, RAY_COLOR, ray_a)

    # Command-deck arch
    d_arch = min(
        _sd_segment(vx, vy, a[0], a[1], b[0], b[1])
        for a, b in _ARCH_SEGS
    ) - 1.15 * stroke_boost
    arch_a = (1.0 - _smoothstep(-aa, aa, d_arch)) * box_alpha
    px = _blend(px, ARCH_COLOR, arch_a)

    # Central amber beacon orb
    core_radius = 2.75 * (0.95 + 0.08 * stroke_boost)
    core_a = (1.0 - _smoothstep(-aa, aa, d_core - core_radius)) * box_alpha
    if core_a > 0.0:
        hl = _clamp(math.hypot(vx - 13.1, vy - 13.4) / (core_radius * 1.45))
        core_rgb = (
            _lerp(CORE_INNER[0], CORE_OUTER[0], hl),
            _lerp(CORE_INNER[1], CORE_OUTER[1], hl),
            _lerp(CORE_INNER[2], CORE_OUTER[2], hl),
        )
        px = _blend(px, core_rgb, core_a)

    return px


def render_rgba(size: int) -> bytearray:
    """Render a `size x size` RGBA image buffer with supersampled anti-aliasing."""
    out = bytearray(size * size * 4)
    sub = 2 if size >= 64 else 4
    inv_sub2 = 1.0 / (sub * sub)
    scale = 28.0 / size
    aa = 0.65 * scale
    # Slightly thicker strokes at small icon sizes so 16px/24px stay legible
    stroke_boost = 1.24 if size <= 24 else (1.10 if size <= 48 else 1.0)

    idx = 0
    for y in range(size):
        for x in range(size):
            sr = sg = sb = sa = 0.0
            for sy in range(sub):
                vy = (y + (sy + 0.5) / sub) * scale
                for sx in range(sub):
                    vx = (x + (sx + 0.5) / sub) * scale
                    r, g, b, a = _sample(vx, vy, aa, stroke_boost)
                    sr += r * a
                    sg += g * a
                    sb += b * a
                    sa += a
            a_avg = sa * inv_sub2
            if a_avg > 1e-6:
                r_avg = sr / sa
                g_avg = sg / sa
                b_avg = sb / sa
            else:
                r_avg = g_avg = b_avg = 0.0
            out[idx] = int(_clamp(r_avg, 0.0, 255.0) + 0.5)
            out[idx + 1] = int(_clamp(g_avg, 0.0, 255.0) + 0.5)
            out[idx + 2] = int(_clamp(b_avg, 0.0, 255.0) + 0.5)
            out[idx + 3] = int(_clamp(a_avg * 255.0, 0.0, 255.0) + 0.5)
            idx += 4
    return out


def encode_png(width: int, height: int, rgba: bytes | bytearray) -> bytes:
    """Encode an RGBA buffer as a PNG using stdlib zlib."""
    stride = width * 4
    rows = bytearray()
    for y in range(height):
        rows.append(0)  # filter type 0 (None)
        start = y * stride
        rows.extend(rgba[start : start + stride])

    def _chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(bytes(rows), level=9))
        + _chunk(b"IEND", b"")
    )


def _encode_dib_entry(size: int, rgba: bytes | bytearray) -> bytes:
    """Encode a 32-bit BGRA DIB + AND mask for classic Windows/WinForms ICO compatibility."""
    # BITMAPINFOHEADER (40 bytes); biHeight is doubled (XOR + AND masks)
    header = struct.pack(
        "<IIIHHIIIIII",
        40,
        size,
        size * 2,
        1,
        32,
        0,
        size * size * 4,
        0,
        0,
        0,
        0,
    )
    xor_buf = bytearray(size * size * 4)
    and_row_bytes = ((size + 31) // 32) * 4
    and_buf = bytearray(and_row_bytes * size)

    # DIB rows are stored bottom-up
    for y in range(size):
        src_y = size - 1 - y
        for x in range(size):
            si = (src_y * size + x) * 4
            di = (y * size + x) * 4
            r, g, b, a = rgba[si], rgba[si + 1], rgba[si + 2], rgba[si + 3]
            xor_buf[di] = b
            xor_buf[di + 1] = g
            xor_buf[di + 2] = r
            xor_buf[di + 3] = a
            if a == 0:
                and_buf[y * and_row_bytes + (x // 8)] |= 1 << (7 - (x % 8))

    return header + bytes(xor_buf) + bytes(and_buf)


def encode_ico(frames: list[tuple[int, bytes | bytearray]]) -> bytes:
    """Pack multiple (size, rgba) frames into one Windows `.ico` file."""
    payloads: list[tuple[int, bytes]] = []
    for size, rgba in frames:
        if size >= 256:
            payloads.append((size, encode_png(size, size, rgba)))
        else:
            payloads.append((size, _encode_dib_entry(size, rgba)))

    header = struct.pack("<HHH", 0, 1, len(payloads))
    dir_entries = bytearray()
    offset = 6 + 16 * len(payloads)
    for size, data in payloads:
        dim = 0 if size >= 256 else size
        dir_entries.extend(
            struct.pack(
                "<BBBBHHII",
                dim,
                dim,
                0,
                0,
                1,
                32,
                len(data),
                offset,
            )
        )
        offset += len(data)
    return header + bytes(dir_entries) + b"".join(d for _, d in payloads)


def generate_icons(out_dir: Path = GUI_DIR) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    frames = [(size, render_rgba(size)) for size in ICO_SIZES]
    ico_path = out_dir / "bridge.ico"
    png_path = out_dir / "bridge.png"
    ico_path.write_bytes(encode_ico(frames))
    png_path.write_bytes(encode_png(256, 256, frames[-1][1]))
    return ico_path, png_path


def main() -> int:
    ico_path, png_path = generate_icons()
    print(f"Wrote {ico_path} and {png_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
