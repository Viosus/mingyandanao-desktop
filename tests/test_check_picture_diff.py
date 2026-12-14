"""两框图纸逐处比对（`bll/check/picture_diff.py`，2026-12-14 用户「现在的核对功能不能核对两张图纸」）。

图都是用例里现画的合成加工图（框、剖面线、孔、点划线、标注、标题栏），不碰真客户图纸：
另一版放大 1.15 倍、转 0.6 度、轻轻糊一下再压成 JPEG（像另一次截图 / 扫描），只改一个标注。
（按 1.15 倍用 `cv2.putText` 重画不行：每个字的位置取整，长的一行字越往后越错开，那是画法的毛病。）
读字那一步一律打桩（`from_files._read_spots` / `read=`），零联网。
"""
from __future__ import annotations

import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.check import picture_diff as pd  # noqa: E402

#: 那个会改的标注的位置（1 倍时文字左下角）
DIM_AT = (640, 640)


def drawing(k: float = 1.0, dim: str = "352", hole: bool = False, other: bool = False) -> np.ndarray:
    """一张合成的加工图（灰度）。`k` 倍重新画（坐标、字号、线宽都跟着变），`dim` 是右下那个标注的字。
    `other=True` 画一张跟它不相干的图（框一样，里面的东西全不一样）。"""
    W, H = int(1200 * k), int(850 * k)
    img = np.full((H, W), 255, np.uint8)

    def P(x, y):
        return int(round(x * k)), int(round(y * k))

    t = max(1, int(round(k)))
    fs = 0.38 * k
    cv2.rectangle(img, P(20, 20), P(1180, 830), 0, t)                    # 图框
    for x in range(20, 1180, 116):                                       # 图框上的分区刻度
        cv2.line(img, P(x, 20), P(x, 30), 0, t)
    # 标题栏
    for y in (730, 760, 790):
        cv2.line(img, P(700, y), P(1180, y), 0, t)
    for x in (700, 820, 940, 1060):
        cv2.line(img, P(x, 730), P(x, 830), 0, t)
    for (x, y, s) in ((705, 750, "MATERIAL"), (825, 750, "GLASS-T8"), (945, 750, "DWG NO"),
                      (1065, 750, "XG-2223"), (705, 780, "DESIGN"), (825, 780, "LIU"),
                      (945, 780, "DATE"), (1065, 780, "2026-09-04"), (705, 815, "SCALE 1:1")):
        cv2.putText(img, s, P(x, y), cv2.FONT_HERSHEY_SIMPLEX, fs, 0, 1, cv2.LINE_AA)
    if other:
        for i in range(9):
            cv2.circle(img, P(150 + i * 60, 200 + (i % 3) * 90), int(25 * k), 0, t, cv2.LINE_AA)
        cv2.rectangle(img, P(120, 450), P(600, 650), 0, t)
        cv2.putText(img, "SHOWER SCREEN 6+6", P(140, 700), cv2.FONT_HERSHEY_SIMPLEX, fs * 1.5, 0, 1, cv2.LINE_AA)
        return img
    # 玻璃外形与里面的丝印框
    cv2.rectangle(img, P(300, 80), P(560, 600), 0, t)
    cv2.rectangle(img, P(330, 110), P(530, 420), 0, t)
    # 剖面线（只画在下半块）
    for i in range(-200, 300, 18):
        x0, y0 = 300 + i, 600
        x1, y1 = x0 + 180, 420
        cv2.line(img, P(max(300, x0), y0 - max(0, 300 - x0)), P(min(560, x1), y1 + max(0, x1 - 560)), 0, t)
    # 孔
    cv2.circle(img, P(430, 250), int(45 * k), 0, t, cv2.LINE_AA)
    cv2.circle(img, P(430, 250), int(38 * k), 0, t, cv2.LINE_AA)
    cv2.circle(img, P(318, 300), int(7 * k), 0, t, cv2.LINE_AA)
    if hole:
        cv2.circle(img, P(470, 520), int(12 * k), 0, t, cv2.LINE_AA)
    # 点划线（中心线）
    for x in range(250, 610, 24):
        cv2.line(img, P(x, 250), P(x + 14, 250), 0, t)
        cv2.line(img, P(x + 18, 250), P(x + 20, 250), 0, t)
    # 标注：宽、高、孔到右边
    cv2.line(img, P(300, 660), P(560, 660), 0, t)
    cv2.putText(img, "754", P(410, 655), cv2.FONT_HERSHEY_SIMPLEX, fs, 0, 1, cv2.LINE_AA)
    cv2.line(img, P(600, 80), P(600, 600), 0, t)
    cv2.putText(img, "1334", P(606, 350), cv2.FONT_HERSHEY_SIMPLEX, fs, 0, 1, cv2.LINE_AA)
    cv2.line(img, P(430, 620), P(560, 620), 0, t)
    cv2.putText(img, dim, P(*DIM_AT) if False else P(475, 615), cv2.FONT_HERSHEY_SIMPLEX, fs, 0, 1, cv2.LINE_AA)
    # 技术要求几行
    for n, line in enumerate(("1. ALL EDGES 1X45", "2. HEAT SOAKED", "3. FLATNESS 0.75/300")):
        cv2.putText(img, line, P(760, 300 + n * 22), cv2.FONT_HERSHEY_SIMPLEX, fs, 0, 1, cv2.LINE_AA)
    return img


