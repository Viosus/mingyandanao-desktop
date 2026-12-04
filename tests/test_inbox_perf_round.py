"""AI 收件箱后台一轮的库往返（2026-10-04 卡顿与瘦身，erpf-24 交接的第 2～6 条）。

锁五件事，每件都连着「口径不许变」那一半一起锁：
- 读后记录一次 evaluate 一条 `IN` 查询（`ai_read.known_facts`），`model_evidence` 与 `pending_files` 共用，
  图纸行不去取；表不在时本机那份照用（2026-10-15 起「只存在这台机器上」那一句不说了）；
- 三种表单草稿一条查询（`COALESCE(order_id, -1)` 那样比单号），人工答案与 `answers.load` 一字不差；
- 后台那一单只 `evidence.load` 一次；读完文件**存下了东西**才再算一遍；`|retry` 记号逐字不变；
  模型用不上时不进 `read_order`（2026-10-15 起不再说「AI 这次没读：原因」）；
- 客户写法表一轮一份（`evidence.CustomerNames`），判据逐字同 `customer_overview.match_names` /
  `customers.get_customer`，`forget_customer_names` 之后重读，下一轮绝不沿用上一轮的；
- 矢量图纸 PDF 与超过 `ai.max_file_mb` 的文件记成「没读成」、不交给模型；`ai.max_file_mb` 等于代码缺省时
  不进指纹（升级上来的厂不整批重算）。

库是临时 SQLite（`tests/inbox_builders`），模型全是假的，一次网络都不连。
"""

from __future__ import annotations

import json

import pytest

from activity import inbox_board
from bll.ai import availability, llm_client
from bll.ai.llm_client import ChatResult
from bll.inbox import ai_read, answers, evidence, facts_store, policy, service
from bll.inbox.config import inbox_settings
from tests.inbox_builders import add_contract, add_file, add_material, add_order, add_task_sheet, new_db


@pytest.fixture(autouse=True)
def _drawings_off(monkeypatch):
    """这一份量的是一轮的库往返与读几份（2026-10-04），`_seven` 里那张「图纸.dwg」是没有原件的假行，当年按「图纸不读」
    写的数。2026-10-11 起图纸也交给 AI 读（`ai_read.read_drawings_on`），这里按关着跑、数不变；读图纸那条路的用例在
    `tests/test_inbox_read_drawings.py`，下面矢量图纸 PDF 那条两种状态都验。"""
    monkeypatch.setattr(ai_read, "read_drawings_on", lambda settings=None: False)


class _Count:
    """数这条 SQLite 连接上跑了几条语句（`set_trace_callback`）。"""

    def __init__(self, conn) -> None:
        self.sql: list[str] = []
        conn.set_trace_callback(self.sql.append)

    def reset(self) -> None:
        self.sql.clear()

    def n(self, needle: str = "") -> int:
        return sum(1 for s in self.sql if needle in s)


def _seven(tmp_path):
    """一单七份文件：合同 / 料单 / 任务单（已解析、读过）、一张 DWG、三份没读过的客户来件（txt）。"""
    conn = new_db(tmp_path)
    for i in range(40):
        conn.execute("INSERT INTO customers(name, short_name, aliases_json) VALUES(?,?,?)",
                     (f"客户公司{i:02d}有限公司", f"客户{i:02d}", json.dumps([f"客{i:02d}"], ensure_ascii=False)))
    conn.execute("INSERT INTO customers(name, short_name, aliases_json) VALUES(?,?,?)",
                 ("山东冠鲁玻璃有限公司", "冠鲁", json.dumps(["山东冠鲁玻璃"], ensure_ascii=False)))
    conn.commit()
    oid = add_order(conn)
    fc = add_file(conn, oid, "合同.xls", doc_kind="contract")
    fm = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    ft = add_file(conn, oid, "任务单.pdf", kind="pdf_text", doc_kind="task_sheet")
    add_file(conn, oid, "图纸.dwg", kind="dwg", doc_kind="drawing")
    loose = []
    for name in ("下单资料.txt", "聊天记录.txt", "补充.txt"):
        p = tmp_path / name
        p.write_text("业务员：张三\n送货地址：济南市历下区1号", encoding="utf-8")
        fid = add_file(conn, oid, name, kind="txt")
        conn.execute("UPDATE files SET src_path = ? WHERE id = ?", (str(p), fid))
        loose.append(fid)
    conn.commit()
    add_contract(conn, oid, fc, requirements="1、精磨四边 2、钢化打3C标")
    add_material(conn, oid, fm, [("6+12A+6钢化中空", 1000, 800), ("6+12A+6钢化中空", 1200, 800)],
                 notes=["中空：充氩气"])
    add_task_sheet(conn, oid, ft, salesman="张三", packaging="木箱")
    ver = int(inbox_settings().get("spec_version") or 1)
    for fid in (fc, fm, ft):
        sha = conn.execute("SELECT sha256 FROM files WHERE id = ?", (fid,)).fetchone()[0]
        facts_store.put(conn, sha, {"items": [], "ok": True, "rev": ai_read.READER_REV}, model="m", spec_version=ver)
    return conn, oid, loose


