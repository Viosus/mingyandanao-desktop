"""录进 ERP 的三处（2026-12-13 用户：「在已制合同录入erp的时候系统并没有把产品名称自动翻译成正确录入格式。以及在录入erp界面的
项目里面无法新建项目。以及在erp里删除了订单以后订单文件夹的订单号和录入状态都没刷新。」）。

1. 产品名称写成 ERP 的写法再去对（`order_push._Namer` + `bll/erp_api/product_name.py`）；
2. 「录进 ERP」那一窗项目那一格永远能「新建项目」、名字能写（`order_push.Plan.new_project_wanted`、`erp_push_dialog`）；
3. ERP 里删了的单：待录入单退回、文件夹上的号拿掉（`bll/erp_api/gone.py`、`erp_entry.forget_numbers`、`activity/erp_gone_check.py`）。

假 ERP（`tests/erp_fake.py`）、临时 SQLite，零联网；本厂规则钉成空的（不读本机规则快照）。
"""

from __future__ import annotations

import copy
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll import erp_entry  # noqa: E402
from bll.erp_api import gone, order_push, product_name  # noqa: E402
from bll.erp_api.session import ErpError, ErpSession  # noqa: E402
from bll.store import db, order_ops  # noqa: E402
from bll.widgets import erp_text  # noqa: E402
from tests.erp_fake import FakeErp, URL  # noqa: E402
from tests.inbox_builders import add_file  # noqa: E402

PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "PackType": "不需包装", "MinMJ": 0.5},
                "delivery_fh": {"乙方送货": "送货", "甲方自提": "自提"}}}
CUSTOMER = "嘉林建设集团有限公司"
DRAFT = {
    "status": "pending", "layout": "contract", "customer": CUSTOMER, "customer_no": "",
    "project_name": "尊御府", "salesman": "翟某", "order_date": "2026-11-18", "delivery_date": "2026-11-25",
    "delivery_mode": "乙方送货", "requirements": ["磨边：精磨四边；"],
    "items": [{"glass_no": "A-1", "product_config": "６ｍｍ白玻", "width_mm": "1000", "height_mm": "2000", "qty": "1",
               "unit_price": "100"}],
}


@pytest.fixture(autouse=True)
def _no_factory_rules(monkeypatch):
    """本厂规则钉成空的：改写只照通用的那几样（补 mm、「钢」写「钢化」），不随这台电脑的规则快照变。"""
    monkeypatch.setattr(product_name, "program_rules", lambda: [])


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


def _draft(config: str, requirements=("磨边：精磨四边；",), **more) -> dict:
    items = [dict(DRAFT["items"][0], product_config=config)]
    return copy.deepcopy(dict(DRAFT, items=items, requirements=list(requirements), **more))


def _plan(fake: FakeErp, draft: dict):
    with _session(fake) as s:
        return order_push.make_plan(s, draft, prof=PROF)


# ---------------------------------------------------------------- 1. 产品名称

def test_a_customer_written_name_is_spelled_the_erp_way_and_matches_the_product():
    plan = _plan(FakeErp(), _draft("12超白双银Low-E钢+12Ar+12超白钢", requirements=["中空：黑色结构胶；"]))
    line = plan.lines[0]
    # 补 mm、「钢」写「钢化」；合同加工要求说了结构胶、ERP 里又正好有带「(结)」的那个产品：对上它
    assert line["product"] == "12mm超白双银Low-E钢化+12Ar(结)+12mm超白钢化"
    assert line["code"] == "12超白双银Low-E钢+12Ar+12超白钢"          # 原写法留着（录单窗「合同上的产品」、返利照它）
    assert not plan.problems()


def test_requirements_add_marks_only_when_erp_has_that_exact_product():
    plan = _plan(FakeErp(), _draft("12超白双银Low-E钢+12Ar+12超白钢"))
    line = plan.lines[0]
    # 加工要求没说结构胶：只换写法，不替员工添「(结)」；ERP 里没有这个产品，照旧摆候选、不录
    assert line["product"] == "12mm超白双银Low-E钢化+12Ar+12mm超白钢化"
    assert "(结)" not in line["product"] and line["code"] == "12超白双银Low-E钢+12Ar+12超白钢"
    assert any("在 ERP 里没对上" in p for p in plan.problems())


