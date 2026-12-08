"""报价页上的字与几条摆法判据（2026-10-27 网页版第 6 期从 `activity/quote_*.py`、`ui/widgets/formula_tree.py` 挪来）。

电脑版报价页（`activity/pricing_activity.py` / `quote_workbench.py` / `quote_files.py`、计算明细树 `ui/widgets/formula_tree.py`）
与网页版报价页说同一句话：两段的名字、报价文件那张表的列与每一格、条目那一行怎么写、「N/M 已确认」、总报价、警示那一行、
框里每份读出了几行、计算明细树里公式那一格写什么（`formula_slot`）、名字下面那一行小字（`meta_line`）、做完一件事的那一句、
从资源页出单转过来的回程那几句。**改这几样字改这一份**，两边一起变。

只有名字、数据、结果（铁律 12）；缺值说「算不出」「未提供」，不编数（铁律 3）。纯 bll、零 Qt。
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from pathlib import Path

from bll.quote_core.num import text as num_text

#: 报价页顶上三段（`focus=quote|files|prices`）。「价目表」2026-12-04 从设置页挪回来（用户：「把价目表从设置里转移到报价功能里面去维护」）
SECTIONS = (("quote", "报价"), ("files", "报价文件"), ("prices", "价目表"))
#: 「价目表」那一段里的几个页签（`focus=prices&tab=…`；老的 `items` / `rules` 落到「约定价」）。
#: 「约定价」2026-12-06 起的名字（原「基价与加价规则」，用户：「界面太过于抽象，人类无法理解使用逻辑」）；key 仍是 `books`
PRICE_TABS = (("brands", "流动价格"), ("fees", "加工费"), ("books", "约定价"), ("params", "本厂参数"))
#: 老调用（AI 的 `open_page pricing focus=items|rules`、设置页 `focus=prices`）落到哪个页签
PRICE_TAB_ALIASES = {"items": "books", "rules": "books", "cost": "fees", "prices": "brands"}

#: 「报价文件」那张表的表头（名字，铁律 12）
FILE_COLUMNS = ("名称", "客户", "合计", "版本", "已确认", "状态", "更新时间")

#: 几个框、几颗键的名字
SOURCE_BOX = "要报价的文件"
SPEC = "规格"
NAMES = {
    "customer": "客户", "items": "条目", "confirm_all": "全部确认", "knowledge": "相关知识", "title": "名称",
    "discount": "让价", "whole": "整单项", "save": "存成报价文件", "pick": "从电脑上选…", "clear": "清空",
    "search": "搜索", "open": "打开", "to_order": "转成订单", "delete": "从列表中删除",
    "edit": "改这一格", "reset": "恢复原值", "copy": "复制", "whole_name": "名称", "whole_amount": "金额",
    "ok": "确定", "cancel": "取消", "close": "关闭",
    # 2026-12-04：材料品牌、利润系数
    "brands": "品牌", "brand_pick": "品牌…", "profit": "利润系数", "item_brands": "这一条的品牌与系数…",
    "follow_quote": "跟这一单", "follow_default": "用缺省",
}

#: 公式那一格的两种颜色
SLOT_PLAIN = "plain"
SLOT_ERROR = "error"

NO_QUOTE = "还没有报价。"
#: 品牌 / 利润系数那几句（2026-12-04）
BRAND_GONE = "流动价格表里已经没有这一家。"
PROFIT_BAD = "利润系数要是大于 0、不大于 1 的数。"
DOC_GONE = "这份报价文件已经不在了。"
RESET_SAID = "已恢复原值。"
#: 「新报价」（2026-12-03：存过一份之后清空框再放文件，原先成了老那份的新一版）
NEW_QUOTE = "新报价"
NEW_ASK = "「{title}」还没存，丢掉它另起一份新报价？"
NEW_SAID = "已另起一份新报价。"
NO_KNOWLEDGE = "没有用在报价上的公司知识。"
NOT_READ = "读不出来。"
LIB_NO_ID = "交过来的文件没有库里的编号，没有放进框里。"


# ---------------------------------------------------------------- 计算明细树里的一格

def _norm(text: str) -> str:
    """比「是不是同一个数」用：去掉千分位逗号与空白。"""
    return "".join(str(text or "").replace(",", "").split())


def _places_of(text: str) -> int | None:
    """「12,312.00」这种排好的数有几位小数；不是数回 None。"""
    raw = _norm(text)
    if not raw:
        return None
    try:
        Decimal(raw)
    except (InvalidOperation, ValueError):
        return None
    return len(raw.split(".", 1)[1]) if "." in raw else 0


def number(raw, like: str = "") -> str:
    """把原值字符串（「285.0」「-0.01」）照 `like`（这一行排好的值）的小数位与千分位写；认不出照原样。"""
    if raw is None:
        return ""
    text = str(raw).strip()
    try:
        value = Decimal(text)
    except (InvalidOperation, ValueError):
        return text
    places = _places_of(like)
    if places is None:
        exponent = value.as_tuple().exponent
        places = -exponent if isinstance(exponent, int) and exponent < 0 else 0
    try:
        return f"{value:,.{places}f}"
    except (ValueError, InvalidOperation):
        return text


def formula_slot(node: dict) -> tuple[str, str]:
    """公式那一格摆什么、用哪种色：(文字, plain / error)。电脑版画与量高、网页版摆都调它。

    算不出的节点写 `missing` 原文（出错色）；客户版不给公式与来源；销售版 / 内部核算优先摆 `shown`（代了数的式子），
    末尾那段「= 本行的值」与右边的值重复就去掉，`shown` 只是把值再说一遍就摆 `formula`；都没有时输入叶子摆来历 `status`。"""
    if node.get("value") is None and node.get("missing"):
        return str(node.get("missing") or ""), SLOT_ERROR
    if "formula" not in node and "shown" not in node:
        return "", SLOT_PLAIN                      # 客户版：不给公式与来源
    own = f"{node.get('text') or ''} {node.get('unit') or ''}".strip()
    shown = str(node.get("shown") or "").strip()
    if shown and own:
        head, sep, tail = shown.rpartition(" = ")
        if sep and _norm(tail) == _norm(own):
            shown = head.strip()                   # 「… = 12,312.00 元」与右边的值重复
        elif _norm(shown) == _norm(own):
            shown = ""                             # 只是把值再说一遍
    text = shown or str(node.get("formula") or "").strip()
    if not text and node.get("kind") == "input":
        text = str(node.get("status") or "").strip()
    return text, SLOT_PLAIN


def meta_line(node: dict) -> str:
    """名字与公式下面那一行小字（数据）：备注、原值、底价、尾差。"""
    unit = str(node.get("unit") or "").strip()
    like = str(node.get("text") or "")
    parts = []
    note = str(node.get("note") or "").strip()
    if note:
        parts.append(note)
    flags = node.get("flags") or []
    if (node.get("overridden") or "overridden" in flags) and node.get("default") is not None:
        parts.append(f"原值 {number(node.get('default'), like)} {unit}".strip())
    if "below_floor" in flags and node.get("floor") is not None:
        parts.append(f"底价 {number(node.get('floor'), like)} {unit}".strip())
    if node.get("residual") not in (None, ""):
        parts.append(f"尾差 {number(node.get('residual'), like)} {unit}".strip())
    return "  ".join(parts)


def copy_text(node: dict) -> str:
    """右键「复制」那一格：名字 + 两个空格 + 值与单位（算不出的复制原因）。"""
    name = str(node.get("name") or "")
    if node.get("value") is not None:
        tail = f"{node.get('text') or ''} {node.get('unit') or ''}".strip()
    else:
        tail = str(node.get("missing") or "").strip()
    return f"{name}  {tail}".rstrip()


def can_reset(node: dict) -> bool:
    """右键「恢复原值」摆不摆：能改、而且本单改过。"""
    flags = node.get("flags") or []
    return bool(node.get("editable")) and bool(node.get("overridden") or "overridden" in flags)


def annotate(view: dict) -> dict:
    """给网页版：整棵树每个节点补上 `slot`（公式那一格）与 `meta`（下面那一行小字），浏览器照摆、不自己判。"""
    def walk(node: dict) -> dict:
        if not node:
            return node
        text, tone = formula_slot(node)
        out = dict(node)
        out["slot"] = {"text": text, "tone": tone}
        out["meta"] = meta_line(node)
        out["copy"] = copy_text(node)
        out["resettable"] = can_reset(node)
        out["children"] = [walk(c) for c in node.get("children") or []]
        return out

    got = dict(view or {})
    if got.get("tree"):
        got["tree"] = walk(got["tree"])
    return got


# ---------------------------------------------------------------- 条目、总报价、警示

def item_row(index: int, item, node, *, confirmed: bool, needs_look: bool) -> dict:
    """条目那一行：编号 + 配置，下一行尺寸 × 片数与小计（算不出写「算不出」），图纸上程序数的标「图纸」。"""
    size = ""
    if item.width_mm is not None and item.height_mm is not None:
        size = f"{num_text(item.width_mm)}×{num_text(item.height_mm)}"
    qty = f"×{item.qty}" if item.qty else ""
    amount = (num_text(node.display(), 2, group=True) if node is not None and node.value is not None
              else "算不出")
    where = "  图纸" if needs_look else ""
    return {"key": item.key, "config": item.config, "checked": bool(confirmed), "look": bool(needs_look),
            "head": f"{item.label(index)}  {item.config}", "line": f"{size}{qty}  {amount}{where}",
            "text": f"{item.label(index)}  {item.config}\n{size}{qty}  {amount}{where}"}


def confirm_count_text(done: int, total: int) -> str:
    return f"{done}/{total} 已确认"


def total_text(total) -> str:
    """总报价那一格：「12,312.00 元」；有一行算不出就是「算不出」（合计不给，铁律 3）。"""
    return f"{num_text(total, 2, group=True)} 元" if total is not None else "算不出"


def warnings_line(view: dict, missing: int) -> str:
    warn = list((view or {}).get("warnings") or [])
    if missing:
        warn.insert(0, f"{missing} 行算不出价")
    return "；".join(warn)


def knowledge_button(n: int) -> str:
    return f"相关知识（{n}）" if n else NAMES["knowledge"]


def knowledge_rows(pages) -> list[tuple[str, str]]:
    """「相关知识」小窗里那几页：(标题, 正文)。这家客户的页、参考资料在标题后面标出来（数据）。"""
    from bll.knowledge.model import KIND_ZH
    from bll.quote.knowledge import is_customer_page

    out = []
    for page in pages or []:
        title = page.title + ("（这家客户）" if is_customer_page(page) else "")
        if page.kind == "reference":
            title += f"（{KIND_ZH['reference']}）"
        out.append((title, page.body))
    return out


# ---------------------------------------------------------------- 框里的文件

def box_head(n: int) -> str:
    return f"{n} 份文件"


def read_entries(paths, names: dict, counts: dict, problems) -> list[tuple[str, str]]:
    """框里每一份旁边那几个字（数据）：读出了几行（并进料单的图纸条目也算）、「没读出」、读不了的「报不了价」。"""
    from bll.quote.inputs import UNSUPPORTED

    out = []
    for p in paths:
        shown = str(names.get(p) or Path(str(p)).name)
        n = int((counts or {}).get(p) or 0)
        bad = next((s for s in problems or [] if s.startswith(f"「{shown}」{UNSUPPORTED}")), "")
        out.append((p, "报不了价" if bad else (f"{n} 行" if n else "没读出")))
    return out


#: 「从订单文件夹报价」（2026-12-07，`bll/quote/from_folder.py`）：键上的名字、挑单窗的标题与确认键、
#: 后台那一趟的名字、一条都没读出来那一句（结果）
FROM_FOLDER = "从订单文件夹报价"
FOLDER_PICK_TITLE = "挑一个订单文件夹报价"
FOLDER_PICK_CONFIRM = "报价"
FOLDER_READING = "正在读订单文件夹"
FOLDER_EMPTY = "这一单的文件夹里没读出逐片明细。"
FOLDER_LIST_FAILED = "订单文件夹列不出来：{why}"


def folder_line(title: str, used: str) -> str:
    """按订单文件夹报价时「要报价的文件」下面那一行（数据）：哪一单、条目取自哪儿。"""
    return f"订单文件夹：{title}" + (f"（取自{used}）" if used else "")


def problems_said(problems, limit: int = 3) -> str:
    problems = list(problems or [])
    return "；".join(problems[:limit]) + ("……" if len(problems) > limit else "")


def read_said(n_items: int, problems) -> str:
    """框里的东西读完那一句：「读出 N 行。」接要人看的那几句。"""
    return f"读出 {n_items} 行。" + (problems_said(problems) if problems else "")


def source_kind(items) -> str:
    """报价单的来源（`store.SOURCE_ZH` 的键）：有图纸就是图纸、全是规格就是粘贴的规格，别的是放进来的文件。"""
    kinds = {getattr(getattr(i, "source", None), "kind", "") for i in items}
    if "drawing" in kinds:
        return "drawing"
    return "paste" if kinds <= {"paste"} else "file"


def default_title(paths, names: dict) -> str:
    """没写名称时用第一份文件的名字（不带后缀）；只有规格时叫「报价单」。"""
    if paths:
        return Path(str(names.get(paths[0]) or Path(str(paths[0])).name)).stem
    return "报价单"


def files_gone_said(names, where: str = "这台电脑上") -> str:
    names = list(names or [])
    if not names:
        return ""
    return f"原件不在{where}：" + "、".join(names[:5]) + ("……" if len(names) > 5 else "") + "。"


def value_said(name: str, value, places) -> str:
    return f"「{name}」改成 {num_text(value, places)}。"


def whole_said(name: str, amount) -> str:
    return f"整单项「{name}」{'删了' if not amount else '已记上'}。"


def fetching_said(n: int) -> str:
    return f"正在取回 {n} 份文件。" if n > 1 else ""


# ---------------------------------------------------------------- 报价文件那张表

def file_cells(row: dict) -> tuple:
    """「报价文件」一行（`store.list_docs` 交来的那一行）摆成七格。"""
    from bll.quote import store
    from bll.quote_core.num import D

    amount = row.get("total_amount")
    if amount is not None:
        total = num_text(D(amount), 2, group=True)
    else:
        total = "算不出" if row.get("version") else ""
    return (
        str(row.get("title") or "报价单"),
        str(row.get("customer") or ""),
        total,
        f"第 {row['version']} 版" if row.get("version") else "",
        f"{row.get('confirmed') or 0}/{row.get('items') or 0}",
        store.STATUS_ZH.get(str(row.get("status") or ""), "草稿"),
        str(row.get("updated_at") or ""),
    )


def matches(row: dict, want: str) -> bool:
    """「搜索」那一格：按名称 / 客户在这一页里筛（不分大小写）。"""
    want = str(want or "").strip().lower()
    return not want or want in str(row.get("title") or "").lower() or want in str(row.get("customer") or "").lower()


def deleted_said(n: int, last: str) -> str:
    """删了几份：一份照 `service.delete` 那一句，几份说份数。"""
    if n > 1 and last.startswith("已删除"):
        return f"已删除 {n} 份报价文件。"
    return last


# ---------------------------------------------------------------- 从资源页出单转过来的回程

def return_what(doc: str) -> str:
    """回去要出的是「订单」还是「合同」（2026-09-14 起是两种单据，说法不能含糊）。"""
    return "合同" if doc == "contract" else "订单"


def return_action(doc: str) -> str:
    """提示条上那颗动作键的名字（回程全靠它起头）。"""
    return f"报价完成，回去出{return_what(doc)}"


def return_extra(bad: int) -> str:
    return f"有 {bad} 行算不出价，合计暂不给出。" if bad else ""


def return_model_said(doc: str) -> str:
    """转过来时回给模型的那一句（不上屏）。"""
    what = return_what(doc)
    return f"这一单是从「导出{what}」转过来的：报完价点提示条上的「报价完成，回去出{what}」。"


def no_quote_to_return(doc: str) -> str:
    return f"还没有可用的报价，回不去出{return_what(doc)}。"


def missing_to_return(bad: int, doc: str) -> str:
    return f"还有 {bad} 行算不出价，回不去出{return_what(doc)}。"


def returning_said(order_said: str, doc: str) -> str:
    return f"报价已就绪，回资源页出{order_said}的{return_what(doc)}。"


def section_said(key: str) -> str:
    return f"已打开报价页的「{dict(SECTIONS).get(key, key)}」。"


MOVED_SAID = "已打开报价页的「价目表」。"


def coef_text(value) -> str:
    """利润系数这类小数：去掉尾零（0.70 → 0.7）。读不成数原样。"""
    from bll.quote_core.num import D

    d = D(value)
    if d is None:
        return str(value or "")
    return format(d.normalize(), "f")


def brands_line(rows: list[dict]) -> str:
    """「品牌」那一行的数据：「原片 8mm-12mm：金晶；暖边条：国产」。没选的写缺省、都没有写「未选」。"""
    parts = []
    for r in rows or []:
        got = r.get("chosen") or (f"{r['default']}（缺省）" if r.get("default") else "未选")
        parts.append(f"{r.get('name') or r.get('kind_zh')}：{got}")
    return "；".join(parts)
