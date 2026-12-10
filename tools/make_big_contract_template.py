"""把厂里的《工程玻璃定作加工合同》（大合同）新版 Word 变成带占位符的模板（2026-11-01）。

用法：
    .venv\\Scripts\\python.exe tools\\make_big_contract_template.py [原版.docx] [输出.docx]
缺省：docs/1锦绣前程合同玻璃.docx → templates/大合同.docx

由来：用户「检查 docs 中的 1锦绣前程合同玻璃，这是锦绣前程的大合同格式，需要可以在转格式功能里面转换。此格式的填表细节
见比对组中的大合同1文件夹。其中有根据此格式出的 pdf 合同。」原版是一份**填到一半的草稿**：抬头、表体 11 行、合计、
大写、包装的勾、方式 1 的勾、工期 15 天、定金 3 天 9 万元、付款方式、落款里的甲方名称地址与乙方日期全是上一单的样例值
（同 2026-09-14 合同模板那条：留一格，出去的合同上印的就是别人家的东西）。所以这里**按位置**把每一处换成 `{{键}}`，
一个字都不写原版里那家客户、那家厂的名字；条款原文一字不动。

照员工按这份格式出的那份 PDF（`docs/比对组/大合同1/`）改的两处版式：
- 产品表 8 列：原版 7 列、「数量(M2)」那一格填的是块数；员工出的合同在它前面加了一列「数量（块）」，列宽照那份 PDF 量的
  （`_COL_TWIPS`，表宽 11110 缇、居中，与原版一样伸到页边距外面）；
- 两个 WPS 的 ActiveX 复选框（包装「木箱包装」前、「方式2」前）换成文字的勾（`{{pack_box}}` / `{{pickup_ship}}`），
  原版那两个「√」同样换成占位符——勾不勾由程序按这一单定（`bll/exports_big_contract.py`），模板上一个勾都不留。

本厂那几处（厂名、乙方地址、开户银行、账号、电话、诉讼法院）换成 `{{company_*}}`，出合同时按本厂资料填（`bll/company.py`）；
诉讼法院用 `{{company_word_court}}`（本厂资料没写这一格时退回 `court`，同 Word 大合同的户头那两格）。
「说明」第 1 条（开口价那一句）原样留着：一口价还是开口价由程序按原件定、定不了问人，选了一口价时整句换掉
（`exports_big_contract.price_clause`），选项里的开口价那一句就是这里留下的原文。

WPS 带进来的个人标识（`docProps` 的作者、`custom.xml` 的账号编号、`settings.xml` 里 `docVars` 的设备编号）一并清掉。
改了原版重新跑一遍即可；跑完逐项核对占位符都放进去了、样例值一格不剩，少一样当场报错（返回 1）。
"""

from __future__ import annotations

import copy
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.make_contract_template import _company_name_of, _replace_span, scrub_metadata  # noqa: E402

#: 产品表的列（表头文字, 宽度缇）——照员工出的那份 PDF 量的竖线（pt × 20）
_COL_TWIPS = (718, 2522, 1272, 1176, 1178, 1434, 1392, 1418)
_QTY_PIECES_HEAD = "数量（块）"
#: 要放进模板的占位符（少一个就当场报，见 `main`）
EXPECTED_KEYS = (
    "sign_yy", "sign_month", "sign_day", "company_name", "contract_no", "customer", "site_address",
    "project_name", "total_amount", "vat_amount", "net_amount", "amount_upper", "pack_iron", "pack_box",
    "mode_no", "pickup_self", "pickup_ship", "delivery_address", "receiver", "lead_days", "deposit_days",
    "deposit_wan", "payment_terms", "order_signer", "acceptor", "company_word_court", "customer_rep",
    "customer_address", "customer_bank", "customer_bank_account", "customer_tel", "company_address",
    "sign_date", "company_word_bank_name", "company_word_bank_account", "company_phone",
)


class _Placed(dict):
    def note(self, key: str) -> None:
        self[key] = self.get(key, 0) + 1


