"""整理页「要转的文件」框底下的「临时信息」小文本框（2026-10-05，离屏）。

用户原话：「整理功能里面的文件筐里面需要有一个小文本框可以写一些临时得到的信息，而不是非得写进文件
再上传文件」。拍板：当成多一份来源；只有这段字、一份文件都没有也能转；字一直留着直到人自己删；
不存库、不上传。

这份用例盯着的几件：
- 写了临时信息再转：它真的交到 `read_contents` 手上，并且在给模型的原文里**排在文件后面**、标题同别的份；
- 数字回查把临时信息里的数当原文（`check_numbers` 不说「找不到」）；
- 只有临时信息：要模型整理的那几条照转（产物叫「临时信息_…」、来源写临时信息），
  转 DXF / 转图片 / 原样纯文字拦下并说一句原因；
- 有文件时用不上它的转法：照常只转文件，结果后面说一次「临时信息这一次没用上。」；
- 拿掉文件、清空框、转完：字都还在；
- 不存：数据盘与库里找不到它；
- 核对页的框没有这个小文本框；眼睛的整理小窗借走框再还回来，字原样在；
- 首页交过来一批文件直接开跑的那一趟不用它。

复核补的（2026-10-05）：
- 扫描件 / 图片 + 临时信息：订货明细（`to_table`）、厂里版式（`ai_form`）、「其他」（`custom_form`）
  三条都先把原件抄成字、抄出来的排在临时信息前面——原先 `to_table` 只看到那一句临时信息；
- 一份整页扫描的 PDF + 临时信息仍整份直发（不退成只渲染前 5 页）；
- 临时信息很长时最多占上限的一半，文件那一段留得下；
- 从别的框拖到小文本框上的文件回 Move（那边拿掉），框亮着；只拖一段字的不归框收；
- 眼睛小窗里转出来一份就滚到产物那一栏；
- 「不存」扫到 xlsx / docx 里面，厂里版式那条（两份回执）也扫。

用户拍板补的（2026-10-05「临时信息与原件冲突时以临时信息为准，结果里说清哪几格按它填的」）：
- 提示词说清冲突时以临时信息为准——**只在临时信息旁边有文件时**；不写临时信息、只有临时信息时一个字节不变；
- 模型照临时信息填了交期：结果里点名「交货时间」（叫法取模板上那一格）；值一个字不改；
- 判据是程序回原文比的：两边都有的不点名；日期被归一写法之后照样认得出（比月、日）；
- 不写临时信息 / 只有临时信息：不说这一句；「其他」那条、整理成文那条同样点名；
- 逐片明细是程序照 Excel 读的那一种：临时信息点名了哪一片，说一句没按它改。
"""

from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QPlainTextEdit  # noqa: E402
from tests.probes_pages import wait_workers  # noqa: E402

_app = QApplication.instance() or QApplication([])

#: 写进临时信息的一句话：带一个原文件里没有的数（回查要认它）和一个认得出的记号（扫盘扫库找它）
_MARK = "临时记号QX7731"
_NOTES = f"{_MARK}\n客户电话 13912345678，交期 10 月 8 日，加急 4 片"


def _txt(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


# ---------------------------------------------------------------- 页面

@pytest.fixture
def page(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "notes.db")
    db_mod.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))
    from activity.format_activity import FormatActivity

    p = FormatActivity()
    p._exec_dialogs = False        # noqa: SLF001
    p.refresh()
    p.show()
    p._db_path_for_test = db_path  # noqa: SLF001 - 给「不存」那条扫库用
    yield p
    wait_workers(p)
    p.close()
    p.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def _type_notes(page, text: str = _NOTES) -> None:
    edit = page._src_box._notes                               # noqa: SLF001
    assert edit is not None, "「要转的文件」框底下没有临时信息小文本框"
    edit.setFocus()
    edit.setPlainText(text)
    _app.processEvents()


def _choose(page, target: str, option: str = "") -> None:
    assert page.choose_target(target, option) == ""
    _app.processEvents()


def _fake_model(monkeypatch, seen: dict, *, answer: dict | None = None) -> None:
    """把模型换成一个记下提示词的假模型（全套测试本来就不联网，这里只为看提示词）。"""
    from bll.formats import ai_convert

    def fake_ask(prompt, **_kw):
        seen.setdefault("prompts", []).append(prompt)
        return (answer or {"doc_type": "整理结果",
                           "fields": [{"name": "客户电话", "value": "13912345678"}],
                           "tables": [{"title": "明细", "headers": ["项目", "片数"],
                                       "rows": [["加急", "4"]]}],
                           "texts": []}), ""

    monkeypatch.setattr(ai_convert, "_ask_text", fake_ask)


def _spy_read_contents(monkeypatch, calls: list) -> None:
    from bll.formats import any_export

    real = any_export.read_contents

    def spy(paths, **kw):
        calls.append({"paths": [str(p) for p in paths], "notes": kw.get("notes")})
        return real(paths, **kw)

    monkeypatch.setattr(any_export, "read_contents", spy)


def _confirm_and_wait(page) -> str:
    page._on_confirm()                                        # noqa: SLF001
    wait_workers(page, 60000)
    for _ in range(5):
        _app.processEvents()
    return page._hint.text()                                  # noqa: SLF001


# ---------------------------------------------------------------- bll：并进内容

def test_the_page_and_bll_call_it_by_the_same_name() -> None:
    """页面不在模块级 import bll，名字各写一份——两边不一样时标题与产物名对不上。"""
    from activity import format_activity
    from bll.formats.content import NOTES_NAME

    assert format_activity._NOTES_NAME == NOTES_NAME == "临时信息"   # noqa: SLF001


