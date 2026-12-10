"""会话里的可填写表单卡片（离屏）。用户反馈第 4 条。

锁四条：
- ~~每一格都告诉用户该填什么~~——2026-09-28 铁律 12 取代：forms.yaml 的 `hint:` 不再渲染，
  字段名只写名字；
- **带不出来的字段留空 + 说清原因**，绝不填占位数字（那是这一格的状态，不是提示）；
- **缺项逐项列出**，不含糊地说「信息不全」；2026-09-08 起合同项不拦生成，缺项写进确认卡；
- **提交仍过确认闸门**：点「生成」先弹确认卡回显最终值，确认才产文件（铁律 2）。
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

from bll.forms import load_form_spec  # noqa: E402
from bll.store import db as db_mod  # noqa: E402
from ui.widgets.chat_form import FormCard  # noqa: E402

_app = QApplication.instance() or QApplication([])


@pytest.fixture
def db(monkeypatch, tmp_path):
    path = str(tmp_path / "form_ui.db")
    conn = db_mod.connect(path)
    conn.execute(
        "INSERT INTO orders(order_no, customer, project_name, order_date,"
        " delivery_date) VALUES('JX260813001','山东冠鲁','歇甲庄村','2026-08-13','2026-09-20')")
    conn.commit()
    conn.close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    return path


def _spec(db_path, order_id=1):
    conn = db_mod.connect(db_path)
    try:
        return load_form_spec("contract", conn=conn, order_id=order_id)
    finally:
        conn.close()


# ---------------------------------------------------------------- 提示

def test_every_field_has_an_editor_and_no_usage_hint(db):
    """每一格都有编辑框；forms.yaml 里的 `hint:`（「客户公司全称，要与营业执照一致……」
    「从客户资料带出」这类）**不再渲染**——2026-09-28 铁律 12 取代第 4 条的「每一格下面写清该填什么」。
    在代码里停，不靠改模板：升级上来的机器留着自己那份 forms.yaml。字段名只写名字，
    不再接「（必填）」「（建议填）」。"""
    card = FormCard(_spec(db))
    spec = _spec(db)
    for fld in spec.all_fields():
        assert fld.key in card._editors, fld.key      # noqa: SLF001

    from PySide6.QtWidgets import QLabel

    texts = [w.text() for w in card.findChildren(QLabel) if w.text()]
    joined = " ".join(texts)
    # 那几句说明直接从 forms.yaml 取：2026-10-04 起代码不再把 `hint:` 读进 `FormField`（没人看）
    from bll.config import load_forms_config

    hints = [" ".join(str(f.get("hint") or "").split())
             for g in (load_forms_config() or {}).get("contract", {}).get("groups") or []
             for f in g.get("fields") or [] if str(f.get("hint") or "").strip()]
    assert hints, "forms.yaml 里本来就写着 hint——这条用例要证明的是它们不上屏"
    for h in hints:
        assert h not in joined, h
    assert "从客户资料带出" not in joined and "客户公司全称" not in joined
    assert not any(t.endswith("（必填）") or t.endswith("（建议填）") for t in texts), texts
    labels = {w.text() for w in card.findChildren(QLabel) if w.objectName() == "formFieldLabel"}
    assert {f.label for f in spec.all_fields()} <= labels
    # 分组标题也只写名字：forms.yaml 里「下单信息（合同上没有的项，选填；答了的印进…）」
    # 那半句括号是用法说明（复核抓到的），在代码里剥
    groups = [w.text() for w in card.findChildren(QLabel) if w.objectName() == "formGroupName"]
    assert "下单信息" in groups, groups
    assert any("选填" in g.name for g in spec.groups), "模板里本来就写着——要证明的是它不上屏"
    assert not any("选填" in g or "答了的" in g for g in groups), groups
    # 选项题（下单信息表）是能选也能敲的下拉
    from PySide6.QtWidgets import QComboBox

    box = card._editors["temper"]                  # noqa: SLF001
    assert isinstance(box, QComboBox) and box.isEditable()
    assert [box.itemText(i) for i in range(box.count())] == ["", "全钢", "半钢", "不钢"]
    assert card.values()["temper"] == ""
    card.set_values({"temper": "全钢", "edge": "自己敲的"})
    assert card.values()["temper"] == "全钢" and card.values()["edge"] == "自己敲的"


def test_group_caption_strips_only_usage_brackets():
    """只剥末尾那段带句读或偏长的括号；短括号（单位）与没有括号的名字原样留着。"""
    from ui.widgets.chat_form import group_caption

    assert group_caption("下单信息（选填；答了的印进订单右边的「加工要求」栏）") == "下单信息"
    assert group_caption("下单信息（合同上没有的项，选填；答了的印进「加工要求」栏"
                         "与「下单信息表」附件页）") == "下单信息"
    assert group_caption("付款") == "付款"
    assert group_caption("定金（万元）") == "定金（万元）"
    assert group_caption("（选填，都可以不答）") == "（选填，都可以不答）"   # 整个就是括号：不剥成空
    assert group_caption("") == ""


def test_required_missing_says_the_result_only():
    """必填缺了：逐项说出来、说没生成就停（2026-09-28 铁律 12：不接「补齐之后才能生成」）。"""
    from bll.forms import FormField, FormGroup, FormSpec

    spec = FormSpec(key="t", title="测试单", groups=[FormGroup(name="产品", fields=[
        FormField(key="glass", label="玻璃配置", required=True),
        FormField(key="qty", label="片数", required=True, value="3"),
    ])])
    card = FormCard(spec)
    submitted: list[dict] = []
    card.submitted.connect(submitted.append)
    card._on_submit()                              # noqa: SLF001
    assert not submitted
    text = card._problem.text()                    # noqa: SLF001
    assert text == "还有 1 项必填没写：玻璃配置，没生成。", text


def test_missing_field_says_why_not_a_placeholder(db):
    """带不出来的字段：留空 + 说清原因，**不填占位数字**。"""
    from PySide6.QtWidgets import QLabel

    card = FormCard(_spec(db))
    values = card.values()
    assert values["customer_address"] == ""      # 没客户资料 → 空着
    assert values["deposit_wan"] == ""           # 纯手填 → 空着

    texts = " ".join(w.text() for w in card.findChildren(QLabel) if w.text())
    assert "带不出来" in texts and "客户资料" in texts
    assert "0.00" not in values["deposit_wan"]


def test_prefilled_fields_carry_no_note(db):
    """预填来的值就摆在格子里（数据）；原先底下那行「（已按库里的数据带出来，可以改）」
    2026-09-28 铁律 12 删了。带不出来的那一句照旧（铁律 3，见上一条）。"""
    from PySide6.QtWidgets import QLabel

    card = FormCard(_spec(db))
    assert card.values()["customer"] == "山东冠鲁"
    texts = " ".join(w.text() for w in card.findChildren(QLabel) if w.text())
    assert "已按库里的数据带出来" not in texts


def test_readout_panel_without_files_says_only_the_fact():
    """这一单名下没有文件：标题上只写「没有文件」这件事实，展开键不摆（没东西可展开）；
    原先那句「到资源页「导入资料」把合同或料单导进来……」与展开键的悬停说明都删了（铁律 12）。"""
    from PySide6.QtWidgets import QLabel

    from ui.widgets.chat_form import ReadoutPanel

    panel = ReadoutPanel([])
    texts = [w.text() for w in panel.findChildren(QLabel) if w.text()]
    assert texts == ["从文件读出来的信息（没有文件）"], texts
    assert panel._toggle.isHidden() and panel._toggle.toolTip() == ""   # noqa: SLF001


# ---------------------------------------------------------------- 自检

def test_advised_fields_do_not_block_submit(db):
    """2026-09-08 用户拍板「硬约束只有产品本身的参数，交期之类的无所谓的」：
    合同项缺了**照样提交**，缺项由确认卡如实列出（见 test_confirm_card_lists_missing_advised）。"""
    card = FormCard(_spec(db))
    submitted: list[dict] = []
    card.submitted.connect(submitted.append)

    card.set_values({"project_name": "", "contract_no": "", "deposit_wan": "1.9"})
    card._on_submit()                              # noqa: SLF001
    assert len(submitted) == 1, card._problem.text()   # noqa: SLF001
    assert submitted[0]["deposit_wan"] == "1.9" and submitted[0]["temper"] == ""
    assert submitted[0]["project_name"] == ""      # 空的就是空的，不编数
    # 缺项本身还是要说出来的，只是说在确认卡上，不拦在这里
    spec = _spec(db)
    for fld in spec.all_fields():
        fld.value = submitted[0].get(fld.key, "")
    labels = [f.label for f in spec.missing_advised()]
    # 订单号那一格是程序带出来的只读格（2026-10-23），不算建议填
    assert labels == ["项目名称"], labels


def test_confirm_card_does_not_list_missing_advised(db):
    """建议填的缺项原先写进确认卡（「空着的：…」）；2026-10-15 用户「检查所有页面上的提醒文字，全删」之后不摆了，
    卡片上只有问题与要写进去的值（缺项照样不拦生成，文书里照样空着）。"""
    from activity.chat_activity import ChatActivity
    from PySide6.QtWidgets import QLabel
    from ui.widgets.chat_bubbles import ConfirmCard

    page = ChatActivity()
    page.open_form("contract", order_id=1)
    card = page._form_cards["contract"]            # noqa: SLF001
    card.set_values({"project_name": "", "contract_no": ""})
    card._on_submit()                              # noqa: SLF001

    confirms = page.findChildren(ConfirmCard)
    assert confirms
    text = " ".join(w.text() for w in confirms[-1].findChildren(QLabel) if w.text())
    assert "空着的：" not in text and "自动填入" not in text
    # 卡片上只有问题与要写进去的值（2026-09-28 铁律 12），不接「不填也能生成（…），填了更完整」那半句说明
    assert "确认之后会生成文件" not in text
    assert "不填也能生成" not in text and "填了更完整" not in text


def test_empty_date_is_not_filled_with_today(db):
    """原本空着的日期不许被「今天」顶替（铁律 3：不编数）。"""
    conn = db_mod.connect(db)
    conn.execute("UPDATE orders SET delivery_date = ''")
    conn.commit()
    conn.close()

    card = FormCard(_spec(db))
    assert card.values()["delivery_date"] == ""


def test_filled_date_survives_roundtrip(db):
    card = FormCard(_spec(db))
    assert card.values()["delivery_date"] == "2026-09-20"


def test_date_cells_are_calendars_and_the_agreement_cell_can_still_be_typed(db):
    """2026-10-25 日期一律能点选：`kind: date` 的格（签订日期）是只读的点选框；写日期也写约定的格（「交期」是
    `kind: text`）能手敲、框尾带月历；别的格照旧是普通输入框。值一律从 `text()` 读。"""
    from PySide6.QtCore import QDate
    from PySide6.QtWidgets import QLineEdit

    from ui.widgets.date_field import DateField

    card = FormCard(_spec(db))
    editors = card._editors                                                 # noqa: SLF001
    sign, due, customer = editors["sign_date"], editors["delivery_date"], editors["customer"]
    assert isinstance(sign, DateField) and sign.isReadOnly() and sign.text() == "2026-08-13"
    assert isinstance(due, DateField) and not due.isReadOnly() and due.text() == "2026-09-20"
    assert type(customer) is QLineEdit
    assert sign.accessibleName() == "签订日期" and sign.placeholderText() == "未提供"
    due.setText("定金到账后 15 个工作日")
    sign.pick(QDate(2026, 10, 25))
    got = card.values()
    assert got["delivery_date"] == "定金到账后 15 个工作日" and got["sign_date"] == "2026-10-25"
    card.set_values({"sign_date": "2026-10-01", "delivery_date": ""})
    assert card.values()["sign_date"] == "2026-10-01" and card.values()["delivery_date"] == ""


# ---------------------------------------------------------------- 草稿

def test_save_and_load_draft_through_the_card(db):
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    said = page.open_form("contract", order_id=1)
    assert "已在对话里打开" in said
    card = page._form_cards["contract"]            # noqa: SLF001

    card.set_values({"deposit_wan": "19000"})
    card.saved.emit(card.values())
    conn = db_mod.connect(db)
    n = conn.execute("SELECT COUNT(*) FROM form_drafts").fetchone()[0]
    conn.close()
    assert n == 1

    # 重开表单时提示有草稿
    page2 = ChatActivity()
    page2.open_form("contract", order_id=1)
    card2 = page2._form_cards["contract"]          # noqa: SLF001
    assert not card2._load_btn.isHidden()          # noqa: SLF001
    assert "上次保存于" in card2._draft_line.text()  # noqa: SLF001
    assert "点「" not in card2._draft_line.text()    # noqa: SLF001 - 不接下一步（铁律 12）

    card2.load_draft_requested.emit()
    assert card2.values()["deposit_wan"] == "19000"


# ---------------------------------------------------------------- 闸门

def test_submitting_goes_through_a_confirm_card(db):
    """**提交仍过确认闸门**：点「生成」先弹确认卡，不直接产文件（铁律 2）。"""
    from activity.chat_activity import ChatActivity
    from ui.widgets.chat_bubbles import ConfirmCard

    page = ChatActivity()
    page.open_form("contract", order_id=1)
    card = page._form_cards["contract"]            # noqa: SLF001
    card.set_values({"deposit_wan": "1.9", "payment_terms": "签订后付 30% 定金"})
    card._on_submit()                              # noqa: SLF001

    confirms = [w for w in page.findChildren(ConfirmCard)]
    assert confirms, "点生成之后应当出现确认卡片"
    # 确认卡上要原样回显最终值；没答的选填项不刷屏
    from PySide6.QtWidgets import QLabel

    text = " ".join(w.text() for w in confirms[-1].findChildren(QLabel) if w.text())
    assert "1.9" in text and "签订后付 30% 定金" in text
    # 2026-10-15 界面上不留提醒：「产品表、合计与大写：按…自动填入」那句说明不摆了，「会生成：」照摆
    assert "钢化：未提供" not in text and "自动填入" not in text and "会生成：" in text


def test_cancelling_the_confirm_generates_nothing(db, tmp_path, monkeypatch):
    from activity.chat_activity import ChatActivity
    from bll import exports_docx

    made: list = []
    monkeypatch.setattr(exports_docx, "render_form_docx",
                        lambda *a, **k: made.append(1) or (tmp_path / "x.docx", ""))

    page = ChatActivity()
    page.open_form("contract", order_id=1)
    spec = _spec(db)
    page._do_generate(spec, {"customer": "山东冠鲁"}, False)   # noqa: SLF001
    assert made == []
    card = page._form_cards["contract"]            # noqa: SLF001
    assert "没有生成文件" in card._problem.text()   # noqa: SLF001


def test_unknown_form_is_reported(db):
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    said = page.open_form("根本没有这张表")
    assert "没有叫" in said


def test_ai_can_open_the_form():
    """AI 的 open_form 动作落到工作区的表单页（v0.4.1：会话优先级最高，不被占）。"""
    from activity.ui_actions import resolve

    page, params, err = resolve("open_form", {"form": "contract"})
    assert page == "form" and params == {"form": "contract"} and err == ""

    page, _, err = resolve("open_form", {"form": "报销单"})
    assert page == "" and "没有叫" in err and "contract" in err


def test_order_format_choice_defaults_to_both(db):
    """「订单版式」（2026-09-14 用户「必须按照那两个格式来」）：缺省两份都出，可改。

    这一格的缺省值来自 config/forms.yaml 的 `default`——它只用于「出哪种版式」这类
    纯操作选项，业务数据一律不许用缺省值兜底（那就成了编数，铁律 3）。
    """
    from PySide6.QtWidgets import QComboBox

    card = FormCard(_spec(db))
    box = card._editors["doc_format"]             # noqa: SLF001
    assert isinstance(box, QComboBox)
    assert card.values()["doc_format"] == "两份都出"
    options = [box.itemText(i) for i in range(box.count())]
    assert "加工承揽合同（Excel，逐片明细）" in options and "大合同（Word，按配置汇总）" in options
    # 缺省值不是「预填来的」，不该被当成库里带出来的东西，也不该催人补
    fld = {f.key: f for f in _spec(db).all_fields()}["doc_format"]
    assert not fld.prefilled and not fld.missing_reason


def test_form_page_opens_a_second_card_for_another_order(db):
    """点名另一单时另开一张，不把第一单那张当成「已经开着了」（2026-09-24 P5 复核）。

    交付页「生成合同文书」说按资源里当前那一单预填；表单页原先只认表单名，第二次点出来的
    还是第一单的那张——要签出去的合同按错单预填。结果与草稿提示也要写回**各自那张卡**。
    """
    from activity.form_activity import FormActivity

    conn = db_mod.connect(db)
    conn.execute(
        "INSERT INTO orders(order_no, customer, project_name, order_date,"
        " delivery_date) VALUES('JX260819001','米兰之窗','乙工程','2026-08-19','2026-09-30')")
    conn.commit()
    conn.close()

    page = FormActivity()
    page.apply_params({"form": "contract", "order_id": 1})
    first = page._form_cards["contract"]                              # noqa: SLF001
    said = page.apply_params({"form": "contract", "order_id": 1})
    assert "已经开着了" in said and page._form_cards["contract"] is first  # noqa: SLF001

    page.apply_params({"form": "contract", "order_id": 2})
    second = page._form_cards["contract"]                             # noqa: SLF001
    assert second is not first and second._spec.order_id == 2         # noqa: SLF001

    page._do_generate(first._spec, {}, False, card=first)             # noqa: SLF001
    assert "已取消" in first._problem.text()                           # noqa: SLF001
    assert "已取消" not in second._problem.text(), "第一张的结果写到了第二张卡上"  # noqa: SLF001
