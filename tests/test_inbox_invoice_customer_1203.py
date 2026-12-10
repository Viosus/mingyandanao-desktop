"""审单读不出客户的开票信息、认出客户之后不接客户资料、不把订单归到客户名下（2026-12-03 用户三条）。

用户原话：「1. 经常性读不出公司的账户信息。2. 读出来客户以后并没有和客户管理功能做关联，理论上地址、银行账号这些应该都能
对应上才对。……4. 没有测试过有没有自动把订单归档到客户名下。」

真模型（沙箱、测试那把 key）读比对组两张开票资料截图：一张模型一项都不交、另一张片段只抄一行被闸门丢——改成由程序照标签认
（`bll/inbox/invoice.py`）。下面的号码、公司名都是编的。
"""

from __future__ import annotations

import json

from bll.inbox import ai_read, checklist, customer_link, evidence, invoice, service
from bll.inbox.checklist import CONFIRMED, CONFLICT, INFERRED, RECEIVED, Evidence, ItemSpec
from tests.inbox_builders import add_order, new_db

CARD = """河北某某玻璃有限公司
行号 10200 0000 123
税号 9113 0900 MA0A BCDE 1X
单位地址 河北省沧州市运河区某某工业园区
某某路7号
开户银行 中国工商银行沧州市某某支行
银行账户 0408 0123 4567 8901 234"""

WRAPPED = """14:59 97
某某（北京）建筑工程有限
公司
税号 9111 0112 MA02 ABCD 4J
单位地址 北京市通州区经济技术开发区南区
某某三街1号-A370
开户银行 中国工商银行股份有限公司北京某
某支行
银行账户 0200 1111 2222 3333 201
开票时出示
复制发票抬头"""

OWN = ["锦绣前程玻璃有限责任公司", "锦绣前程", "13456789012345678", "91130922MA0AAAAAA1"]

TWO_COLUMNS = """需方：山东某某建设有限公司    供方：锦绣前程玻璃有限责任公司
地址：济南市历下区某某路1号    地址：沧州市青县开发区
开户行：中国建设银行济南分行   开户行：中国农业银行青县支行
账号：37001234567890123   账号：13456789012345678
税号：91370100MA3C123456   税号：91130922MA0AAAAAA1"""


def _specs():
    return [ItemSpec(key="customer", no=3, label="客户名称"),
            ItemSpec(key="contact_phone", no=3, label="联系人电话"),
            ItemSpec(key="invoice_info", no=44, label="客户开票信息", required=False)]


# ---------------------------------------------------------------- 程序认开票资料

def test_a_billing_card_without_any_buyer_label_is_read_by_program():
    found = invoice.find(CARD, own=OWN)
    assert found is not None
    assert found.fields == {"name": "河北某某玻璃有限公司", "tax_no": "91130900MA0ABCDE1X",
                            "address": "河北省沧州市运河区某某工业园区某某路7号",
                            "bank": "中国工商银行沧州市某某支行", "bank_account": "0408012345678901234"}
    assert found.name_quote == "河北某某玻璃有限公司"
    assert ai_read._squash(found.quote) in ai_read._squash(CARD)            # noqa: SLF001 - 片段是原文那几行


def test_wrapped_name_and_bank_join_and_full_width_brackets_stay():
    found = invoice.find(WRAPPED, own=OWN)
    assert found.fields["name"] == "某某（北京）建筑工程有限公司"            # 折成两行的接上、全角括号照原文
    assert found.fields["bank"] == "中国工商银行股份有限公司北京某某支行"
    assert found.fields["address"].endswith("某某三街1号-A370")
    assert found.fields["bank_account"] == "0200111122223333201"          # 「开票时出示」不接进账号
    assert ai_read._squash(found.name_quote) in ai_read._squash(WRAPPED)    # noqa: SLF001


def test_our_own_column_is_dropped_and_the_buyer_column_kept():
    found = invoice.find(TWO_COLUMNS, own=OWN)
    assert found.fields["name"] == "山东某某建设有限公司"
    assert found.fields["tax_no"] == "91370100MA3C123456"
    assert found.fields["bank"] == "中国建设银行济南分行"
    assert found.fields["bank_account"] == "37001234567890123"
    assert found.name_quote == "山东某某建设有限公司"                        # 不把供方那一半带进片段


def test_only_our_own_block_or_two_unknown_companies_give_nothing():
    ours = "供方：锦绣前程玻璃有限责任公司\n开户行：中国农业银行青县支行\n账号：13456789012345678"
    assert invoice.find(ours, own=OWN) is None
    two = ("单位名称：甲某某有限公司\n税号：91110000MA0000001A\n"
           "\n\n\n\n\n单位名称：乙某某有限公司\n税号：91110000MA0000002B")
    assert invoice.find(two, own=OWN) is None                               # 两家分不清：不猜


