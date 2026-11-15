"""长规则拆小那一笔里写进程序的几样（2026-11-14 用户：「把建议的事情做了。定期和我确认哪些东西应该写死。
长规则拆小这个事情是一个大工程，现在该做了。」拍板写死的：产品名称里「/」写「+」与夹层外括号、产品名称里不写彩釉和膜系号、
本厂写法做成程序规则（厚度后面的「C」写「超白」、「黑色铝条」写「黑铝」）；加工要求里夹层那一行、打孔开夹那一行由程序写、
合同不编号做成程序规则、包装提货那一段从规则里删掉）。"""

from __future__ import annotations

import pytest

JX_WORDS = [
    ("rule:900", "config_word", {"find": "C", "replace": "超白", "where": "after_thickness"}),
    ("rule:901", "config_word", {"find": "黑色铝条", "replace": "黑铝", "where": "anywhere"}),
]
NO_NUMBERS = [("rule:902", "req_numbering", {"how": "none"})]


# ---------------------------------------------------------------- 产品名称：层分隔、外括号、彩釉、膜系号

@pytest.mark.parametrize("config, want", [
    # 「/」写「+」（原先照原样留着，随包规则却写着「程序已经照着做」）
    ("12mm超白(半钢)/3.04PVB/12mm超白(半钢)", "12mm超白(半钢)+3.04PVB+12mm超白(半钢)"),
    ("12mm超白 ／ 3.04PVB ／ 12mm超白", "12mm超白+3.04PVB+12mm超白"),
    # 括号里的「/」与不是层的「/」不动
    ("8mm超白(平钢/均质)+12A+8", "8mm超白(平钢/均质)+12A+8"),
    ("1.14PVB/SGP", "1.14PVB/SGP"),
    # 把夹层几片括在一起的括号去掉；「(结)」「(透明)」这种说明照留
    ("(6+1.52PVB+6)+12A+6", "6+1.52PVB+6+12A+6"),
    ("（6+1.52PVB(透明)+6）+12A(结)+6", "6+1.52PVB(透明)+6+12A(结)+6"),
    ("(6-1.52PVB-6)+12A+6", "6+1.52PVB+6+12A+6"),
])
def test_layer_text_writes_plus_and_unwraps_groups(config, want):
    from bll.formats.sheet_facts import layer_text

    assert layer_text(config) == want


def test_a_bracketed_laminate_gets_mm_on_every_pane():
    """原先「(6+1.52PVB+6)」整组当一片，只有括号外最后那一片补上了 mm（2026-11-14 拆规则时查出的毛病）。"""
    from bll.formats.sheet_facts import canonical_config

    got = canonical_config("(6+1.52PVB+6)+12A+6", temper="钢化", film_color="透明", glass_color="超白")[0]
    assert got == "6mm超白钢化+1.52PVB(透明)+6mm超白钢化+12A+6mm超白钢化"


@pytest.mark.parametrize("config, want", [
    ("15超白钢化彩釉", "15mm超白钢化"),
    ("15超白低温边部彩釉钢化+12A+15超白钢化", "15mm超白钢化+12A+15mm超白钢化"),
    ("10超白钢化丝印", "10mm超白钢化"),
    # 膜系号拿掉；这一片一个镀膜的字都没有了写「Low-E」，写了几银的照留
    ("6mm超白QDE11-58钢化+12Ar+6mm超白钢化", "6mm超白Low-E钢化+12Ar+6mm超白钢化"),
    ("6mm超白(QDE11-58)钢化+12Ar+6mm超白钢化", "6mm超白Low-E钢化+12Ar+6mm超白钢化"),
    ("6mm超白XETN0080双银Low-E钢化+12Ar+6mm超白钢化", "6mm超白双银Low-E钢化+12Ar+6mm超白钢化"),
    # 号和别的括号说明括在一起的：外面那对去掉，「(T)」照留
    ("8mm超白弯半钢化(QDE11-58(T))", "8mm超白Low-E弯半钢化(T)"),
    # 钢化代号加厚度（「TP15」「HS8」）不是膜系号
    ("HS8+1.9pvb+HS8+16A+TP15", "8mm半钢化+1.9PVB+8mm半钢化+16A+15mm钢化"),
])
def test_glaze_and_film_codes_leave_the_product_name(config, want):
    from bll.formats.sheet_facts import canonical_config

    assert canonical_config(config)[0] == want


