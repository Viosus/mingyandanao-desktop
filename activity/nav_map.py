"""侧栏上的九项与全部页面 key 的对应（2026-09-24 明言大脑电脑版改版，照抄得到大脑的左侧边栏）。

用户定的侧栏：首页、资源（原接单）、明言AI、整理（原格式）、核对、知识库、客户、会话记录，
最下面是设置与头像。**旧的 12 个页面 key 一个都不删**（它们是 AI 侧的对外契约，
`activity/ui_actions.py` 锁着；2026-10-08 起 kb 页没了，key 落到 dict 页），不在侧栏上的六页收进相关位置：
- 交付 → 资源（交付在资源的「更多」里）；报价 2026-10-21 起是侧栏上自己的一项（独立报价功能，
  用户「报价应该是一个单独的功能」），不再收在资源下面；2026-10-26 挪进「文件与知识」那一组（核对后面）；
- 词典与话术库 → 知识库（顶上一排页签）；
- 关于 → 设置（设置里的一组）；
- Excel 编辑、表单 → 按需打开的「过路页」，**高亮留在打开它的那一项上**
  （从核对页双击一条发现打开 Excel，侧栏仍亮着「核对」，人知道自己从哪儿来）。
收进来的那几页在归属项的**右键菜单**里也各有一条「打开『报价』」这样的入口（照 `FOLDED_OWNER`
摆）：那几处页内入口落地之前，这是它们唯一点得到的路，落地之后留着也不碍事。

这里只放数据与一个纯函数，不碰 Qt——侧栏、壳层、测试都从这里取同一份判据。
"""

from __future__ import annotations

from bll.version import AI_NAME

#: 侧栏上的项，自上而下：(分组小标题, ((页面 key, 显示名, 图标名), …))。
#: 第一组不带小标题（得到1 里「首页 / 小步AI / 写作专家团」那一组也没有）。
NAV_SECTIONS = (
    # 「AI审单」2026-11-08 用户「AI审单没有一个单独的界面，也没有在侧边栏里显而易见」：紧跟「资源」
    ("", (("home", "首页", "home"),
          ("todos", "待办", "todo"),
          ("orders", "资源", "folder"),
          ("audit", "AI审单", "audit"),
          ("chat", "明言AI", "eye"))),
    # 「报价」2026-10-26 用户「侧边栏中报价功能放到文件和知识」：从第一组（资源下面）挪进这一组，排在核对后面
    # （单据走的先后：整理 → 核对 → 报价），key 与图标都不变
    ("文件与知识", (("format", "整理", "convert"),
                ("check", "核对", "check"),
                ("pricing", "报价", "tag"),
                ("kb", "知识库", "book"))),
    ("客户与拜访", (("customers", "客户", "users"),
                ("meetings", "会话记录", "chat"))),
    # 「车间」2026-12-02 车间草稿本：排单的人下发生产任务单，工人勾单与手写标注（业务在 `bll/shop/`）。
    # 外协人员不摆（`activity/shop_activity.shop_visible`，壳层 `_sync_feature_items` 问它）
    ("生产", (("shop", "车间", "shop"),)),
)

#: 侧栏最下面、头像上方那一项
NAV_BOTTOM = (("settings", "设置", "gear"),)

#: 侧栏最下面、「设置」上方的外部入口（2026-10-15）：点了打开另一个程序，**不是一页**——
#: 不进 `SIDEBAR_KEYS`、不亮、没有右键菜单、不进新手引导。「ERP」只在本厂资料写了 ERP 地址时才摆
#: （`bll/erp_web.configured_url`），壳层 `Sidebar.set_link_visible` 开关它。
NAV_LINKS = (("erp", "ERP", "link"),)

#: 只给本厂管理员摆的页（2026-11-01「权限管理」，用户「管理系统需要在侧边栏上作为单独一个功能出现」）：
#: 是一页（亮、能右键开窗），摆在「设置」上方，缺省藏着，壳层按身份开关（`MainWindow._sync_admin_items`）。
#: **不进 `SIDEBAR_KEYS`**：那一份的每一项都要有 Ctrl+K 名册、新手引导一步、网页版侧栏一项，而这一项只有管理员看得见、
#: 网页版侧栏由 `/api/shell` 的 `admin` 单独交（2026-11-02）；`owner_of` / `label_of` 照样认它。
NAV_ADMIN = (("access", "权限管理", "shield"),)
#: 只给有「外发给外协」权限的人摆的页（2026-11-02 外协，用户「制作一个外协管理界面」）：摆在「权限管理」上方、同样缺省藏着，
#: 壳层按 `bll/auth/caps.has(SHARE_OUT)` 开关（`MainWindow._sync_admin_items`）；同 `NAV_ADMIN` 不进 `SIDEBAR_KEYS`
NAV_CAPPED = (("outsource", "外协管理", "users"),)
ADMIN_KEYS = tuple(k for k, _l, _i in NAV_CAPPED + NAV_ADMIN)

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
    if key in SIDEBAR_KEYS or key in ADMIN_KEYS:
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
    for k, label, _icon in NAV_BOTTOM + NAV_CAPPED + NAV_ADMIN:
        if k == key:
            return label
    return ""


