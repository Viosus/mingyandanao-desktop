"""AI 收件箱：qwen 读文件那一步（`bll/inbox/ai_read.py`，2026-09-28）。

全程假模型（`llm_client.chat` 换成回写好 JSON 的假件）；库是临时 SQLite，缓存目录由 conftest 隔离。
"""

from __future__ import annotations

import json

import pytest

from bll.ai import availability, llm_client
from bll.ai.llm_client import ChatResult
from bll.inbox import ai_read, facts_store, service
from bll.inbox.checklist import CONFLICT, RECEIVED
from bll.inbox.config import inbox_settings
from tests.inbox_builders import add_contract, add_file, add_material, add_order, item, new_db


def _specs():
    from bll.inbox import checklist

    return checklist.load_specs(inbox_settings())


class _FakeModel:
    """记下每次发了什么，按顺序回写好的 items。"""

    def __init__(self, *answers, finish="stop"):
        self.answers = list(answers)
        self.prompts: list[str] = []
        self.finish = finish

    def __call__(self, messages, **kw):
        self.prompts.append(messages[-1]["content"])
        items = self.answers.pop(0) if self.answers else []
        return ChatResult(content=json.dumps({"items": items}, ensure_ascii=False), finish_reason=self.finish)


@pytest.fixture
def model(monkeypatch):
    def install(*answers, finish="stop"):
        fake = _FakeModel(*answers, finish=finish)
        monkeypatch.setattr(llm_client, "chat", fake)
        monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
        return fake
    return install


def _txt(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text, encoding="utf-8")
    return p


def _order_with_txt(tmp_path, text, *, created_at=None):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    p = _txt(tmp_path, "下单资料.txt", text)
    fid = add_file(conn, oid, "下单资料.txt", kind="txt", created_at=created_at)
    conn.execute("UPDATE files SET src_path = ? WHERE id = ?", (str(p), fid))
    conn.commit()
    return conn, oid, fid


# ---------------------------------------------------------------- 闸门

def test_gate_keeps_only_what_the_text_really_says():
    src = "业务员：张三\n送货地址：济南市 历下区 1 号\n胶片 1.52PVB 进口"
    kept, dropped = ai_read.gate([
        {"key": "salesman", "value": "张三", "quote": "业务员：张三"},
        {"key": "delivery_address", "value": "济南市历下区1号", "quote": "送货地址：济南市历下区 1 号"},
        {"key": "film_thickness", "value": "2.28", "quote": "胶片 1.52PVB 进口"},       # 数字不在片段里
        {"key": "rebate", "value": "否", "quote": "无返利"},                           # 片段不在原文里
        {"key": "seal_depth", "value": "未提供", "quote": "x"},                        # 占位话：当没写
        {"key": "made_up", "value": "x", "quote": "业务员"},                           # 不是清单上的项
    ], src, _specs())
    assert [k["key"] for k in kept] == ["salesman", "delivery_address"]
    assert len(dropped) == 3
    assert any("2.28" in d for d in dropped) and any("找不到" in d for d in dropped)


def test_gate_tolerates_fullwidth_and_spacing():
    kept, _ = ai_read.gate([{"key": "contact_phone", "value": "13800000000", "quote": "电话是13800000000"}],
                           "联系人电话：13800000000", _specs())
    assert not kept          # 改写过的片段（「：」换成「是」）不算原文
    kept, _ = ai_read.gate([{"key": "contact_phone", "value": "13800000000", "quote": "联系人电话：１３８００００００００"}],
                           "联系人电话： 13800000000", _specs())
    assert kept              # 全角数字、多出来的空格不算改写


# ---------------------------------------------------------------- 读、存、复用

def test_read_order_stores_and_evaluate_uses_it(tmp_path, model):
    fake = model([{"key": "salesman", "value": "张三", "quote": "业务员：张三"},
                  {"key": "rebate", "value": "否", "quote": "无返利"}])
    conn, oid, fid = _order_with_txt(tmp_path, "业务员：张三\n无返利，精磨四边")
    report = ai_read.read_order(conn, oid)
    assert report.read == 1 and not report.failed
    assert "公司库" in report.stored_where                  # SQLite 上可选表照建
    res = service.evaluate(conn, oid)
    sm = item(res, "salesman")
    assert sm.status == RECEIVED and sm.value == "张三"
    # 出处只写文件名（2026-10-15 起不挂「（AI 读）」，铁律 12 延伸）；是不是模型读的照记在 by_model 上
    assert sm.evidences[0].source == "《下单资料.txt》" and sm.evidences[0].by_model
    # 读过的不再读
    again = ai_read.read_order(conn, oid)
    assert again.read == 0 and len(fake.prompts) == 1


