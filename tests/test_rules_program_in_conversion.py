# -*- coding: utf-8 -*-
"""程序执行的规则接进转格式（2026-10-09 规则中心第 ⑦ 件；用户拍板「缺省值这类由程序执行」）。

`tests/test_rules_program.py` 锁的是 `bll/rules/program.py` 自己；这里锁它和转格式那条路接上的几处：
- 规则中心里**已确认**的程序规则跟着本机快照走（快照多存了怎么执行、类型与参数），转格式只读快照也认得出；
- 装配把它分出来交给调用方（`Assembled.program_rules`），**它的正文不进提示词**；
- `ai_form.fill_doc_form`：原件与模型抄回来的都没写那一项，按本厂写法补进加工要求并点名；原件写了就不动；
- 「问人」那两种：只多一问（`FormResult.program_asks` → `any_export._plan_asks`，键带 `PROGRAM_ASK` 前缀、
  预填本厂写法的记进 `DocPlan.factory`），人在确认窗里填的由 `apply_answers` 写成加工要求的一行；
- 缺漏确认窗里那一行名字后面标「（本厂缺省）」——人改过就不标。
库是临时 SQLite、快照落在 conftest 的沙箱里，模型全是假的（`ai_form._ask` 打桩）。
"""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from bll.rules import program  # noqa: E402

GRIND = {"name": "磨边", "detect": ["磨"], "value": "精磨四边", "mode": "fill", "when": "always"}
MARK = {"name": "钢化标", "detect": ["CCC", "3C", "钢化标", "自带标"], "value": "打CCC+代码", "mode": "ask_prefilled",
        "when": "always"}
REQ = "1、钢化：白色釉料；\n2、夹层：PVB透明胶片；"
SOURCE = "加工承揽合同\n需方：某某门窗\n加工要求：钢化白色釉料，夹层PVB透明胶片。\n8mm超白钢化+1.52PVB+8mm超白钢化 1200×2400 2片"


@pytest.fixture
def conn(tmp_path, monkeypatch):
    from bll.store import db

    monkeypatch.setattr(caps, "_identity", lambda ident_=None: Identity("rev", "admin", "cloud", "jxqc"))
    monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: "rev")
    c = db.connect(tmp_path / "conv.db")
    yield c
    c.close()


def _program_rule(conn, params, *, layout="contract") -> str:
    """规则中心里交一条程序规则并确认、刷本机快照。回它的编号（`rule:N`）。"""
    from bll.knowledge import sources
    from bll.rules import store

    page = Page(slug="", title="x", body="y", kind="rule", feature="format", layout=layout)
    page.extra = {"enforce": "program", "type_code": "when_missing", "params": params}
    ok, said, ref = store.propose(conn, page)
    assert ok, said
    assert store.confirm(conn, [ref]).startswith("已确认 1 条")
    ok, said = sources.refresh_snapshot(conn, "rev")
    assert ok, said
    return f"rule:{store.get_version(conn, int(ref[4:])).rule_id}"


def _fake_reply(monkeypatch, requirements: str = REQ) -> None:
    from bll.formats import ai_form

    reply = {"customer": "某某门窗", "requirements": requirements,
             "items": [{"product_config": "8mm超白钢化+1.52PVB+8mm超白钢化", "width_mm": 1200, "height_mm": 2400,
                        "qty": 2}]}
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **_kw: (dict(reply), ""))


def _content(text: str = SOURCE):
    from bll.formats.content import Content

    return Content(path="合同.txt", kind="text", fmt="text", text=text, ok=True)


def test_a_confirmed_program_rule_rides_the_snapshot_and_stays_out_of_the_prompt(conn) -> None:
    from bll.knowledge.assemble import Context, assemble

    ref = _program_rule(conn, GRIND)
    got = assemble(Context(feature="format", layout="contract", owner="rev"))       # 不给库：转格式只读快照
    assert got.program_rules == [(ref, "when_missing", GRIND)]
    title, body = program.render("when_missing", GRIND)
    assert body not in got.text and title not in got.text, "程序执行的规则不发给模型"
    assert ref not in got.rules
    other = assemble(Context(feature="format", layout="statement", owner="rev"))
    assert other.program_rules == [], "版式对不上的不交"


