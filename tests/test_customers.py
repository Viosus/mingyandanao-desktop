"""客户资料（2026-09-05 用户第 4 条「录入客户信息」）。

锁：
- ERP 客户资料表按表头认、按编号 / 名称幂等 upsert；已有档案里人改过的值不覆盖；
- 编辑字段有名册与形态校验，不猜值；
- 合同表单的甲方信息从客户资料带；
- AI 只能录 / 改、不能删；
- importer 自动认出客户资料表并走客户导入，不当料单解析。
"""

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.sources import customers_xlsx  # noqa: E402
from bll.store import customers, db  # noqa: E402

HEADERS = ["状态", "客户编号", "客户名称", "客户简称", "英文名称", "主账户", "币种", "客户分类", "客户等级",
           "客户类型", "客户来源", "主营产品", "销售区域", "物流区域", "国家", "省", "市", "地区", "地址",
           "详细地址", "联系人", "联系电话", "手机", "电子邮箱", "网站", "邮政编码", "税号", "开户行",
           "银行账号", "销售员", "跟单员", "允许开票", "备注"]


def _row(no, name, **kw):
    base = {h: None for h in HEADERS}
    base.update({"状态": "已复核", "客户编号": no, "客户名称": name, "客户简称": kw.pop("简称", name),
                 "客户分类": "幕墙公司", "省": "山东省", "市": "烟台市", "联系人": "赵", "联系电话": "1",
                 "手机": "13011251534", "税号": "91370104MAC3HJKW5N", "开户行": "潍坊农商银行",
                 "银行账号": "2390030334205000024051", "销售员": "苏晓"})
    base.update(kw)
    return [base[h] for h in HEADERS]


def _workbook(path: Path, rows):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "客户清单"
    ws.append(["客户资料"])
    ws.append(["共 N 条记录"])
    ws.append([])
    ws.append(HEADERS)
    for r in rows:
        ws.append(r)
    wb.save(str(path))
    return path


# ---------------------------------------------------------------- 导入 ERP 客户资料表

def test_import_workbook_upserts_and_keeps_local_edits(tmp_path):
    conn = db.connect(":memory:")
    conn.execute("INSERT INTO customers(name, short_name, note, phone, aliases_json)"
                 " VALUES('北京马利君', '', '老客户', '010-88888888', '[]')")
    conn.commit()
    path = _workbook(tmp_path / "客户资料.xlsx", [
        _row("01862", "山东依旺建筑工程有限公司", 简称="依旺"),
        _row("01861", "北京马利君", 联系电话="13900000000", 备注="ERP 里的备注"),
        _row("", "", 联系人="没名字的行"),
    ])
    assert customers_xlsx.sniff_customer_workbook(path)
    result = customers_xlsx.import_customer_workbook(conn, path)
    assert result["total"] == 2 and result["created"] == 1 and result["linked"] == 1
    assert "1 行没有客户名称已跳过" in result["message"]
    rows = {r["name"]: dict(r) for r in conn.execute("SELECT * FROM customers")}
    new = rows["山东依旺建筑工程有限公司"]
    assert new["customer_no"] == "01862" and new["short_name"] == "依旺" and new["aliases_json"] == '["依旺"]'
    assert new["category"] == "幕墙公司" and new["mobile"] == "13011251534" and new["phone"] == ""  # 「1」是占位
    assert new["bank"] == "潍坊农商银行" and new["source"] == "lkd_xlsx"
    assert json.loads(new["profile_json"])["客户名称"] == "山东依旺建筑工程有限公司"
    old = rows["北京马利君"]
    assert old["customer_no"] == "01861" and old["note"] == "老客户"       # 人改过的不覆盖
    assert old["phone"] == "010-88888888" and old["mobile"] == "13011251534"  # 空的才补

    again = customers_xlsx.import_customer_workbook(conn, path)
    assert again["created"] == 0 and again["linked"] == 0
    assert conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 2
    conn.close()


