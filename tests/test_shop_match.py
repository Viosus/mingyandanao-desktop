# -*- coding: utf-8 -*-
"""车间草稿本：图纸页对到任务单行（`bll/shop/match.py`）的判定表，一行一条钉着（2026-12-02）。

用户拍板的判定表（别改松）：
| 0 | 排单的人指定（行 / 整张任务单 / 这张没有图） | pin | 给 |
| 1 | 行上的图号 = 图框图号，整词相等，全订单只对上一张 | ref | 自动给 |
| 1' | 对上好几张 | ref-many | 全列出、pending |
| 2 | 楼层编号 = 图上玻璃编号：它的加工图号对上的图框；没有加工图号给它所在的小图 | glass | pending |
| 3 | PDF 页的文字里整词出现这个图号（太多页都有的不算） | pdf | pending |
| 3' | 扫描页 / 图片图签上认出的图号整词相等（2026-12-07，`scan_refs`） | scan | pending |
| 4 | 读不出的、都不中（图片页上没认出图号的也是） | 留给人工 |
另：`all` = 这一单的图纸全给每张任务单；`checked` = 核过的页不再 pending。

`match_order` 是纯函数：索引是手搭的 `DrawingIndex`，不读一份图。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.shop import config as shop_config  # noqa: E402
from bll.shop import drawing_index as dx  # noqa: E402
from bll.shop import manifest as mf  # noqa: E402
from bll.shop import match, model, refs  # noqa: E402

CONF = shop_config.settings({})


def _page(n: int, ref: str = "", *, glass=(), glass_refs=None, tokens=(), title: str = "") -> dx.DrawingPage:
    return dx.DrawingPage(page_no=n, title=title or (f"{ref} 幕墙玻璃加工图" if ref else f"第 {n} 页"), ref=ref,
                          glass_nos=list(glass), glass_refs=dict(glass_refs or {}), tokens=list(tokens))


def _index(file_id: int, sha: str, pages, *, kind: str = dx.KIND_DWG, name: str = "", glass_refs=None,
           ok: bool = True) -> dx.DrawingIndex:
    return dx.DrawingIndex(file_id=file_id, sha=sha * 64, name=name or f"图纸{file_id}.dwg", kind=kind, ok=ok,
                           pages=list(pages), mode=dx.MODE_SHEET if kind == dx.KIND_DWG else "",
                           glass_refs=dict(glass_refs or {}))


def _task(task_no: str, *rows) -> model.ShopTask:
    """rows：(楼层编号, 加工要求) 一行一对。"""
    task = model.ShopTask(task_no=task_no, order_no=task_no.split(".")[0], flow=["切割", "磨边", "钢化"])
    for i, (glass, req) in enumerate(rows, start=1):
        task.rows.append(model.TaskRow(seq=i, glass_no=glass, width_mm=1000 + i, height_mm=2000, qty=1,
                                       process_req=req, drawing_refs=refs.refs_in(req)))
    model.assign_row_keys(task.rows)
    return task


def _run(tasks, indexes, pins=None) -> dict:
    return match.match_order(tasks, indexes, pins or {}, conf=CONF)


def _links(m: match.TaskMatch) -> dict:
    return {link.page_key: link for link in m.links}


# ---------------------------------------------------------------- 第 1 条：图号对上图框

def test_a_ref_that_meets_exactly_one_frame_is_given_without_asking() -> None:
    frames = _index(7, "a", [_page(1, "BLJG-201"), _page(2, "BLJG-202")])
    task = _task("JX260801004.1", ("BL-01", "精磨边 图号：BLJG-201"), ("BL-02", "精磨边"))
    m = _run([task], [frames])["JX260801004.1"]
    key = frames.page_key(1)
    assert m.rows[task.rows[0].row_key] == [key]
    assert m.rows[task.rows[1].row_key] == [], "没写图号的行没有图纸——这是常态，不是错"
    link = _links(m)[key]
    assert (link.how, link.pending) == (mf.HOW_REF, False)
    assert (link.file_id, link.file_sha, link.page_no, link.title) == (7, "a" * 64, 1, "BLJG-201 幕墙玻璃加工图")
    assert mf.HOW_REF in mf.AUTO_RELEASE
    assert not m.unmatched_refs and not m.no_drawing


def test_one_ref_on_several_frames_lists_them_all_and_waits_for_the_planner() -> None:
    """真图 59 个图框只有 46 个不同图号（副框图沿用玻璃编号的图号）：一号多图如实摆，不替人挑。"""
    frames = _index(7, "a", [_page(1, "BLJG-201", title="BLJG-201 幕墙玻璃加工图"),
                             _page(2, "BLJG-201", title="BLJG-201 玻璃副框加工图"), _page(3, "BLJG-202")])
    task = _task("JX260801004.1", ("BL-01", "图号：BLJG-201"))
    m = _run([task], [frames])["JX260801004.1"]
    keys = [frames.page_key(1), frames.page_key(2)]
    assert m.rows[task.rows[0].row_key] == keys
    assert [(link.page_key, link.how, link.pending) for link in m.links] == [(k, mf.HOW_REF_MANY, True) for k in keys]
    assert mf.HOW_REF_MANY not in mf.AUTO_RELEASE


def test_the_same_ref_in_two_files_is_also_several() -> None:
    old, new = _index(7, "a", [_page(1, "BLJG-201")]), _index(8, "b", [_page(1, "BLJG-201")])
    task = _task("JX260801004.1", ("BL-01", "图号：BLJG-201"))
    m = _run([task], [old, new])["JX260801004.1"]
    assert {(link.file_id, link.how, link.pending) for link in m.links} == {(7, mf.HOW_REF_MANY, True),
                                                                           (8, mf.HOW_REF_MANY, True)}


def test_the_same_content_registered_twice_counts_once() -> None:
    """同一份内容登记了两个文件编号（指纹一样）：页键是同一个，不算「对上好几张」。"""
    one, again = _index(7, "a", [_page(1, "BLJG-201")]), _index(9, "a", [_page(1, "BLJG-201")])
    task = _task("JX260801004.1", ("BL-01", "图号：BLJG-201"))
    m = _run([task], [one, again])["JX260801004.1"]
    assert [(link.file_id, link.how, link.pending) for link in m.links] == [(7, mf.HOW_REF, False)]


def test_refs_meet_whole_words_only() -> None:
    """BLJG-1 不许对上 BLJG-10，反过来也不许。"""
    frames = _index(7, "a", [_page(1, "BLJG-10"), _page(2, "BLJG-100")])
    task = _task("JX260801004.1", ("BL-01", "图号：BLJG-1"), ("BL-02", "图号：BLJG-10"))
    m = _run([task], [frames])["JX260801004.1"]
    assert m.rows[task.rows[0].row_key] == []
    assert m.rows[task.rows[1].row_key] == [frames.page_key(1)]
    assert m.unmatched_refs == ["BLJG-1"]


def test_a_ref_with_a_process_word_in_front_meets_the_bare_frame_number() -> None:
    """「图号：飞边FKJG-106J」对上图框 FKJG-106J；全角、小写、带空格的写法也是同一个号。"""
    frames = _index(7, "a", [_page(1, "FKJG-106J"), _page(2, "BLJG-201")])
    task = _task("JX260801004.2", ("BL-01", "图号：飞边FKJG-106J"), ("BL-02", "图号： bljg－201"))
    m = _run([task], [frames])["JX260801004.2"]
    assert m.rows[task.rows[0].row_key] == [frames.page_key(1)]
    assert m.rows[task.rows[1].row_key] == [frames.page_key(2)]
    assert all(link.how == mf.HOW_REF and not link.pending for link in m.links)


def test_two_refs_on_one_row_are_judged_one_by_one() -> None:
    frames = _index(7, "a", [_page(1, "A-01"), _page(2, "A-02"), _page(3, "A-02")])
    task = _task("JX260801004.1", ("BL-01", "图号: A-01/A-02"))
    m = _run([task], [frames])["JX260801004.1"]
    got = _links(m)
    assert m.rows[task.rows[0].row_key] == [frames.page_key(1), frames.page_key(2), frames.page_key(3)]
    assert (got[frames.page_key(1)].how, got[frames.page_key(1)].pending) == (mf.HOW_REF, False)
    assert all(got[frames.page_key(n)].how == mf.HOW_REF_MANY and got[frames.page_key(n)].pending for n in (2, 3))


# ---------------------------------------------------------------- 第 2 条：楼层编号经图上的玻璃编号

def test_a_glass_number_leads_to_the_frame_of_its_drawing_number() -> None:
    """编号图上 BL-101 写着加工图号 BLJG-201，加工图在另一份文件里：对上那个图框，等排单的人点过。"""
    numbering = _index(5, "c", [_page(1, glass=["BL-101", "BL-102"], glass_refs={"BL-101": "BLJG-201"},
                                      title="A轴立面图")], glass_refs={"BL-101": "BLJG-201", "BL-999": "BLJG-202"})
    frames = _index(7, "a", [_page(1, "BLJG-201"), _page(2, "BLJG-202")])
    task = _task("JX260801004.1", ("BL-101；异形", "精磨边"), ("bl-999", ""))
    m = _run([task], [numbering, frames])["JX260801004.1"]
    assert m.rows[task.rows[0].row_key] == [frames.page_key(1)], "楼层编号剥掉「；异形」再比；有加工图号就不给立面图"
    assert m.rows[task.rows[1].row_key] == [frames.page_key(2)], "一张小图都不落的那一片，加工图号照样拿去对图框"
    assert all((link.how, link.pending) == (mf.HOW_GLASS, True) for link in m.links)
    assert mf.HOW_GLASS not in mf.AUTO_RELEASE


def test_a_glass_number_without_a_drawing_number_gets_the_sheet_it_sits_on() -> None:
    numbering = _index(5, "c", [_page(1, glass=["BL-101"], title="A轴立面图"), _page(2, glass=["BL-102"], title="B轴立面图")])
    task = _task("JX260801004.1", ("BL-102", ""))
    m = _run([task], [numbering])["JX260801004.1"]
    assert m.rows[task.rows[0].row_key] == [numbering.page_key(2)]
    assert [(link.title, link.how, link.pending) for link in m.links] == [("B轴立面图", mf.HOW_GLASS, True)]


def test_a_drawing_number_that_meets_no_frame_gives_nothing() -> None:
    """按字面：写了加工图号而哪个图框都没对上，不退到它所在的立面图。"""
    numbering = _index(5, "c", [_page(1, glass=["BL-101"], glass_refs={"BL-101": "BLJG-201"})])
    task = _task("JX260801004.1", ("BL-101", ""))
    m = _run([task], [numbering])["JX260801004.1"]
    assert m.links == [] and m.rows[task.rows[0].row_key] == []


def test_glass_numbers_meet_whole_words_only() -> None:
    numbering = _index(5, "c", [_page(1, glass=["BL-10"])])
    task = _task("JX260801004.1", ("BL-1", ""), ("BL-100", ""), ("", ""))
    assert _run([task], [numbering])["JX260801004.1"].links == []


# ---------------------------------------------------------------- 第 3 条：PDF 页上的词

def test_a_pdf_page_that_carries_the_ref_as_a_whole_word_is_pending() -> None:
    pdf = _index(9, "d", [_page(1, tokens=["BLJG-2010", "A-01"]), _page(2, tokens=["BLJG-201", "FKJG-106J"])],
                 kind=dx.KIND_PDF, name="加工图.pdf")
    task = _task("JX260801004.1", ("BL-01", "图号：BLJG-201"), ("BL-02", "图号：飞边FKJG-106J"), ("BL-03", "图号：BLJG-20"))
    m = _run([task], [pdf])["JX260801004.1"]
    key = pdf.page_key(2)
    assert m.rows[task.rows[0].row_key] == [key] and m.rows[task.rows[1].row_key] == [key]
    assert m.rows[task.rows[2].row_key] == [], "BLJG-20 不对上 BLJG-201 / BLJG-2010"
    assert [(link.page_key, link.how, link.pending) for link in m.links] == [(key, mf.HOW_PDF, True)]
    assert m.unmatched_refs == ["BLJG-20"]
    assert mf.HOW_PDF not in mf.AUTO_RELEASE


def test_a_word_on_too_many_pages_of_one_pdf_is_not_a_match() -> None:
    """同一份 PDF 里超过 `match.pdf_token_max_pages` 页都有这个图号：多半是目录、页眉，不算。"""
    limit = CONF["match"]["pdf_token_max_pages"]
    busy = _index(9, "d", [_page(n, tokens=["BLJG-201"]) for n in range(1, limit + 2)], kind=dx.KIND_PDF)
    fine = _index(10, "e", [_page(n, tokens=["BLJG-201"]) for n in range(1, limit + 1)], kind=dx.KIND_PDF)
    task = _task("JX260801004.1", ("BL-01", "图号：BLJG-201"))
    m = _run([task], [busy, fine])["JX260801004.1"]
    assert [link.file_id for link in m.links] == [10] * limit
    assert _run([task], [busy])["JX260801004.1"].unmatched_refs == ["BLJG-201"]


def test_pictures_and_unread_files_are_left_to_the_planner() -> None:
    """图片（含扫描件）页上的词不拿来对；读不出的文件一页都没有。"""
    picture = _index(11, "f", [_page(1, tokens=["BLJG-201"], glass=[])], kind=dx.KIND_IMAGE, name="照片.jpg")
    broken = _index(12, "0", [], ok=False)
    task = _task("JX260801004.1", ("BL-01", "图号：BLJG-201"))
    matches = _run([task], [picture, broken])
    m = matches["JX260801004.1"]
    assert m.links == [] and m.unmatched_refs == ["BLJG-201"]
    assert [(i.file_id, p.page_no) for i, p in match.unused_pages([picture, broken], matches)] == [(11, 1)]


# ---------------------------------------------------------------- 第 3' 条：扫描页图签上认出的图号（2026-12-07）

def _scanned(file_id: int, sha: str, refs_by_page: dict) -> dx.DrawingIndex:
    pages = []
    for n, ref in refs_by_page.items():
        page = _page(n)
        page.scan_ref = ref
        pages.append(page)
    return _index(file_id, sha, pages, kind=dx.KIND_IMAGE, name="图纸外视图.pdf")


def test_a_ref_read_off_a_scanned_title_block_meets_its_page_but_waits() -> None:
    """金晶那一单：每行写「图号：G05-050」，图纸是 56 页整页图片；图签上认出来的图号整词相等才对，恒等排单的人核过。"""
    scan = _scanned(20, "c", {1: "G05-017", 2: "G05-049", 3: ""})
    task = _task("JX261205011.1", ("G05-017/2缺", "图号：G05-017"), ("G05-0490", "图号：G05-0490"))
    m = _run([task], [scan])["JX261205011.1"]
    link = _links(m)[scan.page_key(1)]
    assert m.rows[task.rows[0].row_key] == [scan.page_key(1)]
    assert (link.how, link.pending) == (mf.HOW_SCAN, True)
    assert mf.HOW_SCAN not in mf.AUTO_RELEASE and mf.HOW_ZH[mf.HOW_SCAN] == "图签上认出"
    assert m.rows[task.rows[1].row_key] == [], "G05-0490 不对上 G05-049：整词相等，不做子串"
    assert m.unmatched_refs == ["G05-0490"]
    checked = _run([task], [scan], {"checked": {"JX261205011.1": [scan.page_key(1)]}})["JX261205011.1"]
    assert not _links(checked)[scan.page_key(1)].pending, "核过一下就给工人"


def test_a_ref_read_off_two_scanned_pages_lists_both() -> None:
    scan = _scanned(20, "c", {1: "G05-017", 2: "g05-017"})
    task = _task("JX261205011.1", ("G05-017/2缺", "图号：G05-017"))
    m = _run([task], [scan])["JX261205011.1"]
    assert m.rows[task.rows[0].row_key] == [scan.page_key(1), scan.page_key(2)]
    assert all(link.pending for link in m.links)


def test_a_frame_match_outranks_a_scanned_read_of_the_same_ref() -> None:
    frames = _index(7, "a", [_page(1, "G05-017")])
    scan = _scanned(20, "c", {1: "G05-017"})
    task = _task("JX261205011.1", ("G05-017/2缺", "图号：G05-017"))
    m = _run([task], [frames, scan])["JX261205011.1"]
    assert m.rows[task.rows[0].row_key] == [frames.page_key(1), scan.page_key(1)]
    assert _links(m)[frames.page_key(1)].how == mf.HOW_REF


# ---------------------------------------------------------------- 第 0 条：排单的人指定

def test_pins_on_a_row_on_a_sheet_and_no_drawing_at_all() -> None:
    frames = _index(7, "a", [_page(1, "BLJG-201"), _page(2, "BLJG-202"), _page(3, "BLJG-203")])
    picture = _index(11, "f", [_page(1)], kind=dx.KIND_IMAGE, name="照片.jpg")
    one = _task("JX260801004.1", ("BL-01", "图号：BLJG-201"), ("BL-02", ""))
    two = _task("JX260801004.2", ("BL-03", ""))
    three = _task("JX260801004.3", ("BL-04", "图号：BLJG-203"))
    pins = {"rows": {"JX260801004.1": {one.rows[1].row_key: [picture.page_key(1), "d" + "9" * 20 + "p4"]}},
            "sheets": {"jx260801004.2": [frames.page_key(2)]},
            "none": ["JX260801004.3"]}
    got = _run([one, two, three], [frames, picture], pins)

    m1 = got["JX260801004.1"]
    assert m1.rows[one.rows[0].row_key] == [frames.page_key(1)]
    assert m1.rows[one.rows[1].row_key] == [picture.page_key(1)], "行上指定的页：图片也行"
    assert (_links(m1)[picture.page_key(1)].how, _links(m1)[picture.page_key(1)].pending) == (mf.HOW_PIN, False)
    assert m1.stale_pins == ["d" + "9" * 20 + "p4"], "指定的页不在这一单的图纸里了（图纸换过）：不挂、记下来"

    m2 = got["JX260801004.2"]
    assert [(link.page_key, link.how, link.pending) for link in m2.links] == [(frames.page_key(2), mf.HOW_PIN, False)]
    assert m2.rows[two.rows[0].row_key] == [], "整张任务单的指定不挂到哪一行上"

    m3 = got["JX260801004.3"]
    assert m3.no_drawing and m3.links == [] and m3.unmatched_refs == []
    assert m3.rows == {three.rows[0].row_key: []}, "标了「这张没有图」：自动对上的也不挂"
    assert mf.HOW_PIN in mf.AUTO_RELEASE


def test_a_pin_outranks_what_the_rules_found_for_the_same_page() -> None:
    frames = _index(7, "a", [_page(1, "BLJG-201"), _page(2, "BLJG-201")])
    task = _task("JX260801004.1", ("BL-01", "图号：BLJG-201"))
    pins = {"rows": {"JX260801004.1": {task.rows[0].row_key: [frames.page_key(2)]}}}
    m = _run([task], [frames], pins)["JX260801004.1"]
    got = _links(m)
    assert m.rows[task.rows[0].row_key] == [frames.page_key(2), frames.page_key(1)], "行上的页照判定表的先后：指定的在前"
    assert (got[frames.page_key(2)].how, got[frames.page_key(2)].pending) == (mf.HOW_PIN, False)
    assert (got[frames.page_key(1)].how, got[frames.page_key(1)].pending) == (mf.HOW_REF_MANY, True)


def test_checked_pages_stop_waiting() -> None:
    frames = _index(7, "a", [_page(1, "BLJG-201"), _page(2, "BLJG-201")])
    task = _task("JX260801004.1", ("BL-01", "图号：BLJG-201"))
    other = _task("JX260801004.2", ("BL-02", "图号：BLJG-201"))
    pins = {"checked": {"JX260801004.1": [frames.page_key(1), "d-not-here"]}}
    got = _run([task, other], [frames], pins)
    mine = _links(got["JX260801004.1"])
    assert (mine[frames.page_key(1)].how, mine[frames.page_key(1)].pending) == (mf.HOW_REF_MANY, False)
    assert mine[frames.page_key(2)].pending
    assert all(link.pending for link in got["JX260801004.2"].links), "核过只管那一张任务单"


def test_all_gives_every_usable_page_to_every_task() -> None:
    frames = _index(7, "a", [_page(1, "BLJG-201"), _page(2, "BLJG-202")])
    numbering = _index(5, "c", [_page(1, glass=["BL-02"], title="A轴立面图")])
    picture = _index(11, "f", [_page(1)], kind=dx.KIND_IMAGE, name="照片.jpg")
    broken = _index(12, "0", [], ok=False)
    one = _task("JX260801004.1", ("BL-01", "图号：BLJG-201"), ("BL-02", ""))
    two = _task("JX260801004.2", ("BL-03", ""))
    none = _task("JX260801004.3", ("BL-04", ""))
    got = _run([one, two, none], [frames, numbering, picture, broken], {"all": True, "none": ["JX260801004.3"]})
    every = {frames.page_key(1), frames.page_key(2), numbering.page_key(1), picture.page_key(1)}
    for no in ("JX260801004.1", "JX260801004.2"):
        assert {link.page_key for link in got[no].links} == every
        assert not any(link.pending for link in got[no].links)
    how = {link.page_key: link.how for link in got["JX260801004.1"].links}
    assert how[frames.page_key(1)] == mf.HOW_REF and how[numbering.page_key(1)] == mf.HOW_GLASS, "怎么对上的照最靠前的那一条"
    assert how[frames.page_key(2)] == mf.HOW_ALL and how[picture.page_key(1)] == mf.HOW_ALL
    assert {link.how for link in got["JX260801004.2"].links} == {mf.HOW_ALL}
    assert got["JX260801004.2"].rows[two.rows[0].row_key] == [], "整单全给不挂到行上"
    assert got["JX260801004.3"].links == [], "「这张没有图」压过整单全给"
    assert mf.HOW_ALL in mf.AUTO_RELEASE


# ---------------------------------------------------------------- 同一个项目另几单的图纸（2026-12-07）

def test_drawings_borrowed_from_another_order_of_the_project_always_wait_for_the_planner() -> None:
    """用户：「一个项目可以挂多个订单。一个文件属于一个项目」——金晶四张订单共用一份图纸，图只放在一单的文件夹里。
    借来的图照样对，对上了也只给排单的人看；排单的人指定的、核过的才给。"""
    own = _index(7, "a", [_page(1, "BLJG-201")])
    lent = _index(20, "b", [_page(1, "G05-050"), _page(2, "G05-051"), _page(3, glass=["BL-09"], title="立面图")])
    task = _task("JX261205009.1", ("BL-01", "图号：BLJG-201"), ("BL-02", "图号：G05-050"), ("BL-09", ""))
    borrowed = {20: "JX261205012"}
    m = match.match_order([task], [own, lent], {}, conf=CONF, borrowed=borrowed)["JX261205009.1"]
    got = _links(m)
    assert (got[own.page_key(1)].how, got[own.page_key(1)].pending, got[own.page_key(1)].from_order) ==         (mf.HOW_REF, False, "")
    assert (got[lent.page_key(1)].how, got[lent.page_key(1)].pending, got[lent.page_key(1)].from_order) ==         (mf.HOW_REF, True, "JX261205012"), "图号唯一对上也要等核过：是别的订单文件夹里的图"
    assert got[lent.page_key(3)].pending and got[lent.page_key(3)].how == mf.HOW_GLASS
    assert lent.page_key(2) not in got, "只挂对上的那几页，不是整份都给"

    checked = match.match_order([task], [own, lent], {"checked": {"JX261205009.1": [lent.page_key(1)]}},
                                conf=CONF, borrowed=borrowed)["JX261205009.1"]
    assert not _links(checked)[lent.page_key(1)].pending
    pinned = match.match_order([task], [own, lent], {"sheets": {"JX261205009.1": [lent.page_key(2)]}},
                               conf=CONF, borrowed=borrowed)["JX261205009.1"]
    assert (_links(pinned)[lent.page_key(2)].how, _links(pinned)[lent.page_key(2)].pending) == (mf.HOW_PIN, False)


def test_all_for_this_order_does_not_hand_out_borrowed_drawings_and_own_copies_win() -> None:
    own = _index(7, "a", [_page(1, "BLJG-201")])
    lent = _index(20, "b", [_page(1, "G05-050")])
    same_as_own = _index(21, "a", [_page(1, "BLJG-201")])        # 同一份内容在别的订单里也登记了一份：算本单的
    task = _task("JX261205009.1", ("BL-01", "图号：BLJG-201"))
    got = match.match_order([task], [own, lent, same_as_own], {"all": True}, conf=CONF,
                            borrowed={20: "JX261205012", 21: "JX261205012"})["JX261205009.1"]
    links = _links(got)
    assert set(links) == {own.page_key(1)}, "整单全给只给本单文件夹里的图"
    assert (links[own.page_key(1)].file_id, links[own.page_key(1)].from_order, links[own.page_key(1)].pending) ==         (7, "", False)


# ---------------------------------------------------------------- 几张任务单、没用上的页

def test_one_page_used_by_two_tasks_carries_the_same_key() -> None:
    frames = _index(7, "a", [_page(1, "BLJG-201"), _page(2, "BLJG-202")])
    one = _task("JX260801004.1", ("BL-01", "图号：BLJG-201"))
    two = _task("JX260801004.2", ("BL-01", "图号：BLJG-201"), ("BL-05", "图号：BLJG-202"))
    got = _run([one, two], [frames])
    assert [link.page_key for link in got["JX260801004.1"].links] == [frames.page_key(1)]
    assert [link.page_key for link in got["JX260801004.2"].links] == [frames.page_key(1), frames.page_key(2)]
    assert frames.page_key(1) == model.drawing_page_key("a" * 64, 1)


def test_unmatched_refs_and_unused_pages_are_told() -> None:
    frames = _index(7, "a", [_page(1, "BLJG-201"), _page(2, "BLJG-202"), _page(3, "BLJG-203")])
    pdf = _index(9, "d", [_page(1, tokens=["BLJG-777"])], kind=dx.KIND_PDF, name="说明.pdf")
    task = _task("JX260801004.1", ("BL-01", "图号：BLJG-201"), ("BL-02", "图号：BLJG-999"), ("BL-03", "图号：BLJG-999"))
    matches = _run([task], [frames, pdf])
    assert matches["JX260801004.1"].unmatched_refs == ["BLJG-999"], "两行写的同一个图号只说一遍"
    unused = [(i.file_id, p.page_no) for i, p in match.unused_pages([frames, pdf], matches)]
    assert unused == [(7, 2), (7, 3), (9, 1)]


def test_a_row_lists_its_pages_in_the_order_of_the_table() -> None:
    """一行同时被几条规则命中：图框图号、编号对上的立面图、PDF 页，照这个先后，不重。"""
    frames = _index(7, "a", [_page(1, "BLJG-201", glass=["BL-01"])])
    numbering = _index(5, "c", [_page(1, glass=["BL-01"], title="A轴立面图")])
    pdf = _index(9, "d", [_page(1, tokens=["BLJG-201"])], kind=dx.KIND_PDF, name="加工图.pdf")
    task = _task("JX260801004.1", ("BL-01", "图号：BLJG-201"))
    m = _run([task], [pdf, numbering, frames])["JX260801004.1"]
    assert m.rows[task.rows[0].row_key] == [frames.page_key(1), numbering.page_key(1), pdf.page_key(1)]
    got = _links(m)
    assert (got[frames.page_key(1)].how, got[frames.page_key(1)].pending) == (mf.HOW_REF, False), \
        "同一页被图号（给）与编号（等人点）都命中：how 取靠前的，不 pending"
    assert (got[numbering.page_key(1)].how, got[pdf.page_key(1)].how) == (mf.HOW_GLASS, mf.HOW_PDF)


def test_no_drawings_no_pins_is_a_quiet_empty_result() -> None:
    task = _task("JX260801004.1", ("BL-01", ""), ("BL-02", ""))
    got = match.match_order([task], [], None)
    m = got["JX260801004.1"]
    assert m.links == [] and m.unmatched_refs == [] and not m.no_drawing
    assert m.rows == {task.rows[0].row_key: [], task.rows[1].row_key: []}
    assert match.unused_pages([], got) == []