def test_one_line_block_and_labels_in_the_value_parse_back():
    one = ("单位名称：河北某某门窗工程有限公司　纳税人识别号：91130900MA0ABCDE12　地址：河北省沧州市运河区某某路 18 号　"
           "电话：0317-1234567　开户行：中国工商银行沧州青县支行　账号：0408 0123 4567 8901 234")
    got = invoice.parse(one)
    assert got["tax_no"] == "91130900MA0ABCDE12" and got["phone"] == "0317-1234567"
    assert got["bank_account"] == "0408012345678901234" and got["name"] == "河北某某门窗工程有限公司"
    assert invoice.same(one, invoice.compose(got)) is True
    assert invoice.same(one, "税号 91130900MA0ABCDE99") is False
    assert invoice.same("某某公司", "开户行 中国银行某某支行") is None


# ---------------------------------------------------------------- 读文件那一步

def test_program_invoice_supersedes_the_models_short_quote_and_adds_the_customer():
    specs = _specs()
    model_items = [{"key": "invoice_info", "value": "税号 9111 0112 MA02 ABCD 4J 开户银行 …",
                    "quote": "税号 9111 0112 MA02 ABCD 4J"}]
    kept, dropped = ai_read.gate(model_items, WRAPPED, specs, own=OWN)
    # 模型在值里写了片段以外的东西：照片段原文重拼（不再整条丢）
    assert [k["value"] for k in kept] == ["税号 91110112MA02ABCD4J"], dropped
    ai_read.program_invoice(WRAPPED, specs, OWN, kept)
    assert [k["key"] for k in kept] == ["invoice_info", "customer"]         # 模型那一条同一家，顶掉
    assert kept[0]["program"] and "账号 0200111122223333201" in kept[0]["value"]
    assert kept[1]["value"] == "某某（北京）建筑工程有限公司"


def test_program_invoice_keeps_the_models_customer_and_skips_when_the_item_is_stopped():
    kept = [{"key": "customer", "value": "别的写法", "quote": "x"}]
    ai_read.program_invoice(CARD, _specs(), OWN, kept)
    assert [k["key"] for k in kept] == ["customer", "invoice_info"]
    kept = []
    ai_read.program_invoice(CARD, [s for s in _specs() if s.key != "invoice_info"], OWN, kept)
    assert kept == []


def test_quotes_across_table_cells_are_found_for_customer_items_only():
    src = "| 开户行 | 中国银行某某支行 |\n| 账号 | 1234 5678 9012 3456 |"
    items = [{"key": "invoice_info", "value": "开户行 中国银行某某支行 账号 1234 5678 9012 3456",
              "quote": "开户行 中国银行某某支行 账号 1234 5678 9012 3456"}]
    kept, dropped = ai_read.gate(items, src, _specs(), own=OWN)
    assert len(kept) == 1, dropped


def test_records_without_any_customer_item_are_read_again_once():
    old = {"ok": True, "rev": ai_read._REV_INVOICE - 1, "items": []}                    # noqa: SLF001
    assert ai_read.stale(old, {"id": 1, "src_path": "a.png"}, {}) == ai_read.STALE_REV
    has = {**old, "items": [{"key": "invoice_info", "value": "税号 1", "quote": "税号 1"}]}
    assert ai_read.stale(has, {"id": 1, "src_path": "a.png"}, {}) == ""
    drawing = {**old, "origin": ai_read.ORIGIN_DRAWING}
    assert ai_read.stale(drawing, {"id": 1, "src_path": "a.dwg"}, {}) == ""
    assert ai_read.stale({**old, "rev": ai_read.READER_REV}, {"id": 1, "src_path": "a.png"}, {}) == ""


# ---------------------------------------------------------------- 比冲突

def test_invoice_from_the_document_and_from_the_archive_are_not_a_conflict():
    spec = ItemSpec(key="invoice_info", no=44, label="客户开票信息", required=False)
    doc = "单位名称：河北某某玻璃有限公司 纳税人识别号：91130900MA0ABCDE1X 账号：0408 0123 4567 8901 234"
    arc = invoice.compose({"name": "河北某某玻璃有限公司", "tax_no": "91130900MA0ABCDE1X", "bank": "中国工商银行某某支行"})
    got = checklist._resolve_one(spec, [Evidence("invoice_info", doc, source="《开票资料》"),     # noqa: SLF001
                                        Evidence("invoice_info", arc, source="客户资料")], {}, {}, {})
    assert got.status == RECEIVED
    other = invoice.compose({"tax_no": "91130900MA0ABCDE99"})
    got = checklist._resolve_one(spec, [Evidence("invoice_info", doc, source="《开票资料》"),     # noqa: SLF001
                                        Evidence("invoice_info", other, source="客户资料")], {}, {}, {})
    assert got.status == CONFLICT                                          # 税号不一样才是真冲突


# ---------------------------------------------------------------- 接客户资料、归到客户名下

