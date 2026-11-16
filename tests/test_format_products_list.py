# -*- coding: utf-8 -*-
"""整理页「转出来的文件」那一栏（2026-11-14 用户：「现在整理功能的输出一多，用户就不知道哪个文件是最新的，而输出的时候
文件名字往往显示不全，文件的前几个字又同质化严重，更破坏了用户的使用体验」）。

钉的是：最新的一批排最上面且加粗（一次转换落出来的几份挨着、照落出来的先后）、时间只写时分秒、几份共同的开头折成「…」
（全名与完整时间在悬停、真文件名不动）；网页版同一份摆法（`format_work.products_payload`）。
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

from bll.widgets import format_text as ft  # noqa: E402


# ---------------------------------------------------------------- 摆法（纯函数）

def test_time_cell_is_short_today_and_dated_otherwise():
    assert ft.product_time("2026-11-14 10:23:45", "2026-11-14") == "10:23:45"
    assert ft.product_time("2026-11-13 10:23:45", "2026-11-14") == "11-13 10:23"
    assert ft.product_time("没认出", "2026-11-14") == "没认出"


def test_shared_date_and_customer_prefix_is_folded():
    names = ["261114河北佰卓宏飞建筑材料有限公司.xlsx", "261114河北佰卓宏飞建筑材料有限公司_2.xlsx"]
    shown = ft.product_shown_names(names)
    assert shown == ["…河北佰卓宏飞建筑材料有限公司.xlsx", "…河北佰卓宏飞建筑材料有限公司_2.xlsx"]


def test_shared_date_prefix_folds_for_different_customers():
    names = ["20261114天津盛泽建筑工程有限公司武清区示范区合同.xlsx", "20261114沧州星创玻璃制品有限公司订单.xlsx"]
    assert ft.product_shown_names(names) == ["…天津盛泽建筑工程有限公司武清区示范区合同.xlsx", "…沧州星创玻璃制品有限公司订单.xlsx"]


def test_timestamped_names_keep_enough_to_tell_them_apart():
    names = ["金昌达合同_整理_20261114_102345.xlsx", "金昌达合同_整理_20261114_103012.xlsx"]
    shown = ft.product_shown_names(names)
    assert all(s.startswith("…") for s in shown)
    assert shown[0] != shown[1]
    assert all(len(s) - len("….xlsx") >= ft.SHOWN_KEEP for s in shown)


def test_nothing_to_fold():
    assert ft.product_shown_names(["a.xlsx"]) == ["a.xlsx"]
    assert ft.product_shown_names(["甲公司.xlsx", "乙公司.xlsx"]) == ["甲公司.xlsx", "乙公司.xlsx"]
    assert ft.product_shown_names([]) == []
    # 能折掉的不到几个字：不折
    assert ft.product_shown_names(["20261114甲合同.xlsx", "20261114乙合同.xlsx"]) == \
        ["20261114甲合同.xlsx", "20261114乙合同.xlsx"]


def test_newest_batch_first_and_batch_kept_together():
    # 照落出来的先后：批 a 两份（单据 + 编号对照图），批 b 一份，批 c 两份
    batches = ["a", "a", "b", "c", "c"]
    assert ft.product_order(batches) == [3, 4, 2, 0, 1]


# ---------------------------------------------------------------- 电脑版那一栏

@pytest.fixture()
def page():
    from PySide6.QtWidgets import QApplication

    from activity.format_activity import FormatActivity

    _app = QApplication.instance() or QApplication([])
    p = FormatActivity()
    p._exec_dialogs = False  # noqa: SLF001
    yield p
    p.deleteLater()


def _fake_job(seq: int):
    class _Job:
        pass

    j = _Job()
    j.seq = seq
    j.sources = []
    j.notes = ""
    return j


def test_newest_product_sits_on_top_bold_with_short_time(page, tmp_path):
    first = tmp_path / "261114河北佰卓宏飞建筑材料有限公司.xlsx"
    second = tmp_path / "261114河北佰卓宏飞建筑材料有限公司_2.xlsx"
    for f in (first, second):
        f.write_bytes(b"x")
    page._landing_job = _fake_job(1)  # noqa: SLF001
    page._add_product(str(first), "Excel（加工承揽合同）")  # noqa: SLF001
    page._landing_job = _fake_job(2)  # noqa: SLF001
    page._add_product(str(second), "Excel（加工承揽合同）")  # noqa: SLF001
    page._landing_job = None  # noqa: SLF001
    table = page._products  # noqa: SLF001
    rows = page._product_rows  # noqa: SLF001
    assert table.rowCount() == 2
    assert table.path_of(0) == str(second) and rows[0]["src_path"] == str(second), "最新的排最上面"
    assert table.path_of(1) == str(first) and rows[1]["src_path"] == str(first)
    assert table.item(0, 2).font().bold() and not table.item(1, 2).font().bold(), "最新那一批加粗"
    assert table.item(0, 2).text() == "…河北佰卓宏飞建筑材料有限公司_2.xlsx"
    assert table.item(0, 2).toolTip() == second.name, "悬停是全名"
    assert len(table.item(0, 0).text()) == 8, "时间只写时分秒"
    assert len(table.item(0, 0).toolTip()) == 19, "悬停是完整时间"
    from tests.probes_shell import is_data_item

    assert is_data_item(table.item(0, 2)) and is_data_item(table.item(0, 0))
    # 拖出去、存进本单的是真文件
    table.selectRow(0)
    assert table.selected_paths() == [str(second)]


def test_a_batch_stays_together_in_landing_order(page, tmp_path):
    files = [tmp_path / f"图纸清单_x_{i}.xlsx" for i in range(3)]
    for f in files:
        f.write_bytes(b"x")
    page._landing_job = _fake_job(7)  # noqa: SLF001
    page._add_product(str(files[0]), "A")  # noqa: SLF001
    page._add_product(str(files[1]), "B")  # noqa: SLF001
    page._landing_job = _fake_job(8)  # noqa: SLF001
    page._add_product(str(files[2]), "C")  # noqa: SLF001
    page._landing_job = None  # noqa: SLF001
    table = page._products  # noqa: SLF001
    assert [table.item(i, 1).text() for i in range(3)] == ["C", "A", "B"]
    assert [r["job"] for r in page._product_rows] == [8, 7, 7]  # noqa: SLF001
    page._select_products_of(_fake_job(7))  # noqa: SLF001
    assert sorted(i.row() for i in table.selectionModel().selectedRows()) == [1, 2]


def test_products_not_from_the_queue_are_one_batch_each(page, tmp_path):
    a, b = tmp_path / "料单_a.xlsx", tmp_path / "料单_b.xlsx"
    for f in (a, b):
        f.write_bytes(b"x")
    page._add_product(str(a), "Excel（本单料单）")  # noqa: SLF001
    page._add_product(str(b), "Excel（本单料单）")  # noqa: SLF001
    table = page._products  # noqa: SLF001
    assert table.path_of(0) == str(b)
    assert table.item(0, 1).font().bold() and not table.item(1, 1).font().bold()


# ---------------------------------------------------------------- 网页版同一份

def test_web_payload_orders_newest_first_with_short_time(tmp_path, monkeypatch):
    from web.server import format_work as fw

    sess = fw.FormatSession()
    made = []
    for i, (name, batch) in enumerate([("261114甲公司.xlsx", "job:1"), ("261114甲公司_2.xlsx", "job:2")]):
        made.append(fw.Product(id=f"t{i}", path=str(tmp_path / name), name=name, label="Excel（加工承揽合同）",
                               doc_kind="converted", time=f"2026-11-14 10:2{i}:00", job=i + 1, batch=batch))
    sess.products = made
    from bll import clock

    monkeypatch.setattr(clock, "today_str", lambda: "2026-11-14")
    got = sess.products_payload()
    assert [p["id"] for p in got] == ["t1", "t0"]
    assert got[0]["newest"] is True and got[1]["newest"] is False
    assert got[0]["time"] == "10:21:00" and got[0]["when"] == "2026-11-14 10:21:00"
    assert got[0]["name"] == "261114甲公司_2.xlsx", "真文件名不动"
    assert got[0]["shown"] in ("261114甲公司_2.xlsx", "…甲公司_2.xlsx")