def test_old_files_wait_for_an_explicit_request(tmp_path, model):
    fake = model([{"key": "salesman", "value": "张三", "quote": "业务员：张三"}])
    conn, oid, _ = _order_with_txt(tmp_path, "业务员：张三", created_at="2025-01-01 08:00:00")
    report = ai_read.read_order(conn, oid)
    assert report.read == 0 and report.skipped_old == 1 and not fake.prompts
    report = ai_read.read_order(conn, oid, include_old=True)
    assert report.read == 1


def test_parsed_contract_sends_only_its_free_text(tmp_path, model):
    fake = model([])
    conn = new_db(tmp_path)
    oid = add_order(conn)
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements="精磨四边，飞边见图")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1000, 2000)])
    ai_read.read_order(conn, oid)
    assert len(fake.prompts) == 1                     # 料单没有正文可发，只发了合同那一份
    assert "精磨四边，飞边见图" in fake.prompts[0]
    assert "6钢+12A+6钢" not in fake.prompts[0]       # 表体不重发


def test_missing_table_falls_back_to_this_machine_without_a_word(tmp_path, model):
    model([{"key": "salesman", "value": "张三", "quote": "业务员：张三"}])
    conn, oid, _ = _order_with_txt(tmp_path, "业务员：张三")
    conn.execute("DROP TABLE inbox_facts")
    conn.commit()
    report = ai_read.read_order(conn, oid)
    assert report.stored_where == {"本机"}
    assert list((facts_store.cache_dir() / "facts").glob("*.json"))
    res = service.evaluate(conn, oid)
    assert item(res, "salesman").value == "张三"
    # 「AI 读到的内容只存在这台机器上」那一句 2026-10-15 删了（界面上不说 AI 怎么干的活）
    assert not any("只存在这台机器上" in n or "AI" in n for n in res.notes), res.notes


def test_stopping_midway_stores_nothing_for_that_file(tmp_path, model):
    model([{"key": "salesman", "value": "张三", "quote": "业务员：张三"}], finish="stopped")
    conn, oid, _ = _order_with_txt(tmp_path, "业务员：张三")
    report = ai_read.read_order(conn, oid)
    assert report.read == 0 and report.failed
    # 没存下：下次还会再读
    assert facts_store.get(conn, conn.execute("SELECT sha256 FROM files").fetchone()[0], 1) is None


def test_stop_button_between_files_stops_before_the_next(tmp_path, model):
    fake = model([], [])
    conn, oid, _ = _order_with_txt(tmp_path, "业务员：张三")
    p2 = _txt(tmp_path, "聊天记录.txt", "包装：铁架")
    fid2 = add_file(conn, oid, "聊天记录.txt", kind="txt")
    conn.execute("UPDATE files SET src_path = ? WHERE id = ?", (str(p2), fid2))
    conn.commit()
    calls = {"n": 0}

    def stop():
        calls["n"] += 1
        return calls["n"] > 2              # 第一份读完之后按了停止
    report = ai_read.read_order(conn, oid, should_stop=stop)
    assert report.stopped and len(fake.prompts) == 1


def test_truncated_output_says_why_instead_of_try_again(tmp_path, model):
    model([], finish="length")
    conn, oid, _ = _order_with_txt(tmp_path, "业务员：张三")
    report = ai_read.read_order(conn, oid)
    assert report.failed and "截断" in report.failed[0]
    assert "再试一次" not in report.failed[0]


def test_model_unavailable_is_said_plainly(tmp_path):
    conn, oid, _ = _order_with_txt(tmp_path, "业务员：张三")
    report = ai_read.read_order(conn, oid)              # conftest 把模型钉成不可用
    # 原因照记（报告里的数据，不上屏）；2026-10-15 起不带「AI 这次没读：」那个头
    assert report.read == 0 and report.failed and "演示模式" in report.failed[0]
    assert not report.failed[0].startswith("AI")


