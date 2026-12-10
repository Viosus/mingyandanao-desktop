"""审单里逐片、逐层选钢化（2026-12-07 用户第 12 条，`bll/inbox/temper_pick`）。

用户原话：「在ai审单界面，每一片玻璃都应该能单独选择钢化类型，包括每一片玻璃里的不同片也有不同的钢化类型。
当然，肯定需要保留现在的一起选钢化类型的模式。」全部落在临时库，零联网、零模型。
"""

from __future__ import annotations

import pytest

from bll.formats.temper_said import apply_picks, retemper
from bll.inbox import actions, checklist, glass_spec, handoff, service, temper_pick, view
from bll.inbox.checklist import MANUAL, PARTIAL, RECEIVED, Evidence
from bll.inbox.config import inbox_settings
from bll.store import db
from tests.inbox_builders import add_file, add_material, add_order, item, new_db

TWO = "6mm钢化+12A+6mm钢化"            # 两片都写了钢化
BLANK = "8mm白玻+12A+8mm白玻"          # 一片都没写钢不钢


def _order(tmp_path, rows):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    fid = add_file(conn, oid, "料单.xls", doc_kind="material")
    add_material(conn, oid, fid, rows)
    conn.commit()
    return conn, oid


def _connect(tmp_path):
    return lambda: db.connect(tmp_path / "inbox.db")


def _gk(config):
    return temper_pick.group_key(config)


# ---------------------------------------------------------------- 一种玻璃几片钢化不一样：不再并成一种

def test_a_mixed_config_is_not_folded_into_one_option():
    settings = inbox_settings()
    specs = checklist.load_specs(settings)
    ev = Evidence("temper", "半钢+全钢", scope="6钢+12A+6半钢", lines=3)
    res = {r.spec.key: r for r in checklist.resolve(specs, [ev], {}, settings["synonyms"], settings["negations"])}
    temper = res["temper"]
    assert temper.values == ("全钢", "半钢")          # 拆开的选项，按问卷先后
    assert temper.value == "全钢+半钢（3 行）"
    assert view.choice_values(temper) == ()           # 一起选的下拉上不摆一个选项（摆一个就像整单都是它）
    # 原先「不钢化+全钢」按最长包含认成「不钢化」，马克跟着不问；现在照「有一片钢化」问马克
    ev2 = Evidence("temper", "不钢化+全钢", scope="6钢+12A+6不钢", lines=1)
    res2 = {r.spec.key: r for r in checklist.resolve(specs, [ev2], {}, settings["synonyms"], settings["negations"])}
    assert res2["temper"].values == ("全钢", "不钢化")
    assert res2["mark"].status != checklist.NOT_NEEDED


def test_a_part_of_a_mixed_config_does_not_conflict_with_the_whole_order_text():
    settings = inbox_settings()
    specs = checklist.load_specs(settings)
    evs = [Evidence("temper", "全钢+半钢", scope="A", lines=2), Evidence("temper", "钢化", source="合同 · 加工要求")]
    res = {r.spec.key: r for r in checklist.resolve(specs, evs, {}, settings["synonyms"], settings["negations"])}
    assert res["temper"].status == RECEIVED
    evs.append(Evidence("temper", "不钢化", source="聊天"))
    res = {r.spec.key: r for r in checklist.resolve(specs, evs, {}, settings["synonyms"], settings["negations"])}
    assert res["temper"].status == checklist.CONFLICT


# ---------------------------------------------------------------- 分组与先后

def test_groups_follow_the_configs_and_read_each_pane(tmp_path):
    conn, oid = _order(tmp_path, [(TWO, 1200, 800), (TWO, 1500, 900), (BLANK, 600, 400)])
    res = service.evaluate(conn, oid)
    st = res.temper
    assert [g.config for g in st.groups] == [TWO, BLANK]
    two = next(g for g in st.groups if g.key == _gk(TWO))
    assert [x.doc for x in two.layers] == ["全钢", "全钢"] and len(two.rows) == 2
    assert [x.name for x in two.layers] == ["第1片 6mm", "第2片 6mm"]
    assert [x.doc for x in next(g for g in st.groups if g.key == _gk(BLANK)).layers] == ["", ""]
    assert temper_pick.pickable(res)
    assert not st.picked


