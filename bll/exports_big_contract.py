"""《工程玻璃定作加工合同》（大合同，Word）：整理页「转 Word」下面那一种版式（2026-11-01）。

由来
----
用户：「检查 docs 中的 1锦绣前程合同玻璃，这是锦绣前程的大合同格式，需要可以在转格式功能里面转换。此格式的填表细节见
比对组中的大合同1文件夹。其中有根据此格式出的 pdf 合同。」模板 `templates/大合同.docx` 由
`tools/make_big_contract_template.py` 从那份原版生成（条款一字不动、样例值全换成 `{{键}}`）。
填表走整理页厂里版式那条路（`any_export.plan_doc_with_layout` → 缺漏确认窗 → `render_plan`），
渲染在这里：**不碰数据库、不登记档案**，与 `exports_contract_xls.render_contract_sheet` 同一个签名。
版式 key 是 `big_contract`，规则、复查、写法整理、跑两遍那几样都按加工承揽合同的口径走（`knowledge.model.LAYOUT_ALIAS`）。

照员工那份 PDF 定的填法（问过用户的四条另记在 CLAUDE.md）
----------------------------------------------------------
- 产品表一行一种（原件上每一行照原样一行，不按配置并）：序号 / 产品结构配置 / 产品尺寸「高*宽」/ 数量（块）/ 面积（两位小数）/
  单价 / 总价（两位小数）；「备注」一整格从第一行合并到最后一行，写这一单的加工要求（固定话术、包装提货那一行、项目名称不写——
  它们在合同别处：说明第 1 条、包装方式那一行、第六条质量标准、抬头）。附加计费（孔、门夹、粘附框…）照样占一行，单价写在名称后面，
  不进「元/M2」那一列（同 `exports_contract.contract_rows` 的口径）。
- 合计、增值税、不含税金额：合计是逐行加的（`ai_form._totals`，不采信模型）；增值税按**含税价拆**：合计 ÷ (1 + 税率) × 税率
  （用户 2026-11-01 拍板，员工那份是合计 × 13%，偏大），税率在 `config/formats.yaml` 的 `big_contract.vat_percent`（缺省 13）。
- 大写照模板那一行的格子写（仟 佰 拾 万 仟 佰 拾 元 角 分，最高位前面空着、中间的零写「零」）。
- 包装方式：原件说了木箱的勾「木箱包装」，别的一律「铁架裸片包装」（同加工承揽合同「没写包装写裸片」），没勾的那一项删掉；
  贴膜、珍珠棉这类附在后面的括号里。
- 第二条：送货勾方式 2、自提勾方式 1，没选的那一条与标题后面「(选择以下其中一种…)」删掉（员工那份就是这样）；
  认不出两条都留着、都不勾，确认窗里问。方式 2 里「接货人/联系电话：…。」原件写了才有。
- 说明第 1 条：原件说了一口价印一口价那句（含税照原件、原件没说照本厂资料的价格话术；送货的写含运费），说了开口价照模板原句；
  都没说在确认窗里两句里挑（用户 2026-11-01 拍板「原件说了照原件，没说问人」），没挑就照模板原句。
- 定金：原件写了照原件，没写按本厂缺省（`exports_contract_xls.default_deposit`），模板那一格是万元。
- 第五条：订单签字人写了「由某某（或某某）」签字，没写那半句删掉（员工那份是这样）；第六条验收人员没写就留模板的两个括号。
- 甲方落款没写的格空着；乙方那几格只认本厂资料（`bll/company.py`），诉讼法院用 `word_court`（没写退回 `court`）。
"""

from __future__ import annotations

import copy
import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from bll import company, company_logo
from bll import exports as _exports

TEMPLATE_NAME = "大合同.docx"
LAYOUT_KEY = "big_contract"
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")
#: 正文里空着的格（印成一段空白，看得出那儿该填东西）；别的空着就是空串（落款那几格、勾）
_BODY_BLANK = "　　　　"
_BODY_BLANK_KEYS = ("contract_no", "customer", "site_address", "project_name", "delivery_address",
                    "lead_days", "deposit_days", "deposit_wan", "payment_terms", "total_amount",
                    "vat_amount", "net_amount", "mode_no", "sign_yy", "sign_month", "sign_day")
