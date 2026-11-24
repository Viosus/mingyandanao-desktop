# -*- coding: utf-8 -*-
"""按库里那一单核对（`bll/check/from_db`，明言AI 的核对、导入后自动核对、阶段角标都走它）的合计自洽（2026-11-24）。

用户：「先导进来的合同不用再解析一遍了，保证后续的核对功能运作正常就行了。」按框核对每次都重新读文件，不受影响；
按库里那一单核对读的是 `contracts` 表里那一行，于是有两处要补：
- 新导入的合同：没写金额的附加计费（「副框 45元/米」）`contracts` 表里没有（`extra_rows_json` 只存写着金额的），
  原先按库里那一单核对时差的那一截报假的「金额不自洽」。现在读数快照（`files.parsed_json`）记着「附加计费读全了」
  （`bll/readout.FEES_KEY`）连同那几行，`stores.load_contract(with_fees=True)` 放回来，照按框核对那样说「核不了」。
- 老导入的合同（快照里没有那一段）：木箱、运费那时读不出来，合计比各行相加多出来的那一截说「核不了」、不报假的错；
  少了照旧报（读漏的附加计费只会让合计更大）；对得上照旧过。
`load_contract` 不给 `with_fees` 照旧；面板与收件箱只读快照的 `fields`，多出来的那一段不摆出来。
零模型、临时库。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

openpyxl = pytest.importorskip("openpyxl")

from bll import readout  # noqa: E402
from bll.check.from_db import run_check_from_db  # noqa: E402
from bll.sources.importer import import_file  # noqa: E402
from bll.store import db as db_mod  # noqa: E402
from bll.store import stores  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    c = db_mod.connect(str(tmp_path / "money_db.db"))
    yield c
    c.close()


def _contract(path: Path, *, total: float) -> Path:
    """一份带附加计费的合同：调弧（老认法也认）、运费、木箱（新认法才认、写着金额）、副框（没写金额）。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["某某玻璃有限责任公司加工承揽合同"])
    ws.append(["供方：某某玻璃有限责任公司"])
    ws.append(["需方：某某建材有限公司"])
    ws.append(["编号", "高度H（mm）", "宽度W（mm）", "数 量/片", "面积/㎡", "单价 元/㎡", "金  额/元",
               "加工要求：\n如需代办运输运费另计。"])
    ws.append(["产品名称：15mm超白钢化"])
    ws.append(["", 2000, 1000, 2, 4.0, 300, 1200.0])
    ws.append(["调弧共计3个", "", "", "", "", "300元/个", 900.0])
    ws.append(["运费", "", "", "", "", "", 500.0])
    ws.append(["木箱", "", "", 2, "", "300元/个", 600.0])
    ws.append(["副框", "", "", "", "", "45元/米", ""])
    ws.append(["合    计", "", "", 2, 4.0, "", total])
    wb.save(path)
    return path


def _import(conn, tmp_path, *, total: float):
    res = import_file(conn, _contract(tmp_path / "合同.xlsx", total=total), parse=True)
    assert res.ok and res.parsed and res.order_id, res.message
    return res


def _messages(conn, order_id) -> list[str]:
    run_id, said = run_check_from_db(conn, order_id, backfill=False)
    assert run_id, said
    return [str(r["message"]) for r in conn.execute(
        "SELECT message FROM check_findings WHERE check_run_id = ?", (run_id,)).fetchall()]


def _snapshot(conn, file_id) -> dict:
    row = conn.execute("SELECT parsed_json FROM files WHERE id = ?", (file_id,)).fetchone()
    return json.loads(row["parsed_json"])


