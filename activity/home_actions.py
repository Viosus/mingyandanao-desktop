"""首页「你还可以」那一排卡片的注册表（2026-09-24 明言大脑电脑版改版）。

得到1 的「你还可以」是五张卡：语音速记 / 多人会议 / 添加图片 / 添加链接 / 导入音视频。
用户要的不是这些，是本厂最常用的几件事：**导出合同、图纸信息提取、添加客户信息、添加知识库**，
「现在只想到 4 个，留个接口，以后可以添加到五个」。所以：
- 一张卡 = 一个 `QuickAction`（名字、一句小字、图标、它要去的页面、点了做什么）；
- **最多五张**（`MAX_SLOTS`），多了截掉并说一声；顺序与开关由 `ui.yaml` 的 `home.quick_actions` 定
  （代码里有同一份缺省，铁律 4）；
- **要去的那一页还没落地的卡不显示**（客户页落地之前「添加客户信息」不出来，不摆一张点了没反应的卡——
  本仓的老教训：「写好了没人调用 = 这个功能不存在」，反过来「摆出来点不动 = 骗人」）；
- 加第五张：在 `_BUILTINS` 里加一条，再把 key 写进 `ui.example.yaml` 的 `home.quick_actions`。

每个 handler 收首页页面对象、返回一句中文（写在卡片下面那行提示里）。handler 只做「去哪一页、
带什么参数」，业务判据全在目标页里（出合同的闸门在资源页 `_export_doc`，转格式的十道拦截在
整理页 `_convert_blocked`），首页不另写一份。
"""

from __future__ import annotations

from dataclasses import dataclass

#: 最多几张卡
MAX_SLOTS = 5

#: 首页的缺省配置（`ui.yaml` 的 home 段读不出时用；与 config/ui.example.yaml 同值，
#: `tests/test_p4_review_home_offscreen.py` 拿两份比着钉住）
HOME_DEFAULT = {
    "quick_actions": ["export_contract", "drawing_extract", "add_customer", "add_kb"],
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
    subtitle: str
    icon: str
    #: 点了要去的页面。这一页没注册（还没落地）时卡片不显示
    page: str
    tooltip: str = ""

    def run(self, home) -> str:
        return _HANDLERS[self.key](home)


def _export_contract(home) -> str:
    """导出合同：用当前单（资源页里点进去的那个文件夹，或检索栏里填了完整合同号的那一单）；
    没有就弹一个挑单的小窗。

    落点是资源页的 `focus=export`——建号、没明细、缺价去报价、再到合同表单那一串判据全在那边，
    首页不另写一份（同一件事只有一处判据）。

    **按 id 交接，不按合同号**（2026-09-24 对抗式复核 #2 / #7）：原先带的是 `order_no`，
    资源页再拿它去名册里反查——合同号重了（老库没有唯一索引）、带空白、刚在别的机器上换过号，
    反查出来的就是另一单，或者查不到、当场弹一个建号框；**没有合同号的单**更是连交接都交不出去，
    挑中了它却说「没有选订单」。id 是这一单本身，不会认错。
    """
    ctx = home.order_context() or {}
    oid = _as_order_id(ctx.get("order_id"))
    if oid is None:
        oid = home.pick_order_id("导出合同")
        if oid is None:
            return home.last_pick_note() or "没有选订单，合同没有导出。"
    return home.go("orders", {"order_id": oid, "focus": "export", "doc": "contract"})


def _as_order_id(value) -> int | None:
    """订单主键；认不成整数（空、None、乱写的串）一律当没有。"""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _drawing_extract(home) -> str:
    """图纸信息提取：选图纸 → 整理页，目标「转 Excel」，直接开跑。

    全是 DWG / DXF 时整理页走的是「图纸清单」那条（玻璃清单、每张小图、图号对照……）；
    混了 PDF 就走通用转格式。开跑走的是整理页自己的「确认」，十道拦截一道不少。
    """
    paths = home.ask_open_files("选择要提取信息的图纸",
                                "图纸 (*.dwg *.dxf *.pdf);;所有文件 (*.*)")
    if not paths:
        return "没有选择图纸。"
    return home.go("format", {"paths": paths, "target": "xlsx", "option": "", "run": True})


def _add_customer(home) -> str:
    return home.go("customers", {"focus": "new"})


def _add_kb(home) -> str:
    return home.go("kb", {"focus": "new"})


_BUILTINS = (
    # 悬停就是名字本身（2026-09-28）：原先那句「用资源页点中的那一单出合同」在单击不再定当前单之后
    # 成了假话，照新规矩界面上只留名字，不另写一句说明
    QuickAction("export_contract", "导出合同", "按库里的明细出合同", "contract", "orders"),
    QuickAction("drawing_extract", "图纸信息提取", "出玻璃与图号清单", "drawing", "format",
                "选 DWG / DXF / PDF 图纸，整理成一份 Excel 清单"),
    QuickAction("add_customer", "添加客户信息", "联系人与开票信息", "user-plus", "customers",
                "新建一家客户，手机上的明言大脑也看得到"),
    QuickAction("add_kb", "添加知识库", "记给明言AI 查的资料", "book-plus", "kb",
                "记一条话术、做法或罕见情况，明言AI 答话时会查"),
)

_HANDLERS = {
    "export_contract": _export_contract,
    "drawing_extract": _drawing_extract,
    "add_customer": _add_customer,
    "add_kb": _add_kb,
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
    - `extra`：额外的卡（给第五张留的口）；key 与内置重复直接抛（写错了要当场知道）。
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


def register_handler(key: str, handler) -> None:
    """给额外的卡登记点了做什么（与 `registry(extra=...)` 配套）。"""
    _HANDLERS[key] = handler
