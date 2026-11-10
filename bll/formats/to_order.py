"""格式页闭环：人工核对完的识别表 → 本单料单（写进导出目录 + 入库 + 上云）。

背景（2026-09-08 用户：「AI 识别不仅要做图纸的，也要做料单的。有些料单是手写的。格式界面的
操作逻辑要修改」）：此前格式页识别完只能「导出 Excel 到导出目录」，产物与订单没有关系——
料单识别出来了、核对完了，接单页里这一单还是没有料单，核对页也跑不起来。本模块把这一步接上：

1. 勾选的行（有 issue 的行 scan_table 闸门恒不勾）写成一份带「序号 / 玻璃编号 / …」表头的
   xlsx，写进 `<data_root>/exports/`（2026-09-15 起不再落本机备份目录，用户「本机备份目录去掉」；
   别的机器按 file_id 从云端取）；
2. 同一批行组装成 MaterialList 存进 material_lists / material_lines（走 stores.save_material_list，
   与导入 xls 料单入的是同一张表、同一粒度），文件登记为 material_list 档案挂在本单名下；
3. 上云（尽力，失败不拦）、变更日志记一笔；
4. 原始识别件（照片 / 扫描件）若已登记在库，review_status 置 done——格式阶段的完成判定看的就是它。

口径：
- **数字全部来自核对表**：识别结果先过七类硬约束自检，再由人逐格改、勾选，最后点这一颗按钮
  才落库——这是铁律 1/2 要求的确定性闸门 + 人工确认，模型的原始输出从不直接入库。
- 没有当前单不落库（料单必须有归属；铁律 3：不编一个单号）。
- 返回 (路径, 中文说明)，失败路径为空串，不抛（铁律 6）。
- **格子里的字读成数只走 `bll/numfmt.parse_num`**（2026-10-04 卡顿与瘦身第五波）：原先这里自己写了
  一份、只去半角逗号，于是识别表里写着「6，451」（全角逗号）的一行——自检那边读得出 6451——存成
  料单时宽高静默丢成空。核对框读扫描件那条路（`check/from_files._recognize_table`）把每一行都勾上
  再走这里，那一行的面积公式就再也没人核了。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from bll import clock, errtext
from bll.numfmt import parse_num
from bll.parsers.scan_table import COLUMNS, ScanTable
from schemas.order import MaterialLine, MaterialList, MaterialSheet

#: 落盘表头：序号列在前（xls_material 认料单要看到「序号」与「玻璃编号」），其余同识别表
SHEET_COLUMNS = (("seq", "序号"), *COLUMNS)


def _num(text: str) -> float | None:
    """格子里的字 → 数；读不出 None，不编数（铁律 3）。判据见 `bll/numfmt.parse_num`。"""
    return parse_num(text)


def _int(text: str) -> int | None:
    v = _num(text)
    if v is None:
        return None
    return int(round(v))


def scan_to_material_list(table: ScanTable, *, source_file: str = "") -> tuple[MaterialList, int]:
    """勾选的行 → MaterialList。返回 (料单, 跳过的未勾选行数)。空串留 None，不编数。"""
    ml = MaterialList(source_file=source_file)
    sheet = MaterialSheet(sheet_name="识别核对后")
    skipped = 0
    seq = 0
    for r in table.detail_rows:
        if not r.selected:
            skipped += 1
            continue
        seq += 1
        sheet.lines.append(MaterialLine(
            seq=seq,
            glass_no=str(r.get("glass_no") or "").strip(),
            product_config=str(r.get("product_config") or "").strip(),
            width_mm=_num(r.get("width_mm")),
            height_mm=_num(r.get("height_mm")),
            qty=_int(r.get("qty")),
            piece_area_m2=_num(r.get("piece_area_m2")),
            total_area_m2=_num(r.get("total_area_m2")),
            remark=str(r.get("remark") or "").strip(),
        ))
    if sheet.lines:
        ml.sheets.append(sheet)
    return ml, skipped


def save_scan_as_order_material(table: ScanTable, conn: sqlite3.Connection, *,
                                order_id: int, source_path: str = "",
                                source_file_id: int | None = None) -> tuple[str, str]:
    """核对完的识别表存为本单料单：xlsx 落单号文件夹 + 入库 + 上云。

    `source_file_id`：原始识别件在 files 表里的 id（从「这一单的文件里选（含云端）」打开的
    识别件带得出来）。有它就按 id 回标 review_status，别只靠 `source_path`——云端取回的
    识别件路径是 cache/ 那份，与库里两列本机路径都对不上，回标会静默落空（2026-09-15）。
    """
    from bll.exports import _write_tables
    from bll.store import stores

    # 2026-09-28 铁律 12：这几句只说结果与原因。原先接的「先到资源页点中那一单…再回来」「请回资源页
    # 重新选一单」「先逐格核对并勾选」「下一步到核对页跑一遍核对」都是下一步，删了；
    # 「点中那一单」也早就不是锁定单的办法（当前单 = 双击进去的那个文件夹，或检索栏里的完整订单号）。
    # 2026-10-23 只用订单号：这一单叫什么走 `order_ops.order_said`（没号的单用客户与项目认）
    from bll.store.order_ops import order_said

    if not order_id:
        return "", "没有当前单，没有存。"
    row = conn.execute("SELECT order_no, customer, project_name FROM orders WHERE id = ?",
                       (int(order_id),)).fetchone()
    if row is None:
        return "", "这一单在库里找不到了，没有存。"
    customer = str(row["customer"] or "")
    project = str(row["project_name"] or "")
    which = order_said(dict(row))

    ml, skipped = scan_to_material_list(table, source_file=source_path)
    if not ml.sheets:
        return "", "没有勾选任何行，没什么可存的。"
    lines = ml.sheets[0].lines

    # 2026-09-15 起不落按单号分的本机备份目录（用户「本机备份目录去掉」）：产物写进导出目录，
    # 登记进 files 并上云，别的机器按 file_id 从云端取
    from bll.exports import export_root

    try:
        folder = export_root()
    except OSError as exc:
        return "", f"导出目录建不出来：{errtext.said(exc)}"
    stamp = clock.stamp()
    src_name = Path(source_path).stem if source_path else "识别"
    out = folder / f"料单_{src_name}_核对后_{stamp}.xlsx"
    items = []
    for ln in lines:
        items.append({
            "seq": ln.seq,
            "glass_no": ln.glass_no,
            "product_config": ln.product_config,
            "width_mm": "" if ln.width_mm is None else ln.width_mm,
            "height_mm": "" if ln.height_mm is None else ln.height_mm,
            "qty": "" if ln.qty is None else ln.qty,
            "piece_area_m2": "" if ln.piece_area_m2 is None else ln.piece_area_m2,
            "total_area_m2": "" if ln.total_area_m2 is None else ln.total_area_m2,
            "remark": ln.remark,
        })
    try:
        written = _write_tables([("识别核对后", SHEET_COLUMNS, items)], out)
    except OSError as exc:
        return "", f"料单写不进导出目录：{errtext.said(exc)}"

    fid = stores.register_file(conn, src_path=written, kind="material_xlsx",
                               order_id=int(order_id), parse_status="parsed")
    try:
        stat = written.stat()
        conn.execute(
            "UPDATE files SET doc_kind = 'material_list', customer = ?, mtime = ?, size_bytes = ?"
            " WHERE id = ?", (customer, stat.st_mtime, stat.st_size, fid))
    except OSError:
        conn.execute("UPDATE files SET doc_kind = 'material_list', customer = ? WHERE id = ?",
                     (customer, fid))
    stores.save_material_list(conn, ml, order_id=int(order_id), file_id=fid)
    _mark_source_reviewed(conn, source_path, int(order_id), source_file_id=source_file_id)
    try:
        from bll.store import changelog

        changelog.record(conn, action="import_file", entity_kind="file", entity_id=fid,
                         order_id=int(order_id), new=written.name,
                         note=f"格式页识别核对后存为料单，{len(lines)} 行", commit=False)
    except Exception:  # noqa: BLE001 - 日志写失败不拦
        pass
    conn.commit()
    try:
        from bll.store import blobs

        blobs.upload_file(conn, fid)
    except Exception as exc:  # noqa: BLE001 - 上云是锦上添花，失败可重传
        import sys

        print(f"[to_order] 料单 {fid} 上云失败（已入库）: {exc!r}", file=sys.stderr, flush=True)

    said = (f"已存为{which}的料单：{written.name}，共 {len(lines)} 行，"
            f"已入库并上云")
    if skipped:
        said += f"（另有 {skipped} 行没勾选、没入库）"
    said += "。"
    return str(written), said


def _mark_source_reviewed(conn: sqlite3.Connection, source_path: str, order_id: int, *,
                          source_file_id: int | None = None) -> None:
    """原始识别件若已登记，标 review_status=done 并挂到本单（格式阶段的完成判定看它）。

    **有 id 按 id 认**（2026-09-15）：识别件从云端取回时路径是 cache/blobs/ 那份，
    `src_path = ? OR archive_path = ?` 两列都对不上，原先这里静默回标失败——格式阶段永远做不完，
    而界面上一个字不说。按路径认只留给没有 id 的老路。

    **知识库原件两支都不碰**（2026-11-08，`customer_overview.KB_ORIGINAL_KIND`）：原件哪一单都不是，
    回标就是把它挂进这一单的文件夹（按路径那一支更危险：原件的种子与取件缓存都可能正是这条路径）。
    """
    from bll.store.customer_overview import KB_ORIGINAL_KIND

    try:
        if source_file_id is not None:
            conn.execute(
                "UPDATE files SET review_status = 'done',"
                " order_id = COALESCE(order_id, ?) WHERE id = ?"
                " AND (doc_kind IS NULL OR doc_kind <> ?)",
                (order_id, int(source_file_id), KB_ORIGINAL_KIND))
            return
        if not source_path:
            return
        src = str(source_path)
        conn.execute(
            "UPDATE files SET review_status = 'done',"
            " order_id = COALESCE(order_id, ?) WHERE (src_path = ? OR archive_path = ?)"
            " AND (doc_kind IS NULL OR doc_kind <> ?)",
            (order_id, src, src, KB_ORIGINAL_KIND))
    except sqlite3.Error:
        pass