@pytest.fixture
def model(monkeypatch):
    calls: list = []

    def fake(messages, **kw):
        calls.append(messages[-1]["content"])
        return ChatResult(content=json.dumps({"items": [{"key": "salesman", "value": "张三",
                                                         "quote": "业务员：张三"}]}, ensure_ascii=False),
                          finish_reason="stop")

    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    return calls


def _round(conn, oid, *, include_old=False):
    """跑一轮（只这一单、强制重算），收下交出来的东西。"""
    got: list = []
    w = inbox_board.InboxWorker([oid], known={}, force=[oid], include_old=[oid] if include_old else [])
    w.evaluated.connect(lambda o, r: got.append(("ev", r)))
    w.ai_said.connect(lambda o, s: got.append(("said", s)))
    w._work(conn)                                                       # noqa: SLF001
    return got


# ---------------------------------------------------------------- 2 读后记录一次取齐

def test_one_evaluate_reads_the_facts_table_once(tmp_path):
    conn, oid, _loose = _seven(tmp_path)
    count = _Count(conn)
    res = service.evaluate(conn, oid)
    assert count.n("inbox_facts") == 1                       # 原先每份文件两趟（model_evidence + pending_files）
    # 「还有 N 份文件没交给 AI 读」2026-10-15 删了（讲 AI 怎么干的活）
    assert not any("AI" in n for n in res.notes), res.notes
    # 一单七份文件：原先 28 条。2026-10-14 起收件规则开关关着也读一次规则表（收件检查项不受开关管）：+2 条
    # （PRAGMA database_list 认库 + SELECT rules）
    assert count.n() <= 16, count.sql


def test_drawing_rows_are_not_looked_up_for_model_evidence(tmp_path):
    conn, oid, _loose = _seven(tmp_path)
    ver = int(inbox_settings().get("spec_version") or 1)
    sha = conn.execute("SELECT sha256 FROM files WHERE kind = 'dwg'").fetchone()[0]
    facts_store.put(conn, sha, {"items": [{"key": "salesman", "value": "李四", "quote": "李四"}], "ok": True},
                    model="m", spec_version=ver)
    data = evidence.load(conn, oid)
    count = _Count(conn)
    ai_read.known_facts(conn, data, inbox_settings(), fresh=True)
    assert sha not in count.sql[-1]                           # 图纸的指纹不在 IN 里
    found = ai_read.model_evidence(conn, data, inbox_settings())
    assert not [e for e in found if e.value == "李四"]


def test_missing_facts_table_falls_back_to_this_machine(tmp_path):
    conn, oid, loose = _seven(tmp_path)
    ver = int(inbox_settings().get("spec_version") or 1)
    sha = conn.execute("SELECT sha256 FROM files WHERE id = ?", (loose[0],)).fetchone()[0]
    conn.execute("DROP TABLE inbox_facts")
    conn.commit()
    assert facts_store.put(conn, sha, {"items": [{"key": "salesman", "value": "张三", "quote": "业务员：张三"}],
                                       "ok": True, "rev": ai_read.READER_REV}, model="m", spec_version=ver) == "本机"
    facts_store.reset_probe()
    res = service.evaluate(conn, oid)
    # 本机那份照用；「只存在这台机器上」「还有 N 份文件没交给 AI 读」两句 2026-10-15 删了（铁律 12 延伸）
    assert any(e.value == "张三" for r in res.items if r.spec.key == "salesman" for e in r.evidences)
    assert not any("只存在这台机器上" in n or "AI" in n for n in res.notes), res.notes
    todo, _old = ai_read.pending_files(conn, evidence.load(conn, oid), inbox_settings())
    assert len(todo) == 5                                     # 库里那三份没了，本机那份照用（六份减一）


# ---------------------------------------------------------------- 3 三种草稿一条查询

