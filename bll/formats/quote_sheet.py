"""《报价单》的取数：整理页「转 Excel」「转 Word」下面那一条「报价单」（2026-11-28）。

由来
----
用户：「现在整理功能需要保证两个格式能转：一个是外协单，一个是报价单。需要保证双端都能做。」
原版是 `docs/报价文件/` 里那两份 Word（`报价单.doc` 空白的一份、`信义报价单.doc` 厂里填好的一份；真实单据，不进 git）：
抬头「TO：客户」、一句开场白、一张表（产品名称 | 尺寸 | 面积（㎡） | 单价（元/㎡） | 备注）、「注：…」、有效期、
联系电话与联系人、「顺祝 商祺！」、本厂落款与日期。问过用户拍的三条（别再问）：
- **单价**：原件、聊天、临时信息里写了价的那几种照原样填；**没写价的照价目表 / 成本模型自动补**（报价页同一份算法
  `quote_core.build_ledger`，零模型），还算不出的空着、缺漏确认窗里一种一种问；
- **Word 和 Excel 都出**（`templates/报价单.docx` / `templates/报价单.xlsx`，`tools/make_quote_templates.py` 生成）；
- **一种产品一行**：产品名称、尺寸（这种产品最大的那一片，弯玻璃另起一行写「R≥最小半径」）、面积（这种产品加起来）、单价、备注。

做法（同外协单那条，2026-11-21「调用整理功能、共用 AI 规则，而非建立新功能」）
--------------------------------------------------------------------------
先照加工承揽合同那一条填一遍（同一份规则、程序算价、写法整理、跑两遍；`any_export._plan_quote`），**这里只做零模型的派生**：
- 逐片按（产品名称, 单价）并行：同一种产品分档报了两个价就是两行（信义那份同一种配置两档两个价）；
- 尺寸写**宽×高**（厂里料单、合同、手写清单的口径，同 `bll/quote/inputs` 2026-10-21 那一条），取这一组面积最大的那一片的
  原值，不拿最大宽配最大高拼一个不存在的规格（铁律 3）；
- 面积照合同表体那一份逐片面积加（程序算的那几行加没取整的），有一行缺面积这一组的面积空着；
- 「注」那一句由程序照合同那一份拼：价格说明（「此单价含税」那一行，没有就不写含不含税）、包装与提货那一行
  （`wording_pass` 定过型的「木箱包装，送至…。」，自提写成「出厂价」）、附加计费（「调弧费500元/个」）；
  原件没写调弧费、有弯钢的片、价格表有调弧费那一格的，照价格表接「弯钢调弧费500元/个」（2026-12-02，员工的信义报价单这么写）；
- 联系人、联系电话、有效期不在原件里：缺漏确认窗里问，联系人与电话能记成「用户记忆」的常用值（`memory.personal_keys`），
  有效期能在「AI 规矩」里写一条「合同上的格子没写时」的程序规则（`program.FIELD_DEFAULTS["valid_days"]`）预填；
- 日期写今天（北京时间），落款厂名、地址、电话照本厂资料（`bll/company.py`）。

不碰数据库（价目表那一份由调用方读好交进来）、不问模型、零 Qt。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

TITLE = "报价单"
#: 缺漏确认窗里「单价（产品名称）」那几问的键前缀（模板上的键都是英文小写，撞不上）
PRICE_ASK = "quote_price:"
#: 抬头 / 落款那几格（两份模板上的 `{{键}}`）
HEAD_KEYS = ("customer", "terms", "valid_days", "salesman", "salesman_tel", "quote_date")
#: 原件里没有、缺漏确认窗里要问的几格（键 → 窗里那一格的名字）
ASK_LABELS = {"customer": "客户", "salesman": "联系人", "salesman_tel": "联系电话", "valid_days": "有效期（天）"}

#: 结果那一句（只说结果，铁律 12）
BOOK_PRICED = "{n} 种按价目表补的单价"
NO_PRICE = "{n} 种单价空着"
NO_ROWS = "没读出逐片明细，表体是空的"
#: 编号里写着的弯钢半径（「R1500」独占编号下面那一行，2026-10-19 比对组组5；编号本身带 R 的「R1-01」不算）
_RADIUS_RE = re.compile(r"(?m)^\s*R\s*[≥>=]?\s*(\d+(?:\.\d+)?)\s*$")
_DAYS_RE = re.compile(r"^[1-9]\d{0,2}$")


@dataclass
class QuoteRow:
    name: str
    size: str = ""
    area: float | None = None
    unit_price: float | None = None
    remark: str = ""
    by_book: bool = False


@dataclass
class Made:
    """一份报价单的数：`rows` 一种产品一行，`values` 是抬头 / 落款那几格（键见 `HEAD_KEYS`）。"""

    ok: bool
    said: str = ""
    rows: list = field(default_factory=list)
    values: dict = field(default_factory=dict)
    note: str = ""


def _num(value) -> float | None:
    from bll.numfmt import parse_num

    return parse_num(value)


def _config(text) -> str:
    from bll.formats.sheet_facts import CURVED_MARK

    return str(text or "").replace(CURVED_MARK, "").strip()


# ---------------------------------------------------------------- 价目表补单价（零模型）

def load_tables(conn, *, customer: str = "", order_id: int | None = None):
    """报价要用的那几张表（价目表 / 成本模型，`pricing.engine.load_tables`）：这一单认得出是哪一家客户就挑那一家的价目表。
    读不出（表不在、库连不上）抛给调用方。"""
    from bll.pricing import engine

    customer_id = None
    name = str(customer or "").strip()
    if name and order_id is None:
        try:
            row = conn.execute("SELECT id FROM customers WHERE name = ? LIMIT 1", (name,)).fetchone()
            customer_id = int(row["id"]) if row else None
        except Exception:  # noqa: BLE001 - 认不出客户就按通用价目表挑
            customer_id = None
    return engine.load_tables(conn, order_id=order_id, customer_id=customer_id)


def price_rows(rows: list, tables, params=None, today=None) -> tuple[list, list]:
    """逐片（`product_config` / `width_mm` / `height_mm` / `qty` / `glass_no` 那几格）照价目表算基础单价（元/㎡）：
    回 (每一行的单价或 None, 每一行价目表上的加价规则金额或 None)，与 `rows` 一一对应。报价页同一份算法
    （`quote_core.build_ledger`，价目表对不上的成本模型兜底），零模型、不碰库。审单详情「自动报价」与报价单共用这一份。"""
    if not rows or tables is None:
        return [None] * len(rows), [None] * len(rows)
    from bll.pricing import engine
    from bll.quote_core.build import build_ledger
    from bll.quote_core.model import QuoteItem
    from bll.quote_core.num import D

    items = []
    for i, it in enumerate(rows):
        qty = _num(it.get("qty"))
        items.append(QuoteItem(key=f"P{i}", glass_no=str(it.get("glass_no") or ""),
                               config=str(it.get("product_config") or ""),
                               width_mm=D(it.get("width_mm")), height_mm=D(it.get("height_mm")),
                               qty=int(qty) if isinstance(qty, (int, float)) and qty > 0 else None))
    params = engine.load_quote_params() if params is None else params
    today = engine._today() if today is None else today  # noqa: SLF001 - 同报价页的「今天」
    ledger, _steps = build_ledger(items, tables, params, today=today)
    prices: list = []
    extras: list = []
    for i in range(len(rows)):
        unit = ledger.nodes.get(f"item:P{i}:unit_price")
        prices.append(None if unit is None or unit.value is None else round(float(unit.value), 2))
        extra = ledger.nodes.get(f"item:P{i}:extras")
        extras.append(None if extra is None or extra.value is None else float(extra.value))
    return prices, extras


# ---------------------------------------------------------------- 一种产品一行

def _items(data: dict) -> list[dict]:
    return [it for it in (data.get("items") or []) if isinstance(it, dict)]


def priced_items(data: dict, tables=None, answers: dict | None = None, sources: dict | None = None,
                 *, params=None, today=None) -> list[dict]:
    """合同那一份的逐片（拷贝）补上单价：原件写了的照原件；人在确认窗里答的（`answers` 里 `PRICE_ASK` 打头的那几格，
    `sources` = 键 → 产品名称）填进这种产品单价空着的每一片；还空着的照价目表算（`tables` 为 None 就不算）。
    照价目表补的那几片带 `_by_book`。"""
    items = [dict(it) for it in _items(data)]
    for key, name in (sources or {}).items():
        got = _num((answers or {}).get(key))
        if got is None or got <= 0:
            continue
        for it in items:
            if _config(it.get("product_config")) == name and _num(it.get("unit_price")) is None:
                it["unit_price"] = got
    todo = [it for it in items if _num(it.get("unit_price")) is None]
    if todo and tables is not None:
        prices, _extras = price_rows(todo, tables, params, today)
        for it, price in zip(todo, prices):
            if price is not None:
                it["unit_price"] = price
                it["_by_book"] = True
    return items


def _size_of(group: list[dict]) -> str:
    """这一组面积最大的那一片的「宽×高」（原值，不拼最大宽配最大高）；弯玻璃另起一行「R≥最小半径」。"""
    from bll.numfmt import fmt_num

    best, best_area = None, -1.0
    for it in group:
        w, h = _num(it.get("width_mm")), _num(it.get("height_mm"))
        if w is None or h is None or w <= 0 or h <= 0:
            continue
        if w * h > best_area:
            best, best_area = (w, h), w * h
    radii = []
    for it in group:
        for m in _RADIUS_RE.finditer(str(it.get("glass_no") or "")):
            r = _num(m.group(1))
            if r is not None and r > 0:
                radii.append(r)
    text = f"{fmt_num(best[0], 1)}×{fmt_num(best[1], 1)}" if best else ""
    if radii:
        text = (text + "\n" if text else "") + f"R≥{fmt_num(min(radii), 1)}"
    return text


def _area_of(group: list[dict]) -> float | None:
    """这一组的面积：照合同表体那一份逐片面积加（程序算的那几行加没取整的）；有一片缺面积就空着（半真半假的合计比空着危险）。"""
    total = 0.0
    for it in group:
        exact = _num(it.get("_area_exact")) if it.get("area_m2") is not None else None
        area = exact if exact is not None else _num(it.get("area_m2"))
        if area is None:
            return None
        total += area
    return round(total, 2)


def group_rows(items: list[dict], contract_items: list | None = None) -> list[QuoteRow]:
    """逐片 → 一种产品一行（按（产品名称, 单价）并，先后照第一片出现的先后）。没有逐片、只有合同价档时照价档一行一行摆。"""
    order: list[tuple] = []
    groups: dict[tuple, list[dict]] = {}
    for it in items:
        name = _config(it.get("product_config"))
        price = _num(it.get("unit_price"))
        key = (name, None if price is None else round(price, 4))
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(it)
    rows = []
    for key in order:
        group = groups[key]
        rows.append(QuoteRow(name=key[0], size=_size_of(group), area=_area_of(group),
                             unit_price=None if key[1] is None else round(key[1], 2),
                             by_book=any(it.get("_by_book") for it in group)))
    if rows or not contract_items:
        return rows
    for r in contract_items:
        if not isinstance(r, dict):
            continue
        rows.append(QuoteRow(name=_config(r.get("config")), size=str(r.get("size_tier") or "").strip(),
                             area=_num(r.get("area_m2")), unit_price=_num(r.get("unit_price"))))
    return rows


def unpriced_names(items: list[dict]) -> list[str]:
    """单价还空着的那几种产品（先后照第一片出现的先后）。"""
    out: list[str] = []
    for it in items:
        name = _config(it.get("product_config"))
        if name and _num(it.get("unit_price")) is None and name not in out:
            out.append(name)
    return out


def price_asks(items: list[dict]) -> tuple[list, dict]:
    """单价还空着的那几种产品在缺漏确认窗里各问一句「单价（产品名称）」：回 ([(键, 名字, "")], {键: 产品名称})。"""
    asks, sources = [], {}
    for n, name in enumerate(unpriced_names(items)):
        key = f"{PRICE_ASK}{n}"
        asks.append((key, f"单价（{name}）", ""))
        sources[key] = name
    return asks, sources


# ---------------------------------------------------------------- 「注」那一句

def _requirement_lines(data: dict, values: dict) -> list[str]:
    from bll.exports_piece_sheet import build_requirements

    try:
        text = build_requirements(data, values)[0]
    except Exception:  # noqa: BLE001 - 拼不出加工要求就当没有（「注」那一句照样出，只是短一点）
        text = ""
    out = []
    for raw in str(text or "").splitlines():
        line = re.sub(r"^\s*\d+\s*[、.．]\s*", "", raw).strip()
        if line:
            out.append(line)
    return out


def _tax_phrase(lines: list[str]) -> str:
    """价格说明：合同那一份「此单价含税…」那一行里「此单价」后面那一截（「含税」「含税含运费」「不含税」）；没有那一行就不写。"""
    for line in lines:
        m = re.search(r"(?:此|以上)?单价((?:不)?含[^。；;，,]*)", line)
        if m:
            return m.group(1).strip()
    return ""


def _pack_phrase(lines: list[str]) -> str:
    """包装与提货：合同那一份定过型的那一行（「木箱包装，送至…。」「裸片，自提。」），自提写成「出厂价」。"""
    from bll.formats.wording_pass import _is_pack_line  # noqa: PLC2701 - 同一份认法（包装那一行由它定型）

    for line in lines:
        if line.startswith(("此单价", "以上单价")) or not _is_pack_line(line):
            continue
        parts = [p.strip() for p in re.split(r"[，,]", line.rstrip("。；; ")) if p.strip()]
        return "、".join("出厂价" if p == "自提" else p for p in parts)
    return ""


def _extras_phrase(data: dict) -> str:
    """附加计费（调弧费、木箱、粘附框…）：「名字 + 单价/单位」，整笔收的写「名字 + 金额元」；都没有价钱的不写。"""
    from bll.numfmt import fmt_num

    bits = []
    for r in data.get("contract_extras") or []:
        if not isinstance(r, dict):
            continue
        name = re.sub(r"共计.*$", "", str(r.get("name") or "")).strip()
        unit = str(r.get("unit") or "").strip()
        price, amount = _num(r.get("unit_price")), _num(r.get("amount"))
        if not name:
            continue
        if price is not None and unit and unit not in ("项", "次", "式", "批", "车", "笔", "趟"):
            bits.append(f"{name}{fmt_num(price, 2)}元/{unit}")
        elif amount is not None:
            bits.append(f"{name}{fmt_num(amount, 2)}元")
    return "，".join(bits)


def _table_fee_phrase(data: dict, tables) -> str:
    """价格表里写着、原件没写的整单费（2026-12-02）：有弯钢的片、价格表有调弧费那一格、合同那一份的附加计费里没写调弧——
    照员工的信义报价单写「弯钢调弧费500元/个」。没有价目表（`tables` 为 None）、没有弯钢就不写。"""
    from bll.numfmt import fmt_num
    from bll.quote_core.cost import find_cell
    from bll.quote_core.layers import parse_layers

    cells = getattr(tables, "cost_cells", None) or []
    if not cells:
        return ""
    if any("调弧" in str((r or {}).get("name") or "") for r in data.get("contract_extras") or [] if isinstance(r, dict)):
        return ""
    if not any(p.bend for it in _items(data) for p in parse_layers(str(it.get("product_config") or "")).panes):
        return ""
    cell = find_cell(cells, "bend_arc")
    price = _num((cell or {}).get("amount"))
    return f"弯钢调弧费{fmt_num(price, 2)}元/个" if price else ""


def terms_text(data: dict, values: dict, tables=None) -> str:
    """「注：」后面那半句（带句号；什么都拼不出来是空串，模板上那一行就只剩「如对以上报价有任何疑义请与我公司联系。」）。"""
    lines = _requirement_lines(data, values)
    head = "、".join(p for p in (_tax_phrase(lines), _pack_phrase(lines)) if p)
    extras = "，".join(p for p in (_extras_phrase(data), _table_fee_phrase(data, tables)) if p)
    body = "，".join(p for p in ((f"以上单价为{head}" if head else ""), extras) if p)
    return f"{body}。" if body else ""


# ---------------------------------------------------------------- 一份报价单

def head_values(values: dict, *, answers: dict | None = None, defaults: dict | None = None,
                today: str = "") -> dict:
    """抬头 / 落款那几格：人在确认窗里填的 > 合同那一份填出来的 > 程序规则预填的（有效期）。日期写今天（北京时间）。"""
    from bll.exports_order import zh_date

    got = {k: str(v).strip() for k, v in (answers or {}).items() if str(v or "").strip()}
    out = {}
    for key in ("customer", "salesman", "salesman_tel", "valid_days"):
        out[key] = got.get(key) or str((values or {}).get(key) or "").strip() or str((defaults or {}).get(key) or "")
    if out["valid_days"] and not _DAYS_RE.match(out["valid_days"]):
        out["valid_days"] = re.sub(r"\s*天\s*$", "", out["valid_days"])
    if not today:
        from bll import clock

        today = clock.today_str()
    out["quote_date"] = zh_date(today).replace(" ", "")
    return out


def collect(data: dict, values: dict, *, tables=None, answers: dict | None = None, sources: dict | None = None,
            defaults: dict | None = None, today: str = "", params=None, price_today=None) -> Made:
    """合同那一份（`data` / `values`）→ 报价单的数。`tables` 是价目表那一份（None = 不补单价）；`answers` 是人在缺漏确认窗里
    补的（单价那几问的键 → 产品名称见 `sources`）；`defaults` 是程序规则预填的格子（有效期）。"""
    items = priced_items(data, tables, answers, sources, params=params, today=price_today)
    rows = group_rows(items, data.get("contract_items"))
    head = head_values(values, answers=answers, defaults=defaults, today=today)
    head["terms"] = terms_text(data, values, tables)
    notes = []
    if not rows:
        notes.append(NO_ROWS)
    book = sum(1 for r in rows if r.by_book)
    if book:
        notes.append(BOOK_PRICED.format(n=book))
    empty = sum(1 for r in rows if r.unit_price is None)
    if empty:
        notes.append(NO_PRICE.format(n=empty))
    return Made(True, "", rows=rows, values=head, note="，".join(notes))