def test_a_name_that_already_matches_is_kept_as_written():
    plan = _plan(FakeErp(), _draft("8mm超白钢化"))
    line = plan.lines[0]
    assert line["product"] == "8mm超白钢化" and line["code"] == ""
    assert not plan.problems()


def test_a_name_with_a_layer_nobody_can_read_is_left_alone():
    plan = _plan(FakeErp(), _draft("19mm(C)G+9A+6"))
    line = plan.lines[0]
    assert line["product"] == "19mm(C)G+9A+6" and line["code"] == ""   # 认不出的一层：整串不改（不猜）


def test_spelled_only_changes_the_writing_never_the_numbers():
    got = product_name.spelled("8超白钢", "", [])
    assert got.plain == "8mm超白钢化" and got.readable
    odd = product_name.spelled("6C+9A+6C", "", [])
    assert not odd.readable                                            # 「6C」这种各家的记法：没有本厂写法就认不出
    assert product_name.spelled("", "", []).plain == ""


# ---------------------------------------------------------------- 2. 新建项目

def test_a_new_project_without_a_name_is_not_pushed_and_says_why():
    plan = _plan(FakeErp(), _draft("8mm超白钢化", project_name=""))
    order_push.choose_new_project(plan, "")
    assert plan.new_project_wanted and plan.new_project == ""
    assert "新建项目没填名称" in plan.problems()
    order_push.choose_new_project(plan, "  新楼  ")
    assert plan.new_project == "新楼" and "新建项目没填名称" not in plan.problems()
    order_push.choose_project(plan, None)
    assert not plan.new_project_wanted and plan.new_project == ""


def test_the_window_offers_a_new_project_even_when_the_contract_names_none(qapp):
    from ui.widgets.erp_push_dialog import ErpPushDialog

    fake = FakeErp()
    with _session(fake) as s:
        plan = order_push.make_plan(s, _draft("8mm超白钢化", project_name=""), prof=PROF)
        dlg = ErpPushDialog(plan, session=s, conn_factory=None)
        try:
            names = [dlg._project.itemText(i) for i in range(dlg._project.count())]
            assert erp_text.NEW_PROJECT in names
            assert dlg._new_project_name.isHidden()                    # 没挑新建：名字那一格藏着
            dlg._project.setCurrentIndex(names.index(erp_text.NEW_PROJECT))
            dlg._on_project(dlg._project.currentIndex())
            assert not dlg._new_project_name.isHidden() and plan.new_project_wanted
            assert "新建项目没填名称" in plan.problems()
            dlg._new_project_name.setText("滨海某楼")
            dlg._on_new_project_name()
            assert plan.new_project == "滨海某楼" and "新建项目没填名称" not in plan.problems()
        finally:
            dlg.deleteLater()


@pytest.fixture
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- 3. ERP 里删了的单

def _folder(path=":memory:"):
    conn = db.connect(str(path))
    oid, _ = order_ops.create_order(conn, customer=CUSTOMER, project_name="尊御府")
    fid = add_file(conn, oid, "已制合同.xlsx", doc_kind="contract_final")
    return conn, oid, fid


def _push(conn, oid, fid, fake: FakeErp, *, parts=None):
    erp_entry.save(conn, oid, _draft("８ｍｍ超白钢化", source_file="已制合同.xlsx"), file_id=fid)
    with _session(fake) as s:
        plan = order_push.make_plan(s, erp_entry.load(conn, oid, file_id=fid), prof=PROF)
        for i, p in enumerate(parts or ()):
            order_push.set_part(plan, i, str(p))
        if parts:
            erp_entry.save(conn, oid, plan.draft, file_id=fid)
        return order_push.push_for_order(conn, oid, s, plan, file_id=fid)


def _changes(conn, oid) -> list:
    return [dict(r) for r in conn.execute(
        "SELECT action, note FROM change_log WHERE order_id = ? ORDER BY id", (oid,))]


