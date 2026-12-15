"""按订单文件夹报价：用审单、整理功能已经读出来的东西出价（2026-12-07）。

用户原话：「有人反映报价功能里面有大量条目读不出来的情况，需要有两条路径改进：1. 可以直接选择订单文件夹进行报价，
这样就可以调用审单和整理功能里的信息。2. 加强功能本身的读取功能。」这里是第 1 条（第 2 条在 `inputs.items_from_sources`、
`grid_items`、`box_items`）。

原先「这一单的报价」只认库里解析入库过的料单（`service.new_from_order`）——而大多数文件夹里的东西没解析入库
（下单资料扫描件、聊天截图、客户自己的表），一开就是空的。审单早把这些读过了（读后记录按文件内容存在公司库），
整理功能填合同时把几份原件并成了一份（规则、程序算价、落地前核对一样不少），人还在审单详情的合同预览上改过字。
这里按先后取**一份**逐片来源，同一批玻璃不算两遍：

1. **整理功能填的合同**（`contract_draft.filled_base`，合同 / 不附明细的合同 / 订单那几种里最先有的一份），
   连人在合同预览上改过的字（`doc_preview.collect(filled=…)`，同审单详情那张预览一份取数）。出处「整理」，要人勾；
   人在预览上改过的那一格是「人填」。这一份是本机缓存（整理功能在哪台电脑上填的，哪台才有）。
2. **库里的料单**（`engine.material_lists_for_quote`，同一批的两种写法只留一份），套上人在预览上改的字。出处「原件」。
3. **合同价档**（签过字的合同只有价档、没有逐片时）：一档一条、按那一档的面积报。出处「原件」。
4. **审单读到的逐行尺寸**（`inbox.service.evaluate` 的 `products`，零模型、只读读后记录）：几份文件各读出一批的，
   **同一批玻璃只算一份**（`_dedupe_groups`：两批的「编号 + 宽 + 高」一半以上对得上就是同一批，留原件上照抄的、行多的那一批），
   不是同一批的并起来。生产任务单行出处「原件」，模型读的出处「审单」，要人勾。
5. **文件夹里的文件直接读**（前面都没有时；`fetch=True` 才取件）：程序读得了的那几种（Excel、Word、文字版 PDF、CSV……）
   按报价自己的读法读；扫描件、图片**不叫模型**抄字（审单没读过就不读，说一句）；Excel 的表头与行照导入那一份认
   （`column_map`：记过的照读，没记过的问一次、记下来——2026-12-15 第三笔用户「没见过的也问」）；几份之间同样按批去重。

文件夹里的图纸（DWG / DXF）**另读、只并孔与门夹**（`inputs.merge_drawings(keep_alone=False)`）：编号对上料单那几行的，
孔、缺口、门夹、孔径、形状、弯弧半径料单没写才取图纸的；图纸上别的编号**不算进来**（文件夹里的立面图常常画着整栋楼），
只说个数。前面一条逐片都没有时，图纸上读出的玻璃全列上（出处「图纸」，要人勾）。第 1 条那一份不再并图纸
（整理功能填的时候已经把图上数的孔与门夹写进编号了）。

纯 bll、零 Qt、不写库；只在第 5 条与读图纸时取件（`blobs.materialize`，云端为真）。审单那一步不调模型。
"""

from __future__ import annotations

import hashlib
import sys
from dataclasses import dataclass, field
from pathlib import Path

from bll.quote_core.model import QuoteItem, Source
from bll.quote_core.num import D

#: 条目取自哪儿（数据，摆在报价页「要报价的文件」下面那一行）
USED_FILLED = "整理功能填的合同"
USED_LIBRARY = "库里的料单"
USED_TIERS = "合同价档"
USED_AUDIT = "审单读到的尺寸"
USED_FILES = "文件夹里的文件"
USED_DRAWING = "文件夹里的图纸"
#: 一条都没读出来那一句（结果，铁律 12：只说原因）
NOTHING = "这一单的文件夹里没读出逐片明细：库里没有料单，审单、整理功能也还没读出尺寸。"
NO_ORDER = "没有这个订单。"

FROM_TEXT = "原件"
FROM_FILLED = "整理"
FROM_AUDIT = "审单"
BY_HAND = "人填"