def _regex_spans(paragraph, pattern: str, keys: tuple[str, ...], placed: _Placed, *, whole: bool = False) -> bool:
    """段落文字里按正则找，第 i 个分组那一段换成 `{{keys[i]}}`（`whole` 时整段匹配换成 `keys[0]`）。
    **按 run 改**（`_replace_span`）：占位符落在那一段碰到的第一个 run 里，字体、下划线原样留着。"""
    m = re.search(pattern, paragraph.text)
    if m is None:
        return False
    spans = [m.span()] if whole else [m.span(i + 1) for i in range(len(keys))]
    for (start, end), key in sorted(zip(spans, keys), key=lambda x: -x[0][0]):   # 从后往前换，前面的位置不动
        if start < 0:
            continue
        if _replace_span(paragraph, start, end, "{{" + key + "}}"):
            placed.note(key)
    return True


def _append_to_label(paragraph, label_re: str, key: str, placed: _Placed) -> bool:
    """「标签：值」一行：标签后面有字（样例值）就把那一段换成占位符；没有就接在标签那个 run 后面。"""
    text = paragraph.text
    m = re.match(label_re + r"(\s*)(.*?)(\s*)$", text)
    if m is None:
        return False
    value_start, value_end = m.span(m.lastindex - 1)
    if value_end > value_start:
        if _replace_span(paragraph, value_start, value_end, "{{" + key + "}}"):
            placed.note(key)
            return True
        return False
    label_end = m.end(1)
    pos = 0
    for run in paragraph.runs:
        r0, r1 = pos, pos + len(run.text)
        pos = r1
        if r0 < label_end <= r1:
            cut = label_end - r0
            run.text = run.text[:cut] + "{{" + key + "}}" + run.text[cut:]
            placed.note(key)
            return True
    return False


def _remove_objects(paragraph) -> int:
    """去掉段落里的嵌入对象（WPS 的 ActiveX 复选框），回去掉了几个。"""
    from docx.oxml.ns import qn

    n = 0
    for obj in list(paragraph._p.iter(qn("w:object"))):  # noqa: SLF001
        run = obj.getparent()
        if run is not None and run.tag == qn("w:r") and run.getparent() is not None:
            run.getparent().remove(run)
        else:
            obj.getparent().remove(obj)
        n += 1
    return n


def _set_underline(paragraph, needle: str) -> None:
    for run in paragraph.runs:
        if needle in run.text:
            run.underline = True


# ---------------------------------------------------------------- 正文