def test_notes_become_the_last_part_after_the_files(tmp_path) -> None:
    from bll.formats.content import NOTES_NAME, read_contents

    a = _txt(tmp_path / "甲料单.txt", "编号 BL-01 高 1200")
    got = read_contents([a], notes=_NOTES)
    assert got.ok and got.kind == "multi"
    head_file = "【第 1 份 / 共 2 份：甲料单.txt】"
    head_notes = f"【第 2 份 / 共 2 份：{NOTES_NAME}】"
    assert head_file in got.text and head_notes in got.text
    assert got.text.index(head_file) < got.text.index("BL-01") < got.text.index(head_notes) \
        < got.text.index(_MARK)
    assert got.parts[-1].text == _NOTES.strip() and got.parts[-1].zh == "手写的临时信息"
    assert "临时信息" in got.note


def test_notes_alone_are_one_text_part(tmp_path) -> None:
    from bll.formats.content import NOTES_NAME, read_contents

    got = read_contents([], notes="  " + _NOTES + "\n\n")
    assert got.ok and got.kind == "text" and got.fmt == "txt"
    assert got.text == _NOTES.strip()
    assert got.path == NOTES_NAME and got.zh == "手写的临时信息"
    # 空白不算写了：老行为一个字节不变
    assert not read_contents([], notes="  \n ").ok
    a = _txt(tmp_path / "乙.txt", "合同号 JX2026")
    assert read_contents([a], notes="   ").text == read_contents([a]).text == "合同号 JX2026"


def test_long_files_are_cut_before_the_notes_are(tmp_path, monkeypatch) -> None:
    """几份加起来超上限时截的是文件那一段的尾巴，人手写的那几句一个字不少。"""
    from bll.formats import content as content_mod

    monkeypatch.setattr(content_mod, "_cfg", lambda: {"text": {"max_chars": 200}})
    a = _txt(tmp_path / "长.txt", "很长的一段" * 200)
    got = content_mod.read_contents([a], notes=_NOTES)
    assert got.truncated and len(got.text) <= 200
    assert got.text.rstrip().endswith(_NOTES.strip())


def test_numbers_written_in_the_notes_count_as_in_the_original(tmp_path) -> None:
    from bll.formats.ai_convert import check_numbers
    from bll.formats.content import read_contents

    a = _txt(tmp_path / "甲.txt", "编号 BL-01 高 1200")
    got = read_contents([a], notes=_NOTES)
    assert check_numbers([["加急", "4", "13912345678"]], got.text) == []
    assert check_numbers([["多出来的", "987654"]], got.text), "原文与临时信息里都没有的数要报"


# ---------------------------------------------------------------- 界面：写了临时信息再转

def test_typed_notes_reach_read_contents_and_the_prompt_after_the_files(page, tmp_path,
                                                                        monkeypatch) -> None:
    calls: list = []
    seen: dict = {}
    _spy_read_contents(monkeypatch, calls)
    _fake_model(monkeypatch, seen)
    a = _txt(tmp_path / "甲料单.txt", "编号 BL-01 高 1200 宽 800")
    page.open_path(str(a))
    _type_notes(page)
    _choose(page, "xlsx", "")
    assert page._confirm_btn.isEnabled()                      # noqa: SLF001
    said = _confirm_and_wait(page)
    assert calls and calls[-1]["notes"] == _NOTES.strip(), calls
    assert calls[-1]["paths"] == [str(a)]
    prompt = seen["prompts"][-1]
    assert prompt.index("甲料单.txt") < prompt.index("BL-01") < prompt.index("：临时信息】") \
        < prompt.index(_MARK), "临时信息要排在文件后面、标题同别的份"
    assert "没用上" not in said, said


def test_notes_alone_convert_for_a_model_target(page, monkeypatch) -> None:
    from openpyxl import load_workbook

    seen: dict = {}
    _fake_model(monkeypatch, seen)
    _type_notes(page)
    _choose(page, "xlsx", "")
    assert page._convert_blocked("xlsx") == ""                # noqa: SLF001
    assert page._confirm_btn.isEnabled()                      # noqa: SLF001
    said = _confirm_and_wait(page)
    assert "已整理成 Excel" in said, said
    assert _MARK in seen["prompts"][-1]
    out = sorted(Path(str(_out_root())).glob("临时信息_整理_*.xlsx"))
    assert out, "只有临时信息时产物要叫「临时信息_…」"
    wb = load_workbook(out[-1], read_only=True)
    notes = [str(c) for row in wb["说明"].iter_rows(values_only=True) for c in row if c]
    assert "来源：临时信息" in notes, notes
    assert "这份文件是：手写的临时信息" in notes, notes


def _out_root() -> Path:
    from bll.exports import export_root

    return Path(export_root())


def test_notes_alone_fill_a_factory_layout(page, monkeypatch) -> None:
    """厂里的版式（合同）走「填 → 问缺漏 → 落文件」那条：只有临时信息也照填，交给 bll 的是空的文件清单 + 那段字。"""
    from bll.formats import any_export

    got: dict = {}

    def fake_plan(src, **kw):
        got["src"], got["notes"], got["layout"] = list(src), kw.get("notes"), kw.get("layout_key")
        return any_export.DocPlan(note="假的，不往下落文件")

    monkeypatch.setattr(any_export, "plan_doc_with_layout", fake_plan)
    _type_notes(page)
    _choose(page, "xlsx", "contract")
    assert page._current_option() == "contract"               # noqa: SLF001
    assert page._confirm_btn.isEnabled()                       # noqa: SLF001
    said = _confirm_and_wait(page)
    assert got == {"src": [], "notes": _NOTES.strip(), "layout": "contract"}, got
    assert said == "假的，不往下落文件"


@pytest.mark.parametrize("target,why", [
    ("dxf", "框里只有临时信息，转不了 DXF。"),
    ("image", "框里只有临时信息，出不了图片。"),
])
def test_notes_alone_are_blocked_for_file_only_targets(page, target, why) -> None:
    _type_notes(page)
    _choose(page, target)
    assert page._convert_blocked(target) == why               # noqa: SLF001
    assert not page._confirm_btn.isEnabled()                  # noqa: SLF001
    assert page._hint.text() == why                           # noqa: SLF001


