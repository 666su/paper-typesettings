"""生成应用图标 assets/app.ico（多尺寸）。

为什么用脚本生成而不是塞一个二进制进仓库
----------------------------------------
图标要同时服务于托盘（16×16 必须能看清）、任务栏（32）和 exe 属性页（256）。
手绘的多尺寸 .ico 难以维护；用代码画则改一个颜色就能全尺寸重出。

用法：python tools/make_icon.py
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "app.ico"

# 与界面默认强调色一致（src/ui/app.js 里的 ACCENTS.blue）
ACCENT = (59, 130, 246, 255)
ACCENT_DARK = (37, 99, 235, 255)
PAPER = (255, 255, 255, 255)
INK = (148, 163, 184, 255)

SIZES = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]


def draw(size: int = 256) -> Image.Image:
    """画一张「蓝色圆角底 + 白纸 + 文字行」的图标。

    16×16 下细节会糊掉，所以线条数按尺寸缩放，小尺寸只保留主要形体。
    """
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    # 圆角底
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=int(s * 0.22), fill=ACCENT)
    # 左上角一抹高光，避免纯色显得死板
    d.rounded_rectangle([0, 0, s - 1, int(s * 0.5)], radius=int(s * 0.22),
                        fill=ACCENT_DARK)
    d.rectangle([0, int(s * 0.22), s - 1, int(s * 0.5)], fill=ACCENT_DARK)

    # 白纸
    px0, py0 = int(s * 0.26), int(s * 0.20)
    px1, py1 = int(s * 0.74), int(s * 0.80)
    d.rounded_rectangle([px0, py0, px1, py1], radius=int(s * 0.05), fill=PAPER)

    # 文字行：小尺寸只画粗线，够看清轮廓即可
    line_h = max(1, int(s * 0.045))
    gap = int(s * 0.105)
    y = py0 + int(s * 0.13)
    y_end = py1 - int(s * 0.10)
    widths = [0.78, 1.0, 0.66, 0.88, 0.55]
    i = 0
    while y + line_h < y_end and i < len(widths):
        x1 = px0 + int((px1 - px0) * 0.14) + int((px1 - px0) * 0.72 * widths[i])
        d.rounded_rectangle(
            [px0 + int((px1 - px0) * 0.14), y, x1, y + line_h],
            radius=line_h // 2, fill=INK)
        y += gap
        i += 1

    # 标题行用强调色，暗示「排版」
    d.rounded_rectangle(
        [px0 + int((px1 - px0) * 0.14), py0 + int(s * 0.055),
         px0 + int((px1 - px0) * 0.62), py0 + int(s * 0.055) + line_h],
        radius=line_h // 2, fill=ACCENT)
    return img


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    base = draw(256)
    base.save(OUT, format="ICO", sizes=SIZES)
    print(f"已生成 {OUT}  ({OUT.stat().st_size:,} bytes, {len(SIZES)} 个尺寸)")

    # 顺带存一张 PNG 便于肉眼查看
    png = OUT.with_suffix(".png")
    base.save(png)
    print(f"已生成 {png}")


if __name__ == "__main__":
    main()
