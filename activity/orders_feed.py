"""资源页交给首页的那一窄条：订单文件夹的模型、选中与几句状态（2026-09-24 明言大脑电脑版改版）。

用户要首页「你还可以」下面摆**原接单页的数据库**，以卡片的样子列项目文件夹，能切成一行一条。
首页与资源页因此摆的是**同一份**东西：同一个筛选、同一个排序、同一个选中。

为什么不是首页自己查一遍库：
- **当前单只能有一个主人**（资源页 `OrdersActivity`）。首页若自己列一份、自己记选中，
  在首页点了 A、到资源页看到的却是 B，「导出合同」「换合同号」打在哪一单上就成了猜谜；
- 资源页刷新时有一条**写库**的动作（没合同号的单自动补 LS 临时号，2026-09-11），
  两处各列一遍就是两处各写一遍，谁补的号都说不清。

所以首页只拿这一窄条（同 `context_provider` 那样的注入口，页面之间不互相持有引用）：
`model` / `selection` 直接挂到首页的网格上（`setModel` + `setSelectionModel`），
单击卡片交给 `pick_now`，刷新交给 `refresh`，右键菜单由 `install_menu` 装**同一份**订单菜单。
本模块只转交，不存状态、不查库——判据全在资源页，免得两处各写一份。
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class FolderFeed(QObject):
    """资源页订单文件夹的只读窗口（外加「选中哪一单」「换排序」「清筛选」三个动作）。

    - `changed`：卡片、选中、筛选、当前单、库连不连得上，任何一样变了都发；
    - `model` / `selection`：资源页那一份 `CardListModel` 与它的 `QItemSelectionModel`；
    - `refresh(force=False)`：只列文件夹那一层（`OrdersActivity.refresh_folders`），不取文件与沟通记录；
      缺省该重列才重列（过期 / 库里的东西变了），`force=True` 一定列；
    - `pick_now(key)`：把这一单设为当前单（与在资源页上单击那张卡片同一条路）；
    - `state()`：`{"count", "filter_note", "db_why", "current_label"}`——
      `count` 列出来几个文件夹；`filter_note` 「按 … 筛选」那一句（没筛就是空串）；
      `db_why` 列不出时的原因（空串 = 上一次连上了，**列不出不等于没有**）；
      `current_label` 当前单的叫法（合同号；没号写「还没有合同号的那一单」；没有当前单是空串）；
    - `take_notice()`：取走资源页攒着的那句提示（如「自动补上了临时号」），取一次就清；
    - `sort_choices()` / `current_sort()` / `set_sort(key)`：排序（与资源页那颗排序键同一份）；
    - `clear_filters()`：清掉资源页检索栏的条件（首页那句「按…筛选」旁边的「清除」）；
    - `install_menu(view, *, on_result)`：给首页的网格装**同一份**订单右键菜单；
      菜单里「打开」「看这一单的文件」会跳到资源页并进那个文件夹（首页上没有文件夹可进）；
    - `current_view()` / `set_view(mode)`：「大图标 / 详细信息」，首页与资源页同一个切换；
      `row_columns()` / `install_table_menu(...)` / `current_key()` 给首页那张「详细信息」表用。
    """

    changed = Signal()

    def __init__(self, page) -> None:
        super().__init__(page)
        self._page = page

    @property
    def model(self):
        return self._page._folder_model            # noqa: SLF001 - 资源页交出来的就是这一份

    @property
    def selection(self):
        return self._page._folder_selection        # noqa: SLF001

    def refresh(self, force: bool = False) -> bool:
        """列文件夹那一层。缺省**该重列才重列**（`OrdersActivity.refresh_folders_if_stale`：从没列过、
        库里的东西变了、或列出来已经超过 `home.stale_after_s` 秒；2026-09-25 切页卡顿那一轮——
        进一次首页就整层重列是那一下最贵的活）；`force=True` 一定列（首页那颗「刷新」键）。
        返回这一次列没列。"""
        if force:
            self._page.refresh_folders()
            return True
        return bool(self._page.refresh_folders_if_stale())

    def pick_now(self, key) -> str:
        return self._page.pick_order(key)

    def state(self) -> dict:
        return self._page.feed_state()

    def take_notice(self) -> str:
        return self._page.take_notice()

    def sort_choices(self) -> list:
        return self._page.sort_choices()

    def current_sort(self) -> str:
        return self._page.current_sort()

    def set_sort(self, key: str) -> str:
        return self._page.set_sort(key)

    def clear_filters(self) -> None:
        self._page._clear_filters()                # noqa: SLF001

    def install_menu(self, view, *, on_result=None):
        return self._page.install_folder_menu(view, on_result=on_result, from_elsewhere=True)

    # ---- 「大图标 / 详细信息」（计划 P6：首页和资源页都有这个切换；两页同一个，记在 ui.yaml cards.view） ----

    def current_view(self) -> str:
        return self._page.view_mode()

    def set_view(self, mode: str) -> str:
        """首页上切换：资源页跟着切（同一个设定）；真换了资源页自己会发 changed，首页照着摆。"""
        return self._page.set_view_mode(mode, remember=True)

    def current_key(self):
        """当前单的 id（首页那张「详细信息」表要把它那一行选中；没有当前单是 None）。"""
        return self._page.current_order_id()

    def row_columns(self) -> tuple:
        """「详细信息」那张表的表头——就是资源页那张订单表的表头，一个字不另写。"""
        from activity.orders_activity import _ORDER_COLUMNS   # 延迟导入：资源页自己 import 本模块

        return tuple(_ORDER_COLUMNS)

    def install_table_menu(self, table, *, row_getter, on_result=None):
        """给首页那张「详细信息」表装**同一份**订单右键菜单（与资源页那张表、卡片右键同一份）；
        「打开」「看这一单的文件」同卡片菜单：跳到资源页再进那个文件夹。"""
        from ui.widgets.table_menu import install_row_menu

        page = self._page
        return install_row_menu(
            table, kind="order", label="订单", row_getter=row_getter,
            on_delete=page._delete_order_rows, on_result=on_result,              # noqa: SLF001
            extra=lambda m, rows: page._orders_menu_extra(                       # noqa: SLF001
                m, rows, navigate=True, say=on_result),
            on_open=page._open_order_elsewhere)                                  # noqa: SLF001