def _body(doc, placed: _Placed) -> int:
    """正文各段（表格之外）。回去掉了几个嵌入对象。"""
    removed = 0
    paragraphs = list(doc.paragraphs)
    jia = next((i for i, p in enumerate(paragraphs) if re.match(r"^\s*甲\s*方：", p.text)), None)
    yi = next((i for i, p in enumerate(paragraphs) if re.match(r"^\s*乙\s*方：", p.text)), None)
    for i, p in enumerate(paragraphs):
        text = p.text
        stripped = text.strip()
        if re.fullmatch(r"20\d\d\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日", stripped) and (jia is None or i < jia):
            _regex_spans(p, r"20(\d\d)\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日",
                         ("sign_yy", "sign_month", "sign_day"), placed)
        elif "合同编号：" in text:
            _regex_spans(p, r"合同编号：\s*(\S+)", ("contract_no",), placed)
        elif stripped.startswith("定作方："):
            _regex_spans(p, r"定作方：\s*(\S.*?)\s*[(（]以下简称", ("customer",), placed)
        elif stripped.startswith("甲乙双方经友好协商"):
            _regex_spans(p, r"[“\"]\[[^\]]*\][”\"]", ("project_name",), placed, whole=True)
            _set_underline(p, "{{project_name}}")
            _regex_spans(p, r"位于\[([^\]]*)\]的", ("site_address",), placed)
        elif stripped.startswith("二、产品运输交货服务"):
            _regex_spans(p, r"删除：方式\s*(\d+)\s*[)）]", ("mode_no",), placed)
        elif re.match(r"^√?\s*方式1", stripped):
            removed += _remove_objects(p)
            if not _regex_spans(p, r"^\s*(√)\s*方式1", ("pickup_self",), placed):
                _prefix(p, "pickup_self", placed)
        elif re.match(r"^√?\s*方式2", stripped):
            removed += _remove_objects(p)           # 「方式2」前面那个 ActiveX 复选框
            if not _regex_spans(p, r"^\s*(√)\s*方式2", ("pickup_ship",), placed):
                _prefix(p, "pickup_ship", placed)
            _regex_spans(p, r"送货至甲方指定(\s*)工地", ("delivery_address",), placed)
            _regex_spans(p, r"工地(，)运输费用", ("receiver",), placed)
            for run in p.runs:                      # 「工地，」后面接接货人那一句，逗号留着
                if "{{receiver}}" in run.text:
                    run.text = run.text.replace("{{receiver}}", "，{{receiver}}", 1)
        elif "生产工期约为" in text:
            _regex_spans(p, r"生产工期约为\s*(\d+)\s*天", ("lead_days",), placed)
        elif "合同定金" in text:
            _regex_spans(p, r"签定后\s*(\d+)\s*天内支付\s*([\d.]+)\s*万元", ("deposit_days", "deposit_wan"), placed)
        elif re.match(r"^\d、付款方式：", stripped):
            _regex_spans(p, r"付款方式：\s*(\S.*?)\s*，", ("payment_terms",), placed)
        elif "签字的书面订单" in text:
            _regex_spans(p, r"提出(由（[^）]*）(?:或（[^）]*）)?)签字", ("order_signer",), placed)
        elif "由甲方指定人员" in text:
            _regex_spans(p, r"由甲方指定人员(（[^）]*）(?:或（[^）]*）)?)在产品", ("acceptor",), placed)
        elif "提起诉讼" in text:
            _regex_spans(p, r"可以向(\S+?人民法院)提起诉讼", ("company_word_court",), placed)
        if jia is not None and yi is not None and jia <= i < yi:
            _signature_line(p, i == jia, "customer", placed)
        elif yi is not None and i >= yi:
            _signature_line(p, False, "company", placed)
    return removed


def _prefix(paragraph, key: str, placed: _Placed) -> bool:
    runs = [r for r in paragraph.runs if r.text]
    if not runs:
        return False
    runs[0].text = "{{" + key + "}}" + runs[0].text
    placed.note(key)
    return True


#: 落款那几行：标签 → (甲方的键, 乙方的键)。乙方代表人与两边的「日期：」只有乙方日期由程序填
_SIGN_LABELS = (
    (r"^(\s*代表人（签章）：)", "customer_rep", ""),
    (r"^(\s*地址：)", "customer_address", "company_address"),
    (r"^(\s*日期：)", "", "sign_date"),
    (r"^(\s*开户银行：)", "customer_bank", "company_word_bank_name"),
    (r"^(\s*[账帐]\s*号：)", "customer_bank_account", "company_word_bank_account"),
    (r"^(\s*电\s*话：)", "customer_tel", "company_phone"),
)


def _signature_line(paragraph, is_head: bool, side: str, placed: _Placed) -> None:
    if is_head:
        _regex_spans(paragraph, r"甲\s*方：\s*(\S.*?)\s*$", ("customer",), placed)
        return
    for label_re, customer_key, company_key in _SIGN_LABELS:
        key = customer_key if side == "customer" else company_key
        if re.match(label_re, paragraph.text):
            if key:
                _append_to_label(paragraph, label_re, key, placed)
            elif side == "customer":
                pass                                   # 甲方的日期留给签字的人手写
            return


# ---------------------------------------------------------------- 产品表

def _cell_text(tc) -> str:
    from docx.oxml.ns import qn

    return "".join(t.text or "" for t in tc.iter(qn("w:t")))


