"""岗位能用哪些功能：功能目录与判据只此一处（2026-11-02）。

由来
----
用户 2026-11-02：「管理员需要能管理人员名单，在名单中可以管理每一个用户的岗位和权限，管理人员可以创建和删除岗位，
然后单独管理每一个岗位用到的的权限。现在默认的岗位列表里面有营运、销售、外协人员、生产线。其中外协人员只能使用资源界面。
也就是说每一个能使用的功能都需要可以管理，若是有些功能不被允许使用，那么用户的界面上根本就不显示此功能相应的选项和界面。」
随后：「由于权限管理已经深入到每一个功能了，自然每一个功能下面的子功能的使用也要能管理。」

口径
----
- **岗位归明之言的账号服务**（同能力 `caps.py`、限制 `limits.py`、范围 `scopes`：权限不建在客户的库里）：
  一家公司一张岗位表（`D:\\GlassApp\\server\\roles.py`），每个岗位一串功能键；一个人在一家公司最多一个岗位；
  随 gls1 令牌下发在 `r`（岗位名）与 `f`（这个岗位能用的功能键），**只在有岗位时才写**，别人的令牌逐字节不变。
- **功能目录只在这里**（`PAGES`）：两层——页面（侧栏上那一项）→ 页里的子功能。账号服务只核键的形状、不认目录；
  目录里每一个键在界面上都要有一处真正的门（侧栏项、页签、按钮、菜单项、AI 工具组），**没有门的键不许进目录**
  （旋钮转了没反应比没有旋钮糟，铁律 4 的反面）。加一个键 = 同一笔加它的门；删一个门 = 同一笔删它的键。
- 判据（`allowed`）：单机模式 → 全有；没登录 → 全有（没登录的人连不上公司库，界面照旧摆着，不另加限制）；
  admin → 全有；令牌里没有 `f`（没岗位、老令牌）→ 全有；否则看 `f`：`*` = 全部，`页.*` = 那一页连它的子功能，
  别的逐个键对。**子功能要先有它那一页**：`orders.export` 对上了而 `orders` 没有，照样不能用（页都看不见）。
- `ALWAYS` 里的几样谁都收不走：「设置」这一页本身（外观、账号、关于那三组）——收走了人连登录都找不到地方。
  「权限管理」不在目录里（只给 admin，`access_admin.is_admin`）。
- 看不到的功能**界面上根本不摆**（用户原话），不是灰着：侧栏项、Ctrl+K、页签、首页的卡与栏、右键菜单项、按钮、
  第二个框里的那一条、AI 的工具都不出来；硬走到（AI 点名开某一页、老调用）只说一句原因（`hidden_said`，铁律 12）。
- 缺省四个岗位由账号服务种（`roles.DEFAULT_ROLES`）：营运、销售、生产线 = 全部（`*`），外协人员 = 资源页本身（`orders`，不带子功能：
  外协人员只看发给自己的文件，新建 / 导入 / 删 / 导出那些不摆）；
  管理员在侧栏「权限管理」的「岗位」那一段改。
- 与限制 / 能力的关系：三层各管各的——岗位管「摆不摆这个功能」，限制管「看得见的里面少看什么」（只看收集完全、
  看不到知识库 / 规则），能力管「能不能维护」。知识库那几段两样都要过（`limits.tab_visible` 与这里的 `kb.*`）。
- 这不是安全边界（同 `limits.py`）：管的是这个程序给他摆什么。

**别在别处读 `Identity.features` / `Identity.role`**——界面、AI 工具、网页版都调这里。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: 全部 / 一页全部 的写法
ALL = "*"
_PAGE_ALL_SUFFIX = ".*"


@dataclass(frozen=True)
class Page:
    key: str
    label: str
    #: 这一页里的子功能：(键, 名字)，键恒是 `页.子`
    subs: tuple[tuple[str, str], ...] = ()

    @property
    def sub_keys(self) -> tuple[str, ...]:
        return tuple(k for k, _zh in self.subs)


#: 功能目录：自上而下就是侧栏的先后（`activity/nav_map.NAV_SECTIONS` + 设置 + ERP）。
#: 每一个键在界面上都有一处门（见各页的 `_apply_features` / 壳层 `_sync_feature_items` / `bll/ai/tools.group_feature`）。
PAGES: tuple[Page, ...] = (
    Page("home", "首页", (
        ("home.folders", "订单文件夹"),
        ("home.quick", "「你还可以」"),
        ("home.todos", "待办事项栏"),
    )),
    Page("todos", "待办"),
    Page("orders", "资源", (
        ("orders.new", "新建订单"),
        ("orders.import", "导入资料"),
        ("orders.export", "导出订单 / 合同"),
        ("orders.edit", "改订单信息"),
        ("orders.delete", "删除"),
        ("orders.excel", "Excel 编辑"),
        ("orders.deliver", "交付导出"),
        ("orders.inbox", "审单详情"),
        ("orders.preview", "合同预览"),
        ("orders.final", "已制合同"),
        # 2026-12-13 项目文件夹：一份框架合同下面挂几批订单文件夹（门：明言AI「项目文件夹」那一组；资源页的项目卡片与项目页随界面那一步加）
        ("orders.projects", "项目文件夹"),
        # 2026-12-09 订单文件夹里认出的手画图，卡片右上角那颗「自动制图」与右键那一项（门：`activity/redraw_folder.py`）
        ("orders.redraw", "自动制图"),
        ("orders.outsource", "外协"),
        ("orders.rebate", "返利明细"),
        ("orders.cloud", "同步到云端"),
    )),
    # 「AI审单」（2026-11-08 用户「AI审单没有一个单独的界面，也没有在侧边栏里显而易见……随便放进去几个文件也应该能审」）：
    # 侧栏「资源」下面那一项；「云文件夹」那一页签用的是资源页的「审单详情」（orders.inbox），「审几个文件」是它自己的子功能。
    # 两样都用不了时整页不摆（`REQUIRES_ANY`）
    Page("audit", "AI审单", (
        ("audit.files", "审几个文件"),
    )),
    Page("chat", "明言AI", (
        ("chat.files", "放文件"),
        ("chat.modes", "模式切换"),
        ("chat.tools", "常用工具栏"),
        ("chat.memory", "用户记忆"),
        ("chat.web", "联网查"),
        # 2026-12-09 订单助手：进订单文件夹时自动打开 AI 栏摆这一单的助手卡（门：`activity/order_assist_controller.py`）
        ("chat.assist", "订单助手"),
        # 2026-12-15 人建的助手挂在定时、新文件上自己跑（门：壳层 `activity/agent_autorun.py` 起不起、`agent_trigger_set` 设不设得上）
        ("chat.autorun", "助手自己跑"),
    )),
    Page("format", "整理", (
        ("format.xlsx", "转 Excel"),
        ("format.pdf", "转 PDF"),
        ("format.docx", "转 Word"),
        ("format.dxf", "转 DXF"),
        ("format.image", "转图片"),
        ("format.text", "提取文字"),
        ("format.rules", "转换规则"),
        ("format.save_material", "存进本单"),
        ("format.erp_entry", "录入 ERP"),
    )),
    Page("check", "核对", (
        ("check.ai", "AI 核对"),
        ("check.import", "导入文件到这一单"),
        ("check.copy", "复制核对报告"),
    )),
    Page("pricing", "报价", (
        ("pricing.save", "存成报价文件"),
        ("pricing.to_order", "转成订单"),
        ("pricing.delete", "删除报价文件"),
        # 2026-12-04 价目表从设置页挪回报价页（门：报价页「价目表」那一段，`pricing_activity`）；老键 `settings.prices` 照认
        ("pricing.prices", "价目表"),
    )),
    Page("kb", "知识库", (
        ("kb.normalize", "归一词典"),
        ("kb.skills", "AI 规矩"),
        ("kb.pages", "公司知识"),
        ("kb.industry", "行业通识"),
        ("kb.memory", "用户记忆"),
    )),
    Page("customers", "客户", (
        ("customers.new", "新建客户"),
        ("customers.edit", "改 / 删客户"),
        ("customers.sync", "双端同步"),
    )),
    Page("meetings", "会话记录", (
        ("meetings.upload", "上传录音"),
        ("meetings.rerun", "重新生成复盘"),
        # 原先的「团队共享」不进目录（2026-11-02 复核），2026-11-20 这一样整个删了：每个人只看得到自己录的
        ("meetings.delete", "删除记录"),
    )),
    # 「车间」（2026-12-02 车间草稿本）：排单的人下发生产任务单、工人勾单与手写标注（判据 `bll/shop/access.py`）。
    # `shop.plan` 只是「岗位里摆不摆排单那几样」——真要排单还得管理员在车间名单里把这个账号标成排单的人
    # （缺省岗位都是全部功能，只按这一格管的话升级那天连平板上的工人账号都能排单）。
    Page("shop", "车间", (
        ("shop.plan", "排单"),
        ("shop.mark", "勾单与标注"),
    )),
    Page("settings", "设置", (
        ("settings.model", "模型"),
        ("settings.cad", "CAD 通道"),
        ("settings.advanced", "存储位置"),
        # 2026-12-02 手画图转绘 CAD：这家公司的绘图标准（门：设置页那一组，`settings_activity._FEATURE_SECTIONS`）
        ("settings.drawing_standard", "绘图标准"),
        # 2026-12-03 出单格式：这家公司自己的单据格式（门：设置页那一组，同上）
        ("settings.doc_templates", "出单格式"),
    )),
    Page("erp", "ERP"),
)

#: 谁都收不走的：「设置」这一页本身（外观、账号、关于那三组）
ALWAYS: frozenset[str] = frozenset({"settings"})

#: 改过名的键：老键 → 新键（2026-12-04「价目表」从设置页挪回报价页）。岗位里存着的老键照新键认；
#: 存岗位时勾了新键顺手把老键也写上（1.27.0 及以前的客户端只认老键，还没升级的电脑照旧摆得出设置页那一组）
KEY_RENAMED: dict[str, str] = {"settings.prices": "pricing.prices"}

#: 页面 key 的别名 → 目录里的键（`activity/ui_actions.KNOWN_PAGES` 里不在侧栏上的那几页）
PAGE_ALIASES: dict[str, str] = {
    "dict": "kb",
    "about": "settings",
    "deliver": "orders.deliver",
    "excel": "orders.excel",
    "form": "orders.export",
}

#: AI 工具组（`bll/ai/tools.TOOL_GROUPS` 的 key）→ 要哪一个功能。用不了那一页的人，AI 也不替他干那一页的活
GROUP_FEATURES: dict[str, str] = {
    "check": "check",
    "files": "format",
    "orders": "orders",
    "pricing": "pricing",
    "customers": "customers",
    "todos": "todos",
    "knowledge": "kb",
    "memory": "chat.memory",
    "rule_learn": "kb.skills",
    # 2026-11-15 填设备参数：答案记进公司知识的一页（用不了知识库那一页的岗位，AI 也不替他记）
    "plant": "kb",
    # 2026-11-22 知识库引导：往知识库里放资料（用不了知识库那一页的岗位，AI 也不替他放）
    "kb_guide": "kb",
    # 2026-12-13 项目文件夹：一份框架合同下面挂几批订单文件夹（资源页用不了的岗位，AI 也不替他算项目）
    "project": "orders.projects",
    # 2026-12-14 读 ERP 里的单子、按 ERP 的单出返利审批表（侧栏「ERP」那一项用不了的岗位，AI 也不替他读 ERP）
    "erp": "erp",
    # 2026-12-17 ERP 中转库：查 ERP 同步出来的只读副本（侧栏「ERP」那一项用不了的岗位，AI 也不替他读中转库）
    "relay": "erp",
    # 2026-12-15 助手：建、改、删人建的助手，设自己跑（「模式切换」用不了的岗位，AI 也不替他建）
    "agents": "chat.modes",
}

#: 常驻工具里按功能管的几个（没进组的）
TOOL_FEATURES: dict[str, str] = {
    "web_search": "chat.web",
}

#: 一页要「这几样里至少有一样能用」才摆（2026-11-08「AI审单」：两个页签——资源页的「审单详情」与它自己的「审几个文件」——
#: 一样都用不了时整页不摆，免得侧栏上有一页点进去什么都没有）
REQUIRES_ANY: dict[str, tuple[str, ...]] = {
    "audit": ("audit.files", "orders.inbox"),
}

_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*|\.\*)?$")
PAGE_BY_KEY: dict[str, Page] = {p.key: p for p in PAGES}
#: 目录里全部的具体键（页 + 子功能，照目录先后）
ALL_KEYS: tuple[str, ...] = tuple(k for p in PAGES for k in (p.key, *p.sub_keys))
LABELS: dict[str, str] = {**{p.key: p.label for p in PAGES},
                          **{k: zh for p in PAGES for k, zh in p.subs}}

#: 看不到时说的那句（结果，不指路——铁律 12）
HIDDEN_SAID = "这个岗位用不了「{label}」"
NO_ROLE = ""


def valid_key(key) -> bool:
    """一个功能键写得对不对（只看形状：`*`、`页`、`页.子`、`页.*`）。账号服务同一条正则。"""
    text = str(key or "")
    return text == ALL or bool(_KEY_RE.match(text))


def known(key) -> bool:
    """目录里有这个键（`*` 与 `页.*` 也算，只要那一页在）。"""
    text = str(key or "")
    if text == ALL:
        return True
    if text.endswith(_PAGE_ALL_SUFFIX):
        return text[:-len(_PAGE_ALL_SUFFIX)] in PAGE_BY_KEY
    return text in LABELS


def page_of(key: str) -> str:
    """`orders.export` → `orders`；页本身回它自己。"""
    return str(key or "").split(".", 1)[0]


def label_of(key: str) -> str:
    """目录里的名字；`页.*` 写成那一页的名字；认不得的原样回。"""
    text = str(key or "")
    if text == ALL:
        return "全部"
    if text.endswith(_PAGE_ALL_SUFFIX):
        text = text[:-len(_PAGE_ALL_SUFFIX)]
    return LABELS.get(text, text)


def expand(features) -> set[str]:
    """岗位存的那一串 → 目录里的具体键（`*` 展开成全部、`页.*` 展开成那一页连子功能；认不得的丢掉）。
    `ALWAYS` 里的恒在。"""
    out: set[str] = set(ALWAYS)
    for raw in features or ():
        key = str(raw or "").strip()
        if key == ALL:
            out.update(ALL_KEYS)
        elif key.endswith(_PAGE_ALL_SUFFIX):
            page = PAGE_BY_KEY.get(key[:-len(_PAGE_ALL_SUFFIX)])
            if page is not None:
                out.add(page.key)
                out.update(page.sub_keys)
        elif key in LABELS:
            out.add(key)
        elif key in KEY_RENAMED:
            out.add(KEY_RENAMED[key])
    return out


def compact(keys) -> list[str]:
    """具体键 → 存进岗位的那一串：整页都勾了写 `页.*`，每一页都整页写 `*`；照目录先后。
    子功能没有它那一页的不存（存了也用不上）。"""
    have = set(str(k) for k in keys or ())
    out: list[str] = []
    full = True
    for page in PAGES:
        subs = [k for k in page.sub_keys if k in have]
        if page.key in ALWAYS and not subs:
            full = False
            continue                     # 恒在的页本身不存（存了也是那样），没勾子功能就一个字不写
        if page.key not in have and page.key not in ALWAYS:
            full = False
            continue
        if len(subs) == len(page.sub_keys):
            out.append(f"{page.key}{_PAGE_ALL_SUFFIX}" if page.subs else page.key)
        else:
            full = False
            out.append(page.key)
            out.extend(subs)
    if full:
        return [ALL]
    for old, new in KEY_RENAMED.items():
        old_page = old.split(".", 1)[0]
        if f"{old_page}{_PAGE_ALL_SUFFIX}" in out:
            continue                        # 老键那一页整页勾着（`settings.*`）：老客户端照它展开就有，不另写
        if new in have and page_of(new) in have and old not in out:
            out.append(old)                 # 老客户端只认老键（见 `KEY_RENAMED`）
    return out


def is_all(features) -> bool:
    """这一串等于「全部」（没少任何一样）。"""
    return expand(features) >= set(ALL_KEYS)


def _identity(ident=None):
    if ident is not None:
        return ident
    try:
        from bll.auth.service import current_identity

        return current_identity()
    except Exception:  # noqa: BLE001 - 判不出是谁就当没有限制（同 limits：这道闸不是安全边界，判不出不另加）
        return None


def _granted(ident) -> set[str] | None:
    """这个人能用的具体键；**None = 不限**（单机 / 没登录 / admin / 没岗位）。"""
    if ident is None or ident.via != "cloud" or not ident.authenticated:
        return None
    if str(ident.membership) == "admin":
        return None
    raw = getattr(ident, "features", None)
    if raw is None:
        return None
    return expand(raw)


def restricted(ident=None) -> bool:
    """这个人有没有用不了的功能。"""
    got = _granted(_identity(ident))
    return got is not None and not (got >= set(ALL_KEYS))


def allowed(key: str, ident=None) -> bool:
    """这个功能这个人能不能用。认不得的键（不在目录里的）恒能用——目录外的东西不归岗位管。
    子功能要先有它那一页；别名（`dict` / `about` / `deliver` / `excel` / `form`）按 `PAGE_ALIASES` 认。"""
    key = PAGE_ALIASES.get(str(key or ""), str(key or ""))
    key = KEY_RENAMED.get(key, key)
    if key in ALWAYS:
        return True
    if key not in LABELS:
        return True
    got = _granted(_identity(ident))
    if got is None:
        return True
    page = page_of(key)
    if not (key in got and page in got):
        return False
    need = REQUIRES_ANY.get(key)
    return not need or any(k in got and page_of(k) in got for k in need)


def page_allowed(page_key: str, ident=None) -> bool:
    """这一页摆不摆（侧栏项、Ctrl+K、页签、AI 开页都问它）。「权限管理」只看是不是管理员。"""
    key = str(page_key or "")
    if key == "access":
        from bll.auth.access_admin import is_admin

        return is_admin()
    return allowed(key, ident)


def hidden_keys(ident=None) -> tuple[str, ...]:
    """他用不了的全部键（页 + 子功能，目录先后）。"""
    ident = _identity(ident)
    return tuple(k for k in ALL_KEYS if not allowed(k, ident))


def hidden_said(key: str) -> str:
    """硬走到一个用不了的功能时说的那一句。"""
    key = PAGE_ALIASES.get(str(key or ""), str(key or ""))
    return HIDDEN_SAID.format(label=label_of(KEY_RENAMED.get(key, key)))


def role_name(ident=None) -> str:
    """这个人的岗位名（令牌里的 `r`）；没岗位 / 单机 / 没登录回空串。"""
    ident = _identity(ident)
    if ident is None or ident.via != "cloud" or not ident.authenticated:
        return NO_ROLE
    return str(getattr(ident, "role", "") or "")


def group_allowed(group: str, ident=None) -> bool:
    """AI 的这一组工具这个人能不能用（`GROUP_FEATURES`；没登记的组恒能用）。"""
    need = GROUP_FEATURES.get(str(group or ""))
    return True if not need else allowed(need, ident)


def tool_allowed(name: str, ident=None) -> bool:
    """一个 AI 工具按岗位能不能用：常驻的看 `TOOL_FEATURES`，进了组的看它那一组。"""
    need = TOOL_FEATURES.get(str(name or ""))
    if need:
        return allowed(need, ident)
    from bll.ai.tools import group_of

    group = group_of(str(name or ""))
    return group_allowed(group, ident) if group else True


def first_page(ident=None) -> str:
    """启动落在哪一页：首页用不了就落在他能用的第一页（目录先后，设置恒在、垫底）。"""
    ident = _identity(ident)
    for page in PAGES:
        if page.key in ("settings", "erp"):
            continue
        if allowed(page.key, ident):
            return page.key
    return "settings"