def test_a_row_beats_its_group_which_beats_the_all_at_once_answer():
    from bll.inbox.products import Piece

    pieces = [Piece(name=TWO, no="BL-1", width="1200", height="800", row=True),
              Piece(name=TWO, no="BL-2", width="1500", height="900", row=True)]
    gk = _gk(TWO)
    rk1 = temper_pick.row_key(gk, "BL-1", "1200", "800")
    rk2 = temper_pick.row_key(gk, "BL-2", "1500", "900")
    picks = {"groups": {gk: {"layers": ["", "半钢"]}}, "pieces": {rk1: {"layers": ["弯钢", ""]}}}
    st = temper_pick.prepare(pieces, picks, {"temper": {"mode": "fill", "value": "不钢化"}})
    assert st.by_group[gk] == ["不钢化", "半钢"]            # 第 1 片照一起选，第 2 片照组
    assert st.by_row[rk1] == ["弯钢", "半钢"]               # 第 1 片单行改过
    assert st.by_row[rk2] == ["不钢化", "半钢"]
    assert st.touched[gk] and st.resolved[gk] and st.picked
    # 没逐片选、也没一起选：照资料（每一片都有着落，可人没碰过）
    bare = temper_pick.prepare(pieces, {}, {})
    assert bare.by_row[rk1] == ["全钢", "全钢"] and bare.resolved[gk] and not bare.touched[gk] and not bare.picked


# ---------------------------------------------------------------- 「钢化」那一项

def test_old_all_at_once_answer_works_as_before(tmp_path):
    conn, oid = _order(tmp_path, [(BLANK, 600, 400)])
    shown = service.evaluate(conn, oid)
    assert item(shown, "temper").status == PARTIAL
    out = actions.write(oid, shown, "temper", "fill", "全钢", connect=_connect(tmp_path))
    temper = item(out.result, "temper")
    assert (temper.status, temper.values) == (MANUAL, ("全钢",))
    assert not out.result.temper.picked


def test_picking_every_group_counts_as_answered_by_hand(tmp_path):
    conn, oid = _order(tmp_path, [(TWO, 1200, 800), (BLANK, 600, 400)])
    shown = service.evaluate(conn, oid)
    out = actions.save_temper(oid, shown, {_gk(TWO): ["全钢", "半钢"], _gk(BLANK): ["不钢化", "不钢化"]}, {},
                              connect=_connect(tmp_path))
    assert out.ok and out.said == "已记下「钢化（逐片）」：改了 2 条"
    temper = item(out.result, "temper")
    assert temper.status == MANUAL
    assert set(temper.values) == {"全钢", "半钢", "不钢化"}
    assert "人工逐片选" in view.row_where(temper)
    # 马克照「有钢化的片」问，均质同理：跟着的几项条件判得出
    assert item(out.result, "mark").status != checklist.PENDING
    # 存着一行，记了一笔更改记录
    stored = temper_pick.load(conn, oid)
    assert stored["groups"][_gk(TWO)]["layers"] == ["全钢", "半钢"]
    log = conn.execute("SELECT field, new_value FROM change_log WHERE action = 'inbox_answer' ORDER BY id DESC").fetchone()
    assert log["field"] == "钢化（逐片）" and "第2片半钢" in log["new_value"]


def test_picking_only_some_groups_leaves_the_rest_to_the_files(tmp_path):
    conn, oid = _order(tmp_path, [(TWO, 1200, 800), (BLANK, 600, 400)])
    shown = service.evaluate(conn, oid)
    out = actions.save_temper(oid, shown, {_gk(TWO): ["全钢", "半钢"]}, {}, connect=_connect(tmp_path))
    temper = item(out.result, "temper")
    assert temper.status == PARTIAL                    # 8mm 那一种照旧没写钢不钢
    assert "全钢+半钢" in temper.value
    # 再把那一种也定了：人工答过
    out2 = actions.save_temper(oid, out.result, {_gk(BLANK): ["全钢", "全钢"]}, {}, connect=_connect(tmp_path))
    assert item(out2.result, "temper").status == MANUAL