def _set_tc_width(tc, twips: int) -> None:
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement

    pr = tc.get_or_add_tcPr()
    w = pr.find(qn("w:tcW"))
    if w is None:
        w = OxmlElement("w:tcW")
        pr.insert(0, w)
    w.set(qn("w:w"), str(twips))
    w.set(qn("w:type"), "dxa")


def _set_tc_text(tc, text: str) -> None:
    """整格只留第一段第一个 run 的格式，写成 `text`（其余 run、其余段删掉）。"""
    from docx.oxml.ns import qn

    paragraphs = tc.findall(qn("w:p"))
    for extra in paragraphs[1:]:
        tc.remove(extra)
    p = paragraphs[0]
    runs = p.findall(qn("w:r"))
    for extra in runs[1:]:
        p.remove(extra)
    if not runs:
        from docx.text.paragraph import Paragraph

        Paragraph(p, None).add_run(text)
        return
    for t in runs[0].findall(qn("w:t")):
        runs[0].remove(t)
    for sup in runs[0].iter(qn("w:vertAlign")):
        sup.getparent().remove(sup)
    from docx.oxml import OxmlElement

    t = OxmlElement("w:t")
    t.text = text
    t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
    runs[0].append(t)


def _table(doc, placed: _Placed) -> int:
    from docx.oxml.ns import qn
    from docx.text.paragraph import Paragraph
    from docx.oxml import OxmlElement

    table = doc.tables[0]
    tbl = table._tbl  # noqa: SLF001
    rows = tbl.tr_lst
    head = rows[0]
    head_tcs = head.tc_lst
    qty_at = next(i for i, tc in enumerate(head_tcs) if "数量" in _cell_text(tc))
    already = "块" in _cell_text(head_tcs[qty_at])
    width = sum(_COL_TWIPS)
    grid = tbl.find(qn("w:tblGrid"))
    cols = grid.findall(qn("w:gridCol"))
    if not already:
        new_col = copy.deepcopy(cols[qty_at])
        cols[qty_at].addprevious(new_col)
        cols = grid.findall(qn("w:gridCol"))
    for col, twips in zip(cols, _COL_TWIPS):
        col.set(qn("w:w"), str(twips))
    tbl_w = tbl.tblPr.find(qn("w:tblW"))
    if tbl_w is not None:
        tbl_w.set(qn("w:w"), str(width))
        tbl_w.set(qn("w:type"), "dxa")

    def widen(tr) -> None:
        tcs = tr.tc_lst
        if not already:
            new_tc = copy.deepcopy(tcs[qty_at])
            tcs[qty_at].addprevious(new_tc)
            tcs = tr.tc_lst
        for tc, twips in zip(tcs, _COL_TWIPS):
            _set_tc_width(tc, twips)

    widen(head)
    if not already:
        _set_tc_text(head.tc_lst[qty_at], _QTY_PIECES_HEAD)

    items = [tr for tr in rows[1:] if tr.tc_lst and _cell_text(tr.tc_lst[0]).strip().isdigit()]
    if not items:
        raise SystemExit("原版产品表里找不到明细行（首格应是 1、2、3…）。")
    keep = items[0]
    for tr in items[1:]:
        tbl.remove(tr)
    widen(keep)
    for i, tc in enumerate(keep.tc_lst):
        _set_tc_text(tc, "1" if i == 0 else "")
    remark = keep.tc_lst[-1]
    pr = remark.get_or_add_tcPr()
    for vm in pr.findall(qn("w:vMerge")):
        pr.remove(vm)
    vm = OxmlElement("w:vMerge")
    vm.set(qn("w:val"), "restart")
    pr.append(vm)

    removed = 0
    for tr in tbl.tr_lst:
        tcs = tr.tc_lst
        if len(tcs) != 1:
            continue
        tc = tcs[0]
        span = tc.tcPr.find(qn("w:gridSpan")) if tc.tcPr is not None else None
        if span is not None:
            span.set(qn("w:val"), str(len(_COL_TWIPS)))
        _set_tc_width(tc, width)
        first = Paragraph(tc.findall(qn("w:p"))[0], None)
        text = first.text.strip()
        if text.startswith("合计"):
            _regex_spans(first, r"RMB\s*([\d,.]+)\s*元.*?RMB\s*([\d,.]+)\s*元.*?RMB\s*([\d,.]+)\s*元",
                         ("total_amount", "vat_amount", "net_amount"), placed)
        elif text.startswith("大写"):
            m = re.match(r"^(\s*大写\s*[:：])(.*?)\s*$", first.text)
            if m and m.group(2):
                if _replace_span(first, m.start(2), m.end(2), "{{amount_upper}}"):
                    placed.note("amount_upper")
        elif text.startswith("包装方式"):
            removed += _remove_objects(first)
            _pack_marks(first, placed)
    return removed


