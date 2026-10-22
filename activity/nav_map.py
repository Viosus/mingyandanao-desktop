"""侧栏上的九项与全部页面 key 的对应（2026-09-24 明言大脑电脑版改版，照抄得到大脑的左侧边栏）。

用户定的侧栏：首页、资源（原接单）、明言AI、整理（原格式）、核对、知识库、客户、会话记录，
最下面是设置与头像。**旧的 12 个页面 key 一个都不删**（它们是 AI 侧的对外契约，
`activity/ui_actions.py` 锁着；2026-10-08 起 kb 页没了，key 落到 dict 页），不在侧栏上的六页收进相关位置：
- 交付 → 资源（交付在资源的「更多」里）；报价 2026-10-21 起是侧栏上自己的一项（独立报价功能，
  用户「报价应该是一个单独的功能」），不再收在资源下面；
- 词典与话术库 → 知识库（顶上一排页签）；
- 关于 → 设置（设置里的一组）；
- Excel 编辑、表单 → 按需打开的「过路页」，**高亮留在打开它的那一项上**
  （从核对页双击一条发现打开 Excel，侧栏仍亮着「核对」，人知道自己从哪儿来）。
收进来的那几页在归属项的**右键菜单**里也各有一条「打开『报价』」这样的入口（照 `FOLDED_OWNER`
摆）：那几处页内入口落地之前，这是它们唯一点得到的路，落地之后留着也不碍事。

这里只放数据与一个纯函数，不碰 Qt——侧栏、壳层、测试都从这里取同一份判据。
"""

from __future__ import annotations

#: 侧栏上的项，自上而下：(分组小标题, ((页面 key, 显示名, 图标名), …))。
#: 第一组不带小标题（得到1 里「首页 / 小步AI / 写作专家团」那一组也没有）。
NAV_SECTIONS = (
    ("", (("home", "首页", "home"),
          ("todos", "待办", "todo"),
          ("orders", "资源", "folder"),
          ("pricing", "报价", "tag"),
          ("chat", "明言AI", "eye"))),
    ("文件与知识", (("format", "整理", "convert"),
                ("check", "核对", "check"),
                ("kb", "知识库", "book"))),
    ("客户与拜访", (("customers", "客户", "users"),
                ("meetings", "会话记录", "chat"))),
)

#: 侧栏最下面、头像上方那一项
NAV_BOTTOM = (("settings", "设置", "gear"),)

#: 侧栏最下面、「设置」上方的外部入口（2026-10-15）：点了打开另一个程序，**不是一页**——
#: 不进 `SIDEBAR_KEYS`、不亮、没有右键菜单、不进新手引导。「ERP」只在本厂资料写了 ERP 地址时才摆
#: （`bll/erp_web.configured_url`），壳层 `Sidebar.set_link_visible` 开关它。
NAV_LINKS = (("erp", "ERP", "link"),)

#: 侧栏上全部的 key（顺序即自上而下）
SIDEBAR_KEYS = tuple(k for _t, items in NAV_SECTIONS for k, _l, _i in items) + \
    tuple(k for k, _l, _i in NAV_BOTTOM)

#: 收进别处的页面 → 它归哪一项亮着
FOLDED_OWNER = {"deliver": "orders", "dict": "kb", "about": "settings"}

#: 过路页：谁打开的就留在谁那一项上
TRANSIENT = frozenset({"excel", "form"})

#: 过路页没有来处时（比如启动就被 AI 打开）落在哪一项
TRANSIENT_FALLBACK = "orders"

#: 不能当过路页来处的项（2026-09-24 复核）：「明言AI」亮着说的是右边那一格 AI 在占满，
#: 而过路页是开在**工作区**里的——从明言AI 页出来、AI 又打开了 Excel，侧栏还亮着明言AI，
#: 工作区摆的却是 Excel，人看不出自己在哪儿。过路页留在**上一个工作区页面**那一项上
#: （侧栏自己记着，`Sidebar.set_current`），实在没有就落在 `TRANSIENT_FALLBACK`。
NOT_A_TRANSIENT_OWNER = frozenset({"chat"})


def owner_of(key: str, current_owner: str = "") -> str:
    """页面 `key` 打开时，侧栏该亮哪一项。认不得的 key 返回空串（一项都不亮）。

    `current_owner` 是**打开它之前工作区那一页亮的那一项**：过路页（Excel、表单）不改高亮，
    留在它上面；「明言AI」不算（见 `NOT_A_TRANSIENT_OWNER`）。
    """
    if key in SIDEBAR_KEYS:
        return key
    if key in FOLDED_OWNER:
        return FOLDED_OWNER[key]
    if key in TRANSIENT:
        ok = current_owner in SIDEBAR_KEYS and current_owner not in NOT_A_TRANSIENT_OWNER
        return current_owner if ok else TRANSIENT_FALLBACK
    return ""


def label_of(key: str) -> str:
    """侧栏上那一项的显示名；不在侧栏上的 key 返回空串。"""
    for _title, items in NAV_SECTIONS:
        for k, label, _icon in items:
            if k == key:
                return label
    for k, label, _icon in NAV_BOTTOM:
        if k == key:
            return label
    return ""