def _db_with_archive(tmp_path, *, order_customer=""):
    conn = new_db(tmp_path)
    conn.execute("INSERT INTO customers(name, short_name, aliases_json, tax_no, bank, bank_account, address, phone)"
                 " VALUES(?,?,?,?,?,?,?,?)",
                 ("河北某某玻璃有限公司", "某某玻璃", json.dumps(["某某"], ensure_ascii=False),
                  "91130900MA0ABCDE1X", "中国工商银行沧州市某某支行", "", "", ""))
    conn.commit()
    oid = add_order(conn, customer=order_customer)
    return conn, oid


def _evaluate(conn, oid, model_evidence):
    return service.evaluate(conn, oid, model_evidence=model_evidence, plant={})


def test_an_order_without_a_customer_brings_the_archive_of_the_name_read_from_the_files(tmp_path):
    conn, oid = _db_with_archive(tmp_path)
    res = _evaluate(conn, oid, [Evidence("customer", "河北某某玻璃有限公司", source="《下单资料》")])
    inv = next(r for r in res.items if r.spec.key == "invoice_info")
    assert "91130900MA0ABCDE1X" in inv.value and any(e.source == evidence.CUSTOMER_SOURCE for e in inv.evidences)
    assert res.canonical_customer.get("河北某某玻璃有限公司") == "河北某某玻璃有限公司"


def test_sync_files_the_order_under_the_customer_and_fills_blank_archive_cells(tmp_path):
    conn, oid = _db_with_archive(tmp_path)
    doc = ("单位名称：河北某某玻璃有限公司 税号：91130900MA0ABCDE1X 开户行：中国银行某某支行 "
           "账号：0408 0123 4567 8901 234 地址：河北省沧州市某某路7号")
    res = _evaluate(conn, oid, [Evidence("customer", "河北某某玻璃有限公司", source="《下单资料》"),
                                Evidence("invoice_info", doc, source="《下单资料》"),
                                Evidence("contact_phone", "王总 13800000000", source="《下单资料》")])
    said = customer_link.sync(conn, res)
    row = conn.execute("SELECT customer FROM orders WHERE id = ?", (oid,)).fetchone()
    assert row["customer"] == "河北某某玻璃有限公司"                          # 归到客户名下
    cu = dict(conn.execute("SELECT * FROM customers WHERE name = '河北某某玻璃有限公司'").fetchone())
    assert cu["bank_account"] == "0408012345678901234" and cu["address"] == "河北省沧州市某某路7号"
    assert cu["bank"] == "中国工商银行沧州市某某支行"                        # 人写过的那一格不动
    assert cu["contact"] == "王总" and cu["mobile"] == "13800000000"
    assert "归到客户「河北某某玻璃有限公司」名下" in said and "补上了" in said
    actions = {r["action"] for r in conn.execute("SELECT action FROM change_log")}
    assert {"update_order_field", "customer_fill"} <= actions
    # 再交一次结论：什么都不再写
    assert customer_link.sync(conn, _evaluate(conn, oid, [Evidence("customer", "河北某某玻璃有限公司",
                                                                    source="《下单资料》")])) == ""


def test_a_typed_order_customer_is_never_overwritten(tmp_path):
    conn, oid = _db_with_archive(tmp_path, order_customer="某某")
    res = _evaluate(conn, oid, [Evidence("customer", "河北某某玻璃有限公司", source="《下单资料》")])
    customer_link.sync(conn, res)
    assert conn.execute("SELECT customer FROM orders WHERE id = ?", (oid,)).fetchone()["customer"] == "某某"


def test_screenshot_values_fill_nothing_until_a_person_confirms(tmp_path):
    conn, oid = _db_with_archive(tmp_path)
    doc = "单位名称：河北某某玻璃有限公司 税号：91130900MA0ABCDE1X 账号：0408 0123 4567 8901 234"
    res = _evaluate(conn, oid, [Evidence("customer", "河北某某玻璃有限公司", source="《截图》", kind=INFERRED),
                                Evidence("invoice_info", doc, source="《截图》", kind=INFERRED)])
    assert customer_link.sync(conn, res) == ""                             # 截图抄来的没确认：一个字不写
    assert conn.execute("SELECT customer FROM orders WHERE id = ?", (oid,)).fetchone()["customer"] == ""
    # 人点了「确认」：客户名就算定了（原先确认过的也认不出，`writings` 只看人填的与已收到的证据）
    item = next(r for r in res.items if r.spec.key == "customer")
    assert customer_link.writings(checklist.ItemResult(item.spec, CONFIRMED, item.value, item.evidences, "", ())) \
        == ["河北某某玻璃有限公司"]


def test_another_companys_billing_block_does_not_fill_this_archive(tmp_path):
    conn, oid = _db_with_archive(tmp_path)
    doc = "单位名称：完全不相干建材有限公司 税号：91110000MA0000009Z 账号：6222 0000 1111 2222"
    res = _evaluate(conn, oid, [Evidence("customer", "河北某某玻璃有限公司", source="《下单资料》"),
                                Evidence("invoice_info", doc, source="《别的资料》")])
    assert customer_link.archive_fields(res, "河北某某玻璃有限公司", own=OWN) == {}