#: 两批玻璃「编号 + 宽 + 高」对上多少就算同一批（按少的那一批算）
SAME_BATCH_SHARE = 0.5


def _log(msg: str) -> None:
    print(f"[quote.from_folder] {msg}", file=sys.stderr, flush=True)


@dataclass
class FolderRead:
    """读一单文件夹的结果：条目、取自哪儿、要人看的那几句；一条都没读出来时 `said` 写原因。"""

    order_id: int
    title: str = ""
    customer: str = ""
    items: list = field(default_factory=list)
    problems: list = field(default_factory=list)
    #: 取自哪儿（「整理功能填的合同」「审单读到的尺寸：《下单资料.pdf》」……），几样用「、」接
    used: str = ""
    said: str = ""


# ================================================================ 套人在合同预览上改过的字

#: 预览上表体那几格（`doc_preview._ITEM_ROLES`）→ 报价条目的字段与出处那一格
_ROLE_FIELD = {"glass_no": ("glass_no", "glass_no"), "height": ("height_mm", "height"),
               "width": ("width_mm", "width"), "qty": ("qty", "qty")}


def _apply_preview_edits(item: QuoteItem, ref: str, edits: dict, orig_config: str = "") -> None:
    """人在审单详情合同预览上改过的那几格套进条目、出处写「人填」（`edits` = `doc_preview.load_edits` 那一份）。"""
    cells = (edits.get("items") or {}).get(str(ref)) or {}
    for role, text in cells.items():
        got = _ROLE_FIELD.get(role)
        if not got:
            continue
        attr, key = got
        text = str(text or "").strip()
        if attr == "glass_no":
            item.glass_no = text
        elif attr == "qty":
            v = D(text)
            item.qty = int(v) if v is not None and v == int(v) and v > 0 else None
        else:
            setattr(item, attr, D(text))
        if text:
            item.status[key] = BY_HAND
        else:
            item.status.pop(key, None)
    configs = edits.get("configs") or {}
    orig = orig_config or item.config
    if orig in configs and str(configs[orig]).strip():
        item.config = str(configs[orig]).strip()
        item.status["config"] = BY_HAND


def _int(value) -> int | None:
    v = D(value)
    if v is None or v != int(v) or v <= 0:
        return None
    return int(v)


def _finish(item: QuoteItem) -> QuoteItem:
    from bll.quote.inputs import fill_processes, process_text

    return fill_processes(item, process_text(item))


# ================================================================ 1. 整理功能填的合同

def _from_filled(conn, order_id: int, edits: dict) -> tuple[list[QuoteItem], str]:
    """(条目, 那一份里的客户)。没有填过回 ([], "")。"""
    from bll.formats import contract_draft
    from bll.inbox import doc_preview

    for layout in ("contract", "contract_flat", "order"):
        try:
            base = contract_draft.filled_base(int(order_id), layout)
        except Exception as exc:  # noqa: BLE001 - 本机缓存读坏了就当没填过
            _log(f"整理功能填的那一份读不出 {order_id}/{layout}: {exc!r}")
            base = None
        if not base:
            continue
        try:
            data, _values, _keys = doc_preview.collect(conn, int(order_id), layout, inbox=None, edits=edits,
                                                       priced=True, filled=base, auto_quote=False)
        except Exception as exc:  # noqa: BLE001 - 拼不成就当没有，往下一样
            _log(f"整理功能填的那一份拼不成 {order_id}/{layout}: {exc!r}")
            continue
        items: list[QuoteItem] = []
        for n, row in enumerate(data.get("items") or [], start=1):
            if not isinstance(row, dict):
                continue
            no = str(row.get("glass_no") or "").strip()
            cfg = str(row.get("product_config") or "").strip()
            w, h, q = D(row.get("width_mm")), D(row.get("height_mm")), _int(row.get("qty"))
            if w is None and h is None and not no and not cfg:
                continue
            st = {k: FROM_FILLED for k, ok in (("glass_no", bool(no)), ("config", bool(cfg)), ("width", w is not None),
                                                ("height", h is not None), ("qty", q is not None)) if ok}
            orig = str(row.get("_orig_config") or "")
            if orig and orig != cfg:
                st["config"] = BY_HAND
            cells = (edits.get("items") or {}).get(str(row.get("_ref") or "")) or {}
            for role in cells:
                got = _ROLE_FIELD.get(role)
                if got and str(cells[role]).strip():
                    st[got[1]] = BY_HAND
            items.append(_finish(QuoteItem(
                key=f"Z{n}", glass_no=no, config=cfg, width_mm=w, height_mm=h, qty=q,
                remark=str(row.get("remark") or "").strip(),
                source=Source("paste", f"filled#{n}", f"整理功能填的合同第 {n} 行"), status=st)))
        if items:
            return items, str(data.get("customer") or "").strip()
    return [], ""


