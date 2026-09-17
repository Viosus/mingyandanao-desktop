"""让 qwen 填表单、再套厂里真模板出单据（2026-09-16 用户三条）。

用户原话：
  「转化出的 excel 的合同格式完全不对，导出这一步的填表你必须让 ai 来，模块理解不了内容。」
  「现在对于转 excel 的定义可能有歧义，我不仅仅需要数字内容，更需要加工要求等文字信息，
    这些 qwen3.8 的网页版也没有给我提取，想办法让它提取所有有用的信息。」
  「pdf 没法提取文字，我怀疑图片也不能。」

查实：选了「加工承揽合同」版式，落文件走的是通用两页工作簿——**从来没打开过合同模板**，
抬头、合同号、提货方式、加工要求、合计、条款、落款全都没有；更糟的是选版式**比不选还差**
（钉死的 7 列里放不下玻璃配置，「产品名称：」分组行被整段丢掉）。
根因是给模型的结构是一张平表 `{headers, rows}`，装不下段落型与一格一值的信息。

这份用例锁三件事：
① `ai_form.fill_doc_form` 出的是**表单**（字段 + 明细 + 加工要求 + 附加计费），不是一张平表；
② 合计**不采信模型**：拿明细自己加一遍，对不上两个都不写并说清差多少（铁律 2/3）；
③ 渲染那一半**不碰数据库**，出来的是真模板（合并区、打印设置、条款、落款都在），
   与接单页「导出合同」走同一份渲染代码。
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

openpyxl = pytest.importorskip("openpyxl")

_ITEMS = [
    {"product_config": "19mm超白钢化", "glass_no": "", "height_mm": "7920", "width_mm": "2415",
     "qty": "1", "area_m2": "19.1268", "unit_price": "610.00", "amount": "11667.35"},
    {"product_config": "19mm超白钢化", "glass_no": "", "height_mm": "7920", "width_mm": "3063",
     "qty": "5", "area_m2": "121.2948", "unit_price": "610.00", "amount": "73989.83"},
    {"product_config": "10mm超白钢化", "glass_no": "", "height_mm": "1320", "width_mm": "9610",
     "qty": "1", "area_m2": "12.6852", "unit_price": "610.00", "amount": "7737.97"},
]
_REQ = "客户提供已切磨打孔好的原片和胶片；破损自负\n钢化：打客户自带标；\n成品质量符合国标。"


def _payload(**over) -> str:
    import json

    obj = {
        "customer": "河北金昌达玻璃制品有限公司", "supplier": "锦绣前程玻璃有限责任公司",
        "contract_no": "20260818051-1", "project_name": None,
        "order_date": "2026 年 08月 17日", "delivery_date": "2026 年 08月 25日",
        "delivery_mode": "自提", "requirements": _REQ,
        "customer_address": None, "customer_rep": None, "customer_tel": None,
        "customer_bank": None, "customer_bank_account": None, "customer_tax_no": None,
        "items": _ITEMS, "extras": [],
        "total_qty": "7", "total_area": "153.1068", "total_amount": "93395.15",
        "deposit": "0.00", "balance": "93395.15",
        "texts": [{"title": "备注", "body": "1.本合同…"}],
        "note": "加工承揽合同",
    }
    obj.update(over)
    return json.dumps(obj, ensure_ascii=False)


def _stub(monkeypatch, payload: str) -> dict:
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult

    seen: dict = {}

    def fake_chat(messages, **kw):
        seen["messages"] = messages
        seen.update(kw)
        cb = kw.get("stream_cb")
        if cb is not None:
            cb(payload)
        return ChatResult(content=payload, finish_reason="stop")

    monkeypatch.setattr(client, "chat", fake_chat)
    return seen


def _content(text: str = "随便一段原文"):
    from bll.formats.content import Content

    return Content(path="x.pdf", kind="pdf_text", fmt="pdf_text", text=text, ok=True,
                   note="文字版 PDF，共 1 页")


# ---------------------------------------------------------------- ① 填的是表单

def test_the_model_is_asked_for_a_form_not_a_flat_table(monkeypatch) -> None:
    from bll.formats.ai_form import fill_doc_form

    seen = _stub(monkeypatch, _payload())
    form = fill_doc_form(_content(), "contract")
    assert form.ok
    prompt = seen["messages"][0]["content"]
    # 一张平表装不下这些，所以提示词里必须**点名要**它们
    for want in ("requirements", "加工要求", "delivery_mode", "contract_no", "extras", "texts"):
        assert want in prompt, want
    assert seen.get("json_mode") is True and callable(seen.get("stream_cb"))

    assert form.data["customer"] == "河北金昌达玻璃制品有限公司"
    assert form.data["contract_no"] == "20260818051-1"
    assert form.values["requirements"] == _REQ          # 加工要求整段，不是被切掉的一行
    assert len(form.data["items"]) == 3
    # 每一行都带配置：合同上「产品名称：」那一行靠它分组，丢了就整段没了
    assert all(it["product_config"] for it in form.data["items"])
    assert form.values["delivery_mode"] == "甲方自提"


def test_nulls_stay_empty_and_are_not_invented(monkeypatch) -> None:
    from bll.formats.ai_form import fill_doc_form

    _stub(monkeypatch, _payload())
    form = fill_doc_form(_content(), "contract")
    for key in ("customer_address", "customer_rep", "customer_bank"):
        assert form.values[key] == "", key               # 原文没有就留空（铁律 3）
    assert form.data["project_name"] == ""


# ---------------------------------------------------------------- ② 合计不采信模型

def test_totals_are_recomputed_not_trusted(monkeypatch) -> None:
    from bll.formats.ai_form import fill_doc_form

    _stub(monkeypatch, _payload())
    form = fill_doc_form(_content(), "contract")
    assert form.data["total_qty"] == 7
    assert abs(form.data["total_amount"] - 93395.15) < 0.01


def test_totals_that_disagree_are_left_blank_with_a_reason(monkeypatch) -> None:
    """模型说的合计与逐行加出来的对不上：**两个都不往合同上写**，并说清差在哪。

    别替人选一个——金额上给错数比不给数严重得多（CLAUDE.md 财务口径）。
    """
    from bll.formats.ai_form import fill_doc_form

    _stub(monkeypatch, _payload(total_amount="99999.99"))
    form = fill_doc_form(_content(), "contract")
    assert form.data["total_amount"] is None
    assert any("合计金额对不上" in f and "99999.99" in f for f in form.flags), form.flags


def test_missing_deposit_or_balance_drops_both(monkeypatch) -> None:
    """定金没读出来，余款也不许单独印——缺一个就对不了账。

    2026-09-16 对抗式复核之后措辞变了：余款不再原样采信模型，一律 `合计 − 定金` 自己算，
    所以「只读出来一个」的两半不再对称（定金缺 = 两个都空；余款缺 = 自己算得出来）。
    """
    from bll.formats.ai_form import fill_doc_form

    _stub(monkeypatch, _payload(deposit=None))
    form = fill_doc_form(_content(), "contract")
    assert form.data["deposit"] is None and form.data["balance"] is None
    assert any("没读出预付定金" in f for f in form.flags), form.flags


def test_balance_is_recomputed_from_the_total(monkeypatch) -> None:
    """模型把并排写的那两个钱读串时，单据上写的是算出来的那个，并如实说一句（铁律 2）。"""
    from bll.formats.ai_form import fill_doc_form

    _stub(monkeypatch, _payload(deposit="19000", balance="99999.99"))
    form = fill_doc_form(_content(), "contract")
    total = form.data["total_amount"]
    assert total is not None
    assert form.data["balance"] == pytest.approx(round(total - 19000, 2))
    assert any("应结算货款对不上" in f for f in form.flags), form.flags


def test_unknown_delivery_mode_is_not_guessed(monkeypatch) -> None:
    """2026-09-08 那条：合同上印错运输责任比空着严重得多。认不得就两个框都空着。"""
    from bll.formats.ai_form import fill_doc_form

    _stub(monkeypatch, _payload(delivery_mode="随便什么词"))
    form = fill_doc_form(_content(), "contract")
    assert "delivery_mode" not in form.values
    assert any("提货方式认不出来" in f for f in form.flags), form.flags


# ---------------------------------------------------------------- ③ 出的是真模板

def test_rendering_needs_no_database_and_looks_like_a_contract(monkeypatch) -> None:
    from bll.exports_contract_xls import render_contract_sheet
    from bll.formats.ai_form import fill_doc_form

    _stub(monkeypatch, _payload())
    form = fill_doc_form(_content(), "contract")
    out = Path(tempfile.mkdtemp()) / "合同.xlsx"
    path, missing, note = render_contract_sheet(form.data, form.values, out_path=out)
    assert Path(path).is_file()

    wb = openpyxl.load_workbook(str(path))
    ws = wb.active
    assert len(ws.merged_cells.ranges) >= 20, "真模板是一路合并下来的，光秃秃的表没有合并区"
    assert ws.page_setup.orientation == "landscape"
    assert ws.page_setup.fitToWidth == 1 and ws.page_setup.fitToHeight == 1
    text = "\n".join(str(c.value) for row in ws.iter_rows() for c in row if c.value)
    for want in ("请核对规格、尺寸、数量", "加工承揽合同", "20260818051-1",
                 "河北金昌达玻璃制品有限公司", "产品名称：19mm超白钢化",
                 "加工要求", "客户提供已切磨打孔好的原片", "合", "付款方式", "备注"):
        assert want in text, want
    assert "{{" not in text, "占位符没替干净"


def test_the_layout_path_goes_through_the_real_template(monkeypatch, tmp_path) -> None:
    """接线：选了合同版式，any_export 必须走真模板那条，不再出通用两页工作簿。"""
    import bll.exports as ex
    from bll.formats.any_export import export_doc_with_layout

    (tmp_path / "exports").mkdir()
    monkeypatch.setattr(ex, "export_root", lambda: tmp_path / "exports")
    _stub(monkeypatch, _payload())
    src = tmp_path / "合同.txt"
    src.write_text("随便一段原文", encoding="utf-8")
    path, said = export_doc_with_layout(src, layout_key="contract")
    assert path and Path(path).suffix == ".xlsx"
    wb = openpyxl.load_workbook(path)
    assert "加工承揽合同" in wb.sheetnames
    assert "逐格核对" in said and "**" not in said          # 铁律 5：产物文案纯文字


# ------------------------------------------ ④ 把空白原版本身喂给模型（2026-09-17 用户）

def _prompt_of(seen: dict) -> str:
    content = seen["messages"][0]["content"]
    return content if isinstance(content, str) else "".join(
        p.get("text", "") for p in content if isinstance(p, dict))


def test_the_blank_form_itself_goes_into_the_prompt(monkeypatch) -> None:
    """用户原话：「没有把 samples 里的合同.xls 喂给 ai，让它用提取到的信息去填这个模板。」

    在此之前问的是一份**写死在代码里**的字段清单——模板长什么样、上面有几个空、
    每个空的标签写的是什么，模型从头到尾没见过。现在把空白原版的版面摆进提示词，
    空格写成「＿＿」。
    """
    from bll.formats.ai_form import fill_doc_form

    seen = _stub(monkeypatch, _payload())
    fill_doc_form(_content(), "contract")
    prompt = _prompt_of(seen)
    assert "空白原版长这样" in prompt
    assert "锦绣前程玻璃有限责任公司加工承揽合同" in prompt      # 抬头
    assert "需方：＿＿" in prompt                              # 空格标成了「＿＿」
    assert "备注：1.本合同所述部分商品" in prompt               # 表上印好的条款也看得见


def test_every_blank_in_the_template_is_asked_for(monkeypatch) -> None:
    """模板里有几个 `{{占位符}}` 就问几个。**打勾那两个不问**——提货方式由模块按词定，
    认不出两个框都空着（2026-09-08：正式合同上印错运输责任比空着严重得多）。"""
    import re

    from bll.exports_contract import find_template
    from bll.formats.ai_form import fill_doc_form

    seen = _stub(monkeypatch, _payload())
    fill_doc_form(_content(), "contract")
    prompt = _prompt_of(seen)
    path = find_template("加工承揽合同.xlsx")
    assert path is not None
    wb = openpyxl.load_workbook(str(path))
    keys = set()
    for row in wb.active.iter_rows():
        for cell in row:
            keys.update(re.findall(r"\{\{([a-zA-Z0-9_]+)\}\}", str(cell.value or "")))
    assert keys, "模板里应该有占位符"
    for key in keys - {"pickup_ship", "pickup_self"}:
        assert f'"{key}"' in prompt, f"模板上有 {key} 这个空，提示词里却没问"
    assert '"pickup_ship"' not in prompt and '"pickup_self"' not in prompt


def test_order_blanks_reach_the_sheet(monkeypatch, tmp_path) -> None:
    """订单模板上的「业务经理」「制单人」两个空，写死那份清单里根本没有，
    于是出来的单子那两格恒空。现在由模板说了算，它们一路填到纸面上。"""
    from bll.exports_order_xls import render_order_sheet
    from bll.formats.ai_form import fill_doc_form

    seen = _stub(monkeypatch, _payload(salesman="李四", preparer="王五"))
    form = fill_doc_form(_content(), "order")
    assert '"salesman"' in _prompt_of(seen) and '"preparer"' in _prompt_of(seen)
    assert form.values.get("salesman") == "李四"
    assert form.values.get("preparer") == "王五"
    out, _missing, _note = render_order_sheet(form.data, form.values,
                                              out_path=tmp_path / "订单.xlsx")
    said = "\n".join(str(c.value) for row in openpyxl.load_workbook(out).active.iter_rows()
                     for c in row if c.value)
    assert "业务经理：李四" in said and "制单人：王五" in said


def test_a_new_blank_needs_no_code_change(monkeypatch, tmp_path) -> None:
    """模板加一格就该能用——**写死一份 key 表的代价是「模板加一格 = 那一格从此静默空着」**，
    而没有人会发现。这条用一份临时模板证明整条链是模板说了算。"""
    import shutil

    from bll.exports_contract import find_template
    from bll.formats import excel_layouts
    from bll.formats.ai_form import fill_doc_form

    src = find_template("加工承揽合同.xlsx")
    assert src is not None
    fake = tmp_path / "加工承揽合同.xlsx"
    shutil.copyfile(src, fake)
    wb = openpyxl.load_workbook(str(fake))
    wb.active["A30"] = "监理单位：{{supervisor}}"      # 表尾之外的空行，避开合并区
    wb.save(str(fake))
    monkeypatch.setattr(excel_layouts, "find_template", lambda _n: fake, raising=False)
    monkeypatch.setattr("bll.exports_contract.find_template", lambda _n: fake)

    seen = _stub(monkeypatch, _payload(supervisor="河北某监理"))
    form = fill_doc_form(_content(), "contract")
    assert '"supervisor"' in _prompt_of(seen), "模板上新加的空要跟着被问"
    assert form.values.get("supervisor") == "河北某监理"
    from bll.exports_contract_xls import build_values

    filled, _missing = build_values(form.data, form.values, "加工要求")
    assert filled.get("supervisor") == "河北某监理", "渲染那边也要接得住"
