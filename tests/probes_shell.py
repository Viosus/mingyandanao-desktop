"""壳层与公用小控件的「看一眼 / 点一下」：只给用例用（2026-10-06 卡顿与瘦身，从程序里挪过来）。

用户那天拍板「测试用的界面其实可以不用了」：页面 / 控件上那些**程序自己一处都不调、只有用例在调**的公开方法
从程序里删掉。用例要钉的事一件没少，只是查法挪到这里——每个函数照删掉的那个方法起名、第一个参数是原先那个对象，
读的是**同一批私有属性**、做的是同一件事，所以断言的意思一字未变。

范围：主窗口（`activity/main_window.py`）与 `ui/widgets/` 下壳层那一批（页签条、拖签、卡片网格、侧栏、底栏、
待办栏、窗框、眼睛、快速切换、确认窗、「不算缺」小窗……）。只用一两次的就地写私有属性，不进这里。

**程序这边别 import 它**：真要用哪一个，回到控件上加一个真接口（有调用方的那种）。
3.8 也要能跑（Win7 那一关的 PySide2 环境照样跑这批用例）。
"""

from __future__ import annotations


# ------------------------------------------------------------ 主窗口（activity/main_window.py）

def work_width(win) -> int:
    """工作区那一格现在多宽（藏着算 0）。"""
    return 0 if win._work_cell.isHidden() else win._split.sizes()[0]


def tab_drop_zone(win, key: str, global_pos):
    """某一签拖到全局点 `global_pos` 上松手算什么（`split_controller.DropZone`）。"""
    return win._split_ctl.zone(key, global_pos)


def drop_tab(win, key: str, global_pos) -> str:
    """某一签在全局点 `global_pos` 上松手（同真拖那一下）。回做了哪一种，什么都没做给空串。"""
    return win._split_ctl.drop(key, global_pos)


def open_tabs(win) -> list:
    """现在开着哪几签（按先后）。"""
    return list(win._open_tabs)


# ------------------------------------------------------------ 卡片网格（ui/widgets/card_grid.py）

def cached_pixmaps(delegate) -> int:
    """`CardDelegate` 现在攒着几张卡片图。"""
    return len(delegate._pixmaps)


def relayout(view) -> None:
    """当场按现在的宽重新排（Qt 平时在改尺寸时自己排；用例要立刻量的时候调）。"""
    view._apply_geometry()
    view.doItemsLayout()
    view.viewport().update()


def item_at(view, pos):
    """网格坐标 `pos` 底下是哪一项（`CardItem`，组头也算）；空白处给 None。"""
    from ui.widgets.card_grid import ROLE_ITEM

    index = view.indexAt(pos)
    return index.data(ROLE_ITEM) if index.isValid() else None


def card_keys(view) -> list:
    """所有卡片的 key（按摆的顺序，组头不算）。"""
    model = view.card_model()
    if model is None:
        return []
    return [model.item(n).key for n in model.card_rows()]


def empty_text(view) -> str:
    """一张卡片都没有时网格中间写的那句话（空串 = 什么都不写）。"""
    return view._empty_text


# ------------------------------------------------------------ 确认窗 / 丢弃带 / 按下波纹 / 进度环

def body_text(dlg) -> str:
    """`ConfirmDialog` 正文那句话。"""
    return dlg._body.text()


def is_hot(zone) -> bool:
    """丢弃带（`discard_zones._DiscardZone`）此刻是不是「热」的（有东西拖在上面）。"""
    return zone._hot


def is_running(ripple) -> bool:
    """按下波纹（`press_feedback.PressRipple`）的动画在不在跑。"""
    from PySide6.QtCore import QVariantAnimation

    return ripple._anim.state() == QVariantAnimation.State.Running


def is_indeterminate(ring) -> bool:
    """进度环（`ring_progress.RingProgress`）是不是在「不知道多少」那一档转圈。"""
    return ring._indeterminate


