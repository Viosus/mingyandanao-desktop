# -*- coding: utf-8 -*-
"""收件核对是逐片的：5 片里只有 1 片缺参数，不许因为另外 4 片齐了就放过（2026-10-19 用户：「现在是按每一片去检查参数缺失嘛？
不能出现5片中只有一片缺失参数，但是由于其他4片有，就没有核查出来」）。

探针跑出来、这一笔修掉的四处（每一条都有一个用例在旧代码上红）：
- 料单某一行没写**数量**原先一点反应都没有（只查宽高）→ 「尺寸」没收齐「1 行没写数量」；
- 料单「1 行没写宽高」会被同一单合同 PDF 上模型读出的「3 行尺寸」盖成「已收到」→ 按行报的没收齐谁都盖不住（`ROWS_ASPECT`），
  而且有料单时模型读出的尺寸根本不进「尺寸」那一项；
- 模型从文字版 PDF 读出的「5 行尺寸（1 行没写宽高）」原先状态是「已收到」→ 没收齐、算缺、标红；
- 4 行「6钢+12A+6钢」+ 1 行「6+12A+6」：原先「钢化」=「全钢（4 行）」已收到 → 没收齐「1 行没写钢不钢」。
一直对的（这里钉住别退）：料单 1 行没写宽高、1 行没写配置；工艺审核逐片——没写宽高那一片自己「判断不了」。
零模型、临时 SQLite。
"""

from __future__ import annotations

import copy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.inbox import ai_read, checklist, evidence, facts_store, service  # noqa: E402
from bll.inbox import process_review as pr  # noqa: E402
from bll.inbox.checklist import INFERRED, PARTIAL, Evidence  # noqa: E402
from bll.inbox.config import inbox_settings  # noqa: E402
from tests.inbox_builders import add_file, add_material, add_order, item, new_db  # noqa: E402

FULL = "6钢+12A+6钢"
OK_ROW = (FULL, 1200, 800, 1)


def _order(tmp_path, rows):
    """一单 + 一份料单；rows = [(配置, 宽, 高, 数量)]。"""
    conn = new_db(tmp_path)
    oid = add_order(conn)
    mf = add_file(conn, oid, "料单.xls", doc_kind="material_list")
    ml = add_material(conn, oid, mf, [(c, w, h) for c, w, h, _q in rows])
    for i, (_c, _w, _h, q) in enumerate(rows):
        conn.execute("UPDATE material_lines SET qty = ? WHERE material_list_id = ? AND glass_no = ?",
                     (q, ml, f"BL-{i + 1}"))
    conn.commit()
    return conn, oid


def _important_missing(res) -> set:
    """算缺的「重要」项（2026-10-21 起交货日期、原片要求、价格……也是重要的，这几份只看尺寸在不在里面）。"""
    return {r.spec.key for r in res.items if r.counts_as_missing and r.spec.important}


def _ai_file(conn, oid, name, items, *, transcribed=False):
    """一份读后记录已经存好的文件（不调模型）。"""
    fid = add_file(conn, oid, name, kind="pdf")
    row = conn.execute("SELECT * FROM files WHERE id = ?", (fid,)).fetchone()
    facts = ai_read.FileFacts(items=items, ok=True, transcribed=transcribed, rev=ai_read.READER_REV)
    assert facts_store.put(conn, ai_read.fact_key(dict(row)), facts.to_dict(), model="test", spec_version=1)
    return fid


def _size_items(n_ok: int, *bad):
    items = [{"key": "sizes", "value": "1200×800", "qty": "1", "name": FULL, "no": f"C{i + 1}",
              "quote": f"C{i + 1} 1200×800 1"} for i in range(n_ok)]
    return items + list(bad)


# ---------------------------------------------------------------- 料单逐行

def test_one_row_without_height_makes_sizes_partial_and_red(tmp_path) -> None:
    conn, oid = _order(tmp_path, [OK_ROW] * 4 + [(FULL, 1200, None, 1)])
    res = service.evaluate(conn, oid, plant={})
    sizes = item(res, "sizes")
    assert sizes.status == PARTIAL and sizes.value == "4 / 5 行有宽高" and sizes.note == "1 行没写宽高"
    assert "sizes" in _important_missing(res) and res.chip()[1] == service.LEVEL_IMPORTANT