def test_an_order_deleted_in_erp_clears_the_number_and_the_entry_status():
    conn, oid, fid = _folder()
    fake = FakeErp()
    result, _said = _push(conn, oid, fid, fake)
    djno = result["djno"]
    assert order_ops.order_numbers(conn, oid) == [djno]
    assert erp_entry.load(conn, oid, file_id=fid)["status"] == "done"
    with _session(fake) as s:                                          # 还在：一个字不动
        assert gone.check_order(s, conn, oid) == ""
    assert order_ops.order_numbers(conn, oid) == [djno]
    fake.orders.pop(djno)                                              # 营运在 ERP 里把单删了
    with _session(fake) as s:
        said = gone.check_order(s, conn, oid)
    assert said == f"ERP 里已经没有 {djno} 这张单了，订单号与录入状态已清掉。"
    assert order_ops.order_numbers(conn, oid) == []
    values = erp_entry.load(conn, oid, file_id=fid)
    assert values["status"] == "pending" and "erp" not in values and not values.get("order_no")
    assert values["erp_gone"][-1]["numbers"] == [djno]
    assert any(gone.GONE_NOTE in (c.get("note") or "") for c in _changes(conn, oid))
    # 退回待录入之后照常能再录（不再说「已经录进 ERP 了」）
    erp_entry.save(conn, oid, _draft("８ｍｍ超白钢化", source_file="已制合同.xlsx"), file_id=fid)


def test_a_number_erp_gave_to_another_order_counts_as_gone():
    conn, oid, fid = _folder()
    fake = FakeErp()
    djno = _push(conn, oid, fid, fake)[0]["djno"]
    fake.reissue(djno)                                                 # 号还在，已经是别人的单
    with _session(fake) as s:
        said = gone.check_order(s, conn, oid)
    assert f"{djno}（这个号现在是 ERP 里的另一张单）" in said
    assert order_ops.order_numbers(conn, oid) == []


def test_a_split_order_only_drops_the_part_that_is_gone():
    conn, oid, fid = _folder()
    fake = FakeErp()
    draft = _draft("８ｍｍ超白钢化", source_file="已制合同.xlsx")
    draft["items"] = [dict(draft["items"][0], glass_no="A-1"), dict(draft["items"][0], glass_no="A-2")]
    erp_entry.save(conn, oid, draft, file_id=fid)
    with _session(fake) as s:
        plan = order_push.make_plan(s, erp_entry.load(conn, oid, file_id=fid), prof=PROF)
        order_push.set_part(plan, 0, "1")
        order_push.set_part(plan, 1, "2")
        erp_entry.save(conn, oid, plan.draft, file_id=fid)
        result, _said = order_push.push_for_order(conn, oid, s, plan, file_id=fid)
    first, second = [p["djno"] for p in result["parts"]]
    assert order_ops.order_numbers(conn, oid) == [first, second]
    fake.orders.pop(first)
    with _session(fake) as s:
        said = gone.check_order(s, conn, oid)
    assert first in said and second not in said
    assert order_ops.order_numbers(conn, oid) == [second]
    values = erp_entry.load(conn, oid, file_id=fid)
    assert values["status"] == "done" and values["order_no"] == second
    assert [p["djno"] for p in values["erp"]["parts"]] == [second]


def test_an_erp_error_changes_nothing():
    conn, oid, fid = _folder()
    fake = FakeErp()
    djno = _push(conn, oid, fid, fake)[0]["djno"]
    fake.orders.pop(djno)
    before = erp_entry.load(conn, oid, file_id=fid)

    class Broken:
        def get_json(self, *_a, **_k):
            raise ErpError("连不上 ERP。")

    with pytest.raises(ErpError):
        gone.check_order(Broken(), conn, oid)
    assert order_ops.order_numbers(conn, oid) == [djno]
    assert erp_entry.load(conn, oid, file_id=fid) == before


def test_a_number_a_person_typed_stays_on_the_folder():
    conn, oid, fid = _folder()
    fake = FakeErp()
    djno = _push(conn, oid, fid, fake)[0]["djno"]
    order_ops.set_order_numbers(conn, oid, [djno, "JX261201099"])     # 人手填的另一个号
    fake.orders.pop(djno)
    with _session(fake) as s:
        gone.check_order(s, conn, oid)
    assert order_ops.order_numbers(conn, oid) == ["JX261201099"]


