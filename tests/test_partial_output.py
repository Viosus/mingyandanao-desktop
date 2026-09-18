"""信息不全也要出一张半成品（2026-09-18 用户「不要直接不出了」）。

用户原话：「转格式的时候信息不全也需要能出一张填了一点但是没填完的表，不要直接不出了。」

在此之前这几条出口是**整趟作废**：模型没读出逐片明细、没整理出表，就一个文件都不出
——而抬头、合同号、加工要求那些**模型已经抄回来的东西一并作废**，人手里什么都没有。

**这不违背铁律 3**：铁律 3 禁的是「编一个数填进去」，不是「少填几格」。
所以这份用例盯两头：
- 出得来（半成品也是产物）；
- **空着的格子仍然空着**，一个数都没有补，而且「这是半成品」要说在明处。

还有一条同样要紧：**接单页那条路的拦截不许被拆掉**。那边没有明细是「这一单还不能
出单据」，不是「这份文件没读全」——两回事，用 `allow_empty` 显式分开。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("openpyxl")

RENDERERS = [
    ("bll.exports_statement_xls", "render_statement_sheet", "对账单"),
    ("bll.exports_order_xls", "render_order_sheet", "订单"),
    ("bll.exports_contract_xls", "render_contract_sheet", "合同"),
]


def _headline_only() -> tuple[dict, dict]:
    """只读出了抬头、一行明细都没有的那种「不全」。"""
    data = {"customer": "河北金昌达玻璃制品有限公司", "contract_no": "JX20260918001",
            "supplier": "锦绣前程玻璃有限责任公司", "items": [], "contract_extras": []}
    values = {"customer": data["customer"], "contract_no": data["contract_no"],
              "requirements": "精磨四边\n钢化打3C标"}
    return data, values


def _render(mod_name: str, fn_name: str, tmp_path: Path, name: str, **kw):
    import importlib

    fn = getattr(importlib.import_module(mod_name), fn_name)
    data, values = _headline_only()
    return fn(data, values, out_path=tmp_path / f"{name}.xlsx", **kw)


@pytest.mark.parametrize("mod,fn,zh", RENDERERS)
def test_a_half_filled_document_still_comes_out(tmp_path, mod, fn, zh) -> None:
    """一行明细都没有，也要出一份——抬头那几格是模型真读出来的，不该跟着作废。"""
    out, missing, note = _render(mod, fn, tmp_path, zh, allow_empty=True)
    assert Path(out).is_file() and Path(out).stat().st_size > 3000, note
    assert any("表体整个是空的" in m for m in missing), missing
    assert "表体是空的" in note, note

    from openpyxl import load_workbook

    wb = load_workbook(out)
    try:
        said = "".join(str(c.value) for row in wb.active.iter_rows() for c in row
                       if c.value is not None)
    finally:
        wb.close()
    assert "河北金昌达玻璃制品有限公司" in said, "读出来的抬头要落到纸上"


@pytest.mark.parametrize("mod,fn,zh", RENDERERS)
def test_the_empty_cells_stay_empty(tmp_path, mod, fn, zh) -> None:
    """**半成品不等于编数**：没有的格子一个 0 都不许写（铁律 3）。"""
    from openpyxl import load_workbook

    out, _missing, _note = _render(mod, fn, tmp_path, zh, allow_empty=True)
    wb = load_workbook(out)
    try:
        nums = [c.value for row in wb.active.iter_rows() for c in row
                if isinstance(c.value, (int, float))]
    finally:
        wb.close()
    assert 0 not in nums, f"表体空着的时候写了 0：{nums}"


@pytest.mark.parametrize("mod,fn,zh", RENDERERS)
def test_the_order_page_gate_is_untouched(tmp_path, mod, fn, zh) -> None:
    """**接单页那条路照旧拦住**：那边没有明细是「这一单还不能出单据」，
    不是「这份文件没读全」。两回事，所以 `allow_empty` 缺省 False。"""
    with pytest.raises(ValueError, match="出不了"):
        _render(mod, fn, tmp_path, zh + "_不该出现")


def test_the_format_page_asks_for_the_lenient_behaviour() -> None:
    """格式页那条出口要真的传 `allow_empty=True`，不然上面几条等于白写。"""
    import inspect

    import bll.formats.any_export as mod

    src = inspect.getsource(mod.export_doc_with_layout)
    assert "allow_empty=True" in src


# ---------------------------------------------------------------- 通用那条

def test_a_failed_tidy_up_still_yields_what_was_read() -> None:
    """模型整理失败时，把**读到的原文**原样摆出来，别让人两手空空。"""
    from bll.formats.any_export import _salvage_doc          # noqa: PLC2701
    from bll.formats.content import Content

    got = _salvage_doc(Content(path="x.pdf", kind="pdf_text", ok=True,
                               text="合同号 JX001\n需方 某某公司",
                               grids=[("第一张表", [["编号", "高"], ["BL-01", "1200"]])],
                               method="抽文字层"),
                       "模型没回 JSON。")
    assert got is not None and got.ok
    assert got.tables and got.texts
    assert "没有整理完" in got.note
    assert any("半成品" in f for f in got.flags), got.flags
    assert got.needs_review is True


def test_nothing_read_means_no_file_at_all() -> None:
    """**一个字都没读出来就不出**：那时出一张空表只会让人以为转成功了
    （同本仓反复记的「假成功」那一族）。"""
    from bll.formats.any_export import _salvage_doc          # noqa: PLC2701
    from bll.formats.content import Content

    assert _salvage_doc(Content(path="y.pdf", ok=False), "什么都没读出来") is None
    assert _salvage_doc(Content(path="z.pdf", ok=True, text="   "), "空白") is None


def test_no_markdown_stars_leak_into_what_people_read() -> None:
    """这些话会**原样印进产物与提示条**（铁律 5：界面文字纯文字）。
    写 `**强调**` 的话，人看到的就是两个星号。"""
    from bll.formats.any_export import _salvage_doc          # noqa: PLC2701
    from bll.formats.content import Content

    got = _salvage_doc(Content(path="x.pdf", ok=True, text="有字"), "没成")
    said = " ".join([got.note, *got.flags])
    assert "**" not in said, said

    _data, _values = _headline_only()
    import bll.exports_statement_xls as st

    assert "**" not in st._EMPTY_BODY                        # noqa: SLF001
