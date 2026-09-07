"""会话里的可填写表单卡片（离屏）。用户反馈第 4 条。

锁四条：
- **每一格都告诉用户该填什么**（第 4 条明确要求）；
- **带不出来的字段留空 + 说清原因**，绝不填占位数字；
- **必填缺项逐项列出**，不含糊地说「信息不全」；
- **提交仍过确认闸门**：点「生成」先弹确认卡回显最终值，确认才产文件（铁律 2）。
"""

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
        "INSERT INTO orders(contract_no, customer, project_name, order_date,"
        " delivery_date) VALUES('HT001','山东冠鲁','歇甲庄村','2026-08-13','2026-09-20')")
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

def test_every_field_has_an_editor_and_a_hint(db):
    card = FormCard(_spec(db))
    spec = _spec(db)
    for fld in spec.all_fields():
        assert fld.key in card._editors, fld.key      # noqa: SLF001

    from PySide6.QtWidgets import QLabel

    texts = " ".join(w.text() for w in card.findChildren(QLabel) if w.text())
    # 第 4 条要的「提示用户要往文本框里输入哪些东西」
    assert "客户公司全称" in texts
    assert "从客户资料带出" in texts
    # 选项题（下单信息表）是能选也能敲的下拉
    from PySide6.QtWidgets import QComboBox

    box = card._editors["temper"]                  # noqa: SLF001
    assert isinstance(box, QComboBox) and box.isEditable()
    assert [box.itemText(i) for i in range(box.count())] == ["", "全钢", "半钢", "不钢"]
    assert card.values()["temper"] == ""
    card.set_values({"temper": "全钢", "edge": "自己敲的"})
    assert card.values()["temper"] == "全钢" and card.values()["edge"] == "自己敲的"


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


def test_prefilled_fields_are_marked(db):
    from PySide6.QtWidgets import QLabel

    card = FormCard(_spec(db))
    assert card.values()["customer"] == "山东冠鲁"
    texts = " ".join(w.text() for w in card.findChildren(QLabel) if w.text())
    assert "已按库里的数据带出来" in texts


# ---------------------------------------------------------------- 自检

def test_submit_blocked_until_required_filled(db):
    """必填缺项**逐项列出**，且不发 submitted。"""
    card = FormCard(_spec(db))
    submitted: list[dict] = []
    card.submitted.connect(submitted.append)

    card.set_values({"project_name": "", "contract_no": ""})   # 把两项必填清空
    card._on_submit()                              # noqa: SLF001
    assert submitted == []                         # 没提交出去
    assert not card._problem.isHidden()            # noqa: SLF001
    problem = card._problem.text()                 # noqa: SLF001
    assert "项目名称" in problem and "合同编号" in problem and "2 项" in problem

    card.set_values({"project_name": "歇甲庄村", "contract_no": "HT001", "deposit_wan": "1.9"})
    card._on_submit()                              # noqa: SLF001
    assert len(submitted) == 1, card._problem.text()   # noqa: SLF001
    assert submitted[0]["deposit_wan"] == "1.9" and submitted[0]["temper"] == ""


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


# ---------------------------------------------------------------- 草稿

def test_save_and_load_draft_through_the_card(db):
    from activity.chat_activity import ChatActivity

    page = ChatActivity()
    said = page.open_form("contract", order_id=1)
    assert "已在会话里打开" in said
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
    assert "钢化：未提供" not in text and "产品表" in text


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
