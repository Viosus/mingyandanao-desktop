"""AI 收件箱端到端（零模型那一遍）：临时 SQLite 库里建一单，看结论（2026-09-28）。

全部落在 `tmp_path` 的库里，绝不碰真数据盘。
"""

from __future__ import annotations

from bll.inbox import answers, service
from bll.inbox.checklist import CONFLICT, INFERRED, MANUAL, MISSING, NOT_NEEDED, PARTIAL, RECEIVED
from tests.inbox_builders import (add_contract, add_file, add_material, add_order, add_task_sheet, item,
                                  new_db)

_REQ = "1、精磨四边\n2、钢化打3C标+代码\n3、铁架裸片运至工地\n4、充氩气"


def _guanlu(tmp_path, requirements=_REQ):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    cf = add_file(conn, oid, "冠鲁合同.xls", doc_kind="contract")
    mf = add_file(conn, oid, "冠鲁料单.xls", doc_kind="material_list")
    add_contract(conn, oid, cf, requirements=requirements)
    add_material(conn, oid, mf, [("6超白钢+12A+6超白钢", 1200, 2400), ("6超白钢+12A+6超白钢", 1000, None),
                                 ("8超白+1.52PVB+8超白钢", 900, 1800)])
    return conn, oid


def test_contract_and_material_list_fill_most_items(tmp_path):
    conn, oid = _guanlu(tmp_path)
    res = service.evaluate(conn, oid)
    assert item(res, "edge").status == RECEIVED and item(res, "edge").value == "精磨四边"
    assert item(res, "mark").value == "打CCC+代码"
    assert item(res, "packaging").value == "铁架裸片"
    assert item(res, "transport").value == "我司送货（附位置）"
    assert item(res, "process").status == RECEIVED
    assert "中空（2 行）" in item(res, "process").value and "夹层（1 行）" in item(res, "process").value
    # 夹层那一行「8超白+1.52PVB+8超白钢」第一片没写钢不钢：别的组写了全钢盖不住它
    temper = item(res, "temper")
    assert temper.status == PARTIAL and "有几片没写钢不钢" in temper.note
    assert temper.value == "全钢（3 行）"
    # 下单日期：订单行上那个只当兜底（新建时缺省是当天），合同上写的订货时间说了算，不冲突、只写一次
    assert item(res, "order_date").status == RECEIVED and item(res, "order_date").value == "2026.8.14"
    # 客户名一边包含另一边：不冲突，只留全称
    assert item(res, "customer").value == "山东冠鲁玻璃有限公司"


def test_partial_and_conflict_are_reported(tmp_path):
    conn, oid = _guanlu(tmp_path)
    res = service.evaluate(conn, oid)
    sizes = item(res, "sizes")
    assert sizes.status == PARTIAL and "1 行没写宽高" in sizes.note
    film = item(res, "film_type")
    assert film.status == PARTIAL and "国产还是进口没写" in film.note
    gas = item(res, "gas")
    assert gas.status == CONFLICT
    assert any(e.kind == INFERRED and "R 代表充氩气" in e.rule for e in gas.evidences)
    # 尺寸是「重要」的（2026-10-14 缺省）：1 行没写宽高 = 没收齐、算缺，状态片标红
    assert "sizes" in {r.spec.key for r in res.items if r.counts_as_missing and r.spec.important}
    assert res.chip() == (f"缺 {res.tally.missing} 项", service.LEVEL_IMPORTANT)


def test_followup_text_lists_missing_and_conflicts(tmp_path):
    conn, oid = _guanlu(tmp_path)
    text = service.evaluate(conn, oid).followup_text()
    assert text.startswith("JX260814051 · 冠鲁（A地块）：还缺下面这几项")
    assert "交货日期" in text and "尺寸（1 行没写宽高）" in text
    assert "业务员姓名" not in text                          # 2026-10-21 起可不填：不追
    assert "充气：" in text and "充氩气" in text
    assert "未提供" not in text


def test_delivery_address_asked_only_when_we_deliver(tmp_path):
    from bll.inbox.checklist import PENDING

    conn, oid = _guanlu(tmp_path)
    # 「运至工地」只是提到了：运输是可推断，送货地址等人确认运输之后才问（别先把它算成缺）
    first = service.evaluate(conn, oid)
    assert item(first, "transport").status == INFERRED
    assert item(first, "delivery_address").status == PENDING
    answers.confirm(conn, oid, "transport", item(first, "transport").value, actor="t@pc")
    assert item(service.evaluate(conn, oid), "delivery_address").status == MISSING
    conn2, oid2 = _guanlu(tmp_path / "b", requirements="客户自提")
    assert item(service.evaluate(conn2, oid2), "delivery_address").status == NOT_NEEDED