def jpeg(img: np.ndarray, q: int = 70) -> np.ndarray:
    return cv2.imdecode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, q])[1], cv2.IMREAD_GRAYSCALE)


#: 另一版：放大这么多倍、转这么多度
K, TURN = 1.15, 0.6


def again(img: np.ndarray, q: int = 65) -> np.ndarray:
    """同一张图的另一次截图 / 扫描：放大 K 倍、转 TURN 度、轻轻糊一下、压成 JPEG。"""
    h, w = img.shape
    M = cv2.getRotationMatrix2D((0, 0), TURN, K)
    M[0, 2] += 12
    M[1, 2] += 30
    big = cv2.warpAffine(img, M, (int(w * K) + 40, int(h * K) + 60), flags=cv2.INTER_CUBIC, borderValue=255)
    return jpeg(cv2.GaussianBlur(big, (0, 0), 0.6), q)


def from_b(x: float, y: float) -> tuple:
    """`again` 那一版上一点在原图（1 倍）上的位置。"""
    M = cv2.getRotationMatrix2D((0, 0), TURN, K)
    M[0, 2] += 12
    M[1, 2] += 30
    inv = cv2.invertAffineTransform(M)
    return inv[0, 0] * x + inv[0, 1] * y + inv[0, 2], inv[1, 0] * x + inv[1, 1] * y + inv[1, 2]


def save(path: Path, img: np.ndarray) -> Path:
    ok, buf = cv2.imencode(path.suffix, img)
    assert ok
    buf.tofile(str(path))
    return path


def page(img: np.ndarray, name: str) -> pd.Page:
    return pd.Page(path=name, name=name, index=0, pages=1, gray=img)


def params(**over) -> dict:
    out = pd.params_of({})
    out.update(over)
    return out


#: 被查那一版里 377 那个字在原图上的大致位置（1 倍坐标）
CHANGED_BOX = (470, 600, 520, 620)


def _in_box(s: pd.Spot, box, scale: float = 1.0) -> bool:
    cx, cy = (s.x + s.w / 2) / scale, (s.y + s.h / 2) / scale
    return box[0] - 15 <= cx <= box[2] + 15 and box[1] - 15 <= cy <= box[3] + 15


# ---------------------------------------------------------------- 逐处比

def test_the_same_drawing_drawn_again_has_no_clear_difference() -> None:
    """另一次渲染（1.15 倍重画 + JPEG）：对得上位置，一处明显的不一样都没有。"""
    a = drawing(1.0)
    b = again(drawing(1.0))
    res = pd.compare_pair(page(a, "a.png"), page(b, "b.jpg"), params())
    assert not res.why, res.why
    assert res.cover > 0.95
    assert not [s for s in res.spots if s.strong], [(s.x, s.y, s.strength, s.worst) for s in res.spots]


def test_a_changed_dimension_is_found_where_it_is() -> None:
    a = drawing(1.0, dim="352")
    b = again(drawing(1.0, dim="377"))
    res = pd.compare_pair(page(a, "a.png"), page(b, "b.jpg"), params())
    assert not res.why
    strong = [s for s in res.spots if s.strong]
    assert strong, [(s.x, s.y, s.strength, s.worst) for s in res.spots]
    assert all(_in_box(s, CHANGED_BOX) for s in strong), [(s.x, s.y, s.w, s.h) for s in strong]