# ================================================================ 2 / 3. 库里的料单、合同价档

def _from_library(conn, order_id: int, edits: dict) -> list[QuoteItem]:
    from bll.pricing import engine

    _ids, _dropped, lines = engine.material_lists_for_quote(conn, int(order_id))
    if not lines:
        return []
    params = engine.load_quote_params(conn=conn)
    items = engine.items_from_lines(lines, prefer_given_area=params.rounding == "area_first")
    for it in items:
        it.status = {**it.status, **{k: FROM_TEXT for k in ("qty", "width", "height", "area")
                                     if k not in it.status}}
        if it.material_line_id is not None:
            _apply_preview_edits(it, f"line:{it.material_line_id}", edits)
    return items


def _from_tiers(conn, order_id: int) -> list[QuoteItem]:
    from bll.exports_order import contract_price_items

    try:
        tiers, _extras, _totals = contract_price_items(conn, int(order_id))
    except Exception as exc:  # noqa: BLE001
        _log(f"合同价档读不出 {order_id}: {exc!r}")
        return []
    out: list[QuoteItem] = []
    for n, t in enumerate(tiers or [], start=1):
        area = D(t.get("area_m2"))
        cfg = str(t.get("config") or "").strip()
        if area is None or area <= 0 or not cfg:
            continue
        out.append(_finish(QuoteItem(
            key=f"T{n}", config=cfg, total_area_m2=area, remark=str(t.get("size_tier") or "").strip(),
            source=Source("paste", f"tier#{n}", f"合同价档第 {n} 档"),
            status={"config": FROM_TEXT, "area": FROM_TEXT})))
    return out


# ================================================================ 4. 审单读到的逐行尺寸

def _group_prefix(source: str) -> str:
    return "A" + hashlib.sha1(str(source or "").encode("utf-8")).hexdigest()[:6] + "-"


def _from_audit(conn, order_id: int) -> tuple[list[tuple[str, list[QuoteItem]]], str]:
    """[(来源名, 这一份读出的条目)] 与审单认出的客户名。按来源分批，调用方去重。"""
    from bll.inbox import service as inbox_service

    try:
        res = inbox_service.evaluate(conn, int(order_id))
    except Exception as exc:  # noqa: BLE001 - 审单那边算不出就当没有
        _log(f"审单结论算不出 {order_id}: {exc!r}")
        return [], ""
    if res is None:
        return [], ""
    groups: dict[str, list] = {}
    order: list[str] = []
    for p in getattr(res, "products", None) or []:
        if not getattr(p, "row", False) or not p.has_size:
            continue
        src = str(getattr(p, "source", "") or "") or "审单"
        if src not in groups:
            groups[src] = []
            order.append(src)
        groups[src].append(p)
    out: list[tuple[str, list[QuoteItem]]] = []
    for src in order:
        pieces = groups[src]
        items: list[QuoteItem] = []
        pre = _group_prefix(src)
        for n, p in enumerate(pieces, start=1):
            # 库里的任务单那几行（没有原文片段、不是要人核的）是原件；模型读的、图纸上程序读的是「审单」
            status = FROM_TEXT if not getattr(p, "quote", "") and not getattr(p, "review", False) else FROM_AUDIT
            remark = f"各边 {p.sides}" if getattr(p, "sides", "") else ""
            w, h = D(p.width), D(p.height)
            q = _int(p.qty)
            st = {k: status for k, ok in (("glass_no", bool(p.no)), ("config", bool(p.name)), ("width", w is not None),
                                           ("height", h is not None), ("qty", q is not None)) if ok}
            items.append(_finish(QuoteItem(
                key=f"{pre}{n}", glass_no=str(p.no or "").strip(), config=str(p.name or "").strip(),
                width_mm=w, height_mm=h, qty=q, remark=remark,
                source=Source("paste", f"audit#{pre}{n}", f"审单读到的{src}第 {n} 行"), status=st)))
        out.append((src, items))
    # 审单抄下的原文里没标宽高、只写了两个数的照本厂「没标宽高的尺寸照书写先后」摆（2026-12-08，`size_order`）
    from bll.quote import box_items, size_order

    size_order.orient([it for _src, its in out for it in its], [box_items.pieces_text(groups[src]) for src in order])
    return out, str(getattr(res, "customer_label", "") or "").strip()


