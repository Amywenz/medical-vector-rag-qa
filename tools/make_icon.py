# -*- coding: utf-8 -*-
"""生成 PWA 图标（纯标准库，不依赖 Pillow）。

画一个 512×512 的圆角方块：深绿底 + 白色医疗十字 + 右下角小圆点，
配合 manifest 的 any / maskable 两种用途（安全区内留白 ≥ 20%）。
"""
from __future__ import annotations

import struct
import zlib
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "web" / "icon.png"

BRAND = (15, 110, 86)
BRAND_LIGHT = (29, 158, 117)
WHITE = (255, 255, 255)


def _lerp(a: tuple[int, int, int], b: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))  # type: ignore[return-value]


def _in_rounded_rect(x: float, y: float, w: float, h: float, r: float) -> bool:
    if x < 0 or y < 0 or x > w or y > h:
        return False
    cx = min(max(x, r), w - r)
    cy = min(max(y, r), h - r)
    return (x - cx) ** 2 + (y - cy) ** 2 <= r * r or (r <= x <= w - r) or (r <= y <= h - r)


def pixel(x: int, y: int, s: int) -> tuple[int, int, int, int]:
    # 圆角遮罩
    if not _in_rounded_rect(x + 0.5, y + 0.5, s, s, s * 0.22):
        return (0, 0, 0, 0)
    # 对角渐变
    base = _lerp(BRAND, BRAND_LIGHT, (x + y) / (2 * s))
    # 医疗十字：竖条 + 横条（宽度约为 3/8 画布，居中）
    arm = s * 0.115
    span = s * 0.30
    cx = cy = s / 2
    in_v = abs(x - cx) <= arm and abs(y - cy) <= span
    in_h = abs(y - cy) <= arm and abs(x - cx) <= span
    if in_v or in_h:
        return (*WHITE, 255)
    # 右下角装饰点（体现「向量 / 节点」）
    dx, dy = x - s * 0.735, y - s * 0.735
    if dx * dx + dy * dy <= (s * 0.048) ** 2:
        return (*WHITE, 210)
    # 左上角装饰点
    dx2, dy2 = x - s * 0.265, y - s * 0.265
    if dx2 * dx2 + dy2 * dy2 <= (s * 0.030) ** 2:
        return (*WHITE, 150)
    return (*base, 255)


def build(size: int = 512) -> bytes:
    raw = bytearray()
    for y in range(size):
        raw.append(0)  # filter type 0
        for x in range(size):
            raw.extend(pixel(x, y, size))

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)  # RGBA8
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


if __name__ == "__main__":
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(build())
    OUT.with_name("icon-192.png").write_bytes(build(192))
    print(f"已生成 {OUT} ({OUT.stat().st_size} 字节)")