def test_the_conversion_fills_what_the_original_left_out_and_says_so(conn, monkeypatch) -> None:
    from bll.formats import ai_form

    _program_rule(conn, GRIND)
    _fake_reply(monkeypatch)
    out = ai_form.fill_doc_form(_content(), "contract")
    req = out.data["requirements"]
    assert req.startswith(REQ + "\n3、磨边：精磨四边；"), req
    assert any("按本厂缺省补的" in f and "磨边（精磨四边）" in f for f in out.flags), out.flags
    assert out.program_asks == []


def test_nothing_is_added_when_the_original_says_it(conn, monkeypatch) -> None:
    from bll.formats import ai_form

    _program_rule(conn, GRIND)
    _fake_reply(monkeypatch)
    out = ai_form.fill_doc_form(_content(SOURCE + "\n粗磨边"), "contract")
    assert "精磨四边" not in out.data["requirements"], "原件写着别的磨边，补一个缺省值就是编数"
    assert not any("按本厂缺省补的" in f for f in out.flags)


def test_an_asking_rule_only_adds_a_question_and_the_answer_lands_as_a_line(conn, monkeypatch) -> None:
    from bll.formats import ai_form, any_export
    from bll.formats.excel_layouts import load_layout

    _program_rule(conn, MARK)
    _fake_reply(monkeypatch)
    out = ai_form.fill_doc_form(_content(), "contract")
    assert "CCC" not in out.data["requirements"], "问人的那两种不动正文"
    assert [(a.name, a.prefill) for a in out.program_asks] == [("钢化标", "打CCC+代码")]
    asks = any_export._plan_asks(out, load_layout("contract"))                    # noqa: SLF001
    assert (ai_form.PROGRAM_ASK + "钢化标", "钢化标", "打CCC+代码") in asks
    values, data, said = ai_form.apply_answers(out.values, out.data, {ai_form.PROGRAM_ASK + "钢化标": "打客户自带标"})
    assert data["requirements"].startswith(REQ + "\n3、钢化标：打客户自带标；"), data["requirements"]
    assert values["requirements"] == data["requirements"]
    assert any("钢化标（打客户自带标）" in s for s in said), said
    assert not any(k.startswith(ai_form.PROGRAM_ASK) for k in values), "问人那几格不当成模板上的格子"


def test_the_plan_remembers_which_asks_carry_the_factory_value(tmp_path, monkeypatch) -> None:
    from types import SimpleNamespace

    from bll.formats import ai_form, any_export
    from bll.formats.excel_layouts import load_layout

    form = SimpleNamespace(values={}, program_asks=[program.Ask("钢化标", "打CCC+代码", "rule:2"),
                                                    program.Ask("磨边", "", "rule:3")])
    asks = any_export._plan_asks(form, load_layout("contract"))                   # noqa: SLF001
    factory = {k: v for k, _label, v in asks if k.startswith(ai_form.PROGRAM_ASK) and v}
    assert factory == {ai_form.PROGRAM_ASK + "钢化标": "打CCC+代码"}, "空着问的那一种不算本厂缺省"


def test_the_missing_info_dialog_marks_the_factory_value_until_someone_changes_it() -> None:
    from PySide6.QtWidgets import QApplication, QLabel

    from bll.formats.ai_form import PROGRAM_ASK
    from ui.widgets.missing_info_dialog import FROM_FACTORY, MissingInfoDialog

    QApplication.instance() or QApplication([])
    key = PROGRAM_ASK + "钢化标"
    dlg = MissingInfoDialog("加工承揽合同", [(key, "钢化标", "打CCC+代码")], [], factory={key: "打CCC+代码"})
    try:
        names = [w.text() for w in dlg.findChildren(QLabel) if w.objectName() == "missingInfoField"]
        assert names == ["钢化标" + FROM_FACTORY], names
        assert dlg.filled() == {key: "打CCC+代码"}
    finally:
        dlg.deleteLater()
    dlg = MissingInfoDialog("加工承揽合同", [(key, "钢化标", "")], [], factory={key: "打CCC+代码"})
    try:
        names = [w.text() for w in dlg.findChildren(QLabel) if w.objectName() == "missingInfoField"]
        assert names == ["钢化标"], "预填的不是本厂那一份（空着问）就不标"
    finally:
        dlg.deleteLater()
