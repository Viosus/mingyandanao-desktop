# -*- coding: utf-8 -*-
"""车间草稿本的任务单页（`bll/shop/sheet_page.py`，2026-12-02）：排版、几何、页键、出图、清单那两段。

钉着的口径：
- 版面几何由排版算出来并交出去：每一行在第几页、上下沿、每道工序的勾单格、「图」那一格；勾单格够手指点、互不重叠；
- 页键 = 几何的指纹：改文字不改页键，加一行 / 行长高了才变；几何里全是整数，排版不碰字体（字体不同的电脑同一个键）；
- 一行不拆页、每页表头重复；工序多先缩再不排；备注不丢字、排不下续页；缺的格印「未提供」；页上没有任何价钱；
- 只用真 TTF 的中文字体；pdfium 的每一句都在锁里；`should_stop` 停下一页都不留。
数据盘根由 conftest 隔离（`pages.keep_local` 落临时目录）；零联网、零模型。
"""

from __future__ import annotations

import io
import json
import math
import random
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.shop import config as shop_config  # noqa: E402
from bll.shop import manifest as mf  # noqa: E402
from bll.shop import model, pages, refs  # noqa: E402
from bll.shop import sheet_page as sp  # noqa: E402
from tests.test_pdfium_guard_audit import _check, audit  # noqa: E402,F401 - 运行时守门：pdfium 的每一句都在锁里

CONF = shop_config.settings({})
FLOW6 = ["切割", "磨边", "钢化", "夹层合片", "中空", "包装"]
FLOW10 = ["切割", "磨边", "钻孔", "清洗", "钢化", "均质", "彩釉", "夹层合片", "中空", "包装"]
ROW_MIN = CONF["layout"]["row_min_h"] * 100
CHECK_MIN = CONF["layout"]["check_col_min"] * 100
CHECK_MAX = CONF["layout"]["check_col_max"] * 100


def _task(rows: int = 3, flow=None, *, uid: bool = True, **head) -> model.ShopTask:
    """一张任务单。`uid` 为真时每行带 ERP 行内码（行键不跟着楼层编号变）。"""
    task = model.ShopTask(task_no="JX260801004.1", order_no="JX260801004", order_uid="9001",
                          customer=head.pop("customer", "某某幕墙工程有限公司"), project=head.pop("project", "某某中心幕墙"),
                          product=head.pop("product", "6mm超白钢化+12A+6mm超白钢化"), flow=list(FLOW6 if flow is None else flow),
                          delivery_date=head.pop("delivery_date", "2026-12-20"), packaging=head.pop("packaging", "铁架裸片"),
                          quality=head.pop("quality", "A 级"), remark=head.pop("remark", "钢化后逐片检查平整度。"))
    assert not head
    for i in range(rows):
        req = f"图号：BLJG-{200 + i}" if i % 2 == 0 else ""
        task.rows.append(model.TaskRow(seq=i + 1, glass_no=f"BL-{i + 1:03d}", width_mm=1000 + i, height_mm=2000,
                                       qty=2, area_m2=round(2.0 + i * 0.002, 3), process_req=req,
                                       flow_card_text=f"{i * 2 + 1:03d},{i * 2 + 2:03d}",
                                       line_uid=f"L{i + 1}" if uid else "", drawing_refs=refs.refs_in(req)))
    model.assign_row_keys(task.rows)
    return task


def _texts(lay, role=None) -> list:
    return [t for page in lay.pages for t in page.texts if role is None or t.role == role]


