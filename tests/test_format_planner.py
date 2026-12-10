# -*- coding: utf-8 -*-
"""整理页的判据挪进 `bll/formats/planner.py`（2026-10-27 网页版第 5 期）：电脑版与网页版同一份。

钉的是：模块级只 import 标准库（电脑版整理页在启动路上建）；电脑版那几个常量就是 planner 那一份；几条典型的分路与闸门；
`pick_index` 照电脑版第二个框「人选过的接着选上、第 0 条灰着挑第一条能选的」。电脑版两边的交叉核对在 `test_format_rules_window.py`。
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.formats import planner  # noqa: E402
from bll.formats.sniff import Sniff  # noqa: E402


def _box(kinds: dict, *, notes: str = "", table: bool = False, **kw) -> planner.Box:
    paths = list(kinds)
    primary = paths[-1] if paths else ""
    got = Sniff(path=primary, kind=kinds[primary]) if primary else None
    return planner.Box(primary=primary, name=Path(primary).name if primary else "", sniff=got,
                       kinds=tuple(kinds.values()), notes=notes, table=table, layouts=[], **kw)


def test_planner_imports_only_the_standard_library_at_module_level() -> None:
    tree = ast.parse((ROOT / "bll" / "formats" / "planner.py").read_text(encoding="utf-8"))
    tops = []
    for node in tree.body:
        if isinstance(node, ast.Import):
            tops += [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            tops.append(node.module.split(".")[0])
    assert set(tops) <= {"__future__", "dataclasses", "pathlib", "typing"}, tops


def test_desktop_constants_are_the_planner_ones() -> None:
    import activity.format_activity as fa
    from bll.formats.any_export import CUSTOM_LAYOUT

    assert fa._TARGETS is planner.TARGETS
    assert fa._TEXT_OPTIONS is planner.TEXT_OPTIONS
    assert fa._PAGE_MODES is planner.PAGE_MODES
    assert fa._NO_MODEL_SAID == planner.NO_MODEL_SAID
    assert planner.CUSTOM_LAYOUT == CUSTOM_LAYOUT


def test_text_options_put_qwen_first_for_drawings_only() -> None:
    assert [o[0] for o in planner.text_options("drawing")] == ["ai_txt", "ai_xlsx", "ai_docx", ""]
    assert [o[0] for o in planner.text_options("pdf_text")] == ["", "ai_txt", "ai_xlsx", "ai_docx"]


def test_only_notes_greys_raw_text_and_moves_it_last() -> None:
    opts = planner.options_for(_box({}, notes="交期 10 月 30 日"), "text")
    assert opts[-1] == ("", "原样纯文字 txt", False)
    assert planner.pick_option(opts) == "ai_txt"


def test_pick_index_keeps_what_was_picked_and_skips_a_grey_first() -> None:
    opts = [("", "a", False), ("x", "b", True), ("y", "c", True)]
    assert planner.pick_index(opts, "y") == 2
    assert planner.pick_index(opts, "zzz") == 1
    assert planner.pick_index([("", "a", True), ("x", "b", True)], "") == 0
    assert planner.pick_index([], "x") == -1


def test_one_at_a_time_targets_refuse_several_files() -> None:
    box = _box({"a.png": "image", "b.png": "image"})
    assert planner.convert_blocked(box, "dxf", "underlay") == planner.one_at_a_time(2)
    assert planner.convert_blocked(box, "image", "") == planner.one_at_a_time(2)


def test_empty_box_and_notes_only_say_why() -> None:
    assert planner.convert_blocked(_box({}), "xlsx", "") == planner.EMPTY_SAID
    assert planner.convert_blocked(_box({}, notes="x"), "dxf", "") == "框里只有临时信息，转不了 DXF。"
    assert planner.convert_blocked(_box({}, notes="x"), "xlsx", "") == ""


def test_routes_follow_the_desktop_order() -> None:
    assert planner.route(_box({"a.pdf": "pdf_text"}), "text", "").kind == "text_raw"
    assert planner.route(_box({"a.pdf": "pdf_text"}), "text", "ai_xlsx").kind == "text_ai"
    assert planner.route(_box({"a.dwg": "drawing"}), "xlsx", "").kind == "sheet_index"
    assert planner.route(_box({"a.dwg": "drawing", "b.dwg": "drawing"}), "pdf", "auto").kind == "drawings_pdf"
    assert planner.route(_box({"a.pdf": "pdf_text", "b.dwg": "drawing"}), "pdf", "auto").kind == "say"
    assert planner.route(_box({"a.xls": "sheet"}, table=True), "xlsx", "").kind == "table"
    assert planner.route(_box({"a.xls": "sheet"}, table=True), "xlsx", "contract").kind == "content"
    assert planner.route(_box({"a.pdf": "pdf_scan"}), "xlsx", planner.PDF_SAME).kind == "pdf_same"
    assert planner.route(_box({"a.png": "image"}), "xlsx", planner.TAKEOFF).said == "框里还没有图纸。"


def test_rules_scope_matches_the_route() -> None:
    sc = planner.rules_scope(_box({"a.pdf": "pdf_text"}), "xlsx", "contract", blocked="")
    assert sc.carries and sc.layout == "contract" and not sc.drawing
    sc = planner.rules_scope(_box({"a.xls": "sheet"}), "text", "ai_txt", blocked="")
    assert not sc.carries and sc.said == planner.SHEET_SAID
    sc = planner.rules_scope(_box({"a.xls": "sheet"}, notes="改一下"), "text", "ai_txt", blocked="")
    assert sc.carries
    sc = planner.rules_scope(_box({"a.dwg": "drawing"}), "docx", "", blocked="图纸出不了 Word")
    assert not sc.carries and sc.said == "图纸出不了 Word"


# ---------------------------------------------------------------- 2026-11-09 第二轮复核 takeoff-8 剩下那一半

def _cases():
    """框里有文件却没有图纸的几种放法，外加只写了临时信息的、还空着的。"""
    return [
        ("说明 txt", _box({"说明.txt": "text"})),
        ("文字版 PDF", _box({"合同.pdf": "pdf_text"})),
        ("矢量 PDF", _box({"加工图.pdf": "pdf_vector"})),
        ("扫描件", _box({"扫描.pdf": "pdf_scan"})),
        ("图片", _box({"照片.png": "image"})),
        ("Excel", _box({"料单.xlsx": "sheet"})),
        ("两份都不是图纸", _box({"合同.pdf": "pdf_text", "说明.txt": "text"})),
        ("只写临时信息", _box({}, notes="交期 9 月 30 日")),
        ("空着", _box({})),
    ]


def test_the_drawing_options_stay_under_excel_without_a_drawing() -> None:
    """转 Excel 时「玻璃尺寸统计（立面图）」「玻璃尺寸表（加工图）」恒摆着：框里放的不是图纸、只写了临时信息时也在，
    选着的那一条接着选上（原先落回「不指定」、点确认交给模型整理）；没有图纸就说「框里还没有图纸。」、不交给模型。"""
    for name, box in _cases():
        opts = planner.options_for(box, "xlsx")
        keys = [o[0] for o in opts if o[2]]
        for option in (planner.TAKEOFF, planner.DETAIL_TAKEOFF):
            assert option in keys, (name, keys)
            assert planner.pick_option(opts, option) == option, name
            if not box.primary and not box.notes:
                assert planner.convert_blocked(box, "xlsx", option) == planner.EMPTY_SAID, name
            else:
                assert planner.convert_blocked(box, "xlsx", option) == planner.NO_DRAWING_SAID, name
            r = planner.route(box, "xlsx", option)
            assert (r.kind, r.said) == ("say", planner.NO_DRAWING_SAID), (name, r)
            assert not planner.rules_scope(box, "xlsx", option).carries, name
    # 只认转 Excel：别的目标下面照旧没有这两条
    for target in ("pdf", "docx"):
        keys = [o[0] for o in planner.options_for(_box({"说明.txt": "text"}), target)]
        assert planner.TAKEOFF not in keys and planner.DETAIL_TAKEOFF not in keys, target


def test_the_unspecified_first_and_the_same_layout_second_keep_their_place() -> None:
    """恒摆那两条之后，第 0 条照旧是「不指定」（图纸单独转是「图纸清单」）、PDF 的「照原样排版」照旧紧跟着第 0 条。"""
    opts = planner.options_for(_box({"合同.pdf": "pdf_text"}), "xlsx")
    assert [o[0] for o in opts[:4]] == ["", planner.PDF_SAME, planner.TAKEOFF, planner.DETAIL_TAKEOFF]
    assert opts[0][1] == "不指定"
    opts = planner.options_for(_box({"图.dwg": "drawing"}), "xlsx")
    assert opts[0] == ("", "图纸清单（玻璃 / 小图 / 图号对照）", True)
    assert [o[0] for o in opts[1:3]] == [planner.TAKEOFF, planner.DETAIL_TAKEOFF]
