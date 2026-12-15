"""行业术语库（`bll/terms/library.py`，2026-12-05）。

用户：「现在归一词典根本没有在用，考虑将其做成一个行业通用的术语对应库……以及现在根本不知道归一词典有没有在各大功能
里面投入使用。」拍板：随程序发 + 公司库叠加；四处都接（读原件时交给 AI、审单认代号、程序把代号写成全称、核对逐片比配置）。

本文件锁住：
1. 随程序发的那一份读得出、只写每家厂都一样的东西；
2. 「哪家的写法」只在认得出原件是那家的时候才用——只提了一句别家的膜系号，不许拿别家的短代号去读整份单据；
3. 公司库那一层：同一条以公司的为准、待确认的不算数、「哪家的写法」写在原词那一格里（零 DDL）；
4. 四处接线各有一条：核对的词表与逐片比玻璃、给模型的对照、审单读配置、整理写产品名称。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.terms import library as terms  # noqa: E402
from tests.every_row import every_row

XINYI_DOC = "信义 外协产品加工单\n厚度 15Y0(CH)GM(XD68118-00-T)_J"


def _lib(rows=()):
    shipped, scopes = terms._shipped()  # noqa: SLF001
    company = [t for t in (terms.term_of_row(r) for r in rows) if t is not None]
    return terms.Library(list(shipped) + company, scopes)


def _row(rid, dict_type, variant, standard, status="confirmed"):
    return {"id": rid, "dict_type": dict_type, "variant": variant, "standard": standard, "status": status}


# ---------------------------------------------------------------- 随程序发的那一份

def test_the_shipped_file_loads_and_has_both_layers() -> None:
    lib = _lib()
    assert len(lib.terms) > 100
    # 旗滨只带产品结构代号的写法规则（录进 ERP 用，2026-12-08），一条术语都没有
    assert [s.name for s in lib.scopes.values()] == ["旗滨", "信义"]
    assert lib.scopes["旗滨"].structure == "qibin" and not any(t.scope == "旗滨" for t in lib.terms)
    kinds = {t.kind for t in lib.terms if not t.scope}
    assert {"钢化程度", "玻璃颜色", "镀膜", "胶片"} <= kinds
    assert all(t.source == terms.SHIPPED for t in lib.terms)


def test_the_shipped_file_names_no_particular_factory() -> None:
    """随包只写每家厂都一样的；一家厂自己的膜系号放它自己的公司库（2026-09-28 那条边界）。"""
    text = (ROOT / "config" / "terms.example.yaml").read_text(encoding="utf-8")
    for word in ("锦绣前程", "QCE", "QDE", "JXBG"):
        assert word not in text, word


# ---------------------------------------------------------------- 哪家的写法

def test_a_scope_is_on_only_when_the_document_is_that_companys() -> None:
    lib = _lib()
    assert lib.active(XINYI_DOC) == frozenset({"信义"})
    assert lib.active("信义原片 6C+12A+6C") == frozenset(), "只提了牌子，不是那家的单据"
    assert "「CH」：超白（信义的写法）" in lib.note_for(XINYI_DOC)
    assert lib.note_for("客户订单 6CH+12A+6CH 钢化") == "", "认不出是哪家的写法：一个字不发"


def test_xinyi_g_is_tempered_only_on_its_own_and_only_on_xinyi_documents() -> None:
    """2026-12-06 用户：信义外协单上「(CH)」暂定超白，G 是钢化（「一般G都是钢化，Y都是异形，起码旗滨是这样」）。
    只认单独一个 G：「GM」里的 M 没人说过意思，整段不动；「Y0」没认作异形（每一行都有；12-09 用户：「先不算异形」）。"""
    lib = _lib()
    doc = "信义 外协产品加工单\n厚度 15Y0(CH)G_J\n厚度 15Y0(CH)GM(XD68118-00-T)_J\n图号 BJG12"
    assert lib.expand_config("15Y0(CH)G_J", doc) == "15Y0(超白)钢化_J"
    assert lib.expand_config("15Y0(CH)GM(XD68118-00-T)_J", doc) == "15Y0(超白)GM(XD68118-00-T)_J"
    assert lib.expand_config("6G+12A+6G", "客户订单 6G+12A+6G") == "6G+12A+6G", "不是信义的单据：不动"
    note = lib.note_for(doc)
    assert "「G」：钢化（信义的写法）" in note
    assert "Y0" not in note and "BJG12" not in note and "异形" not in note


def test_a_unique_code_is_known_anywhere_but_does_not_switch_the_whole_document() -> None:
    """只提了一句别家的膜系号：那个号本身照认；这家的短代号只在同一串配置里才认。"""
    lib = _lib()
    doc = "膜系用 XETN0080\n产品 6C+12A+6C"
    assert "「XETN0080」：单银Low-E 的一种（信义的写法）" in lib.note_for(doc)
    assert lib.expand_config("6C+12A+6C", doc) == "6C+12A+6C", "这份单据的 C 多半是本厂自己的写法"
    assert lib.config_words(doc, "6C+12A+6C") == []
    # 同一串里出现了那家独有的代号：这一串就是那家的写法
    assert lib.expand_config("6CH   XETN0080-T#2+12A+6CH") == "6超白单银Low-E#2+12A+6超白"
    assert lib.expand_config("6XDTN0180-T#2+12A+6C") == "6双银Low-E#2+12A+6白玻"


def test_codes_need_boundaries() -> None:
    lib = _lib()
    assert lib.expand_config("6XETN00801+12A+6") == "6XETN00801+12A+6", "更长的一串不是这个号"
    assert lib.expand_config("6AXETN0080+12A+6") == "6AXETN0080+12A+6", "前面挨着字母的不是这个号"
    assert lib.spell_coats("8XETN0080-T钢化") == "8单银Low-E钢化"
    assert lib.spell_coats("8mm超白(XDTN0080)钢化") == "8mm超白双银Low-E钢化"
    assert lib.spell_coats("8mm超白(XD68118-00-T)钢化") == "8mm超白(XD68118-00-T)钢化", "没登记的号不猜"


# ---------------------------------------------------------------- 公司库那一层

def test_variant_cell_carries_scope_and_position() -> None:
    assert terms.encode_variant("CH", "信义", True) == "〈厚〉CH〔信义〕"
    assert terms.decode_variant("〈厚〉CH〔信义〕") == ("CH", "信义", True)
    assert terms.decode_variant("精磨") == ("精磨", "", False)
    assert terms.encode_variant("精磨") == "精磨"


def test_company_rows_join_and_override_the_shipped_ones() -> None:
    rows = [_row(1, "is_a", "QDE11-58", "双银Low-E"),
            _row(2, "玻璃颜色", terms.encode_variant("Y0", "信义"), "优质浮法"),
            _row(3, "镀膜", "低辐射", "低辐射镀膜玻璃"),                 # 顶掉随程序发的「低辐射 → Low-E」
            _row(4, "玻璃颜色", terms.encode_variant("C", "", True), "超白", "pending")]
    lib = _lib(rows)
    syn, is_a = lib.maps()
    assert is_a["QDE11-58"] == ["双银Low-E"]
    assert syn["低辐射"] == "低辐射镀膜玻璃"
    assert "Y0" not in syn, "带「哪家的写法」的短代号不进核对的词表（词表不知道眼前是哪家的单据）"
    assert lib.expand_config("8QDE11-58(T)半钢弯钢+12A+8C") == "8双银Low-E(T)半钢弯钢+12A+8C", "待确认的 C 不算数"
    assert "「QDE11-58」：双银Low-E 的一种" in lib.note_for("膜系 QDE11-58")
    assert "「Y0」：优质浮法（信义的写法）" in lib.note_for(XINYI_DOC)
    assert "Y0" not in lib.note_for("本厂料单 15Y0 钢化")


def test_listing_puts_company_rows_first_and_hides_overridden_shipped_ones() -> None:
    rows = [_row(7, "镀膜", "低辐射", "低辐射镀膜玻璃"), _row(8, "玻璃颜色", "〈厚〉Y0〔信义〕", "优质浮法", "pending")]
    listed = terms.listing(rows)
    assert [r["id"] for r in listed[:2]] == [7, 8]
    assert listed[1] == {"id": 8, "kind": "玻璃颜色", "scope": "信义", "term": "〈厚〉Y0", "standard": "优质浮法",
                         "status": "pending", "source": "company"}
    rest = listed[2:]
    assert rest and all(r["id"] == 0 and r["status"] == "shipped" for r in rest)
    assert not [r for r in rest if r["term"] == "低辐射" and not r["scope"]], "公司库里已确认的同一条顶掉随程序发的"
    assert any(r["term"] == "XDTN0080" and r["scope"] == "信义" and r["standard"] == "双银Low-E 的一种" for r in rest)


def test_the_company_layer_reaches_code_paths_without_a_connection(tmp_path) -> None:
    """公司库的词条写完就刷进本机快照；转格式、审单读文件那几条路不连库，读的是快照。"""
    from bll.store import db, normalize_dict

    conn = db.connect(str(tmp_path / "t.db"))
    try:
        ok, said = normalize_dict.add(conn, "上下位", "QDE11-58", "双银Low-E")
        assert ok and said == "已添加：「QDE11-58」是「双银Low-E」的一种。"
        assert conn.execute("SELECT dict_type, variant FROM normalize_dict").fetchone()[:] == ("is_a", "QDE11-58")
        ok, _ = normalize_dict.add(conn, "玻璃颜色", "Y0", "优质浮法", scope="信义")
        assert ok
        assert conn.execute("SELECT variant FROM normalize_dict WHERE standard='优质浮法'").fetchone()[0] == "Y0〔信义〕"
        assert terms.expand_config("8QDE11-58+12A+8") == "8双银Low-E+12A+8"
        assert "Y0" in terms.note_for(XINYI_DOC)
        rid = conn.execute("SELECT id FROM normalize_dict WHERE variant='QDE11-58'").fetchone()[0]
        normalize_dict.delete(conn, [rid])
        assert terms.expand_config("8QDE11-58+12A+8") == "8QDE11-58+12A+8", "删掉之后快照跟着刷"
    finally:
        conn.close()


# ---------------------------------------------------------------- 四处接线

def test_check_compares_glass_by_structure_not_by_spelling() -> None:
    from bll.check import glass_diff as g

    def diff(a, b):
        return g.differences(g.read(a), g.read(b))

    assert diff("8超白钢化+12A+8超白钢化", "8mm超白钢化+12A+8mm超白钢化") == []
    assert diff("6CH XETN0080-T#2+12A+6CH", "6mm超白单银Low-E+12A+6mm超白") == []
    assert diff("6CH XETN0080-T#2+12A+6CH", "6mm白玻双银Low-E+12A+6mm超白") == ["第 1 片 单银 对 双银",
                                                                             "第 1 片 超白 对 白玻"]
    assert diff("8超白钢化+12A+8超白钢化", "10mm超白钢化+12Ar+8mm超白半钢化") == [
        "第 1 片厚度 8 对 10", "第 2 片 钢化 对 半钢化", "第 1 个中空层 没写充氩 对 充氩"]
    assert diff("6Low-E+12A+6", "6双银Low-E+12A+6") == [], "一边笼统一边具体不算不一样"
    assert diff("读不出的东西", "8+12A+8") is None


def test_the_glass_rule_runs_between_boxes_and_counts_what_it_compared() -> None:
    from bll.check import glass_diff
    from bll.check.cross_box import _PAIR_RULE_IDS, RULE_IDS, BoxIndex, Piece, _glass_diff

    assert glass_diff.RULE_ID in RULE_IDS and glass_diff.RULE_ID in _PAIR_RULE_IDS

    def box(label, configs):
        idx = BoxIndex(label=label)
        for no, cfg in configs.items():
            idx.pieces[no] = [Piece(glass_no=no, config=cfg, where=f"{label}/{no}")]
        return idx

    a = box("核对框 1", {"A1": "8超白钢化+12A+8超白钢化", "A2": "6CH XETN0080-T#2+12A+6CH", "A3": "一段读不出的字"})
    b = box("核对框 2", {"A1": "8mm超白钢化+12A+8mm超白钢化", "A2": "6mm超白双银Low-E+12A+6mm超白", "A3": "8+12A+8"})
    pocket: dict = {}
    found = _glass_diff(a, b, {}, pocket)
    assert [f.item for f in found] == ["A2"]
    assert found[0].severity == "warning" and "单银 对 双银" in found[0].message
    assert pocket[glass_diff.RULE_ID]["compared"] == 2 and pocket[glass_diff.RULE_ID]["skipped"] == 1
    assert _glass_diff(a, b, {glass_diff.RULE_ID: {"enabled": False}}, {}) == []


def test_glass_rule_defaults_match_the_template() -> None:
    """升级机器的 check_rules.yaml 里没有这一段：代码层缺省要和模板同值。"""
    import yaml

    from bll.check import glass_diff

    cfg = yaml.safe_load((ROOT / "config" / "check_rules.example.yaml").read_text(encoding="utf-8"))
    assert cfg["rules"][glass_diff.RULE_ID] == glass_diff.DEFAULTS


def test_the_model_gets_the_note_only_when_a_code_is_in_the_text() -> None:
    from bll.knowledge.assemble import Context, assemble

    plain = assemble(Context(feature="format", text_probe="8超白钢化+12A+8超白钢化 2 片"), pages=[])
    assert plain.terms_text == "" and "术语对照" not in plain.text
    hit = assemble(Context(feature="format", text_probe="膜系 XDTN0080，8+12A+8"), pages=[])
    assert hit.terms_text.startswith(terms.NOTE_HEAD) and "「XDTN0080」：双银Low-E 的一种" in hit.text
    assert hit.chars == 0, "术语对照不占知识页的预算"


def test_the_inbox_prompt_gets_the_same_note() -> None:
    from bll.inbox import ai_read

    assert ai_read._format_notes("8超白钢化+12A+8超白钢化") == ""  # noqa: SLF001
    assert "「XETN0080」" in ai_read._format_notes("产品结构 6CH XETN0080-T#2+12A+6CH")  # noqa: SLF001


def test_the_inbox_reads_a_known_coating_code_as_its_coating() -> None:
    from bll.inbox import glass_spec

    spec = glass_spec.read("6CH XETN0080-T#2+12A+6CH")
    assert not spec.unreadable and len(spec.panes) == 2 and len(spec.spacers) == 1
    assert spec.panes[0].coat == "单银" and spec.panes[0].glass == "超白"
    assert spec.config == "6CH XETN0080-T#2+12A+6CH", "原样那一串照留（膜系号、膜面记号从它里面取）"
    plain = glass_spec.read("6超白钢化+12A+6超白钢化")
    assert not plain.unreadable and plain.panes[0].coat == ""


@every_row("config, want", [
    ("6CH XETN0080-T#2+12A+6CH", "6mm超白单银Low-E+12A+6mm超白"),
    ("8XDTN0080钢化+12A+8钢化", "8mm双银Low-E钢化+12A+8mm钢化"),
    ("8mm超白(XETB0070)钢化+1.52PVB+8mm超白钢化", "8mm超白单银Low-E钢化+1.52PVB+8mm超白钢化"),
    ("6C+12A+6C", "6C+12A+6C"),                                    # 认不出是哪家的写法：不动
    ("8QDE11-58(T)半钢弯钢+12A+8", "8mmLow-E(T)半钢弯钢+12A+8mm"),    # 术语库里没有的号：照旧只写 Low-E
    ("15Y0(CH)GM(XD54173-00-T)_J", "15Y0(CH)GM(XD54173-00-T)_J"),  # 整段都是代号的一片：一个字不动
])
def test_product_names_spell_known_codes_out(config, want) -> None:
    from bll.formats.sheet_facts import _defaults, _words_for, canonical_config

    context = "客户：某某幕墙\n玻璃：" + config
    defaults = _defaults(None, context)
    got, _notes = canonical_config(config, context, words=_words_for(defaults, config), spell=defaults.get("spell"))
    assert got == want


def test_without_the_document_text_product_names_are_written_as_before() -> None:
    from bll.formats.sheet_facts import _defaults, canonical_config

    assert "spell" not in _defaults(None) and "term_words" not in _defaults(None)
    assert canonical_config("8XDTN0080钢化+12A+8钢化", "")[0] == "8mmLow-E钢化+12A+8mm钢化"


def test_text_without_a_known_code_comes_back_byte_for_byte() -> None:
    """没有认得的代号时原串逐字交回——全角括号不许顺手变成半角（整理页拿它写产品名称，
    全套测试当场照出来过：「（Low-E双银）」被写成了「(Low-E双银)」）。认得的号外面那对全角括号照样一起拿掉。"""
    lib = _lib()
    plain = "8mm超白高透（Low-E双银）半钢化"
    assert lib.spell_coats(plain, "") == plain
    assert lib.spell_coats("8mm超白（XETB0070）钢化＋备注（样品）", "") == "8mm超白单银Low-E钢化＋备注（样品）"


def test_a_model_rewrite_keeps_the_silver_the_program_read_from_the_code() -> None:
    """术语库认得的膜系号由程序写成了几银：模型的改写里带着同一个「双银」，不当成它自己带进来的去掉。"""
    from bll.formats.sheet_facts import _defaults, apply_config_names

    context = "产品：8XDTN0080钢化+12A+8钢化 共 2 片"
    rows = [{"product_config": "8XDTN0080钢化+12A+8钢化"}]
    _changed, said = apply_config_names(
        rows, [{"原文": "8XDTN0080钢化+12A+8钢化", "写成": "8mm双银Low-E钢化+12A+8mm钢化"}],
        context=context, defaults=_defaults(None, context))
    assert rows[0]["product_config"] == "8mm双银Low-E钢化+12A+8mm钢化"
    assert not [s for s in said if "双银" in s and "去掉" in s]
