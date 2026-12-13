"""绘图标准逐项编辑器的判据与示例图的参数（2026-12-02，手画图转绘 CAD）：`bll/dwg/draw/standard_form.py`、
`bll/dwg/draw/examples.py`。

钉的事：
- 编辑器摆的就是字段目录（`standard.FIELDS`）里的每一格，一格不多不少；「线」那一组并成一张小表；
- 每种类型：人敲的字读成什么值、什么样的不落（那一句出自 `standard.problems`）、不落时那一份标准一个字不变；
- 「这一格引出的问题」不靠句子开头认（「朝向说明」是「朝向说明 字高」的开头）；
- 五金预设加 / 删 / 改名 / 换类型（尺寸重置成空的）/ 改尺寸，填到一半时说还差什么；
- 导入导出往返；坏文件逐条说、一格都不收；
- 示例图每一张、两份标准（中性夹具、中性基线）都画得出、过画完自检；五金那两张照标准里第一个填全了的预设现拼。

零模型、零联网、不碰库；标准用自造的中性夹具（`tests/draw_fixtures.py`）。
"""

from __future__ import annotations

import copy
import json

import pytest

from bll.dwg import draw
from bll.dwg.draw import company, examples, hardware, standard, verify
from bll.dwg.draw import standard_form as form
from bll.dwg.draw.picture import picture_of
from tests import draw_fixtures as fx

STD = standard.merged(fx.standard())


# ---------------------------------------------------------------- 摆哪几格

def test_the_editor_shows_exactly_the_catalog():
    seen = [f.path for g in form.groups() for f in form.fields_of(g)]
    want = [f.path for f in standard.FIELDS if f.kind != "hardware"]
    assert sorted(seen) == sorted(want) and len(seen) == len(set(seen))
    assert form.groups() == tuple(standard.GROUPS)
    hw = [g for g in form.groups() if form.is_hardware_group(g)]
    assert hw == ["五金预设"] and form.fields_of("五金预设") == []
    # 小表与一格一行加起来还是这一组的每一格，先后不变
    for g in form.groups():
        in_blocks = [f.path for b in form.blocks_of(g) for _name, fields in b.rows for f in fields]
        assert in_blocks == [f.path for f in form.fields_of(g)], g


def test_line_kinds_fold_into_one_small_table():
    blocks = form.blocks_of("线")
    tables = [b for b in blocks if b.heads]
    assert len(tables) == 1 and tables[0].heads == ("图层", "颜色", "线宽")
    assert [name for name, _f in tables[0].rows][:3] == ["玻璃线", "水切线", "标注线"]
    assert all(len(fields) == 3 for _name, fields in tables[0].rows)
    # 名字不成对的照旧一格一行，行名就是这一格的名字
    plain = [b.rows[0][0] for b in blocks if not b.heads]
    assert "标准名称" in plain and "虚线 一划长" in plain
    assert all(not b.heads for b in form.blocks_of("文字"))


def test_choices_and_shown_values():
    lw = standard.field("lines.glass.lw")
    assert form.choices_of(lw)[0] == (5, "0.05") and (40, "0.40") in form.choices_of(lw)
    assert form.shown(STD, lw) == 50
    side = standard.field("dim.overall_w")
    assert dict(form.choices_of(side)) == {"bottom": "下", "top": "上"} and form.shown(STD, side) == "bottom"
    assert form.shown(STD, standard.field("dim.tick")) == "24"            # 24.0 不写成「24.0」
    assert form.shown(STD, standard.field("dim.text_color")) == "2"
    assert form.shown(STD, standard.field("dim.diagonals")) is True
    assert form.shown(STD, standard.field("notes.orientation")) == "正面朝外\n正面朝里， / （背面有釉）"
    assert form.shown(STD, standard.field("name")) == "测试用标准"


# ---------------------------------------------------------------- 改一格

