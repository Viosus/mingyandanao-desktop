"""订单助手：挂在项目里的一批（2026-12-14，`bll/order_assist/project_flow.py`）。

用户 2026-12-14：「按照A改，助手需要能帮助用户在项目的时间线里新加子项目并且进行文件加工。」文件加工三样：
加工图转本厂格式、提料单转本厂订单、加工图另出对外格式。锁的事：
- 挂进项目的批次文件夹不问三十一项清单：题只有 核这一批 → 定待定事项 → 文件加工 → 记发货 → 对账，最后一题在项目里新建一批；
  阶段条是那五格；
- 待定事项照 `bll/projects` 的判据出题（补单收不收钱、规格对不上、备料、下单日期），点了照 `project_tools.apply_batch /
  apply_lines` 写（同明言AI 的「改一批」「改一批的行」）；写过之后那一题不再出；
- 文件加工：CAD 加工图一份一题（对内 / 对外画过的不再摆那一个，画不了的不摆），没有 CAD 才认 PDF 加工图；
  有提料单、没存过本厂订单才问「转本厂订单」，预览填好了换成「存进本单」；
- 记发货：今天全部发了 / 「其他」写日子（写的不是日子照实说、不写）；发了货、出过对账单的月份不再问；
- 读不出、不在项目里照实说 / 照原先那一路。
零联网、零模型；临时库照 tests/test_project_folder.py 那一套现造提料单。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll import clock  # noqa: E402
from bll.ai import project_tools  # noqa: E402
from bll.formats import redraw  # noqa: E402
from bll.formats import redraw_detect as rd  # noqa: E402
from bll.order_assist import card as card_mod  # noqa: E402
from bll.order_assist import flow  # noqa: E402
from bll.order_assist import project_flow as pf  # noqa: E402
from bll.order_assist import text as T  # noqa: E402
from bll.order_assist.stage import FolderFacts  # noqa: E402
from bll.projects import store  # noqa: E402
from bll.store import order_ops  # noqa: E402
from tests.test_project_folder import L10_12_10, ROW_12, ROW_U, _package, env  # noqa: E402,F401


@pytest.fixture
def seeing(monkeypatch):
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: True)


@pytest.fixture
def can_add(monkeypatch):
    from bll.projects import timeline

    monkeypatch.setattr(timeline, "can_add", lambda ident=None: True)


def _batch(env, rows=(ROW_U, ROW_12), name="ZQWL-BLT509 2B#玻璃提料20251021", no="ZQWL-BLT509"):
    conn, tmp = env
    return conn, _package(conn, tmp, name, [(no, list(rows), {})])


def _qs(bf, proc=None, state=None):
    return pf.questions(bf, proc, state)


def _steps(qs) -> list[str]:
    return [q.step for q in qs]


# ================================================================ 读这一批、拼卡


def test_a_folder_outside_any_project_goes_the_old_way(env):
    conn, _tmp = env
    oid, _no = order_ops.create_order(conn, customer="某某建设装饰有限公司", project_name="散单")
    assert pf.load(conn, oid) is None


def test_a_batch_is_asked_in_five_steps_without_the_checklist(env, seeing, can_add):
    conn, oid = _batch(env)
    bf = pf.load(conn, oid)
    assert bf is not None and not bf.why and bf.project == "zq" and bf.project_name == "某某未来城"
    assert bf.lines == 2 and bf.money and bf.amount.startswith("金额 ")
    assert bf.order_date == "2025-10-21" and bf.date_from == "包名"
    qs = _qs(bf)
    assert qs[0].step == pf.STEP_CHECK and qs[0].title == T.Q_P_CHECK and "2 行" in qs[0].head
    assert {q.step for q in qs} <= {s for s, _n in pf.STEPS}, "没有三十一项清单那几步"
    assert not any(q.step in (flow.STEP_GAPS, flow.STEP_DECIDE, flow.STEP_CONTRACT, flow.STEP_ERP) for q in qs)
    assert qs[-1].step == pf.STEP_NEW and qs[-1].options[0].do == pf.DO_NEW
    assert qs[0].step_name == "核这一批" and qs[-1].step_name == T.P_NEW
    card = pf.build(bf, order_id=oid, project="zq", head="", proc=pf.Processing())
    assert card.steps == T.PROJECT_STEPS and card.project == "zq" and card.stage == pf.STAGE
    assert card.head == "某某建设装饰有限公司 · 某某未来城 · " + bf.label
    assert card.step == 0 and card.state_line == pf.summary(bf)
    env_part = card_mod.env_payload(card, bf)
    assert env_part["project"]["project"] == "zq" and env_part["project"]["batch"] == bf.label


def test_checked_is_remembered_until_the_numbers_change(env, seeing):
    conn, oid = _batch(env)
    bf = pf.load(conn, oid)
    q = _qs(bf)[0]
    plan = pf.answer_plan(q, "checked")
    assert plan["do"] == pf.DO_CHECKED
    state = flow.mark_done({}, q)
    assert _qs(bf, state=state)[0].step != pf.STEP_CHECK
    bf.lines = 3                                   # 这一批的数变了：再问一遍
    assert _qs(bf, state=state)[0].step == pf.STEP_CHECK


def test_loading_and_failure_are_said(env):
    card = pf.build(None, order_id=7, project="zq", head="甲 · 乙")
    assert card.state_line == T.P_LOADING and card.head == "甲 · 乙" and not _qs(None)
    bad = pf.BatchFacts(order_id=7, project="zq", why="项目存坏了。")
    card = pf.build(bad, order_id=7, project="zq")
    assert card.state_line == T.P_LOAD_FAILED.format(why="项目存坏了") and not _qs(bad)


# ================================================================ 定待定事项


def test_a_supplement_batch_asks_charge_and_writes_through_the_same_tool(env, seeing):
    conn, oid = _batch(env, rows=(ROW_12,), name="ZQWL-BLT321 补片20251219", no="ZQWL-BLT321")
    state, old = store.batch_of(conn, oid)
    state.category = "补单"
    store.save_batch(conn, state, old=old)
    bf = pf.load(conn, oid)
    assert bf.charge == "待定" and bf.amount == T.P_AMOUNT_PENDING
    q = next(q for q in _qs(bf) if q.item_key == "charge")
    assert q.step == pf.STEP_PENDING and q.title == T.Q_P_CHARGE.format(category="补单")
    assert [o.label for o in q.options] == [T.P_CHARGE_YES, T.P_CHARGE_NO]
    plan = pf.answer_plan(q, "no")
    assert plan["do"] == pf.DO_BATCH and plan["args"] == {"order_id": oid, "charge": "不收"}
    ok, said = project_tools.apply_batch(conn, plan["args"])
    assert ok and "不收" in said
    bf = pf.load(conn, oid)
    assert bf.amount == T.P_NO_CHARGE and not any(q.item_key == "charge" for q in _qs(bf))
    assert flow.answer_line(q, plan) == "收不收钱：不收"


def test_lines_off_the_ledger_ask_which_spec_and_can_be_left_out(env, seeing):
    row = {"glass": "BL08A-3", "w": 1500, "h": 2000, "theory": 2, "config": L10_12_10, "area_each": 3.0}
    conn, oid = _batch(env, rows=(row, ROW_12), name="ZQWL-BLT-101 20260413", no="ZQWL-BLT-101")
    bf = pf.load(conn, oid)
    q = next(q for q in _qs(bf) if q.item_key.startswith("spec:"))
    assert q.title == T.Q_P_SPEC_NONE.format(nos="BL08A-3") and q.other and q.head.startswith("10Low-E")
    assert [o.label for o in q.options] == [T.P_SKIP_LINES]
    # 「其他」写一个台账里没有的规格：照实说、不改
    plan = pf.answer_plan(q, flow.OTHER, "瞎写的规格")
    assert plan["do"] == pf.DO_LINES and plan["args"]["spec"] == "瞎写的规格"
    ok, said = project_tools.apply_lines(conn, plan["args"])
    assert not ok and "台账里没有规格" in said
    # 不算钱：这几行不算，那一题不再出
    ok, said = project_tools.apply_lines(conn, pf.answer_plan(q, "skip")["args"])
    assert ok, said
    assert not any(x.item_key.startswith("spec:") for x in _qs(pf.load(conn, oid)))


def test_a_missing_order_date_is_asked_and_a_wrong_day_is_said(env, seeing):
    conn, oid = _batch(env)
    bf = pf.load(conn, oid)
    bf.order_date = ""
    q = next(q for q in _qs(bf) if q.item_key == "order_date")
    assert q.other and q.item_kind == "date" and q.title == T.Q_P_DATE
    bad = pf.answer_plan(q, flow.OTHER, "下周")
    assert bad["do"] == pf.DO_BAD and bad["said"] == T.P_NOT_DATE.format(value="下周")
    good = pf.answer_plan(q, flow.OTHER, "2025/10/20")
    assert good["do"] == pf.DO_BATCH and good["args"] == {"order_id": oid, "order_date": "2025-10-20"}


# ================================================================ 文件加工


def _f(fid, name, kind=""):
    return {"id": fid, "file_name": name, "doc_kind": kind, "sha256": f"{fid:064d}"}


def test_cad_drawings_are_offered_inside_and_outside_until_drawn():
    files = [_f(1, "BL01加工图.dwg", "drawing"), _f(2, "BL01加工图.pdf", "drawing"),
             _f(3, "BL01加工图_转绘_20261214093000.dxf", "drawing"), _f(4, "提料单.xlsx", "glass_takeoff")]
    proc = pf.processing(files, can_in=True, can_out=True)
    assert [d.file_id for d in proc.drawings] == [1], "有 CAD 就只认 CAD；画出来的产物不算加工图"
    assert proc.drawings[0].made == ("in",) and proc.takeoff
    bf = pf.BatchFacts(order_id=9, project="zq", project_name="某某未来城", lines=1, area="1")
    [q] = [q for q in _qs(bf, proc) if q.step == pf.STEP_FILES]
    assert q.title == T.Q_P_DRAW.format(name="BL01加工图.dwg")
    assert [o.label for o in q.options] == [T.P_DRAW_OUT], "对内画过了，只摆对外"
    assert q.head == T.P_DRAW_DONE.format(names=T.P_DRAW_IN)
    plan = pf.answer_plan(q, "out")
    assert plan["do"] == pf.DO_DRAW and plan["args"] == {"file_id": 1, "which": "out"}
    assert plan["shown"] == f"{T.P_DRAW_OUT}「BL01加工图.dwg」"
    # 没配对外标准：画过对内就不再问
    assert not [q for q in _qs(bf, pf.processing(files, can_in=True, can_out=False)) if q.step == pf.STEP_FILES]
    # 没有 CAD 才认 PDF 的加工图
    only_pdf = pf.processing([_f(2, "BL01加工图.pdf", "drawing")], can_in=True)
    assert [d.file_id for d in only_pdf.drawings] == [2]


def _src(fid, path, sha):
    """资源页的文件行只有 `src_path`（压缩包里的相对路径），没有 `file_name`。"""
    return {"id": fid, "src_path": path, "doc_kind": "drawing", "sha256": sha}


def test_copies_of_one_drawing_are_asked_once():
    # 中融 BLT402～405 那一包：四个子目录各放一份同一张「玻璃加工图.dwg」（2026-12-14 真包回放查出来问了八题）
    files = [_src(i, f"ZQWL-BLT40{i}-提料单/玻璃加工图.dwg", "a" * 64) for i in (2, 3, 4, 5)]
    files.append(_src(9, "ZQWL-BLT402-提料单/2C#玻璃编号图.dwg", "b" * 64))
    proc = pf.processing(files, can_in=True)
    assert [(d.file_id, d.name) for d in proc.drawings] == [(2, "玻璃加工图.dwg"), (9, "2C#玻璃编号图.dwg")]
    # 画过其中一份就是画过这一张
    drawn = files + [{"id": 20, "file_name": f"玻璃加工图{redraw.DRAWN_MARK}20261214.dxf", "doc_kind": "converted"}]
    assert pf.processing(drawn, can_in=True).drawings[0].made == ("in",)
    assert rd.drawn_ids(drawn) == {2, 3, 4, 5}


def test_same_name_different_drawings_are_told_apart_by_their_folder():
    # BLT502～503：两个子目录各一份「玻璃加工图.dwg」，内容不一样
    a = _src(1, "ZQWL-BLT502-1A#塔楼样板/玻璃加工图.dwg", "a" * 64)
    b = _src(2, "ZQWL-BLT503-1A#塔楼弯弧/玻璃加工图.dwg", "b" * 64)
    proc = pf.processing([a, b], can_in=True)
    assert [d.name for d in proc.drawings] == ["ZQWL-BLT502-1A#塔楼样板-玻璃加工图.dwg",
                                               "ZQWL-BLT503-1A#塔楼弯弧-玻璃加工图.dwg"]
    # 画了 502 那一份，503 那一份照样问
    drawn = [a, b, {"id": 3, "file_name": f"ZQWL-BLT502-1A#塔楼样板-玻璃加工图{redraw.DRAWN_MARK}20261214.dxf"}]
    assert [d.made for d in pf.processing(drawn, can_in=True).drawings] == [("in",), ()]
    assert rd.drawn_ids(drawn) == {1}
    # 上一级目录也一样的，接文件编号
    c = _src(4, "x/同名/玻璃加工图.dwg", "c" * 64)
    d = _src(5, "y/同名/玻璃加工图.dwg", "d" * 64)
    assert [rd.source_name(f, [c, d]) for f in (c, d)] == ["玻璃加工图-4.dwg", "玻璃加工图-5.dwg"]
    # 文件夹里只有一份的，名字不动
    assert rd.source_name(a, [a]) == "玻璃加工图.dwg"


def test_takeoff_to_our_order_then_save_then_done():
    files = [_f(4, "ZQWL-BLT509.xlsx", "glass_takeoff")]
    bf = pf.BatchFacts(order_id=9, project="zq", lines=1, area="1")
    proc = pf.processing(files, order_title="订单", facts=FolderFacts(order_id=9))
    [q] = [q for q in _qs(bf, proc) if q.step == pf.STEP_FILES]
    assert q.title == T.Q_P_ORDER and q.options[0].do == pf.DO_ORDER_FILL
    filling = FolderFacts(order_id=9, preview_layout="order", draft="running")
    [q] = [q for q in _qs(bf, pf.processing(files, order_title="订单", facts=filling)) if q.step == pf.STEP_FILES]
    assert q.head == T.P_FILLING
    ready = FolderFacts(order_id=9, preview_layout="order", preview_ready=True, draft="ready",
                        final_name="单9_订单")
    [q] = [q for q in _qs(bf, pf.processing(files, order_title="订单", facts=ready)) if q.step == pf.STEP_FILES]
    assert q.title == T.Q_P_ORDER_SAVE.format(name="单9_订单")
    assert [o.do for o in q.options] == [pf.DO_ORDER_SAVE, pf.DO_ORDER_FILL]
    saved = files + [_f(5, "单9_订单.xlsx", "converted")]
    assert not [q for q in _qs(bf, pf.processing(saved, order_title="订单", facts=ready)) if q.step == pf.STEP_FILES]
    # 转不了（这家停用了订单那一种、看不了价）：不问
    assert not [q for q in _qs(bf, pf.processing(files, order_title="")) if q.step == pf.STEP_FILES]


# ================================================================ 记发货、对账、新建一批


def test_delivery_then_statement_then_no_more(env, seeing, can_add):
    conn, oid = _batch(env)
    bf = pf.load(conn, oid)
    q = next(q for q in _qs(bf) if q.step == pf.STEP_DELIVER)
    assert q.head == T.P_LEFT.format(n=2) and q.other
    today = pf.answer_plan(q, "today")
    assert today["args"] == {"order_id": oid, "delivered_on": clock.today_str()}
    plan = pf.answer_plan(q, flow.OTHER, "2025-10-28")
    assert plan["do"] == pf.DO_BATCH and plan["args"] == {"order_id": oid, "delivered_on": "2025-10-28"}
    ok, said = project_tools.apply_batch(conn, plan["args"])
    assert ok, said
    bf = pf.load(conn, oid)
    assert bf.undelivered == 0 and bf.months == ("2025-10",)
    assert not any(q.step == pf.STEP_DELIVER for q in _qs(bf))
    q = next(q for q in _qs(bf) if q.step == pf.STEP_STATEMENT)
    assert q.title == T.Q_P_STATEMENT.format(month="2025-10")
    path, said = project_tools.statement_file(conn, pf.answer_plan(q, "statement")["args"])
    assert path and Path(path).is_file(), said
    bf = pf.load(conn, oid)
    assert not any(q.step == pf.STEP_STATEMENT for q in _qs(bf)), "出过对账单的月份不再问"
    assert pf.step_index(_qs(bf, state=flow.mark_done({}, _qs(bf)[0]))) == len(T.PROJECT_STEPS)


def test_statement_needs_price_and_new_batch_needs_the_right(env, monkeypatch):
    from bll.projects import timeline

    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: False)
    monkeypatch.setattr(timeline, "can_add", lambda ident=None: False)
    conn, oid = _batch(env)
    project_tools.apply_batch(conn, {"order_id": oid, "delivered_on": "2025-10-28"})
    bf = pf.load(conn, oid)
    assert not bf.money and bf.amount == ""
    steps = _steps(_qs(bf))
    assert pf.STEP_STATEMENT not in steps and pf.STEP_NEW not in steps


def test_a_drawn_product_is_named_after_the_original_not_the_cache(monkeypatch, tmp_path):
    """资源页那一份文件行只有 `src_path`：自动制图取回来的是按内容指纹起名的缓存，产物要照原件的名字起，
    不然「画过没有」认不回原件（卡片右上角那颗与订单助手那一题都一直在）。"""
    from activity import redraw_folder
    from bll.store import blobs, db

    cached = tmp_path / ("ab" * 32 + ".dwg")
    cached.write_bytes(b"x")
    got = {}
    monkeypatch.setattr(db, "connect", lambda *a, **k: SimpleConn())
    monkeypatch.setattr(blobs, "materialize", lambda conn, row, **k: (str(cached), ""))
    monkeypatch.setattr(redraw, "plan_redraw", lambda src, **k: got.update(k) or redraw.RedrawPlan(ok=False, note="停"))
    row = {"id": 3, "src_path": "C:\\资料\\BL02加工图.dwg", "sha256": "ab" * 32}
    redraw_folder._fetch_and_plan(row, lambda: False, None, "out")              # noqa: SLF001
    assert got["name"] == "BL02加工图.dwg" and got["which"] == "out"
    # 文件夹里同名不同内容的：照 `source_name` 接上一级目录起名（与订单助手认「画过没有」同一份）
    redraw_folder._fetch_and_plan(row, lambda: False, None, "in", "BLT502-BL02加工图.dwg")  # noqa: SLF001
    assert got["name"] == "BLT502-BL02加工图.dwg"


class SimpleConn:
    def close(self) -> None:
        pass
