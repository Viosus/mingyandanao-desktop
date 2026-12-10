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


#: 这份假原文里**要有 `_ITEMS` 与合计那几个数**（2026-09-23）：落地前那道闸门
#: （`form_check`）会把模型给的每一格回原文查一遍，查不到就清空。一份「随便一段原文」
#: 配一份带真数字的模型回答，在现实里根本不会同时出现——那正是闸门要抓的编造。
#: **由 `_ITEMS` 自己生成**，免得哪天改了明细而原文没跟着改（两处各写一份的老毛病）。
def _fake_source() -> str:
    lines = ["合同号：20260818051-1",
             "需方：河北金昌达玻璃制品有限公司　　供方：锦绣前程玻璃有限责任公司",
             "订货时间：2026 年 08月 17日　　交货时间：2026 年 08月 25日",
             "提货方式：自提"]
    seen = ""
    for i, it in enumerate(_ITEMS, start=1):
        if it["product_config"] != seen:
            seen = it["product_config"]
            lines.append(f"产品名称：{seen}")
        lines.append(f"{i}  {it['height_mm']}  {it['width_mm']}  {it['qty']}  "
                     f"{it['area_m2']}  {it['unit_price']}  {it['amount']}")
    lines += ["合计：数量 7　面积 153.1068　金额 93395.15",
              "预付定金 0.00　应结算货款 93395.15",
              "加工要求：" + _REQ]
    return "\n".join(lines) + "\n"


_SOURCE = _fake_source()


def _content(text: str = _SOURCE):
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
    for want in ("requirements", "加工要求", "delivery_mode", "extras", "texts"):
        assert want in prompt, want
    assert seen.get("json_mode") is True and callable(seen.get("stream_cb"))

    assert form.data["customer"] == "河北金昌达玻璃制品有限公司"
    # 2026-10-23 只用订单号：合同号不问模型，模型交回的那一个也不用；不知道是哪一单就空着
    assert "contract_no" not in prompt and "合同号 / 单号" not in prompt
    assert form.data["contract_no"] == "" and form.values["contract_no"] == ""
    # 加工要求整段都在，不是被切掉的一行；后面跟着模块贴的那段固定话术（2026-09-18）
    assert form.values["requirements"].startswith(_REQ)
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
    # 原文里的合计那一格拿掉（逐行加出来的 93395.15 原件上要是印着，就用它，见下一条）
    form = fill_doc_form(_content(_SOURCE.replace("93395.15", "")), "contract")
    assert form.data["total_amount"] is None
    assert any("合计金额对不上" in f and "99999.99" in f for f in form.flags), form.flags


def test_a_wrong_total_from_the_model_gives_way_to_the_row_sum_printed_on_the_original(monkeypatch) -> None:
    """2026-10-16 比对组：模型抄了只算玻璃的「金额」当合计，逐行加上附加费的那个数原件上就印着（「总额」）——用它。"""
    from bll.formats.ai_form import fill_doc_form

    _stub(monkeypatch, _payload(total_amount="99999.99"))
    form = fill_doc_form(_content(), "contract")                     # 原文里印着 93395.15
    assert abs(form.data["total_amount"] - 93395.15) < 0.01
    assert not any("合计金额对不上" in f for f in form.flags), form.flags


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
    for want in ("请核对规格、尺寸、数量", "加工承揽合同",
                 "河北金昌达玻璃制品有限公司", "产品名称：19mm超白钢化",
                 "加工要求", "客户提供已切磨打孔好的原片", "合", "付款方式", "备注"):
        assert want in text, want
    assert "{{" not in text, "占位符没替干净"
    assert "20260818051-1" not in text, "纸面合同上的合同号不读（2026-10-23）"


