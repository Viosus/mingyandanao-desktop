# -*- coding: utf-8 -*-
"""AI 收件箱读到的资料带进整理页「临时信息」；工艺审核的结论摆得出来（2026-10-20）。

用户原话：「现在ai收件箱读出来的资料没有自动带入到整理界面，需要带。现在工艺审查的结果并没有显示，需显示。」

锁的：
- `bll/inbox/handoff`：只带有着落的项（已收到 / 人工填写 / 已确认）；可推断、有冲突、没收到不带；产品明细、尺寸、
  附件类、返利不带；订单信息那几格（人建单时敲的客户简称）不带；按玻璃配置推出来的不带；问卷选项后面那半句
  「（附位置）」去掉、「其他」不带；人填的照带；第一行是名字、不带订单号（任何号都不带）；
- 工艺审核：顶上那一句与卡片悬停写着它；有产品、没有一行带尺寸时照实说「没有逐片尺寸」；页签里那一组排在最上面，
  按结论分几组，外协 / 要确认展开、能做收着；
- 整理页：当前单一换就把那一段放进临时信息（框空着整段放、人写过字摆在前面）；换一单换掉、人动过就不碰、
  没有当前单了拿掉；「当前单」那一行接上工艺审核；「临时信息这一次没用上」只为人自己写的字说。
库是临时 SQLite（conftest 的沙箱），不碰真数据盘，不调模型。
"""

from __future__ import annotations

import json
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
from bll.inbox import process_review as pr  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order, item, new_db  # noqa: E402


@pytest.fixture(autouse=True)
def _no_model(monkeypatch):
    monkeypatch.setattr(llm_client, "chat", lambda *a, **k: pytest.fail("这里一次模型都不该叫"))


