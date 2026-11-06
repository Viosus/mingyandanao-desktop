"""「导出订单」= 客户大合同版式的 Word（bll/exports_contract.py，2026-09-05 用户第 3 条）。

锁：
- 模板 = 原版合同只换空白为占位符：条款文字一字不动，19 个占位符全在；
- 填值落在合同原位；缺值换成空白且进缺项列表，不留 {{}}、不编；
- 产品表按配置汇总，超过 7 行复制表行；合计与大写只在全部有价时写；
- 交货方式二选一，另一条从合同里删；没选就两条都留并提示；
- 下单信息（合同上没有的项）选填：答了才附「下单信息表」页；
- 看价权限门控；生成后登记为交付物。
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll import exports, exports_contract  # noqa: E402
from bll.store import db, order_ops  # noqa: E402

docx = pytest.importorskip("docx")

TEMPLATE = ROOT / "templates" / "工程玻璃定作加工合同.docx"
ORIGINAL = ROOT / "docs" / "大合同模版.docx"


def _seed(conn, n_lines=2):
    conn.execute("INSERT INTO task_sheets(task_no, customer) VALUES('JX260811001.1','甲公司')")
    oid, _ = order_ops.create_order(conn, customer="甲公司", project_name="一期幕墙",
                                    order_date="2026-09-05", delivery_date="2026-09-30",
                                    order_no="JX260811001")
    fid = conn.execute("INSERT INTO files(sha256, src_path) VALUES('x','a.xls')").lastrowid
    ml = conn.execute("INSERT INTO material_lists(order_id, file_id, has_price) VALUES(?,?,1)",
                      (oid, fid)).lastrowid
    for i in range(n_lines):
        config = "6+12A+6中空钢化" if i % 2 == 0 else "12mm白玻钢化"
        conn.execute(
            "INSERT INTO material_lines(material_list_id, seq, glass_no, product_config, width_mm,"
            " height_mm, qty, total_area_m2, unit_price, amount, remark) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (ml, i + 1, f"G{i + 1}", config, 800 + i * 100, 1500, 2, 2.4 + i * 0.3, 150.0 if i % 2 == 0 else 100.0,
             round((2.4 + i * 0.3) * (150.0 if i % 2 == 0 else 100.0), 2), "异形" if i == 1 else ""))
    conn.execute("INSERT INTO contracts(order_id, requirements_text) VALUES(?, '精磨四边')", (oid,))
    conn.commit()
    return oid


def _text(path: Path) -> str:
    d = docx.Document(str(path))
    parts = [p.text for p in d.paragraphs]
    for t in d.tables:
        for row in t.rows:
            for c in row.cells:
                parts.append(c.text)
    return "\n".join(parts)


@pytest.fixture
def out_dir(monkeypatch, tmp_path, jx_company):
    """出文书的用例照锦绣前程的单据写：本厂资料用那一份（2026-09-28 起乙方那几格按公司下发）。"""
    monkeypatch.setattr(exports, "export_root", lambda: tmp_path / "exports")
    return tmp_path / "exports"


# ---------------------------------------------------------------- 模板

def test_template_keeps_every_clause_and_holds_all_placeholders(jx_company):
    """条款一字不动——**乙方那几格用锦绣前程那份资料填回去之后**与原版逐段相同
    （2026-09-28 起厂名、地址、开户银行、账号在模板里是 `{{company_*}}`，按公司下发）。"""
    from bll import company

    assert TEMPLATE.is_file(), "templates/工程玻璃定作加工合同.docx 要进 git（tools/make_contract_template.py 生成）"
    text = _text(TEMPLATE)
    for key in ("contract_no", "customer", "project_name", "delivery_address", "delivery_date",
                "deposit_days", "deposit_wan", "payment_terms", "order_signer", "acceptor",
                "customer_rep", "customer_address", "customer_bank", "customer_bank_account",
                "customer_tel", "company_phone", "sign_yy", "sign_month", "sign_day",
                "company_name", "company_address", "company_word_bank_name", "company_word_bank_account"):
        assert "{{" + key + "}}" in text, key
    for word in ("锦绣", "沧州", "青县", "100640161460"):
        assert word not in text, f"模板随安装包发给每一家，不该带着「{word}」"
    text = company.fill_text(text, prof=jx_company)
    if ORIGINAL.is_file():
        original = _text(ORIGINAL)
        # 条款一字不动：原版里每个非空白、不含画线空白的段落都还在
        for line in original.splitlines():
            line = line.strip()
            if len(line) > 12 and " " not in line and "  " not in line:
                assert line in text, line[:40]


def test_cn_upper():
    assert exports_contract.cn_upper(0) == "零元整"
    assert exports_contract.cn_upper(1234.5) == "壹仟贰佰叁拾肆元伍角整"
    assert exports_contract.cn_upper(100001.05) == "壹拾万零壹元零伍分"
    assert exports_contract.cn_upper(622384.45) == "陆拾贰万贰仟叁佰捌拾肆元肆角伍分"
    assert exports_contract.cn_upper(10000) == "壹万元整"
    assert exports_contract.cn_upper(None) == "" and exports_contract.cn_upper("x") == ""


def test_group_items_merges_same_config_and_price():
    items = [
        {"product_config": "A", "unit_price": 100, "area_m2": 1.0, "amount": 100, "qty": 1, "width_mm": 800, "height_mm": 1500, "remark": ""},
        {"product_config": "A", "unit_price": 100, "area_m2": 2.0, "amount": 200, "qty": 2, "width_mm": 900, "height_mm": 1500, "remark": "异形"},
        {"product_config": "A", "unit_price": None, "area_m2": 1.0, "amount": None, "qty": 1, "width_mm": 800, "height_mm": 1500, "remark": ""},
    ]
    rows = exports_contract.group_items(items)
    assert len(rows) == 2
    assert rows[0] == {"config": "A", "size": "800~900×1500", "area": "3", "unit_price": "100",
                       "amount": "300", "remark": "共 3 片；异形"}
    assert rows[1]["unit_price"] == "" and rows[1]["amount"] == "" and rows[1]["area"] == "1"


# ---------------------------------------------------------------- 渲染

def test_render_fills_contract_in_place(out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn)
    values = {"customer": "甲公司", "project_name": "一期幕墙", "contract_no": "JX260811001",
              "sign_date": "2026-09-05", "delivery_mode": "乙方送货", "delivery_address": "北京市朝阳区工地",
              "delivery_date": "2026-09-30", "deposit_days": "3", "deposit_wan": "19000",
              "payment_terms": "签订后付 30% 定金", "order_signer": "张三", "acceptor": "李四",
              "customer_rep": "王总", "customer_address": "河北省廊坊市", "customer_bank": "工商银行",
              "customer_bank_account": "6222000000", "customer_tel": "13800000000",
              "edge": "精磨", "temper": "全钢", "packaging": "标准木箱", "requirements": "精磨四边"}
    path, missing, note = exports_contract.render_contract_docx(conn, oid, values)
    from bll import clock
  # 缺省产物名：日期 + 客户 + 项目 + 单据（2026-11-05 规则「输出文件命名规则」写进程序）
    assert path.is_file() and path.parent == out_dir
    assert path.name == clock.today_str().replace("-", "") + "甲公司一期幕墙合同.docx"
    assert missing == [], missing
    text = _text(path)
    assert "{{" not in text
    assert "2026年09月05日" in text.replace(" ", "")
    assert "合同编号：JX260811001" in text
    assert "定作方：甲公司" in text and "现就一期幕墙" in text
    assert "方式2乙方负责送货至北京市朝阳区工地" in text and "方式1" not in text
    assert "二、产品运输交货服务：" in text and "未选中的方式" not in text
    assert "交期：2026 年 09 月 30 日" in text
    assert "签定后3" in text and "支付1.9" in text and "万元作为定金" in text
    assert "付款方式：签订后付 30% 定金" in text
    assert "由张三" in text and "指定人员李四" in text
    assert "代表人（签章）：王总" in text and "地址：河北省廊坊市" in text
    assert "开户银行：工商银行" in text and "6222000000" in text and "13800000000" in text
    assert "电    话：0317-5281158" in text
    # 产品表：两种配置各一行；合计与大写
    assert "6+12A+6中空钢化" in text and "12mm白玻钢化" in text
    assert "合计(人民币)：630 元" in text and "大写:陆佰叁拾元整" in text
    assert "包装方式：标准木箱" in text and "木箱包装" not in text
    # 下单信息表附件页只印答了的
    assert "下单信息表（合同附件）" in text and "磨边：精磨" in text and "钢化：全钢" in text
    assert "胶片类型" not in text and "未提供" not in text
    assert "加工要求：" in text and "精磨四边" in text
    assert "产品表 2 行" in note and "附件 4 项" in note      # 磨边、钢化、包装 + 加工要求
    row = conn.execute("SELECT doc_kind, order_id FROM files WHERE src_path = ?", (str(path),)).fetchone()
    assert row["doc_kind"] == "export" and row["order_id"] == oid
    conn.close()


def test_render_leaves_blanks_and_reports(out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn)
    conn.execute("UPDATE material_lines SET unit_price = NULL, amount = NULL WHERE seq = 2")
    conn.commit()
    path, missing, note = exports_contract.render_contract_docx(conn, oid, {})
    text = _text(path)
    assert "{{" not in text and "None" not in text
    joined = "；".join(missing)
    assert "1 行的金额" in joined and "合计与大写" in joined
    assert "交货方式" in joined
    assert "合同上空着的" in joined and "定金天数" in joined and "甲方地址" in joined
    # 没选交货方式：两条都留着
    assert "方式1" in text and "方式2" in text and "未选中的方式" in text
    # 合计不给：格子里只剩标签
    assert "合计(人民币)：" in text and "大写:" in text and "元整" not in text
    # 没填下单信息也没有加工要求以外的东西：附件只因加工要求（料单合同带出）而出现
    assert "下单信息表" in text and "未附下单信息表" not in note
    conn.close()


def test_render_without_any_optional_answer_has_no_appendix(out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn)
    conn.execute("UPDATE contracts SET requirements_text = ''")
    conn.execute("UPDATE material_lines SET remark = ''")        # 逐行备注也算加工要求
    conn.commit()
    path, _missing, note = exports_contract.render_contract_docx(conn, oid, {"delivery_mode": "甲方自提"})
    text = _text(path)
    assert "下单信息表" not in text and "未附下单信息表" in note
    assert "方式1：甲方自提" in text and "方式2" not in text
    conn.close()


def test_render_grows_table_beyond_seven_rows(out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn, n_lines=2)
    # 9 种不同配置 → 9 行
    ml = conn.execute("SELECT id FROM material_lists").fetchone()[0]
    for i in range(3, 12):
        conn.execute(
            "INSERT INTO material_lines(material_list_id, seq, glass_no, product_config, width_mm,"
            " height_mm, qty, total_area_m2, unit_price, amount) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (ml, i, f"G{i}", f"配置{i}", 500, 500, 1, 0.25, 100.0, 25.0))
    conn.commit()
    path, _missing, note = exports_contract.render_contract_docx(conn, oid, {"delivery_mode": "甲方自提"})
    d = docx.Document(str(path))
    rows = [[c.text.strip() for c in exports_contract._unique_cells(row)] for row in d.tables[0].rows]  # noqa: SLF001
    firsts = [r[0] for r in rows]
    assert [f for f in firsts if f.isdigit()] == [str(i) for i in range(1, 12)]
    # 每行有自己的配置格（原版整列纵向合并，逐行写会互相覆盖——已解开）
    configs = [r[1] for r in rows if r[0].isdigit()]
    assert configs[0] == "6+12A+6中空钢化" and configs[1] == "12mm白玻钢化" and configs[10] == "配置11"
    assert "产品表 11 行" in note
    conn.close()


def test_render_requires_price_permission_and_template(out_dir, monkeypatch):
    import bll.auth.service as auth

    conn = db.connect(":memory:")
    oid = _seed(conn)
    monkeypatch.setattr(auth, "can_see_price", lambda cfg=None: False)
    with pytest.raises(PermissionError, match="权限"):
        exports_contract.render_contract_docx(conn, oid, {})
    monkeypatch.setattr(auth, "can_see_price", lambda cfg=None: True)
    monkeypatch.setattr(exports_contract, "find_template", lambda name=None: None)
    with pytest.raises(ValueError, match="模板"):
        exports_contract.render_contract_docx(conn, oid, {})
    conn.close()


def test_site_template_overrides_bundled(monkeypatch, tmp_path):
    from bll import exports_docx

    monkeypatch.setattr(exports_docx, "templates_dir", lambda: tmp_path / "templates")
    assert exports_contract.find_template() == TEMPLATE
    (tmp_path / "templates").mkdir()
    site = tmp_path / "templates" / exports_contract.TEMPLATE_NAME
    site.write_bytes(TEMPLATE.read_bytes())
    assert exports_contract.find_template() == site


# ---------------------------------------------------------------- 合同价档出产品表（2026-09-06）

def test_contract_rows_come_straight_from_price_tiers():
    """价档本来就是「配置 + 尺寸档」粒度，原样成行，不再过 group_items。"""
    from bll.exports_contract import contract_rows

    rows = contract_rows({"contract_items": [
        {"config": "10mm超白双银Low-E钢化", "size_tier": "6米以内具体尺寸见料单",
         "area_m2": 189.3, "unit_price": 370.0, "amount": 70041.0}]})
    assert len(rows) == 1
    assert rows[0]["config"] == "10mm超白双银Low-E钢化"
    assert rows[0]["size"] == "6米以内具体尺寸见料单"
    assert rows[0]["area"] == "189.3" and rows[0]["unit_price"] == "370" and rows[0]["amount"] == "70041"


def test_extra_charge_rows_never_land_in_the_per_square_metre_price_column():
    """粘附框按米、切边按个：单价单位不是 元/M2，塞进单价列会让人按面积单价去核，会核错。"""
    from bll.exports_contract import contract_rows

    rows = contract_rows({"contract_extras": [
        {"name": "粘附框共计156.55米", "qty": 156.55, "unit": "米",
         "unit_price": 15.0, "amount": 2348.25}]})
    assert rows[0]["unit_price"] == "", "单价列必须空着"
    assert rows[0]["amount"] == "2348.25"
    assert "15 元/米" in rows[0]["remark"] and "按米计价" in rows[0]["remark"]


# ---------------------------------------------------------------- 交货方式（2026-09-08）

def test_unknown_delivery_mode_keeps_both_clauses_and_says_so(out_dir):
    """认不得的交货方式**两条都留着并如实报**，绝不替人猜运输责任归谁。

    原先是 `keep_two = mode == "乙方送货"`——除了那四个字之外的任何值都当成甲方自提，
    静默删掉方式2。这一格是可自己敲的下拉，合同上读出来的提货方式也会往里填，
    而真实合同的选项里就有「代办运输」：那本该是乙方送货，却会被静默印成
    「甲方自提，乙方负责装货」。正式合同上印错运输责任，比空着严重得多（铁律 1）。
    """
    conn = db.connect(":memory:")
    oid = _seed(conn)
    path, missing, _note = exports_contract.render_contract_docx(
        conn, oid, {"delivery_mode": "代办运输"})
    text = _text(path)
    assert "方式1" in text and "方式2" in text, "认不得的写法必须两条都留着"
    assert any("代办运输" in m and "没法判断该留哪条" in m for m in missing), missing


def test_known_delivery_modes_still_delete_the_other_clause(out_dir):
    conn = db.connect(":memory:")
    oid = _seed(conn)
    for mode, kept, dropped in (("甲方自提", "方式1", "方式2"),
                                ("工厂装柜", "方式1", "方式2"),
                                ("乙方送货", "方式2", "方式1")):
        path, missing, _note = exports_contract.render_contract_docx(
            conn, oid, {"delivery_mode": mode, "delivery_address": "北京市朝阳区工地"})
        text = _text(path)
        assert kept in text and dropped not in text, mode
        assert not any("交货方式" in m for m in missing), (mode, missing)


def test_the_contract_carries_no_strangers_name_in_its_properties(out_dir):
    """出去的合同里不许带着别人的名字（2026-09-23 放行前审查出来的）。

    `templates/工程玻璃定作加工合同.docx` 是从客户发来的那份大合同模版生成的，
    python-docx 打开模板填完直接另存，`docProps/core.xml` 一个字节不动——于是当初
    发模版过来那台机器上的**真人名字**原样印进每一份发给客户的合同，客户右键
    「属性 - 详细信息」就看得到「上次保存者：…」和一个 2020 年的打印时间。

    **判据放在落地那一处**（不是只把模板重新生成一遍）：现场可以把改好的同名模板
    放进数据盘的 `templates/`，模板换了人、出去的文书仍然要干净。
    """
    import docx

    from bll.exports_docx import templates_dir

    conn = db.connect(":memory:")
    oid = _seed(conn)
    # 随包那份 2026-09-29 已清干净（tools/make_contract_template.scrub_metadata），下面单锁；
    # 这条要守的是「现场换进来的模板带着人名，出去的文书也要干净」，所以自己造一份带人名的放进数据盘模板目录
    bundled = docx.Document(str(exports_contract.bundled_templates_dir() / exports_contract.TEMPLATE_NAME))
    assert not (bundled.core_properties.author or bundled.core_properties.last_modified_by), \
        "随包的合同模板又带上了人名（模板重新生成过？走 tools/make_contract_template.py，它会清）"
    bundled.core_properties.author = "某位同事"
    bundled.core_properties.last_modified_by = "某位同事"
    bundled.save(str(templates_dir() / exports_contract.TEMPLATE_NAME))
    tpl = docx.Document(str(exports_contract.find_template()))
    assert tpl.core_properties.last_modified_by == "某位同事", "现场模板没顶上随包那份，这条用例测不到东西"

    path, _missing, _note = exports_contract.render_contract_docx(
        conn, oid, {"customer": "甲公司", "contract_no": "JX260811001"})
    cp = docx.Document(str(path)).core_properties
    assert not (cp.author or "").strip(), f"合同属性里还留着作者：{cp.author!r}"
    assert not (cp.last_modified_by or "").strip(), f"合同属性里还留着上次保存者：{cp.last_modified_by!r}"
    assert cp.last_printed is None, f"合同属性里还留着打印时间：{cp.last_printed!r}"
    conn.close()


def test_the_contract_number_box_prints_the_order_number(out_dir):
    """2026-10-23 只用订单号：大合同「合同编号」那一格印这一单的订单号，表单里带进来的纸面合同号不采信；
    这一单没有订单号就空着，附件页那一行叫「订单号」；文件名 2026-11-05 起不带订单号。"""
    conn = db.connect(":memory:")
    oid = _seed(conn)
    values = {"customer": "甲公司", "contract_no": "20260814051-1", "edge": "精磨"}
    path, _missing, _note = exports_contract.render_contract_docx(conn, oid, values)
    text = _text(path)
    assert "JX260811001" in text and "20260814051-1" not in text
    assert "订单号：JX260811001" in text, "附件页（下单信息表）那一行叫「订单号」"
    conn.execute("UPDATE orders SET order_no = '' WHERE id = ?", (oid,))
    conn.commit()
    path, missing, _note = exports_contract.render_contract_docx(conn, oid, values)
    assert "无订单号" not in path.name and "无合同号" not in path.name and path.stem.split("_")[0].endswith("合同")
    text = _text(path)
    assert "JX260811001" not in text and "20260814051-1" not in text and "{{" not in text
    assert any("订单号" in m for m in missing), missing
    conn.close()


def test_render_fills_a_default_deposit_from_the_factory_profile(out_dir, monkeypatch):
    """2026-10-20 用户「合同默认收30%定金，并取整」（追问定取整到千元；用例用百元，种子单小）：表单没填定金时
    Word 大合同定金那一格（万元）由本厂资料补、结果句说一句；代码缺省 0 照旧空着。判据只在 exports_contract_xls.default_deposit。"""
    from bll import exports_contract_xls as cx
    from bll.exports_order import collect_order_sheet
    from bll.formats import ai_form

    conn = db.connect(":memory:")
    oid = _seed(conn)
    total = collect_order_sheet(conn, oid)[0]["total_amount"]
    assert total is not None
    path, missing, note = exports_contract.render_contract_docx(conn, oid, {"customer": "甲公司"})
    assert "定金金额" in "；".join(missing) and "缺省" not in note, "代码缺省不补：那一格空着、如实报"
    monkeypatch.setattr(ai_form, "_wording",
                        lambda: {**ai_form._WORDING_DEFAULTS, "deposit_percent": 30, "deposit_round_to": 100})  # noqa: SLF001
    got, said = cx.default_deposit(total)
    assert got is not None and got % 100 == 0 and abs(got - total * 0.3) <= 50
    path, missing, note = exports_contract.render_contract_docx(conn, oid, {"customer": "甲公司"})
    text = _text(path)
    assert exports_contract._fmt(round(got / 10000, 4), 4) in text          # noqa: SLF001
    assert said in note and "定金金额" not in "；".join(missing)
    conn.close()