def test_the_contract_number_box_gets_the_order_number(monkeypatch) -> None:
    """2026-10-23 只用订单号：调用方说了是给哪一单开的（`order_no`），「合同号」那一格就印那一单的订单号；
    缺漏确认窗不问它，人在窗里补的值也不并进来。"""
    from bll.exports_contract_xls import render_contract_sheet
    from bll.formats import any_export
    from bll.formats.ai_form import apply_answers, fill_doc_form

    _stub(monkeypatch, _payload())
    form = fill_doc_form(_content(), "contract", order_no="JX260818001")
    assert form.data["contract_no"] == form.values["contract_no"] == "JX260818001"
    values, data, _said = apply_answers(form.values, form.data, {"contract_no": "20260818051-1"})
    assert values["contract_no"] == data["contract_no"] == "JX260818001", "人补的不并进这一格"
    out = Path(tempfile.mkdtemp()) / "合同.xlsx"
    path, _missing, _note = render_contract_sheet(form.data, form.values, out_path=out)
    text = "\n".join(str(c.value) for row in openpyxl.load_workbook(str(path)).active.iter_rows()
                     for c in row if c.value)
    assert "合同号：JX260818001" in text
    layout = any_export.load_layout("contract")
    assert "contract_no" not in [k for k, _label, _v in any_export._plan_asks(form, layout)]  # noqa: SLF001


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
    assert "**" not in said                                 # 铁律 5：产物文案纯文字
    # 2026-10-15：结果只说一句，「这份是模型从原文读出来再套版式的，签字盖章之前逐格核对」不再接上
    assert "逐格核对" not in said and "模型" not in said and "要注意的" not in said, said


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
    # 抬头的厂名是程序按本厂资料填的，给模型看的写成「（本厂）」（2026-09-28）——
    # 不要模型抄，也用不着把本厂的收款账户发给模型
    assert "（本厂）加工承揽合同" in prompt
    assert "5380 1201" not in prompt and "313143205386" not in prompt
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
    mine = {k for k in keys if k.startswith("company_")}
    assert mine, "本厂那几格（厂名、户头…）应当是 {{company_*}} 占位格"
    # 合同号那一格程序填订单号（2026-10-23），不问模型
    for key in keys - {"pickup_ship", "pickup_self", "contract_no"} - mine:
        assert f'"{key}"' in prompt, f"模板上有 {key} 这个空，提示词里却没问"
    assert '"pickup_ship"' not in prompt and '"pickup_self"' not in prompt
    assert '"contract_no"' not in prompt and "（订单号，程序填）" in prompt
    # 本厂那几格由程序按本厂资料填，**不问模型**（2026-09-28）
    for key in mine:
        assert f'"{key}"' not in prompt, f"{key} 是本厂资料，不该问模型"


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
    # 模板只在一处找：excel_layouts 在用的那一刻现取 `bll.exports_contract.find_template`，换它就够了。
    # 2026-10-04（第五波 B6）删掉一句 `monkeypatch.setattr(excel_layouts, "find_template", …, raising=False)`
    # ——那个模块里根本没有这个名字，`raising=False` 让它静默没生效（同 test_drawings_any 那次）。
    # 下面这句盯着：哪天 excel_layouts 自己留了一份引用，换这一处就换不到它了，这里当场红。
    assert not hasattr(excel_layouts, "find_template")
    monkeypatch.setattr("bll.exports_contract.find_template", lambda _n: fake)

    seen = _stub(monkeypatch, _payload(supervisor="河北某监理"))
    form = fill_doc_form(_content(), "contract")
    assert '"supervisor"' in _prompt_of(seen), "模板上新加的空要跟着被问"
    assert form.values.get("supervisor") == "河北某监理"
    from bll.exports_contract_xls import build_values

    filled, _missing = build_values(form.data, form.values, "加工要求")
    assert filled.get("supervisor") == "河北某监理", "渲染那边也要接得住"


# ---------------------------------------------------------------- ④ 格式细节知识库
#
# 2026-09-18 用户在「规则用」里放了三份文件（原件 PDF、人工开出去的那份 xlsx、
# 机器转出来的那份 xlsx），要求「比较两个 xls 文件，总结出格式上的具体规则，
# 然后放进合同转换的功能里……给 ai 额外喂一个 prompt，里面都是关于格式的细节，
# 这样可以通过知识库维护 prompt，通过 prompt 维护功能」。
#
# 比出来的差异分两半：**写法**那一半交给规则（模型看；2026-09-30 起是 AI 规则库里的规则页，
# 随包的在 `config/prompt_knowledge_rules.md`，原先是 `prompt_doc_format.md`），
# **固定不变**那一半交给模块（固定话术、日期归一、中空缺省交期）——每份合同都一样的
# 商务话术交给模型，每次都可能被改写一遍，而这是要签字盖章的文书（铁律 1）。


def test_the_format_rules_file_reaches_the_prompt(monkeypatch) -> None:
    """「各种单据」的规则 + 这一种单据的规则接进提示词；别的单据的规则不许串进来。"""
    from bll.formats.ai_form import fill_doc_form

    seen = _stub(monkeypatch, _payload())
    fill_doc_form(_content(), "contract")
    prompt = _prompt_of(seen)
    assert "格式上的细节" in prompt
    assert "需方和项目名称是两样东西" in prompt, "「各种单据」那几条没接进来"
    assert "加工承揽合同" in prompt
    # 对账单那一节只该出现在对账单的提示词里
    assert "本次对账单玻璃款共计" not in prompt

    seen2 = _stub(monkeypatch, _payload())
    fill_doc_form(_content(), "statement_plain")
    assert "本次对账单玻璃款共计" in _prompt_of(seen2), "statement_plain 该用对账单的规则"