def test_all_at_once_plus_one_group_override_is_not_a_conflict(tmp_path):
    conn, oid = _order(tmp_path, [(TWO, 1200, 800), (BLANK, 600, 400)])
    shown = service.evaluate(conn, oid)
    out = actions.write(oid, shown, "temper", "fill", "全钢", connect=_connect(tmp_path))
    out2 = actions.save_temper(oid, out.result, {_gk(BLANK): ["半钢", ""]}, {}, connect=_connect(tmp_path))
    temper = item(out2.result, "temper")
    assert temper.status == MANUAL
    assert set(temper.values) == {"全钢", "半钢"}


def test_a_single_row_override_and_saving_nothing_new(tmp_path):
    conn, oid = _order(tmp_path, [(TWO, 1200, 800), (TWO, 1500, 900)])
    shown = service.evaluate(conn, oid)
    rk = temper_pick.row_key(_gk(TWO), "BL-2", "1500", "900")
    out = actions.save_temper(oid, shown, {}, {rk: ["半钢", "半钢"]}, connect=_connect(tmp_path))
    assert out.ok
    st = out.result.temper
    assert st.by_row[rk] == ["半钢", "半钢"] and st.touched[_gk(TWO)]
    temper = item(out.result, "temper")
    assert temper.status == MANUAL and set(temper.values) == {"全钢", "半钢"}
    # 一样的再存一遍：没有改动，什么都不写
    again = actions.save_temper(oid, out.result, {}, {rk: ["半钢", "半钢"]}, connect=_connect(tmp_path))
    assert not again.ok and again.said == "「钢化（逐片）」没有改动"
    # 窗里没摆的键（别的单、改过名的）不收
    junk = actions.save_temper(oid, out.result, {"别的": ["全钢"]}, {}, connect=_connect(tmp_path))
    assert junk.said == "「钢化（逐片）」没有改动"


def test_picks_that_no_longer_match_are_said_not_dropped(tmp_path):
    conn, oid = _order(tmp_path, [(TWO, 1200, 800)])
    shown = service.evaluate(conn, oid)
    actions.save_temper(oid, shown, {_gk(TWO): ["全钢", "半钢"]}, {}, connect=_connect(tmp_path))
    # 资料变了：那一种配置改成了别的写法
    conn.execute("UPDATE material_lines SET product_config = ?", ("6mm半钢化+12A+6mm半钢化",))
    conn.commit()
    res = service.evaluate(conn, oid)
    assert any("逐片选的钢化有 1 条对不上这一单现在的玻璃" in n for n in res.notes)
    assert _gk(TWO) in temper_pick.load(conn, oid)["groups"]       # 没删


def test_one_pane_picked_and_the_other_unwritten_is_still_partial(tmp_path):
    conn, oid = _order(tmp_path, [(BLANK, 600, 400)])
    shown = service.evaluate(conn, oid)
    out = actions.save_temper(oid, shown, {_gk(BLANK): ["", "半钢"]}, {}, connect=_connect(tmp_path))
    temper = item(out.result, "temper")
    assert temper.status == PARTIAL and temper.value.startswith("半钢")
    assert "有几片没定钢不钢" in temper.note


