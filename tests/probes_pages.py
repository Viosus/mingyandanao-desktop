"""页面用例共用的查法（2026-10-06 卡顿与瘦身：测试专用的界面方法从程序里删掉）。

用户 2026-10-06 拍板「测试用的界面其实可以不用了」：页面 / 控件上那些**程序自己从来不调、只有用例在调**的
公开方法，从 `activity/` 里删掉；用例要看的东西挪到这里，名字照旧方法起（`select_order(page, no)` 就是原先的
`page.select_order(no)`），读的私有属性 / 控件树与旧方法逐字相同——用例钉的行为一条不变，只是查法不再随程序发。

只在一两处用到的，用例里直接读私有属性（带 `# noqa: SLF001`），不进这里。
这份要在 Win7 那套（Python 3.8 + PySide2，经 `packaging/win7` 的垫片）上照样能跑：不写 3.9+ 的语法。
"""

from __future__ import annotations


def _process_events(times: int = 3) -> None:
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is not None:
        for _ in range(times):
            app.processEvents()


# ---------------------------------------------------------------- 客户页（activity/customers_activity.py）

def is_locked(page) -> bool:
    """本机身份失效、编辑区锁着没有（原 `CustomersActivity.is_locked`）。"""
    return bool(page._locked_why)                                       # noqa: SLF001


def history_view(page):
    """详情里的「历史记录」那一块（原 `CustomersActivity.history_view`）。"""
    return page._history                                                # noqa: SLF001


# ---------------------------------------------------------------- 知识库（activity/dict_activity.py）

def refresh_skills(page) -> None:
    """「AI 规矩」页签刷新（原 `DictActivity.refresh_skills`）。"""
    page._rules.refresh()                                               # noqa: SLF001


def refresh_pages(page) -> None:
    """「公司知识」页签刷新（原 `DictActivity.refresh_pages`）。"""
    page._pages.refresh()                                               # noqa: SLF001


def inbox_option_shown(panel) -> bool:
    """「适用」里现在有没有「收件核对」这一项（原 `PagesPanel.inbox_option_shown`）。"""
    from bll.knowledge.model import INBOX_FEATURE

    return panel.feature.findData(INBOX_FEATURE) >= 0


# ---------------------------------------------------------------- 格式页（activity/format_activity.py）

def wait_workers(page, timeout_ms: int = 30000) -> None:
    """等后台转换跑完并把结果送进界面（原 `FormatActivity.wait_workers`；「按料单识别」那条线程 2026-10-26 删了）。"""
    for w in (page._export_worker,):                                    # noqa: SLF001
        if w is not None:
            w.wait(timeout_ms)
    _process_events()


def wait_compare(dlg, ms: int = 10000) -> bool:
    """等「对照」窗两边都读完、摆上（`ui/widgets/compare_dialog.py`，读文件在线程里；只给不 exec 的用例用）。"""
    import time

    from PySide6.QtWidgets import QApplication

    t0 = time.monotonic()
    panes = (dlg.left, dlg.right) if hasattr(dlg, "left") else (dlg,)
    while any(p.kind == "loading" for p in panes) and (time.monotonic() - t0) * 1000 < ms:
        QApplication.processEvents()
        time.sleep(0.01)
    _process_events()
    return not any(p.kind == "loading" for p in panes)


def carried_count(win) -> int:
    """格式页「转换规则」小窗上「下一次会带几条」那个数（原 `FormatRulesWindow.carried_count`）。
    程序规则（随程序发的那几条，2026-10-12）不摆、不数。"""
    from bll.knowledge.assemble import rules_for
    from bll.knowledge.model import is_hard_rule

    if win.scope is None:
        return 0
    return sum(1 for line in rules_for(win.scope) if line.carried and not is_hard_rule(line.page))


# ---------------------------------------------------------------- 首页（activity/home_activity.py）

def folder_grid(home):
    """首页订单文件夹那一格的卡片视图（原 `HomeActivity.folder_grid`）。"""
    return home._grid                                                   # noqa: SLF001


def rows_table(home):
    """首页订单文件夹那一格的表格视图（原 `HomeActivity.rows_table`）。"""
    return home._rows                                                   # noqa: SLF001