def test_one_row_without_quantity_is_caught_too(tmp_path) -> None:
    conn, oid = _order(tmp_path, [OK_ROW] * 4 + [(FULL, 1200, 800, None)])
    res = service.evaluate(conn, oid, plant={})
    sizes = item(res, "sizes")
    assert sizes.status == PARTIAL and sizes.value == "5 行都有宽高" and sizes.note == "1 行没写数量"
    assert "sizes" in _important_missing(res)
    # 两样都缺的行、各缺一样的行：两句都说
    conn, oid = _order(tmp_path / "b", [OK_ROW] * 3 + [(FULL, None, 800, 1), (FULL, 1200, 800, None)])
    sizes = item(service.evaluate(conn, oid, plant={}), "sizes")
    assert sizes.value == "4 / 5 行有宽高" and sizes.note == "1 行没写宽高；1 行没写数量"


def test_one_row_without_config_makes_process_partial(tmp_path) -> None:
    conn, oid = _order(tmp_path, [OK_ROW] * 4 + [("", 1200, 800, 1)])
    proc = item(service.evaluate(conn, oid, plant={}), "process")
    assert proc.status == PARTIAL and proc.note == "1 行没写玻璃配置"
    assert "中空（4 行）" in proc.value


def test_a_group_that_never_says_tempered_or_not_is_partial(tmp_path) -> None:
    """4 行「6钢+12A+6钢」+ 1 行「6+12A+6」：那一行一片都没写钢不钢，是没写、不是「不钢化」。"""
    conn, oid = _order(tmp_path, [OK_ROW] * 4 + [("6+12A+6", 1200, 800, 1)])
    temper = item(service.evaluate(conn, oid, plant={}), "temper")
    assert temper.status == PARTIAL and temper.note == "1 行没写钢不钢"
    assert temper.value == "全钢（4 行）；没写（1 行）", "值不许被归成选项「不钢化」"
    # 写明了「不钢」的不是没写
    evs = evidence.config_evidence("6不钢+12A+6不钢", 2, dict(source="料单 · 玻璃配置", scope="x", lines=2))
    temper_ev = [e for e in evs if e.key == "temper"]
    assert len(temper_ev) == 1 and temper_ev[0].value == "不钢化" and not temper_ev[0].partial
    # 合同加工要求整单写了「钢化」盖得住（整单口径）；别的组写了全钢盖不住（同「有几片没写钢不钢」那条）
    assert checklist._covered(Evidence("temper", "没写", partial="1 行没写钢不钢", scope="6+12A+6"),          # noqa: SLF001
                              [Evidence("temper", "钢化", source="合同")])
    assert not checklist._covered(Evidence("temper", "没写", partial="1 行没写钢不钢", scope="6+12A+6"),      # noqa: SLF001
                                  [Evidence("temper", "全钢", scope=FULL, lines=4)])


# ---------------------------------------------------------------- 别的文件盖不住、模型读的也按行

def test_sizes_read_by_the_model_from_another_file_do_not_cover_the_material_list(tmp_path) -> None:
    conn, oid = _order(tmp_path, [OK_ROW] * 4 + [(FULL, 1200, None, 1)])
    _ai_file(conn, oid, "合同.pdf", _size_items(3))             # 有文字层的 PDF：模型读出 3 行尺寸都齐
    res = service.evaluate(conn, oid, plant={})
    sizes = item(res, "sizes")
    assert sizes.status == PARTIAL and sizes.note == "1 行没写宽高" and sizes.value == "4 / 5 行有宽高"
    assert all(e.source in ("料单",) for e in sizes.evidences), "有料单时模型读出的尺寸不进这一项"
    # 页签展开那几行照旧有模型读的（那是给人看的数据，不是判缺的证据）
    assert len([p for p in res.products if p.row]) == 5 + 3
    # 按行报的没收齐，判据上就谁都盖不住
    rows_partial = Evidence("sizes", "4 / 5 行有宽高", partial="1 行没写宽高", aspect=checklist.ROWS_ASPECT)
    assert not checklist._covered(rows_partial, [Evidence("sizes", "3 行尺寸")])                              # noqa: SLF001
    assert not checklist._covered(rows_partial, [Evidence("sizes", "3 行尺寸", aspect=checklist.ROWS_ASPECT)])  # noqa: SLF001


