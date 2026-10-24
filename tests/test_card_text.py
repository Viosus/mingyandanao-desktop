"""资源卡片上的文字（`bll/widgets/card_text.py`，2026-09-24 明言大脑电脑版改版）。

锁这几件事：
1. 表格的格子与卡片的「复制全部信息」是同一份：`order_values` / `file_values` 与资源页今天写进
   表格的逐格相同（拿真页面的 `_fill_orders` / `_fill_files` 比着）；状态 / 来源的中文与资源页一字不差；
2. 月份组头与页脚：今年「9月」、别的年「2025年12月」、缺了「日期未提供」；下单 / 录入 / 改动 /
   修改 / 登记五种说法；文件的 mtime 按**厂里的北京时间**换（不跟机器时区走）；0、负数、乱值当没量到；
3. 项目名缺了写「项目名：未提供」，**绝不拿订单号顶上**（2026-10-23 起一单只有订单号，没有就写「订单号：未提供」）；
4. 按订单号排不分组；表格与卡片同一个顺序；
5. 卡片上的字没有图形记号、没有 Markdown（铁律 5）；
6. 单据类型翻不出的码，表格那一格、卡片那行、复制出来的字说同一句「未知类型」，不露英文码。
"""

from __future__ import annotations

import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from bll import clock  # noqa: E402
from bll.widgets import card_text as ct  # noqa: E402


def _list_files(conn, f, *, limit=None):
    """资源页文件夹里那份文件清单走的那段代码（`build_overview` 里的 `_files`），不带概况与统计。

    2026-09-24 P6 复核：原先另有一个公开的 `customer_overview.list_files`，生产代码一处都没调用
    （资源页进文件夹用的是 build_overview），删了；这些用例锁的是 `_files` 本身，照原样调它。
    """
    from bll.store import customer_overview as _co

    orders = _co._orders(conn, f) if f.order_ids is not None else []
    return _co._files(conn, f, orders, limit or _co.file_limit())

TODAY = datetime(2026, 9, 24, 9, 0)


def _order(i: int, **kw) -> dict:
    row = {"id": i, "order_no": f"JX260916{i:03d}",
           "customer": "山东冠鲁玻璃", "project_name": f"歇甲庄{i}号楼", "status": "draft",
           "source": "erpf", "order_date": "2026-09-16", "delivery_date": "",
           "created_at": "2026-09-16 10:36:02", "updated_at": "2026-09-20 08:00:00"}
    row.update(kw)
    return row


def _file(i: int, **kw) -> dict:
    row = {"id": i, "file_name": f"合同{i}.pdf", "doc_kind": "contract", "doc_kind_zh": "合同",
           "preview_zh": "应用内预览", "size_text": "120 KB", "order_label": "JX260916001 · 歇甲庄",
           "created_at": "2026-09-16 10:36:02", "mtime": None, "oss_key": f"erpf/{i}.pdf"}
    row.update(kw)
    return row


# ---------------------------------------------------------------- 与资源页表格同一份

def test_status_and_source_words_match_the_resources_page() -> None:
    """资源页之后改成转引这里；在那之前两份必须一字不差（改一边忘一边，表格与卡片就说两样话）。"""
    import activity.orders_activity as oa

    assert ct.STATUS_ZH == oa._STATUS_ZH          # noqa: SLF001
    assert ct.SOURCE_ZH == oa._SOURCE_ZH          # noqa: SLF001


def _page():
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from activity.orders_activity import OrdersActivity

    page = OrdersActivity()
    page._exec_dialogs = False                    # noqa: SLF001
    return page


def _cells(table, r: int) -> tuple:
    return tuple(table.item(r, c).text() if table.item(r, c) else ""
                 for c in range(table.columnCount()))


