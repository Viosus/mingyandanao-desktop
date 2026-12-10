# -*- coding: utf-8 -*-
"""能画中文的字体在哪（2026-10-26 网页版第 2 期：原先三处各写一份查法，收成这一份）。

用它的：`bll/formats/pdf_cn.py`（reportlab 出 PDF 要真注册一个 TTF）、`bll/dwg/to_pdf.py`（图纸画成 PDF 时把 CAD 的 SHX 字库
换成它）、`bll/widgets/cjk_font.py`（电脑版界面往 Qt 里注册中文字体，只认 Windows 那几份）。

候选按先后：
1. **Windows 自带的** 黑体 simhei.ttf、微软雅黑 msyh.ttc、宋体 simsun.ttc（开发机与厂里的电脑都有）——顺序与改之前一样，
   电脑版行为一个字不变；
2. **Linux 上装的**（网页版服务器）：文泉驿正黑 wqy-zenhei.ttc（TrueType 轮廓，reportlab 能直接注册）、
   Noto Sans / Serif CJK（OpenType CFF 轮廓：reportlab 注册不了、ezdxf 画图用得了）、Droid Sans Fallback。
   服务器上要先装（`web/deploy/DEPLOY.md`：`apt install fonts-wqy-zenhei fonts-noto-cjk`）。
**不读配置项**：2026-10-04 D13 删 `pdf_font_path`（用户 09-15「指向本地目录的配置全不留」），这里照旧只认装在系统里的。
都没有时调用方照旧如实说（「这台机器上没找到中文字体（…），图纸上的汉字会印成空心方框」，名字取 `searched_names()`）。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

#: Windows 那三份：(文件名, 说法)。说法拼进「没找到中文字体（simhei / 微软雅黑 / 宋体）」那一句
WINDOWS_FONTS = (
    ("simhei.ttf", "simhei"),
    ("msyh.ttc", "微软雅黑"),
    ("simsun.ttc", "宋体"),
)

#: Linux 上的常见位置：(绝对路径, 说法)。先 TrueType 轮廓的（reportlab 认得），再 CFF 轮廓的
LINUX_FONTS = (
    ("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc", "文泉驿正黑"),
    ("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc", "文泉驿微米黑"),
    ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", "Noto Sans CJK"),
    ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc", "Noto Serif CJK"),
    ("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf", "Droid Sans Fallback"),
)


def windows_fonts_dir() -> Path | None:
    """`%WINDIR%\\Fonts`；不是 Windows、或那个目录不在时 None。"""
    windir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
    if not windir:
        return None
    path = Path(windir) / "Fonts"
    return path if path.is_dir() else None


def _candidates() -> list[tuple[Path, str]]:
    out: list[tuple[Path, str]] = []
    fonts_dir = windows_fonts_dir()
    if fonts_dir is not None:
        out.extend((fonts_dir / name, said) for name, said in WINDOWS_FONTS)
    elif sys.platform == "win32":
        out.extend((Path("C:/Windows/Fonts") / name, said) for name, said in WINDOWS_FONTS)
    if sys.platform != "win32":
        out.extend((Path(p), said) for p, said in LINUX_FONTS)
    return out


def cjk_font_files() -> list[tuple[Path, str]]:
    """这台机器上真有的那几份中文字体：[(路径, 说法)]，按上面的先后。"""
    return [(p, said) for p, said in _candidates() if p.is_file()]


def searched_names() -> str:
    """找过哪几种（拼进「没找到中文字体（…）」那一句）：Windows 上逐字是「simhei / 微软雅黑 / 宋体」。"""
    names = [said for _p, said in _candidates()]
    return " / ".join(dict.fromkeys(names)) or " / ".join(said for _n, said in WINDOWS_FONTS)


def no_cjk_font_said() -> str:
    """图纸画成 PDF / 图片时一种中文字体都没找到的那一句（`to_pdf`、`bubbles` 同一句）。"""
    return f"这台机器上没找到中文字体（{searched_names()}），图纸上的汉字会印成空心方框"
