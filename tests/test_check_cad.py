"""核对里的 CAD 图纸：画成图、叠图比、核对员放大看（2026-12-14 用户「cad文件必须要能叠图比和放大看」）。

图纸都是用例里现画的（ezdxf），不碰真客户图纸；读字、看图那几步一律打桩，零联网。

锁住：
- `cad_pages.pdf_of`：画成 PDF、按内容存在 `cache/check_cad/`，同一份不重画（备忘清了也从磁盘拿）；
  超了核对自动读图的上限不画、说原因；按了停止不记；
- 叠图比收 DWG / DXF：两版 DXF 加了一个孔、改了一个标注，比得出来，那一句点名是哪份；
- 一个框超了页数上限，后面的页如实说（原先悄悄不比）；
- 核对员：CAD 列在文件清单里（画成几页、可以 look），look 一份 DXF 真把图交给看图那一下；
  矢量页框一小块是按那一块重新渲的；画不成的说原因；CAD 那一条不给点亮的位置（预览里点不亮）；
- run_boxes 先把用得上的 CAD 画成图，进度那一句说在画哪份；用不上的不画。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.check import cad_pages  # noqa: E402
from bll.check import picture_diff as pd  # noqa: E402


def cad(path: Path, *, dim: str = "352", hole: bool = False) -> Path:
    """一张合成的 CAD 加工图（照 test_check_picture_diff 那张合成图的样子：图框、标题栏、剖面线、孔、标注）。"""
    import ezdxf

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()

    def text(s: str, x: float, y: float, h: float = 12.0) -> None:
        msp.add_text(s, height=h).set_placement((x, y))

    msp.add_lwpolyline([(0, 0), (1200, 0), (1200, 850), (0, 850)], close=True)          # 图框
    for x in range(0, 1200, 116):
        msp.add_line((x, 850), (x, 838))
    for y in (120, 90, 60):                                                              # 标题栏
        msp.add_line((700, y), (1200, y))
    for x in (700, 820, 940, 1060):
        msp.add_line((x, 0), (x, 120))
    for (x, y, s) in ((705, 100, "MATERIAL"), (825, 100, "GLASS-T8"), (945, 100, "DWG NO"),
                      (1065, 100, "XG-2223"), (705, 70, "DESIGN"), (825, 70, "LIU"),
                      (945, 70, "DATE"), (1065, 70, "2026-09-04"), (705, 30, "SCALE 1:1")):
        text(s, x, y)
    msp.add_lwpolyline([(300, 250), (560, 250), (560, 770), (300, 770)], close=True)      # 玻璃外形
    msp.add_lwpolyline([(330, 430), (530, 430), (530, 740), (330, 740)], close=True)      # 丝印框
    for i in range(0, 260, 18):                                                          # 剖面线
        msp.add_line((300 + i, 250), (min(560, 300 + i + 180), min(430, 250 + 180)))
    msp.add_circle((430, 600), 45)                                                       # 孔
    msp.add_circle((430, 600), 38)
    msp.add_circle((318, 550), 7)
    if hole:
        msp.add_circle((470, 330), 12)
    for x in range(250, 610, 24):                                                        # 点划线
        msp.add_line((x, 600), (x + 14, 600))
    msp.add_line((300, 190), (560, 190))                                                 # 标注
    text("754", 410, 195)
    msp.add_line((600, 250), (600, 770))
    text("1334", 606, 500)
    msp.add_line((430, 230), (560, 230))
    text(dim, 475, 235)
    doc.saveas(str(path))
    return path


class _Bf:
    def __init__(self, path, fmt="dxf", doc_kind="drawing"):
        self.path, self.name, self.fmt, self.doc_kind = str(path), Path(str(path)).name, fmt, doc_kind


class _Box:
    def __init__(self, label, files):
        self.label, self.files = label, files


@pytest.fixture(autouse=True)
def _own_cache(tmp_path, monkeypatch):
    """画出来的 PDF 落这个用例自己的目录；备忘前后都清。"""
    folder = tmp_path / "check_cad"
    monkeypatch.setattr(cad_pages, "_cache_dir", lambda: folder)
    cad_pages.clear_memo()
    pd.clear_memo()
    yield folder
    cad_pages.clear_memo()
    pd.clear_memo()


# ---------------------------------------------------------------- 画成图

def test_a_dxf_is_drawn_once_and_kept_by_content(tmp_path, monkeypatch, _own_cache) -> None:
    src = cad(tmp_path / "原版.dxf")
    said: list = []
    got = cad_pages.pdf_of(src, progress=said.append)
    assert got.ok and got.pages == 1 and Path(got.path).parent == _own_cache, got
    assert any("排版" in s for s in said), said
    assert list(_own_cache.glob("*.part")) == [], "写完整才换上去，不留半份"
    # 同一份再要：不重画（备忘）；备忘清了：从磁盘拿，也不重画；内容一样换个名字：还是那一份
    from bll.dwg import to_pdf

    monkeypatch.setattr(to_pdf, "render_pdf", lambda *a, **k: pytest.fail("画过的不该再画"))
    assert cad_pages.pdf_of(src).path == got.path
    cad_pages.clear_memo()
    same = tmp_path / "改了个名.dxf"
    same.write_bytes(src.read_bytes())
    assert cad_pages.pdf_of(same).path == got.path


def test_too_big_is_not_drawn_and_says_why(tmp_path, monkeypatch) -> None:
    from bll import drawings

    monkeypatch.setattr(drawings, "auto_read_limits", lambda cfg=None: {"max_dxf_mb": 0.001, "max_pdf_pages": 120})
    got = cad_pages.pdf_of(cad(tmp_path / "大图.dxf"))
    assert not got.ok and "超过核对自动读图的上限" in got.note, got


def test_a_stopped_drawing_is_not_remembered(tmp_path) -> None:
    src = cad(tmp_path / "图.dxf")
    got = cad_pages.pdf_of(src, should_stop=lambda: True)
    assert got.stopped and not got.ok
    assert cad_pages.pdf_of(src).ok, "停下来的不记，下一次照常画"


def test_the_cache_keeps_the_latest_and_drops_stale_halves(tmp_path) -> None:
    import os
    import time

    folder = tmp_path / "check_cad"
    folder.mkdir()
    now = time.time()
    for i in range(cad_pages._KEEP + 2):
        for suffix in (".pdf", ".json"):
            f = folder / f"{i:03d}{suffix}"
            f.write_text("x", encoding="utf-8")
            os.utime(f, (now - i, now - i))
    old_part = folder / "半份.part"
    old_part.write_text("x", encoding="utf-8")
    os.utime(old_part, (now - 7200, now - 7200))
    new_part = folder / "正在画.part"
    new_part.write_text("x", encoding="utf-8")
    cad_pages._prune(folder)
    left = sorted(f.name for f in folder.glob("*.pdf"))
    assert len(left) == cad_pages._KEEP and "000.pdf" in left and f"{cad_pages._KEEP + 1:03d}.pdf" not in left
    assert not (folder / f"{cad_pages._KEEP + 1:03d}.json").exists()
    assert not old_part.exists() and new_part.exists(), "一个钟头以前的半份删掉；正在画的那份不动"


def test_cad_pages_stays_free_of_models() -> None:
    src = (ROOT / "bll" / "check" / "cad_pages.py").read_text(encoding="utf-8")
    for banned in ("llm_client", "bll.ai", "qwen"):
        assert banned not in src, banned


# ---------------------------------------------------------------- 叠图比

def test_two_versions_of_a_dxf_are_compared_as_pictures(tmp_path) -> None:
    a = cad(tmp_path / "原版.dxf", dim="352")
    b = cad(tmp_path / "改版.dxf", dim="377", hole=True)
    boxes = [_Box("核对框 1", [_Bf(a)]), _Box("核对框 2", [_Bf(b)])]
    found, ran = pd.compare_pictures(boxes, {}, tally={})
    assert ran == [pd.RULE_ID]
    diffs = [f for f in found if f.rule_id == pd.RULE_ID]
    assert diffs, [f.message for f in found]
    assert all(f.source_file == str(b) for f in diffs)
    assert all(f"图纸「{b}」" in f.where for f in diffs), [f.where for f in diffs]
    same, _ran = pd.compare_pictures([_Box("核对框 1", [_Bf(a)]), _Box("核对框 2", [_Bf(cad(tmp_path / "又一份.dxf"))])], {})
    assert not [f for f in same if f.rule_id == pd.RULE_ID], "同一张图画两遍不报不一样"


def test_a_cad_that_cannot_be_drawn_is_said_not_dropped(tmp_path) -> None:
    bad = tmp_path / "坏的.dxf"
    bad.write_text("这不是 DXF", encoding="utf-8")
    a = cad(tmp_path / "原版.dxf")
    found, _ran = pd.compare_pictures([_Box("核对框 1", [_Bf(a)]), _Box("核对框 2", [_Bf(bad)])], {})
    said = [f.message for f in found if f.rule_id == "box-nothing-to-compare"]
    assert any(m.startswith("「坏的.dxf」：") and "图纸逐处比对没比它" in m for m in said), said


def test_pages_over_the_cap_are_said(tmp_path, monkeypatch) -> None:
    """原先一个框超了页数上限，后面的页悄悄不比、报告里一句没有。"""
    from PIL import Image

    def two_pages(path: Path) -> Path:
        pages = [Image.new("RGB", (400, 300), "white") for _ in range(2)]
        pages[0].save(str(path), save_all=True, append_images=pages[1:], resolution=72)
        return path

    a, b = two_pages(tmp_path / "甲.pdf"), two_pages(tmp_path / "乙.pdf")
    extra = two_pages(tmp_path / "丙.pdf")
    cfg = {"rules": {pd.RULE_ID: {"max_pages": 1}}}
    boxes = [_Box("核对框 1", [_Bf(a, "pdf_scan", "text"), _Bf(extra, "pdf_scan", "text")]),
             _Box("核对框 2", [_Bf(b, "pdf_scan", "text")])]
    found, _ran = pd.compare_pictures(boxes, cfg)
    said = [f.message for f in found if f.rule_id == "box-nothing-to-compare"]
    assert "核对框 1「甲.pdf」一共 2 页，图纸逐处比对只比了前 1 页（一个框最多比 1 页）。" in said, said
    assert "核对框 1「丙.pdf」没进图纸逐处比对：一个框最多比 1 页，前面几份已经占满。" in said, said
    assert "核对框 2「乙.pdf」一共 2 页，图纸逐处比对只比了前 1 页（一个框最多比 1 页）。" in said, said
    assert len(said) == len(set(said))


# ---------------------------------------------------------------- 核对员放大看

def test_the_agent_can_look_at_a_dxf(tmp_path) -> None:
    from bll.check import agent as ag
    from bll.check import ai_review as ar
    from bll.check.from_files import Box, BoxFile
    from tests.test_check_agent import LLM, Script, _call

    a = cad(tmp_path / "原版.dxf")
    bad = tmp_path / "坏的.dxf"
    bad.write_text("这不是 DXF", encoding="utf-8")
    boxes = [Box(label="核对框 1", files=[BoxFile(path=str(a), fmt="dxf", doc_kind="drawing", read=True)]),
             Box(label="核对框 2", files=[BoxFile(path=str(bad), fmt="dxf", doc_kind="drawing", read=False)])]
    views = ar.render_boxes(boxes, {})
    script = Script(
        [_call(1, "look", {"items": [{"file": 1, "box": [0.35, 0.65, 0.5, 0.8]}], "question": "这里标的是多少"}),
         _call(2, "look", {"items": [{"file": 2}], "question": "写的什么"})],
        {"findings": [{"text": "标注写的是 352", "file": 1, "page": 1, "box": [0.35, 0.65, 0.5, 0.8]}]},
        look="标着 352")
    got = ag.investigate(boxes, views, {}, [], cfg={}, llm_cfg=LLM, chat_fn=script)
    assert got.ok, got.error
    first = script.calls[0][0][-1]["content"]
    assert "CAD 图纸，画成 1 页，可以 look" in first, first
    assert "CAD 图纸，" in first and "不能 look" in first, first
    assert len(script.looks) == 1, "画得成的那份真交给看图那一下；画不成的当场说"
    img = next(p for p in script.looks[0][-1]["content"] if p["type"] == "image_url")
    assert img["image_url"]["url"].startswith("data:image/jpeg;base64,")
    tool_out = [m["content"] for m in script.calls[-1][0] if m.get("role") == "tool"]
    assert any(o.startswith("「坏的.dxf」") and "用 read 或 find 看" in o for o in tool_out), tool_out
    assert got.findings and got.findings[0].area == [], "CAD 在预览里点不亮，不给位置"


def test_zooming_into_a_vector_page_renders_that_piece(tmp_path) -> None:
    """矢量页框一小块：按那一块重新渲到长边 `_LOOK_SIDE`，不是把整页的像素拉大。"""
    from bll.check import agent as ag

    got = cad_pages.pdf_of(cad(tmp_path / "图.dxf"))
    piece = ag._render_pdf_crop(got.path, 0, (0.35, 0.65, 0.5, 0.8))
    assert max(piece.size) >= ag._LOOK_SIDE - 2, piece.size
    whole, w, h = ag._render_pdf(got.path, 0)
    assert piece.size[0] > whole.size[0] * 0.15 * 1.5, "这一块比整页渲出来的同一块大得多"


# ---------------------------------------------------------------- 接进核对

def test_run_boxes_draws_the_cad_first_and_says_so(tmp_path, monkeypatch) -> None:
    from bll.check import orchestrate
    from bll.check import progress as prog

    a = cad(tmp_path / "原版.dxf")
    b = cad(tmp_path / "改版.dxf", dim="377", hole=True)
    lines: list = []
    run = orchestrate.run_boxes([("核对框 1", [str(a)]), ("核对框 2", [str(b)])], use_ai=False,
                                progress=lines.append)
    assert run.error == "", run.error
    said = [x.split("。")[0] for x in lines]
    assert "正在把「原版.dxf」画成图" in said and "正在把「改版.dxf」画成图" in said, said
    assert any(s.startswith("正在把「改版.dxf」画成图，第 1 / 1 页") for s in said), said
    assert "正在把两张图纸叠起来逐处比" in said, "按框核对那一趟先叠图比：说在叠图，不说按规则核"
    assert "box-picture-diff" in run.report.checked_rules
    assert any(f.rule_id == "box-picture-diff" for f in run.report.findings)
    # 用不上的不画：一个框（叠不了图）、不开核对员
    calls: list = []
    monkeypatch.setattr(cad_pages, "pdf_of", lambda *a, **k: calls.append(a))
    from bll.check.from_files import Box, BoxFile

    orchestrate.draw_cad([Box(label="核对框 1", files=[BoxFile(path=str(a), fmt="dxf", doc_kind="drawing")])],
                         {}, tracker=prog.Tracker(None, tick_s=0), use_ai=False)
    assert calls == []
