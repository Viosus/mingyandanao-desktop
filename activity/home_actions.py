"""首页「你还可以」那一排卡片的注册表（2026-09-24 明言大脑电脑版改版）。

得到1 的「你还可以」是五张卡：语音速记 / 多人会议 / 添加图片 / 添加链接 / 导入音视频。
用户要的不是这些，是本厂最常用的几件事：**导出合同、图纸信息提取、添加客户信息、添加知识库**，
「现在只想到 4 个，留个接口，以后可以添加到五个」。2026-10-08 用户：「把添加知识库的快捷功能变成『新建订单文件夹』
功能」——第四张换成「新建订单文件夹」（去资源页弹新建订单那一扇，建好就进那个文件夹）。所以：
- 一张卡 = 一个 `QuickAction`（名字、图标、它要去的页面、点了做什么）。卡上只有名字——原先名字下面
  那一行灰字（照抄得到的副标题）与悬停说明 2026-09-28 删了（铁律 12：界面上不写提示）；
- **最多五张**（`MAX_SLOTS`），多了截掉并说一声；顺序与开关由 `ui.yaml` 的 `home.quick_actions` 定
  （代码里有同一份缺省，铁律 4）；
- **要去的那一页还没落地的卡不显示**（客户页落地之前「添加客户信息」不出来，不摆一张点了没反应的卡——
  本仓的老教训：「写好了没人调用 = 这个功能不存在」，反过来「摆出来点不动 = 骗人」）；
- 加第五张：在 `_BUILTINS` 里加一条，再把 key 写进 `ui.example.yaml` 的 `home.quick_actions`。

每个 handler 收首页页面对象、返回一句中文结果（写在卡片下面那一行）。handler 只做「去哪一页、
带什么参数」，业务判据全在目标页里（转格式的十道拦截在整理页 `_convert_blocked`），首页不另写一份。
「导出合同」「图纸信息提取」2026-10-07 起都是先挑云文件夹（可以不选）、再直接进整理页并选好格式。
"""

from __future__ import annotations

from dataclasses import dataclass

#: 最多几张卡
MAX_SLOTS = 5

#: 首页的缺省配置（`ui.yaml` 的 home 段读不出时用；与 config/ui.example.yaml 同值，
#: `tests/test_p4_review_home_offscreen.py` 拿两份比着钉住）
HOME_DEFAULT = {
    "quick_actions": ["export_contract", "drawing_extract", "add_customer", "new_order_folder"],
    "column_max_width": 1120,
    "prompt_max_lines": 6,
    # 首页一行最多几张文件夹卡（2026-09-25）：首页的卡要比资源页大一号，3～4 张一行，
    # 不照 `cards.max_columns` 的 6 张摆；由 `CardGridView.set_overrides` 压过那一段
    "folder_max_columns": 4,
    # 回到首页时，上一次列出来的订单文件夹超过这么多秒才重列（2026-09-25 切页卡顿那一轮）。
    # 没到点、库里的东西也没变（导入 / 删单 / 换号会当场标「变了」）就照上一次列的摆；
    # 首页那颗「刷新」键不看这个数、一定列。`OrdersActivity.refresh_folders_if_stale` 读它
    "stale_after_s": 60,
    # 「待办事项」那一条（2026-09-27 第二轮 S5 #5）：人点了收起 / 展开那枚键由程序写，
    # 下次打开还是那样。`HomeActivity._remember_todos_collapsed` 写、`_todos_collapsed` 读
    "todos": {"collapsed": False},
    # 首页「订单文件夹」摆成什么样（2026-09-28 用户「主页的订单文件夹逻辑应该是默认以框的形式排列
    # 而非条的形式」）：首页自己的一格，不再跟资源页共用 `cards.view`——原先在资源页的文件夹里看一次
    # 「详细信息」，首页就跟着变成一行一条、还记进了 ui.yaml。`HomeActivity` 读、首页那对切换键写
    "folder_view": "cards",
}

#: 选择项认得的值；认不得（写坏了、老机器上没有这一格）退回 `HOME_DEFAULT`
HOME_CHOICES = {
    "folder_view": ("cards", "rows"),
}

