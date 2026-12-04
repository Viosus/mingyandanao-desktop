"""审单详情采不到客户公司的信息：每个病因一条（2026-12-02 用户：「审单详情出现多次提及了客户公司的信息以后没有采集到的情况」）。

查下来四处，每处都会让客户那几项（客户名称、联系人电话、开票信息、送货地址）提了好几遍也没收到：
1. 解析过的合同 / 料单 / 任务单只把表体与加工要求交给模型，抬头与需方落款从来不交；
2. 一整块开票资料一百多字，片段按 80 字一刀切整条丢；
3. 本厂过滤按子串比，开户行名也在里面——客户和本厂开在同一家支行，客户的开票信息被当成本厂的丢了；
4. 值去掉空格再切词，「某某公司 张总」成了一整串，片段里两样分在两格就判成不在；
另外客户名称合同写全称、聊天写简称，原先判成有冲突，哪一种都不算收到。
"""

from __future__ import annotations

from bll.inbox import ai_read, checklist
from bll.inbox.checklist import CONFLICT, RECEIVED, Evidence, ItemSpec


def _specs():
    return [
        ItemSpec(key="customer", no=3, label="客户名称"),
        ItemSpec(key="contact_phone", no=3, label="联系人电话"),
        ItemSpec(key="invoice_info", no=44, label="客户开票信息", required=False),
        ItemSpec(key="delivery_address", no=40, label="送货地址", required=False),
    ]


INVOICE = ("单位名称：河北某某门窗工程有限公司　纳税人识别号：91130900MA0ABCDE12　"
           "地址：河北省沧州市运河区某某路 18 号　电话：0317-1234567　"
           "开户行：中国工商银行沧州青县支行　账号：0408 0123 4567 8901 234")


def test_a_long_invoice_block_is_kept_whole():
    source = "合同正文……\n" + INVOICE + "\n供方：本厂"
    assert len(ai_read._squash(INVOICE)) > ai_read._QUOTE_MAX
    kept, dropped = ai_read.gate([{"key": "invoice_info", "value": INVOICE, "quote": INVOICE}], source, _specs())
    assert [k["key"] for k in kept] == ["invoice_info"], dropped
    # 上限只为客户那几项放宽：别的文字项照旧 80 字
    long_name = "某" * 120
    kept, dropped = ai_read.gate([{"key": "customer", "value": long_name, "quote": long_name}], long_name, _specs())
    assert not kept and "太长" in dropped[0]


def test_a_customer_at_the_same_bank_as_us_is_not_taken_for_us(monkeypatch):
    from bll import company

    prof = {"name": "某某玻璃有限责任公司", "short_name": "某某玻璃", "tax_id": "91130922000000000X",
            "address": "青县", "phone": "0317-7654321", "bank_name": "中国工商银行沧州青县支行",
            "bank_account": "0408 9999 8888 7777 666"}
    monkeypatch.setattr(company, "profile", lambda *a, **k: prof)
    monkeypatch.setattr(company, "value_of", lambda key, p=None: (p or prof).get(key, ""))
    own = ai_read.own_values()
    bare = [ai_read._bare(v) for v in own]
    assert ai_read._bare(prof["bank_name"]) not in bare            # 开户行名不认（同一家支行的客户多的是）
    assert ai_read._bare(prof["address"]) not in bare              # 短地址（一个县名）不认
    assert ai_read._bare(prof["bank_account"]) in bare             # 账号照认
    source = "需方开票资料：\n" + INVOICE
    kept, dropped = ai_read.gate([{"key": "invoice_info", "value": INVOICE, "quote": INVOICE}], source, _specs(),
                                 own=own)
    assert [k["key"] for k in kept] == ["invoice_info"], dropped
    # 本厂自己的账号照旧拦下
    ours = "开户行：中国工商银行沧州青县支行　账号：0408 9999 8888 7777 666"
    kept, dropped = ai_read.gate([{"key": "invoice_info", "value": ours, "quote": ours}], ours, _specs(), own=own)
    assert not kept and "本厂自己" in dropped[0]