@pytest.mark.parametrize("path, raw, want", [
    ("dim.tick", "30", 30.0),
    ("dim.tick", " ３０.５ ", 30.5),                  # 全角数字、两头的空白
    ("layout.pair_gap", "1.2", 1.2),
    ("dim.text_color", "6", 6),
    ("lines.glass.lw", 40, 40),
    ("lines.glass.lw", "0.40", 40),                    # 敲的是毫米数
    ("dxf.lwdisplay", False, False),
    ("dim.hole_spacing", "inside", "inside"),
    ("dim.hole_spacing", "片内", "inside"),            # 给的是名字也认
    ("notes.mark_corner", "", ""),
    ("lines.dim.layer", "  标注层 ", "标注层"),
    ("notes.orientation", "甲面朝外\n\n乙面朝里 / （第二行）\n", ["甲面朝外", ["乙面朝里", "（第二行）"]]),
    ("notes.frit", "", []),
])
def test_a_good_value_lands(path, raw, want):
    edit = form.set_field(STD, path, raw)
    assert edit.changed and edit.said == ""
    got = standard.get(edit.std, path)
    assert got == want and type(got) is type(want)
    assert standard.problems(edit.std) == []
    assert standard.get(STD, path) != want or path == "notes.mark_corner"     # 交回的是新的一份，原来那份没动


@pytest.mark.parametrize("path, raw, part", [
    ("dim.tick", "abc", "起止符号大小要是一个数"),
    ("dim.tick", "", "起止符号大小要是一个数"),
    ("dim.tick", "9999", "起止符号大小要在 0.1 到 300 之间"),
    ("dim.text_color", "0", "数字颜色要是 1 到 255 的色号"),
    ("dim.text_color", "3.5", "数字颜色要是 1 到 255 的色号"),
    ("dim.text_color", "红", "数字颜色要是 1 到 255 的色号"),
    ("lines.glass.lw", 41, "玻璃线 线宽只能是这几档"),
    ("dxf.lwdisplay", "yes", "屏幕上显示线宽只能是是或否"),
    ("dim.hole_spacing", "??", "孔距标在只能是"),
    ("leader.dia_prefix", "太长的前缀", "直径前缀要是一行字"),
    ("notes.orientation", "一 / 二 / 三 / 四 / 五", "朝向说明的每一条"),
])
def test_a_bad_value_does_not_land_and_says_why(path, raw, part):
    before = copy.deepcopy(STD)
    edit = form.set_field(STD, path, raw)
    assert not edit.changed and edit.std is STD and STD == before
    assert part in edit.said and edit.said.endswith("。")


def test_the_same_value_is_not_a_change():
    assert form.set_field(STD, "dim.tick", "24") == form.Edit(STD)
    assert form.set_field(STD, "dim.tick", "24.0") == form.Edit(STD)
    assert form.set_field(STD, "name", "测试用标准") == form.Edit(STD)
    assert form.set_field(STD, "dxf.lwdisplay", True) == form.Edit(STD)
    assert form.set_field(STD, "没有这一格", "x").said == form.NO_SUCH_FIELD
    assert form.set_field(STD, "hardware", {}).said == form.NO_SUCH_FIELD      # 五金预设不走这条路


def test_the_blame_goes_to_the_field_that_was_edited():
    # 「朝向说明 字高」本来就坏着：改「朝向说明」（名字是它的开头）不该被它连累
    broken = standard.put(STD, "text.note_h", 0.2)
    assert standard.problems(broken)
    edit = form.set_field(broken, "notes.orientation", "只有一条")
    assert edit.changed and edit.said == ""
    # 坏着的那一格改成另一个坏值：照样不落（同一句话，不因为「原来就有这一句」放过去）
    again = form.set_field(broken, "text.note_h", "0.3")
    assert not again.changed and "朝向说明 字高要在" in again.said
    assert form.set_field(broken, "text.note_h", "120").changed


def test_a_value_that_breaks_a_cross_check_does_not_land():
    assert standard.get(STD, "dim.h_min") == 70.0 and standard.get(STD, "dim.h_detail") == 110.0
    up = form.set_field(STD, "dim.h_min", "200")
    assert not up.changed and up.said == "挤的时候最小字高不能比细部尺寸的字高还大。"
    down = form.set_field(STD, "dim.h_detail", "60")
    assert not down.changed and down.said == "挤的时候最小字高不能比细部尺寸的字高还大。"


# ---------------------------------------------------------------- 五金预设

def test_a_new_preset_starts_empty_and_says_what_is_missing():
    base = form.new_standard()
    edit, name = form.add_preset(base)
    assert edit.changed and name == "预设 1" and form.preset_names(edit.std) == ["预设 1"]
    first = form.family_choices()[0][0]
    assert form.preset_family(edit.std, name) == first
    assert [t for _k, _zh, t in form.param_rows(edit.std, name)] == [""] * len(hardware.FAMILIES[first].params)
    assert edit.said.startswith("五金预设「预设 1」：") and "没填" in edit.said
    assert standard.problems(edit.std)                      # 填到一半：存不了，但编辑器里留得住
    again, second = form.add_preset(edit.std)
    assert second == "预设 2" and form.preset_names(again.std) == ["预设 1", "预设 2"]
    taken, none = form.add_preset(again.std, "预设 2")
    assert not taken.changed and none == "" and taken.said == form.PRESET_TAKEN.format(name="预设 2")


