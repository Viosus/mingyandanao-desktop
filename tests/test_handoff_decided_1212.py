# -*- coding: utf-8 -*-
"""审单里人定的冲突值，整理转换照它（2026-12-12 用户第 2 条：「审单发现冲突的值，人在审单界面上挑对的那一个，整理功能转换时
要照人挑的那一个，不能把两份打架的文件一起交进去转错」）。

锁的：
- `bll/inbox/handoff`：人工填写、而文件 / 订单资料上另写着对不上的说法的那一项 = 人定的；另起一段「审单详情里人定的：」，
  一行「磨边：精磨四边（文件上另写着：粗磨四边）」，「否」「无」照写；这几项不再出现在放进框的那一段里；
  人填的和文件写的一样、可推断、只看证据认不出的老格子（单选题看 `seen`）各按各的判；
- 提示词：只有临时信息里有这一段时多一条规矩；**没有这一段时，填表 / 整理成文 / 整理成表 / 写法整理的提示词逐字节不变**
  （把「认这一段」那一判强行关掉，同一份内容出的提示词一个字节不差）；有这一段时差别只在多出来的那一条与那一句；
- 合同草稿记下填的那一刻审单详情里人答的（摘要），之后改过：预览那一格数据接「审单详情改过」，人打开 / 点「填写」时照现在的重填；
- 合同预览：人定的压过整理功能填的、表单预填的；人在预览上改的字照旧压过人定的；
- 整理页：人定的那一段不进框、转换时接在临时信息最后（框里放着文件、又是这一单时），「当前单」那一行摆名字。
库是临时 SQLite，不碰真数据盘，不调模型。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.ai import llm_client  # noqa: E402
from bll.inbox import answers, handoff, service  # noqa: E402
from bll.inbox.checklist import CONFIRMED, MANUAL, RECEIVED, Evidence, ItemResult, ItemSpec  # noqa: E402
from tests.inbox_builders import (add_contract, add_file, add_material, add_order, add_task_sheet, item,  # noqa: E402
                                  new_db)


@pytest.fixture(autouse=True)
def _no_model(monkeypatch):
    monkeypatch.setattr(llm_client, "chat", lambda *a, **k: pytest.fail("这里一次模型都不该叫"))


def _seed(conn, *, no="JX260814051") -> int:
    """一单：合同写「粗磨四边」、料单表尾写「精磨四边」（磨边有冲突）；合同还写「粘附框见图」（按提到推断出「是」）。"""
    oid = add_order(conn, order_no=no, customer="冠鲁", project="")
    cf = add_file(conn, oid, f"{no}合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, customer="山东冠鲁玻璃有限公司",
                 requirements="1、粗磨四边\n2、粘附框见图\n3、包装：铁架裸片")
    mf = add_file(conn, oid, f"{no}料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400)], notes=["精磨四边"])
    return oid


def _pick(conn, oid, key: str, value: str):
    """人在页签上选了一项：同 `actions.write` 那样把那一行此刻摆着的几种说法记进 `seen`。"""
    shown = service.evaluate(conn, oid, model_evidence=[], plant={})
    answers.fill(conn, oid, key, value, seen=item(shown, key).heard)
    return service.evaluate(conn, oid, model_evidence=[], plant={})


# ---------------------------------------------------------------- handoff：哪几项是人定的

def test_a_picked_conflict_moves_into_its_own_block(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = _seed(conn)
    before = service.evaluate(conn, oid, model_evidence=[], plant={})
    assert item(before, "edge").status == "conflict"
    assert handoff.decided_items(before) == [], "还没人定：冲突的那一项两段都不带"
    res = _pick(conn, oid, "edge", "精磨四边")
    assert item(res, "edge").status == MANUAL
    main, decided = handoff.blocks(res)
    assert decided.split("\n") == [handoff.DECIDED_HEAD, "磨边：精磨四边（文件上另写着：粗磨四边）"]
    assert "磨边" not in main and main.startswith(handoff.HEAD), "同一项不写两遍：只在人定的那一段"
    assert "包装：铁架裸片" in main
    assert handoff.notes_block(res) == main + "\n" + decided, "合同草稿、手机桥接拿去的照旧是一整段"


def test_a_no_answer_against_an_inferred_yes_is_written_out(tmp_path) -> None:
    """合同写「粘附框见图」→ 按提到推断「是」；人选「否」：这一段照写「否」（放进框的那一段照旧不带「否」）。
    人填了之后那条推断不再留在证据里，靠那一格记着的 `seen` 认得出文件上另写着什么。"""
    conn = new_db(tmp_path)
    oid = _seed(conn)
    res = _pick(conn, oid, "adhesive_frame", "否")
    assert item(res, "adhesive_frame").status == MANUAL
    assert handoff.decided_block(res) == "", "只看证据认不出（那条推断已经不在这一行上）"
    cells = answers.load(conn, oid)
    main, decided = handoff.blocks(res, cells=cells)
    assert "粘附框：否（文件上另写着：是）" in decided.split("\n")
    assert "粘附框" not in main
    one = next(d for d in handoff.decided_items(res, cells=cells) if d.key == "adhesive_frame")
    assert one.no and one.value == "否"
    # 从库里拿的那一份（整理页、网页版、合同草稿走它）带着 seen
    got_main, got_decided, _review, names = handoff.parts_for_order(conn, oid)
    assert got_main == main and got_decided == decided and names == ("粘附框",)
    assert handoff.decided_for_order(conn, oid) == decided
    assert handoff.for_order(conn, oid)[0] == main + "\n" + decided


def test_answers_that_agree_with_the_files_stay_ordinary(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = _seed(conn)
    res = _pick(conn, oid, "packaging", "铁架裸片")         # 合同上写的就是它
    main, decided = handoff.blocks(res, cells=answers.load(conn, oid))
    assert decided == "" and "包装：铁架裸片" in main


def test_only_manual_answers_count() -> None:
    spec = ItemSpec(key="delivery_address", no=1, label="送货地址", kind="text")
    file_ev = Evidence("delivery_address", "淄博市张店区", kind=RECEIVED, source="合同《a》")
    mine = Evidence("delivery_address", "济南市历下区", kind=MANUAL, source="人工")
    manual = ItemResult(spec, MANUAL, "济南市历下区", [file_ev, mine])
    got = handoff.decided_one(manual)
    assert got is not None and got.line() == "送货地址：济南市历下区（文件上另写着：淄博市张店区）"
    assert handoff.decided_one(ItemResult(spec, CONFIRMED, "淄博市张店区", [file_ev])) is None
    # 一边包含另一边算同一个意思（同 checklist 比冲突那一份）：不是人定的
    same = ItemResult(spec, MANUAL, "山东淄博市张店区", [file_ev, Evidence("delivery_address", "山东淄博市张店区",
                                                                         kind=MANUAL, source="人工")])
    assert handoff.decided_one(same) is None
    # 不带过去的那几项、附件类不算
    detail = ItemSpec(key="product_detail", no=2, label="产品明细", kind="text")
    assert handoff.decided_one(ItemResult(detail, MANUAL, "x", [Evidence("product_detail", "y", kind=RECEIVED),
                                                                Evidence("product_detail", "x", kind=MANUAL)])) is None


# ---------------------------------------------------------------- 提示词：没有这一段时逐字节不变

_ORIGINAL = "合同号 JX2026-001\n需方 甲公司\n订货时间 2026.09.16\n交货时间 9 月 30 日\n加工要求：1、粗磨四边\n"
_NOTES = "AI收件箱：\n客户名称：甲公司"
_DECIDED = f"{handoff.DECIDED_HEAD}\n磨边：精磨四边（文件上另写着：粗磨四边）"


def _answer() -> dict:
    return {"customer": "甲公司", "order_date": "2026.09.16", "delivery_date": "9 月 30 日",
            "requirements": "精磨四边",
            "items": [{"product_config": "6mm钢化", "glass_no": "BL-01", "height_mm": "1200", "width_mm": "800",
                       "qty": "4"}]}


def _fill_prompt(monkeypatch, content) -> str:
    from bll.formats import ai_form

    asked: list = []
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **_kw: (asked.append(prompt) or (_answer(), "")))
    form = ai_form.fill_doc_form(content, "contract")
    assert asked, form.note
    return asked[0]


def _convert_prompts(monkeypatch, content) -> list[str]:
    from bll.formats import ai_convert

    seen: list = []

    def fake(prompt, **_kw):
        seen.append(prompt)
        return {"doc_type": "整理结果", "fields": [], "tables": [{"title": "表", "headers": ["项"], "rows": [["x"]]}],
                "texts": []}, ""

    monkeypatch.setattr(ai_convert, "_ask_text", fake)
    ai_convert.to_document(content)
    ai_convert.to_table(content)
    return seen


def _forced_off(monkeypatch) -> None:
    """把「临时信息里有没有人定的那一段」那一判强行关掉（= 没有这个功能时的样子）。"""
    from bll.formats import ai_convert, content as content_mod

    monkeypatch.setattr(content_mod, "notes_decided", lambda _c: False)
    monkeypatch.setattr(ai_convert, "notes_decided", lambda _c: False)


def test_without_the_decided_block_every_prompt_is_byte_identical(tmp_path, monkeypatch) -> None:
    from bll.formats import ai_form, wording_pass
    from bll.formats.content import notes_decided, read_contents

    src = tmp_path / "甲合同.txt"
    src.write_text(_ORIGINAL, encoding="utf-8")
    plain = read_contents([src], notes=_NOTES)
    assert not notes_decided(plain)
    fill_on = _fill_prompt(monkeypatch, plain)
    conv_on = _convert_prompts(monkeypatch, plain)
    _forced_off(monkeypatch)
    assert _fill_prompt(monkeypatch, plain) == fill_on, "填表那一次一个字节不差"
    assert _convert_prompts(monkeypatch, plain) == conv_on, "整理成文 / 成表一个字节不差"
    assert ai_form._DECIDED_RULE not in fill_on and ai_form._TAIL_DECIDED not in fill_on   # noqa: SLF001
    # 那几块规矩、重述、写法整理的问法：不给「人定的」时与原来那几个常量一模一样
    assert ai_form.notes_rules() is ai_form._NOTES_RULES                                       # noqa: SLF001
    assert ai_form.notes_rules(by_program=True) is ai_form._NOTES_RULES_PROGRAM                 # noqa: SLF001
    assert ai_form.restate_tail({}, notes=True) == ai_form.restate_tail({}, notes=True, decided=False)
    assert ai_form._TAIL_DECIDED not in ai_form.restate_tail({}, notes=True)                   # noqa: SLF001
    args = ("磨边：粗磨四边", "", "1、粗磨四边", ["6mm钢化"], [])
    assert wording_pass._req_prompt(*args) == wording_pass._req_prompt(*args, decided="")      # noqa: SLF001
    assert wording_pass.decided_lines(_ORIGINAL + "\n" + _NOTES) == ""


def test_with_the_decided_block_only_the_extra_rule_is_added(tmp_path, monkeypatch) -> None:
    from bll.formats import ai_convert, ai_form, wording_pass
    from bll.formats.content import notes_decided, read_contents

    src = tmp_path / "甲合同.txt"
    src.write_text(_ORIGINAL, encoding="utf-8")
    both = read_contents([src], notes=_NOTES + "\n" + _DECIDED)
    assert notes_decided(both)
    assert not notes_decided(read_contents([src], notes=_NOTES)), "只认临时信息那一半"
    on = _fill_prompt(monkeypatch, both)
    conv = _convert_prompts(monkeypatch, both)
    _forced_off(monkeypatch)
    off = _fill_prompt(monkeypatch, both)
    assert ai_form._DECIDED_RULE in on and ai_form._TAIL_DECIDED in on                        # noqa: SLF001
    # 差别只在「再加两条」→「再加三条」、多出来那一条（编号接在临时信息那两条后面）与原文之后那一句
    stripped = on.replace(ai_form._NOTES_RULES_DECIDED[0], ai_form._NOTES_RULES[0])              # noqa: SLF001
    import re

    extra = re.findall(r"\n\d+\. " + re.escape(ai_form._DECIDED_RULE), stripped)              # noqa: SLF001
    assert len(extra) == 1
    stripped = stripped.replace(extra[0], "").replace("\n" + ai_form._TAIL_DECIDED, "")         # noqa: SLF001
    assert stripped == off
    assert all(ai_convert._DECIDED_HINT in p and ai_convert._DECIDED_TAIL in p for p in conv)  # noqa: SLF001
    # 写法整理那一次：摘出人定的那几行，交给模型照它写
    lines = wording_pass.decided_lines(both.text)
    assert lines == "磨边：精磨四边（文件上另写着：粗磨四边）"
    prompt = wording_pass._req_prompt("磨边：粗磨四边", "", "", ["6mm钢化"], [], decided=lines)  # noqa: SLF001
    assert "【审单详情里人定的（以它为准）】" in prompt and lines in prompt


def test_review_sees_the_same_precedence(tmp_path) -> None:
    """复查拿到的先后与填表那一次同一份（`ConversionContext.precedence_lines`）。"""
    from bll.formats import ai_form
    from bll.formats.content import read_contents
    from bll.formats.conversion_context import ConversionContext

    src = tmp_path / "甲合同.txt"
    src.write_text(_ORIGINAL, encoding="utf-8")
    both = read_contents([src], notes=_NOTES + "\n" + _DECIDED)
    assert ai_form._DECIDED_RULE in ConversionContext(both, "contract", beside_notes=True,             # noqa: SLF001
                                                      decided=True).precedence_lines()
    assert ai_form._DECIDED_RULE not in ConversionContext(both, "contract",                             # noqa: SLF001
                                                          beside_notes=True).precedence_lines()


# ---------------------------------------------------------------- 合同草稿：审单详情改过

def test_answers_digest_and_staleness(tmp_path) -> None:
    from bll.formats import contract_draft as cd

    conn = new_db(tmp_path)
    oid = _seed(conn)
    empty, newest = cd.answers_now(conn, oid)
    assert newest == ""
    _pick(conn, oid, "edge", "精磨四边")
    digest, newest = cd.answers_now(conn, oid)
    assert digest != empty and newest
    assert cd.answers_stale({"answers": empty, "made_at": "2026-01-01 00:00:00"}, digest, newest)
    assert not cd.answers_stale({"answers": digest, "made_at": "2026-01-01 00:00:00"}, digest, newest)
    # 不算缺 / 要问不改填出来的东西，不进摘要
    answers.waive(conn, oid, "film_type", "不要")
    assert cd.answers_now(conn, oid)[0] == digest
    # 老草稿没记摘要：看人答的最晚那一笔是不是比草稿晚
    assert cd.answers_stale({"made_at": "2026-01-01 00:00:00"}, digest, newest)
    assert not cd.answers_stale({"made_at": "2099-01-01 00:00:00"}, digest, newest)
    assert not cd.answers_stale({"made_at": "2026-01-01 00:00:00"}, empty, "")
    assert not cd.answers_stale(None, digest, newest)


def test_an_opened_draft_is_refilled_when_the_answers_changed(tmp_path, monkeypatch) -> None:
    from datetime import datetime

    from bll.ai import availability, file_tools
    from bll.formats import any_export
    from bll.formats import contract_draft as cd
    from bll.store import db as db_mod

    path = str(tmp_path / "drafts.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    conn = real(path)
    try:
        oid = _seed(conn)
        src = tmp_path / "下单资料.xlsx"
        src.write_bytes(b"x")
        calls = {"plan": 0}
        monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
        monkeypatch.setattr(file_tools, "_fetch", lambda c, ids, what="": (
            file_tools.Got([str(src)] * len(ids), ["资料"] * len(ids), []), ""))

        class _Plan:
            ok, note, asks, factory, remembered, title, outsource_no = True, "", [], {}, {}, "合同", ""

        def plan(paths, *, layout_key, should_stop=None, **_k):
            calls["plan"] += 1
            return [_Plan()]

        def render(p, *, conn=None, out_path=None, filled=None):
            Path(out_path).write_bytes(b"xlsx")
            return str(out_path), "已出好"

        monkeypatch.setattr(any_export, "plan_docs_with_layout", plan)
        monkeypatch.setattr(any_export, "render_plan", render)
        now = datetime(2026, 12, 12, 12, 0, 0)
        first = cd.make(conn, oid, now=now, opened=True)
        assert first.status == "ready" and first.meta.get("answers") and calls["plan"] == 1
        assert cd.make(conn, oid, now=now, opened=True).status == "ready" and calls["plan"] == 1, "没改过不再填"
        _pick(conn, oid, "edge", "精磨四边")
        cd.make(conn, oid, now=now)                                    # 后台那条路：只标、不为它花钱
        assert calls["plan"] == 1
        assert cd.answers_stale(cd.read_meta(oid), *cd.answers_now(conn, oid))
        again = cd.make(conn, oid, now=now, opened=True)               # 人打开 / 点「填写」：照现在的答案重填
        assert again.status == "ready" and calls["plan"] == 2
        assert not cd.answers_stale(cd.read_meta(oid), *cd.answers_now(conn, oid))
    finally:
        conn.close()


# ---------------------------------------------------------------- 合同预览：人定的压过整理功能填的

def test_decided_values_override_and_preview_edits_still_win(tmp_path, monkeypatch) -> None:
    from bll.inbox import doc_preview as dp

    hit = handoff.Decided(key="fly_edge", label="飞边", value="否", others=("是",), no=True)
    addr = handoff.Decided(key="delivery_address", label="送货地址", value="济南市历下区", others=("淄博市",))
    ride = handoff.Decided(key="transport", label="运输", value="客户自提", others=("我司送货",))
    res = type("R", (), {"items": []})()
    values = {"delivery_address": "淄博市（整理功能填的）", "fly_edge": "飞边见图纸", "delivery_mode": "乙方送货"}
    dp._inbox_values(res, values, {}, "contract",                                   # noqa: SLF001
                     decided={"fly_edge": hit, "delivery_address": addr, "transport": ride})
    assert values["delivery_address"] == "济南市历下区", "不论那一格空不空都换成人定的"
    assert values["fly_edge"] == "", "定的是「否」：那一格清空、不印"
    assert values["delivery_mode"] == "甲方自提"
    # 原文写了加工要求（整理功能写的那一整段）：下单信息那几格不摆，人定的也不硬塞进去
    values2 = {"requirements": "1、粗磨四边", "edge": ""}
    edge = handoff.Decided(key="edge", label="磨边", value="精磨四边", others=("粗磨四边",))
    dp._inbox_values(res, values2, {}, "contract", decided={"edge": edge})          # noqa: SLF001
    assert values2["edge"] == ""

    # 整条拼法：人在预览上改的字（交货方式那一格）照旧压过人定的
    from bll.store import db as db_mod

    path = str(tmp_path / "preview.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    conn = real(path)
    try:
        oid = add_order(conn, order_no="JX260814051", customer="山东冠鲁玻璃", project="冠鲁")
        monkeypatch.setattr(dp, "_decided_of", lambda *a, **k: {"transport": ride})
        _data, values3, _keys = dp.collect(conn, oid, "contract", inbox=res, edits={}, priced=True)
        assert values3["delivery_mode"] == "甲方自提"
        _data, values4, _keys = dp.collect(conn, oid, "contract", inbox=res, priced=True,
                                           edits={"fields": {"delivery_mode": "工厂装柜"}})
        assert values4["delivery_mode"] == "工厂装柜"
    finally:
        conn.close()


def test_the_preview_says_when_the_answers_changed_after_filling(tmp_path) -> None:
    from bll.formats import contract_draft as cd
    from bll.inbox import doc_preview as dp

    conn = new_db(tmp_path)
    oid = _seed(conn)
    digest, _newest = cd.answers_now(conn, oid)
    base = {"answers": digest, "made_at": "2026-12-12 10:00:00"}
    assert not dp._answers_changed(conn, oid, base)                                  # noqa: SLF001
    _pick(conn, oid, "edge", "精磨四边")
    assert dp._answers_changed(conn, oid, base)                                      # noqa: SLF001
    from bll.inbox import view

    assert view.draft_state_text({"status": "ready", "made_at": "2026-12-12 10:00:00", "files": [{}],
                                  "answers_stale": True}).endswith("，审单详情改过")


# ---------------------------------------------------------------- 整理页

_MADE: list = []


@pytest.fixture
def carry(monkeypatch):
    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    from activity import format_activity

    QApplication.instance() or QApplication([])
    monkeypatch.setattr(format_activity, "INBOX_CARRY", True)
    yield format_activity
    for w in _MADE:
        try:
            w.deleteLater()
        except RuntimeError:
            pass
    _MADE.clear()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_the_format_page_keeps_the_decided_block_out_of_the_box(carry, tmp_path) -> None:
    from bll.store import db

    conn = db.connect()
    try:
        oid = _seed(conn)
        _pick(conn, oid, "edge", "精磨四边")
    finally:
        conn.close()
    page = carry.FormatActivity()
    page._exec_dialogs = False                                     # noqa: SLF001
    _MADE.append(page)
    page.refresh()
    page.apply_params({"order_id": oid, "target": "xlsx", "option": "contract"})
    notes = page._src_box.notes_text()                             # noqa: SLF001
    assert notes.startswith(handoff.HEAD) and "磨边" not in notes and handoff.DECIDED_HEAD not in notes
    assert "审单详情里人定的：磨边" in page._ctx_label.text()       # noqa: SLF001
    assert page._notes_for_run() == notes.strip(), "框里还没有文件：人定的那一段不接"   # noqa: SLF001
    src = tmp_path / "下单资料.txt"
    src.write_text("加工要求：粗磨四边", encoding="utf-8")
    page.open_path(str(src))
    run = page._notes_for_run()                                     # noqa: SLF001
    assert run == notes.strip() + "\n" + handoff.DECIDED_HEAD + "\n磨边：精磨四边（文件上另写着：粗磨四边）"
    assert page._own_notes() == "", "人定的那一段不算人在框里写的字"     # noqa: SLF001
    page._ignore_notes_once = True                                   # noqa: SLF001 - 首页交接直接开跑的那一趟
    assert page._notes_for_run() == ""                              # noqa: SLF001
    page._ignore_notes_once = False                                  # noqa: SLF001
    # 资源页那一单又定了一项：整理页露着、当前单正是它时重取（没露着的等下一次进门）
    conn = db.connect()
    try:
        _pick(conn, oid, "adhesive_frame", "否")
    finally:
        conn.close()
    page.on_inbox_changed(oid)
    assert "粘附框" not in page._ctx_label.text(), "没露着：不取"   # noqa: SLF001
    page.show()
    page.on_inbox_changed(oid + 1)                                   # 别的单：不取
    assert "粘附框" not in page._ctx_label.text()                    # noqa: SLF001
    page.on_inbox_changed(oid)
    assert "审单详情里人定的：磨边、粘附框" in page._ctx_label.text()   # noqa: SLF001
    assert "粘附框：否（文件上另写着：是）" in page._notes_for_run()      # noqa: SLF001
    page.close()