def test_an_added_hole_is_a_clear_difference() -> None:
    a = drawing(1.0)
    b = again(drawing(1.0, hole=True))
    res = pd.compare_pair(page(a, "a.png"), page(b, "b.jpg"), params())
    strong = [s for s in res.spots if s.strong]
    assert strong and all(_in_box(s, (458, 508, 482, 532)) for s in strong), \
        [(s.x, s.y, s.w, s.h, s.strength) for s in res.spots]


def test_two_different_drawings_in_the_same_frame_are_not_compared_spot_by_spot() -> None:
    """框和标题栏一样、里面全不一样：要么对不上位置，要么不一样的地方多到不逐处列——不许逐处列出一大串。"""
    a = drawing(1.0)
    b = jpeg(drawing(1.0, other=True))
    found, ran = pd.compare_pictures([_box("核对框 1", a, "a.png"), _box("核对框 2", b, "b.jpg")], {},
                                     tally={})
    pic = [f for f in found if f.rule_id == pd.RULE_ID]
    assert len(pic) <= 1, [f.message for f in pic]


def test_an_unrelated_picture_is_not_paired() -> None:
    a = drawing(1.0)
    noise = np.random.default_rng(7).integers(0, 255, (600, 800)).astype(np.uint8)
    pairs, la, lb = pd.pair_pages([page(a, "a.png")], [page(noise, "x.png")], 30)
    assert not pairs and la and lb


def test_pages_pair_by_position_not_by_order() -> None:
    """框 1 两张、框 2 两张、顺序反着放：按对不对得上位置配，不按顺序。"""
    a1, a2 = drawing(1.0), drawing(1.0, other=True)
    b1, b2 = again(drawing(1.0, other=True)), again(drawing(1.0))
    pairs, la, lb = pd.pair_pages([page(a1, "a1"), page(a2, "a2")], [page(b1, "b1"), page(b2, "b2")], 30)
    assert {(x.name, y.name) for x, y in pairs} == {("a1", "b2"), ("a2", "b1")}
    assert not la and not lb


# ---------------------------------------------------------------- 报不报

class _Bf:
    def __init__(self, path, fmt="image", doc_kind="text"):
        self.path, self.name, self.fmt, self.doc_kind = str(path), Path(str(path)).name, fmt, doc_kind


class _Box:
    def __init__(self, label, files):
        self.label, self.files = label, files


_TMP: list = []


def _box(label: str, img: np.ndarray, name: str) -> _Box:
    import tempfile

    folder = Path(tempfile.mkdtemp(prefix="picdiff-", dir=str(ROOT / "build"))) if not _TMP else _TMP[0]
    if not _TMP:
        _TMP.append(folder)
    path = save(folder / f"{label}-{name}".replace(" ", ""), img)
    return _Box(label, [_Bf(path)])


@pytest.fixture(autouse=True)
def _clean():
    pd.clear_memo()
    yield
    pd.clear_memo()
    import shutil

    while _TMP:
        shutil.rmtree(_TMP.pop(), ignore_errors=True)


def _reader(left: str, right: str, calls: list | None = None):
    """假读字：范本那几块都读成 `left`，被查那几块都读成 `right`（范本那一半排在前面）。"""
    def read(rgb, boxes, turns):
        if calls is not None:
            calls.append((rgb.shape, list(boxes), list(turns)))
        n = len(boxes) // 2
        return {i: (left if i < n else right) for i in range(len(boxes))}, ""
    return read


def test_the_changed_text_is_reported_with_both_readings() -> None:
    boxes = [_box("核对框 1", drawing(1.0, dim="352"), "a.png"), _box("核对框 2", again(drawing(1.0, dim="377")), "b.jpg")]
    calls: list = []
    tally: dict = {}
    found, ran = pd.compare_pictures(boxes, {}, tally=tally, read=_reader("352", "377", calls))
    assert ran == [pd.RULE_ID]
    hit = [f for f in found if f.rule_id == pd.RULE_ID and f.severity == "warning"]
    assert any("「352」" in f.message and "「377」" in f.message for f in hit), [f.message for f in found]
    assert tally[pd.RULE_ID]["compared"] == 1
    # 范本那一半在上、被查那一半在下：清单图是两张摆好的图上下拼的
    (shape, rects, turns), = calls
    h = shape[0] // 2
    n = len(rects) // 2
    assert all(r[1] < h for r in rects[:n]) and all(r[1] >= h for r in rects[n:])


