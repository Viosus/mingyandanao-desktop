"""项目文件夹真数据金标准（2026-12-13）：正奇未来城那一家总包的 37 个订单包（RAR，在仓库里）一包一个批次文件夹、
经真的导入链路落库、挂进照种子建的项目，再对一遍：

- 37 批；BLT402~405（06-17 / 06-18「A版替换加工图」）、BLT-101（04-13 / 04-15）两处重发各只算一次，
  并走的那两个文件夹一行都不算；BLT902 在破损补单包里又出现（应用部位不一样）= 编号撞了，交人定；
- 每批取到的版次：BLT509 原合同价、BLT510 第 3 版、BLT901 第 4 版、BLT514 第 5 版、BLT516 调回原价（第 6 版）；
  单价是盖章价格书上的数（夹具 examples 里那几格）；
- 10Low-E+12A+10 台账里没有 → 新规格、那一批金额空着；补单 / 送检批次都是待定；BLT507 有备料、项目没定 → 待定。

要随包的 7-Zip（`tools/fetch_7zip.py` 取回，不在 git）解 RAR，解不了就跳过。慢（几十秒），不进最常跑的那几份。
"""

from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CASE = ROOT / "docs" / "案例1-五局-正奇未来城"
PKGS = CASE / "案例1-五局-正奇未来城" / "订单文件"
SEEDS = CASE / "中融知识库种子"


def _skip_reason() -> str:
    if not PKGS.is_dir() or len(list(PKGS.glob("*.rar"))) < 37:
        return "仓库里没有那 37 个订单包"
    from bll import archive

    if not archive.tools_for("rar"):
        return "这台电脑上没有能解 rar 的程序（tools/fetch_7zip.py 取回随包的 7-Zip）"
    return ""


pytestmark = pytest.mark.skipif(bool(_skip_reason()), reason=_skip_reason() or "-")


@pytest.fixture(scope="module")
def view(tmp_path_factory):
    from bll.parsers import wl_settle
    from bll.pricing import price_adjust
    from bll.projects import ledger as lg
    from bll.projects import link, store
    from bll.sources import importer
    from bll.store import db as db_mod
    from bll.store import order_ops

    tmp = tmp_path_factory.mktemp("proj_real")
    mp = pytest.MonkeyPatch()
    mp.setattr(importer, "_archive_root", lambda: tmp / "archive")
    mp.setattr(importer, "_upload_to_cloud", lambda *a, **k: "")
    conn = db_mod.connect(str(tmp / "p.db"))
    try:
        price_adjust.save_ledger(conn, "wl", yaml.safe_load((SEEDS / "调价台账.yaml").read_text(encoding="utf-8")))
        wl_settle.save_rules(conn, yaml.safe_load((SEEDS / "订单包规则.yaml").read_text(encoding="utf-8")))
        seed = yaml.safe_load((SEEDS / "项目-正奇未来城.yaml").read_text(encoding="utf-8"))
        store.save_project(conn, seed["key"], seed["project"], title=seed["title"])
        for rar in sorted(PKGS.glob("*.rar")):
            oid, _ = order_ops.create_order(conn, customer=seed["project"]["customer"], project_name=rar.stem[:60])
            importer.import_file(conn, rar, parse=True, order_id=oid)
            said = link.after_import(conn, oid)
            assert "挂进项目" in said, (rar.name, said)
        v, why = lg.build(conn, seed["key"])
        assert v is not None, why
        yield v
    finally:
        conn.close()
        mp.undo()


def _batches(view, no: str):
    return [b for b in view.batches if no in b.batch.label or no in (b.batch.title or "")]


def test_37_batches_and_resends_count_once(view):
    assert len(view.batches) == 37
    empty = [b for b in view.batches if not b.batch.takeoffs and b.batch.merged_out]
    assert len(empty) == 2 and all(b.amount == Decimal(0) for b in empty)
    owners = [b for b in view.batches if any("又发过" in n for n in b.batch.notes)]
    assert sorted(b.batch.order_date.isoformat() for b in owners) == ["2025-06-17", "2026-04-13"]
    [blt101] = [b for b in owners if b.batch.order_date.isoformat() == "2026-04-13"]
    [t] = [t for t in blt101.batch.takeoffs if t.no.endswith("101")]
    assert t.history and t.current.area > t.history[0].area          # 04-15 那一份（804.62 > 782.84 那张）


def test_number_collision_is_left_for_people(view):
    assert len(view.conflicts) == 1 and "BLT902" in view.conflicts[0] and "编号撞了" in view.conflicts[0]


@pytest.mark.parametrize("no, versions", [
    ("BLT509", {"原合同价", "第1版"}),
    ("BLT510", {"第1版", "第3版"}),
    ("BLT901", {"第4版"}),
    ("BLT514", {"第1版", "第5版"}),
    ("BLT516", {"第1版", "第6版"}),
])
def test_each_batch_takes_the_version_in_force(view, no, versions):
    [b] = _batches(view, no)
    assert {ln.version for ln in b.counted_lines()} == versions


@pytest.mark.parametrize("no, spec, price", [
    ("BLT510", "6L+12A+6", "106.06"), ("BLT510", "8L+12A+8", "134.41"),
    ("BLT514", "6L+12A+6", "103.94"), ("BLT514", "8L+12A+8", "131.59"), ("BLT514", "10L+12A+8", "159.41"),
])
def test_unit_prices_are_the_stamped_ones(view, no, spec, price):
    [b] = _batches(view, no)
    got = {ln.unit_price for ln in b.counted_lines() if ln.spec == spec}
    assert got == {Decimal(price)}
    for ln in b.counted_lines():
        assert ln.amount == ln.area * ln.unit_price


def test_new_spec_supplements_and_spare_wait_for_people(view):
    assert any(ns.said.startswith("10+12A+10") for ns in view.new_specs())
    [b101] = [b for b in view.batches if b.batch.takeoffs and "BLT-101" in b.batch.label]
    assert b101.amount is None
    supplements = [b for b in view.batches if b.category in ("补单", "送检")]
    assert len(supplements) >= 9 and all(b.charge == "待定" and b.amount is None for b in supplements)
    [b507] = _batches(view, "BLT507")
    assert b507.amount is None and any(t.startswith("备料") for t in b507.pending)
