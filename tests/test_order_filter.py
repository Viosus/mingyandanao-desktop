"""订单筛选与索引（bll/store/order_filter.py）+ 订单页筛选栏。

口径：订单页表格列的是**生产任务单**（task_sheets），「筛选订单」= 在任务单
清单上按 客户/单号/项目/业务员/等级/制单日期 过滤。WHERE 永远参数化拼装，
日期格式不对必须说中文人话（铁律 6），绝不静默返回空表。

库侧索引（db.py 的 _INDEXES）每次 connect 幂等建好——这里的索引存在性测试
顺带锁住它们，防止谁把「索引插件」的半边删了。
"""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([])

_SHEETS = (
    # task_no, quality_grade, customer, project_name, salesman, order_date, product_name
    ("JX260801001.1", "A", "冠鲁集团", "歇甲庄项目", "张三", "2026-08-01", "6厚钢化"),
    ("JX260801002.1", "B", "冠鲁集团", "昌平项目", "李四", "2026-08-15", "中空玻璃"),
    ("JX260802003.1", "A", "明言幕墙", "歇甲庄项目", "张三", "2026-09-01", "6厚钢化"),
    ("JX260802004.1", "C", "明言幕墙", "新机场项目", "王五", "2026-09-10", "夹层玻璃"),
)


def _fill(conn) -> None:
    conn.executemany(
        "INSERT INTO task_sheets (task_no, quality_grade, customer, project_name,"
        " salesman, order_date, product_name) VALUES (?, ?, ?, ?, ?, ?, ?)",
        _SHEETS,
    )
    conn.commit()


@pytest.fixture
def conn(tmp_path):
    from bll.store import db as db_mod

    c = db_mod.connect(str(tmp_path / "filter.db"))
    _fill(c)
    return c


def _filter(conn, **kw):
    from bll.store.order_filter import filter_task_sheets

    return filter_task_sheets(conn, **kw)


def _nos(rows) -> list[str]:
    return [r["task_no"] for r in rows]


# ---------------------------------------------------------------- 条件筛选

def test_no_filters_returns_all_ordered_by_task_no(conn) -> None:
    assert _nos(_filter(conn)) == [s[0] for s in _SHEETS]


def test_customer_filter_is_contains(conn) -> None:
    assert _nos(_filter(conn, customer="冠鲁")) == [
        "JX260801001.1", "JX260801002.1"]
    assert _nos(_filter(conn, customer="明言")) == [
        "JX260802003.1", "JX260802004.1"]


def test_task_no_filter_is_contains(conn) -> None:
    assert _nos(_filter(conn, task_no="JX260802")) == [
        "JX260802003.1", "JX260802004.1"]


def test_project_and_salesman_filters(conn) -> None:
    assert _nos(_filter(conn, project_name="歇甲庄")) == [
        "JX260801001.1", "JX260802003.1"]
    assert _nos(_filter(conn, salesman="张三")) == [
        "JX260801001.1", "JX260802003.1"]


def test_quality_grade_is_exact_match(conn) -> None:
    assert _nos(_filter(conn, quality_grade="A")) == [
        "JX260801001.1", "JX260802003.1"]


def test_date_range_is_inclusive(conn) -> None:
    assert _nos(_filter(conn, date_from="2026-08-15")) == [
        "JX260801002.1", "JX260802003.1", "JX260802004.1"]
    assert _nos(_filter(conn, date_to="2026-08-15")) == [
        "JX260801001.1", "JX260801002.1"]
    assert _nos(_filter(conn, date_from="2026-08-15", date_to="2026-09-01")) == [
        "JX260801002.1", "JX260802003.1"]


def test_bad_date_format_raises_chinese(conn) -> None:
    with pytest.raises(ValueError, match="制单日期格式不对"):
        _filter(conn, date_from="08-01")