def test_small_differences_that_read_the_same_are_not_reported() -> None:
    boxes = [_box("核对框 1", drawing(1.0), "a.png"), _box("核对框 2", again(drawing(1.0), 55), "b.jpg")]
    tally: dict = {}
    found, ran = pd.compare_pictures(boxes, {}, tally=tally, read=_reader("#", "#"))
    assert ran == [pd.RULE_ID]
    assert not [f for f in found if f.rule_id == pd.RULE_ID], [f.message for f in found]
    assert tally[pd.RULE_ID]["compared"] == 1          # 比过了：报告「对上了」那一行照它说


def test_without_reading_the_clear_one_is_still_reported_and_small_ones_are_folded() -> None:
    boxes = [_box("核对框 1", drawing(1.0, dim="352"), "a.png"), _box("核对框 2", again(drawing(1.0, dim="377")), "b.jpg")]
    found, _ran = pd.compare_pictures(boxes, {}, tally={}, read=None)
    warn = [f for f in found if f.rule_id == pd.RULE_ID and f.severity == "warning"]
    assert warn and all("图形不一样" in f.message for f in warn)
    infos = [f for f in found if f.rule_id == pd.RULE_ID and f.severity == "info"]
    assert len(infos) <= 1                              # 细小的收成一条，不逐处列


def test_the_area_points_at_the_checked_picture() -> None:
    """点亮那一块按被查那张原件的像素算（被查那张放大、转过）。"""
    boxes = [_box("核对框 1", drawing(1.0, dim="352"), "a.png"), _box("核对框 2", again(drawing(1.0, dim="377")), "b.jpg")]
    found, _ran = pd.compare_pictures(boxes, {}, tally={}, read=_reader("352", "377"))
    f = next(f for f in found if "「377」" in f.message)
    page_no, x, y, w, h = f.area
    assert page_no == 0
    cx, cy = from_b(x + w / 2, y + h / 2)
    assert CHANGED_BOX[0] - 20 <= cx <= CHANGED_BOX[2] + 20 and CHANGED_BOX[1] - 20 <= cy <= CHANGED_BOX[3] + 20
    assert f.source_file.endswith("b.jpg") and f.at_where.startswith("图纸「")


def test_only_one_box_with_pictures_says_nothing() -> None:
    """「图纸 × 料单」是最常见的一组：只有一边有图，不跑、不报、不算跑过。"""
    found, ran = pd.compare_pictures([_box("核对框 1", drawing(), "a.png"), _Box("核对框 2", [])], {}, tally={})
    assert found == [] and ran == []


def test_a_second_run_with_the_same_pictures_does_not_compare_again(monkeypatch) -> None:
    boxes = [_box("核对框 1", drawing(1.0, dim="352"), "a.png"), _box("核对框 2", again(drawing(1.0, dim="377")), "b.jpg")]
    first, _ = pd.compare_pictures(boxes, {}, tally={}, read=_reader("352", "377"))

    def boom(*_a, **_k):
        raise AssertionError("图没变，不该再比一遍")

    monkeypatch.setattr(pd, "compare_pair", boom)
    second, ran = pd.compare_pictures(boxes, {}, tally={}, read=_reader("352", "377"))
    assert [f.message for f in second] == [f.message for f in first] and ran == [pd.RULE_ID]


def test_pdf_pages_are_compared_in_points(tmp_path) -> None:
    """扫描件 PDF：照预览那样按点给位置、第几页从 0 数。"""
    from PIL import Image

    a = tmp_path / "a.pdf"
    b = tmp_path / "b.pdf"
    Image.fromarray(drawing(1.0, dim="352")).convert("RGB").save(str(a), resolution=100)
    Image.fromarray(again(drawing(1.0, dim="377"))).convert("RGB").save(str(b), resolution=115)
    boxes = [_Box("核对框 1", [_Bf(a, fmt="pdf_scan")]), _Box("核对框 2", [_Bf(b, fmt="pdf_scan")])]
    found, ran = pd.compare_pictures(boxes, {}, tally={}, read=_reader("352", "377"))
    assert ran == [pd.RULE_ID]
    f = next(f for f in found if "「377」" in f.message)
    page_no, x, y, w, h = f.area
    # 115 dpi 存：一个点 = 115/72 像素，再倒回 `again` 之前的原图
    cx, cy = from_b((x + w / 2) * 115 / 72, (y + h / 2) * 115 / 72)
    assert page_no == 0
    assert CHANGED_BOX[0] - 25 <= cx <= CHANGED_BOX[2] + 25 and CHANGED_BOX[1] - 25 <= cy <= CHANGED_BOX[3] + 25


