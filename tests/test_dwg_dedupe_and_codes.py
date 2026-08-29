"""编号图去重（B6）与单行文字的 AutoCAD 格式码（B8）。

这两条用户还没报，是 2026-08-29 查第 19 条时顺带查出来的：

- **编号图把每片玻璃画了两遍**：`dwg_activity._generate_numbering` 原先是
  `SELECT … FROM material_lines ORDER BY id LIMIT 200`——不按料单过滤、不去重。
  库里同时有「带价料单」和「提料分单」，那是同一批玻璃的两个视图。实测生成的图上
  写着「共 150 种编号」，真实只有 73 种。与 v0.2 修掉的报价翻倍是同一族根因。
- **TEXT 的格式码没剥**：MTEXT 走 `plain_text()` 剥了，单行 TEXT 没有那个方法。
  真实客户图纸 1936 条文字里 132 条带 `%%u`，会混进配置文字污染厚度指纹匹配。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.dwg.dxf_reader import strip_text_codes  # noqa: E402
from bll.pricing.engine import pick_material_list  # noqa: E402
from bll.store import db, stores  # noqa: E402
from schemas.order import MaterialLine, MaterialList, MaterialSheet  # noqa: E402


# ---------------------------------------------------------------- B6 去重

def _sheet(name: str, nos: list[str]) -> MaterialSheet:
    return MaterialSheet(sheet_name=name, lines=[
        MaterialLine(seq=i + 1, glass_no=no, width_mm=1200, height_mm=2400, qty=1)
        for i, no in enumerate(nos)])


@pytest.fixture
def conn(tmp_path):
    c = db.connect(str(tmp_path / "erpf.db"))
    yield c
    c.close()


def test_picks_one_list_not_both_views(conn) -> None:
    """带价料单与提料分单是同一批玻璃的两个视图，只能取一份。"""
    stores.save_material_list(
        conn, MaterialList(has_price=False, sheets=[_sheet("分单", ["A-1", "A-2"])]),
        order_id=1, file_id=1)
    stores.save_material_list(
        conn, MaterialList(has_price=True, sheets=[_sheet("带价", ["A-1", "A-2"])]),
        order_id=1, file_id=2)
    conn.commit()

    assert conn.execute("SELECT COUNT(*) FROM material_lines").fetchone()[0] == 4
    list_id = pick_material_list(conn)
    n = conn.execute("SELECT COUNT(*) FROM material_lines WHERE material_list_id = ?",
                     (list_id,)).fetchone()[0]
    assert n == 2, "编号图会把同一片玻璃画两遍"


def test_priced_list_wins(conn) -> None:
    """带价版优先——它是原始版本，分单是从它删列做出来的。"""
    stores.save_material_list(
        conn, MaterialList(has_price=True, sheets=[_sheet("带价", ["A-1"])]),
        order_id=1, file_id=1)
    stores.save_material_list(
        conn, MaterialList(has_price=False, sheets=[_sheet("分单", ["A-1"])]),
        order_id=1, file_id=2)
    conn.commit()
    picked = pick_material_list(conn)
    has_price = conn.execute("SELECT has_price FROM material_lists WHERE id = ?",
                             (picked,)).fetchone()[0]
    assert has_price == 1


def test_pick_without_order_id_still_picks_one(conn) -> None:
    """图纸页没有订单上下文，`order_id=None` 也必须只挑一份。"""
    assert pick_material_list(conn) is None      # 空库如实返回 None
    stores.save_material_list(
        conn, MaterialList(has_price=False, sheets=[_sheet("甲", ["A-1"])]), file_id=1)
    conn.commit()
    assert pick_material_list(conn) is not None


def test_numbering_page_no_longer_scans_the_whole_table() -> None:
    """守住这条：编号图不许再对 material_lines 全表扫描。"""
    src = (ROOT / "activity" / "dwg_activity.py").read_text(encoding="utf-8")
    assert "FROM material_lines ORDER BY id LIMIT 200" not in src
    assert "pick_material_list" in src
    assert "_NUMBERING_MAX" in src
    # 截断要如实报告，不许静默少画
    assert "没画进去" in src


# ---------------------------------------------------------------- B8 格式码

@pytest.mark.parametrize(("raw", "want"), [
    ("%%u外视面%%u", "外视面"),          # 下划线开关：排版记号，去掉
    ("%%o上划线%%o", "上划线"),
    ("%%k删除线%%k", "删除线"),
    ("宽度 1200%%p2", "宽度 1200±2"),    # ± 是替换不是删除
    ("角度 45%%d", "角度 45°"),
    ("孔径 %%c12", "孔径 Ø12"),
    ("进度 80%%%", "进度 80%"),          # `%%%` 是转义出来的百分号
    ("%%%c", "%c"),                      # 转义百分号后面正好跟 c，不许当成 %%c
    ("%%U大写也认", "大写也认"),
    ("纯文字没有码", "纯文字没有码"),
    ("%%z 认不出的码", "%%z 认不出的码"),   # 留着让人看见，不悄悄吞
])
def test_strip_text_codes(raw: str, want: str) -> None:
    assert strip_text_codes(raw) == want


def test_symbol_table_comes_from_ezdxf() -> None:
    """符号表取 ezdxf 自己那份，别抄——抄了就有第二个真值源。

    MTEXT 走 `plain_text()` 用的就是这张表，两条链路必须给出同一个字。
    """
    from ezdxf.lldxf.const import SPECIAL_CHAR_ENCODING

    for code, letter in SPECIAL_CHAR_ENCODING.items():
        assert strip_text_codes(f"X%%{code}Y") == f"X{letter}Y"


def test_dxf_reader_strips_codes_end_to_end(tmp_path) -> None:
    """真写一个 DXF 再读回来——TEXT 与 ATTRIB 两条路都要剥干净。"""
    ezdxf = pytest.importorskip("ezdxf")
    from bll.dwg.dxf_reader import read_dxf

    doc = ezdxf.new("R2010")
    msp = doc.modelspace()
    msp.add_text("%%u外视面%%u").set_placement((0, 0))
    msp.add_mtext("对照用的 MTEXT").set_location((0, 10))
    path = tmp_path / "带格式码.dxf"
    doc.saveas(str(path))

    out = read_dxf(path)
    texts = [t.text for t in out.texts]
    assert "外视面" in texts
    assert not any("%%" in t for t in texts), f"还有没剥干净的：{texts}"