def test_no_rules_at_all_is_said_out_loud(monkeypatch, tmp_path) -> None:
    """一条规则都没挑到就如实说一句——静默少接一段，差在哪人是看不出来的（铁律 6）。"""
    import bll.formats.ai_form as ai_form
    from bll.knowledge import sources

    monkeypatch.setattr(sources, "load_shipped", lambda: ([], []))
    _stub(monkeypatch, _payload())
    form = ai_form.fill_doc_form(_content(), "contract")
    assert form.ok
    assert any("规则库里没有适用于" in f for f in form.flags)


def test_dates_are_rewritten_the_way_the_factory_writes_them(monkeypatch) -> None:
    """原件写「2026.09.16」，厂里三种单据上都写「2026 年 09月 16日」。

    **只改写法不改日子**：认不出来的原样留着，空的仍然空着。
    """
    from bll.formats.ai_form import _norm_date, fill_doc_form

    assert _norm_date("2026.09.16") == "2026 年 09月 16日"
    assert _norm_date("2026/9/6") == "2026 年 09月 06日"
    assert _norm_date("26年9月16日") == "2026 年 09月 16日"
    assert _norm_date("2026 年 09月 18日") == "2026 年 09月 18日"
    assert _norm_date("见附件") == "见附件"        # 认不出就别动
    assert _norm_date("") == ""

    _stub(monkeypatch, _payload(order_date="2026.09.16", delivery_date="2026.9.30"))
    form = fill_doc_form(_content(), "contract")
    assert form.values["order_date"] == "2026 年 09月 16日"
    assert form.values["delivery_date"] == "2026 年 09月 30日"


def test_the_fixed_tail_is_pasted_by_the_module_not_the_model(monkeypatch, jx_company) -> None:
    """加工要求末尾那段固定话术（2026-09-18 用户「此段为固定格式」）。

    原件写「此单价含自爆。」→ 并成「此单价含税含自爆。」；后面固定跟两句。
    话术是那家厂自己的，2026-09-28 起在本厂资料里（这里用锦绣前程那份）。
    """
    from bll.formats.ai_form import fill_doc_form

    _stub(monkeypatch, _payload(requirements="1、磨边：精磨四边；\n裸片，自提\n此单价含自爆。"))
    # 原件上真写着「此单价含自爆」（2026-10-16 起原文里没写过的「含…」不并，见 `ai_form._said_in`）
    form = fill_doc_form(_content(_SOURCE + "\n此单价含自爆。\n"), "contract")
    lines = form.values["requirements"].splitlines()
    # 价格那一句模型写在哪儿就贴在哪儿（2026-10-16）：这里模型写在最后，照旧。
    # 原件写着「钢化：打客户自带标」、模型那一份漏了：程序照原件补上（2026-12-08 规则 75 写死，`ai_form._own_mark_line`）
    assert lines == ["1、磨边：精磨四边；", "2、钢化：打客户自带标；", "裸片，自提", "此单价含税含自爆。",
                     "发货前付清余款", "如需代办运输运费另计。"]


def test_the_freight_line_goes_away_when_the_factory_ships(monkeypatch, jx_company) -> None:
    """用户原话：「如订单为代办运输则删掉这句」。"""
    from bll.formats.ai_form import fill_doc_form

    _stub(monkeypatch, _payload(delivery_mode="代办运输", requirements="1、磨边：精磨四边；"))
    # 原文得说了送货（2026-10-23 起勾的哪一边原文就得说了那一边；原先这份原文写着「提货方式：自提」也收下了代办运输）
    form = fill_doc_form(_content(_SOURCE.replace("提货方式：自提", "提货方式：代办运输")), "contract")
    text = form.values["requirements"]
    assert "如需代办运输运费另计" not in text
    assert "发货前付清余款" in text and "此单价含税。" in text


def test_the_model_copying_the_tail_does_not_print_it_twice(monkeypatch, jx_company) -> None:
    from bll.formats.ai_form import fill_doc_form

    _stub(monkeypatch, _payload(
        requirements="1、磨边：精磨四边；\n发货前付清余款\n如需代办运输运费另计。"))
    form = fill_doc_form(_content(), "contract")
    text = form.values["requirements"]
    assert text.count("发货前付清余款") == 1
    assert text.count("如需代办运输运费另计。") == 1