def test_the_whole_order_text_seen_when_picking_does_not_conflict():
    from bll.inbox.products import Piece

    settings = inbox_settings()
    specs = checklist.load_specs(settings)
    spec = next(sp for sp in specs if sp.key == "temper")
    pieces = [Piece(name=BLANK, no="BL-1", width="600", height="400", row=True)]
    doc = [Evidence("temper", "没写", partial="1 行没写钢不钢", blank=True, scope=BLANK, lines=1),
           Evidence("temper", "钢化", source="合同 · 加工要求")]

    def judged(evs, seen):
        st = temper_pick.prepare(pieces, {"groups": {_gk(BLANK): {"layers": ["半钢", "半钢"]}}, "seen": seen}, {})
        got, answered = temper_pick.rewrite(evs, {}, st, spec=spec, synonyms=settings["synonyms"],
                                            negations=settings["negations"])
        items = checklist.resolve(specs, got, answered, settings["synonyms"], settings["negations"])
        temper_pick.mark_manual(items, st)
        return {r.spec.key: r for r in items}["temper"]

    # 选的那一刻合同上就写着「钢化」（记在 seen 里）：不和人选的「半钢」比，人工答过
    temper = judged(doc, ["全钢"])
    assert (temper.status, temper.values) == (MANUAL, ("半钢",))
    # 没见过（人选的时候还没有那份合同）：照常比，有冲突
    assert judged(doc, []).status == checklist.CONFLICT
    # 之后才来的说法照常比：聊天里说不钢化
    assert judged(doc + [Evidence("temper", "不钢化", source="聊天")], ["全钢"]).status == checklist.CONFLICT


# ---------------------------------------------------------------- 临时信息里那一段 → 合同产品名称

def test_notes_section_round_trips_and_retempers_contract_rows(tmp_path):
    conn, oid = _order(tmp_path, [(TWO, 1200, 800), (TWO, 1500, 900)])
    shown = service.evaluate(conn, oid)
    rk = temper_pick.row_key(_gk(TWO), "BL-2", "1500", "900")
    out = actions.save_temper(oid, shown, {_gk(TWO): ["全钢", "半钢"]}, {rk: ["弯钢", "半钢"]},
                              connect=_connect(tmp_path))
    block = handoff.notes_block(out.result)
    assert temper_pick.NOTES_HEAD in block
    assert f"{TWO}：第1片全钢，第2片半钢" in block
    assert "编号 BL-2 1500×900：第1片弯钢，第2片半钢" in block
    assert not any(line.startswith("钢化：") for line in block.splitlines())      # 笼统那一行不写
    parsed = temper_pick.parse_notes(block)
    assert parsed.groups == [(TWO, ["全钢", "半钢"])]
    assert parsed.rows == [("BL-2", "1500", "900", ["弯钢", "半钢"])]
    items = [{"product_config": "6mm超白钢化+12A+6mm超白钢化", "glass_no": "BL-1", "width_mm": 1200, "height_mm": 800},
             {"product_config": "6mm超白钢化+12A+6mm超白钢化", "glass_no": "BL-2/异形", "width_mm": 900,
              "height_mm": 1500}]
    touched, flags = apply_picks(items, block)
    assert touched == {0, 1} and not flags
    assert items[0]["product_config"] == "6mm超白钢化+12A+6mm超白半钢化"
    assert items[1]["product_config"] == "6mm超白弯钢化+12A+6mm超白半钢化"     # 宽高对调过照样认


def test_retemper_only_touches_the_temper_words():
    assert retemper("10mm超白镀膜(N9/TB)+12A+10mm超白", ["全钢", "半钢"]) == "10mm超白镀膜钢化(N9/TB)+12A+10mm超白半钢化"
    assert retemper("8mm超白半钢化+1.52PVB+8mm超白钢化", ["弯钢", "不钢化"]) == "8mm超白弯半钢化+1.52PVB+8mm超白"
    assert retemper("6mm超白钢化+12A+6mm超白钢化", ["全钢"]) == "6mm超白钢化+12A+6mm超白钢化"
    assert retemper("6mm超白钢化+12A+6mm超白钢化", ["全钢", "半钢", "全钢"]) is None
    assert retemper("6mm超白钢化", ["随便"]) is None


def test_a_group_line_with_two_matching_writings_is_ambiguous():
    block = "\n".join([temper_pick.NOTES_HEAD, "6钢+12A+6钢：第1片全钢，第2片半钢", "6超白+12A+6超白：第1片半钢，第2片半钢"])
    items = [{"product_config": "6mm钢化+12A+6mm钢化", "glass_no": "BL-1", "width_mm": 1, "height_mm": 1}]
    touched, _flags = apply_picks(items, block)
    assert not touched and items[0]["product_config"] == "6mm钢化+12A+6mm钢化"