def test_notes_alone_grey_out_raw_text_and_default_to_the_model(page) -> None:
    _type_notes(page)
    # 人在「转成什么格式」里换到提取文字（不经 `choose_target`：它会照传进来的值硬选一条）
    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("text"))   # noqa: SLF001
    _app.processEvents()
    combo = page._layout_combo                                # noqa: SLF001
    assert combo.currentData() == "ai_txt", "第二个框缺省要落在能转的那一条上"
    raw = [i for i in range(combo.count()) if combo.itemData(i) == ""]
    assert raw and not combo.model().item(raw[0]).isEnabled(), "原样纯文字要灰着"
    assert page._convert_blocked("text") == ""                # noqa: SLF001
    combo.setCurrentIndex(raw[0])
    assert page._convert_blocked("text") == "框里只有临时信息，原样纯文字只抽文件里的字。"   # noqa: SLF001


def test_typing_into_the_notes_turns_the_confirm_button_on_and_off(page) -> None:
    """目标先选好、再敲字：有字那一下确认键就亮，删光了又灰；转不了的目标当场说原因。"""
    _choose(page, "xlsx", "")
    assert not page._confirm_btn.isEnabled()                   # noqa: SLF001
    _type_notes(page)
    assert page._confirm_btn.isEnabled(), "写了临时信息，转 Excel 要能点"   # noqa: SLF001
    _type_notes(page, "")
    assert not page._confirm_btn.isEnabled()                   # noqa: SLF001
    _choose(page, "dxf")
    assert page._hint.text() == ""                              # noqa: SLF001 - 闲着不写字
    _type_notes(page)
    assert page._hint.text() == "框里只有临时信息，转不了 DXF。"   # noqa: SLF001
    _type_notes(page, "")
    assert page._hint.text() == "", "临时信息删光了，那句「转不了」要撤掉"   # noqa: SLF001


def test_empty_box_and_empty_notes_still_say_no_file(page) -> None:
    _type_notes(page, "   \n  ")
    assert page._convert_blocked("xlsx") == "框里还没有文件。"   # noqa: SLF001
    assert not page._confirm_btn.isEnabled()                   # noqa: SLF001


def test_file_only_route_says_once_that_the_notes_were_not_used(page, tmp_path, monkeypatch) -> None:
    calls: list = []
    _spy_read_contents(monkeypatch, calls)
    a = _txt(tmp_path / "丙.txt", "合同号 JX2026")
    page.open_path(str(a))
    _type_notes(page)
    _choose(page, "text", "")                                  # 原样纯文字：零模型抽文件里的字
    said = _confirm_and_wait(page)
    assert "已提取文字" in said, said
    assert said.count("临时信息这一次没用上。") == 1, said
    assert calls and calls[-1]["notes"] is None, "原样纯文字不收临时信息"
    product = sorted(_out_root().glob("丙_文字_*.txt"))[-1]
    assert _MARK not in product.read_text(encoding="utf-8-sig")


# ---------------------------------------------------------------- 字一直留着、也不存

def test_notes_survive_removing_files_and_converting(page, tmp_path, monkeypatch) -> None:
    _fake_model(monkeypatch, {})
    a = _txt(tmp_path / "丁.txt", "一")
    b = _txt(tmp_path / "戊.txt", "二")
    page.open_paths([str(a), str(b)])
    _type_notes(page)
    page._src_box.remove_path(str(a))                          # noqa: SLF001
    assert page._src_box.notes_text() == _NOTES                # noqa: SLF001
    page._src_box.clear_files()                                # noqa: SLF001
    _app.processEvents()
    assert page._src_box.notes_text() == _NOTES                # noqa: SLF001
    _choose(page, "xlsx", "")
    assert page._confirm_btn.isEnabled(), "框空了、临时信息还在，转 Excel 要照样能点"   # noqa: SLF001
    _confirm_and_wait(page)
    assert page._src_box.notes_text() == _NOTES, "转完字要还在"   # noqa: SLF001


def _files_under(root: Path) -> list[Path]:
    return [p for p in root.rglob("*") if p.is_file()]


def _mark_in_bytes(data: bytes) -> bool:
    for enc in ("utf-8", "utf-16-le", "gbk"):
        try:
            if _MARK.encode(enc) in data:
                return True
        except UnicodeEncodeError:
            continue
    return False


def _mark_in_file(path: Path) -> bool:
    """按字节扫；xlsx / docx 是 zip 压过的，按字节扫不到里面，拆开逐个成员再扫（复核补）。"""
    import io
    import zipfile

    data = path.read_bytes()
    if _mark_in_bytes(data):
        return True
    if data[:2] == b"PK":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                return any(_mark_in_bytes(z.read(name)) for name in z.namelist())
        except zipfile.BadZipFile:
            return False
    return False


def _assert_nothing_stored(db_path: str | None = None) -> None:
    from bll.config import data_root, user_config_dir
    from bll.formats import convert_log

    roots = [Path(data_root()), Path(user_config_dir())]
    log = convert_log.log_path()
    if log is not None:
        roots.append(Path(log).parent)
    for root in roots:
        for f in _files_under(root):
            assert not _mark_in_file(f), f"临时信息被存进了 {f}"
    if db_path is not None:
        assert _mark_in_db(db_path) == []


def _mark_in_db(db_path: str) -> list[str]:
    hits = []
    conn = sqlite3.connect(db_path)
    try:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        for t in tables:
            for row in conn.execute(f'SELECT * FROM "{t}"'):
                if any(_MARK in str(v) for v in row if v is not None):
                    hits.append(t)
    finally:
        conn.close()
    return hits


def test_notes_are_never_stored(page, monkeypatch) -> None:
    """不写库、不写盘：数据盘、库、转格式记录里都找不到那句话（产物是模型的回答，不在此列——
    这里的假模型回的话里没有那个记号，所以扫出来的任何一处都是页面自己存的）。"""
    _fake_model(monkeypatch, {}, answer={"doc_type": "整理结果",
                                         "fields": [{"name": "片数", "value": "4"}],
                                         "tables": [], "texts": []})
    _type_notes(page)
    _choose(page, "xlsx", "")
    _confirm_and_wait(page)
    _assert_nothing_stored(page._db_path_for_test)              # noqa: SLF001
    assert any(_out_root().glob("临时信息_整理_*.xlsx")), "这一趟本该出了文件"


