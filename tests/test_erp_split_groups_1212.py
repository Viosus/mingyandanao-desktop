"""录进 ERP 那一窗的明细分单（2026-12-12 第 6 条）：原「按加工单分」认的是工作表名，改叫「按工作表分」（键还是 "sheet"）；
多「按楼层编号分」（`order_push.floor_prefix`，分隔符在本厂资料 `erp.floor_split_seps`）；每一行能勾，「勾选的分成一单」把勾着的几行
合成新的一单（`order_push.pick_into_part`，照先后重编号、手填附加费跟着它那一单）；分了几单时明细上面一行「第 1 单 12 行、第 2 单 8 行」。
假 ERP（`tests/erp_fake.py`），零联网。"""

from __future__ import annotations

import copy
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
import yaml  # noqa: E402

from bll.erp_api import order_push  # noqa: E402
from bll.erp_api.session import ErpSession  # noqa: E402
from bll.erp_api.settings import DEFAULTS, order_settings  # noqa: E402
from bll.widgets import erp_text  # noqa: E402
from tests.erp_fake import FakeErp, URL  # noqa: E402
from tests.every_row import every_row

PROF = {"erp": {"url": URL, "order_prefix": "JX", "requirements_join": "&",
                "order_defaults": {"SoType": "001", "SoTypeName": "普通订单", "SoType2": "内销", "OursNo": "01",
                                   "PackType": "不需包装", "MinMJ": 0.5},
                "delivery_fh": {"乙方送货": "送货", "甲方自提": "自提"}}}

_LOWE = "12mm超白双银LOW-E钢化+12Ar(结)+12mm超白钢化"
_WHITE = "６ｍｍ白玻"
ITEMS = [
    {"glass_no": "1F-A-01/异形", "product_config": _LOWE, "width_mm": "2120", "height_mm": "2570", "qty": "1",
     "unit_price": "470", "sheet": "皇派"},
    {"glass_no": "2F-B-01", "product_config": _WHITE, "width_mm": "300", "height_mm": "400", "qty": 2,
     "unit_price": "15", "sheet": "派雅"},
    {"glass_no": "1F-A-02", "product_config": _WHITE, "width_mm": "500", "height_mm": "600", "qty": 1,
     "unit_price": "15", "sheet": "皇派"},
    {"glass_no": "12", "product_config": _WHITE, "width_mm": "700", "height_mm": "800", "qty": 1,
     "unit_price": "15", "sheet": "派雅"},
]
DRAFT = {
    "customer": "嘉林建设集团有限公司", "customer_no": "", "project_name": "尊御府", "salesman": "翟某",
    "order_date": "2026-11-18", "delivery_date": "2026-11-25", "delivery_mode": "乙方送货",
    "requirements": ["磨边：精磨四边；"], "items": ITEMS,
}


def _session(fake: FakeErp) -> ErpSession:
    return ErpSession(URL, "2026017", "pw", transport=fake.transport())


def _draft(**more) -> dict:
    return copy.deepcopy(dict(DRAFT, **more))


def _plan(draft: dict | None = None, prof: dict | None = None):
    with _session(FakeErp()) as s:
        return order_push.make_plan(s, draft or _draft(), prof=prof or PROF)


def _with_hand_fee(plan):
    """「木箱 300 元」挑成手填附加费（`fee:` 那一种，第几单人管）。"""
    fee = plan.fees[0]
    order_push.choose_fee(plan, 0, next(t for t, _l in fee.options if t.startswith("fee:")))
    return fee


def _parts(plan) -> list:
    return [ln["part"] for ln in plan.lines]


# ---------------------------------------------------------------- 楼层编号的前缀

@every_row("no, want", [
    ("BL-01/异形", "BL"),                    # 先去掉编号后面的记号
    ("BL-01/异形/3孔2夹/图4", "BL"),
    ("1F-A-01", "1F-A"),
    ("HP01", "HP"),
    ("Z2-FF-OC-GL01-040", "Z2-FF-OC-GL01"),
    ("ＢＬ－０２", "BL"),                      # 全半角拉平
    ("bl_03", "BL"),                          # 大小写拉平
    ("BL-01A", "BL"),                         # 号后面带一两个字母也是号
    ("GS-03/MQ4-04", "GS-03/MQ4"),            # 编号本身带的斜杠不拆
    ("1F-A-01\nR1500", "1F-A"),               # 下一行的弯钢半径不要
    ("B1-12", "B1"),
    ("南主-7", "南主"),
    ("12", ""),                               # 只写了数：合成一组
    ("", ""),
    (None, ""),
])
def test_floor_prefix_drops_the_trailing_number_and_separators(no, want):
    assert order_push.floor_prefix(no) == want


def test_floor_prefix_takes_the_separators_it_is_given():
    assert order_push.floor_prefix("1F~A~01", ["~"]) == "1F~A"
    assert order_push.floor_prefix("1F~A~01") == "1F~A~"                      # 缺省的分隔符里没有「~」：照留
    assert order_push.floor_prefix("1F-A-01", []) == "1F-A-"                  # 配成空的：一个都不去


