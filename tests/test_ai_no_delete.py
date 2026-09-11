"""AI 只能存、管、改，不能删（2026-09-04 用户第 6 条）+ 新增的存储 / 归属工具。

护栏：
- bll/ai/tools.py 不 import bll/store/deletes.py；
- 除 skill_delete（维护模式下删 AI 自己的规矩，2026-08-30 第 13 条既有）外，
  没有任何工具的 handler 里出现 DELETE 语句，工具名也不含 delete / remove。
"""

import inspect
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import exports  # noqa: E402
from bll.ai import tools  # noqa: E402
from bll.store import db  # noqa: E402

#: 唯一允许的例外：维护模式里删 AI 规矩，不碰业务数据
_ALLOWED = {"skill_delete"}


def test_tools_module_never_imports_deletes():
    src = Path(tools.__file__).read_text(encoding="utf-8")
    assert "bll.store.deletes" not in src and "from bll.store import deletes" not in src


def test_no_tool_deletes_business_data():
    offenders = []
    for name, spec in tools.TOOLS.items():
        if name in _ALLOWED:
            continue
        lowered = name.lower()
        if "delete" in lowered or "remove" in lowered:
            offenders.append(f"{name}: 名字像删除")
        try:
            body = inspect.getsource(spec.handler)
        except (OSError, TypeError):
            body = ""
        if "DELETE FROM" in body.upper() or "delete_" in body:
            offenders.append(f"{name}: handler 里有删除")
    assert not offenders, offenders


def test_modules_reachable_from_new_tools_have_no_delete_sql():
    """复核意见：只看 handler 源码太浅——新工具调到的模块也不许出现 DELETE。"""
    from bll import exports_order
    from bll.store import chat_records, customer_overview, order_ops

    for mod in (order_ops, chat_records, customer_overview, exports_order):
        src = Path(mod.__file__).read_text(encoding="utf-8")
        assert "DELETE FROM" not in src.upper().replace("DELETE  FROM", "DELETE FROM"), mod.__name__


_SEED_TABLES = ("orders", "files", "task_sheets", "task_lines", "material_lists",
                "material_lines", "contracts", "chat_messages", "customers", "kb_entries",
                "remark_templates")


def _counts(conn) -> dict:
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in _SEED_TABLES}


def test_write_tools_never_shrink_business_tables(monkeypatch, tmp_path):
    """行为护栏：把每个写工具真的跑一遍，业务表行数只增不减。"""
    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    conn = db.connect(":memory:")
    tools.TOOLS["create_order"].handler(conn, {"customer": "甲"})
    no = conn.execute("SELECT contract_no FROM orders").fetchone()[0]
    fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES('x','a.xls')").lastrowid
    ml = conn.execute("INSERT INTO material_lists(file_id) VALUES(?)", (fid,)).lastrowid
    conn.execute("INSERT INTO material_lines(material_list_id, glass_no) VALUES(?, 'G')", (ml,))
    tid = conn.execute("INSERT INTO task_sheets(task_no, customer, file_id) VALUES('T','甲',?)", (fid,)).lastrowid
    conn.execute("INSERT INTO task_lines(task_sheet_id, glass_no) VALUES(?, 'G')", (tid,))
    conn.execute("INSERT INTO contracts(file_id, contract_no) VALUES(?, 'C')", (fid,))
    conn.execute("INSERT INTO remark_templates(process, text, status) VALUES('磨边','精磨','pending')")
    conn.commit()
    before = _counts(conn)

    calls = [
        ("assign_to_order", {"order_no": no, "kind": "file", "ids": [fid]}),
        ("assign_to_order", {"order_no": no, "kind": "task_sheet", "ids": [tid]}),
        ("assign_to_order", {"kind": "file", "ids": [fid], "unbind": True}),
        ("add_chat_note", {"customer": "甲", "content": "要点", "sent_at": "2026-09-04 10:00"}),
        ("assign_to_order", {"order_no": no, "kind": "chat_message", "ids": [1]}),
        ("update_order_field", {"contract_no": no, "field": "project_name", "value": "P"}),
        ("update_order_field", {"contract_no": no, "field": "order_date", "value": "2026-09-04"}),
        ("kb_add", {"kind": "note", "title": "t", "body": "b"}),
        ("add_remark_template", {"process": "磨边", "text": "粗磨"}),
        ("confirm_remark_template", {"template_id": 1}),
        ("update_customer_info", {"customer": "甲", "fields": {"contact": "张三", "mobile": "13800000000"}}),
        ("sync_crm", {}),
    ]
    for name, args in calls:
        said = tools.TOOLS[name].handler(conn, args)
        after = _counts(conn)
        shrunk = {t: (before[t], after[t]) for t in _SEED_TABLES if after[t] < before[t]}
        assert not shrunk, f"{name} 让表行数减少了：{shrunk}（{said}）"
        before = after
    conn.close()


