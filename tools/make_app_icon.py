"""生成应用图标 `ui/assets/app_icon.ico`（2026-11-23 用户：「给明言大脑的应用图标改一下」）。

在这之前程序**根本没有自己的图标**：`ERPF.spec` 的 EXE 没写 `icon=`（exe、桌面快捷方式、开始菜单、任务栏
都是 PyInstaller 那条蛇），`installer/erpf.iss` 的 `SetupIconFile` 注释着（安装包是 Inno 缺省图标），
窗口也没 `setWindowIcon`。

图案取公司 logo 里那只眼睛（「DECISION」的 O，也就是桌面上的小眼睛）。**按 logo 量出来的比例重画，不缩放 logo 像素**：
logo 里那只眼睛只有一百来像素宽，缩到 16×16 是一团糊；ICO 每一档按那一档的大小重新画（先放大 16 倍画、再缩下来），
小图标的边才是干净的。量的是 `ui/assets/logo_light.png`（1200×582）：
- 外圈浅蓝 #48C0F0（72,192,240），直径 119（x 549–667），圆心 (608, 376)；
- 瞳孔深蓝 #0E4F92（14,79,146），直径 77（x 570–646）→ 半径是外圈的 0.647；
- 高光在 logo 里是一个透明的洞（x 611–638、y 343–370）→ 半径是外圈的 0.235，圆心偏右 0.277、偏上 0.328。
  图标里画成白的：透明的话任务栏、资源管理器的底色会从洞里透出来，深色任务栏上就成了一个黑点。

颜色是公司 VI 的，不是 `bll/widgets/theme.py` 的主题色（图标不跟浅色 / 深色主题变）。

用法：`.venv\\Scripts\\python.exe tools\\make_app_icon.py`（改了比例或颜色重跑一遍，产物进 git）。
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "ui" / "assets" / "app_icon.ico"

#: ICO 里放哪几档（Windows 资源管理器、任务栏、Alt+Tab、高 DPI 下的快捷方式各取最接近的那一档）
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)

RING = (72, 192, 240, 255)       # #48C0F0
PUPIL = (14, 79, 146, 255)       # #0E4F92
SHINE = (255, 255, 255, 255)

#: 外圈半径占画布边长的比例（留一圈很窄的边，同 Windows 自带图标的留白）
RING_FRAC = 0.47
PUPIL_FRAC = 77 / 119            # 瞳孔半径 / 外圈半径
SHINE_FRAC = 28 / 119            # 高光半径 / 外圈半径
SHINE_DX = (624.5 - 608) / 59.5  # 高光圆心偏右（按外圈半径算）
SHINE_DY = (356.5 - 376) / 59.5  # 高光圆心偏上（负数 = 往上）

#: 先放大这么多倍画、再缩下来（抗锯齿）
SUPERSAMPLE = 16


def _disc(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill) -> None:
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=fill)


def render(size: int) -> Image.Image:
    """画一档：size × size，透明底。"""
    big = size * SUPERSAMPLE
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    c = big / 2
    r = big * RING_FRAC
    _disc(draw, c, c, r, RING)
    _disc(draw, c, c, r * PUPIL_FRAC, PUPIL)
    _disc(draw, c + r * SHINE_DX, c + r * SHINE_DY, r * SHINE_FRAC, SHINE)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def build(out: Path = OUT) -> Path:
    images = [render(s) for s in SIZES]
    largest = images[-1]
    out.parent.mkdir(parents=True, exist_ok=True)
    # 每一档都用自己画的那一张（append_images），别让 Pillow 拿最大那张缩
    largest.save(out, format="ICO", sizes=[(s, s) for s in SIZES], append_images=images[:-1])
    return out


def main() -> int:
    path = build()
    print(f"wrote {path} ({path.stat().st_size} bytes, sizes {', '.join(map(str, SIZES))})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