# ------------------------------------------------------------ 眼睛（eye_assistant / eye_bubbles / eye_dock）

def screen_name(eye) -> str:
    """眼睛记着自己停在哪块屏上（屏名）。"""
    return eye._screen_name


def expression(eye) -> str:
    """眼睛此刻的表情（`eye_paint.EXPRESSIONS` 里的一种，空串 = 平常）。"""
    return eye._expression


def expression_source(eye) -> str:
    """这个表情是谁定的：state / mood / api / hover / sleep，空串 = 没有表情。"""
    return eye._expr_source


def blink_level(eye) -> float:
    """眨到哪儿了：0 = 睁着，1 = 闭上。"""
    return eye._blink


def blink_pending(eye) -> bool:
    """下一次眨眼排没排上（循环播放那一环）。"""
    return eye._blink_timer.isActive()


def blinking(eye) -> bool:
    """眨那一下的动画在不在跑。"""
    from PySide6.QtCore import QVariantAnimation

    return eye._blink_anim.state() == QVariantAnimation.State.Running


def animating(menu) -> bool:
    """眼睛那圈泡（`EyeBubbleMenu`）的展开 / 收起动画在不在跑。"""
    from PySide6.QtCore import QVariantAnimation

    return menu._anim.state() == QVariantAnimation.State.Running


def corner_style(dock) -> str:
    """小浮层（`EyeDock`）的角此刻怎么切："dwm" / "mask"（小屏圆角，谁切的）、"square"（贴边直角）、
    "none"（还没显示过）。"""
    return dock._corner_style


# ------------------------------------------------------------ 底栏（ui/widgets/footer_bar.py）

def progress_showing(bar) -> bool:
    """底栏那个进度环露没露着。"""
    return not bar._ring.isHidden()


def progress_text(bar) -> str:
    """底栏进度环旁边那句话。"""
    return bar._ring_text.text()


# ------------------------------------------------------------ 「不算缺」小窗（ui/widgets/inbox_excuse_dialog.py）

def rule_allowed(dlg) -> bool:
    """「以后都不算缺」那一档摆没摆出来（开关关着 / 这一项交不了规则时不摆）。"""
    return not dlg._rule.isHidden()


def pick_rule_mode(dlg, on: bool = True) -> None:
    """点「以后都不算缺」（`on=False` 点「只这一单」）。"""
    (dlg._rule if on else dlg._once).setChecked(True)


def pick_scope(dlg, mine: bool) -> None:
    """点范围：只这家（`mine`）/ 所有客户。那一项没摆出来就什么都不点。"""
    btn = dlg._mine if mine else dlg._all
    if btn is not None:
        btn.setChecked(True)


def scope_chosen(dlg) -> str:
    """现在选的范围：all / mine / ""（还没选）。"""
    if dlg._mine is not None and dlg._mine.isChecked():
        return "mine"
    return "all" if dlg._all.isChecked() else ""


def scope_names(dlg) -> list:
    """范围那几项的字（摆出来的才算）。"""
    return [b.text() for b in (dlg._all, dlg._mine) if b is not None]


def cond_names(dlg) -> list:
    """条件那几格的字。"""
    return [box.text() for _pair, box in dlg._cond_boxes]


def pick_conds(dlg, *names: str) -> None:
    """条件只勾 `names` 那几格，别的取消。"""
    for _pair, box in dlg._cond_boxes:
        box.setChecked(box.text() in names)


def set_why(dlg, text: str) -> None:
    """往「理由」那一格里写字。"""
    dlg._why.setText(text)


def trial_text(dlg) -> str:
    """试跑那几行。"""
    return dlg._trial.text()


# ------------------------------------------------------------ 快速切换（ui/widgets/quick_switcher.py）

def set_results(dlg, hits, problems=()) -> None:
    """把一批结果当成「现在框里那个词」查回来的交给 `QuickSwitcher`（不起线程、不连库）。"""
    dlg._take(dlg._current_text(), hits, problems)