def test_order_values_are_exactly_the_order_table_row() -> None:
    """卡片「复制全部信息」与表格「复制整行」必须是同一段字：拿资源页真的 `_fill_orders` 比。"""
    rows = [
        _order(1),
        _order(2, order_no="", customer="", project_name="", status="quoted",
               source="lkd", order_date="", delivery_date="2026-10-01"),
        _order(3, status="odd_code", source="", order_date=None, customer=None),
    ]
    page = _page()
    page._fill_orders(rows, None)                  # noqa: SLF001
    table = page._orders_table                     # noqa: SLF001
    assert table.rowCount() == len(rows)
    # 2026-09-25「任务单数」那一列去掉了；2026-10-23「合同号」「单据号」两列并成「订单号」一列
    assert table.columnCount() == 7
    for r in range(table.rowCount()):
        o = page._order_rows[r]                    # noqa: SLF001 - 表格若按排序换了行序，也按行缓存对
        assert _cells(table, r) == ct.order_values(o)


def test_file_values_are_exactly_the_file_table_row() -> None:
    """前六格与资源页今天的文件表逐格相同；表格补上第七列「最后修改」后七格全比。"""
    files = [
        _file(1),
        _file(2, file_name="", doc_kind="", doc_kind_zh="", preview_zh="", size_text="",
              order_label="", created_at=""),
        _file(3, mtime=1790000000.0),
    ]
    page = _page()
    page._fill_files({"files": files})             # noqa: SLF001
    table = page._files_table                      # noqa: SLF001
    n = table.columnCount()
    assert n in (6, 7)
    for r in range(table.rowCount()):
        f = page._files[r]                         # noqa: SLF001
        assert _cells(table, r) == ct.file_values(f)[:n]
    assert len(ct.file_values(files[0])) == 7
    assert ct.file_values(files[0])[6] == "未提供", "没量到修改时间就说没量到"


# ---------------------------------------------------------------- 月份与日期

def test_month_headers_this_year_other_year_and_missing() -> None:
    assert ct.month_header(ct.month_key("2026-09-16"), TODAY) == "9月"
    assert ct.month_header(ct.month_key("2025-12-03 08:00:00"), TODAY) == "2025年12月"
    assert ct.month_header(ct.month_key(""), TODAY) == "日期未提供"
    assert ct.month_header(ct.month_key("待定"), TODAY) == "日期未提供"
    assert ct.month_header("", TODAY) == "日期未提供"


@pytest.mark.parametrize(("raw", "key"), [
    ("2026-09-16", "2026-09"), ("2026.9.3", "2026-09"), ("2026/09/03 10:00", "2026-09"),
    ("2026年9月", "2026-09"), ("2026年9月3日", "2026-09"), ("20260903", "2026-09"),
    (datetime(2025, 1, 2, 3, 4), "2025-01"), ("2026-13-01", ""), ("随便写的", ""),
    (None, ""), (True, ""),
])
def test_month_key_reads_the_date_forms_in_the_library(raw, key) -> None:
    assert ct.month_key(raw) == key


def test_short_dates() -> None:
    assert ct.short_date("2026-09-23", TODAY) == "9月23日"
    assert ct.short_date("2025-12-23 10:00:00", TODAY) == "2025年12月23日"
    assert ct.short_date("2026年9月", TODAY) == "9月"
    assert ct.short_date("", TODAY) == ""
    assert ct.short_datetime("2026-09-23 10:36:02", TODAY) == "9月23日 10:36"
    assert ct.short_datetime("2026-09-23", TODAY) == "9月23日", "原文没有时刻就不编一个 00:00"


def test_default_today_is_the_factory_clock(monkeypatch) -> None:
    """没给 today 就按厂里的时钟（clock.now），不按机器时钟。"""
    monkeypatch.setattr(clock, "now", lambda: datetime(2025, 6, 1))
    assert ct.month_header("2025-09") == "9月"
    assert ct.month_header("2026-09") == "2026年9月"


# ---------------------------------------------------------------- 页脚

