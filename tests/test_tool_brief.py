"""确认卡与工具条上「要做的事」那一句的数据层（`bll/ai/tool_brief.py`、`bll/ai/arg_labels.py`；2026-12-06）。

用户 2026-12-06：明言AI 问要不要执行某个指令时，「每次都不用自然语言告诉用户执行的指令和代码是什么意思」。
拍板「程序写人话」：每张确认卡第一行由程序写一句要做的事，下面逐项「中文名：值」，原始参数收进「展开原始参数」。

这一份钉数据通路（界面那一步另起一笔）：

- 每个写工具都有自己的 `ToolSpec.brief`；唯一的例外登记在 `WAITING_PREVIEW`（还挂着老的 `preview`，只许变短）；
- 109 个工具的每一个参数都有中文名（退到通用渲染时一行英文都不许有）；
- 通用渲染器把布尔、空串、一串编号、对象、一串对象、长文字、文件与订单的编号读成人话；
- `payload` 是唯一出口、永不抛；`archived` / `read` 是存档那一格的形状。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai import arg_labels, tool_brief  # noqa: E402
from bll.ai.tool_brief import Brief, Row  # noqa: E402
from bll.ai.tools import TOOLS  # noqa: E402
from bll.store import db  # noqa: E402
from bll.widgets import chat_text  # noqa: E402
from tests.test_no_arrow_literals import _PICTO  # noqa: E402
from tests.test_no_hints_ui import _is_name, _reminder_marker, _tail_marker  # noqa: E402

_CJK = re.compile("[一-鿿]")

#: 还没迁成 `brief`、仍由老的 `preview` 那几行顶着的写工具（过渡件：`chat_service._preview_lines` →
#: `tool_brief.from_card_lines`）。**只许变短**：`normalize_add` 的登记行夹着术语库那批没提交的改动，2026-12-06 那一轮
#: 没迁——等那批落库后迁成 brief，同一笔从这里拿掉；拿空之后 `ToolSpec.preview` 与那条通路一起删。
WAITING_PREVIEW: set = {"normalize_add"}


def _write_tools():
    return sorted(name for name, spec in TOOLS.items() if not spec.readonly)


# ---------------------------------------------------------------- 每个写工具都说得出这一次要做什么

def test_every_write_tool_says_what_it_does():
    silent = [name for name in _write_tools() if TOOLS[name].brief is None and name not in WAITING_PREVIEW]
    assert not silent, f"这几个写工具没有 brief（新加的写工具同一笔写 `ToolSpec.brief`，不往 WAITING_PREVIEW 里登）：{silent}"
    mute = [name for name in sorted(WAITING_PREVIEW) if name in TOOLS and TOOLS[name].preview is None]
    assert not mute, f"WAITING_PREVIEW 里这几个连老的 preview 也没有，确认卡上说不出那一句：{mute}"


def test_the_waiting_list_only_shrinks():
    """登记着的每一个都得是真还没迁的写工具：写了 `brief`（或工具没了、改成只读了）就得从名单里拿掉；
    名单之外不许再有工具挂 `preview`；名单只许是 2026-12-06 留下的那一个。"""
    stale = [name for name in sorted(WAITING_PREVIEW)
             if name not in TOOLS or TOOLS[name].readonly or TOOLS[name].brief is not None]
    assert not stale, f"WAITING_PREVIEW 里这几个已经不用登记了，拿掉：{stale}"
    extra = [name for name, spec in sorted(TOOLS.items()) if spec.preview is not None and name not in WAITING_PREVIEW]
    assert not extra, f"`preview` 是过渡件，这几个工具不许再挂它（写 `brief`）：{extra}"
    assert WAITING_PREVIEW <= {"normalize_add"}, "名单只许变短：新加的写工具同一笔写 brief"


def test_a_brief_hook_is_what_tool_spec_calls_it():
    """契约的形状：`ToolSpec.brief` 缺省没有；交了就是 `fn(conn, args, ctx) -> Brief`。"""
    from bll.ai.tools import ToolSpec

    spec = ToolSpec(name="x", description="d", parameters={"type": "object", "properties": {}},
                    handler=lambda conn, args: "ok", readonly=False)
    assert spec.brief is None
    told = ToolSpec(name="x", description="d", parameters={"type": "object", "properties": {}},
                    handler=lambda conn, args: "ok", readonly=False,
                    brief=lambda conn, args, ctx: Brief("把「甲」改成「乙」。"))
    assert told.brief(None, {}, None).said == "把「甲」改成「乙」。"


# ---------------------------------------------------------------- 每个参数都有中文名

def _nested_props(prop: dict) -> dict:
    if prop.get("type") == "object":
        return prop.get("properties") or {}
    if prop.get("type") == "array" and (prop.get("items") or {}).get("type") == "object":
        return (prop.get("items") or {}).get("properties") or {}
    return {}


def _named(name: str, key: str) -> bool:
    return name != key and bool(_CJK.search(name)) and _is_name(name)


def test_every_parameter_of_every_tool_has_a_chinese_name():
    """退到通用渲染时行名就是它：109 个工具的每一个顶层参数都要叫得出中文名，像个名字（12 字以内、不带句读）。"""
    assert len(TOOLS) >= 109
    bad = []
    for tool, spec in TOOLS.items():
        for key in ((spec.parameters or {}).get("properties") or {}):
            name = arg_labels.label(tool, key)
            if not _named(name, key):
                bad.append((tool, key, name))
    assert not bad, f"这几个参数没有中文名（bll/ai/arg_labels.py 的三张表里起一个）：{bad}"


def test_nested_parameters_of_write_tools_have_chinese_names_too():
    """写工具里对象、一串对象的那一层（要改的格、要改的价、联系人…）：声明了的子键同样要有中文名。"""
    bad = []
    for tool in _write_tools():
        for key, prop in ((TOOLS[tool].parameters or {}).get("properties") or {}).items():
            for sub in _nested_props(prop):
                name = arg_labels.label(tool, sub, parent=key)
                if not _named(name, sub):
                    bad.append((tool, f"{key}.{sub}", name))
    assert not bad, f"这几个嵌套的参数没有中文名：{bad}"


def test_a_nested_name_is_not_borrowed_from_the_top_level_one():
    """试转的顶层 layout 是「转成哪种」；草稿规则里的 layout 是那条规则的版式——两格不是一回事。"""
    assert arg_labels.label("rule_trial", "layout") == "转成哪种"
    assert arg_labels.label("rule_trial", "layout", parent="drafts") == "版式"
    # 客户资料那几格照本机客户资料的字段名
    assert arg_labels.label("update_customer_info", "phone", parent="fields") == "联系电话"
    # 哪张表里都没有的键照原样交回（模型自己写的中文键原样就是名字）
    assert arg_labels.label("update_customer_info", "联系人", parent="fields") == "联系人"
    assert arg_labels.label("nope", "zzz") == "zzz"


def _sample_of(prop: dict):
    kind = prop.get("type")
    if kind == "boolean":
        return True
    if kind in ("integer", "number"):
        return 3
    if kind == "array":
        items = prop.get("items") or {}
        if items.get("type") == "object":
            return [{k: _sample_of(p) for k, p in (items.get("properties") or {}).items()} or {"名字": "值"}]
        return [_sample_of(items) if items else "甲", _sample_of(items) if items else "乙"]
    if kind == "object":
        return {k: _sample_of(p) for k, p in (prop.get("properties") or {}).items()} or {"名字": "值"}
    enum = prop.get("enum")
    return enum[0] if enum else "样例"


def test_the_generic_rendering_of_every_write_tool_reads_as_chinese():
    """没有自己那一句的工具退到这一份：标题是工具的中文名、每一行的名字是中文名，一个英文参数名都不露。"""
    for tool in _write_tools():
        props = (TOOLS[tool].parameters or {}).get("properties") or {}
        args = {key: _sample_of(prop) for key, prop in props.items()}
        got = tool_brief.payload(None, tool, args, None)
        assert got["said"] == ""
        assert got["title"] != tool and _CJK.search(got["title"]), (tool, got["title"])
        assert tool_brief.read(got) is not None or not args, tool
        for row in got["rows"]:
            assert _CJK.search(row["name"]) and _is_name(row["name"]), (tool, row)
            assert row["name"] not in props, (tool, row)
        for line in got["lines"]:
            for key, prop in props.items():
                for sub in _nested_props(prop):
                    assert not re.search(rf"(?<![A-Za-z_]){re.escape(sub)}(?![A-Za-z_])", line), (tool, sub, line)


# ---------------------------------------------------------------- 通用渲染器：值读成人话

def test_plain_values_read_as_people_would_say_them():
    assert arg_labels.say("convert_file", "merge", True) == ("是", "")
    assert arg_labels.say("assign_to_order", "unbind", False) == ("否", "")
    assert arg_labels.say("memory_save", "text", "") == ("（空）", "")
    assert arg_labels.say("memory_save", "text", "  回答先说结论  ") == ("回答先说结论", "")
    assert arg_labels.say("cost_price_update", "amount", 1760.0) == ("1760", "")


def test_codes_are_translated_and_internal_forms_never_show():
    assert arg_labels.say("skill_propose", "feature", "format")[0] == "转格式"
    assert arg_labels.say("skill_propose", "layout", "contract,order")[0] == "加工承揽合同、订单"
    assert arg_labels.say("skill_propose", "severity", "must")[0] == "必守"
    # 转格式那边的版式键各有名字（附不附明细是两条）
    assert arg_labels.say("convert_file", "layout", "contract_flat")[0] != arg_labels.say(
        "convert_file", "layout", "contract")[0]
    # 订单状态的码看旁边那一格才翻得出
    args = {"order_no": "JX260801004", "field": "status", "value": "complete"}
    assert arg_labels.say("update_order_field", "field", "status", None, args)[0] == "状态"
    assert arg_labels.say("update_order_field", "value", "complete", None, args)[0] == "信息收集完全"
    # 规则的内部编号写法不上屏
    assert arg_labels.say("skill_propose", "rule_id", "rule:12")[0] == "编号 12"
    assert arg_labels.say("skill_update", "id", "ver:80")[0] == "等审的改法（编号 80）"
    assert arg_labels.say("skill_close", "ids", ["shipped:fmt-delivery-mode", "rule:12"])[0] == "随程序发的、编号 12"
    # 认不出的码照原样（不编一个中文）
    assert arg_labels.say("skill_propose", "feature", "没见过的")[0] == "没见过的"


def test_lists_are_joined_and_long_ones_are_counted():
    assert arg_labels.say("kb_page_hide", "ids", [3, 5]) == ("编号 3、编号 5", "")
    assert arg_labels.say("kb_page_hide", "ids", []) == ("（空）", "")
    shown, full = arg_labels.say("assign_to_order", "ids", [1, 2, 3, 4, 5, 6, 7, 8])
    assert shown == "8 项：编号 1、编号 2、编号 3…"
    assert full.count("编号") == 8
    # 待办的键是一串内部写法，只说几条
    assert arg_labels.say("todo_delete", "keys", ["meeting:900:901", "local:3"]) == ("2 条", "")
    assert arg_labels.say("todo_update", "key", "meeting:900:901") == ("这一条", "")


def test_long_text_is_cut_with_the_whole_text_alongside():
    body = "合同号逐字照抄。" * 40
    shown, full = arg_labels.say("skill_propose", "body", body)
    assert len(shown) == chat_text.ROW_VALUE_LIMIT + 1 and shown.endswith("…")
    assert full == body
    huge = "长" * (chat_text.ROW_FULL_LIMIT + 500)
    assert len(arg_labels.say("skill_propose", "body", huge)[1]) == chat_text.ROW_FULL_LIMIT
    # 换行收成空格：行里一行摆完
    assert arg_labels.say("skill_propose", "body", "第一句。\n第二句。")[0] == "第一句。 第二句。"


def test_an_object_becomes_one_row_per_named_field():
    rows = arg_labels.arg_rows("update_customer_info", {"customer": "冠鲁玻璃",
                                                        "fields": {"phone": "0533-2", "联系人": "李工"},
                                                        "note": None})
    assert [(r.name, r.value) for r in rows] == [("客户名称", "冠鲁玻璃"), ("联系电话", "0533-2"), ("联系人", "李工")]
    # 有一格叫不出中文名：整格写成一段，叫得出的照样用中文名
    rows = arg_labels.arg_rows("update_customer_info", {"customer": "冠鲁玻璃",
                                                        "fields": {"phone": "0533-2", "abc": "x"}})
    assert [(r.name, r.value) for r in rows][1] == ("要改的几格", "联系电话 0533-2；abc x")
    only = arg_labels.arg_rows("update_customer_info", {"customer": "冠鲁玻璃", "fields": {"phone": "1"}},
                               skip=("customer",))
    assert [r.name for r in only] == ["联系电话"]
    assert arg_labels.arg_rows("update_customer_info", None) == []


def test_a_list_of_objects_is_one_sentence_each():
    args = {"file_id": 37, "sheet": "Sheet1", "cells": [{"cell": "B2", "value": 9002}, {"cell": "C3", "value": ""}]}
    assert arg_labels.arg_lines("excel_set_cells", args) == ["格 B2，改成 9002", "格 C3，改成 （空）"]
    rows = {r.name: r.value for r in arg_labels.arg_rows("excel_set_cells", args)}
    assert rows[arg_labels.label("excel_set_cells", "cells")] == "2 项"
    changes = {"note": "12 月调价通知", "changes": [{"rule_id": 311, "amount": 1760, "valid_from": "2026-12-20"}]}
    line = arg_labels.arg_lines("cost_price_update", changes)[0]
    assert "新价 1760" in line and "rule_id" not in line and "amount" not in line
    assert arg_labels.arg_lines("memory_save", {"text": "回答先说结论"}) == []


def _db(tmp_path):
    conn = db.connect(str(tmp_path / "brief.db"))
    return conn


def _file(conn, name="T6-01 玻璃提料单.xls", kind="material_list") -> int:
    cur = conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES(?,?,?)",
                       ("f" * 64, f"D:/收件/{name}", kind))
    conn.commit()
    return int(cur.lastrowid)


def test_a_file_number_is_shown_with_its_name_and_kind(tmp_path):
    conn = _db(tmp_path)
    try:
        fid = _file(conn)
        assert tool_brief.file_said(conn, fid) == f"《T6-01 玻璃提料单.xls》（料单，编号 {fid}）"
        assert arg_labels.say("excel_set_cells", "file_id", fid, conn)[0] == tool_brief.file_said(conn, fid)
        rows = {r.name: r.value for r in arg_labels.arg_rows("convert_file", {"file_ids": [fid], "target": "excel"},
                                                             conn)}
        assert "T6-01 玻璃提料单.xls" in rows[arg_labels.label("convert_file", "file_ids")]
        # 没有连接、库里没有：只写编号，不说「库里没有」
        assert arg_labels.say("excel_set_cells", "file_id", fid)[0] == f"编号 {fid}"
        assert tool_brief.file_said(conn, 999) == "文件（编号 999，没查到）"
        assert tool_brief.file_said(conn, "abc") == "文件（编号 abc，没查到）"
    finally:
        conn.close()


def test_a_file_the_person_cannot_see_is_not_named(tmp_path, monkeypatch):
    """看不见不等于没有：同确认卡原先那句的判据（`tools._shown_row`），看不见的那一份不摆名字与单据类型。"""
    from bll.store import customer_overview

    conn = _db(tmp_path)
    try:
        fid = _file(conn, "别人的合同.pdf", "contract")
        assert "别人的合同.pdf" in arg_labels.say("file_set_kind", "file_id", fid, conn)[0]
        monkeypatch.setattr(customer_overview, "hidden_file_ids", lambda conn, ids, **kw: set(ids))
        said = tool_brief.file_said(conn, fid)
        assert said == f"文件（编号 {fid}，没查到）"
        assert arg_labels.say("file_set_kind", "file_id", fid, conn)[0] == said
        assert "合同" not in said
    finally:
        conn.close()


def test_an_order_number_is_shown_the_way_people_call_it(tmp_path):
    from bll.store.order_ops import create_order

    conn = _db(tmp_path)
    try:
        oid, _no = create_order(conn, customer="冠鲁玻璃", project_name="A地块", order_no="JX260801004")
        bare, _ = create_order(conn, customer="米兰之窗", project_name="二期")
        assert arg_labels.say("update_order_field", "order_id", oid, conn)[0] == "订单号「JX260801004」"
        assert "米兰之窗" in arg_labels.say("update_order_field", "order_id", bare, conn)[0]
        assert arg_labels.say("update_order_field", "order_id", 999, conn)[0] == "订单（编号 999，没查到）"
        assert arg_labels.say("update_order_field", "order_id", oid)[0] == f"编号 {oid}"
    finally:
        conn.close()


# ---------------------------------------------------------------- payload：唯一出口

def test_payload_of_a_brief_is_what_the_card_and_the_archive_get():
    brief = Brief("把客户「冠鲁玻璃」的联系电话从「0533-1」改成「0533-2」。",
                  rows=(Row("客户", "冠鲁玻璃"), Row("联系电话", "0533-2")),
                  lines=("B2 从「1」改成「2」",), unit="格")
    got = tool_brief.payload(brief, "update_customer_info", {"customer": "冠鲁玻璃"})
    assert got == {"title": "改客户资料", "said": "把客户「冠鲁玻璃」的联系电话从「0533-1」改成「0533-2」。",
                   "rows": [{"name": "客户", "value": "冠鲁玻璃"}, {"name": "联系电话", "value": "0533-2"}],
                   "lines": ["B2 从「1」改成「2」"], "unit": "格"}
    json.dumps(got, ensure_ascii=False)                      # 存得进 tool_calls_json
    # 动作随参数变的工具自己起名
    assert tool_brief.payload(Brief("新建客户资料「米兰之窗」。", title="新建客户资料"),
                              "update_customer_info", {})["title"] == "新建客户资料"


def test_payload_cuts_long_rows_and_drops_empty_ones():
    long = "合同号逐字照抄。" * 40
    got = tool_brief.payload(Brief("交一条规则。", rows=(Row("正文", long), Row("", "值"), Row("名字", ""),
                                                   Row("来历", "照组1\n员工合同"))),
                             "skill_propose", {})
    assert [r["name"] for r in got["rows"]] == ["正文", "来历"]
    assert got["rows"][0]["value"].endswith("…") and len(got["rows"][0]["value"]) == chat_text.ROW_VALUE_LIMIT + 1
    assert got["rows"][0]["full"] == long
    assert got["rows"][1] == {"name": "来历", "value": "照组1 员工合同"}
    assert got["unit"] == tool_brief.DEFAULT_UNIT


def test_without_a_brief_the_arguments_are_laid_out_under_chinese_names():
    args = {"customer": "冠鲁玻璃", "fields": {"phone": "0533-2"}}
    got = tool_brief.payload(None, "update_customer_info", args)
    assert got["said"] == "" and got["title"] == "改客户资料"
    assert got["rows"] == [{"name": "客户名称", "value": "冠鲁玻璃"}, {"name": "联系电话", "value": "0533-2"}]
    assert got["lines"] == []
    # 交来的不是 Brief（工具写错了）、句子是空的：一样退到这一份；自己带的行排在前面、同名的不重复
    assert tool_brief.payload("一句话", "update_customer_info", args) == got
    mixed = tool_brief.payload(Brief("", rows=(Row("现在的电话", "0533-1"), Row("客户名称", "冠鲁"))),
                               "update_customer_info", args)
    assert [r["name"] for r in mixed["rows"]] == ["现在的电话", "客户名称", "联系电话"]
    assert mixed["rows"][1]["value"] == "冠鲁"


@pytest.mark.parametrize("args", [None, [], "x", 3, {"a": object()}], ids=["none", "list", "text", "int", "odd"])
def test_payload_never_raises(args, monkeypatch):
    got = tool_brief.payload(None, "没有这个工具", args)
    assert set(got) == {"title", "said", "rows", "lines", "unit"}
    assert tool_brief.payload(Brief("好。"), "", args)["said"] == "好。"

    def boom(*a, **kw):
        raise RuntimeError("坏了")

    monkeypatch.setattr(arg_labels, "arg_rows", boom)
    last = tool_brief.payload(None, "update_customer_info", {"customer": "冠鲁"})
    assert last == {"title": "改客户资料", "said": "", "rows": [], "lines": [], "unit": tool_brief.DEFAULT_UNIT}
    # 连工具的中文名都取不出：那一句照说，不许因为少一个标题就把它丢了
    monkeypatch.setattr(tool_brief, "_title_of", boom)
    assert tool_brief.payload(Brief("好。"), "update_customer_info", args)["said"] == "好。"


# ---------------------------------------------------------------- 存档那一格

def test_archived_keeps_the_first_lines_and_counts_the_rest():
    lines = tuple(f"B{i} 从「{i}」改成「{i + 1}」" for i in range(1, 13))
    got = tool_brief.payload(Brief("改《料单.xls》的 12 格。", lines=lines, unit="格"), "excel_set_cells", {})
    kept = tool_brief.archived(got)
    assert kept["lines"] == list(lines[:chat_text.LINES_SHOWN]) and kept["more"] == 12 - chat_text.LINES_SHOWN
    assert kept["said"] == got["said"] and kept["unit"] == "格" and kept["title"] == got["title"]
    assert tool_brief.archived(kept) == kept                 # 再存一遍不再少、不重复数
    short = tool_brief.archived(tool_brief.payload(Brief("记一条待办。"), "todo_add", {}))
    assert "more" not in short and short["lines"] == []
    assert tool_brief.archived(None) is None
    assert tool_brief.archived({"title": "删除待办", "said": "", "rows": [], "lines": [], "unit": "项"}) is None


@pytest.mark.parametrize("raw", [
    None, "一句话", ["said"], 3,
    {"said": 1}, {"said": "好。", "title": None}, {"said": "好。", "unit": 5},
    {"said": "好。", "rows": "不是一列"}, {"said": "好。", "rows": ["不是字典"]},
    {"said": "好。", "rows": [{"name": "名", "value": 1}]}, {"said": "好。", "rows": [{"name": "名"}]},
    {"said": "好。", "lines": "不是一列"}, {"said": "好。", "lines": [1]},
    {"said": "好。", "more": -1}, {"said": "好。", "more": True}, {"said": "好。", "more": "3"},
    {}, {"said": "  ", "rows": [], "lines": []},
], ids=lambda raw: json.dumps(raw, ensure_ascii=False)[:24])
def test_read_takes_only_the_right_shape(raw):
    assert tool_brief.read(raw) is None


def test_read_gives_back_what_was_archived():
    got = tool_brief.read({"title": "改表格", "said": "改 2 格。", "rows": [{"name": "文件", "value": "《a.xls》", "full": "全文"}],
                           "lines": ["B2 改成 2"], "unit": "格", "more": 3, "别的键": "不认"})
    assert got == {"title": "改表格", "said": "改 2 格。", "rows": [{"name": "文件", "value": "《a.xls》", "full": "全文"}],
                   "lines": ["B2 改成 2"], "unit": "格", "more": 3}
    bare = tool_brief.read({"said": "好。"})
    assert bare == {"title": "", "said": "好。", "rows": [], "lines": [], "unit": tool_brief.DEFAULT_UNIT, "more": 0}
    # 只有逐项行、没有那一句（通用渲染存下来的）也算数
    assert tool_brief.read({"said": "", "rows": [{"name": "客户名称", "value": "冠鲁"}]})["rows"]


def test_old_records_without_a_brief_read_back_fine():
    """老记录没有这一格、形状不对的当没有：照旧摆工具名与结果，**不现场重算**。"""
    turn = {"tool_calls_json": json.dumps([
        {"name": "db_stats", "arguments": "{}", "result": "订单 0 单"},
        {"name": "todo_delete", "arguments": "{}", "result": "已删", "brief": {"said": "删掉待办「回电话」。", "unit": "条"}},
        {"name": "todo_add", "arguments": "{}", "result": "已记", "brief": "不是字典"},
    ], ensure_ascii=False)}
    trace = chat_text.tool_trace(turn)
    assert [t["name"] for t in trace] == ["db_stats", "todo_delete", "todo_add"]
    assert trace[0]["brief"] is None and trace[2]["brief"] is None
    assert trace[1]["brief"]["said"] == "删掉待办「回电话」。" and trace[1]["brief"]["unit"] == "条"
    assert chat_text.tool_trace({"tool_calls_json": "不是 JSON"}) is None
    assert chat_text.tool_trace({}) == []


# ---------------------------------------------------------------- 过渡件：老的确认卡几行（只剩 normalize_add 在用）

def test_old_card_lines_are_read_into_a_brief():
    brief = tool_brief.from_card_lines(["", "动的是：新加归一词条「超白」统一写成「超白玻」（玻璃颜色），直接生效"])
    assert brief.said == "新加归一词条「超白」统一写成「超白玻」（玻璃颜色），直接生效。" and brief.lines == () and brief.rows == ()
    # 再出现的「动的是：」与「改的是：」是逐件的一行；本来就有句号的不再补
    two = tool_brief.from_card_lines(["动的是：删掉 2 条待办。", "动的是：「回电话」", "改的是：B2「1」改成「2」", "改的是："])
    assert two.said == "删掉 2 条待办。" and two.lines == ("「回电话」", "B2「1」改成「2」")


def test_old_card_lines_without_the_usual_prefix_still_say_something():
    """不带「动的是：」开头的行不丢：第一条顶上来当那一句。一行都没有回 None（退成照参数逐项摆）。"""
    brief = tool_brief.from_card_lines(["第 2 处没认出来：价表里没有 21mm 这一格", "第 3 处：厂家没写"])
    assert brief.said == "第 2 处没认出来：价表里没有 21mm 这一格。" and brief.lines == ("第 3 处：厂家没写",)
    assert tool_brief.from_card_lines([]) is None and tool_brief.from_card_lines(["", "  "]) is None
    assert tool_brief.from_card_lines(None) is None and tool_brief.from_card_lines(["改的是："]) is None


def test_the_one_tool_still_on_preview_gets_its_sentence_through_the_adapter(tmp_path):
    """`normalize_add` 还没迁：对话服务把它老的 `preview` 那一行读成同一个形状的那一句（`_preview_lines`）。"""
    import bll.ai.chat_service as cs
    from bll.ai.llm_client import ToolCall

    path = str(tmp_path / "wait.db")
    db.connect(path).close()
    svc = cs.ChatService(db_path=path)
    for tool in sorted(WAITING_PREVIEW):
        args = {"dict_type": "玻璃颜色", "variant": "超白", "standard": "超白玻"}
        call = ToolCall("c1", tool, json.dumps(args, ensure_ascii=False))
        got = svc._brief(call, TOOLS[tool], cs.TurnState(session_id=1, messages=[]))      # noqa: SLF001
        assert got["said"].startswith("新加归一词条「超白」统一写成「超白玻」") and got["said"].endswith("。"), got
        assert "动的是" not in got["said"] and not re.search("[a-z_]{4,}", got["said"]), got


# ================================================================ 每个写工具自己的那一句（订单、文件、规矩、公司知识、记忆这一批）
#
# 设计第九节第 2 条：每个工具一份像样的参数，在**空的沙箱库**上直接调 `spec.brief(conn, args, None)`——
# 对象都查不到，那一句照样说得出；`{}` 与交错了类型的参数下不抛。第 5 条：有种子数据的几条钉句子与实际动作一致。

#: 这一批工具各一份像样的参数
TYPICAL_ARGS = {
    "create_order": {"customer": "冠鲁玻璃", "project_name": "一期幕墙", "order_no": "JX260801004"},
    "update_order_field": {"order_no": "JX260801004", "field": "delivery_date", "value": "2026-12-20"},
    "assign_to_order": {"order_no": "JX260801004", "kind": "file", "ids": [37, 38]},
    "add_chat_note": {"customer": "冠鲁玻璃", "content": "电话里说周五前要货", "order_no": "JX260801004"},
    "update_customer_info": {"customer": "青岛沐鑫", "fields": {"phone": "0533-2", "联系人": "李工"}},
    "excel_set_cells": {"file_id": 37, "sheet": "尺寸表",
                        "cells": [{"cell": "B2", "value": "1350"}, {"cell": "C3", "value": ""}]},
    "run_check": {"order_id": 5},
    "export_task_sheets_csv": {"keyword": "冠鲁"},
    "export_material_list": {"with_price": False},
    "order_rename": {"order_no": "JX260801004", "new_no": "JX261014001"},
    "order_delete": {"order_nos": ["JX260801004"], "order_ids": [7]},
    "file_delete": {"file_ids": [37, 38]},
    "file_parse": {"file_id": 37, "order_no": "JX260801004"},
    "file_set_kind": {"file_id": 37, "doc_kind": "合同"},
    "chat_session_delete": {"session_ids": [5, 6]},
    "convert_file": {"file_ids": [41], "target": "excel", "layout": "contract"},
    "skill_propose": {"title": "合同号照抄", "body": "合同号逐字照抄，不许改写。", "feature": "format",
                      "layout": "contract"},
    "skill_update": {"id": "rule:12", "body": "合同号逐字照抄。", "severity": "must"},
    "skill_confirm": {"ids": ["ver:7", "rule:12"]},
    "skill_reject": {"ids": ["ver:7"]},
    "skill_close": {"ids": ["rule:12", "local:rules.md/grind"]},
    "skill_reopen": {"ids": ["rule:12"]},
    "skill_delete": {"ids": ["rule:12", "ver:7", "shipped:fmt-delivery-mode"]},
    "inbox_rule_save": {"kind": "rule", "item": "封胶", "action": "不算缺",
                        "conds": [{"item": "加工", "options": ["中空"]}]},
    "kb_page_propose": {"title": "客户带料处理", "body": "客户带料的单子只收加工费。", "match_terms": "带料、来料"},
    "kb_page_update": {"id": 12, "body": "钢化炉最长 6 米。", "match_terms": "钢化炉"},
    "kb_page_hide": {"ids": [3, 5]},
    "kb_page_confirm": {"ids": [3, 5]},
    "kb_page_delete": {"ids": [12]},
    "kb_folder_create": {"section": "pages", "folder": "工艺/钢化"},
    "kb_folder_edit": {"section": "pages", "folder": "工艺/钢化", "action": "rename", "new_name": "钢化线"},
    "kb_page_classify": {"ids": ["3", "5"], "folder": "工艺/钢化", "add_tags": ["钢化"]},
    "kb_file_import": {"file_ids": [51], "section": "pages"},
    "memory_save": {"text": "回答先说结论", "scope": "chat"},
    "memory_forget": {"ids": [3, 4]},
}

_INTERNAL_REF = re.compile(r"rule:\d|ver:\d|shipped:|local:")
_TOOL_WORD = re.compile(r"(?<![A-Za-z_])(?:" + "|".join(sorted(map(re.escape, TOOLS), key=len, reverse=True))
                        + r")(?![A-Za-z_0-9])")


def _param_names(tool: str) -> list:
    out = []
    for key, prop in ((TOOLS[tool].parameters or {}).get("properties") or {}).items():
        out.append(key)
        out.extend(_nested_props(prop))
    return out


def _shown_texts(brief: Brief) -> list:
    """上屏的那几样：那一句、这一次动作的名字、每一行的名字、逐件那几行（行里的值可以照抄用户给的字，不在这里查）。"""
    return [brief.said, brief.title, *(row.name for row in brief.rows), *brief.lines]


def _wrong(prop: dict, flip: bool):
    """照参数声明的类型给一个**交错了**的值（两套）。"""
    kind = prop.get("type")
    if kind == "string":
        return 7 if flip else ["甲", "乙"]
    if kind in ("integer", "number"):
        return "不是数" if flip else [1]
    if kind == "array":
        return "不是一列" if flip else 3.5
    if kind == "boolean":
        return "也许" if flip else 3
    if kind == "object":
        return "不是对象" if flip else [1]
    return None if flip else {"名字": "值"}


def test_every_tool_of_this_batch_has_typical_args_and_a_brief():
    assert len(TYPICAL_ARGS) == 35
    for tool in TYPICAL_ARGS:
        spec = TOOLS[tool]
        assert not spec.readonly and spec.brief is not None and spec.preview is None, tool


@pytest.mark.parametrize("tool", sorted(TYPICAL_ARGS))
def test_the_sentence_reads_as_plain_chinese_on_an_empty_library(tool, tmp_path):
    """像样的参数、空库：那一句非空、句号结尾、不超过 200 字；上屏的字里没有参数名、工具英文名、内部编号写法、
    箭头，也没有「下一步」「提醒」的记号。"""
    conn = _db(tmp_path)
    try:
        brief = TOOLS[tool].brief(conn, dict(TYPICAL_ARGS[tool]), None)
    finally:
        conn.close()
    assert isinstance(brief, Brief), tool
    assert brief.said.strip() and brief.said.endswith("。") and len(brief.said) <= 200, (tool, brief.said)
    assert not brief.title or _is_name(brief.title), (tool, brief.title)
    assert all(_is_name(row.name) and _CJK.search(row.name) for row in brief.rows), (tool, brief.rows)
    for text in _shown_texts(brief):
        for key in _param_names(tool):
            assert not re.search(r"(?<![A-Za-z_])" + re.escape(key) + r"(?![A-Za-z_0-9])", text), (tool, key, text)
        assert not _TOOL_WORD.search(text), (tool, text)
        assert not _INTERNAL_REF.search(text), (tool, text)
        assert not _PICTO.search(text), (tool, text)
        assert not _tail_marker(text) and not _reminder_marker(text), (tool, text)
    # 交给界面与存档的那个字典读得回来
    got = tool_brief.payload(brief, tool, TYPICAL_ARGS[tool], None)
    assert got["said"] == brief.said and tool_brief.read(got) is not None
    json.dumps(got, ensure_ascii=False)


@pytest.mark.parametrize("tool", sorted(TYPICAL_ARGS))
def test_empty_and_wrongly_typed_arguments_never_raise(tool, tmp_path):
    """`{}`、照声明交错了类型的两套参数、值全是 None：都不抛，交回的仍是一句字（说不清的写「没给」「没查到」）。"""
    props = (TOOLS[tool].parameters or {}).get("properties") or {}
    variants = [{}, {key: _wrong(prop, True) for key, prop in props.items()},
                {key: _wrong(prop, False) for key, prop in props.items()}, {key: None for key in props}]
    conn = _db(tmp_path)
    try:
        for args in variants:
            brief = TOOLS[tool].brief(conn, args, None)
            assert isinstance(brief, Brief) and isinstance(brief.said, str) and brief.said.endswith("。"), (tool, args)
            tool_brief.payload(brief, tool, args, conn)
    finally:
        conn.close()


# ---------------------------------------------------------------- 有种子数据的几条：句子与实际动作一致

def _order(conn, no="JX260801004", customer="冠鲁玻璃", project="一期幕墙", **more) -> int:
    from bll.store.order_ops import create_order

    oid, _no = create_order(conn, customer=customer, project_name=project, order_no=no, **more)
    return oid


def _rows(brief: Brief) -> dict:
    return {row.name: row.value for row in brief.rows if row.value}


def test_excel_cells_are_listed_in_full_with_old_and_new(tmp_path, monkeypatch):
    """改表：逐格「原值改成新值」全量摆出来（原先只摆前 300 格、剩下的叫人去参数里找）。"""
    from openpyxl import Workbook

    from bll.store import blobs

    book = tmp_path / "料单.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "尺寸表"
    for i in range(1, 331):
        ws.append([f"BL-{i}", 1000 + i])
    wb.save(book)
    conn = _db(tmp_path)
    try:
        fid = _file(conn, "料单.xlsx")
        monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: (str(book), ""))
        cells = [{"cell": f"B{r}", "value": 9000 + r} for r in range(1, 331)] + [{"cell": "c1", "value": ""}]
        brief = TOOLS["excel_set_cells"].brief(conn, {"file_id": fid, "cells": cells}, None)
    finally:
        conn.close()
    assert brief.said == f"改《料单.xlsx》（料单，编号 {fid}）工作表「尺寸表」的 331 格。"
    assert brief.unit == "格" and len(brief.lines) == 331
    assert brief.lines[0] == "B1：「1001」改成「9001」" and brief.lines[329] == "B330：「1330」改成「9330」"
    assert brief.lines[330] == "C1：（空）改成（空）"
    assert not any("参数" in text for text in _shown_texts(brief)), "不再把人指到参数原值里去找"
    assert _rows(brief) == {"哪份表": f"《料单.xlsx》（料单，编号 {fid}）", "工作表": "尺寸表", "几格": "331 格"}
    # 存档只留前几条、记下还剩几条
    kept = tool_brief.archived(tool_brief.payload(brief, "excel_set_cells", {}))
    assert len(kept["lines"]) == chat_text.LINES_SHOWN and kept["more"] == 331 - chat_text.LINES_SHOWN


def test_customer_info_is_a_new_record_or_an_edit(tmp_path):
    """本机客户资料：这家还没有 = 新建（标题跟着换）；已有 = 改，摆出原来的值。"""
    from bll.store.customers import create_customer

    conn = _db(tmp_path)
    try:
        spec = TOOLS["update_customer_info"]
        new = spec.brief(conn, {"customer": "青岛沐鑫"}, None)
        assert (new.title, new.said) == ("新建客户资料", "新建客户资料「青岛沐鑫」。")
        filled = spec.brief(conn, {"customer": "青岛沐鑫", "fields": {"电话": "0532-8", "联系人": "李工"}}, None)
        assert filled.said == "新建客户资料「青岛沐鑫」，填 2 格：联系电话、联系人。" and filled.title == "新建客户资料"
        assert _rows(filled) == {"联系电话": "0532-8", "联系人": "李工"}
        create_customer(conn, "冠鲁玻璃", {"phone": "0533-1", "address": "淄博"})
        one = spec.brief(conn, {"customer": "冠鲁玻璃", "fields": {"phone": "0533-2"}}, None)
        assert (one.title, one.said) == ("改客户资料", "把客户资料里「冠鲁玻璃」的联系电话从 0533-1 改成 0533-2。")
        blank = spec.brief(conn, {"customer": "冠鲁玻璃", "fields": {"tax_no": "9137"}}, None)
        assert blank.said == "把客户资料里「冠鲁玻璃」的税号改成 9137。", "原来空着的只写新值"
        many = spec.brief(conn, {"customer": "冠鲁玻璃",
                                 "fields": {"phone": "0533-2", "address": "", "tax_no": "9137"}}, None)
        assert many.said == "改客户资料里「冠鲁玻璃」的 3 格：联系电话、地址、税号。"
        assert _rows(many) == {"联系电话": "0533-1 改成 0533-2", "地址": "淄博 改成 （空）", "税号": "9137"}
        # 要不要弹卡与这一次动作的名字是同一个判据：已有的才弹
        from bll.ai import tools

        assert tools.asks_card(spec, lambda: conn, {"customer": "冠鲁玻璃", "fields": {"phone": "1"}}) is True
        assert tools.asks_card(spec, lambda: conn, {"customer": "青岛沐鑫"}) is False
    finally:
        conn.close()


def test_a_rule_change_shows_what_it_is_now_where_it_applies_and_what_the_program_writes(tmp_path):
    """给已有那一条交改法：它现在的正文、用在哪（范围变了写「改成」）、程序会写成的那一句都在。"""
    from bll.knowledge.model import Page
    from bll.rules import store as rules_store

    grind = {"name": "磨边", "detect": ["磨"], "value": "精磨四边", "mode": "fill", "when": "always"}
    conn = _db(tmp_path)
    try:
        _ok, _said, ref = rules_store.propose(conn, Page(slug="", title="磨边写法", body="磨边一律写精磨四边。",
                                                         kind="rule", feature="format"))
        rid = rules_store.get_version(conn, int(ref[4:])).rule_id
        args = {"rule_id": f"rule:{rid}", "title": "原件没写磨边", "layout": "contract",
                "enforce": "program", "type": "when_missing", "params": grind, "confirm_now": True}
        brief = TOOLS["skill_propose"].brief(conn, args, None)
    finally:
        conn.close()
    assert brief.title == "给规矩交改法"
    assert brief.said == f"给规矩「磨边写法」（编号 {rid}）交一份改法，交完当场生效。"
    rows = _rows(brief)
    assert rows["现在的正文"] == "磨边一律写精磨四边。"
    assert rows["用在哪"].startswith("转格式，改成 转格式 · ")
    assert rows["程序会写成"].startswith("【") and "精磨四边" in rows["程序会写成"]
    assert not any(_INTERNAL_REF.search(text) for text in _shown_texts(brief))


def test_order_tools_name_the_order_and_show_the_old_value(tmp_path):
    conn = _db(tmp_path)
    try:
        oid = _order(conn, delivery_date="2026-12-10")
        bare = _order(conn, no="", customer="米兰之窗", project="二期")
        T = TOOLS
        change = T["update_order_field"].brief(conn, {"order_no": "JX260801004", "field": "delivery_date",
                                                      "value": "2026-12-20"}, None)
        assert change.said == "把订单号「JX260801004」的交货日期从 2026-12-10 改成 2026-12-20。"
        assert _rows(change) == {"哪一单": "订单号「JX260801004」", "改哪一格": "交货日期",
                                 "现在的值": "2026-12-10", "改成": "2026-12-20"}
        status = T["update_order_field"].brief(conn, {"order_id": bare, "field": "status", "value": "complete"}, None)
        assert status.said == "把「米兰之窗 · 二期」这一单（订单号未提供）的状态从 信息收集中 改成 信息收集完全。"
        named = T["update_order_field"].brief(conn, {"order_id": oid, "field": "project_name", "value": "二期"}, None)
        assert named.said == "把订单号「JX260801004」的项目名称从 「一期幕墙」 改成 「二期」。"
        # 模型交来别的列名：不许把那一列的值摆上屏
        odd = T["update_order_field"].brief(conn, {"order_id": oid, "field": "id", "value": "9"}, None)
        assert str(oid) not in odd.said.replace("JX260801004", "") and "现在的值" not in _rows(odd)
        gone = T["update_order_field"].brief(conn, {"order_no": "JX999999999", "field": "customer", "value": "甲"}, None)
        assert gone.said == "把订单号「JX999999999」（没查到这一单）的客户名称改成 「甲」。"

        made = T["create_order"].brief(conn, {"customer": "青岛沐鑫", "order_no": " jx261014001 "}, None)
        assert made.said == "新建一单：客户「青岛沐鑫」，订单号 JX261014001。"
        assert T["create_order"].brief(conn, {"customer": "青岛沐鑫", "project_name": "样板间"}, None).said == \
            "新建一单：客户「青岛沐鑫」，项目「样板间」，订单号未提供。"

        a, b = _file(conn, "A.xls"), _file(conn, "B.pdf", "contract")
        bind = T["assign_to_order"].brief(conn, {"order_no": "JX260801004", "kind": "file", "ids": [a, b, 999]}, None)
        assert (bind.title, bind.said) == ("归到某一单", (
            f"把 3 份文件归到订单号「JX260801004」名下：《A.xls》（料单，编号 {a}）、《B.pdf》（合同，编号 {b}）、"
            "文件（编号 999，没查到）。"))
        loose = T["assign_to_order"].brief(conn, {"kind": "chat_message", "ids": [4, 5, 6, 7], "unbind": True}, None)
        assert (loose.title, loose.said) == ("取消归属", "取消 4 条沟通记录的订单归属：编号 4、编号 5、编号 6等 4 条。")
        assert loose.lines == ("编号 4", "编号 5", "编号 6", "编号 7") and loose.unit == "条"
        sheets = T["assign_to_order"].brief(conn, {"order_id": bare, "kind": "task_sheet", "ids": [8]}, None)
        assert sheets.said == "把 1 张任务单归到「米兰之窗 · 二期」这一单（订单号未提供）名下：编号 8。"

        note = T["add_chat_note"].brief(conn, {"customer": "冠鲁玻璃", "content": "周五前要货", "order_id": oid,
                                               "sent_at": "2026/12/6 9:30"}, None)
        assert note.said == "给客户「冠鲁玻璃」记一条沟通记录，归到订单号「JX260801004」。"
        assert _rows(note) == {"内容": "周五前要货", "发送人": "运营", "时间": "2026-12-06 09:30:00",
                               "哪一单": "订单号「JX260801004」"}

        assert T["run_check"].brief(conn, {"order_id": oid}, None).said == "把订单号「JX260801004」重新核对一遍。"
        assert T["run_check"].brief(conn, {}, None).said == "把最新的那一单重新核对一遍。"
        assert T["export_task_sheets_csv"].brief(conn, {"keyword": "冠鲁"}, None).said == "把含「冠鲁」的任务单导出成 Excel。"
        assert T["export_task_sheets_csv"].brief(conn, {}, None).said == "把全部任务单导出成 Excel。"
        assert T["export_material_list"].brief(conn, {"with_price": True}, None).said == "导出料单 Excel，含单价。"
        assert T["export_material_list"].brief(conn, {}, None).said == "导出料单 Excel，不含单价。"
    finally:
        conn.close()


def test_file_tools_name_the_files(tmp_path):
    from types import SimpleNamespace

    conn = _db(tmp_path)
    try:
        oid = _order(conn)
        a = _file(conn, "窗型图.pdf", "drawing")
        conn.execute("UPDATE files SET order_id = ? WHERE id = ?", (oid, a))
        b = _file(conn, "B.xls")
        conn.commit()
        T = TOOLS
        one = T["convert_file"].brief(conn, {"file_ids": [a], "target": "excel", "layout": "contract"}, None)
        assert one.said.startswith(f"把《窗型图.pdf》（图纸，编号 {a}）转成 Excel，版式「") and "contract" not in one.said
        ctx = SimpleNamespace(context_files=[{"file_id": a}, {"file_id": b}])
        both = T["convert_file"].brief(conn, {"target": "pdf", "merge": True, "notes": "交期改 10 月 8 日"}, ctx)
        assert both.said == (f"把 2 份文件转成 PDF，并成一份：《窗型图.pdf》（图纸，编号 {a}）、"
                             f"《B.xls》（料单，编号 {b}）。"), "没给编号：用对话里最近放进来的那一批"
        assert _rows(both)["补充说明"] == "交期改 10 月 8 日" and _rows(both)["并成一份"] == "是"
        same = T["convert_file"].brief(conn, {"file_ids": [a], "target": "excel", "layout": "same"}, None)
        assert same.said == f"把《窗型图.pdf》（图纸，编号 {a}）转成 Excel，版式「照原样排版」。"

        kind = T["file_set_kind"].brief(conn, {"file_id": b, "doc_kind": "contract"}, None)
        assert kind.said == f"把《B.xls》（编号 {b}）的单据类型从「料单」改成「合同」。"
        parse = T["file_parse"].brief(conn, {"file_id": b}, None)
        assert parse.said == f"把《B.xls》（料单，编号 {b}）解析入库，读成明细写进业务库，照这份文件原来挂的那一单。"
        gone = T["file_delete"].brief(conn, {"file_ids": [a, b, 999]}, None)
        assert gone.said == ("删除 2 份文件，连同由它们解析出的任务单、料单、合同："
                             f"《窗型图.pdf》（图纸，编号 {a}，挂在订单号「JX260801004」）、"
                             f"《B.xls》（料单，编号 {b}，还没挂单）。")
        assert gone.lines == ("没查到，不会动：编号 999",) and gone.unit == "份"
        imported = T["kb_file_import"].brief(conn, {"section": "industry"}, ctx)
        assert imported.said.startswith("把 2 份文件存进行业通识：《窗型图.pdf》")
        assert T["kb_file_import"].brief(conn, {"file_ids": [b]}, None).said == f"把《B.xls》（料单，编号 {b}）存进公司知识。"
    finally:
        conn.close()


def test_knowledge_and_memory_tools_name_what_they_touch(tmp_path, monkeypatch):
    from bll.knowledge import memory, store
    from bll.knowledge.model import Page

    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "czme")
    conn = _db(tmp_path)
    try:
        assert store.add_page(conn, Page(slug="furnace", title="钢化炉尺寸", body="最长 5 米。", kind="doc", owner="",
                                         status="pending"), updated_by="测试")[0]
        pid = conn.execute(f"SELECT id FROM {store.TABLE} WHERE slug = 'furnace'").fetchone()[0]
        other = int(conn.execute(
            f"INSERT INTO {store.TABLE}(slug, owner, feature, kind, title, body, status)"
            " VALUES('o', 'czother', 'chat', 'doc', '别人的页', '私事', 'confirmed')").lastrowid)
        conn.commit()
        T = TOOLS
        edit = T["kb_page_update"].brief(conn, {"id": pid, "body": "最长 6 米。", "match_terms": "钢化炉"}, None)
        assert edit.said == f"改公司知识「钢化炉尺寸」（编号 {pid}）的正文、命中词。"
        assert _rows(edit)["现在的正文"] == "最长 5 米。" and _rows(edit)["正文"] == "最长 6 米。"
        hidden = T["kb_page_update"].brief(conn, {"id": other, "body": "x"}, None)
        assert hidden.said == f"改公司知识（编号 {other}，没查到）的正文。" and "别人的页" not in str(hidden)
        both = T["kb_page_hide"].brief(conn, {"ids": [pid, other]}, None)
        assert both.said == f"关掉公司知识 2 页：「钢化炉尺寸」（编号 {pid}）、知识页（编号 {other}，没查到）。"
        assert T["kb_page_confirm"].brief(conn, {"ids": [pid]}, None).said == \
            f"确认公司知识 1 页：「钢化炉尺寸」（编号 {pid}）。"
        new = T["kb_page_propose"].brief(conn, {"title": "客户带料处理", "body": "只收加工费。"}, None)
        assert new.said == "提议一页公司知识「客户带料处理」（制度文档），存成待确认。"
        assert T["kb_folder_create"].brief(conn, {"folder": "工艺/钢化"}, None).said == \
            "在公司知识里新建文件夹「工艺 / 钢化」。"
        assert T["kb_folder_create"].brief(conn, {"folder": "规范", "section": "industry"}, None).said == \
            "在行业通识里新建文件夹「规范」。"

        save = T["memory_save"].brief(conn, {"text": "回答先说结论", "scope": "chat", "customer": "冠鲁"}, None)
        assert save.said == "记进用户记忆：「回答先说结论」，用在对话，只对客户「冠鲁」。"
        assert T["memory_save"].brief(conn, {"text": "称呼我张工"}, None).said == \
            "记进用户记忆：「称呼我张工」，对话和整理都用。"
        monkeypatch.setattr(memory, "who", lambda: "czme")
        mine = int(conn.execute(
            f"INSERT INTO {store.TABLE}(slug, owner, feature, kind, title, body, status)"
            " VALUES('m', 'czme', 'chat', ?, '称呼', '称呼我张工', 'confirmed')", (memory.MEMORY_KIND,)).lastrowid)
        theirs = int(conn.execute(
            f"INSERT INTO {store.TABLE}(slug, owner, feature, kind, title, body, status)"
            " VALUES('t', 'czother', 'chat', ?, '称呼', '叫他老王', 'confirmed')", (memory.MEMORY_KIND,)).lastrowid)
        conn.commit()
        forget = T["memory_forget"].brief(conn, {"ids": [mine, theirs]}, None)
        assert forget.said == f"删掉 2 条用户记忆：「称呼我张工」（编号 {mine}）、记忆（编号 {theirs}，没查到）。"
        assert "老王" not in str(forget)
    finally:
        conn.close()


def test_rules_are_named_without_their_internal_numbers(tmp_path, monkeypatch):
    from bll.knowledge.model import Page
    from bll.rules import store as rules_store

    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "czme")
    conn = _db(tmp_path)
    try:
        _ok, _said, ref = rules_store.propose(conn, Page(slug="", title="合同号照抄", body="照抄。", kind="rule",
                                                         feature="format"))
        ver = int(ref[4:])
        rid = rules_store.get_version(conn, ver).rule_id
        told = TOOLS["skill_delete"].brief(conn, {"ids": [f"rule:{rid}", ref, "rule:9999", "shipped:fmt-x"]}, None)
        assert told.said == (f"删除 4 条规矩：「合同号照抄」（编号 {rid}）、「合同号照抄」（等审的改法，编号 {ver}）、"
                             "规矩（编号 9999，没查到）等 4 条。")
        assert told.lines[3] == "规矩（随程序发的，没查到）" and told.unit == "条"
        assert TOOLS["skill_close"].brief(conn, {"ids": [rid]}, None).said == \
            f"关掉 1 条规矩：「合同号照抄」（编号 {rid}）。", "老的整数编号照样认"
        assert TOOLS["skill_reopen"].brief(conn, {}, None).said == "重新打开规矩（没给是哪几条）。"
        edit = TOOLS["skill_update"].brief(conn, {"id": ref, "title": "合同号", "feature": "format",
                                                  "layout": "contract,order"}, None)
        assert edit.said == f"改规矩「合同号照抄」（等审的改法，编号 {ver}）的标题、用在哪。"
        assert _rows(edit)["用在哪"].startswith("转格式，改成 转格式 · ")
    finally:
        conn.close()


def test_helpers_read_ids_and_orders_tolerantly(tmp_path):
    assert tool_brief.as_list(3) == [3] and tool_brief.as_list("a") == ["a"] and tool_brief.as_list(("a", 1)) == ["a", 1]
    assert tool_brief.as_list(3.5) == [] and tool_brief.as_list(None) == [] and tool_brief.as_list(True) == []
    assert tool_brief.as_list({"a": 1}) == []
    assert tool_brief.int_list([3, "4", "x", 3, None, True, [5]]) == [3, 4] and tool_brief.int_list("12") == [12]
    conn = _db(tmp_path)
    try:
        oid = _order(conn)
        assert tool_brief.order_arg(conn, {}) == (None, "")
        assert tool_brief.order_arg(conn, {"order_no": "未提供"}) == (None, "")
        found, said = tool_brief.order_arg(conn, {"order_no": "JX260801004"})
        assert found["id"] == oid and said == "订单号「JX260801004」"
        assert tool_brief.order_arg(conn, {"order_id": 999}) == (None, "订单（编号 999，没查到）")
        assert tool_brief.order_arg(conn, {"order_no": "JX1"}) == (None, "订单号「JX1」（没查到这一单）")
        assert tool_brief.order_arg(None, {"order_id": oid}) == (None, f"订单（编号 {oid}，没查到）"), "没有连接不点名"
    finally:
        conn.close()