def test_config_owned_items_from_text_are_not_used_when_lines_exist(tmp_path, model):
    """配置是逐行原值；一段文字里的「中空」多半只说了其中一种玻璃，不拿来比、不造假冲突。"""
    model([{"key": "process", "value": "中空", "quote": "中空玻璃"},
           {"key": "edge", "value": "粗磨四边", "quote": "粗磨四边"}])
    conn, oid, _ = _order_with_txt(tmp_path, "中空玻璃，粗磨四边")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("8+1.52PVB+8", 1000, 2000)])
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements="精磨四边")
    ai_read.read_order(conn, oid)
    res = service.evaluate(conn, oid)
    assert item(res, "process").value == "夹层（1 行）"
    assert item(res, "edge").status == CONFLICT              # 这一项文字说了算，照比


def test_gate_accepts_dates_and_times_signs_it_used_to_reject():
    """2026-09-28 真模型试跑被误拦的两条：日期里前面挨着点的数字、原文乘号与模型星号。"""
    src = "下单日期：2026.09.16\nC001 6451×1782 2片"
    kept, dropped = ai_read.gate([
        {"key": "order_date", "value": "2026.09.16", "quote": "下单日期：2026.09.16"},
        {"key": "sizes", "value": "6451*1782", "quote": "6451*1782"},
    ], src, _specs())
    assert [k["key"] for k in kept] == ["order_date", "sizes"] and not dropped


def test_a_hollow_parse_is_still_read_from_the_original(tmp_path, model):
    """扫描下单资料被当成任务单存成 0 行空壳：不能只发库里的正文（空的），要读原件。"""
    fake = model([{"key": "edge", "value": "精磨四边", "quote": "磨边：精磨四边"}])
    conn, oid, fid = _order_with_txt(tmp_path, "磨边：精磨四边")
    conn.execute("INSERT INTO task_sheets(order_id, file_id, task_no) VALUES(?,?,?)", (oid, fid, ""))
    conn.execute("UPDATE files SET parsed_json = ? WHERE id = ?",
                 ('{"kind": "task_sheet", "fields": {"line_count": 0}}', fid))
    conn.commit()
    report = ai_read.read_order(conn, oid)
    assert report.read == 1 and len(fake.prompts) == 1 and "磨边：精磨四边" in fake.prompts[0]


def test_model_evidence_gets_the_same_aspects_as_the_zero_model_pass():
    assert ai_read.aspect_of("film_type", "进口PVB") == "type"
    assert ai_read.aspect_of("spacer", "12A") == "width"
    assert ai_read.aspect_of("spacer", "暖边条") == "type"
    assert ai_read.aspect_of("coating", "双银Low-E") == "coat"
    assert ai_read.aspect_of("coating", "第二面") == "surface"


def test_our_own_company_details_are_not_the_customers():
    """落款里我方自己的开户行账号、电话不是客户的开票信息 / 联系电话（本厂资料按公司下发，这里给假的）。"""
    src = "需方联系人电话：13900000000\n供方：某某玻璃有限公司 开户行：某某银行 账号：6222000011112222"
    own = [ai_read._squash(x) for x in ("某某玻璃有限公司", "6222000011112222")]
    kept, dropped = ai_read.gate([
        {"key": "invoice_info", "value": "账号：6222000011112222", "quote": "账号：6222000011112222"},
        {"key": "customer", "value": "某某玻璃有限公司", "quote": "供方：某某玻璃有限公司"},
        {"key": "contact_phone", "value": "13900000000", "quote": "需方联系人电话：13900000000"},
    ], src, _specs(), own=own)
    assert [k["key"] for k in kept] == ["contact_phone"]
    assert sum("是本厂自己的" in d for d in dropped) == 2


def test_own_values_come_from_the_company_profile(monkeypatch):
    from bll import company

    monkeypatch.setattr(company, "profile", lambda: {"name": "某某玻璃有限公司", "bank_account": "TODO(plant)",
                                                      "phone": "123"})
    got = ai_read.own_values()
    assert got == ["某某玻璃有限公司"]            # TODO 当没有，太短的不要