def test_a_new_import_marks_the_snapshot_and_keeps_the_unpriced_rows(conn, tmp_path):
    res = _import(conn, tmp_path, total=3650.0)          # 3200 + 副框 450（合同上没写那 450）
    snap = _snapshot(conn, res.file_id)
    assert snap[readout.FEES_KEY]["rev"] == readout.FEES_REV
    assert [d["name"] for d in snap[readout.FEES_KEY]["unpriced"]] == ["副框"]
    assert readout.FEES_KEY not in snap["fields"], "面板与收件箱只读 fields，那一段放在外面"
    stored = [d["name"] for d in json.loads(conn.execute(
        "SELECT extra_rows_json FROM contracts WHERE file_id = ?", (res.file_id,)).fetchone()[0])]
    assert stored == ["调弧共计3个", "运费", "木箱"], "写着金额的附加计费照新认法进了库"

    plain = stores.load_contract(conn, order_id=res.order_id)
    assert plain.unpriced_extras == [] and plain.fees_complete is None, "不给 with_fees 照旧"
    full = stores.load_contract(conn, order_id=res.order_id, with_fees=True)
    assert full.fees_complete is True and [e.name for e in full.unpriced_extras] == ["副框"]

    said = _messages(conn, res.order_id)
    assert not [m for m in said if "不自洽" in m], said
    assert [m for m in said if "副框" in m and "核不了" in m and "多 450" in m], said


def test_a_new_import_that_adds_up_passes(conn, tmp_path):
    res = _import(conn, tmp_path, total=3200.0)
    said = _messages(conn, res.order_id)
    assert not [m for m in said if "不自洽" in m or "导进来时" in m], said


def _make_old(conn, file_id, *, snapshot: str | None = "strip") -> None:
    """把一份新导入的合同改成 2026-11-24 之前导进来的样子：附加计费只剩老认法认得的那一行，快照里没有 fees 那一段。"""
    old_rows = [d for d in json.loads(conn.execute(
        "SELECT extra_rows_json FROM contracts WHERE file_id = ?", (file_id,)).fetchone()[0])
        if d["name"] == "调弧共计3个"]
    conn.execute("UPDATE contracts SET extra_rows_json = ? WHERE file_id = ?",
                 (json.dumps(old_rows, ensure_ascii=False), file_id))
    snap = _snapshot(conn, file_id)
    snap.pop(readout.FEES_KEY, None)
    raw = json.dumps(snap, ensure_ascii=False) if snapshot == "strip" else (snapshot or "{}")
    conn.execute("UPDATE files SET parsed_json = ? WHERE id = ?", (raw, file_id))
    conn.commit()


@pytest.mark.parametrize("snapshot", ["strip", "{}", "坏的 JSON"])
def test_an_old_import_says_it_could_not_check_instead_of_a_false_mismatch(conn, tmp_path, snapshot):
    res = _import(conn, tmp_path, total=3200.0)
    _make_old(conn, res.file_id, snapshot=snapshot)       # 库里只剩 1200 + 900 = 2100，合计 3200
    assert stores.load_contract(conn, order_id=res.order_id, with_fees=True).fees_complete is False
    said = _messages(conn, res.order_id)
    assert not [m for m in said if "不自洽" in m], said
    hit = [m for m in said if "导进来时还读不出木箱、运费这类附加计费" in m]
    assert hit and "多 1100 元" in hit[0], said


def test_an_old_import_whose_rows_add_up_to_more_than_the_total_is_still_an_error(conn, tmp_path):
    res = _import(conn, tmp_path, total=2000.0)
    _make_old(conn, res.file_id)                          # 2100 > 2000：读漏的附加计费解释不了
    said = _messages(conn, res.order_id)
    assert [m for m in said if "金额不自洽" in m], said
    assert not [m for m in said if "导进来时" in m], said


def test_an_old_import_that_adds_up_passes(conn, tmp_path):
    res = _import(conn, tmp_path, total=2100.0)
    _make_old(conn, res.file_id)
    said = _messages(conn, res.order_id)
    assert not [m for m in said if "不自洽" in m or "导进来时" in m], said


def test_the_readout_panel_does_not_show_the_marker(conn, tmp_path):
    res = _import(conn, tmp_path, total=3650.0)
    entries = readout.order_readout(conn, res.order_id)
    labels = [label for e in entries for label, _v in e["rows"]]
    assert labels and not [x for x in labels if "fees" in x or "unpriced" in x], labels
