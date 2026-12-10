"""审单详情接进导出与整理（2026-12-02 用户：「系统性查找审单详情和几个导出功能和格式转化功能的交互问题，我怀疑它和录入erp的功能
根本就没有接通」）。录进 ERP 那一半在 `tests/test_erp_push_1202.py`；这里锁另外三处：

- 合同预览：审单详情里答的「运输」→ 合同的交货方式（原先那一格一直空着）；
- 合同预览让整理功能填的那一趟带上审单详情那一段当临时信息（整理页早就带，这一趟原先不带）；
- 资源页表单预填：库里、合同、客户资料都没预填出来的业务员、送货地址、需方电话、交货日期、交货方式用审单详情补。
"""

from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.inbox import doc_preview  # noqa: E402
from bll.inbox.checklist import MANUAL, RECEIVED, ItemResult, ItemSpec  # noqa: E402
from bll.store import db as db_mod  # noqa: E402


def test_the_transport_answer_becomes_the_delivery_mode() -> None:
    assert doc_preview.transport_mode("客户自提") == "甲方自提"
    assert doc_preview.transport_mode("我司送货（附位置）") == "乙方送货"
    assert doc_preview.transport_mode("我司送货") == "乙方送货"
    assert doc_preview.transport_mode("工厂装柜") == "工厂装柜"
    assert doc_preview.transport_mode("看情况") == ""
    assert doc_preview.transport_mode("") == ""


class _Res:
    def __init__(self, items):
        self.items = items


def _item(key, label, value, *, kind="text", options=(), status=RECEIVED):
    spec = ItemSpec(key=key, no=1, label=label, kind=kind, options=tuple(options))
    return ItemResult(spec, status, value, [], "", (value,))


def test_the_preview_fills_the_delivery_mode_from_the_inbox_only_when_blank() -> None:
    res = _Res([_item("transport", "运输", "客户自提", kind="choice",
                      options=("客户自提", "我司送货（附位置）", "工厂装柜"), status=MANUAL),
                _item("salesman", "业务员姓名", "邱某", status=MANUAL)])
    values: dict = {}
    doc_preview._inbox_values(res, values, {}, "contract")
    assert values["delivery_mode"] == "甲方自提"
    assert values["salesman"] == "邱某"
    values = {"delivery_mode": "乙方送货"}
    doc_preview._inbox_values(res, values, {}, "contract")
    assert values["delivery_mode"] == "乙方送货"                      # 表单上已有的不动


# ---------------------------------------------------------------- 合同预览填表带审单详情

@pytest.fixture
def db(tmp_path, monkeypatch):
    path = str(tmp_path / "wiring.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    conn = real(path)
    yield conn
    conn.close()


def _order(conn, no="JX261202001") -> int:
    cur = conn.execute("INSERT INTO orders(order_no, customer, project_name, order_date) VALUES(?,?,?,?)",
                       (no, "河北某某门窗工程有限公司", "某某项目", "2026-12-01"))
    conn.commit()
    return int(cur.lastrowid)


class _Plan:
    def __init__(self):
        self.ok, self.note, self.asks = True, "", []
        self.factory, self.remembered, self.title, self.outsource_no = {}, {}, "加工承揽合同", ""


def test_the_preview_fill_hands_the_inbox_notes_to_the_format_tool(db, monkeypatch, tmp_path) -> None:
    from bll.ai import availability, file_tools
    from bll.formats import any_export
    from bll.formats import contract_draft as cd
    from tests.inbox_builders import add_file

    seen: dict = {}
    src = tmp_path / "下单资料.xlsx"
    src.write_bytes(b"x")
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    monkeypatch.setattr(file_tools, "_fetch",
                        lambda conn, ids, what="": (file_tools.Got([str(src)] * len(ids), ["资料"] * len(ids), []), ""))

    def plan(paths, *, layout_key, should_stop=None, **k):
        seen["notes"] = k.get("notes")
        return [_Plan()]

    def render(p, *, conn=None, out_path=None, filled=None):
        Path(out_path).write_bytes(b"xlsx")
        return str(out_path), "已出好"

    monkeypatch.setattr(any_export, "plan_docs_with_layout", plan)
    monkeypatch.setattr(any_export, "render_plan", render)
    monkeypatch.setattr(cd, "INBOX_NOTES", True)
    from bll.inbox import handoff

    monkeypatch.setattr(handoff, "for_order", lambda conn, oid: ("AI收件箱：\n业务员姓名：邱某", ""))
    oid = _order(db)
    add_file(db, oid, "下单资料.xlsx", doc_kind="material_list", created_at="2026-12-01 09:00:00")
    made = cd.make(db, oid, now=datetime(2026, 12, 2, 12, 0, 0), opened=True)
    assert made.status == "ready"
    assert seen["notes"] == "AI收件箱：\n业务员姓名：邱某"
    # 审单详情读不出：只是少一段，照原件填
    def boom(conn, oid):
        raise RuntimeError("读坏了")

    monkeypatch.setattr(handoff, "for_order", boom)
    assert cd.inbox_notes(db, oid) == ""
    monkeypatch.setattr(cd, "INBOX_NOTES", False)
    monkeypatch.setattr(handoff, "for_order", lambda conn, oid: ("AI收件箱：\n业务员姓名：邱某", ""))
    assert cd.inbox_notes(db, oid) == ""


# ---------------------------------------------------------------- 资源页表单预填

def test_blank_form_fields_are_filled_from_the_inbox(db, monkeypatch) -> None:
    from bll import forms
    from bll.inbox import order_values as ov

    db.execute("INSERT INTO orders(order_no, customer, project_name, order_date, delivery_date) VALUES(?,?,?,?,?)",
               ("JX261202002", "河北某某门窗工程有限公司", "某某项目", "2026-12-01", "2026-12-20"))
    db.commit()
    oid = int(db.execute("SELECT MAX(id) FROM orders").fetchone()[0])
    got = {"salesman": ("邱某", ov.SOURCE), "delivery_address": ("河北省沧州市运河区某某路 18 号", ov.SOURCE),
           "contact_phone": ("张总 13800000000", ov.SOURCE), "delivery_date": ("2026-12-25", ov.SOURCE),
           "transport": ("客户自提", ov.SOURCE)}
    monkeypatch.setattr(ov, "order_values", lambda conn, oid, keys=None, **k: {
        key: v for key, v in got.items() if not keys or key in keys})
    spec = forms.load_form_spec("contract", conn=db, order_id=oid)
    fields = {f.key: f for g in spec.groups for f in g.fields}
    assert fields["delivery_address"].value == "河北省沧州市运河区某某路 18 号"
    assert fields["delivery_address"].prefilled and not fields["delivery_address"].missing_reason
    assert fields["customer_tel"].value == "13800000000"                # 只要号码
    assert fields["delivery_mode"].value == "甲方自提"
    assert fields["delivery_date"].value == "2026-12-20"                # 库里有的照库里，不拿审单详情盖
    order = forms.load_form_spec("order", conn=db, order_id=oid)
    salesman = {f.key: f for g in order.groups for f in g.fields}.get("salesman")
    assert salesman is not None
    assert salesman.value == "邱某"