def test_the_tail_is_only_for_the_contract(monkeypatch) -> None:
    """对账单那一路一个字都不贴——那份固定话术说的是加工承揽合同。"""
    from bll.formats.ai_form import fill_doc_form

    _stub(monkeypatch, _payload(requirements="1、磨边：精磨四边；"))
    form = fill_doc_form(_content(), "statement")
    assert form.data["requirements"] == "1、磨边：精磨四边；"


def test_hollow_glass_with_no_delivery_date_gets_the_default_lead_time(monkeypatch, jx_company) -> None:
    """用户：「交期中空玻璃无要求默认12天」。真实那一单 09-18 订货、09-30 交货。

    补了就要说出来——单据上凭空多一个日子而没人提过，比空着糟。
    12 天是那家厂的规矩，2026-09-28 起在本厂资料里（这里用锦绣前程那份）。
    """
    from bll.formats.ai_form import fill_doc_form

    items = [dict(_ITEMS[0], product_config="15mm超白钢化+18Ar暖边(结)+15mm超白钢化")]
    _stub(monkeypatch, _payload(order_date="2026.09.18", delivery_date=None, items=items))
    form = fill_doc_form(_content(), "contract")
    assert form.values["delivery_date"] == "2026 年 09月 30日"
    assert any("12 天" in f for f in form.flags)


def test_the_lead_time_is_not_invented_for_anything_else(monkeypatch) -> None:
    """看不出是中空、或者订货日期本身就没读出来：交期照旧空着（铁律 3）。"""
    from bll.formats.ai_form import fill_doc_form

    _stub(monkeypatch, _payload(order_date="2026.09.18", delivery_date=None))  # 单片钢化
    assert fill_doc_form(_content(), "contract").values["delivery_date"] == ""

    items = [dict(_ITEMS[0], product_config="15mm超白钢化+18Ar暖边(结)+15mm超白钢化")]
    _stub(monkeypatch, _payload(order_date=None, delivery_date=None, items=items))
    assert fill_doc_form(_content(), "contract").values["delivery_date"] == ""


def test_a_factory_without_its_own_wording_gets_no_tail_and_no_lead_time(monkeypatch) -> None:
    """固定话术与中空默认交期是**那家厂自己的**（2026-09-28 用户：软件不只给一家厂用，按公司下发）：
    本厂资料没配、formats.yaml 也没写，就一句都不贴、交期不补——代码里不再有任何一家厂的话术。"""
    from bll import company
    from bll.formats.ai_form import fill_doc_form

    monkeypatch.setattr(company, "load_company_config", lambda: {"name": "某某玻璃科技有限公司"})
    items = [dict(_ITEMS[0], product_config="15mm超白钢化+18Ar暖边(结)+15mm超白钢化")]
    _stub(monkeypatch, _payload(order_date="2026.09.18", delivery_date=None, items=items,
                                requirements="1、磨边：精磨四边；"))
    form = fill_doc_form(_content(), "contract")
    # 钢化那一行是原件写着的「打客户自带标」由程序补的（2026-12-08 规则 75），不是哪家厂的话术
    assert form.values["requirements"].splitlines() == ["1、磨边：精磨四边；", "2、钢化：打客户自带标；"]
    assert form.values["delivery_date"] == ""


def test_an_installed_machines_old_formats_wording_still_counts(monkeypatch) -> None:
    """已经装好的机器上，formats.yaml 里原先写着的话术**仍然认**（本厂资料里没写的那几项才用它）；
    随程序发的那份空白本厂资料（没有厂名）不许把它盖掉——盖掉就是静默抹掉人家的话术。"""
    from bll import company
    from bll.formats import ai_form

    blank = {"name": "TODO(plant) 公司全称", "contract_wording": {"price_note": "", "tail": []}}
    monkeypatch.setattr(company, "load_company_config", lambda: dict(blank))
    real = ai_form._cfg
    monkeypatch.setattr(ai_form, "_cfg", lambda: {
        **real(), "contract_wording": {"price_note": "此单价含税", "tail": ["款到发货"]}})
    _stub(monkeypatch, _payload(requirements="1、磨边：精磨四边；"))
    form = ai_form.fill_doc_form(_content(), "contract")
    assert form.values["requirements"].splitlines() == ["1、磨边：精磨四边；", "2、钢化：打客户自带标；",
                                                        "此单价含税。", "款到发货"]

    # 真填过的本厂资料说了「不要」（tail: []）就照办，不再去翻老位置
    mine = {"name": "某某玻璃科技有限公司", "contract_wording": {"price_note": "", "tail": []}}
    monkeypatch.setattr(company, "load_company_config", lambda: dict(mine))
    form = ai_form.fill_doc_form(_content(), "contract")
    assert form.values["requirements"].splitlines() == ["1、磨边：精磨四边；", "2、钢化：打客户自带标；"]