def test_business_scans_are_not_pictures() -> None:
    """读成料单、合同、任务单的扫描件按行比，不叠图（叠图只会把两份不同的单子报成满篇不一样）。
    DWG / DXF 2026-12-14 起算图（画成 PDF 再比，用户「cad文件必须要能叠图比和放大看」；细节在 test_check_cad.py）。"""
    box = _Box("核对框 1", [_Bf("a.jpg", "image", "material_list"), _Bf("b.jpg", "image", "table"),
                         _Bf("c.pdf", "pdf_vector", "drawing"), _Bf("d.pdf", "pdf_text", "contract"),
                         _Bf("e.dxf", "dxf", "drawing")])
    assert [bf.path for bf in pd.picture_files(box)] == ["b.jpg", "c.pdf", "e.dxf"]


def test_defaults_match_the_shipped_template() -> None:
    """升级上来的机器读不到新增的段：代码层缺省与模板逐项同值（铁律 4）。"""
    import yaml

    cfg = yaml.safe_load((ROOT / "config" / "check_rules.example.yaml").read_text(encoding="utf-8"))
    section = cfg["rules"][pd.RULE_ID]
    assert {k: section[k] for k in pd.DEFAULTS} == pd.DEFAULTS
    assert pd.params_of({}) == pd.DEFAULTS
    assert pd.params_of({"rules": {pd.RULE_ID: {"ncc": "坏的", "max_report": -3}}}) == pd.DEFAULTS


# ---------------------------------------------------------------- 接进按框核对

def test_box_check_compares_two_drawing_pictures(tmp_path, monkeypatch) -> None:
    """用户那一回：两张图进两个框。原先报告写「没发现问题」而一项都没比；现在点名改了的那一处，
    抄字抄出来的标题栏表不再按普通表格比一遍（抄两遍就有出入，会报「多了 2 列」）。"""
    from bll.check import from_files

    a = save(tmp_path / "原版.png", drawing(1.0, dim="352"))
    b = save(tmp_path / "改版.jpg", again(drawing(1.0, dim="377")))
    texts = {a.name: "设计|刘明|日期|2026/9/4\n检查||日期|\n比例：1:1|总页数 1|页码 1\n352",
             b.name: "设计|刘明|日期|2026/9/4\n检查||日期|\n比例：1:1|总页数|页码\n377"}
    monkeypatch.setattr(from_files, "_transcribe", lambda p: (texts[Path(p).name], "fake", ""))
    monkeypatch.setattr(from_files, "_read_spots", _reader("352", "377"))
    from_files.clear_read_memo()
    boxes = [from_files.read_box([str(a)], label="核对框 1"), from_files.read_box([str(b)], label="核对框 2")]
    rep = from_files.run_box_check(boxes, {}, money_ok=True)
    assert "box-picture-diff" in rep.checked_rules
    msgs = [f.message for f in rep.findings]
    assert any("「352」" in m and "「377」" in m for m in msgs), msgs
    assert not [f for f in rep.findings if f.rule_id.startswith("table-")], msgs
    tally = next(t for t in rep.tallies if t.rule_id == "box-picture-diff")
    assert tally.compared == 1 and tally.unit == pd.UNIT