#: 大写那一行的格子（千万位到分）
_SLOTS = ("仟", "佰", "拾", "万", "仟", "佰", "拾", "元", "角", "分")
_DIGITS = "零壹贰叁肆伍陆柒捌玖"
#: 增值税率（%）的代码层缺省：升级上来的机器上 formats.yaml 没有 `big_contract` 这一段
VAT_PERCENT_DEFAULT = 13
#: 交货方式（同 `exports_contract._DELIVERY_MODES`）：True = 方式 2 乙方送货
SHIP_MODES = {"乙方送货": True, "甲方自提": False, "工厂装柜": False}
#: 确认窗里「提货方式」那一问的下拉
SHIP_CHOICES = ("乙方送货", "甲方自提")
#: 确认窗里那几问的键（模板上没有这几个空，渲染要用）
ASK_DELIVERY = "delivery_mode"
ASK_PRICE = "price_terms"
#: 说明第 1 条
_PRICE_LEAD = "本合同产品单价为"
ONE_PRICE = "一口价"
OPEN_PRICE = "开口价"


# ---------------------------------------------------------------- 模板

def find_template() -> Path | None:
    from bll.exports_contract import find_template as _find

    return _find(TEMPLATE_NAME)


def vat_percent(cfg: dict | None = None) -> float:
    """含税合计里拆增值税用的税率（%）。读 `formats.yaml` 的 `big_contract.vat_percent`，没有或配坏了用 13；0 = 不拆（两格空着）。"""
    if cfg is None:
        try:
            from bll.config import load_formats_config

            cfg = load_formats_config() or {}
        except Exception:  # noqa: BLE001 - 读不出配置就用缺省
            cfg = {}
    raw = ((cfg or {}).get("big_contract") or {}).get("vat_percent", VAT_PERCENT_DEFAULT)
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return float(VAT_PERCENT_DEFAULT)
    if value != value or isinstance(raw, bool) or not 0 <= value < 100:     # NaN、true / false、离谱的数
        return float(VAT_PERCENT_DEFAULT)
    return value


def open_price_sentence(template: Path | None = None) -> str:
    """模板上说明第 1 条的原句（开口价那一句，不带「1、」与句号）。读不出回空串。"""
    path = template or find_template()
    if path is None:
        return ""
    try:
        from docx import Document

        doc = Document(str(path))
    except Exception:  # noqa: BLE001 - 读不出模板只少一个选项
        return ""
    paragraph = _price_paragraph(doc)
    if paragraph is None:
        return ""
    text = re.sub(r"^\s*1\s*、", "", paragraph.text).strip()
    return text.rstrip("。")


# ---------------------------------------------------------------- 钱

def _dec(value) -> Decimal | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        got = Decimal(str(value).replace(",", "").strip())
    except Exception:  # noqa: BLE001 - 不是数
        return None
    return got if got.is_finite() else None


def _money(value) -> str:
    got = _dec(value)
    return "" if got is None else f"{got.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)}"


def split_vat(total, percent: float) -> tuple[str, str]:
    """含税合计 → (增值税, 不含税金额)，各两位小数。税率 0 或合计算不出 → 两格空着（不编，铁律 3）。"""
    t = _dec(total)
    if t is None or percent <= 0:
        return "", ""
    rate = Decimal(str(percent))
    vat = (t * rate / (Decimal(100) + rate)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    net = (t.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) - vat)
    return f"{vat}", f"{net}"


