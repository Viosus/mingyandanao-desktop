"""员工开好的成品合同（资源页「已制合同」那一格）读成一份待录入单，好录进 ERP（2026-11-18）。

读法借规则学习那一份（`bll/rules/contract_diff.read_contract`：加工承揽合同 .xls / .xlsx、厂里合同另存成的 PDF），
这里只把它读出来的东西换成待录入单的形状（键见 `bll/erp_entry.py` 文件头）。一个数不编：
读不出的格空着；没读出逐片明细就不录（ERP 订单的明细就是逐片）。编号那一格下面一行写着弯钢半径的只取第一行。

扫描件（2026-11-20 用户报「导入 ERP 说这份 PDF 是扫描件、没有文字层，对照不了，希望现在能读」）：PDF 读不出字、
或读不出逐片明细时，借「照原样排版」那条路（`bll/formats/pdf_excel`：扫描页视觉模型逐行认字、程序找线排成 Excel），
把排出来的那份 Excel 再按同一份读法读一遍（`read_contract` 认「照原样排版」抄出来的表）。视觉模型没配、这一页
没认成：照实说、不录（闸门同 `pdf_excel` 文件头那一条，一个字没松）。

2026-11-21 复核那一笔补的（别退回去）：① 认不全就整份不录——页数超过 `_SCAN_PAGES`、哪一页扫描件没认成字，别的页读出来的
几片照录就是一张少了玻璃的订单；② 视觉模型能不能用交给 `pdf_excel` 自己判（只有扫描页才问），有文字层、只是格式认不出的 PDF
不再被说成「视觉模型没有配置」；③ 扫描件读出来的待录入单带 `scanned: True`，`activity/erp_push_flow` 先弹「核对明细」那一窗
（`bll/erp_api/scan_review` + `ui/widgets/erp_scan_review_dialog`）：编号、尺寸、数量、单价、附加计费、抬头几格都能改，
每一行勾「核对过」才往下读 ERP（用户拍板「窗里能改、逐行勾核对」，同 2026-08-27「扫描件识别结果必须人工逐项核对」）。

**不判格式，只看内容全不全**（2026-11-24 用户：「已制合同里总是会出现判定放入的文件不算加工承揽合同的情况，其实根本
不需要判定文件的格式，内容全就行了」；拍板「需方 + 逐片 + 单价」「外协单照录，放进去就是要录」）。取代 2026-11-23 那一道
「只录加工承揽合同」（`looks_like_contract` 只认前 15 行里的「承揽合同」或「供方」「需方」：标题是图片 / 页眉、写的是甲方乙方、
扫描认错一个字都被拦下）。现在借来的那份读法读得出的哪一种单据都照读（订单、对账单、外协单、料单），录不录只看
`content_problems`：读出了需方，读出了逐片明细，每一行都有产品名称、宽、高、数量、单价；缺哪一样就说缺哪一样、不录。
编号空着不算缺（ERP 楼层编号可空）。外协单写的是「外协厂家」不是需方，会被「没读出需方」拦下——那是内容不全，不是格式。
扫描件「认不全就不录」（页数超限、哪一页没认成字）照旧：那是读没读全，不是判格式。

**大厂自己的生产加工单**（2026-12-07 用户第 5 条「旗滨的单子要能直入 ERP」，拍板「单子上写了价照单子；没写的照这家客户的约定价；
还填不出的在录单窗里人填」）：合同读法读不出逐片的工作簿，照知识库「单据格式」读（`_format_draft`，`read_by = FORMAT_READ`）；
单价从此不在 `content_problems` 里拦，`enrich` 先拿同一单的委托加工合同核（`client_contract`）、再照约定价补（`agreed_prices`），
还空着的由录单窗那一条（`order_push.Plan.problems`）拦着、人填了才放行。代码地图 31 号五之十。

**几份合成一张录**（2026-12-14 用户：「已制合同里面只读取一份文件用于录入erp是不合理的，有时需要录入多份」，拍板合成一张、
各录一张两样都要、挑几份时人定）：合成一张的那几份一份一份照 `read_final(partial=True)` 读——合同那一份只有抬头、明细那一份只有
逐片都收下（一样都没读出照旧说原因），`merge_parts` 合起来（表头几份写得不一样的空着交给人挑），`merged_problems` 再核内容全不全
（同 `content_problems` 那一份判据）。`partial` 不给时一个字没变（单份录照旧缺什么就不录）。
"""

from __future__ import annotations

import re
import shutil
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from bll.numfmt import fmt_num

#: 扫描件最多认几页（合同那一张 + 附着的明细，一般一页；超出这一份限度的页不认）
_SCAN_PAGES = 20
#: 「第 N 行没写…」那一句最多点几行的名（多的写「等 M 行」）
_ROWS_NAMED = 10


