# -*- coding: utf-8 -*-
"""整理页放进压缩包（2026-11-18，`bll/archive.py`）：框里摆的是包里的一份份文件，主文件是最后那份；
解不开的压缩包照原样摆着，确认键那一层说「是压缩包，没解开」。"""

from __future__ import annotations

import os
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402
from tests.probes_pages import wait_workers  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def page(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "arc.db")
    db_mod.connect(db_path).close()
    real_connect = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real_connect(db_path))
    from activity.format_activity import FormatActivity

    p = FormatActivity()
    p._exec_dialogs = False        # noqa: SLF001
    p.refresh()
    p.show()
    yield p
    wait_workers(p)
    p.close()
    p.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def test_an_archive_goes_into_the_box_as_its_members(page, tmp_path):
    z = tmp_path / "客户资料.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("说明.txt", "交期 10 天")
        zf.writestr("备注.txt", "单价 380")
    said = page.open_path(str(z))
    names = [Path(p).name for p in page._src_box.paths()]        # noqa: SLF001
    assert names == ["说明.txt", "备注.txt"]
    assert "压缩包「客户资料.zip」解开了 2 份" in said
    assert Path(page._source_path).name == "备注.txt"             # noqa: SLF001 - 主文件 = 最后那份
    assert page._sniff.kind == "text"                              # noqa: SLF001


def test_several_files_with_an_archive_say_how_many_came_out(page, tmp_path):
    z = tmp_path / "包.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("a.txt", "x")
    other = tmp_path / "另一份.txt"
    other.write_text("y", encoding="utf-8")
    said = page.open_paths([str(other), str(z)])
    assert [Path(p).name for p in page._src_box.paths()] == ["另一份.txt", "a.txt"]   # noqa: SLF001
    assert said.startswith("收进 2 份文件。") and "压缩包「包.zip」解开了 1 份" in said


def test_an_archive_that_cannot_be_opened_stays_and_is_blocked(page, tmp_path, monkeypatch):
    from bll import archive
    from bll.formats import planner

    monkeypatch.setattr(archive, "EXTERNAL_TOOLS", False)
    bad = tmp_path / "图纸.rar"
    bad.write_bytes(b"Rar!\x1a\x07\x01\x00" + b"\x00" * 40)
    said = page.open_path(str(bad))
    assert [Path(p).name for p in page._src_box.paths()] == ["图纸.rar"]    # noqa: SLF001
    assert said == "压缩包「图纸.rar」解不开：这台电脑上没有能解 rar 的程序。"
    from bll.formats.sniff import sniff

    box = planner.Box(primary=str(bad), name="图纸.rar", sniff=sniff(bad), kinds=("archive",))
    assert planner.convert_blocked(box, "xlsx", "") == planner.ARCHIVE_NOT_OPENED.format(name="图纸.rar")
