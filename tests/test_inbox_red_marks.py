"""审单详情标红、少写字（2026-11-17）。

用户：「在 ai 审单的详情界面里面加入标红的功能，以提醒用户哪些地方有问题，这样比较直观。」又：「现在审单细节可能过于啰嗦了，字太多。」
- 标红（判据只在 `bll/inbox/view.py`，电脑版那棵树与网页版 payload 同一份）：算缺的项（没收到、没收齐）与有冲突的项名字与值标红、
  重要的另加粗；「没收到」「有冲突」两组的组名标红；工艺审核 / 工厂判断里外协、要确认的片与组名标红；与内控标准 / 国标不同的那几条标红；
  尺寸展开里没写宽高或数量的那一行标红；世上没有的玻璃标红。可推断、已收到、判断不了的不标。
- 少写字：顶上那一句只说有问题的几样（`InboxResult.headline`，完整那一句在悬停里）；工艺审核那一格「某设备：某参数还没填」一长串收成
  「设备参数缺 N 项」；一种都没判的「工厂能不能做」整组不摆；「已收到」缺省收起；工艺审核只有出了问题才缺省展开；尺寸展开里
  和上一行同一份出处的不再写一遍。
临时 SQLite，零模型。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.inbox import custom_items, policy, service, view  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order, new_db  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _fresh():
    policy.reset_cache()
    custom_items.reset()
    yield
    policy.reset_cache()
    custom_items.reset()


def _result(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn, order_no="JX261118001", customer="某某门窗", project="某小区一期")
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, customer="某某门窗有限公司", order_date="2026.11.1",
                 requirements="1、精磨四边\n2、钢化打CCC\n3、铁架裸片\n4、客户自提")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400), ("6钢+12A+6钢", 900, 1500),
                                 ("8+1.52PVB+8钢化夹胶", None, 2000)], project="某小区一期")
    try:
        return service.evaluate(conn, oid, model_evidence=[], plant={})
    finally:
        conn.close()


def _panel(res):
    from ui.widgets.inbox_panel import InboxPanel

    panel = InboxPanel()
    panel.show_result(res)
    return panel


def _red():
    from ui.widgets.line_icons import token_color

    return token_color("state.error")


def _top(panel, prefix):
    tree = panel.tree()
    return next((tree.topLevelItem(i) for i in range(tree.topLevelItemCount())
                 if tree.topLevelItem(i).text(0).startswith(prefix)), None)


# ---------------------------------------------------------------- 判据

def test_what_counts_as_a_problem(tmp_path) -> None:
    res = _result(tmp_path)
    by = {r.spec.key: r for r in res.items}
    assert view.row_problem(by["contact_phone"]), "没收到的必答项"
    assert view.row_problem(by["sizes"]), "没收齐（一行没写宽高）"
    assert not view.row_problem(by["edge"]), "已收到的不标"
    inferred = [r for r in res.items if r.status == "inferred"]
    assert inferred and not any(view.row_problem(r) for r in inferred), "可推断的不标"
    assert view.group_problem("没收到") and view.group_problem("有冲突") and not view.group_problem("已收到")


def test_short_reasons_fold_the_unfilled_parameters() -> None:
    reasons = ["自动切割机：版面最大长边还没填", "平钢化炉：有没有这台设备还没填", "没写宽高", "长边 5000 超过 3600"]
    assert view.short_reasons(reasons) == "没写宽高；长边 5000 超过 3600；设备参数缺 2 项"
    assert view.short_reasons(["长边超过钢化炉"]) == "长边超过钢化炉"


def test_short_reasons_drop_the_basis_the_by_product_prefix_and_the_repeated_verdict() -> None:
    """2026-12-02 用户「工艺审核太过于啰嗦，语言越简洁越好」：格子里不摆「按产品判：」、知识库原文（「（依据：…）」，
    悬停照摆）、与这一组结论一样的「外协：」开头；收短之后一样的只留一条。"""
    reasons = ["按产品判：外协：要先钢化后镀膜（依据：没有自有镀膜线，先钢后镀外协）",
               "按产品判：外协：要先钢化后镀膜（依据：另一句原文）",
               "按产品判：能做：尺寸在范围内（依据：长 400～22000）"]
    assert view.short_reasons(reasons, "外协") == "要先钢化后镀膜；能做：尺寸在范围内"
    assert view.short_reason("（依据：宽不超过 3600）") == "宽不超过 3600", "只有原文、没写理由的留原文"
    tip = view.reasons_tip(reasons + ["平钢化炉：最大长边还没填", "自动切割机：版面最大长边还没填"])
    assert tip[0] == "外协：要先钢化后镀膜（依据：没有自有镀膜线，先钢后镀外协）", "悬停照摆原文"
    assert tip[-1] == "设备参数缺 2 项" and not any("还没填" in t for t in tip), "还没填的那一串悬停里也只说一句"


def test_a_reason_every_piece_shares_is_said_once_on_the_group(tmp_path) -> None:
    """参数表没读全时判断不了的那几十片每片都是「设备参数缺 N 项」：只在组名后面说一次、格子里空着。"""
    from bll.inbox.capability import OK, UNKNOWN
    from bll.inbox.process_review import Review, RowReview

    unfilled = ["平钢化炉：最大长边还没填", "自动切割机：版面最大长边还没填"]
    rows = [RowReview(no=f"A-{i}", size="1000 × 800", name="6钢", status=UNKNOWN, reasons=list(unfilled))
            for i in range(3)] + [RowReview(no="B-1", size="900 × 800", name="6钢", status=OK)]
    rv = Review(rows=rows, summary="1 片能做、3 片判断不了")
    groups = view.review_groups(rv)
    assert [g[0] for g in groups] == ["判断不了（3 片）：设备参数缺 2 项", "能做（1 片）"]
    common = view.review_common(groups[0][2])
    assert common == "设备参数缺 2 项"
    (no, what, why), tip = view.review_cells(rows[0], common)
    assert (no, why) == ("A-0", "") and "6钢" in what
    assert tip.split("\n") == ["A-0 · 1000 × 800", "6钢", "设备参数缺 2 项"], "悬停不再摆结论、空行与每一条还没填"
    # 一片的那一组不收（各片理由不一样也不收）
    assert view.review_common(rows[:1]) == ""
    assert view.review_cells(rows[0])[0][2] == "设备参数缺 2 项"


def test_size_rows_mark_the_gap_and_say_the_source_once(tmp_path) -> None:
    from bll.inbox import products as pm

    res = _result(tmp_path)
    rows = view.piece_rows(pm.SIZES_KEY, res.products)
    sources = [cells[2] for cells, _fid, _q, _bad in rows]
    assert sources[0] and all(src == "" for src in sources[1:]), "同一份出处只在第一行写"
    bad = [cells[1] for cells, _fid, _q, flag in rows if flag]
    assert len(bad) == 1 and "宽高未提供" in bad[0]


# ---------------------------------------------------------------- 顶上那一句

def test_the_headline_names_only_the_problems(tmp_path) -> None:
    res = _result(tmp_path)
    head = res.headline()
    assert head.startswith("缺 ") and "收到 " not in head and "不用问" not in head and "待定" not in head
    assert len(head) < len(res.summary())
    panel = _panel(res)
    assert panel.summary_text() == head
    assert panel._summary.toolTip() == res.summary()        # noqa: SLF001 - 完整那一句在悬停里（数据）
    panel.deleteLater()


def test_a_clean_order_says_it_is_complete() -> None:
    from types import SimpleNamespace

    from bll.inbox.checklist import Tally

    res = service.InboxResult(order_id=1, order={}, items=[SimpleNamespace(spec=None)], tally=Tally(),
                              files=[{"id": 1}])
    assert res.headline() == "齐了"
    res.tally = Tally(optional_missing=3)
    assert res.headline() == "齐了，可不填的缺 3 项"


# ---------------------------------------------------------------- 电脑版那棵树

def test_the_tree_paints_problems_red(tmp_path) -> None:
    from PySide6.QtGui import QColor

    res = _result(tmp_path)
    panel = _panel(res)
    red = _red()
    missing = _top(panel, "没收到")
    assert missing is not None and missing.foreground(0).color() == red, "组名也标红"
    phone = panel.row_for("contact_phone")
    assert phone.foreground(0).color() == red
    rebate = panel.row_for("rebate")                 # 必答、不是重要：标红不加粗
    assert rebate.foreground(0).color() == red and not rebate.font(0).bold()
    sizes = panel.row_for("sizes")                   # 重要：标红加粗
    assert sizes.foreground(0).color() == red and sizes.font(0).bold()
    gap = [sizes.child(j) for j in range(sizes.childCount()) if "宽高未提供" in sizes.child(j).text(1)]
    assert gap and gap[0].foreground(1).color() == red
    fine = [sizes.child(j) for j in range(sizes.childCount()) if "宽高未提供" not in sizes.child(j).text(1)]
    assert fine and fine[0].foreground(1).color() != red
    edge = panel.row_for("edge")
    assert edge.foreground(0).color() != red, "已收到的不标"
    received = _top(panel, "已收到")
    assert received is not None and not received.isExpanded(), "已收到缺省收起"
    assert received.foreground(0).color() != red
    review = _top(panel, "工艺审核")
    assert review is not None and not review.isExpanded(), "全是判断不了：工艺审核收着"
    assert all("还没填" not in review.child(j).child(k).text(2)
               for j in range(review.childCount()) for k in range(review.child(j).childCount()))
    assert _top(panel, "工厂能不能做") is None, "一种都没判：整组不摆"
    assert isinstance(red, QColor)
    panel.deleteLater()


def test_outsourced_pieces_and_their_group_are_red(tmp_path) -> None:
    from bll.inbox import process_review as pr
    from bll.inbox.config import inbox_settings
    from tests.test_inbox_process_review import _order, _record

    conn, oid = _order(tmp_path)
    pr.store(conn, _record(), inbox_settings())
    res = service.evaluate(conn, oid, model_evidence=[], plant={})
    panel = _panel(res)
    red = _red()
    top = _top(panel, "工艺审核")
    assert top.isExpanded() and top.foreground(0).color() == red, "有外协：工艺审核展开、组名标红"
    subs = {top.child(j).text(0): top.child(j) for j in range(top.childCount())}
    out, ok = subs["外协（1 片）"], subs["能做（2 片）"]
    assert out.foreground(0).color() == red and out.child(0).foreground(2).color() == red
    assert ok.foreground(0).color() != red and ok.child(0).foreground(0).color() != red
    assert "外协 1 片" in panel.summary_text()
    panel.deleteLater()


# ---------------------------------------------------------------- 网页版那一份

def test_the_web_payload_carries_the_same_marks(tmp_path) -> None:
    res = _result(tmp_path)
    data = view.payload(res)
    assert data["summary"] == res.headline() and data["summary_full"] == res.summary()
    groups = {g["key"]: g for g in data["groups"]}
    assert groups["没收到"]["problem"] and not groups["已收到"]["problem"]
    assert not groups["已收到"]["open"], "已收到缺省收起"
    assert "工厂能不能做" not in groups
    items = {i["key"]: i for i in groups["没收到"]["items"]}
    assert items["contact_phone"]["problem"] and items["sizes"]["important_missing"]
    pieces = items["sizes"]["pieces"]
    assert [p["problem"] for p in pieces].count(True) == 1
    assert all(not i["problem"] for i in groups["已收到"]["items"])