def test_three_drafts_come_back_in_one_query_with_the_old_meaning(tmp_path):
    from bll.forms import load_draft, save_draft

    conn, oid, _loose = _seven(tmp_path)
    other = add_order(conn, order_no="JX2")
    save_draft(conn, "order", {"packing": "木箱"}, order_id=oid)
    save_draft(conn, "contract", {"edge": "精磨"}, order_id=oid)
    save_draft(conn, answers.FORM_KEY, {"salesman": {"mode": "fill", "value": "王五"}, "junk": "不是一格"},
               order_id=oid)
    save_draft(conn, "order", {"packing": "别的单"}, order_id=other)
    save_draft(conn, "contract", {"edge": "没挂单"}, order_id=None)
    count = _Count(conn)
    data = evidence.load(conn, oid)
    assert count.n("form_drafts") == 1
    assert data.drafts == {"order": load_draft(conn, "order", order_id=oid)[0],
                           "contract": load_draft(conn, "contract", order_id=oid)[0]}
    assert data.answers == answers.load(conn, oid) == {"salesman": {"mode": "fill", "value": "王五"}}
    count.reset()
    res = service.evaluate(conn, oid, data=data)
    assert count.n("form_drafts") == 0                        # 人工答案跟着那一条查过了
    assert any(r.spec.key == "salesman" and "王五" in r.value for r in res.items)


def test_unreadable_drafts_read_as_none(tmp_path, monkeypatch):
    conn, oid, _loose = _seven(tmp_path)

    def broken(*a, **k):
        raise RuntimeError("读不出（测试）")
    monkeypatch.setattr(evidence, "_drafts", broken)
    data = evidence.load(conn, oid)
    assert data.drafts == {} and data.answers == {}           # 同 answers.load：看的时候读不出当没人填过


# ---------------------------------------------------------------- 4 后台那一单

def test_model_unavailable_round_does_not_enter_read_order(tmp_path, monkeypatch):
    conn, oid, _loose = _seven(tmp_path)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (False, "没配模型"))
    monkeypatch.setattr(ai_read, "read_order", lambda *a, **k: pytest.fail("模型用不上不该进 read_order"))
    count = _Count(conn)
    got = _round(conn, oid)
    assert [k for k, _v in got] == ["ev", "said"]
    assert got[1][1] == ""                                    # 2026-10-15 起不说「AI 这次没读：…」
    assert not got[0][1].fingerprint.endswith("|retry")
    # 原先 80 条；2026-10-15 工厂能不能做改由 AI 照知识库判，一轮多读一次公司知识（AI 规则 + 知识页两条）；
    # 2026-10-19 已制合同（完单）多两条：指纹那一截（`fingerprints`）与取证（`evidence.load`）各单独一条查 contract_final
    # ——它不在五路并集里（不是客户资料），只能另查
    assert count.n() <= 26, count.sql
    assert count.n("SELECT * FROM orders WHERE id") == 1               # 这一单的行只读一遍


def test_nothing_pending_says_nothing(tmp_path, model):
    conn, oid, loose = _seven(tmp_path)
    ver = int(inbox_settings().get("spec_version") or 1)
    for fid in loose:
        sha = conn.execute("SELECT sha256 FROM files WHERE id = ?", (fid,)).fetchone()[0]
        facts_store.put(conn, sha, {"items": [], "ok": True, "rev": ai_read.READER_REV}, model="m", spec_version=ver)
    got = _round(conn, oid)
    assert [k for k, _v in got] == ["ev", "said"] and got[1][1] == ""
    assert not model


def test_reading_files_re_evaluates_with_the_same_rows(tmp_path, model):
    conn, oid, _loose = _seven(tmp_path)
    count = _Count(conn)
    got = _round(conn, oid)
    evs = [v for k, v in got if k == "ev"]
    assert len(evs) == 2 and len(model) == 3                  # 存下了东西：再算一遍
    assert count.n("SELECT * FROM orders WHERE id") == 1               # 两次 evaluate + read_order 共用一份
    assert count.n("FROM customers") <= 3                     # 写法表一轮一份
    # 「还有 N 份文件没交给 AI 读」2026-10-15 删了；第二次照样重取读后记录（下面那句记号与上面的计数钉着）
    assert not any("AI" in n for n in evs[0].notes + evs[1].notes)
    assert evs[0].fingerprint == evs[1].fingerprint and not evs[1].fingerprint.endswith("|retry")


def test_transient_failure_marks_the_fingerprint_without_re_evaluating(tmp_path, monkeypatch):
    conn, oid, _loose = _seven(tmp_path)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    monkeypatch.setattr(ai_read, "read_one",
                        lambda *a, **k: ai_read.FileFacts(ok=False, note="连不上", retry=True))
    real = service.evaluate
    calls: list = []

    def counted(*a, **k):
        calls.append(1)
        return real(*a, **k)
    monkeypatch.setattr(service, "evaluate", counted)
    got = _round(conn, oid)
    evs = [v for k, v in got if k == "ev"]
    assert len(calls) == 1                                    # 什么都没存：不再算
    assert len(evs) == 2 and evs[1].fingerprint == evs[0].fingerprint + "|retry"   # 记号逐字不变
    assert evs[1].items is evs[0].items                       # 同一份结论，只换记号
    assert got[-1] == ("said", "")                            # 「《X》这次没读成：…」2026-10-15 起不说


