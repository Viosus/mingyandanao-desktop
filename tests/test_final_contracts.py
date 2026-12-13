# -*- coding: utf-8 -*-
"""已制合同（2026-10-19）：订单文件夹里专门放成品合同的那一格、收件箱卡片上的「完单」、每天后台拿它改规则。

用户：「专门设计一个放已经制好的合同的地方，每天自动对已经完成的合同进行分析，以此改进转合同功能的ai规矩上的不足。
以及当制好的合同放进去以后，ai收件箱的提示自动显示完单（蓝字）。」

锁的：
- `contract_final` 是一种单据类型（中文「已制合同」），**不是客户资料**：五路并集不列它、收件箱不取证、不交给 AI 读；
- 文件夹里有它，收件箱卡片写「完单」、级别 done（蓝字、不铺底），压过缺 / 冲突 / 正在读；拿掉就回到原来的判法；
- 指纹：放进 / 拿掉已制合同只让那一单重算，别的单一个字节不变；
- 每天后台：找还没分析过的已制合同（样本库里有 = 分析过）、照现有规则试转、程序对照、模型只起草「写法」那一类、
  依据的差异行必须逐字是程序对出来的、交上去一律待确认、存一份样本；模型是演示模式 / 没到钟点不跑。
模型全是假的（`ai_form._ask` 与 `llm_client.chat` 打桩），库是临时 SQLite，数据盘是 conftest 的沙箱。
"""

from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.inbox import service  # noqa: E402
from bll.rules import contract_learn, samples  # noqa: E402
from bll.rules import store as rules_store  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order, new_db  # noqa: E402
from tests.test_contract_draft import _order  # noqa: E402 - 订单号写在 orders.order_no（2026-10-23）

_REQ = "1、精磨四边\n2、钢化打3C标+代码\n3、铁架裸片运至工地\n4、充氩气"
REAL_LLM = {"mock": False, "text": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                                    "model": "qwen3.8-max", "api_key": "sk-test"}}
NOW = datetime(2026, 10, 19, 15, 0, 0)
SOURCE = ("下单资料\n需方：某某门窗\n加工要求：钢化白色釉料，精磨四边。\n"
          "A-01 8mm超白钢化 宽1200 高2400 数量2\nA-02 8mm超白钢化 宽1000 高2000 数量1\n")


def _items() -> list[dict]:
    return [{"product_config": "8mm超白钢化", "glass_no": "A-01", "width_mm": 1200, "height_mm": 2400, "qty": 2},
            {"product_config": "8mm超白钢化", "glass_no": "A-02", "width_mm": 1000, "height_mm": 2000, "qty": 1}]


