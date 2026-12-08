"""车间草稿本：扫描件 / 照片样的图纸从图签里认图号（`bll/shop/scan_refs.py`，2026-12-07）。

模型一律打桩（conftest 已把模型钉成演示模式）：这里钉的是缓存、冷却、只在有用时才认、认出来挂到页上、同步那一层接上。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.shop import config as shop_config  # noqa: E402
from bll.shop import drawing_index as dx  # noqa: E402
from bll.shop import model, refs, scan_refs  # noqa: E402

CONF = shop_config.settings({})
SHA = "ab" * 32


def _task(*reqs) -> model.ShopTask:
    task = model.ShopTask(task_no="JX261205011.1", order_no="JX261205011", flow=["切割", "钢化"])
    for i, req in enumerate(reqs, start=1):
        task.rows.append(model.TaskRow(seq=i, glass_no=f"G05-0{i}", width_mm=450, height_mm=2000 + i, qty=1,
                                       process_req=req, drawing_refs=refs.refs_in(req)))
    model.assign_row_keys(task.rows)
    return task


def _ready(monkeypatch, answers: dict) -> list:
    calls: list = []

    def fake(path, page_no, *, is_pdf, edge, should_stop=None):
        calls.append(page_no)
        got = answers.get(page_no)
        return (None, "没连上") if got is None else (got, "")

    monkeypatch.setattr(scan_refs, "_vision_ready", lambda: (True, ""))
    monkeypatch.setattr(scan_refs, "read_page", fake)
    return calls


def test_pages_read_once_are_cached_and_failures_cool_down(monkeypatch, tmp_path) -> None:
    calls = _ready(monkeypatch, {1: "G05-017", 2: ""})
    got = scan_refs.read_file(tmp_path / "x.pdf", sha=SHA, page_nos=[1, 2, 3], is_pdf=True, conf=CONF)
    assert got.refs == {1: "G05-017", 2: ""} and got.said == "没连上"
    assert sorted(calls) == [1, 2, 3]
    calls.clear()
    again = scan_refs.read_file(tmp_path / "x.pdf", sha=SHA, page_nos=[1, 2, 3], is_pdf=True, conf=CONF)
    assert again.refs == {1: "G05-017", 2: ""} and calls == [], "认过的不再认、没认成的在冷却期里也不认"


def test_nothing_is_read_when_the_model_is_unavailable_or_switched_off(monkeypatch, tmp_path) -> None:
    calls = _ready(monkeypatch, {1: "G05-017"})
    monkeypatch.setattr(scan_refs, "_vision_ready", lambda: (False, "模型是演示（mock）模式"))
    got = scan_refs.read_file(tmp_path / "x.pdf", sha=SHA, page_nos=[1], is_pdf=True, conf=CONF)
    assert got.refs == {} and got.said == "模型是演示（mock）模式" and calls == []
    off = shop_config.settings({"scan": {"workers": 0}})
    monkeypatch.setattr(scan_refs, "_vision_ready", lambda: (True, ""))
    assert scan_refs.read_file(tmp_path / "x.pdf", sha=SHA, page_nos=[1], is_pdf=True, conf=off).refs == {}
    assert calls == []


def test_the_real_unavailable_check_follows_the_conftest_mock() -> None:
    ok, why = scan_refs._vision_ready()                     # noqa: SLF001 - conftest 钉成演示模式
    assert not ok and "演示" in why


def test_wanted_refs_skips_refs_already_met_by_frames_or_pdf_words() -> None:
    frames = dx.DrawingIndex(file_id=1, sha="a" * 64, kind=dx.KIND_DWG, ok=True,
                             pages=[dx.DrawingPage(page_no=1, ref="G05-001")])
    words = dx.DrawingIndex(file_id=2, sha="b" * 64, kind=dx.KIND_PDF, ok=True,
                            pages=[dx.DrawingPage(page_no=1, tokens=["G05-002"])])
    task = _task("图号：G05-001", "图号：G05-002", "图号：G05-003", "精磨四边")
    assert scan_refs.wanted_refs([task], [frames, words]) == {"G05-003"}
    assert scan_refs.wanted_refs([_task("精磨四边")], [frames]) == set(), "行上一个图号都没有就不用认"


def test_attach_hangs_what_was_read_on_the_pages(monkeypatch, tmp_path) -> None:
    _ready(monkeypatch, {1: "G05-017", 2: "G05-049"})
    path = tmp_path / "外视图.pdf"
    path.write_bytes(b"%PDF-1.4\n")
    index = dx.DrawingIndex(file_id=9, sha=SHA, name="外视图.pdf", kind=dx.KIND_IMAGE, ok=True,
                            pages=[dx.DrawingPage(page_no=1), dx.DrawingPage(page_no=2)])
    notes = scan_refs.attach([index], {9: str(path)}, conf=CONF)
    assert [p.scan_ref for p in index.pages] == ["G05-017", "G05-049"] and notes == []
    assert "scan_ref" not in index.pages[0].to_dict(), "认出来的图号不进图纸索引那份缓存"


def test_sync_reads_scanned_pages_only_when_a_ref_is_left_over(monkeypatch, tmp_path) -> None:
    from bll.shop import sync

    seen: list = []
    monkeypatch.setattr(scan_refs, "attach", lambda images, paths, **k: seen.append(sorted(paths)) or [])
    image = dx.DrawingIndex(file_id=9, sha=SHA, kind=dx.KIND_IMAGE, ok=True, pages=[dx.DrawingPage(page_no=1)])

    class Run:
        conf = CONF
        should_stop = None

        def path_of(self, fid):
            return (str(tmp_path / f"{fid}.pdf"), "")

        def say(self, _s):
            pass

        def check(self):
            pass

    out = sync.OrderSync(order_no="JX261205011")
    sync._scan_refs(Run(), out, [_task("精磨四边")], {9: image})                    # noqa: SLF001
    assert seen == []
    sync._scan_refs(Run(), out, [_task("图号：G05-017")], {9: image})              # noqa: SLF001
    assert seen == [[9]]