def test_an_unreadable_config_still_drops_glaze_and_codes_but_nothing_else():
    """认不出的写法（「6C…」，各家自己的记法）整串不动——只拿掉彩釉与膜系号。"""
    from bll.formats.sheet_facts import canonical_config

    assert canonical_config("6C双银Low-E钢彩釉+12A+6C钢")[0] == "6C双银Low-E钢+12A+6C钢"
    assert canonical_config("5G+24A+6G")[0] == "5G+24A+6G"


# ---------------------------------------------------------------- 程序规则：产品名称的本厂写法

def test_config_word_rules_validate_render_and_collect():
    from bll.rules import program

    assert "config_word" in program.TYPES and "req_numbering" in program.TYPES
    assert program.validate("config_word", {"find": "C", "replace": "超白", "where": "after_thickness"}) == []
    assert program.validate("config_word", {"find": "12C", "replace": "超白", "where": "after_thickness"})
    assert program.validate("config_word", {"find": "C", "replace": "超白6", "where": "after_thickness"})
    assert program.validate("config_word", {"find": "C", "replace": "C", "where": "anywhere"})
    assert program.validate("config_word", {"find": "C+", "replace": "超白", "where": "anywhere"})
    assert program.validate("config_word", {"find": "C", "replace": "超白", "where": "somewhere"})
    title, body = program.render("config_word", {"find": "C", "replace": "超白", "where": "after_thickness"})
    assert "C" in title and "超白" in title and "6mm超白" in body
    assert "黑铝" in program.summary("config_word", {"find": "黑色铝条", "replace": "黑铝", "where": "anywhere"})
    got = program.config_defaults(JX_WORDS + [("rule:x", "config_word", {"find": "", "replace": "a", "where": "anywhere"})])
    assert got["words"] == [{"find": "C", "replace": "超白", "where": "after_thickness"},
                            {"find": "黑色铝条", "replace": "黑铝", "where": "anywhere"}]


@pytest.mark.parametrize("config, want", [
    ("6C双银Low-E钢+12A黑色铝条(结)+6C钢", "6mm超白双银Low-E钢化+12A黑铝(结)+6mm超白钢化"),
    ("8C半钢弯钢+3.04PVB(透明)+8C半钢弯钢", "8mm超白半钢弯钢+3.04PVB(透明)+8mm超白半钢弯钢"),
    # 「C」只认厚度后面紧跟着的：别处的 C、字母串里的 C 不动
    ("6mm超白CES钢化+12A+6", "6mm超白CES钢化+12A+6mm"),
    ("16A黑色铝条", "16A黑铝"),
])
def test_factory_words_rewrite_before_mm(config, want):
    from bll.formats.sheet_facts import canonical_config
    from bll.rules import program

    words = program.config_defaults(JX_WORDS)["words"]
    assert canonical_config(config, words=words)[0] == want


def test_factory_words_reach_the_contract_through_the_build():
    from bll.formats import ai_form

    out = ai_form.FormResult()
    obj = {"items": [{"product_config": "6C双银Low-E钢+12A黑色铝条+6C钢", "glass_no": "C1", "height_mm": "1000",
                      "width_mm": "800", "qty": "1"}], "requirements": "精磨四边。"}
    ai_form._build(out, obj, "contract_flat", program_rules=JX_WORDS, source_text="")
    assert out.data["items"][0]["product_config"] == "6mm超白双银Low-E钢化+12A黑铝+6mm超白钢化"


# ---------------------------------------------------------------- 程序规则：加工要求编不编号