def _guanlu(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    conn.execute("UPDATE orders SET order_no = 'JX260814051' WHERE id = ?", (oid,))   # 2026-10-23 订单号
    cf = add_file(conn, oid, "冠鲁合同.xls", doc_kind="contract")
    mf = add_file(conn, oid, "冠鲁料单.xls", doc_kind="material_list")
    add_contract(conn, oid, cf, requirements=_REQ)
    add_material(conn, oid, mf, [("6超白钢+12A+6超白钢", 1200, 2400), ("8超白+1.52PVB+8超白钢", 900, 1800)])
    return conn, oid


# ---------------------------------------------------------------- 单据类型

def test_contract_final_is_a_named_kind_that_is_not_customer_material(tmp_path) -> None:
    from bll.store.customer_overview import (EDITABLE_DOC_KINDS, FINAL_CONTRACT_KIND, _NOT_CUSTOMER_DOC_KINDS,
                                             doc_kind_zh, final_contract_rows, order_file_marks, order_file_rows)

    assert FINAL_CONTRACT_KIND == "contract_final" and doc_kind_zh(FINAL_CONTRACT_KIND) == "已制合同"
    assert FINAL_CONTRACT_KIND in _NOT_CUSTOMER_DOC_KINDS, "成品合同是厂里自己出的，不是客户资料"
    assert FINAL_CONTRACT_KIND in EDITABLE_DOC_KINDS, "「文件」页签里的合同能右键改成已制合同"
    conn, oid = _guanlu(tmp_path)
    fid = add_file(conn, oid, "开好的合同.xlsx", doc_kind=FINAL_CONTRACT_KIND, kind="xlsx")
    marks = [f["id"] for f in order_file_marks(conn, [oid])[oid]]
    assert fid not in marks, "收件箱取证与指纹用的五路并集不列已制合同"
    assert fid not in [r["id"] for r in order_file_rows(conn, oid)]
    assert fid in [r["id"] for r in order_file_rows(conn, oid, include_outputs=True)], "AI 的 order_files 照列（是产物）"
    rows = final_contract_rows(conn, oid)
    assert [r["id"] for r in rows] == [fid] and rows[0]["file_name"] == "开好的合同.xlsx"
    assert rows[0]["doc_kind_zh"] == "已制合同" and rows[0]["order_label"].startswith("JX260814051")
    assert final_contract_rows(conn, oid + 99) == []


# ---------------------------------------------------------------- 收件箱：完单

def test_a_final_contract_flips_the_chip_to_done_and_back(tmp_path) -> None:
    from ui.widgets.card_grid import CardDelegate

    conn, oid = _guanlu(tmp_path)
    before = service.evaluate(conn, oid)
    assert before.chip()[1] in (service.LEVEL_MISSING, service.LEVEL_IMPORTANT) and not before.done
    fid = add_file(conn, oid, "开好的合同.xlsx", doc_kind="contract_final", kind="xlsx")
    res = service.evaluate(conn, oid)
    assert res.done and res.chip() == (service.DONE_CHIP, service.LEVEL_DONE) == ("完单", "done")
    assert res.summary().startswith("完单（已制合同 1 份）") and res.tooltip().startswith("收件：完单")
    assert [f["id"] for f in res.final_files] == [fid]
    assert fid not in [f["id"] for f in res.files], "成品合同不进取证的那几份"
    # 完单压过「正在读」：后台在读文件时卡片照旧写完单
    res.reading = True
    assert res.chip() == ("完单", "done")
    # 蓝字（主色）、不铺底
    fg, _bg, alpha = CardDelegate._STATUS_COLORS["done"]
    assert fg == "accent.primary" and alpha == 0
    # 拿掉就回到原来的判法
    conn.execute("UPDATE files SET doc_kind = 'unknown' WHERE id = ?", (fid,))
    conn.commit()
    again = service.evaluate(conn, oid)
    assert not again.done and again.chip() == before.chip()


def test_fingerprint_moves_only_for_the_order_that_got_a_final_contract(tmp_path) -> None:
    conn = new_db(tmp_path)
    a = _order(conn, "A")
    b = _order(conn, "B")
    add_file(conn, a, "a.xls", doc_kind="contract")
    add_file(conn, b, "b.xls", doc_kind="contract")
    before, files = service.fingerprints(conn, [a, b])
    fid = add_file(conn, a, "开好的合同.xlsx", doc_kind="contract_final", kind="xlsx")
    after, files2 = service.fingerprints(conn, [a, b])
    assert before[a] != after[a] and before[b] == after[b]
    assert fid not in [f["id"] for f in files2[a]], "指纹变了，但它不在取证的那几份里"
    conn.execute("UPDATE files SET doc_kind = 'contract' WHERE id = ?", (fid,))
    conn.commit()
    back, _ = service.fingerprints(conn, [a, b])
    assert back[a] != after[a], "改回客户资料也要重算（它这时进了五路并集）"


def test_the_board_keeps_done_on_the_card_while_reading() -> None:
    from activity import inbox_board

    board = inbox_board.InboxBoard()
    try:
        board._loaded, board._key = True, "k"                                   # noqa: SLF001
        board._states[7] = {"fp": "x", "chip": "完单", "level": "done", "tooltip": "收件：完单"}   # noqa: SLF001
        board._states[8] = {"fp": "x", "chip": "缺 3 项", "level": "warn", "tooltip": "收件：缺 3"}  # noqa: SLF001
        board._reading.update({7, 8})                                         # noqa: SLF001
        assert board.chip(7) == ("完单", "done", "收件：完单")
        assert board.chip(8)[:2] == ("正在读", "busy")
    finally:
        board.shutdown()


# ---------------------------------------------------------------- 每天后台拿已制合同改规则

def test_settings_fall_back_and_clamp() -> None:
    conf = contract_learn.settings({})
    assert conf["enabled"] is True and conf["min_hours"] == 20 and conf["max_orders"] == 3
    conf = contract_learn.settings({"rule_learn": {"daily": {"enabled": "false", "min_hours": -5,
                                                           "max_proposals": 99, "model": " qwen3.8-max "}}})
    assert conf["enabled"] is False and conf["min_hours"] == 1 and conf["max_proposals"] == 10
    assert conf["model"] == "qwen3.8-max"


def test_quick_due_honours_last_run_and_retry(monkeypatch) -> None:
    monkeypatch.setattr(contract_learn, "AUTO", True)
    monkeypatch.setattr(contract_learn, "_db_key", lambda: "testdb")
    assert contract_learn.quick_due(now=NOW)
    contract_learn._write_state("testdb", last_run=NOW.strftime("%Y-%m-%d %H:%M:%S"))   # noqa: SLF001
    assert not contract_learn.quick_due(now=NOW + timedelta(hours=3))
    assert contract_learn.quick_due(now=NOW + timedelta(hours=21))
    contract_learn._write_state("testdb", last_try=(NOW + timedelta(hours=21)).strftime("%Y-%m-%d %H:%M:%S"))  # noqa: SLF001
    assert not contract_learn.quick_due(now=NOW + timedelta(hours=22)), "刚试过没成：隔 retry_hours 再试"
    assert contract_learn.quick_due(now=NOW + timedelta(hours=28))
    assert not contract_learn.quick_due(now=NOW + timedelta(hours=28), cfg={"rule_learn": {"daily": {"enabled": False}}})
    monkeypatch.setattr(contract_learn, "AUTO", False)
    assert not contract_learn.quick_due(now=NOW + timedelta(hours=28))


def test_candidates_take_the_latest_per_order_and_skip_analysed_ones(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(contract_learn, "_db_key", lambda: "testdb")
    conn = new_db(tmp_path)
    a = _order(conn, "A")
    b = _order(conn, "B")
    orig = add_file(conn, a, "A原件.txt", doc_kind="other", kind="txt")
    old = add_file(conn, a, "A旧合同.xlsx", doc_kind="contract_final", kind="xlsx")
    new = add_file(conn, a, "A新合同.xlsx", doc_kind="contract_final", kind="xlsx")
    done = add_file(conn, b, "B合同.xlsx", doc_kind="contract_final", kind="xlsx")
    add_file(conn, None, "没挂单的.xlsx", doc_kind="contract_final", kind="xlsx")
    ok, said, _sid = samples.add(conn, originals=[orig], human=done, layout="contract", title="B（每日分析）")
    assert ok, said
    got = contract_learn.candidates(conn, now=NOW)
    assert [(c.order_id, c.human_id) for c in got] == [(a, new)], "一单只看最新那一份；样本库里有的算分析过；没挂单的不算"
    assert got[0].order_no == "A" and got[0].human_name == "A新合同.xlsx" and old != new
    # 本机记过「不是一时的」没分析成的，也不再拿出来
    contract_learn._write_state("testdb", done=[new], rev=contract_learn.READ_REV)   # noqa: SLF001
    assert contract_learn.candidates(conn, now=NOW) == []
    # 读法改过（2026-12-12 起 Word、压缩包、别家模板读得出了）：老版本记下的那一串作废一次，原先读不出的再试一回
    contract_learn._write_state("testdb", done=[new], rev="")   # noqa: SLF001
    assert [c.human_id for c in contract_learn.candidates(conn, now=NOW)] == [new]
    # 只看最近 lookback_days 天放进去的（那一单两份都是老的就一份都不拿）
    contract_learn._write_state("testdb", done=[])      # noqa: SLF001
    conn.execute("UPDATE files SET created_at = '2025-01-01 00:00:00' WHERE id IN (?, ?)", (old, new))
    conn.commit()
    assert contract_learn.candidates(conn, now=NOW) == []


def test_originals_skip_drawings_customer_lists_and_the_final_contract_itself(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = add_order(conn)
    keep = add_file(conn, oid, "下单资料.pdf", doc_kind="contract", kind="pdf_text")
    add_file(conn, oid, "图.dwg", doc_kind="drawing", kind="dwg")
    add_file(conn, oid, "客户表.xlsx", doc_kind="customer_list", kind="xlsx")
    add_file(conn, oid, "开好的.xlsx", doc_kind="contract_final", kind="xlsx")
    add_file(conn, oid, "导出的.xlsx", doc_kind="export", kind="xlsx")
    assert [r["id"] for r in contract_learn.originals_of(conn, oid)] == [keep]


@pytest.fixture
def served(monkeypatch):
    """取件：库里登记的 src_path 就是本机那份（同 `test_rule_learn_tools`）。"""
    from bll.store import blobs

    def serve(cc, row, **_kw):
        got = cc.execute("SELECT src_path FROM files WHERE id = ?", (int(row["id"]),)).fetchone()
        return (str(got[0]), "") if got else ("", "没有")

    monkeypatch.setattr(blobs, "materialize", serve)


def _register(conn, oid, path: Path, doc_kind: str) -> int:
    fid = conn.execute("INSERT INTO files(order_id, sha256, src_path, kind, doc_kind) VALUES(?,?,?,?,?)",
                       (oid, f"{path.name}".ljust(64, "x")[:64], str(path), "file", doc_kind)).lastrowid
    conn.commit()
    return int(fid)


def _human_contract(tmp_path, source: Path, monkeypatch) -> Path:
    """员工开的那份：同一个原件、加工要求里多一行磨边（照 test_rule_learn 的做法现出一份）。"""
    from bll.formats import ai_form
    from bll.rules import trial

    reply = {"customer": "某某门窗", "requirements": "钢化：白色釉料；\n磨边：精磨四边；", "items": _items()}
    with monkeypatch.context() as m:
        m.setattr(ai_form, "_ask", lambda prompt, **_kw: (dict(reply), ""))
        made = trial.convert([source], "contract")
    assert made.ok, made.note
    target = tmp_path / "员工开的.xlsx"
    shutil.copy(made.path, target)
    return target


@pytest.fixture
def fake_fill(monkeypatch):
    """填表的假模型：加工要求里没有磨边那一行（和员工那份差一处）。"""
    from bll.formats import ai_form

    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **_kw: (
        {"customer": "某某门窗", "requirements": "钢化：白色釉料；", "items": _items()}, ""))


def _fake_chat(monkeypatch, make_reply):
    """起草的假模型：收到用户那一段，照 `make_reply(差异行)` 回 JSON。记下每次的提示词。"""
    from bll.ai import llm_client

    prompts: list = []

    def chat(messages, **kw):
        prompts.append(messages)
        user = messages[-1]["content"]
        head, _, rest = user.partition("【程序对出来的差异（每行一处，原文照抄进 lines）】\n")
        lines = []
        for ln in rest.splitlines():
            if ln.startswith("【"):
                break
            if ln.startswith("- "):
                lines.append(ln[2:])
        return llm_client.ChatResult(content=json.dumps(make_reply(lines), ensure_ascii=False), finish_reason="stop")

    monkeypatch.setattr(llm_client, "chat", chat)
    return prompts


def test_analyse_drafts_only_evidenced_rules_and_leaves_them_pending(tmp_path, monkeypatch, served, fake_fill) -> None:
    monkeypatch.setattr(contract_learn, "_db_key", lambda: "testdb")
    conn = new_db(tmp_path)
    oid = _order(conn, "JX-ALA")
    source = tmp_path / "下单资料.txt"
    source.write_text(SOURCE, encoding="utf-8")
    orig = _register(conn, oid, source, "contract")
    human = _register(conn, oid, _human_contract(tmp_path, source, monkeypatch), "contract_final")

    def reply(lines):
        assert lines and any("磨边" in x for x in lines), lines
        return {"proposals": [
            {"rule_id": "", "title": "磨边怎么写", "body": "原件写了精磨的，加工要求里写一行「磨边：精磨四边」。",
             "lines": [lines[0]]},
            {"rule_id": "rule:999", "title": "改一条不存在的", "body": "随便", "lines": [lines[0]]},
            {"rule_id": "", "title": "没有依据的", "body": "随便", "lines": ["模型自己编的一行"]},
            {"rule_id": "", "title": "", "body": "没标题", "lines": [lines[0]]},
        ], "skipped": [{"line": "x", "kind": "员工自己知道的", "why": "定金"}]}

    prompts = _fake_chat(monkeypatch, reply)
    cand = contract_learn.candidates(conn, now=NOW)
    assert [(c.order_id, c.human_id) for c in cand] == [(oid, human)]
    got = contract_learn.analyze(conn, cand[0], llm_cfg=REAL_LLM, who="张三（zhang）")
    assert not got.skipped, got
    assert any("磨边" in x for x in got.diff_lines), got.diff_lines
    assert len(got.proposed) == 2 and all(r.startswith("ver:") for r in got.proposed), got
    assert len(prompts) == 1, "一单只问一次起草"
    pending, why = rules_store.list_entries(conn, owner="", status="pending", layout="contract")
    assert not why
    titles = {p.title for p in pending}
    assert titles == {"磨边怎么写", "改一条不存在的"}, titles
    for p in pending:
        assert p.status == "pending" and p.feature == "format" and p.layout == "contract"
        assert str(p.updated_by).startswith("每日合同分析（张三（zhang））")
        ver = rules_store.get_version(conn, int(p.id.split(":")[1]))
        assert ver is not None and "每日合同分析：订单号 JX-ALA" in ver.source_text and "依据：" in ver.source_text
        if p.title == "改一条不存在的":
            assert "库里没有编号为 999 的规则，当新提一条" in ver.source_text
    # 样本存下了 = 这一份分析过了：下一轮不再拿出来
    assert got.sample_id is not None
    listed, _ = samples.list_samples(conn)
    assert [s.human for s in listed] == [human] and listed[0].originals == [orig]
    assert "交了 2 条规则待确认" in listed[0].note and "没采用" in listed[0].note
    assert contract_learn.candidates(conn, now=NOW) == []
    # 给模型看的东西：差异行、现有规则、程序本来怎么做
    user = prompts[0][-1]["content"]
    assert "【现在转合同会带的规则】" in user and "【程序本来就怎么做】" in user and "JX-ALA" in user


def test_no_difference_means_a_sample_and_no_model_call(tmp_path, monkeypatch, served) -> None:
    from bll.ai import llm_client
    from bll.formats import ai_form
    from bll.rules import trial

    monkeypatch.setattr(contract_learn, "_db_key", lambda: "testdb")
    conn = new_db(tmp_path)
    oid = _order(conn, "JX-SAME")
    source = tmp_path / "下单资料.txt"
    source.write_text(SOURCE, encoding="utf-8")
    _register(conn, oid, source, "contract")
    reply = {"customer": "某某门窗", "requirements": "钢化：白色釉料；", "items": _items()}
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **_kw: (dict(reply), ""))
    made = trial.convert([source], "contract")
    assert made.ok, made.note
    human_path = tmp_path / "员工开的.xlsx"
    shutil.copy(made.path, human_path)
    human = _register(conn, oid, human_path, "contract_final")
    monkeypatch.setattr(llm_client, "chat", lambda *a, **k: pytest.fail("没有差异不该问模型"))
    got = contract_learn.analyze(conn, contract_learn.candidates(conn, now=NOW)[0], llm_cfg=REAL_LLM)
    assert not got.skipped and got.diff_lines == [] and got.proposed == [] and got.sample_id is not None
    listed, _ = samples.list_samples(conn)
    assert [s.human for s in listed] == [human] and "一致" in listed[0].note


def test_run_does_nothing_in_mock_mode_or_before_its_time(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(contract_learn, "AUTO", True)
    monkeypatch.setattr(contract_learn, "_db_key", lambda: "testdb")
    conn = new_db(tmp_path)
    assert contract_learn.run(conn=conn, llm_cfg={"mock": True}, now=NOW) == (False, "模型是演示模式")
    assert contract_learn.quick_due(now=NOW), "演示模式不改状态"
    # 没有新的已制合同：记一笔 last_run，今天不再看
    assert contract_learn.run(conn=conn, llm_cfg=REAL_LLM, now=NOW) == (False, "没有新的已制合同")
    assert not contract_learn.quick_due(now=NOW + timedelta(hours=1))
    assert contract_learn.run(conn=conn, llm_cfg=REAL_LLM, now=NOW + timedelta(hours=1)) == (False, "还没到时候")
    assert contract_learn.run(conn=conn, llm_cfg=REAL_LLM, now=NOW,
                              cfg={"rule_learn": {"daily": {"enabled": False}}}) == (False, "关掉了")


def test_run_remembers_unreadable_contracts_locally_but_retries_transient_failures(tmp_path, monkeypatch,
                                                                                     served) -> None:
    monkeypatch.setattr(contract_learn, "AUTO", True)
    monkeypatch.setattr(contract_learn, "_db_key", lambda: "testdb")
    conn = new_db(tmp_path)
    oid = _order(conn, "JX-BAD")
    source = tmp_path / "下单资料.txt"
    source.write_text(SOURCE, encoding="utf-8")
    _register(conn, oid, source, "contract")
    bad = tmp_path / "读不出的.xlsx"
    bad.write_bytes(b"not an excel file")
    human = _register(conn, oid, bad, "contract_final")
    done, said = contract_learn.run(conn=conn, llm_cfg=REAL_LLM, now=NOW)
    assert done and "读不出" in said, said
    mine = contract_learn._read_state()["testdb"]       # noqa: SLF001
    assert human in mine["done"] and mine.get("last_run"), "读不出不是一时的：本机记下，不每天再读"
    assert contract_learn.candidates(conn, now=NOW) == []
    # 一时没成（取不到件）：不记，下一轮再来
    contract_learn._write_state("testdb", done=[], last_run="", last_try="")   # noqa: SLF001
    from bll.store import blobs

    monkeypatch.setattr(blobs, "materialize", lambda cc, row, **kw: ("", "云端这一刻取不回来"))
    done, said = contract_learn.run(conn=conn, llm_cfg=REAL_LLM, now=NOW)
    assert done and "取不到" in said
    assert human not in (contract_learn._read_state()["testdb"].get("done") or [])   # noqa: SLF001
