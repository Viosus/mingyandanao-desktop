"""核对结果的显示层与「回原文定位」（2026-09-14 用户「晦涩难懂」+「能在文档中找到」）。

`bll/check/present.py` 只做字符串加工（纯函数、零 IO）；
`bll/check/locate.py` 负责「点这一条要打开什么、停在哪」（会读磁盘、会查库）。
两边共同的铁律：**每一步降级都如实说到哪一层，绝不编一个行号**。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.check.locate import find_row_in_xls, plan_for  # noqa: E402
from bll.check.present import (  # noqa: E402
    bucket_of,
    clip,
    count_buckets,
    split_where,
    where_tooltip,
)

SAMPLES = ROOT / "samples"
PRICED = SAMPLES / "26.8.13山东冠鲁歇甲城料单带单价.xls"


# ---------------------------------------------------------------- 出处怎么拆

def test_material_where_loses_the_path_but_keeps_everything_else() -> None:
    """位置列原先以 60 字符绝对路径打头，有用的那半正好被 320px 列宽截掉。"""
    where = r"料单「E:\GlassAgents出差包\明之言ERPF系统\samples\26.8.13山东冠鲁歇甲城料单带单价.xls」/1-玻璃单/表尾备注"
    at_file, at = split_where(where)
    assert at_file == "26.8.13山东冠鲁歇甲城料单带单价.xls"
    assert at == "1-玻璃单 · 表尾备注"
    assert "\\" not in at_file and "\\" not in at, "两列都不许再出现路径分隔符"
    # 全貌必须有地方看得到（铁律 3：缩写不等于把信息藏了）
    assert where in where_tooltip(where)


def test_where_tooltip_is_data_only() -> None:
    """出处的悬停只装数据（2026-10-04）：两样都空就是空串，不再回一句带猜测的解释
    （「多半是『这一项没核成』…」——铁律 12 里的说明，核对页早就不摆它了）。"""
    assert where_tooltip("") == ""
    assert where_tooltip("", source_file="") == ""
    assert where_tooltip("", source_file=r"D:\x\ReportServer.pdf") == r"文件：D:\x\ReportServer.pdf"
    said = where_tooltip("任务单 JX260802009.1/楼层编号 BL-101", source_file=r"D:\x\ReportServer.pdf")
    assert said == "出处：任务单 JX260802009.1/楼层编号 BL-101\n文件：D:\\x\\ReportServer.pdf"


def test_task_sheet_where_takes_the_file_name_from_source_file() -> None:
    """任务单的 where 里没有路径，文件名只能靠 source_file 补。

    2026-10-23 起出处写「生产任务单 <订单号>（第 N 页）」；库里老的「任务单 <任务单号>」显示时也换成订单号
    （任务单号不再当号上屏），原串照旧在悬停的「出处」里。"""
    at_file, at = split_where("生产任务单 JX260802009（第 12 页）/楼层编号 BL-101",
                              source_file=r"D:\x\ReportServer.pdf")
    assert at_file == "ReportServer.pdf"
    assert at == "生产任务单 JX260802009（第 12 页） · 楼层编号 BL-101"
    at_file, at = split_where("任务单 JX260802009.1/楼层编号 BL-101",
                              source_file=r"D:\x\ReportServer.pdf")
    assert at_file == "ReportServer.pdf"
    assert at == "生产任务单 JX260802009 · 楼层编号 BL-101"
    # 老出处里认不出订单号的不把那串号摆出来
    assert split_where("任务单 ABC-1/订序 3") == ("", "生产任务单 · 订序 3")
    # 合同：纸面合同号不再读，老出处里的合同号也不上屏
    assert split_where("合同 20260814051-1") == ("", "合同")
    assert split_where(r"合同 D:\x\加工承揽合同.xls") == ("加工承揽合同.xls", "合同")


def test_unknown_shapes_are_handed_over_whole() -> None:
    """认不出的形态一律原样端出来——宁可难看，不许丢字（铁律 3）。"""
    for raw in ("料单 × 关联任务单 汇总", "config/check_rules.yaml", "核对框 1 × 核对框 2"):
        at_file, at = split_where(raw)
        assert at_file == "" and at == raw
    assert split_where("") == ("", "")


def test_cross_box_pair_is_split_on_both_sides() -> None:
    """跨框出处是「A　对　B」（全角空格），两边各拆一次。"""
    where = ("核对框1 / 料单「a.xls」/1-玻璃单/玻璃编号 BL-101　对　"
             "核对框2 / 料单「b.xls」/1-玻璃单/玻璃编号 BL-101")
    at_file, _at = split_where(where)
    assert at_file == "" or "对" in at_file or at_file in ("a.xls", "b.xls")
    assert "BL-101" in _at


def test_clip_never_cuts_when_it_does_not_have_to() -> None:
    assert clip("短句", 40) == "短句"
    assert clip("", 40) == ""
    assert clip("一二三四五", 3) == "一二三…"
    assert clip("一二三四五", 0) == "一二三四五", "limit<=0 视为不截"


# ---------------------------------------------------------------- 分区与结论

def test_not_checked_is_a_bucket_of_its_own() -> None:
    """「XX未提供，无法核对」不是发现，是这次没查成。"""
    assert bucket_of("info") == "cannot_check"
    assert bucket_of("error") == "todo" and bucket_of("warning") == "todo"
    assert bucket_of("认不出的级别") == "todo", "认不出就摆在人眼前，不许收进折叠区"


def test_counts_are_counted_not_guessed() -> None:
    rows = [{"severity": "error"}] * 2 + [{"severity": "warning"}] + [{"severity": "info"}] * 9
    n = count_buckets(rows)
    assert (n["error"], n["warning"], n["todo"], n["cannot_check"]) == (2, 1, 3, 9)


# ---------------------------------------------------------------- 回原文定位

@pytest.mark.skipif(not PRICED.is_file(), reason="要真实样例料单")
def test_row_number_is_found_by_rescanning_the_sheet() -> None:
    """行号在库里根本没有，靠工作表名 + 玻璃编号现场重扫找回来。"""
    row_no, why = find_row_in_xls(PRICED, "1-玻璃单", "BL-101")
    assert row_no == 5 and not why          # 表头两行 + 第一条明细
    row_no, why = find_row_in_xls(PRICED, "1-玻璃单", "BL-105")
    assert row_no == 9 and not why


@pytest.mark.skipif(not PRICED.is_file(), reason="要真实样例料单")
def test_missing_things_are_reported_not_invented() -> None:
    """找不到就说找不到。**绝不退回一个差不多的行号**（铁律 3）。"""
    row_no, why = find_row_in_xls(PRICED, "1-玻璃单", "根本没有这个号")
    assert row_no is None and "没找到" in why
    row_no, why = find_row_in_xls(PRICED, "没有这张表", "BL-101")
    assert row_no is None and "没有叫" in why
    row_no, why = find_row_in_xls(PRICED, "1-玻璃单", "")
    assert row_no is None and "只能定位到工作表" in why


@pytest.mark.skipif(not PRICED.is_file(), reason="要真实样例料单")
def test_plan_walks_down_the_ladder_honestly() -> None:
    """定位到行 → 只到表 → 只到文件 → 什么都没有，四档各说各的话。"""
    base = {"source_file": str(PRICED)}

    at_row = plan_for(dict(base, where=f"料单「{PRICED}」/1-玻璃单/玻璃编号 BL-105"), None)
    assert at_row.ok and at_row.depth == "row" and at_row.row_no == 9
    assert at_row.sheet_name == "1-玻璃单" and "第 9 行" in at_row.said

    at_sheet = plan_for(dict(base, where=f"料单「{PRICED}」/1-玻璃单/表尾备注"), None)
    assert at_sheet.ok and at_sheet.depth == "sheet" and at_sheet.row_no is None

    nothing = plan_for({"where": "料单 × 关联任务单 汇总"}, None)
    assert not nothing.ok and "哪份文件" in nothing.said


@pytest.mark.skipif(not PRICED.is_file(), reason="要真实样例料单")
def test_rows_beyond_the_preview_limit_are_not_faked() -> None:
    """命中行超出内置表格的显示上限时，**不假装跳到了**。"""
    cfg = {"locate": {"excel": {"preview_max_rows": 3}}}
    plan = plan_for({"source_file": str(PRICED),
                     "where": f"料单「{PRICED}」/1-玻璃单/玻璃编号 BL-105"}, None, cfg=cfg)
    assert plan.depth == "sheet" and plan.row_no is None
    assert "第 9 行" in plan.said and "跳不过去" in plan.said
    # 2026-09-28 铁律 12：原先还接「请在 Excel 编辑页点「用电脑程序打开」」，那是下一步，删了
    assert "请" not in plan.said and "用电脑程序打开" not in plan.said


def test_formats_we_cannot_locate_into_say_so(tmp_path) -> None:
    """图片、DWG 定位不了——如实说，不含糊。"""
    for name, must in (("扫描件.jpg", "标不出具体位置"), ("图纸.dwg", "CAD")):
        f = tmp_path / name
        f.write_bytes(b"x")
        plan = plan_for({"source_file": str(f), "where": ""}, None)
        assert plan.ok and must in plan.said


def test_dxf_plan_hands_the_drawing_to_cad_and_names_the_drawing_no(tmp_path) -> None:
    """2026-09-28 读图纠错整个删掉：DXF 与 DWG 一样交给 CAD，CAD 里停不到图号上。

    那句话不许再说「把视野挪到图号」（那张图已经没了，是假话），也不许以「已打开」开头
    （打没打开要等 open_in_cad 回话）；图号是数据，要写出来。
    """
    f = tmp_path / "加工图.dxf"
    f.write_bytes(b"0\nEOF\n")
    plan = plan_for({"source_file": str(f), "where": "图号 BLJG-201 料单点名了，图纸里没有"}, None)
    assert plan.ok and plan.kind == "dxf" and plan.path == str(f)
    assert plan.drawing_no == "BLJG-201" and "BLJG-201" in plan.said
    assert plan.depth == "file"
    assert "视野" not in plan.said and not plan.said.startswith("已打开")
    assert "CAD" in plan.said

    bare = plan_for({"source_file": str(f), "where": ""}, None)
    assert bare.ok and bare.drawing_no == "" and "视野" not in bare.said and "CAD" in bare.said


def test_pdf_page_comes_from_the_column_that_was_always_there(tmp_path) -> None:
    """任务单的页码不是新存的——`task_sheets.page_no` 解析时就落库了。

    `rules._ts_where` 手里拿着 `ts` 却只写单号，页码一步之遥没人用。
    现在点的时候按单号回查，**老数据一样管用**（这正是不新增列的好处）。
    """
    from bll.check.locate import page_of_task_sheet
    from bll.store import db as db_mod

    conn = db_mod.connect(str(tmp_path / "p.db"))
    try:
        conn.execute("INSERT INTO task_sheets(task_no, page_no, file_id)"
                     " VALUES('JX260802009.1', 12, 7)")
        conn.commit()
        assert page_of_task_sheet(conn, "JX260802009.1") == 12
        assert page_of_task_sheet(conn, "JX260802009.1", 7) == 12
        # 查不到就返回 None，**绝不退回第 1 页凑数**
        assert page_of_task_sheet(conn, "没有这张单") is None
        assert page_of_task_sheet(conn, "") is None
        assert page_of_task_sheet(None, "JX260802009.1") is None
    finally:
        conn.close()


def test_pdf_plan_says_it_cannot_find_the_page_rather_than_guessing(tmp_path) -> None:
    """页码查不到时如实说定位不到第几页（及原因），不假装停在第 1 页。

    2026-09-28 铁律 12：原先接的「请自己翻一下」是下一步的尾巴，删了；
    这里改钉「定位不到」这件事本身与它的原因。
    """
    from bll.check.locate import plan_for
    from bll.store import db as db_mod

    pdf = tmp_path / "ReportServer.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    conn = db_mod.connect(str(tmp_path / "p.db"))
    try:
        plan = plan_for({"source_file": str(pdf),
                         "where": "任务单 JX260802009.1/楼层编号 BL-101"}, conn)
        assert plan.ok and plan.kind == "pdf"
        assert plan.page is None and plan.depth == "file"
        assert "定位不到" in plan.said and "没记下这张生产任务单的页码" in plan.said
        assert "请" not in plan.said and "自己翻" not in plan.said

        conn.execute("INSERT INTO task_sheets(task_no, page_no) VALUES('JX260802009.1', 12)")
        conn.commit()
        plan = plan_for({"source_file": str(pdf),
                         "where": "任务单 JX260802009.1/楼层编号 BL-101"}, conn)
        assert plan.page == 12 and plan.depth == "page" and "第 12 页" in plan.said
        assert "JX260802009.1" not in plan.said and "生产任务单 JX260802009" in plan.said
    finally:
        conn.close()


def test_new_task_sheet_where_carries_its_page(tmp_path) -> None:
    """2026-10-23 起出处里写着页码（`rules.task_sheet_label`）：不连库也停得到那一页，点亮订单号。"""
    from bll.check.locate import first_page_of_order, plan_for, task_sheet_of
    from bll.store import db as db_mod

    assert task_sheet_of("生产任务单 JX260802009（第 12 页）/楼层编号 BL-101") == ("JX260802009", 12)
    assert task_sheet_of("任务单 JX260802009.1/楼层编号 BL-101") == ("JX260802009", None)
    assert task_sheet_of("生产任务单「ReportServer.pdf」（第 3 页）") == ("", 3)
    assert task_sheet_of("料单「a.xls」/1-玻璃单/玻璃编号 A-1") == ("", None)

    pdf = tmp_path / "ReportServer.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    plan = plan_for({"source_file": str(pdf), "where": "生产任务单 JX260802009（第 12 页）"})
    assert plan.page == 12 and plan.depth == "page"
    assert plan.highlight == "JX260802009"
    assert "生产任务单 JX260802009 在这一页" in plan.said

    conn = db_mod.connect(str(tmp_path / "p.db"))
    try:
        for no, page in (("JX260802009.2", 14), ("JX260802009.1", 12), ("JX260802010.1", 3)):
            conn.execute("INSERT INTO task_sheets(task_no, page_no, file_id) VALUES(?, ?, 7)", (no, page))
        conn.commit()
        assert first_page_of_order(conn, "JX260802009", 7) == 12      # 几张分单取最前那一页
        assert first_page_of_order(conn, "JX260802009", 8) is None
        assert first_page_of_order(conn, "JX999999999", 7) is None
        assert first_page_of_order(None, "JX260802009", 7) is None
    finally:
        conn.close()