def test_folder_footer_words() -> None:
    o = _order(1)
    assert ct.folder_footer(o, "order_date", TODAY) == "9月16日 下单"
    assert ct.folder_footer(_order(1, order_date=""), "order_date", TODAY) == "9月16日 10:36 录入"
    assert ct.folder_footer(_order(1, order_date="待定"), "order_date", TODAY) == "9月16日 10:36 录入"
    assert ct.folder_footer(o, "updated", TODAY) == "9月20日 08:00 改动"
    assert ct.folder_footer(_order(1, updated_at=""), "updated", TODAY) == "9月16日 10:36 录入"
    assert ct.folder_footer(o, "order_no", TODAY) == "9月16日 下单"
    none = _order(1, order_date="", created_at="", updated_at="")
    for key in ct.SORT_KEYS:
        assert ct.folder_footer(none, key, TODAY) == "日期未提供"


def test_epoch_local_is_beijing_time_not_the_machine_zone() -> None:
    """开发机在美东：按本机时区换就差 12 小时。0 / 负数 / 乱值 = 没量到。"""
    wall = datetime(2026, 9, 23, 10, 36, 5)
    epoch = wall.replace(tzinfo=clock.FACTORY_TZ).timestamp()
    assert ct.epoch_local(epoch) == wall
    assert ct.epoch_local(str(epoch)) == wall
    utc = datetime.fromtimestamp(epoch, timezone.utc).replace(tzinfo=None)
    assert ct.epoch_local(epoch) == utc + timedelta(hours=8)
    for bad in (None, 0, 0.0, -5, "abc", float("nan"), float("inf"), True, 1e20):
        assert ct.epoch_local(bad) is None, bad


def test_file_footer_words() -> None:
    wall = datetime(2026, 9, 23, 10, 36)
    epoch = wall.replace(tzinfo=clock.FACTORY_TZ).timestamp()
    assert ct.file_footer(_file(1, mtime=epoch), TODAY) == "9月23日 10:36 修改"
    assert ct.file_footer(_file(1, mtime=0), TODAY) == "9月16日 10:36 登记"
    assert ct.file_footer(_file(1, mtime="乱写"), TODAY) == "9月16日 10:36 登记"
    assert ct.file_footer(_file(1, mtime=None, created_at=""), TODAY) == "日期未提供"
    old = datetime(2025, 3, 1, 8, 5).replace(tzinfo=clock.FACTORY_TZ).timestamp()
    assert ct.file_footer(_file(1, mtime=old), TODAY) == "2025年3月1日 08:05 修改"


# ---------------------------------------------------------------- 标题

def test_missing_project_name_never_borrows_the_contract_number() -> None:
    o = _order(7, project_name="  ")
    title, missing = ct.folder_title(o)
    assert (title, missing) == ("项目名：未提供", True)
    card = ct.folder_card(o, today=TODAY)
    assert card.title == "项目名：未提供" and card.title_missing
    assert o["order_no"] not in card.title
    assert card.lines[1] == o["order_no"], "订单号仍在它自己那一行"
    assert ct.folder_title(_order(7)) == ("歇甲庄7号楼", False)


def test_folder_lines_say_missing_customer_and_contract() -> None:
    card = ct.folder_card(_order(1, customer="", order_no=""), today=TODAY)
    assert card.lines == ("客户：未提供", "订单号：未提供")
    card = ct.folder_card(_order(1), today=TODAY)
    assert card.lines == ("山东冠鲁玻璃", "JX260916001")
    # 老行里还躺着合同号 / 单据号：卡片一个字都不摆
    old = ct.folder_card(_order(1, order_no="", contract_no="LS260900001", doc_no="S260001"), today=TODAY)
    assert old.lines[1] == "订单号：未提供" and "LS260900001" not in old.tooltip


# ---------------------------------------------------------------- 一整网格

def test_month_groups_follow_the_sort_and_contract_sort_has_none() -> None:
    orders = [
        _order(1, order_date="2026-09-16"),
        _order(2, order_date="2026-08-02"),
        _order(3, order_date="2026-09-01"),
        _order(4, order_date="", created_at=""),
        _order(5, order_date="2025-12-30"),
    ]
    cards = ct.folder_cards(orders, sort_key="order_date", today=TODAY)
    shape = [c.title if c.kind == "header" else c.key for c in cards]
    assert shape == ["9月", 1, 3, "8月", 2, "2025年12月", 5, "日期未提供", 4]
    headers = [c for c in cards if c.kind == "header"]
    assert len({h.key for h in headers}) == len(headers), "一个月只有一个组头"

    by_no = ct.folder_cards(orders, sort_key="order_no", today=TODAY)
    assert [c.key for c in ct.folder_cards(orders, sort_key="contract_no", today=TODAY)] == \
        [c.key for c in by_no], "老设置里存着的「按合同号」当「按订单号」认"
    assert all(c.kind != "header" for c in by_no)
    assert [c.key for c in by_no] == [1, 2, 3, 4, 5]