def test_reimport_keeps_the_two_way_sync_bookkeeping(tmp_path):
    """再导一次 ERP 客户资料表只换 ERP 那一份，客户双端同步记的来历照留（2026-10-03 复核：原先整份替换，
    人在同步清单上去掉勾的几家下一次又勾上推到了手机端、人认过「不是同一家」的又来问）。"""
    import json

    conn = db.connect(":memory:")
    path = _workbook(tmp_path / "客户资料.xlsx", [_row("01862", "山东依旺建筑工程有限公司")])
    customers_xlsx.import_customer_workbook(conn, path)
    sync_keys = {"brain_id": 7, "brain_not_same": [3], "brain_push_skip": True,
                 "sync_base": {"tax_no": "X"}, "sync_origin": "none"}
    row = dict(conn.execute("SELECT * FROM customers").fetchone())
    prof = json.loads(row["profile_json"])
    prof.update(sync_keys)
    conn.execute("UPDATE customers SET profile_json = ? WHERE id = ?",
                 (json.dumps(prof, ensure_ascii=False), row["id"]))
    conn.commit()
    customers_xlsx.import_customer_workbook(conn, path)
    after = json.loads(conn.execute("SELECT profile_json FROM customers").fetchone()[0])
    assert {k: after.get(k) for k in sync_keys} == sync_keys
    assert after["客户名称"] == "山东依旺建筑工程有限公司"            # ERP 那一份照样换成新导的
    conn.close()