def test_the_shipped_rules_cover_every_document_layout() -> None:
    """哪一种单据都得挑得到规则（原先是「节名改了 / 删了要当场红」）——静默少接一段是这条链上最难发现的失败。"""
    from bll.knowledge.assemble import Context, assemble
    from bll.knowledge.model import DOC_LAYOUTS, layout_set

    for key in ("contract", "order", "statement"):
        got = assemble(Context(feature="format", layout=key))
        assert any(p.layout == key for p in got.rule_pages), f"随包规则里没有「{key}」自己的规则"
        # 各种单据都管的（2026-11-05 起随包写的是「合同、订单、对账单、订货明细」，不再是 forms）
        assert any(set(DOC_LAYOUTS) <= set(layout_set(p.layout) or DOC_LAYOUTS) for p in got.rule_pages
                   if p.layout != key)


def test_one_or_two_pieces_do_not_get_a_separate_detail_sheet(monkeypatch) -> None:
    """2026-09-18 用户拍板「少于 N 行就不附」。

    一两片玻璃另起一张《订货明细》，合同正面就只剩「具体尺寸见明细」——人工开出去那份
    只有 1 行的合同，C001 的高宽是直接写在合同上的。
    表单里**明确选了**「附」的照办（接单页那条路走的就是这一支，行为逐字不变）。
    """
    from bll.exports_contract_xls import render_contract_sheet, wants_detail
    from bll.formats.ai_form import fill_doc_form

    assert wants_detail({}, rows=1) is False
    assert wants_detail({}, rows=9) is True
    assert wants_detail({"detail_sheet": "附"}, rows=1) is True     # 明确选了就照办
    assert wants_detail({}) is True                                 # 不知道行数：照旧附

    _stub(monkeypatch, _payload(items=[_ITEMS[0]]))
    form = fill_doc_form(_content(), "contract")
    out = Path(tempfile.mkdtemp()) / "合同.xlsx"
    path, _missing, _note = render_contract_sheet(form.data, form.values, out_path=out,
                                                 allow_empty=True)
    wb = openpyxl.load_workbook(str(path))
    assert len(wb.sheetnames) == 1, f"一行明细不该另起一张表：{wb.sheetnames}"
    text = "\n".join(str(c.value) for row in wb.active.iter_rows() for c in row if c.value)
    assert "具体尺寸见明细" not in text
    assert "7920" in text, "尺寸要直接写在合同上"

    _stub(monkeypatch, _payload())                                  # 3 行
    form = fill_doc_form(_content(), "contract")
    out2 = Path(tempfile.mkdtemp()) / "合同.xlsx"
    path2, _m, _n = render_contract_sheet(form.data, form.values, out_path=out2)
    assert len(openpyxl.load_workbook(str(path2)).sheetnames) == 2


def test_the_project_name_is_not_printed_twice(monkeypatch) -> None:
    """2026-09-18 真跑看到的：提示词里写着「项目名称单独填」，模型仍顺手抄进加工要求，
    而模块又会把它摆在第一行——正式合同上那一行印了两遍。

    该作数的是结构化的那一格；`project_name` 为空时原文那一行是唯一来源，一行不摘。
    """
    from bll.exports_piece_sheet import build_requirements
    from bll.formats.ai_form import fill_doc_form

    _stub(monkeypatch, _payload(project_name="青岛沐鑫家居",
                                requirements="项目名称：青岛沐鑫家居\n1、磨边：精磨四边；"))
    form = fill_doc_form(_content(), "contract")
    text, has_req = build_requirements(form.data, form.values)
    assert text.count("项目名称：") == 1, text
    assert text.splitlines()[0] == "项目名称：青岛沐鑫家居"
    assert has_req

    # 结构化那一格空着：原文那一行照旧留着，别把唯一的来源摘没了
    _stub(monkeypatch, _payload(project_name=None,
                                requirements="项目名称：青岛沐鑫家居\n1、磨边：精磨四边；"))
    form = fill_doc_form(_content(), "contract")
    text, _has = build_requirements(form.data, form.values)
    assert "项目名称：青岛沐鑫家居" in text
