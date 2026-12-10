"""导入时后台识别的扫描件料单表：存成草稿，摆进整理页逐格核对后入库（2026-11-21）。

背景：资源页 / 新建文件夹 / 聊天放文件导入扫描件与图片时，2026-08-27 实测后的口径是
「视觉识别的产物绝不自动入库，只登记档案」（`config/sources.yaml` 的 `auto_parse` 恒 false，
见 `bll/sources/scanner.can_auto_parse`）。2026-11-21 用户拍板「导入时能读，识别后逐格核对
再入库」：识别照旧不直接入库，但导入登记档案之后，后台把第 1 页识别成料单表
（`scan_material.recognize_material_photo` + `scan_selfcheck.selfcheck`），存成草稿挂在文件
编号下；整理页打开这份文件时把草稿摆进逐格核对表，人改完、勾选、点「存为本单料单」才入库
（`bll/formats/to_order.save_scan_as_order_material`，`_ensure_reviewed` 那道逐格核对窗的闸
照旧）。护栏一道没松：识别表 `needs_review` 恒 True、有问题的行勾不上、模型用不了就照旧只
登记档案。

草稿存 `form_drafts`：`form_key = scan-table:<文件编号>`（order_id 一并记上，跟单一起清）；
JSON 由本模块的 `_table_to_dict` / `_table_from_dict` 往返——`scan_table` 那几个护栏字段不动，
序列化只把存着的 selected 原样带回来，读回来之后有问题的行照样勾不上（`sync_selection`）。

纯 bll、零 Qt；模型调用只走 `bll/parsers/scan_material`（llm.yaml 的 vision 段）。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

#: form_drafts 里这一族草稿的键头
_KEY_PREFIX = "scan-table:"


def key_of(file_id: int) -> str:
    return f"{_KEY_PREFIX}{int(file_id)}"


def _title(file_id: int) -> str:
    return f"扫描件料单表 {int(file_id)}"


def save(conn: sqlite3.Connection, file_id: int, table, *, order_id: int | None = None) -> int:
    """识别表存成草稿（同一文件覆盖；只按 form_key 认，order_id 记着供人查）。返回草稿 id。"""
    payload = json.dumps(_table_to_dict(table), ensure_ascii=False)
    key = key_of(file_id)
    row = conn.execute("SELECT id FROM form_drafts WHERE form_key = ?", (key,)).fetchone()
    if row is not None:
        conn.execute(
            "UPDATE form_drafts SET values_json = ?, title = ?,"
            " order_id = COALESCE(order_id, ?), updated_at = datetime('now', '+8 hours') WHERE id = ?",
            (payload, _title(file_id), order_id, int(row["id"])))
        conn.commit()
        return int(row["id"])
    cur = conn.execute(
        "INSERT INTO form_drafts(form_key, order_id, title, values_json) VALUES(?,?,?,?)",
        (key, order_id, _title(file_id), payload))
    conn.commit()
    return int(cur.lastrowid)


def load(conn: sqlite3.Connection, file_id: int) -> "ScanTable | None":
    """按文件编号读草稿。没有 / 读坏了回 None。"""
    row = conn.execute("SELECT values_json FROM form_drafts WHERE form_key = ?",
                       (key_of(file_id),)).fetchone()
    if row is None:
        return None
    try:
        values = json.loads(row["values_json"] or "{}")
    except ValueError:
        return None
    return _table_from_dict(values) if isinstance(values, dict) else None


def file_id_for(conn: sqlite3.Connection, path: str | Path) -> int | None:
    """这份路径在 files 表里的编号（导入登记时写的 src_path；云端取回落在 cache/ 的路径认不到，
    调用方有 file_id 就自己传，不走这里）。"""
    p = str(path)
    row = conn.execute("SELECT id FROM files WHERE src_path = ? OR archive_path = ?"
                       " ORDER BY id DESC LIMIT 1", (p, p)).fetchone()
    return int(row["id"]) if row else None


def load_for(conn: sqlite3.Connection, path: str | Path, *, file_id: int | None = None):
    """打开一份文件时找它的识别草稿。先认 file_id，再按路径认。"""
    fid = int(file_id) if file_id is not None else file_id_for(conn, path)
    if fid is None:
        return None
    return load(conn, fid)


def delete_for(conn: sqlite3.Connection, path: str | Path = "", *, file_id: int | None = None) -> None:
    """核对完存成本单料单了：这份文件的识别草稿可以清掉。认不出编号就不动。"""
    fid = int(file_id) if file_id is not None else (file_id_for(conn, path) if str(path) else None)
    if fid is None:
        return
    try:
        conn.execute("DELETE FROM form_drafts WHERE form_key = ?", (key_of(fid),))
        conn.commit()
    except sqlite3.Error:
        pass


def recognize(path: str | Path, *, conn: sqlite3.Connection | None = None,
              fmt: str = "") -> tuple:
    """把扫描件 / 图片的第 1 页识别成料单表，跑一遍自检（不写库）。回 (表, 一句中文说明)。

    `fmt`：导入判出来的档（"image" = 直接读图；pdf_scan / pdf_scan_marked = 渲第 1 页）。
    没认出、模型用不了：表是 None，说明是原因。不抛。"""
    from bll.formats.content import first_page_png
    from bll.formats.pdf_excel_scan import vision_unready
    from bll.parsers.scan_material import recognize_material_photo
    from bll.parsers.scan_selfcheck import selfcheck

    why = vision_unready()
    if why:
        return None, why
    src = Path(str(path))
    try:
        if fmt == "image":
            data = src.read_bytes()
        else:
            data, why = first_page_png(src)
            if not data:
                return None, why or "读不出这份 PDF 的第 1 页。"
    except OSError as exc:
        return None, f"读不了这份文件：{exc}"
    table = recognize_material_photo(data, source_file=str(src))
    if not table.detail_rows:
        return None, table.note or "模型没认出料单表格。"
    selfcheck(table, conn=conn)
    n = len(table.detail_rows)
    bad = len(table.problem_rows)
    table.note = (f"料单 {n} 行（第 1 页）"
                  + (f"，其中 {bad} 行自检有疑问" if bad else "")
                  + (f"，整表 {len(table.issues)} 处对不上" if table.issues else ""))
    return table, table.note


# ---------------------------------------------------------------- JSON 往返

def _table_to_dict(table) -> dict:
    rows = []
    for r in table.rows:
        rows.append({
            "index": int(r.index), "is_total": bool(r.is_total), "selected": bool(r.selected),
            "issues": [str(x) for x in r.issues],
            "cells": {str(k): {"raw": str(c.raw or ""), "confidence": str(c.confidence or "low"),
                               "bbox": [float(v) for v in c.bbox] if c.bbox else None}
                      for k, c in (r.cells or {}).items()},
        })
    return {"source_path": str(table.source_path or ""), "note": str(table.note or ""),
            "issues": [str(x) for x in table.issues], "rows": rows}


def _table_from_dict(data: dict):
    """草稿里的 JSON → ScanTable。读坏了回 None（当没存过，不挡打开文件）。"""
    from bll.parsers.scan_table import ScanCell, ScanRow, ScanTable

    try:
        rows = []
        for raw in data.get("rows") or []:
            if not isinstance(raw, dict):
                continue
            cells = {}
            for key, cell in (raw.get("cells") or {}).items():
                if not isinstance(cell, dict):
                    continue
                bbox = cell.get("bbox")
                cells[str(key)] = ScanCell(
                    key=str(key), raw=str(cell.get("raw") or ""),
                    confidence=str(cell.get("confidence") or "low"),
                    bbox=tuple(float(v) for v in bbox)
                    if isinstance(bbox, (list, tuple)) and bbox else None)
            row = ScanRow(index=int(raw.get("index") or 0), cells=cells,
                          issues=[str(x) for x in (raw.get("issues") or [])],
                          is_total=bool(raw.get("is_total")),
                          selected=bool(raw.get("selected")))
            row.sync_selection()          # 有问题的行照样勾不上（护栏字段由构造器守着）
            rows.append(row)
        return ScanTable(source_path=str(data.get("source_path") or ""),
                         issues=[str(x) for x in (data.get("issues") or [])],
                         note=str(data.get("note") or ""), rows=rows)
    except (TypeError, ValueError, KeyError):
        return None
