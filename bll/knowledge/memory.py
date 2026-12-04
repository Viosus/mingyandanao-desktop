"""「我的记忆」：一个人跨会话、跨机器的长期记忆（2026-10-06）。

用户原话：「跨会话的个人长期记忆库很重要，这主要要作用于 ai 会话和用户在整理功能里面的意见管理。」
同日拍板（计划 wobbly-popping-storm 第 3 段）：
- **临时信息 > 原件 > 记忆**：原件写了按原件；原件空着的格才用记忆补，并且点名「这几格按你记下的填」；写法类意见照记忆。
- **人勾选，AI 可提议**：整理页缺漏确认窗每一格旁边「以后都这样」，勾了才记；对话里 AI 只能发起
  `memory_save`，走确认卡片、原文回显，人点了才存。**AI 永远不能自己悄悄记**（铁律 2）。
- 先修链路再做记忆（第 1、2 段已落地）：塞进一条会丢东西的链路，记忆一样会被复查改回去。

**存在哪**：公司知识那张表 `knowledge_pages`，`kind = "memory"`、`owner = 登录名`。那张表已在公司库上建好并授权
（零 DDL），`owner` 本来就分人，个人页自己确认不用审核权（`store._denied`），本机快照
（`<data_root>/knowledge/pages.json`）让整理那条只读快照的路离线也带得上。**隔离**：规则与公司知识的挑法
（`assemble._keys_ok`）、参考资料检索（`retrieve.searchable`）、知识库那两个页签（`store.list_pages`）一律不收它。

**两种形状**：
- **偏好**（自由文字，「这家客户合同需方写全称」「回答先说结论」）：进提示词，标明「这是这个人的习惯，不是数据」；
- **常用值**（正文 `格：salesman` / `值：张三`）：**从不发给模型**，只用来在缺漏确认窗里预填空格（标明按记忆）、
  或者对话那条没有确认窗时由程序补空格并点名。记的只能是 `remember_keys` 里那几格——
  订单自己的事实（需方、订单号、日期、加工要求）不许记成常用值：记了就会把上一单的数印到这一单上。

单机 / 没登录（`sources.current_owner_name()` 为空）一律不记：owner 空就是公司共享，一个人的记忆会发给全公司的模型。
纯 bll、零 Qt；写库只经 `store`（权限与表没建的话术都在那一处）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from bll.knowledge.model import LAYOUT_ALIAS, MEMORY_KIND, Page, family, is_memory, slugify

#: 代码层缺省（升级机器上的 knowledge.yaml 没有 `memory` 这一段；覆盖安装不合并配置）
DEFAULTS: dict = {
    "chat_chars": 1200,      # 对话里一次最多带多少字的记忆
    "format_chars": 800,     # 整理时一次最多带多少字的偏好
    "max_items": 30,
    #: 能记成「常用值」的格：跟着人走的
    "personal_keys": ["salesman", "preparer", "salesman_tel"],
    #: 能记成「常用值」的格：跟着客户走的（只在这一单认出了需方时才给记）
    "customer_keys": ["customer_address", "customer_rep", "customer_bank",
                      "customer_bank_account", "customer_tel"],
}

#: 谁也不许记成常用值的格（订单自己的事实；配置里写了也不收——记了就会把上一单的数印到这一单上）。
#: `contract_no` 是模板上「合同号」那一格，2026-10-23 起印这一单的订单号、程序填，更不许记
NEVER_KEYS = frozenset({"customer", "contract_no", "order_date", "delivery_date", "requirements",
                        "statement_date", "supplier", "total_amount", "deposit", "balance"})

FEATURES = ("chat", "format", "any")

#: 常用值那几格在界面上叫什么（2026-10-07 发 0.14.0 前的放行审：「记忆」页签把 `salesman` 这种模板键原样摆给人看，
#: 铁律 6）。叫法照合同 / 订单表上那一格的标签；存的格式（正文 `格：salesman`）不动，只翻显示。
KEY_ZH = {
    "salesman": "业务经理", "preparer": "制单人", "salesman_tel": "业务经理电话",
    "customer_address": "需方地址", "customer_rep": "需方代表人", "customer_bank": "需方开户行",
    "customer_bank_account": "需方账号", "customer_tel": "需方电话",
    "customer": "需方", "contract_no": "订单号", "order_date": "订货时间", "delivery_date": "交货时间",
    "requirements": "加工要求", "statement_date": "对账日期", "supplier": "供方",
    "total_amount": "合计金额", "deposit": "预付定金", "balance": "应结算货款",
}
FEATURE_ZH = {"chat": "对话", "format": "整理", "any": "都用"}


def key_label(key: str) -> str:
    """常用值那一格的中文叫法；翻不出就说「某一格」，不显示原码（共库口径：库里的码翻不出别摆原码）。"""
    return KEY_ZH.get(str(key or ""), "某一格")


def layout_label(layout: str) -> str:
    """记忆挂在哪种单据上：空 / any 回空串；翻不出说「某一种单据」，不显示原码。"""
    layout = str(layout or "")
    if layout in ("", "any"):
        return ""
    if layout == "custom":
        return "自己放的版式"
    try:
        from bll.formats.any_export import layout_title

        said = layout_title(layout)
    except Exception:  # noqa: BLE001 - 翻译表取不到就按兜底说
        said = ""
    return said if said and said != layout else "某一种单据"


def shown_text(page) -> str:
    """一条记忆在列表里怎么显示：常用值写「业务经理 常用值：张三」，偏好照原文。"""
    key, value = value_of(page)
    return f"{key_label(key)} 常用值：{value}" if key else str(page.body or "")

#: 2026-10-15：后面原先接「（不登录时记下的会变成全公司共享）」——说明，删了（铁律 12 延伸）
NOT_LOGGED_IN = "没登录公司账号，记不了「用户记忆」。"

CHAT_HEAD = ("【用户记忆：这个人自己的习惯与常用说法，不是库里的数据；涉及订单、文件、金额等库里的事实，"
             "一律以查询为准】")
FORMAT_HEAD = ("【用户记忆：这个人对这类单据的写法意见。先后：临时信息 > 原件 > 记忆——原件上写了的照原件，"
               "记忆只管怎么写，不许拿它顶掉原件上的值】")
DELTA_HEAD = "【这次对话里新记下 / 删掉的记忆】"

_VALUE_RE = re.compile(r"^\s*格[:：]\s*(\S+)\s*\n\s*值[:：]\s*(.+?)\s*$", re.S)


def settings(cfg: dict | None = None) -> dict:
    """`knowledge.yaml` 的 `memory` 段，逐项盖在代码缺省上。"""
    out = dict(DEFAULTS)
    try:
        from bll.knowledge.config import settings as _knowledge_settings

        got = (_knowledge_settings(cfg) or {}).get("memory") or {}
    except Exception:  # noqa: BLE001 - 配置坏了按缺省
        got = {}
    for key, value in got.items():
        if key in out and value is not None:
            out[key] = value
    return out


def who() -> str:
    from bll.knowledge.sources import current_owner_name

    return current_owner_name()


@dataclass
class Picked:
    """这一次挑出来的记忆。"""

    prefs: list[Page] = field(default_factory=list)
    values: dict[str, str] = field(default_factory=dict)      # 常用值：格 → 值
    ids: list[str] = field(default_factory=list)

    @property
    def empty(self) -> bool:
        return not self.prefs and not self.values


def value_of(page: Page) -> tuple[str, str]:
    """常用值那种记忆 → (格, 值)；不是常用值回 ("", "")。"""
    got = _VALUE_RE.match(str(page.body or ""))
    return (got.group(1), got.group(2)) if got else ("", "")


def rememberable(key: str, *, customer: str = "", cfg: dict | None = None) -> bool:
    """这一格能不能记成常用值（人勾「以后都这样」之前先问这一句）。"""
    if key in NEVER_KEYS:
        return False
    conf = settings(cfg)
    if key in set(conf.get("personal_keys") or ()):
        return True
    return key in set(conf.get("customer_keys") or ()) and bool(str(customer or "").strip())


def _fold(text) -> str:
    import unicodedata

    return "".join(unicodedata.normalize("NFKC", str(text or "")).lower().split())


def _layout_hit(page_layout: str, layout: str) -> bool:
    pl = LAYOUT_ALIAS.get(page_layout or "any", page_layout or "any")
    if pl in ("", "any"):
        return True
    # 本厂新建的出单格式（2026-12-03）：记在它自己身上的、记在它那一族上的都算
    return pl == (layout or "") or pl == family(layout or "")


def select(pages, *, owner: str, feature: str, layout: str = "", customer: str = "",
           probe: str = "", cfg: dict | None = None) -> Picked:
    """从一堆页里挑这个人这一次该带的记忆。**确定性**：只看键，不问模型。

    `customer`：这一单的需方（认出来了才给）；`probe`：找客户名的那段字（整理时是原文开头与临时信息）。
    写了客户的记忆，只有这一单的需方是它、或者那段字里写着它时才带。"""
    conf = settings(cfg)
    out = Picked()
    if not owner:
        return out
    # 两格都按名字读（`tests/test_config_templates_all_read` 认的是字面的键名）
    budget = int((conf.get("format_chars") if feature == "format" else conf.get("chat_chars")) or 1200)
    cap = int(conf.get("max_items") or 30)
    fc, fp = _fold(customer), _fold(probe)
    mine = [p for p in pages if is_memory(p) and p.owner == owner and p.status == "confirmed"
            and p.feature in (feature, "any") and _layout_hit(p.layout, layout)]
    used = 0
    for page in sorted(mine, key=lambda p: (-int(p.db_id or 0), p.slug)):
        if page.customer:
            pc = _fold(page.customer)
            if not ((fc and (pc == fc or pc in fc)) or (fp and pc in fp)):
                continue
        key, value = value_of(page)
        if key:
            out.values.setdefault(key, value)
            out.ids.append(page.id)
            continue
        size = len(page.body or "")
        if len(out.prefs) >= cap or used + size > budget:
            continue
        out.prefs.append(page)
        out.ids.append(page.id)
        used += size
    out.prefs.reverse()                       # 老的在前：同一个人的记忆一轮轮摆的顺序不变
    return out


def render(prefs: list[Page], head: str) -> str:
    """偏好那几条摆成一段。没有就是空串。"""
    lines = []
    for i, page in enumerate(prefs, start=1):
        where = f"（{page.customer}）" if page.customer else ""
        lines.append(f"{i}. {where}{str(page.body or '').strip()}")
    return (head + "\n" + "\n".join(lines)) if lines else ""


def load_mine(conn=None) -> tuple[list[Page], str]:
    """这个人的全部记忆（文件页 + 库里 / 快照里的，按人过滤）。连不上库读快照。"""
    owner = who()
    if not owner:
        return [], NOT_LOGGED_IN
    from bll.knowledge.sources import load_pages

    pages, status = load_pages(conn, owner=owner)
    return [p for p in pages if is_memory(p) and p.owner == owner], status.get("db", "")


def _value_slug(feature: str, layout: str, customer: str, key: str) -> str:
    return slugify(f"mem-{feature}-{layout or 'any'}-{customer or 'all'}-{key}")


def save(conn, *, body: str = "", feature: str = "any", layout: str = "any", customer: str = "",
         title: str = "", key: str = "", value: str = "", source_ref: str = "") -> tuple[bool, str]:
    """记一条。偏好给 `body`；常用值给 `key` + `value`（同一格同一范围已有就改那一条，不另存一条）。

    存成「已确认」（自己的页不用审核权）；存完刷本机快照。返回 (成没成, 说给人听的一句)。"""
    owner = who()
    if not owner:
        return False, NOT_LOGGED_IN
    from bll.knowledge import store
    from bll.knowledge.sources import current_proposer_label, refresh_snapshot

    feature = feature if feature in FEATURES else "any"
    customer = str(customer or "").strip()
    if key:
        if key in NEVER_KEYS:
            return False, f"「{key_label(key)}」是每一单自己的事，不能记成常用值。"
        value = str(value or "").strip()
        if not value:
            return False, "值是空的，没记。"
        body = f"格：{key}\n值：{value}"
        title = title or f"{key_label(key)}：{value}"
        slug = _value_slug(feature, layout, customer, key)
    else:
        body = str(body or "").strip()
        if not body:
            return False, "要记的话是空的，没记。"
        title = title or body.splitlines()[0][:40]
        slug = ""
    page = Page(slug=slug or slugify(title), title=title, body=body, kind=MEMORY_KIND, owner=owner,
                status="confirmed", feature=feature, layout=layout or "any", customer=customer,
                source_ref=source_ref)
    who_label = current_proposer_label()
    if key:
        existing = _find_slug(conn, owner, slug)
        if existing is not None:
            ok, said = store.update_page(conn, existing, page, updated_by=who_label)
            if ok:
                # `update_page` 一律退回待确认（公司知识改过要人再看一眼）；自己的记忆当场确认回去
                ok, said = store.confirm_now(conn, existing, updated_by=who_label)
            if ok:
                refresh_snapshot(conn, owner)
            return ok, (f"已改成：{title}。" if ok else _as_memory(said))
    ok, said = store.add_page(conn, page, updated_by=who_label)
    if ok:
        refresh_snapshot(conn, owner)
        return True, f"已记下：{title}。"
    return False, _as_memory(said)


#: 记忆存在公司知识那张表里（kind=memory），但表没建 / 没权限时 `store` 那两句说的是「公司知识」——
#: 记一条记忆没成，却说「公司知识的页存不进去」，人对不上（0.14.0 放行审 ⑦，2026-10-14 收）。
MISSING_SAID = "公司库里还没有存记忆的那张表（erpf_knowledge_pages），所以现在记不进去，也改不了、删不了。"


def _as_memory(said: str) -> str:
    """把 `store` 交回来的那句换成说记忆的；别的原样。"""
    from bll.knowledge import store

    if said == store.MISSING_SAID:
        return MISSING_SAID
    return said.replace("存公司知识的那张表", "存记忆的那张表")


def _find_slug(conn, owner: str, slug: str) -> int | None:
    from bll.knowledge import store

    try:
        row = conn.execute(f"SELECT id FROM {store.TABLE} WHERE owner = ? AND slug = ?",
                           (owner, slug)).fetchone()
    except Exception:  # noqa: BLE001 - 表没建：交给 add_page 去说
        return None
    return int(row[0]) if row else None


def edit(conn, page_id, body: str) -> str:
    """改自己的一条偏好的正文（适用范围不变）。改完当场确认回去（`update_page` 一律退回待确认）。"""
    owner = who()
    if not owner:
        return NOT_LOGGED_IN
    body = str(body or "").strip()
    if not body:
        return "内容是空的，没存。"
    from bll.knowledge import store
    from bll.knowledge.sources import current_proposer_label, refresh_snapshot

    try:
        row = conn.execute(f"SELECT * FROM {store.TABLE} WHERE id = ? AND owner = ? AND kind = ?",
                           (int(page_id), owner, MEMORY_KIND)).fetchone()
    except Exception as exc:  # noqa: BLE001
        if store.is_missing_table(exc):
            return MISSING_SAID
        raise
    if row is None:
        return "这一条不是你的记忆，没改。"
    page = store.row_to_page(row)
    page.body, page.title = body, body.splitlines()[0][:40]
    label = current_proposer_label()
    ok, said = store.update_page(conn, int(page_id), page, updated_by=label)
    if ok:
        ok, said = store.confirm_now(conn, int(page_id), updated_by=label)
    if ok:
        refresh_snapshot(conn, owner)
        return "已存。"
    return _as_memory(said)


def forget(conn, ids) -> str:
    """删掉自己的几条。不是自己的、不是记忆的一律不删（返回那句说明）。"""
    owner = who()
    if not owner:
        return NOT_LOGGED_IN
    from bll.knowledge import store
    from bll.knowledge.sources import current_proposer_label, refresh_snapshot

    want = [int(i) for i in ids if str(i).strip().lstrip("-").isdigit()]
    if not want:
        return "没说删哪一条。"
    try:
        marks = ",".join("?" for _ in want)
        rows = conn.execute(f"SELECT id FROM {store.TABLE} WHERE id IN ({marks}) AND owner = ? AND kind = ?",
                            (*want, owner, MEMORY_KIND)).fetchall()
    except Exception as exc:  # noqa: BLE001
        if store.is_missing_table(exc):
            return MISSING_SAID
        raise
    mine = [int(r[0]) for r in rows]
    if not mine:
        return "这几条不是你的记忆，没删。"
    said = _as_memory(store.delete_pages(conn, mine, updated_by=current_proposer_label()))
    refresh_snapshot(conn, owner)
    other = len(want) - len(mine)
    return said + (f"另有 {other} 条不是你的记忆，没删。" if other else "")


def save_text(conn, page: Page, text: str) -> str:
    """知识库「用户记忆」里改一条（2026-10-26 从知识库页挪来，网页版同一份）：常用值那种编辑框里只有值，格不变、
    走 `save`；别的整条正文走 `edit`。返回一句结果。"""
    key, _old = value_of(page)
    text = str(text or "").strip()
    if key:
        _ok, said = save(conn, key=key, value=text, feature=page.feature, layout=page.layout,
                         customer=page.customer, source_ref="知识库")
        return said
    return edit(conn, page.db_id, text)