def test_notes_are_never_stored_on_the_factory_layout_route(monkeypatch) -> None:
    """厂里的版式那条（`ai_form`）另写两份回执（转格式记录 / 知识引用记录）：那条也不许存（复核补）。"""
    from bll.formats import ai_form
    from bll.formats.any_export import export_doc_with_layout

    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **_kw: (
        {"customer": "甲公司", "items": [{"product": "6mm钢化", "glass_no": "BL-01", "height": "1200",
                                          "width": "800", "qty": "4"}]}, ""))
    path, said = export_doc_with_layout([], layout_key="contract", notes=_NOTES)
    assert path and Path(path).is_file(), said                # 合同按需方取名，不叫「临时信息_…」
    _assert_nothing_stored()


# ---------------------------------------------------------------- 别的框、眼睛小窗、首页交接

def test_only_the_format_box_has_a_notes_box(page, monkeypatch, tmp_path) -> None:
    assert page._src_box._notes is not None                    # noqa: SLF001
    assert page._src_box.findChild(QPlainTextEdit, "checkDropNotes") is not None   # noqa: SLF001
    assert page._tpl_box._notes is None                        # noqa: SLF001 - 「当版式的空白表」也没有
    from activity.check_activity import CheckActivity

    check = CheckActivity()
    check._exec_dialogs = False                                # noqa: SLF001
    boxes = list(check._boxes) + [check.add_box(quiet=True)]   # noqa: SLF001
    for box in boxes:
        assert box._notes is None                              # noqa: SLF001
        assert box.findChild(QPlainTextEdit, "checkDropNotes") is None
    check.deleteLater()


def test_eye_dock_takes_the_notes_along_and_brings_them_back() -> None:
    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        win.resize(1440, 900)
        win.show()
        _app.processEvents()
        page = win._pages["format"]                            # noqa: SLF001
        page._exec_dialogs = False                             # noqa: SLF001
        edit = page._src_box._notes                            # noqa: SLF001
        edit.setPlainText(_NOTES)
        win._dock.open_for("format", win._eye)                 # noqa: SLF001
        _app.processEvents()
        assert win._dock.isAncestorOf(edit), "小窗借框时临时信息没跟着走"   # noqa: SLF001
        assert edit.isVisible() and edit.toPlainText() == _NOTES
        edit.appendPlainText("小窗里补一句")
        win._dock.close_dock()                                 # noqa: SLF001
        _app.processEvents()
        assert page.isAncestorOf(edit), "还回来时临时信息没跟着回来"
        assert page._src_box.notes_text() == _NOTES + "\n小窗里补一句"   # noqa: SLF001
    finally:
        win.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_handed_over_run_does_not_use_old_notes(page, tmp_path, monkeypatch) -> None:
    """首页交过来一批文件直接开跑：框里只能是这一批，早先写的临时信息不混进去（字照旧留着）。"""
    calls: list = []
    _spy_read_contents(monkeypatch, calls)
    _fake_model(monkeypatch, {})
    _type_notes(page)
    a = _txt(tmp_path / "交过来的.txt", "合同号 JX9")
    page.apply_params({"paths": [str(a)], "target": "xlsx", "option": "", "run": True})
    for _ in range(5):
        _app.processEvents()
    wait_workers(page, 60000)
    for _ in range(5):
        _app.processEvents()
    assert calls and calls[-1]["notes"] is None, calls
    assert "临时信息这一次没用上。" in page._hint.text(), page._hint.text()   # noqa: SLF001
    assert page._src_box.notes_text() == _NOTES                # noqa: SLF001


# ---------------------------------------------------------------- 复核改（2026-10-05）

def _scan_pdf(path: Path) -> Path:
    """一页整页是图、一个字都没有的 PDF（真扫描件的样子；没有文字层就整份直发）。"""
    from io import BytesIO

    from PIL import Image
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    buf = BytesIO()
    Image.new("RGB", (600, 850), (235, 235, 235)).save(buf, format="PNG")
    buf.seek(0)
    c = canvas.Canvas(str(path), pagesize=A4)
    c.drawImage(ImageReader(buf), 0, 0, width=A4[0], height=A4[1])
    c.showPage()
    c.save()
    return path


def _png(path: Path) -> Path:
    from PIL import Image

    Image.new("RGB", (80, 60), (250, 250, 250)).save(path, format="PNG")
    return path


#: 假模型从原件上「抄」出来的字——只有原件真交给模型抄过，它才会出现在后面整理那一步的原文里
_COPIED = "抄出来的BL-77 宽 1500 高 900 共 3 片"
_COPY_PROMPTS = ("请把这份 PDF 里能看到的全部文字逐字抄录", "请把图上能看到的全部文字逐字抄录")


def _fake_reading_model(monkeypatch, calls: list) -> None:
    """记下每一次模型调用（哪一路、挂没挂 PDF、几张图、提示词）。抄字那一下回 `_COPIED`，整理那一下回一张表。"""
    from bll.formats import ai_convert

    answer = {"headers": ["玻璃编号", "宽度", "高度", "数量"],
              "rows": [["BL-77", "1500", "900", "3"]], "doc_type": "料单", "fields": [],
              "tables": [{"title": "明细", "headers": ["编号"], "rows": [["BL-77"]]}], "texts": []}

    def text_x(prompt, *, cfg=None, progress=None, pdf=None, should_stop=None, model=""):
        calls.append(("text", pdf is not None, 0, prompt))
        if prompt.startswith(_COPY_PROMPTS):
            return {"text": _COPIED}, "", False
        return dict(answer), "", False

    def vision_x(prompt, images, *, cfg=None, progress=None, should_stop=None, model=""):
        calls.append(("vision", False, len(images), prompt))
        return {"text": _COPIED}, "", False

    monkeypatch.setattr(ai_convert, "_ask_text_x", text_x)
    monkeypatch.setattr(ai_convert, "_ask_vision_x", vision_x)