#: 快速跳转（Ctrl+K）里「页面」那一组：(key, 显示名, 别名, 在哪儿)。表单页不列（它要带着一单才开得起来）。
#: 第四格一律空着（2026-09-28 铁律 12）：原先写「在「资源」里」这类，是条目下面的一行副标题，
#: 说的是「去哪儿找」——指路，不是名字也不是数据。格子留着，`bll.search.quick.match_pages` 照旧认四格。
#: 2026-10-26 从 `activity/main_window.py` 挪到这里（那边照旧以 `_SWITCHER_PAGES` 引用）：网页版服务端在 Linux 上
#: 没有 Qt，import 不了 main_window，而 Ctrl+K 的页面名册两端只能有一份。
SWITCHER_PAGES = (
    ("home", "首页", ("主页",), ""),
    ("todos", "待办", ("待办事项", "提醒"), ""),
    ("orders", "资源", ("接单", "订单", "台账", "文件"), ""),
    ("audit", "AI审单", ("审单", "缺什么", "散文件", "审文件", "收件"), ""),
    ("chat", AI_NAME, ("对话", "AI", "问问"), ""),
    ("format", "整理", ("格式", "转格式", "转换"), ""),
    ("check", "核对", ("信息核对",), ""),
    ("kb", "知识库", ("规则与知识", "词典", "归一", "AI 规矩", "规则", "公司知识", "用户记忆", "记忆"), ""),
    # 客户与拜访两页（P8a 第二轮复核 C36：三张 AI 名册都加了，这第四份漏了——侧栏搜「客户」「会话记录」
    # 都出不来）。tests/test_p8a_registration_offscreen.py 锁着：侧栏上的每一项这里都要有
    ("customers", "客户", ("客户档案", "联系人"), ""),
    ("meetings", "会话记录", ("拜访", "录音", "复盘", "纪要"), ""),
    ("pricing", "报价", ("算价", "报价文件", "报价单", "价目表", "流动价格", "约定价", "另加的费用",
                         "加价规则", "基价", "利润系数"), ""),
    ("shop", "车间", ("任务单", "生产任务单", "流程卡", "勾单", "排单", "下发"), ""),
    ("deliver", "交付", ("导出", "料单", "任务单"), ""),
    ("excel", "Excel 编辑", ("Excel", "表格"), ""),
    ("settings", "设置", ("账号", "登录", "外观", "主题"), ""),
    ("about", "关于", ("版本", "数据口径"), ""),
)

#: 阶段 → 它挂在哪一项上（交付在「资源」里；报价 2026-10-21 起是侧栏上自己的一项）。2026-10-26 从
#: `ui/widgets/sidebar.py` 挪到这里（那边照旧同名引用）：网页版服务端算侧栏角标也要它，那边 import 不了 Qt。
STAGE_TO_NAV = {"intake": "orders", "format": "format", "check": "check",
                "quote": "pricing", "deliver": "orders"}


#: 知识库的五段，自左而右：(key, 显示名)，都是 dict 页的页签（key 就是 dict 页 `_TAB_INDEX` 的 key，AI 契约）。
#: 2026-10-26 从 `activity/knowledge_header.py` 挪到这里（那边照旧同名引用）：网页版的知识库摆同一份。
#: 同日加「行业通识」（国标这类，用户「要和公司内容分开管理」），排在公司知识后面。
KNOWLEDGE_SEGMENTS = (
    ("normalize", "归一词典"),
    ("skills", "AI 规矩"),
    ("pages", "公司知识"),
    ("industry", "行业通识"),
    ("memory", "用户记忆"),
)

#: 知识库页头最右边那颗键的名字（2026-11-22 用户：「很多用户根本不知道要放什么文件和内容进什么库。需要有一个让明言助手
#: 对他们进行输入引导的流程」）：点了在明言AI 里开一个「知识库引导」对话，一类一类问。键上只有名字（铁律 12）；
#: 电脑版 `activity/knowledge_header.py` 与网页版 `/api/shell` 同一份
KNOWLEDGE_GUIDE_NAME = "引导录入"
#: 页头上「在右半边明言AI 里开一个专门的维护对话」那颗键的名字（2026-12-06 起两页共用）：知识库页头开「知识库维护」，
#: 报价页「价目表」那一段开「价目表维护」（`work_modes.PRICE_MAINTAIN`）。键上只有名字（铁律 12）；网页版 `/api/shell` 同一份
AI_MAINTAIN_NAME = "AI 维护"
#: 知识库页头「引导录入」左边那颗键（2026-11-24）：点了在右半边明言AI 里开一个「知识库维护」对话（`work_modes.KB_MAINTAIN`）
KNOWLEDGE_MAINTAIN_NAME = AI_MAINTAIN_NAME
