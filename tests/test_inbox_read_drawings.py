"""AI 收件箱读图纸（2026-10-11 用户「检查 AI 收件箱是否可以自行浏览所有格式的文件，包括 CAD 和图片」→「多几分钟都可以，你做吧」）。

钉住的口径（`bll/inbox/ai_read.py` 文件头）：
- DWG / DXF 走 `read_content(automatic=True)`：正文是程序整理的清单 + 图上文字，交给模型的只是文字；读到的项**只算可推断**，
  证据出处只写文件名（2026-10-15 起不挂「（AI 读图纸）」、依据格不写「需对着图纸核对」）；读后记录带 `origin="drawing"`；
- 矢量图纸 PDF 读文字层；没有文字层、连图都没备出来的记成没读成（2026-10-14 起备得出图的交给模型认，
  见 `tests/test_auto_orient.py`）；
- DWG 转不出而本机没有 CAD 通道算一时没成（不记进公司共享的读后记录）；
- 单据类型标成「图纸」的照片走图片那条路（视觉模型抄字），不再被一刀切跳过；
- 开关 `ai.read_drawings` 关着时回到原先：DWG / DXF 不读、矢量 PDF 记成 `NOT_READ_DRAWING_PDF`、小窗按「DWG / DXF 图纸」数；
- `LOGIC_VERSION` 加了一（有图纸、资料没变的单要重算一遍才轮到读图纸）；模板与代码缺省逐格相等。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.ai import availability, llm_client  # noqa: E402
from bll.ai.llm_client import ChatResult  # noqa: E402
from bll.inbox import ai_read, evidence, facts_store, service  # noqa: E402
from bll.inbox.checklist import INFERRED  # noqa: E402
from bll.inbox.config import INBOX_DEFAULTS, inbox_settings  # noqa: E402
from tests.inbox_builders import add_file, add_order, item, new_db  # noqa: E402


def _dxf(path: Path) -> Path:
    import ezdxf

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_text("业务员：张三").set_placement((10, 10))
    msp.add_text("技术要求：精磨四边，钢化打3C标").set_placement((10, 25))
    msp.add_text("玻璃配置 6+12A+6钢化中空").set_placement((10, 40))
    doc.saveas(str(path))
    return path


def _order_with(tmp_path: Path, name: str, *, kind: str, doc_kind: str = "", body=None):
    conn = new_db(tmp_path)
    oid = add_order(conn)
    fid = add_file(conn, oid, name, kind=kind, doc_kind=doc_kind)
    p = tmp_path / name
    if body is not None:
        body(p)
    conn.execute("UPDATE files SET src_path = ? WHERE id = ?", (str(p), fid))
    conn.commit()
    data = evidence.load(conn, oid)
    f = next(x for x in data.files if x["id"] == fid)
    return conn, oid, data, f


@pytest.fixture
def model(monkeypatch):
    """假模型：读到「业务员：张三」那一句，交回清单上的「salesman」项（不带前置条件的项，别拿「钢化标」这种要先知道钢不钢化的）。"""
    calls: list = []

    def fake(messages, **kw):
        calls.append(messages[-1]["content"])
        return ChatResult(content=json.dumps({"items": [{"key": "salesman", "value": "张三",
                                                         "quote": "业务员：张三"}]}, ensure_ascii=False),
                          finish_reason="stop")

    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    return calls


# ---------------------------------------------------------------- 开关与缺省

def test_the_switch_defaults_agree_everywhere():
    assert ai_read.READ_DRAWINGS is True
    assert INBOX_DEFAULTS["ai"]["read_drawings"] is ai_read.READ_DRAWINGS
    assert inbox_settings()["ai"]["read_drawings"] is True, "模板 inbox.example.yaml 的 ai.read_drawings 要与代码缺省一样"
    assert ai_read.read_drawings_on({}) and ai_read.read_drawings_on(None)
    for off in (False, "false", "no", "0", "否"):
        assert not ai_read.read_drawings_on({"ai": {"read_drawings": off}}), off


def test_logic_version_bumped_so_orders_with_drawings_recompute_once():
    assert service.LOGIC_VERSION >= 4


def test_filefacts_keeps_origin_and_old_records_read_as_empty():
    facts = ai_read.FileFacts(ok=True, origin=ai_read.ORIGIN_DRAWING)
    assert ai_read.FileFacts.from_dict(facts.to_dict()).origin == ai_read.ORIGIN_DRAWING
    assert "origin" not in ai_read.FileFacts(ok=True).to_dict()
    assert ai_read.FileFacts.from_dict({"items": [], "ok": True}).origin == ""


# ---------------------------------------------------------------- DXF：程序读成文字 → 模型 → 只算可推断

def test_a_dxf_is_read_as_text_and_its_items_count_only_as_inferred(tmp_path, model):
    conn, oid, data, f = _order_with(tmp_path, "编号图.dxf", kind="dxf", doc_kind="drawing", body=_dxf)
    text, transcribed, why, transient, origin = ai_read._source(conn, data, f, settings=inbox_settings())  # noqa: SLF001
    assert "精磨四边" in text and "6+12A+6" in text, text
    assert not transcribed and why == "" and not transient and origin == ai_read.ORIGIN_DRAWING
    # 读后记录带 origin；证据只算可推断
    todo, _old = ai_read.pending_files(conn, data, inbox_settings())
    assert [x["id"] for x in todo] == [f["id"]], "图纸要排进待读"
    report = ai_read.read_order(conn, oid)
    assert report.read == 1 and not report.failed, report
    assert len(model) == 1 and "精磨四边" in model[0]
    stored = facts_store.get_many(conn, [ai_read.fact_key(f)], int(inbox_settings().get("spec_version") or 1))
    assert stored[ai_read.fact_key(f)]["origin"] == ai_read.ORIGIN_DRAWING
    res = service.evaluate(conn, oid)
    who = item(res, "salesman")
    assert who.status == INFERRED and who.value == "张三", (who.status, who.value)
    ev = who.evidences[0]
    assert ev.kind == INFERRED and ev.source == "《编号图.dxf》" and ev.quote == "业务员：张三"
    assert not ev.rule                                    # 2026-10-15 起依据格空着（原先写「需对着图纸核对」）


def test_a_dxf_without_any_text_is_recorded_as_not_read_for_good(tmp_path, model):
    def empty(p: Path) -> None:
        import ezdxf

        doc = ezdxf.new("R2010")
        doc.modelspace().add_line((0, 0), (100, 0))
        doc.saveas(str(p))

    conn, oid, data, f = _order_with(tmp_path, "空图.dxf", kind="dxf", body=empty)
    text, _t, why, transient, origin = ai_read._source(conn, data, f, settings=inbox_settings())  # noqa: SLF001
    assert text == "" and why and not transient and origin == ""
    report = ai_read.read_order(conn, oid)
    assert report.failed and not report.retry and model == []     # 没字就不问模型；记成定了的没读成


# ---------------------------------------------------------------- DWG 转不出：本机没通道算一时的

class _Got:
    def __init__(self, text="", note=""):
        self.text, self.note = text, note


def test_a_dwg_that_cannot_convert_is_transient_only_without_a_cad_channel(monkeypatch):
    from bll.dwg import service as dwg_service

    monkeypatch.setattr(dwg_service, "channel_status", lambda: {"ok": False})
    got = ai_read._drawing_source(_Got(note="转成 DXF 那一步没成"), "dwg", False)  # noqa: SLF001
    assert got == ("", False, "转成 DXF 那一步没成", True, "")
    monkeypatch.setattr(dwg_service, "channel_status", lambda: {"ok": True})
    assert ai_read._drawing_source(_Got(note="这份图纸打不开"), "dwg", False)[3] is False  # noqa: SLF001
    assert ai_read._drawing_source(_Got(note="x"), "dxf", False)[3] is False           # noqa: SLF001
    # 矢量图纸 PDF 没有文字层：记成没读成、不交给视觉模型
    assert ai_read._drawing_source(_Got(), "pdf", True) == ("", False, ai_read.NOT_READ_DRAWING_NO_TEXT, False, "")  # noqa: SLF001
    assert ai_read._drawing_source(_Got(text="图号 BLJG-101"), "pdf", True) == (  # noqa: SLF001
        "图号 BLJG-101", False, "", False, ai_read.ORIGIN_DRAWING)


# ---------------------------------------------------------------- 标成「图纸」的照片走图片那条路

def test_a_photo_labelled_as_drawing_is_transcribed_like_any_image(tmp_path, monkeypatch):
    from bll.formats import ai_convert, content

    def png(p: Path) -> None:
        from PIL import Image

        Image.new("RGB", (40, 40), "white").save(str(p))

    conn, oid, data, f = _order_with(tmp_path, "现场照片.png", kind="png", doc_kind="drawing", body=png)
    assert not ai_read.is_drawing(f) and not ai_read.skipped(f, {"ai": {"read_drawings": False}})
    seen: dict = {}

    class _Said:
        ok, text, note, transient = True, "业务员：张三", "", False

    def fake_extract(got, **kw):
        seen["images"] = len(got.images)
        return _Said()

    monkeypatch.setattr(ai_convert, "extract_text", fake_extract)
    text, transcribed, why, transient, origin = ai_read._source(conn, data, f, settings=inbox_settings())  # noqa: SLF001
    assert seen["images"] == 1 and text == "业务员：张三" and transcribed and origin == ""
    assert content is not None


# ---------------------------------------------------------------- 开关关着：原先的口径一字不变

def test_switch_off_restores_the_old_behaviour(tmp_path):
    off = inbox_settings({"ai": {"read_drawings": False}})
    conn, oid, data, f = _order_with(tmp_path, "编号图.dxf", kind="dxf", body=_dxf)
    assert ai_read.skipped(f, off)
    todo, _old = ai_read.pending_files(conn, data, off)
    assert todo == []
    on = inbox_settings()
    assert not ai_read.skipped(f, on)
    todo, _old = ai_read.pending_files(conn, data, on)
    assert [t["id"] for t in todo] == [f["id"]]
    # 2026-10-15：「这一单有 N 份文件没读到内容」那一行连同数它的 `unread` / `unread_said` 删了
    assert not hasattr(ai_read, "unread") and not hasattr(ai_read, "unread_said")


def _odd_dxf(path: Path) -> Path:
    """一片右下角开了 115×5 缺口的玻璃（FX-40，比对组3 那块的样子）+ 一片矩形（FX-41），轮廓 + 编号。"""
    import ezdxf

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_lwpolyline([(0, 0), (811, 0), (811, 5), (926, 5), (926, 3332), (0, 3332)], close=True)
    msp.add_text("FX-40", dxfattribs={"height": 100}).set_placement((400, 1600))
    msp.add_lwpolyline([(2000, 0), (3200, 0), (3200, 2000), (2000, 2000)], close=True)
    msp.add_text("FX-41", dxfattribs={"height": 100}).set_placement((2500, 1000))
    msp.add_text("业务员：张三").set_placement((10, -300))
    doc.saveas(str(path))
    return path


def test_the_inbox_reads_drawings_with_the_side_columns_and_the_format_page_does_not(tmp_path, model):
    """2026-11-24：审单读图纸那一下套着 `features.listing_sides()`，程序整理的清单多「各边宽 | 各边高」两列，
    尺寸那一条记下 `sides`；整理页、核对、转合同读同一份图纸，清单逐字照旧（交给模型的提示词不变）。"""
    from bll.formats import content

    conn, oid, data, f = _order_with(tmp_path, "异形.dxf", kind="dxf", doc_kind="drawing", body=_odd_dxf)
    text, _t, why, _transient, origin = ai_read._source(conn, data, f, settings=inbox_settings())  # noqa: SLF001
    assert origin == ai_read.ORIGIN_DRAWING and why == "", why
    assert "各边宽 | 各边高" in text and "926 / 811" in text and "3332 / 3327" in text, text
    odd = [g for g in ai_read.drawing_items(text) if g.get("no") == "FX-40"]
    assert odd and odd[0]["sides"] == "宽 926 / 811 × 高 3332 / 3327"
    plain = content.read_content(tmp_path / "异形.dxf", automatic=True)
    assert "各边宽" not in plain.text and "FX-40" in plain.text