def _copied_before_notes(prompt: str) -> None:
    assert _COPIED in prompt, "原件上抄出来的字没进整理那一步的原文"
    assert prompt.index(_COPIED) < prompt.index("：临时信息】") < prompt.index(_MARK), \
        "抄出来的字要排在临时信息前面，临时信息是最后一段"


def test_a_scan_beside_notes_is_still_sent_whole(tmp_path) -> None:
    """一份整页扫描的 PDF + 临时信息：照旧整份直发，不退成「只渲染前 5 页再让视觉模型看」。"""
    from bll.formats.content import NOTES_NAME, read_contents

    pdf = _scan_pdf(tmp_path / "回传合同.pdf")
    assert read_contents([pdf]).raw_pdf is not None, "前提：这份不写临时信息时是整份直发的"
    got = read_contents([pdf], notes=_NOTES)
    assert got.ok and got.raw_pdf is not None and not got.images, got.note
    assert not any("没有进来" in f for f in got.flags), got.flags
    assert got.text.startswith(f"【第 2 份 / 共 2 份：{NOTES_NAME}】"), got.text[:40]
    # 2026-10-15：note 只说事实（没有文字层），不讲交给谁认
    assert "没有文字层" in got.note and "临时信息" in got.note and "qwen" not in got.note


def test_detail_layout_reads_the_scan_beside_the_notes(page, tmp_path, monkeypatch) -> None:
    """复核 blocker：扫描件 + 一句临时信息 → 订货明细，模型原先只看到那一句，原件整份丢掉。"""
    calls: list = []
    _fake_reading_model(monkeypatch, calls)
    pdf = _scan_pdf(tmp_path / "回传合同.pdf")
    page.open_path(str(pdf))
    _type_notes(page)
    _choose(page, "xlsx", "detail")
    said = _confirm_and_wait(page)
    assert any(kind == "text" and with_pdf and p.startswith(_COPY_PROMPTS)
               for kind, with_pdf, _n, p in calls), f"整份 PDF 没交给 qwen 抄：{calls}"
    last = calls[-1][3]
    assert not last.startswith(_COPY_PROMPTS) and not calls[-1][1], "整理那一步不该再挂 PDF"
    _copied_before_notes(last)
    assert last.index("回传合同.pdf") < last.index(_COPIED), "抄出来的字要挂在原件那一份的标题下"
    assert "出到" in said, said


def test_detail_layout_copies_an_image_beside_the_notes(tmp_path, monkeypatch) -> None:
    """同一个洞的图片那一半：图片 + 临时信息 → 订货明细，视觉模型要真被叫到。"""
    from bll.formats.any_export import export_content_as

    calls: list = []
    _fake_reading_model(monkeypatch, calls)
    img = _png(tmp_path / "料单照片.png")
    path, said = export_content_as([str(img)], fmt="xlsx", layout_key="detail", notes=_NOTES)
    assert path, said
    assert any(kind == "vision" and n == 1 for kind, _pdf, n, _p in calls), \
        f"图上的字要先让视觉模型抄一道：{calls}"
    _copied_before_notes(calls[-1][3])


def test_factory_layout_reads_the_scan_beside_the_notes(tmp_path, monkeypatch) -> None:
    """厂里的版式（`ai_form`）那条：扫描件 + 临时信息，整份 PDF 先抄、再连同临时信息填表。"""
    from bll.formats import ai_form
    from bll.formats.any_export import plan_doc_with_layout

    calls: list = []
    _fake_reading_model(monkeypatch, calls)
    asked: list = []
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **kw: (
        asked.append((prompt, kw.get("pdf"))) or ({"customer": "甲公司"}, "")))
    pdf = _scan_pdf(tmp_path / "回传合同.pdf")
    plan_doc_with_layout([str(pdf)], layout_key="contract", notes=_NOTES)
    assert any(kind == "text" and with_pdf for kind, with_pdf, _n, _p in calls), calls
    assert asked, "填表那一步没跑"
    prompt, attached = asked[0]
    assert attached is None, "抄过之后填表不该再挂 PDF"
    _copied_before_notes(prompt)


def test_other_blank_form_reads_the_scan_beside_the_notes(tmp_path, monkeypatch) -> None:
    """「其他」那条（`custom_form`）同理：扫描件 + 临时信息，先抄再填。"""
    from openpyxl import Workbook

    from bll.formats import ai_form
    from bll.formats.content import read_contents
    from bll.formats.custom_form import fill_blank_form, read_blank_form

    calls: list = []
    _fake_reading_model(monkeypatch, calls)
    asked: list = []
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **kw: (
        asked.append((prompt, kw.get("pdf"))) or ({"cells": []}, "")))
    wb = Workbook()
    wb.active["A1"] = "送货单"
    wb.active["A3"] = "编号"
    blank = tmp_path / "空白.xlsx"
    wb.save(blank)
    content = read_contents([_scan_pdf(tmp_path / "回传合同.pdf")], notes=_NOTES)
    fill_blank_form(content, read_blank_form(blank))
    assert any(kind == "text" and with_pdf for kind, with_pdf, _n, _p in calls), calls
    assert asked and asked[0][1] is None, "抄过之后填表不该再挂 PDF"
    _copied_before_notes(asked[0][0])


def test_overlong_notes_leave_half_the_room_for_the_files(tmp_path, monkeypatch) -> None:
    """临时信息自己就顶满上限时，文件原先一个字都进不来，而说明只写「超出上限的那部分没有进来」。"""
    from bll.formats import content as content_mod

    monkeypatch.setattr(content_mod, "_cfg", lambda: {"text": {"max_chars": 100}})
    a = _txt(tmp_path / "甲.txt", "编号 BL-01 高 1200")
    got = content_mod.read_contents([a], notes="很长的临时信息" * 40)
    assert "BL-01" in got.text, "文件那一段要留得下"
    assert len(got.text) <= 100
    assert any("临时信息太长" in f for f in got.flags), got.flags