def test_ai_check_sees_the_facts_and_one_transcript_not_two(tmp_path, monkeypatch) -> None:
    """AI 核对：叠得上的两张图，模型看程序比出来的事实 + 被查那一张的抄字，范本那一张的抄字不给——两份抄字一比，
    抄错的地方就成了「措辞对不上」（同一处一张抄成「丝印」一张抄成「单面」，2026-12-14 真跑实见）。配不上的那张照旧给。
    知识层按「单据：图纸」挑规则时算上这一对（抄出来的图片模块判成文字）。"""
    from bll.check import ai_review, from_files
    from bll.check.from_files import Box, BoxFile

    monkeypatch.setattr(from_files, "_read_spots", _reader("352", "377"))
    a = save(tmp_path / "a.png", drawing(1.0, dim="352"))
    b = save(tmp_path / "b.jpg", again(drawing(1.0, dim="377")))
    c = save(tmp_path / "c.png", np.random.default_rng(3).integers(0, 255, (500, 700)).astype(np.uint8))
    boxes = [Box(label="核对框 1", files=[BoxFile(path=str(a), fmt="image", doc_kind="text", read=True, text="丝印")]),
             Box(label="核对框 2", files=[BoxFile(path=str(b), fmt="image", doc_kind="text", read=True, text="单面"),
                                        BoxFile(path=str(c), fmt="image", doc_kind="text", read=True, text="别的")])]
    views = {Path(v.path).name: v for v in ai_review.render_boxes(boxes, {})}
    assert views["a.png"].text == "" and "同一张图" in views["a.png"].note
    told = views["b.jpg"].text
    assert told.startswith("单面") and "【程序叠图比出来的】" in told
    assert "「352」" in told and "「377」" in told and "别处都对得上" in told
    assert views["c.png"].text == "别的" and not views["c.png"].drawing_pair
    assert views["a.png"].drawing_pair and views["b.jpg"].drawing_pair

    seen: list = []

    def fake_assemble(ctx, **_k):
        seen.append(ctx)
        raise RuntimeError("只看挑规则的现场")

    monkeypatch.setattr("bll.knowledge.assemble.assemble", fake_assemble)
    ai_review._knowledge_block(list(views.values()))
    assert "drawing" in seen[0].doc_kinds


def test_a_changed_drawing_with_the_same_revision_is_said_by_the_program() -> None:
    """「改了图，版本和日期没跟着改」由程序判（2026-12-14）：模型只抄版本那几格的字，程序看改了的那几处读出来的字在不在里面
    ——不认版本栏长什么样、在哪儿。改的正是版本栏、看不全（有图形不一样的几处）、抄的字图上找不到、没改，都不说。"""
    from bll.check import ai_review as ar

    text = "技术要求 ……\n版本： A\n2026/9/4\n首次下发\n图号 XZ-1"

    def said(changed, revision="版本： A 2026/9/4 首次下发", blind=0, spotwise=True) -> list:
        v = ar.FileView(index=2, box="核对框 2", path="b.jpg", name="b.jpg", text=text,
                        pair_facts=[{"spotwise": spotwise, "changed": changed, "blind": blind, "lines": []}])
        u = {"files": [{"file": 2, "doc_kind": "drawing", "revision": revision}], "pairs": [], "notes": []}
        found, _notes, _tally = ar.ai_findings(u, [v], {})
        return [f.message for f in found]

    assert said([["352", "377"]]) == ["改了图，版本和日期没跟着改：图上写着「版本： A 2026/9/4 首次下发」"]
    assert said([["352", "377"], ["A", "B"]]) == [], "改的就是版本那一格"
    assert said([["2026/9/4", "2026/10/8"]]) == [], "改的是日期"
    assert said([["352", "377"]], blind=1) == [], "有看不全的几处，不下结论"
    assert said([["352", "377"]], revision="版本： C") == [], "抄的字图上找不到，不信它"
    assert said([["352", "377"]], revision="") == [] and said([]) == [] and said([["352", "377"]], spotwise=False) == []


def test_the_check_rule_rides_only_with_a_check_on_drawings() -> None:
    """「两张图纸核对」那条规则（随包 `config/prompt_knowledge_check.md`）：核对、有图纸时带；别的核对、转格式都不带。"""
    from bll.knowledge import pagefile
    from bll.knowledge.assemble import Context, assemble

    pages, bad = pagefile.parse((ROOT / "config" / "prompt_knowledge_check.md").read_text(encoding="utf-8"),
                                source="shipped", file_label="check")
    assert not bad and [p.id for p in pages] == ["shipped:check/check-drawing-pair"]
    rid = pages[0].id

    def carried(ctx) -> list:
        return [p.id for p in assemble(ctx, pages=pages).rule_pages]

    assert carried(Context(feature="check", doc_kinds=("drawing",), owner="")) == [rid]
    assert carried(Context(feature="check", doc_kinds=("material_list", "text"), owner="")) == []
    assert carried(Context(feature="format", layout="contract", drawing=True, owner="")) == []
    assert carried(Context(feature="chat", owner="")) == []


