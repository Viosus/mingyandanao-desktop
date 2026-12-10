"""「导出订单」= 按客户的《工程玻璃定作加工合同》原版 Word 出订单文书（2026-09-05 用户第 3 条）。

拍板
----
「出的订单就是要和大合同的格式一模一样，合同上没有的东西也要问，但是不是强制性的回答。」
- 版式 = templates/工程玻璃定作加工合同.docx（由 tools/make_contract_template.py 从
  docs/大合同模版.docx 生成，只把画线空白换成 `{{键}}`，其余一字不动）。现场要改条款就把改好的
  模板放到 `<data_root>/templates/` 同名文件，优先用现场的。
- 合同上有的项（定作方、项目、交货方式、交期、定金、付款方式、签字人、验收人、
  甲方地址 / 开户行 / 账号 / 电话）由表单（config/forms.yaml 的 contract）问；**「合同编号」那一格印这一单的
  订单号**（2026-10-23 只用订单号，用户拍板：取 `orders.order_no`，没有就空着；表单上那一格只读，填的不采信）；**合同上没有的**
  下单信息（磨边、钢化、马克、胶片、中空铝条、充气、飞边、包装、返利……取自 docs/下单信息表.docx）
  也问，但**不是必填**；答了的附成合同后面一页「下单信息表」（合同第五条：订单是合同不可分割
  的组成部分），没答的一律不出现，不写「未提供」进正式文书。
- 产品表按大合同的口径**按配置汇总**（配置 / 尺寸范围 / 面积 / 单价 / 总价 / 备注），不逐片列；
  明细行多于模板的 7 行就复制表行。价格没有就空着并进缺项（铁律 3）；合计与大写只在全部有价时写。
- **产品表两个来源**（2026-09-06 用户：「导出订单的明细在 docs 里的合同模板和大合同模板里面有」）：
  有料单就把逐片明细并成配置行（`group_items`）；没有料单就用合同里那张价表（`contract_rows`，
  取数在 `exports_order.contract_price_items`）——真实签回的加工承揽合同里，表体本来就是
  「产品名称 + X 米以内具体尺寸见料单 + 面积 / 单价 / 金额」，与大合同产品表同一个粒度。
- 价格敏感：账号没看价权限抛 PermissionError（口径同带价料单）。
- 生成后登记为交付物（doc_kind='export'，挂 order_id）。
- **不改模板里任何条款文字**；「二、产品运输交货服务」的方式 1/2 按选择保留一条、删掉另一条，
  没选就两条都留（原版就是这样）。
"""

from __future__ import annotations

import copy
import re
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from bll import exports as _exports
from bll import company, company_logo
from bll.exports_order import collect_order_sheet, zh_date
from bll.numfmt import fmt_num

TEMPLATE_NAME = "工程玻璃定作加工合同.docx"
_ROOT = Path(__file__).resolve().parents[1]
_PLACEHOLDER_RE = re.compile(r"\{\{\s*([\w.]+)\s*\}\}")
#: 值缺失时占位符换成的空白（保留画线的观感）
_BLANK = "　　　　"
_FONT = "宋体"

#: 合同表单里「合同上没有的」选填项：键 → 中文标签（附件页按这个顺序印）
OPTIONAL_LABELS: tuple[tuple[str, str], ...] = (
    ("rebate", "是否有返利"),
    ("shape", "形状"),
    ("edge", "磨边"),
    ("cnc", "钻铣/加工中心"),
    ("temper", "钢化"),
    ("mark", "马克"),
    ("mark_position", "马克位置"),
    ("pvb", "胶片类型"),
    ("spacer", "中空铝条"),
    ("gas", "充气"),
    ("fly_edge", "飞边"),
    ("packaging", "包装"),
    ("order_note", "其他说明"),
)


# ---------------------------------------------------------------- 模板

def bundled_templates_dir() -> Path:
    return _ROOT / "templates"