def test_files_dragged_onto_the_notes_are_moved_like_onto_the_box(tmp_path) -> None:
    """从别的框拖过来、落在临时信息小框上：要同落在框身上一样回 Move（那边拿掉），框亮着。"""
    from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt
    from PySide6.QtGui import QDragEnterEvent, QDropEvent
    from PySide6.QtWidgets import QHBoxLayout, QWidget

    from ui.widgets.check_drop_box import CheckDropBox

    host = QWidget()
    lay = QHBoxLayout(host)
    tpl = CheckDropBox("当版式的空白表", single=True)
    src = CheckDropBox("要转的文件", notes="临时信息")
    lay.addWidget(tpl)
    lay.addWidget(src)
    host.resize(900, 500)
    host.show()
    _app.processEvents()
    f = str(_txt(tmp_path / "甲.txt", "一"))
    tpl.add_paths([f])
    acts = Qt.DropAction.MoveAction | Qt.DropAction.CopyAction
    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    vp = src._notes.viewport()
    try:
        mime = tpl.drag_mime(f)
        enter = QDragEnterEvent(QPoint(5, 5), acts, mime, left, none)
        QApplication.sendEvent(vp, enter)
        assert enter.isAccepted()
        assert src.property("dragOver") == "true", "拖着经过小框时框要亮着"
        drop = QDropEvent(QPointF(5, 5), acts, mime, left, none)
        QApplication.sendEvent(vp, drop)
        assert drop.dropAction() == Qt.DropAction.MoveAction
        tpl._after_drag(f, drop.dropAction())                  # noqa: SLF001
        assert len(src.paths()) == 1 and tpl.paths() == [], "同一份文件不该同时摆在两个框里"
        assert src.notes_text() == "", "路径不许当成字插进小框"
        # 只拖一段字的：不归框收（框不亮、不多出文件）
        words = QMimeData()
        words.setText("交期十月八日")
        enter = QDragEnterEvent(QPoint(5, 5), acts, words, left, none)
        QApplication.sendEvent(vp, enter)
        assert src.property("dragOver") != "true"
        assert len(src.paths()) == 1
    finally:
        host.close()
        host.deleteLater()


def test_eye_dock_scrolls_to_a_new_product(tmp_path) -> None:
    """复核 minor：框多了临时信息那一截，缺省小窗里产物那一栏落到首屏下面——转出来一份要滚过去给人看。"""
    from PySide6.QtCore import QPoint

    from activity.main_window import MainWindow

    win = MainWindow()
    try:
        win.resize(1440, 900)
        win.show()
        _app.processEvents()
        page = win._pages["format"]                            # noqa: SLF001
        page._exec_dialogs = False                             # noqa: SLF001
        win._dock.open_for("format", win._eye)                 # noqa: SLF001
        for _ in range(3):
            _app.processEvents()
        scroll = win._dock._scroll                             # noqa: SLF001
        view = scroll.viewport()
        panel = page._product_box_w                            # noqa: SLF001

        def top_bottom() -> tuple:
            top = panel.mapTo(view, QPoint(0, 0)).y()
            return top, top + panel.height()

        assert top_bottom()[1] > view.height(), "前提：产物那一栏开着时在首屏下面"
        page._add_product(str(_txt(tmp_path / "产物.txt", "一")), "文字")   # noqa: SLF001
        for _ in range(3):
            _app.processEvents()
        top, bottom = top_bottom()
        assert top >= 0 and bottom <= view.height(), (top, bottom, view.height())
        win._dock.close_dock()                                 # noqa: SLF001
        _app.processEvents()
        assert win._dock._products_watch is None               # noqa: SLF001
        page._add_product(str(_txt(tmp_path / "产物二.txt", "二")), "文字")   # noqa: SLF001 - 收起后不再去滚
    finally:
        win.close()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


# ---------------------------------------------------------------- 冲突时以临时信息为准（2026-10-05 用户拍板）

#: 原件写交期 9 月 30 日；临时信息改成 10 月 8 日，另补一个电话（用户拍板时举的正是这个例子）
_ORIGINAL = "合同号 JX2026-001\n需方 甲公司\n订货时间 2026.09.16\n交货时间 9 月 30 日\n提货方式 自提\n"
_CHANGE = "交期改 10 月 8 日\n需方电话 13912345678"
#: 提示词里认「冲突时以临时信息为准」的那半句（三条路的说法都带它）
_WINS = "以临时信息为准"


def _form_answer(**over) -> dict:
    """假模型填表回的那份 JSON：抬头照原件，交期 / 电话由调用方定。"""
    got = {"customer": "甲公司", "contract_no": "JX2026-001", "order_date": "2026.09.16",
           "delivery_date": "9 月 30 日", "delivery_mode": "自提",
           "items": [{"product_config": "6mm钢化", "glass_no": "BL-01", "height_mm": "1200",
                      "width_mm": "800", "qty": "4"}]}
    got.update(over)
    return got


def _fill(monkeypatch, content, answer: dict, layout_key: str = "contract"):
    """假模型照 `answer` 填表，返回 (FormResult, 发给它的提示词)。"""
    from bll.formats import ai_form

    asked: list = []
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **_kw: (asked.append(prompt) or (dict(answer), "")))
    form = ai_form.fill_doc_form(content, layout_key)
    assert asked, form.note
    return form, asked[0]


def _named(flags) -> list[str]:
    return [f for f in flags if f.startswith("这几格按临时信息填的")]


