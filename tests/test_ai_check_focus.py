"""明言AI 的 `check_files` 也认核对要求（2026-11-04 用户「这一点需要在ai会话窗里面也能做到」）。

三条路：用户的原话（`focus`，按词表认）、模型读成的（`aspects` / `skip` / `items`，程序再核一遍）、
对话里文件卡片上「核对项」勾的（`context_files[].check`）。判据都是 `bll/check/focus` 那一份，与核对页同。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.ai import file_tools  # noqa: E402
from bll.ai.tools import TOOLS, ToolContext  # noqa: E402
from bll.store import db  # noqa: E402

A_CSV = "玻璃编号,宽,高,数量\nBL-1,1000,2000,2\nBL-2,1500,2000,1\nBL-3,1200,2000,1\n"
B_CSV = "玻璃编号,宽,高,数量\nBL-1,1000,2000,2\nBL-2,1510,2000,1\nBL-3,1200,2000,4\n"


@pytest.fixture()
def conn(tmp_path):
    c = db.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


@pytest.fixture()
def two(conn, tmp_path, monkeypatch):
    """两份逐片表登记进库（取件直接给本机那一份）。回 (甲的编号, 乙的编号)。"""
    from bll.store import blobs

    ids = []
    for name, body in (("甲.csv", A_CSV), ("乙.csv", B_CSV)):
        p = tmp_path / name
        p.write_text(body, encoding="utf-8-sig")
        cur = conn.execute("INSERT INTO files(sha256, src_path, kind, doc_kind) VALUES(?,?,?,?)",
                           ("x" * 64, str(p), "file", "material"))
        ids.append(int(cur.lastrowid))
    conn.commit()
    by_id = {fid: str(tmp_path / n) for fid, n in zip(ids, ("甲.csv", "乙.csv"))}
    monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: (by_id[int(row["id"])], ""))
    return ids[0], ids[1]


def _ctx(files=()):
    return ToolContext(session_id=1, mode="normal", source_ref="", context_files=list(files))


def _check(conn, args, ctx=None):
    return file_tools.check_files(conn, args, ctx)


def test_without_a_focus_both_problems_are_reported(conn, two):
    a, b = two
    said = _check(conn, {"file_ids": [a], "compare_with": [b]})
    assert "发现 2 处问题：" in said, said
    assert "BL-2" in said and "BL-3" in said


def test_the_users_own_words_narrow_the_report(conn, two):
    a, b = two
    said = _check(conn, {"file_ids": [a], "compare_with": [b], "focus": "只核 BL-3"})
    assert "这一次只核编号 BL-3。" in said, said
    body = said.split("发现 1 处问题：", 1)[1]
    assert "BL-3" in body and "BL-2" not in body
    assert "另有 1 处问题不在这次要求里，没摆出来。" in said


def test_aspects_the_model_read_out_are_checked_by_the_program(conn, two):
    a, b = two
    said = _check(conn, {"file_ids": [a], "compare_with": [b], "aspects": ["qty", "不认得的"]})
    assert "这一次只核数量。" in said, said
    body = said.split("发现 1 处问题：", 1)[1]
    assert "BL-3" in body and "BL-2" not in body


def test_items_not_in_the_boxes_are_said_not_guessed(conn, two):
    a, b = two
    said = _check(conn, {"file_ids": [a], "compare_with": [b], "items": ["BL-999"]})
    assert "BL-999" in said and "没有这几个编号" in said, said


def test_a_pick_from_the_file_card_narrows_the_report(conn, two):
    a, b = two
    ctx = _ctx([{"file_id": b, "name": "乙.csv", "check": {"items": ["BL-2"], "aspects": [], "columns": []}}])
    said = _check(conn, {"file_ids": [a], "compare_with": [b]}, ctx)
    assert "这一次只核编号 BL-2。" in said, said
    body = said.split("发现 1 处问题：", 1)[1]
    assert "BL-2" in body and "BL-3" not in body


def test_the_tool_declares_the_focus_fields_with_the_program_aspect_keys():
    from bll.check.focus import ASPECT_KEYS

    props = TOOLS["check_files"].parameters["properties"]
    assert props["focus"]["type"] == "string"
    assert set(props["aspects"]["items"]["enum"]) == set(ASPECT_KEYS)
    assert set(props["skip"]["items"]["enum"]) == set(ASPECT_KEYS)
    assert props["items"]["items"]["type"] == "string"


def test_the_check_pick_survives_the_session_file_row():
    """名单里那一条只整形（三格、字串列表）；样子认不认得交给 `bll/check/focus`（那边只认那几个键）。"""
    from bll.ai import session_files

    raw = {"items": ["BL-2", "", 7], "aspects": ["size", "乱写"], "columns": ["宽"], "别的": 1}
    assert session_files.clean_check(raw) == {"items": ["BL-2", "7"], "aspects": ["size", "乱写"], "columns": ["宽"]}
    assert session_files.clean_check({"items": []}) == {}
    assert session_files.clean_check("不是字典") == {}
    row = session_files._row({"file_id": 3, "name": "乙.csv", "check": raw})        # noqa: SLF001
    assert row["check"]["items"] == ["BL-2", "7"]
    assert "check" not in session_files._row({"file_id": 3, "name": "乙.csv"})     # noqa: SLF001


def test_an_unknown_aspect_in_a_pick_is_ignored(conn, two):
    a, b = two
    ctx = _ctx([{"file_id": b, "name": "乙.csv", "check": {"items": [], "aspects": ["乱写"], "columns": []}}])
    said = _check(conn, {"file_ids": [a], "compare_with": [b]}, ctx)
    assert "发现 2 处问题：" in said, said


# ---------------------------------------------------------------- 对话里文件卡片上的「核对项」

def test_the_file_card_reads_the_file_and_remembers_what_was_ticked(tmp_path):
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication, QPushButton

    _app = QApplication.instance() or QApplication([])
    from ui.widgets.file_drop import FileDropCard

    src = tmp_path / "乙.csv"
    src.write_text(B_CSV, encoding="utf-8-sig")
    card = FileDropCard(str(src))
    card._exec_dialogs = False                                    # noqa: SLF001
    btn = card.findChild(QPushButton, "fileDropCheck")
    assert btn is not None and btn.text() == "核对项：全部"

    seen = []
    card.check_changed.connect(lambda: seen.append(card.check_pick()))
    btn.click()
    w = card._catalog_worker                                      # noqa: SLF001
    assert w is not None
    w.wait(10000)
    for _ in range(5):
        QApplication.processEvents()
    dlg = card._check_dialog                                      # noqa: SLF001
    assert dlg is not None and dlg._table.rowCount() == 3         # noqa: SLF001
    dlg.set_all(False)
    dlg.set_row_checked("BL-2", True)
    card.set_check_pick(dlg.pick())
    dlg.deleteLater()
    assert seen == [{"items": ["BL-2"]}]
    assert btn.text() == "核对项：1 个编号（共 3 个）"
    # 一样的再设一次不发信号
    card.set_check_pick({"items": ["BL-2"]})
    assert len(seen) == 1
    card.deleteLater()


def test_a_scan_card_has_no_pick_button(tmp_path):
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PIL import Image
    from PySide6.QtWidgets import QApplication, QPushButton

    _app = QApplication.instance() or QApplication([])
    from ui.widgets.file_drop import FileDropCard

    png = tmp_path / "照片.png"
    Image.new("RGB", (8, 8), (255, 255, 255)).save(str(png))
    card = FileDropCard(str(png))
    assert card.findChild(QPushButton, "fileDropCheck") is None
    card.deleteLater()


def test_the_chat_page_records_the_check_pick_and_follows_later_changes(tmp_path, monkeypatch):
    import os

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    _app = QApplication.instance() or QApplication([])
    from activity.chat_activity import ChatActivity
    from bll.sources.importer import ImportResult

    db.connect(str(tmp_path / "c.db")).close()
    page = ChatActivity()
    page._session_id = 5                                                   # noqa: SLF001
    monkeypatch.setattr("bll.sources.importer.import_file",
                        lambda conn, path, **kw: ImportResult(True, 31, "登记了。"))
    src = tmp_path / "乙.csv"
    src.write_text(B_CSV, encoding="utf-8-sig")
    page.offer_files([str(src)])
    card = page._drop_cards[str(src)]                                      # noqa: SLF001
    card.set_check_pick({"items": ["BL-3"]})

    page._on_file_decided("register", str(src))                            # noqa: SLF001
    assert page.context_files() == [{"file_id": 31, "name": "乙.csv", "batch": True,
                                     "check": {"items": ["BL-3"]}}]
    # 登记之后再改：名单跟着改；改回全部就不再带那一格
    card.set_check_pick({"items": ["BL-1", "BL-2"]})
    assert page.context_files()[0]["check"] == {"items": ["BL-1", "BL-2"]}
    card.set_check_pick({})
    assert page.context_files() == [{"file_id": 31, "name": "乙.csv", "batch": True}]
    page.deleteLater()


def test_the_note_to_the_model_names_what_was_ticked():
    from bll.ai.chat_service import context_files_note

    note = context_files_note([{"file_id": 31, "name": "乙.csv", "batch": True,
                                "check": {"items": ["BL-3"], "aspects": ["size"]}}])
    assert "乙.csv" in note and "BL-3" in note and "核对时只核" in note, note