def test_a_compound_value_is_found_in_a_labelled_quote():
    assert ai_read._value_in_quote("某某公司 张总", "单位：某某公司　联系人：张总")
    assert ai_read._value_in_quote("张总 13800000000", "联系人：张总，电话：13800000000")
    assert ai_read._value_in_quote("开户行中国某某银行", "开户行：中国某某银行")
    assert not ai_read._value_in_quote("青岛某某建材有限公司", "需方：")
    kept, dropped = ai_read.gate([{"key": "contact_phone", "value": "某某公司 张总 13800000000",
                                   "quote": "单位：某某公司 联系人：张总 电话：13800000000"}],
                                 "需方 单位：某某公司 联系人：张总 电话：13800000000", _specs())
    assert kept, dropped


def test_the_header_and_footer_of_a_parsed_file_are_handed_to_the_model(monkeypatch):
    from bll.formats import content
    from bll.store import blobs

    text = "\n".join([
        "加工承揽合同",
        "需方：河北某某门窗工程有限公司",
        "联系人：张总　电话：13800000000",
        "编号 | 宽 | 高 | 数量",
        "C1 | 1200 | 2400 | 3",
        "C2 | 900 | 1800 | 2",
        "C3 1500×2100 2片",
        "需方开票资料：" + INVOICE,
        "供方：本厂",
    ])
    monkeypatch.setattr(blobs, "materialize", lambda conn, row: ("x.pdf", ""))
    monkeypatch.setattr(content, "read_content", lambda path, **k: type("C", (), {"text": text})())
    got = ai_read._head_and_tail(None, {"id": 7})
    assert "需方：河北某某门窗工程有限公司" in got
    assert "联系人：张总　电话：13800000000" in got
    assert "开户行：中国工商银行沧州青县支行" in got
    assert "1200" not in got and "1500×2100" not in got            # 逐片明细那几行不交
    # 取不回原件只是少一段，不抛
    monkeypatch.setattr(blobs, "materialize", lambda conn, row: ("", "取不回来"))
    assert ai_read._head_and_tail(None, {"id": 7}) == ""


def test_piece_rows_are_told_apart_from_header_lines():
    assert ai_read._piece_row("C1\t1200\t2400\t3")
    assert ai_read._piece_row("C3 1500×2100 2片")
    assert not ai_read._piece_row("账号 0408 0123 4567")
    assert not ai_read._piece_row("电话：0317-1234567")


def test_old_reads_of_parsed_files_and_dropped_customer_items_are_read_again():
    # 拿 12 那一版之前的老记录比；带一条客户名称（2026-12-03 起一条客户那几项都没有的老记录另有一条原因要再读）
    base = {"ok": True, "rev": ai_read._REV_CUSTOMER - 1,  # noqa: SLF001
            "items": [{"key": "customer", "value": "某某公司", "quote": "需方：某某公司"}]}
    assert ai_read.stale(base, {"id": 1, "src_path": "a.xls"}, {}, parsed=True) == ai_read.STALE_REV
    dropped = {**base, "dropped": ["客户开票信息「…」：给的原文片段太长（超过 80 字）"]}
    assert ai_read.stale(dropped, {"id": 1, "src_path": "a.png"}, {}) == ai_read.STALE_REV
    clean = {**base}
    assert ai_read.stale(clean, {"id": 1, "src_path": "a.png"}, {}) == ""
    assert ai_read.stale({"ok": True, "rev": ai_read.READER_REV}, {"id": 1}, {}, parsed=True) == ""


def test_a_short_name_and_the_full_name_are_the_same_customer():
    spec = ItemSpec(key="customer", no=3, label="客户名称")
    evs = [Evidence(key="customer", value="山东冠鲁建设集团有限公司", source="合同"),
           Evidence(key="customer", value="冠鲁建设", source="聊天记录")]
    got = checklist._resolve_one(spec, evs, {}, {}, {})
    assert got.status == RECEIVED
    assert got.value == "山东冠鲁建设集团有限公司"                # 摆全称
    # 两家不同的照旧是冲突
    evs = [Evidence(key="customer", value="山东冠鲁建设集团有限公司", source="合同"),
           Evidence(key="customer", value="甘肃金昌达玻璃有限公司", source="聊天记录")]
    assert checklist._resolve_one(spec, evs, {}, {}, {}).status == CONFLICT
    # 别的文字项不按「同一家」比
    other = ItemSpec(key="project_name", no=3, label="项目名称")
    evs = [Evidence(key="project_name", value="冠鲁建设一期", source="合同"),
           Evidence(key="project_name", value="山东冠鲁建设二期", source="聊天记录")]
    assert checklist._resolve_one(other, evs, {}, {}, {}).status == CONFLICT
