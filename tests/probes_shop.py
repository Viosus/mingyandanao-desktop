"""车间草稿本的画布与任务单窗：用例共用的查法（2026-12-02；口径同 `tests/probes_viewer.py`——只给测试看的东西不长在界面类上）。

`ui/widgets/shop_canvas.ShopCanvas` 与 `ui/widgets/shop_sheet_window.ShopSheetWindow` 只留程序自己会调的公开方法
（`tests/test_no_dead_code.py` 钉着）；用例要看的那几样私有状态从这里取，第一个参数是那个对象。
这份要在 Win7 那套（Python 3.8 + PySide2，经 `packaging/win7` 的垫片）上照样能跑：不写 3.9+ 的语法；
图形项一律从控件自己记着的字典里取，不从场景里回取。
"""

from __future__ import annotations


# ---------------------------------------------------------------- ShopCanvas：视图

def zoom(canvas) -> float:
    """此刻的缩放比（每点几像素）。"""
    return canvas._zoom                                                  # noqa: SLF001


def fit_sticks(canvas) -> bool:
    """「适应宽度」还粘着没有（人一缩放就解除）。"""
    return bool(canvas._fit)                                             # noqa: SLF001


def page_item(canvas, key):
    """这一页的矩形项（局部坐标 = 页的点）。"""
    return canvas._page_items.get(key)                                   # noqa: SLF001


def page_keys(canvas) -> list:
    return [p["key"] for p in canvas._pages]                             # noqa: SLF001


def pix_item(canvas, key):
    """贴在这一页上的页图项；还没读进来是 None。"""
    return canvas._pix_items.get(key)                                    # noqa: SLF001


def load_images(canvas) -> None:
    """不等去抖的计时器，当场把视口附近的页图读进来。"""
    canvas._sync_images()                                                # noqa: SLF001


def view_pos(canvas, key, x_pt: float, y_pt: float):
    """这一页上的一个点（点）现在落在视口的哪儿（QPoint，取整到像素）。"""
    from PySide6.QtCore import QPointF

    item = canvas._page_items[key]                                       # noqa: SLF001
    return canvas.mapFromScene(item.mapToScene(QPointF(x_pt, y_pt)))      # 转过的页也对


def page_turns(canvas, key) -> int:
    """这一页转了几个 90°（0～3，只是看的样子）。"""
    return int(canvas._turns.get(str(key or ""), 0)) % 4                # noqa: SLF001


def page_point(canvas, pos) -> tuple:
    """视口上的一个位置落在哪一页的哪个点上：(页键, x 点, y 点)；不在页上是 (None, 0, 0)。
    用的是 Qt 自己的 `mapToScene`，不走画布那份换算——拿它核画布发出来的点。"""
    from PySide6.QtCore import QPoint

    scene = canvas.mapToScene(QPoint(int(pos.x()), int(pos.y())))
    for page in canvas._pages:                                           # noqa: SLF001
        local = canvas._page_items[page["key"]].mapFromScene(scene)      # noqa: SLF001
        x, y = local.x(), local.y()
        if 0 <= x <= page["w"] and 0 <= y <= page["h"]:
            return page["key"], x, y
    return None, 0.0, 0.0


# ---------------------------------------------------------------- ShopCanvas：图层与标注

def layer_item(canvas, page_key, layer):
    """这一页这个图层的容器项；还没用到过是 None。"""
    return canvas._layer_items.get((page_key, layer))                    # noqa: SLF001


def tick_item(canvas, row_key, layer):
    """这一行这道工序画着的勾；没勾是 None。"""
    return canvas._tick_items.get((row_key, layer))                      # noqa: SLF001


def tick_keys(canvas) -> set:
    """页上画着勾的 (行键, 图层)。"""
    return set(canvas._tick_items)                                       # noqa: SLF001


def stroke_item(canvas, cid):
    """这一笔的图形项；被擦了、没画是 None。"""
    return canvas._stroke_items.get(cid)                                 # noqa: SLF001


def stroke_cids(canvas) -> set:
    """页上画着的笔迹。"""
    return set(canvas._stroke_items)                                     # noqa: SLF001


