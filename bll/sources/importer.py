"""导入一份文件：识别格式 → 选解析器 → 入库 → 归档。

三个入口共用这一条路（别再各写一遍）：
- 用户把文件拖进对话（`FileDropCard`）
- 用户从已链接的客户文件夹里挑（`SourcePicker`）
- AI 调 `import_file` 工具

`tools/import_samples.py` **保持原样不动**——`test_gold_shandong` 那套金标准
对账依赖它现在的行为，动它就是拿金标准冒险。

四条口径：

1. **认不出格式就不解析**，只登记档案并如实说（铁律 3）。
2. **扫描件与图片永远不自动解析入库**——2026-08-27 实测 qwen-vl 会把供需方认反、
   编造不存在的公司名，6 个字段最好只对 1 个（CLAUDE.md）。它们只能登记档案，
   识别结果另走「人工逐项核对」那条路。
3. **归档只复制不移动**：采纳入库的文件复制一份到 `<data_root>/archive/<客户>/
   <订单号>/`，原文件一个字节不动、绝不删。理由是共享盘断了、客户改了文件之后，
   历史单据仍要能回溯。
4. **重复导入不产生重复数据**：register_file 按 (sha256, 路径) 幂等，
   save_* 按 (order_id, file_id) 覆盖重写。
"""

from __future__ import annotations

import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from bll.config import load_app_config, load_sources_config
from bll.parsers.registry import detect_format
from bll.sources.scanner import can_auto_parse, classify_doc_kind
from bll.store import stores


@dataclass
class ImportResult:
    """一次导入的结果。`ok` 只表示流程走通，不表示数据没问题。"""

    ok: bool
    file_id: int | None
    #: 给用户看的中文人话（也会回灌给 AI）
    message: str
    fmt: str = ""
    doc_kind: str = ""
    order_id: int | None = None
    parsed: bool = False
    archived_to: str = ""


def _archive_root() -> Path:
    root = Path(str(load_app_config().get("data_root") or "D:/明之言ERPF系统_data"))
    return root / "archive"


def _archive_enabled() -> bool:
    try:
        cfg = load_sources_config() or {}
    except Exception:  # noqa: BLE001
        return True
    return bool(cfg.get("archive_on_import", True))


def _safe_dir_name(text: str) -> str:
    """把客户名/订单号变成能当目录名的字符串（中文保留，非法字符换成下划线）。"""
    bad = '<>:"/\\|?*'
    out = "".join("_" if ch in bad else ch for ch in (text or "").strip())
    out = out.strip(". ")
    return out[:80] or "未分类"


def archive_file(src: str | Path, *, customer: str = "", order_no: str = "") -> str:
    """把文件复制进归档目录。返回归档路径；复制不了就返回空串（不抛，不拦流程）。

    **只复制，不移动、不删原件**——原文件在客户目录里，那是只读的地盘。
    """
    src_path = Path(src)
    try:
        target_dir = _archive_root() / _safe_dir_name(customer) / _safe_dir_name(order_no)
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / src_path.name
        if target.exists() and target.stat().st_size == src_path.stat().st_size:
            return str(target)          # 已归档过同名同大小的，不重复复制
        shutil.copy2(src_path, target)
        return str(target)
    except OSError:
        # 归档失败不该拦住入库——数据进了库才是要紧的，归档是锦上添花
        return ""