def test_the_facts_list_what_was_reported_and_say_the_rest_lines_up() -> None:
    """给模型看的事实：程序已经报了的照报告的话列一遍，再说两边读出来字一样的几处与「别处都对得上」。"""
    boxes = [_box("核对框 1", drawing(1.0, dim="352"), "a.png"), _box("核对框 2", again(drawing(1.0, dim="377")), "b.jpg")]
    facts: list = []
    found, _ran = pd.compare_pictures(boxes, {}, tally={}, read=_reader("352", "377"), facts=facts)
    (f,) = facts
    assert f["spotwise"] and f["a"].endswith("a.png") and f["b"].endswith("b.jpg")
    text = "\n".join(f["lines"])
    assert all(x.message in text for x in found if x.rule_id == pd.RULE_ID)
    assert "除了上面这几处，两张图叠起来别处都对得上" in text
    assert ["352", "377"] in f["changed"] and f["blind"] == 0
    # 第二趟走备忘：事实照样交出来（AI 核对先问一次、按框核对再比一次）
    again_facts: list = []
    pd.compare_pictures(boxes, {}, tally={}, read=_reader("352", "377"), facts=again_facts)
    assert again_facts == facts


# ---------------------------------------------------------------- 少了一截

def test_a_cut_off_strip_with_something_on_it_is_said_and_not_compared() -> None:
    """改版下边被截掉一截（图框下沿、图签最后一行在里面）：说哪一张哪一边少了、那一截没比；白边截掉了不说。"""
    a = drawing(1.0)
    found, _ = pd.compare_pictures([_box("核对框 1", a, "a.png"), _box("核对框 2", jpeg(a[:800]), "b.jpg")], {}, tally={})
    gap = [f for f in found if "少了一截" in f.message]
    assert len(gap) == 1 and gap[0].severity == "info", [f.message for f in found]
    assert gap[0].message.startswith("核对框 2「") and "下边" in gap[0].message and "那一截没比" in gap[0].message
    pd.clear_memo()
    found, _ = pd.compare_pictures([_box("核对框 1", a[:, 40:], "a.png"), _box("核对框 2", jpeg(a), "b.jpg")], {},
                                   tally={})
    gap = [f.message for f in found if "少了一截" in f.message]
    assert len(gap) == 1 and gap[0].startswith("核对框 1「") and "左边" in gap[0], gap
    pd.clear_memo()
    found, _ = pd.compare_pictures([_box("核对框 1", a, "a.png"), _box("核对框 2", jpeg(a[:, :1185]), "b.jpg")], {},
                                   tally={})
    assert not [f for f in found if "少了一截" in f.message], [f.message for f in found]


def test_picture_diff_stays_free_of_models() -> None:
    """读字那一步由 `from_files._read_spots` 在函数体里接上；本模块一个字都不碰模型。"""
    src = (ROOT / "bll" / "check" / "picture_diff.py").read_text(encoding="utf-8")
    for banned in ("llm_client", "bll.ai", "ai_convert", "pdf_excel_scan", "scan_material", "qwen"):
        assert banned not in src, banned


# ---------------------------------------------------------------- 双击点亮

def test_locate_plan_lights_up_the_area(tmp_path) -> None:
    from bll.check import locate

    img = save(tmp_path / "b.jpg", drawing())
    plan = locate.plan_for({"source_file": str(img), "area": [0, 10.0, 20.0, 30.0, 12.0],
                            "where": "图纸「x」/右下角", "at_where": "图纸「x」/右下角"})
    assert plan.ok and plan.kind == "image" and plan.rects == [(10.0, 20.0, 30.0, 12.0)] and plan.depth == "area"
    pdf = tmp_path / "b.pdf"
    from PIL import Image

    Image.fromarray(drawing()).convert("RGB").save(str(pdf))
    plan = locate.plan_for({"source_file": str(pdf), "area": [0, 1, 2, 3, 4]})
    assert plan.kind == "pdf" and plan.page == 1 and plan.rects == [(1.0, 2.0, 3.0, 4.0)]
    plan = locate.plan_for({"source_file": str(img), "area": ["坏", 1]})
    assert plan.rects == [] and plan.depth == "file"
