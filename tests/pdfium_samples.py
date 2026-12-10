"""pdfium 锁那几份测试共用的小 PDF（2026-10-04 卡顿排查：pdfium 锁下沉到 bll）。

都是当场用 reportlab / PIL 造的，不依赖 samples/（真实客户数据不进 git）也不依赖临时目录里的探针文件。
- `text_pdf`：几页文字版（判档 pdf_text）；
- `vector_pdf`：路径分段过了图纸那道线的矢量图（判档 pdf_vector），`paths × segs` 定稠密程度，
  图签里写一句「比例 1:5」给找比例那条路用；
- `scan_pdf`：整页一张图（判档 pdf_scan）。
"""
from __future__ import annotations

import random
from pathlib import Path


def text_pdf(path: Path, pages: int = 3) -> Path:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path))
    for i in range(pages):
        for k in range(12):
            c.drawString(72, 760 - 18 * k, f"contract 93395.15 page {i + 1} line {k + 1} JX20260801.1")
        c.showPage()
    c.save()
    return path


def vector_pdf(path: Path, paths: int = 2000, segs: int = 8, seed: int = 7) -> Path:
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    rnd = random.Random(seed)
    c = canvas.Canvas(str(path), pagesize=(1190.0, 842.0))
    c.setLineWidth(0.2)
    for _ in range(paths):
        p = c.beginPath()
        x, y = rnd.uniform(20, 1170), rnd.uniform(20, 820)
        p.moveTo(x, y)
        for _k in range(segs):
            x = min(1170.0, max(20.0, x + rnd.uniform(-15, 15)))
            y = min(820.0, max(20.0, y + rnd.uniform(-15, 15)))
            p.lineTo(x, y)
        c.drawPath(p, stroke=1, fill=0)
    try:
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        c.setFont("STSong-Light", 9)
        c.drawString(1000, 40, "比例 1:5")
        c.drawString(1000, 28, "图号 BLJG-101")
    except Exception:      # noqa: BLE001 - 字体注册不上就只写英文
        c.drawString(1000, 40, "SCALE 1:5")
    c.drawString(40, 40, "W 1736 H 1200")
    c.save()
    return path


def scan_pdf(path: Path, pages: int = 1) -> Path:
    from PIL import Image, ImageDraw
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    img = Image.new("RGB", (620, 877), "white")
    draw = ImageDraw.Draw(img)
    for k in range(20):
        draw.line((40, 40 + 40 * k, 580, 40 + 40 * k), fill="black", width=2)
        draw.text((50, 45 + 40 * k), f"C{k:03d} 6451 x 1782 2", fill="black")
    c = canvas.Canvas(str(path))
    w, h = c._pagesize                                               # noqa: SLF001
    for _ in range(pages):
        c.drawImage(ImageReader(img), 0, 0, width=w, height=h)
        c.showPage()
    c.save()
    return path