def test_model_read_sizes_with_one_bare_row_are_partial(tmp_path) -> None:
    bad = {"key": "sizes", "value": "", "qty": "1", "name": FULL, "no": "C5", "quote": "C5 1"}
    conn = new_db(tmp_path)
    oid = add_order(conn)
    _ai_file(conn, oid, "下单资料.pdf", _size_items(4, bad))      # 文字版 PDF：算收到
    res = service.evaluate(conn, oid, plant={})
    sizes = item(res, "sizes")
    assert sizes.status == PARTIAL and sizes.note == "1 行没写宽高" and sizes.value == "5 行尺寸（1 行没写宽高）"
    assert "sizes" in _important_missing(res) and res.chip()[1] == service.LEVEL_IMPORTANT
    # 扫描件（模型抄的字）照旧只算可推断，没写的那一行写在值里
    conn = new_db(tmp_path / "scan")
    oid = add_order(conn)
    _ai_file(conn, oid, "下单资料.pdf", _size_items(4, bad), transcribed=True)
    sizes = item(service.evaluate(conn, oid, plant={}), "sizes")
    assert sizes.status == INFERRED and sizes.value == "5 行尺寸（1 行没写宽高）"


def test_model_read_quantity_is_checked_only_when_that_file_has_quantities() -> None:
    how = dict(source="《下单资料.pdf》")
    # 4 行有数量、第 5 行没有：没收齐
    items = _size_items(4, {"key": "sizes", "value": "900×600", "name": FULL, "no": "C5", "quote": "C5 900×600"})
    ev = [e for e in ai_read._product_evidence(items, file_id=1, how=how) if e.key == "sizes"][0]  # noqa: SLF001
    assert ev.partial == "1 行没写数量" and ev.aspect == checklist.ROWS_ASPECT and ev.value == "5 行尺寸"
    # 一行数量都没交：多半是单据上没有那一列，不判缺
    items = [dict(it, qty="") for it in _size_items(5)]
    ev = [e for e in ai_read._product_evidence(items, file_id=1, how=how) if e.key == "sizes"][0]  # noqa: SLF001
    assert ev.partial == "" and ev.value == "5 行尺寸"
    # 认不出宽 × 高、照原样摆着的那一行（「宽1500 高700」）不算没写宽高
    items = _size_items(2, {"key": "sizes", "value": "宽1500 高700", "qty": "1", "quote": "宽1500 高700"})
    ev = [e for e in ai_read._product_evidence(items, file_id=1, how=how) if e.key == "sizes"][0]  # noqa: SLF001
    assert ev.partial == "" and ev.value == "3 行尺寸"


# ---------------------------------------------------------------- 工艺审核照旧逐片

def test_process_review_judges_the_row_without_a_size_on_its_own(tmp_path) -> None:
    conn, oid = _order(tmp_path, [OK_ROW, (FULL, 1200, None, 1)])
    plant = copy.deepcopy(pr.template_plant())
    for eq in plant["equipment"].values():
        eq["present"] = True
        for key, cell in (eq.get("params") or {}).items():
            if not isinstance(cell, dict):
                continue
            if key.startswith("min_") or key in ("radius_min", "hole_min", "thin_below_mm"):
                cell["value"] = 1
            elif key == "thickness_min":
                cell["value"] = 3
            elif key == "thickness_max":
                cell["value"] = 25
            elif key == "max_plies":
                cell["value"] = 10
            else:
                # 上限（含 2026-11-15 加的软上限、高压釜、成品最厚、最重）一律 6000，开关都能
                cell["value"] = 6000 if cell.get("unit") else True
    assert pr.store(conn, {"ok": True, "plant": plant, "values": {"x": 1}, "quotes": {}, "knowledge": "k"}, inbox_settings())
    rows = {r.no: r for r in service.evaluate(conn, oid, plant={}).review.rows}
    assert rows["BL-1"].status_zh == "能做"
    assert rows["BL-2"].status_zh == "判断不了" and rows["BL-2"].reasons == ["没写宽高"] and rows["BL-2"].size == "宽高未提供"


def test_logic_version_bumped_so_upgraded_machines_recompute() -> None:
    assert service.LOGIC_VERSION >= 7