#: 数字项的护栏（2026-09-24 对抗式复核 #6）：人手改 ui.yaml 写出 `1120px`、`六`、10**12、
#: 负数时，原先 `int()` / `setMaximumWidth` 当场抛，而首页建在 `MainWindow.__init__` 里——
#: **整个程序起不来**。这不是可调参数，是「写坏了也要能打开窗口」的上下限：读不成整数的
#: 退回 HOME_DEFAULT，读成了但越界的夹到范围里。`folder_max_columns` 的范围与网格自己的
#: `GRID_INT_LIMITS["max_columns"]` 同值
HOME_INT_LIMITS = {
    "column_max_width": (600, 4000),
    "prompt_max_lines": (2, 20),
    "folder_max_columns": (1, 12),
    # 0 = 每次进首页都重列（改版前的行为）；一小时封顶——再久就等于「永远不重列」
    "stale_after_s": (0, 3600),
}


@dataclass(frozen=True)
class QuickAction:
    key: str
    title: str
    icon: str
    #: 点了要去的页面。这一页没注册（还没落地）时卡片不显示
    page: str

    def run(self, home) -> str:
        return _HANDLERS[self.key](home)


#: 整理页「玻璃尺寸统计（立面图）」那一条的值（`format_activity._TAKEOFF`，两处同一个字串）
TAKEOFF_OPTION = "glass_takeoff"


def _export_contract(home) -> str:
    """导出合同：先挑云文件夹（= 一单），挑完**直接进整理页**，缺省「转 Excel · 加工承揽合同」。

    2026-10-07 用户：「导出合同按钮会导去云文件夹选择，选完文件夹会直接进到整理界面而不是先进资源界面，
    也可以不选文件夹直接去界面里。关键是进到整理界面后必须是默认转excel里面的加工揽承合同功能，而不是不指定」。
    在此之前这张卡走的是资源页 `focus=export`（按库里这一单的明细与报价出合同表单）——那条路没删，
    挂在资源页订单右键「按库里这一单出订单 / 合同…」与报价页的回程上。

    **按 id 交接，不按号**（2026-09-24 对抗式复核 #2 / #7）：号会带空白、会刚换过，
    没有订单号的单更是交不出去。整理页拿到 id 把它钉成那一页的当前单（`FormatActivity.order_context`）。
    """
    return _to_format_via_folder(home, "导出合同", "contract")


def _drawing_extract(home) -> str:
    """图纸信息提取：先挑云文件夹，挑完直接进整理页，缺省「转 Excel · 玻璃尺寸统计（立面图）」。

    2026-10-07 用户：「图纸信息提取也会导去云文件夹选择，也可以不选文件夹直接去界面里，进到界面以后默认是
    转excel的玻璃尺寸统计（立面图）功能」。原先是从电脑上选图纸、交过去直接开跑图纸清单；现在不替人开跑，
    挑文件的窗由整理页端出来（这一单名下的文件，只在云上的先取回），点「确认转换」才转。
    """
    return _to_format_via_folder(home, "图纸信息提取", TAKEOFF_OPTION)


def _to_format_via_folder(home, what: str, option: str) -> str:
    """两张卡共用的那一段：挑云文件夹（或不选）→ 整理页，目标转 Excel、第二个框是 `option`。

    挑了一单：带上 `order_id` 与 `focus=pick_order_file`，整理页钉住那一单并把它名下的文件端出来挑；
    点了「不选文件夹」：只选好格式，人自己往框里放；取消：哪儿都不去。
    """
    kind, oid = home.pick_folder(what)
    if kind == "cancel":
        return home.last_pick_note() or f"没有选文件夹，{what}没有做。"
    params: dict = {"target": "xlsx", "option": option}
    if kind == "picked" and oid is not None:
        params.update({"order_id": oid, "focus": "pick_order_file"})
    return home.go("format", params)


def _add_customer(home) -> str:
    return home.go("customers", {"focus": "new"})


def _new_order_folder(home) -> str:
    """新建订单文件夹（2026-10-08，替掉「添加知识库」）：去资源页弹「新建订单」那一扇，建好就进那个文件夹。
    新建的判据（订单号的形态、客户预填、撞号）全在资源页与 `order_ops.create_order`，首页不另写一份。老机器 ui.yaml 里还写着 `add_kb` 的，
    那个 key 认不得、跳过，这一张补在后面（`registry`），正好落在原来那一格上。"""
    return home.go("orders", {"focus": "new_folder"})


