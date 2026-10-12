"""网格底：页面根（`bg.work` 那一层）上铺一片很轻的格子（2026-10-12 计划第 10 条，照 mihoyo.com）。

用户：「照 mihoyo.com 给应用加网格底」。mihoyo 的做法（从它 `_nuxt` 包里解出来的，不是转述）：页底
`#F8F9FB`，23px 一格，1px 线，**每条线两端各 4px 深一点（`#E9EFF6`）、中间淡（`#F1F5F9`）**——看上去是
一片很轻的格子、交叉点像一个个小十字。这里逐像素照画：

- `grid_tile(cell, bg, line, line_soft, dpr)`：一格的贴图。填底，第 0 行与第 0 列画 1 像素线，两端各 `T.px(CAP_PX)`
  用 `grid.line`、中段用 `grid.lineSoft`。按 (格子大小, 三个色值, 两端长度, 像素比) 记着——色值进了钥匙，
  换主题 / 字号自然换一张，不会留着旧颜色（同 `card_grid._COLOR_CACHE` 的口径）。
- `paint_grid(painter, rect, dpr)`：`drawTiledPixmap` 一次 blit（Win7 也便宜），贴图锚在**控件的 (0, 0)**，
  不是 rect 的左上——页根留着 2 像素描边、网格从描边里面画起，锚在 rect 上格子会跟着描边错两格。
  三个颜色画的那一刻经 `T.token` 现取（`bg.work` / `grid.line` / `grid.lineSoft`），取不到就什么都不画。
- `grid_enabled()` / `grid_cell()`：读 `ui.yaml` 的 `backdrop` 段（`{grid: true, cell_px: 24}`，`cell_px` 夹 12–64、
  字号 1.0 时的像素、随字号缩放）。**代码里有同一份缺省** `GRID_BACKDROP_DEFAULT`（升级上来的机器那份 ui.yaml
  读不到这一段，照缺省画；模板与它逐格相等，测试钉着）。paintEvent 每一帧都会问，所以读出来的那一段记
  `_CONFIG_TTL_S` 秒再去问 `load_ui_config`（它自己也有按 stat 的缓存，但每问一次都 stat + deepcopy 整份 ui.yaml，
  一帧一次太贵）；改了 yaml 几秒内生效，不用重启。`reset_config_cache()` 给测试与换主题用。

挂在哪：`activity/_base.PageActivity.paintEvent`（类属性 `backdrop_grid`，缺省 True；明言AI 那一页置 False——
大段文字的阅读面要干净）。卡片、面板、表格、输入框本身实底不透，格子只从它们之间的留白透出来
（`CardGridView` 的视区本来就不铺底）。没有设置页开关（要关改 yaml）。

铁律 4：格子大小进 `ui.yaml`，代码层同缺省。铁律 5 / 12：画出来的东西，没有一个字。
Qt5 也走得通（PySide2：`drawTiledPixmap`、`QPixmap.setDevicePixelRatio` 都有）。
"""

from __future__ import annotations

import time

from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap

from bll.widgets.theme import T

#: `ui.yaml` 里 `backdrop` 段的代码缺省；模板 `config/ui.example.yaml` 同值（测试拿两份比着钉住）
GRID_BACKDROP_DEFAULT = {"grid": True, "cell_px": 24}
#: 一格多少像素的上下限（字号 1.0 时）：小于 12 看着是噪点，大于 64 看不出是格子
CELL_MIN, CELL_MAX = 12, 64
#: 每条线两端各几个像素用深一点的 `grid.line`（字号 1.0 时；mihoyo 是 4px）
CAP_PX = 4
#: 读出来的配置记多久（秒）再去问 `load_ui_config`
_CONFIG_TTL_S = 2.0

_config_cache: tuple = ()          # (记下的时刻, 配置 dict)
_tile_cache: dict = {}


# ---------------------------------------------------------------- 配置

def _clamped_cell(value) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return int(GRID_BACKDROP_DEFAULT["cell_px"])
    return max(CELL_MIN, min(CELL_MAX, number))