# ---------------------------------------------------------------- 工艺审核

def test_review_judges_with_the_picked_tempers():
    from bll.inbox.products import Piece

    spec = glass_spec.read(TWO)
    flat = temper_pick.apply_to_spec(spec, ["不钢化", "弯钢"])
    assert [p.temper for p in flat.panes] == ["不钢化", "全钢"] and flat.panes[1].bend
    assert temper_pick.apply_to_spec(spec, ["全钢"]) is spec          # 片数对不上原样
    pieces = [Piece(name=TWO, no="BL-1", width="1200", height="800", row=True)]
    st = temper_pick.prepare(pieces, {"groups": {_gk(TWO): {"layers": ["半钢", ""]}}}, {})
    assert temper_pick.labels_for(st, pieces) == ["半钢", "全钢"]
    assert temper_pick.labels_for(temper_pick.prepare(pieces, {}, {}), pieces) is None


# ---------------------------------------------------------------- 页签数据（电脑版、网页版同一份）

def test_payload_marks_the_temper_row_and_dialog_data(tmp_path):
    conn, oid = _order(tmp_path, [(TWO, 1200, 800), (BLANK, 600, 400)])
    res = service.evaluate(conn, oid)
    rows = [r for g in view.payload(res)["groups"] for r in g.get("items") or []]
    temper = next(r for r in rows if r["key"] == "temper")
    assert temper["temper_pick"] == "逐片…"
    assert any(m["key"] == "temper" and m["label"] == "逐片…" for m in temper["menu"])
    assert all("temper_pick" not in r for r in rows if r["key"] != "temper")
    data = temper_pick.dialog_data(res.temper)
    assert [g["config"] for g in data["groups"]] == [TWO, BLANK]
    g = data["groups"][0]
    assert [x["doc"] for x in g["layers"]] == ["全钢", "全钢"] and g["picks"] == ["", ""]
    assert [r["label"] for r in g["rows"]] == ["BL-1 1200×800"]
    assert temper_pick.fallback_text("全钢", group=True) == "资料：全钢"
    assert temper_pick.fallback_text("", all_value="半钢", group=True) == "一起选：半钢"
    assert temper_pick.fallback_text("", group=False) == "同组：没写"


# ---------------------------------------------------------------- 电脑版那扇窗

def test_the_desktop_dialog_picks_by_group_and_by_row(qapp, tmp_path):
    from ui.widgets.inbox_panel import InboxPanel

    conn, oid = _order(tmp_path, [(TWO, 1200, 800), (TWO, 1500, 900)])
    res = service.evaluate(conn, oid)
    panel = InboxPanel()
    panel.exec_dialogs = False
    panel.show_result(res)
    from PySide6.QtWidgets import QPushButton

    btn = panel.findChild(QPushButton, "inboxTemperPick")
    assert btn is not None and btn.text() == "逐片…"
    got = []
    panel.temper_requested.connect(lambda g, p: got.append((g, p)))

    def hook(dlg):
        dlg._group_cells[_gk(TWO)].combos[1].setCurrentIndex(2)  # noqa: SLF001  第 2 片：半钢
        top = dlg._tree.topLevelItem(0)  # noqa: SLF001
        dlg._tree.expandItem(top)  # noqa: SLF001
        rk = temper_pick.row_key(_gk(TWO), "BL-2", "1500", "900")
        cell = dlg._row_cells[rk][1]  # noqa: SLF001
        assert cell.combos[1].itemText(0) == "同组：半钢"              # 组改了，行的「照上一级」跟着改字
        cell.combos[0].setCurrentIndex(3)                              # 第 1 片：弯钢
        dlg._save()  # noqa: SLF001

    panel.temper_hook = hook
    assert panel.pick_temper() == "save"
    groups, pieces = got[0]
    assert groups == {_gk(TWO): ["", "半钢"]}
    rk = temper_pick.row_key(_gk(TWO), "BL-2", "1500", "900")
    assert pieces[rk] == ["弯钢", ""]
    panel.deleteLater()


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])
