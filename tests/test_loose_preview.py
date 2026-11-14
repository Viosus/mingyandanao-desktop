"""散件审单的合同预览（2026-11-13，`bll/inbox/loose_preview.py`；手机「审几个文件」审查后的「输出文件预览」页签）。

锁的是意图（手机用户拍板「照电脑版合同预览」）：
- 几份还没建单的文件也能按读出来的信息现拼一张单据：客户 / 项目 / 日期照散件读出来的预填、表体照收件箱逐行尺寸、
  收件箱有着落的项照 `doc_preview` 那一条补，缺什么空着、一个数不编；
- 标红 / 能填 / 换版式 / 没看价权限去价，与一单的合同预览同一套（判法在 `doc_preview` 一份）；
- 人填的字按审单键存（`doc-preview-loose:<键>`），同样几份文件共用、不同键互不串；
- 没有「存进本单」（散件没单可存）。
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402

from bll.inbox import loose_preview as lp  # noqa: E402


@pytest.fixture
def conn(tmp_path, monkeypatch):
    from bll.store import db as db_mod

    path = str(tmp_path / "loose_preview.db")
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(path))
    c = real(path)
    yield c
    c.close()


def _inbox(*pieces) -> SimpleNamespace:
    return SimpleNamespace(items=[], products=list(pieces))


def _piece(no="A1", width="1200", height="800", qty="2", review=False) -> SimpleNamespace:
    from bll.inbox.products import Piece

    return Piece(name="6钢", no=no, width=width, height=height, qty=qty, row=True, review=review)


def _cells(sheet, **want):
    return [(pos, c) for pos, c in sorted(sheet.cells.items())
            if all(getattr(c, k) == v for k, v in want.items())]


def _texts(sheet) -> str:
    return "\n".join(c.text for c in sheet.cells.values())


def test_loose_set_builds_the_contract_from_prefill_and_inbox_rows(conn) -> None:
    res = _inbox(_piece("A1"), _piece("A2", width="900", height="600", qty="1", review=True))
    pv = lp.build(conn, "k1", priced=True, inbox=res,
                  prefill={"customer": "山东冠鲁玻璃", "project_name": "冠鲁（A地块）",
                           "order_date": "2026-11-13", "delivery_date": "2026-12-30"})
    assert pv.ok, pv.said
    assert pv.order_id is None and pv.layout == "contract"
    assert [s.title for s in pv.sheets] == ["加工承揽合同", "明细"]
    contract, detail = pv.sheets
    assert "需方：山东冠鲁玻璃" in _texts(contract)
    assert "2026 年 12 月 30 日" in _texts(contract), "预填的交货日期照表单印"
    # 空着、人能填的：提货方式、预付定金、需方落款那几格
    blank = {c.key or c.role for _p, c in _cells(contract, blank=True)}
    assert {"delivery_mode", "deposit", "customer_tel", "customer_address"} <= blank
    # 明细那一张：文本原件读来的行当表体（要人核的不用），面积由程序算
    assert "A1" in _texts(detail) and "A2" not in _texts(detail)
    assert {c.ref for _p, c in _cells(detail, kind="item")} == {"ai:0"}
    assert "1.9200" in _texts(detail)
    # 订单号那一格散件上没有：不能填
    assert not [c for _p, c in _cells(contract) if c.key == "contract_no" and c.editable]


def test_every_other_layout_renders_too(conn) -> None:
    res = _inbox(_piece("A1"))
    for key in lp.dp.LAYOUTS:
        pv = lp.build(conn, "k1", key, priced=True, inbox=res, prefill={"customer": "山东冠鲁玻璃"})
        assert pv.ok, (key, pv.said)
        assert pv.sheets and pv.blanks > 0
    order = lp.build(conn, "k1", "order", priced=True, inbox=res, prefill={"customer": "山东冠鲁玻璃"})
    assert order.sheets[0].title == "订单"


def test_edits_are_kept_per_audit_key_and_validated(conn) -> None:
    res = _inbox(_piece("A1"))
    assert lp.save_edit(conn, "k1", {"kind": "key", "key": "delivery_date"}, "2026-12-01") == ""
    assert lp.save_edit(conn, "k1", {"kind": "key", "key": "customer_tel"}, "13800000000") == ""
    assert lp.save_edit(conn, "k1", {"kind": "item", "ref": "ai:0", "role": "height"}, "1000") == ""
    assert lp.save_edit(conn, "k1", {"kind": "field", "key": "delivery_mode"}, "甲方自提") == ""
    assert lp.load_edits(conn, "k1")["keys"]["delivery_date"] == "2026-12-01"
    assert lp.load_edits(conn, "k2")["keys"] == {}, "不同审单键各存各的"
    # 数字那几格要是数；订单号那类程序格子不给填
    assert lp.save_edit(conn, "k1", {"kind": "item", "ref": "ai:0", "role": "height"}, "约一米二") == \
        "「约一米二」不是数，没有改。"
    lp.save_edit(conn, "k1", {"kind": "key", "key": "contract_no"}, "HT-999")
    assert "contract_no" not in lp.load_edits(conn, "k1")["keys"]
    flat = lp.build(conn, "k1", "contract_flat", priced=True, inbox=res).sheets[0]
    text = _texts(flat)
    assert "2026 年 12 月 01 日" in text and "电  话：13800000000" in text and "自提 （√）" in text
    h = next(c for _p, c in _cells(flat, kind="item", ref="ai:0", role="height"))
    assert h.text == "1000" and not h.blank
    assert "HT-999" not in text


def test_no_price_account_sees_no_price_and_cannot_type_one(conn, monkeypatch) -> None:
    res = _inbox(_piece("A1"))
    monkeypatch.setattr("bll.auth.service.can_see_price", lambda *a, **k: False)
    pv = lp.build(conn, "k1", priced=None, inbox=res, prefill={"customer": "山东冠鲁玻璃"})
    assert pv.ok and not pv.priced
    for s in pv.sheets:
        assert not _cells(s, kind="item", role="unit_price")
        assert not _cells(s, kind="field", key="deposit")


def test_empty_set_still_renders_with_blanks(conn) -> None:
    pv = lp.build(conn, "k1", priced=True, inbox=None, prefill={})
    assert pv.ok, pv.said
    assert pv.sheets and pv.blanks > 0
