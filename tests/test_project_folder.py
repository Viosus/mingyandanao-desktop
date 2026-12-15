"""项目文件夹（`bll/projects`，2026-12-13）的测试：一份框架合同下面挂几批订单文件夹。

造法：openpyxl 照总包《玻璃提料单》版式现造（同 tests/test_wl_parsers.py），放进名字带日子的包文件夹里、
经真的导入链路（`importer.import_file(parse=True)`）落库，再挂进照夹具台账建的项目里算。零联网、临时库。

钉着的事：
- 下单日期 = 包名里的日子（人填的压过它），重发（同编号、同应用部位、在另一个文件夹里又来一包）只算一次、
  算最新那一份、日子照第一次；编号一样而应用部位不一样 = 撞了，各算各的、交给人定；
- 单价照联动调价台账按下单日期取版；对不上规格的不猜、进待定与新规格；
- 补单 / 送检缺省待定、不进金额；备料没定的行面积空着；附加计费（卡槽按个、均质按 ㎡·mm）；
- 合同累计、超额与保函、按发货月对账、结算按含税拆、改价影响、导出的几张表；
- 存取：读了再写、删单顺手删批次记录、导入后自动挂进对得上的那一个项目。
"""

from __future__ import annotations

import copy
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from openpyxl import Workbook, load_workbook

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.pricing import price_adjust  # noqa: E402
from bll.projects import batches as bt  # noqa: E402
from bll.projects import exports as px  # noqa: E402
from bll.projects import ledger as lg  # noqa: E402
from bll.projects import link  # noqa: E402
from bll.projects import match as mt  # noqa: E402
from bll.projects import store  # noqa: E402
from bll.projects.model import BatchState, Delivery, parse_project  # noqa: E402
from bll.projects.pricing import P_CHARGE, P_SPARE, P_SPEC, money  # noqa: E402
from bll.sources import importer  # noqa: E402
from bll.store import db as db_mod  # noqa: E402
from bll.store import order_ops  # noqa: E402
from tests.every_row import every_row

LEDGER_YAML = ROOT / "tests" / "fixtures" / "price_adjust_ledger.yaml"
CUSTOMER = "某某建设装饰有限公司"

L6_16 = "6Low-E+16A+6mm钢化中空玻璃\n(色号：信义双银DG4119LOW)"
L6_12 = "6（Low-E）+12A+6中空钢化玻璃\n(色号：信义双银DG4119LOW)"
L10_12_10 = "10Low-E+12A+10mm钢化中空玻璃"


def _project_raw(**over) -> dict:
    raw = {
        "customer": CUSTOMER, "project_name": "某某未来城项目", "contract_no": "HT-001",
        "contract_amount": 1000000, "supplements": [{"name": "补充协议（01）", "amount": 50000}],
        "tax_rate": 13, "ledger": "wl",
        "quantities": {"6L+16A+6卡槽": 1000, "6L+12A+6": 500},
        "extras": [
            {"name": "通长玻璃卡槽", "unit": "个", "price": 10, "qty": "u_total"},
            {"name": "均质处理", "unit": "㎡·mm", "price": 1.5, "qty": "area_mm", "when": "均质"},
        ],
        "match": {"takeoff_prefixes": ["ZQWL-BLT"], "project_names": ["某某未来城"]},
        "settings": {"lead_days": 15, "pay_months": 6, "guarantee_pct": 3},
    }
    raw.update(over)
    return raw


