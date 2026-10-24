# -*- coding: utf-8 -*-
"""AI 读文件只认 file_id、从云端取件（2026-09-15 用户「qwen3.8 还是没法读 oss 里面的东西」）。

在此之前 AI 那一层**整个没有走云端取件的路**：`bll/ai/` 里 blobs / files_open 零命中，
excel_read / read_drawing_text 只吃 `path`、第一句就是 `Path(path).is_file()`，不成立就回
「找不到文件」——而真库里绝大多数文件本机没有实体，只在 OSS 上。那句话是假的，模型照铁律二
转述就成了「库里没有这份文件」。同时 40 个工具里没有一个把 files 行交给模型，它连 file_id
都拿不到。同一批 2026-09-12「去本地化」的改造，界面各页全改过来了，唯独 AI 漏了。

用户同日追加「把整个应用里面所有链接本地盘的接口全都弃用」——所以这里锁的不是「也认 file_id」，
是**只认 file_id、没有任何 AI 工具接受本机路径**。

零联网、零真库：临时 sqlite 库 + monkeypatch 掉 blobs.materialize（真取件在 test_blob_cache 里锁）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai import tools  # noqa: E402
from bll.store import blobs, db, order_ops  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _order(conn, no="JX260915001"):
    oid, _ = order_ops.create_order(conn, customer="山东冠鲁建设有限公司", project_name="A地块",
                                    order_no=no)
    return oid


def _cloud_file(conn, oid, *, name="T6-01 玻璃提料单.xls", kind="material_list",
                key="erpf/blobs/ab/abcdef.xls") -> int:
    """一条**只在云端**的文件行：oss_key 有、两列本机路径指向不存在的地方（真库常态）。"""
    return conn.execute(
        "INSERT INTO files(sha256, src_path, archive_path, oss_key, doc_kind, order_id)"
        " VALUES(?,?,?,?,?,?)",
        ("abcdef", "D:/别的机器/" + name, "D:/别的机器/archive/" + name, key, kind, oid)).lastrowid


def _xlsx(tmp_path, name="表.xlsx") -> Path:
    import openpyxl

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "料单"
    ws.append(["编号", "数量"])
    ws.append(["BL-503", 4])
    p = tmp_path / name
    wb.save(p)
    return p


# ================================================================ 模型先得拿到 file_id

def test_order_files_gives_the_model_ids_and_where_each_file_is(conn):
    """order_files 是模型拿 file_id 的唯一来源；每份都要说清在哪儿，且**不交本机路径**。"""
    oid = _order(conn)
    fid = _cloud_file(conn, oid)
    fid2 = conn.execute(
        "INSERT INTO files(sha256, src_path, doc_kind, order_id) VALUES(?,?,?,?)",
        ("x", r"D:\只在导入机上\图.dwg", "drawing", oid)).lastrowid

    out = json.loads(tools._order_files(conn, {"order_no": "JX260915001"}))
    assert out["订单号"] == "JX260915001"
    by_id = {f["file_id"]: f for f in out["文件"]}
    assert by_id[fid]["单据类型"] == "料单" and by_id[fid]["文件名"] == "T6-01 玻璃提料单.xls"
    assert "云端" in by_id[fid]["在哪儿"]
    assert "还没上云" in by_id[fid2]["在哪儿"]
    raw = json.dumps(out, ensure_ascii=False)
    assert "别的机器" not in raw and "src_path" not in raw and "archive_path" not in raw, \
        "把本机路径交给模型，它就会拿去当 path 用，绕回本机优先那条死路"


def test_order_files_translates_unknown_doc_kind_codes(conn):
    """插件往 erpf_files 写我们没有的码（共库那条）：翻不出说人话，不显示原码、不 KeyError。"""
    oid = _order(conn)
    _cloud_file(conn, oid, kind="customer_source_from_plugin")
    out = json.loads(tools._order_files(conn, {"order_no": "JX260915001"}))
    assert out["文件"][0]["单据类型"] == "未知类型"
    assert "customer_source_from_plugin" not in json.dumps(out, ensure_ascii=False)


# ================================================================ 读：按 file_id 走 materialize

def test_excel_read_goes_through_materialize_and_relays_its_note(conn, tmp_path, monkeypatch):
    """云端文件：excel_read 按 file_id 经 blobs.materialize 取回再读，取件说明原样带给模型。"""
    oid = _order(conn)
    fid = _cloud_file(conn, oid)
    local = _xlsx(tmp_path)
    seen = []

    def fake_materialize(c, row, **kw):
        seen.append(dict(row))
        return str(local), "读的是刚从云端取回的那份"

    monkeypatch.setattr(blobs, "materialize", fake_materialize)
    out = json.loads(tools._excel_read(conn, {"file_id": fid}))
    assert seen and seen[0]["id"] == fid, "没走 materialize"
    assert out["rows"][1][0] == "BL-503"
    assert out["取件说明"] == "读的是刚从云端取回的那份"


def test_read_drawing_text_goes_through_materialize(conn, tmp_path, monkeypatch):
    oid = _order(conn)
    fid = _cloud_file(conn, oid, name="编号图.dxf", kind="drawing", key="erpf/blobs/cd/cdef.dxf")
    seen = []
    monkeypatch.setattr(blobs, "materialize",
                        lambda c, row, **kw: (seen.append(dict(row)) or str(tmp_path / "x.dxf"), "取回了"))

    class _Doc:
        texts, layers, drawing_nos, warnings = [], [], [], []
        dwg_version = dxf_version = ""

    import bll.dwg.service as svc
    monkeypatch.setattr(svc, "open_drawing", lambda p, convert_dwg=True: _Doc())
    out = json.loads(tools._read_drawing_text(conn, {"file_id": fid}))
    assert seen and seen[0]["id"] == fid
    assert out["取件说明"] == "取回了"


def test_materialize_failure_is_relayed_verbatim_never_as_file_missing(conn, monkeypatch):
    """取不回来时给模型的是 materialize 那句原话（铁律 3/6）——绝不是「找不到文件」。

    原先那句 `找不到图纸文件：<路径>` 是假话：文件在，在云上。
    """
    oid = _order(conn)
    fid = _cloud_file(conn, oid)
    why = "云端那份文件与记录的哈希对不上，没有取用；请联系管理员核对。"
    monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: ("", why))
    for fn in (tools._excel_read, tools._read_drawing_text, tools._excel_set_cells):
        said = fn(conn, {"file_id": fid, "cells": []})
        assert said == why, f"{fn.__name__} 没把取件原因原样给模型：{said!r}"
        assert "找不到" not in said


def test_unknown_or_missing_file_id_says_what_to_do(conn):
    """没给 file_id / 给了不存在的 id：说人话并指去 order_files，不说「文件不存在」。"""
    said = tools._excel_read(conn, {})
    assert "file_id" in said and "order_files" in said
    said = tools._excel_read(conn, {"file_id": 99999})
    assert "99999" in said and "order_files" in said
    said = tools._excel_read(conn, {"file_id": "不是数"})
    assert "整数" in said


def test_no_ai_tool_accepts_a_local_path():
    """用户：「所有链接本地盘的接口全都弃用」——AI 工具面里不许再有任何 `path` 参数。"""
    offenders = [name for name, spec in tools.TOOLS.items()
                 if "path" in (spec.parameters.get("properties") or {})]
    assert not offenders, f"这些工具还在收本机路径：{offenders}"
    for name in ("excel_read", "excel_set_cells", "read_drawing_text"):
        props = tools.TOOLS[name].parameters["properties"]
        assert "file_id" in props and props["file_id"]["type"] == "integer"
        assert "file_id" in tools.TOOLS[name].parameters.get("required", [])
    assert tools.TOOLS["order_files"].readonly


# ================================================================ 写：改完必须回传

def test_excel_set_cells_resyncs_the_edited_path_to_the_cloud(conn, tmp_path, monkeypatch):
    """AI 改的是 cache/blobs 那份缓存，不回传就只留在本机、云端还是旧的（别的机器看不见）。

    回传的必须是**刚才编辑的那条路径**（同 Excel 页的口径），不是库里的 archive_path。
    """
    oid = _order(conn)
    fid = _cloud_file(conn, oid)
    local = _xlsx(tmp_path)
    monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: (str(local), ""))
    import bll.excel.session as session
    monkeypatch.setattr(session, "set_cells", lambda path, sheet, cells: (True, "已保存 1 格"))
    synced = []
    monkeypatch.setattr(blobs, "resync_if_changed",
                        lambda c, f, local_path="", **kw: (synced.append((f, local_path)) or (True, "已回传云端")))
    said = tools._excel_set_cells(conn, {"file_id": fid, "cells": [{"cell": "B2", "value": 5}]})
    assert synced == [(fid, str(local))]
    assert "已保存 1 格" in said and "已回传云端" in said


def test_excel_set_cells_does_not_resync_when_the_write_failed(conn, tmp_path, monkeypatch):
    oid = _order(conn)
    fid = _cloud_file(conn, oid)
    monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: (str(_xlsx(tmp_path)), ""))
    import bll.excel.session as session
    monkeypatch.setattr(session, "set_cells", lambda path, sheet, cells: (False, "地址 ZZ99 不合法，整批没写"))
    monkeypatch.setattr(blobs, "resync_if_changed", lambda *a, **k: pytest.fail("写失败了还去回传"))
    assert "整批没写" in tools._excel_set_cells(conn, {"file_id": fid, "cells": []})


def test_confirm_card_names_the_file_behind_a_file_id(conn, tmp_path):
    """确认卡上只有 `file_id: 37` 人看不出是哪份表——铁律 2 的原值回显要让人看得懂。"""
    from bll.ai.chat_service import ChatService

    oid = _order(conn)
    fid = _cloud_file(conn, oid)
    assert tools.file_label(conn, fid) == f"文件 #{fid}《T6-01 玻璃提料单.xls》（料单）"
    assert tools.file_label(conn, 99999) == ""

    conn.commit()            # _file_arg_note 自己另开一条连接，看不见没提交的行
    svc = ChatService.__new__(ChatService)
    svc._db_path = str(tmp_path / "t.db")                                    # noqa: SLF001
    note = svc._file_arg_note(json.dumps({"file_id": fid, "cells": []}))     # noqa: SLF001
    assert "T6-01 玻璃提料单.xls" in note and "料单" in note
    assert svc._file_arg_note(json.dumps({"order_no": "x"})) == ""           # noqa: SLF001
    assert svc._file_arg_note("not json") == ""                              # noqa: SLF001


# ================================================================ get_order 不再端本机目录

def test_get_order_no_longer_points_the_model_at_a_local_folder(conn):
    """原先「客户资料文件 1 份」下一行接「归档文件夹…还没建，没有文件归到它名下」——自相矛盾。"""
    oid = _order(conn)
    _cloud_file(conn, oid)
    said = tools._get_order(conn, {"order_no": "JX260915001"})
    assert "归档文件夹" not in said and "没有文件归到它名下" not in said
    assert "order_files" in said and "云端" in said


# ================================================================ 核对那条路也走云端

def test_load_drawings_materializes_cloud_drawings(conn, tmp_path, monkeypatch):
    """核对装图纸原先只 SELECT 两列本机路径——云端图纸一张都进不了核对，AI run_check 说「没有图纸」。"""
    from bll.check import from_db

    oid = _order(conn)
    fid = _cloud_file(conn, oid, name="编号图.dxf", kind="drawing", key="erpf/blobs/cd/cdef.dxf")
    got = []

    def fake_materialize(c, row, **kw):
        got.append(dict(row))
        return str(tmp_path / "编号图.dxf"), ""

    monkeypatch.setattr(blobs, "materialize", fake_materialize)

    class _D:
        readable = True

    import bll.drawings as drawings_mod
    monkeypatch.setattr(drawings_mod, "open_any_drawing", lambda p: _D())
    drawings, unreadable = from_db.load_drawings(conn, oid)
    assert got and got[0]["id"] == fid and "oss_key" in got[0], "没带 id/oss_key 去取件"
    assert len(drawings) == 1 and unreadable == 0


def test_describe_inputs_distinguishes_unreachable_drawings_from_none():
    """「登记了 3 张、一张都没取到」和「没有图纸」必须是两句话（铁律 3）。"""
    from bll.check.from_db import describe_inputs

    base = {"has_contract": True, "material_lists": 1, "material_lines": 75,
            "task_sheets": 0, "drawings": 0}
    assert "没有图纸" in describe_inputs({**base, "drawings_unreadable": 0})
    said = describe_inputs({**base, "drawings_unreadable": 3})
    assert "3 张图纸取不到" in said and "没有图纸" not in said


# ================================================================ 提示词与界面文案

def test_prompt_teaches_the_file_id_route_and_the_exception_to_rule_two():
    text = (ROOT / "config" / "prompt_chat.md").read_text(encoding="utf-8")
    assert "order_files" in text and "file_id" in text, "提示词没教模型怎么读文件"
    assert "不猜路径" in text
    assert "取件失败" in text and "绝不改口成" in text, "铁律二没有为取件失败留例外"
    assert "对应这一单整个归档文件夹" not in text, "还在把模型往本机目录引"


def test_tool_strip_has_a_chinese_name_for_order_files():
    pytest.importorskip("PySide6")
    from ui.widgets.chat_bubbles import ToolStrip

    assert ToolStrip._NAME_ZH.get("order_files"), "缺映射就会把英文工具名印给用户"   # noqa: SLF001