def visible_titles(dlg) -> list:
    """列表里能选的那几行的字（组头 / 提示行不算）。"""
    from ui.widgets.quick_switcher import _ROLE_HIT

    return [dlg._list.item(i).text() for i in range(dlg._list.count())
            if dlg._list.item(i).data(_ROLE_HIT) is not None]


# ------------------------------------------------------------ 侧栏（ui/widgets/sidebar.py）

def badge_tone(btn) -> str:
    """侧栏按钮（`NavButton`）角标的色调：normal / blocked …"""
    return btn._badge_tone


def timing(sidebar) -> dict:
    """侧栏现在用的三个时长（键同 `TIMING_DEFAULT`）。"""
    return {"expand_delay_ms": sidebar._expand_timer.interval(),
            "collapse_delay_ms": sidebar._collapse_timer.interval(),
            "animation_ms": sidebar._animation_ms}


def account_text(sidebar) -> str:
    """侧栏底下账号那一块的名字那一行。"""
    return sidebar._account.text()


def account_detail(sidebar) -> str:
    """侧栏底下账号那一块的第二行（公司 / 权限，或没登录时那句）。"""
    return sidebar._account.detail()


def reveal(sidebar) -> float:
    """侧栏上的字此刻多实（0 = 图标轨上看不见，1 = 展开到位全实；动画途中由宽度算出来，2026-10-12）。"""
    return sidebar._reveal


# ------------------------------------------------------------ 拖签（ui/widgets/tab_drag.py）

def indicator_style(ind) -> str:
    """落点提示（`DropIndicator`）此刻是哪一种样子：`STYLE_HALF` / `STYLE_WINDOW`。"""
    return ind._style


def show_half(ind, side: str, within=None, gap=None) -> None:
    """把落点提示摆在 `within`（缺省：父控件整块）的左 / 右半上。"""
    from PySide6.QtCore import QRect

    from bll.widgets.theme import T
    from ui.widgets.tab_drag import HALF_GAP, half_rect

    parent = ind.parentWidget()
    if within is None:
        within = parent.rect() if parent is not None else QRect()
    ind.show_rect(half_rect(within, side, int(T.px(HALF_GAP)) if gap is None else gap))


def thumbnail_shown(ghost) -> bool:
    """拖签影子（`TabDragGhost`）上带没带页面缩略图。"""
    return ghost._thumb_shown


# ------------------------------------------------------------ 页签条（ui/widgets/tab_strip.py）

def is_on_screen(btn) -> bool:
    """这一签（`_TabButton`）是不是标着「在眼前」（分屏的另一格里那种）。"""
    return btn._on_screen


def edge_zone(strip, side: str):
    """左 / 右边缘那一块（被裁掉的签的指路）；side 不是 left / right 给 None。"""
    return strip._edges.get(str(side or ""))


def edge_shown(strip, side: str) -> bool:
    """那一侧此刻露着「还有签」的指路没有。判 `isHidden()`：页面没 show 时 `isVisible` 恒假。"""
    zone = strip._edges.get(str(side or ""))
    return zone is not None and not zone.isHidden()


def dragging_key(strip) -> str:
    """正在被拖的是哪一签（没在拖给空串）。"""
    return strip._drag_key


def insert_marker_index(strip) -> int:
    """插入线此刻指着第几道缝；藏着为 -1。"""
    return strip._marker_index if not strip._marker.isHidden() else -1


# ------------------------------------------------------------ 待办栏（ui/widgets/todo_bar.py）

def check_box(row):
    """待办那一行（`_TodoRow`）的勾选框（阶段那种没有，给 None）。"""
    return row._check


def tag_text(row) -> str:
    """待办那一行左边的小标（进行中 / 手写 / 会后 / 卡住）。"""
    return row._tag.text()


