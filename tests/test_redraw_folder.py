# -*- coding: utf-8 -*-
"""订单文件夹里的「自动制图」（2026-12-09，`bll/formats/redraw_detect.py`、`activity/redraw_folder.py`）。

用户：「现在的ai画图功能根本没有使用的入口，预想的是在订单文件夹里自动识别出需要画的图然后在文件的右上角冒出“自动制图”按键，
用户点击以后就可以自动制图保存进文件夹。」

锁：
- 零模型那一道只看图片与 PDF；合同、任务单、客户资料表、本系统的产物不看；没有内容指纹不看；
- 认过的按内容指纹存（`facts_store`，键 `redraw-<sha>`），同一份不再问模型；PDF 有文字层直接算「不是」、不问模型；
  模型这一次没认成（演示模式、连不上）不存；
- 文件夹里已经有「草图名_转绘_时间.dxf」的不再冒键；
- 卡片右上角那颗键：点它交 `action_requested`、不算「打开」；「···」照旧是菜单；
- 整条：进文件夹 → 认出 → 卡片冒「自动制图」→ 点 → 读图 → （离屏不弹确认窗，参数核过才画）→ 画成 DXF 存进这一单
  （`converted`，「文件」页签里看得到）→ 键收回去；没配绘图标准、岗位用不了「自动制图」：一张都不认、键不冒。
零联网：视觉模型那一问（`redraw_detect._ask`）与读草图（`sketch_read.read_sketch`）打桩；库是临时 SQLite。
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

pytest.importorskip("ezdxf")

from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from bll.dwg.draw import company  # noqa: E402
from bll.formats import redraw, redraw_detect as rd  # noqa: E402
from bll.widgets import card_text  # noqa: E402
from tests import draw_fixtures as fx  # noqa: E402

_app = QApplication.instance() or QApplication([])


def _png(path: Path) -> Path:
    from PIL import Image

    Image.new("RGB", (320, 240), "white").save(path)
    return path


def _text_pdf(path: Path) -> Path:
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path))
    c.drawString(72, 720, "Contract 2026 total 93395.15 glass 6+12A+6 quantity 12 pieces")
    c.save()
    return path


@pytest.fixture
def temp_db(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    path = str(tmp_path / "redraw.db")
    conn = db_mod.connect(path)
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    return path


@pytest.fixture
def with_standard(monkeypatch):
    monkeypatch.setattr(company, "active", lambda **_k: fx.standard())


@pytest.fixture
def vision_ok(monkeypatch):
    """视觉模型「用得上」（真问的那一句打桩）：`asked` 记下问了几次，`answer` 是交回的结论。"""
    from bll.dwg import sketch_read

    state = {"asked": 0, "answer": True}
    monkeypatch.setattr(sketch_read, "_unready", lambda cfg: "")

    def ask(data, *, cfg, should_stop=None):
        state["asked"] += 1
        return rd.Verdict(state["answer"])

    monkeypatch.setattr(rd, "_ask", ask)
    return state


def _register(conn, path: Path, *, order_id=None, doc_kind="") -> dict:
    from bll.store import stores

    fid = stores.register_file(conn, src_path=path, kind="image", order_id=order_id)
    if doc_kind:
        conn.execute("UPDATE files SET doc_kind = ? WHERE id = ?", (doc_kind, fid))
    conn.commit()
    row = dict(conn.execute("SELECT * FROM files WHERE id = ?", (fid,)).fetchone())
    row["file_name"] = path.name
    return row


# ---------------------------------------------------------------- bll：筛、认、记

def test_only_pictures_and_pdfs_that_are_not_business_documents_or_products_are_candidates():
    base = {"id": 1, "sha256": "a" * 64}
    assert rd.candidate(dict(base, file_name="草图.jpg"))
    assert rd.candidate(dict(base, file_name="扫描.PDF", doc_kind="drawing"))
    assert not rd.candidate(dict(base, file_name="合同.pdf", doc_kind="contract"))
    assert not rd.candidate(dict(base, file_name="任务单.pdf", doc_kind="task_sheet"))
    assert not rd.candidate(dict(base, file_name="草图_转绘_1.dxf", doc_kind="converted"))
    assert not rd.candidate(dict(base, file_name="出图.png", doc_kind="converted"))
    assert not rd.candidate(dict(base, file_name="料单.xlsx"))
    assert not rd.candidate({"id": 2, "file_name": "无指纹.png"})


def test_a_sketch_already_drawn_in_this_folder_gets_no_key():
    files = [{"id": 1, "sha256": "a", "file_name": "门店草图.jpg"},
             {"id": 2, "sha256": "b", "file_name": "另一张.png"},
             {"id": 3, "sha256": "c", "file_name": f"门店草图{redraw.DRAWN_MARK}20261209.dxf", "doc_kind": "converted"}]
    assert rd.drawn_ids(files) == {1}
    assert rd.marks(files, {1: True, 2: True}) == {2}
    assert rd.marks(files, {2: False}) == set()
    assert redraw.file_stem("门店草图.jpg").startswith("门店草图" + redraw.DRAWN_MARK)


def test_pending_takes_the_newest_unchecked_candidates_up_to_the_limit():
    files = [{"id": i, "sha256": str(i), "file_name": f"{i}.png"} for i in range(1, 6)]
    assert [f["id"] for f in rd.pending(files, {5: True}, limit=2)] == [4, 3]
    assert rd.pending(files, {}, limit=0) == []


def test_a_verdict_is_kept_by_content_and_the_model_is_asked_once(tmp_path, temp_db, vision_ok):
    from bll.store import db

    conn = db.connect()
    try:
        row = _register(conn, _png(tmp_path / "草图.png"))
        assert rd.known(conn, [row]) == {}
        assert rd.check_file(conn, row, cfg={"vision": {"model": "看图"}}).sketch is True
        assert vision_ok["asked"] == 1
        assert rd.known(conn, [row]) == {int(row["id"]): True}, "认过的按内容指纹存下来"
        twin = dict(row, id=row["id"] + 100)                       # 另一行同一份内容
        assert rd.known(conn, [twin]) == {int(twin["id"]): True}
    finally:
        conn.close()


def test_a_text_pdf_is_not_a_sketch_and_the_model_is_not_asked(tmp_path, temp_db, vision_ok):
    from bll.store import db

    conn = db.connect()
    try:
        row = _register(conn, _text_pdf(tmp_path / "合同扫描.pdf"))
        assert rd.check_file(conn, row, cfg={"vision": {"model": "看图"}}).sketch is False
        assert vision_ok["asked"] == 0
        assert rd.known(conn, [row]) == {int(row["id"]): False}
    finally:
        conn.close()


def test_when_the_model_cannot_be_used_nothing_is_kept(tmp_path, temp_db):
    from bll.store import db

    conn = db.connect()
    try:
        row = _register(conn, _png(tmp_path / "草图.png"))
        got = rd.check_file(conn, row, cfg={"mock": True})
        assert got.sketch is None and "演示模式" in got.said
        assert rd.known(conn, [row]) == {}
    finally:
        conn.close()


def test_detection_needs_a_standard_and_the_feature(monkeypatch):
    from bll.auth import features

    monkeypatch.setattr(company, "active", lambda **_k: None)
    assert not rd.enabled()
    monkeypatch.setattr(company, "active", lambda **_k: fx.standard())
    assert rd.enabled()
    monkeypatch.setattr(rd, "params", lambda: {"detect": False})
    assert not rd.enabled()
    assert ("orders.redraw", "自动制图") in features.PAGE_BY_KEY["orders"].subs
    monkeypatch.setattr(features, "allowed", lambda key, ident=None: key != rd.FEATURE)
    assert not rd.allowed()


def test_the_template_and_the_code_defaults_carry_the_detection_knobs():
    from bll.dwg import sketch_read

    assert {"detect": True, "detect_max_files": 20, "detect_edge": 1024}.items() <= sketch_read.DEFAULTS.items()


# ---------------------------------------------------------------- 卡片

def test_a_marked_file_card_carries_the_key_in_its_corner():
    files = [{"id": 7, "file_name": "草图.jpg", "mtime": None, "created_at": "2026-12-09 10:00:00"},
             {"id": 8, "file_name": "合同.pdf", "mtime": None, "created_at": "2026-12-09 09:00:00"}]
    cards = {c.key: c for c in card_text.file_cards(files, actions={7: rd.ACTION}) if c.is_card}
    assert cards[7].action == "自动制图" and cards[7].corner == "自动制图"
    assert cards[8].action == "" and cards[8].corner == ""
    plain = {c.key: c for c in card_text.file_cards(files) if c.is_card}
    assert plain[7] != cards[7], "键冒出来那一张卡片要重画"


def _grid_with(items):
    from ui.widgets.card_grid import CardGridView, CardListModel

    grid = CardGridView(kind="file")
    grid.setModel(CardListModel(grid, items))
    grid.resize(900, 600)
    grid.show()
    _app.processEvents()
    return grid


def test_clicking_the_corner_key_asks_for_the_action_and_does_not_open_the_card():
    from PySide6.QtTest import QTest

    files = [{"id": 7, "file_name": "草图.jpg", "mtime": None, "created_at": "2026-12-09 10:00:00"}]
    items = card_text.file_cards(files, actions={7: rd.ACTION})
    grid = _grid_with(items)
    try:
        asked, opened, menus = [], [], []
        grid.action_requested.connect(asked.append)
        grid.open_requested.connect(opened.append)
        grid.customContextMenuRequested.connect(menus.append)
        model = grid.model()
        row = next(i for i in range(model.rowCount()) if model.item(i).is_card)
        rect = grid.visualRect(model.index(row, 0))
        act = grid.itemDelegate().action_rect(model.item(row), rect)
        assert not act.isNull() and rect.contains(act) and act.top() < rect.center().y(), "键在卡片右上角"
        QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, act.center())
        assert [it.key for it in asked] == [7] and opened == []
        assert grid.selected_items() and grid.selected_items()[0].key == 7
        QTest.mouseDClick(grid.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, act.center())
        assert opened == [], "在键上连点两下不算「打开」"
        more = grid.itemDelegate().more_rect(rect)
        QTest.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, more.center())
        assert len(menus) == 1 and len(asked) == 1, "「···」照旧是菜单"
        # 没有键的卡片：那一块是空的
        plain = card_text.file_cards(files)
        assert grid.itemDelegate().action_rect(next(c for c in plain if c.is_card), rect).isNull()
        QTest.mouseMove(grid.viewport(), QPoint(act.center()))
    finally:
        grid.deleteLater()


# ---------------------------------------------------------------- 整条：进文件夹 → 冒键 → 点 → 存进这一单

def _orders_page():
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False        # noqa: SLF001
    page._confirm_dialogs = False     # noqa: SLF001
    return page


def _seed_order(tmp_path):
    from bll.store import db

    conn = db.connect()
    try:
        oid = conn.execute("INSERT INTO orders(order_no, customer, project_name) VALUES('JX261209001','甲客户','门店')"
                           ).lastrowid
        conn.commit()
        sketch = _register(conn, _png(tmp_path / "门店草图.png"), order_id=oid)
        chat = _register(conn, _png(tmp_path / "聊天截图.png"), order_id=oid)
        return int(oid), sketch, chat
    finally:
        conn.close()


def _file_cards(page) -> dict:
    model = page._file_grid.model()                                  # noqa: SLF001
    return {model.item(i).key: model.item(i) for i in range(model.rowCount()) if model.item(i).is_card}


def test_the_folder_marks_the_sketch_and_one_click_draws_it_into_the_folder(tmp_path, temp_db, with_standard,
                                                                            vision_ok, monkeypatch):
    from bll import exports
    from bll.dwg import sketch_read
    from bll.store import db

    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    (tmp_path / "exports").mkdir()
    oid, sketch, chat = _seed_order(tmp_path)

    # 新的在前：聊天截图（编号大）先问、答「不是」；草图后问、答「是」
    seq = iter([False, True])
    monkeypatch.setattr(rd, "_ask", lambda data, *, cfg, should_stop=None: rd.Verdict(next(seq)))
    monkeypatch.setattr(sketch_read, "read_sketch",
                        lambda images, std, **kw: sketch_read.SketchRead(spec=fx.spec("四角孔"), ok=True))
    page = _orders_page()
    try:
        page.refresh()
        page.enter_folder(oid)
        cards = _file_cards(page)
        assert cards[sketch["id"]].action == "自动制图" and cards[chat["id"]].action == ""
        said = page.auto_draw(cards[sketch["id"]].row)
        # 配了对外标准（这里两份同一个）：先出公共格式、再出内部格式，两份都存进文件夹（2026-12-12）
        assert "门店草图_对外_" in said and "门店草图_转绘_" in said and "已存进这个文件夹" in said, said
        conn = db.connect()
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT id, src_path, doc_kind, order_id FROM files WHERE src_path LIKE '%.dxf' ORDER BY id")]
        finally:
            conn.close()
        assert len(rows) == 2 and all(r["doc_kind"] == "converted" and r["order_id"] == oid for r in rows)
        assert [Path(r["src_path"]).name.split("_")[1] for r in rows] == ["对外", "转绘"]
        assert all(Path(r["src_path"]).is_file() for r in rows)
        cards = _file_cards(page)
        assert all(r["id"] in cards for r in rows), "「文件」页签里看得到画好的两份"
        assert cards[sketch["id"]].action == "", "画过了，键收回去"
        # 右键还摆「自动制图」（可以再画一张）；聊天截图没有
        assert page._redraw.is_sketch(sketch) and not page._redraw.is_sketch(chat)   # noqa: SLF001
    finally:
        page.deleteLater()


def test_without_a_standard_or_the_feature_nothing_is_checked_and_no_key_shows(tmp_path, temp_db, vision_ok,
                                                                              monkeypatch):
    from bll.auth import features

    oid, sketch, _chat = _seed_order(tmp_path)
    monkeypatch.setattr(company, "active", lambda **_k: None)
    page = _orders_page()
    try:
        page.refresh()
        page.enter_folder(oid)
        assert vision_ok["asked"] == 0 and _file_cards(page)[sketch["id"]].action == ""
        assert page.auto_draw(sketch) == redraw.NO_STANDARD_SAID
    finally:
        page.deleteLater()
    monkeypatch.setattr(company, "active", lambda **_k: fx.standard())
    real = features.allowed
    monkeypatch.setattr(features, "allowed", lambda key, ident=None: key != rd.FEATURE and real(key, ident))
    page = _orders_page()
    try:
        page.refresh()
        page.enter_folder(oid)
        assert vision_ok["asked"] == 0 and _file_cards(page)[sketch["id"]].action == ""
        assert page.auto_draw(sketch) == features.hidden_said(rd.FEATURE)
    finally:
        page.deleteLater()