_BUILTINS = (
    # 卡上只有名字（2026-09-28 铁律 12）：副标题与悬停说明都不再有
    QuickAction("export_contract", "导出合同", "contract", "orders"),
    QuickAction("drawing_extract", "图纸信息提取", "drawing", "format"),
    QuickAction("add_customer", "添加客户信息", "user-plus", "customers"),
    QuickAction("new_order_folder", "新建订单文件夹", "folder-plus", "orders"),
)

_HANDLERS = {
    "export_contract": _export_contract,
    "drawing_extract": _drawing_extract,
    "add_customer": _add_customer,
    "new_order_folder": _new_order_folder,
}


def home_setting(key: str):
    """现读 `ui.yaml` 的 home 段，读不出用缺省。"""
    try:
        from bll.config import load_ui_config

        home = (load_ui_config() or {}).get("home") or {}
        value = home.get(key, HOME_DEFAULT[key])
    except Exception:  # noqa: BLE001 - 配置坏了按缺省摆，不拦首页
        value = HOME_DEFAULT[key]
    return value if value is not None else HOME_DEFAULT[key]


def home_int(key: str) -> int:
    """数字项（`column_max_width` / `prompt_max_lines` / `folder_max_columns` / `stale_after_s`）：
    读不成整数退回缺省，越界夹到 `HOME_INT_LIMITS`。

    `True` / `False` 也算读不成——YAML 里写个 `yes`，`int(True)` 是 1，夹完就是一列 600 宽的
    首页，人看不出是配置写坏了。
    """
    value = home_setting(key)
    try:
        if isinstance(value, bool):
            raise TypeError(key)
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        number = int(HOME_DEFAULT[key])
    lo, hi = HOME_INT_LIMITS[key]
    return max(lo, min(number, hi))


def home_choice(key: str) -> str:
    """选择项（`folder_view`）：认得的值原样给，认不得退回缺省（同 `card_grid.grid_config`）。"""
    value = str(home_setting(key) or "").strip()
    return value if value in HOME_CHOICES[key] else str(HOME_DEFAULT[key])


def registry(available_pages, *, order=None, extra=()) -> list[QuickAction]:
    """按配置顺序排好的卡片（最多 `MAX_SLOTS` 张）。

    - `order`：key 的顺序，缺省读配置；认不得的 key 跳过；
    - `available_pages`：已注册的页面 key，目标页不在里面的卡不显示；
    - `extra`：额外的卡，key 与内置重复直接抛（写错了要当场知道）。只有用例在用它造第五、六张卡
      验截断与「冻住的配置也摆得出新卡」；真要加第五张照文件头，在 `_BUILTINS` 与 `_HANDLERS` 里
      各加一条（给 extra 卡登记点击的 `register_handler` 一次都没人调过，2026-10-04 删了）。
    """
    pool = {a.key: a for a in _BUILTINS}
    for a in extra:
        if a.key in pool:
            raise ValueError(f"「你还可以」里已经有一张叫 {a.key} 的卡")
        pool[a.key] = a
    keys = order if order is not None else home_setting("quick_actions")
    if not isinstance(keys, (list, tuple)):
        keys = HOME_DEFAULT["quick_actions"]
    # 配置里没提到的卡补在后面（顺序仍听配置的）。用户的 ui.yaml 是他第一次存设置时由模板
    # 整份抄出来的，之后就冻住了——照「配置列了哪几张就只摆哪几张」写，以后加的第五张卡在
    # 这些机器上一张都不会出现，而且一句话都不说（同 `excel_layouts._declared` 2026-09-17 那条）。
    # 代价是没法靠删配置藏掉某一张，少一张能点的比新功能静默消失轻得多。
    mentioned = {str(k) for k in keys}
    keys = list(keys) + [k for k in pool if k not in mentioned]
    available = set(available_pages)
    out = []
    for key in keys:
        action = pool.get(str(key))
        if action is None or action.page not in available or action in out:
            continue
        out.append(action)
    return out[:MAX_SLOTS]
