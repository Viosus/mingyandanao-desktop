# -*- coding: utf-8 -*-
"""客户双端同步的清单窗（`ui/widgets/brain/customer_sync_dialog.py`，2026-10-03），离屏。

钉的是：页签只摆有内容的、带条数；认一对「是同一家」之后别的四页按同一份快照重算、同一家的别几对灰掉、
改回「未定」又放开；「不是」之后两家各自进「只在一边」；勾选与选择重算不丢、进到人的决定里；
不是管理员看不到「只在电脑端」；服务器来的字过 `present.plain()`；这扇窗一个字都不写。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.brain.models import Customer  # noqa: E402
from bll.brain.sync_customers import PICK_SERVER, Snapshot  # noqa: E402
from ui.widgets.brain import customer_sync_dialog as m  # noqa: E402
from tests.probes_brain import (  # noqa: E402
    tab_titles,
    totals_text,
)
from tests import probes_brain as pb  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _snap(server=(), local=(), *, admin=True) -> Snapshot:
    return Snapshot(server=[Customer.from_api(c) for c in server], local=[dict(r) for r in local],
                    runner="admin01", admin=admin)


def _local(lid, name, **cols):
    row = {"id": lid, "name": name, "source": "", "profile_json": "{}", "updated_at": "2026-09-01 08:00:00"}
    row.update(cols)
    return row


def _dialog(snapshot) -> m.CustomerSyncDialog:
    return m.CustomerSyncDialog(None, snapshot)


def _texts(table, col):
    return [table.item(r, col).text() for r in range(table.rowCount())]


def test_only_tabs_with_rows_show_and_each_is_counted() -> None:
    dlg = _dialog(_snap(server=[{"id": 1, "name": "山东冠鲁", "contacts": []}],
                        local=[_local(5, "米兰之窗")]))
    assert tab_titles(dlg) == ["只在手机端（1）", "只在电脑端（1）"]
    assert dlg.head_text() == "读到：手机端 1 家，电脑端 1 家。"
    assert totals_text(dlg) == "要写：电脑端新建 1 家、补改 0 格；手机端新建 1 家、补改 0 格。"
    assert _texts(dlg.table(m.TAB_LOCAL_ONLY), 3) == ["admin01"]       # 建在谁名下
    dlg.deleteLater()


def test_a_non_admin_never_sees_the_local_only_tab() -> None:
    dlg = _dialog(_snap(server=[{"id": 1, "name": "山东冠鲁", "contacts": []}],
                        local=[_local(5, "米兰之窗")], admin=False))
    assert tab_titles(dlg) == ["只在手机端（1）"]
    assert dlg.head_text() == "读到：手机端 1 家（这个账号名下的），电脑端 1 家。"
    assert "手机端新建 0 家" in totals_text(dlg)
    dlg.deleteLater()


def _two_candidates():
    return _snap(server=[{"id": 1, "name": "冠鲁百川", "address": "山东潍坊", "contacts": []},
                         {"id": 2, "name": "百川幕墙", "contacts": []}],
                 local=[_local(5, "山东冠鲁百川幕墙有限公司")])


def test_deciding_same_replans_and_the_sibling_is_still_asked() -> None:
    """认了一对「是同一家」，同一家的另一对仍然要人认（复核：原先灰掉、不算没定，被挤出来的那一家缺省勾着
    建到了对面）——这时它的意思是「这一家是不是重复的那一份」，那一格写着电脑端那一行已经对上了谁。"""
    dlg = _dialog(_two_candidates())
    assert tab_titles(dlg) == ["可能是同一家（2）"]
    assert "还没认定的 2 对两边都不动。" in totals_text(dlg)
    dlg.decide(5, 1, "same")
    plan = dlg.plan()
    assert [(p.lid, p.sid) for p in plan.pairs] == [(5, 1)]
    assert [(c.col, c.side, c.new) for c in plan.changes()] == [("address", "local", "山东潍坊")]
    assert dlg.decide_box(5, 2).isEnabled()
    assert [(c.lid, c.sid, c.kind) for c in plan.candidates] == [(5, 2, "server_dup")]
    assert plan.server_only == []                                  # 百川幕墙没定：不建到电脑端
    table = dlg.table(m.TAB_CANDIDATES)
    assert "已对上手机端「冠鲁百川」" in table.item(1, 0).text()
    assert tab_titles(dlg) == ["可能是同一家（2）", "补格子（1）"]
    assert "还没认定的 1 对两边都不动。" in totals_text(dlg)
    dlg.decide(5, 2, "same")                                       # 百川幕墙是手机端重复的那一份
    assert dlg.plan().new_also == {5: [2]} and dlg.plan().server_only == []
    dlg.decide(5, 1, "")
    assert dlg.decide_box(5, 2).isEnabled() and len(dlg.plan().candidates) == 1
    dlg.deleteLater()


def test_pair_tabs_show_both_names_and_how_they_were_matched() -> None:
    """复核：「补格子」「两边不一样」原先只摆电脑端的名字，按 ERP 编号对上的那一家是手机端哪一家人看不到。"""
    dlg = _dialog(_snap(server=[{"id": 1, "name": "冠鲁门窗", "credit_note": "ERP编号 01862",
                                 "address": "潍坊", "contacts": []}],
                        local=[_local(5, "山东冠鲁玻璃有限公司", customer_no="01862")]))
    table = dlg.table(m.TAB_CHANGES)
    assert [table.item(0, c).text() for c in (1, 2, 3)] == ["山东冠鲁玻璃有限公司", "冠鲁门窗", "ERP 编号相同"]
    _plan, choices = dlg.outcome()
    assert choices.reviewed is True                                # 清单窗交回去的：人看过
    dlg.deleteLater()


def test_deciding_not_same_puts_both_into_one_side_lists_and_into_the_outcome() -> None:
    dlg = _dialog(_snap(server=[{"id": 1, "name": "冠鲁百川", "contacts": []}],
                        local=[_local(5, "山东冠鲁百川幕墙有限公司")]))
    dlg.decide(5, 1, "not_same")
    plan, choices = dlg.outcome()
    assert plan.candidates == [] and choices.not_same == {(5, 1)}
    assert [o.name for o in plan.local_only] == ["山东冠鲁百川幕墙有限公司"]
    assert [o.name for o in plan.server_only] == ["冠鲁百川"]
    assert tab_titles(dlg)[0] == "可能是同一家（1）"              # 认过的那一对留在原处，改得回来
    dlg.deleteLater()


def test_ticks_and_picks_survive_a_replan_and_reach_the_outcome() -> None:
    snap = _snap(server=[{"id": 1, "name": "冠鲁百川", "contacts": []},
                         {"id": 3, "name": "金昌达", "address": "沧州", "contacts": []},
                         {"id": 4, "name": "天津保建", "contacts": []}],
                 local=[_local(5, "山东冠鲁百川幕墙有限公司"), _local(6, "金昌达", address="河北沧州")])
    dlg = _dialog(snap)
    pb.set_tick(dlg, "S4", False)
    key = dlg.plan().conflicts()[0].key
    pb.set_pick(dlg, key, PICK_SERVER)
    assert "电脑端新建 0 家、补改 1 格" in totals_text(dlg)
    dlg.decide(5, 1, "not_same")                                  # 重算一遍：上面那两样都还在
    table = dlg.table(m.TAB_SERVER_ONLY)
    rows = {table.item(r, 1).text(): table.item(r, 0).checkState() for r in range(table.rowCount())}
    assert rows == {"冠鲁百川": Qt.CheckState.Checked, "天津保建": Qt.CheckState.Unchecked}
    _plan, choices = dlg.outcome()
    assert choices.ticks == {"S4": False} and choices.picks == {key: PICK_SERVER}
    dlg.deleteLater()


def test_server_text_is_shown_plain_and_details_are_data() -> None:
    dlg = _dialog(_snap(server=[{"id": 1, "name": "**山东冠鲁**", "address": "潍坊✅",
                                 "contacts": [{"id": 9, "name": "王总", "is_primary": True}]}]))
    table = dlg.table(m.TAB_SERVER_ONLY)
    assert table.item(0, 1).text() == "山东冠鲁"
    assert "✅" not in table.item(0, 3).text() and "联系人 王总" in table.item(0, 3).text()
    from tests.probes_shell import is_data_item

    assert is_data_item(table.item(0, 3))                         # 悬停里是数据（全文），不是说明
    dlg.deleteLater()


def test_the_dialog_writes_nothing(tmp_path) -> None:
    """清单窗只看只选：建、认、勾、选、点「同步」都不碰库、不发请求（写在页面起的任务里）。"""
    snap = _two_candidates()
    dlg = _dialog(snap)
    dlg.decide(5, 1, "same")
    dlg.sync()
    assert dlg.result() == 1                                      # Accepted
    assert snap.local[0].get("profile_json") == "{}"              # 快照原样
    dlg.deleteLater()


def test_two_same_decisions_on_one_phone_customer_follow_the_order_shown() -> None:
    """第二轮复核 N6：先认 (L2, S1)「是」，那一行写着电脑端 L2 已对上；再认 (L1, S1)「是」= L1 是重复的一份。"""
    snap = _snap(server=[{"id": 1, "name": "冠鲁百川", "contacts": []}],
                 local=[_local(5, "山东冠鲁百川幕墙有限公司"), _local(6, "冠鲁百川幕墙")])
    dlg = _dialog(snap)
    assert sorted(c.key for c in dlg._cand_rows) == [(5, 1), (6, 1)]  # noqa: SLF001
    dlg.decide(6, 1, "same")
    table = dlg.table(m.TAB_CANDIDATES)
    row = [c.key for c in dlg._cand_rows].index((5, 1))           # noqa: SLF001
    assert "已对上电脑端「冠鲁百川幕墙」" in table.item(row, 1).text()
    dlg.decide(5, 1, "same")
    plan = dlg.plan()
    assert [(p.lid, p.sid) for p in plan.pairs] == [(6, 1)] and plan.new_same_as == {5: 1}
    dlg.deleteLater()