# ---------------------------------------------------------------- 真 qwen 跑真实单据查出的漏行（2026-10-19）

_ALA_NAME = "(8C半钢弯钢+3.04PVB(透明)+8QDE11-58(T)半钢弯钢)+16A黑色铝条(结)+(10C半钢弯钢+3.04PVB(透明)+10C半钢弯钢)"
_ALA_TEXT = (f"序号|产品名称|编号|宽度|高度|数量|面积\n1|{_ALA_NAME}|Z2-FF-OC-GL01-040 1792*3858|1815|3858|1|7.0023\n"
             "2||Z2-FF-OC-GL01-037 1756*3858|1781|3858|1|6.8711\n合计|||||2|13.8734\n")


def test_a_size_row_carrying_the_merged_product_name_keeps_its_long_quote():
    """ALA 下单资料：产品名是跨 9 行的合并格，抄成字落在第 1 行里，那一行的片段 100 多字——按 80 字一刀切每张表丢第 1 行。"""
    row1 = f"1|{_ALA_NAME}|Z2-FF-OC-GL01-040 1792*3858|1815|3858|1"
    kept, dropped = ai_read.gate([
        {"key": "sizes", "value": "1815*3858", "qty": "1", "no": "Z2-FF-OC-GL01-040", "name": _ALA_NAME, "quote": row1},
        {"key": "sizes", "value": "1781*3858", "qty": "1", "no": "Z2-FF-OC-GL01-037", "name": _ALA_NAME,
         "quote": "2||Z2-FF-OC-GL01-037 1756*3858|1781|3858|1"},
    ], _ALA_TEXT, _specs())
    assert [k["no"] for k in kept] == ["Z2-FF-OC-GL01-040", "Z2-FF-OC-GL01-037"] and not dropped
    # 整篇当片段照旧不行：产品名、编号没那么长
    kept, dropped = ai_read.gate([{"key": "sizes", "value": "1815*3858", "qty": "1", "no": "Z2-FF-OC-GL01-040",
                                   "name": "玻璃", "quote": _ALA_TEXT.strip()}], _ALA_TEXT, _specs())
    assert not kept and any("太长" in d for d in dropped)


def test_a_second_size_under_the_same_code_on_the_next_line_keeps_its_code():
    """miumiu 图纸文字：「FX-40:439*3334*15mm=2件」下一行「926*3332*15mm=2件」是同一个编号的第二种尺寸。"""
    src = "西安 miumiu\nFX-40:439*3334*15mm=2件\n 926*3332*15mm=2件 3334\n15 3334\n"
    kept, dropped = ai_read.gate([
        {"key": "sizes", "value": "439×3334", "qty": "2", "no": "FX-40", "name": "FX-40", "quote": "FX-40:439*3334*15mm=2件"},
        {"key": "sizes", "value": "926×3332", "qty": "2", "no": "FX-40", "name": "FX-40", "quote": "926*3332*15mm=2件"},
    ], src, _specs())
    assert [k["value"] for k in kept] == ["439×3334", "926×3332"] and not dropped
    # 这一行自己带着别的编号（上一行的编号被安到了这一行）：照旧拒
    src2 = "1|B-XY-01|2489|3183|1\n2|B-XY-02|2489|2842|1\n"
    kept, dropped = ai_read.gate([{"key": "sizes", "value": "2842×2489", "qty": "1", "no": "B-XY-01",
                                   "quote": "2|B-XY-02|2489|2842|1"}], src2, _specs())
    assert not kept and any("编号" in d for d in dropped)
    # 编号在太前面（不是上一行）也不算
    src3 = "FX-40:439*3334*15mm=2件\n" + "烤黑油10mm高\n" * 20 + " 926*3332*15mm=2件\n"
    kept, _ = ai_read.gate([{"key": "sizes", "value": "926×3332", "qty": "2", "no": "FX-40", "quote": "926*3332*15mm=2件"}],
                           src3, _specs())
    assert not kept


def _take(items, text):
    return ai_read.take_piece_totals(items, text, set())