def _n(value) -> str:
    return str(fmt_num(value)) if value is not None else ""


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def _is_pdf(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(5) == b"%PDF-"
    except OSError:
        return False


def _partial_kw(partial: bool) -> dict:
    """几份合成一张录的其中一份才多交 `partial`（单份录的照原来的调法，`_format_draft` 的替身照旧认得）。"""
    return {"partial": True} if partial else {}


def _scan_as_doc(path: str, shown: str, *, should_stop=None, partial: bool = False):
    """PDF 读不出字、或读不出逐片明细：照原样排版那条路认字（扫描页交给视觉模型、有文字层的页零模型）、排成一份临时 Excel，
    再按 Excel 读成合同；合同读法读不出逐片的，再照知识库「单据格式」读那份临时 Excel（`_format_draft`，2026-12-08：信义的
    外协产品加工单是扫描件）。

    回 (doc, 为什么没认成, 这份 PDF 是不是扫描件, 照单据格式读的那一份)。认成了话是空串；没认成 doc 是 None，话由调用方决定
    （没话 = 照原来那句说）。第四格是 `_format_draft` 交回的（None = 没照单据格式读 / 认不上任何一页）。
    **认不全就不录**（2026-11-21 复核 deepseek 那一笔改的）：页数超过上限、哪一页扫描件没认成字，一律回原因——
    别的页读出来的几片照录进 ERP，就是一张少了玻璃的订单，而且没有人知道。视觉模型能不能用不在开头判：有文字层的 PDF
    （只是读法认不出格式）走这一条不调模型，原先在没配视觉模型的机器上把原因说成了「视觉模型没有配置」。
    异常不抛：细节进日志，没认成照原来说法（铁律 6）。"""
    from bll.formats import pdf_excel
    from bll.rules.contract_diff import read_contract

    try:
        params = dict(pdf_excel.load_params())
        try:
            params["max_pages"] = min(int(params.get("max_pages") or 0) or _SCAN_PAGES, _SCAN_PAGES)
        except (TypeError, ValueError):
            params["max_pages"] = _SCAN_PAGES
        pages, total, fail, stopped = pdf_excel.read_pdf(path, params, should_stop=should_stop)
        if stopped:
            return None, "已停下，没有录进 ERP。", False, None
        if fail:
            return None, fail, False, None
        if not pages:
            return None, "这份 PDF 一页都没有。", False, None
        # 认过的扫描页 `vision` 写着模型名，没认成的还整页贴图（`picture_why == "scan"`）——两样都没有 = 有文字层
        unread = [i for i, g in enumerate(pages, start=1)
                  if getattr(g, "picture", b"") and getattr(g, "picture_why", "") == "scan"]
        is_scan = bool(unread) or any(getattr(g, "vision", "") for g in pages)
        try:
            total = int(total or 0)
        except (TypeError, ValueError):
            total = 0
        if total > len(pages):
            return None, f"「{shown}」有 {total} 页，只读了前 {len(pages)} 页，没有录进 ERP。", is_scan, None
        if unread:
            why = next((str(getattr(pages[i - 1], "vision_note", "") or "") for i in unread
                        if str(getattr(pages[i - 1], "vision_note", "") or "")), "")
            nums = "、".join(str(i) for i in unread)
            tail = f"：{why.rstrip('。')}" if why else ""
            return None, f"「{shown}」第 {nums} 页是扫描件，没认出字{tail}，没有录进 ERP。", True, None
        wb, _stats = pdf_excel.build_workbook(pages, params)
        tmpdir = Path(tempfile.mkdtemp(prefix="erpf_scan_"))
        try:
            out = tmpdir / f"{Path(path).stem}_认字.xlsx"
            wb.save(str(out))
            doc = read_contract(str(out), shown, guess_size=True)
            fmt = _format_draft(out, shown, **_partial_kw(partial)) if not doc.pieces else None
        finally:
            # 读法里那份 xlrd 工作簿攥着 zip 句柄（互相引用，等垃圾回收才关）：不先收掉，Windows 上那个临时目录删不掉、
            # 每录一份扫描件就在临时目录里留一份（2026-11-21 跑用例时在仓库根上攒了一排 erpf_scan_*）
            import gc

            gc.collect()
            shutil.rmtree(tmpdir, ignore_errors=True)
    except Exception as exc:  # noqa: BLE001 - 认字这条路过不去：照原来那句说
        print(f"[from_contract] 扫描件认字失败 {shown}: {exc!r}", file=sys.stderr, flush=True)
        return None, "", False, None
    return doc, "", is_scan, fmt


def _rows_text(rows: list[int]) -> str:
    named = "、".join(str(i) for i in rows[:_ROWS_NAMED])
    more = f"等 {len(rows)} 行" if len(rows) > _ROWS_NAMED else "行"
    return f"第 {named} {more}"


def content_problems(doc) -> list[str]:
    """内容全不全（2026-11-24 用户拍板「需方 + 逐片 + 单价」）：缺的一条一句（不带句号）；空 = 能录。
    行号从 1 数（同 `order_push.Plan.problems` 的说法）；编号空着不算缺。

    **单价 2026-12-07 起不在这儿拦**（第 5 条，用户拍板「先按照约定价，填不出的人来」）：单子上没写的照这家客户的约定价补
    （`enrich`），还补不上的在录单窗里人填——`order_push.Plan.problems` 那一条「第 N 行没写单价」拦着，人填了才放行。"""
    out: list[str] = []
    if not _s((getattr(doc, "head", None) or {}).get("customer")):
        out.append("没读出需方")
    pieces = list(getattr(doc, "pieces", None) or ())
    if not pieces:
        out.append("没读出逐片明细")
        return out
    for label, attr in (("产品名称", "product"), ("宽", "width"), ("高", "height"), ("数量", "qty")):
        rows = [i for i, p in enumerate(pieces, start=1) if getattr(p, attr, None) in (None, "")
                or (attr == "product" and not _s(getattr(p, attr, None)))]
        if rows:
            out.append(f"{_rows_text(rows)}没写{label}")
    cut = [i for i, p in enumerate(pieces, start=1) if _name_cut(_s(getattr(p, "product", None)))]
    if cut:
        out.append(f"{_rows_text(cut)}产品名称没读全")
    return out


_OPENS, _CLOSES = "(（[【", ")）]】"


def _name_cut(name: str) -> bool:
    """产品名称是折行后的半截（2026-12-12 照片实见：别家合同上产品名称写在跨好几行的大格子里、折成三行，认字排成格子后成了
    「明)+12超白弯钢化+2.28SGP(透」这样的几截）：开头是接着上一行的「)」「+」，或者第一个括号是右括号、最后一个括号是左括号。
    这种名字录进 ERP 就是一个不存在的产品。"""
    if not name:
        return False
    if name[0] in _CLOSES + "+＋、，,；;":
        return True
    marks = [ch for ch in name if ch in _OPENS + _CLOSES]
    return bool(marks) and (marks[0] in _CLOSES or marks[-1] in _OPENS)


#: 照知识库「单据格式」读出来的待录入单记的那一笔（`draft["read_by"]`）：`enrich` 认它——审单详情读到的加工要求原句压过单子上的
#: 订单说明，同一单「已制合同」里的委托加工合同（Word / PDF）拿来核单价、补合同号与附加计费（`client_contract`）
FORMAT_READ = "format"


def _format_requirements(blocks) -> list[str]:
    """几张加工单的「订单说明」拆成一行一条、去掉一字不差的重复（照先后）：录进 ERP 时加工要求的底子，录单窗里能改。"""
    out: list[str] = []
    for block in blocks:
        for line in re.split(r"\r?\n", str((getattr(block, "fields", None) or {}).get("requirements") or "")):
            text = line.strip()
            if text and text not in out:
                out.append(text)
    return out


def _format_draft(path, shown: str, *, partial: bool = False):
    """合同读法读不出逐片的工作簿，照知识库「单据格式」读（2026-12-07 第 5 条：大厂自己的生产加工单直入 ERP——旗滨那份
    工作簿十六张加工单 + 汇总，`bll/parsers/format_sheet`）。认不上任何一页回 None（照旧走原来那句「没读出逐片明细」）；
    认上了回 (待录入单, "") 或 (None, 缺什么那一句)。一个数不编：单子上那一格读出什么写什么，单价空着的交给 `enrich`。
    `partial`：几份合成一张录的其中一份（2026-12-14），内容全不全等合起来再核（`merged_problems`）。"""
    from types import SimpleNamespace

    from bll import dates
    from bll.parsers import format_sheet

    fr = format_sheet.read_file(path)
    if not fr.blocks:
        return None
    items: list[dict] = []
    pieces: list = []
    for block in fr.blocks:
        for ln in block.lines:
            area = ln.total_area_m2
            if area is None and ln.piece_area_m2 is not None and ln.qty:
                area = float(ln.piece_area_m2) * float(ln.qty)
            no = _s(ln.glass_no).splitlines()[0].strip() if _s(ln.glass_no) else ""
            items.append({"glass_no": no, "product_config": _s(ln.product_config), "width_mm": _n(ln.width_mm),
                          "height_mm": _n(ln.height_mm), "qty": _n(ln.qty), "area_m2": _n(area),
                          "unit_price": _n(ln.unit_price), "amount": _n(ln.amount),
                          "drawing_no": _s(ln.drawing_no), "sheet": block.sheet})
            pieces.append(SimpleNamespace(product=ln.product_config, width=ln.width_mm, height=ln.height_mm,
                                          qty=ln.qty))
    head = {"customer": fr.first("customer")}
    missing = [] if partial else content_problems(SimpleNamespace(head=head, pieces=pieces))
    if missing:
        return None, content_said(shown, missing)

    def day(key: str) -> str:
        raw = fr.first(key)
        return dates.iso(dates.parse(raw)) or raw

    draft = {
        "status": "pending", "layout": "contract", "source_file": shown, "read_by": FORMAT_READ,
        "format_title": fr.fmt.title if fr.fmt is not None else "",
        "customer": _s(head["customer"]), "customer_no": "", "project_name": fr.first("project"), "salesman": "",
        "order_date": day("order_date"), "delivery_date": day("delivery_date"), "delivery_mode": "",
        "requirements": _format_requirements(fr.blocks), "items": items, "contract_extras": [],
        "customer_order_no": fr.first("order_ref"),
        "total_qty": "", "total_area": "", "total_amount": "", "deposit": "", "balance": "",
    }
    return draft, ""


def content_said(shown: str, missing: list[str]) -> str:
    """内容不全的那一句（只说结果与原因）。"""
    return f"「{shown}」缺：{'；'.join(missing)}，没有录进 ERP。"


@dataclass
class FinalRead:
    """一份已制合同读成什么样（`read_final`）。`choices` 不空 = 压缩包里不止一份读得出的合同，录哪一份由人挑
    （界面上弹「录哪一份」，`activity/orders_activity._erp_push_final`）；那时 `draft` 是 None、`why` 说清是哪几份。"""

    draft: dict | None = None
    why: str = ""
    #: [(给人看的名字, 待录入单)]
    choices: list = field(default_factory=list)


#: 图片多大才当一页合同（Word 里贴的 logo、印章小图不算）：宽、高都不小于这么多像素
_PICTURE_MIN_PX = 300
#: 压缩包里图片 / 扫描件最多认几份（每一份都要调一次视觉模型；再多的照实说没认，别一个包花掉几十次调用）
_ARCHIVE_PICTURES = 1


def draft_from_file(path, name: str = "", *, should_stop=None, partial: bool = False) -> tuple[dict | None, str]:
    """(待录入单, "") 或 (None, 一句为什么没读成)。永不抛。压缩包里几份都读得出时也是 (None, 那一句)——要让人挑的用 `read_final`。
    `partial` 同 `read_final`。"""
    got = read_final(path, name, should_stop=should_stop, partial=partial)
    return got.draft, got.why


def read_final(path, name: str = "", *, should_stop=None, partial: bool = False) -> FinalRead:
    """一份已制合同读成待录入单。**看内容、不看后缀**（2026-12-12 用户：「已制合同的读取读不了 word 文档，我怀疑压缩包等等
    也不能读。以及确认一下是否任何模板的合同都能读取」）：
    - Excel、Word（.docx / .doc / .wps）、RTF、网页表格改名的假 Excel、CSV、有文字层的 PDF：`contract_diff.read_contract`（零模型，
      别家的模板按表头认，见那边 `_pieces_from_any_table`）；读不出逐片的工作簿再照知识库「单据格式」读；
    - 扫描件 PDF、图片（照片、截图）、只贴着图的 Word：图摆进一份临时 PDF，走扫描件那条路（`_scan_as_doc`，视觉模型认字），
      读出来的带 `scanned`，录之前人逐行核对；
    - 压缩包：里面一份一份读（`_from_archive`）。
    扫描件读出来的那一份带 `scanned: True`；表上没写宽高先后、本厂也没定规则、程序照「前宽后高」摆的带 `guessed`——
    两样都先弹「核对明细」（`activity/erp_push_flow`，`bll/erp_api/scan_review`；2026-11-21 用户拍板「窗里能改、逐行勾核对」）。永不抛。

    `partial`：几份合成一张录的其中一份（2026-12-14，`merge_parts`）——只有表头（合同那一份）或只有逐片（明细那一份）的
    照样交回，内容全不全等几份合起来再核（`merged_problems`）；一样东西都没读出来的照旧说原因。"""
    shown = name or Path(str(path)).name
    p = str(path)
    kind = "pdf"
    if not _is_pdf(p):
        from bll import archive

        if archive.kind_of(p):
            return _from_archive(p, shown, should_stop=should_stop, partial=partial)
        from bll.formats.sniff import sniff

        kind = sniff(p).kind
        if kind == "image":
            return FinalRead(*_from_pictures([p], shown, should_stop=should_stop, partial=partial))
    draft, why, doc = _from_document(p, shown, should_stop=should_stop, partial=partial)
    if draft is None and doc is not None and not doc.pieces and kind in ("docx", "doc"):
        # 截图、扫描页贴进 Word 的：表格里一片都没读出，图认一遍（2026-11-08 那一类底单，已制合同里同样会有）；
        # 合成一张录的那一份读出了抬头就不认图（合同上的章、logo 大到像一页的不少，认不出字整份就录不成）
        pictures = _word_pictures(p, kind)
        if pictures:
            return FinalRead(*_from_pictures(pictures, shown, should_stop=should_stop, partial=partial))
    return FinalRead(draft, why)


def _from_document(path: str, shown: str, *, should_stop=None, partial: bool = False):
    """不是压缩包、不是图片的那一份：(待录入单, 话, 读法读出来的 ContractDoc)。"""
    from bll.rules.contract_diff import as_workbook, read_contract

    is_pdf = _is_pdf(path)
    if not is_pdf:
        # 知识库「单据格式」认得出的（大厂自己的生产加工单：旗滨、南玻，2026-12-07 第 5 条）先照它读、以它为准——厂里写的读法
        # 知道需方写在哪（2026-12-12「单据格式认得出就以它为准」）；Word 里的表同样摆成工作簿再认。原先只在合同读法读不出逐片、
        # 或只是按表头认出来的时候才看；2026-12-15 第三笔起 Excel 的表一律由模型认表头与行，合同读法读得出逐片不再说明它是
        # 厂里自己的版式（旗滨那份的「汇总」表照样读得出逐片，需方却只有单据格式知道），所以先看单据格式（同 `column_map`
        # 第 0 步），认上了也省下合同读法问模型的那两问
        with as_workbook(path, shown) as (book, _why):
            got = _format_draft(book, shown, **_partial_kw(partial)) if book else None
        if got is not None:
            return got[0], got[1], None
    doc = read_contract(path, shown, guess_size=True)
    scanned = False
    if not doc.ok or not doc.pieces:
        if is_pdf:
            # PDF 自己的字读不出逐片（扫描件、厂里合同以外的单据）：排成 Excel 再读（不认抬头，2026-11-24）；
            # 合同读法读不出、照「单据格式」认得出的（信义的外协产品加工单是扫描件，2026-12-08）照那一页读
            got, said, is_scan, fmt = _scan_as_doc(path, shown, should_stop=should_stop, partial=partial)
            if said:
                return None, said, doc
            if fmt is not None:
                fdraft, fsaid = fmt
                if fdraft is not None and is_scan:
                    fdraft["scanned"] = True             # 数是视觉模型认的：录之前人逐行核对（同上面那一条）
                return fdraft, fsaid, doc
            if got is not None and (got.pieces or not partial or not doc.ok):
                # 合成一张录的那一份（合同那一份只有抬头）：排出来的那份也没读出逐片，照 PDF 自己读出的抬头
                doc, scanned = got, bool(is_scan)
    draft, why = _draft_of(doc, shown, scanned=scanned, partial=partial)
    return draft, why, doc


def _draft_of(doc, shown: str, *, scanned: bool = False, partial: bool = False) -> tuple[dict | None, str]:
    """读法读出来的 ContractDoc → 待录入单；内容不全说缺什么。`partial`（几份合成一张录的其中一份，2026-12-14）：
    不核内容全不全，只有抬头的也交回（没读出需方、项目，也没读出逐片的照旧说没读出）。"""
    if not doc.ok:
        if scanned:
            return None, f"「{shown}」是扫描件，没读出字，没有录进 ERP。"
        return None, ("；".join(n.rstrip("。") for n in doc.notes) + "。" if doc.notes else f"「{shown}」读不出来。")
    head = doc.head or {}
    if not doc.pieces and not (partial and (_s(head.get("customer")) or _s(head.get("project_name")))):
        if scanned:
            return None, f"「{shown}」是扫描件，没读出逐片明细，没有录进 ERP。"
        return None, f"「{shown}」里没读出逐片明细，没有录进 ERP。"
    missing = [] if partial else content_problems(doc)
    if missing:
        return None, content_said(shown, missing)
    items = []
    for piece in doc.pieces:
        items.append({"glass_no": _s(piece.glass_no).splitlines()[0].strip() if _s(piece.glass_no) else "",
                      "product_config": _s(piece.product), "width_mm": _n(piece.width), "height_mm": _n(piece.height),
                      "qty": _n(piece.qty), "area_m2": _n(piece.area), "unit_price": _n(piece.unit_price),
                      "amount": _n(piece.amount)})
    extras = [{"name": _s(e.get("name")), "qty": _n(e.get("qty")), "unit": _s(e.get("unit")),
               "unit_price": _n(e.get("unit_price")), "amount": _n(e.get("amount"))} for e in doc.extras]
    totals = doc.totals or {}
    draft = {
        "status": "pending", "layout": "contract", "source_file": shown,
        "customer": _s(head.get("customer")), "customer_no": "", "project_name": _s(head.get("project_name")),
        "salesman": "", "order_date": _s(head.get("order_date")), "delivery_date": _s(head.get("delivery_date")),
        "delivery_mode": _s(head.get("pickup_method")), "requirements": list(doc.requirements),
        "items": items, "contract_extras": extras,
        "total_qty": _n(totals.get("合计数量")), "total_area": _n(totals.get("合计面积")),
        "total_amount": _n(totals.get("合计金额")), "deposit": _n(totals.get("预付定金")),
        "balance": _n(totals.get("应结算货款")),
    }
    if scanned:
        draft["scanned"] = True
    if getattr(doc, "guessed", None):
        draft["guessed"] = list(doc.guessed)    # 程序替人定的（宽高先后）：录之前人逐行核对
    return draft, ""


def _word_pictures(path: str, kind: str) -> list[bytes]:
    """Word 正文里贴的图（大到像一页单据的那几张）。读不出回 []。"""
    try:
        if kind == "docx":
            from bll.parsers.docx_io import docx_images

            raw = [data for _name, data in docx_images(path)]
        else:
            from bll.parsers.doc_io import doc_images

            raw = list(doc_images(path))
    except Exception:  # noqa: BLE001 - 读不出图就当没有
        return []
    return [data for data in raw if _picture_size(data) is not None]


def _picture_size(data) -> tuple[int, int] | None:
    """一张图（路径或字节）的宽高；打不开、太小（logo、印章）回 None。"""
    import io

    try:
        from PIL import Image

        with Image.open(io.BytesIO(data) if isinstance(data, (bytes, bytearray)) else str(data)) as im:
            w, h = im.size
    except Exception:  # noqa: BLE001 - 打不开当不是图
        return None
    return (w, h) if min(w, h) >= _PICTURE_MIN_PX else None


def _from_pictures(pictures, shown: str, *, should_stop=None, partial: bool = False) -> tuple[dict | None, str]:
    """几张图（路径或字节，照先后一张一页）摆进一份临时 PDF，走扫描件那条路（视觉模型认字、程序排格子再读）。
    读出来的恒带 `scanned`（录之前人逐行核对）。照片按 EXIF 摆正。"""
    import io

    from PIL import Image, ImageOps

    pages = []
    try:
        for data in pictures:
            with Image.open(io.BytesIO(data) if isinstance(data, (bytes, bytearray)) else str(data)) as im:
                pages.append(ImageOps.exif_transpose(im).convert("RGB"))
    except Exception as exc:  # noqa: BLE001 - 打不开说一句
        from bll import errtext

        print(f"[from_contract] 图片打不开 {shown}: {exc!r}", file=sys.stderr, flush=True)
        return None, f"「{shown}」这张图片打不开（{errtext.said(exc)}），没有录进 ERP。"
    if not pages:
        return None, f"「{shown}」里没有图，没有录进 ERP。"
    tmpdir = Path(tempfile.mkdtemp(prefix="erpf_picture_"))
    try:
        pdf = tmpdir / f"{Path(shown).stem or '合同'}.pdf"
        pages[0].save(str(pdf), "PDF", save_all=True, append_images=pages[1:], resolution=200.0)
        got, said, _is_scan, fmt = _scan_as_doc(str(pdf), shown, should_stop=should_stop, partial=partial)
    finally:
        for im in pages:
            im.close()
        import gc

        gc.collect()
        shutil.rmtree(tmpdir, ignore_errors=True)
    if said:
        return None, said.replace("是扫描件，没认出字", "上的字没认出来")
    if fmt is not None:
        fdraft, fsaid = fmt
        if fdraft is not None:
            fdraft["scanned"] = True
        return fdraft, fsaid
    if got is None:
        return None, f"「{shown}」上的字没认出来，没有录进 ERP。"
    return _draft_of(got, shown, scanned=True, partial=partial)


def _from_archive(path: str, shown: str, *, should_stop=None, partial: bool = False) -> FinalRead:
    """压缩包里的文件一份一份读。先读不用模型的（Excel、Word、有文字层的 PDF…）；一份都没读成、包里恰好只有一份图片或扫描件时
    才认它（每一份都要调一次视觉模型）。读成一份就是它；读成几份、内容又不一样，交给人挑（`choices`）；同一份内容另一种写法
    （合同 + 明细两个文件、逐片一样）只算一份。CAD 图纸、套得太深的压缩包不读。"""
    from bll import archive
    from bll.formats.sniff import sniff

    exp = archive.expand_paths([path], names={path: shown})
    if path in exp.failed:
        return FinalRead(None, f"{exp.failed[path].rstrip('。')}，没有录进 ERP。")
    members = [f for f in exp.files if f != path]
    if not members:
        return FinalRead(None, f"压缩包「{shown}」里没有文件，没有录进 ERP。")
    found: list[tuple[str, dict]] = []
    whys: list[str] = []
    pictures: list[tuple[str, str]] = []
    for member in members:
        if should_stop is not None and should_stop():
            return FinalRead(None, "已停下，没有录进 ERP。")
        label = f"{shown}／{Path(member).name}"
        if archive.kind_of(member):
            whys.append(f"「{label}」是压缩包里再套的压缩包，没有再往下读。")
            continue
        kind = sniff(member).kind
        if kind in ("drawing", "pdf_vector"):
            continue                       # CAD 图纸、矢量图纸 PDF 不是合同
        if kind in ("image", "pdf_scan", "pdf_scan_marked"):
            pictures.append((member, label))
            continue
        draft, why, _doc = _from_document(member, label, should_stop=should_stop, partial=partial)
        if draft is not None:
            found.append((label, draft))
        elif why:
            whys.append(why)
    if not found and len(pictures) <= _ARCHIVE_PICTURES:
        for member, label in pictures:
            draft, why = draft_from_file(member, label, should_stop=should_stop, partial=partial)
            if draft is not None:
                found.append((label, draft))
            elif why:
                whys.append(why)
    elif not found and pictures:
        whys.append(f"压缩包「{shown}」里有 {len(pictures)} 份图片或扫描件，没有认。")
    unique: list[tuple[str, dict]] = []
    for label, draft in found:
        if not any(_same_draft(draft, kept) for _l, kept in unique):
            unique.append((label, draft))
    if len(unique) == 1:
        return FinalRead(unique[0][1], "")
    if len(unique) > 1:
        names = "、".join(f"「{label}」" for label, _d in unique)
        return FinalRead(None, f"压缩包「{shown}」里有 {len(unique)} 份合同（{names}），没有替你挑录哪一份。", unique)
    tail = "；".join(w.rstrip("。") for w in whys[:3])
    return FinalRead(None, f"压缩包「{shown}」里没有读得出的合同{('：' + tail) if tail else ''}，没有录进 ERP。")


def _same_draft(a: dict, b: dict) -> bool:
    """同一份内容的两种写法（合同那个文件 + 明细那个文件）：需方一样（或一边空着）、逐片的编号尺寸数量一样。"""
    def sig(d):
        return sorted((_s(i.get("glass_no")), _s(i.get("width_mm")), _s(i.get("height_mm")), _s(i.get("qty")))
                      for i in d.get("items") or [])

    ca, cb = _s(a.get("customer")), _s(b.get("customer"))
    return (not ca or not cb or ca == cb) and sig(a) == sig(b)


# ---- 几份合成一张录（2026-12-14）----
#: 表头这几格几份写得不一样就交给人挑（「对不上就问人」：两边都摆、一个都不预选）。(键, 名字)
MERGE_HEAD = (("customer", "需方"), ("project_name", "项目"), ("order_date", "下单日期"), ("delivery_date", "交货日期"),
              ("delivery_mode", "提货方式"), ("salesman", "业务员"), ("customer_order_no", "客户合同号"))
_MERGE_DATES = ("order_date", "delivery_date")
_MERGE_TOTALS = ("total_qty", "total_area", "total_amount", "deposit", "balance")


@dataclass
class Merged:
    """几份合成一张读成什么样（`merge_parts`）。`conflicts` 不空 = 表头有几格几份写得不一样，那几格在 `draft` 里空着，
    交给人挑：[(键, 名字, [(值, [写着这个值的那几份])])]。"""

    draft: dict | None = None
    conflicts: list = field(default_factory=list)


def _head_fold(key: str, value) -> str:
    """比表头那一格用：日期照日子比（「2026年11月18日」与「2026-11-18」是同一天），字照全半角、大小写、空白拉平比。"""
    import unicodedata

    text = _s(value)
    if key in _MERGE_DATES:
        from bll import dates

        day = dates.iso(dates.parse(text))
        if day:
            return day
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", text)).casefold()


def _sum_text(values) -> str:
    from bll.numfmt import parse_num

    nums = [parse_num(v) for v in values]
    if any(n is None for n in nums):
        return ""
    return _n(round(sum(nums), 6))


def merge_parts(parts) -> Merged:
    """几份已制合同合成一张待录入单（2026-12-14 用户：「已制合同里面只读取一份文件用于录入erp是不合理的，有时需要录入多份」，
    拍板挑几份时人定合成一张还是各录一张）。`parts`：[(文件名, 待录入单)]，照人挑的先后，`read_final(partial=True)` 读出来的
    （合同那一份可以只有抬头、明细那一份可以只有逐片）。纯函数、零模型、一个数不编：

    - 同一份内容的两种写法（都有逐片、`_same_draft`，压缩包里那一条）逐片与合计只算一份；
    - 逐片照先后接起来；两份以上有逐片时，没写工作表的那几行记上是哪一份（`sheet`，录单窗「按工作表分」照份分得回去）；
    - 加工要求照先后去掉一字不差的重复，附加计费照先后接起来；
    - 表头每一格（`MERGE_HEAD`）：写了的几份都一样用它；**写得不一样的空着、交给人挑**（`conflicts`）；
    - 合计：有逐片的几份都印着就加起来；有逐片的都没印、只有抬头的那几份恰好一份印着用它；别的空着（算不出的不写 0）。
    内容全不全不在这儿核：人挑完表头再 `merged_problems`。"""
    given = [(_s(name), dict(draft)) for name, draft in parts or () if isinstance(draft, dict)]
    if not given:
        return Merged(None)
    kept: list[tuple[str, dict]] = []
    for name, draft in given:
        if draft.get("items") and any(k.get("items") and _same_draft(draft, k) for _n2, k in kept):
            continue
        kept.append((name, draft))
    with_items = [(name, d) for name, d in kept if d.get("items")]
    out: dict = {"status": "pending", "layout": "contract", "source_file": "、".join(n for n, _d in given if n),
                 "source_files": [n for n, _d in given], "customer_no": ""}
    conflicts: list = []
    for key, label in MERGE_HEAD:
        seen: list[tuple[str, str, list[str]]] = []          # (拉平的, 头一份的写法, 写着它的那几份)
        for name, draft in given:
            raw = _s(draft.get(key))
            if not raw:
                continue
            fold = _head_fold(key, raw)
            hit = next((s for s in seen if s[0] == fold), None)
            if hit is None:
                seen.append((fold, raw, [name]))
            elif name not in hit[2]:
                hit[2].append(name)
        if len(seen) > 1:
            out[key] = ""
            conflicts.append((key, label, [(raw, names) for _f, raw, names in seen]))
        else:
            out[key] = seen[0][1] if seen else ""
    out["customer_no"] = next((_s(d.get("customer_no")) for _n2, d in given if _s(d.get("customer_no"))), "")
    out["format_title"] = next((_s(d.get("format_title")) for _n2, d in given if _s(d.get("format_title"))), "")
    if any(d.get("read_by") == FORMAT_READ for _n2, d in given):
        out["read_by"] = FORMAT_READ
    items: list = []
    for name, draft in with_items:
        for row in draft.get("items") or []:
            if not isinstance(row, dict):
                continue
            row = dict(row)
            if len(with_items) > 1 and not _s(row.get("sheet")):
                row["sheet"] = name
            items.append(row)
    out["items"] = items
    out["contract_extras"] = [dict(e) for _n2, d in kept for e in d.get("contract_extras") or [] if isinstance(e, dict)]
    reqs: list[str] = []
    for _n2, draft in given:
        for line in draft.get("requirements") or []:
            text = _s(line)
            if text and text not in reqs:
                reqs.append(text)
    out["requirements"] = reqs
    head_only = [d for _n2, d in kept if not d.get("items")]
    for key in _MERGE_TOTALS:
        printed = [_s(d.get(key)) for _n2, d in with_items if _s(d.get(key))]
        if with_items and len(printed) == len(with_items):
            out[key] = _sum_text(printed)
        elif not printed:
            heads = [_s(d.get(key)) for d in head_only if _s(d.get(key))]
            out[key] = heads[0] if len(heads) == 1 else ""
        else:
            out[key] = ""
    if any(d.get("scanned") for _n2, d in given):
        out["scanned"] = True
    guessed = list(dict.fromkeys(g for _n2, d in given for g in d.get("guessed") or []))
    if guessed:
        out["guessed"] = guessed
    return Merged(out, conflicts)


def merged_problems(draft: dict | None) -> list[str]:
    """几份合成一张之后内容全不全（同 `content_problems` 那一份判据：需方 + 逐片 + 每行产品名称 / 宽 / 高 / 数量）。"""
    from types import SimpleNamespace

    draft = draft if isinstance(draft, dict) else {}
    pieces = [SimpleNamespace(product=r.get("product_config"), width=r.get("width_mm"), height=r.get("height_mm"),
                              qty=r.get("qty")) for r in draft.get("items") or [] if isinstance(r, dict)]
    return content_problems(SimpleNamespace(head={"customer": draft.get("customer")}, pieces=pieces))


# ---- 审单详情补合同上没写的几格（2026-12-02）----
#: 手机号 / 座机（取电话那一格时只要号码）
_PHONE_RE = re.compile(r"(?<!\d)(1[3-9]\d[\s-]?\d{4}[\s-]?\d{4}|0\d{2,3}-?\d{7,8})(?!\d)")
_PHONE_LABEL_RE = re.compile(r"(联系人|电话|手机|tel)[:：]?", re.I)


def phone_parts(text: str) -> tuple[str, str]:
    """「王总 13800138000」→ ("王总", "13800138000")；没号码回 ("", "")。"""
    s = _s(text)
    hit = _PHONE_RE.search(s)
    if not hit:
        return "", ""
    raw = hit.group(1)
    phone = re.sub(r"[\s-]", "", raw) if raw.startswith("1") else raw.replace(" ", "")
    rest = _PHONE_LABEL_RE.sub(" ", s[:hit.start()] + " " + s[hit.end():])
    rest = re.sub(r"[\s,，;；:：、/]+", " ", rest).strip()
    return (rest.split(" ")[0] if rest else ""), phone


#: 待录入单那一格 ← 审单详情那一项（只补合同上没写的）
_FROM_INBOX = (("salesman", "salesman"), ("delivery_date", "delivery_date"),
               ("delivery_address", "delivery_address"), ("packaging", "packaging"), ("transport", "transport"))


def enrich(conn, order_id, draft: dict, *, values: dict | None = None) -> dict:
    """合同上没写的几格用这一单的审单详情与本机客户资料补上（回一份新的，不改传进来的）：
    业务员、交货日期、送货地址、包装、提货方式 ← 审单详情（`bll/inbox/order_values`：人填的 > 有着落的）；
    联系人、电话 ← 审单详情「联系人电话」（新建客户那一块预填）；ERP 客户编号 ← 本机客户资料（插件从 ERP 同步来的编号）。
    补了哪几格记在 `from_inbox`（录单窗那一格的出处）。合同上写了的一格不动（已制合同是人核过的那一份）。读不出不抛。

    照「单据格式」读出来的大厂生产加工单（`read_by == FORMAT_READ`，2026-12-07 第 5 条）另有三样：
    同一单「已制合同」里那份委托加工合同核单价、补合同号与附加计费（`client_contract`）；审单详情读到的加工要求原句压过单子上的
    订单说明（计划拍板「审单详情读到的 txt 那几句压过它」）；单价还空着的照这家客户的约定价补（`agreed_prices`，所有待录入单都走）。"""
    out = dict(draft or {})
    result = None
    if values is None:
        from bll.inbox.order_values import evaluate, order_values

        try:
            if out.get("read_by") == FORMAT_READ and conn is not None and order_id is not None:
                result = evaluate(conn, order_id)
            values = order_values(conn, order_id, result=result)
        except Exception:  # noqa: BLE001 - 补不上照旧
            values = {}
    if out.get("read_by") == FORMAT_READ and conn is not None:
        out = _with_client_contract(conn, order_id, out)
        quotes = list(dict.fromkeys(_s(q) for q in (getattr(result, "requirements", None) or []) if _s(q)))
        if quotes:
            out["requirements"] = quotes
            out.setdefault("from_inbox", [])
            out["from_inbox"] = [*out["from_inbox"], "requirements"]
    if conn is not None:
        out = agreed_prices(conn, out)
    filled = list(out.get("from_inbox") or [])
    for key, inbox_key in _FROM_INBOX:
        got = values.get(inbox_key)
        if got and not _s(out.get(key)):
            out[key] = _s(got[0])
            if key not in filled:
                filled.append(key)
    phone = values.get("contact_phone")
    if phone:
        rep, tel = phone_parts(phone[0])
        if tel and not _s(out.get("customer_tel")):
            out["customer_tel"] = tel
            filled.append("customer_tel")
        if rep and not _s(out.get("customer_rep")):
            out["customer_rep"] = rep
            filled.append("customer_rep")
    if not _s(out.get("customer_no")) and conn is not None:
        try:
            from bll.erp_entry import customer_no_for

            number = customer_no_for(conn, out.get("customer"))
        except Exception:  # noqa: BLE001
            number = ""
        if number:
            out["customer_no"] = number
    if filled:
        out["from_inbox"] = filled
    return out


def _with_client_contract(conn, order_id, draft: dict) -> dict:
    """这一单「已制合同」里除了要录的这一份之外，甲方与需方是同一家的委托加工合同：拿它核单价、补合同号与附加计费
    （`client_contract.apply`；核了几组记在 `client_contract`）。没有、读不出、甲方不对照旧。"""
    from bll import erp_entry
    from bll.ai.tools import name_of
    from bll.erp_api import client_contract
    from bll.store import blobs

    # 要录的这一份（几份合成一张录的是那几份，2026-12-14 `source_files`）不拿来核自己
    mine = {_s(draft.get("source_file"))} | {_s(n) for n in draft.get("source_files") or []}
    mine.discard("")
    try:
        ids = erp_entry.final_contract_ids(conn, order_id)
    except Exception:  # noqa: BLE001 - 列不出就不核
        return draft
    for fid in ids:
        row = conn.execute("SELECT * FROM files WHERE id = ?", (fid,)).fetchone()
        if row is None:
            continue
        name = name_of(dict(row))
        if name in mine:
            continue
        try:
            path, _note = blobs.materialize(conn, dict(row))
        except Exception:  # noqa: BLE001 - 取不回来就不核这一份
            continue
        cc = client_contract.read(path) if path else None
        if cc is None or not client_contract.same_party(cc, draft.get("customer")):
            continue
        out, tally = client_contract.apply(draft, cc)
        out["client_contract"] = {"file": name, **tally}
        return out
    return draft


def agreed_prices(conn, draft: dict) -> dict:
    """单价还空着的那几行照这家客户的约定价补（2026-12-07 第 5 条，用户拍板「先按照约定价，填不出的人来」）：
    价目表照报价那一套挑（`pricing.engine.pick_price_book`：这家客户自己的表优先，其次「其余客户」那张），每一行照
    `match_price_item` 对基价那一行（成本模型自动算的不算约定价、不用）。补上的记出处「约定价」，录单窗里摆出来、能改；
    对不上的照旧空着，录单窗里人填。回一份新的待录入单；读不出照旧。"""
    items = [dict(r) if isinstance(r, dict) else r for r in draft.get("items") or []]
    blank = [i for i, r in enumerate(items) if isinstance(r, dict) and not _s(r.get("unit_price"))
             and not _s(r.get("price_note"))]
    if not blank:
        return draft
    try:
        from bll.pricing import engine

        row = conn.execute("SELECT id FROM customers WHERE name = ?", (_s(draft.get("customer")),)).fetchone()
        tables = engine.load_tables(conn, customer_id=int(row["id"]) if row else None)
    except Exception:  # noqa: BLE001 - 价目表读不出：照旧空着，人填
        return draft
    if not tables.items:
        return draft
    from bll.numfmt import parse_num

    changed = False
    for i in blank:
        it = items[i]
        line = {"product_config": _s(it.get("product_config")), "width_mm": parse_num(it.get("width_mm")),
                "height_mm": parse_num(it.get("height_mm")), "qty": parse_num(it.get("qty"))}
        hit, _why = engine.match_price_item(tables.items, line)
        if hit is not None and hit.get("unit_price") is not None:
            it["unit_price"] = _n(hit["unit_price"])
            it["price_from"] = "约定价"
            changed = True
    if not changed:
        return draft
    out = dict(draft)
    out["items"] = items
    return out
