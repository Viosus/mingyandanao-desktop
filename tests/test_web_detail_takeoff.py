# -*- coding: utf-8 -*-
"""网页版整理页的「玻璃尺寸表（加工图）」（2026-11-09 天津武清区示范区）：两份加工详图放进框、转 Excel 选这一条，
走普通的转换任务出一份 xlsx（一份图纸一张工作表 + 说明）；框里混着别的文件说电脑版那一句。判据与出口是电脑版同一份
（`bll/formats/planner`、`bll/formats/detail_takeoff`）。零联网、零模型。
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from tests import detail_drawings as dd  # noqa: E402
from tests.test_detail_check_and_takeoff import _drawing  # noqa: E402
from tests.test_web_format import _add, _logged_in, _upload, _wait_queue, app  # noqa: E402,F401


def test_two_detail_drawings_turn_into_one_size_table(app, tmp_path):  # noqa: F811 - app 是夹具
    import openpyxl

    from bll.formats import planner

    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    first = Path(_drawing(a, with_s_arc=False))
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "1F玻璃-1A", 2154, 2711.86)
    second = Path(dd.save(doc, b / "1F.dxf"))
    client, h = _logged_in(app)
    with client:
        srcs = [f"staged-{_upload(client, h, '加工图.dxf', first.read_bytes())}",
                f"staged-{_upload(client, h, '1F.dxf', second.read_bytes())}"]
        _add(client, h, app, srcs)
        body = {"sources": [{"src": s} for s in srcs], "target": "xlsx", "option": planner.DETAIL_TAKEOFF}
        st = client.post("/api/format/sync", json=body, headers=h).json()
        assert planner.DETAIL_TAKEOFF in [o["value"] for o in st["options"]]
        assert st["blocked"] == ""
        out = client.post("/api/format/convert", json=body, headers=h).json()
        assert "queued" in out, out
        q, job = _wait_queue(client, out["queued"], timeout=60.0)
        assert job["state"] == "done", job
        prod = q["products"][0]
        dl = client.get(f"/api/format/products/{prod['id']}/content")
        assert dl.status_code == 200
    wb = openpyxl.load_workbook(io.BytesIO(dl.content), data_only=True)
    assert len(wb.sheetnames) == 3 and wb.sheetnames[-1] == "说明"
    nos = {str(c.value) for ws in wb.worksheets[:2] for c in ws["B"][1:] if c.value}
    assert {"立面玻璃1", "栏杆玻璃28", "1F玻璃-1A"} <= {n.split("；")[0] for n in nos}


def test_the_entry_names_are_handed_down(app, tmp_path, monkeypatch):  # noqa: F811
    """条目的原名一起交给出口（工作表名、说明页、进度、产物名用它，同电脑版，2026-11-09 复核 takeoff-2）。"""
    from bll.formats import detail_takeoff as DT
    from bll.formats import planner

    seen: list = []
    real = DT.export_detail_takeoff_xlsx

    def spy(path, **kw):
        seen.append(kw.get("names"))
        return real(path, **kw)

    monkeypatch.setattr(DT, "export_detail_takeoff_xlsx", spy)
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    first = Path(_drawing(a, with_s_arc=False))
    doc, msp = dd.new_doc()
    dd.detail(msp, 0, 0, "1F玻璃-1A", 2154, 2711.86)
    second = Path(dd.save(doc, b / "1F.dxf"))
    client, h = _logged_in(app)
    with client:
        srcs = [f"staged-{_upload(client, h, '武清加工图.dxf', first.read_bytes())}",
                f"staged-{_upload(client, h, '1F玻璃加工图.dxf', second.read_bytes())}"]
        _add(client, h, app, srcs)
        body = {"sources": [{"src": s} for s in srcs], "target": "xlsx", "option": planner.DETAIL_TAKEOFF}
        out = client.post("/api/format/convert", json=body, headers=h).json()
        assert "queued" in out, out
        _q, job = _wait_queue(client, out["queued"], timeout=60.0)
        assert job["state"] == "done", job
    assert seen == [["武清加工图.dxf", "1F玻璃加工图.dxf"]]


def test_a_text_file_put_in_last_keeps_the_picked_table(app, tmp_path):  # noqa: F811
    """先放图纸、再放一份说明（说明成了主文件）：第二个框里「玻璃尺寸表」还在、选着的不被换成「不指定」，
    说「只读图纸」、不转（2026-11-09 复核 takeoff-8：原先这一条从第二个框里消失，点确认交给模型整理）。"""
    from bll.formats import planner

    first = Path(_drawing(tmp_path, with_s_arc=False))
    client, h = _logged_in(app)
    with client:
        srcs = [f"staged-{_upload(client, h, '加工图.dxf', first.read_bytes())}",
                f"staged-{_upload(client, h, '说明.txt', '交期 9 月 30 日'.encode('utf-8'))}"]
        _add(client, h, app, srcs)
        body = {"sources": [{"src": s} for s in srcs], "target": "xlsx", "option": planner.DETAIL_TAKEOFF}
        st = client.post("/api/format/sync", json=body, headers=h).json()
        assert planner.DETAIL_TAKEOFF in [o["value"] for o in st["options"]]
        assert st["option"] == planner.DETAIL_TAKEOFF, st["option"]
        assert st["blocked"] == planner.ONLY_DRAWINGS_SAID
        out = client.post("/api/format/convert", json=body, headers=h).json()
    assert "queued" not in out, out


def test_a_non_drawing_file_keeps_the_picked_drawing_option_and_is_not_converted(app, tmp_path):  # noqa: F811
    """框还空着时先选「玻璃尺寸表 / 玻璃尺寸统计」，再放进不是图纸的文件（说明 / PDF / 图片）或只写临时信息：选着的那一条还在、
    说「框里还没有图纸。」、点确认不排进队（2026-11-09 第二轮复核 takeoff-8 剩下那一半：原先悄悄落回「不指定」，点确认交给模型整理）。
    判据是电脑版同一份 `planner`。"""
    from PIL import Image

    from bll.formats import planner
    from tests.test_web_format import _pdf_bytes

    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(buf, format="PNG")
    files = [("说明.txt", "交期 9 月 30 日".encode("utf-8")), ("合同.pdf", _pdf_bytes(1)), ("照片.png", buf.getvalue())]
    client, h = _logged_in(app)
    with client:
        for name, data in files:
            src = f"staged-{_upload(client, h, name, data)}"
            _add(client, h, app, [src])
            for option in (planner.DETAIL_TAKEOFF, planner.TAKEOFF):
                body = {"sources": [{"src": src}], "target": "xlsx", "option": option}
                st = client.post("/api/format/sync", json=body, headers=h).json()
                assert option in [o["value"] for o in st["options"]], (name, option)
                assert st["option"] == option, (name, st["option"])
                assert st["blocked"] == planner.NO_DRAWING_SAID, (name, st["blocked"])
                out = client.post("/api/format/convert", json=body, headers=h).json()
                assert "queued" not in out and out.get("said") == planner.NO_DRAWING_SAID, (name, out)
        # 只写了临时信息、框里一份文件都没有
        body = {"sources": [], "notes": "交期 9 月 30 日", "target": "xlsx", "option": planner.DETAIL_TAKEOFF}
        st = client.post("/api/format/sync", json=body, headers=h).json()
        assert st["option"] == planner.DETAIL_TAKEOFF and st["blocked"] == planner.NO_DRAWING_SAID, st
        out = client.post("/api/format/convert", json=body, headers=h).json()
        assert "queued" not in out, out


def test_a_drawing_mixed_with_a_text_file_says_the_planner_words(app, tmp_path):  # noqa: F811
    """先放一份说明、再放图纸（图纸是主文件，这一条才摆得出来）：框里混着别的文件，说电脑版那一句、不转。"""
    from bll.formats import planner

    first = Path(_drawing(tmp_path, with_s_arc=False))
    client, h = _logged_in(app)
    with client:
        srcs = [f"staged-{_upload(client, h, '说明.txt', '交期 9 月 30 日'.encode('utf-8'))}",
                f"staged-{_upload(client, h, '加工图.dxf', first.read_bytes())}"]
        _add(client, h, app, srcs)
        body = {"sources": [{"src": s} for s in srcs], "target": "xlsx", "option": planner.DETAIL_TAKEOFF}
        st = client.post("/api/format/sync", json=body, headers=h).json()
        assert st["option"] == planner.DETAIL_TAKEOFF, st["option"]
        assert st["blocked"] == planner.ONLY_DRAWINGS_SAID
        out = client.post("/api/format/convert", json=body, headers=h).json()
    assert "queued" not in out, out