def _all_ints(value) -> bool:
    if isinstance(value, dict):
        return all(_all_ints(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return all(_all_ints(v) for v in value)
    return isinstance(value, (int, str)) and not isinstance(value, bool)


@pytest.fixture
def font():
    name = sp.cjk_font()
    if not name:
        pytest.skip("这台电脑上没有可用的中文字体")
    return name


# ---------------------------------------------------------------- 一页：出图与几何

def test_three_rows_six_steps_make_one_page_with_cells_a_finger_can_hit(font) -> None:
    task = _task(3)
    out = sp.render(task, conf=CONF)
    assert out.ok and not out.stopped and out.said == ""
    assert len(out.pages) == 1
    page = out.pages[0]
    assert (page.w, page.h) == (842.0, 595.0) and page.key.startswith("s")
    # 页图：本机留了底、PIL 打得开、尺寸照 150 dpi（最长边正好整像素）
    path = pages.local_path(page.sha)
    assert path is not None and pages.sha_of(path.read_bytes()) == page.sha
    from PIL import Image

    with Image.open(io.BytesIO(path.read_bytes())) as image:
        assert image.format == "PNG" and image.size == tuple(page.px)
        assert len(image.convert("L").getcolors(maxcolors=1 << 16) or [0] * 99) > 8      # 真画了东西，不是一张白纸
    wide = int(842 * 150 / 72)
    assert tuple(page.px) == (wide, math.ceil(595 * (wide - 0.02) / 842))
    # 几何：每一行都有、在页内；每个勾单格在这一行的上下沿之间、够宽够高、互不重叠
    assert set(out.rows) == {r.row_key for r in task.rows}
    cells = []
    last_y1 = 0.0
    for row in task.rows:
        geo = out.rows[row.row_key]
        assert geo["page"] == 0 and 0 < geo["y0"] < geo["y1"] <= 595
        assert geo["y0"] >= last_y1                                    # 行照先后往下排，不叠
        last_y1 = geo["y1"]
        assert geo["y1"] - geo["y0"] >= ROW_MIN / 100
        assert list(geo["cells"]) == FLOW6
        for x0, y0, x1, y1 in geo["cells"].values():
            assert 0 <= x0 < x1 <= 842 and geo["y0"] <= y0 < y1 <= geo["y1"]
            assert CHECK_MIN / 100 <= x1 - x0 <= CHECK_MAX / 100 and y1 - y0 >= ROW_MIN / 100
            cells.append((x0, y0, x1, y1))
    for i, a in enumerate(cells):
        for b in cells[i + 1:]:
            assert a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1], (a, b)
    # 「图」那一格：每一行都有矩形（在行内、不压勾单格）——哪一行对上了图纸由清单的 drawings 说，不看加工要求里有没有图号
    for row in task.rows:
        geo = out.rows[row.row_key]
        x0, y0, x1, y1 = geo["dwg"]
        assert geo["y0"] <= y0 < y1 <= geo["y1"] and x1 <= min(c[0] for c in geo["cells"].values())
        assert x1 - x0 >= 20 and y1 - y0 >= 20


def test_every_pdfium_call_of_the_render_holds_the_lock(audit, font) -> None:   # noqa: F811
    out = sp.render(_task(20), conf=CONF)
    assert out.ok and len(out.pages) == 2
    _check(audit)


def test_the_longest_edge_is_scaled_down_to_max_px(font) -> None:
    conf = shop_config.settings({"render": {"sheet_dpi": 300, "max_px": 1024}})
    out = sp.render(_task(2), conf=conf)
    assert out.ok and out.pages[0].px[0] == 1024 and out.pages[0].px[1] <= 1024
    assert sp._scale(842.0, 595.0, CONF["render"]) == pytest.approx(150 / 72, rel=1e-3)      # noqa: SLF001


# ---------------------------------------------------------------- 页键

def test_changing_words_keeps_the_page_key_and_changing_the_grid_does_not() -> None:
    base = sp.layout(_task(3), CONF)
    again = sp.layout(_task(3), CONF)
    assert base.ok and [p.key for p in base.pages] == [p.key for p in again.pages]
    assert [p.geometry for p in base.pages] == [p.geometry for p in again.pages] and base.rows == again.rows
    for page in base.pages:                                           # 几何里全是排版算出来的整数，页键就是它的指纹
        assert _all_ints(page.geometry) and page.key == model.sheet_page_key(page.geometry)
        assert page.geometry["v"] == sp.LAYOUT_VERSION and (page.geometry["w"], page.geometry["h"]) == (84200, 59500)
    key = base.pages[0].key

    worded = _task(3, customer="另外一家玻璃有限公司", project="别的项目名字", delivery_date="2027-01-05")
    worded.rows[1].glass_no = "QQ-777"                                 # 一样长短的另一串（有 ERP 行内码：行键不跟着变）
    worded.rows[0].process_req = "图号：FKJG-999"
    model.assign_row_keys(worded.rows)
    assert sp.layout(worded, CONF).pages[0].key == key

    two_lines = _task(3)
    two_lines.rows[1].process_req = "精磨四边，打标" * 4                # 28 个字：加工要求折成两行，正好还放得进最小行高
    lay2 = sp.layout(two_lines, CONF)
    assert len([t for t in _texts(lay2, "cell:req") if "精磨" in t.text]) == 2
    assert lay2.pages[0].key == key

    three_lines = _task(3)
    three_lines.rows[1].process_req = "精磨四边，打标" * 7              # 再多折一行：这一行长高，后面的格子都挪了
    lay3 = sp.layout(three_lines, CONF)
    assert len([t for t in _texts(lay3, "cell:req") if "精磨" in t.text]) == 3
    assert lay3.pages[0].key != key
    grown = lay3.rows[three_lines.rows[1].row_key]
    assert grown["y1"] - grown["y0"] > ROW_MIN and (grown["y1"] - grown["y0"]) % 200 == 0   # 行高取整到 2 点

    assert sp.layout(_task(4), CONF).pages[0].key != key               # 多一行
    assert sp.layout(_task(3, flow=FLOW6[:5] + ["打包"]), CONF).pages[0].key != key    # 勾单列换了工序
    longer = _task(3, remark="第一条。\n第二条。\n第三条。")            # 备注多两行：表格往下挤
    assert sp.layout(longer, CONF).pages[0].key != key


def test_rows_without_an_erp_line_id_change_key_with_the_glass_number() -> None:
    one, two = _task(3, uid=False), _task(3, uid=False)
    two.rows[1].glass_no = "QQ-777"
    model.assign_row_keys(two.rows)
    assert one.rows[1].row_key != two.rows[1].row_key                  # 行键里有楼层编号（model 的口径）
    assert sp.layout(one, CONF).pages[0].key != sp.layout(two, CONF).pages[0].key


def test_layout_never_touches_a_font(monkeypatch) -> None:
    """折行、行高、分页只按宽度模型算：字体不同（甚至没有字体）的电脑排出同一份几何、同一个页键。"""
    task = _task(40, flow=FLOW10, remark="备注" * 300)
    want = [p.key for p in sp.layout(task, CONF).pages]

    def boom(*_a, **_k):
        raise AssertionError("排版不该碰字体")

    monkeypatch.setattr(sp, "cjk_font", boom)
    from reportlab.pdfbase import pdfmetrics

    monkeypatch.setattr(pdfmetrics, "stringWidth", boom)
    assert [p.key for p in sp.layout(task, CONF).pages] == want


def test_text_wider_than_its_cell_is_drawn_smaller_not_reflowed(font, monkeypatch) -> None:
    from reportlab.pdfgen import canvas

    sizes = []
    real = canvas.Canvas.setFont

    def spy(self, name, size, *a, **k):
        sizes.append(round(float(size), 2))
        return real(self, name, size, *a, **k)

    monkeypatch.setattr(canvas.Canvas, "setFont", spy)
    page = sp.PageLayout(index=0, texts=[sp.Text(1000, 5000, "任务单任务单", 1000, fit=2000, role="x"),
                                         sp.Text(1000, 8000, "任务单", 1000, fit=9000, role="y")])
    data = sp._pdf_bytes(sp.Layout(ok=True, pages=[page]), font, "t", None)       # noqa: SLF001
    assert data[:4] == b"%PDF"
    assert sizes == [pytest.approx(10 * 2000 / 6000, abs=0.02), 10.0]


# ---------------------------------------------------------------- 分页

def test_seventy_rows_split_into_pages_with_the_header_repeated() -> None:
    task = _task(70)
    lay = sp.layout(task, CONF)
    assert lay.ok and len(lay.pages) >= 4
    assert [p.index for p in lay.pages] == list(range(len(lay.pages)))
    assert len({p.key for p in lay.pages}) == len(lay.pages)
    seen = []
    bottom = 59500
    for page in lay.pages:
        assert page.table_top >= 0 and page.spans                       # 每页都有表、都有行
        heads = [t.text for t in page.texts if t.role.startswith("head:")]
        assert heads[:9] == ["序", "楼层编号", "宽", "高", "数量", "面积", "加工要求", "流程卡", "图"]
        assert [h for h in heads[9:]] == FLOW6                           # 表头每页重复，勾单列头也在
        assert [t.text for t in page.texts if t.role == "pageno"] == [f"第 {page.index + 1} / {len(lay.pages)} 页"]
        if page.index:
            cont = [t.text for t in page.texts if t.role == "cont"]
            assert len(cont) == 1 and cont[0].startswith("JX260801004.1") and "6mm" in cont[0]
            assert not [t for t in page.texts if t.role == "task_no"]
        else:
            assert [t.text for t in page.texts if t.role == "task_no"] == ["JX260801004.1"]
        prev = page.table_top
        for key, y0, y1 in page.spans:
            assert y0 >= prev and y1 > y0 and y1 <= bottom               # 一行不拆页、不出页
            prev = y1
            seen.append(key)
            assert lay.rows[key]["page"] == page.index and (lay.rows[key]["y0"], lay.rows[key]["y1"]) == (y0, y1)
        assert page.geometry["rows"] == page.spans and page.geometry["header_h"] == page.table_top
    assert seen == [r.row_key for r in task.rows]                        # 每行只在一页，先后不乱


def test_a_row_too_tall_for_a_page_is_refused_with_its_number() -> None:
    task = _task(3)
    task.rows[1].process_req = "很长的加工要求" * 400
    lay = sp.layout(task, CONF)
    assert not lay.ok and lay.pages == [] and lay.said == "第 2 行的字太多，一页排不下，任务单页没有排。"
    out = sp.render(task, conf=CONF)
    assert not out.ok and not out.stopped and out.said == lay.said and out.pages == []


# ---------------------------------------------------------------- 工序多

def test_ten_steps_fit_and_too_many_steps_are_refused() -> None:
    lay = sp.layout(_task(5, flow=FLOW10), CONF)
    assert lay.ok and lay.steps == FLOW10 and lay.font == CONF["layout"]["font_pt"] * 100
    checks = [c for c in lay.cols if c[0].startswith("k:")]
    assert [c[0][2:] for c in checks] == FLOW10
    assert all(CHECK_MIN <= c[2] - c[1] <= CHECK_MAX for c in checks)
    assert lay.cols[0][1] == 2000 and lay.cols[-1][2] == 84200 - 2000        # 正好排满版心
    assert all(a[2] == b[1] for a, b in zip(lay.cols, lay.cols[1:]))        # 列挨着列
    req = next(c for c in lay.cols if c[0] == "req")
    assert req[2] - req[1] >= 9 * lay.font
    heads = {t.role[len("head:k:"):]: t for t in _texts(lay) if t.role.startswith("head:k:")}
    assert "".join(t.text for t in _texts(lay) if t.role == "head:k:夹层合片") == "夹层合片"   # 窄了折成两行，字不丢
    assert set(FLOW10) <= set(heads)

    more = sp.layout(_task(2, flow=[f"工序{i}" for i in range(13)]), CONF)   # 再多：正文字号缩一点，勾单格不缩
    assert more.ok and more.font < lay.font
    assert all(c[2] - c[1] >= CHECK_MIN for c in more.cols if c[0].startswith("k:"))

    lots = [f"工序{i}" for i in range(30)]
    none = sp.layout(_task(2, flow=lots), CONF)
    assert not none.ok and none.pages == []
    assert none.said == "工艺流程有 30 道工序，一页排不下每道工序一列勾单格，任务单页没有排。"
    assert sp.render(_task(2, flow=lots), conf=CONF).said == none.said


def test_repeated_and_blank_steps_get_one_column_and_no_flow_means_no_check_cells() -> None:
    lay = sp.layout(_task(2, flow=["切割", "磨边", "", "切割", "钢化"]), CONF)
    assert lay.steps == ["切割", "磨边", "钢化"]
    assert all(list(geo["cells"]) == ["切割", "磨边", "钢化"] for geo in lay.rows.values())
    bare = sp.layout(_task(2, flow=[]), CONF)
    assert bare.ok and all(geo["cells"] == {} for geo in bare.rows.values())
    assert "未提供" in [t.text for t in _texts(bare, "field:工艺流程")]


# ---------------------------------------------------------------- 备注、缺值、不带价

def _long_remark(n: int) -> str:
    rnd = random.Random(7)
    pool = "钢化均质中空夹层磨边打孔切割清洗包装检验平整度弓形波形应力斑胶深结构胶铝条氩气，。；：、0123456789BLJG-mm%"
    return "".join(rnd.choice(pool) for _ in range(n))


def test_a_long_remark_is_wrapped_without_losing_a_character() -> None:
    remark = _long_remark(400) + "\n" + _long_remark(400)
    lay = sp.layout(_task(3, remark=remark), CONF)
    assert lay.ok and len(lay.pages) == 1
    lines = _texts(lay, "remark")
    assert len(lines) > 8 and "".join(t.text for t in lines) == remark.replace("\n", "")
    width = 84200 - 2 * 2000
    assert all(t.fit <= width and t.x + t.fit <= 84200 - 2000 for t in lines)
    assert lay.pages[0].table_top > max(t.y for t in lines)             # 表格被挤到备注下面


def test_a_remark_longer_than_the_page_continues_on_the_next_page() -> None:
    remark = _long_remark(9000)
    task = _task(3, remark=remark)
    lay = sp.layout(task, CONF)
    assert lay.ok and len(lay.pages) >= 3
    by_page = [[t.text for t in page.texts if t.role == "remark"] for page in lay.pages]
    assert all(by_page[:2]) and "".join("".join(lines) for lines in by_page) == remark
    last = max(i for i, lines in enumerate(by_page) if lines)
    assert all(geo["page"] >= last for geo in lay.rows.values())         # 表格跟在备注后面
    assert "（续）" in [t.text for t in lay.pages[1].texts if t.role == "label"]
    assert lay.pages[0].table_top == -1 and lay.pages[0].geometry["cols"] == []
    assert len({p.key for p in lay.pages}) == len(lay.pages)            # 只印备注的续页几何一样，页键也不许撞


def test_wrapping_keeps_codes_whole_and_punctuation_off_the_line_head() -> None:
    wrap = sp._wrap                                                     # noqa: SLF001
    assert wrap("精磨四边图号BLJG-201", 1000, 9000) == ["精磨四边图号", "BLJG-201"]      # 图号不拆开
    assert wrap("ABCDEFGHIJKLMNOPQRSTUVWXYZ", 1000, 6000) == ["ABCDEFGHIJ", "KLMNOPQRST", "UVWXYZ"]   # 比一行还宽才拆
    assert wrap("图号FKJG-106J/BLJG-301", 1000, 8000) == ["图号FKJG-106J/", "BLJG-301"]   # 两张图号在「/」后面折
    assert wrap("一二三四五，六七", 1000, 5000) == ["一二三四", "五，六七"]                 # 逗号不放行首
    assert wrap("第一行\r\n\r\n第二行\t尾", 1000, 20000) == ["第一行", "第二行 尾"]
    assert wrap("", 1000, 5000) == [] and wrap(None, 1000, 5000) == []
    text = _long_remark(500)
    assert "".join(wrap(text, 900, 7300)) == text
    assert sp._tw("中文AB1", 1000) == 2 * 1000 + 3 * 600                # noqa: SLF001


def test_missing_values_print_as_not_provided_and_nothing_is_made_up() -> None:
    task = _task(3, customer="", delivery_date="", quality="", remark="")
    task.rows[1] = model.TaskRow(glass_no="", process_req="", line_uid="L9")
    model.assign_row_keys(task.rows)
    lay = sp.layout(task, CONF)
    assert lay.ok
    key = task.rows[1].row_key
    y0, y1 = lay.rows[key]["y0"], lay.rows[key]["y1"]
    in_row = {t.role: t.text for t in _texts(lay) if t.role.startswith("cell:") and y0 < t.y < y1}
    assert in_row == {"cell:glass": "未提供", "cell:w": "未提供", "cell:h": "未提供", "cell:qty": "未提供",
                      "cell:area": "未提供"}                              # 订序、加工要求、流程卡空着就空着
    for label in ("客户", "交货日期", "质量等级"):
        assert [t.text for t in _texts(lay, "field:" + label)] == ["未提供"]
    assert [t.text for t in _texts(lay, "remark")] == ["未提供"]
    assert [t.text for t in _texts(lay, "field:项目")] == ["某某中心幕墙"]
    first = {t.role: t.text for t in _texts(lay) if t.role.startswith("cell:")
             and lay.rows[task.rows[0].row_key]["y0"] < t.y < lay.rows[task.rows[0].row_key]["y1"]}
    assert first == {"cell:seq": "1", "cell:glass": "BL-001", "cell:w": "1000", "cell:h": "2000", "cell:qty": "2",
                     "cell:area": "2", "cell:req": "图号：BLJG-200", "cell:cards": "001,002"}


def test_flow_cards_print_as_ranges() -> None:
    task = _task(2)
    task.rows[0].flow_card_text = "157-216"
    task.rows[1].flow_card_text = "001，002、003,007"
    lay = sp.layout(task, CONF)
    assert [t.text for t in _texts(lay, "cell:cards")] == ["157-216", "001-003,", "007"]


def test_no_price_or_amount_anywhere_on_the_sheet() -> None:
    for task in (_task(3), _task(70, flow=FLOW10, remark=_long_remark(900))):
        lay = sp.layout(task, CONF)
        words = "\n".join(t.text for t in _texts(lay))
        assert lay.ok and words
        for banned in ("单价", "金额", "元", "￥", "¥"):
            assert banned not in words
    fields = set(model.TaskRow().to_dict()) | set(model.ShopTask().to_dict())
    assert not [name for name in fields if "price" in name or "amount" in name]      # 任务单里本来就没有价钱那几格


# ---------------------------------------------------------------- 字体、停下

def test_no_real_chinese_font_means_no_sheet(monkeypatch) -> None:
    monkeypatch.setattr(sp, "cjk_font", lambda: "")
    out = sp.render(_task(3), conf=CONF)
    assert not out.ok and not out.stopped and out.pages == [] and out.rows == {}
    assert out.said == "这台电脑上没有可用的中文字体，任务单页排不出来。"
    assert not list(pages.local_dir().rglob("*.png"))


def test_the_builtin_cid_fallback_does_not_count_as_a_font(monkeypatch) -> None:
    from bll.formats import pdf_cn

    monkeypatch.setattr(pdf_cn, "register_cjk_font", lambda: ("STSong-Light", "（没找到黑体/雅黑，PDF 用的是内置宋体）"))
    assert sp.cjk_font() == ""
    monkeypatch.setattr(pdf_cn, "register_cjk_font", lambda: ("", "找不到任何能画中文的字体，出不了 PDF。"))
    assert sp.cjk_font() == ""
    monkeypatch.setattr(pdf_cn, "register_cjk_font", lambda: (pdf_cn.FONT_NAME, ""))
    assert sp.cjk_font() == pdf_cn.FONT_NAME


def test_stopping_at_the_start_or_midway_leaves_nothing_behind(font) -> None:
    out = sp.render(_task(3), conf=CONF, should_stop=lambda: True)
    assert out.stopped and not out.ok and out.pages == [] and out.rows == {} and out.said == ""
    calls = []

    def later() -> bool:
        calls.append(1)
        return len(calls) > 8                                           # 画完 PDF、渲到第二三页的时候喊停

    out = sp.render(_task(70), conf=CONF, should_stop=later)
    assert out.stopped and not out.ok and out.pages == []
    assert not list(pages.local_dir().rglob("*.png"))                  # 全部出完才落盘：半路停下一页都不留


def test_a_disk_error_while_keeping_the_pages_is_said_plainly(font, monkeypatch) -> None:
    def full(_data):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(pages, "keep_local", full)
    out = sp.render(_task(2), conf=CONF)
    assert not out.ok and out.pages == [] and out.said == "任务单页存不进这台电脑：磁盘满了"


# ---------------------------------------------------------------- 清单那两段

def test_manifest_pages_and_rows_carry_everything_the_clients_read(font) -> None:
    task = _task(20, remark="")
    task.rows[2].flow_card_text = "157-216"
    task.rows[4].process_req = "图号：飞边FKJG-106J/BLJG-301"
    task.rows[4].drawing_refs = refs.refs_in(task.rows[4].process_req)
    out = sp.render(task, conf=CONF)
    assert out.ok and len(out.pages) == 2
    listed = sp.manifest_pages(out)
    assert [set(p) for p in listed] == [{"key", "sha", "w", "h", "px"}] * 2
    assert all(pages.valid_sha(p["sha"]) and pages.local_path(p["sha"]) for p in listed)
    assert all(p["px"] == list(o.px) and isinstance(p["px"], list) for p, o in zip(listed, out.pages))
    assert len({p["key"] for p in listed}) == 2 and len({p["sha"] for p in listed}) == 2
    rows = sp.manifest_rows(task, out)
    assert [r["key"] for r in rows] == [r.row_key for r in task.rows]
    want = {"key", "seq", "glass_no", "w", "h", "qty", "cards", "card_text", "refs", "page", "y0", "y1", "cells",
            "dwg", "drawings"}
    assert all(set(r) == want for r in rows)
    third = rows[2]
    assert len(third["cards"]) == 60 and third["cards"][0] == "157" and third["card_text"] == "157-216"
    assert (third["seq"], third["glass_no"], third["w"], third["h"], third["qty"]) == (3, "BL-003", 1002, 2000, 2)
    assert rows[4]["refs"] == ["飞边FKJG-106J", "BLJG-301"] and rows[4]["dwg"] and rows[1]["dwg"]
    assert all(r["drawings"] == [] and list(r["cells"]) == FLOW6 for r in rows)
    assert {r["page"] for r in rows} == {0, 1}
    # 拼成一份清单：三端与服务端照 manifest.py 读得出来
    manifest = json.loads(json.dumps({"v": mf.VERSION, "pages": listed, "rows": rows, "drawings": [],
                                      "flow": shop_config.flow_colors(task.flow, CONF)}, ensure_ascii=False))
    assert mf.row_keys(manifest) == {r.row_key for r in task.rows}
    assert mf.find_card(manifest, "160")["key"] == task.rows[2].row_key
    assert mf.page_sizes(manifest) == {p.key: (842.0, 595.0) for p in out.pages}
    assert mf.shas(manifest) == {p.sha for p in out.pages}
    cell = mf.row_of(manifest, task.rows[0].row_key)["cells"]["钢化"]
    from bll.shop import ink

    glyph = ink.tick_glyph(cell)                                         # 勾画在格子里
    assert cell[0] * 10 <= min(glyph[0::2]) and max(glyph[0::2]) <= cell[2] * 10


def test_rows_without_keys_are_keyed_on_a_copy_not_on_the_task() -> None:
    task = _task(3, uid=False)
    keys = [r.row_key for r in task.rows]
    for row in task.rows:
        row.row_key = ""
    lay = sp.layout(task, CONF)
    assert lay.ok and list(lay.rows) == keys
    assert [r.row_key for r in task.rows] == ["", "", ""]               # 交进来的任务单一个字不动
    out = sp.SheetPages(ok=True, rows={k: {"page": 0, "y0": 1.0, "y1": 2.0, "cells": {}, "dwg": None} for k in keys})
    assert [r["key"] for r in sp.manifest_rows(task, out)] == keys