def test_req_numbering_rules():
    from bll.rules import program, program_more

    assert program.validate("req_numbering", {"how": "none"}) == []
    assert program.validate("req_numbering", {"how": "maybe"})
    assert program_more.numbering([]) == ""
    assert program_more.numbering(NO_NUMBERS) == "none"
    assert program_more.numbering([("r", "req_numbering", {"how": "number"})]) == "number"
    assert program_more.numbering([("r", "req_numbering", {"how": "number"})] + NO_NUMBERS) == "none"
    text = "1、精磨四边。\n2、钢化：打CCC标；\n（3）中空：折弯铝条；\n裸片，自提。"
    assert program_more.apply_numbering(text, "none") == "精磨四边。\n钢化：打CCC标；\n中空：折弯铝条；\n裸片，自提。"
    assert program_more.apply_numbering("精磨四边。\n裸片，自提。", "number") == "1、精磨四边。\n2、裸片，自提。"
    # 小数开头的不是编号
    assert program_more.apply_numbering("1.52PVB透明胶片；\n2. 中空：铝条；", "none") == "1.52PVB透明胶片；\n中空：铝条；"
    assert program.render("req_numbering", {"how": "none"})[0] == "加工要求不编号"


def test_the_build_drops_model_numbers_when_the_factory_says_so():
    from bll.formats import ai_form

    obj = {"items": [{"product_config": "6mm超白钢化+12A+6mm超白钢化", "glass_no": "C1", "height_mm": "1000",
                      "width_mm": "800", "qty": "1"}],
           "requirements": "1、精磨四边。\n2、钢化：打CCC标+代码；\n3、中空：折弯铝条，黑色结构胶；\n裸片，自提。"}
    out = ai_form.FormResult()
    ai_form._build(out, dict(obj), "contract_flat", program_rules=NO_NUMBERS, source_text="")
    assert not any(ln[:1].isdigit() for ln in out.data["requirements"].splitlines())
    out = ai_form.FormResult()
    ai_form._build(out, dict(obj), "contract_flat", source_text="")
    assert out.data["requirements"].startswith("1、精磨四边。")        # 没有那一条：照模型写的


# ---------------------------------------------------------------- 加工要求：夹层、打孔开夹那两行

ITEMS_LAMINATED = [{"product_config": "15mm超白钢化+2.28PVB(透明)+15mm超白钢化+16Ar(结)+15mm超白钢化"},
                   {"product_config": "8mm超白+1.52SGP(透明)+8mm超白"}]


def test_the_laminate_line_is_written_from_the_product_names():
    from bll.formats import ai_form

    req = "精磨四边。\n钢化：打CCC标+代码；\n夹层：PVB胶片；单夹胶玻璃封靓边；\n中空：折弯铝条；\n裸片，自提。"
    got = ai_form._laminate_line(req, ITEMS_LAMINATED).splitlines()
    assert got[2] == "夹层：PVB透明胶片，SGP透明胶片；单夹胶玻璃封靓边；"
    # 模型没写：插在中空前面
    got = ai_form._laminate_line("精磨四边。\n钢化：打CCC标+代码；\n中空：折弯铝条；\n裸片，自提。", ITEMS_LAMINATED)
    assert got.splitlines()[2] == "夹层：PVB透明胶片，SGP透明胶片；"
    # 编号照留
    got = ai_form._laminate_line("1、精磨四边。\n2、夹层：胶片；", ITEMS_LAMINATED)
    assert got.splitlines()[1] == "2、夹层：PVB透明胶片，SGP透明胶片；"
    # 胶片只写了颜色、只写了「夹胶」：程序不猜，交给模型
    assert ai_form._laminate_films([{"product_config": "8+8夹胶"}]) is None
    assert ai_form._laminate_films([{"product_config": "15mm白玻+PVB（瓷白）+PVB（透明）+15mm白玻"}]) == [
        "PVB瓷白胶片", "PVB透明胶片"]
    no_film = [{"product_config": "6mm超白钢化+12A+6mm超白钢化"}]
    assert ai_form._laminate_line("精磨四边。", no_film) == "精磨四边。"


@pytest.mark.parametrize("counts, want", [
    ([36, 8], "打孔、开夹见图纸。"),
    ([4, 0], "打孔见图纸。"),
    ([0, 2], "开夹见图纸。"),
])
def test_the_hole_line_is_written_from_the_drawing_counts(counts, want):
    from bll.formats import ai_form

    req = "精磨四边。\n钢化：打CCC标+代码；\n开孔见图纸；\n中空：折弯铝条；\n裸片，自提。"
    lines = ai_form._hole_line(req, counts).splitlines()
    assert lines == ["精磨四边。", "钢化：打CCC标+代码；", want, "中空：折弯铝条；", "裸片，自提。"]


