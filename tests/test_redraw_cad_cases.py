"""客户 CAD → 内部格式，对着员工拆的图逐片比标注的数（2026-12-12，用户放进 `docs/中融画图/` 的案例）。

案例与那家的绘图标准都不进 git（`docs/中融画图/`、`docs/绘图标准-中融玻璃/标准.json`），这两样不在、或这台电脑上
DWG 转不了，整份跳过。比的是**图上显示出来的数**（放大图里的标注按 `dimlfac` 换回真值），一个数都不许多、不许少；
员工图上手抄重复的那几个数记在 `HUMAN_EXTRA`（不是我们漏了，是人多标了一遍）。
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest
from tests.every_row import every_row

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "docs" / "中融画图"
STANDARD = ROOT / "docs" / "绘图标准-中融玻璃" / "标准.json"

#: 客户原图 → {片的编号: 员工拆的那一张}
SOURCES = {
    "索马里/采光顶夹胶玻璃加工图202611(1).dwg": {"NC612": "索马里/1.dxf", "NC301": "索马里/2.dxf",
                                                 "NC302": "索马里/3.dxf", "NC306": "索马里/4.dxf"},
    "中山项目/中山采光顶项目.dwg": {"9P-BL02": "中山项目/1.dxf", "7P-BL02": "中山项目/2.dxf"},
}
#: 员工图上多标的（同一条边标了两遍）
HUMAN_EXTRA = {"NC302": Counter({"1895": 1})}

pytestmark = pytest.mark.skipif(not (CASES.is_dir() and STANDARD.is_file()), reason="案例或那家的标准不在这台电脑上")


def _shown(e) -> str:
    """一条标注图上显示的字：写了字的照字，没写的照量出来的数乘 dimlfac。"""
    text = str(e.dxf.get("text", "") or "")
    if text and text != "<>":
        return text
    lfac = 1.0
    try:
        lfac = float(e.override().get("dimlfac", 1.0) or 1.0)
    except Exception:  # noqa: BLE001
        lfac = 1.0
    return str(int(float(e.dxf.get("actual_measurement", 0) or 0) * lfac + 0.5))


def _human(path: Path) -> Counter:
    import ezdxf

    doc = ezdxf.readfile(str(path))
    vals = Counter(_shown(e) for e in doc.modelspace().query("DIMENSION"))
    for ins in doc.modelspace().query("INSERT"):
        for x in doc.blocks.get(ins.dxf.name):
            if x.dxftype() == "TEXT" and x.dxf.text.replace("φ", "").replace(".", "").isdigit():
                vals[x.dxf.text] += 1
    return vals


@every_row("src", sorted(SOURCES))
def test_each_piece_draws_the_same_numbers_as_the_human_split(src):
    from bll.dwg import draw, public_cad
    from bll.dwg.draw import standard
    from bll.formats import redraw

    std, bad = standard.loads(STANDARD.read_text(encoding="utf-8"))
    assert not bad
    got = public_cad.read_pieces(CASES / src)
    if not got.pieces and "通道" in (got.said or ""):
        pytest.skip(got.said)
    expect = SOURCES[src]
    assert sorted(p.name for p in got.pieces) == sorted(expect), got.said
    for piece in got.pieces:
        spec = redraw.cad_ready(piece.spec, std)
        built = draw.build(spec, std)
        assert built.ok, (piece.name, built.problems)
        mine = Counter(_shown(e) for e in draw.to_doc(built).modelspace().query("DIMENSION"))
        human = _human(CASES / expect[piece.name]) - HUMAN_EXTRA.get(piece.name, Counter())
        assert mine == human, (piece.name, sorted((mine - human).elements()), sorted((human - mine).elements()))