def test_piece_totals_come_from_the_model_and_are_checked_by_program():
    """2026-12-17 读法第四笔 B5：合计行上的片数由模型交回（数 + 原话），程序核原话与数。"""
    rest, got = _take([{"key": "piece_total", "value": "2", "quote": "合计|||||2|13.8734"},
                       {"key": "salesman", "value": "张三", "quote": "业务员：张三"}], _ALA_TEXT)
    assert got == [2] and [r["key"] for r in rest] == ["salesman"], "piece_total 不当清单里的项"
    # 原话不在原文里：不收
    assert _take([{"key": "piece_total", "value": "37", "quote": "合计 | 37 | 276.7899"}], _ALA_TEXT)[1] == []
    # 数不在原话里：不收
    assert _take([{"key": "piece_total", "value": "9", "quote": "合计|||||2|13.8734"}], _ALA_TEXT)[1] == []
    # 不是 1 到 5000 的整数：不收
    for bad in ("0", "5001", "2.5", "两片", ""):
        assert _take([{"key": "piece_total", "value": bad, "quote": "合计|||||2|13.8734"}], _ALA_TEXT)[1] == [], bad
    # 同一句原话只算一次（几段交叠）
    seen: set = set()
    it = [{"key": "piece_total", "value": "2", "quote": "合计|||||2|13.8734"}]
    assert ai_read.take_piece_totals(it, _ALA_TEXT, seen)[1] == [2]
    assert ai_read.take_piece_totals(it, _ALA_TEXT, seen)[1] == []


def test_read_one_collects_piece_totals_without_showing_them(tmp_path, model):
    model([{"key": "piece_total", "value": "2", "quote": "合计|||||2|13.8734"},
           {"key": "piece_total", "value": "9", "quote": "不在原文里的合计 9"}])
    conn, oid, fid = _order_with_txt(tmp_path, _ALA_TEXT)
    from bll.inbox import evidence

    data = evidence.load(conn, oid)
    f = next(x for x in data.files if int(x["id"]) == fid)
    facts = ai_read.read_one(conn, data, f, _specs(), inbox_settings())
    assert facts.ok and facts.piece_totals == [2]
    assert not any(it.get("key") == "piece_total" for it in facts.items)
    assert not any("piece_total" in d for d in facts.dropped)


def _rows(n, qty="1"):
    return [{"key": "sizes", "value": "1200×800", "qty": qty, "no": f"C{i + 1}", "quote": f"C{i + 1} 1200×800 {qty}"}
            for i in range(n)]


def test_rows_fewer_than_the_documents_total_are_partial():
    how = dict(source="《下单资料.pdf》")
    ev = [e for e in ai_read._product_evidence(_rows(9), file_id=1, how=how, piece_totals=[9, 2]) if e.key == "sizes"][0]  # noqa: SLF001
    assert ev.partial == "单据上合计 11 片，读出 9 片" and ev.value == "9 行尺寸（单据上合计 11 片，读出 9 片）"
    from bll.inbox import checklist

    assert ev.aspect == checklist.ROWS_ASPECT
    # 对得上：等于几个合计之和，或等于其中最大的那个（整份的总计常和每页的合计一起印着）
    for totals in ([11], [9, 2], [9, 2, 11]):
        ev = [e for e in ai_read._product_evidence(_rows(11), file_id=1, how=how, piece_totals=totals) if e.key == "sizes"][0]  # noqa: SLF001
        assert ev.partial == "" and ev.value == "11 行尺寸", totals
    # 有一行没写数量加不出来、单据上没写合计：不说
    items = _rows(4) + [{"key": "sizes", "value": "900×600", "no": "C5", "quote": "C5 900×600"}]
    ev = [e for e in ai_read._product_evidence(items, file_id=1, how=how, piece_totals=[9]) if e.key == "sizes"][0]  # noqa: SLF001
    assert "合计" not in ev.partial
    ev = [e for e in ai_read._product_evidence(_rows(9), file_id=1, how=how, piece_totals=[]) if e.key == "sizes"][0]  # noqa: SLF001
    assert ev.partial == ""
    # 读后记录存得下、读得回
    facts = ai_read.FileFacts(items=_rows(9), ok=True, piece_totals=[9, 2])
    assert ai_read.FileFacts.from_dict(facts.to_dict()).piece_totals == [9, 2]
    assert ai_read.FileFacts.from_dict({"items": [], "ok": True}).piece_totals == []