def import_file(
    conn: sqlite3.Connection,
    path: str | Path,
    *,
    parse: bool = True,
    order_id: int | None = None,
    source_id: int | None = None,
) -> ImportResult:
    """导入一份文件。`parse=False` 即「只登记档案」。"""
    src = Path(path)
    if not src.is_file():
        return ImportResult(False, None, f"找不到文件：{src}")

    fmt = detect_format(src)
    if src.suffix.lower() == ".dxf":
        fmt = "dxf"
    doc_kind = classify_doc_kind(src.name)

    if not parse or not can_auto_parse(fmt):
        return _register_only(conn, src, fmt, doc_kind, order_id, source_id,
                              asked_to_parse=parse)

    try:
        if fmt in ("xls", "xlsx"):
            sniffed, parsed = _sniff_xls(src, doc_kind)
            if sniffed == "contract":
                return _import_contract(conn, src, fmt, source_id, contract=parsed)
            if sniffed == "material_list":
                return _import_material(conn, src, fmt, order_id, source_id, ml=parsed)
            # 两个解析器都读不出东西 → 如实说读不出，绝不硬塞给某个解析器
            res = _register_only(conn, src, fmt, doc_kind, order_id, source_id,
                                 asked_to_parse=False)
            res.message = (f"{src.name}：这份表格里既没读出合同价档、也没读出料单明细，"
                           f"已只登记档案。请人工确认它是什么单据。")
            return res
        if doc_kind == "task_sheet" or fmt == "pdf_text":
            return _import_task_sheets(conn, src, fmt, doc_kind, order_id, source_id)
        if fmt == "docx":
            # docx 此前是死胡同：配置说 auto_parse.docx=true、按文件名判成料单，
            # 却没有任何分支处理它，最后吐一句没头没尾的「已登记档案（没有解析内容）」
            # （2026-08-30 实测）。现在如实分两种：读得出文字就登记全文供检索，
            # 但**明说表格结构读不出来**；这不是解析失败，是能力边界。
            return _import_docx(conn, src, doc_kind, order_id, source_id)
    except ValueError as exc:
        # 解析器说不认识这份文件：如实转述，仍把档案登记上
        res = _register_only(conn, src, fmt, doc_kind, order_id, source_id,
                             asked_to_parse=False)
        res.message = f"解析不了这份文件（{exc}），已只登记档案。"
        return res
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        import sys

        print(f"[import] {src.name} 解析异常: {exc!r}", file=sys.stderr, flush=True)
        res = _register_only(conn, src, fmt, doc_kind, order_id, source_id,
                             asked_to_parse=False)
        res.message = "解析这份文件时出错了，已只登记档案；请人工确认文件内容。"
        return res

    return _register_only(conn, src, fmt, doc_kind, order_id, source_id,
                          asked_to_parse=parse)


# ---------------------------------------------------------------- 判这是什么单据

def _sniff_xls(src: Path, name_hint: str) -> tuple[str, object]:
    """看**内容**判一份 xls 是合同还是料单。返回 (类型, 已解析对象)。

    为什么不能只看文件名（2026-08-28 踩过）：真实样例里那份加工承揽合同叫
    `26.8.13山东冠鲁昌平区北七家镇歇甲庄村(A地块.xls`——**名字里一个「合同」都没有**，
    按名字分类会判成 unknown，再被兜底路由当成料单解析。把合同当料单解，产出的
    就是一堆假数据，正是铁律 3 要挡的事。

    现在的口径：文件名只决定**先试哪个解析器**（省一次解析），**结论一律由内容定**。
    两个都读不出实质内容就返回 ("", None)，由调用方如实说读不出，绝不硬塞。
    """
    from bll.parsers.xls_contract import parse_contract
    from bll.parsers.xls_material import parse_material_list

    order = ["contract", "material_list"]
    if name_hint == "material_list":
        order.reverse()

    for kind in order:
        try:
            if kind == "contract":
                c = parse_contract(src)
                if c.price_rows or (c.contract_no or "").strip():
                    return "contract", c
            else:
                ml = parse_material_list(src)
                if any(s.lines for s in ml.sheets):
                    return "material_list", ml
        except ValueError:
            continue        # 这个解析器不认，换下一个
    return "", None


# ---------------------------------------------------------------- 各类型

