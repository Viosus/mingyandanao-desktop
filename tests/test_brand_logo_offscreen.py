"""侧栏顶上的公司 logo（2026-09-25 用户拍板「放回侧栏顶上」，替掉那枚画出来的眼睛标）。

锁的是这几件：
- **按主题选版**：深色底用白字版、浅色底用深字版。老的 `logo.png` 名义上是「深底白字版」，
  像素实测它的「DECISION」是深字（RGB 52,43,44），深色底上几乎看不见——所以这里按像素验，
  不按文件名验：换进来的哪一张图字是深是浅，一眼就能被这条用例抓到；
- **VI 禁拉伸**：控件就是等比缩出来的大小，画的时候也等比；
- 展开时 logo、「明言大脑」一行摆得下；收成图标轨时只剩 logo，整个在 72px 里
  （原先那枚眼睛标 + 收起键就已经挤出了右边距；收起键 2026-09-27 随鼠标展开一起退休）。
  2026-10-12 起 logo 钉在左上角 x=12、图标轨 48 宽、展开 68 宽、行高恒 32、随动画平滑过渡（用户拍板）；
  48 = 72 − 2·12，钉左与居中恰好是同一个位置；
- 换主题之后按新那一版重新定大小（深浅两版宽高比不一样）；
- 悬停写的是公司全称，文字纯中文。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.widgets import theme  # noqa: E402
from bll.widgets.theme import T  # noqa: E402
from tests.test_plain_text_ui import _pictograph_in  # noqa: E402
from ui.assets import LOGO_DARK_PATH, LOGO_LIGHT_PATH, LOGO_PATH, logo_path  # noqa: E402
from ui.widgets.brand_logo import COMPANY_NAME, BrandLogo, fitted_size  # noqa: E402
from ui.widgets.sidebar import LOGO_HEIGHT, LOGO_MAX_WIDTH, Sidebar  # noqa: E402

_app = QApplication.instance() or QApplication([])

_ALL = ["home", "orders", "chat", "format", "check", "kb", "customers", "meetings", "settings"]


def _aspect(path: Path) -> float:
    img = QImage(str(path))
    assert not img.isNull(), f"读不出 {path}"
    return img.width() / img.height()


def _grey_text_brightness(path: Path) -> float:
    """图里「灰色」那些像素（不透明、三个通道差不多——也就是字，不是蓝色图形）的平均亮度。"""
    img = QImage(str(path)).convertToFormat(QImage.Format.Format_ARGB32)
    total, n = 0, 0
    step = max(1, img.width() // 300)
    for y in range(0, img.height(), step):
        for x in range(0, img.width(), step):
            c = img.pixelColor(x, y)
            if c.alpha() < 200:
                continue
            r, g, b = c.red(), c.green(), c.blue()
            if max(r, g, b) - min(r, g, b) > 24:
                continue            # 蓝色的图形，不是字
            total += (r + g + b) / 3
            n += 1
    assert n > 50, f"{path.name} 里没找到字的像素（{n} 个），这条判据用不上了"
    return total / n


def test_each_theme_gets_the_version_whose_text_shows_on_it() -> None:
    assert logo_path("dark") == LOGO_DARK_PATH
    assert logo_path("light") == LOGO_LIGHT_PATH
    for p in (LOGO_PATH, LOGO_LIGHT_PATH, LOGO_DARK_PATH):
        assert p.is_file(), f"{p.name} 不在——打包是整个 ui/assets 目录带进去的，少一张就少一版"
    assert _grey_text_brightness(LOGO_DARK_PATH) > 200, "深色主题那一版的字必须是白的"
    assert _grey_text_brightness(LOGO_LIGHT_PATH) < 100, "浅色主题那一版的字必须是深的"
    # 老的那一张字是深的：它绝不能再被当成深色主题那一版
    assert _grey_text_brightness(LOGO_PATH) < 100


@pytest.mark.parametrize("aspect,max_w,max_h,expect", [
    (2.0, 68, 32, (64.0, 32.0)),    # 顶到高度
    (2.7, 68, 32, (68.0, 68 / 2.7)),  # 顶到宽度
    (1.0, 10, 40, (10.0, 10.0)),
])
def test_fitted_size_keeps_the_aspect_and_stays_inside(aspect, max_w, max_h, expect) -> None:
    w, h = fitted_size(aspect, max_w, max_h)
    assert (round(w, 6), round(h, 6)) == (round(expect[0], 6), round(expect[1], 6))
    assert w <= max_w + 1e-9 and h <= max_h + 1e-9
    assert abs(w / h - aspect) < 1e-9


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_the_logo_is_never_stretched(mode) -> None:
    theme.set_mode(mode)
    logo = BrandLogo()
    assert logo.image_path() == str(logo_path(mode))
    real = _aspect(Path(logo.image_path()))
    logo.fit_into(68, 32)
    assert logo.width() <= 68 and logo.height() <= 32
    # 取整只差得出一个像素
    assert abs(logo.width() - logo.height() * real) <= 1.5
    # 就算有人把控件拉成别的比例，画出来的图也还是原比例、居中、在控件里面
    logo.setFixedSize(200, 30)
    r = logo.target_rect()
    assert abs(r.width() / r.height() - real) < 1e-6
    assert r.left() >= 0 and r.right() <= 200 + 1e-6 and r.top() >= 0 and r.bottom() <= 30 + 1e-6


def _render(widget) -> QImage:
    """把控件画进一张透明底的图（不画窗口底色，看得出 logo 本身画在哪）。"""
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtGui import QRegion
    from PySide6.QtWidgets import QWidget

    img = QImage(widget.size(), QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    widget.render(img, QPoint(0, 0), QRegion(), QWidget.RenderFlag.DrawChildren)
    return img


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_the_logo_is_really_painted_smooth_and_only_inside_its_box(mode) -> None:
    """真画一次（2026-09-25 复核：原先 11 条用例没有一条画过它，画空白、画拉伸都照样全绿）。"""
    from PySide6.QtCore import Qt

    theme.set_mode(mode)
    logo = BrandLogo()
    logo.setFixedSize(200, 30)                  # 故意给一个比例不对的格子
    got = _render(logo)
    r = logo.target_rect()
    left, right = int(r.left()), int(r.right() + 1)
    outside = [got.pixelColor(x, y).alpha() for y in range(0, 30, 3)
               for x in list(range(0, max(0, left - 1))) + list(range(min(200, right + 1), 200))]
    assert outside and max(outside) == 0, "格子里 logo 以外的地方一个像素都不许画（不拉伸、不铺满）"
    # 参照：拿原图**另算一遍**按面积平均缩小（SmoothTransformation），与画出来的逐像素比
    ref = QImage(str(logo_path(mode))).scaled(
        round(r.width()), round(r.height()), Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation).convertToFormat(QImage.Format.Format_ARGB32)
    x0, y0 = round(r.left()), round(r.top())
    diff, n, opaque = 0, 0, 0
    for y in range(ref.height()):
        for x in range(ref.width()):
            a, b = got.pixelColor(x0 + x, y0 + y), ref.pixelColor(x, y)
            diff += abs(a.alpha() - b.alpha()) + abs(a.red() - b.red()) * a.alphaF() * b.alphaF()
            n += 1
            opaque += a.alpha() > 128
    assert opaque > n * 0.15, "logo 没画出来"
    assert diff / n < 6, f"画出来的与面积平均缩小的参照差太多（{diff / n:.1f}）：缩 15～25 倍不能走双线性采样"


def test_a_missing_image_paints_nothing_and_does_not_raise(monkeypatch, capsys) -> None:
    import ui.widgets.brand_logo as mod

    monkeypatch.setattr(mod, "logo_path", lambda mode="": Path("不存在的图.png"))
    logo = BrandLogo()
    logo.fit_into(68, 32)
    got = _render(logo)             # 真的画一次
    assert "读不出 logo" in capsys.readouterr().err
    assert all(got.pixelColor(x, y).alpha() == 0
               for y in range(got.height()) for x in range(got.width()))


def _laid_out(bar: Sidebar) -> Sidebar:
    bar.resize(bar.width(), 800)
    bar.show()
    _app.processEvents()
    return bar


def test_expanded_row_fits_logo_and_wordmark() -> None:
    for mode in ("light", "dark"):
        theme.set_mode(mode)
        bar = _laid_out(Sidebar(pages=_ALL))
        bar.set_collapsed(False)
        _app.processEvents()
        logo, word = bar._logo, bar._wordmark  # noqa: SLF001
        assert not logo.isHidden() and not word.isHidden()
        assert logo.width() <= T.px(LOGO_MAX_WIDTH) and logo.height() <= T.px(LOGO_HEIGHT)
        # 一行摆开：logo 在最左、字标在它右边，互不重叠、都在侧栏里
        assert logo.geometry().right() < word.geometry().left()
        assert word.geometry().right() < bar.width()
        assert abs(logo.geometry().center().y() - word.geometry().center().y()) <= 2
        bar.close()


def test_rail_centres_the_logo_alone_inside_72px() -> None:
    """图标轨上只剩 logo，整个在 72px 里。2026-10-12 第 3 条起 logo **钉在左上角 x=12、宽 48**（两态同位、
    随动画在 48～68 之间平滑过渡，用户拍板），不再「居中摆」——只是 48 = 72 − 2·12，钉左与居中恰好是同一个位置，
    所以中心那一句照留着当算术的护栏。"""
    from ui.widgets.sidebar import RAIL_LOGO_WIDTH

    bar = _laid_out(Sidebar(pages=_ALL))
    bar.set_collapsed(True)
    _app.processEvents()
    logo = bar._logo  # noqa: SLF001
    assert bar._wordmark.isHidden()  # noqa: SLF001
    assert bar.width() == T.sider_width
    g = logo.geometry()
    assert g.left() == T.px(12), f"图标轨上 logo 钉在 x=12：{g}"
    assert g.width() <= T.px(RAIL_LOGO_WIDTH) and g.right() < bar.width(), f"logo 挤出了图标轨：{g}"
    assert abs(g.center().x() - bar.width() / 2) <= 1, "48 = 72 − 2·12：钉左与居中是同一个位置"
    # 展开回来还是一行
    bar.set_collapsed(False)
    _app.processEvents()
    word = bar._wordmark  # noqa: SLF001
    assert not word.isHidden()
    assert logo.geometry().right() < word.geometry().left()
    assert abs(logo.geometry().center().y() - word.geometry().center().y()) <= 2
    bar.close()


def test_switching_theme_refits_the_logo_to_the_other_version() -> None:
    theme.set_mode("light")
    bar = Sidebar(pages=_ALL)
    light = (bar._logo.width(), bar._logo.height())  # noqa: SLF001
    theme.set_mode("dark")
    bar.refresh_theme()
    dark = (bar._logo.width(), bar._logo.height())  # noqa: SLF001
    assert light != dark, "两版宽高比不一样，换主题只重画不重定大小就是把新图塞进旧格子"
    assert abs(dark[0] - dark[1] * _aspect(LOGO_DARK_PATH)) <= 1.5


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_changing_the_font_size_keeps_the_logo_inside_and_clear_of_the_wordmark(mode) -> None:
    """设置页换字号走的是 `refresh_theme`（2026-09-25 复核实测：原先只重摆那一行、不重设侧栏宽度，
    调到「特大」时 logo 压住「明言大脑」，图标轨上伸出侧栏被裁掉一截）。"""
    theme.set_mode(mode)
    theme.set_font_scale(1.0)
    bar = _laid_out(Sidebar(pages=_ALL))
    bar.set_collapsed(False)
    for scale in (1.3, 1.15, 0.9):
        theme.set_font_scale(scale)
        bar.refresh_theme()
        _app.processEvents()
        logo, word = bar._logo, bar._wordmark  # noqa: SLF001
        assert bar.width() == T.px(220)
        assert logo.geometry().right() < word.geometry().left(), scale
        assert word.geometry().right() < bar.width(), scale
    bar.set_collapsed(True)
    for scale in (1.3, 1.15, 1.0):
        theme.set_font_scale(scale)
        bar.refresh_theme()
        _app.processEvents()
        logo = bar._logo  # noqa: SLF001
        assert bar.width() == T.sider_width
        assert logo.geometry().left() >= 0 and logo.geometry().right() < bar.width(), scale
        assert abs(logo.geometry().center().x() - bar.width() / 2) <= 1, scale
    bar.close()


@pytest.mark.parametrize("rail", [False, True])
def test_switching_theme_does_not_shift_the_rest_of_the_sidebar(rail) -> None:
    """深浅两版一个顶到高度、一个顶到宽度，顶上那一行的高度不能跟着图走——
    否则换主题时搜索框和每一个导航项都上下跳 4～5 像素。"""
    theme.set_mode("light")
    bar = _laid_out(Sidebar(pages=_ALL))
    bar.set_collapsed(rail)
    _app.processEvents()
    ys = []
    for mode in ("light", "dark", "light"):
        theme.set_mode(mode)
        bar.refresh_theme()
        _app.processEvents()
        ys.append((bar._search.geometry().y(), bar.buttons["home"].geometry().y()))  # noqa: SLF001
    assert ys[0] == ys[1] == ys[2], ys
    bar.close()


def test_tooltip_names_the_company_in_plain_text() -> None:
    logo = Sidebar(pages=_ALL)._logo  # noqa: SLF001
    assert logo.toolTip() == COMPANY_NAME == "上海明之言玻璃技术有限公司"
    assert not _pictograph_in(logo.toolTip()) and not _pictograph_in(logo.accessibleName())
