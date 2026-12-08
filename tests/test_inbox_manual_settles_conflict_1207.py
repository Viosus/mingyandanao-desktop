"""审单详情：人看着文件上的说法定下的答案，那几种说法不再和他比冲突（2026-12-07）。

用户报：订单图纸上画着附框、实际不用粘，「粘附框」那一行下拉里选「否」选不上（选「是」就选上了）；「磨边」选不上「精磨四边」。
查实是判法：人填的答案原先「与文件对不上照样判冲突」，于是选了「否」那一行照旧是有冲突、下拉上什么都不摆、「粘附框图纸」照旧
要人交——看着就是没选上。现在页签上填一格时把那一行文件上写着的几种值记进那一格（`seen`），那几种不再和他比；
他填了之后才来的新说法照旧比。全部落在临时库，零联网、零模型。
"""

from __future__ import annotations

from bll.inbox import actions, answers, checklist, service
from bll.inbox.checklist import CONFLICT, MANUAL, NOT_NEEDED, RECEIVED, Evidence
from bll.inbox.config import inbox_settings
from bll.store import db
from tests.inbox_builders import add_contract, add_file, add_order, item, new_db


def _resolve(evs, answers_=None) -> dict:
    settings = inbox_settings()
    res = checklist.resolve(checklist.load_specs(settings), evs, answers_ or {}, settings["synonyms"],
                            settings["negations"])
    return {r.spec.key: r for r in res}


def _frame_from_pdf():
    return [Evidence(key="adhesive_frame", value="是（附图纸）", kind=RECEIVED, source="图纸 PDF")]


def test_an_answer_given_against_what_the_files_say_settles_the_row():
    before = _resolve(_frame_from_pdf())
    assert before["adhesive_frame"].heard == ("是（附图纸）",)
    # 老格子（没记 seen）：照旧是有冲突，再选一次才记上
    old = _resolve(_frame_from_pdf(), {"adhesive_frame": {"mode": "fill", "value": "否"}})
    assert old["adhesive_frame"].status == CONFLICT
    # 记着人当时看到的那几种说法：他的「否」作数，下拉上摆着「否」，粘附框图纸不再要
    got = _resolve(_frame_from_pdf(),
                   {"adhesive_frame": {"mode": "fill", "value": "否", "seen": ["是（附图纸）"]}})
    row = got["adhesive_frame"]
    assert (row.status, row.value, row.values) == (MANUAL, "否", ("否",))
    assert any(e.source == "图纸 PDF" for e in row.evidences)        # 文件上写的照旧在「从哪来」里
    assert got["adhesive_frame_drawing"].status == NOT_NEEDED


def test_a_new_statement_that_comes_after_the_answer_is_still_a_conflict():
    xls = Evidence(key="edge", value="粗磨四边", kind=RECEIVED, source="料单")
    pdf = Evidence(key="edge", value="精磨四边", kind=RECEIVED, source="合同 PDF")
    picked = {"mode": "fill", "value": "精磨四边", "seen": ["粗磨四边", "精磨四边"]}
    assert _resolve([xls, pdf], {"edge": picked})["edge"].status == MANUAL
    # 人填的时候只有那份 PDF，料单是后来才放进来的：料单的「粗磨四边」没见过，照旧判冲突
    later = {"mode": "fill", "value": "精磨四边", "seen": ["精磨四边"]}
    assert _resolve([xls, pdf], {"edge": later})["edge"].status == CONFLICT


def test_picking_on_the_page_records_what_the_row_showed(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    fid = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, fid, requirements="1、粗磨四边\n2、粘附框见图")
    conn.commit()
    shown = service.evaluate(conn, oid)
    assert item(shown, "adhesive_frame").values == ("是（附图纸）",)

    def connect():
        return db.connect(tmp_path / "inbox.db")

    out = actions.write(oid, shown, "adhesive_frame", "fill", "否", connect=connect)
    assert out.ok and out.said == "已记下「粘附框」：否"
    assert answers.load(conn, oid)["adhesive_frame"]["seen"] == ["是（附图纸）"]
    assert item(out.result, "adhesive_frame").status == MANUAL
    assert item(out.result, "adhesive_frame_drawing").status == NOT_NEEDED
    # 磨边：文件写「粗磨四边」，人选「精磨四边」（「是」那扇小窗那条路一样记）
    out2 = actions.fill_many(oid, out.result, {"edge": ("精磨四边", "")}, connect=connect)
    assert out2.ok
    edge = item(out2.result, "edge")
    assert (edge.status, edge.value) == (MANUAL, "精磨四边")