def test_assign_requires_order_no_unless_unbind_and_validates():
    conn = db.connect(":memory:")
    tools.TOOLS["create_order"].handler(conn, {"customer": "甲"})
    no = conn.execute("SELECT contract_no FROM orders").fetchone()[0]
    fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES('x','a')").lastrowid
    conn.commit()
    said = tools.TOOLS["assign_to_order"].handler(conn, {"kind": "file", "ids": [fid]})
    assert "参数缺失：order_no" in said and "unbind" in said
    tools.TOOLS["assign_to_order"].handler(conn, {"order_no": no, "kind": "file", "ids": [fid]})
    assert conn.execute("SELECT order_id FROM files").fetchone()[0] is not None
    said = tools.TOOLS["assign_to_order"].handler(conn, {"kind": "file", "ids": [fid], "unbind": True})
    assert "取消" in said and conn.execute("SELECT order_id FROM files").fetchone()[0] is None

    said = tools.TOOLS["add_chat_note"].handler(conn, {"customer": "甲", "content": "x", "sent_at": "昨天"})
    assert "sent_at 格式不对" in said
    said = tools.TOOLS["add_chat_note"].handler(conn, {"customer": "甲", "content": "x", "sent_at": "2026/9/4 8:05"})
    assert "已记入" in said
    assert conn.execute("SELECT sent_at FROM chat_messages").fetchone()[0] == "2026-09-04 08:05:00"

    assert "YYYY-MM-DD" in tools.TOOLS["update_order_field"].handler(
        conn, {"contract_no": no, "field": "delivery_date", "value": "下周三"})
    assert "不能改成空" in tools.TOOLS["update_order_field"].handler(
        conn, {"contract_no": no, "field": "customer", "value": " "})
    conn.close()


def test_new_store_tools_are_write_tools_and_work(monkeypatch, tmp_path):
    for name in ("create_order", "assign_to_order", "add_chat_note", "update_customer_info"):
        assert name in tools.TOOLS and tools.TOOLS[name].readonly is False, name
    assert "export_order_sheet" not in tools.TOOLS, "2026-09-05：文书由界面按大合同出，AI 只做体检与带路"

    conn = db.connect(":memory:")
    said = tools.TOOLS["create_order"].handler(conn, {"customer": "甲", "project_name": "P"})
    assert "已新建合同号" in said
    no = conn.execute("SELECT contract_no FROM orders").fetchone()[0]
    assert no in said
    assert "客户名" in tools.TOOLS["create_order"].handler(conn, {"customer": ""})
    assert "已存在" in tools.TOOLS["create_order"].handler(conn, {"customer": "甲", "contract_no": no})

    fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES('x','a.dwg')").lastrowid
    conn.commit()
    said = tools.TOOLS["assign_to_order"].handler(conn, {"order_no": no, "kind": "file", "ids": [fid]})
    assert f"归到合同号「{no}」" in said
    assert conn.execute("SELECT order_id FROM files WHERE id=?", (fid,)).fetchone()[0] is not None
    assert "没有找到合同号" in tools.TOOLS["assign_to_order"].handler(
        conn, {"order_no": "没有", "kind": "file", "ids": [fid]})
    assert "kind" in tools.TOOLS["assign_to_order"].handler(conn, {"order_no": no, "kind": "x", "ids": [1]})
    assert "ids" in tools.TOOLS["assign_to_order"].handler(conn, {"order_no": no, "kind": "file", "ids": "1"})

    said = tools.TOOLS["add_chat_note"].handler(
        conn, {"customer": "甲", "content": "电话确认尺寸", "order_no": no})
    assert "已记入" in said
    row = conn.execute("SELECT customer, content, order_id, source FROM chat_messages").fetchone()
    assert row["customer"] == "甲" and row["order_id"] is not None and row["source"] == "ai"

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    said = tools.TOOLS["order_export_readiness"].handler(conn, {"order_no": no})
    assert "还没有料单明细" in said            # 没明细 → 如实说
    assert "没有找到合同号" in tools.TOOLS["order_export_readiness"].handler(conn, {"order_no": "zzz"})
    assert not list((tmp_path / "exports").glob("*")) if (tmp_path / "exports").exists() else True
    conn.close()


def test_tool_schemas_expose_new_tools():
    names = {t["function"]["name"] for t in tools.tool_schemas("normal")}
    assert {"create_order", "assign_to_order", "add_chat_note", "order_export_readiness",
            "get_customer_info", "update_customer_info"} <= names
    assert "skill_delete" not in names          # 维护模式才可见（既有口径）
