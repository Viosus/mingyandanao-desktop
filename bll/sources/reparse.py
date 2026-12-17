"""把库里**已经登记**的一份文件解析入库（不新建档案行），结果写回原来那条 file_id（2026-10-14）。

由来：用户 2026-10-14「解析入库还是需要的」——明言AI 要能对库里已有的文件做「解析入库」（读成料单 / 合同 / 任务单明细
写进业务库）。在此之前只有两条路：对话里拖进来那张卡片上的「解析入库…」（`importer.import_file`，**新登记**一份），
与开发者用的命令行 `tools/reparse_files.py`。对库里已有的文件调 `import_file` 不行：取件回来的是缓存路径，
`register_file` 会因为 src_path 不同而多出一条同内容的重复档案（那份工具文件头记着）。

所以这里做的是 `tools/reparse_files.py` 那件事——「取回来、重解析、写回原来那条档案」——外加两样它没有的：
**生产任务单 PDF**（那份工具只认合同与料单），与**调用方指定挂哪一单**（对话里用户说「解析进 JX… 那一单」）。

口径（与导入、与那份工具同一份规矩）：
1. **取件只走 `blobs.materialize`**（云端为真；还没上云而本机有本体的会先补传，同 `--apply`）。取不到照原话说。
2. **扫描件与图片永远不自动解析入库**（CLAUDE.md「真实模型实测结论」：qwen-vl 会把供需方认反、编造公司名；
   `scanner.can_auto_parse` 守着）——如实说只留档案。Word 只登记全文，不解析成明细（同导入）。
3. **合同挂指定的那一单**（没指定就照这份文件原来挂的，都没有才另立一单——`importer.contract_order_id`）。
   2026-10-23 起合同上的合同号彻底不读（用户「只用订单号」），原先「合同按合同上的合同号自己落单」那条口径作废。
4. 料单挂指定的那一单（没指定就照这份文件原来挂的）；任务单没指定时按任务单号里的订单号挂单
   （`importer.adopt_order_for_sheet`，同导入），指定了而那一单还没有订单号时按任务单上的号填上。
   改挂之后旧单下的陈行清掉（`drop_stale_bindings`），一份文件不在两张单上各算一次钱。
5. 存的那几步按 file_id 去重（`save_*` 的 replace），反复解析结果一样。
6. 返回中文人话（铁律 6），写操作的结果会印在对话的确认卡上，按铁律 12 只说结果与原因。
7. **知识库原件不解析入库**（2026-11-08，`customer_overview.is_kb_original`）：取件之前就回 skip——原件哪一单都不是，
   解析了它的料单 / 合同就进了业务库、文件也被改了类型、挂了单。那一句不带文件名：编号是模型交的，
   没必要把一份它本来列不出来的原件叫什么说出去。
8. **总包订单包的表头 / 提料单**（2026-12；2026-12-12 细化）：按内容开表（取件回来的缓存文件可能没有后缀）；
   这份文件从前被当成料单 / 合同 / 任务单读进库的那几行一并拿掉（`drop_misread`，同导入）；
   玻璃提料单的 PDF 版（第 1 页认，同导入的 `_pdf_is_wl_takeoff`）只留档案、不交给任务单解析器
   （原先会被当成任务单再读一遍、改掉类型），但这一行改记成玻璃提料单、从前误读进库的那几行拿掉（`retag_pdf_takeoff`，
   2026-12-12 复核：原先当场回一句「不读明细」、一个字不改，老版本照文件名记成料单的那几份永远是料单）。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

#: 知识库原件不解析入库时那一句（2026-11-08）
KB_NOT_PARSED_SAID = "这一份是知识库里的原件，不解析入库。"


@dataclass
class ParseOutcome:
    #: ok / skip（按规矩不解析，不算失败） / fail
    status: str
    said: str
    order_id: int | None = None
    doc_kind: str = ""


def classify(path: Path, *, conn=None, by_model: bool = False, said: list | None = None) -> tuple[str, object, str]:
    """判这份文件是什么、能不能解析。返回 (doc_kind, 已解析对象, 格式)；认不出 doc_kind 为空串。
    `by_model` / `conn` / `said`：没记过的客户表头问模型认（同导入，`importer._sniff_xls`）；`parse_registered` 这么传。
    `tools/reparse_files.py` 不传：只照固定版式与记下的表头读（批量重解析不问模型，`--dry-run` 一个字都不写）。
    `tools/reparse_files.py` 与这里共用这一份判据。任务单 PDF 返回 ("task_sheet", None, fmt)，解析在存的那一步做；
    玻璃提料单的 PDF 版返回 ("glass_takeoff", None, fmt)（不读明细，同导入；按第 1 页的字认，取件回来的缓存文件
    没有原名也认得出）。"""
    from bll.parsers.registry import detect_format
    from bll.sources.importer import _pdf_is_wl_takeoff, _sniff_xls  # noqa: PLC2701 - 同一份判据
    from bll.sources.scanner import can_auto_parse, classify_doc_kind

    fmt = detect_format(path)
    if fmt in ("pdf_text", "pdf_vector") and _pdf_is_wl_takeoff(path):
        return "glass_takeoff", None, fmt
    if not can_auto_parse(fmt):
        return "", None, fmt
    if fmt in ("xls", "xlsx"):
        # 总包订单包的表头 / 提料单（2026-12）：判据同导入（`importer._wl_kind_of`），按内容开表
        from bll.sources.importer import _wl_kind_of, _wl_name_hint  # noqa: PLC2701 - 同一份判据

        wl = _wl_kind_of(path, _wl_name_hint(path.name), fmt)
        if wl == "procure_plan":
            from bll.parsers.procure_plan import parse_procure_plan

            return "procure_plan", parse_procure_plan(str(path), fmt), fmt
        if wl == "glass_takeoff":
            from bll.parsers.glass_takeoff import parse_glass_takeoff

            return "glass_takeoff", parse_glass_takeoff(str(path), fmt), fmt
        kind, parsed = _sniff_xls(path, classify_doc_kind(path.name), all_fees=True, model=by_model, conn=conn,
                                  fmt=fmt, said=said)
        return kind, parsed, fmt
    if fmt == "pdf_text":
        from bll.parsers.pdf_contract import is_contract_pdf, is_task_sheet_pdf, parse_contract_pdf, read_other

        if is_contract_pdf(path):
            return "contract", parse_contract_pdf(path, all_fees=True), fmt
        if by_model and not is_task_sheet_pdf(path):
            # 别家的合同 PDF 照原样摆格子交模型认（同导入，用户 2026-12-17）；批量重解析（`by_model=False`）不问模型、照旧
            other, _ml = read_other(path, all_fees=True)
            if other is not None:
                return "contract", other, fmt
        return "task_sheet", None, fmt
    return "", None, fmt


def drop_phantom_task_sheets(conn, file_id: int) -> int:
    """删掉这份文件从前被误判成生产任务单时留下的空壳。返回删了几张。"""
    ids = [int(r[0]) for r in conn.execute(
        "SELECT id FROM task_sheets WHERE file_id = ?", (file_id,)).fetchall()]
    for tid in ids:
        conn.execute("DELETE FROM task_lines WHERE task_sheet_id = ?", (tid,))
        conn.execute("DELETE FROM task_sheets WHERE id = ?", (tid,))
    return len(ids)


def drop_misread(conn, file_id: int) -> int:
    """这份文件从前被当成料单 / 合同 / 任务单读进库的那几行全拿掉（它其实是别的单据）。返回拿掉几份。

    给总包订单包的表头 / 提料单用（2026-12-12）：这两种单据没有业务表，认得它们之前的版本把提料单当料单解
    （文件名带「提料」），再导一次只换类型与快照的话，那份假料单还挂在单上、照样进核对与报价。"""
    dropped = drop_phantom_task_sheets(conn, file_id)
    for row in conn.execute("SELECT id FROM material_lists WHERE file_id = ?", (file_id,)).fetchall():
        conn.execute("DELETE FROM material_lines WHERE material_list_id = ?", (row["id"],))
        conn.execute("DELETE FROM material_lists WHERE id = ?", (row["id"],))
        dropped += 1
    cur = conn.execute("DELETE FROM contracts WHERE file_id = ?", (file_id,))
    return dropped + int(cur.rowcount or 0)


def misread_count(conn, file_id: int) -> int:
    """这份文件名下有几份当成料单 / 合同 / 任务单读进库的内容（`drop_misread` 会拿掉的那几份；只读，试跑报数用）。"""
    return sum(int(conn.execute(f"SELECT COUNT(*) FROM {table} WHERE file_id = ?", (int(file_id),)).fetchone()[0])
               for table in ("task_sheets", "material_lists", "contracts"))


def retag_pdf_takeoff(conn, file_id: int, fmt: str) -> int:
    """玻璃提料单的 PDF 版（第 1 页认，`importer._pdf_is_wl_takeoff`；不读明细、只留档案）：这一行记成玻璃提料单、存法记成
    按内容判出的格式、状态记成只登记，从前当成料单 / 合同 / 任务单读进库的那几行（`drop_misread`）与那份读数快照一并拿掉——
    这份文件一行明细都没读过。不提交。返回拿掉了几份。

    由来（2026-12-12 复核）：认得这种 PDF 之前的版本照文件名登记（名字带「提料」就是料单），重解析原先认出是提料单 PDF 就当场
    回一句「不读明细」、一个字不改，那一行照旧是料单——收件箱只跟着玻璃提料单问的几项（`only_with_docs`）永远问不到这一单，
    文件页签上照旧写着料单。知识库原件那一行不动（调用方取件之前就拦了，这里再守一道）。"""
    from bll.store.customer_overview import KB_ORIGINAL_KIND

    dropped = drop_misread(conn, file_id)
    conn.execute("UPDATE files SET kind = ?, doc_kind = ?, parse_status = 'registered', parsed_json = '{}'"
                 " WHERE id = ? AND (doc_kind IS NULL OR doc_kind <> ?)",
                 (fmt, "glass_takeoff", int(file_id), KB_ORIGINAL_KIND))
    return dropped


def drop_stale_bindings(conn, file_id: int, order_id) -> int:
    """删掉这份文件挂在**别的单**下的旧解析结果（料单、合同）。返回删了几条。
    比对在 Python 侧做，不写 `order_id IS NOT ?`（SQLite 专有，MySQL 上 1064）。"""
    dropped = 0
    for row in conn.execute("SELECT id, order_id FROM material_lists WHERE file_id = ?",
                            (file_id,)).fetchall():
        if row["order_id"] != order_id:
            conn.execute("DELETE FROM material_lines WHERE material_list_id = ?", (row["id"],))
            conn.execute("DELETE FROM material_lists WHERE id = ?", (row["id"],))
            dropped += 1
    for row in conn.execute("SELECT id, order_id FROM contracts WHERE file_id = ?",
                            (file_id,)).fetchall():
        if row["order_id"] != order_id:
            conn.execute("DELETE FROM contracts WHERE id = ?", (row["id"],))
            dropped += 1
    return dropped


def _where(conn, order_id) -> str:
    if order_id is None:
        return "没挂到哪一单"
    from bll.store.order_ops import order_said_of

    return f"挂在{order_said_of(conn, order_id)}名下"


def _pdf_takeoff(conn, row: dict, name: str, fmt: str) -> ParseOutcome:
    """库里那一行原来是玻璃提料单的 PDF 版：不读明细（同导入），但把这一行改记成玻璃提料单、拿掉从前误读进库的那几行
    （`retag_pdf_takeoff`），记一笔更改，提交。挂哪一单不动（同 Word、扫描件那几种不解析的）。状态是 skip（没解析）。"""
    from bll import readout
    from bll.store import changelog
    from bll.store.customer_overview import DOC_KIND_ZH, doc_kind_zh

    fid = int(row["id"])
    old = str(row.get("doc_kind") or "")
    dropped = retag_pdf_takeoff(conn, fid, fmt)
    bits = [readout.skip_reason(fmt, doc_kind="glass_takeoff")]
    if old != "glass_takeoff":
        bits.append(f"单据类型已从「{doc_kind_zh(old)}」改成「{DOC_KIND_ZH['glass_takeoff']}」。")
    if dropped:
        bits.append(f"从前当成别的单据读进库的 {dropped} 份内容已经拿掉。")
    if old != "glass_takeoff" or dropped:
        # 记账写不进去不拦这一下（`changelog.record` 自己不抛）
        changelog.record(conn, action="set_doc_kind", entity_kind="file", entity_id=fid,
                         order_id=row.get("order_id"), field="单据类型", old=doc_kind_zh(old),
                         new=DOC_KIND_ZH["glass_takeoff"], note=" ".join(bits[1:]), commit=False)
    conn.commit()
    return ParseOutcome("skip", f"「{name}」：" + "".join(bits), order_id=row.get("order_id"),
                        doc_kind="glass_takeoff")


def parse_registered(conn, file_id: int, *, order_id: int | None = None) -> ParseOutcome:
    """把库里第 `file_id` 份文件取回来解析入库。`order_id` = 指定挂哪一单（None = 照这份文件原来挂的）。"""
    from bll import readout
    from bll.ai.tools import name_of
    from bll.sources.importer import (_adopt_enabled, _fill_order_no_from_sheets,  # noqa: PLC2701
                                      adopt_order_for_sheet, contract_order_id, save_contract_pieces)
    from bll.store import blobs, changelog, stores

    from bll.store.customer_overview import is_kb_original

    row = conn.execute("SELECT * FROM files WHERE id = ?", (int(file_id),)).fetchone()
    if row is None:
        return ParseOutcome("fail", f"库里没有编号为 {file_id} 的文件。")
    row = dict(row)
    if is_kb_original(row):
        return ParseOutcome("skip", KB_NOT_PARSED_SAID)
    name = name_of(row) or f"文件 #{file_id}"
    path, why = blobs.materialize(conn, row)
    if not path:
        return ParseOutcome("fail", f"「{name}」取不到：{why or '原因未提供'}")
    path = Path(path)
    unread: list[str] = []
    doc_kind, parsed, fmt = classify(path, conn=conn, by_model=True, said=unread)
    if doc_kind == "glass_takeoff" and parsed is None:
        return _pdf_takeoff(conn, row, name, fmt)
    if fmt == "docx":
        return ParseOutcome("skip", f"「{name}」是 Word 文件，只登记全文、不解析成明细（同导入）。")
    if not doc_kind:
        from bll.sources.scanner import can_auto_parse

        if not can_auto_parse(fmt):
            return ParseOutcome("skip", f"「{name}」是扫描件或图片这一类，按规矩不自动解析入库，只留档案。")
        reason = f"（{unread[0].rstrip('。')}）" if unread else ""
        return ParseOutcome("fail", f"「{name}」读不出是合同、料单还是任务单{reason}，没有入库。")

    fid = int(file_id)
    target = order_id if order_id is not None else row.get("order_id")
    note = ""
    if doc_kind == "contract":
        was = row.get("order_id")
        if target is None:
            target, _said = contract_order_id(conn, path, parsed, None)
        else:
            stores.backfill_order(conn, int(target), customer=parsed.customer,
                                  project_name=parsed.project_name, order_date=parsed.order_date,
                                  delivery_date=parsed.delivery_date)
        if was != target:
            conn.execute("UPDATE files SET order_id = ? WHERE id = ?", (target, fid))
        drop_stale_bindings(conn, fid, target)
        stores.save_contract(conn, parsed, order_id=target, file_id=fid)
        pieces = save_contract_pieces(conn, path, fmt, target, fid)
        readout.save_readout(conn, fid, readout.contract_snapshot(parsed, piece_lines=pieces))
        drop_phantom_task_sheets(conn, fid)
        what = f"合同，价档 {len(parsed.price_rows)} 行"
        if pieces:
            what += f"，逐片明细 {pieces} 行"
        kind = "contract_pdf" if fmt.startswith("pdf") else "contract_xls"
    elif doc_kind == "material_list":
        if target != row.get("order_id"):
            conn.execute("UPDATE files SET order_id = ? WHERE id = ?", (target, fid))
        drop_stale_bindings(conn, fid, target)
        stores.save_material_list(conn, parsed, order_id=target, file_id=fid)
        readout.save_readout(conn, fid, readout.material_snapshot(parsed))
        n = sum(len(s.lines) for s in parsed.sheets)
        what = f"料单 {len(parsed.sheets)} 张分表共 {n} 行"
        if getattr(parsed, "warnings", None):
            what += "（" + "；".join(parsed.warnings) + "）"
        kind = "material_xls"
    elif doc_kind in ("procure_plan", "glass_takeoff"):
        # 总包订单包的表头 / 提料单（2026-12）没有业务表：只重写类型与 parsed_json 快照；
        # 从前当成料单 / 合同 / 任务单读进库的那几行拿掉（同导入，`drop_misread`）
        from bll.sources.importer import _wl_snapshot, _wl_what  # noqa: PLC2701 - 与导入同一份快照

        if target != row.get("order_id"):
            conn.execute("UPDATE files SET order_id = ? WHERE id = ?", (target, fid))
        dropped = drop_misread(conn, fid)
        readout.save_readout(conn, fid, _wl_snapshot(doc_kind, parsed))
        what = _wl_what(doc_kind, parsed)
        if getattr(parsed, "warnings", None):
            what += "（" + "；".join(parsed.warnings) + "）"
        if dropped:
            what += f"（从前当成别的单据读进库的 {dropped} 份内容已经拿掉）"
        kind = "procure_plan_xls" if doc_kind == "procure_plan" else "glass_takeoff_xls"
    else:
        from bll.parsers.pdf_task_sheet import SEMI_SAID, finished_only, parse_task_sheets

        finished, semi = finished_only(parse_task_sheets(path))   # 半成品单片明细不当成品任务单存
        sheets = [ts for ts in finished
                  if getattr(ts, "lines", None) or str(getattr(ts, "task_no", "") or "").strip()]
        if not sheets:
            if semi:
                return ParseOutcome("fail", f"「{name}」是{SEMI_SAID}，没有入库。")
            return ParseOutcome("fail", f"「{name}」里没读出生产任务单，没有入库。")
        adopted: set[int] = set()
        adopt = target is None and _adopt_enabled()
        for ts in sheets:
            oid = target
            if adopt:
                oid, _new = adopt_order_for_sheet(conn, ts)
                if oid is not None:
                    adopted.add(oid)
            stores.save_task_sheet(conn, ts, order_id=oid, file_id=fid)
        readout.save_readout(conn, fid, readout.task_sheet_snapshot(sheets))
        if target is not None and not adopt:
            filled = _fill_order_no_from_sheets(conn, target, sheets)
            if filled:
                note = f"（{filled.rstrip('。')}）"
        if target is None and len(adopted) == 1:
            target = next(iter(adopted))
        if target != row.get("order_id"):
            conn.execute("UPDATE files SET order_id = ? WHERE id = ?", (target, fid))
        what = f"生产任务单 {len(sheets)} 张"
        if len(adopted) > 1:
            what += f"（按订单号分到 {len(adopted)} 单）"
        kind = "task_sheet_pdf"
    conn.execute("UPDATE files SET kind = ?, doc_kind = ?, parse_status = 'parsed' WHERE id = ?",
                 (kind, doc_kind, fid))
    try:
        changelog.record(conn, action="parse_file", entity_kind="file", entity_id=fid, order_id=target,
                         new=name, note=what, commit=False)
    except Exception:  # noqa: BLE001 - 记账写不进去不拦入库
        pass
    conn.commit()
    return ParseOutcome("ok", f"「{name}」已解析入库：{what}，{_where(conn, target)}{note}。",
                        order_id=target, doc_kind=doc_kind)