def _pack_marks(paragraph, placed: _Placed) -> None:
    text = paragraph.text
    box = text.find("木箱包装")
    if box >= 0 and _replace_span(paragraph, box, box + 2, "{{pack_box}}木箱"):
        placed.note("pack_box")
    text = paragraph.text
    iron = text.find("铁架")
    if iron < 0:
        return
    if iron > 0 and text[iron - 1] == "√":
        if _replace_span(paragraph, iron - 1, iron, "{{pack_iron}}"):
            placed.note("pack_iron")
    elif _replace_span(paragraph, iron, iron + 2, "{{pack_iron}}铁架"):
        placed.note("pack_iron")


# ---------------------------------------------------------------- 入口

def _drop_orphan_rels(doc) -> None:
    """嵌入对象删掉之后，指向它们的关系（ActiveX 控件、它们的预览图）没人引用了：一并去掉，不把空壳带进模板。"""
    part = doc.part
    xml = part._element.xml  # noqa: SLF001
    for rid, rel in list(part.rels.items()):
        if rel.is_external:
            continue
        if any(word in rel.reltype for word in ("control", "image")) and f'"{rid}"' not in xml:
            part.drop_rel(rid)


def _drop_doc_vars(doc) -> None:
    """`settings.xml` 里 WPS 写的 `docVars`（commondata = 设备编号）去掉。"""
    from docx.oxml.ns import qn

    settings = doc.settings.element
    for el in list(settings.findall(qn("w:docVars"))):
        settings.remove(el)


def make_template(src: Path, dst: Path) -> tuple[dict[str, int], int]:
    from docx import Document

    doc = Document(str(src))
    placed = _Placed()
    name = _company_name_of(doc)
    if name:
        for paragraph in doc.paragraphs:
            spans = [m.span() for m in re.finditer(re.escape(name), paragraph.text)]
            for start, end in reversed(spans):
                if _replace_span(paragraph, start, end, "{{company_name}}"):
                    placed.note("company_name")
    removed = _body(doc, placed)
    removed += _table(doc, placed)
    # 原版上那张厂家 logo 换成打着记号的空白占位图（2026-11-15，`bll/company_logo.py`）：模板随包发给每一家，
    # 不许带某一家的 logo；出合同时照本厂资料的 logo 换上或拿掉
    from bll.company_logo import neutralize_template

    neutralize_template(doc)
    _drop_orphan_rels(doc)
    _drop_doc_vars(doc)
    dst.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(dst))
    scrub_metadata(dst)
    return dict(placed), removed


def main(argv: list[str]) -> int:
    src = Path(argv[1]) if len(argv) > 1 else ROOT / "docs" / "1锦绣前程合同玻璃.docx"
    dst = Path(argv[2]) if len(argv) > 2 else ROOT / "templates" / "大合同.docx"
    if not src.is_file():
        print(f"找不到原版合同：{src}")
        return 2
    placed, removed = make_template(src, dst)
    print(f"已生成模板：{dst}（去掉嵌入对象 {removed} 个）")
    for key, n in sorted(placed.items()):
        print(f"  {{{{{key}}}}} × {n}")
    missing = [k for k in EXPECTED_KEYS if k not in placed]
    if missing:
        print("没放进去的键（原版里没找到对应位置）：" + "、".join(missing))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