def test_keyword_hits_task_no_customer_project_product_salesman(conn) -> None:
    assert _nos(_filter(conn, keyword="钢化")) == [
        "JX260801001.1", "JX260802003.1"]
    assert _nos(_filter(conn, keyword="王五")) == ["JX260802004.1"]
    assert _nos(_filter(conn, keyword="机场")) == ["JX260802004.1"]


def test_filters_combine_with_and(conn) -> None:
    assert _nos(_filter(conn, customer="冠鲁", quality_grade="A")) == [
        "JX260801001.1"]


def test_limit_caps_rows(conn) -> None:
    assert _nos(_filter(conn, limit=2)) == ["JX260801001.1", "JX260801002.1"]


def test_total_ignores_filters(conn) -> None:
    from bll.store.order_filter import task_sheet_total

    assert task_sheet_total(conn) == 4
    assert len(_filter(conn, customer="冠鲁")) == 2
    assert task_sheet_total(conn) == 4


def test_describe_filters_human_text() -> None:
    from bll.store.order_filter import describe_filters

    assert describe_filters() == ""
    assert describe_filters(customer="冠鲁", date_from="2026-08-01") == \
        "客户「冠鲁」、制单日期从「2026-08-01」"


# ---------------------------------------------------------------- 索引存在

def test_filter_column_indexes_exist(conn) -> None:
    """筛选列的单列索引是「索引插件」的库侧落点，删了等于插件只剩半边。"""
    names = {r[1] for r in conn.execute("PRAGMA index_list('task_sheets')")}
    for expected in ("idx_tsheets_taskno", "idx_tsheets_customer", "idx_tsheets_salesman",
                     "idx_tsheets_orderdate", "idx_tsheets_project", "idx_tsheets_grade"):
        assert expected in names, f"缺索引 {expected}"


# ---------------------------------------------------------------- 订单页筛选栏

def _make_orders_page(tmp_path, monkeypatch):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "orders_filter.db")
    real = db_mod.connect
    _fill(real(db_path))
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))

    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page.want_hidden_tables(True)     # 这里数的是那张建着不挂的任务单表（2026-09-25 起缺省不填）
    return page


def test_orders_page_filter_bar_offscreen(tmp_path, monkeypatch) -> None:
    page = _make_orders_page(tmp_path, monkeypatch)
    page._f_customer.setText("冠鲁")          # noqa: SLF001
    page.refresh()
    assert page._table.rowCount() == 2
    # 2026-09-08 用户第 2 条：刷新不再往底栏念数目；「这张表是筛过的」还得说
    assert page._hint.text() == ""            # noqa: SLF001
    assert "筛选" in page._orders_note.text()  # noqa: SLF001

    page._f_grade.setCurrentIndex(            # noqa: SLF001 - 等级 A 叠加
        page._f_grade.findData("A"))
    page.refresh()
    assert page._table.rowCount() == 1
    assert page._table.item(0, 0).text() == "JX260801001.1"

    page._clear_filters()                     # 清除恢复全量
    assert page._table.rowCount() == 4


def test_orders_page_bad_date_says_so(tmp_path, monkeypatch) -> None:
    page = _make_orders_page(tmp_path, monkeypatch)
    page.refresh()
    assert page._table.rowCount() == 4
    page._f_date_from.setText("08-01")        # noqa: SLF001
    page.refresh()
    assert "制单日期格式不对" in page._hint.text()  # noqa: SLF001
    assert page._table.rowCount() == 4, "格式错误不许清掉已显示的数据"


def test_orders_page_filtered_empty_still_shows_it_is_filtered(tmp_path, monkeypatch) -> None:
    """筛过却没命中：不再劝人「点清除」，但必须看得出这张空表是筛出来的（否则像数据没了）。"""
    page = _make_orders_page(tmp_path, monkeypatch)
    page._f_customer.setText("不存在的客户")  # noqa: SLF001
    page.refresh()
    assert page._table.rowCount() == 0
    assert page._hint.text() == ""            # noqa: SLF001
    assert "筛选" in page._orders_note.text()  # noqa: SLF001
    assert page._bar.isHidden(), "库里有单，只是没命中——别弹导入提示"