def _takeoff(path: Path, no: str, rows: list[dict], *, app: str = "2B#", notes: tuple[str, ...] = ()) -> Path:
    """一张《玻璃提料单》：rows 每行 {glass, w, h, theory, spare, config, u_per, area_each, area, remark}。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "1"
    ws.append(["玻 璃 提 料 单"])
    ws.append(["工程名称", "某某未来城", "工程编号", "", "对应图纸编号", "", "配套表"])
    ws.append(["项目名称", app, "提料单编号", no, "应用部位", app, "共 1 页，第 1 页"])
    ws.append(["序号", "玻璃编号", "加工图", "外片尺寸", "", "", "数量（块）", "", "",
               "玻璃配置", "", "", "", "铝合金U槽", "", "", "面积（m2）", "", "发运地", "备注"])
    ws.append(["", "", "", "W", "×", "H", "理论", "备料", "总数",
               "", "", "", "", "单块玻璃数量", "总数", "U槽长度", "单块面积", "合计面积", "", ""])
    total = 0
    for i, r in enumerate(rows, 1):
        n = r["theory"] + r.get("spare", 0)
        total += n
        u_per = r.get("u_per", 0)
        ws.append([i, r["glass"], "", r["w"], "×", r["h"], r["theory"], r.get("spare", 0), n,
                   r["config"], "", "", "", u_per or "", (u_per * n) or "", "",
                   r["area_each"], r["area_each"] * n, "AZ", r.get("remark", "")])
    ws.append(["本页合计", "", "", "", "", "", "", "", total])
    ws.append(["技术要求", "1、产品发运地代码：现场库房（KF）；安装队（AZ）；"])
    for k, t in enumerate(notes, 2):
        ws.append(["", f"{k}、{t}"])
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(importer, "_archive_root", lambda: tmp_path / "archive")
    monkeypatch.setattr(importer, "_upload_to_cloud", lambda *a, **k: "")
    conn = db_mod.connect(str(tmp_path / "p.db"))
    cfg = yaml.safe_load(LEDGER_YAML.read_text(encoding="utf-8"))
    price_adjust.save_ledger(conn, "wl", copy.deepcopy(cfg.get("wl_adjust", cfg)))
    store.save_project(conn, "zq", _project_raw(), title="某某未来城")
    yield conn, tmp_path
    conn.close()


def _package(conn, tmp_path: Path, folder: str, files: list[tuple[str, list[dict], dict]], *,
             customer: str = CUSTOMER, link_it: bool = True) -> int:
    """建一个批次文件夹、把一包提料单导进去；files 每份 (提料单编号, 行, {app, notes})。回订单 id。"""
    oid, _ = order_ops.create_order(conn, customer=customer, project_name=folder[:40])
    for no, rows, kw in files:
        f = _takeoff(tmp_path / "pkgs" / folder / f"{no}.xlsx", no, rows, **kw)
        importer.import_file(conn, f, parse=True, order_id=oid)
    if link_it:
        said = link.after_import(conn, oid)
        assert "挂进项目" in said, said
    return oid


ROW_U = {"glass": "BL01", "w": 1736.6, "h": 1161, "theory": 10, "config": L6_16, "u_per": 1, "area_each": 2.0}
ROW_12 = {"glass": "BL02", "w": 1308.3, "h": 1161, "theory": 4, "config": L6_12, "area_each": 1.5}


def _view(conn):
    view, why = lg.build(conn, "zq")
    assert view is not None, why
    return view


# ---------------------------------------------------------------- 纯函数


@every_row("path, want", [
    (r"C:\x\ZQWL-BLT509 2B#弯弧玻璃提料20251021\提料单.xlsx", date(2025, 10, 21)),
    ("/x/ZQWL-BLT514 2C#玻璃提料2025.12.16/a.xls", date(2025, 12, 16)),
    ("/data/cache/archives/" + "ab" * 32 + "/ZQWL-BLT902 20251213/a.xls", date(2025, 12, 13)),
    ("/x/没有日子/a.xls", None),
])
def test_order_date_comes_from_the_package_name(path, want):
    assert bt.date_from_path(path) == want


def test_spec_matching_on_the_ledger():
    cfg = yaml.safe_load(LEDGER_YAML.read_text(encoding="utf-8"))
    led = price_adjust.parse_adjust_config(cfg)
    specs = mt.ledger_specs(led)

    def key(config, context="", grooved=False):
        m = mt.match(mt.sig_of(config, context=context, grooved=grooved), specs)
        return m.status, m.spec.key if m.spec else ""

    assert key(L6_16, grooved=True) == (mt.MATCHED, "6L+16A+6卡槽")
    assert key(L6_16, context="2B#（弧线面）弯弧", grooved=True) == (mt.MATCHED, "6L+16A+6弯弧卡槽")
    assert key(L6_12) == (mt.MATCHED, "6L+12A+6")            # 品种字样在钢化前、后面还括着色号
    assert key(L10_12_10)[0] == mt.NONE                        # 台账里没有：不挑「最接近的」


# ---------------------------------------------------------------- 算价、重发、撞号


def test_batch_priced_by_the_version_in_force_on_the_order_date(env):
    conn, tmp = env
    _package(conn, tmp, "ZQWL-BLT509 2B#玻璃提料20251021", [("ZQWL-BLT509", [ROW_U, ROW_12], {})])
    _package(conn, tmp, "ZQWL-BLT510 2B#玻璃提料20251030", [("ZQWL-BLT510", [ROW_U, ROW_12], {})])
    view = _view(conn)
    a, b = view.batches
    assert a.batch.order_date == date(2025, 10, 21) and a.batch.date_from == bt.FROM_NAME
    led = view.ledger
    for bp, day in ((a, "2025-10-21"), (b, "2025-10-30")):
        for ln in bp.counted_lines():
            ans = price_adjust.price_for(led, day, ln.spec)
            assert ln.unit_price == ans.price and ln.version == ans.version
    assert {ln.version for ln in a.counted_lines()} == {"原合同价"}
    assert {ln.version for ln in b.counted_lines()} == {"第3版"}
    # 金额 = 没取整的面积 × 单价 + 卡槽 10 元/个（u_per 1 × 10 片）
    u = a.counted_lines()[0]
    assert u.area == Decimal("20") and u.extras[0].qty == Decimal(10)
    assert money(a.amount) == money(Decimal("20") * u.unit_price + 100 + Decimal("6") * a.counted_lines()[1].unit_price)


def test_a_person_given_order_date_wins(env):
    conn, tmp = env
    oid = _package(conn, tmp, "ZQWL-BLT509 2B#玻璃提料20251021", [("ZQWL-BLT509", [ROW_12], {})])
    state, old = store.batch_of(conn, oid)
    state.order_date = date(2025, 10, 30)
    store.save_batch(conn, state, old=old)
    bp = _view(conn).batches[0]
    assert bp.batch.date_from == bt.FROM_PERSON and bp.counted_lines()[0].version == "第3版"


def test_a_resend_in_another_folder_counts_once_with_the_first_date(env):
    conn, tmp = env
    first = _package(conn, tmp, "ZQWL-BLT509 2B#玻璃提料20251021", [("ZQWL-BLT509", [ROW_U], {})])
    bigger = dict(ROW_U, theory=12)
    again = _package(conn, tmp, "ZQWL-BLT509 A版替换20251030", [("ZQWL-BLT509", [bigger], {})])
    view = _view(conn)
    owner, other = view.batch_of(first), view.batch_of(again)
    assert len(owner.counted_lines()) == 1 and owner.counted_lines()[0].area == Decimal("24")   # 最新那一份
    assert owner.counted_lines()[0].version == "原合同价"                                        # 日子照第一次
    assert other.counted_lines() == [] and other.amount == Decimal(0)
    assert any("并到" in n for n in other.batch.notes) and any("又发过" in n for n in owner.batch.notes)
    assert not view.conflicts
    # 人说「不是重发、单算」：两份各算各的
    state, old = store.batch_of(conn, again)
    state.separate = ["ZQWL-BLT509"]
    store.save_batch(conn, state, old=old)
    view = _view(conn)
    assert len(view.batch_of(again).counted_lines()) == 1 and len(view.batch_of(first).counted_lines()) == 1


def test_same_number_different_application_is_a_collision(env):
    conn, tmp = env
    _package(conn, tmp, "ZQWL-BLT902 弯弧20251213", [("ZQWL-BLT902", [ROW_U], {"app": "2B#（弧线面）"})])
    _package(conn, tmp, "ZQWL-BLT 破损玻璃20260123", [("ZQWL-BLT902", [ROW_12], {"app": "2B#破损玻璃"})])
    view = _view(conn)
    assert len(view.conflicts) == 1 and "编号撞了" in view.conflicts[0]
    assert all(len(b.counted_lines()) == 1 for b in view.batches)
    assert any("编号撞了" in text for _oid, _l, text in view.pending())


def test_unknown_spec_is_left_blank_and_listed_as_new(env):
    conn, tmp = env
    row = {"glass": "BL08A-3", "w": 1500, "h": 2000, "theory": 2, "config": L10_12_10, "area_each": 3.0,
           "remark": "玻璃需均质处理"}
    _package(conn, tmp, "ZQWL-BLT-101 20260413", [("ZQWL-BLT-101", [row, ROW_12], {})])
    view = _view(conn)
    bp = view.batches[0]
    assert bp.amount is None and money(bp.partial_amount) == money(bp.counted_lines()[1].total)
    texts = [t for _o, _l, t in view.pending()]
    assert any(t.startswith(P_SPEC) for t in texts)
    assert not any("附加计费算不出" in t for t in texts)      # 跟着规格来的不另列
    [ns] = view.new_specs()
    assert ns.said == "10+12A+10" and ns.area == Decimal("6")


def test_supplement_batches_wait_for_a_decision(env):
    conn, tmp = env
    oid = _package(conn, tmp, "ZQWL-BLT321 补片20251219", [("ZQWL-BLT321", [ROW_12], {})])
    state, old = store.batch_of(conn, oid)
    state.category = "补单"
    store.save_batch(conn, state, old=old)
    bp = _view(conn).batches[0]
    assert bp.charge == "待定" and bp.amount is None
    assert any(t.startswith(P_CHARGE) for t in bp.pending)
    state, old = store.batch_of(conn, oid)
    state.charge = "不收"
    store.save_batch(conn, state, old=old)
    assert _view(conn).batches[0].amount == Decimal(0)


def test_spare_pieces_wait_for_the_project_setting(env):
    conn, tmp = env
    spare = dict(ROW_12, spare=1)
    _package(conn, tmp, "ZQWL-BLT507 20250919", [("ZQWL-BLT507", [spare], {})])
    ln = _view(conn).batches[0].counted_lines()[0]
    assert ln.area is None and P_SPARE in ln.pending
    raw = _project_raw()
    raw["settings"]["bill_spare"] = False
    store.save_project(conn, "zq", raw, title="某某未来城")
    assert _view(conn).batches[0].counted_lines()[0].area == Decimal("6")     # 理论 4 × 1.5
    raw["settings"]["bill_spare"] = True
    store.save_project(conn, "zq", raw, title="某某未来城")
    assert _view(conn).batches[0].counted_lines()[0].area == Decimal("7.5")


def test_heat_soak_for_every_line_when_the_notes_say_all(env):
    conn, tmp = env
    _package(conn, tmp, "ZQWL-BLT509 20251021",
             [("ZQWL-BLT509", [ROW_12], {"notes": ("所有玻璃均需均质处理。",)})])
    ln = _view(conn).batches[0].counted_lines()[0]
    [x] = [x for x in ln.extras if x.name == "均质处理"]
    assert x.qty == Decimal("6") * Decimal(12)                  # 面积 × 台账厚度 12mm


# ---------------------------------------------------------------- 合同、对账、结算、改价


def test_contract_totals_statement_settlement_and_impact(env):
    conn, tmp = env
    oid = _package(conn, tmp, "ZQWL-BLT509 20251021", [("ZQWL-BLT509", [ROW_U, ROW_12], {})])
    view = _view(conn)
    total, over, guarantee = view.over_contract()
    assert total == Decimal(1050000) and over is None and guarantee is None
    small = _project_raw(contract_amount=100, supplements=[])
    store.save_project(conn, "zq", small, title="某某未来城")
    view = _view(conn)
    total, over, guarantee = view.over_contract()
    assert over == view.counted - 100 and guarantee == over * 3 / Decimal(100)
    [t] = [s for s in view.spec_totals() if s.spec == "6L+16A+6卡槽"]
    assert t.area == Decimal(20) and t.estimate == Decimal(1000)

    # 发货：BL01 十月、剩下的十一月
    state, old = store.batch_of(conn, oid)
    state.deliveries = [Delivery(date(2025, 10, 28), ("BL01",), ""), Delivery(date(2025, 11, 3), (), "")]
    store.save_batch(conn, state, old=old)
    view = _view(conn)
    assert lg.months(view) == ["2025-10", "2025-11"]
    oct_ = lg.statement(view, "2025-10")
    assert [r.line.glass_no for r in oct_.rows] == ["BL01"]
    rows, notes = lg.settlement(view)
    assert not notes and sum(r.amount for r in rows) == view.counted
    ex, tax = rows[0].split(Decimal(13))
    assert ex + tax == money(rows[0].amount)

    # 改价影响：加一版（B 涨到 90 元/重箱）之后十月那一批变贵
    v8 = {"confirm_date": "2025-10-01", "effective_date": "2025-10-01", "b_per_crate": 90,
          "formula": {"a_price_per_ton": 1600, "threshold_pct": 5, "kg_per_m2_per_ton": 2.5, "cut_rate": 0.85}}
    after = lg.ledger_with(view.ledger, v8)
    impact, months = lg.impact(conn, view, after)
    assert len(impact) == 1 and impact[0].diff > 0 and months == []


def test_exports_write_files_and_do_not_register_them(env):
    conn, tmp = env
    oid = _package(conn, tmp, "ZQWL-BLT509 20251021", [("ZQWL-BLT509", [ROW_U], {})])
    state, old = store.batch_of(conn, oid)
    state.deliveries = [Delivery(date(2025, 10, 28), (), "")]
    store.save_batch(conn, state, old=old)
    view = _view(conn)
    files_before = conn.execute("SELECT COUNT(*) FROM files").fetchone()[0]
    path, st = px.statement_xlsx(view, "2025-10", out_path=tmp / "st.xlsx")
    ws = load_workbook(path).active
    text = " ".join(str(c.value) for row in ws.iter_rows() for c in row if c.value is not None)
    assert "BL01" in text and "ZQWL-BLT509" in text
    path, rows, _notes = px.settlement_xlsx(view, out_path=tmp / "js.xlsx")
    assert path.exists() and rows
    assert conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == files_before


# ---------------------------------------------------------------- 存取与挂法


def test_project_record_is_checked_and_written_only_over_what_was_read(env):
    conn, _tmp = env
    with pytest.raises(ValueError):
        parse_project("zq", _project_raw(extras=[{"name": "x", "price": 1, "qty": "乱写"}]))
    row = store.project_row(conn, "zq")
    store.save_project(conn, "zq", _project_raw(contract_amount=2), title="某某未来城", old=row["values_json"])
    with pytest.raises(ValueError, match=store.STALE_SAID[:6]):
        store.save_project(conn, "zq", _project_raw(contract_amount=3), title="某某未来城", old=row["values_json"])


def test_import_links_only_when_exactly_one_project_fits(env):
    conn, tmp = env
    oid = _package(conn, tmp, "别的工程 20251021", [("XX-001", [ROW_12], {})], link_it=False)
    assert link.after_import(conn, oid) == "" and store.batch_of(conn, oid)[0] is None
    store.save_project(conn, "zq2", _project_raw(), title="另一个项目")
    oid = _package(conn, tmp, "ZQWL-BLT509 20251021", [("ZQWL-BLT509", [ROW_12], {})], link_it=False)
    said = link.after_import(conn, oid)
    assert store.batch_of(conn, oid)[0] is None and "某某未来城" in said and "另一个项目" in said


def test_deleting_the_folder_drops_its_batch_record(env):
    from bll.store import deletes

    conn, tmp = env
    oid = _package(conn, tmp, "ZQWL-BLT509 20251021", [("ZQWL-BLT509", [ROW_12], {})])
    assert store.batch_of(conn, oid)[0] is not None
    deletes.delete_order(conn, oid)
    assert conn.execute("SELECT COUNT(*) FROM form_drafts WHERE form_key = ?",
                        (store.BATCH_HEAD + str(oid),)).fetchone()[0] == 0


def test_batches_the_user_cannot_see_are_left_out(env, monkeypatch):
    from bll.auth import limits

    conn, tmp = env
    a = _package(conn, tmp, "ZQWL-BLT509 20251021", [("ZQWL-BLT509", [ROW_12], {})])
    _package(conn, tmp, "ZQWL-BLT510 20251030", [("ZQWL-BLT510", [ROW_12], {})])
    monkeypatch.setattr(limits, "visible_order_ids", lambda _c, ids: [i for i in ids if i == a])
    view = _view(conn)
    assert [b.batch.order_id for b in view.batches] == [a] and view.hidden == 1


def test_batch_state_round_trip_keeps_people_decisions():
    raw = {"project": "zq", "order_date": "2025-10-21", "category": "补单", "charge": "收",
           "deliveries": [{"date": "2025-10-28", "glass_nos": ["BL01"]}],
           "overrides": {"ZQWL-BLT509|BL01": {"spec": "6L+12A+6"}}, "bill_spare": False,
           "separate": ["ZQWL-BLT509"]}
    from bll.projects.model import batch_dict, parse_batch

    state = parse_batch(7, raw, strict=True)
    assert isinstance(state, BatchState)
    assert parse_batch(7, batch_dict(state), strict=True) == state
    with pytest.raises(ValueError):
        parse_batch(7, {"project": "zq", "category": "乱写"}, strict=True)


def test_import_paths_links_the_folder_and_says_so(env):
    """资源页、整理页、明言AI 导入都走 `import_paths`：落地之后对得上恰好一个项目就挂上，汇总里说一句。"""
    conn, tmp = env
    oid, _ = order_ops.create_order(conn, customer=CUSTOMER, project_name="ZQWL-BLT509 20251021")
    f = _takeoff(tmp / "pkgs" / "ZQWL-BLT509 2B#玻璃提料20251021" / "t.xlsx", "ZQWL-BLT509", [ROW_12])
    _results, said, _parsed = importer.import_paths(conn, [str(f)], order_id=oid)
    assert "挂进项目「某某未来城」" in said
    assert store.batch_of(conn, oid)[0].project == "zq"
    _results, said, _parsed = importer.import_paths(conn, [str(f)], order_id=oid)
    assert "挂进项目" not in said                       # 已经挂着的不再说
