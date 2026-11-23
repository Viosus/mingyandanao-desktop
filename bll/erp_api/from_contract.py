"""员工开好的成品合同（资源页「已制合同」那一格）读成一份待录入单，好录进 ERP（2026-11-18）。

读法借规则学习那一份（`bll/rules/contract_diff.read_contract`：加工承揽合同 .xls / .xlsx、厂里合同另存成的 PDF），
这里只把它读出来的东西换成待录入单的形状（同 `bll/erp_entry.draft_from_form` 交出的那几个键）。一个数不编：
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

**只录加工承揽合同**（2026-11-23 用户：「录入的是加工承揽合同」）：借来的那份读法凡是有逐片表的 Excel 都读得出
（订单、对账单、订货明细、外协单、客户的料单），原先放进「已制合同」的哪一种都会被当成合同录进 ERP——外协单录进去就是
把外协厂家当客户、把外协价当卖价开了一张销售订单。现在读出逐片之后再认一眼抬头（`looks_like_contract`：只看单据自己
写的字、不看文件名，同 `pdf_contract.is_contract_pdf`），不是加工承揽合同的照实说、不录。PDF 自己的字过了
`is_contract_pdf` 的不再认第二遍；没过的（扫描件、别的单据的 PDF）排成 Excel 之后认。
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

from bll.numfmt import fmt_num

#: 扫描件最多认几页（合同那一张 + 附着的明细，一般一页；超出这一份限度的页不认）
_SCAN_PAGES = 20
#: 认抬头时每张工作表看前几行（加工承揽合同的标题在第 2 行、供方需方在第 3～4 行）
_HEAD_ROWS = 15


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


def looks_like_contract(path: str) -> bool:
    """这份 Excel 是不是加工承揽合同：哪一张工作表的前 `_HEAD_ROWS` 行里写着「承揽合同」，或者「供方」「需方」都在
    （订单、对账单、订货明细写的是「客户名称」，外协单写的是「外协厂家」）。只认单据自己的抬头，不看文件名。

    格子读不出来（判不了）回 True：这道闸挡的是别的单据，读不出不是证据——能不能录由前面读没读出逐片说了算。
    手上读得出逐片的 16 份加工承揽合同（samples、docs 与比对组）都认得出；订单、对账单、外协单、料单、委外单一份都不认。"""
    import re

    try:
        from bll.check.table_read import read_grids
        from bll.formats.sniff import sheet_format

        grids = read_grids(path, fmt=sheet_format(path))
    except Exception:  # noqa: BLE001 - 读不出就当判不了
        return True
    if not grids:
        return True
    for _name, grid, *_rest in grids:
        head = re.sub(r"\s+", "", "".join(str(c or "") for row in grid[:_HEAD_ROWS] for c in row))
        if "承揽合同" in head or ("供方" in head and "需方" in head):
            return True
    return False


def not_contract_said(shown: str, *, scanned: bool = False) -> str:
    """不是加工承揽合同的那一句（只说结果与原因）。"""
    if scanned:
        return f"「{shown}」是扫描件，没认出加工承揽合同的抬头，没有录进 ERP。"
    return f"「{shown}」不是加工承揽合同，没有录进 ERP。"


def _scan_as_doc(path: str, shown: str, *, should_stop=None, judge: bool = True):
    """PDF 读不出字、或读不出逐片明细：照原样排版那条路认字（扫描页交给视觉模型、有文字层的页零模型）、排成一份临时 Excel，
    再按 Excel 读成合同。

    回 (doc, 为什么没认成, 这份 PDF 是不是扫描件)。认成了话是空串；没认成 doc 是 None，话由调用方决定（没话 = 照原来那句说）。
    `judge`：排出来的那份 Excel 读出了逐片、抬头却不是加工承揽合同的不录（PDF 自己的字已经过了 `is_contract_pdf` 时不用再认）。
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
            return None, "已停下，没有录进 ERP。", False
        if fail:
            return None, fail, False
        if not pages:
            return None, "这份 PDF 一页都没有。", False
        # 认过的扫描页 `vision` 写着模型名，没认成的还整页贴图（`picture_why == "scan"`）——两样都没有 = 有文字层
        unread = [i for i, g in enumerate(pages, start=1)
                  if getattr(g, "picture", b"") and getattr(g, "picture_why", "") == "scan"]
        is_scan = bool(unread) or any(getattr(g, "vision", "") for g in pages)
        try:
            total = int(total or 0)
        except (TypeError, ValueError):
            total = 0
        if total > len(pages):
            return None, f"「{shown}」有 {total} 页，只读了前 {len(pages)} 页，没有录进 ERP。", is_scan
        if unread:
            why = next((str(getattr(pages[i - 1], "vision_note", "") or "") for i in unread
                        if str(getattr(pages[i - 1], "vision_note", "") or "")), "")
            nums = "、".join(str(i) for i in unread)
            tail = f"：{why.rstrip('。')}" if why else ""
            return None, f"「{shown}」第 {nums} 页是扫描件，没认出字{tail}，没有录进 ERP。", True
        wb, _stats = pdf_excel.build_workbook(pages, params)
        tmpdir = Path(tempfile.mkdtemp(prefix="erpf_scan_"))
        try:
            out = tmpdir / f"{Path(path).stem}_认字.xlsx"
            wb.save(str(out))
            doc = read_contract(str(out), shown)
            other = bool(judge and doc.ok and doc.pieces and not looks_like_contract(str(out)))
        finally:
            # 读法里那份 xlrd 工作簿攥着 zip 句柄（互相引用，等垃圾回收才关）：不先收掉，Windows 上那个临时目录删不掉、
            # 每录一份扫描件就在临时目录里留一份（2026-11-21 跑用例时在仓库根上攒了一排 erpf_scan_*）
            import gc

            gc.collect()
            shutil.rmtree(tmpdir, ignore_errors=True)
    except Exception as exc:  # noqa: BLE001 - 认字这条路过不去：照原来那句说
        print(f"[from_contract] 扫描件认字失败 {shown}: {exc!r}", file=sys.stderr, flush=True)
        return None, "", False
    if other:
        return None, not_contract_said(shown, scanned=is_scan), is_scan
    return doc, "", is_scan


