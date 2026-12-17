"""明言AI 用一句话加工 Excel / Word（2026-12-16 用户：「需要能在明言ai里面直接用自然语言对某一个excel或者word文件进行加工，
且提出要求以后不需要确认，直接实行」；拍板：另出一份、原件不动、一套固定的加工动作）。

锁的几条：不弹卡（只产一份文件）、产物登记并摆进对话、按库里那份的名字起名、没给编号用对话里刚放进来的那份、
知识库原件不加工、工具条那一句是人话、加工不了整份不出且上屏的那句是原因。零联网：取件与上云都换成假的。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook

from bll.ai import tool_brief, tools
from bll.ai.tools import TOOL_GROUPS, TOOLS, ToolContext, asks_card
from bll.store import blobs, db, order_ops


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


@pytest.fixture
def library(conn, tmp_path, monkeypatch):
    """库里两份只在云端的文件（料单 xlsx、合同 docx），取件换成本机那两份；上云换成假的。"""
    oid, _ = order_ops.create_order(conn, customer="山东冠鲁建设有限公司", project_name="A地块", order_no="JX261216001")
    xl = tmp_path / "cache" / "9f2c1e"
    xl.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "料单"
    ws.append(["编号", "宽", "高", "数量", "单价"])
    ws.append(["BL-1", 1200, 1500, 2, 100])
    ws.append(["BL-2", 800, 900, 0, 120])
    wb.save(xl)
    wd = tmp_path / "cache" / "77aa01"
    d = Document()
    d.add_paragraph("加工承揽合同")
    d.add_paragraph("需方：山东冠鲁建设有限公司")
    d.save(wd)
    ids = {}
    for key, name, kind, local in (("xl", "T6-01 玻璃提料单.xlsx", "material_list", xl),
                                   ("wd", "冠鲁合同.docx", "contract", wd)):
        ids[key] = conn.execute(
            "INSERT INTO files(sha256, src_path, oss_key, doc_kind, order_id) VALUES(?,?,?,?,?)",
            (key, "D:/别的机器/" + name, f"erpf/blobs/{key}", kind, oid)).lastrowid
    locals_ = {ids["xl"]: xl, ids["wd"]: wd}
    monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: (str(locals_[int(row["id"])]), ""))
    monkeypatch.setattr(blobs, "upload_file", lambda c, fid, **kw: (True, ""))
    conn.commit()
    return ids, locals_


def _ctx(files=()):
    return ToolContext(session_id=1, mode="", source_ref="session:1/turn:1",
                       context_files=[{"file_id": f, "batch": True} for f in files])


def _sha(p: Path) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def test_the_three_tools_are_registered_where_the_model_finds_them():
    for name in ("excel_process", "word_process"):
        spec = TOOLS[name]
        assert not spec.readonly and spec.needs_ctx and spec.brief is not None
        assert asks_card(spec, lambda: None, {}) is False, "只产一份文件、原件不动：不弹卡（铁律 2）"
    assert TOOLS["word_read"].readonly
    files = TOOL_GROUPS["files"][2]
    assert {"excel_process", "word_read", "word_process"} <= set(files)
    assert "path" not in json.dumps([TOOLS[n].parameters for n in ("excel_process", "word_read", "word_process")])


def test_excel_process_makes_a_new_file_and_offers_it(conn, library):
    ids, locals_ = library
    before = _sha(locals_[ids["xl"]])
    ctx = _ctx()
    said = TOOLS["excel_process"].handler(conn, {"file_id": ids["xl"], "ops": [
        {"op": "calc", "column": "F", "rows": "2-3", "expr": "D*E"},
        {"op": "delete_rows_where", "column": "D", "rule": "eq", "value": "0", "rows": "2-3"},
    ]}, ctx)
    assert _sha(locals_[ids["xl"]]) == before, "原件一个字节都不动"
    assert len(ctx.outputs) == 1
    got = ctx.outputs[0]
    assert got["name"].startswith("T6-01 玻璃提料单_加工_") and got["name"].endswith(".xlsx"), \
        "按库里那份的名字起名，不按缓存的对象键"
    ws = load_workbook(got["path"])["料单"]
    assert ws["F2"].value == 200 and ws.max_row == 2
    assert got["file_id"] and conn.execute("SELECT doc_kind FROM files WHERE id = ?",
                                           (got["file_id"],)).fetchone()["doc_kind"] == "converted"
    assert "算了 2 行" in said and "删了 1 行" in said and "原件没动" in said
    assert f"文件 #{got['file_id']}" in said


def test_without_a_file_id_the_file_just_dropped_in_is_used(conn, library):
    ids, _locals = library
    ctx = _ctx([ids["wd"]])
    said = TOOLS["word_process"].handler(conn, {"ops": [{"op": "replace", "find": "冠鲁", "replace": "沐鑫"}]}, ctx)
    assert ctx.outputs, said
    assert Document(ctx.outputs[0]["path"]).paragraphs[1].text == "需方：山东沐鑫建设有限公司"
    assert ctx.outputs[0]["name"].startswith("冠鲁合同_加工_")


def test_word_read_numbers_paragraphs_for_the_model(conn, library):
    ids, _locals = library
    out = json.loads(TOOLS["word_read"].handler(conn, {"file_id": ids["wd"]}, _ctx()))
    assert out["段落与表格"][1] == {"段": 2, "字": "需方：山东冠鲁建设有限公司"}
    assert "冠鲁合同.docx" in out["文件"]


def test_a_named_output_keeps_the_name(conn, library):
    ids, _locals = library
    ctx = _ctx()
    TOOLS["excel_process"].handler(conn, {"file_id": ids["xl"], "name": "冠鲁 改单价/12月",
                                          "ops": [{"op": "set", "cells": [{"cell": "E2", "value": "110"}]}]}, ctx)
    assert ctx.outputs[0]["name"] == "冠鲁 改单价_12月.xlsx"


def test_a_failed_step_offers_nothing_and_says_why(conn, library):
    ids, _locals = library
    ctx = _ctx()
    said = TOOLS["excel_process"].handler(conn, {"file_id": ids["xl"], "ops": [{"op": "delete_rows", "rows": "99"}]},
                                          ctx)
    assert not ctx.outputs
    assert said.startswith("第 1 步（删行）") and "没出文件" in said
    assert "excel_" not in said and "ops" not in said, "上屏的那句不出现英文工具名与参数名"


def test_a_knowledge_base_original_is_not_processed(conn, library, monkeypatch):
    from bll.ai import edit_tools, file_tools

    ids, _locals = library
    monkeypatch.setattr(file_tools, "_kb_convert_refusal", lambda c, i: file_tools.KB_NOT_CONVERTED_SAID)
    ctx = _ctx()
    said = TOOLS["word_process"].handler(conn, {"file_id": ids["wd"], "ops": [{"op": "replace", "find": "a",
                                                                                "replace": "b"}]}, ctx)
    assert said == edit_tools.KB_NOT_PROCESSED_SAID and not ctx.outputs


def test_the_tool_strip_says_what_will_be_done_in_plain_words(conn, library):
    ids, _locals = library
    args = {"file_id": ids["xl"], "ops": [
        {"op": "calc", "column": "F", "rows": "2-3", "expr": "D*E", "digits": 2},
        {"op": "sort", "rows": "2-3", "by": [{"column": "B", "desc": True}]},
        {"op": "delete_rows_where", "column": "D", "rule": "eq", "value": "0"},
    ]}
    brief = TOOLS["excel_process"].brief(conn, args, None)
    assert brief.said.startswith("把《T6-01 玻璃提料单.xlsx》") and "加工成一份新的 Excel，3 步。" in brief.said
    assert brief.lines[0] == "第 1 步 按列算：F 列 = D*E（第 2-3 行），留 2 位小数"
    assert brief.lines[1] == "第 2 步 排序：第 2-3 行按 B 列从大到小"
    assert brief.lines[2] == "第 3 步 按条件删行：D 列等于「0」的行"
    shown = [brief.said, *brief.lines, *(r.name for r in brief.rows)]
    for word in ("excel_process", "delete_rows_where", "calc", "ops", "file_id"):
        assert not any(word in t for t in shown), word
    payload = tool_brief.payload(brief, "excel_process", args, conn)
    assert payload["title"] == "加工 Excel"


def test_briefs_never_raise_on_bad_arguments(conn):
    for name in ("excel_process", "word_process"):
        for args in ({}, {"ops": "不是一列"}, {"ops": [1, None, {"op": 3}]}, {"file_id": "x"}):
            brief = TOOLS[name].brief(conn, args, None)
            assert brief.said.endswith("。")
