# -*- coding: utf-8 -*-
"""资源页那几句字（2026-10-26 从 activity/orders_activity.py 挪进 bll/widgets/folder_text.py，网页版资源页同一份）。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.widgets import card_text, folder_text  # noqa: E402


def test_order_summary_says_missing_values_and_counts():
    lines = folder_text.order_summary_lines({"customer": "冠鲁", "status": "complete", "source": "erpf"},
                                            {"task_sheets": 2, "files": 5})
    assert lines[0] == "订单号：未提供"
    assert "状态：信息收集完全" in lines and "来源：本系统" in lines
    assert lines[-2].startswith("任务单：2 张") and lines[-1].startswith("客户资料文件：5 份")
    assert folder_text.order_summary_title({"customer": "冠鲁", "project_name": "A地块"}) \
        == "当前单「冠鲁 · A地块」（订单号未提供）的概况"
    assert folder_text.order_summary_title({"order_no": "JX260101001"}) == "当前单「JX260101001」的概况"


def test_where_text_priority():
    assert folder_text.where_text(order_no="JX1", in_folder=True, customer="冠鲁") == "订单号「JX1」名下"
    assert folder_text.where_text(in_folder=True, customer="冠鲁") == "这一单名下"
    assert folder_text.where_text(customer="冠鲁", describe="x") == "「冠鲁」名下"
    assert folder_text.where_text(describe="业务员「王」") == "按 业务员「王」检索的范围里"
    assert folder_text.where_text() == "库里"


def test_scope_summary_and_notes():
    lines = folder_text.scope_summary_lines("库里", [{"id": 1}, {"id": 2}], {1: 3}, {"sheet_count": 3})
    assert lines == ["范围：库里", "订单：2 个（其中 1 个已有任务单）", "任务单：3 张　文件：0 份", "最近制单日期：未提供"]
    assert folder_text.scope_summary_title("全部客户") == "当前范围的概况"
    assert folder_text.log_note("库里", 0) == "库里没有变动记录"
    assert folder_text.files_note("这一单名下", 0) == "这一单名下没有文件"
    assert folder_text.files_note("x", 3) == "共 3 份"
    assert folder_text.log_values({"at": "t", "actor": "张三", "action_zh": "改订单号", "entity_zh": "订单",
                                   "entity_id": 7, "text": "a 改成 b"}) == ("t", "张三", "改订单号", "订单 #7", "a 改成 b")


def test_shown_file_names_the_folder_and_hides_raw_codes():
    shown = folder_text.shown_file({"order_label": "", "doc_kind": "customer_source", "doc_kind_zh": "customer_source"},
                                   {"order_no": "", "project_name": "A地块"})
    assert shown["order_label"] == "A地块" and shown["doc_kind_zh"] == "未知类型"
    assert folder_text.shown_file({"order_label": ""}, None)["order_label"] == ""


def test_columns_match_the_card_values():
    assert len(folder_text.ORDER_COLUMNS) == len(card_text.order_values({}))
    assert len(folder_text.FILE_COLUMNS) == len(card_text.file_values({}))
    assert [k for k, _ in folder_text.SORT_CHOICES] == list(card_text.SORT_KEYS)


def test_header_lines_and_narrow_plan():
    assert folder_text.selection_text() == ""
    assert folder_text.selection_text("冠鲁", "") == "当前客户「冠鲁」，当前订单号「未提供」"
    assert folder_text.stats_line("订单 3 个", "") == "订单 3 个"
    assert folder_text.stats_line("订单 3 个", "JX1") == "订单 3 个　｜　当前单：JX1"
    assert folder_text.folder_meta({"status": "topping_up"}) == "客户：未提供 · 订单号：未提供 · 信息补充中"
    assert folder_text.current_name({}) == "订单号未提供的那一单"
    assert folder_text.narrow_plan({}, by_customer=True)[:2] == (None, None)
    assert folder_text.narrow_plan({}, by_customer=False)[:2] == (None, "")