def upper_slots(amount) -> str:
    """金额写进大写那一行的格子：「　仟　佰贰拾叁万零仟玖佰肆拾伍元柒角壹分」这样（每格之间空一格）。
    最高位前面空着、往后的零写「零」；算不出就全空着；一亿及以上格子装不下，照整句大写写（`exports_contract.cn_upper`）。"""
    got = _dec(amount)
    if got is None or got < 0:
        return " ".join(f"　 {u}" for u in _SLOTS)
    cents = int((got * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    if cents >= 10 ** 10:
        from bll.exports_contract import cn_upper

        return cn_upper(float(got))
    digits = f"{cents:010d}"
    parts = []
    started = False
    for i, (d, unit) in enumerate(zip(digits, _SLOTS)):
        started = started or d != "0" or i == 7          # 「元」那一格起都写（0.50 写成「零元伍角零分」）
        parts.append(f"{_DIGITS[int(d)] if started else '　'} {unit}")
    return " ".join(parts)


def _wan(deposit) -> str:
    """定金（元）→ 万元那一格（「9」「6.9」）。"""
    got = _dec(deposit)
    if got is None or got <= 0:
        return ""
    from bll.numfmt import fmt_num

    return fmt_num(float(got / Decimal(10000)), 4)


# ---------------------------------------------------------------- 产品表的行

def _num(value) -> str:
    from bll.numfmt import fmt_num

    if value is None or value == "":
        return ""
    return fmt_num(value)


def _two(value) -> str:
    got = _dec(value)
    return "" if got is None else f"{got.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)}"


def product_rows(data: dict) -> list[dict]:
    """产品表摆哪几行：签过字的合同价档（`contract_items`）照价档摆，否则逐片一行；附加计费各占一行接在后面。"""
    rows: list[dict] = []
    if data.get("contract_items"):
        for r in data["contract_items"]:
            rows.append({"config": str(r.get("config") or ""), "size": str(r.get("size_tier") or ""),
                         "qty": "", "area": _two(r.get("area_m2")), "unit_price": _num(r.get("unit_price")),
                         "amount": _two(r.get("amount"))})
    else:
        for it in data.get("items") or []:
            h, w = it.get("height_mm"), it.get("width_mm")
            size = f"{_num(h)}*{_num(w)}" if h not in (None, "") and w not in (None, "") else (_num(h) or _num(w))
            rows.append({"config": str(it.get("product_config") or ""), "size": size, "qty": _num(it.get("qty")),
                         "area": _two(it.get("area_m2")), "unit_price": _num(it.get("unit_price")),
                         "amount": _two(it.get("amount"))})
    for e in data.get("contract_extras") or []:
        unit = str(e.get("unit") or "").strip()
        price = _num(e.get("unit_price"))
        qty = _num(e.get("qty"))
        bits = [f"{price}元/{unit}" if price and unit else (f"{price}元" if price else ""),
                f"共{qty}{unit}" if qty else ""]
        said = "，".join(b for b in bits if b)
        rows.append({"config": str(e.get("name") or "") + (f"（{said}）" if said else ""), "size": "",
                     "qty": "", "area": "", "unit_price": "", "amount": _two(e.get("amount"))})
    return rows


# ---------------------------------------------------------------- 自带读法

#: 产品表一行从左到右写了什么（`_fill_table` 的先后；第一格是序号）
_ROW_KEYS = ("seq", "config", "size", "qty", "area", "unit_price", "amount")
#: 那几样在认表答案里叫什么（尺寸一格「高*宽」：`size_hw`，见 `own_reading`）
_ROLE_OF = {"config": "product_config", "size": "size_hw", "qty": "qty", "area": "total_area_m2",
            "unit_price": "unit_price", "amount": "amount"}


def _columns_by_values(cells: list[str], written: list[str]) -> dict[str, int]:
    """照写进去的字从左往右认列（列号从 1 起）：合并格在格子里会重复出现，认过的不再认；写的是空串的那一样不认。"""
    out: dict[str, int] = {}
    j = 0
    for ci, cell in enumerate(cells, start=1):
        while j < len(written) and not written[j]:
            j += 1
        if j >= len(written):
            break
        if _same_text(cell, written[j]):
            out[_ROW_KEYS[j]] = ci
            j += 1
    return out


def _same_text(cell: str, written: str) -> bool:
    """格子里的字与写进去的一样：逐字一样，或者都是数、数一样（「4.00」摆进工作簿再读出来是「4」）。"""
    from bll.numfmt import parse_num

    a, b = cell.strip(), written.strip()
    if a == b:
        return True
    x, y = parse_num(a), parse_num(b)
    return x is not None and y is not None and abs(x - y) < 1e-9


def _stamp_reading(out: Path, rows: list[dict], filled: dict, ship, *, tiers: bool, extras: int) -> bool:
    """大合同自带读法（2026-12-16 第四笔 B3，用户选「大合同也自带读法」）：照读回那一头的摆法摆成格子（`own_reading.laid_out`），
    **照写进去的字**找到产品表（第一行明细：序号「1」、配置、尺寸……逐格对得上），记表头、各列、每一行是什么、合计、需方、
    提货方式、加工要求，写进 docx 自己的属性（`own_reading.write_docx`，不放内容）。尺寸「高*宽」一格记成先高后宽。
    找不到、写不进去都不碍出单（读的时候照旧问模型）。"""
    from bll.formats import own_reading

    if not rows:
        return False
    wb = own_reading.laid_out(out)
    if wb is None:
        return False
    ws = wb.worksheets[0]
    texts = {r: [own_reading._text(ws.cell(row=r, column=c).value)  # noqa: SLF001 - 读格子那一份写法
                 for c in range(1, ws.max_column + 1)] for r in range(1, ws.max_row + 1)}
    first = rows[0]
    written = ["1"] + [str(first.get(k) or "") for k in _ROW_KEYS[1:]]
    start, cols = 0, {}
    for r, cells in texts.items():
        got = _columns_by_values(cells, written)
        if "seq" in got and "config" in got and len(got) >= len([w for w in written if w]):
            start, cols = r, got
            break
    if not start or start < 2:
        return False
    marks = own_reading.Marks("合同")
    roles = {_ROLE_OF[k]: c for k, c in cols.items() if k in _ROLE_OF}
    if tiers:
        roles.pop("size_hw", None)          # 价档那一格写的是「3米以内…」，不是尺寸
    marks.table(ws, start - 1, 1, roles)
    n_pieces = len(rows) - extras
    for i, row in enumerate(rows):
        r = start + i
        if i >= n_pieces:
            marks.item(ws, r, "fee", name=cols["config"], **({"amount": cols["amount"]} if row.get("amount") else {}))
        elif tiers:
            marks.item(ws, r, "group", config=cols["config"])
            if "size" in cols:
                marks.item(ws, r, "tier", label=cols["size"])
    total = str(filled.get("total_amount") or "").strip()
    end = start + len(rows)
    if total and end in texts and total in texts[end][0]:
        marks.item(ws, end, "total", amount=(1, total))
    remark_col = max(cols.values()) + 1
    remark = texts.get(start, [])[remark_col - 1] if remark_col <= len(texts.get(start, [])) else ""
    if remark.strip():
        marks.item(ws, start, "requirements", cell=remark_col)
    marks.field_after_label(ws, "customer", str(filled.get("customer") or ""), before_row=start - 1)
    word = {True: "送货", False: "自提"}.get(ship)
    if word:
        hit = next((r for r in range(end + 1, ws.max_row + 1) if "√" in texts[r][0] and word in texts[r][0]), 0)
        if hit:
            marks.item(ws, hit, "pickup_method", cell=(1, word))
    return own_reading.write_docx(out, marks, wb)


# ---------------------------------------------------------------- 加工要求 → 备注、包装

def _pack_parts(line: str) -> list[str]:
    head = re.split(r"[，,。；;]", line, maxsplit=1)[0]
    return [p.strip() for p in head.split("+") if p.strip()]


def remark_and_packing(requirements: str) -> tuple[list[str], str, str]:
    """加工要求 → (备注那一格的几行, 勾哪一种包装「铁架裸片」/「木箱」/「」, 附在包装后面的说明)。

    固定话术（本厂资料的 before_price / price_note / tail）在合同别处有，不写进备注；包装与提货那一行拆出包装、
    提货交给第二条；项目名称在抬头。**原件里写的加工要求一行不删**。"""
    from bll.formats.ai_form import _wording, _wording_core
    from bll.formats.wording_pass import _is_pack_line, box_words

    w = _wording()
    before = {_wording_core(str(x)) for x in (w.get("before_price") or []) if str(x).strip()}
    tail = {_wording_core(str(x)) for x in (w.get("tail") or []) if str(x).strip()}
    price_note = str(w.get("price_note") or "").strip()
    lines: list[str] = []
    pack_line = ""
    for raw in str(requirements or "").splitlines():
        line = raw.strip()
        if not line or line.startswith(("项目名称：", "下单信息")):
            continue
        core = _wording_core(line)
        if core in before or core in tail:
            continue
        if price_note and line.startswith("此单价"):
            continue
        if not pack_line and _is_pack_line(line):
            pack_line = line
            continue
        lines.append(line)
    if not pack_line:
        return lines, "铁架裸片", ""
    parts = _pack_parts(pack_line)
    kinds = [k for k in box_words() if any(k in p for p in parts)]
    rest = [p for p in parts if p not in ("裸片", "铁架", "铁架裸片") and not p.endswith("包装")]
    if not kinds:
        return lines, "铁架裸片", "+".join(rest)
    if kinds == ["木箱"]:
        return lines, "木箱", "+".join(rest)
    # 纸箱、铁箱这类：模板上没有这一项，两项都不勾，照原件写在后面
    return lines, "", "+".join(rest + [p for p in parts if p.endswith("包装")])


# ---------------------------------------------------------------- 说明第 1 条

_ONE_PRICE_RE = re.compile(r"一口价")
_OPEN_PRICE_RE = re.compile(r"开口价|随原片|按原片(?:价格)?(?:涨跌|变化|调整)|原片(?:价格)?(?:涨跌|上涨|下调)")


def price_terms_in(source: str) -> str:
    """原件说了一口价还是开口价（「一口价」「开口价」，都没说回空串）。两样都说了也回空串（交给人定）。"""
    text = re.sub(r"\s+", "", str(source or ""))
    one = bool(_ONE_PRICE_RE.search(text))
    opened = bool(_OPEN_PRICE_RE.search(text))
    if one == opened:
        return ""
    return ONE_PRICE if one else OPEN_PRICE


def tax_said(source: str) -> str:
    """原件说了含不含税（「含税」「不含税」，没说回空串）。"""
    text = re.sub(r"\s+", "", str(source or ""))
    if "不含税" in text:
        return "不含税"
    return "含税" if "含税" in text else ""


def freight_said(source: str) -> str:
    """原件说了含不含运费（「含运费」「不含运费」，没说回空串）。「出厂价」「运费另计」算不含。"""
    text = re.sub(r"\s+", "", str(source or ""))
    if re.search(r"不含运费|运费另计|出厂价", text):
        return "不含运费"
    return "含运费" if re.search(r"含运费|运费在内|包运费|含运", text) else ""


def one_price_sentence(tax: str = "", freight: str = "", ship: bool | None = None) -> str:
    """一口价那一句：「本合同产品单价为含税含运费一口价。」。含不含税照原件，原件没说照本厂资料的价格话术
    （`contract_wording.price_note` 里写着含税就写含税）；含不含运费照原件，原件没说、送货的写含运费。"""
    if not tax:
        from bll.formats.ai_form import _wording

        tax = "含税" if "含税" in str(_wording().get("price_note") or "") else ""
    if freight == "不含运费":
        freight = ""
    elif not freight and ship:
        freight = "含运费"
    return f"{_PRICE_LEAD}{tax}{freight}{ONE_PRICE}。"


def price_choices(source: str, mode: str, template: Path | None = None) -> list[str]:
    """确认窗里「单价说明」那一问的下拉：一口价（送不送货定了只摆一句，没定摆含运费与不含两句）+ 模板原句。"""
    ship = SHIP_MODES.get(str(mode or "").strip())
    tax, freight = tax_said(source), freight_said(source)
    ships = (True, False) if ship is None else (ship,)
    out = list(dict.fromkeys(one_price_sentence(tax, freight, s) for s in ships))
    opened = open_price_sentence(template)
    if opened:
        out.append(opened + "。")
    return out


def price_fixed(source: str) -> dict[str, str]:
    """原件里认得出的说明第 1 条那几样（交给 `values`）：`price_terms` 一口价 / 开口价、`price_tax`、`price_freight`。
    一口价还是开口价没说就不放 `price_terms`（调用方在确认窗里问）。"""
    out = {"price_tax": tax_said(source), "price_freight": freight_said(source)}
    kind = price_terms_in(source)
    if kind:
        out[ASK_PRICE] = kind
    return {k: v for k, v in out.items() if v}


def _price_paragraph(doc):
    from bll.exports_contract import _unique_cells

    for table in doc.tables:
        for row in table.rows:
            for cell in _unique_cells(row):
                for paragraph in cell.paragraphs:
                    if re.match(r"^\s*1\s*、\s*" + _PRICE_LEAD, paragraph.text):
                        return paragraph
    return None


def _apply_price(doc, values: dict, ship: bool | None) -> str:
    """说明第 1 条：给了整句（确认窗里挑的 / 写的）照它写；定了一口价照规矩拼；开口价或没定照模板原句。
    回 "" = 照模板原句（没定的那种由调用方说一句）、否则回印上去的那一句。"""
    from bll.exports_contract import _set_paragraph_text

    paragraph = _price_paragraph(doc)
    if paragraph is None:
        return ""
    text = str(values.get(ASK_PRICE) or "").strip()
    if text == ONE_PRICE:
        text = one_price_sentence(str(values.get("price_tax") or ""), str(values.get("price_freight") or ""), ship)
    elif not text or text == OPEN_PRICE:
        return ""
    if not text.startswith(_PRICE_LEAD):
        text = _PRICE_LEAD + text
    if not text.endswith(("。", ".")):
        text += "。"
    _set_paragraph_text(paragraph, "1、" + text)
    return text


# ---------------------------------------------------------------- docx 操作

def _set_cell_text(cell, text: str) -> None:
    from bll.exports_contract import _set_cell

    _set_cell(cell, text)


def _set_cell_lines(cell, lines: list[str]) -> None:
    """一格写几行：第一段照原格式写第一行，后面每行复制第一段再写。"""
    from bll.exports_contract import _set_paragraph_text

    paragraphs = cell.paragraphs
    first = paragraphs[0]
    for extra in paragraphs[1:]:
        extra._element.getparent().remove(extra._element)  # noqa: SLF001
    _set_paragraph_text(first, lines[0] if lines else "")
    anchor = first._element  # noqa: SLF001
    for line in lines[1:]:
        new_p = copy.deepcopy(first._element)  # noqa: SLF001
        anchor.addnext(new_p)
        anchor = new_p
        from docx.text.paragraph import Paragraph

        _set_paragraph_text(Paragraph(new_p, first._parent), line)  # noqa: SLF001


def _set_vmerge(tc, value: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    pr = tc.get_or_add_tcPr()
    for vm in pr.findall(qn("w:vMerge")):
        pr.remove(vm)
    vm = OxmlElement("w:vMerge")
    if value:
        vm.set(qn("w:val"), value)
    pr.append(vm)


def _fill_table(doc, rows: list[dict], remark: list[str]) -> None:
    from docx.table import _Row

    from bll.exports_contract import _unique_cells

    table = doc.tables[0]
    items = [r for r in table.rows if _unique_cells(r) and _unique_cells(r)[0].text.strip().isdigit()]
    if not items:
        raise ValueError("大合同模板里找不到产品表的明细行（首格应是 1）。")
    template_tr = items[0]._tr  # noqa: SLF001
    for extra in items[1:]:
        table._tbl.remove(extra._tr)  # noqa: SLF001
    trs = [template_tr]
    for _ in range(1, max(1, len(rows))):
        new_tr = copy.deepcopy(template_tr)
        trs[-1].addnext(new_tr)
        trs.append(new_tr)
    for i, tr in enumerate(trs):
        row = _Row(tr, table)
        cells = _unique_cells(row)
        data = rows[i] if i < len(rows) else None
        texts = [str(i + 1) if data else ""] + ([data["config"], data["size"], data["qty"], data["area"],
                                                  data["unit_price"], data["amount"]] if data else [""] * 6)
        for cell, text in zip(cells, texts):
            _set_cell_text(cell, text)
        remark_cell = cells[-1]
        _set_vmerge(remark_cell._tc, "restart" if i == 0 else "")  # noqa: SLF001
        _set_cell_lines(remark_cell, remark if i == 0 else [""])


def _fill_placeholders(doc, values: dict[str, str]) -> list[str]:
    """逐 run 换占位符；被 Word 拆开的段落整段重写（保留第一个 run 的格式）。回空着的键。"""
    from bll.exports_contract import _iter_paragraphs, _set_paragraph_text

    blank: list[str] = []

    def sub(text: str) -> str:
        def repl(m):
            key = m.group(1)
            val = str(values.get(key) or "")
            if not val:
                blank.append(key)
                return _BODY_BLANK if key in _BODY_BLANK_KEYS else ""
            return val
        return _PLACEHOLDER_RE.sub(repl, text)

    for paragraph in _iter_paragraphs(doc):
        if "{{" not in paragraph.text:
            continue
        done = False
        for run in paragraph.runs:
            if "{{" in run.text and _PLACEHOLDER_RE.search(run.text):
                run.text = sub(run.text)
                done = True
        if not done or _PLACEHOLDER_RE.search(paragraph.text):
            _set_paragraph_text(paragraph, sub(paragraph.text))
    return blank


def _remove_paragraph(paragraph) -> None:
    element = paragraph._element  # noqa: SLF001
    element.getparent().remove(element)


def _apply_delivery(doc, ship: bool | None) -> None:
    """送货留方式 2、自提留方式 1，标题后面那句「(选择以下其中一种…)」一并删掉；没定两条都留着。"""
    if ship is None:
        return
    from bll.exports_contract import _set_paragraph_text

    for paragraph in list(doc.paragraphs):
        text = paragraph.text.strip()
        if text.startswith("二、产品运输交货服务"):
            _set_paragraph_text(paragraph, re.sub(r"\s*[(（]选择以下其中一种.*?[)）]\s*$", "", paragraph.text))
        elif re.match(r"^√?\s*方式1", text) and ship:
            _remove_paragraph(paragraph)
        elif re.match(r"^√?\s*方式\s*2", text) and not ship:
            _remove_paragraph(paragraph)


def _apply_packing(doc, kind: str, extra: str) -> None:
    """包装方式那一行：勾了的那一项留着、另一项删掉；附带的说明写在后面括号里。没勾（纸箱这类）两项都留、说明照写。"""
    from bll.exports_contract import _set_paragraph_text, _unique_cells

    for row in doc.tables[0].rows:
        cells = _unique_cells(row)
        if len(cells) != 1 or not cells[0].text.strip().startswith("包装方式"):
            continue
        paragraph = cells[0].paragraphs[0]
        tail = f"（{extra}）" if extra else ""
        if kind == "铁架裸片":
            text = "包装方式：√铁架裸片包装" + tail
        elif kind == "木箱":
            text = "包装方式：√木箱包装" + tail
        else:
            text = paragraph.text.rstrip() + tail
        _set_paragraph_text(paragraph, text)
        return


# ---------------------------------------------------------------- 值

def _date_parts(text) -> tuple[str, str, str, str]:
    from bll import dates

    got = dates.parse(str(text or ""), two_digit_year=True)
    if got is None:
        return "", "", "", ""
    return (f"{got.year % 100:02d}", f"{got.month:02d}", f"{got.day:02d}",
            f"{got.year}年{got.month:02d}月{got.day:02d}日")


def _signers(text: str) -> list[str]:
    names = [p.strip() for p in re.split(r"[、，,/／;；]|或|和|及", str(text or "")) if p.strip()]
    return names[:2]


def _days(text: str) -> str:
    """「15」「15天」「15 天」→「15」；写的不是一个天数就照原样（不猜）。"""
    got = re.fullmatch(r"\s*(\d{1,3})\s*(?:个)?(?:工作)?天?\s*", str(text or ""))
    return got.group(1) if got else str(text or "").strip()


def build_values(data: dict, values: dict) -> tuple[dict[str, str], list[str], str]:
    """取数结果 + 表单值 → 模板占位符的值。回 (值, 缺项, 定金那句说明)。"""
    from bll.exports_piece_sheet import text_of

    v = {k: text_of(values.get(k)) for k in values or {}}
    missing: list[str] = []
    yy, mm, dd, signed = _date_parts(v.get("sign_date") or data.get("order_date"))
    total = data.get("total_amount")
    vat, net = split_vat(total, vat_percent())
    deposit = data.get("deposit")
    deposit_said = ""
    if _dec(deposit) is None or _dec(deposit) <= 0:
        from bll.exports_contract_xls import default_deposit

        deposit, deposit_said = default_deposit(total, data)
    mode = v.get("delivery_mode", "")
    ship = SHIP_MODES.get(mode)
    signers = _signers(v.get("order_signer", ""))
    receiver = v.get("receiver", "")
    acceptor = v.get("acceptor", "")
    out = {
        "sign_yy": yy, "sign_month": mm, "sign_day": dd, "sign_date": signed,
        "contract_no": text_of(data.get("contract_no")),
        "customer": v.get("customer") or text_of(data.get("customer")),
        "site_address": v.get("site_address", ""),
        "project_name": v.get("project_name") or text_of(data.get("project_name")),
        "total_amount": _money(total), "vat_amount": vat, "net_amount": net,
        "amount_upper": upper_slots(total),
        "mode_no": "2" if ship else ("1" if ship is False else ""),
        "pickup_ship": "√" if ship else "", "pickup_self": "√" if ship is False else "",
        "delivery_address": v.get("delivery_address", ""),
        "receiver": f"接货人/联系电话：{receiver}。" if receiver else "",
        "lead_days": _days(v.get("lead_days", "")),
        "deposit_days": _days(v.get("deposit_days", "")),
        "deposit_wan": _wan(deposit),
        "payment_terms": v.get("payment_terms", ""),
        "order_signer": ("由" + "或".join(signers)) if signers else "",
        "acceptor": acceptor or "（                ）或（          ）",
        "customer_rep": v.get("customer_rep", ""),
        "customer_address": v.get("customer_address", ""),
        "customer_bank": v.get("customer_bank", ""),
        "customer_bank_account": v.get("customer_bank_account", ""),
        "customer_tel": v.get("customer_tel", ""),
    }
    # 乙方（本厂）那几格只认本厂资料（同 `exports_contract.build_values`）
    out.update(company.template_values())
    if ship is None:
        missing.append(f"提货方式（写的是「{mode}」，方式 1 / 方式 2 都留着、都没勾）" if mode
                       else "提货方式（方式 1 / 方式 2 都留着、都没勾）")
    return out, missing, deposit_said


# ---------------------------------------------------------------- 入口

_LABELS = {
    "contract_no": "订单号", "customer": "定作方", "site_address": "工地地址", "project_name": "项目名称",
    "delivery_address": "送货地点", "lead_days": "生产工期", "deposit_days": "定金几天内付", "deposit_wan": "定金",
    "payment_terms": "付款方式", "total_amount": "合计", "customer_rep": "甲方代表人", "customer_address": "甲方地址",
    "customer_bank": "甲方开户银行", "customer_bank_account": "甲方账号", "customer_tel": "甲方电话",
    "sign_yy": "签订日期",
}


def render_big_contract(data: dict, values: dict, *, out_path: str | Path | None = None,
                        missing: list[str] | None = None, allow_empty: bool = False) -> tuple[Path, list[str], str]:
    """把一份「取数结果」渲成大合同 docx。**不碰数据库、不登记档案。**回 (文件路径, 缺项, 说明)。

    `data` / `values` 的形状同 `exports_contract_xls.render_contract_sheet`（`ai_form.fill_doc_form` 填出来的那一份）；
    `values` 里另认 `delivery_mode`（乙方送货 / 甲方自提）、`price_terms`（说明第 1 条：一口价 / 开口价 / 整句）与
    `price_tax` / `price_freight`（原件说的含不含税、含不含运费，`price_fixed`）、`receiver`、`order_signer`、`acceptor`。
    带价文书：没有看价权限抛 PermissionError；找不到模板、没有明细（`allow_empty` 关着）抛 ValueError。"""
    from bll.exports_contract import _wipe_doc_properties, require_price_permission
    require_price_permission()
    missing = list(missing or [])
    template = find_template()
    if template is None:
        raise ValueError(f"找不到合同模板「{TEMPLATE_NAME}」：仓库 templates/ 或数据盘 templates/ 里都没有。")
    try:
        from docx import Document
    except ImportError as exc:
        raise ValueError("这台机器缺少 python-docx，出不了 Word 版合同。") from exc

    values = dict(values or {})
    rows = product_rows(data)
    if not rows:
        if not allow_empty:
            raise ValueError("这一单既没有逐片明细、也没有合同价档，出不了大合同的产品表。")
        missing.append("没有逐片明细，产品表是空的。")
    filled, said, deposit_said = build_values(data, values)
    missing.extend(said)
    remark, pack_kind, pack_extra = remark_and_packing(
        str(values.get("requirements") or data.get("requirements") or ""))

    doc = Document(str(template))
    # 本厂 logo：配了换成这家公司的，没配整个拿掉（2026-11-15，模板里只有一张打着记号的空白占位图）
    company_logo.apply(doc)
    _fill_table(doc, rows, remark)
    blank = _fill_placeholders(doc, filled)
    ship = SHIP_MODES.get(str(values.get("delivery_mode") or "").strip())
    _apply_delivery(doc, ship)
    _apply_packing(doc, pack_kind, pack_extra)
    if not _apply_price(doc, values, ship) and str(values.get(ASK_PRICE) or "").strip() != OPEN_PRICE:
        missing.append("单价说明（一口价还是开口价没定，说明第 1 条照模板原句）")

    if data.get("total_amount") is None and rows:
        missing.append("合计与大写（有明细行没有价，合计不给）")
    blank_labels: list[str] = []
    company_filled = company.Filled()
    for key in blank:
        if company.is_company_key(key):
            company_filled.missing.append(company.TEMPLATE_KEYS.get(key, (key, key))[1])
            continue
        if key == "delivery_address" and ship is not True:
            continue
        label = _LABELS.get(key)
        if label and label not in blank_labels:
            blank_labels.append(label)
    if blank_labels:
        missing.append("合同上空着的：" + "、".join(blank_labels))
    note_company = company_filled.note()
    if note_company:
        missing.append(note_company)

    if out_path is None:
        # 缺省产物名：日期 + 客户 + 项目 + 「合同」（`exports.doc_file_name`，2026-11-05）
        out_path = _exports.doc_file_name("合同", filled.get("customer") or "", filled.get("project_name") or "",
                                          suffix=".docx", order_no=filled.get("contract_no") or "")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    _wipe_doc_properties(doc)
    doc.save(str(out))
    _stamp_reading(out, rows, filled, ship, tiers=bool(data.get("contract_items")),
                   extras=len(data.get("contract_extras") or []))

    n_items = len(data.get("items") or []) if not data.get("contract_items") else len(data["contract_items"])
    note = f"已按模板「{template.name}」生成，产品表 {len(rows)} 行"
    if not rows:
        note = f"已按模板「{template.name}」生成，产品表是空的"
    elif data.get("contract_items"):
        note += f"（照合同原件的 {n_items} 个价档）"
    note += "。"
    if deposit_said:
        note += deposit_said
    return out, missing, note