def backdrop_config(*, fresh: bool = False) -> dict:
    """现读 `ui.yaml` 的 `backdrop` 段（记 `_CONFIG_TTL_S` 秒），逐项校验；读不出的项用 `GRID_BACKDROP_DEFAULT`。"""
    global _config_cache
    now = time.monotonic()
    if not fresh and _config_cache and now - _config_cache[0] < _CONFIG_TTL_S:
        return dict(_config_cache[1])
    try:
        from bll.config import load_ui_config

        section = (load_ui_config() or {}).get("backdrop")
    except Exception:  # noqa: BLE001 - 配置坏了按缺省画，不拦页面
        section = None
    if not isinstance(section, dict):
        section = {}
    out = {
        "grid": section.get("grid", GRID_BACKDROP_DEFAULT["grid"]) is True,
        "cell_px": _clamped_cell(section.get("cell_px", GRID_BACKDROP_DEFAULT["cell_px"])),
    }
    _config_cache = (now, out)
    return dict(out)


def reset_config_cache() -> None:
    """丢掉记着的配置与贴图（测试换配置、换主题 / 字号时调；不调也会在 `_CONFIG_TTL_S` 秒内自己过期）。"""
    global _config_cache
    _config_cache = ()
    _tile_cache.clear()


def grid_enabled() -> bool:
    return bool(backdrop_config()["grid"])


def grid_cell() -> int:
    """一格多少像素（已按字号缩放）。"""
    return max(1, T.px(backdrop_config()["cell_px"]))


# ---------------------------------------------------------------- 贴图与绘制

def grid_tile(cell: int, bg: QColor, line: QColor, line_soft: QColor, dpr: float = 1.0) -> QPixmap:
    """一格的贴图（逻辑 `cell` 像素见方，设备像素 `cell * dpr`）。按 (cell, 三个色值, 两端长度, dpr) 记着。"""
    cell = max(1, int(cell))
    ratio = max(1.0, float(dpr or 1.0))
    cap = int(T.px(CAP_PX))
    key = (cell, bg.name(), line.name(), line_soft.name(), cap, round(ratio, 3))
    hit = _tile_cache.get(key)
    if hit is not None:
        return hit
    side = max(1, int(round(cell * ratio)))
    cap_px = max(1, int(round(cap * ratio)))
    cap_px = min(cap_px, side // 2)                 # 格子太小时两端不许撞在一起
    thick = max(1, int(round(ratio)))               # 线 1 个逻辑像素厚
    img = QImage(side, side, QImage.Format.Format_RGB32)
    img.fill(bg)
    painter = QPainter(img)
    try:
        # 第 0 行：两端 line、中段 line_soft
        painter.fillRect(QRect(0, 0, side, thick), line_soft)
        painter.fillRect(QRect(0, 0, cap_px, thick), line)
        painter.fillRect(QRect(side - cap_px, 0, cap_px, thick), line)
        # 第 0 列：同上
        painter.fillRect(QRect(0, 0, thick, side), line_soft)
        painter.fillRect(QRect(0, 0, thick, cap_px), line)
        painter.fillRect(QRect(0, side - cap_px, thick, cap_px), line)
    finally:
        painter.end()
    tile = QPixmap.fromImage(img)
    tile.setDevicePixelRatio(ratio)
    if len(_tile_cache) > 16:
        _tile_cache.clear()
    _tile_cache[key] = tile
    return tile


def _color(token: str):
    try:
        return QColor(T.token(token))
    except (KeyError, AttributeError):
        return None


def paint_grid(painter: QPainter, rect: QRect, dpr: float = 1.0, cell: int = 0) -> bool:
    """在 `rect` 里铺格子，贴图锚在控件 (0, 0)。颜色现取；取不到任何一个就不画、返回 False。

    `dpr` 由调用方传自己的 `devicePixelRatioF()`——别从 `painter.device()` 取（PySide2 上会把宿主的 Python
    包装挂到 painter 底下，画完一失效就 RuntimeError，2026-10-04 放行审在 card_grid 上逮到过）。"""
    rect = QRect(rect)
    if rect.isEmpty():
        return False
    bg, line, soft = _color("bg.work"), _color("grid.line"), _color("grid.lineSoft")
    if bg is None or line is None or soft is None:
        return False
    step = int(cell) if cell else grid_cell()
    tile = grid_tile(step, bg, line, soft, dpr)
    offset = QPoint(rect.x() % step, rect.y() % step)
    painter.drawTiledPixmap(rect, tile, offset)
    return True
