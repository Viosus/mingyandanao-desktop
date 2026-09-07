"""销售侧财务只读接入（bll/erp_link/finance.py，2026-09-07）。零联网：在 SQLite 里建同名若依表当替身。

锁：
- 只读：本模块与它的 AI 工具一个写操作都没有，也不落任何镜像表；
- 按客户对齐（crm_customer_id → 客户名兜底），对不上就如实说查不到，不编数；
- 金额缺失留空**不补 0**，欠款只在两头都有数时才算；
- 合计走全量、不受明细 limit 截断（截断了还给合计＝给错数）；
- 没授权（1142）给的是「怎么授权」的人话，不是错误码；
- 看价权限门控：没权限不给财务数据。
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.erp_link import finance  # noqa: E402
from bll.store import db  # noqa: E402

#: 替身表**照 RDS 真库建**，不照 doc/jxqchrm2026.sql 转储（2026-09-07 教训：转储里
#: payment_plan 的列整张对不上、payment_plan_installment 压根不存在；替身建错等于没测）。
#: 列名与 del_flag 的有无都取自 information_schema 实测。
_CRM_DDL = (
    "CREATE TABLE tb_hrmcrm_customer(customer_id INTEGER PRIMARY KEY, customer_name TEXT,"
    " del_flag TEXT DEFAULT '0')",
    "CREATE TABLE tb_hrmcrm_contract(contract_id INTEGER PRIMARY KEY, contract_no TEXT,"
    " contract_name TEXT, customer_id INTEGER, order_id INTEGER, contract_amount REAL,"
    " sign_date TEXT, contract_start_date TEXT, contract_end_date TEXT, audit_status TEXT,"
    " del_flag TEXT DEFAULT '0')",
    "CREATE TABLE tb_hrmcrm_sales_order(order_id INTEGER PRIMARY KEY, order_no TEXT,"
    " order_title TEXT, customer_id INTEGER, sign_date TEXT, final_amount REAL,"
    " is_invoiced TEXT, audit_status TEXT, del_flag TEXT DEFAULT '0')",
    "CREATE TABLE tb_hrmcrm_payment(payment_id INTEGER PRIMARY KEY, payment_no TEXT,"
    " customer_id INTEGER, payment_type TEXT, amount REAL, pay_date TEXT, account TEXT,"
    " status TEXT, remark TEXT, del_flag TEXT DEFAULT '0')",
    "CREATE TABLE tb_hrmcrm_invoice(invoice_id INTEGER PRIMARY KEY, invoice_no TEXT,"
    " customer_id INTEGER, invoice_type TEXT, invoice_amount REAL, uninvoiced_amount REAL,"
    " contract_amount REAL, invoice_date TEXT, status TEXT, del_flag TEXT DEFAULT '0')",
    "CREATE TABLE tb_hrmcrm_payment_plan(plan_id INTEGER PRIMARY KEY, plan_name TEXT,"
    " order_id INTEGER, customer_id INTEGER, contract_no TEXT, customer_name TEXT,"
    " total_amount REAL, contract_amount REAL, received_amount REAL, unreceived_amount REAL,"
    " payment_status TEXT, del_flag TEXT DEFAULT '0')",
    # 分期记录：真名是 payment_record，且**没有 del_flag、没有 customer_id**
    "CREATE TABLE tb_hrmcrm_payment_record(installment_id INTEGER PRIMARY KEY, plan_id INTEGER,"
    " contract_no TEXT, payment_no TEXT, payment_amount REAL, payment_time TEXT,"
    " payment_method TEXT, voucher_no TEXT, received_amount REAL, actual_time TEXT, remark TEXT)",
)


@pytest.fixture
def conn():
    c = db.connect(":memory:")
    for ddl in _CRM_DDL:
        c.execute(ddl)
    c.commit()
    yield c
    c.close()


def _seed(conn):
    conn.executemany("INSERT INTO tb_hrmcrm_customer VALUES(?,?,?)",
                     [(1, "甲公司", "0"), (2, "乙公司", "0"), (3, "没钱记录的客户", "0")])
    conn.execute("INSERT INTO customers(name, aliases_json, crm_customer_id) VALUES('甲公司','[]',1)")
    conn.executemany("INSERT INTO tb_hrmcrm_contract VALUES(?,?,?,?,?,?,?,?,?,?,?)", [
        (1, "HT20260901001", "一期幕墙", 1, None, 120000.0, "2026-09-01", "", "", "已审", "0"),
        (2, "HT20260902001", "二期", 1, None, 80000.0, "2026-09-02", "", "", "已审", "0"),
        (3, "HT20260903001", "乙的单", 2, None, 50000.0, "2026-09-03", "", "", "已审", "0"),
        # 已作废的合同：不能计入合计
        (4, "HT20260904001", "作废的", 1, None, 999999.0, "2026-09-04", "", "", "", "2")])
    conn.executemany("INSERT INTO tb_hrmcrm_payment VALUES(?,?,?,?,?,?,?,?,?,?)", [
        (1, "SK001", 1, "电汇", 60000.0, "2026-09-05", "工行", "已到账", "", "0"),
        (2, "SK002", 1, "电汇", 30000.0, "2026-09-06", "工行", "已到账", "", "0"),
        (3, "SK003", 2, "电汇", 50000.0, "2026-09-06", "工行", "已到账", "", "0"),
        # 已作废的回款：真库里 10 行全是这种，算进去应收就少一大截
        (4, "SK004", 1, "电汇", 500000.0, "2026-09-07", "工行", "已作废", "", "2")])
    conn.executemany("INSERT INTO tb_hrmcrm_invoice VALUES(?,?,?,?,?,?,?,?,?,?)", [
        (1, "FP001", 1, "专票", 100000.0, 20000.0, 120000.0, "2026-09-05", "已开", "0"),
        (2, "FP002", 1, "专票", 888888.0, 0.0, 0.0, "2026-09-06", "已作废", "2")])
    conn.executemany("INSERT INTO tb_hrmcrm_payment_plan VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", [
        (1, "一期回款计划", None, 1, "HT20260901001", "甲公司", 120000.0, 120000.0,
         90000.0, 30000.0, "部分回款", "0"),
        (2, "作废计划", None, 1, "HT20260904001", "甲公司", 999999.0, 999999.0,
         0.0, 999999.0, "未回款", "2")])
    conn.executemany("INSERT INTO tb_hrmcrm_payment_record VALUES(?,?,?,?,?,?,?,?,?,?,?)", [
        (1, 1, "HT20260901001", "SK001", 60000.0, "2026-09-05", "电汇", "P001", 60000.0,
         "2026-09-05", "首期"),
        (2, 1, "HT20260901001", "SK002", 30000.0, "2026-09-06", "电汇", "P002", 30000.0,
         "2026-09-06", "二期"),
        # 挂在作废计划下的分期：跟着计划一起被排除
        (3, 2, "HT20260904001", "SKX", 999999.0, "2026-09-07", "电汇", "PX", 0.0, "", "作废的")])
    conn.commit()


# ---------------------------------------------------------------- 取数

def test_customer_finance_sums_and_details(conn):
    _seed(conn)
    data = finance.customer_finance(conn, "甲公司")
    assert data["found"] and data["crm_customer_id"] == 1
    assert data["合同总额"] == 200000.0        # 120000 + 80000，作废那张 999999 不算
    assert data["已回款"] == 90000.0           # 60000 + 30000，作废那笔 500000 不算
    assert data["已开票"] == 100000.0          # 作废的 888888 不算
    assert data["欠款"] == 110000.0            # 200000 - 90000
    assert data["回款计划未收合计"] == 30000.0  # 只算有效计划
    assert data["回款笔数"] == 2 and data["开票张数"] == 1
    assert [c["contract_no"] for c in data["合同"]] == ["HT20260902001", "HT20260901001"]
    assert [p["payment_no"] for p in data["回款"]] == ["SK002", "SK001"]
    plan = data["回款计划"][0]
    assert plan["payment_status"] == "部分回款" and plan["received_amount"] == 90000.0
    assert plan["unreceived_amount"] == 30000.0
    assert [i["payment_no"] for i in data["分期记录"]] == ["SK002", "SK001"]
    assert data["发票"][0]["uninvoiced_amount"] == 20000.0
    # 别家的钱不能混进来
    assert all(p["payment_no"] != "SK003" for p in data["回款"])


def test_voided_records_are_never_counted(conn):
    """**这条是闸门**：真库 tb_hrmcrm_payment 那 10 行全部 del_flag='2'。
    不过滤的话作废的回款会被当成已收，应收凭空少一大截——财务上给错数比不给数严重。"""
    _seed(conn)
    data = finance.customer_finance(conn, "甲公司")
    for key in ("合同总额", "已回款", "已开票", "回款计划未收合计"):
        assert data[key] < 500000, f"{key} 把作废记录算进去了：{data[key]}"
    assert all(c["contract_no"] != "HT20260904001" for c in data["合同"])
    assert all(p["payment_no"] != "SK004" for p in data["回款"])
    assert all(i["invoice_no"] != "FP002" for i in data["发票"])
    assert all(p["plan_name"] != "作废计划" for p in data["回款计划"])
    # 分期自己没有 del_flag，靠它挂着的计划过滤
    assert all(i["payment_no"] != "SKX" for i in data["分期记录"])

    overview = finance.receivables_overview(conn)
    jia = next(c for c in overview["客户"] if c["客户"] == "甲公司")
    assert jia["合同总额"] == 200000.0 and jia["已回款"] == 90000.0


def test_totals_ignore_the_detail_limit(conn):
    """合计必须走全量：明细被 limit 截断了还给合计，就是给错数。"""
    _seed(conn)
    data = finance.customer_finance(conn, "甲公司", limit=1)
    assert len(data["回款"]) == 1              # 明细截断了
    assert data["已回款"] == 90000.0           # 合计仍是两笔之和
    assert data["合同总额"] == 200000.0


def test_missing_amounts_stay_empty_never_zero(conn):
    """没有合同只有回款：合同总额是 None，欠款也是 None——不能算成「欠 -50000」。"""
    _seed(conn)
    conn.execute("DELETE FROM tb_hrmcrm_contract WHERE customer_id = 2")
    conn.commit()
    data = finance.customer_finance(conn, "乙公司")
    assert data["found"] and data["合同总额"] is None
    assert data["已回款"] == 50000.0
    assert data["欠款"] is None
    assert data["已开票"] is None


def test_unknown_customer_says_so(conn):
    _seed(conn)
    data = finance.customer_finance(conn, "查无此人")
    assert data["found"] is False and "没有「查无此人」" in data["note"]
    with pytest.raises(ValueError, match="不能为空"):
        finance.customer_finance(conn, "  ")


def test_customer_id_falls_back_to_crm_name(conn):
    """ERPF 没记 crm_customer_id 时，按客户名去 CRM 现查。"""
    _seed(conn)
    assert finance.crm_customer_id(conn, "乙公司") == 2      # ERPF 档案里没有这个客户
    assert finance.crm_customer_id(conn, "甲公司") == 1      # 记过的直接用
    assert finance.crm_customer_id(conn, "") is None


def test_receivables_overview_sorts_by_debt(conn):
    _seed(conn)
    data = finance.receivables_overview(conn)
    assert data["count"] == 2                                # 第三个客户没有任何钱记录，不占位
    assert data["客户"][0]["客户"] == "甲公司" and data["客户"][0]["欠款"] == 110000.0
    assert data["客户"][1]["客户"] == "乙公司" and data["客户"][1]["欠款"] == 0.0


# ---------------------------------------------------------------- 没授权 / 没共库

def test_missing_grant_explains_how_to_fix():
    """财务表读不了时给的是「怎么授权」，不是错误码（铁律 6）。"""
    plain = db.connect(":memory:")        # 一张若依表都没有
    plain.execute("INSERT INTO customers(name, aliases_json, crm_customer_id) VALUES('甲公司','[]',1)")
    plain.commit()
    with pytest.raises(finance.FinanceUnavailable) as e:
        finance.customer_finance(plain, "甲公司")
    assert "不存在" in str(e.value) or "授权" in str(e.value)
    with pytest.raises(finance.FinanceUnavailable):
        finance.receivables_overview(plain)
    plain.close()


def test_grant_list_matches_the_module():
    """授权脚本里的表清单要和模块真正读的那几张一致，别一边加了另一边忘了。"""
    from tools.db_migrate_to_mysql import RUOYI_FINANCE_TABLES

    assert set(RUOYI_FINANCE_TABLES) == set(finance.FINANCE_TABLES)
    assert not any(t.startswith("tb_hrmprocure") for t in RUOYI_FINANCE_TABLES), "采购侧不在本次范围"
    # 2026-09-07 实测：转储里的这张表在真库不存在，分期的真名是 payment_record
    assert "tb_hrmcrm_payment_plan_installment" not in RUOYI_FINANCE_TABLES
    assert "tb_hrmcrm_payment_record" in RUOYI_FINANCE_TABLES


def test_module_is_read_only():
    """模块里**真正的 SQL** 只能是 SELECT。用 AST 只挑出代码里的字符串常量、剔掉文档字符串，
    否则文件头那句「一个 INSERT/UPDATE 都没有」自己就会把断言绊倒。"""
    import ast

    tree = ast.parse(Path(finance.__file__).read_text(encoding="utf-8"))
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            d = ast.get_docstring(node, clean=False)
            if d:
                docs.add(d)
    checked = 0
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
            continue
        text = node.value
        if text in docs:
            continue
        up = " ".join(text.upper().split())
        if "SELECT " in up:
            checked += 1
        for word in ("INSERT ", "UPDATE ", "DELETE ", "DROP ", "CREATE ", "TRUNCATE ", "GRANT "):
            assert word not in up, f"财务模块的 SQL 里出现了写操作 {word}：{text[:60]}"
    assert checked >= 8, f"只认出 {checked} 条 SELECT，断言可能没扫到真正的 SQL"


# ---------------------------------------------------------------- AI 工具

def test_finance_tools_are_readonly_and_gated(conn, monkeypatch):
    from bll.ai import tools

    _seed(conn)
    for name in ("get_customer_finance", "get_receivables"):
        assert tools.TOOLS[name].readonly is True, name

    said = tools.TOOLS["get_customer_finance"].handler(conn, {"customer": "甲公司"})
    assert "110000" in said and "甲公司" in said
    assert "参数缺失" in tools.TOOLS["get_customer_finance"].handler(conn, {})
    said = tools.TOOLS["get_receivables"].handler(conn, {})
    assert "甲公司" in said and "乙公司" in said

    # 没看价权限时一个数字都不给
    import bll.auth.service as auth

    monkeypatch.setattr(auth, "can_see_price", lambda cfg=None: False)
    for name in ("get_customer_finance", "get_receivables"):
        said = tools.TOOLS[name].handler(conn, {"customer": "甲公司"})
        assert "没有查看价格的权限" in said and "110000" not in said


def test_finance_tools_are_exposed_to_the_model():
    from bll.ai import tools

    names = {t["function"]["name"] for t in tools.tool_schemas("normal")}
    assert {"get_customer_finance", "get_receivables"} <= names