def test_filling_every_size_makes_the_preset_whole():
    std, name = form.add_preset(form.new_standard(), "边上的夹")
    std = form.set_family(std.std, name, "slot").std
    assert [k for k, _zh, _t in form.param_rows(std, name)] == ["w", "depth"]
    one = form.set_param(std, name, "w", "120")
    assert one.changed and "深没填" in one.said
    two = form.set_param(one.std, name, "depth", " 25 ")
    assert two.changed and two.said == "" and standard.problems(two.std) == []
    assert form.presets(two.std)[name] == {"family": "slot", "params": {"w": 120.0, "depth": 25.0}}
    assert form.param_rows(two.std, name) == [("w", "长", "120"), ("depth", "深", "25")]
    assert form.hardware_said(two.std) == ""


def test_a_bad_size_does_not_land():
    for raw in ("abc", "-3", "0", "99999"):
        edit = form.set_param(STD, "样例槽", "w", raw)
        assert not edit.changed and edit.std is STD, raw
        assert edit.said == "五金预设「样例槽」：长要是大于 0 的数。", raw
    assert form.set_param(STD, "样例锁", "inner_r", "0").changed          # 内角可以不倒圆
    assert form.set_param(STD, "样例槽", "w", "120") == form.Edit(STD)    # 一样的数不算改
    cleared = form.set_param(STD, "样例槽", "w", "")
    assert cleared.changed and "长没填" in cleared.said and "w" not in form.presets(cleared.std)["样例槽"]["params"]
    assert form.set_param(STD, "没有的", "w", "1").said == form.NO_SUCH_PRESET.format(name="没有的")
    assert form.set_param(STD, "样例槽", "不是它的尺寸", "1").said == form.NO_SUCH_FIELD
    # 几个尺寸合起来拼不成形：这一个数本身没毛病，落下，那一句照说
    odd = form.set_param(STD, "样例夹", "depth", "90")
    assert odd.changed and "切进去的深度不能比过渡弧半径还大" in odd.said


def test_rename_keeps_the_order_and_refuses_bad_names():
    names = form.preset_names(STD)
    edit = form.rename_preset(STD, "样例锁", "地锁甲")
    assert edit.changed and form.preset_names(edit.std) == [("地锁甲" if n == "样例锁" else n) for n in names]
    assert form.presets(edit.std)["地锁甲"] == form.presets(STD)["样例锁"]
    assert form.rename_preset(STD, "样例锁", "样例锁") == form.Edit(STD)
    assert form.rename_preset(STD, "样例锁", "样例夹").said == form.PRESET_TAKEN.format(name="样例夹")
    for bad in ("", "   ", "名" * 21):
        got = form.rename_preset(STD, "样例锁", bad)
        assert not got.changed and "五金预设的名字要是一行字" in got.said
    assert form.rename_preset(STD, "没有的", "甲").said == form.NO_SUCH_PRESET.format(name="没有的")


def test_changing_the_family_resets_the_sizes_and_removing_works():
    edit = form.set_family(STD, "样例夹", "floor_lock")
    assert edit.changed and form.presets(edit.std)["样例夹"] == {"family": "floor_lock", "params": {}}
    assert "没填" in edit.said
    assert form.set_family(STD, "样例夹", "door_clamp") == form.Edit(STD)
    bad = form.set_family(STD, "样例夹", "不存在的")
    assert not bad.changed and "要选一种" in bad.said
    gone = form.remove_preset(STD, "样例夹")
    assert gone.changed and "样例夹" not in form.preset_names(gone.std) and gone.said == ""
    assert form.remove_preset(STD, "没有的").said == form.NO_SUCH_PRESET.format(name="没有的")
    assert "样例夹" in form.preset_names(STD)                 # 原来那一份没动


# ---------------------------------------------------------------- 新建、导入、导出

def test_a_new_standard_is_the_neutral_baseline():
    new = form.new_standard()
    assert new == standard.merged({}) and standard.problems(new) == []
    assert form.preset_names(new) == [] and standard.get(new, "notes.orientation") == []
    assert form.same(new, standard.BASELINE) and not form.same(new, STD)
    assert form.same(None, None) and not form.same(new, None)


