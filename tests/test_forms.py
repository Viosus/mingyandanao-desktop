"""可填写表单与 docx 生成（纯 bll）。用户反馈第 4 条。

锁四条：
- **预填只填库里真有的**，取不到留空并说清为什么，绝不编数（铁律 3）；
- **报价里有算不出的行时，金额字段不预填**——半截数字签进合同就是事故；
- **缺项要逐项列出**，不许模糊地说「信息不全」；2026-09-08 起合同项是「建议填」不拦生成
  （用户：硬约束只有产品本身的参数），产品参数的闸门在 bll/exports_order.price_status；
- 草稿可重复写、可保存、提交后不删。
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.forms import (  # noqa: E402
    load_draft,
    load_form_spec,
    save_draft,
)
from bll.store import db as db_mod  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db_mod.connect(str(tmp_path / "t.db"))
    yield c
    c.close()


def _order(conn, **kw) -> int:
    fields = {"order_no": "JX260814051", "customer": "山东冠鲁百川幕墙有限公司",
              "project_name": "昌平区北七家镇歇甲庄村(A地块)",
              "order_date": "2026-08-13", "delivery_date": "2026-09-20"}
    fields.update(kw)
    cur = conn.execute(
        "INSERT INTO orders(order_no, customer, project_name, order_date,"
        " delivery_date) VALUES(?,?,?,?,?)",
        tuple(fields[k] for k in ("order_no", "customer", "project_name",
                                  "order_date", "delivery_date")))
    conn.commit()
    return int(cur.lastrowid)


# ---------------------------------------------------------------- 定义

def test_spec_comes_from_config():
    """字段定义在 config/forms.yaml 里，不写死在代码里。"""
    spec = load_form_spec("contract")
    assert spec is not None
    assert spec.title == "工程玻璃定作加工合同"
    keys = {f.key for f in spec.all_fields()}
    for expected in ("customer", "project_name", "contract_no", "sign_date", "delivery_mode",
                     "delivery_date", "deposit_wan", "customer_bank", "packaging", "requirements"):
        assert expected in keys
    # 2026-09-08 用户拍板「导出订单的时候硬约束只有产品本身的参数，交期之类的无所谓的」：
    # 表单这一层**一个必填都不留**——产品参数的闸门在 exports_order.price_status 那一层。
    # 合同上有的项改成「建议填」：缺了如实列出来给人看，但不拦生成。
    assert not [f.key for f in spec.all_fields() if f.required]
    advised = {f.key for f in spec.all_fields() if f.advise}
    assert advised == {"customer", "project_name", "sign_date", "delivery_date"}
    # 合同上「合同编号」那一格印这一单的订单号（2026-10-23 只用订单号）：叫「订单号」、只读、程序带出来
    no = next(f for f in spec.all_fields() if f.key == "contract_no")
    assert (no.label, no.kind, no.source) == ("订单号", "readonly", "order.order_no")
    # 下单信息（合同上没有的）连「建议填」都不是，一律选填（2026-09-05 第 3 条）
    assert not next(f for f in spec.all_fields() if f.key == "packaging").advise
    choice = next(f for f in spec.all_fields() if f.key == "temper")
    assert choice.kind == "choice" and choice.options == ["全钢", "半钢", "不钢"]


def test_unknown_form_says_no():
    assert load_form_spec("根本没有这张表") is None


def test_every_field_has_a_name_and_no_hint_rides_along():
    """每一格都有名字（界面上只写名字）。

    原先这条锁的是反过来的事——用户反馈第 4 条（2026-08）要「提示用户要往文本框里输入哪些东西」，
    这里逐格要求 forms.yaml 写了 `hint:`。2026-09-28 铁律 12（界面上不写提示）取代了它：说明不上屏，
    `FormField.hint` 读了也没人看，2026-10-04 删；名字是唯一留下来的那一样。"""
    from bll.forms import FormField

    spec = load_form_spec("contract")
    assert spec.all_fields()
    for fld in spec.all_fields():
        assert fld.label, fld.key
    assert "hint" not in FormField.__dataclass_fields__, "怎么填的说明不上屏，就别再读进来（铁律 12）"


# ---------------------------------------------------------------- 预填

def test_prefills_from_order(conn):
    order_id = _order(conn)
    spec = load_form_spec("contract", conn=conn, order_id=order_id)
    by_key = {f.key: f for f in spec.all_fields()}

    assert by_key["customer"].value == "山东冠鲁百川幕墙有限公司"
    assert by_key["customer"].prefilled is True
    assert by_key["contract_no"].value == "JX260814051" and by_key["contract_no"].label == "订单号"
    assert by_key["delivery_date"].value == "2026-09-20"


def test_missing_data_is_left_blank_with_a_reason(conn):
    """**取不到就留空并说清为什么**，绝不填占位值（铁律 3）。"""
    order_id = _order(conn, project_name="")
    spec = load_form_spec("contract", conn=conn, order_id=order_id)
    by_key = {f.key: f for f in spec.all_fields()}

    fld = by_key["project_name"]
    assert fld.value == ""
    assert fld.prefilled is False
    assert "没有这项信息" in fld.missing_reason

    # 没客户资料 → 甲方落款留空并说明
    assert by_key["customer_address"].value == ""
    assert "客户资料" in by_key["customer_address"].missing_reason
    # 没加工要求 → 留空并说明
    assert by_key["requirements"].value == "" and by_key["requirements"].missing_reason


def test_quote_context_still_blocks_half_totals(conn):
    """**报价里有算不出的行时金额不进上下文**——半截数字签进合同就是事故（source 仍可在 yaml 里用）。"""
    from bll.forms import _prefill_context

    order_id = _order(conn)
    conn.execute(
        "INSERT INTO quotes(order_id, version, total_area_m2, total_amount,"
        " needs_input_count) VALUES(?, 1, 715.61, NULL, 41)", (order_id,))
    conn.commit()
    ctx = _prefill_context(conn, order_id)
    assert ctx["quote.total_area_m2"] == "715.61"
    assert "quote.total_amount" not in ctx and "41 行算不出价" in ctx["_quote_blocked"]


def test_complete_quote_reaches_context(conn):
    from bll.forms import _prefill_context

    order_id = _order(conn)
    conn.execute(
        "INSERT INTO quotes(order_id, version, total_area_m2, total_amount,"
        " needs_input_count) VALUES(?, 1, 1283.86, 622384.45, 0)", (order_id,))
    conn.commit()
    assert _prefill_context(conn, order_id)["quote.total_amount"] == "622384.45"


def test_company_placeholder_is_not_prefilled(conn):
    """config/company.yaml 里还是 TODO(plant) 时不能拿它当值填进合同。"""
    from bll.forms import _prefill_context

    order_id = _order(conn)
    ctx = _prefill_context(conn, order_id)
    for key, value in ctx.items():
        if key.startswith("company."):
            assert not str(value).startswith("TODO"), key
    spec = load_form_spec("contract", conn=conn, order_id=order_id)
    for fld in spec.all_fields():
        assert not str(fld.value).startswith("TODO"), fld.key


# ---------------------------------------------------------------- 自检

def test_missing_advised_fields_are_listed_by_name(conn):
    """**逐项列出缺哪些**，不许模糊地说「信息不全」（2026-09-08 起走「建议填」这条）。"""
    order_id = _order(conn, order_no="", project_name="")
    spec = load_form_spec("contract", conn=conn, order_id=order_id)

    missing = spec.missing_advised()
    labels = {f.label for f in missing}
    assert "项目名称" in labels
    # 订单号是程序带出来的只读格，不算「建议填」；没有就如实说（铁律 3）
    assert "订单号" not in labels and "合同编号" not in labels
    no = next(f for f in spec.all_fields() if f.key == "contract_no")
    assert no.value == "" and no.missing_reason == "这一单还没有订单号"
    # 原先确认卡上那一行「空着的：…」（activity/form_flow._confirm_form）2026-10-15 删了（界面上不留提醒）；
    # 原先这里还锁着 `FormSpec.advice_text` 那份没人上屏的措辞，2026-10-04 随函数一起删


def test_advised_fields_do_not_block_generating(conn):
    """硬约束只有产品本身的参数（2026-09-08 用户拍板）：合同项缺了照样能生成。

    产品参数的闸门在接单页「导出订单」那一层（bll/exports_order.price_status：
    没有明细、有片算不出价 → 拦），不在这张表单上。
    """
    order_id = _order(conn, order_no="", project_name="", delivery_date="")
    spec = load_form_spec("contract", conn=conn, order_id=order_id)
    assert spec.missing_advised()          # 确实缺了几项
    assert not spec.missing_required()     # 但**不拦**：拦不拦只看必填（chat_form._on_submit）


def test_complete_form_passes_check(conn):
    order_id = _order(conn)
    spec = load_form_spec("contract", conn=conn, order_id=order_id)
    for fld in spec.all_fields():
        if (fld.required or fld.advise) and not fld.value:
            fld.value = "手工补的"
    assert not spec.missing_required() and not spec.missing_advised()


# ---------------------------------------------------------------- 草稿

def test_draft_roundtrip_and_overwrite(conn):
    order_id = _order(conn)
    save_draft(conn, "contract", {"customer": "甲", "deposit": "19000"},
               order_id=order_id, title="加工承揽合同")
    values, when = load_draft(conn, "contract", order_id=order_id)
    assert values["customer"] == "甲" and values["deposit"] == "19000"
    assert when

    save_draft(conn, "contract", {"customer": "乙"}, order_id=order_id)
    values, _ = load_draft(conn, "contract", order_id=order_id)
    assert values == {"customer": "乙"}          # 覆盖，不叠加
    assert conn.execute("SELECT COUNT(*) FROM form_drafts").fetchone()[0] == 1


def test_drafts_are_per_order(conn):
    a = _order(conn, order_no="JX260814001")
    b = _order(conn, order_no="JX260814002")
    save_draft(conn, "contract", {"customer": "甲"}, order_id=a)
    save_draft(conn, "contract", {"customer": "乙"}, order_id=b)
    assert load_draft(conn, "contract", order_id=a)[0]["customer"] == "甲"
    assert load_draft(conn, "contract", order_id=b)[0]["customer"] == "乙"


def test_an_old_forms_yaml_still_shows_the_order_number(conn, monkeypatch):
    """装机那天抄出去的老 forms.yaml 写着「合同编号 / order.contract_no / text」：照样摆成只读的「订单号」、
    带出这一单的订单号（2026-10-23）。"""
    from bll import forms

    old = {"contract": {"title": "合同", "groups": [{"name": "合同双方与项目", "fields": [
        {"key": "contract_no", "label": "合同编号", "kind": "text", "advise": True,
         "source": "order.contract_no"}]}]}}
    monkeypatch.setattr(forms, "load_forms_config", lambda: old)
    spec = load_form_spec("contract", conn=conn, order_id=_order(conn))
    fld = spec.all_fields()[0]
    assert (fld.label, fld.kind, fld.value, fld.advise) == ("订单号", "readonly", "JX260814051", False)


def test_a_draft_does_not_bring_back_an_old_contract_number(conn):
    """草稿里存过的「合同编号」（老版本手敲的纸面合同号）不再载回来：那一格是程序带出来的订单号（2026-10-23）。"""
    order_id = _order(conn)
    save_draft(conn, "contract", {"customer": "甲", "contract_no": "20260814051-1"}, order_id=order_id)
    values, _ = load_draft(conn, "contract", order_id=order_id)
    assert values == {"customer": "甲"}


def test_no_draft_returns_empty(conn):
    values, when = load_draft(conn, "contract", order_id=999)
    assert values == {} and when == ""


# ---------------------------------------------------------------- docx

def test_plain_layout_says_it_is_a_fallback(tmp_path, monkeypatch):
    """没有模板时如实说这一份是按朴素排版生成的（铁律 3、6）。
    2026-10-15：后面那半句「——这一份不能直接当正式合同用」删了（界面上不留提醒）。"""
    pytest.importorskip("docx")
    from bll import exports_docx

    monkeypatch.setattr(exports_docx, "templates_dir", lambda: tmp_path / "templates")
    monkeypatch.setattr(exports_docx, "exports_dir", lambda: tmp_path / "exports")

    path, note = exports_docx.render_form_docx(
        {"customer": "山东冠鲁", "total_amount": "622384.45"},
        title="加工承揽合同", template_name="合同模板.docx",
        labels={"customer": "需方", "total_amount": "合计金额"})

    assert path.is_file()
    assert "已按朴素排版生成" in note and "不能直接当正式合同用" not in note
    assert "合同模板.docx" in note          # 告诉用户模板该放哪儿


def test_template_placeholders_are_filled(tmp_path, monkeypatch):
    """模板法：{{字段}} 被替换，缺值的占位如实报出来。"""
    pytest.importorskip("docx")
    from docx import Document

    from bll import exports_docx

    templates = tmp_path / "templates"
    templates.mkdir()
    doc = Document()
    doc.add_paragraph("需方：{{customer}}")
    doc.add_paragraph("合计：{{total_amount}} 元")
    doc.add_paragraph("经办：{{agent}}")        # 没给值
    doc.save(str(templates / "合同模板.docx"))

    monkeypatch.setattr(exports_docx, "templates_dir", lambda: templates)
    monkeypatch.setattr(exports_docx, "exports_dir", lambda: tmp_path / "exports")

    path, note = exports_docx.render_form_docx(
        {"customer": "山东冠鲁", "total_amount": "622384.45"},
        template_name="合同模板.docx")

    text = "\n".join(p.text for p in Document(str(path)).paragraphs)
    assert "山东冠鲁" in text and "622384.45" in text
    assert "{{agent}}" in text                # 缺值的原样留着，不用空串糊弄
    assert "按模板" in note and "agent" in note


def test_split_placeholder_across_runs_is_still_filled(tmp_path, monkeypatch):
    """Word 常把 {{customer}} 拆进多个 run，逐 run 替换会漏——必须整段处理。"""
    pytest.importorskip("docx")
    from docx import Document

    from bll import exports_docx

    templates = tmp_path / "templates"
    templates.mkdir()
    doc = Document()
    p = doc.add_paragraph()
    for piece in ("需方：{{cus", "tom", "er}}"):     # 模拟 Word 的拆分
        p.add_run(piece)
    doc.save(str(templates / "t.docx"))

    monkeypatch.setattr(exports_docx, "templates_dir", lambda: templates)
    monkeypatch.setattr(exports_docx, "exports_dir", lambda: tmp_path / "exports")
    path, _ = exports_docx.render_form_docx({"customer": "山东冠鲁"},
                                            template_name="t.docx")
    text = "\n".join(x.text for x in Document(str(path)).paragraphs)
    assert "山东冠鲁" in text and "{{" not in text


def test_cjk_font_sets_east_asia(tmp_path, monkeypatch):
    """中文字体必须同时设 w:eastAsia，否则 Word 里中文回落宋体。"""
    pytest.importorskip("docx")
    from docx import Document
    from docx.oxml.ns import qn

    from bll import exports_docx

    monkeypatch.setattr(exports_docx, "templates_dir", lambda: tmp_path / "templates")
    monkeypatch.setattr(exports_docx, "exports_dir", lambda: tmp_path / "exports")
    path, _ = exports_docx.render_form_docx({"customer": "山东冠鲁"})

    found = False
    for p in Document(str(path)).paragraphs:
        for run in p.runs:
            rpr = run._element.find(qn("w:rPr"))    # noqa: SLF001
            if rpr is None:
                continue
            rfonts = rpr.find(qn("w:rFonts"))
            if rfonts is not None and rfonts.get(qn("w:eastAsia")):
                found = True
    assert found, "没有一处设了 w:eastAsia，中文会回落宋体"