def test_the_prompt_says_the_notes_win_only_beside_files(tmp_path, monkeypatch) -> None:
    """有文件 + 临时信息：三条路的提示词都说冲突时以临时信息为准；不写 / 只写临时信息时都不说。"""
    from bll.formats import ai_convert, ai_form
    from bll.formats.content import read_contents
    from bll.formats.custom_form import build_prompt, fill_blank_form, read_blank_form

    a = _txt(tmp_path / "甲合同.txt", _ORIGINAL)
    beside = read_contents([a], notes=_CHANGE)
    _form, prompt = _fill(monkeypatch, beside, _form_answer())
    assert _WINS in prompt and "整理页上手写的更正或补充" in prompt
    # 摆在所有规则块最后、原文之前（压过「取合同 / 订单那一份」那几条）
    assert prompt.index("几份文件") < prompt.index(_WINS) < prompt.index("【原文开始】")
    for content in (read_contents([a]), read_contents([a], notes="  \n"), read_contents([], notes=_CHANGE)):
        assert _WINS not in _fill(monkeypatch, content, _form_answer())[1]

    seen: dict = {}
    _fake_model(monkeypatch, seen)
    ai_convert.to_document(beside)
    ai_convert.to_table(beside)
    assert all(_WINS in p for p in seen["prompts"][-2:]), "整理成文 / 成表那两条也要说"
    ai_convert.to_document(read_contents([a]))
    ai_convert.to_table(read_contents([], notes=_CHANGE))
    assert not any(_WINS in p for p in seen["prompts"][-2:])

    from openpyxl import Workbook

    wb = Workbook()
    wb.active["A1"] = "送货单"
    wb.active["A2"] = "交货日期："
    blank_path = tmp_path / "空白.xlsx"
    wb.save(blank_path)
    blank = read_blank_form(blank_path)
    assert build_prompt(blank) == build_prompt(blank, notes=False)
    assert _WINS not in build_prompt(blank) and _WINS in build_prompt(blank, notes=True)
    asked: list = []
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **_kw: (asked.append(prompt) or ({"cells": []}, "")))
    fill_blank_form(beside, blank)
    fill_blank_form(read_contents([a]), blank)
    assert _WINS in asked[0] and _WINS not in asked[1], "「其他」那条只在有临时信息时说"


def test_a_delivery_date_taken_from_the_notes_is_named(tmp_path, monkeypatch) -> None:
    """模型照临时信息填了交期（还补了电话）：结果里点名这两格，叫法是模板上的；值一个字不改。"""
    from bll.formats.content import read_contents

    a = _txt(tmp_path / "甲合同.txt", _ORIGINAL)
    answer = _form_answer(delivery_date="10 月 8 日", customer_tel="13912345678")
    form, _prompt = _fill(monkeypatch, read_contents([a], notes=_CHANGE), answer)
    assert form.ok, form.note
    assert _named(form.flags) == ["这几格按临时信息填的：交货时间、电话。"], form.flags
    # 值照模型给的落地：与把这道比对整个关掉时落出来的逐格相同（它只加一句话，不碰值）
    from bll.formats import ai_form

    monkeypatch.setattr(ai_form, "_notes_said", lambda *_a, **_k: "")
    quiet, _p = _fill(monkeypatch, read_contents([a], notes=_CHANGE), answer)
    assert form.values == quiet.values and form.data == quiet.data
    assert _named(quiet.flags) == []
    assert form.values["delivery_date"] == "10 月 8 日" and form.values["customer_tel"] == "13912345678"


def test_a_normalised_date_is_still_traced_to_the_notes(tmp_path, monkeypatch) -> None:
    """日期那一格模型写成「2026 年 10月 08日」（规则库要它这么写）：逐字对不上临时信息，比月、日照样认得出。"""
    from bll.formats.content import read_contents

    a = _txt(tmp_path / "甲合同.txt", _ORIGINAL)
    form, _p = _fill(monkeypatch, read_contents([a], notes=_CHANGE),
                     _form_answer(delivery_date="2026 年 10月 08日"))
    assert _named(form.flags) == ["这几格按临时信息填的：交货时间。"], form.flags


def test_values_found_in_the_files_too_are_not_named(tmp_path, monkeypatch) -> None:
    """临时信息里也写着、文件里也有的值说不清是谁的，不点名（点错一格比少点一格糟）。"""
    from bll.formats.content import read_contents

    a = _txt(tmp_path / "甲合同.txt", _ORIGINAL)
    notes = "交期还是 9 月 30 日，需方甲公司，电话 13912345678"
    form, _p = _fill(monkeypatch, read_contents([a], notes=notes),
                     _form_answer(customer_tel="13912345678"))
    # 交货时间、需方两边都写着，不点名；只有临时信息里有的电话才点名
    assert _named(form.flags) == ["这几格按临时信息填的：电话。"], form.flags


def test_no_notes_and_notes_alone_say_nothing(tmp_path, monkeypatch) -> None:
    """不写临时信息：提示词与「写了一串空白」逐字相同、不说这一句；只有临时信息：全是按它填的，也不说。"""
    from bll.formats.content import read_contents

    a = _txt(tmp_path / "甲合同.txt", _ORIGINAL)
    answer = _form_answer(delivery_date="10 月 8 日", customer_tel="13912345678")
    none, p_none = _fill(monkeypatch, read_contents([a]), answer)
    blank, p_blank = _fill(monkeypatch, read_contents([a], notes=" \n "), answer)
    assert p_none == p_blank
    assert _named(none.flags) == [] and _named(blank.flags) == []
    alone, p_alone = _fill(monkeypatch, read_contents([], notes=_CHANGE), answer)
    assert alone.ok and _named(alone.flags) == [], alone.flags
    assert _WINS not in p_alone and _WINS not in p_none
    # 对照：同一份答案、文件 + 临时信息时才说（不然上面几条「不说」证明不了什么）
    beside, p_beside = _fill(monkeypatch, read_contents([a], notes=_CHANGE), answer)
    assert _named(beside.flags) and _WINS in p_beside