def test_free_text_does_not_misread_contract_numbers_or_glass_sizes(tmp_path):
    """没前缀的全文里不跑膜系号 / 标位尺寸：JX 号不许被认成膜系号、玻璃尺寸不许被认成标位。"""
    req = "合同号JX260814051，尺寸 1200*2400 见料单，打CCC"
    conn, oid = _guanlu(tmp_path, requirements=req)
    res = service.evaluate(conn, oid)
    assert not any(e.aspect == "series" for e in item(res, "coating").evidences)
    assert not item(res, "mark_position").evidences
    # 带前缀的条目照认
    conn2, oid2 = _guanlu(tmp_path / "b", requirements="膜系：SEB12 室外看第二面\n钢化：打CCC 标位 100*50")
    res2 = service.evaluate(conn2, oid2)
    assert any(e.value == "SEB12" for e in item(res2, "coating").evidences)
    assert any(e.aspect == "size" for e in item(res2, "mark_position").evidences)


def test_task_sheet_and_customer_profile(tmp_path):
    conn, oid = _guanlu(tmp_path)
    add_task_sheet(conn, oid, salesman="王五", packaging="防雨膜，标准木箱")
    conn.execute("INSERT INTO customers(name, phone, contact, address) VALUES(?,?,?,?)",
                 ("山东冠鲁玻璃", "0531-1234567", "赵六", "济南市某路 1 号"))
    conn.commit()
    res = service.evaluate(conn, oid)
    assert item(res, "salesman").value == "王五"
    assert item(res, "packaging").status == CONFLICT          # 合同写铁架裸片、任务单写防雨膜+木箱
    phone = item(res, "contact_phone")
    assert phone.status == INFERRED and "0531-1234567" in phone.value
    assert "未必是这一单的" in phone.evidences[0].rule


def test_task_sheet_evidence_is_named_by_order_number(tmp_path):
    """2026-10-23 用户「合同号和任务单号都弃用，只用订单号」：生产任务单当出处时写「生产任务单 <订单号>（第 N 页）」，
    任务单号本身（带分单序）不再当号上屏；认不出订单号的只写「生产任务单」。"""
    from bll.inbox import evidence

    conn, oid = _guanlu(tmp_path)
    tid = add_task_sheet(conn, oid, salesman="王五", task_no="JX260814051.2")
    conn.execute("UPDATE task_sheets SET page_no = 7 WHERE id = ?", (tid,))
    conn.commit()
    sal = item(service.evaluate(conn, oid), "salesman")
    assert [e.source for e in sal.evidences] == ["生产任务单 JX260814051（第 7 页） · 业务员"]
    assert evidence.sheet_source({"task_no": "T-1", "page_no": None}) == "生产任务单"
    assert evidence.sheet_source({"task_no": "jx260814051.1", "page_no": 3}) == "生产任务单 JX260814051（第 3 页）"


def test_manual_answer_round_trip_and_changelog(tmp_path):
    conn, oid = _guanlu(tmp_path)
    answers.fill(conn, oid, "salesman", "张三", label="业务员姓名", actor="tester@pc")
    got = item(service.evaluate(conn, oid), "salesman")
    assert got.status == MANUAL and got.value == "张三"
    row = conn.execute("SELECT action, field, new_value, note FROM change_log ORDER BY id DESC").fetchone()
    assert (row["action"], row["field"], row["new_value"], row["note"]) == ("inbox_answer", "业务员姓名", "张三", "人工填写")
    answers.clear(conn, oid, "salesman", label="业务员姓名", actor="tester@pc")
    assert item(service.evaluate(conn, oid), "salesman").status == MISSING


def test_writing_one_answer_keeps_the_others(tmp_path):
    """整行覆盖的草稿表：改一格要先读再合，别把别人刚存的那一格冲掉。"""
    from bll.forms import load_draft, save_draft

    conn, oid = _guanlu(tmp_path)
    answers.fill(conn, oid, "salesman", "张三", actor="a@pc")
    values, _ = load_draft(conn, answers.FORM_KEY, order_id=oid)
    values["rebate"] = {"mode": "fill", "value": "否", "by": "b@pc", "at": "x"}       # 另一台机器刚存的
    save_draft(conn, answers.FORM_KEY, values, order_id=oid)
    answers.fill(conn, oid, "edge", "粗磨四边", actor="a@pc")
    got = answers.load(conn, oid)
    assert set(got) == {"salesman", "rebate", "edge"}


