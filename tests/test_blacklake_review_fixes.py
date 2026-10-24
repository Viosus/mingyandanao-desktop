"""照黑湖科技调研做的那一批，对抗式复核（2026-10-21）逮到的几处——每条一个回归用例，改法见各自模块。

- 合同草稿：人在 Excel 页改过的草稿后台重转不覆盖；重转没成不删上一份好草稿；一时的失败（取不回原件、模型调用中途出错）
  不记、下一次就再试；填不出这种才冷却 `retry_hours`；几份委外单时草稿与 DocPlan 一一对应；原件变了的草稿不给存进本单；
  存进本单没上成云不说「并上云」。
- 收件箱：同一份文件的两项连着双击，各停各的那一句（取件那一趟按（文件, 那一句）认）。
- 整理页队列：缺漏确认窗开着时另一条落地，不把「这一份是哪一条转出来的」冲掉。
- 编号对照图：人点「先不出」，临时 PDF 跟着删。
- 依据表：order_files 那一格写给模型的括号话不进表。
- 图纸清单那条线程能停（停的只是画编号对照图那一段）。
"""

from __future__ import annotations

import os
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QPushButton  # noqa: E402

from bll.formats import contract_draft as cd  # noqa: E402
from tests.inbox_builders import add_file  # noqa: E402
from tests.test_contract_draft import _order  # noqa: E402 - 订单号写在 orders.order_no（2026-10-23）
from tests.test_contract_draft_offscreen import page  # noqa: E402,F401 - 草稿那几条用资源页 + 一单齐了的单

_app = QApplication.instance() or QApplication([])


# ---------------------------------------------------------------- 合同草稿（业务层）

class _Plan:
    def __init__(self, tag="A", outsource_no="", asks=()):
        self.ok, self.note, self.asks, self.tag = True, "", list(asks), tag
        self.factory, self.remembered, self.title, self.outsource_no = {}, {}, "加工承揽合同", outsource_no


@pytest.fixture
def db(tmp_path, monkeypatch):
    from bll.store import db as db_mod

    path = str(tmp_path / "drafts_fix.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    conn = real(path)
    yield conn
    conn.close()


@pytest.fixture
def model(monkeypatch, tmp_path):
    from bll.ai import availability, file_tools
    from bll.formats import any_export

    calls = {"plan": 0, "plans": [_Plan()], "render_fail": set(), "fetch_ok": True, "plan_raise": False}
    src = tmp_path / "下单资料.xlsx"
    src.write_bytes(b"x")
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))

    def fetch(conn, ids, what=""):
        if not calls["fetch_ok"]:
            return None, "网断了，取不回原件。"
        return file_tools.Got([str(src)] * len(ids), ["资料"] * len(ids), []), ""

    def plan(paths, *, layout_key, should_stop=None, **_k):
        calls["plan"] += 1
        if calls["plan_raise"]:
            raise RuntimeError("模型一时连不上")
        return list(calls["plans"])

    def render(p, *, conn=None, out_path=None, filled=None):
        if p.tag in calls["render_fail"]:
            return "", "写这份合同的时候出错了。"
        Path(out_path).write_bytes(("xlsx-" + p.tag).encode())
        return str(out_path), "已出好"

    monkeypatch.setattr(file_tools, "_fetch", fetch)
    monkeypatch.setattr(any_export, "plan_docs_with_layout", plan)
    monkeypatch.setattr(any_export, "render_plan", render)
    return calls


def _now():
    return datetime(2026, 10, 21, 12, 0, 0)


def _edit(path: Path) -> None:
    path.write_bytes(b"HUMAN-EDITED")
    later = time.time() + 30
    os.utime(path, (later, later))


def test_an_edited_draft_is_not_overwritten_when_the_originals_change(db, model) -> None:
    oid = _order(db, "JX-E")
    add_file(db, oid, "资料.xlsx", created_at="2026-10-20 09:00:00")
    p = Path(cd.make(db, oid, now=_now()).meta["files"][0]["path"])
    _edit(p)
    add_file(db, oid, "补的截图.png", kind="png", created_at="2026-10-21 08:00:00")
    again = cd.make(db, oid, now=_now())
    assert p.read_bytes() == b"HUMAN-EDITED" and model["plan"] == 1 and again.status == "ready"
    # 人点「重新转」：照新原件转（那是人明说要的）
    assert cd.make(db, oid, now=_now(), force=True).status == "ready" and model["plan"] == 2


def test_a_transient_failure_keeps_the_good_draft_and_retries_next_time(db, model) -> None:
    oid = _order(db, "JX-F")
    add_file(db, oid, "资料.xlsx", created_at="2026-10-20 09:00:00")
    good = Path(cd.make(db, oid, now=_now()).meta["files"][0]["path"])
    add_file(db, oid, "补的截图.png", kind="png", created_at="2026-10-21 08:00:00")
    model["fetch_ok"] = False
    failed = cd.make(db, oid, now=_now())
    assert failed.status == "failed" and good.exists()
    assert [f["path"] for f in failed.meta["files"]] == [str(good)]     # 上一份照旧列着
    model["fetch_ok"] = True
    assert cd.make(db, oid, now=_now()).status == "ready" and model["plan"] == 2   # 网好了就再转