# ================================================================ 同一批玻璃只算一份

def _batch_keys(items: list[QuoteItem]) -> set:
    from bll.dwg.features import norm_no

    keys = set()
    for it in items:
        w = int(round(float(it.width_mm))) if it.width_mm is not None else None
        h = int(round(float(it.height_mm))) if it.height_mm is not None else None
        no = norm_no(it.glass_no) if it.glass_no else ""
        keys.add((no, w, h) if no else ("", w, h, it.qty))
    return keys


def _trusted(items: list[QuoteItem]) -> bool:
    from bll.quote.service import needs_look

    return bool(items) and not any(needs_look(i) for i in items)


def _dedupe_groups(groups: list[tuple[str, list[QuoteItem]]], problems: list[str]
                   ) -> list[tuple[str, list[QuoteItem]]]:
    """几份来源各读出的一批：一批的「编号 + 宽 + 高」（没编号的「宽 + 高 + 片数」）一半以上和已留下的一批对得上，
    就是同一批货的另一种写法（下单资料与料单、合同与明细），只算一份——先留原件上照抄的、再留行多的。"""
    ranked = sorted([g for g in groups if g[1]], key=lambda g: (not _trusted(g[1]), -len(g[1])))
    kept: list[tuple[str, list[QuoteItem], set]] = []
    for name, items in ranked:
        keys = _batch_keys(items)
        twin = next((k for k in kept if len(keys & k[2]) >= SAME_BATCH_SHARE * min(len(keys), len(k[2]))), None)
        if twin is not None:
            problems.append(f"{name}和{twin[0]}写的是同一批玻璃，只算一份。")
            continue
        kept.append((name, items, keys))
    return [(name, items) for name, items, _k in kept]


# ================================================================ 5. 取件直接读、图纸

def _fetch(conn, row: dict) -> tuple[str, str]:
    """(本机路径, 没取回来的原因)。"""
    from bll.store import blobs

    try:
        local, why = blobs.materialize(conn, row)
    except Exception as exc:  # noqa: BLE001 - 取件出错只说人话
        _log(f"取件失败 {row.get('id')}: {exc!r}")
        return "", "取这份文件时出错了"
    return (str(local), "") if local else ("", str(why or "找不到这份文件"))


def _is_drawing_row(row: dict, name: str) -> bool:
    return str(row.get("doc_kind") or "") == "drawing" or Path(name).suffix.lower() in (".dwg", ".dxf")


def _folder_files(conn, order_id: int) -> list[dict]:
    from bll.store.customer_overview import order_file_rows

    try:
        return order_file_rows(conn, int(order_id))
    except Exception as exc:  # noqa: BLE001
        _log(f"这一单的文件列不出 {order_id}: {exc!r}")
        return []


def _from_files(conn, rows: list[dict], *, should_stop=None, problems: list[str]
                ) -> list[tuple[str, list[QuoteItem]]]:
    """文件夹里程序读得了的那几份（不含图纸），一份一批。扫描件、图片不叫模型抄字（Excel 认表照 `column_map`）。"""
    from bll.ai.tools import name_of
    from bll.quote.inputs import items_from_sources

    out: list[tuple[str, list[QuoteItem]]] = []
    failed: list[str] = []
    for row in rows:
        if should_stop is not None and should_stop():
            break
        name = name_of(row) or f"文件{row.get('id')}"
        if _is_drawing_row(row, name):
            continue
        path, why = _fetch(conn, row)
        if not path:
            failed.append(f"《{name}》（{why}）")
            continue
        items, said = items_from_sources([path], names={path: name}, conn=conn, allow_model=False,
                                         should_stop=should_stop)
        problems.extend(said)
        if items:
            out.append((f"《{name}》", items))
    if failed:
        problems.append("没取回来：" + "；".join(failed[:5]) + ("……" if len(failed) > 5 else ""))
    return out


