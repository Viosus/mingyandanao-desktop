"""AI 收件箱 2026-10-14 那三条（用户原话）：

1. 「用户可以选择哪些需要查的项比较重要，于是缺少的时候需要在资源界面的标签上就标红」——级别（重要 / 必答 / 可不填）
   在「检查项」窗里按公司定（`custom_items.LevelItem`），重要的项算缺时卡片状态片标红（`service.LEVEL_IMPORTANT`）；
2. 「产品明细、尺寸现在只显示一单里面的某一个产品，应该是要全部产品都读出来，然后在 ai 收件箱里可以详细展开查看」——
   模型逐一交、读后记录按文件收成一条证据、页签那一行展开一行一行摆（`bll/inbox/products`），图纸清单由程序直读；
3. 「飞边、充气、以及各种加工选项很多时候都不是必查项目，这些默认是不会提醒没收到的，只有 ai 查看了图纸和文件后发现有
   相关加工要求才会读了然后写进收件箱里」——加工选项缺省可不填：不算缺、可推断的不催、控制项没提到下游不问。

库是临时 SQLite，零模型（读文件那几条用假模型）。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402

from bll.ai import availability, llm_client  # noqa: E402
from bll.ai.llm_client import ChatResult  # noqa: E402
from bll.auth import caps  # noqa: E402
from bll.auth.service import Identity  # noqa: E402
from bll.inbox import ai_read, checklist, custom_items, policy, products, service  # noqa: E402
from bll.inbox.checklist import INFERRED, MISSING, NOT_NEEDED, PENDING, RECEIVED  # noqa: E402
from bll.inbox.config import LEGACY_ITEMS, inbox_settings  # noqa: E402
from bll.knowledge.model import Page  # noqa: E402
from tests.inbox_builders import add_contract, add_file, add_material, add_order, item, new_db  # noqa: E402

#: 缺省可不填的（2026-10-14 起加工选项可不填；2026-10-21 起照《必查-从客户那来的信息》：小字的选项与两份表上都没有的几项。
#: 形状、磨边、钻铣是大字必查的，回到必答而且重要）
_OPTIONAL = ("mark", "heat_soak", "fly_edge", "gas", "sealant", "seal_depth", "spacer_color", "spacer_method",
             "adhesive_frame", "u_channel", "salesman", "invoice_info", "coating", "process")


@pytest.fixture(autouse=True)
def _fresh():
    policy.reset_cache()
    custom_items.reset()
    yield
    policy.reset_cache()
    custom_items.reset()


def _hollow(tmp_path, *, requirements="1、精磨四边\n2、铁架裸片\n3、客户自提", rows=None, notes=None, files=True):
    """一张中空单：合同 + 料单。加工要求里没提飞边、充气、封胶、胶深、均质。"""
    conn = new_db(tmp_path)
    oid = add_order(conn, contract_no="JX261014009", customer="某某门窗", project="某小区一期")
    if files:
        cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
        add_contract(conn, oid, cf, customer="某某门窗有限公司", order_date="2026.10.1", requirements=requirements)
        mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
        add_material(conn, oid, mf, rows or [("6钢+12A+6钢", 1200, 2400), ("6钢+12A+6钢", 900, 1500),
                                              ("8钢+1.52PVB+8钢", 800, 1600)], project="某小区一期", notes=notes)
    return conn, oid


def _evaluate(conn, oid, **kw):
    return service.evaluate(conn, oid, model_evidence=kw.pop("model_evidence", []), plant={}, **kw)


# ======================================================================= 模板

def test_template_levels():
    specs = {s.key: s for s in checklist.load_specs(inbox_settings())}
    for key in _OPTIONAL:
        assert specs[key].required is False, key
    for key in ("product_detail", "sizes", "temper", "laminated", "insulated", "shape", "edge", "cnc"):
        assert specs[key].important and specs[key].required, key
    # 跟着的图纸项照旧必答（父项答了「是（附图纸）」才问，那时图没来是真缺）
    for key in ("shape_drawing", "cnc_drawing", "fly_edge_drawing", "mark_drawing"):
        assert specs[key].required, key


def test_legacy_snapshot_differs_from_the_template_only_in_the_level():
    """`LEGACY_ITEMS` 是 2026-10-14 之前那几项的原样：和 2026-10-20 那份模板（`tests/fixtures/`）只差级别。"""
    import yaml

    frozen = Path(__file__).parent / "fixtures" / "inbox_template_20261020.yaml"
    tmpl = yaml.safe_load(frozen.read_text(encoding="utf-8"))["items"]
    for key, old in LEGACY_ITEMS.items():
        now = {k: v for k, v in tmpl[key].items() if k not in ("required", "important")}
        assert now == {k: v for k, v in old.items() if k != "required"}, key


def test_a_frozen_copy_of_the_old_template_does_not_override_the_new_defaults():
    """装机时抄出来的老清单（逐字是老模板）不许把加工选项盖回必答；人改过的（哪怕一个字）照人的来。"""
    from bll.inbox.config import _drop_legacy_items

    frozen = {"items": {k: dict(v) for k, v in LEGACY_ITEMS.items()}}
    frozen["items"]["gas"]["label"] = "充氩"          # 人改过这一项
    eff = inbox_settings(frozen)
    specs = {s.key: s for s in checklist.load_specs(eff)}
    assert specs["sealant"].required is False and specs["fly_edge"].required is False
    assert specs["gas"].required is True and specs["gas"].label == "充氩"
    assert specs["sizes"].important
    assert "sealant" not in _drop_legacy_items(frozen)["items"]


# ======================================================================= 3. 加工选项缺省可不填

def test_processing_options_are_not_missing_and_followers_are_not_asked(tmp_path):
    conn, oid = _hollow(tmp_path)
    res = _evaluate(conn, oid)
    for key in ("fly_edge", "sealant", "seal_depth", "heat_soak"):
        r = item(res, key)
        assert r.status in (MISSING, NOT_NEEDED) and not r.counts_as_missing, key
    fly = item(res, "fly_edge_drawing")
    assert fly.status == NOT_NEEDED and "没提到" in fly.note
    # 2026-10-21 起形状、钻铣是大字必查的：没提到就算缺（重要），它们的图等它们定下来
    for key in ("shape", "cnc"):
        assert item(res, key).counts_as_missing and item(res, key).spec.important, key
    assert item(res, "shape_drawing").status == PENDING
    # 没提均质就不推「否」（可不填的不催）
    assert not [e for e in item(res, "heat_soak").evidences if e.kind == INFERRED]
    # 12A → 不充气照旧推（那是读到了配置），摆在可推断里，但「待确认」不数它
    gas = item(res, "gas")
    assert gas.status == INFERRED and not gas.effective_required
    assert res.tally.to_confirm < res.tally.inferred
    chip, _level = res.chip()
    assert "充气" not in chip
    keys = [r.spec.key for r in res.items if r.counts_as_missing]
    assert not set(keys) & set(_OPTIONAL)


def test_a_processing_option_that_is_written_down_is_shown(tmp_path):
    conn, oid = _hollow(tmp_path, requirements="1、精磨四边\n2、飞边：否\n3、充氩气\n4、客户自提")
    res = _evaluate(conn, oid)
    assert item(res, "edge").status == RECEIVED and item(res, "edge").value == "精磨四边"
    assert item(res, "fly_edge").status == RECEIVED
    assert item(res, "gas").status in (RECEIVED, "conflict")      # 配置写 12A、文字写充氩气：照旧是冲突


def test_the_factory_line_no_longer_explains_unmentioned_shape_and_drilling():
    # 2026-10-15 用户「检查所有页面上的提醒文字，全删」：「异形 / 钻铣没提到，按不异形、不钻铣判的」删了
    assert not hasattr(service, "unasked_said")


def test_an_important_item_missing_turns_the_chip_red(tmp_path):
    conn, oid = _hollow(tmp_path, rows=[("6钢+12A+6钢", 1200, 2400), ("6钢+12A+6钢", None, None)])
    res = _evaluate(conn, oid)
    assert item(res, "sizes").counts_as_missing and res.tally.important_missing >= 1
    text, level = res.chip()
    assert text == f"缺 {res.tally.missing} 项" and level == service.LEVEL_IMPORTANT
    assert f"（重要 {res.tally.important_missing}）" in res.summary()
    follow = res.followup_text().splitlines()
    sizes = [ln for ln in follow if ". 尺寸" in ln]
    assert sizes and sizes[0].endswith("（重要）")
    # 重要的排在前面（编号接着往下数），必答的「是否有返利」在它们后面
    assert follow.index(sizes[0]) < follow.index(next(ln for ln in follow if "是否有返利" in ln))


def test_only_unimportant_items_missing_stays_yellow(tmp_path):
    """重要的都有了、只缺必答的（返利）：黄字。"""
    from bll.inbox.checklist import Evidence

    conn, oid = _hollow(tmp_path)
    given = [Evidence(k, v, source="下单资料") for k, v in (
        ("delivery_date", "2026-10-30"), ("contact_phone", "王总 13800000000"), ("raw_glass", "否"),
        ("price", "有"), ("shape", "否"), ("cnc", "否"), ("frit", "否"))]
    res = _evaluate(conn, oid, model_evidence=given)
    assert res.tally.missing and not res.tally.important_missing, [r.spec.key for r in res.items
                                                                   if r.counts_as_missing]
    assert res.chip() == (f"缺 {res.tally.missing} 项", service.LEVEL_MISSING)


def test_an_empty_folder_says_no_files_and_is_not_red(tmp_path):
    conn, oid = _hollow(tmp_path, files=False)
    res = _evaluate(conn, oid)
    assert res.tally.important_missing
    assert res.chip() == ("未上传文件", service.LEVEL_MISSING)


def test_the_card_paints_the_red_level():
    from ui.widgets.card_grid import CardDelegate

    # 2026-10-19 起是红字压淡红底（用户要的是「缺？项」的字色分红 / 黄 / 绿），不再是实心红底白字；整套字色锁在
    # tests/test_inbox_chip_colors.py
    assert CardDelegate._STATUS_COLORS[service.LEVEL_IMPORTANT] == ("state.error", "state.errorSoft", 255)


# ======================================================================= 级别（检查项窗那一层）

def _base() -> dict:
    return inbox_settings(company=False)


def _level_body(what="充气（gas）", level="必答", why="本厂中空一律问") -> str:
    return f"{custom_items.HEADER}\n调整：{what}\n级别：{level}\n理由：{why}"


def _page(body, pid, status="confirmed", slug="inbox-level-x") -> Page:
    p = Page(slug=slug, title="检查项级别", body=body, kind="rule", feature="inbox", layout="any",
             stage="global", owner="", status=status, source="db")
    p.db_id = pid
    p.id = f"rule:{pid}"
    return p


def test_level_body_round_trips_and_guards_never_items():
    lex = custom_items.lexicon(_base(), custom_items.Layer())
    obj, bad = custom_items.parse_body(_level_body(), lex)
    assert not bad and obj == custom_items.LevelItem(key="gas", level="必答", label="充气", reason="本厂中空一律问")
    again, bad = custom_items.parse_body(custom_items.format_level_body(obj, lex), lex)
    assert not bad and again == obj
    assert custom_items.slug_for(obj) == "inbox-level-gas"
    assert custom_items.title_for(obj) == "检查项级别：充气 必答"
    # 判不得的项不许改成可不填；改成重要可以
    obj, bad = custom_items.parse_body(_level_body("尺寸", "可不填"), lex)
    assert obj is None and "不许改成可不填" in bad[0]
    obj, bad = custom_items.parse_body(_level_body("尺寸", "重要"), lex)
    assert obj is not None and obj.key == "sizes"
    obj, bad = custom_items.parse_body(_level_body("充气", "很重要"), lex)
    assert obj is None and "只认" in bad[0]
    obj, bad = custom_items.parse_body(_level_body("没有这一项", "重要"), lex)
    assert obj is None and "没有" in bad[0]


def test_levels_are_applied_on_the_checklist_and_listed_in_the_window():
    base = _base()
    pages = [_page(_level_body("充气（gas）", "重要"), 3), _page(_level_body("封胶（sealant）", "必答"), 4),
             _page(_level_body("业务员姓名（salesman）", "可不填"), 5),
             _page(_level_body("飞边（fly_edge）", "重要"), 6, status="pending")]
    layer = custom_items.build_layer(pages, base)
    assert {lv.key: lv.level for lv in layer.levels} == {"gas": "重要", "sealant": "必答", "salesman": "可不填"}
    assert [lv.key for lv in layer.pending_levels] == ["fly_edge"]
    eff = custom_items.apply(base, layer)
    specs = {s.key: s for s in checklist.load_specs(eff)}
    assert specs["gas"].required and specs["gas"].important
    assert specs["sealant"].required and not specs["sealant"].important
    assert not specs["salesman"].required
    assert not specs["fly_edge"].required            # 待确认的不生效
    rows = {r.key: r for r in custom_items.rows_of(base, layer)}
    assert (rows["gas"].level, rows["gas"].status, rows["gas"].level_ref) == ("重要", custom_items.ST_LEVELED, "rule:3")
    assert rows["fly_edge"].status == custom_items.ST_LEVEL_PENDING and rows["fly_edge"].level == "可不填"
    assert rows["sizes"].level == "重要" and rows["sizes"].level_ref == ""


def test_a_level_on_an_own_item_and_old_clients_note(tmp_path):
    base = _base()
    item_body = "\n".join([custom_items.HEADER, "名字：付款方式", "类型：填空", "必答：否", "什么时候问：无", "理由：x"])
    pages = [_page(item_body, 7, slug="inbox-item"), _page(_level_body("付款方式（c7）", "重要"), 8)]
    layer = custom_items.build_layer(pages, base)
    eff = custom_items.apply(base, layer)
    spec = next(s for s in checklist.load_specs(eff) if s.key == "c7")
    assert spec.required and spec.important


@pytest.fixture
def as_user(monkeypatch):
    def use(username="czxx", membership="pro", granted=()):
        ident = Identity(username, membership, "cloud", "jxqc", caps=tuple(granted))
        monkeypatch.setattr(caps, "_identity", lambda ident_=None: ident_ if ident_ is not None else ident)
        monkeypatch.setattr("bll.knowledge.sources.current_owner_name", lambda: username)
        return ident
    return use


def test_save_levels_through_the_rules_center(tmp_path, as_user):
    """有「审核确认」的人定了当场生效，再定一次交一版改法（同一条），「恢复」撤掉回到缺省；收件箱跟着变。"""
    from bll.store import db

    conn = db.connect(tmp_path / "levels.db")
    try:
        oid = add_order(conn, contract_no="JX261014010", customer="某某门窗", project="某小区")
        mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
        add_material(conn, oid, mf, [("6钢+12A+6钢", 1200, 2400)])
        cf = add_file(conn, oid, "合同.xls", doc_kind="contract")
        add_contract(conn, oid, cf, requirements="1、精磨四边")
        as_user("czlq", "pro", (caps.KB_REVIEW,))
        done, said = custom_items.save_levels(conn, [("sealant", ""), ("gas", "")], "重要", reason="要问")
        assert done == 2, said
        base, layer = custom_items.read_state(conn)
        rows = {r.key: r for r in custom_items.rows_of(base, layer)}
        assert rows["sealant"].level == "重要" and rows["sealant"].status == custom_items.ST_LEVELED
        res = service.evaluate(conn, oid, model_evidence=[], plant={})
        assert item(res, "sealant").counts_as_missing and res.chip()[1] == service.LEVEL_IMPORTANT
        # 再定一次：同一条交改法，不另起一条
        done, said = custom_items.save_levels(conn, [("sealant", rows["sealant"].level_ref)], "必答")
        assert done == 1, said
        base, layer = custom_items.read_state(conn)
        assert [(lv.key, lv.level) for lv in layer.levels if lv.key == "sealant"] == [("sealant", "必答")]
        n = conn.execute("SELECT COUNT(*) FROM rules WHERE slug LIKE 'inbox-level-sealant%'").fetchone()[0]
        assert n == 1
        # 判不得的项不许可不填
        done, said = custom_items.save_levels(conn, [("sizes", "")], "可不填")
        assert done == 0 and "不许改成可不填" in said
        # 恢复（撤掉那一条要「维护 AI 规则」）
        as_user("czadmin", "admin", ())
        rows = {r.key: r for r in custom_items.rows_of(*custom_items.read_state(conn))}
        custom_items.withdraw(conn, [rows["sealant"].level_ref, rows["gas"].level_ref])
        base, layer = custom_items.read_state(conn)
        rows = {r.key: r for r in custom_items.rows_of(base, layer)}
        assert rows["sealant"].level == "可不填" and rows["sealant"].status == custom_items.ST_ON
    finally:
        conn.close()


# ======================================================================= 2. 产品明细与尺寸

def test_products_from_the_material_list_group_and_count(tmp_path):
    conn, oid = _hollow(tmp_path)
    res = _evaluate(conn, oid)
    rows = products.sized(res.products)
    assert len(rows) == 3 and rows[0].no == "BL-1" and (rows[0].width, rows[0].height, rows[0].qty) == ("1200", "2400", "1")
    prods = products.products(res.products)
    assert [(p.name, p.lines, p.qty) for p in prods if p.source.startswith("料单")] == [
        ("6钢+12A+6钢", 2, 2.0), ("8钢+1.52PVB+8钢", 1, 1.0)]
    assert products.product_cells(prods[0]) == ("6钢+12A+6钢", "2 行 · 2 片", "料单《料单.xls》")
    assert products.size_cells(1, rows[0]) == ("BL-1", "1200 × 2400 · 1 片 · 6钢+12A+6钢", "料单《料单.xls》")
    assert products.summary(res.products) == "2 种产品，3 行，共 3 片"


def test_contract_tiers_are_listed_without_price(tmp_path):
    conn, oid = _hollow(tmp_path)
    tiers = [{"product_config": "6钢+12A+6钢", "size_tier": "4米以内具体尺寸见料单", "area_m2": 8.64,
              "unit_price": 370, "amount": 3196.8}]
    conn.execute("UPDATE contracts SET price_rows_json = ? WHERE order_id = ?",
                 (json.dumps(tiers, ensure_ascii=False), oid))
    conn.commit()
    res = _evaluate(conn, oid)
    tier = [p for p in products.products(res.products) if p.tiers]
    assert len(tier) == 1 and tier[0].tiers == ["4米以内具体尺寸见料单 8.64㎡"]
    shown = " ".join(" ".join(products.product_cells(p)) for p in products.products(res.products))
    assert "370" not in shown and "3196" not in shown


def test_split_size_reads_width_height_and_quantity():
    assert products.split_size("1200×800") == ("1200", "800", "", "")
    assert products.split_size("BL-1 1200*800*2") == ("1200", "800", "2", "BL-1")
    assert products.split_size("1200 X 800 3片") == ("1200", "800", "3", "")
    assert products.split_size("宽1200 高800")[:2] == ("", "")
    assert products.split_size("1200" + chr(0x2715) + "800")[:2] == ("1200", "800")     # 叉形乘号（正则里写成转义）


def test_a_quantity_with_its_measure_word_keeps_only_the_number():
    """真模型交的数量带量词（「4片」「2块」）：页签上原先写成「4片 片」、片数也加不起来。"""
    rows = products.from_items([{"key": "sizes", "value": "1500×2100", "qty": "4片", "name": "A"},
                                {"key": "sizes", "value": "900×600", "qty": "2块", "name": "A"}], source="x")
    assert [p.qty for p in rows] == ["4", "2"]
    assert products.products(rows)[0].qty == 6
    assert products.size_cells(1, rows[0])[1] == "1500 × 2100 · 4 片 · A"


def _facts(items, **kw):
    return ai_read.FileFacts(items=items, ok=True, **kw)


def test_model_rows_become_one_evidence_per_file_and_all_rows_are_kept():
    items = [{"key": "product_detail", "value": "6+12A+6钢化中空", "quote": "6+12A+6钢化中空"},
             {"key": "product_detail", "value": "8+1.52PVB+8钢化夹胶", "quote": "8+1.52PVB+8钢化夹胶"},
             {"key": "sizes", "value": "1200×800", "qty": "2", "no": "C1", "quote": "C1 1200×800 2"},
             {"key": "sizes", "value": "900×600", "qty": "1", "no": "C2", "quote": "C2 900×600 1"},
             {"key": "sizes", "value": "宽1500 高700", "quote": "宽1500 高700"}]
    evs = ai_read._product_evidence(items, file_id=9, how=dict(source="《下单资料.docx》（AI 读）"))  # noqa: SLF001
    got = {e.key: e.value for e in evs}
    assert got == {"product_detail": "2 种产品", "sizes": "3 行尺寸"}
    rows = products.from_fact_rows([({"id": 9}, _facts(items), "下单资料.docx", False)])
    sized = products.sized(rows)
    assert [(p.no, p.width, p.height, p.qty) for p in sized] == [("C1", "1200", "800", "2"),
                                                                  ("C2", "900", "600", "1"), ("", "", "", "")]
    assert products.size_cells(3, sized[2])[1] == "宽1500 高700"
    assert [p.name for p in products.products(rows)] == ["6+12A+6钢化中空", "8+1.52PVB+8钢化夹胶", ""]


def test_a_single_old_record_keeps_its_value():
    evs = ai_read._product_evidence([{"key": "product_detail", "value": "钢化中空", "quote": "钢化中空"},  # noqa: SLF001
                                     {"key": "sizes", "value": "1200×800", "quote": "1200×800"}],
                                    file_id=1, how={})
    assert [(e.key, e.value) for e in evs] == [("product_detail", "钢化中空"), ("sizes", "1200×800")]


def test_gate_checks_the_extra_cells_of_a_size_row():
    specs = checklist.load_specs(inbox_settings())
    text = "编号 C1 1200×800 2 片 6+12A+6"
    kept, dropped = ai_read.gate([
        {"key": "sizes", "value": "1200×800", "qty": "2", "no": "C1", "name": "6+12A+6", "quote": text},
        {"key": "sizes", "value": "1200×800", "qty": "5", "quote": text},
        {"key": "sizes", "value": "1200×800", "no": "C9", "quote": text},
        {"key": "product_detail", "value": "6+12A+6", "qty": "2", "quote": text}], text, specs)
    assert kept[0] == {"key": "sizes", "value": "1200×800", "quote": text, "qty": "2", "no": "C1", "name": "6+12A+6"}
    assert len(kept) == 2 and "qty" not in kept[1]                       # 别的项不带这几格
    assert any("数量「5」" in d for d in dropped) and any("编号「C9」" in d for d in dropped)


def test_a_size_row_may_take_its_product_from_the_group_line_above():
    """2026-10-15 真模型跑出来的：产品名写在分组那一行（「1、6钢化+12Ar+6Low-E钢化中空，C1 …」），尺寸行里没有。
    产品名在整段原文里就收；原文里根本没有的产品名照旧整条不要。"""
    specs = checklist.load_specs(inbox_settings())
    text = "王经理：1、6钢化+12Ar+6Low-E钢化中空\nC1 1500×2100 4片\nC2 1200×1800 6片"
    kept, dropped = ai_read.gate([
        {"key": "sizes", "value": "1500×2100", "qty": "4", "no": "C1", "name": "6钢化+12Ar+6Low-E钢化中空",
         "quote": "C1 1500×2100 4片"},
        {"key": "sizes", "value": "1200×1800", "qty": "6", "no": "C2", "name": "8超白钢化", "quote": "C2 1200×1800 6片"}],
        text, specs)
    assert [k["no"] for k in kept] == ["C1"] and kept[0]["name"] == "6钢化+12Ar+6Low-E钢化中空"
    assert dropped == ["尺寸「1200×1800」：产品「8超白钢化」原文里没有"]


def test_drawing_list_is_read_by_the_program_round_trip():
    """图纸正文里那张清单（`drawing_sheets.digest_lines` 写的）程序照原样读回来——两边的表头对不上当场红。"""
    from bll.dwg.pieces import Piece, PieceIndex
    from bll.formats.drawing_sheets import digest_lines

    idx = PieceIndex(pieces=[Piece(glass_no="BL-1", qty=2, width=1200.0, height=2400.0, config="6+12A+6"),
                             Piece(glass_no="BL-2", qty=1, width=None, height=None, config="")],
                     labels_only=[Piece(glass_no="BL-9", qty=1)], note="整理出 2 种")
    text = "\n".join(digest_lines(SimpleNamespace(pieces=idx, sheets=None))) + "\n\n【图上的文字】\n说明"
    got = ai_read.drawing_items(text)
    assert [(g["no"], g["value"], g.get("qty"), g.get("name")) for g in got] == [
        ("BL-1", "1200×2400", "2", "6+12A+6"), ("BL-2", "", "1", None), ("BL-9", "", "1", None)]
    assert all(g["program"] for g in got)
    assert ai_read.drawing_items("没有清单的正文") == []


class _FakeModel:
    def __init__(self, items):
        self.items = items
        self.prompts: list[str] = []

    def __call__(self, messages, **kw):
        self.prompts.append(messages[-1]["content"])
        return ChatResult(content=json.dumps({"items": self.items}, ensure_ascii=False), finish_reason="stop")


def test_a_drawing_with_a_list_is_not_copied_back_by_the_model(tmp_path, monkeypatch):
    text = ("【模块从图上读出的玻璃清单（未经核对）】\n整理出 1 种\n"
            "玻璃编号 | 数量 | 宽 | 高 | 玻璃配置 | 加工图号 | 备注 | 在哪几张小图上 | 要注意的\n"
            "BL-1 | 2 | 1200 | 2400 | 6+12A+6 | - | - | - | -\n\n【图上的文字】\n均质处理")
    monkeypatch.setattr(ai_read, "_source_full", lambda *a, **k: (text, False, "", False, ai_read.ORIGIN_DRAWING, ""))
    fake = _FakeModel([{"key": "heat_soak", "value": "是", "quote": "均质处理"},
                       {"key": "sizes", "value": "1200×2400", "quote": "BL-1 | 2 | 1200 | 2400"}])   # 照样交回来的不要
    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    specs = checklist.load_specs(inbox_settings())
    data = SimpleNamespace(files=[], contracts=[], lists=[], sheets=[], lines=[], task_lines=[])
    facts = ai_read.read_one(None, data, {"id": 1}, specs, inbox_settings())
    assert facts.ok
    keys = [it["key"] for it in facts.items]
    assert keys.count("sizes") == 1 and "heat_soak" in keys and not facts.dropped
    assert "- sizes｜" not in fake.prompts[0] and "- product_detail｜" not in fake.prompts[0]
    facts.origin = ai_read.ORIGIN_DRAWING
    got = {e.key: e for e in ai_read._product_evidence(  # noqa: SLF001
        [it for it in facts.items if it.get("program")], file_id=1,
        how=dict(kind=INFERRED, source="《图.dxf》"))}
    assert got["product_detail"].value == "6+12A+6" and got["sizes"].kind == INFERRED


def test_the_products_rule_goes_only_when_the_two_items_are_asked():
    """2026-10-15 真模型：图纸那份不问这两项，提示词里却留着「要全部交出来」，flash 照样把 73 行清单抄回来。
    （那一条现在是第 10 条；第 9 条「加工要求原句」不在记号里，两种都交。）"""
    specs = checklist.load_specs(inbox_settings())
    full = ai_read._prompt("原文", specs, inbox_settings())  # noqa: SLF001
    assert "要**全部**交出来" in full and "qty" in full
    rest = [s for s in specs if s.key not in ("product_detail", "sizes")]
    bare = ai_read._prompt("原文", rest, inbox_settings())  # noqa: SLF001
    assert "全部**交出来" not in bare and "\"qty\"" not in bare
    for text in (full, bare):
        assert ai_read.PRODUCTS_OPEN not in text and ai_read.PRODUCTS_CLOSE not in text
    assert "8. 清单里写了「怎么认」" in bare                       # 前后的规矩一条不少
    assert all("9. 原文里说加工方式" in text and "requirements" in text for text in (full, bare))


def test_a_long_product_name_may_bring_a_long_quote():
    """2026-10-15 真模型：冠鲁回传合同扫描件上一种三玻两腔夹胶配置 70 多字，80 字一刀切丢了一半产品。整篇照旧当不了片段。"""
    specs = checklist.load_specs(inbox_settings())
    name = "8mm超白钢化+1.9PVB(透明)+8mm超白双银Low-E钢化+18Ar(结)+12mm超白Low-E钢化+18Ar(结)+12mm超白钢化"
    line = f"1 {name}【无飞边】 6米以内具体尺寸见料单"
    text = line + "\n" + "其他条款" * 60
    kept, dropped = ai_read.gate([{"key": "product_detail", "value": name, "quote": line},
                                  {"key": "product_detail", "value": "8mm超白钢化", "quote": text[:300]}], text, specs)
    assert [k["value"] for k in kept] == [name]
    assert len(dropped) == 1 and "太长" in dropped[0]


# ======================================================================= AI 读到的产品配置也拆（2026-10-15 用户「要补」）

_CFG_A = "10mm超白双银Low-E钢化+16Ar(结)+10mm超白Low-E钢化+16Ar(结)+10mm超白钢化"
_CFG_B = "6钢化+12A+6钢化"


def _order_read_by_ai(tmp_path, items, *, transcribed=False, with_list=False):
    """一单：一份没解析过的下单资料（txt），读后记录直接存好（不调模型）。`with_list` = 另有一份料单。"""
    from bll.inbox import facts_store

    conn = new_db(tmp_path)
    oid = add_order(conn, contract_no="JX261015001", customer="某某门窗", project="某小区")
    fid = add_file(conn, oid, "下单资料.txt", kind="txt")
    if with_list:
        mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
        add_material(conn, oid, mf, [("8钢+1.52PVB+8钢", 800, 1600)])
    row = conn.execute("SELECT * FROM files WHERE id = ?", (fid,)).fetchone()
    facts = ai_read.FileFacts(items=items, ok=True, transcribed=transcribed, rev=ai_read.READER_REV)
    assert facts_store.put(conn, ai_read.fact_key(dict(row)), facts.to_dict(), model="test", spec_version=1)
    return conn, oid


def test_product_configs_read_by_ai_are_split_like_the_material_list(tmp_path):
    items = [{"key": "product_detail", "value": _CFG_A, "quote": _CFG_A},
             {"key": "sizes", "value": "1200×800", "qty": "2", "name": _CFG_B, "quote": "1200×800 2"},
             {"key": "process", "value": "中空", "quote": "中空"}]        # 文字里那一句「中空」：有配置可拆时不用
    conn, oid = _order_read_by_ai(tmp_path, items)
    res = service.evaluate(conn, oid, plant={})
    proc = item(res, "process")
    assert proc.status == RECEIVED and set(proc.values) == {"中空"}
    assert all("产品配置" in e.source for e in proc.evidences)          # 文字那一句被配置盖过，不比冲突
    gas = item(res, "gas")
    # A 充氩、B 写 12A 不带 R（按标准推不充）：两种玻璃各是各的，不是冲突（同料单按配置分组那条口径）
    assert gas.status == RECEIVED and {e.scope for e in gas.evidences} == {_CFG_A, _CFG_B}
    assert item(res, "spacer").status == RECEIVED
    coat = item(res, "coating")
    assert coat.status == "partial" and any("双银Low-E" in e.value for e in coat.evidences)   # 膜系号、膜面没写
    assert not item(res, "process").counts_as_missing


def test_a_coating_sentence_with_series_and_surface_fills_both_and_is_no_conflict(tmp_path):
    """2026-10-15 真模型（冠鲁回传合同扫描件）：「膜系、膜面」那一格交的是一整句膜系号与膜面，里面有「银」字，
    原先按膜的种类认、跟配置拆出来的「双银Low-E」比成了冲突。现在按它说的认：膜系号、膜面两样都补上。"""
    said = "双银膜系为XDTN0080，单银膜系为XETN0080，双银膜面在室外看第二面，单银膜面在室外看第四面"
    assert ai_read.coating_aspects(said) == ["series", "surface"]
    assert ai_read.aspect_of("coating", "双银Low-E") == "coat" and ai_read.aspect_of("coating", "XETN0080") == "series"
    conn, oid = _order_read_by_ai(tmp_path, [{"key": "product_detail", "value": _CFG_A, "quote": _CFG_A},
                                             {"key": "coating", "value": said, "quote": said}])
    coat = item(service.evaluate(conn, oid, plant={}), "coating")
    assert coat.status == RECEIVED, (coat.status, coat.note)


def test_rules_by_configuration_also_run_on_configs_read_by_ai(tmp_path):
    """只有 B（12A、没镀膜）：照料单那样推「不充气」「无镀膜」，出处写读的是哪份文件。"""
    conn, oid = _order_read_by_ai(tmp_path, [{"key": "product_detail", "value": _CFG_B, "quote": _CFG_B}])
    res = service.evaluate(conn, oid, plant={})
    gas, coat = item(res, "gas"), item(res, "coating")
    assert gas.status == INFERRED and gas.value.startswith("否") and "下单资料.txt" in gas.evidences[0].source
    assert coat.status == INFERRED and coat.value.startswith("无镀膜")


def test_scanned_configs_only_count_as_inferred(tmp_path):
    conn, oid = _order_read_by_ai(tmp_path, [{"key": "product_detail", "value": _CFG_A, "quote": _CFG_A}],
                                  transcribed=True)
    res = service.evaluate(conn, oid, plant={})
    proc = item(res, "process")
    # 只算可推断（判据不动）；2026-10-15 起依据格不再写「扫描件 / 图片由模型抄录，需对着原件核对」
    assert proc.status == INFERRED and all(e.kind == INFERRED and not e.rule for e in proc.evidences)
    assert all("AI" not in e.source for e in proc.evidences)


def test_a_material_list_wins_over_configs_read_by_ai(tmp_path):
    conn, oid = _order_read_by_ai(tmp_path, [{"key": "product_detail", "value": _CFG_A, "quote": _CFG_A}],
                                  with_list=True)
    res = service.evaluate(conn, oid, plant={})
    proc = item(res, "process")
    assert proc.values == ("夹层",) and all(e.source == "料单 · 玻璃配置" for e in proc.evidences)
    assert not [e for e in item(res, "gas").evidences if "产品配置" in e.source]


def test_names_that_are_not_glass_configs_add_nothing(tmp_path):
    conn, oid = _order_read_by_ai(tmp_path, [{"key": "product_detail", "value": "钢化玻璃", "quote": "钢化玻璃"},
                                             {"key": "product_detail", "value": "付款方式", "quote": "付款方式"}])
    res = service.evaluate(conn, oid, plant={})
    proc = item(res, "process")
    assert proc.status == MISSING and not proc.evidences                  # 读不出的不记成「没收齐」
    assert item(res, "product_detail").value == "2 种产品"


def test_old_records_with_product_rows_are_read_again():
    got = {"ok": True, "rev": 2, "items": [{"key": "sizes", "value": "1200×800", "quote": "1200×800"}]}
    assert ai_read.stale(got, {"src_path": "下单资料.docx"}, inbox_settings()) == ai_read.STALE_REV
    assert ai_read.stale(dict(got, rev=ai_read.READER_REV), {"src_path": "x.xls"}, inbox_settings(), parsed=True) == ""
    plain = {"ok": True, "rev": 2, "items": [{"key": "rebate", "value": "否", "quote": "无返利"}]}
    # 2026-10-21 起（READER_REV 4）读成了的老记录不分有没有产品行都再读一遍：清单新问了几项
    assert ai_read.stale(plain, {"src_path": "下单资料.docx"}, inbox_settings()) == ai_read.STALE_REV
    drawing = {"ok": True, "rev": 2, "origin": ai_read.ORIGIN_DRAWING, "items": []}
    assert ai_read.stale(drawing, {"src_path": "图.dxf"}, inbox_settings()) == ai_read.STALE_REV
    fresh = dict(got, rev=ai_read.READER_REV)
    assert ai_read.stale(fresh, {"src_path": "下单资料.docx"}, inbox_settings()) == ""


def test_the_logic_version_moved():
    assert service.LOGIC_VERSION >= 6
