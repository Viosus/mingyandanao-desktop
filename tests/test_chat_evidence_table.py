"""明言AI 回答的「依据」表（2026-10-21，`bll/ai/evidence_table.py`）。

用户调研黑湖科技的数据 Agent（「生成**可检查的**生产报表与筛选视图」）之后拍板「可以全做」：明言AI 这一轮回答用到了
查库得来的成列记录时，在回答下面附一张文件卡「依据_<北京时间>.xlsx」，行就是工具原样交给模型的那些记录。

锁的几条：
- 判据（纯函数）：只收只读、碰库的工具，只收「一串记录」（一串 dict，或 dict 里某一格是一串 dict）；
- 连调两个只读工具（一个回一串、一个回一句话）只出一张表，行与工具交回的一一对上；
- 价格照原样受门控：没有看价权限时表里一格单价都没有（工具本来就不交）；有权限时工具交了什么就摆什么；
- 没调工具不附、开关关了不附、维护模式不附、联网查不进表、一行且回答里没数字不附；
- 文件名与落点（`<data_root>/cache/chat_evidence/`），不登记进 files 表；
- 模型那一侧一个字不变；卡片排在回答下面、上面只有文件名。
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from openpyxl import load_workbook  # noqa: E402

import bll.ai.chat_service as cs  # noqa: E402
from bll.ai import evidence_table as ev  # noqa: E402
from bll.ai.llm_client import ChatResult, ToolCall  # noqa: E402
from bll.store import db  # noqa: E402
from tests.every_row import every_row

_NAME_RE = re.compile(r"依据_\d{8}_\d{6}(_\d+)?\.xlsx\Z")


class Events:
    def __init__(self):
        self.items: list[tuple[str, object]] = []

    def __call__(self, kind, payload):
        self.items.append((kind, payload))

    def kinds(self):
        return [k for k, _ in self.items]

    def of(self, kind):
        return [p for k, p in self.items if k == kind]


def scripted_chat(responses, seen: list | None = None):
    """按顺序吐 ChatResult 的假模型；`seen` 记下每一次交给模型的 messages（深拷贝）。"""
    queue = list(responses)

    def fake(messages, **kwargs):
        if seen is not None:
            seen.append(json.loads(json.dumps(messages, ensure_ascii=False, default=str)))
        cb = kwargs.get("stream_cb")
        result = queue.pop(0)
        if cb and result.content:
            cb(result.content)
        return result

    return fake


def _seed(conn, sheets) -> None:
    for task_no, customer, qty, area in sheets:
        conn.execute("INSERT INTO task_sheets (task_no, customer, project_name, total_qty, total_area_m2)"
                     " VALUES (?, ?, ?, ?, ?)", (task_no, customer, "测试项目", qty, area))
    conn.commit()


def _service(tmp_path, sheets=(("JX261001001.1", "山东冠鲁", 12, 18.25),
                               ("JX261002003.1", "山东冠鲁", 8, 12.25)), **kw):
    db_path = str(tmp_path / "evidence.db")
    conn = db.connect(db_path)
    _seed(conn, sheets)
    conn.close()
    kw.setdefault("tool_names", _names())
    return cs.ChatService(db_path=db_path, **kw), db_path


def _names() -> dict:
    from ui.widgets.chat_bubbles import ToolStrip

    return ToolStrip._NAME_ZH                                     # noqa: SLF001


def _rows(ws) -> list[list]:
    return [[c.value for c in row] for row in ws.iter_rows()]


def _trace_result(svc, sid, name) -> str:
    trace = json.loads(svc.load_history(sid)[-1]["tool_calls_json"])
    return next(t["result"] for t in trace if t["name"] == name)


# ---------------------------------------------------------------- 判据（纯函数）

def test_records_of_takes_only_a_run_of_records():
    assert ev.records_of('[{"a": 1}, {"a": 2}]') == [("", [{"a": 1}, {"a": 2}], [])]
    got = ev.records_of(json.dumps({"count": 2, "task_sheets": [{"task_no": "JX1"}, {"task_no": "JX2"}],
                                    "说明": "读内容用 read_file", "passed": True}, ensure_ascii=False))
    assert got == [("task_sheets", [{"task_no": "JX1"}, {"task_no": "JX2"}], [("count", 2)])]
    two = ev.records_of('{"a": [{"x": 1}], "b": [{"y": 2}], "n": 3}')
    assert [(g, r) for g, r, _n in two] == [("a", [{"x": 1}]), ("b", [{"y": 2}])]
    # 不进表的：一句话、单个数、单独一条记录、空列表、一串不是记录的东西、坏 JSON
    for text in ("没有找到匹配的任务单", "12", '{"合同号": "X", "客户": "Y"}', '{"rows": []}', "[]",
                 "[1, 2, 3]", '[{"a": 1}, 2]', '[{}]', '{"rows": [[1, 2], [3, 4]]}', "{坏的", ""):
        assert ev.records_of(text) == [], text


def test_only_read_only_tools_that_touch_the_library_count():
    assert ev.counts_as_records("query_task_sheets")
    assert ev.counts_as_records("search_files")
    assert ev.counts_as_records("brain_customers")
    assert not ev.counts_as_records("web_search")       # 网上的文字，不是库里的记录
    assert not ev.counts_as_records("read_file")        # 文件里的内容
    assert not ev.counts_as_records("app_guide")
    assert not ev.counts_as_records("create_order")     # 写操作
    assert not ev.counts_as_records("open_page")        # 界面动作
    assert not ev.counts_as_records("no_such_tool")


def _msgs(name, content, args="{}"):
    return [{"role": "user", "content": "问"},
            {"role": "assistant", "content": "",
             "tool_calls": [{"id": "c1", "type": "function", "function": {"name": name, "arguments": args}}]},
            {"role": "tool", "tool_call_id": "c1", "content": content}]


def test_one_row_needs_a_number_in_the_answer():
    tables = ev.collect(_msgs("query_task_sheets", '{"count": 1, "task_sheets": [{"task_no": "JX1"}]}'))
    assert len(tables) == 1
    assert not ev.should_attach(tables, "查到了，就是冠鲁那一张。")
    assert ev.should_attach(tables, "查到了 1 张。")
    two = ev.collect(_msgs("query_task_sheets", '[{"task_no": "JX1"}, {"task_no": "JX2"}]'))
    assert ev.should_attach(two, "查到了，就是那两张。")
    assert not ev.should_attach([], "库里有 3 张")


def test_maintenance_and_web_search_never_attach(tmp_path):
    rows = '[{"task_no": "JX1"}, {"task_no": "JX2"}]'
    assert ev.offer(_msgs("query_task_sheets", rows), user_text="q", final="2 张", mode="maintenance") is None
    assert ev.collect(_msgs("web_search", rows)) == []
    assert ev.offer(_msgs("web_search", rows), user_text="q", final="2 张") is None


def test_call_ids_reused_across_rounds_still_pair_up():
    msgs = _msgs("query_task_sheets", '[{"task_no": "JX1"}, {"task_no": "JX2"}]')
    msgs += [{"role": "assistant", "content": "",
              "tool_calls": [{"id": "c1", "type": "function",
                              "function": {"name": "web_search", "arguments": "{}"}}]},
             {"role": "tool", "tool_call_id": "c1", "content": '[{"x": 1}, {"x": 2}]'}]
    tables = ev.collect(msgs)
    assert [t.tool for t in tables] == ["query_task_sheets"]


# ---------------------------------------------------------------- 一轮对话

def test_two_read_only_tools_make_one_table_with_exactly_the_records_given(tmp_path, monkeypatch):
    from bll.config import data_path

    svc, db_path = _service(tmp_path, tool_names=_names())
    seen: list = []
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "query_task_sheets",
                                        json.dumps({"keyword": "冠鲁"}, ensure_ascii=False)),
                               ToolCall("c2", "db_status", "{}")]),
        ChatResult(content="冠鲁有 2 张任务单，合计 30.5 ㎡。"),
    ], seen))
    sid = svc.create_session()
    events = Events()

    assert svc.run_turn(sid, "冠鲁这个月几张任务单", events) is None

    kinds = events.kinds()
    assert kinds.count("file_ready") == 1
    assert kinds.index("done") < kinds.index("file_ready")        # 卡片摆在回答下面
    item = events.of("file_ready")[0]
    assert item["file_id"] is None and item["note"] == ""
    assert _NAME_RE.match(item["name"]), item["name"]
    path = Path(item["path"])
    assert path.name == item["name"] and path.is_file()
    assert path.parent == data_path("cache", "chat_evidence")

    wb = load_workbook(path)
    assert wb.sheetnames == ["说明", "查任务单"]                    # db_status 回的是一句话，不进表
    given = json.loads(_trace_result(svc, sid, "query_task_sheets"))["task_sheets"]
    table = _rows(wb["查任务单"])
    keys = list(given[0])
    assert table[0] == [ev.FIELD_ZH.get(k, k) for k in keys]
    assert "订单号" in table[0] and "总面积" in table[0]
    assert "任务单号" not in table[0], "2026-10-23 只用订单号：任务单上印的号不当一列摆出来"
    assert len(table) - 1 == len(given) == 2                       # 一行不多一行不少
    for rec, row in zip(given, table[1:]):
        assert [("" if rec[k] in ("", None) else rec[k]) for k in keys] == [("" if v is None else v) for v in row]

    info = _rows(wb["说明"])
    flat = "\n".join(str(v) for row in info for v in row if v is not None)
    assert "冠鲁这个月几张任务单" in flat                           # 问题原话
    assert "北京时间" in flat
    line = next(row for row in info if row[0] == "查任务单")
    assert line[1] == "查任务单"                                    # 工具的中文名
    assert line[2] == "关键词：冠鲁"                                # 调用参数
    assert line[4] == 2 and line[5] == 2                           # 交回几行、放了几行
    assert line[6] == "条数：2"
    # 不登记进 files 表、不上云
    conn = db.connect(db_path)
    try:
        assert conn.execute("SELECT COUNT(1) n FROM files").fetchone()["n"] == 0
    finally:
        conn.close()
    # 模型那一侧一个字不变：没有哪一次调用看到过「依据」，交给它的工具结果就是工具交回的
    assert len(seen) == 2
    assert "依据" not in json.dumps(seen, ensure_ascii=False)
    tool_msg = next(m for m in seen[1] if m.get("role") == "tool" and m.get("tool_call_id") == "c1")
    assert tool_msg["content"] == _trace_result(svc, sid, "query_task_sheets")


def test_no_tool_no_card(tmp_path, monkeypatch):
    svc, _db = _service(tmp_path)
    monkeypatch.setattr(cs, "chat", scripted_chat([ChatResult(content="今天是 10 月 21 日。")]))
    sid = svc.create_session()
    events = Events()
    svc.run_turn(sid, "今天几号", events)
    assert "file_ready" not in events.kinds()


def _two_sheet_turn(svc, monkeypatch, events):
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "query_task_sheets", '{"keyword": "冠鲁"}')]),
        ChatResult(content="冠鲁有 2 张。"),
    ]))
    sid = svc.create_session()
    svc.run_turn(sid, "冠鲁几张", events)
    return sid


@every_row("value", [False, "off", "关", 0])
def test_switched_off_no_card(tmp_path, monkeypatch, value):
    import bll.config as cfg

    monkeypatch.setattr(cfg, "load_ai_routing_config", lambda: {"evidence_table": value})
    svc, _db = _service(tmp_path)
    events = Events()
    _two_sheet_turn(svc, monkeypatch, events)
    assert "file_ready" not in events.kinds()


def test_the_switch_defaults_to_on_and_the_template_says_on(monkeypatch):
    import yaml

    import bll.config as cfg

    template = yaml.safe_load((ROOT / "config" / "ai_routing.example.yaml").read_text(encoding="utf-8"))
    assert template["evidence_table"] is True
    # 升级机器装机那天铺的 ai_routing.yaml 没有这一格：读不到也是开着的
    monkeypatch.setattr(cfg, "load_ai_routing_config", lambda: {})
    assert ev.enabled() is True
    monkeypatch.setattr(cfg, "load_ai_routing_config", lambda: {"evidence_table": None})
    assert ev.enabled() is True

    def broken():
        raise ValueError("坏了")

    monkeypatch.setattr(cfg, "load_ai_routing_config", broken)
    assert ev.enabled() is True


def test_maintenance_session_gets_no_card(tmp_path, monkeypatch):
    svc, db_path = _service(tmp_path)
    events = Events()
    sid = _two_sheet_turn(svc, monkeypatch, events)
    assert "file_ready" in events.kinds()
    conn = db.connect(db_path)
    conn.execute("UPDATE chat_sessions SET mode = 'maintenance' WHERE id = ?", (sid,))
    conn.commit()
    conn.close()
    again = Events()
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "query_task_sheets", '{"keyword": "冠鲁"}')]),
        ChatResult(content="冠鲁有 2 张。"),
    ]))
    svc.run_turn(sid, "冠鲁几张", again)
    assert "done" in again.kinds()
    assert "file_ready" not in again.kinds()


def test_without_price_permission_the_table_has_no_price(tmp_path, monkeypatch):
    import bll.auth.service as auth_service

    monkeypatch.setattr(auth_service, "can_see_price", lambda: False)
    svc, _db = _service(tmp_path)
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "price_books", '{"book_id": 1}'),
                               ToolCall("c2", "query_task_sheets", '{"keyword": "冠鲁"}')]),
        ChatResult(content="冠鲁有 2 张，价格看不了。"),
    ]))
    sid = svc.create_session()
    events = Events()
    svc.run_turn(sid, "冠鲁的单子和价格", events)

    wb = load_workbook(events.of("file_ready")[0]["path"])
    assert wb.sheetnames == ["说明", "查任务单"]
    every = "\n".join(str(v) for ws in wb for row in ws.iter_rows(values_only=True) for v in row if v is not None)
    assert "单价" not in every and "金额" not in every and "价目" not in every


def test_with_price_permission_the_table_shows_what_the_tool_gave(tmp_path, monkeypatch):
    import bll.auth.service as auth_service

    monkeypatch.setattr(auth_service, "can_see_price", lambda: True)
    svc, db_path = _service(tmp_path)
    conn = db.connect(db_path)
    conn.execute("INSERT INTO price_books (id, name) VALUES (1, '通用价')")
    conn.execute("INSERT INTO price_items (price_book_id, product_config, unit_price) VALUES (1, '6+12A+6', 185.5)")
    conn.execute("INSERT INTO price_items (price_book_id, product_config, unit_price) VALUES (1, '8+12A+8', 230)")
    conn.commit()
    conn.close()
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "price_books", '{"book_id": 1}')]),
        ChatResult(content="通用价里 6+12A+6 是 185.5 元。"),
    ]))
    sid = svc.create_session()
    events = Events()
    svc.run_turn(sid, "通用价多少", events)

    given = json.loads(_trace_result(svc, sid, "price_books"))["单价"]      # 2026-12-06 起照约定价页的叫法
    wb = load_workbook(events.of("file_ready")[0]["path"])
    sheet = next(n for n in wb.sheetnames if n != "说明")
    table = _rows(wb[sheet])
    assert table[0] == [ev.FIELD_ZH.get(k, k) for k in given[0]]   # 工具交了什么列就摆什么列
    assert sheet == "查看价目表"
    assert [row[table[0].index("单价元每㎡")] for row in table[1:]] == [g["单价元每㎡"] for g in given]


def test_more_rows_than_the_cap_are_cut_and_the_note_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(ev, "MAX_ROWS_PER_TABLE", 1)
    svc, _db = _service(tmp_path)
    events = Events()
    _two_sheet_turn(svc, monkeypatch, events)
    wb = load_workbook(events.of("file_ready")[0]["path"])
    assert len(_rows(wb["查任务单"])) == 2
    line = next(row for row in _rows(wb["说明"]) if row[4] is not None and row[0] not in ("表",))
    assert line[4] == 2 and line[5] == 1                           # 交回 2 行，放了 1 行


def test_cells_are_written_as_data(tmp_path):
    tables = [ev.Table(tool="search_files", arguments='{"doc_kind": "material_list"}', group="文件",
                       records=[{"doc_kind": "material_list", "备注": "=SUM(A1)", "x": "a\x07b",
                                 "空": None, "是不是": True, "套": {"k": [1, 2]}, "数": 3.5},
                                {"doc_kind": "weird_code", "备注": "第二行", "数": 7}], call=1)]
    path = ev.write_workbook(tables, tmp_path / "依据_x.xlsx", question="问", when="2026-10-21 10:00:00",
                             tool_names={"search_files": "在全库找文件"})
    wb = load_workbook(path)
    ws = wb["在全库找文件"]
    head = [c.value for c in ws[1]]
    assert head == ["单据类型", "备注", "x", "空", "是不是", "套", "数"]
    row = {h: c for h, c in zip(head, ws[2])}
    assert row["单据类型"].value == "料单"                         # 单据类型码翻中文
    assert row["备注"].value == "=SUM(A1)" and row["备注"].data_type == "s"   # 不当公式
    assert row["x"].value == "ab"                                 # Excel 不认的控制字符去掉
    assert row["空"].value == "未提供"
    assert row["是不是"].value == "是"
    assert json.loads(row["套"].value) == {"k": [1, 2]}
    assert row["数"].value == 3.5
    assert ws.cell(row=3, column=1).value == "未知类型"             # 认不出的码不摆原码
    assert ws.cell(row=3, column=7).value == 7
    info = _rows(wb["说明"])
    assert next(r for r in info if r[0] == "在全库找文件")[2] == "单据类型：material_list"


def test_two_groups_in_one_result_get_two_sheets(tmp_path):
    msgs = _msgs("recent_files", json.dumps({
        "说明": "读内容用 read_file",
        "最近那一批（用户说「这几份」「刚才的文件」指的就是它们）": [{"file_id": 1}, {"file_id": 2}],
        "文件": [{"file_id": 3}]}, ensure_ascii=False))
    tables = ev.collect(msgs)
    path = ev.write_workbook(tables, tmp_path / "依据_y.xlsx", question="q", when="t",
                             tool_names={"recent_files": "找最近放进来的文件"})
    names = load_workbook(path).sheetnames
    assert names == ["说明", "找最近放进来的文件·最近那一批", "找最近放进来的文件·文件"]
    # 写给模型看的指路话不进表
    every = "\n".join(str(v) for ws in load_workbook(path) for row in ws.iter_rows(values_only=True)
                      for v in row if v is not None)
    assert "read_file" not in every and "指的就是" not in every


def test_same_second_does_not_overwrite(tmp_path):
    first = ev.target_path("20261021_100000")
    first.parent.mkdir(parents=True, exist_ok=True)
    first.write_bytes(b"x")
    second = ev.target_path("20261021_100000")
    assert second != first and _NAME_RE.match(second.name)


# ---------------------------------------------------------------- 对话页（离屏）

def _wait_worker(app, page, timeout_s: float = 15.0) -> None:
    t0 = time.monotonic()
    while page._worker is not None:                               # noqa: SLF001
        app.processEvents()
        if time.monotonic() - t0 > timeout_s:
            raise TimeoutError("对话线程超时未结束")
        time.sleep(0.01)
    app.processEvents()


def test_the_chat_page_shows_one_card_under_the_answer(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication, QLabel

    app = QApplication.instance() or QApplication([])
    from activity.chat_activity import ChatActivity
    from ui.widgets.chat_bubbles import MessageBlock
    from ui.widgets.file_drop import FileResultCard

    svc, _db = _service(tmp_path, tool_names=_names())
    monkeypatch.setattr(cs, "chat", scripted_chat([
        ChatResult(tool_calls=[ToolCall("c1", "query_task_sheets", '{"keyword": "冠鲁"}')]),
        ChatResult(content="冠鲁有 2 张任务单，合计 30.5 ㎡。"),
    ]))
    page = ChatActivity()
    page._service = svc                                           # noqa: SLF001
    page._session_id = svc.create_session()                       # noqa: SLF001
    page._session_titled = True                                   # noqa: SLF001
    page._input.setPlainText("冠鲁这个月几张任务单")                # noqa: SLF001
    page._send()                                                  # noqa: SLF001
    _wait_worker(app, page)

    layout = page._messages                                       # noqa: SLF001
    widgets = [layout.itemAt(i).widget() for i in range(layout.count()) if layout.itemAt(i).widget()]
    cards = [w for w in widgets if isinstance(w, FileResultCard)]
    assert len(cards) == 1
    card = cards[0]
    assert widgets[-1] is card
    before = [w for w in widgets[:widgets.index(card)] if isinstance(w, MessageBlock)]
    assert before and before[-1].role == "assistant" and "30.5" in before[-1].text()
    texts = [lab.text() for lab in card.findChildren(QLabel) if lab.text()]
    assert len(texts) == 1 and _NAME_RE.search(texts[0].split("：")[-1]), texts   # 卡片上只有文件名
    assert Path(card._path).is_file()                             # noqa: SLF001


def test_the_chat_page_hands_the_tool_names_to_the_service():
    """「说明」页的工具名照工具条那一份写：对话页建服务时交进去（bll 不许 import ui）。"""
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    page._init_service()                                          # noqa: SLF001
    assert page._service is not None                              # noqa: SLF001
    assert page._service.tool_names["query_task_sheets"] == _names()["query_task_sheets"]   # noqa: SLF001