# ---------------------------------------------------------------- 一键分

def test_sheet_floor_product_and_one():
    plan = _plan()
    assert order_push.SPLIT_MODES == ("sheet", "floor", "product", "one")
    assert order_push.split_groups(plan, "sheet") == 2 and order_push.split_groups(plan, "floor") == 3
    assert order_push.split_groups(plan, "one") == 1
    assert order_push.split_lines(plan, "sheet") == "分成 2 单。"              # 皇派 / 派雅：工作表名
    assert _parts(plan) == [1, 2, 1, 2]
    assert order_push.split_lines(plan, "floor") == "分成 3 单。"
    assert _parts(plan) == [1, 2, 1, 3]                                        # 1F-A、2F-B、只写了数的那一行
    assert [r["part"] for r in plan.draft["items"]] == [1, 2, 1, 3]            # 记回待录入单
    assert order_push.parts_count(plan) == [(1, 2), (2, 1), (3, 1)]
    assert erp_text.parts_line(order_push.parts_count(plan)) == "第 1 单 2 行、第 2 单 1 行、第 3 单 1 行"
    assert order_push.split_lines(plan, "one") == "合成一单。"
    assert order_push.parts_count(plan) == [(1, 4)]


def test_floor_split_reads_the_separators_from_the_company_profile():
    items = [dict(ITEMS[1], glass_no="甲~01"), dict(ITEMS[2], glass_no="甲02"), dict(ITEMS[3], glass_no="乙~01")]
    prof = copy.deepcopy(PROF)
    plan = _plan(_draft(items=items), prof)
    assert order_push.split_groups(plan, "floor") == 3                         # 缺省不认「~」：「甲~」「甲」是两组
    prof["erp"]["floor_split_seps"] = ["~"]
    plan = _plan(_draft(items=items), prof)
    assert plan.settings["floor_split_seps"] == ["~"]
    assert order_push.split_lines(plan, "floor") == "分成 2 单。" and _parts(plan) == [1, 1, 2]


# ---------------------------------------------------------------- 勾选的分成一单

def test_picked_rows_become_a_new_part_and_parts_are_renumbered():
    plan = _plan()
    assert order_push.pick_into_part(plan, []) == "没有勾选明细。" and _parts(plan) == [1, 1, 1, 1]
    assert order_push.pick_into_part(plan, [1, 3]) == "分成 2 单。"
    assert _parts(plan) == [1, 2, 1, 2] and [r["part"] for r in plan.draft["items"]] == [1, 2, 1, 2]
    # 勾第一行：它照先后成了第 1 单，别的往后挪（不留空号）
    assert order_push.pick_into_part(plan, [0]) == "分成 3 单。"
    assert _parts(plan) == [1, 2, 3, 2]
    assert order_push.pick_into_part(plan, [0, 1, 2, 3]) == "合成一单。"
    assert order_push.parts(plan) == [1]
    assert order_push.pick_into_part(plan, [9, -1, True]) == "没有勾选明细。"   # 下标不对的不算


def test_a_hand_fee_follows_its_part_and_one_without_lines_stays_flagged():
    draft = _draft(contract_extras=[{"name": "木箱", "qty": "1", "unit": "个", "unit_price": "300", "amount": "300"}])
    plan = _plan(draft)
    fee = _with_hand_fee(plan)
    order_push.split_lines(plan, "sheet")                                      # [1, 2, 1, 2]，附加费落第 1 单
    order_push.set_fee_part(plan, 0, "2")
    order_push.pick_into_part(plan, [1, 3])                                    # 第 2 单整单被勾走：附加费跟着去新的那一单
    assert _parts(plan) == [1, 2, 1, 2] and order_push.part_of(fee.part) == 2
    assert plan.draft["contract_extras"][0]["part"] == 2
    order_push.pick_into_part(plan, [3])                                       # 第 2 单只勾走一行：附加费留在原来那一单
    assert _parts(plan) == [1, 2, 1, 3] and order_push.part_of(fee.part) == 2
    order_push.set_fee_part(plan, 0, "7")                                      # 录进一单没有明细的：照旧拦着、说出来
    order_push.pick_into_part(plan, [0])
    assert _parts(plan) == [1, 2, 3, 4]
    assert order_push.part_of(fee.part) == 5 and any("那一单没有明细" in p for p in plan.problems())


# ---------------------------------------------------------------- 配置

def test_the_separators_default_equals_the_template_and_provisioning_checks_them():
    tpl = yaml.safe_load((ROOT / "config" / "company.example.yaml").read_text(encoding="utf-8"))
    assert tpl["erp"]["floor_split_seps"] == DEFAULTS["floor_split_seps"]
    assert " " in DEFAULTS["floor_split_seps"]
    assert order_settings({"erp": {"floor_split_seps": ["~", " ", ""]}})["floor_split_seps"] == ["~", " "]
    assert order_settings({"erp": {"floor_split_seps": "-"}})["floor_split_seps"] == DEFAULTS["floor_split_seps"]
    from bll.auth.company_provision import validate_company_yaml

    parsed, why = validate_company_yaml('name: "某厂"\nerp:\n  floor_split_seps: "-"\n')
    assert parsed is None and "floor_split_seps" in why
    parsed, why = validate_company_yaml('name: "某厂"\nerp:\n  floor_split_seps: ["-", " "]\n')
    assert parsed is not None, why


