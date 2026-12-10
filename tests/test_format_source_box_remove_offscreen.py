"""整理页「要转的文件」框里单份拿掉文件之后，页面的状态要跟着对（2026-09-27）。

框里的文件从这天起能单份拿掉（叉 / 拖出去，`check_drop_box.remove_path`）。在此之前
`_on_source_box_changed` 只有两条路：空了归零、否则 `_accept_source(paths[-1])`——于是拿掉
一份**非主文件**也会把主文件重判一遍档、并用 `file_id=None` 把它的 files.id 冲掉
（存为本单料单那一步靠这个 id 回标云端识别件，丢了就按路径回标、必落空）。

锁住的是：
1. 拿掉非主文件：主文件、它的 files.id、登记的原名、转正副本一样不丢，主文件不重判档；
2. 拿掉主文件：最后剩下的那份当主文件，它的 files.id 与原名从记录里找回来；
3. 拿掉唯一那份：整页归零（连 `_file_ids` / `_rotated` / `_source_file_id` / `_source_name`）；
4. **从框里放进来一份仍然让它当主文件**（「主文件 = 最后放进来的那一份」的口径不动，
   `test_format_convert_boxes_offscreen.py` 锁着）；
5. 「当版式的空白表」那个框（single）点叉走的还是 `_on_custom_template_changed`。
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

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def page():
    from activity.format_activity import FormatActivity

    p = FormatActivity()
    p._exec_dialogs = False        # noqa: SLF001
    yield p
    p.deleteLater()
    _app.processEvents()


def _txt(tmp_path, name: str) -> str:
    p = tmp_path / name
    p.write_text("这是一份下单资料\n编号 C001 6451x1782 2 片\n", encoding="utf-8")
    return str(p)


def test_removing_a_non_main_file_keeps_the_main_file_its_id_name_and_rotated_copy(page, tmp_path, monkeypatch) -> None:
    a = _txt(tmp_path, "甲.txt")
    b = _txt(tmp_path, ("6e" * 32) + ".txt")          # 云端取回的那种哈希名
    page.open_path(a)
    page.open_path(b, name="库里的乙.txt", file_id=37)
    assert page._source_path == b and page._source_file_id == 37        # noqa: SLF001
    page._rotated = {a: a + ".rot.pdf", b: b + ".rot.pdf"}              # noqa: SLF001

    import bll.formats.sniff as sniff_mod

    sniffed: list[str] = []
    real = sniff_mod.sniff
    monkeypatch.setattr(sniff_mod, "sniff", lambda p, *x, **k: (sniffed.append(str(p)), real(p, *x, **k))[1])

    ok, said = page._src_box.remove_path(a)                              # noqa: SLF001
    assert ok, said

    assert page._source_path == b, "主文件不动"                            # noqa: SLF001
    assert page._source_file_id == 37, "主文件的 files.id 不许被冲掉"       # noqa: SLF001
    assert page._source_name == "库里的乙.txt"                              # noqa: SLF001
    assert page._source_paths == [b]                                     # noqa: SLF001
    assert page._rotated == {b: b + ".rot.pdf"}, "转正副本只去掉拿走那份的"   # noqa: SLF001
    assert page._file_id_of(b) == 37 and page._file_id_of(a) is None      # noqa: SLF001
    assert b not in sniffed, "主文件不重判档（走缓存）"
    # 框里的清单与计数跟着少一份，名字仍是登记的原名
    assert [r.name for r in page._src_box.rows()] == ["库里的乙.txt"]      # noqa: SLF001
    assert page._src_box._state.text().startswith("1 份文件")              # noqa: SLF001


def test_removing_the_main_file_makes_the_last_remaining_file_the_main_with_its_recorded_id(page, tmp_path) -> None:
    a = _txt(tmp_path, ("ab" * 32) + ".txt")
    b = _txt(tmp_path, "乙.txt")
    page.open_path(a, name="库里的甲.txt", file_id=11)
    page.open_path(b)
    assert page._source_path == b and page._source_file_id is None       # noqa: SLF001

    ok, _ = page._src_box.remove_path(b)                                 # noqa: SLF001
    assert ok

    assert page._source_path == a                                        # noqa: SLF001
    assert page._source_file_id == 11, "新主文件的 files.id 要从记录里找回来"  # noqa: SLF001
    assert page._source_name == "库里的甲.txt"                              # noqa: SLF001
    assert page._source_paths == [a]                                     # noqa: SLF001


def test_removing_the_only_file_resets_the_page(page, tmp_path) -> None:
    a = _txt(tmp_path, "甲.txt")
    page.open_path(a, name="甲", file_id=5)
    page._rotated = {a: a + ".rot.pdf"}                                  # noqa: SLF001

    ok, _ = page._src_box.remove_path(a)                                 # noqa: SLF001
    assert ok

    assert page._source_path == "" and page._source_paths == []          # noqa: SLF001
    assert page._source_file_id is None and page._source_name == ""      # noqa: SLF001
    assert page._file_ids == {} and page._rotated == {}                  # noqa: SLF001
    assert page._src_box.paths() == []                                   # noqa: SLF001


def test_a_file_added_through_the_box_still_becomes_the_main_file(page, tmp_path) -> None:
    """放进来一份 → 它当主文件（口径不动）；再把它拿掉 → 回到上一份、id 也回来。"""
    a = _txt(tmp_path, "甲.txt")
    b = _txt(tmp_path, "乙.txt")
    page.open_path(a, name="库里的甲.txt", file_id=11)
    page._src_box.add_paths([b])                                         # noqa: SLF001
    assert page._source_path == b and page._source_file_id is None       # noqa: SLF001
    assert page._file_id_of(a) == 11, "上一份的 id 还记着"                   # noqa: SLF001

    page._src_box.remove_path(b)                                         # noqa: SLF001
    assert page._source_path == a and page._source_file_id == 11         # noqa: SLF001


def test_the_custom_template_box_close_goes_through_the_existing_handler(page, tmp_path) -> None:
    import openpyxl

    tpl = tmp_path / "空白送货单.xlsx"
    wb = openpyxl.Workbook()
    wb.active["A1"] = "客户"
    wb.save(tpl)
    seen: list[str] = []
    page._tpl_box.changed.connect(lambda: seen.append(page._custom_template_path()))  # noqa: SLF001

    page._tpl_box.add_paths([str(tpl)])                                  # noqa: SLF001
    assert page._custom_template_path() == str(tpl)                      # noqa: SLF001

    ok, _ = page._tpl_box.remove_path(str(tpl))                          # noqa: SLF001
    assert ok
    assert page._custom_template_path() == ""                            # noqa: SLF001
    assert page._tpl_box.paths() == [] and seen[-1] == ""                # noqa: SLF001