def is_collapsed(bar) -> bool:
    """待办栏收没收起来。"""
    return bar._collapsed


def add_editor(bar):
    """「加一条」那个输入框。"""
    return bar._editor


def add_button(bar):
    """待办栏表头上的「加一条」。"""
    return bar._add_btn


def toggle_button(bar):
    """待办栏表头上的收起 / 展开。"""
    return bar._toggle_btn


# ------------------------------------------------------------ 窗框（ui/widgets/window_chrome.py）

def border_on(chrome) -> bool:
    """`FramelessChrome` 此刻画没画那道 1px 窗边（窗已经没了算没画）。"""
    from ui.widgets.window_chrome import BORDER_PROP

    try:
        return chrome._border_widget.property(BORDER_PROP) == "on"
    except RuntimeError:
        return False


# ------------------------------------------------------------ 新手引导（activity/tour_controller.py）

def tour_state(win) -> dict:
    """引导此刻在跑什么：kind（app / page / None）、key、index（第几步，0 起）、mark（气泡建了没）、visible（露着没）。"""
    ctl = win._tour_ctl
    mark = ctl._mark
    try:
        visible = bool(mark is not None and not mark.isHidden())
    except RuntimeError:
        visible = False
    return {"kind": ctl._kind, "key": ctl._key, "index": ctl._i, "mark": mark is not None, "visible": visible}


def coach_mark(win):
    """引导的气泡（`CoachMark`），还没建过给 None。"""
    return win._tour_ctl._mark


def anchor_ring(win):
    """引导此刻给锚点戴着的那圈描边（`coach_mark._AnchorRing`），没戴给 None（2026-10-12）。"""
    return win._tour_ctl._ring


def ring_animating(ring) -> bool:
    """那圈描边的呼吸动画在不在跑。"""
    from PySide6.QtCore import QVariantAnimation

    return ring._anim.state() == QVariantAnimation.State.Running


# ------------------------------------------------------------ 自动更新（activity/update_controller.py）

def update_state(win) -> dict:
    """自动更新此刻在干什么：timer_armed（排着下一次自动查没有）、checking / downloading（两条线程在不在跑）、
    info（下载的是哪一版，`UpdateInfo` 或 None）、pending（人确认安装之后留给 main 的 (命令, 目录)）、
    stopped（关窗之后）。"""
    from activity.update_controller import _running

    ctl = win._update_ctl
    return {"timer_armed": ctl._timer.isActive(), "checking": _running(ctl._check_worker),
            "downloading": _running(ctl._dl_worker), "info": ctl._info,
            "pending": getattr(win, "_pending_update", None), "stopped": ctl._stopped}


def footer_text(bar) -> str:
    """底栏左边此刻画着的那句（几秒钟的一句话 > 报警 > 常驻状态）。"""
    return bar._alarm_text.text()


# ------------------------------------------------------------ 环形进度（ui/widgets/ring_progress.py）

def ring_fraction(ring) -> float:
    """走到几分之几（2026-10-26 底栏那一句挪进 bll/widgets/progress_text 之后，程序里没人再读它）。"""
    return (ring._done / ring._total) if ring._total > 0 else 0.0


# ------------------------------------------------------------ 2026-11-15 瘦身：又一批只剩用例在调的查法 / 拨法

def _is(obj, *names: str) -> bool:
    """`obj` 是不是（或继承自）这几个类之一——按类名认，探针不 import 页面模块。"""
    return any(c.__name__ in names for c in type(obj).__mro__)


def host_mode(w) -> str:
    """对话页（或它的面板头）此刻摆在哪儿："page" / "panel" / "dock"（`AiPanelHeader.set_host_mode` 记的）。"""
    header = w._header if _is(w, "ChatActivity") else w
    return header._mode