def pending_cids(canvas) -> list:
    """自己写了、服务端还没回话的那几条（照先后）。"""
    return list(canvas._pending)                                         # noqa: SLF001


def undo_depth(canvas) -> int:
    """还能撤几下。"""
    return len(canvas._undo)                                             # noqa: SLF001


def locked(canvas) -> bool:
    return bool(canvas._locked)                                          # noqa: SLF001


def tool_now(canvas) -> str:
    """眼下真起作用的工具（写不了时勾、笔、橡皮都退成平移）。"""
    return canvas._tool_now()                                            # noqa: SLF001


def active_layer(canvas) -> str:
    return canvas._active                                                # noqa: SLF001


def layer_shown(canvas, layer) -> bool:
    return bool(canvas._layer_visible.get(layer, True))                  # noqa: SLF001


def pen(canvas) -> tuple:
    """笔现在的 (颜色, 线宽分点)；颜色空串 = 跟着当前图层。"""
    return canvas._pen_color, canvas._pen_width                          # noqa: SLF001


def lit_item(canvas):
    """点亮的那一行垫着的淡色矩形；没点亮是 None。"""
    return canvas._lit_item                                              # noqa: SLF001


def dwg_rows(canvas) -> set:
    """「图」格上画了记号的那几行（这一行对上了图纸）。"""
    return set(canvas._dwg_items)                                        # noqa: SLF001


def changed_rows(canvas) -> set:
    """垫着警示淡色的行键。"""
    return set(canvas._changed_items)                                    # noqa: SLF001


def image_paths(canvas) -> dict:
    """已经交给画布的页图：sha → 路径。"""
    return dict(canvas._image_paths)                                     # noqa: SLF001


# ---------------------------------------------------------------- ShopSheetWindow

def canvas_of(window):
    return window._canvas                                                # noqa: SLF001


def head_text(window) -> str:
    """最上面那一行数据。"""
    return window._head.text()                                           # noqa: SLF001


def alert_text(window) -> str:
    """最上面那一行后面用警示色写的那一句；没露出来是空串。"""
    alert = window._alert                                                # noqa: SLF001
    return "" if alert.isHidden() else alert.text()


def said_text(window) -> str:
    """最下面那一行结果。"""
    return window._said.text()                                           # noqa: SLF001


def layer_rows(window) -> dict:
    """图层面板：图层名 → (显隐的勾选格, 「写这一层」的单选)，照面板上的先后。"""
    return {name: (row["show"], row["write"]) for name, row in window._layer_rows.items()}   # noqa: SLF001


def tab_titles(window) -> list:
    tabs = window._tabs                                                  # noqa: SLF001
    return [tabs.tabText(i) for i in range(tabs.count())]


def current_tab(window) -> int:
    return window._tabs.currentIndex()                                   # noqa: SLF001


def pick_tab(window, index: int) -> None:
    """像人点了第几个页签。"""
    window._tabs.setCurrentIndex(index)                                  # noqa: SLF001


def tool_button(window, tool):
    """工具条上勾 / 笔 / 橡皮那三颗里的一颗。"""
    return window._tool_btns[tool]                                       # noqa: SLF001


def undo_button(window):
    return window._undo_btn                                              # noqa: SLF001


def pen_tools_hidden(window) -> bool:
    """线宽与墨色那一排藏着没有。"""
    return window._pen_tools.isHidden()                                  # noqa: SLF001


def ink_chips(window) -> list:
    """墨色那一排：第一枚是「图层色」，后面六枚照 PEN_COLORS 的先后。"""
    return list(window._ink_chips)                                       # noqa: SLF001


def width_chips(window) -> list:
    return list(window._width_chips)                                     # noqa: SLF001


# ---------------------------------------------------------------- 车间页（activity/shop_activity.py）

def page_hint(page) -> str:
    """状态行那一句。"""
    return page._hint.text()                                             # noqa: SLF001


def page_notes(page) -> str:
    """同步附带的那几句（全文）。"""
    return page._notes.text()                                            # noqa: SLF001


def page_count(page) -> str:
    return page._count.text()                                            # noqa: SLF001


def segment(page) -> str:
    """排单的人眼下看的那一段。"""
    return page._segment                                                 # noqa: SLF001


