# -*- coding: utf-8 -*-
"""订单助手的 bll 那一半（2026-12-09，`bll/order_assist`）：阶段、卡上摆哪几项、推荐的闸门与缓存、这家客户以前几单、
放进已制合同与每日合同分析不收没人改过的、「今天自动开过」。全程临时 SQLite、假模型（不联网）。"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.inbox.checklist import Evidence, ItemResult, ItemSpec, tally  # noqa: E402
from bll.inbox.service import InboxResult  # noqa: E402
from bll.order_assist import advise, card as card_mod, items as items_mod, stage as st  # noqa: E402
from bll.order_assist import text as TX  # noqa: E402

TEMPER = ItemSpec(key="temper", no=3, label="钢化", kind="choice", options=("全钢", "半钢", "不钢化"))
EDGE = ItemSpec(key="edge", no=4, label="磨边", kind="choice", options=("精磨四边", "粗磨", "其他"), detail=("其他",))
DELIVERY = ItemSpec(key="delivery_date", no=1, label="交货日期", kind="text", important=True)
CONTACT = ItemSpec(key="contact", no=2, label="联系人", kind="text")
NOTE = ItemSpec(key="note", no=9, label="备注", kind="text", required=False)
SEAL = ItemSpec(key="seal", no=10, label="胶深", kind="text")


def _ev(key, value, source="合同《A》", quote="", rule="", kind="received"):
    return Evidence(key=key, value=value, source=source, quote=quote or value, rule=rule, kind=kind)


def _res(rows, *, files=("A合同.xls",), final=(), reading=False, nonexistent=()):
    return InboxResult(order_id=7, order={"customer": "冠鲁", "project_name": "歇甲庄", "order_no": "JX260101001"},
                       items=list(rows), tally=tally(list(rows)), files=list(files), final_files=list(final),
                       reading=reading, nonexistent=list(nonexistent))


def _gaps_rows():
    return [
        ItemResult(spec=DELIVERY, status="missing"),
        ItemResult(spec=CONTACT, status="missing"),
        ItemResult(spec=TEMPER, status="conflict", value="全钢；半钢",
                   evidences=[_ev("temper", "全钢", "料单 · 玻璃配置", "6钢+12A+6钢"),
                              _ev("temper", "半钢", "聊天截图", "半钢就行")]),
        ItemResult(spec=EDGE, status="inferred", value="精磨四边",
                   evidences=[_ev("edge", "精磨四边", rule="本厂缺省精磨四边", kind="inferred")]),
        ItemResult(spec=NOTE, status="inferred", value="加急"),
    ]


def _settled_rows():
    return [ItemResult(spec=DELIVERY, status="received", value="12月20日"),
            ItemResult(spec=TEMPER, status="manual", value="全钢")]


def _facts(**kw):
    base = {"order_id": 7, "status": "collecting", "priced": True}
    base.update(kw)
    return st.FolderFacts(**base)


# ---------------------------------------------------------------- 阶段

def test_stages_follow_the_order_through_to_erp():
    assert st.compute(None, _facts()) == st.READING
    assert st.compute(_res(_gaps_rows(), reading=True), _facts()) == st.READING
    assert st.compute(_res(_settled_rows(), files=()), _facts()) == st.NO_FILES
    gaps = _res(_gaps_rows())
    assert st.compute(gaps, _facts()) == st.GAPS and st.step_index(st.GAPS, gaps) == 0
    only_conflict = _res([r for r in _gaps_rows() if r.status != "missing"])
    assert st.compute(only_conflict, _facts()) == st.GAPS and st.step_index(st.GAPS, only_conflict) == 1
    ok = _res(_settled_rows())
    assert st.compute(ok, _facts()) == st.NEED_CONTRACT
    assert st.compute(ok, _facts(draft="ready", preview_ready=True)) == st.NEED_FINAL
    assert st.compute(ok, _facts(priced=False)) == st.SETTLED
    final = _res(_settled_rows(), final=[{"id": 9}])
    assert st.compute(final, _facts(erp_usable=True)) == st.READY_ERP
    assert st.compute(final, _facts(erp_usable=True, order_no="JX260101001")) == st.DONE
    assert st.compute(final, _facts(erp_usable=False)) == st.DONE


def test_nonexistent_glass_keeps_the_order_in_gaps():
    found = SimpleNamespace(config="21mm钢化", layer_text="21mm 的单片玻璃")
    assert st.compute(_res(_settled_rows(), nonexistent=[found]), _facts()) == st.GAPS


def test_actions_and_attention_by_stage():
    ok = _res(_settled_rows())
    assert st.actions(st.NEED_CONTRACT, _facts()) == ("complete", "fill")
    assert st.actions(st.NEED_CONTRACT, _facts(draft="running")) == ("complete",)
    assert st.actions(st.NEED_CONTRACT, _facts(status="complete")) == ("fill",)
    assert st.actions(st.NEED_FINAL, _facts(status="complete")) == ("refill", "final")
    assert st.actions(st.READY_ERP, _facts()) == ("erp",)
    assert st.actions(st.GAPS, _facts(), ask_customer=True) == ("copy_ask",)
    assert st.wants_attention(st.SETTLED, _facts(status="complete")) is False
    assert st.wants_attention(st.SETTLED, _facts()) is True
    assert st.wants_attention(st.DONE, _facts()) is False
    assert st.compute(ok, _facts()) == st.NEED_CONTRACT


# ---------------------------------------------------------------- 卡上的几项

def test_items_are_grouped_by_who_has_to_supply_them():
    got = items_mod.collect(_res(_gaps_rows()))
    by = {it.key: it for it in got}
    assert by["delivery_date"].group == TX.GROUP_ASK          # 重要的没收到
    assert by["contact"].group == TX.GROUP_FILL                # 不重要的没收到
    assert by["temper"].group == TX.GROUP_DECIDE and by["edge"].group == TX.GROUP_DECIDE
    assert "note" not in by                                    # 可不填的推断不催（同 Tally.to_confirm）
    assert [it.group for it in got] == sorted([it.group for it in got], key=TX.GROUPS.index)
    said = [c for c in by["temper"].choices if c.kind == "said"]
    assert [c.value for c in said] == ["全钢", "半钢"] and said[1].source == "聊天截图"
    assert by["edge"].choices[0].kind == "inferred" and by["edge"].choices[0].source == "按本厂缺省精磨四边"
    assert {c.value for c in by["edge"].choices} == {"精磨四边", "粗磨", "其他"}   # 推断的那个与清单选项不重摆


def test_history_values_become_choices_with_where_they_came_from():
    hist = {"contact": [("王总", "上一单 JX251101009")]}
    it = next(i for i in items_mod.collect(_res(_gaps_rows()), history=hist) if i.key == "contact")
    assert it.choices[0].value == "王总" and it.choices[0].source == "上一单 JX251101009" and it.choices[0].kind == "history"


def test_plan_choice_reuses_the_inbox_dropdown_judgement():
    res = _res(_gaps_rows())
    assert items_mod.plan_choice(res, "edge", "精磨四边") == {"do": "confirm", "value": "精磨四边"}
    assert items_mod.plan_choice(res, "temper", "半钢")["do"] == "fill"
    assert items_mod.plan_choice(res, "edge", "其他")["do"] == "dialog"          # 要写具体那一句
    assert items_mod.plan_choice(res, "contact", "王总") == {"do": "fill", "value": "王总"}
    assert items_mod.plan_choice(res, "nope", "x") is None


# ---------------------------------------------------------------- 推荐的闸门

def _items():
    return items_mod.collect(_res(_gaps_rows()), history={"contact": [("王总", "上一单 JX251101009")]})


def test_gate_keeps_only_what_the_material_supports():
    raw = {"opening": "还差 1 项要向客户要，钢化两份资料说法不一样",
           "items": [
               {"key": "temper", "pick": "全钢", "why": "料单写的是6钢", "quote": "6钢+12A+6钢"},
               {"key": "edge", "pick": "粗磨", "why": "", "quote": ""},
               {"key": "contact", "pick": "王总", "why": "这家客户上一单就是王总"},
               {"key": "delivery_date", "pick": "12月25日", "why": "按工期 10 天算"},
               {"key": "ghost", "pick": "x"}]}
    adv, dropped = advise.gate(raw, _items())
    assert adv.picks["temper"]["pick"] == "全钢" and adv.picks["temper"]["quote"] == "6钢+12A+6钢"
    assert adv.picks["edge"]["pick"] == "粗磨"                # 清单上的选项
    assert adv.picks["contact"]["pick"] == "王总"              # 这家客户上一单写的
    assert adv.picks["delivery_date"]["pick"] == ""            # 资料里没有的日子：模型不许编
    assert "ghost" not in adv.picks and dropped == 2
    assert adv.opening.startswith("还差 1 项")


def test_gate_rejects_a_third_story_for_a_conflict_and_bad_options():
    raw = {"items": [{"key": "temper", "pick": "不钢化"}, {"key": "edge", "pick": "手工打磨"},
                     {"key": "edge", "pick": "其他：倒棱"}]}
    adv, dropped = advise.gate(raw, _items())
    assert adv.picks["edge"]["pick"] == ""                     # 「倒棱」资料里没写
    assert "temper" in adv.picks and adv.picks["temper"]["pick"] == ""   # 冲突只许挑两份资料里写过的
    assert dropped == 3


def test_gate_drops_numbers_and_self_talk_it_cannot_back():
    raw = {"opening": "AI 看过了这一单", "items": [{"key": "temper", "pick": "半钢", "why": "客户说过 30 天内要"},
                                                    {"key": "contact", "pick": "王总", "why": "x" * 80, "quote": "编的原句"}]}
    adv, _dropped = advise.gate(raw, _items())
    assert adv.opening == ""                                   # 不说 AI 怎么干的（2026-10-15）
    assert adv.picks["temper"]["pick"] == "半钢" and adv.picks["temper"]["why"] == ""    # 30 资料里没有
    assert adv.picks["contact"]["why"] == "" and adv.picks["contact"]["quote"] == ""


def test_a_missing_item_can_be_recommended_from_the_orders_own_sentences():
    """2026-12-09 真跑（组10）：缺的项自己没有证据，表尾「含税含运费到北京」只挂在别的项上——原句那一段交给模型、
    程序核也认它；原句里没有的值照样拦下。"""
    rows = _gaps_rows() + [ItemResult(spec=SEAL, status="received", value="18mm",
                                      evidences=[_ev("seal", "18mm", "料单 · 表尾", "含税含运费到北京、胶深18mm")])]
    res = _res(rows)
    res.requirements = ["精磨四边，铁架裸片"]
    sentences = items_mod.doc_sentences(res)
    assert any("含税含运费到北京" in s for s in sentences) and any("铁架裸片" in s for s in sentences)
    assert not any("本厂缺省" in s for s in sentences)          # 程序照规则推的不是资料里的话
    items = items_mod.collect(res)
    raw = {"items": [{"key": "contact", "pick": "北京", "quote": "含税含运费到北京、胶深18mm"},
                     {"key": "delivery_date", "pick": "12月25日"}]}
    adv, _dropped = advise.gate(raw, items, None, sentences)
    assert adv.picks["contact"]["pick"] == "北京" and adv.picks["contact"]["quote"]
    assert adv.picks["delivery_date"]["pick"] == ""            # 原句里也没有：不许编
    adv0, _ = advise.gate(raw, items)                         # 不交原句：照旧拦下
    assert adv0.picks["contact"]["pick"] == ""
    # 原句变了，每一项的材料指纹跟着变（要重问）
    assert advise.item_hashes(items, None, sentences) != advise.item_hashes(items, None, sentences[:1])
    assert "【这一单资料里的原句】" in advise.material(res, items, sentences=sentences)


def test_apply_marks_the_recommended_choice():
    rows = _items()
    adv = advise.Advice(picks={"temper": {"pick": "全钢", "why": "料单写的是6钢", "quote": ""}})
    advise.apply(rows, adv)
    temper = next(i for i in rows if i.key == "temper")
    assert temper.recommended is not None and temper.recommended.value == "全钢"
    assert temper.recommended.why == "料单写的是6钢"


# ---------------------------------------------------------------- 问模型、缓存

class _FakeChat:
    def __init__(self, payload):
        self.calls = 0
        self.payload = payload

    def __call__(self, messages, **kw):
        self.calls += 1
        return SimpleNamespace(content=json.dumps(self.payload, ensure_ascii=False), stopped=False, truncated=False,
                               truncated_note="")


@pytest.fixture
def model(monkeypatch):
    fake = _FakeChat({"opening": "还差 1 项要向客户要", "items": [{"key": "temper", "pick": "全钢", "why": "料单写的是6钢"}]})
    monkeypatch.setattr("bll.ai.llm_client.chat", fake)
    monkeypatch.setattr("bll.ai.availability.llm_available", lambda *a, **k: (True, ""))
    monkeypatch.setattr(advise, "ENABLED", True)
    return fake


def test_model_is_asked_once_per_material_and_cached(model):
    from bll.store import db

    conn = db.connect()
    try:
        res = _res(_gaps_rows())
        rows = _items()
        got = advise.advise_order(conn, res, rows)
        assert model.calls == 1 and got.picks["temper"]["pick"] == "全钢"
        again = advise.advise_order(conn, res, items_mod.collect(res, history={"contact": [("王总", "上一单 JX251101009")]}))
        assert model.calls == 1 and again.picks["temper"]["pick"] == "全钢"          # 同样的材料不再问
        # 人答了一项（那一项不在卡上了）：剩下几项材料没变，不再问；开场那一句不再摆（摆的项变了）
        fewer = [r for r in rows if r.key != "contact"]
        got2 = advise.advise_order(conn, res, fewer)
        assert model.calls == 1 and got2.opening == ""
        # 一项的材料变了：再问一次
        changed = _res(_gaps_rows()[:2] + [ItemResult(spec=TEMPER, status="conflict", value="全钢；半钢",
                                                       evidences=[_ev("temper", "全钢"), _ev("temper", "半钢", "图纸")])])
        advise.advise_order(conn, changed, items_mod.collect(changed))
        assert model.calls == 2
    finally:
        conn.close()


def test_model_is_not_asked_when_off_or_unconfigured(model, monkeypatch):
    from bll.store import db

    conn = db.connect()
    try:
        monkeypatch.setattr(advise, "ENABLED", False)
        assert advise.advise_order(conn, _res(_gaps_rows()), _items()).empty()
        monkeypatch.setattr(advise, "ENABLED", True)
        monkeypatch.setattr("bll.ai.availability.llm_available", lambda *a, **k: (False, "演示模式"))
        assert advise.advise_order(conn, _res(_gaps_rows()), _items()).empty()
        assert model.calls == 0
    finally:
        conn.close()


def test_current_drops_advice_for_items_whose_material_changed():
    rows = _items()
    adv = advise.Advice(opening="还差 1 项", picks={"temper": {"pick": "全钢"}, "edge": {"pick": "粗磨"}},
                        hashes=advise.item_hashes(rows))
    same = advise.current(adv, rows)
    assert set(same.picks) == {"temper", "edge"} and same.opening == "还差 1 项"
    fewer = advise.current(adv, [r for r in rows if r.key != "edge"])
    assert set(fewer.picks) == {"temper"} and fewer.opening == ""


# ---------------------------------------------------------------- 卡与环境快照

def test_card_and_env_payload():
    c = card_mod.build(_res(_gaps_rows()), _facts(),
                       advice=advise.Advice(opening="还差 1 项", picks={"temper": {"pick": "全钢", "why": "料单写的"}}))
    assert c.stage == st.GAPS and c.attention and c.head == "冠鲁 · 歇甲庄 · JX260101001"
    assert c.opening == "还差 1 项" and "copy_ask" in c.actions
    env = card_mod.env_payload(c)
    temper = next(r for r in env["items"] if r["key"] == "temper")
    assert temper["recommended"] == "全钢" and temper["why"] == "料单写的"
    assert card_mod.env_payload(None) == {}
    done = card_mod.build(_res(_settled_rows(), final=[{"id": 1}]), _facts(order_no="JX1"))
    assert done.stage == st.DONE and not done.attention and done.state_line == "订单号 JX1"


def test_blank_names_read_labels_from_the_preview():
    from bll.inbox.doc_preview import Cell, Preview, Sheet

    sheet = Sheet(title="合同", cells={(0, 0): Cell(text="交货时间："), (0, 1): Cell(kind="key", key="delivery", blank=True),
                                       (3, 4): Cell(kind="item", ref="fill:BL-01#1", role="unit_price", blank=True),
                                       (5, 1): Cell(kind="key", key="x", text="有值")})
    pv = Preview(ok=True, sheets=[sheet])
    assert card_mod.blank_names(pv) == ["交货时间", "BL-01 单价"]
    assert card_mod.blank_names(None) == []
    assert TX.blanks_line(["a", "b"]) == "合同预览空着 2 格：a、b"


def test_env_note_mentions_the_card_and_tells_the_model_what_follow_recommendations_means():
    from bll.agent import env

    c = card_mod.build(_res(_gaps_rows()), _facts(), advice=advise.Advice(picks={"temper": {"pick": "全钢"}}))
    note = env.note({"page": "orders", "page_title": "资源", "order": {"order_id": 7, "order_no": "JX1"},
                     "order_assist": card_mod.env_payload(c)})
    assert "订单助手卡上" in note and "推荐：全钢" in note and "inbox_answer" in note


def test_chat_service_carries_the_orders_group_while_the_card_shows():
    from bll.ai import chat_service

    assert chat_service._assist_groups({"order_assist": {"items": [{"key": "a"}]}}) == ("orders",)
    assert chat_service._assist_groups({"order_assist": {}}) == ()
    assert chat_service._assist_groups(None) == ()


# ---------------------------------------------------------------- 这家客户以前几单 / 放进已制合同

@pytest.fixture
def conn(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "assist.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    c = real(db_path)
    yield c
    c.close()


def test_history_reads_this_customers_earlier_answers(conn):
    from bll.inbox import answers
    from tests.inbox_builders import add_order

    old = add_order(conn, order_no="JX251101009", project="旧单", customer="冠鲁")
    other = add_order(conn, order_no="JX251101010", project="别家", customer="别家")
    now = add_order(conn, order_no="JX260101001", project="新单", customer="冠鲁")
    answers.fill(conn, old, "contact", "王总", label="联系人")
    answers.fill(conn, other, "contact", "李总", label="联系人")
    answers.waive(conn, old, "delivery_date", "客户没说", label="交货日期")
    from bll.order_assist import history

    res = SimpleNamespace(order_id=now, order={"customer": "冠鲁"})
    got = history.values_for(conn, res)
    assert got == {"contact": [("王总", "上一单 JX251101009")]}           # 别家的不要、不算缺不是值
    assert history.values_for(conn, SimpleNamespace(order_id=now, order={"customer": ""})) == {}


def test_finalize_files_the_preview_and_the_learner_skips_unedited_ones(conn, tmp_path):
    from bll.forms import save_draft
    from bll.order_assist import finalize
    from bll.rules import contract_learn
    from bll.store.customer_overview import FINAL_CONTRACT_KIND
    from tests.inbox_builders import add_order

    oid = add_order(conn, order_no="JX260101001", project="新单", customer="冠鲁")
    src = tmp_path / "预览.xlsx"
    src.write_bytes(b"PK fake")
    ok, said, got = finalize.finalize_preview(conn, oid, src, name="JX260101001_加工承揽合同", layout="contract")
    assert ok, said
    assert said.startswith("已放进已制合同：")
    kind = conn.execute("SELECT doc_kind FROM files WHERE id = ?", (got["id"],)).fetchone()["doc_kind"]
    assert kind == FINAL_CONTRACT_KIND
    assert finalize.unedited_assist_ids(conn, [oid]) == {got["id"]}
    assert got["id"] not in {c.human_id for c in contract_learn.candidates(conn)}
    # 人在预览上改过格子的：照收
    oid2 = add_order(conn, order_no="JX260101002", project="新单二", customer="冠鲁")
    save_draft(conn, "doc-preview", {"keys": {"delivery": "12月20日"}}, order_id=oid2, title="合同预览")
    ok2, _said2, got2 = finalize.finalize_preview(conn, oid2, src, name="JX260101002_合同", layout="contract")
    assert ok2 and finalize.unedited_assist_ids(conn, [oid2]) == set()
    assert got2["id"] in {c.human_id for c in contract_learn.candidates(conn)}
    # 外协单不收
    bad, why, none = finalize.finalize_preview(conn, oid, src, name="x", layout="outsource")
    assert not bad and none is None and "外协单" in why


# ---------------------------------------------------------------- 今天自动开过 / 设置

def test_seen_today_is_per_order_and_auto_open_setting_round_trips():
    from bll.order_assist import settings

    assert not settings.seen_today(4242)
    settings.mark_seen(4242)
    assert settings.seen_today(4242) and not settings.seen_today(4243)
    assert settings.auto_open() is True
    settings.save_auto_open(False)
    assert settings.auto_open() is False
    settings.save_auto_open(True)
    assert settings.auto_open() is True
