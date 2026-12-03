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

**不判格式，只看内容全不全**（2026-11-24 用户：「已制合同里总是会出现判定放入的文件不算加工承揽合同的情况，其实根本
不需要判定文件的格式，内容全就行了」；拍板「需方 + 逐片 + 单价」「外协单照录，放进去就是要录」）。取代 2026-11-23 那一道
「只录加工承揽合同」（`looks_like_contract` 只认前 15 行里的「承揽合同」或「供方」「需方」：标题是图片 / 页眉、写的是甲方乙方、
扫描认错一个字都被拦下）。现在借来的那份读法读得出的哪一种单据都照读（订单、对账单、外协单、料单），录不录只看
`content_problems`：读出了需方，读出了逐片明细，每一行都有产品名称、宽、高、数量、单价；缺哪一样就说缺哪一样、不录。
编号空着不算缺（ERP 楼层编号可空）。外协单写的是「外协厂家」不是需方，会被「没读出需方」拦下——那是内容不全，不是格式。
扫描件「认不全就不录」（页数超限、哪一页没认成字）照旧：那是读没读全，不是判格式。
"""

from __future__ import annotations

import re
import shutil
import sys
import tempfile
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


def _scan_as_doc(path: str, shown: str, *, should_stop=None):
    """PDF 读不出字、或读不出逐片明细：照原样排版那条路认字（扫描页交给视觉模型、有文字层的页零模型）、排成一份临时 Excel，
    再按 Excel 读成合同。

    回 (doc, 为什么没认成, 这份 PDF 是不是扫描件)。认成了话是空串；没认成 doc 是 None，话由调用方决定（没话 = 照原来那句说）。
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
        finally:
            # 读法里那份 xlrd 工作簿攥着 zip 句柄（互相引用，等垃圾回收才关）：不先收掉，Windows 上那个临时目录删不掉、
            # 每录一份扫描件就在临时目录里留一份（2026-11-21 跑用例时在仓库根上攒了一排 erpf_scan_*）
            import gc

            gc.collect()
            shutil.rmtree(tmpdir, ignore_errors=True)
    except Exception as exc:  # noqa: BLE001 - 认字这条路过不去：照原来那句说
        print(f"[from_contract] 扫描件认字失败 {shown}: {exc!r}", file=sys.stderr, flush=True)
        return None, "", False
    return doc, "", is_scan


def _rows_text(rows: list[int]) -> str:
    named = "、".join(str(i) for i in rows[:_ROWS_NAMED])
    more = f"等 {len(rows)} 行" if len(rows) > _ROWS_NAMED else "行"
    return f"第 {named} {more}"


def content_problems(doc) -> list[str]:
    """内容全不全（2026-11-24 用户拍板「需方 + 逐片 + 单价」）：缺的一条一句（不带句号）；空 = 能录。
    行号从 1 数（同 `order_push.Plan.problems` 的说法）；编号空着不算缺。"""
    out: list[str] = []
    if not _s((getattr(doc, "head", None) or {}).get("customer")):
        out.append("没读出需方")
    pieces = list(getattr(doc, "pieces", None) or ())
    if not pieces:
        out.append("没读出逐片明细")
        return out
    for label, attr in (("产品名称", "product"), ("宽", "width"), ("高", "height"), ("数量", "qty"),
                        ("单价", "unit_price")):
        rows = [i for i, p in enumerate(pieces, start=1) if getattr(p, attr, None) in (None, "")
                or (attr == "product" and not _s(getattr(p, attr, None)))]
        if rows:
            out.append(f"{_rows_text(rows)}没写{label}")
    return out


def content_said(shown: str, missing: list[str]) -> str:
    """内容不全的那一句（只说结果与原因）。"""
    return f"「{shown}」缺：{'；'.join(missing)}，没有录进 ERP。"


def draft_from_file(path, name: str = "", *, should_stop=None) -> tuple[dict | None, str]:
    """(待录入单, "") 或 (None, 一句为什么没读成)。永不抛。

    扫描件读出来的那一份带 `scanned: True`：数是视觉模型认的，录之前要人逐行核对（`activity/erp_push_flow` 先弹
    「核对明细」那一窗，`bll/erp_api/scan_review`；2026-11-21 用户拍板「窗里能改、逐行勾核对」，同 2026-08-27 那条）。"""
    from bll.rules.contract_diff import read_contract

    shown = name or Path(str(path)).name
    doc = read_contract(path, shown)
    scanned = False
    is_pdf = _is_pdf(str(path))
    if not doc.ok or not doc.pieces:
        if is_pdf:
            # PDF 自己的字读不出逐片（扫描件、厂里合同以外的单据）：排成 Excel 再读（不认抬头，2026-11-24）
            got, said, is_scan = _scan_as_doc(str(path), shown, should_stop=should_stop)
            if said:
                return None, said
            if got is not None:
                doc, scanned = got, bool(is_scan)
        if not doc.ok:
            if scanned:
                return None, f"「{shown}」是扫描件，没读出字，没有录进 ERP。"
            return None, "；".join(n.rstrip("。") for n in doc.notes) + "。" if doc.notes else f"「{shown}」读不出来。"
        if not doc.pieces:
            if scanned:
                return None, f"「{shown}」是扫描件，没读出逐片明细，没有录进 ERP。"
            return None, f"「{shown}」里没读出逐片明细，没有录进 ERP。"
    missing = content_problems(doc)
    if missing:
        return None, content_said(shown, missing)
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
    补了哪几格记在 `from_inbox`（录单窗那一格的出处）。合同上写了的一格不动（已制合同是人核过的那一份）。读不出不抛。"""
    out = dict(draft or {})
    if values is None:
        from bll.inbox.order_values import order_values

        try:
            values = order_values(conn, order_id)
        except Exception:  # noqa: BLE001 - 补不上照旧
            values = {}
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