def test_other_blank_form_names_the_cells_from_the_notes(tmp_path, monkeypatch) -> None:
    """「其他」那条：标签：值那种格子按左边印着的字点名；表体格子不点名。"""
    from openpyxl import Workbook

    from bll.formats import ai_form
    from bll.formats.content import read_contents
    from bll.formats.custom_form import fill_blank_form, read_blank_form

    wb = Workbook()
    ws = wb.active
    ws["A1"] = "送货单"
    ws["A2"] = "交货日期："
    ws["C2"] = "联系电话："
    ws["A4"] = "编号"
    ws["B4"] = "备注"
    blank_path = tmp_path / "空白.xlsx"
    wb.save(blank_path)
    blank = read_blank_form(blank_path)
    a = _txt(tmp_path / "甲合同.txt", _ORIGINAL)
    cells = [{"ref": "B2", "value": "10 月 8 日"}, {"ref": "D2", "value": "13912345678"},
             {"ref": "A5", "value": "BL-01"}, {"ref": "B5", "value": "需方电话 13912345678"}]
    monkeypatch.setattr(ai_form, "_ask", lambda prompt, **_kw: ({"cells": cells}, ""))
    got = fill_blank_form(read_contents([a], notes=_CHANGE), blank)
    assert got.ok, got.note
    assert _named(got.flags) == ["这几格按临时信息填的：交货日期、联系电话。"], got.flags
    assert [v for _r, v in got.cells] == [c["value"] for c in cells], "值一个字不改"
    assert _named(fill_blank_form(read_contents([a]), blank).flags) == []


def test_free_layout_names_the_fields_from_the_notes(tmp_path, monkeypatch) -> None:
    """整理成文 / 成 Excel（不指定版式）那条：模型读出的字段里按临时信息填的那几个也点名。"""
    from bll.formats import ai_convert
    from bll.formats.content import read_contents

    a = _txt(tmp_path / "甲合同.txt", _ORIGINAL)
    answer = {"doc_type": "合同", "texts": [], "tables": [],
              "fields": [{"name": "需方", "value": "甲公司"}, {"name": "交货时间", "value": "10 月 8 日"}]}
    _fake_model(monkeypatch, {}, answer=answer)
    doc = ai_convert.to_document(read_contents([a], notes=_CHANGE))
    assert doc.ok and _named(doc.flags) == ["这几格按临时信息填的：交货时间。"], doc.flags
    assert ("交货时间", "10 月 8 日") in doc.fields
    assert _named(ai_convert.to_document(read_contents([a])).flags) == []


def test_split_notes_also_when_drawing_blocks_follow(tmp_path) -> None:
    """图纸先单独过一层时（`drawing_brief.prepare_mixed`）临时信息后面还跟着图纸那几段：照样拆得开。"""
    import copy

    from bll.formats.content import NOTES_NAME, notes_filled_line, read_contents, split_notes

    a = _txt(tmp_path / "甲合同.txt", _ORIGINAL)
    got = read_contents([a], notes=_CHANGE)
    files, notes = split_notes(got)
    assert notes == _CHANGE and "交货时间 9 月 30 日" in files and NOTES_NAME not in files
    mixed = copy.copy(got)
    mixed.text = (f"【第 1 份 / 共 3 份：甲合同.txt】\n{_ORIGINAL}\n\n"
                  f"【第 2 份 / 共 3 份：{NOTES_NAME}】\n{_CHANGE}\n\n"
                  "【图纸信息】\nBL-01 宽 800 交期 9 月 30 日")
    files, notes = split_notes(mixed)
    assert notes == _CHANGE and files.endswith("交期 9 月 30 日") and "13912345678" not in files
    assert notes_filled_line(mixed, [("电话", "13912345678"), ("交货时间", "9 月 30 日")]) \
        == "这几格按临时信息填的：电话。"


def test_program_read_rows_say_the_notes_did_not_change_them(tmp_path) -> None:
    """逐片明细由程序照 Excel 读的那一种，临时信息改不动它：点名了哪一片就说一句没按它改。"""
    from bll.formats.ai_form import _program_ignores_notes
    from bll.formats.content import read_contents
    from bll.formats.sheet_facts import SheetFacts

    a = _txt(tmp_path / "甲料单.txt", "编号 BL-01 高 1200 宽 800 数量 4")
    facts = SheetFacts(rows=[{"glass_no": "BL-01"}, {"glass_no": "BL-02"}])
    said = _program_ignores_notes(read_contents([a], notes="BL-01 数量改 5 片"), facts)
    assert said == "临时信息里提到了BL-01，但这一次逐片明细是程序照 Excel 原件读的，没按临时信息改。"
    assert _program_ignores_notes(read_contents([a], notes=_CHANGE), facts) == ""
    assert _program_ignores_notes(read_contents([a]), facts) == ""
    assert _program_ignores_notes(read_contents([a], notes="BL-01 改"), SheetFacts()) == ""
    assert _program_ignores_notes(read_contents([a], notes="BL-010 改 5 片"), facts) == "", \
        "BL-01 不算在 BL-010 里出现过"
    # 2026-12-04 起程序照临时信息改了的那几行不再说（`edited`）
    assert _program_ignores_notes(read_contents([a], notes="BL-01 数量改 5 片"), facts, edited=["BL-01"]) == ""
    # 提示词那一侧：明细归程序时，第二条换成「只把临时信息改了的那几行写进 items」（2026-12-04 用户「临时信息更高权重」，
    # 原先是「明细的改动不用写进 items」）；不写临时信息时两句都没有
    from bll.formats.ai_form import _prompt

    facts.configs = ["6mm钢化"]
    with_notes = _prompt("加工承揽合同", None, files=2, program=facts, notes=True)[0]
    assert _WINS in with_notes and "只把那几行按改过之后的样子写进 items" in with_notes
    assert "只把临时信息里明确改了的那几行" in with_notes
    assert _prompt("加工承揽合同", None, files=2, program=facts)[0] \
        == _prompt("加工承揽合同", None, files=2, program=facts, notes=False)[0]
    assert _WINS not in _prompt("加工承揽合同", None, files=2, program=facts)[0]
