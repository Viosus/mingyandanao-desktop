"""资源页交给首页的那一窄条：订单文件夹的模型与几句状态（2026-09-24 明言大脑电脑版改版）。

用户要首页「你还可以」下面摆**原接单页的数据库**，以卡片的样子列项目文件夹，能切成一行一条。
首页与资源页因此摆的是**同一份**东西：同一个筛选、同一个排序。

为什么不是首页自己查一遍库：
- **当前单只能有一个主人**（资源页 `OrdersActivity`）：2026-09-28 起当前单 = 资源页里点进去的那个
  文件夹（或检索栏里填了完整订单号的那一单），首页没有文件夹可进，也就没有自己的当前单；
- 筛选、排序、名册都在资源页那一处（原先资源页刷新时还有一条**写库**的动作——给没合同号的单补 LS 临时号，
  2026-09-11；2026-10-23 只用订单号之后删了），两处各列一遍就是两处各写一份判据。

所以首页只拿这一窄条（同 `context_provider` 那样的注入口，页面之间不互相持有引用）：
`model` 直接挂到首页的网格上（`setModel`），刷新交给 `refresh`，右键菜单由 `install_menu` 装
**同一份**订单菜单。本模块只转交，不存状态、不查库——判据全在资源页，免得两处各写一份。

2026-09-28 拿掉的几样（用户「单击一个文件夹后台不应该有任何的计算和操作……正如你单击 windows
资源管理器里的任意一个文件夹一样」）：
- `pick_now`：首页单击一张卡片原先要请资源页换当前单（连一次库、查七条、首页那句「当前单」跟着变）；
  现在单击只改选中的样子，首页双击才去资源页进那个文件夹；
- `selection`：选中不再是「当前单」，两页各管各的选中（共用一个选中，首页点一下资源页的高亮就跟着跳）；
- `current_view` / `set_view`：首页的「大图标 / 详细信息」是首页自己的一格（`home.folder_view`），
  资源页那边切成什么样不再波及首页；
- `current_key`：首页那张「详细信息」表不再跟着当前单挪选中。
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal


class FolderFeed(QObject):
    """资源页订单文件夹的只读窗口（外加「换排序」「清筛选」两个动作）。

    - `changed`：卡片、筛选、当前单、库连不连得上，任何一样变了都发（单击卡片不算——单击什么都不变）；
    - `model`：资源页那一份 `CardListModel` 少了项目卡片的那一份（2026-12-13）；
    - `refresh(force=False)`：只列文件夹那一层（`OrdersActivity.refresh_folders`），不取文件与沟通记录；
      缺省该重列才重列（过期 / 库里的东西变了），`force=True` 一定列；2026-10-04 第四波（W13）起
      **在后台线程上列**，当场就回来，列完发 `changed`；
    - `state()`：`{"count", "filter_note", "db_why", "current_label", "listing", "listed"}`——
      `count` 列出来几个文件夹；`filter_note` 「按 … 筛选」那一句（没筛就是空串）；
      `db_why` 列不出时的原因（空串 = 上一次连上了，**列不出不等于没有**）；
      `current_label` 当前单的叫法（订单号；没号写「客户 · 项目（订单号未提供）」；没有当前单是空串）；
      `listing` 列文件夹那一趟还在后台、`listed` 订单文件夹真列出来过没有（W13）——没列过时 `count` 的 0
      不是数过的 0，首页据此转圈、不说「没有」；
    - `take_notice()`：取走资源页攒着的那句提示（如检索栏日期写错、开着的文件夹被筛掉了），取一次就清；
    - `sort_choices()` / `current_sort()` / `set_sort(key)`：排序（与资源页那颗排序键同一份）；
    - `clear_filters()`：清掉资源页检索栏的条件（首页那句「按…筛选」旁边的「清除」）；
    - `install_menu(view, *, on_result)`：给首页的网格装**同一份**订单右键菜单；
      菜单里「打开」「看这一单的文件」会跳到资源页并进那个文件夹（首页上没有文件夹可进）；
    - `row_columns()` / `install_table_menu(...)` 给首页那张「详细信息」表用。
    """

    changed = Signal()

    def __init__(self, page) -> None:
        super().__init__(page)
        self._page = page

    @property
    def model(self):
        # 资源页那一份少了项目卡片（2026-12-13：项目卡片与它悬停展开的时间线只在资源页，首页双击只认文件夹），
        # 两份由资源页同时换（`_set_folder_cards`）
        return self._page._home_folder_model       # noqa: SLF001 - 资源页交出来的就是这一份

    def refresh(self, force: bool = False) -> bool:
        """列文件夹那一层。缺省**该重列才重列**（`OrdersActivity.refresh_folders_if_stale`：从没列过、
        库里的东西变了、或列出来已经超过 `home.stale_after_s` 秒；2026-09-25 切页卡顿那一轮——
        进一次首页就整层重列是那一下最贵的活）；`force=True` 一定列（首页那颗「刷新」键）。
        返回这一次列没列。"""
        if force:
            self._page.refresh_folders()
            return True
        return bool(self._page.refresh_folders_if_stale())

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