def test_updated_sort_groups_and_footers_use_the_same_time() -> None:
    orders = [_order(1, updated_at="2026-07-05 09:00:00"), _order(2, updated_at="2026-09-02 09:00:00")]
    cards = ct.folder_cards(orders, sort_key="updated", today=TODAY)
    assert [c.title if c.kind == "header" else c.key for c in cards] == ["9月", 2, "7月", 1]
    assert cards[1].footer == "9月2日 09:00 改动"


def test_table_and_cards_share_one_order() -> None:
    orders = [_order(i, order_date=d) for i, d in
              ((1, "2026-09-01"), (2, "2026-09-03"), (3, ""), (4, "2026-09-03"), (5, "2026-08-30"))]
    for key in ct.SORT_KEYS:
        table_ids = [o["id"] for o in ct.sort_orders(orders, key)]
        card_ids = [c.key for c in ct.folder_cards(orders, sort_key=key, today=TODAY)
                    if c.kind == "folder"]
        assert table_ids == card_ids, key
        # 排两遍结果一样（资源页先排好再交进来，卡片那边又排一遍）
        assert [o["id"] for o in ct.sort_orders(ct.sort_orders(orders, key), key)] == table_ids


def test_task_sheet_count_is_gone_from_copy_values_and_tooltip() -> None:
    """2026-09-25 改版去掉「任务单数」列：复制出来的字是七格（2026-10-23 合同号、单据号并成订单号）、tooltip 不再有「任务单：N 张」，
    而且 `folder_cards` 不再收 `sheet_counts`——收下却不用等于一个转了没反应的旋钮。"""
    cards = ct.folder_cards([_order(1)], today=TODAY)
    card = next(c for c in cards if c.kind == "folder")
    assert card.copy_values == ct.order_values(_order(1))
    assert len(card.copy_values) == 7
    assert "任务单" not in card.tooltip
    with pytest.raises(TypeError):
        ct.folder_cards([_order(1)], sheet_counts={1: 4}, today=TODAY)
    with pytest.raises(TypeError):
        ct.order_values(_order(1), 4)


def test_file_cards_newest_first_grouped_by_month() -> None:
    epoch = datetime(2026, 9, 20, 8, 0).replace(tzinfo=clock.FACTORY_TZ).timestamp()
    files = [
        _file(1, created_at="2026-08-01 10:00:00"),
        _file(2, mtime=epoch, created_at="2026-07-01 10:00:00"),
        _file(3, created_at="2026-09-10 10:00:00"),
        _file(4, created_at=""),
    ]
    cards = ct.file_cards(files, today=TODAY)
    assert [c.title if c.kind == "header" else c.key for c in cards] == \
        ["9月", 2, 3, "8月", 1, "日期未提供", 4]
    assert cards[1].footer.endswith("修改") and cards[2].footer.endswith("登记")


def test_file_type_label_and_badge() -> None:
    assert ct.file_type_label(_file(1)) == "合同 · PDF"
    assert ct.file_type_label(_file(1, file_name="底单")) == "合同 · 无扩展名"
    assert ct.file_type_label(_file(1, doc_kind_zh="", doc_kind="")) == "未分类 · PDF"
    # 行里没带翻好的中文（不是从 customer_overview 来的）就按码现翻，与数据层同一个出处
    assert ct.file_type_label(_file(1, doc_kind_zh="", doc_kind="drawing")) == "图纸 · PDF"
    odd = _file(1, file_name="x.xlsx", doc_kind="plugin_new_kind", doc_kind_zh="")
    assert ct.file_type_label(odd) == "未知类型 · XLSX"
    for name, badge in (("a.pdf", "PDF"), ("a.XLS", "XLS"), ("a.xlsx", "XLS"), ("a.dwg", "DWG"),
                        ("a.docx", "DOC"), ("a.jpg", "IMG"), ("a", "FILE"), ("a.abcdef", "ABCD")):
        assert ct.file_badge({"file_name": name}) == badge
        assert badge.isascii()
    card = ct.file_card(_file(9, file_name=""), today=TODAY)
    assert card.title == "文件名：未提供" and card.title_missing


