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

**2026-10-26 用户：「首页『你还可以』板块做成可以用滚轮左右滑动，且可以自行管理板块显示的功能」**：
- 一排放不下就左右滑（`ui/widgets/quick_action_card.QuickActionRow`），所以「最多五张」那道上限放开（`MAX_SLOTS`
  只剩一道护栏）；
- 显示哪几张、什么先后由人自己定：标题旁那颗「管理」（`ui/widgets/quick_actions_dialog.py`）与卡片右键「不显示」，
  记在 `ui.yaml` 的 `home.quick_actions`（显示的那几张，按先后）与 `home.quick_actions_hidden`（人关掉的那几张）；
- 名册多了几张**缺省不显示**的卡（`QuickAction.default_on=False`：导出订单、核对文件、转格式、新建报价、记待办、
  添加公司知识）——都只是「去哪一页」，一件业务都不另写；不然「管理」里只能关、没得加。原先的四张照旧缺省显示；
- 配置里两张单子都没提到的卡：`default_on` 的补在后面（冻住的老配置也看得到新卡，同上面那条），缺省不显示的不补。
  人在「管理」里存过一次，两张单子就写全了，以后加的卡照它自己的缺省。

**两张单子怎么合、管理窗交回来的怎么收、右键「不显示」怎么挪、那几个名字**（2026-11-01 网页版跟上）挪进了
`bll/widgets/quick_actions.py`，电脑版与网页版首页同一份；这里只剩卡片的名册（名字、图标、去哪一页、点了做什么）与读 ui.yaml。
网页版照这个人存在服务器上的两张单子摆（`web/server/routers/home.py`），没存过就照本厂 ui.yaml。
"""

from __future__ import annotations

from dataclasses import dataclass

from bll.widgets import quick_actions as _qa

#: 最多几张卡（判据在 `bll/widgets/quick_actions.py`，这里转引）
MAX_SLOTS = _qa.MAX_SLOTS

#: 首页的缺省配置（`ui.yaml` 的 home 段读不出时用；与 config/ui.example.yaml 同值，
#: `tests/test_p4_review_home_offscreen.py` 拿两份比着钉住）
HOME_DEFAULT = {
    "quick_actions": ["export_contract", "drawing_extract", "add_customer", "new_order_folder"],
    # 人在「管理」里关掉的卡（2026-10-26）；缺省一张都没关
    "quick_actions_hidden": [],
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
    # 下次打开还是那样。`HomeActivity._remember_todos_collapsed` 写、`_todos_collapsed` 读。
    # 2026-12-12（用户第 7 条「待办显示的地方太小，有时滚不动」）起清单在自己里面滚：一屏露出几条那么高
    # （`visible_rows`）、最多摆几条（`max_rows`，再多收成「还有 N 条」去「待办」页）。`home_todos_int` 读
    "todos": {"collapsed": False, "visible_rows": 8, "max_rows": 100},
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

#: 待办那一条两格数字的上下限（2026-12-12）：一屏至少露出三条（铁律 13），最多摆的不少于一屏那么多
HOME_TODOS_LIMITS = {
    "visible_rows": (3, 30),
    "max_rows": (8, 500),
}


@dataclass(frozen=True)
class QuickAction:
    key: str
    title: str
    icon: str
    #: 点了要去的页面。这一页没注册（还没落地）时卡片不显示
    page: str
    #: 配置里两张单子都没提到时摆不摆（2026-10-26：新加的那几张缺省不摆，人在「管理」里勾上才有）
    default_on: bool = True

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


def _export_order(home) -> str:
    """导出订单（2026-10-26，缺省不显示）：同「导出合同」那条路，缺省「转 Excel · 订单」。"""
    return _to_format_via_folder(home, "导出订单", "order")


def _check_files(home) -> str:
    return home.go("check")


def _convert_file(home) -> str:
    return home.go("format")


def _new_quote(home) -> str:
    return home.go("pricing", {"focus": "quote"})


def _add_todo(home) -> str:
    return home.go("todos")


def _add_knowledge(home) -> str:
    return home.go("dict", {"focus": "pages"})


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
    # 2026-10-26 名册多出来的几张：缺省不显示，人在「管理」里勾上才摆（见文件头）
    QuickAction("export_order", "导出订单", "contract", "format", default_on=False),
    QuickAction("check_files", "核对文件", "check", "check", default_on=False),
    QuickAction("convert_file", "转格式", "convert", "format", default_on=False),
    QuickAction("new_quote", "新建报价", "tag", "pricing", default_on=False),
    QuickAction("add_todo", "记待办", "todo", "todos", default_on=False),
    QuickAction("add_knowledge", "添加公司知识", "book-plus", "dict", default_on=False),
)

_HANDLERS = {
    "export_contract": _export_contract,
    "drawing_extract": _drawing_extract,
    "add_customer": _add_customer,
    "new_order_folder": _new_order_folder,
    "export_order": _export_order,
    "check_files": _check_files,
    "convert_file": _convert_file,
    "new_quote": _new_quote,
    "add_todo": _add_todo,
    "add_knowledge": _add_knowledge,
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


def home_todos_int(key: str) -> int:
    """待办那一条的数字项（`visible_rows` / `max_rows`）：逐项读 ui.yaml `home.todos`，读不成整数退回缺省、
    越界夹到 `HOME_TODOS_LIMITS`。老机器那份 ui.yaml 的 `home.todos` 里只有 `collapsed`，缺的那一格照缺省。"""
    default = HOME_DEFAULT["todos"][key]
    todos = home_setting("todos")
    value = todos.get(key, default) if isinstance(todos, dict) else default
    try:
        if isinstance(value, bool):
            raise TypeError(key)
        number = int(value)
    except (TypeError, ValueError, OverflowError):
        number = int(default)
    lo, hi = HOME_TODOS_LIMITS[key]
    return max(lo, min(number, hi))


def home_choice(key: str) -> str:
    """选择项（`folder_view`）：认得的值原样给，认不得退回缺省（同 `card_grid.grid_config`）。"""
    value = str(home_setting(key) or "").strip()
    return value if value in HOME_CHOICES[key] else str(HOME_DEFAULT[key])


def _pool(extra=()) -> dict:
    pool = {a.key: a for a in _BUILTINS}
    for a in extra:
        if a.key in pool:
            raise ValueError(f"「你还可以」里已经有一张叫 {a.key} 的卡")
        pool[a.key] = a
    return pool


def known_keys() -> list[str]:
    """名册上全部的卡（不看目标页落没落地）：管理窗交回来的两张单子只认这几个 key（`quick_actions.tidy`）。"""
    return [a.key for a in _BUILTINS]


def _lists(order, hidden) -> tuple:
    """两张单子：给了就用给的，没给读配置 `home.quick_actions` / `home.quick_actions_hidden`。"""
    return (order if order is not None else home_setting("quick_actions"),
            hidden if hidden is not None else home_setting("quick_actions_hidden"))


def registry(available_pages, *, order=None, hidden=None, extra=()) -> list[QuickAction]:
    """按配置顺序排好、要摆出来的卡片（最多 `MAX_SLOTS` 张）。怎么合在 `bll/widgets/quick_actions.arrange`
    （网页版首页同一份）：

    - `order`：显示的 key 与先后，缺省读配置 `home.quick_actions`；认不得的 key 跳过；
    - `hidden`：人关掉的 key，缺省读配置 `home.quick_actions_hidden`（2026-10-26）；关掉的一律不摆，
      哪怕 `order` 里也写着它（两张单子打架时听「关掉」的——人最后一次说的多半是它）；
    - `available_pages`：已注册的页面 key，目标页不在里面的卡不显示；
    - `extra`：额外的卡，key 与内置重复直接抛（写错了要当场知道）。只有用例在用它造卡
      验截断与「冻住的配置也摆得出新卡」；真要加一张照文件头，在 `_BUILTINS` 与 `_HANDLERS` 里各加一条。
    要藏掉一张：在「管理」里关掉（记进 `quick_actions_hidden`），别靠从 `quick_actions` 里删它。
    """
    order, hidden = _lists(order, hidden)
    return _qa.arrange(_pool(extra), order, hidden, available_pages, default_order=HOME_DEFAULT["quick_actions"])


def catalog(available_pages, *, order=None, hidden=None, extra=()) -> list[tuple[QuickAction, bool]]:
    """「管理」窗里列的全名册：[(卡, 现在摆不摆)]。摆着的按首页上的先后在前，没摆的按名册先后接在后面。
    目标页没注册的卡不列（摆出来勾上也不会出现）。判据在 `bll/widgets/quick_actions.listing`。"""
    order, hidden = _lists(order, hidden)
    return _qa.listing(_pool(extra), order, hidden, available_pages, default_order=HOME_DEFAULT["quick_actions"])


def remember_quick_actions(shown, hidden) -> None:
    """把「管理」里定下的写进 `ui.yaml` 的 home 段：`quick_actions` = 摆的那几张（按先后），
    `quick_actions_hidden` = 关掉的那几张。两张单子都写全（以后加的卡照它自己的缺省）。写不进去只记日志、不拦。"""
    try:
        from bll.config import update_ui_config

        update_ui_config(home={"quick_actions": [str(k) for k in shown],
                               "quick_actions_hidden": [str(k) for k in hidden]})
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).exception("首页记不住「你还可以」摆哪几张")