def set_screens_provider(ctl, provider) -> None:
    """换掉眼睛与小浮窗「眼下有哪几块屏」的来源（用例拿几块手写的屏来测多屏；`EyeController` 的 eye 与 dock 一起换）。"""
    from ui.widgets import eye_geometry as geo

    eye = ctl.eye
    eye._screens_provider = provider or geo.live_screens
    eye.reposition()
    dock = ctl.dock
    dock._screens_provider = provider
    dock.reclamp()


def is_dragging(w) -> bool:
    """分屏控制器 / 页签条 / 一枚页签此刻是不是正拖着。"""
    if _is(w, "SplitController"):
        return w._drag is not None
    if _is(w, "_TabButton"):
        return w._dragging
    return bool(w._drag_key)


def is_showing(w) -> bool:
    """丢文件那两条带子（上下任一条露着就算）、拖签的落点、拖签的影子露着没有（看 `isHidden()`）。"""
    if _is(w, "DiscardZones"):
        return not (w._top.isHidden() and w._bottom.isHidden())
    return not w.isHidden()


def reload_config(view) -> None:
    """卡片网格当场重读 ui.yaml 的 `cards` 段（自己的覆盖项合并在上面）；尺寸变了就重排。"""
    from ui.widgets.card_grid import grid_config

    view._cfg = view._merged(grid_config())
    if view._apply_geometry():
        view.scheduleDelayedItemsLayout()
    view.viewport().update()


def set_expression(eye, name: str, hold_ms: int = 0) -> None:
    """点名一个表情（`eye_paint.EXPRESSIONS` 里的一种；空串 = 收掉）。`hold_ms` > 0 到点自己收。
    分量与心情同档（来源记 "api"）：压得过困，压不过出错时的惊讶。"""
    if not name:
        if eye._expr_source == "api":
            eye._clear_expression()
        return
    eye._set_expression(name, "api", hold_ms)


def icon_name(w) -> str:
    """图标键（`IconButton`）/「你还可以」那张卡片画的是哪一枚图标。"""
    if _is(w, "QuickActionCard"):
        return w._icon
    return w._name


def icon_names() -> tuple:
    """`line_icons` 认得的全部名字（画得出来的 + 别名），用例逐个画一遍。"""
    from ui.widgets import line_icons

    return tuple(sorted(set(line_icons._ICONS) | set(line_icons._ALIASES)))


def is_rail(sidebar) -> bool:
    """侧栏现在是不是图标轨（逻辑状态；展开动画途中字还没淡进来，这里已经是 False）。"""
    return not sidebar._expanded


def is_data_item(item, column: int = 0) -> bool:
    """这一格的悬停是不是经 `tips.item_data_tip` 打上的数据（四种格子 `setData` 的参数顺序见 tips.py）。"""
    from ui.widgets.tips import TIP_KIND_ROLE, _is_tree_item

    if _is_tree_item(item):
        return item.data(column, TIP_KIND_ROLE) == "data"
    return item.data(TIP_KIND_ROLE) == "data"


def load_ui_template() -> dict:
    """随这一版发出去的界面配置模板（只读仓库里的 `config/ui.example.yaml`）：用例拿它和代码层缺省
    （`EYE_DEFAULTS`、`HOME_DEFAULT`、`GRID_DEFAULT`…）逐格比着钉住。**不读 `config/ui.yaml`**：装机向导抄出来的
    那份一辈子不更新。程序运行时不读这份模板（2026-11-15 从 bll/config 挪来，生产代码里只剩测试在调）。"""
    from pathlib import Path

    import yaml

    path = Path(__file__).resolve().parents[1] / "config" / "ui.example.yaml"
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return data if isinstance(data, dict) else {}


def assist_full(split) -> bool:
    """明言AI 消息列与订单助手卡之间那根分隔条：卡此刻占不占满整个 AI 栏（`ui/widgets/assist_split.AssistSplit`，2026-12-13）。"""
    return bool(split._full)                                       # noqa: SLF001