def test_drawings_count_toward_drawing_items_only_as_inferred(tmp_path):
    from bll.inbox.checklist import PENDING

    conn, oid = _guanlu(tmp_path, requirements="异形，见图纸")
    add_file(conn, oid, "异形大样.dwg", doc_kind="drawing", kind="dwg")
    res = service.evaluate(conn, oid)
    assert item(res, "shape").value == "是（附图纸）" and item(res, "shape").status == INFERRED
    assert item(res, "shape_drawing").status == PENDING          # 「异形」还没确认
    answers.confirm(conn, oid, "shape", item(res, "shape").value, actor="t@pc")
    drawing = item(service.evaluate(conn, oid), "shape_drawing")
    assert drawing.status == INFERRED and "异形大样.dwg" in drawing.value


def test_order_without_anything_says_so_plainly(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn, order_no="", customer="", project="")
    res = service.evaluate(conn, oid)
    assert item(res, "customer").status == MISSING
    assert item(res, "process").status == MISSING
    # 文件夹里一份文件都没有：卡片写「未上传文件」，不数缺几项（2026-10-05 用户拍板）；页签那句照样给出数
    assert res.files == [] and res.tally.missing > 0
    assert res.chip() == ("未上传文件", service.LEVEL_MISSING)
    assert res.summary().startswith("文件夹里还没有文件、收到 ")
    assert service.evaluate(conn, 99999) is None


def test_files_present_still_count_missing_items(tmp_path):
    """放了文件、还缺东西的照旧写「缺 N 项」——「未上传文件」只给空文件夹，别把有文件的也说成没上传。"""
    conn, oid = _guanlu(tmp_path)
    res = service.evaluate(conn, oid)
    assert res.files and res.tally.missing
    assert res.chip()[0] == f"缺 {res.tally.missing} 项"
    assert not res.summary().startswith("文件夹里还没有文件")


# ---------------------------------------------------------------- 真文件演练照出来的（2026-09-28，合成复现）

def test_a_mere_mention_is_inferred_not_received(tmp_path):
    """金昌达那份真合同：「客户提供已切磨打孔好的原片」——打孔是客户那边做完的，关键词命中不等于回答。"""
    conn, oid = _guanlu(tmp_path, requirements="客户提供已切磨打孔好的原片和胶片；破损自负\n铁架裸片运至工地")
    res = service.evaluate(conn, oid)
    cnc = item(res, "cnc")
    assert cnc.status == INFERRED and "打孔" in cnc.evidences[0].rule
    assert item(res, "transport").status == INFERRED           # 「运至」只是提到了


def test_origin_written_apart_from_the_film_kind(tmp_path):
    """「国产1.52SGP」：国产与 SGP 中间夹着厚度；配置里只写了 SGP 的那一半不与它冲突。"""
    conn = new_db(tmp_path)
    oid = add_order(conn)
    cf = add_file(conn, oid, "合同.pdf", doc_kind="contract", kind="pdf")
    add_contract(conn, oid, cf, requirements="夹层：使用客户提供胶片国产1.52SGP；")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("12钢+1.52SGP+12钢", 1000, 2000)])
    film = item(service.evaluate(conn, oid), "film_type")
    assert film.status == RECEIVED and film.value == "国产SGP"
    conn2 = new_db(tmp_path / "b")
    oid2 = add_order(conn2)
    cf2 = add_file(conn2, oid2, "合同.pdf", doc_kind="contract", kind="pdf")
    add_contract(conn2, oid2, cf2, requirements="胶片国产1.52SGP")
    mf2 = add_file(conn2, oid2, "料单.xls", doc_kind="material_list")
    add_material(conn2, oid2, mf2, [("12钢+1.52PVB+12钢", 1000, 2000)])
    assert item(service.evaluate(conn2, oid2), "film_type").status == CONFLICT      # PVB 对 SGP 才是冲突


def test_repeated_layers_and_surface_are_written_readably(tmp_path):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
    add_contract(conn, oid, cf, requirements="膜系：室外看第二面")
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    add_material(conn, oid, mf, [("6双银Low-E钢+18Ar+6钢+18Ar+6钢", 1000, 2000)])
    res = service.evaluate(conn, oid)
    assert item(res, "spacer").value == "18Ar×2（1 行）"
    assert any(e.value == "第二面" for e in item(res, "coating").evidences)


def test_two_sources_of_product_detail_are_not_a_conflict(tmp_path):
    conn, oid = _guanlu(tmp_path)
    conn.execute("UPDATE contracts SET price_rows_json = ?", ('[{"a": 1}, {"a": 2}]',))
    conn.commit()
    got = item(service.evaluate(conn, oid), "product_detail")
    assert got.status == RECEIVED and "合同价表 2 档" in got.value and "料单 3 行" in got.value