def draft_from_file(path, name: str = "", *, should_stop=None) -> tuple[dict | None, str]:
    """(待录入单, "") 或 (None, 一句为什么没读成)。永不抛。

    扫描件读出来的那一份带 `scanned: True`：数是视觉模型认的，录之前要人逐行核对（`activity/erp_push_flow` 先弹
    「核对明细」那一窗，`bll/erp_api/scan_review`；2026-11-21 用户拍板「窗里能改、逐行勾核对」，同 2026-08-27 那条）。"""
    from bll.rules.contract_diff import read_contract

    shown = name or Path(str(path)).name
    doc = read_contract(path, shown)
    scanned = False
    is_pdf = _is_pdf(str(path))
    if not is_pdf and doc.ok and doc.pieces and not looks_like_contract(str(path)):
        return None, not_contract_said(shown)
    if not doc.ok or not doc.pieces:
        if is_pdf:
            # PDF 自己的字过了 `is_contract_pdf`（doc.ok）就是加工承揽合同；没过的排成 Excel 之后再认抬头
            got, said, is_scan = _scan_as_doc(str(path), shown, should_stop=should_stop, judge=not doc.ok)
            if said:
                return None, said
            if got is not None:
                doc, scanned = got, bool(is_scan)
        if not doc.ok:
            if scanned:
                return None, f"「{shown}」是扫描件，没读出厂里那种加工承揽合同的字，没有录进 ERP。"
            return None, "；".join(n.rstrip("。") for n in doc.notes) + "。" if doc.notes else f"「{shown}」读不出来。"
        if not doc.pieces:
            if scanned:
                return None, f"「{shown}」是扫描件，没读出逐片明细，没有录进 ERP。"
            return None, f"「{shown}」里没读出逐片明细，没有录进 ERP。"
    head = doc.head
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
    return draft, ""