def _register_only(conn, src: Path, fmt: str, doc_kind: str,
                   order_id, source_id, *, asked_to_parse: bool) -> ImportResult:
    fid = stores.register_file(
        conn, src_path=src, kind=fmt, order_id=order_id,
        parse_status="registered")
    _tag_file(conn, fid, doc_kind=doc_kind, source_id=source_id, src=src)
    archived = ""
    if _archive_enabled():
        archived = archive_file(src, customer=_customer_of(conn, order_id),
                                order_no=_order_no_of(conn, order_id))
        if archived:
            conn.execute("UPDATE files SET archive_path = ? WHERE id = ?", (archived, fid))
    conn.commit()

    if asked_to_parse and not can_auto_parse(fmt):
        if fmt in ("pdf_scan", "image"):
            why = ("扫描件与图片的识别结果不可靠（会认错公司名、把数字读串），"
                   "不能自动入库，只登记了档案。要录入请人工逐项核对。")
        elif fmt in ("dwg", "dxf"):
            why = "图纸不在这里解析，只登记了档案；到图纸页打开它可以读图内文字。"
        elif fmt == "xls_html":
            why = ("这份文件名字叫 .xls，内容其实是网页表格（不少 ERP 的「导出 Excel」"
                   "是这么做的）。请在 Excel 或 WPS 里打开它另存为 .xlsx 再导一次；"
                   "本次只登记了档案。")
        elif fmt == "unknown":
            why = "认不出这是什么格式，只登记了档案，没有解析。"
        else:
            why = f"「{fmt}」这种格式还不能自动解析，只登记了档案。"
    else:
        why = "已登记档案（没有解析内容）。"

    return ImportResult(True, fid, f"{src.name}：{why}", fmt=fmt, doc_kind=doc_kind,
                        order_id=order_id, parsed=False, archived_to=archived)


def _import_contract(conn, src: Path, fmt: str, source_id, *, contract) -> ImportResult:
    """入库一份合同。`contract` 是 _sniff_xls 已经解析好的对象（不重复解析）。"""
    order_id = stores.upsert_order(
        conn, contract_no=contract.contract_no, customer=contract.customer,
        project_name=contract.project_name)
    fid = stores.register_file(conn, src_path=src, kind="contract_xls", order_id=order_id)
    _tag_file(conn, fid, doc_kind="contract", source_id=source_id, src=src)
    stores.save_contract(conn, contract, order_id=order_id, file_id=fid)
    _link_customer(conn, contract.customer)
    archived = _archive(conn, fid, src, contract.customer, contract.contract_no)
    conn.commit()

    return ImportResult(
        True, fid,
        f"{src.name}：已入库合同「{contract.contract_no or '未提供合同号'}」，"
        f"客户 {contract.customer or '未提供'}，价档 {len(contract.price_rows)} 行。",
        fmt=fmt, doc_kind="contract", order_id=order_id, parsed=True, archived_to=archived)


def _import_material(conn, src: Path, fmt: str, order_id, source_id, *,
                     ml) -> ImportResult:
    """入库一份料单。`ml` 是 _sniff_xls 已经解析好的对象（不重复解析）。"""
    fid = stores.register_file(conn, src_path=src, kind="material_xls", order_id=order_id)
    _tag_file(conn, fid, doc_kind="material_list", source_id=source_id, src=src)
    stores.save_material_list(conn, ml, order_id=order_id, file_id=fid)
    n = sum(len(s.lines) for s in ml.sheets)
    archived = _archive(conn, fid, src, _customer_of(conn, order_id),
                        _order_no_of(conn, order_id))
    conn.commit()

    price_note = "带单价" if ml.has_price else "无单价（下车间版）"
    # 解析器的提醒（如公式格没缓存值导致数字读成空）**必须带给用户**——
    # 报「已入库」却不说数字缺了，等于把失真藏起来（铁律 3）
    warn_note = ("　注意：" + "；".join(ml.warnings)) if ml.warnings else ""
    return ImportResult(
        True, fid,
        f"{src.name}：已入库料单，{len(ml.sheets)} 张分表共 {n} 行，{price_note}。"
        f"{warn_note}",
        fmt=fmt, doc_kind="material_list", order_id=order_id, parsed=True,
        archived_to=archived)