def test_export_then_import_gives_the_same_standard(tmp_path):
    target = tmp_path / form.export_name(STD)
    assert target.name == "绘图标准-测试用标准.json"
    ok, said = form.save_file(STD, target)
    assert ok and said == form.EXPORTED.format(path=target)
    back, why = form.load_file(target)
    assert why == "" and back == STD and form.same(back, STD)
    assert json.loads(target.read_text(encoding="utf-8"))["name"] == "测试用标准"
    assert form.export_name(form.new_standard()) == "绘图标准.json"
    assert form.export_name(standard.put(STD, "name", 'a/b:c*?"<>|')) == "绘图标准-abc.json"
    bad_ok, bad_said = form.save_file(STD, tmp_path / "没有这个文件夹" / "x.json")
    assert not bad_ok and bad_said.startswith("没写成：")


def test_import_reads_yaml_bom_and_gbk(tmp_path):
    y = tmp_path / "标准.yaml"
    y.write_text("name: 另一份\ndim:\n  tick: 12\n", encoding="utf-8")
    got, why = form.load_file(y)
    assert why == "" and got["name"] == "另一份" and got["dim"]["tick"] == 12
    assert got["dim"]["row_gap"] == standard.BASELINE["dim"]["row_gap"]          # 没写的照基线
    bom = tmp_path / "带头.json"
    bom.write_bytes(b"\xef\xbb\xbf" + standard.dumps(STD).encode("utf-8"))
    assert form.load_file(bom)[0] == STD
    gbk = tmp_path / "老编码.json"
    gbk.write_bytes(standard.dumps(STD).encode("gbk"))
    assert form.load_file(gbk)[0] == STD


def test_a_bad_file_is_refused_whole_with_every_reason(tmp_path):
    broken = standard.put(standard.put(STD, "dim.tick", "x"), "lines.glass.lw", 41)
    p = tmp_path / "坏的.json"
    p.write_text(json.dumps(broken, ensure_ascii=False), encoding="utf-8")
    got, why = form.load_file(p)
    assert got is None and why.startswith("这份文件里的标准有 2 处不对，没有导入：")
    assert "起止符号大小要是一个数" in why and "玻璃线 线宽只能是这几档" in why
    empty = tmp_path / "空的.json"
    empty.write_text("", encoding="utf-8")
    assert form.load_file(empty) == (None, "文件是空的。")
    other = tmp_path / "别的.json"
    other.write_text("[1, 2, 3]", encoding="utf-8")
    assert form.load_file(other) == (None, "这份文件读不成绘图标准（要 JSON 或 YAML）。")
    missing, said = form.load_file(tmp_path / "不在的.json")
    assert missing is None and said.startswith("这份文件读不出来：")
    big = tmp_path / "太大.json"
    big.write_bytes(b" " * (form.MAX_FILE_BYTES + 1))
    assert form.load_file(big) == (None, form.FILE_TOO_BIG)
    assert form.load_text(standard.dumps(STD)) == (STD, "")


# ---------------------------------------------------------------- 设置页上那几行、历史

def test_state_rows_say_which_version_is_in_use():
    assert form.state_rows(company.State()) == [("现用标准", company.NOT_SET)]
    assert form.state_rows(company.State(closed=True)) == [("现用标准", form.CLOSED)]
    live = company.State(live=STD, live_no=3, live_by="张三（zs）", live_at="2026-12-02 10:00:00")
    assert form.state_rows(live) == [("现用标准", "测试用标准　第 3 版　张三（zs）　2026-12-02 10:00:00")]
    waiting = company.State(live=STD, live_no=1, pending=standard.put(STD, "name", "改过的"), pending_by="李四",
                            pending_at="2026-12-02 11:00:00")
    assert form.state_rows(waiting)[1] == ("待确认", "改过的　李四　2026-12-02 11:00:00")
    only_pending = company.State(pending=STD, pending_by="李四")
    assert form.state_rows(only_pending) == [("现用标准", company.NOT_SET), ("待确认", "测试用标准　李四")]