def test_button_names_follow_the_modes():
    assert erp_text.SPLIT_BUTTONS == ("按工作表分", "按楼层编号分", "按产品分", "合成一单")
    assert len(erp_text.SPLIT_BUTTONS) == len(order_push.SPLIT_MODES)
    assert erp_text.SPLIT_PICKED == "勾选的分成一单" and erp_text.LINE_PICK_COL == 0
    assert erp_text.LINE_COLUMNS[erp_text.LINE_PICK_COL] == "订序"


# ---------------------------------------------------------------- 录单窗

def _dialog(plan):
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from ui.widgets.erp_push_dialog import ErpPushDialog

    return ErpPushDialog(plan, session=None, conn_factory=None)


def test_the_window_ticks_rows_and_puts_them_into_one_part():
    from PySide6.QtCore import QCoreApplication, Qt
    from PySide6.QtWidgets import QPushButton

    plan = _plan()
    dlg = _dialog(plan)
    try:
        btns = dlg._split_btns  # noqa: SLF001
        head = [b.text() for b in dlg.findChildren(QPushButton) if b.objectName().startswith("erpPushSplit_")]
        assert head == ["按工作表分", "按楼层编号分", "勾选的分成一单", "按产品分", "合成一单"]
        assert not btns["sheet"].isHidden() and not btns["floor"].isHidden() and not btns["picked"].isHidden()
        assert btns["one"].isHidden() and not btns["picked"].isEnabled()
        parts_line = dlg.findChild(type(dlg._parts_line), "erpPushPartsLine")  # noqa: SLF001
        assert parts_line.isHidden() and parts_line.text() == ""
        cell = dlg._lines.item(1, erp_text.LINE_PICK_COL)  # noqa: SLF001
        assert cell.flags() & Qt.ItemFlag.ItemIsUserCheckable and cell.text() == "2"
        cell.setCheckState(Qt.CheckState.Checked)
        dlg._lines.item(3, erp_text.LINE_PICK_COL).setCheckState(Qt.CheckState.Checked)  # noqa: SLF001
        QCoreApplication.processEvents()
        assert btns["picked"].isEnabled() and plan.lines[1].get("part") in (None, 1)   # 勾只记下、不改
        btns["picked"].click()
        assert dlg._status.text() == "分成 2 单。"  # noqa: SLF001
        assert [ln["part"] for ln in dlg.plan().lines] == [1, 2, 1, 2]
        assert dlg._lines.item(1, erp_text.LINE_PART_COL).text() == "2"  # noqa: SLF001
        assert dlg._lines.item(1, erp_text.LINE_PICK_COL).checkState() == Qt.CheckState.Unchecked  # noqa: SLF001
        assert not btns["picked"].isEnabled() and not btns["one"].isHidden()
        assert not parts_line.isHidden() and parts_line.text() == "第 1 单 2 行、第 2 单 2 行"
        dlg._lines.item(0, erp_text.LINE_PICK_COL).setCheckState(Qt.CheckState.Checked)  # noqa: SLF001
        QCoreApplication.processEvents()
        assert btns["picked"].isEnabled()
        assert dlg.split("floor") == "分成 3 单。"
        assert not btns["picked"].isEnabled()                                  # 一键分之后勾清掉
        assert dlg._lines.item(0, erp_text.LINE_PICK_COL).checkState() == Qt.CheckState.Unchecked  # noqa: SLF001
        assert parts_line.text() == "第 1 单 2 行、第 2 单 1 行、第 3 单 1 行"
        assert dlg.split("one") == "合成一单。" and parts_line.isHidden()
    finally:
        dlg.deleteLater()


def test_floor_and_sheet_buttons_hide_when_they_cannot_split_and_one_row_has_no_ticks():
    from PySide6.QtCore import Qt

    same = [dict(ITEMS[1], glass_no="BL-01", sheet=""), dict(ITEMS[2], glass_no="BL-02", sheet="")]
    dlg = _dialog(_plan(_draft(items=same)))
    try:
        btns = dlg._split_btns  # noqa: SLF001
        assert btns["sheet"].isHidden() and btns["floor"].isHidden()
        assert not btns["picked"].isHidden() and not btns["product"].isHidden()
    finally:
        dlg.deleteLater()
    dlg = _dialog(_plan(_draft(items=[copy.deepcopy(ITEMS[0])])))
    try:
        btns = dlg._split_btns  # noqa: SLF001
        assert btns["picked"].isHidden() and btns["product"].isHidden()
        assert not dlg._lines.item(0, erp_text.LINE_PICK_COL).flags() & Qt.ItemFlag.ItemIsUserCheckable  # noqa: SLF001
    finally:
        dlg.deleteLater()