def test_recorded_orders_reads_both_finished_and_half_done_entries():
    assert erp_entry.recorded_orders(None) == []
    done = {"status": "done", "order_no": "jx261201001", "erp": {"djno": "JX261201001", "djid": 5, "ctno": "00031"}}
    assert erp_entry.recorded_orders(done) == [{"djno": "JX261201001", "djid": 5, "ctno": "00031"}]
    half = {"status": "filled", "erp_state": {"djno": "JX261201002", "djid": 7, "parts": {
        "2": {"djno": "JX261201003", "djid": 8}}}}
    assert [r["djno"] for r in erp_entry.recorded_orders(half)] == ["JX261201002", "JX261201003"]


def test_the_background_check_runs_once_per_interval(monkeypatch):
    from activity import erp_gone_check

    calls = []
    monkeypatch.setattr(erp_gone_check, "AUTO", True)
    monkeypatch.setattr(erp_gone_check, "_LAST", {})
    monkeypatch.setattr(erp_gone_check, "usable", lambda: True)
    monkeypatch.setattr(erp_gone_check, "_every_s", lambda: 600.0)
    monkeypatch.setattr(erp_gone_check, "run", lambda page, oid, **_k: calls.append(oid))
    rows = [{"id": 1, "erp_nos": ["JX261201001"]}]
    erp_gone_check.schedule(None, 7, rows)
    erp_gone_check.schedule(None, 7, rows)                             # 十分钟里再进一次：不核
    erp_gone_check.schedule(None, 8, [{"id": 2, "erp_nos": []}])       # 没录过的：不核
    assert calls == [7]
    monkeypatch.setattr(erp_gone_check, "_every_s", lambda: 0.0)
    erp_gone_check.schedule(None, 9, rows)                             # 0 = 进文件夹不核
    assert calls == [7]


def test_the_background_check_clears_and_tells_the_open_folder(monkeypatch, tmp_path):
    from activity import erp_gone_check, upload_tasks
    from bll.erp_api import session as erp_session

    monkeypatch.setattr(upload_tasks, "SYNC", True)
    path = tmp_path / "gone.db"
    conn, oid, fid = _folder(path)
    fake = FakeErp()
    djno = _push(conn, oid, fid, fake)[0]["djno"]
    fake.orders.pop(djno)
    monkeypatch.setattr(erp_session, "open_session", lambda **_k: _session(fake))
    real_connect = db.connect
    monkeypatch.setattr(db, "connect", lambda *a, **k: real_connect(str(path)))   # 后台那一趟自己开一条、用完关掉

    class Hint:
        text = ""

        def setText(self, value):                                      # noqa: N802 - 照 QLabel
            Hint.text = value

    class Page:
        _hint = Hint()
        pushed = 0

        def current_order_id(self):
            return oid

        def after_erp_push(self):
            Page.pushed += 1

    got = []
    erp_gone_check.run(Page(), oid, then=lambda cleared, ok: got.append((cleared, ok)))
    assert got and got[0][1] is True and djno in got[0][0]
    assert Page.pushed == 1 and djno in Hint.text
    assert order_ops.order_numbers(conn, oid) == []


def test_variety_words_written_after_the_glass_go_into_every_pane_both_ways_round():
    """「6Low-E+12A+6中空钢化玻璃」（品种字样写在钢化程度前面，2026-12-13 统一拆层器认了）与「6+12A+6钢化中空玻璃」写成同一个样子：
    每一片补 mm、写钢化，最后那一片不再当成 6mm 的中空层；后面括着的色号整理照留在末尾，录 ERP 对产品时不带。"""
    from bll.formats import sheet_facts as sf

    assert sf.canonical_config("6+12A+6中空钢化玻璃")[0] == sf.canonical_config("6+12A+6钢化中空玻璃")[0] == "6mm钢化+12A+6mm钢化"
    assert sf.canonical_config("6Low-E+12A+6中空钢化玻璃(色号：灰)")[0] == "6mmLow-E钢化+12A+6mm钢化(色号：灰)"
    assert sf.category_temper("6+12A+6中空钢化玻璃") == "钢化"
    assert sf.category_note("6Low-E+12A+6中空钢化玻璃(色号：灰)") == "(色号：灰)"
    # 整串只有品种字样、只有一片的不动
    assert sf.canonical_config("6中空钢化玻璃")[0] == "6中空钢化玻璃"
    got = product_name.spelled("6Low-E+12A+6中空钢化玻璃(色号：灰)", rules=[])
    assert got.plain == got.marked == "6mmLow-E钢化+12A+6mm钢化" and got.readable