def test_stored_failure_re_evaluates_without_a_word(tmp_path, monkeypatch):
    conn, oid, _loose = _seven(tmp_path)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    monkeypatch.setattr(ai_read, "read_one", lambda *a, **k: ai_read.FileFacts(ok=False, note="没按格式回答"))
    evs = [v for k, v in _round(conn, oid) if k == "ev"]
    assert len(evs) == 2                                      # 存下了「没读成」：再算一遍
    assert not any("没读成" in n for n in evs[1].notes)       # 2026-10-15 起「《X》AI 没读成：…」不说了


# ---------------------------------------------------------------- 5 客户写法表

def test_customer_names_match_the_store_functions_word_for_word(tmp_path):
    from bll.store import customer_overview, customers

    conn, _oid, _loose = _seven(tmp_path)
    conn.execute("INSERT INTO customers(name, short_name, aliases_json) VALUES(?,?,?)",
                 ("玻璃公司AB", "", json.dumps(["AB"], ensure_ascii=False)))
    conn.execute("INSERT INTO customers(name, short_name, aliases_json) VALUES(?,?,?)",
                 ("坏别名公司", "", "不是 JSON"))
    conn.commit()
    names = evidence.CustomerNames(conn)
    for name in ("山东冠鲁玻璃有限公司", "冠鲁", "山东冠鲁玻璃", " 冠鲁 ", "玻璃公司A", "玻璃公司AB", "AB",
                 "客03", "客户公司07有限公司", "坏别名公司", "没有这家", "", "   "):
        assert names.match(name) == customer_overview.match_names(conn, name), name
        assert names.customer(name) == customers.get_customer(conn, name), name


def test_customer_names_reread_after_forget_and_never_cross_rounds(tmp_path):
    conn, oid, _loose = _seven(tmp_path)
    names = evidence.CustomerNames(conn)
    assert names.match("鲁冠") == ["鲁冠"]
    conn.execute("UPDATE customers SET aliases_json = ? WHERE name = '山东冠鲁玻璃有限公司'",
                 (json.dumps(["山东冠鲁玻璃", "鲁冠"], ensure_ascii=False),))
    conn.commit()
    assert names.match("鲁冠") == ["鲁冠"]                     # 同一份：还是轮开头那张表
    evidence.forget_customer_names()
    assert "山东冠鲁玻璃有限公司" in names.match("鲁冠")         # 作废之后重读

    # 后台：每一轮自己建一份，下一轮看得见上一轮之后补的别名
    conn.execute("UPDATE orders SET customer = '冠鲁新写法' WHERE id = ?", (oid,))
    conn.commit()
    first = [v for k, v in _round(conn, oid) if k == "ev"][0]
    # 订单上那个写法还不是档案里的别名：认不出标准名（2026-12-03 起资料里的「冠鲁」对上了档案、那一家的写法一起带进来，
    # `service.bring_customer`；订单上那个写法照旧认成它自己）
    assert first.canonical_customer["冠鲁新写法"] == "冠鲁新写法"
    conn.execute("UPDATE customers SET aliases_json = ? WHERE name = '山东冠鲁玻璃有限公司'",
                 (json.dumps(["山东冠鲁玻璃", "冠鲁新写法"], ensure_ascii=False),))
    conn.commit()
    second = [v for k, v in _round(conn, oid) if k == "ev"][0]
    assert second.canonical_customer["冠鲁新写法"] == "山东冠鲁玻璃有限公司"


def test_board_scan_and_recheck_drop_the_running_rounds_names(monkeypatch):
    seen: list = []
    monkeypatch.setattr(evidence, "forget_customer_names", lambda: seen.append(1))
    monkeypatch.setattr(inbox_board, "AUTO", True)
    board = inbox_board.InboxBoard()
    monkeypatch.setattr(board, "_enqueue", lambda *a, **k: None)
    board.scan([1])
    board.recheck(1)
    assert len(seen) == 2