def test_no_drawing_counts_leaves_the_model_line_alone():
    from bll.formats import ai_form

    req = "精磨四边。\n打孔见图纸。\n裸片，自提。"
    assert ai_form._hole_line(req, None) == req
    assert ai_form._hole_line(req, [0, 0]) == req


def test_the_build_writes_both_lines():
    from bll.formats import ai_form

    obj = {"items": [{"product_config": "8mm超白钢化+1.52PVB(透明)+8mm超白钢化", "glass_no": "py-7A/3孔2夹/图4",
                      "height_mm": "2000", "width_mm": "900", "qty": "1"}],
           "requirements": "精磨四边。\n钢化：打CCC标+代码；\n裸片，自提。", ai_form._DRAWING_COUNTS: [3, 2]}
    out = ai_form.FormResult()
    ai_form._build(out, obj, "contract_flat", source_text="")
    lines = out.data["requirements"].splitlines()
    assert "打孔、开夹见图纸。" in lines and "夹层：PVB透明胶片；" in lines
    assert lines.index("打孔、开夹见图纸。") < lines.index("夹层：PVB透明胶片；")


# ---------------------------------------------------------------- 公司库那一半的脚本（tools/rules_split_20261114.py）

def _script(monkeypatch):
    import importlib

    monkeypatch.syspath_prepend("tools")
    return importlib.import_module("rules_split_20261114")


def test_the_split_rules_route_to_the_right_step(monkeypatch):
    """加工要求那几条进整理加工要求那一步、产品名称那一条进配置那一步、别的进填表那一步（`wording_pass.split_rules` 照标题分）。"""
    from types import SimpleNamespace

    from bll.formats.wording_pass import is_config_rule, is_requirements_rule

    rs = _script(monkeypatch)
    assert is_requirements_rule(SimpleNamespace(title=rs.R38_TITLE))
    by_slug = {slug: title for slug, title, _b, _l in rs.NEW_RULES}
    for slug in ("jx-req-coating", "jx-req-temper-glaze", "jx-req-insulating"):
        assert is_requirements_rule(SimpleNamespace(title=by_slug[slug])), slug
    assert is_config_rule(SimpleNamespace(title=by_slug["jx-product-config-style"]))
    for title in (by_slug["jx-delivery-place"], rs.R34_TITLE, rs.R36_TITLE):
        assert not is_requirements_rule(SimpleNamespace(title=title)) and not is_config_rule(SimpleNamespace(title=title))
    # 规则 38 点名的那三条都在
    for slug in ("jx-req-coating", "jx-req-temper-glaze", "jx-req-insulating"):
        assert f"「{by_slug[slug]}」" in rs.R38_BODY


def test_rule_38_gets_much_shorter_and_says_no_ui_hints(monkeypatch):
    rs = _script(monkeypatch)
    assert len(rs.R38_BODY) < 1600
    text = rs.R38_BODY + "".join(b for _s, _t, b, _l in rs.NEW_RULES) + rs.R34_BODY + rs.R36_BODY
    for ch in "→←↔▲●■◐◓":
        assert ch not in text


def test_deleted_rules_have_a_shipped_twin(monkeypatch):
    """说「同一个 slug」的那几条，随包规则里真有那一节（删掉公司库那一份之后由它接上）。"""
    from pathlib import Path

    rs = _script(monkeypatch)
    shipped = Path("config/prompt_knowledge_rules.md").read_text(encoding="utf-8")
    for rid, (_vid, slug, why) in rs.DELETE.items():
        if slug:
            assert f"\n## {slug} " in shipped, (rid, slug)
            assert "同一个 slug" in why


def test_the_new_program_rules_are_valid(monkeypatch):
    from bll.rules import program

    rs = _script(monkeypatch)
    for slug, type_code, params, _layout in rs.NEW_PROGRAM:
        assert program.validate(type_code, params) == [], slug
        title, body = program.render(type_code, params)
        assert title and body


