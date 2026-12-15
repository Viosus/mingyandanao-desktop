"""明言AI 对话里 PDF 选页（2026-10-24 用户：「ai对话里需要有这个功能。」——整理页「要转的文件」那个框 10-21 起能选页）。

锁这几件：
1. 页码怎么写都认（「3」「2-5」「第 2～3 页」「1，3、5-6」、全角数字），认不出就拒绝，**不猜**；
2. `read_file` / `convert_file` / `check_files` 取件那一下只取那几页（`_fetch` 一处），原件一个字节不动；
3. 两条来路：卡片上选的（`context_files` 里的 `pages`）与话里说的（`pages` 参数），后者压过前者，「全部」= 整份；
4. 要的页超出了这份的页数，一页都没有就停下说清——**不许悄悄把整份交出去**；不是 PDF 的整份读并说一句；
5. 对话页：多页 PDF 的卡片上有「页：全部（N 页）」那一格，选了之后登记时记进名单，登记之后再改也跟着改；
   名单存到本机再读回来，选的页还在；给模型的那条文件提示里说清只选了哪几页。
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

from bll.ai import file_tools                                    # noqa: E402
from bll.ai.tools import TOOLS                                   # noqa: E402
from bll.store import db                                         # noqa: E402
from tests.every_row import every_row


def ToolContext(**kw):                                              # noqa: N802
    """工具拿到的上下文只读这几格（file_tools 一律 getattr），用不着建一整个 `tools.ToolContext`。"""
    from types import SimpleNamespace

    return SimpleNamespace(context_files=kw.get("context_files", []), outputs=[], should_stop=None)


@pytest.fixture()
def conn(tmp_path):
    c = db.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _pdf(tmp_path, pages: int = 3, name: str = "下单资料.pdf") -> Path:
    """一份每页写着不同字的 PDF：PAGE-1 / PAGE-2 / …（读出来哪几页一眼分得清）。"""
    from reportlab.pdfgen import canvas

    p = tmp_path / name
    c = canvas.Canvas(str(p))
    for i in range(pages):
        c.drawString(72, 720, f"PAGE-{i + 1} glass order line number {i + 1}{i + 1}{i + 1}{i + 1}")
        c.showPage()
    c.save()
    return p


def _file(conn, path: Path, name: str = "") -> int:
    cur = conn.execute("INSERT INTO files(sha256, src_path, kind, doc_kind) VALUES(?,?,?,?)",
                       ("p" * 64, str(path), "file", "contract"))
    conn.commit()
    return int(cur.lastrowid)


def _serve(monkeypatch, path) -> None:
    from bll.store import blobs

    monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: (str(path), ""))


# ---------------------------------------------------------------- 页码怎么写

@every_row("spec, want", [
    ("3", [2]),
    ("2-5", [1, 2, 3, 4]),
    ("第2～3页", [1, 2]),
    ("第 2 到 3 页", [1, 2]),
    ("1，3、5-6", [0, 2, 4, 5]),
    ("２－３", [1, 2]),
    ([2, 4], [1, 3]),
    (3, [2]),
    ("全部", None),
    ("", None),
])
def test_page_numbers_are_read_the_ways_people_write_them(spec, want):
    assert file_tools.parse_pages(spec) == want


@every_row("spec", ["abc", "0", "5-2", "第三页", "1-99999"])
def test_page_numbers_that_do_not_parse_are_refused_not_guessed(spec):
    with pytest.raises(ValueError):
        file_tools.parse_pages(spec)


def test_per_file_pages_only_touch_the_named_files():
    ctx = ToolContext(context_files=[{"file_id": 7, "name": "a.pdf", "batch": True, "pages": [0], "page_total": 4}])
    got, why = file_tools._page_map({"pages": "#5:2;#6:1-2"}, ctx, [5, 6, 7])   # noqa: SLF001
    assert why == ""
    assert got == {5: [1], 6: [0, 1], 7: [0]}         # 7 照卡片上选的


def test_the_three_file_tools_take_pages():
    for name in ("read_file", "convert_file", "check_files"):
        assert "pages" in TOOLS[name].parameters["properties"], name


# ---------------------------------------------------------------- 取件只取那几页

def test_read_file_reads_only_the_pages_asked_for(conn, tmp_path, monkeypatch):
    src = _pdf(tmp_path)
    before = src.read_bytes()
    _serve(monkeypatch, src)
    fid = _file(conn, src)

    raw = file_tools.read_file(conn, {"file_id": fid, "pages": "2"})

    assert "PAGE-2" in raw
    assert "PAGE-1" not in raw and "PAGE-3" not in raw
    assert "只取了第 2 页" in raw
    assert src.read_bytes() == before                 # 原件一个字节不动


def test_the_card_pick_applies_when_the_model_gives_no_pages(conn, tmp_path, monkeypatch):
    src = _pdf(tmp_path)
    _serve(monkeypatch, src)
    fid = _file(conn, src)
    ctx = ToolContext(context_files=[{"file_id": fid, "name": "下单资料.pdf", "batch": True,
                                      "pages": [2], "page_total": 3}])

    raw = file_tools.read_file(conn, {}, ctx)

    assert "PAGE-3" in raw and "PAGE-1" not in raw and "PAGE-2" not in raw


def test_pages_said_in_words_beat_the_card_pick_and_whole_means_whole(conn, tmp_path, monkeypatch):
    src = _pdf(tmp_path)
    _serve(monkeypatch, src)
    fid = _file(conn, src)
    ctx = ToolContext(context_files=[{"file_id": fid, "name": "下单资料.pdf", "batch": True,
                                      "pages": [2], "page_total": 3}])

    first = file_tools.read_file(conn, {"pages": "1"}, ctx)
    assert "PAGE-1" in first and "PAGE-3" not in first

    whole = file_tools.read_file(conn, {"pages": "全部"}, ctx)
    assert all(f"PAGE-{i}" in whole for i in (1, 2, 3))


def test_pages_past_the_end_stop_and_say_so(conn, tmp_path, monkeypatch):
    """说了要第 7 页、却悄悄把整份交出去，模型会把别的页当成第 7 页来答。"""
    src = _pdf(tmp_path)
    _serve(monkeypatch, src)
    fid = _file(conn, src)

    raw = file_tools.read_file(conn, {"file_id": fid, "pages": "7"})

    assert "只有 3 页" in raw and "PAGE-" not in raw


def test_some_pages_past_the_end_are_named_and_the_rest_read(conn, tmp_path, monkeypatch):
    src = _pdf(tmp_path)
    _serve(monkeypatch, src)
    fid = _file(conn, src)

    raw = file_tools.read_file(conn, {"file_id": fid, "pages": "3,9"})

    assert "PAGE-3" in raw and "PAGE-1" not in raw
    assert "第 9 页没有" in raw


def test_a_file_that_is_not_a_pdf_is_read_whole_and_said_so(conn, tmp_path, monkeypatch):
    src = tmp_path / "下单资料.txt"
    src.write_text("客户：山东冠鲁\n", encoding="utf-8")
    _serve(monkeypatch, src)
    fid = _file(conn, src)

    raw = file_tools.read_file(conn, {"file_id": fid, "pages": "2"})

    assert "山东冠鲁" in raw and "不是 PDF" in raw


def test_page_numbers_that_do_not_parse_stop_the_tool(conn, tmp_path, monkeypatch):
    src = _pdf(tmp_path)
    _serve(monkeypatch, src)
    fid = _file(conn, src)

    raw = file_tools.read_file(conn, {"file_id": fid, "pages": "第三页"})

    assert "pages 没认出来" in raw and "PAGE-" not in raw


def test_convert_and_check_hand_on_only_the_picked_pages(conn, tmp_path, monkeypatch):
    """转格式、核对拿到的也是只有那几页的那一份（同 `_fetch` 一处）。"""
    from bll.check import from_files
    from bll.formats import any_export
    from bll.formats.pdf_rotate import page_count

    src = _pdf(tmp_path)
    _serve(monkeypatch, src)
    fid = _file(conn, src)
    seen: dict = {}

    def _fake_text(paths, **kw):
        seen["convert"] = [page_count(p) for p in paths]
        out = tmp_path / "out.txt"
        out.write_text("好了", encoding="utf-8")
        return str(out), "好了。"

    monkeypatch.setattr(any_export, "export_text_file", _fake_text)
    file_tools.convert_file(conn, {"file_ids": [fid], "target": "text", "pages": "1-2"}, ToolContext())
    assert seen["convert"] == [2]

    real_read = from_files.read_box

    def _spy(paths, **kw):
        seen["check"] = [page_count(p) for p in paths]
        return real_read(paths, **kw)

    monkeypatch.setattr(from_files, "read_box", _spy)
    file_tools.check_files(conn, {"file_ids": [fid], "pages": "3"}, ToolContext())
    assert seen["check"] == [1]


# ---------------------------------------------------------------- 名单与给模型的提示

def test_the_session_file_list_keeps_the_pick(tmp_path):
    from bll.ai import session_files

    session_files.save(3, [{"file_id": 9, "name": "a.pdf", "seq": 1, "pages": [3, 1, 1], "page_total": 6},
                           {"file_id": 10, "name": "b.xls", "seq": 1}], 1)
    files, sends = session_files.load(3)

    assert files == [{"file_id": 9, "name": "a.pdf", "seq": 1, "pages": [1, 3], "page_total": 6},
                     {"file_id": 10, "name": "b.xls", "seq": 1}]
    assert sends == 1


def test_the_note_to_the_model_says_which_pages_were_picked():
    from bll.ai.chat_service import context_files_note

    note = context_files_note([{"file_id": 9, "name": "a.pdf", "batch": True, "pages": [1, 2], "page_total": 6},
                               {"file_id": 10, "name": "b.xls", "batch": True}])
    assert "#9 a.pdf（用户只选了第 2-3 页，共 6 页）" in note
    assert "不传 pages 就只用那几页" in note

    plain = context_files_note([{"file_id": 10, "name": "b.xls", "batch": True}])
    assert "pages" not in plain                       # 没选页的时候那句话一个字节不变


# ---------------------------------------------------------------- 对话页上的卡片

@pytest.fixture()
def qt_app():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


class _FakeDialog:
    """平铺选页窗的替身：按下就选第 2 页（从 0 数是 1）。"""

    picked = [1]

    def __init__(self, path, *, selected=None, display_name="", parent=None):
        self.selected = selected

    def exec(self):
        from PySide6.QtWidgets import QDialog

        return QDialog.DialogCode.Accepted

    def pages(self):
        return list(self.picked)

    def deleteLater(self):
        pass


def test_a_multi_page_pdf_card_offers_the_page_picker(qt_app, tmp_path):
    from ui.widgets.file_drop import FileDropCard

    from PySide6.QtWidgets import QPushButton

    many = FileDropCard(str(_pdf(tmp_path, 3)))
    btn = many.findChild(QPushButton, "fileDropPages")
    assert btn is not None and btn.text() == "页：全部（3 页）"

    one = FileDropCard(str(_pdf(tmp_path, 1, name="一页.pdf")))
    assert one.findChild(QPushButton, "fileDropPages") is None

    txt = tmp_path / "下单.txt"
    txt.write_text("x", encoding="utf-8")
    assert FileDropCard(str(txt)).page_total == 0


def test_picking_pages_on_the_card(qt_app, tmp_path, monkeypatch):
    from ui.widgets import pdf_pages_dialog
    from ui.widgets.file_drop import FileDropCard

    monkeypatch.setattr(pdf_pages_dialog, "PdfPagesDialog", _FakeDialog)
    card = FileDropCard(str(_pdf(tmp_path, 3)))
    fired: list = []
    card.pages_changed.connect(lambda: fired.append(1))
    from PySide6.QtWidgets import QPushButton

    btn = card.findChild(QPushButton, "fileDropPages")

    btn.click()

    assert card.pages() == [1] and btn.text() == "页：2（共 3 页）" and fired == [1]
    card.set_pages([0, 1, 2])                          # 全选 = 整份
    assert card.pages() is None and btn.text() == "页：全部（3 页）"


def test_the_chat_page_records_the_pick_and_follows_later_changes(qt_app, tmp_path, monkeypatch):
    from activity.chat_activity import ChatActivity
    from bll.sources.importer import ImportResult

    db.connect(str(tmp_path / "c.db")).close()
    page = ChatActivity()
    page._session_id = 4                                                   # noqa: SLF001
    monkeypatch.setattr("bll.sources.importer.import_file",
                        lambda conn, path, **kw: ImportResult(True, 21, "登记了。"))
    from ui.widgets.file_drop import FileDropCard

    src = str(_pdf(tmp_path, 4))
    page.offer_files([src])                                                # 放进来就登记（2026-12-13）
    card = page.findChildren(FileDropCard)[-1]
    assert page.context_files() == [{"file_id": 21, "name": "下单资料.pdf", "batch": True}]
    card.set_pages([1, 2])

    assert page.context_files() == [{"file_id": 21, "name": "下单资料.pdf", "batch": True,
                                     "pages": [1, 2], "page_total": 4}]
    # 登记之后再改：名单跟着改；改回整份就不再带那两格
    card.set_pages([3])
    assert page.context_files()[0]["pages"] == [3]
    card.set_pages(None)
    assert page.context_files() == [{"file_id": 21, "name": "下单资料.pdf", "batch": True}]

    # 存到本机再读回来：选的页还在
    card.set_pages([0])
    again = ChatActivity()
    again._session_id = 4                                                  # noqa: SLF001
    assert again.context_files()[0]["pages"] == [0]