def _drawing_items(conn, rows: list[dict], *, should_stop=None, problems: list[str]) -> list[QuoteItem]:
    """文件夹里的图纸读出的玻璃（`inputs.items_from_drawing`），键前面接按文件名算的前缀。"""
    from bll.ai.tools import name_of
    from bll.quote.inputs import items_from_drawing, source_prefix

    out: list[QuoteItem] = []
    for row in rows:
        if should_stop is not None and should_stop():
            break
        name = name_of(row) or f"文件{row.get('id')}"
        if not _is_drawing_row(row, name):
            continue
        path, why = _fetch(conn, row)
        if not path:
            problems.append(f"图纸《{name}》没取回来：{why}")
            continue
        items, said = items_from_drawing(path)
        local = Path(path).name
        problems.extend(s.replace(local, name) for s in said if "没读出玻璃配置" not in s)
        pre = source_prefix(name)
        for it in items:
            it.key = pre + it.key
            if it.source is not None:
                it.source = Source(it.source.kind, it.source.ref, it.source.label.replace(local, name))
        out.extend(items)
    return out


# ================================================================ 主流程

def _title(row: dict) -> str:
    no = str(row.get("order_no") or "")
    return (" ".join(p for p in (str(row.get("project_name") or ""), no) if p)
            or str(row.get("customer") or "").strip() or "订单（订单号未提供）")


def read_order_folder(conn, order_id: int, *, fetch: bool = True, audit: bool = True, should_stop=None) -> FolderRead:
    """读一单的文件夹 → `FolderRead`。不抛（库连不上那种由调用方接）。

    `fetch=False`：不取件（第 5 条与图纸都不读）；`audit=False`：不算审单结论（第 4 条）。两个都关 = 只读本机缓存与库里
    几条查询，快——报价页带着一单进门时先这样试一次（`quote_workbench.open_order`），读出来了当场开，没有才在后台全读。"""
    from bll.inbox import doc_preview
    from bll.quote.inputs import merge_drawings

    row = conn.execute("SELECT id, order_no, customer, project_name FROM orders WHERE id = ?",
                       (int(order_id),)).fetchone()
    if row is None:
        return FolderRead(order_id=int(order_id), said=NO_ORDER)
    row = dict(row)
    out = FolderRead(order_id=int(order_id), title=_title(row), customer=str(row.get("customer") or "").strip())
    try:
        edits = doc_preview.load_edits(conn, int(order_id))
    except Exception as exc:  # noqa: BLE001 - 预览上改的字读不出就当没改过
        _log(f"预览上改的字读不出 {order_id}: {exc!r}")
        edits = {}

    items, customer = _from_filled(conn, int(order_id), edits)
    if items:
        out.items, out.used = items, USED_FILLED
        out.customer = out.customer or customer
        return out

    items = _from_library(conn, int(order_id), edits)
    used = USED_LIBRARY if items else ""
    if not items:
        items = _from_tiers(conn, int(order_id))
        if items:
            used = USED_TIERS
            out.problems.append("这一单只有合同价档、没有逐片尺寸，按每一档的面积报。")
    if not items and audit:
        groups, audit_customer = _from_audit(conn, int(order_id))
        out.customer = out.customer or audit_customer
        kept = _dedupe_groups(groups, out.problems)
        if kept:
            items = [it for _name, part in kept for it in part]
            used = USED_AUDIT + "：" + "、".join(name for name, _part in kept)
    files = _folder_files(conn, int(order_id)) if fetch else []
    if not items and files:
        kept = _dedupe_groups(_from_files(conn, files, should_stop=should_stop, problems=out.problems), out.problems)
        if kept:
            items = [it for _name, part in kept for it in part]
            used = USED_FILES + "：" + "、".join(name for name, _part in kept)
    drawings = _drawing_items(conn, files, should_stop=should_stop, problems=out.problems) if files else []
    if drawings:
        if items:
            items = items + merge_drawings(items, drawings, out.problems, keep_alone=False)
        else:
            items = list(drawings)
            used = USED_DRAWING
    out.items, out.used = items, used
    if not items:
        out.said = NOTHING
    return out