def test_a_model_error_midway_is_not_remembered(db, model) -> None:
    oid = _order(db, "JX-M")
    add_file(db, oid, "资料.xlsx", created_at="2026-10-20 09:00:00")
    model["plan_raise"] = True
    assert cd.make(db, oid, now=_now()).status == "failed"
    model["plan_raise"] = False
    assert cd.make(db, oid, now=_now()).status == "ready"


def test_a_real_failure_cools_down_then_retries(db, model) -> None:
    model["render_fail"] = {"A"}
    oid = _order(db, "JX-C")
    add_file(db, oid, "资料.xlsx", created_at="2026-10-20 09:00:00")
    assert cd.make(db, oid, now=_now()).status == "failed" and model["plan"] == 1
    assert cd.make(db, oid, now=_now() + timedelta(hours=1)).status == "failed" and model["plan"] == 1
    model["render_fail"] = set()
    hours = cd.DEFAULTS["retry_hours"]
    assert cd.make(db, oid, now=_now() + timedelta(hours=hours, minutes=1)).status == "ready"
    assert model["plan"] == 2


def test_plans_line_up_with_the_drafts_that_landed(db, model) -> None:
    from activity.contract_drafts import DraftBoard

    oid = _order(db, "JX-W")
    add_file(db, oid, "委外单.xlsx", created_at="2026-10-20 09:00:00")
    model["plans"] = [_Plan(tag="A", outsource_no="W1"), _Plan(tag="B", outsource_no="W2")]
    model["render_fail"] = {"A"}
    made = cd.make(db, oid, now=_now())
    files = made.meta["files"]
    assert [f["name"] for f in files] == ["合同草稿_JX-W_W2.xlsx"]
    board = DraftBoard()
    try:
        board._on_one(oid, made)                                           # noqa: SLF001
        assert board.plan_for(oid, files[0]["path"]).outsource_no == "W2"
    finally:
        board.deleteLater()


def test_is_stale_compares_the_originals() -> None:
    meta = {"files": [{"path": "x"}], "sources": [1, 2]}
    assert not cd.is_stale(meta, [2, 1]) and cd.is_stale(meta, [1, 2, 3])
    assert not cd.is_stale(meta, None) and not cd.is_stale({"files": [], "sources": [1]}, [9])


# ---------------------------------------------------------------- 合同草稿（页面）

def test_a_stale_draft_is_not_offered_for_saving(page) -> None:
    from bll.store import db

    page.refresh()
    page.enter_folder(page.oid)
    _app.processEvents()
    conn = db.connect()
    add_file(conn, page.oid, "改过的下单资料.xlsx", doc_kind="material_list")
    conn.close()
    page.refresh()
    _app.processEvents()
    st = page._draft_state(page.oid)                                        # noqa: SLF001
    assert st["stale"], st
    page._inbox_panel.show_draft(st)                                        # noqa: SLF001
    _app.processEvents()
    panel = page._inbox_panel                                               # noqa: SLF001
    assert not [w for w in panel.findChildren(QPushButton, "inboxDraftSave") if not w.isHidden()]
    assert "原件变了" in page._draft_save(st["files"][0]["path"])           # noqa: SLF001


def test_saving_without_cloud_does_not_claim_it_went_up(page, monkeypatch) -> None:
    from bll.store import blobs

    monkeypatch.setattr(blobs, "upload_file", lambda *a, **k: (None, "云存储没配"), raising=False)
    page.refresh()
    page.enter_folder(page.oid)
    _app.processEvents()
    said = page._draft_save(page.contract_drafts.state(page.oid)["files"][0]["path"])   # noqa: SLF001
    assert "并上云" not in said and "还没上云" in said, said


# ---------------------------------------------------------------- 收件箱：同一份文件的两项

def test_two_items_of_the_same_file_each_land_on_their_own_quote(monkeypatch) -> None:
    from activity import file_fetch
    from activity.orders_activity import OrdersActivity

    orders = OrdersActivity()                 # 建页不碰库；这一条只看交给取件那一趟的键
    try:
        keys = []
        monkeypatch.setattr(file_fetch, "fetch_then",
                            lambda owner, row, on_ready, **kw: keys.append(kw.get("key")) or "")
        orders._inbox_open_file(555, "客户名称那一句")                       # noqa: SLF001
        orders._inbox_open_file(555, "尺寸那一句")                           # noqa: SLF001
        assert len(keys) == 2 and keys[0] != keys[1]
    finally:
        orders.contract_drafts.shutdown()
        orders.inbox_board.shutdown()
        orders.deleteLater()


# ---------------------------------------------------------------- 整理页队列：落地那一条不被冲掉