def _seed(conn, *, customer_short="冠鲁", full="山东冠鲁玻璃有限公司", no="JX260814051") -> int:
    """一单：订单上是客户简称；合同上是需方全称与加工要求；料单两种配置（钢化、中空都只写在配置里）。"""
    oid = add_order(conn, order_no=no, customer=customer_short, project="")
    cf = add_file(conn, oid, f"{no}合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, customer=full, requirements="1、精磨四边\n2、包装：铁架裸片")
    mf = add_file(conn, oid, f"{no}料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400), ("8钢", 900, 1800)])
    return oid


# ---------------------------------------------------------------- 带什么

def test_block_carries_what_was_read_from_files_and_typed_by_people(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = _seed(conn)
    answers.fill(conn, oid, "transport", "我司送货（附位置）")
    answers.fill(conn, oid, "delivery_address", "淄博市张店区")
    res = service.evaluate(conn, oid, model_evidence=[], plant={})
    block = handoff.notes_block(res)
    lines = block.split("\n")
    assert lines[0] == handoff.HEAD == "AI收件箱："
    assert "客户名称：山东冠鲁玻璃有限公司" in lines, "合同上的需方全称；订单上的简称不带"
    assert not any(ln.endswith("：冠鲁") for ln in lines)
    assert "磨边：精磨四边" in lines and "包装：铁架裸片" in lines
    assert "运输：我司送货" in lines, "人填的照带，问卷选项后面「（附位置）」去掉"
    assert "送货地址：淄博市张店区" in lines
    assert "JX260814051" not in block, "不带订单号（会被当成原文里写着的号印到合同上）"
    # 按玻璃配置推出来的不带（「6钢+12A+6钢」→ 加工中空、钢化全钢）；产品明细 / 尺寸（计数）不带
    labels = {ln.split("：", 1)[0] for ln in lines[1:]}
    assert not labels & {"加工", "钢化", "产品明细", "尺寸", "是否有返利"}
    # 可推断的不带（12A → 不充气是按规则推的）
    assert item(res, "gas").status == "inferred" and "充气" not in labels


def test_block_skips_unsettled_vague_and_conflicting_items(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = _seed(conn)
    answers.fill(conn, oid, "sealant", "其他")
    # 两份合同写的需方不一样：有冲突，哪个对要人定，不带
    cf2 = add_file(conn, oid, "第二份合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf2, customer="河北别家玻璃有限公司")
    res = service.evaluate(conn, oid, model_evidence=[], plant={})
    assert item(res, "customer").status == "conflict"
    block = handoff.notes_block(res)
    assert "客户名称" not in block and "封胶" not in block
    assert handoff.notes_block(None) == ""


def test_item_value_writes_each_config_when_values_differ() -> None:
    from bll.inbox.checklist import Evidence, ItemResult, ItemSpec

    spec = ItemSpec(key="coating", no=9, label="膜系、膜面", kind="text", multi=True)
    evs = [Evidence("coating", "双银Low-E（3 行）", source="合同《a》· 加工要求", scope="6+12A+6", file_id=1),
           Evidence("coating", "单银Low-E", source="合同《a》· 加工要求", scope="8+12A+8", file_id=1),
           Evidence("coating", "超白", source="订单信息 · 客户")]
    got = handoff.item_value(ItemResult(spec, "received", "", evs))
    assert got == "双银Low-E（6+12A+6）；单银Low-E（8+12A+8）", "计数去掉、几种说法写清是哪一种配置；订单信息那条不带"


# ---------------------------------------------------------------- 工艺审核摆得出来

def test_summary_and_card_hover_carry_the_review(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = _seed(conn)
    res = service.evaluate(conn, oid, model_evidence=[], plant={})
    assert res.review is not None and res.review.summary
    assert f"；工艺审核：{res.review.summary}" in res.summary()
    assert f"工艺审核：{res.review.summary}" in res.tooltip(), "卡片悬停与页签顶上同一句"
    assert handoff.review_line(res) == f"工艺审核：{res.review.summary}"


def test_products_without_sizes_say_so_instead_of_vanishing(tmp_path) -> None:
    conn = new_db(tmp_path)
    oid = add_order(conn)
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    cid = add_contract(conn, oid, cf)
    rows = [{"product_config": "6钢+12A+6钢", "size_tier": "4米以内", "area_m2": 12.5}]
    conn.execute("UPDATE contracts SET price_rows_json = ? WHERE id = ?", (json.dumps(rows, ensure_ascii=False), cid))
    conn.commit()
    res = service.evaluate(conn, oid, model_evidence=[], plant={})
    assert res.products and not [p for p in res.products if p.row]
    assert res.review is not None and res.review.summary == pr.NO_ROWS == "没有逐片尺寸"
    assert res.review.rows == [] and res.review.chip == ""
    assert "工艺审核：没有逐片尺寸" in res.summary()
    assert pr.review_said(res.review)["结论"] == "没有逐片尺寸"
    # 没有产品就没有这一组（照旧）
    bare = add_order(conn, order_no="JX260814052")
    assert service.evaluate(conn, bare, model_evidence=[], plant={}).review is None


def test_panel_puts_the_review_on_top_grouped_by_verdict(tmp_path) -> None:
    from PySide6.QtWidgets import QApplication

    from bll.inbox.capability import OK, OUTSOURCE
    from bll.inbox.config import inbox_settings
    from tests.test_inbox_process_review import _order, _record
    from ui.widgets.inbox_panel import InboxPanel

    _app = QApplication.instance() or QApplication([])
    conn, oid = _order(tmp_path)
    pr.store(conn, _record(), inbox_settings())
    res = service.evaluate(conn, oid, model_evidence=[], plant={})
    assert res.review.counts[OUTSOURCE] == 1 and res.review.counts[OK] == 2
    panel = InboxPanel()
    panel.show_result(res)
    tree = panel.tree()
    top = tree.topLevelItem(0)
    assert top.text(0) == "工艺审核：2 片能做、1 片外协", "工艺审核排在最上面"
    # 按产品判的那一段一种都没判时整组不摆（2026-11-17 用户「字太多」，`view.capability_shown`）
    assert not any(tree.topLevelItem(i).text(0).startswith("工厂能不能做：") for i in range(tree.topLevelItemCount()))
    subs = {top.child(j).text(0): top.child(j) for j in range(top.childCount())}
    assert list(subs) == ["外协（1 片）", "能做（2 片）"], "外协在前"
    assert subs["外协（1 片）"].isExpanded() and not subs["能做（2 片）"].isExpanded()
    out = subs["外协（1 片）"].child(0)
    assert out.text(0) == "BL-2" and out.text(1).startswith("5000 × 2000 × 1") and out.text(2)
    assert "6钢+12A+6钢" in out.text(1)
    assert panel._summary.toolTip().endswith("工艺审核：2 片能做、1 片外协")   # noqa: SLF001 - 完整那一句在悬停里
    assert "外协 1 片" in panel._summary.text()                          # noqa: SLF001 - 顶上只说有问题的
    # 人收起 / 展开过的照人的来（换一单再摆也一样）
    subs["能做（2 片）"].setExpanded(True)
    top.child(0).setExpanded(False)
    panel._shown_sig = None                                         # noqa: SLF001 - 逼它重摆
    panel.show_result(res)
    top = panel.tree().topLevelItem(0)
    again = {top.child(j).text(0): top.child(j) for j in range(top.childCount())}
    assert again["能做（2 片）"].isExpanded() and not again["外协（1 片）"].isExpanded()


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


def _default_db_order(**kw) -> int:
    from bll.store import db

    conn = db.connect()
    try:
        return _seed(conn, **kw)
    finally:
        conn.close()


def _page(fa):
    page = fa.FormatActivity()
    page._exec_dialogs = False                                     # noqa: SLF001
    _MADE.append(page)
    page.refresh()
    return page


def test_pinning_an_order_carries_its_inbox_into_the_notes(carry) -> None:
    oid = _default_db_order()
    page = _page(carry)
    assert page._src_box.notes_text() == ""                        # noqa: SLF001 - 没有当前单：什么都不放
    page.apply_params({"order_id": oid, "target": "xlsx", "option": "contract"})
    notes = page._src_box.notes_text()                             # noqa: SLF001
    assert notes.startswith("AI收件箱：\n") and "客户名称：山东冠鲁玻璃有限公司" in notes
    assert "工艺审核：" in page._ctx_label.text(), "「当前单」那一行接上工艺审核"     # noqa: SLF001
    assert page._own_notes() == "", "带进来的那一段不算人写的字"                 # noqa: SLF001
    # 这一段就是临时信息：转换照整段用
    assert page._notes_for_run() == notes.strip()                   # noqa: SLF001


def test_people_text_stays_and_switching_orders_swaps_only_the_carried_part(carry) -> None:
    first = _default_db_order()
    other = _default_db_order(customer_short="华晶", full="天津市华晶玻璃有限公司", no="JX261015001")
    page = _page(carry)
    page._src_box.set_notes_text("交货时间：10月30日")             # noqa: SLF001 - 人先写的
    page.apply_params({"order_id": first, "target": "xlsx", "option": "contract"})
    notes = page._src_box.notes_text()                             # noqa: SLF001
    assert notes.startswith("AI收件箱：") and notes.endswith("\n交货时间：10月30日"), "人写的字留着、摆在后面"
    assert page._own_notes() == "交货时间：10月30日"                 # noqa: SLF001
    page.apply_params({"order_id": other, "target": "xlsx", "option": "contract"})
    notes = page._src_box.notes_text()                             # noqa: SLF001
    assert "天津市华晶玻璃有限公司" in notes and "山东冠鲁" not in notes, "换一单：上一单那段换成这一单的"
    assert notes.count("AI收件箱：") == 1 and notes.endswith("交货时间：10月30日")


def test_an_edited_block_is_left_alone_and_not_put_back(carry) -> None:
    oid = _default_db_order()
    page = _page(carry)
    page.apply_params({"order_id": oid, "target": "xlsx", "option": "contract"})
    edited = page._src_box.notes_text().replace("精磨四边", "精磨四边，倒角")   # noqa: SLF001 - 人改了一个字
    page._src_box.set_notes_text(edited)                           # noqa: SLF001
    page.refresh()                                                  # 再进一次门
    page.apply_params({"order_id": oid, "target": "xlsx", "option": "contract"})
    assert page._src_box.notes_text() == edited, "人动过那一段：从此是人的字，不碰、不再往里放"   # noqa: SLF001
    assert page._own_notes() == edited.strip(), "改过的那一段算人写的字"        # noqa: SLF001
    page._src_box.set_notes_text("")                               # noqa: SLF001 - 人整段删了
    page.apply_params({"order_id": oid, "target": "xlsx", "option": "contract"})
    assert page._src_box.notes_text() == "", "删掉的这一单不再放回去"           # noqa: SLF001


def test_no_current_order_takes_the_untouched_block_back_out(carry) -> None:
    oid = _default_db_order()
    page = _page(carry)
    shell = {"order_id": oid, "order_no": "JX260814051"}
    page.context_provider = lambda: dict(shell)
    page.refresh()
    assert "客户名称：山东冠鲁玻璃有限公司" in page._src_box.notes_text(), "资源页开着这一单的文件夹，进门就带"  # noqa: SLF001
    page._src_box.set_notes_text(page._src_box.notes_text() + "\n人写的一句")   # noqa: SLF001
    shell["order_id"] = None                                       # 资源页从文件夹里出来了
    page.refresh()
    assert page._src_box.notes_text() == "人写的一句"                 # noqa: SLF001
    assert "工艺审核" not in page._ctx_label.text()                   # noqa: SLF001


def test_the_carried_block_alone_does_not_say_unused_or_blocked(carry, monkeypatch) -> None:
    """带进来的那一段转 DXF 用不上：不为它说「临时信息这一次没用上」；闲着的页面上也不为它挂一句「转不了」。"""
    oid = _default_db_order()
    page = _page(carry)
    page.choose_target("dxf")
    page.apply_params({"order_id": oid})
    assert page._src_box.notes_text().startswith("AI收件箱：")       # noqa: SLF001
    assert page._hint.text() == "", "人还什么都没做"                    # noqa: SLF001
    assert page._notes_unused_said("a.dxf", "已转好", bool(page._own_notes())) == "已转好"   # noqa: SLF001


def test_switch_off_leaves_the_notes_alone(carry, monkeypatch) -> None:
    monkeypatch.setattr(carry, "INBOX_CARRY", False)
    oid = _default_db_order()
    page = _page(carry)
    page.apply_params({"order_id": oid, "target": "xlsx", "option": "contract"})
    assert page._src_box.notes_text() == ""                        # noqa: SLF001