# ---------------------------------------------------------------- 数据类与纯文字

def test_card_item_equality_ignores_the_raw_row() -> None:
    a = ct.folder_card(_order(1), today=TODAY)
    b = ct.folder_card(dict(_order(1), sha256="changed"), today=TODAY)
    assert a == b and a.row is not b.row
    assert hash(a) == hash(b)
    with pytest.raises(Exception):
        a.title = "改"                            # noqa: B010 - frozen


def test_all_card_texts_are_plain() -> None:
    from tests.test_plain_text_ui import _MARKDOWN_MARKERS, _PICTOGRAPH_RANGES

    epoch = datetime(2026, 9, 20, 8, 0).replace(tzinfo=clock.FACTORY_TZ).timestamp()
    cards = ct.folder_cards([_order(1), _order(2, project_name="", order_date="2025-01-01"),
                             _order(3, order_date="", created_at="")],
                            today=TODAY)
    cards += ct.file_cards([_file(1), _file(2, mtime=epoch, file_name="图.dwg"),
                            _file(3, file_name="", created_at="")], today=TODAY)
    for card in cards:
        texts = [card.title, *card.lines, card.footer, card.badge, card.tooltip, *card.copy_values]
        for text in texts:
            for ch in str(text):
                code = ord(ch)
                assert not any(lo <= code <= hi for lo, hi in _PICTOGRAPH_RANGES), (card.kind, text)
            for marker in _MARKDOWN_MARKERS:
                assert marker not in str(text), (card.kind, text)


def test_an_unknown_doc_kind_says_the_same_words_in_table_card_and_copy() -> None:
    """插件往共库写了一个我们没见过的码：数据层（customer_overview）交出来的那一行，表格那一格、
    卡片上那一行、「复制全部信息」、悬停提示说的是同一句「未知类型」，英文码一处都不露
    （2026-09-24 以前卡片写「其他」、表格与复制出来的却原样是英文码）。"""
    from bll.store import customer_overview, db
    from bll.store.order_filter import LedgerFilter

    conn = db.connect(":memory:")
    conn.execute("INSERT INTO files(sha256, src_path, doc_kind) VALUES('x', 'D:/插件/来件.xlsx', 'plugin_new_kind')")
    conn.commit()
    row = _list_files(conn, LedgerFilter())[0]
    conn.close()

    card = ct.file_card(row, today=TODAY)
    assert ct.file_values(row)[1] == "未知类型"
    assert card.copy_values[1] == "未知类型"
    assert card.lines[0] == "未知类型 · XLSX"
    assert "单据类型：未知类型" in card.tooltip
    for text in (card.title, *card.lines, card.footer, card.tooltip, *card.copy_values):
        assert "plugin_new_kind" not in text, text

    page = _page()
    page._fill_files({"files": [row]})             # noqa: SLF001
    assert page._files_table.item(0, 1).text() == ct.file_values(row)[1]   # noqa: SLF001


