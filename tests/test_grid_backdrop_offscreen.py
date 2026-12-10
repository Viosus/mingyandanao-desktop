"""网格底（`ui/widgets/grid_backdrop.py` + `activity/_base.PageActivity.paintEvent`，2026-10-12 计划第 10 条）。

用户「照 mihoyo.com 给应用加网格底」。这里锁的是：
1. 贴图逐像素照 mihoyo：第 0 行 / 第 0 列 1 像素线，两端各 `T.px(4)` 是 `grid.line`、中段 `grid.lineSoft`，其余是底色；
   像素比 2 时设备像素翻倍；按色值记着（换颜色就是另一张）。
2. 真页根 grab 出来：描边里面有格子、格子锚在控件 (0, 0)、那圈 2 像素描边上没有；明言AI 那一页一个格子都没有；
   配置 `backdrop.grid: false` 时是纯 `bg.work`。
3. 两套主题都有 `grid.line` / `grid.lineSoft`（不叫退休的 `table.grid`）；模板 `ui.example.yaml` 的 `backdrop` 段
   与代码缺省 `GRID_BACKDROP_DEFAULT` 逐格相等；`cell_px` 夹 12–64、写坏退回。
4. 卡片实底不透：网格页里的卡片内部像素仍是 `bg.card`。
5. `PAGE_BORDER_PX` 与 base.qss 里 `#pageRoot` 那条 `border: 2px` 同值；画法模块里没有图形字符（铁律 5）。
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QRect  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QVBoxLayout  # noqa: E402

from activity._base import PAGE_BORDER_PX, PageActivity  # noqa: E402
from bll.widgets import theme  # noqa: E402
from ui.widgets import grid_backdrop as gb  # noqa: E402

_app = QApplication.instance() or QApplication([])

CELL = gb.GRID_BACKDROP_DEFAULT["cell_px"]      # 字号 1.0 时一格 24 像素
CAP = gb.CAP_PX


class _Page(PageActivity):
    """一张空页根：没有子控件，像素看得清楚。"""

    page_key = "grid_probe"

    def _build(self) -> None:
        return


class _PlainPage(_Page):
    backdrop_grid = False


@pytest.fixture(autouse=True)
def _fresh():
    before = theme.current_mode()
    theme.set_font_scale(1.0)
    gb.reset_config_cache()
    yield
    gb.reset_config_cache()
    theme.set_mode(before)


def _styled(widget, mode: str):
    from ui.styles.loader import load_app_stylesheet

    theme.set_mode(mode)
    widget.setStyleSheet(load_app_stylesheet())
    return widget


def _settle() -> None:
    for _ in range(4):
        _app.processEvents()


def _grab(widget, mode: str, size=(300, 200)) -> QImage:
    _styled(widget, mode)
    widget.resize(*size)
    widget.show()
    _settle()
    img = widget.grab().toImage().convertToFormat(QImage.Format.Format_RGB32)
    widget.close()
    return img


def _hex(img: QImage, x: int, y: int) -> str:
    return img.pixelColor(x, y).name().lower()


def _count(img: QImage, hex_color: str) -> int:
    """整张图里有几个像素是这个颜色（numpy 数，Python 逐像素太慢）。"""
    import numpy as np

    rgb = QColor(hex_color)
    want = (0xFF << 24) | (rgb.red() << 16) | (rgb.green() << 8) | rgb.blue()
    img = img.convertToFormat(QImage.Format.Format_RGB32)
    buf = bytes(img.constBits())
    arr = np.frombuffer(buf, dtype=np.uint32).reshape(img.height(), img.bytesPerLine() // 4)[:, :img.width()]
    return int((arr == want).sum())


def _tokens(mode: str) -> dict:
    t = theme.tokens(mode)
    return {"bg": t["bg.work"].lower(), "line": t["grid.line"].lower(), "soft": t["grid.lineSoft"].lower()}


# ---------------------------------------------------------------- 1. token 与配置

@pytest.mark.parametrize("mode", ["light", "dark"])
def test_both_themes_define_the_two_grid_tokens(mode: str) -> None:
    t = theme.tokens(mode)
    assert t["grid.line"] != t["grid.lineSoft"] != t["bg.work"], mode
    assert "table.grid" not in t, "网格线不叫退休的 table.grid（test_retired_tokens_gone）"
    # 线比底深一点、两端比中段更深一点（深浅两套都是「比底沉」）
    from tests.test_theme_tokens import _luminance

    bg, line, soft = (_luminance(t[k]) for k in ("bg.work", "grid.line", "grid.lineSoft"))
    assert line < soft < bg if mode == "light" else bg < soft < line, mode


def test_code_default_equals_the_template() -> None:
    from tests.probes_shell import load_ui_template

    assert load_ui_template().get("backdrop") == gb.GRID_BACKDROP_DEFAULT


@pytest.mark.parametrize("raw, want", [
    ({"grid": True, "cell_px": 24}, (True, 24)),
    ({"grid": False, "cell_px": 5}, (False, 12)),
    ({"grid": "yes", "cell_px": 999}, (False, 64)),        # 只有 true 才算开
    ({"grid": True, "cell_px": "坏值"}, (True, 24)),
    ("不是字典", (True, 24)),
    (None, (True, 24)),
])
def test_config_is_validated_and_clamped(monkeypatch, raw, want) -> None:
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_ui_config", lambda: {"backdrop": raw} if raw is not None else {})
    gb.reset_config_cache()
    got = gb.backdrop_config(fresh=True)
    assert (got["grid"], got["cell_px"]) == want


def test_config_is_cached_for_a_moment_and_reset_drops_it(monkeypatch) -> None:
    import bll.config as cfg_mod

    calls = []

    def fake():
        calls.append(1)
        return {"backdrop": {"grid": True, "cell_px": 30}}

    monkeypatch.setattr(cfg_mod, "load_ui_config", fake)
    gb.reset_config_cache()
    assert gb.grid_cell() == 30 and gb.grid_enabled()
    gb.grid_cell(); gb.grid_enabled(); gb.grid_cell()
    assert len(calls) == 1, "paintEvent 每帧都问，一帧一次读 yaml 太贵——要记一会儿"
    gb.reset_config_cache()
    gb.grid_cell()
    assert len(calls) == 2


# ---------------------------------------------------------------- 2. 贴图

@pytest.mark.parametrize("mode", ["light", "dark"])
def test_tile_pixels_follow_mihoyo(mode: str) -> None:
    theme.set_mode(mode)
    c = _tokens(mode)
    tile = gb.grid_tile(CELL, QColor(c["bg"]), QColor(c["line"]), QColor(c["soft"]), 1.0)
    img = tile.toImage()
    assert img.width() == img.height() == CELL
    # 第 0 行：两端各 CAP 个像素是 line，中段 soft
    assert _hex(img, 0, 0) == c["line"] and _hex(img, CAP - 1, 0) == c["line"]
    assert _hex(img, CAP, 0) == c["soft"] and _hex(img, CELL // 2, 0) == c["soft"]
    assert _hex(img, CELL - CAP - 1, 0) == c["soft"] and _hex(img, CELL - CAP, 0) == c["line"]
    assert _hex(img, CELL - 1, 0) == c["line"]
    # 第 0 列同理
    assert _hex(img, 0, CAP - 1) == c["line"] and _hex(img, 0, CELL // 2) == c["soft"]
    assert _hex(img, 0, CELL - 1) == c["line"]
    # 其余都是底色：第 1 行 / 第 1 列起一个线像素都没有
    assert _hex(img, 1, 1) == c["bg"] and _hex(img, CELL // 2, CELL // 2) == c["bg"]
    assert _hex(img, CELL - 1, CELL - 1) == c["bg"] and _hex(img, 1, CELL - 1) == c["bg"]


def test_tile_at_device_pixel_ratio_2_doubles_everything() -> None:
    c = _tokens("light")
    tile = gb.grid_tile(CELL, QColor(c["bg"]), QColor(c["line"]), QColor(c["soft"]), 2.0)
    assert tile.devicePixelRatio() == 2.0
    img = tile.toImage()
    assert img.width() == img.height() == CELL * 2
    assert _hex(img, 0, 0) == c["line"] and _hex(img, 2 * CAP - 1, 0) == c["line"]
    assert _hex(img, 2 * CAP, 0) == c["soft"]
    assert _hex(img, 0, 1) == c["line"] and _hex(img, 5, 1) == c["line"], "线 1 个逻辑像素厚 = 2 个设备像素"
    assert _hex(img, 2, 2) == c["bg"]


def test_tile_is_cached_by_its_colours() -> None:
    c = _tokens("light")
    a = gb.grid_tile(CELL, QColor(c["bg"]), QColor(c["line"]), QColor(c["soft"]), 1.0)
    b = gb.grid_tile(CELL, QColor(c["bg"]), QColor(c["line"]), QColor(c["soft"]), 1.0)
    assert a is b, "同样的参数要拿到同一张"
    d = _tokens("dark")
    other = gb.grid_tile(CELL, QColor(d["bg"]), QColor(d["line"]), QColor(d["soft"]), 1.0)
    assert other is not a and other.toImage().pixelColor(0, 0).name().lower() == d["line"], \
        "换了颜色就是另一张（换主题不会留着旧颜色）"


def test_a_tiny_cell_keeps_the_caps_apart() -> None:
    c = _tokens("light")
    tile = gb.grid_tile(gb.CELL_MIN // 2, QColor(c["bg"]), QColor(c["line"]), QColor(c["soft"]), 1.0)
    img = tile.toImage()
    assert img.width() == gb.CELL_MIN // 2
    assert _hex(img, 0, 0) == c["line"] and _hex(img, img.width() - 1, 0) == c["line"]
    assert _hex(img, 1, 1) == c["bg"]


# ---------------------------------------------------------------- 3. 真页根

@pytest.mark.parametrize("mode", ["light", "dark"])
def test_page_root_shows_the_grid_inside_but_not_on_the_border(mode: str) -> None:
    c = _tokens(mode)
    img = _grab(_Page(), mode)
    b = PAGE_BORDER_PX
    # 贴图锚在控件 (0, 0)：第一条竖线在 x = CELL、第一条横线在 y = CELL，交叉点是 line
    assert _hex(img, CELL, CELL) == c["line"]
    assert _hex(img, CELL, b) == c["line"], "竖线顶上那几个像素（两端）是 grid.line"
    assert _hex(img, CELL, CELL // 2) == c["soft"], "竖线中段是 grid.lineSoft"
    assert _hex(img, b, CELL) == c["line"] and _hex(img, CELL // 2, CELL) == c["soft"]
    assert _hex(img, 2 * CELL, CELL // 2) == c["soft"] and _hex(img, 2 * CELL, 2 * CELL) == c["line"]
    # 格子里面是底色
    assert _hex(img, CELL // 2, CELL // 2) == c["bg"] and _hex(img, CELL + 3, CELL + 3) == c["bg"]
    # 那圈 2 像素描边上一个线像素都没有（常态透明描边底下露的是 bg.work）
    for i in range(b):
        assert _hex(img, i, CELL) == c["bg"], f"左边描边第 {i} 列上不该有线"
        assert _hex(img, CELL, i) == c["bg"], f"上边描边第 {i} 行上不该有线"
        assert _hex(img, img.width() - 1 - i, CELL) == c["bg"]
        assert _hex(img, CELL, img.height() - 1 - i) == c["bg"]


def test_the_grid_follows_a_theme_switch_without_rebuilding() -> None:
    page = _Page()
    light = _grab(page, "light")
    dark = _grab(page, "dark")
    assert _hex(light, CELL, CELL) == _tokens("light")["line"]
    assert _hex(dark, CELL, CELL) == _tokens("dark")["line"]


def test_a_page_that_opts_out_paints_only_the_work_background() -> None:
    c = _tokens("light")
    img = _grab(_PlainPage(), "light")
    assert _count(img, c["line"]) == 0 and _count(img, c["soft"]) == 0
    assert _hex(img, CELL, CELL) == c["bg"]


def test_the_config_switch_turns_the_grid_off(monkeypatch) -> None:
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_ui_config", lambda: {"backdrop": {"grid": False}})
    gb.reset_config_cache()
    c = _tokens("light")
    img = _grab(_Page(), "light")
    assert _count(img, c["line"]) == 0 and _count(img, c["soft"]) == 0
    assert _hex(img, CELL, CELL) == c["bg"]


def test_cell_size_from_config_scales_with_the_font(monkeypatch) -> None:
    import bll.config as cfg_mod

    monkeypatch.setattr(cfg_mod, "load_ui_config", lambda: {"backdrop": {"grid": True, "cell_px": 40}})
    gb.reset_config_cache()
    c = _tokens("light")
    img = _grab(_Page(), "light")
    assert _hex(img, 40, 40) == c["line"] and _hex(img, 24, 24) == c["bg"]
    theme.set_font_scale(1.5)
    gb.reset_config_cache()
    img = _grab(_Page(), "light")
    assert _hex(img, 60, 60) == c["line"] and _hex(img, 40, 40) == c["bg"], "字号放大，格子跟着放大"
    theme.set_font_scale(1.0)


def test_the_chat_page_has_no_grid() -> None:
    from activity.chat_activity import ChatActivity

    assert ChatActivity.backdrop_grid is False
    page = ChatActivity()
    page._exec_dialogs = False                     # noqa: SLF001
    c = _tokens("light")
    img = _grab(page, "light", size=(720, 520))
    assert _count(img, c["line"]) == 0 and _count(img, c["soft"]) == 0


def test_the_home_page_shows_grid_lines_in_its_white_space() -> None:
    from activity.home_activity import HomeActivity

    assert HomeActivity.backdrop_grid is True
    page = HomeActivity()
    page._exec_dialogs = False                     # noqa: SLF001
    page._prompt._exec_dialogs = False             # noqa: SLF001
    c = _tokens("light")
    img = _grab(page, "light", size=(960, 720))
    assert _count(img, c["line"]) > 0 and _count(img, c["soft"]) > 0, "首页的留白里要看得到格子"


# ---------------------------------------------------------------- 4. 卡片实底不透

@pytest.mark.parametrize("mode", ["light", "dark"])
def test_card_interior_inside_a_grid_page_is_still_bg_card(mode: str) -> None:
    from tests.test_card_grid_offscreen import _body_point, _items
    from ui.widgets.card_grid import CardGridView

    page = _Page()
    lay = QVBoxLayout(page)
    lay.setContentsMargins(0, 0, 0, 0)
    view = CardGridView(kind="folder")
    lay.addWidget(view)
    _styled(page, mode)
    page.resize(640, 480)
    page.show()
    view.set_items(_items())
    _settle()
    # 抓整页再换算坐标：视区自己不铺底，单抓视区时透明处是 Qt 的缺省窗色，看不到页根
    whole = page.grab().toImage()
    vp = view.viewport()
    point = vp.mapTo(page, _body_point(view, 1))
    got = whole.pixelColor(point).name().lower()
    assert got == theme.tokens(mode)["bg.card"].lower(), f"{mode}：卡片内部该是实底 {got}"
    # 卡片之间的空隙从视区透出来的是页根：底色或格子线，不是卡片色
    rect = view.card_rect(1)
    seam = whole.pixelColor(vp.mapTo(page, rect.topRight()).x() + 2,
                            vp.mapTo(page, rect.center()).y()).name().lower()
    assert seam in _tokens(mode).values(), f"{mode}：卡片之间透出来的该是页根（底色或格子线），实际 {seam}"
    page.close()


# ---------------------------------------------------------------- 5. 护栏

def test_page_border_constant_matches_base_qss() -> None:
    qss = (ROOT / "ui" / "styles" / "base.qss").read_text(encoding="utf-8")
    # 块体里有 `@{bg.work}` 这种占位符，`[^}]*` 会在它的 `}` 上提前收口（test_sidebar_toggles 文件头那条）
    block = re.search(r"#pageRoot\s*\{((?:[^{}]|@\{[^}]*\})*)\}", qss)
    assert block, "base.qss 里没有 #pageRoot 那一条了"
    m = re.search(r"border:\s*(\d+)px", block.group(1))
    assert m and int(m.group(1)) == PAGE_BORDER_PX, (
        f"base.qss 的 #pageRoot 描边是 {m.group(1) if m else '?'}px，_base.PAGE_BORDER_PX 是 {PAGE_BORDER_PX}——两边要同值")


def test_module_contains_no_pictographs() -> None:
    from tests.test_plain_text_ui import _pictograph_in

    src = (ROOT / "ui" / "widgets" / "grid_backdrop.py").read_text(encoding="utf-8")
    assert not _pictograph_in(src), "画法模块里一个图形字符都不许有（铁律 5）"


def test_paint_grid_says_no_when_it_cannot_paint() -> None:
    from PySide6.QtGui import QPainter

    img = QImage(10, 10, QImage.Format.Format_RGB32)
    p = QPainter(img)
    try:
        assert gb.paint_grid(p, QRect()) is False, "空矩形什么都不画"
        assert gb.paint_grid(p, QRect(0, 0, 10, 10), dpr=1.0) is True
    finally:
        p.end()
