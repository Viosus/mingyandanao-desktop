"""AI 收件箱的界面件（离屏，2026-09-28）：页签控件 `ui/widgets/inbox_panel.py`、调度 `activity/inbox_board.py`、
卡片上的状态片（`bll/widgets/card_text.folder_card`）。

调度用的是 conftest 隔离过的临时库（`db.connect()` 不带参数就落在那儿）；线程一律当场跑完（`SYNC`）。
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
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from activity import inbox_board  # noqa: E402
from bll.inbox import service  # noqa: E402
from bll.widgets import card_text as ct  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order  # noqa: E402
from tests.test_plain_text_ui import _pictograph_in  # noqa: E402
from ui.widgets.inbox_panel import InboxAnswerDialog, InboxPanel  # noqa: E402

_app = QApplication.instance() or QApplication([])

_REQ = "1、精磨四边\n2、钢化打3C标+代码\n3、铁架裸片运至工地\n4、充氩气"


def _seed(conn):
    oid = add_order(conn)
    cf = add_file(conn, oid, "冠鲁合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements=_REQ)
    mf = add_file(conn, oid, "冠鲁料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6超白钢+12A+6超白钢", 1200, 2400), ("8超白钢+1.52PVB+8超白钢", 900, 1800)])
    return oid


@pytest.fixture
def conn():
    from bll.store import db

    c = db.connect()          # conftest 已把它指到临时库
    yield c
    c.close()


@pytest.fixture
def shown(conn):
    oid = _seed(conn)
    panel = InboxPanel()
    panel.show_result(service.evaluate(conn, oid))
    return panel, oid


# ---------------------------------------------------------------- 页签

def test_groups_rows_and_tooltips(shown):
    panel, _ = shown
    groups = [panel.tree().topLevelItem(i).text(0) for i in range(panel.tree().topLevelItemCount())]
    # 2026-10-20 起工艺审核与工厂能不能做排在最上面（用户：「工艺审查的结果并没有显示」），清单那几组跟在后面
    assert groups[0].startswith("工艺审核：")
    assert groups[1].startswith("没收到（") and any(g.startswith("有冲突（") for g in groups)
    # 2026-10-15 起工厂能不能做由 AI 照知识库判：这份临时库里一页公司知识都没有，一种都没判——2026-11-17 起这种空着的
    # 「工厂能不能做：判断不了」整组不摆（用户「字太多」，`view.capability_shown`）
    assert not any(g.startswith("工厂能不能做：") for g in groups)
    # 2026-10-21 起业务员可不填：没收到的那一组里是必查的几项（联系人电话、交货日期……）
    sm = panel.row_for("contact_phone")
    assert sm.text(1) == "未提供" and sm.parent().text(0).startswith("没收到")
    assert panel.row_for("salesman").parent().text(0).startswith("不用问 / 待定 / 可不填")
    gas = panel.row_for("gas")
    assert gas.parent().text(0).startswith("有冲突") and "R 代表充氩气" in gas.toolTip(1)
    edge = panel.row_for("edge")
    assert edge.text(1) == "精磨四边" and "冠鲁合同.xls" in edge.text(2)
    # 顶上只说有问题的几样（2026-11-17 `InboxResult.headline`），完整那一句在悬停里
    assert panel.summary_text().startswith("缺 ") and "有冲突" in panel.summary_text()
    assert panel._summary.toolTip().startswith("收到 ")         # noqa: SLF001


def test_panel_texts_are_plain(shown):
    panel, _ = shown
    texts = [w.text() for w in panel.findChildren(QLabel)] + [w.toolTip() for w in panel.findChildren(QLabel)]
    tree = panel.tree()
    stack = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
    while stack:
        it = stack.pop()
        texts += [it.text(c) for c in range(3)] + [it.toolTip(c) for c in range(3)]
        stack += [it.child(j) for j in range(it.childCount())]
    bad = [(t, _pictograph_in(t)) for t in texts if _pictograph_in(t)]
    assert not bad
    assert not any("**" in t or "`" in t for t in texts)


def test_copy_followup_puts_the_list_on_the_clipboard(shown):
    panel, _ = shown
    said = []
    panel.said.connect(said.append)
    assert panel.copy_followup() == "追问清单已复制"
    text = QApplication.clipboard().text()
    assert "还缺下面这几项" in text and "交货日期" in text
    assert said == ["追问清单已复制"]


def test_answer_dialog_fill_and_confirm(shown):
    panel, _ = shown
    panel.exec_dialogs = False
    got = []
    panel.fill_requested.connect(lambda k, v: got.append(("fill", k, v)))
    panel.confirm_requested.connect(lambda k, v: got.append(("confirm", k, v)))

    def fill(dlg: InboxAnswerDialog):
        assert dlg.value() == ""                       # 不预填任何猜的值
        dlg.set_value("张三")
        dlg._done("fill")
    panel.answer_hook = fill
    assert panel.answer("salesman") == "fill"

    def confirm(dlg):
        dlg._done("confirm")
    panel.answer_hook = confirm
    # 2026-10-14 起「是否均质」缺省可不填、没提不推；拿配置里没有镀膜推出来的「膜系、膜面」当可推断的那一行
    shown_value = panel.result().items[[r.spec.key for r in panel.result().items].index("coating")].value
    assert shown_value.startswith("无镀膜")
    assert panel.answer("coating") == "confirm"
    assert got == [("fill", "salesman", "张三"), ("confirm", "coating", shown_value)]


def test_empty_save_does_nothing():
    dlg = InboxAnswerDialog(None, label="业务员姓名", kind="text")
    dlg._done("fill")
    assert dlg.action == ""
    dlg.deleteLater()


def test_row_menus_and_double_click(shown):
    panel, _ = shown
    inferred = panel.build_menu(panel.row_for("coating"))
    assert [a.text() for a in inferred.actions()] == ["填写…", "确认"]
    received = panel.row_for("edge")
    menu = panel.build_menu(received)
    assert "打开出处文件" in [a.text() for a in menu.actions()]
    opened = []
    panel.open_file_requested.connect(lambda fid, quote: opened.append((fid, quote)))
    panel._on_double(received)
    assert len(opened) == 1
    # 带着那一项要停到的原文（证据的原文片段，没有就是读到的值；2026-10-21）
    assert opened[0][1]


# ---------------------------------------------------------------- 调度

@pytest.fixture
def board(monkeypatch):
    monkeypatch.setattr(inbox_board, "AUTO", True)
    b = inbox_board.InboxBoard()
    yield b
    b.shutdown()


def test_scan_evaluates_and_only_recomputes_what_changed(conn, board):
    oid = _seed(conn)
    changed = []
    board.changed.connect(changed.append)
    board.scan([oid])
    text, level, tip = board.chip(oid)
    assert text.startswith("缺 ") and level == service.LEVEL_IMPORTANT and tip.startswith("收件：")
    assert board.result(oid) is not None and not board.is_busy()
    n = len(changed)
    board.scan([oid])                                  # 指纹没变：不重算
    assert len(changed) == n
    # 插件那种写法直接插一行 files：指纹变了，重算
    conn.execute("INSERT INTO files(order_id, sha256, src_path, doc_kind) VALUES(?,?,?,?)",
                 (oid, "d" * 64, "https://example.invalid/a.png", "customer_source"))
    conn.commit()
    board.scan([oid])
    assert len(changed) > n


def test_recheck_forces_and_chip_cache_survives_a_new_board(conn, board, monkeypatch):
    oid = _seed(conn)
    board.recheck(oid)
    first = board.chip(oid)
    assert first[0]
    fresh = inbox_board.InboxBoard()
    fresh._ensure_loaded()
    assert fresh.chip(oid) == first                    # 打开资源页时卡片立刻有状态
    fresh.shutdown()


def test_scan_is_off_unless_auto(conn, monkeypatch):
    monkeypatch.setattr(inbox_board, "AUTO", False)
    b = inbox_board.InboxBoard()
    oid = _seed(conn)
    b.scan([oid])
    assert b.chip(oid) == ("", "", "") and not b.is_busy()


def test_stop_clears_the_queue(board):
    board._queue = [1, 2, 3]
    board.stop()
    assert board._queue == [] and board._stopped


# ---------------------------------------------------------------- 卡片

def test_folder_card_carries_the_chip_but_copy_values_do_not():
    o = {"id": 7, "order_no": "JX260928001", "customer": "甲", "project_name": "乙", "order_date": "2026-09-28"}
    plain = ct.folder_card(o)
    card = ct.folder_card(o, inbox=("缺 3 项", "warn", "收件：收到 10、没收到 3"))
    assert (card.status, card.status_level) == ("缺 3 项", "warn")
    assert card.tooltip.endswith("收件：收到 10、没收到 3")
    assert card.copy_values == plain.copy_values == ct.order_values(o)
    assert (plain.status, plain.status_level) == ("", "")
    cards = ct.folder_cards([o], inbox=lambda oid: ("齐了", "ok", "") if oid == 7 else None)
    assert [c.status for c in cards if c.kind == "folder"] == ["齐了"]


def test_the_chip_hangs_on_the_folder_top_right_and_the_date_keeps_its_width():
    """状态片缩成角标挂在文件夹右上角（2026-11-08 用户「『缺？项』没有实装到云文件夹的图标上」，原先画在页脚右侧）：
    压在卡片上沿、靠右，页脚日期不再让出那一截；画得出来、换成别的状态只重画那一张。"""
    from ui.widgets.card_grid import CardGridView

    o = {"id": 7, "order_no": "JX260928001", "customer": "甲", "project_name": "乙", "order_date": "2026-09-28"}
    view = CardGridView(kind="folder")
    view.resize(640, 400)
    view.show()
    plain = ct.folder_card(o)
    chip = ct.folder_card(o, inbox=("缺 3 项", "warn", ""))
    view.set_items([plain])
    QApplication.processEvents()
    delegate = view.itemDelegate()
    rect = view.card_rect(7)
    geo_plain = delegate._geometry(plain, rect)       # noqa: SLF001
    geo_chip = delegate._geometry(chip, rect)         # noqa: SLF001
    assert geo_plain.corner.isNull() and not geo_chip.corner.isNull()
    assert geo_chip.corner_text == "缺3" and chip.corner == "缺3"
    assert geo_chip.status.isNull(), "文件夹卡片的页脚不再摆状态片"
    assert geo_chip.corner.top() == rect.top() and geo_chip.corner.right() <= rect.right()
    assert geo_chip.corner.left() > rect.center().x(), "挂在右边"
    assert geo_chip.footer.width() == geo_plain.footer.width(), "日期不再让"
    for box, _text in geo_chip.titles:
        assert not box.intersects(geo_chip.corner) or box.right() < geo_chip.corner.left()
    before = view.viewport().grab().toImage()
    assert view.card_model().replace_item(view.card_model().row_of_key(7), chip)
    QApplication.processEvents()
    assert view.viewport().grab().toImage() != before
    assert not view.card_model().replace_item(view.card_model().row_of_key(7), chip)   # 一样就不动
    view.close()