def test_another_job_landing_during_the_missing_info_dialog_does_not_steal_the_product(monkeypatch, tmp_path) -> None:
    from activity import format_queue as fq
    from bll.formats import any_export
    from tests.test_format_queue_offscreen import (_FakeMissing, _drain, _fake_plans, _gated_content, _page,
                                                   _txt, _until)
    from ui.widgets import missing_info_dialog

    page = _page()
    gate, _calls = _gated_content(monkeypatch, tmp_path, page)
    _fake_plans(monkeypatch, tmp_path, page)
    page.open_path(str(_txt(tmp_path / "甲.txt")))
    assert page.choose_target("text", "ai_txt") == ""
    page._on_confirm()                                                      # noqa: SLF001
    assert page.choose_target("xlsx", "contract") == ""
    page._on_confirm()                                                      # noqa: SLF001
    gate.set()
    _drain(page)
    _first, contract = page._jobs                                           # noqa: SLF001
    assert contract.state == fq.AWAITING
    gate2 = threading.Event()
    page._test_gates.append(gate2)                                          # noqa: SLF001

    def export2(src, *, conn=None, progress=None, should_stop=None, fmt="xlsx", **kw):
        while not gate2.is_set():
            time.sleep(0.01)
        out = tmp_path / "第三条产物.xlsx"
        out.write_text("x", encoding="utf-8")
        return str(out), "第三条出好了。"

    monkeypatch.setattr(any_export, "export_content_as", export2)
    page._src_box.clear_files()                                             # noqa: SLF001
    page.open_path(str(_txt(tmp_path / "乙.txt")))
    assert page.choose_target("xlsx", "") == ""
    page._on_confirm()                                                      # noqa: SLF001
    third = page._jobs[-1]                                                  # noqa: SLF001
    page._exec_dialogs = True                                               # noqa: SLF001

    class _Modal(_FakeMissing):
        def exec(self):
            gate2.set()
            assert _until(lambda: third.state == fq.DONE, 10)
            return QDialog.DialogCode.Accepted

    monkeypatch.setattr(missing_info_dialog, "MissingInfoDialog", _Modal)
    page._on_queue_clicked(contract.seq)                                    # noqa: SLF001
    assert contract.state == fq.DONE
    row = next(r for r in page._product_rows if r["src_path"] == contract.products[0])   # noqa: SLF001
    assert row["job"] == contract.seq and [n for _p, n in row["sources"]] == ["甲.txt"]


# ---------------------------------------------------------------- 编号对照图：「先不出」删临时文件

def test_not_now_discards_the_temp_bubbles_pdf(monkeypatch) -> None:
    import tempfile

    from bll.formats import any_export
    from tests.test_format_queue_offscreen import _FakeMissing, _page
    from ui.widgets import missing_info_dialog

    fd, tmp = tempfile.mkstemp(prefix="编号对照_", suffix=".pdf")
    os.close(fd)
    plan = any_export.DocPlan(layout_key="contract", title="加工承揽合同", ok=True, asks=[("k0", "第 0 格", "")])
    plan.bubbles_pdf = tmp
    page = _page()
    page._exec_dialogs = True                                               # noqa: SLF001
    monkeypatch.setattr(_FakeMissing, "accept", False, raising=False)
    monkeypatch.setattr(missing_info_dialog, "MissingInfoDialog", _FakeMissing)
    try:
        _path, _said, ok = page._render_planned(plan, "")                    # noqa: SLF001
        assert not ok and not Path(tmp).exists()
    finally:
        if Path(tmp).exists():
            Path(tmp).unlink()


# ---------------------------------------------------------------- 依据表：写给模型的括号话

def test_the_evidence_sheet_drops_model_facing_location_words() -> None:
    import json

    from openpyxl import load_workbook

    from bll.ai import evidence_table as et

    result = json.dumps({"订单号": "JX260801001", "文件": [
        {"file_id": 1, "单据类型": "料单", "文件名": "a.xls", "在哪儿": "云端（读的时候自动取回）"},
        {"file_id": 2, "单据类型": "合同", "文件名": "b.pdf", "在哪儿": "本机缓存（马上能读）"}]}, ensure_ascii=False)
    msgs = [{"role": "user", "content": "这一单有哪些文件"},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "order_files", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": "c1", "content": result}]
    item = et.offer(msgs, user_text="这一单有哪些文件", final="有 2 份")
    texts = [str(c.value) for ws in load_workbook(item["path"]).worksheets
             for row in ws.iter_rows() for c in row if c.value]
    assert "云端" in texts and "本机缓存" in texts
    assert not [t for t in texts if "自动取回" in t or "马上能读" in t]


# ---------------------------------------------------------------- 图纸清单那条线程能停

def test_the_sheet_index_worker_passes_stop_and_progress(monkeypatch) -> None:
    from activity.format_activity import _SheetIndexWorker
    from bll.formats import drawing_sheets

    seen = {}

    def fake(path, *, conn=None, should_stop=None, progress=None, **kw):
        seen["stop"], seen["progress"] = should_stop, progress
        return "", "没读出来。"

    monkeypatch.setattr(drawing_sheets, "export_sheet_index_xlsx", fake)
    w = _SheetIndexWorker(["a.dxf"])
    try:
        assert w.keeps_file_on_stop
        w.request_stop()
        w.run()
        assert callable(seen["stop"]) and seen["stop"]() is True and callable(seen["progress"])
    finally:
        w.deleteLater()