def test_workbook_without_headers_is_rejected(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    wb.active.append(["编号", "名称"])
    p = tmp_path / "别的表.xlsx"
    wb.save(str(p))
    assert not customers_xlsx.sniff_customer_workbook(p)
    conn = db.connect(":memory:")
    with pytest.raises(ValueError, match="客户编号"):
        customers_xlsx.import_customer_workbook(conn, p)
    conn.close()


def test_importer_routes_customer_workbook(tmp_path, monkeypatch):
    # 数据盘根不用在这里换：conftest 每条用例都把 `bll.config._data_root` 指到一个空目录。
    # 2026-10-04（第五波 B6）删掉一句换 `load_app_config` 返回 {"data_root": …} 的——data_root 从 W20 起
    # 只经 `bll.config._data_root` 出，那一句什么都没换到。
    from bll.sources import importer

    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    conn = db.connect(":memory:")
    path = _workbook(tmp_path / "Copy of 客户资料.xlsx", [_row("01860", "苏州梦之缘玻璃装饰工程有限公司")])
    res = importer.import_file(conn, path, parse=True)
    assert res.ok and res.parsed and res.doc_kind == "customer_list"
    assert "新建档 1 个" in res.message
    assert conn.execute("SELECT COUNT(*) FROM customers WHERE customer_no='01860'").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM material_lists").fetchone()[0] == 0
    assert conn.execute("SELECT doc_kind FROM files").fetchone()[0] == "customer_list"
    conn.close()


# ---------------------------------------------------------------- 录入 / 修改

def test_update_and_create_validate_shape_not_value():
    conn = db.connect(":memory:")
    cid, said = customers.create_customer(conn, "甲公司", {"contact": "张三", "mobile": "13800000000"})
    assert "已新建客户" in said
    assert "已经有档案" in customers.create_customer(conn, "甲公司")[1]
    assert "只能是数字" in customers.update_customer(conn, cid, {"phone": "电话一三八"})
    assert "格式不对" in customers.update_customer(conn, cid, {"email": "没有at"})
    assert "不是可以改的" in customers.update_customer(conn, cid, {"crm_customer_id": "9"})
    said = customers.update_customer(conn, cid, {"address": "河北省廊坊市", "bank": "工行", "note": ""})
    assert "已更新客户「甲公司」" in said and "地址" in said
    row = customers.get_customer(conn, "甲公司")
    assert row["address"] == "河北省廊坊市" and row["mobile"] == "13800000000" and row["updated_at"]
    assert customers.get_customer(conn, "不存在") is None
    assert "没有 id" in customers.update_customer(conn, 999, {"note": "x"})
    assert "没有要改" in customers.update_customer(conn, cid, {})
    lines = customers.profile_lines(row)
    assert lines[0] == "客户名称：甲公司" and any(l == "地址：河北省廊坊市" for l in lines)
    assert any(l.endswith("未提供") for l in lines)
    conn.close()


def test_get_customer_accepts_alias():
    from bll.sources.store import upsert_customer

    conn = db.connect(":memory:")
    upsert_customer(conn, "山东冠鲁玻璃", aliases=["冠鲁玻璃"])
    assert customers.get_customer(conn, "冠鲁玻璃")["name"] == "山东冠鲁玻璃"
    assert customers.list_customers(conn, "冠鲁")[0]["name"] == "山东冠鲁玻璃"
    conn.close()


def test_profile_reaches_contract_form():
    from bll.forms import load_form_spec

    conn = db.connect(":memory:")
    customers.create_customer(conn, "甲公司", {"contact": "王总", "mobile": "13800000000",
                                             "address": "河北省廊坊市", "bank": "工行", "bank_account": "6222"})
    oid = conn.execute("INSERT INTO orders(order_no, customer, project_name) VALUES('JX260901001','甲公司','一期')").lastrowid
    conn.execute("INSERT INTO contracts(order_id, requirements_text) VALUES(?, '精磨四边')", (oid,))
    conn.commit()
    spec = load_form_spec("contract", conn=conn, order_id=oid)
    by_key = {f.key: f for f in spec.all_fields()}
    assert by_key["customer_rep"].value == "王总" and by_key["customer_rep"].prefilled
    assert by_key["customer_tel"].value == "13800000000"
    assert by_key["customer_address"].value == "河北省廊坊市" and by_key["customer_bank_account"].value == "6222"
    assert by_key["requirements"].value == "精磨四边"
    assert by_key["delivery_mode"].kind == "choice" and "乙方送货" in by_key["delivery_mode"].options
    assert by_key["packaging"].options and not by_key["packaging"].required

    oid2 = conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260901002','乙公司')").lastrowid
    conn.commit()
    spec2 = load_form_spec("contract", conn=conn, order_id=oid2)
    rep = next(f for f in spec2.all_fields() if f.key == "customer_rep")
    assert rep.value == "" and "客户资料" in rep.missing_reason
    conn.close()


# ---------------------------------------------------------------- AI 工具

def test_ai_customer_tools_store_and_never_delete():
    from bll.ai import tools

    conn = db.connect(":memory:")
    assert tools.TOOLS["update_customer_info"].readonly is False
    assert tools.TOOLS["get_customer_info"].readonly is True
    assert tools.TOOLS["order_export_readiness"].readonly is True
    said = tools.TOOLS["update_customer_info"].handler(conn, {"customer": "甲公司", "fields": {"contact": "张三"}})
    assert "已新建客户" in said
    said = tools.TOOLS["update_customer_info"].handler(conn, {"customer": "甲公司", "fields": {"phone": "汉字"}})
    assert "只能是数字" in said
    assert "参数缺失" in tools.TOOLS["update_customer_info"].handler(conn, {"customer": "甲公司"})
    said = tools.TOOLS["get_customer_info"].handler(conn, {"customer": "甲公司"})
    assert "联系人：张三" in said
    assert "没有叫" in tools.TOOLS["get_customer_info"].handler(conn, {"customer": "丙"})
    assert conn.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 1

    oid = conn.execute("INSERT INTO orders(order_no, customer) VALUES('JX260901001','甲公司')").lastrowid
    conn.commit()
    said = tools.TOOLS["order_export_readiness"].handler(conn, {"order_no": "JX260901001"})
    assert "还没有料单明细" in said and "客户资料缺" in said and "open_form" in said
    assert "没有找到订单号" in tools.TOOLS["order_export_readiness"].handler(conn, {"order_no": "zz"})
    conn.close()