def segment_tabs(page):
    return page._seg                                                     # noqa: SLF001


def find_box(page):
    return page._find                                                    # noqa: SLF001


def body_hidden(page) -> bool:
    """列表与右详情那一大块藏着没有（车间用不了时只剩状态行）。"""
    return page._body.isHidden()                                         # noqa: SLF001


def detail_hidden(page) -> bool:
    return page._detail.isHidden()                                       # noqa: SLF001


def plan_widgets(page) -> tuple:
    """只给排单的人摆的那几样（段切换 + 排单的键）。"""
    return tuple(page._plan_widgets)                                     # noqa: SLF001


def page_button(page, name: str):
    """车间页上叫这个名字的那颗键（`ShopActivity` 里 `_xxx_btn`，name 写 xxx）。"""
    return getattr(page, f"_{name}_btn")


def _table_texts(table) -> list:
    out = []
    for r in range(table.rowCount()):
        out.append([table.item(r, c).text() if table.item(r, c) is not None else "" for c in range(table.columnCount())])
    return out


def sheet_rows(page) -> list:
    """左表每一行的字。"""
    return _table_texts(page._table)                                     # noqa: SLF001


def sheet_cell(page, row: int, col: int):
    return page._table.item(row, col)                                    # noqa: SLF001


def step_rows(page) -> list:
    """工序进度表每一行的字。"""
    return _table_texts(page._steps_table)                               # noqa: SLF001


def drawing_rows(page) -> list:
    """图纸对应表每一行的字。"""
    return _table_texts(page._dwg_table)                                 # noqa: SLF001


def select_sheet_row(page, row: int) -> None:
    """像人点了左表第几行。"""
    page._table.selectRow(row)                                           # noqa: SLF001


def select_drawing_rows(page, rows) -> None:
    """像人在图纸表里选了这几行。"""
    from PySide6.QtCore import QItemSelectionModel

    table = page._dwg_table                                              # noqa: SLF001
    table.clearSelection()
    for r in rows:
        table.selectionModel().select(table.model().index(r, 0),
                                      QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)


def selected_sheet(page):
    """选中的那一张的单号（没选中是 None）。"""
    return page._sid                                                     # noqa: SLF001


def viewers(page) -> dict:
    """开着的查看窗：单号 → 控制器。"""
    return dict(page._viewers)                                           # noqa: SLF001


def last_dialog(page):
    """最后一扇建起来的小窗（测试里只建不 exec）。"""
    return page._last_dialog                                             # noqa: SLF001


# ---------------------------------------------------------------- 查看窗的控制器（activity/shop_viewer.py）

def viewer_window(viewer):
    """控制器手上那扇窗（关了是 None）。"""
    return viewer._window                                                # noqa: SLF001


def poll_now(viewer) -> None:
    """不等计时器，当场轮询一趟（窗关了什么都不做）。"""
    viewer._poll()                                                       # noqa: SLF001


def poll_timer(viewer):
    return viewer._timer                                                 # noqa: SLF001


def viewer_cursor(viewer) -> int:
    """轮询的游标（上一趟回来的 next）。"""
    return viewer._cursor                                                # noqa: SLF001


def queued_ops(viewer) -> list:
    """排着还没交出去的操作。"""
    return list(viewer._queue)                                           # noqa: SLF001


# ---------------------------------------------------------------- 车间名单窗、指定图纸窗

def crew_table(dialog):
    return dialog._table                                                 # noqa: SLF001


def crew_steps(dialog):
    return dialog._step_list                                             # noqa: SLF001


def crew_said(dialog) -> str:
    return dialog._said.text()                                           # noqa: SLF001


def crew_save(dialog):
    return dialog._save_btn                                              # noqa: SLF001


def pin_targets(dialog):
    return dialog._targets                                               # noqa: SLF001


def pin_pages(dialog):
    return dialog._page_list                                             # noqa: SLF001


def pin_boxes(dialog) -> tuple:
    """(「这张没有图」, 「整单的图纸全给每张任务单」)"""
    return dialog._none_box, dialog._all_box                             # noqa: SLF001


def pin_save(dialog):
    return dialog._save_btn                                              # noqa: SLF001
