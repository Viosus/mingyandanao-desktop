"""首页「你还可以」那一排的判据与字（2026-11-01 网页版跟上电脑版 2026-10-26 那一笔，从 `activity/home_actions.py`、
`activity/home_activity.py`、`ui/widgets/quick_actions_dialog.py`、`ui/widgets/quick_action_card.py` 挪过来）。

电脑版首页与网页版首页同一份：
- 两张单子怎么合（`arrange`）：`quick_actions` = 摆的那几张（按先后），`quick_actions_hidden` = 人关掉的那几张；
  两张都没提到的卡，缺省显示的（`default_on`）补在后面、缺省不显示的不补；两张单子打架时听「关掉」的；
  目标页没注册的不摆；最多 `MAX_SLOTS` 张（只剩一道护栏，一排放不下就左右滑）；
- 「管理」窗里列的全名册（`listing`）：摆着的按首页上的先后在前，没摆的按名册先后接在后面；
- 「管理」交回来的两张单子收拾成什么样（`tidy`）：只留名册上有的 key、去掉重复、关掉的那一张不含摆着的；
- 卡片右键「不显示「X」」（`hide_one`）：这一张挪进关掉的那一张单子，别的照原样；
- 那几个名字与那一句结果（铁律 12：只有名字与结果）。

卡片的名册本身（名字、图标、去哪一页、点了做什么）照旧在 `activity/home_actions.py`（点了做什么要首页页面对象，
那一半不在 bll）；这里只认「一张卡有 `key` / `page` / `default_on`」。零 Qt、只用标准库。
"""
from __future__ import annotations

#: 最多几张卡（2026-10-26 起一排放不下就左右滑，这只是护栏：名册上全部的卡都摆得下）
MAX_SLOTS = 12

# ---------------------------------------------------------------- 名字

#: 「你还可以」右边那颗图标键的名字（悬停与读屏名就是它）
MANAGE = "管理"
#: 管理窗的标题
MANAGE_TITLE = "管理「你还可以」"
#: 卡片右键菜单里打开管理窗的那一项
MANAGE_MENU = "管理…"
#: 管理窗里挪先后的两颗图标键
MOVE_UP, MOVE_DOWN = "上移", "下移"
#: 管理窗底下那两颗
OK, CANCEL = "确定", "取消"
#: 一排放不下时边上那两枚圆钮的名字（悬停与读屏名同一个）
EDGE_NAMES = {"left": "向左滑", "right": "向右滑"}


def hide_label(title: str) -> str:
    """卡片右键第一项：「不显示「导出合同」」；不知道是哪一张时就是「不显示」。"""
    title = str(title or "").strip()
    return f"不显示「{title}」" if title else "不显示"


def shown_said(n: int) -> str:
    """管理窗点了「确定」/ 右键「不显示」之后那一句结果。"""
    return f"「你还可以」现在摆 {int(n)} 张。" if n else "「你还可以」一张都不摆了。"


# ---------------------------------------------------------------- 判据

def key_list(value, fallback=()) -> list[str]:
    """配置里那张单子（`quick_actions` / `quick_actions_hidden`）：认不成列表退回 `fallback`，元素一律当字串、去空白。"""
    if not isinstance(value, (list, tuple)):
        value = fallback
    return [str(k).strip() for k in value if str(k or "").strip()]


def arrange(pool: dict, order, hidden, available_pages, *, default_order=(), max_slots: int = MAX_SLOTS) -> list:
    """按两张单子排好、要摆出来的卡（最多 `max_slots` 张）。

    - `pool`：{key: 卡}，卡要有 `key` / `page` / `default_on`；
    - `order`：显示的 key 与先后；认不成列表时用 `default_order`；认不得的 key 跳过；
    - `hidden`：人关掉的 key；关掉的一律不摆，哪怕 `order` 里也写着它（两张单子打架时听「关掉」的——人最后一次说的多半是它）；
    - `available_pages`：已注册的页面 key，目标页不在里面的卡不显示。
    两张单子都没提到的卡：缺省显示的补在后面（顺序仍听单子的）。人的单子是他某一次存下的，之后就冻住了——
    照「单子上列了哪几张就只摆哪几张」写，以后加的卡在这些人那里一张都不会出现，而且一句话都不说
    （同 `excel_layouts._declared` 2026-09-17 那条）。缺省不显示的（`default_on=False`）不补。"""
    keys = key_list(order, default_order)
    off = set(key_list(hidden, ()))
    mentioned = set(keys) | off
    keys = keys + [k for k, a in pool.items() if k not in mentioned and getattr(a, "default_on", True)]
    available = set(available_pages)
    out: list = []
    for key in keys:
        action = pool.get(key)
        if action is None or key in off or action.page not in available or action in out:
            continue
        out.append(action)
    return out[:max_slots]


def listing(pool: dict, order, hidden, available_pages, *, default_order=()) -> list[tuple]:
    """「管理」窗里列的全名册：[(卡, 现在摆不摆)]。摆着的按首页上的先后在前，没摆的按名册先后接在后面。
    目标页没注册的卡不列（摆出来勾上也不会出现）。"""
    shown = arrange(pool, order, hidden, available_pages, default_order=default_order)
    available = set(available_pages)
    rest = [a for a in pool.values() if a not in shown and a.page in available]
    return [(a, True) for a in shown] + [(a, False) for a in rest]


def tidy(shown, hidden, known) -> tuple[list[str], list[str]]:
    """「管理」交回来的两张单子收拾一遍：只留名册上有的 key（`known`）、各自去掉重复、关掉的那一张不含摆着的。
    网页版浏览器交上来的照这一份收（写进这个人的偏好之前），电脑版管理窗交回来的也照它。"""
    known = {str(k) for k in known}
    out_shown: list[str] = []
    for k in key_list(shown, ()):
        if k in known and k not in out_shown:
            out_shown.append(k)
    out_hidden: list[str] = []
    for k in key_list(hidden, ()):
        if k in known and k not in out_shown and k not in out_hidden:
            out_hidden.append(k)
    return out_shown, out_hidden


def hide_one(entries, key: str) -> tuple[list[str], list[str]]:
    """卡片右键「不显示「X」」：(摆的 key 按先后, 关掉的 key)。`entries` 是 `listing` 交的 [(卡, 摆不摆)]；
    这一张挪进关掉的那一张单子，别的照原样（两张单子都写全，以后加的卡照它自己的缺省）。"""
    key = str(key or "")
    shown = [a.key for a, on in entries if on and a.key != key]
    hidden = [a.key for a, on in entries if not on and a.key != key]
    if key:
        hidden.append(key)
    return shown, hidden
