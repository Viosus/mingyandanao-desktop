"""ODA 真实转换的端到端测试（装了转换器才跑，否则跳过）。

2026-08-27 现场实测记录（ODA File Converter 27.1.0，本机）：
- 01-玻璃加工图_t3.dwg（AC1032/2018，1.8MB）→ DXF 12.1MB，转换 1.1s，读图 2.7s；
  读出 42 图层 / 1936 条文字 / 识别 48 个图号，其中 46 个能对上料单的 drawing_no。
- 02-玻璃编号图.dwg（AC1024/2010，19.1MB）→ DXF 116.5MB，转换 5.4s，读图 17.5s。
- 产物命名规则确认为「原名 + 新后缀」；退出码 0 表示成功。

这套测试是 v0.1 遗留的「唯一无法在开发机闭环的模块」的补齐——在装了 ODA 的机器上
它就是真链路回归；没装的机器（如 CI）自动跳过，不误报。
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SAMPLES = ROOT / "samples" / "T6-01 玻璃提料单-0804" / "T6-01 玻璃提料单-0804"
DWG_2018 = SAMPLES / "01-玻璃加工图_t3.dwg"
MATERIAL_XLS = ROOT / "samples" / "26.8.13山东冠鲁歇甲城料单带单价.xls"


def _channel_ready() -> bool:
    try:
        from bll.dwg.channels import get_channel

        ok, _ = get_channel().available()
        return ok
    except Exception:  # noqa: BLE001 - 探测失败即视为不可用
        return False


pytestmark = pytest.mark.skipif(
    not (_channel_ready() and DWG_2018.is_file()),
    reason="本机未配置可用的 CAD 通道或缺样例 DWG",
)


@pytest.fixture(scope="module")
def converted_doc(tmp_path_factory):
    from bll.dwg.service import open_drawing

    out = tmp_path_factory.mktemp("oda")
    return open_drawing(DWG_2018, thumbnail_dir=out)


def test_real_dwg_yields_text_and_layers(converted_doc) -> None:
    """真实 DWG 经 ODA 转换后能读出图层与文字（不再是「需先转 DXF」的降级态）。"""
    doc = converted_doc
    assert doc.source_format == "dwg"
    assert doc.dwg_version == "AC1032"
    assert doc.channel == "oda"
    assert len(doc.layers) > 10, f"图层太少，疑似没真正读到内容：{doc.layers}"
    assert len(doc.texts) > 100, f"文字太少：{len(doc.texts)}"
    # 转换成功后不应再有「需先转 DXF」这条降级说明
    assert not any("需先转 DXF" in w for w in doc.warnings)


def test_real_dwg_drawing_numbers(converted_doc) -> None:
    """图号识别：这张加工图应含 BLJG-* 系列（料单的玻璃加工图编号）。"""
    nos = converted_doc.drawing_nos
    assert nos, "没识别出任何图号"
    bljg = [n for n in nos if n.startswith("BLJG-")]
    assert len(bljg) >= 5, f"BLJG 系列图号太少：{nos}"
    assert "BLJG-101" in nos


@pytest.mark.skipif(not MATERIAL_XLS.is_file(), reason="缺样例料单")
def test_drawing_numbers_link_to_material_lines(converted_doc, tmp_path) -> None:
    """核心价值验证：图上读出的图号能对上料单行（实测命中 46/48）。"""
    from bll.dwg.service import link_drawing_nos
    from bll.store import db, stores
    from tests.probes_column_map import read as read_customer      # 客户料单经 column_map（2026-12-15）

    conn = db.connect(str(tmp_path / "link.db"))
    stores.save_material_list(conn, read_customer(MATERIAL_XLS, conn=conn))
    conn.commit()

    links = link_drawing_nos(conn, converted_doc.drawing_nos)
    matched = [x for x in links if x.matched]
    conn.close()

    assert len(links) >= 20, "图号太少，样本不足以验证关联"
    ratio = len(matched) / len(links)
    assert ratio >= 0.8, f"图号关联命中率过低：{len(matched)}/{len(links)}"
    # 关联出的料单行要带真实业务字段
    sample = matched[0].material_lines[0]
    assert sample["glass_no"]
    assert sample["width_mm"] and sample["height_mm"]


def test_conversion_is_cached(tmp_path) -> None:
    """同一张图重复打开应命中缓存，不重复调用转换器（19MB 的图转一次要 5 秒）。"""
    import time

    from bll.dwg.service import convert_dwg_to_dxf

    first_t = time.time()
    p1 = convert_dwg_to_dxf(DWG_2018)
    first = time.time() - first_t

    second_t = time.time()
    p2 = convert_dwg_to_dxf(DWG_2018)
    second = time.time() - second_t

    assert p1 == p2 and Path(p1).is_file()
    # 缓存命中应当快得多（放宽到 0.5s，避免慢盘误报）
    assert second < max(0.5, first / 4), f"疑似未命中缓存：首次 {first:.2f}s，再次 {second:.2f}s"