def test_rule_customer_judgment_uses_the_rounds_names_and_stays_exact(tmp_path):
    conn, oid, _loose = _seven(tmp_path)
    res = service.evaluate(conn, oid, model_evidence=[], plant={}, rules=policy.Policy())
    data = evidence.load(conn, oid)
    names = evidence.CustomerNames(conn)
    assert (policy.customer_names(data, res.items, conn=conn, match=names.match)
            == policy.customer_names(data, res.items, conn=conn))
    assert "山东冠鲁" not in policy.customer_names(data, res.items, conn=conn, match=names.match)  # 包含不算


# ---------------------------------------------------------------- 6 矢量图纸 PDF 与大文件

def test_vector_drawing_pdf_is_recorded_as_not_read_when_drawings_are_off(tmp_path, model):
    """开关关着（2026-10-11 之前的口径）：矢量图纸 PDF 记成「没读成」、一个字不发。"""
    from tests.pdfium_samples import vector_pdf

    conn, oid, loose = _seven(tmp_path)
    pdf = vector_pdf(tmp_path / "立面图.pdf")
    conn.execute("UPDATE files SET src_path = ?, kind = 'pdf' WHERE id = ?", (str(pdf), loose[0]))
    conn.commit()
    data = evidence.load(conn, oid)
    f = next(x for x in data.files if x["id"] == loose[0])
    assert ai_read.source_text(conn, data, f, settings=inbox_settings()) == ("", False,
                                                                             ai_read.NOT_READ_DRAWING_PDF)
    ai_read.read_order(conn, oid)
    assert len(model) == 2                                    # 另两份照读，图纸那份一个字没发
    res = service.evaluate(conn, oid)
    assert not any("立面图.pdf" in n for n in res.notes)       # 2026-10-15 起「AI 没读成」那一句不说了


def test_vector_drawing_pdf_text_layer_is_read_when_drawings_are_on(tmp_path, model, monkeypatch):
    """开关开着（2026-10-11 起缺省）：读它的文字层、正文标「来自图纸」；原先存的「不交给 AI 读」记录当没读过、再读一次。"""
    from tests.pdfium_samples import vector_pdf

    monkeypatch.setattr(ai_read, "read_drawings_on", lambda settings=None: True)
    conn, oid, loose = _seven(tmp_path)
    pdf = vector_pdf(tmp_path / "立面图.pdf")
    conn.execute("UPDATE files SET src_path = ?, kind = 'pdf' WHERE id = ?", (str(pdf), loose[0]))
    conn.commit()
    data = evidence.load(conn, oid)
    f = next(x for x in data.files if x["id"] == loose[0])
    text, transcribed, why, transient, origin = ai_read._source(conn, data, f, settings=inbox_settings())  # noqa: SLF001
    assert "1736" in text and not transcribed and why == "" and origin == ai_read.ORIGIN_DRAWING
    # 2026-10-11 之前存下的那种记录：开关开着当没读过
    ver = int(inbox_settings().get("spec_version") or 1)
    facts_store.put(conn, ai_read.fact_key(f), {"items": [], "ok": False, "final": True,
                                               "note": ai_read.NOT_READ_DRAWING_PDF}, model="m", spec_version=ver)
    todo, _old = ai_read.pending_files(conn, evidence.load(conn, oid), inbox_settings())
    assert any(x["id"] == loose[0] for x in todo)


def test_files_over_the_cap_are_not_sent(tmp_path, model):
    conn, oid, loose = _seven(tmp_path)
    settings = inbox_settings({"ai": {"max_file_mb": 0.00001}})
    data = evidence.load(conn, oid)
    f = next(x for x in data.files if x["id"] == loose[0])
    text, transcribed, why = ai_read.source_text(conn, data, f, settings=settings)
    assert (text, transcribed) == ("", False) and why.startswith("文件有 ") and "超过读文件的上限" in why
    assert ai_read.source_text(conn, data, f, settings=inbox_settings({"ai": {"max_file_mb": 0}}))[0]  # 0 = 不设
    assert ai_read.max_file_bytes(inbox_settings()) == ai_read.MAX_FILE_MB * 1024 * 1024
    assert ai_read.max_file_bytes({}) == ai_read.MAX_FILE_MB * 1024 * 1024    # 数据盘与模板都没有这一格


def test_the_cap_at_its_default_does_not_touch_the_fingerprint():
    settings = inbox_settings()
    assert settings["ai"]["max_file_mb"] == ai_read.MAX_FILE_MB          # 模板与代码缺省同值
    without = dict(settings, ai={k: v for k, v in settings["ai"].items() if k != "max_file_mb"})
    assert service.global_tag(settings, {}, True) == service.global_tag(without, {}, True)
    changed = dict(settings, ai=dict(settings["ai"], max_file_mb=5))
    assert service.global_tag(changed, {}, True) != service.global_tag(settings, {}, True)