def find_template(name: str = TEMPLATE_NAME) -> Path | None:
    """现场模板（<data_root>/templates/）优先，其次仓库 / 安装包自带的。"""
    from bll.exports_docx import templates_dir

    for base in (templates_dir(), bundled_templates_dir()):
        p = base / name
        if p.is_file():
            return p
    return None


# ---------------------------------------------------------------- 金额大写

_DIGITS = "零壹贰叁肆伍陆柒捌玖"
_UNITS = ("", "拾", "佰", "仟")
_BIG = ("", "万", "亿", "万亿")


def _int_upper(n: int) -> str:
    if n == 0:
        return "零"
    chunks: list[int] = []
    while n > 0:
        chunks.append(n % 10000)
        n //= 10000
    parts: list[str] = []
    for i, chunk in enumerate(chunks):          # i=0 是最低的四位
        if chunk == 0:
            parts.insert(0, "")
            continue
        text = _chunk_upper(chunk) + _BIG[i]
        if i < len(chunks) - 1 and chunk < 1000:
            text = "零" + text                  # 上面还有更高位且本段首位是零：壹拾万零壹元
        parts.insert(0, text)
    text = "".join(parts)
    while "零零" in text:
        text = text.replace("零零", "零")
    return text.strip("零") or "零"


def _chunk_upper(n: int) -> str:
    out = ""
    zero = False
    for i in range(3, -1, -1):
        d = (n // (10 ** i)) % 10
        if d:
            if zero:
                out += "零"
            out += _DIGITS[d] + _UNITS[i]
            zero = False
        elif out:
            zero = True
    return out


def cn_upper(amount) -> str:
    """人民币大写：1234.5 → 壹仟贰佰叁拾肆元伍角整。None / 非数字返回空串（不编）。"""
    try:
        value = round(float(amount), 2)
    except (TypeError, ValueError):
        return ""
    if value < 0:
        return "负" + cn_upper(-value)
    yuan = int(value)
    cents = int(round((value - yuan) * 100))
    jiao, fen = divmod(cents, 10)
    text = _int_upper(yuan) + "元"
    if jiao == 0 and fen == 0:
        return text + "整"
    if jiao:
        text += _DIGITS[jiao] + "角"
    elif fen:
        text += "零"
    if fen:
        text += _DIGITS[fen] + "分"
    else:
        text += "整"
    return text


# ---------------------------------------------------------------- 取数：按配置汇总

def _fmt(value, digits: int = 2) -> str:
    """Word 合同上的数：缺值空着，小数最多 `digits` 位（缺省 2 位）、整数不拖 `.0`。

    写法收进 `bll/numfmt.fmt_num`（2026-10-04，这一波收成的那一份）；这里只留「合同上 2 位、缺值空着」
    的口径。nan / inf 同样空着（原先印成「nan」）。
    """
    if value is None or value == "":
        return ""
    return fmt_num(value, digits)


def _size_text(ws: list[float], hs: list[float]) -> str:
    def rng(vals: list[float]) -> str:
        if not vals:
            return "?"
        lo, hi = min(vals), max(vals)
        return _fmt(lo, 1) if lo == hi else f"{_fmt(lo, 1)}~{_fmt(hi, 1)}"
    if not ws and not hs:
        return ""
    return f"{rng(ws)}×{rng(hs)}"


def contract_rows(data: dict) -> list[dict]:
    """合同价档 → 大合同产品表的行（2026-09-06：没有料单时的来源，见 exports_order）。

    价档本来就是「配置 + 尺寸档」粒度，**不再过 group_items**（那是把逐片明细并起来用的）。
    附加计费行（粘附框按米、切边按个）也要占一行，否则产品表加起来对不上合同的合计；
    但它们的单价单位是「元/米」「元/个」而不是「元/M2」，**不往单价列塞**——那一列的表头
    写死是「产品单价(元/M2)」，塞进去就是让人按面积单价去核，会核错。单价与数量写进备注列。
    """
    rows: list[dict] = []
    for r in data.get("contract_items") or []:
        rows.append({
            "config": r.get("config") or "",
            "size": r.get("size_tier") or "",
            "area": _fmt(r.get("area_m2")),
            "unit_price": _fmt(r.get("unit_price")),
            "amount": _fmt(r.get("amount")),
            "remark": "",
        })
    return rows + extra_rows(data)


def extra_rows(data: dict) -> list[dict]:
    """合同上的附加计费行（粘附框按米、切边按个）→ 大合同产品表的行。单价写进备注列，理由见 `contract_rows`。"""
    rows: list[dict] = []
    for r in data.get("contract_extras") or []:
        unit = r.get("unit") or ""
        price = _fmt(r.get("unit_price"))
        note = f"{price} 元/{unit}" if price and unit else (f"{price} 元" if price else "")
        rows.append({
            "config": r.get("name") or "", "size": "", "area": "",
            "unit_price": "", "amount": _fmt(r.get("amount")),
            "remark": ("按" + unit + "计价；" if unit else "") + note,
        })
    return rows


def product_rows(data: dict) -> list[dict]:
    """大合同产品表摆哪几行。**判据只此一处**（2026-09-28 用户「接单页那个也修」）：

    - 取数给了 `contract_items`（签过字的合同价档要印：没有料单，或逐片金额与合同对不上）→ 照价档印；
    - 否则有逐片就按「配置 + 单价」并行，**再补上合同原件的附加计费行**——不补的话产品表加起来
      少了粘附框、切边那几笔，对不上印在下面的合同合计；
    - 什么都没有 → 空。
    """
    if data.get("contract_items"):
        return contract_rows(data)
    grouped = group_items(data.get("items") or [])
    return grouped + extra_rows(data) if grouped else contract_rows(data)


def group_items(items: list[dict]) -> list[dict]:
    """逐片明细 → 大合同的行（同配置同单价并一行）。"""
    groups: dict[tuple[str, object], dict] = {}
    for it in items:
        key = (it.get("product_config") or "", it.get("unit_price"))
        g = groups.setdefault(key, {"config": key[0], "unit_price": key[1], "area": 0.0,
                                    "amount": 0.0, "qty": 0, "ws": [], "hs": [],
                                    "area_missing": 0, "amount_missing": 0, "remarks": []})
        if it.get("area_m2") is not None:
            g["area"] += float(it["area_m2"])
        else:
            g["area_missing"] += 1
        if it.get("amount") is not None:
            g["amount"] += float(it["amount"])
        else:
            g["amount_missing"] += 1
        if it.get("qty") is not None:
            g["qty"] += int(float(it["qty"]))
        if it.get("width_mm") is not None:
            g["ws"].append(float(it["width_mm"]))
        if it.get("height_mm") is not None:
            g["hs"].append(float(it["height_mm"]))
        if str(it.get("remark") or "").strip():
            g["remarks"].append(str(it["remark"]).strip())
    rows = []
    for g in groups.values():
        remark_bits = [f"共 {g['qty']} 片"] if g["qty"] else []
        seen: list[str] = []
        for r in g["remarks"]:
            if r not in seen:
                seen.append(r)
        remark_bits.extend(seen[:3])
        rows.append({
            "config": g["config"],
            "size": _size_text(g["ws"], g["hs"]),
            "area": "" if g["area_missing"] else _fmt(round(g["area"], 2)),
            "unit_price": _fmt(g["unit_price"]),
            "amount": "" if (g["amount_missing"] or g["unit_price"] is None) else _fmt(round(g["amount"], 2)),
            "remark": "；".join(remark_bits),
        })
    return rows


# ---------------------------------------------------------------- 值

def _wan(value) -> str:
    """定金填的是元还是万元都认：≥ 1000 视为元、换算成万元；否则按万元原样。"""
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        f = float(text.replace("万元", "").replace("万", "").replace("元", ""))
    except ValueError:
        return text
    if "万" in text:
        return _fmt(f, 4)
    if f >= 1000:
        return _fmt(round(f / 10000, 4), 4)
    return _fmt(f, 4)


def build_values(data: dict, values: dict) -> dict[str, str]:
    """表单值 + 取数结果 → 模板占位符的值。"""
    v = {k: str(values.get(k) or "").strip() for k in values or {}}
    sign = v.get("sign_date") or data.get("order_date") or ""
    m = re.match(r"^(\d{4})-(\d{1,2})-(\d{1,2})", sign)
    out = {
        "sign_yy": m.group(1)[2:] if m else "",
        "sign_month": f"{int(m.group(2)):02d}" if m else "",
        "sign_day": f"{int(m.group(3)):02d}" if m else "",
        # 「合同编号」那一格 = 这一单的订单号（取数时已放进 data，2026-10-23）；表单上填的不采信
        "contract_no": str(data.get("contract_no") or "").strip(),
        "customer": v.get("customer") or data.get("customer") or "",
        "project_name": v.get("project_name") or data.get("project_name") or "",
        "delivery_address": v.get("delivery_address", ""),
        "delivery_date": v.get("delivery_date") or zh_date(data.get("delivery_date"), blank=""),
        "deposit_days": v.get("deposit_days", ""),
        "deposit_wan": _wan(v.get("deposit_wan", "")),
        "payment_terms": v.get("payment_terms", ""),
        "order_signer": v.get("order_signer", ""),
        "acceptor": v.get("acceptor", ""),
        "customer_rep": v.get("customer_rep", ""),
        "customer_address": v.get("customer_address", ""),
        "customer_bank": v.get("customer_bank", ""),
        "customer_bank_account": v.get("customer_bank_account", ""),
        "customer_tel": v.get("customer_tel", ""),
    }
    # 乙方（本厂）那几格：厂名、地址、电话、开户银行、账号——取本厂资料，按公司下发
    # （2026-09-28，见 bll/company.py）。**只认本厂资料**，表单或模型给的同名键一律不采信。
    out.update(company.template_values())
    if out["delivery_date"] and re.match(r"^\d{4}-\d{1,2}-\d{1,2}$", out["delivery_date"]):
        out["delivery_date"] = zh_date(out["delivery_date"], blank="")
    return out


# ---------------------------------------------------------------- docx 操作

def _set_paragraph_text(paragraph, text: str) -> None:
    """整段重写但保留第一个 run 的格式。"""
    if not paragraph.runs:
        paragraph.add_run(text)
        return
    paragraph.runs[0].text = text
    for run in paragraph.runs[1:]:
        run.text = ""


def _iter_paragraphs(doc):
    yield from doc.paragraphs
    for table in doc.tables:
        for row in table.rows:
            for cell in _unique_cells(row):
                yield from cell.paragraphs


def _unique_cells(row) -> list:
    """一行**自己的**格子（按 XML 里的 w:tc 逐个取）。

    不能用 row.cells：横向合并的格会重复出现；**纵向合并（vMerge）的续格会被 python-docx
    指回上面那个起始格**——原版产品表的「产品结构配置」列就是整列纵向合并的，逐行写会把
    同一格反复覆盖（2026-09-05 踩过）。
    """
    from docx.table import _Cell

    return [_Cell(tc, row.table) for tc in row._tr.tc_lst]  # noqa: SLF001


def _unmerge_vertical(row) -> None:
    """去掉这一行各格的纵向合并标记：产品表每种配置一行，各行要有自己的格。"""
    from docx.oxml.ns import qn

    for tc in row._tr.tc_lst:  # noqa: SLF001
        tc_pr = tc.tcPr
        if tc_pr is None:
            continue
        for vm in tc_pr.findall(qn("w:vMerge")):
            tc_pr.remove(vm)


def fill_placeholders(doc, values: dict[str, str]) -> tuple[list[str], list[str]]:
    """逐 run 替换占位符（模板生成时占位符落在单个 run 里；被 Word 拆开的段落退回整段重写）。
    返回 (填了的键, 空着的键)。空值换成空白，不留 `{{}}`。"""
    filled: list[str] = []
    blank: list[str] = []

    def sub(text: str) -> str:
        def repl(m):
            key = m.group(1)
            val = str(values.get(key) or "")
            (filled if val else blank).append(key)
            return val if val else _BLANK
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
    return filled, blank


#: 交货方式 → 保留哪一条（True = 保留方式2「乙方送货」，False = 保留方式1「甲方自提」）。
#: 只认这三个**表单选项里写着的**词；别的一律不认（见 _apply_delivery_mode）。
_DELIVERY_MODES = {"甲方自提": False, "工厂装柜": False, "乙方送货": True}


def _apply_delivery_mode(doc, mode: str) -> bool:
    """按交货方式删掉没选中的那一条。返回**认不认得这个值**。

    2026-09-08 修：原先是 `keep_two = mode == "乙方送货"`，即**除了「乙方送货」之外
    的任何值都当成甲方自提**，静默删掉方式2。这一格是可自己敲的下拉，合同上读出来的
    「提货方式」也直接往里填（`readout.contract_values`），真实合同的选项里就有
    「代办运输」——那本该是乙方送货，却会被静默印成「甲方自提，乙方负责装货」。
    正式合同上印错运输责任，比空着严重得多（铁律 1：违规如实呈现并拦截，不猜）。

    现在：认得的按表删，**认不得的两条都留着**并由调用方如实列进缺项，交人工定。
    """
    mode = (mode or "").strip()
    if mode not in _DELIVERY_MODES:
        return False
    keep_two = _DELIVERY_MODES[mode]
    for paragraph in list(doc.paragraphs):
        text = paragraph.text.strip()
        if text.startswith("二、产品运输交货服务"):
            _set_paragraph_text(paragraph, "二、产品运输交货服务：")
        elif text.startswith("方式1") and keep_two:
            paragraph._element.getparent().remove(paragraph._element)  # noqa: SLF001
        elif text.startswith("方式2") and not keep_two:
            paragraph._element.getparent().remove(paragraph._element)  # noqa: SLF001
    return True


def _set_cell(cell, text: str) -> None:
    paragraphs = cell.paragraphs
    if not paragraphs:
        cell.text = text
        return
    _set_paragraph_text(paragraphs[0], text)
    for p in paragraphs[1:]:
        _set_paragraph_text(p, "")


def _fill_table(doc, rows: list[dict], total_amount, packaging: str) -> None:
    table = doc.tables[0]
    item_rows = [r for r in table.rows if _unique_cells(r) and _unique_cells(r)[0].text.strip().isdigit()]
    if not item_rows:
        raise ValueError("合同模板里找不到产品表的明细行（首格应是 1、2、3…）。")
    for row in item_rows:
        _unmerge_vertical(row)
    while len(item_rows) < len(rows):
        last = item_rows[-1]
        new_tr = copy.deepcopy(last._tr)  # noqa: SLF001
        last._tr.addnext(new_tr)  # noqa: SLF001
        from docx.table import _Row

        item_rows.append(_Row(new_tr, table))
    for i, row in enumerate(item_rows):
        cells = _unique_cells(row)
        data = rows[i] if i < len(rows) else None
        texts = [str(i + 1)] + ([data["config"], data["size"], data["area"], data["unit_price"],
                                 data["amount"], data["remark"]] if data else [""] * 6)
        for cell, text in zip(cells, texts):
            _set_cell(cell, text)
    for row in table.rows:
        cells = _unique_cells(row)
        if not cells:
            continue
        head = cells[0].text.strip()
        if head.startswith("合计(人民币)") or head.startswith("合计（人民币）"):
            if total_amount is not None:
                _set_cell(cells[0], f"合计(人民币)：{_fmt(round(float(total_amount), 2))} 元")
        elif head.startswith("大写"):
            if total_amount is not None:
                _set_cell(cells[0], f"大写:{cn_upper(total_amount)}")
        elif head.startswith("包装方式") and packaging:
            _set_cell(cells[0], f"包装方式：{packaging}")


def _set_cjk(run, size_pt: float | None = None, bold: bool | None = None) -> None:
    from bll.exports_docx import _set_cjk_font

    _set_cjk_font(run, _FONT)
    if size_pt is not None:
        from docx.shared import Pt

        run.font.size = Pt(size_pt)
    if bold is not None:
        run.bold = bold


def _append_order_sheet(doc, data: dict, values: dict) -> int:
    """附件页「下单信息表」：只印答了的项；一项都没答就不加页。返回印了几项。"""
    from docx.enum.text import WD_ALIGN_PARAGRAPH

    lines: list[tuple[str, str]] = []
    for key, label in OPTIONAL_LABELS:
        text = str(values.get(key) or "").strip()
        if text:
            lines.append((label, text))
    requirements = str(values.get("requirements") or data.get("requirements") or "").strip()
    if not lines and not requirements:
        return 0
    doc.add_page_break()
    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    _set_cjk(title.add_run("下单信息表（合同附件）"), 16, True)
    head = [("下单日期", zh_date(values.get("sign_date") or data.get("order_date"), blank="")),
            ("客户信息", "　".join(x for x in (data.get("customer"), data.get("project_name"),
                                              values.get("customer_tel")) if x)),
            ("订单号", str(data.get("contract_no") or "").strip())]
    for label, text in [*head, *lines]:
        if not text:
            continue
        p = doc.add_paragraph()
        _set_cjk(p.add_run(f"{label}："), 12, True)
        _set_cjk(p.add_run(text), 12)
    p = doc.add_paragraph()
    _set_cjk(p.add_run("产品明细："), 12, True)
    _set_cjk(p.add_run("见合同第一条产品表；逐片尺寸与编号以双方确认的料单为准。"), 12)
    if requirements:
        p = doc.add_paragraph()
        _set_cjk(p.add_run("加工要求："), 12, True)
        for i, line in enumerate(requirements.splitlines()):
            q = doc.add_paragraph() if i else p
            _set_cjk(q.add_run(line), 12)
    return len(lines) + (1 if requirements else 0)


# ---------------------------------------------------------------- 入口

def _wipe_doc_properties(doc) -> None:
    """把文档属性里那几格人名 / 公司 / 时间抹掉再存（2026-09-23 放行前审查出来的）。

    `templates/工程玻璃定作加工合同.docx` 是从 `docs/大合同模版.docx` 生成的，
    python-docx 打开模板、填完占位符直接另存，`docProps/core.xml` 一个字节不动
    ——于是**当初把模版发过来的那台机器上的真人名字，原样印进每一份发给客户的合同**
    （实跑验过：另存出来的文书 `last_modified_by` 仍是那个人，`last_printed` 是 2020 年）。
    客户右键「属性 - 详细信息」就看得到，对着要签章的文书，这一栏比什么都难看。

    **落地这一处必须自己兜住**，不能只靠重新生成模板：模板将来被谁换过一次
    （现场可以把改好的同名文件放进数据盘的 `templates/`），出去的文书仍然要干净。
    只抹属性，正文与版式一个字不动。
    """
    try:
        cp = doc.core_properties
    except Exception:  # noqa: BLE001 - 抹不掉属性不该让一份合同出不来
        return
    for name in ("author", "last_modified_by", "title", "subject", "comments",
                 "category", "keywords"):
        try:
            setattr(cp, name, "")
        except (AttributeError, ValueError, TypeError):
            pass
    # 日期那几格 python-docx 的 setter 不收 None（它按 datetime 写元素），
    # 只能把 XML 里那个节点整个摘掉——实测 `cp.last_printed = None` 不报错也不生效，
    # 存出来的文书里 2020 年那个打印时间照旧在
    try:
        element = cp._element  # noqa: SLF001 - 没有公开入口能删这几个节点
        for child in list(element):
            tag = str(getattr(child, "tag", ""))
            if tag.rsplit("}", 1)[-1] in ("lastPrinted", "created", "modified"):
                element.remove(child)
    except Exception:  # noqa: BLE001 - 删不掉不该让一份合同出不来
        pass
    try:
        cp.revision = 1
    except (AttributeError, ValueError, TypeError):
        pass


#: 「不带价」的那一趟（`price_free`）：只给资源页的合同预览用（2026-11-04，`bll/inbox/doc_preview.py`）
_PRICE_FREE: ContextVar = ContextVar("exports_price_free", default=False)


@contextmanager
def price_free():
    """在这一段里渲染的单据**已经由调用方把单价、金额、合计、定金全拿掉了**，看价闸门放行。

    只有一个调用方：`bll/inbox/doc_preview.build` 给没有看价权限的账号摆预览时（它先 `strip_prices`、再进这一段）。
    别的地方别用它——闸门守的是「带价文书不落到没有看价权限的人手里」，进这一段之前价钱必须已经不在数据里了。"""
    token = _PRICE_FREE.set(True)
    try:
        yield
    finally:
        _PRICE_FREE.reset(token)


def require_price_permission() -> None:
    """带价文书落地前的看价权限闸门。没有权限 / 判不出权限都抛 PermissionError（中文）。

    **判不出权限也抛**（2026-09-13 修）：原先 `except ImportError: allowed = True`，
    等于导入链一坏就把带价合同放出去。判不出是「缺值」不是「无限制」（铁律 3），
    口径与 `bll/ai/tools.price_allowed`、`activity/deliver_activity._sync_price_permission` 一致。

    两种版式（Word 大合同 / Excel 加工承揽合同）共用这一道闸门，别各写各的。
    """
    if _PRICE_FREE.get():
        return
    try:
        from bll.auth.service import can_see_price

        allowed = can_see_price()
    except Exception as exc:  # noqa: BLE001 - 判不出权限一律按没有权限
        import sys

        print(f"[exports_contract] 看价权限判定失败: {exc!r}", file=sys.stderr, flush=True)
        # 2026-09-28 铁律 12：只说原因，「请联系管理员检查安装是否完整」那句下一步删了
        raise PermissionError("判不出当前账号有没有看价权限（权限模块没加载起来），"
                              "带单价和金额的订单文书先不生成。") from exc
    if not allowed:
        raise PermissionError("当前账号没有查看价格的权限，导不了带单价和金额的订单文书。")


def render_contract_docx(conn: sqlite3.Connection, order_id: int, values: dict, *,
                         out_path: str | Path | None = None) -> tuple[Path, list[str], str]:
    """出合同版订单文书（大合同版式，Word）。返回 (文件路径, 缺项中文列表, 说明)。

    带价文书：账号没有看价权限抛 PermissionError（中文）；数据问题抛 ValueError；写盘失败抛 OSError。
    逐片明细的《加工承揽合同》是另一种版式，在 `bll/exports_contract_xls.py`（2026-09-14）。
    """
    require_price_permission()

    template = find_template()
    if template is None:
        raise ValueError(f"找不到合同模板「{TEMPLATE_NAME}」：仓库 templates/ 或数据盘 templates/ 里都没有。")
    try:
        from docx import Document
    except ImportError as exc:
        raise ValueError("这台机器缺少 python-docx，出不了 Word 版订单文书。") from exc

    data, missing = collect_order_sheet(conn, order_id)
    values = dict(values or {})
    filled_values = build_values(data, values)
    deposit_said = ""
    if not filled_values.get("deposit_wan"):
        # 表单没填定金：按本厂资料补一笔缺省定金（2026-10-20，判据只在 exports_contract_xls.default_deposit 一处）。
        # 这张模板上定金那一格是万元；取整到千元以下的数也照换算（0.023 万元），别拿 `_wan` 猜它是元还是万元
        from bll.exports_contract_xls import default_deposit

        got, deposit_said = default_deposit(data.get("total_amount"), data)
        if got is not None:
            filled_values["deposit_wan"] = _fmt(round(got / 10000, 4), 4)

    doc = Document(str(template))
    # 本厂 logo：配了换成这家公司的，没配整个拿掉（2026-11-15，模板里只有一张打着记号的空白占位图）
    company_logo.apply(doc)
    _filled, blank = fill_placeholders(doc, filled_values)
    mode_raw = str(values.get("delivery_mode") or "").strip()
    if not _apply_delivery_mode(doc, mode_raw):
        if mode_raw:
            # 认不得的写法（合同上读来的「代办运输」之类）：不替人猜它是哪一种
            # 铁律 12：只说结果（两条都留着）与原因，「请手工删掉一条」删了
            missing.append(f"交货方式写的是「{mode_raw}」，不是「"
                           + "」「".join(_DELIVERY_MODES)
                           + "」中的一种，没法判断该留哪条；方式 1 / 方式 2 都留在合同里")
        else:
            missing.append("交货方式（方式 1 / 方式 2 都留在合同里）")
    # 产品表来源：有料单用料单（逐片并成配置行），没有料单用合同价档（本来就是配置行）
    rows = product_rows(data)
    _fill_table(doc, rows, data.get("total_amount"), str(values.get("packaging") or ""))
    if data.get("total_amount") is None and rows:
        missing.append("合计与大写（有明细行没有价，合计不给）")
    n_optional = _append_order_sheet(doc, data, values)

    labels = {
        "contract_no": "订单号", "customer": "定作方", "project_name": "项目名称",
        "delivery_date": "交期", "deposit_days": "定金天数", "deposit_wan": "定金金额",
        "payment_terms": "付款方式", "order_signer": "订单签字人", "acceptor": "验收人员",
        "customer_rep": "甲方代表人", "customer_address": "甲方地址", "customer_bank": "甲方开户银行",
        "customer_bank_account": "甲方账号", "customer_tel": "甲方电话",
        "delivery_address": "送货地址", "sign_yy": "签订日期", "sign_month": "签订日期", "sign_day": "签订日期",
    }
    blank_labels: list[str] = []
    company_filled = company.Filled()
    for key in blank:
        if company.is_company_key(key):
            # 本厂那几格空着：统一由本厂资料那句话说（缺了哪几格、怎么取回来）
            company_filled.missing.append(company.TEMPLATE_KEYS.get(key, (key, key))[1])
            continue
        label = labels.get(key, key)
        if key == "delivery_address" and str(values.get("delivery_mode") or "") != "乙方送货":
            continue
        if label not in blank_labels:
            blank_labels.append(label)
    if blank_labels:
        missing.append("合同上空着的：" + "、".join(blank_labels))
    company_said = company_filled.note()
    if company_said:
        missing.append(company_said)

    if out_path is None:
        # 缺省产物名：日期 + 客户 + 项目 + 「合同」（`exports.doc_file_name`，2026-11-05）
        out_path = _exports.doc_file_name("合同", data.get("customer") or "", data.get("project_name") or "",
                                          suffix=".docx", order_no=data.get("contract_no") or "")
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    _wipe_doc_properties(doc)
    doc.save(str(out))

    from bll.store.stores import register_export

    register_export(conn, out, order_id=int(order_id))
    # 有 contract_items 就是照价档印的（没有料单，或逐片金额与签过字的合同对不上，2026-09-28）
    source = "合同价档" if data.get("contract_items") else "料单明细"
    note = f"已按模板「{template.name}」生成，产品表 {len(rows)} 行（取自{source}）"
    if data.get("priced_from_quote"):
        note += f"，其中 {data['priced_from_quote']} 片的价格取自最新一版报价"
    note += f"；下单信息附件 {n_optional} 项。" if n_optional else "；没有填下单信息，未附下单信息表。"
    if deposit_said:
        note += deposit_said
    return out, missing, note