@pytest.mark.parametrize(("row", "said"), [
    # 别处照老写法 `DOC_KIND_ZH.get(码, 码)` 拼的行：那一格装的就是码本身
    ({"doc_kind": "plugin_new_kind", "doc_kind_zh": "plugin_new_kind"}, "未知类型"),
    ({"doc_kind": "customer_source", "doc_kind_zh": "customer_source"}, "客户来件"),
    # 只带了那一格、没带码：那一格若是码，照样翻
    ({"doc_kind_zh": "customer_source"}, "客户来件"),
    ({"doc_kind_zh": "odd_code"}, "未知类型"),
    # 已经翻好的中文原样用，不重翻
    ({"doc_kind": "other", "doc_kind_zh": "其他"}, "其他"),
    ({"doc_kind_zh": "未分类"}, "未分类"),
])
def test_a_raw_code_in_the_translated_slot_is_still_translated(row, said) -> None:
    """「单据类型」那一格交来的是英文码时（2026-09-24）：表格那一格、卡片那行、复制出来的字
    都走 `doc_kind_text`，判据在这一处——三处都说人话，英文码一处都不露。"""
    f = _file(1, file_name="来件.xlsx", **{"doc_kind": "", "doc_kind_zh": ""})
    f.update(row)
    card = ct.file_card(f, today=TODAY)
    assert ct.doc_kind_text(f) == said
    assert ct.file_values(f)[1] == said and card.copy_values[1] == said
    assert card.lines[0] == f"{said} · XLSX"
    assert f"单据类型：{said}" in card.tooltip
    code = str(row.get("doc_kind") or row.get("doc_kind_zh"))
    if code.isascii():
        for text in (*card.lines, card.tooltip, *card.copy_values):
            assert code not in text, text


# ---------------------------------------------------------------- 按收件状态排 / 筛（2026-10-21）

def test_inbox_groups_cover_every_inbox_level_exactly_once() -> None:
    """组只认 `bll/inbox/service` 的 LEVEL_*：一个级别都不许漏（漏了那张卡片就落到「还没核对」里藏着），也不许归两组。"""
    from bll.inbox import service

    levels = {v for k, v in vars(service).items() if k.startswith("LEVEL_") and isinstance(v, str)}
    grouped = [lv for _k, _n, lvs in ct.INBOX_GROUPS for lv in lvs if lv]
    assert sorted(grouped) == sorted(set(grouped)), "同一个级别归了两组"
    assert set(grouped) == levels
    assert ct.inbox_group("") == "pending" and ct.inbox_group("新的级别") == "pending"
    assert [k for k, _n, _l in ct.INBOX_GROUPS][0] == "ask" and ct.inbox_group_name("ask") == "要向客户要的"


def test_sort_by_inbox_puts_what_to_ask_the_customer_first_and_keeps_dates_within_a_group() -> None:
    orders = [
        {"id": 1, "order_no": "A", "order_date": "2026-09-01"},
        {"id": 2, "order_no": "B", "order_date": "2026-09-05"},
        {"id": 3, "order_no": "C", "order_date": "2026-09-03"},
        {"id": 4, "order_no": "D", "order_date": "2026-09-04"},
        {"id": 5, "order_no": "E", "order_date": "2026-09-02"},
    ]
    levels = {1: "done", 2: "warn", 3: "alarm", 4: "alarm", 5: ""}
    got = ct.sort_orders(orders, "inbox", level_of=levels.get)
    assert [o["id"] for o in got] == [4, 3, 2, 5, 1]       # 红（新的在前）→ 黄 → 还没核对 → 完单
    # 不给级别：全当「还没核对」，照下单日期排
    assert [o["id"] for o in ct.sort_orders(orders, "inbox")] == [2, 4, 3, 5, 1]


def test_folder_cards_by_inbox_head_each_group_with_its_name() -> None:
    orders = [{"id": 1, "order_no": "A", "order_date": "2026-09-01", "project_name": "甲"},
              {"id": 2, "order_no": "B", "order_date": "2026-09-05", "project_name": "乙"}]
    chips = {1: ("缺 2 项", "alarm", ""), 2: ("齐了", "ok", "")}
    cards = ct.folder_cards(orders, sort_key="inbox", inbox=lambda oid: chips.get(oid, ("", "", "")))
    assert [(c.kind, c.title) for c in cards] == [("header", "要向客户要的"), ("folder", "甲"),
                                                ("header", "齐了"), ("folder", "乙")]
    # 页脚的时间照下单日期那一条认（组内就是这么排的）
    assert "下单" in cards[1].footer