def _import_task_sheets(conn, src: Path, fmt: str, doc_kind: str,
                        order_id, source_id) -> ImportResult:
    from bll.parsers.pdf_task_sheet import parse_task_sheets

    sheets = parse_task_sheets(src)
    if not sheets:
        res = _register_only(conn, src, fmt, doc_kind, order_id, source_id,
                             asked_to_parse=False)
        res.message = f"{src.name}：这份 PDF 里没读出生产任务单，已只登记档案。"
        return res

    fid = stores.register_file(conn, src_path=src, kind="task_sheet_pdf", order_id=order_id)
    _tag_file(conn, fid, doc_kind="task_sheet", source_id=source_id, src=src)
    for ts in sheets:
        stores.save_task_sheet(conn, ts, order_id=order_id, file_id=fid)
    archived = _archive(conn, fid, src, _customer_of(conn, order_id),
                        _order_no_of(conn, order_id))
    conn.commit()

    # 备注在这里才真正「接住」（用户反馈第 19、1 条）：拆槽位回填 + 给话术库播种。
    # 以前这两步只有 CLI 调过，所以 remark_slots_json 是死列、话术库是空表。
    remarks_note = _backfill_remarks(conn)

    return ImportResult(
        True, fid, f"{src.name}：已入库生产任务单 {len(sheets)} 张。{remarks_note}",
        fmt=fmt, doc_kind="task_sheet", order_id=order_id, parsed=True,
        archived_to=archived)


def _backfill_remarks(conn) -> str:
    """备注槽位回填 + 话术库播种。出错不许拖垮导入本身——档案已经入库了。"""
    from bll.remarks.backfill import backfill_all

    try:
        return backfill_all(conn)
    except sqlite3.Error as exc:
        import sys

        print(f"[import] 备注回填失败: {exc!r}", file=sys.stderr, flush=True)
        return "（备注槽位与话术库这一步没跑成，可在设置页手动重跑。）"


def _import_docx(conn, src: Path, doc_kind: str, order_id, source_id) -> ImportResult:
    from bll.parsers.docx_io import docx_full_text

    try:
        text = docx_full_text(src)
    except Exception:  # noqa: BLE001 - 读不了按普通登记走
        text = ""
    res = _register_only(conn, src, "docx", doc_kind, order_id, source_id,
                         asked_to_parse=False)
    if text.strip():
        res.message = (f"{src.name}：已登记档案并读出 {len(text)} 字文字。"
                       "Word 里的表格结构还认不出料单的列，明细没有入库——"
                       "如果这是料单，请让对方给 Excel 版（.xls/.xlsx）。")
    else:
        res.message = (f"{src.name}：已登记档案，但这份 Word 里没读出文字"
                       "（可能整页是图片）。如果这是料单，请让对方给 Excel 版。")
    return res


# ---------------------------------------------------------------- 小工具

def _tag_file(conn, file_id: int, *, doc_kind: str, source_id, src: Path) -> None:
    """补上 doc_kind / source_id / mtime / size（增量扫描与阶段判定都要用）。"""
    try:
        stat = src.stat()
        mtime, size = stat.st_mtime, stat.st_size
    except OSError:
        mtime, size = None, None
    conn.execute(
        "UPDATE files SET doc_kind = ?, source_id = ?, mtime = ?, size_bytes = ?"
        " WHERE id = ?", (doc_kind, source_id, mtime, size, file_id))


def _archive(conn, file_id: int, src: Path, customer: str, order_no: str) -> str:
    if not _archive_enabled():
        return ""
    path = archive_file(src, customer=customer, order_no=order_no)
    if path:
        conn.execute("UPDATE files SET archive_path = ? WHERE id = ?", (path, file_id))
    return path


def _link_customer(conn, customer: str) -> None:
    """合同里的客户名顺手建档（客户维度原先是空的）。"""
    if not (customer or "").strip():
        return
    try:
        from bll.sources.store import upsert_customer

        upsert_customer(conn, customer.strip())
    except Exception:  # noqa: BLE001 - 建档失败不该拦住入库
        pass


def _customer_of(conn, order_id) -> str:
    if not order_id:
        return ""
    row = conn.execute("SELECT customer FROM orders WHERE id = ?", (order_id,)).fetchone()
    return (row["customer"] if row else "") or ""


def _order_no_of(conn, order_id) -> str:
    if not order_id:
        return ""
    row = conn.execute("SELECT contract_no FROM orders WHERE id = ?",
                       (order_id,)).fetchone()
    return (row["contract_no"] if row else "") or ""