def test_patch_snapshot_deletes_replaces_and_adds(monkeypatch):
    rs = _script(monkeypatch)
    pages = [{"id": f"rule:{rid}", "db_id": rid, "slug": f"s{rid}", "title": "旧", "body": "旧", "kind": "rule",
              "layout": "contract", "extra": {}} for rid in (*rs.DELETE, *rs.NEW_VERSIONS, 40)]
    got = rs.patch_snapshot(pages)
    ids = [p["id"] for p in got]
    assert not any(f"rule:{rid}" in ids for rid in rs.DELETE)
    assert "rule:40" in ids and len(set(ids)) == len(ids)
    by_id = {p["id"]: p for p in got}
    assert by_id["rule:38"]["body"] == rs.R38_BODY and by_id["rule:34"]["title"] == rs.R34_TITLE
    added = [p for p in got if p["id"] not in {pg["id"] for pg in pages}]
    assert len(added) == len(rs.NEW_RULES) + len(rs.NEW_PROGRAM)
    progs = [p for p in added if p["extra"]["enforce"] == "program"]
    assert {p["extra"]["type_code"] for p in progs} == {"config_word", "req_numbering"}
    assert pages[0]["body"] == "旧"                      # 原来那一份一个字不动


def test_the_script_only_reads_by_default(monkeypatch, capsys, tmp_path):
    """没有 --apply 一个字不写；库里一条都没有时，删掉 / 换版本那几条一律跳过，新加的照列。"""
    import sys

    from bll.store import db

    rs = _script(monkeypatch)
    path = tmp_path / "rules.db"
    real_connect = db.connect
    monkeypatch.setattr(db, "connect", lambda *a, **k: real_connect(path))
    monkeypatch.setattr(sys, "argv", ["x"])
    assert rs.main() == 0
    out = capsys.readouterr().out
    assert "只读：一个字没写" in out
    assert "× 删掉 rule:21" in out and "× 换成新一版 rule:38" in out
    assert "  新加一条 jx-req-coating" in out and "  新加程序规则 jx-req-no-numbering" in out
    conn = real_connect(path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM rules").fetchone()[0] == 0
    finally:
        conn.close()


# ---------------------------------------------------------------- 真跑照出来的三处（2026-11-14 拆规则之后沙箱对比）

GRIND = [("rule:27", "when_missing", {"name": "磨边", "detect": ["磨"], "mode": "fill", "value": "精磨四边",
                                      "when": "always", "bare": True})]


def test_the_grind_line_is_always_there_for_rectangles():
    """模型整行没写磨边、原件又写了「精磨双长直边」（「原件没写才补」那条程序规则认成写了）：照本厂写法补，排在钢化前面。"""
    from bll.formats import wording_pass as wp

    res = wp.Result()
    got = wp._vet_lines(["钢化：打客户自带标；", "中空：折弯铝条；"], "15厘超白，精磨双长直边，客户自带标 中空", GRIND, res)
    assert got[0] == "精磨四边。" and got[1] == "钢化：打客户自带标；"
    assert any("磨边那一行没写" in s for s in res.dropped)
    # 原件提到异形：不补（交给确认窗问）；没有本厂那一条：不补
    assert "精磨四边。" not in wp._vet_lines(["钢化：打客户自带标；"], "异形 精磨 客户自带标", GRIND, wp.Result())
    assert "精磨四边。" not in wp._vet_lines(["钢化：打客户自带标；"], "精磨 客户自带标", [], wp.Result())


def test_a_coating_brand_is_not_the_raw_glass_brand():
    from bll.formats import wording_pass as wp

    src = "8low*e+8夹胶-12Ar-12钢化夹胶中空 膜系信义单银80"
    assert "信义" in wp._coating_brands(src)
    assert wp._raw_glass_brand("信义原片；精磨四边。", src) == ""
    assert wp._raw_glass_brand("信义原片；精磨四边。", "信义原片 精磨四边 信义单银80") == "信义"
    got = wp._vet_lines(["信义原片；精磨四边。"], src, GRIND, wp.Result())
    assert got[0] == "精磨四边。"


def test_laminate_extras_need_the_source():
    from bll.formats import ai_form

    items = [{"product_config": "15mm超白钢化+3.04PVB(透明)+15mm超白钢化"}]
    assert ai_form._laminate_line("夹层：PVB胶片；封边；", items, "15厘超白+3.04透明PVB") == "夹层：PVB透明胶片；"
    assert ai_form._laminate_line("夹层：PVB胶片；单夹胶玻璃封靓边；", items, "单夹胶封靓边") == \
        "夹层：PVB透明胶片；单夹胶玻璃封靓边；"