# ---------------------------------------------------------------- 资源页（activity/orders_activity.py）

def folder_loading(page) -> bool:
    """这一单的文件夹还在后台读（原 `OrdersActivity.folder_loading`）。"""
    return page._folder_loading is not None                             # noqa: SLF001


def file_view_mode(page) -> str:
    """文件夹里的文件现在是哪一种（`cards` / `rows`；原 `OrdersActivity.file_view_mode`）。"""
    return page._file_view                                              # noqa: SLF001


def select_customer(page, name: str) -> bool:
    """把客户填进检索栏并刷新，返回是否精确命中（原 `OrdersActivity.select_customer`）。

    在某一单的文件夹里时先退回列表：换客户是列表层的事，停在一单的文件夹里却按别的客户筛，
    屏幕上看的与检索栏说的就不是一回事了。
    """
    if page._folder_key is not None:                                    # noqa: SLF001
        page._set_list_view()                                           # noqa: SLF001
    page._f_customer.setText((name or "").strip())                      # noqa: SLF001
    page.refresh()
    return (not name.strip()) or (page.current_customer() != "")


def select_order(page, order_no: str) -> bool:
    """把订单号填进检索栏并刷新，返回是否精确命中（空串 = 清掉，返回 True；原 `OrdersActivity.select_order`）。

    在某一单的文件夹里时先退回列表（点名了另一单还停在这一单的文件夹里，就是「看着 A、改的是 B」）；
    退回列表之后当前单只剩检索栏这一个来源（2026-09-28），清掉文本就是真的取消了。
    锁上了就把那张卡片 / 那一行画成选中，看得见锁的是谁。
    """
    no = (order_no or "").strip()
    if page._folder_key is not None:                                    # noqa: SLF001
        page._set_list_view()                                           # noqa: SLF001
    page._f_order_no.setText(no)                                        # noqa: SLF001
    page.refresh()
    if no and page.current_order_id() is not None:
        page._sync_order_selection()                                    # noqa: SLF001
    return (not no) or (page.current_order_id() is not None)


def date_popup(field):
    """日期框开过的那一扇月历小窗（`ui/widgets/date_field.DateField`）；没开过是 None。"""
    return field._popup  # noqa: SLF001


# ---------------------------------------------------------------- 挑人小窗（ui/widgets/people_picker_dialog.py，2026-11-01 权限管理）

def picker_set_all(dlg, on: bool) -> None:
    """「全部文件夹」/「只看和这些人相关的」二选一（只在「能看到的文件夹」那种小窗里有）。"""
    if dlg._all is not None:                                            # noqa: SLF001
        (dlg._all if on else dlg._some).setChecked(True)                # noqa: SLF001


def picker_check(dlg, key: str, on: bool) -> None:
    """勾 / 不勾名单里的一个人（自己那一行勾不动，同界面）。"""
    from PySide6.QtCore import Qt

    lst = dlg._list                                                     # noqa: SLF001
    for i in range(lst.count()):
        item = lst.item(i)
        if item.data(Qt.ItemDataRole.UserRole) == key and key not in dlg._fixed:   # noqa: SLF001
            item.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)



# ── 2026-11-15 瘦身：核对页、取件那几样只剩用例在看的状态 ──────────────────────────────

def ai_worker(page):
    """核对页此刻跑着的如果是 AI 那种线程就是它，否则 None（两种线程只有 `_box_worker` 一个槽位）。"""
    from activity.check_activity import _AiCheckWorker

    w = page._box_worker
    return w if isinstance(w, _AiCheckWorker) else None


def busy_keys() -> frozenset:
    """`activity/file_fetch` 正在取的那几份（file_id，或调用方给的 key）。"""
    from activity import file_fetch

    return frozenset(file_fetch._IN_FLIGHT)


def audit_current_step(page) -> str:
    """AI审单「审几个文件」那一排眼下选着哪一步。"""
    return page._steps.current()                                    # noqa: SLF001


def audit_step_state(page, key: str) -> tuple[str, str]:
    """AI审单那一步的 (状态, 那一句)。"""
    return page._steps.state(key), page._steps.said(key)            # noqa: SLF001