def test_history_rows_newest_first_and_only_past_live_versions_roll_back():
    from bll.rules.model import Version

    def ver(vid, no, decision, name):
        return Version(title="t", body="b", id=vid, rule_id=1, no=no, decision=decision, params={"name": name},
                       created_by="甲", created_at=f"2026-12-0{no} 09:00:00")

    versions = [ver(11, 1, "superseded", "头一版"), ver(12, 2, "confirmed", "第二版"), ver(13, 3, "", "等审的"),
                ver(14, 4, "rejected", "驳回的")]
    rows = form.history_rows(versions, 12, review=True)
    assert [r.version_id for r in rows] == [14, 13, 12, 11]
    assert rows[2].cells == ("第 2 版", form.LIVE_NOW, "第二版", "2026-12-02 09:00:00", "甲")
    assert [r.cells[1] for r in rows] == ["驳回", "等审", form.LIVE_NOW, "被替下"]
    assert [r.can_rollback for r in rows] == [False, False, False, True]
    assert not any(r.can_rollback for r in form.history_rows(versions, 12, review=False))
    assert len(rows[0].cells) == len(form.HISTORY_COLUMNS)
    assert form.history_rows([], None, review=True) == []


# ---------------------------------------------------------------- 示例图

def _draw(name: str, std: dict):
    spec = examples.spec(name, std)
    assert spec is not None, name
    built = draw.build(spec, std)
    assert built.ok, (name, built.problems)
    doc = draw.to_doc(built)
    assert verify.check(doc, built) == [], name
    picture = picture_of(draw.to_doc(built))
    assert not picture.empty and picture.strokes, name
    return built


@pytest.mark.parametrize("label, std", [("中性夹具", fx.standard()), ("中性基线", standard.BASELINE)])
def test_every_example_draws_and_passes_the_self_check(label, std):
    names = examples.names(std)
    assert names and names[0] == examples.HOLES
    for name in names:
        _draw(name, std)


def test_which_examples_a_standard_can_show():
    full = examples.names(fx.standard())
    assert full == [examples.HOLES, examples.CUTOUTS, examples.QUAD, examples.ARC_EDGE, examples.FRIT, examples.PAIR,
                    examples.CORNER_HW, examples.EDGE_HW]
    bare = examples.names(standard.BASELINE)
    assert examples.names() == bare                                   # 不给标准 = 照中性基线
    # 基线里没有五金预设、没写彩釉说明：那三张不出
    assert [n for n in full if n not in bare] == [examples.FRIT, examples.CORNER_HW, examples.EDGE_HW]
    assert examples.spec(examples.FRIT, standard.BASELINE) is None
    assert examples.spec(examples.CORNER_HW, standard.BASELINE) is None
    assert examples.spec("没有这一张", fx.standard()) is None


def test_examples_carry_the_words_of_this_standard():
    std = fx.standard()
    spec = examples.spec(examples.HOLES, std)
    assert spec.front.v == "正面朝外" and spec.mark == "BR"
    multi = standard.put(std, "notes.orientation", [["上一行", "下一行"]])
    assert examples.spec(examples.HOLES, multi).front.v == "上一行/下一行"
    blank = standard.put(std, "notes.mark_text", "")
    assert examples.spec(examples.HOLES, blank).mark == ""
    assert examples.spec(examples.HOLES, standard.BASELINE).front.v == ""


@pytest.mark.parametrize("preset, example", [("样例夹", examples.CORNER_HW), ("样例锁", examples.CORNER_HW),
                                             ("样例蝶", examples.EDGE_HW), ("样例槽", examples.EDGE_HW)])
def test_the_hardware_example_is_built_from_the_first_whole_preset(preset, example):
    std = fx.standard()
    only = standard.put(std, "hardware", {preset: std["hardware"][preset]})
    assert example in examples.names(only)
    other = examples.EDGE_HW if example == examples.CORNER_HW else examples.CORNER_HW
    assert other not in examples.names(only)
    spec = examples.spec(example, only)
    assert {h.preset for h in spec.hardware} == {preset}
    built = _draw(example, only)
    assert any(m.preset == preset for pane in built.model.panes for m in pane.mods)


def test_a_half_filled_preset_is_skipped_for_the_example():
    std = fx.standard()
    half = dict(std["hardware"]["样例夹"], params={"depth": 30})
    # 第一个填到一半、第二个是全的：示例用第二个；只有填到一半的就不出那一张
    two = standard.put(std, "hardware", {"半截": half, "样例锁": std["hardware"]["样例锁"]})
    assert examples.first_preset(two, "corner")[0] == "样例锁"
    assert {h.preset for h in examples.spec(examples.CORNER_HW, two).hardware} == {"样例锁"}
    alone = standard.put(std, "hardware", {"半截": half})
    assert examples.first_preset(alone, "corner") is None
    assert examples.CORNER_HW not in examples.names(alone) and examples.HOLES in examples.names(alone)
    _draw(examples.HOLES, alone)                                      # 别的示例图不受填到一半的预设连累
