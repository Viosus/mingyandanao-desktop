"""AI 删东西一律过确认卡片、卡上写清删的是什么（2026-10-14）+ 存储 / 归属工具。

由来：2026-09-04 用户第 6 条「AI 只能存、管、改，不能删」，这份测试原先锁的就是它；2026-10-14 用户拍板
「删除要放开到所有，可以推翻 9.04 的那一条，用户确定就行」——现在锁的是「删得了，但每一次都要用户确定」：
- 会删东西的工具都在 `_DELETERS` 里，**每一个都是写工具**（readonly=False → 确认卡片），**每一个都说得出删的是什么**
  （`ToolSpec.brief`，2026-12-06 起；原先是 `preview`：卡上摆删的是哪几样）；
- 名单外的工具名字不许像删除、handler 里不许有 DELETE / delete_——新加一个删除工具必须同时登记进名单；
- bll/ai/tools.py 自己仍不 import bll/store/deletes.py：删业务数据走 `bll/ai/library_tools.py`，
  与资源页按钮同一个函数（`deletes.delete_files` / `delete_order`）。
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

#: 会删东西的工具（2026-10-14 删除放开）。新加一个删除工具要同时登记在这里
_DELETERS = {"file_delete", "order_delete", "kb_page_delete", "skill_delete", "memory_forget",
             "todo_delete", "price_rows_delete", "normalize_delete", "chat_session_delete",
             "brain_customer_delete", "brain_meeting_delete",
             "rule_sample_delete",          # 2026-10-16 规则学习：删规则样本（原件与员工那份文件不动）
             "kb_folder_edit",              # 2026-11-08 知识库文件夹：改名或删文件夹（页挪到上一层，页本身一字不动）
             "brand_table_edit",            # 2026-12-06 改流动价格表：其中删一类、删一个品牌、并回「其他」会删行
             "agent_delete"}                # 2026-12-15 删一个人建的助手（它自己跑的设置一起关掉）


def test_the_code_side_list_is_this_list():
    """2026-12-14 用户要求了的写操作免确认卡，删除类照旧恒弹卡：程序认的是 `tools.DELETERS`，必须与这份名单一字不差。"""
    assert set(tools.DELETERS) == _DELETERS


def test_tools_module_never_imports_deletes():
    src = Path(tools.__file__).read_text(encoding="utf-8")
    assert "bll.store.deletes" not in src and "from bll.store import deletes" not in src


def test_every_deleting_tool_asks_first_and_says_what_goes():
    for name in sorted(_DELETERS):
        spec = tools.TOOLS.get(name)
        assert spec is not None, f"{name} 不在工具表里"
        assert spec.readonly is False, f"{name} 会删东西，必须是写工具（过确认卡片）"
        assert spec.surface == "data", name
        assert spec.brief is not None, f"{name} 没有确认卡上那一句（ToolSpec.brief），人看不出删的是什么"


def test_no_other_tool_deletes_business_data():
    offenders = []
    for name, spec in tools.TOOLS.items():
        if name in _DELETERS:
            continue
        lowered = name.lower()
        if "delete" in lowered or "remove" in lowered or "forget" in lowered:
            offenders.append(f"{name}: 名字像删除却不在 _DELETERS 里")
        try:
            body = inspect.getsource(spec.handler)
        except (OSError, TypeError):
            body = ""
        if "DELETE FROM" in body.upper() or "delete_" in body:
            offenders.append(f"{name}: handler 里有删除")
    assert not offenders, offenders


def test_business_deletes_go_through_the_same_functions_as_the_buttons(tmp_path):
    """删文件 / 删订单走的是资源页按钮那两个函数；删订单只删这一行、名下的东西解绑。"""
    conn = db.connect(str(tmp_path / "d.db"))
    tools.TOOLS["create_order"].handler(conn, {"customer": "甲", "order_no": "JX260101001"})
    oid = conn.execute("SELECT id FROM orders").fetchone()[0]
    fid = conn.execute("INSERT INTO files(sha256, src_path, order_id) VALUES('x','a.xls',?)", (oid,)).lastrowid
    ml = conn.execute("INSERT INTO material_lists(file_id, order_id) VALUES(?, ?)", (fid, oid)).lastrowid
    conn.execute("INSERT INTO material_lines(material_list_id, glass_no) VALUES(?, 'G')", (ml,))
    conn.commit()
    brief = tools.TOOLS["order_delete"].brief(conn, {"order_nos": ["JX260101001", "JX260101999"]}, None)
    assert brief.said == "删除 1 单：订单号「JX260101001」（客户 甲，项目 未提供）。", brief
    assert brief.lines == ("没查到，不会动：订单号「JX260101999」",)
    said = tools.TOOLS["order_delete"].handler(conn, {"order_nos": ["JX260101001"]})
    assert said.startswith("已删除订单号「JX260101001」")
    assert conn.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
    assert conn.execute("SELECT order_id FROM files WHERE id=?", (fid,)).fetchone()[0] is None
    brief = tools.TOOLS["file_delete"].brief(conn, {"file_ids": [fid]}, None)
    # 连带删掉的解析内容并进那一句（对象）；「删掉之后：…找不回来」那一行 2026-10-15 删了（确认卡只留问题 + 对象）
    assert brief.said.startswith("删除 1 份文件，连同由它们解析出的任务单、料单、合同：《a.xls》"), brief
    assert "找不回来" not in brief.said and not brief.lines
    said = tools.TOOLS["file_delete"].handler(conn, {"file_ids": [fid]})
    assert "已删除 1 份文件" in said and "1 份料单" in said
    assert conn.execute("SELECT COUNT(*) FROM material_lines").fetchone()[0] == 0
    conn.close()


#: 放行的删除（2026-12-12）：`order_ops._forget_extra_rows` 只拿掉这一单自己「另记的号」那几行记账（`form_drafts` 里
#: `order-jx:<号>`），不碰业务数据；它是换订单号的一部分（明言AI 走 `order_rename`，过确认卡片；导入时把号填成订单号要拿掉同号的另记行）
_ALLOWED_DELETERS = {"bll.store.order_ops": "_forget_extra_rows"}


def _without_function(src: str, name: str) -> str:
    """源码里去掉一个顶层函数（`def name(` 到下一个顶层 def / class / 常量）。"""
    lines = src.splitlines()
    out, skipping = [], False
    for line in lines:
        if line.startswith(f"def {name}("):
            skipping = True
            continue
        if skipping and line and not line[0].isspace() and not line.startswith(")"):
            skipping = False
        if not skipping:
            out.append(line)
    return "\n".join(out)


def test_modules_reachable_from_new_tools_have_no_delete_sql():
    """复核意见：只看 handler 源码太浅——新工具调到的模块也不许出现 DELETE（放行的那一个函数之外）。"""
    from bll import exports_order
    from bll.store import chat_records, customer_overview, order_ops

    for mod in (order_ops, chat_records, customer_overview, exports_order):
        src = Path(mod.__file__).read_text(encoding="utf-8")
        allowed = _ALLOWED_DELETERS.get(mod.__name__)
        if allowed:
            body = inspect.getsource(getattr(mod, allowed))
            for stmt in body.upper().split("DELETE FROM")[1:]:
                assert stmt.lstrip().startswith("FORM_DRAFTS"), f"{mod.__name__}.{allowed} 只许删 form_drafts 的记账行"
            assert "EXTRA_NO_PREFIX" in body, allowed
            src = _without_function(src, allowed)
        assert "DELETE FROM" not in src.upper().replace("DELETE  FROM", "DELETE FROM"), mod.__name__


_SEED_TABLES = ("orders", "files", "task_sheets", "task_lines", "material_lists",
                "material_lines", "contracts", "chat_messages", "customers", "knowledge_pages")


def _counts(conn) -> dict:
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in _SEED_TABLES}


def test_write_tools_never_shrink_business_tables(monkeypatch, tmp_path):
    """行为护栏：把不删东西的写工具真的跑一遍，业务表行数只增不减（删除工具在 `_DELETERS` 里另有用例）。"""
    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    conn = db.connect(":memory:")
    tools.TOOLS["create_order"].handler(conn, {"customer": "甲"})
    oid = conn.execute("SELECT id FROM orders").fetchone()[0]      # 没有订单号的单（2026-10-23）：按 order_id 指
    fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES('x','a.xls')").lastrowid
    ml = conn.execute("INSERT INTO material_lists(file_id) VALUES(?)", (fid,)).lastrowid
    conn.execute("INSERT INTO material_lines(material_list_id, glass_no) VALUES(?, 'G')", (ml,))
    tid = conn.execute("INSERT INTO task_sheets(task_no, customer, file_id) VALUES('T','甲',?)", (fid,)).lastrowid
    conn.execute("INSERT INTO task_lines(task_sheet_id, glass_no) VALUES(?, 'G')", (tid,))
    conn.execute("INSERT INTO contracts(file_id) VALUES(?)", (fid,))
    conn.commit()
    before = _counts(conn)

    calls = [
        ("assign_to_order", {"order_id": oid, "kind": "file", "ids": [fid]}),
        ("assign_to_order", {"order_id": oid, "kind": "task_sheet", "ids": [tid]}),
        ("assign_to_order", {"kind": "file", "ids": [fid], "unbind": True}),
        ("add_chat_note", {"customer": "甲", "content": "要点", "sent_at": "2026-09-04 10:00"}),
        ("assign_to_order", {"order_id": oid, "kind": "chat_message", "ids": [1]}),
        ("update_order_field", {"order_id": oid, "field": "project_name", "value": "P"}),
        ("update_order_field", {"order_id": oid, "field": "order_date", "value": "2026-09-04"}),
        ("order_rename", {"order_id": oid, "new_no": "JX260904001"}),
        ("kb_page_propose", {"kind": "case", "title": "t", "body": "b"}),   # 原 kb_add（常用功能，2026-10-08 删了）
        ("update_customer_info", {"customer": "甲", "fields": {"contact": "张三", "mobile": "13800000000"}}),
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
    tools.TOOLS["create_order"].handler(conn, {"customer": "甲", "order_no": "JX260904001"})
    no = conn.execute("SELECT order_no FROM orders").fetchone()[0]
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
        conn, {"order_no": no, "field": "delivery_date", "value": "下周三"})
    assert "不能改成空" in tools.TOOLS["update_order_field"].handler(
        conn, {"order_no": no, "field": "customer", "value": " "})
    said = tools.TOOLS["update_order_field"].handler(conn, {"order_no": no, "field": "project_name", "value": "一期"})
    assert said == "订单号「JX260904001」的项目名称已改为「一期」", said
    # 结果句与原因里字段写中文名（2026-12-06，`order_ops.ORDER_FIELD_ZH`）
    why = tools.TOOLS["update_order_field"].handler(conn, {"order_no": no, "field": "delivery_date", "value": "下周三"})
    assert why == "交货日期必须是 YYYY-MM-DD 格式（给的是「下周三」）", why
    why = tools.TOOLS["update_order_field"].handler(conn, {"order_no": no, "field": "amount", "value": "1"})
    assert why == "字段「amount」不允许改（可改：状态、制单日期、交货日期、项目名称、客户名称）", why
    assert "没有找到订单号「JX999999999」" in tools.TOOLS["update_order_field"].handler(
        conn, {"order_no": "JX999999999", "field": "project_name", "value": "x"})
    conn.close()


def test_new_store_tools_are_write_tools_and_work(monkeypatch, tmp_path):
    for name in ("create_order", "assign_to_order", "add_chat_note", "update_customer_info"):
        assert name in tools.TOOLS and tools.TOOLS[name].readonly is False, name
    assert "export_order_sheet" not in tools.TOOLS, "2026-09-05：文书由界面按大合同出，AI 只做体检与带路"

    conn = db.connect(":memory:")
    # 没给订单号：空着、写「订单号未提供」，不出 LS 临时号（2026-10-23）；订单 id 照写，下一步按它点名
    said = tools.TOOLS["create_order"].handler(conn, {"customer": "甲", "project_name": "P"})
    assert said.startswith("已新建订单") and "订单号未提供" in said and "订单 id=" in said, said
    assert conn.execute("SELECT order_no FROM orders").fetchone()[0] == ""
    said = tools.TOOLS["create_order"].handler(conn, {"customer": "甲", "project_name": "P", "order_no": "jx260904001"})
    assert "订单号「JX260904001」" in said, said
    no = "JX260904001"
    assert "客户名" in tools.TOOLS["create_order"].handler(conn, {"customer": ""})
    assert "已经有一单" in tools.TOOLS["create_order"].handler(conn, {"customer": "甲", "order_no": no})
    assert "不是订单号的形态" in tools.TOOLS["create_order"].handler(conn, {"customer": "甲", "order_no": "LS260904001"})

    fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES('x','a.dwg')").lastrowid
    conn.commit()
    said = tools.TOOLS["assign_to_order"].handler(conn, {"order_no": no, "kind": "file", "ids": [fid]})
    assert f"归到订单号「{no}」" in said
    assert conn.execute("SELECT order_id FROM files WHERE id=?", (fid,)).fetchone()[0] is not None
    assert "没有找到订单号" in tools.TOOLS["assign_to_order"].handler(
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
    assert "没有找到订单号" in tools.TOOLS["order_export_readiness"].handler(conn, {"order_no": "zzz"})
    assert not list((tmp_path / "exports").glob("*")) if (tmp_path / "exports").exists() else True
    conn.close()


def test_tool_schemas_expose_new_tools():
    names = {t["function"]["name"] for t in tools.tool_schemas("normal")}
    assert {"create_order", "assign_to_order", "add_chat_note", "order_export_readiness",
            "get_customer_info", "update_customer_info"} <= names
    # 2026-10-14 起删规则不再只在维护模式里：有「维护 AI 规则」的人普通对话里就看得见（权限另有用例）
    assert tools.TOOLS["skill_delete"].requires_mode == ""
