"""报价金标准：拿真实的山东冠鲁合同与料单对账。

这套用例锁的是**报价引擎能不能在真实数据上跑对**，不是构造数据上的自洽。
2026-08-28 首次跑通时的实测结论都写在断言旁边。

三个真实发现（都已在引擎里落对策）：

1. **料单与合同对同一产品的写法完全不同**——合同写「8mm超白钢化+1.9PVB（透明）+…」，
   料单写「8超白+1.9PVB+…夹层双中空玻璃」，字面一个字都对不上。但厚度序列
   一模一样，所以按厚度指纹能全部对上（见 bll/pricing/config_match.py）。
2. **一个订单下有两份料单**（带价版与提料分单），是同一批玻璃的两个视图。
   全加起来报价会翻倍——引擎只取一份（见 material_lists_for_quote）。
3. **合同把「飞边/无飞边」分成两个价档，而料单里根本不写飞边**，所以那 41 行
   天然有歧义。引擎如实报「有 2 条都对得上……料单里看不出是哪一种」，**不猜**
   （2026-09-28 铁律 12 起不再接「请人工指定」那半句）。

样例不在本机时整个文件跳过（真实客户单据不进 git）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.pricing.config_match import (  # noqa: E402
    is_laminated,
    same_product,
    thickness_sequence,
)
from bll.pricing.engine import (  # noqa: E402
    material_lists_for_quote,
    quote_for_order,
    seed_book_from_contract,
    seed_book_from_material_list,
)
from bll.store import db as db_mod  # noqa: E402

SAMPLES = ROOT / "samples"
CONTRACT = SAMPLES / "26.8.13山东冠鲁昌平区北七家镇歇甲庄村(A地块.xls"
PRICED = SAMPLES / "26.8.13山东冠鲁歇甲城料单带单价.xls"
SPLIT = (SAMPLES / "T6-01 玻璃提料单-0804" / "T6-01 玻璃提料单-0804"
         / "T6-01 玻璃提料单-分单-0804.xls")

pytestmark = pytest.mark.skipif(
    not CONTRACT.is_file(), reason="samples/ 不在本机（真实客户单据，不进 git）")


@pytest.fixture(scope="module")
def seeded(tmp_path_factory):
    """把真实合同与两份料单导进临时库（不碰开发机的数据盘）。"""
    tmp = tmp_path_factory.mktemp("gold")
    from bll import config as cfg_mod
    from bll.parsers.xls_contract import parse_contract
    from bll.parsers.xls_material import parse_material_list
    from bll.store import stores

    conn = db_mod.connect(str(tmp / "gold.db"))
    contract = parse_contract(CONTRACT)
    order_id = stores.insert_order(conn, customer=contract.customer,
                                   project_name=contract.project_name)
    fid = stores.register_file(conn, src_path=CONTRACT, kind="contract_xls",
                               order_id=order_id)
    stores.save_contract(conn, contract, order_id=order_id, file_id=fid)

    for path, kind in ((PRICED, "priced"), (SPLIT, "split")):
        if not path.is_file():
            continue
        ml = parse_material_list(path)
        f = stores.register_file(conn, src_path=path, kind="material_xls",
                                 order_id=order_id)
        stores.save_material_list(conn, ml, order_id=order_id, file_id=f)
    conn.commit()
    yield conn, order_id, contract
    conn.close()


def _contract_tiers(contract) -> list[dict]:
    return [
        {"config": r.product_config, "area": r.area_m2,
         "price": r.unit_price, "amount": r.amount}
        for r in contract.price_rows
    ]


# ---------------------------------------------------------------- 指纹

def test_contract_and_material_phrasings_are_recognized_as_same_product(seeded):
    """合同与料单的两种写法必须被认出是同一产品——这是报价能跑通的前提。"""
    contract_cfg = ("8mm超白钢化+1.9PVB（透明）+8mm超白双银Low-E钢化+18Ar（结）+"
                    "12mm超白Low-E钢化+18Ar（结）+12mm超白钢化【无飞边】")
    material_cfg = ("8超白+1.9PVB+8超白（双银Low-E）+18Ar+12超白（单银Low-E）+"
                    "18Ar+12钢化夹层双中空玻璃")

    # 厚度序列一模一样——这就是指纹
    assert thickness_sequence(contract_cfg) == (8, 1.9, 8, 18, 12, 18, 12)
    assert thickness_sequence(material_cfg) == (8, 1.9, 8, 18, 12, 18, 12)
    assert same_product(contract_cfg, material_cfg)

    # 夹层按结构判（有没有胶片层），不按「夹层」这个词——
    # 合同从头到尾不写「夹层」二字，按词比会把 82 行真实料单判成对不上
    assert "夹层" not in contract_cfg
    assert is_laminated(contract_cfg) and is_laminated(material_cfg)


def test_colored_glaze_is_never_confused_with_plain(seeded):
    """彩釉与非彩釉厚度序列相同，绝不能混为一谈。"""
    plain = "8超白+1.9PVB+8超白（双银Low-E）+18Ar+12超白（单银Low-E）+18Ar+12钢化夹层双中空玻璃"
    glazed = plain + "(彩釉)"
    assert thickness_sequence(plain) == thickness_sequence(glazed)
    assert not same_product(plain, glazed)


# ---------------------------------------------------------------- 报价

def test_only_one_material_list_is_quoted(seeded):
    """**一个订单下的两份料单是同一批玻璃**，全加起来报价会翻倍。"""
    conn, order_id, _ = seeded
    total_rows = conn.execute(
        "SELECT COUNT(*) FROM material_lines ml JOIN material_lists l"
        " ON l.id = ml.material_list_id WHERE l.order_id = ?", (order_id,)).fetchone()[0]
    (picked,), _dropped, _rows = material_lists_for_quote(conn, order_id)
    picked_rows = conn.execute(
        "SELECT COUNT(*) FROM material_lines WHERE material_list_id = ?",
        (picked,)).fetchone()[0]

    assert total_rows == 150            # 带价版 75 + 分单 75
    assert picked_rows == 75            # 只取一份
    quote = quote_for_order(conn, order_id)
    assert len(quote.lines) == 75


def test_seeded_book_matches_contract_tiers_to_the_cent(seeded):
    """**金标准对账**：从合同建价目表 → 报价 → 逐档跟合同核对。

    2026-08-28 首跑结果（四个非夹层价档）：
        单价 370：面积 189.30 金额 70041.00  —— 与合同分毫不差
        单价 275：面积  43.70 金额 12017.50  —— 与合同分毫不差
        单价 210：面积  49.56 金额 10407.60  —— 与合同分毫不差
        单价 455：面积 433.05 金额 197037.75 —— 合同写 433.03 / 197028.65

    455 那档差 0.02 ㎡（0.005%）：合同的 433.03 比料单原始尺寸算出来的 433.04
    还低 0.01，任何一种舍入口径都复现不出来，是**合同自己的舍入习惯**。
    **刻意不去凑这个数**——凑一个样本等于把口径写死；舍入参数在
    config/pricing.yaml 里由现场按自家合同惯例设。
    """
    conn, order_id, contract = seeded
    conn.execute("DELETE FROM price_items")
    conn.execute("DELETE FROM price_books")
    conn.commit()

    book_id, said = seed_book_from_contract(conn, order_id)
    assert book_id is not None
    assert "8 条基价" in said

    quote = quote_for_order(conn, order_id, price_book_id=book_id)
    by_price: dict[float, list[float]] = {}
    for ln in quote.priced_lines:
        acc = by_price.setdefault(ln.base_unit_price, [0.0, 0.0])
        acc[0] += ln.charge_area_m2
        acc[1] += ln.amount

    tiers = {t["price"]: t for t in _contract_tiers(contract)
             if "1.9PVB" not in t["config"]}
    assert set(by_price) == set(tiers), "非夹层价档应当一一对上"

    exact = 0
    for price, (area, amount) in by_price.items():
        t = tiers[price]
        assert round(area, 2) == pytest.approx(t["area"], abs=0.05), price
        assert round(amount, 2) == pytest.approx(t["amount"], rel=1e-4), price
        if round(area, 2) == pytest.approx(t["area"], abs=0.001):
            exact += 1
    assert exact >= 3, "四个价档里至少三个要分毫不差"


def test_ambiguous_tiers_are_reported_not_guessed(seeded):
    """**合同分飞边/无飞边两个价，料单不写飞边** → 如实报歧义，绝不挑一个。"""
    conn, order_id, _ = seeded
    conn.execute("DELETE FROM price_items")
    conn.execute("DELETE FROM price_books")
    conn.commit()
    book_id, _ = seed_book_from_contract(conn, order_id)

    quote = quote_for_order(conn, order_id, price_book_id=book_id)
    bad = quote.needs_input_lines
    assert len(bad) == 41, f"实测 41 行有歧义，实际 {len(bad)}"
    assert all("2 条都跟这个配置对得上" in ln.reason for ln in bad)
    assert all(ln.amount is None for ln in bad)      # 一分钱都没猜

    # 有歧义就不给合计——半截合计会被当成真数拿去签合同
    assert quote.total_amount is None
    assert "合计暂不给出" in quote.summary_text()


def test_every_priced_line_can_explain_itself(seeded):
    """可追溯：随便挑一行都能摊成中文人话，且指回价目表。"""
    conn, order_id, _ = seeded
    conn.execute("DELETE FROM price_items")
    conn.execute("DELETE FROM price_books")
    conn.commit()
    book_id, _ = seed_book_from_contract(conn, order_id)
    quote = quote_for_order(conn, order_id, price_book_id=book_id)

    for ln in quote.priced_lines[:5]:
        text = ln.explain()
        assert "计费面积" in text and "基价" in text and "小计" in text
        assert "None" not in text and "{" not in text
        assert any(s.source.startswith("price_items#") for s in ln.trace)


def test_j_suffix_marks_the_flying_edge_pieces(seeded):
    """留档一个已被真实数据证实的领域事实：玻璃编号后缀 J = 飞边件。

    证据（2026-08-28）：把 82 行夹层料单按「J 后缀 × 彩釉」分四组算面积，
    与合同那四个价档的面积**完全一致**（除以 2 抵消两份料单的重复）：
        无飞边/非彩釉 318.00、飞边/非彩釉 129.62、
        无飞边/彩釉    94.96、飞边/彩釉    25.69

    **本条只是留档，引擎里没有用它自动定价**——料单不写飞边是事实，
    靠编号后缀推断属于经验规则，要用得由人在界面上确认（下一步再做）。
    """
    conn, order_id, contract = seeded
    (picked,), _dropped, _rows = material_lists_for_quote(conn, order_id)
    rows = conn.execute(
        "SELECT glass_no, product_config, width_mm, height_mm, qty"
        " FROM material_lines WHERE material_list_id = ?"
        " AND product_config LIKE '%夹层%'", (picked,)).fetchall()
    assert rows, "夹层类料单行应当存在"

    groups: dict[tuple[bool, bool], float] = {}
    for r in rows:
        key = (r["glass_no"].rstrip().endswith("J"), "彩釉" in r["product_config"])
        area = (r["width_mm"] or 0) * (r["height_mm"] or 0) / 1e6 * (r["qty"] or 0)
        groups[key] = groups.get(key, 0.0) + area

    expected = {}
    for t in _contract_tiers(contract):
        if "1.9PVB" not in t["config"]:
            continue
        expected[("【飞边】" in t["config"], "彩釉" in t["config"])] = t["area"]

    assert set(groups) == set(expected)
    for key, area in groups.items():
        assert round(area, 2) == pytest.approx(expected[key], abs=0.05), key


# ---------------------------------------------------------------- 从带价料单建表（2026-09-07 完善报价）

def test_seed_book_from_priced_material_list(seeded):
    """没有合同价档、只有带价料单时也能建价目表——让报价「有价可用」。

    真实带价料单 75 行逐片,按 (配置, 单价) 去重成 8 条基价,单价与合同价档一致;
    下车间分单(无价)的行不搬。与 seed_book_from_contract 互补。
    """
    conn, order_id, _contract = seeded
    conn.execute("DELETE FROM price_items")
    conn.execute("DELETE FROM price_books")
    conn.commit()

    book_id, said = seed_book_from_material_list(conn, order_id)
    assert book_id is not None and "8 条基价" in said

    items = conn.execute(
        "SELECT product_config, unit_price FROM price_items WHERE price_book_id = ?",
        (book_id,)).fetchall()
    assert len(items) == 8, "带价 75 行去重成 8 条;无价分单的行不该进来"
    prices = sorted(round(float(r["unit_price"]), 2) for r in items)
    assert prices == [210.0, 275.0, 370.0, 455.0, 570.0, 580.0, 610.0, 625.0]

    book = conn.execute("SELECT customer_id, name FROM price_books WHERE id = ?",
                        (book_id,)).fetchone()
    assert "料单价" in book["name"] and "山东冠鲁" in book["name"]
    # fixture 没建 customers 档,按客户名对不到 customer_id 就留空（与 seed_book_from_contract 同口径）
    assert book["customer_id"] is None


def test_seeded_books_are_named_by_order_number_not_contract_number():
    """2026-10-23 用户「合同号和任务单号都弃用，只用订单号」：价目表名与说明按这一单的订单号写，
    没号的只写客户、说明里写「订单号未提供」——纸面合同号哪儿都不出现。用独立内存库。"""
    from bll.store import stores
    from schemas.order import Contract, ContractPriceRow

    conn = db_mod.connect(":memory:")
    try:
        oid = stores.insert_order(conn, customer="甲", project_name="一期")
        stores.save_contract(conn, Contract(customer="甲", price_rows=[
            ContractPriceRow(product_config="6钢化", unit_price=100.0)]), order_id=oid)
        conn.commit()
        book_id, said = seed_book_from_contract(conn, oid)
        row = conn.execute("SELECT name, note FROM price_books WHERE id = ?", (book_id,)).fetchone()
        assert row["name"] == "甲·合同" and "订单号未提供" in row["note"], dict(row)
        conn.execute("UPDATE orders SET order_no = 'JX260801001' WHERE id = ?", (oid,))
        book_id, said = seed_book_from_contract(conn, oid)
        row = conn.execute("SELECT name, note FROM price_books WHERE id = ?", (book_id,)).fetchone()
        assert row["name"] == "甲·合同 JX260801001" and "订单号「JX260801001」" in row["note"], dict(row)
        item = conn.execute("SELECT note FROM price_items WHERE price_book_id = ?", (book_id,)).fetchone()
        assert item["note"] == "来自合同（订单号 JX260801001）"
    finally:
        conn.close()


def test_seed_from_material_list_refuses_when_no_priced_lines():
    """没有带价料单就如实说,绝不建空表（铁律 3）。用独立内存库,不碰共享 fixture。"""
    from bll.store import stores

    conn = db_mod.connect(":memory:")
    try:
        oid = stores.insert_order(conn, customer="无价客户")
        book_id, said = seed_book_from_material_list(conn, oid)
        assert book_id is None and "没有带单价" in said
        assert conn.execute("SELECT COUNT(*) FROM price_books").fetchone()[0] == 0
    finally:
        conn.close()
