# -*- coding: utf-8 -*-
"""改 Excel 时写进合并格中间那一格（2026-12-15 锦绣前程）。

明言AI 在订单助手里给一份转格式产物的订单补金额：H12、H13 两格金额，外加把合计 21111.2 写进 B27。
订单模板表尾「合计金额」那个标签占着 A:B 两格（模板上是 A17:B17，表体撑开后成了 A27:B27），
B27 是 openpyxl 的 `MergedCell`，一赋值就抛 AttributeError——`errtext.said` 认不出，两张确认卡都报
「写入失败（出了意外错误）。原件的备份在 ….bak.xlsx，文件可能处于半截状态。」。实际上文件一个字节没动
（抛在存盘之前），白留两份 .bak，人看了以为写坏了。

锁三件事：
1. 合并格中间那一格整批不写、说出是哪一格在哪块合并格里，不报「意外错误」、不说「半截」、不留 .bak；
2. 弹确认卡之前（`_precheck_excel_set_cells`）就拦下，这一句回给模型换一格再交，人不用白点确认；
3. 合并区左上角那一格与不在合并区的格照常写。

零联网、零真库：临时 sqlite + monkeypatch 掉 blobs.materialize。
"""

from __future__ import annotations

import shutil
from pathlib import Path

import openpyxl
import pytest

from bll.ai import tools
from bll.excel import session
from bll.store import blobs, db, order_ops

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "templates" / "订单.xlsx"


@pytest.fixture
def order_book(tmp_path) -> Path:
    """随包的订单模板原样拷一份：表尾第 17 行「合计金额」是 A17:B17 合并格，数写在右边 C17。"""
    p = tmp_path / "订单.xlsx"
    shutil.copy2(TEMPLATE, p)
    ws = openpyxl.load_workbook(p).active
    assert "A17:B17" in {str(r) for r in ws.merged_cells.ranges}
    assert ws["A17"].value == "合计金额"
    return p


def _baks(p: Path) -> list[Path]:
    return sorted(p.parent.glob(f"{p.stem}.*.bak{p.suffix}"))


def test_writing_inside_a_merged_label_is_refused_plainly_and_leaves_the_file_alone(order_book):
    before = order_book.read_bytes()
    ok, said = session.write_cells(order_book, "订单", [{"cell": "H12", "value": 3367.02},
                                                       {"cell": "B17", "value": 21111.2}])
    assert not ok
    assert said == "B17 在合并格 A17:B17 里，写不进去，一格都没改。"
    assert "意外" not in said and "半截" not in said
    assert order_book.read_bytes() == before          # 整批没写：H12 也没动
    assert _baks(order_book) == []                    # 没碰文件就不留备份


def test_the_anchor_and_plain_cells_still_write(order_book):
    ok, said = session.write_cells(order_book, "订单", [{"cell": "H12", "value": 3367.02},
                                                       {"cell": "C17", "value": 21111.2}])
    assert ok, said
    ws = openpyxl.load_workbook(order_book).active
    assert ws["H12"].value == 3367.02 and ws["C17"].value == 21111.2
    assert ws["A17"].value == "合计金额"
    assert len(_baks(order_book)) == 1


def test_an_error_before_saving_says_nothing_was_changed(order_book):
    """存盘之前出的错（赋值那一步：值里有 Excel 存不了的控制字符）只说没写成，不说「可能半截」、不留备份。"""
    before = order_book.read_bytes()
    ok, said = session.write_cells(order_book, "订单", [{"cell": "H12", "value": 1},
                                                       {"cell": "G12", "value": "a\x01b"}])
    assert not ok and said.startswith("没写成（") and said.endswith("一格都没改。")
    assert "半截" not in said and _baks(order_book) == []
    assert order_book.read_bytes() == before


def test_a_save_failure_still_warns_the_file_may_be_half_written(order_book, monkeypatch):
    def broken(self, *a, **k):
        raise ValueError("boom")

    monkeypatch.setattr(openpyxl.Workbook, "save", broken)
    ok, said = session.write_cells(order_book, "订单", [{"cell": "H12", "value": 1}])
    assert not ok and "半截" in said and len(_baks(order_book)) == 1


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def test_ai_card_is_held_before_it_is_shown(conn, order_book, monkeypatch):
    oid, _ = order_ops.create_order(conn, customer="某某玻璃有限公司", order_no="JX261215001")
    fid = conn.execute(
        "INSERT INTO files(sha256, src_path, archive_path, oss_key, doc_kind, order_id) VALUES(?,?,?,?,?,?)",
        ("abc", "D:/别的机器/订单.xlsx", "D:/别的机器/订单.xlsx", "erpf/blobs/ab/abc.xlsx", "order", oid),
    ).lastrowid
    monkeypatch.setattr(blobs, "materialize", lambda c, row, **kw: (str(order_book), ""))
    bad = {"file_id": fid, "sheet": "订单",
           "cells": [{"cell": "H12", "value": 3367.02}, {"cell": "B17", "value": 21111.2}]}
    assert tools._precheck_excel_set_cells(conn, bad) == "B17 在合并格 A17:B17 里，写不进去，一格都没改。"  # noqa: SLF001
    good = {**bad, "cells": [{"cell": "H12", "value": 3367.02}, {"cell": "C17", "value": 21111.2}]}
    assert tools._precheck_excel_set_cells(conn, good) == ""                                            # noqa: SLF001
    # 取不到文件、地址写错：弹卡前不判，交给写的那一步照它自己的判据说
    assert tools._precheck_excel_set_cells(conn, {**bad, "cells": [{"cell": "坏地址"}]}) == ""        # noqa: SLF001
    assert session.merged_refusal(order_book, "没有这张表", bad["cells"]) == ""
