#!/usr/bin/env python3
"""
Рисует логотип и иконки Voice Drop: капля со звуковой волной внутри.

  python3 tools/make_icons.py     (нужен Pillow: sudo apt install python3-pil)

Создаёт:
  docs/logo.svg, docs/logo.png                 логотип для README
  linux/data/voice-drop.svg                    значок приложения (.desktop)
  windows/installer/voice-drop.ico             значок установщика и программы (16–256 px)
  web/favicon.png                              значок вкладки для сайта
Те же формы (DROP_PATH, BARS) повторены в linux/voice_drop_tray.py и windows/voice_drop_win.py.
"""
import math
import os
import struct
from io import BytesIO

from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# геометрия в сетке 64×64: остриё капли сверху, круг внизу
TIP = (32.0, 3.0)
C, R = (32.0, 39.0), 21.0
BARS = [(21.0, 7.0), (26.5, 14.0), (32.0, 22.0), (37.5, 14.0), (43.0, 7.0)]  # (x, полная высота)
BAR_W = 3.6
# для мелких размеров (трей, 16–24 px) три толстые полосы читаются лучше пяти тонких
BARS_SMALL = [(24.0, 11.0), (32.0, 22.0), (40.0, 11.0)]
BAR_W_SMALL = 5.6
TOP, BOTTOM = "#4fb3ff", "#1f5fd6"


def tangent_points():
    dx, dy = C[0] - TIP[0], C[1] - TIP[1]
    d = math.hypot(dx, dy)
    a = math.asin(R / d)
    base = math.atan2(dy, dx)
    pts = []
    for s in (-1, 1):
        ang = base + s * a
        t = math.sqrt(d * d - R * R)
        pts.append((TIP[0] + t * math.cos(ang), TIP[1] + t * math.sin(ang)))
    return pts  # правая, левая


def drop_path() -> str:
    (x1, y1), (x2, y2) = tangent_points()
    return (f"M{TIP[0]:.2f} {TIP[1]:.2f} L{x1:.2f} {y1:.2f} "
            f"A{R:.2f} {R:.2f} 0 1 1 {x2:.2f} {y2:.2f} Z")


def bars_svg(color="#fff", small=False) -> str:
    out = []
    bars, bw = (BARS_SMALL, BAR_W_SMALL) if small else (BARS, BAR_W)
    for x, h in bars:
        out.append(f'<rect x="{x - bw / 2:.2f}" y="{C[1] - h / 2:.2f}" width="{bw}" '
                   f'height="{h}" rx="{bw / 2}" fill="{color}"/>')
    return "".join(out)


def svg(fill=None) -> str:
    defs = ""
    if fill is None:
        defs = (f'<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1">'
                f'<stop offset="0" stop-color="{TOP}"/><stop offset="1" stop-color="{BOTTOM}"/>'
                f'</linearGradient></defs>')
        fill = "url(#g)"
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">'
            f'{defs}<path d="{drop_path()}" fill="{fill}"/>{bars_svg()}</svg>\n')


def drop_polygon(scale: float):
    (x1, y1), (x2, y2) = tangent_points()
    a1 = math.atan2(y1 - C[1], x1 - C[0])
    a2 = math.atan2(y2 - C[1], x2 - C[0])
    if a2 < a1:
        a2 += 2 * math.pi
    pts = [TIP]
    n = 200
    for i in range(n + 1):
        a = a1 + (a2 - a1) * i / n
        pts.append((C[0] + R * math.cos(a), C[1] + R * math.sin(a)))
    return [(x * scale, y * scale) for x, y in pts]


def raster(size: int, gradient=True, color=(31, 95, 214), small=None) -> Image.Image:
    if small is None:
        small = size <= 24
    bars, bw = (BARS_SMALL, BAR_W_SMALL) if small else (BARS, BAR_W)
    ss = 8
    S = size * ss
    k = S / 64.0
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).polygon(drop_polygon(k), fill=255)
    if gradient:
        top, bot = tuple(int(TOP[i:i + 2], 16) for i in (1, 3, 5)), tuple(int(BOTTOM[i:i + 2], 16) for i in (1, 3, 5))
        grad = Image.new("RGBA", (1, S))
        for y in range(S):
            t = y / (S - 1)
            grad.putpixel((0, y), tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)) + (255,))
        body = grad.resize((S, S))
    else:
        body = Image.new("RGBA", (S, S), color + (255,))
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    img.paste(body, (0, 0), mask)
    d = ImageDraw.Draw(img)
    for x, h in bars:
        d.rounded_rectangle(((x - bw / 2) * k, (C[1] - h / 2) * k, (x + bw / 2) * k, (C[1] + h / 2) * k),
                            radius=bw / 2 * k, fill=(255, 255, 255, 255))
    return img.resize((size, size), Image.LANCZOS)


def write_ico(path: str, sizes=(16, 20, 24, 32, 40, 48, 64, 128, 256)) -> None:
    pngs = []
    for s in sizes:
        b = BytesIO()
        raster(s).save(b, "PNG")
        pngs.append(b.getvalue())
    head = struct.pack("<HHH", 0, 1, len(sizes))
    off = 6 + 16 * len(sizes)
    ents = b""
    for s, data in zip(sizes, pngs, strict=True):
        ents += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(data), off)
        off += len(data)
    with open(path, "wb") as f:
        f.write(head + ents + b"".join(pngs))


def main() -> None:
    os.makedirs(os.path.join(ROOT, "docs"), exist_ok=True)
    for rel in ("docs/logo.svg", "linux/data/voice-drop.svg"):
        with open(os.path.join(ROOT, rel), "w") as f:
            f.write(svg())
    raster(512).save(os.path.join(ROOT, "docs/logo.png"))
    raster(64).save(os.path.join(ROOT, "web/favicon.png"))
    write_ico(os.path.join(ROOT, "windows/installer/voice-drop.ico"))
    print("DROP_PATH =", repr(drop_path()))
    print("BARS_SMALL_SVG =", repr(bars_svg(small=True)))


if __name__ == "__main__":
    main()
