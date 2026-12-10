"""DXF 读取器与 DWG 内嵌缩略图提取的测试。

夹具口径：
- DXF 用 ezdxf 在 tmp_path 现造（TEXT / 带格式码的 MTEXT / 带属性的块引用 / 自定义图层 /
  两条 DIMENSION：一条有覆盖文本一条没有），不依赖 samples，CI 上也能跑；
- 缩略图必须拿**真实样例 DWG** 验证（那两个文件一个内嵌 PNG 一个内嵌 BMP，
  正好覆盖两条分支）；本机没有 samples 就 skip，不用假数据糊弄过去。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.dwg.dxf_reader import (
    DRAWING_NO_RE,
    extract_drawing_nos,
    read_drawing,
    read_dxf,
)
from bll.dwg.thumbnails import extract_dwg_thumbnail

SAMPLES = ROOT / "samples"
DWG_DIR = SAMPLES / "T6-01 玻璃提料单-0804" / "T6-01 玻璃提料单-0804"
DWG_PNG_SAMPLE = DWG_DIR / "01-玻璃加工图_t3.dwg"   # AC1032，内嵌 PNG 256x112
DWG_BMP_SAMPLE = DWG_DIR / "02-玻璃编号图.dwg"      # AC1024，内嵌 BMP（裸 DIB）

_CJK = re.compile(r"[一-鿿]")


def _make_dxf(tmp_path: Path) -> Path:
    """现造一份带全套要素的 DXF 夹具，返回路径。"""
    import ezdxf

    doc = ezdxf.new("R2013", setup=False)
    doc.layers.add("BL-TEXT")
    doc.layers.add("FRAME")
    msp = doc.modelspace()

    msp.add_text(
        "图号：BLJG-201",
        dxfattribs={"layer": "BL-TEXT", "height": 3.5, "insert": (10, 20)},
    )
    mtext = msp.add_mtext(
        "", dxfattribs={"layer": "BL-TEXT", "char_height": 2.5, "insert": (5, 6)}
    )
    # 带格式码：字高倍数 \H、颜色 \C、花括号分组、换行 \P
    mtext.text = "{\\H2.5x;\\C1;FKJG-108J}\\P精磨四边"

    block = doc.blocks.new("TITLEBLOCK")
    block.add_attdef("DWGNO", dxfattribs={"height": 4.0, "layer": "FRAME"})
    insert = msp.add_blockref("TITLEBLOCK", (100, 200), dxfattribs={"layer": "FRAME"})
    insert.add_auto_attribs({"DWGNO": "JG-YBBL-NQ-05"})

    # 有覆盖文本的标注（要收）
    msp.add_linear_dim(base=(0, 5), p1=(0, 0), p2=(1736, 0), text="1736").render()
    # 无覆盖文本的标注（dxf.text='<>'，测量值由 CAD 算，要跳过）
    msp.add_linear_dim(base=(0, 15), p1=(0, 10), p2=(500, 10)).render()

    msp.add_line((0, 0), (1, 1))

    path = tmp_path / "夹具-玻璃加工图.dxf"   # 顺带压中文路径
    doc.saveas(str(path))
    return path


# ── DXF 抽取 ─────────────────────────────────────────────────────────────


def test_read_dxf_header_and_layers(tmp_path: Path) -> None:
    doc = read_dxf(_make_dxf(tmp_path))
    assert doc.source_format == "dxf"
    assert doc.channel == "dxf"
    assert doc.dxf_version == "AC1027"          # R2013
    assert doc.source_file.endswith("夹具-玻璃加工图.dxf")
    assert {"0", "BL-TEXT", "FRAME"} <= set(doc.layers)
    assert doc.warnings == []


def test_read_dxf_entity_counts(tmp_path: Path) -> None:
    doc = read_dxf(_make_dxf(tmp_path))
    assert doc.entity_counts["TEXT"] == 1
    assert doc.entity_counts["MTEXT"] == 1
    assert doc.entity_counts["INSERT"] == 1
    assert doc.entity_counts["DIMENSION"] == 2   # 两条都计数（只有文字才筛）
    assert doc.entity_counts["LINE"] == 1
    # ATTRIB 挂在 INSERT 下面不是 modelspace 顶层实体，不该出现在计数里
    assert "ATTRIB" not in doc.entity_counts


def test_read_dxf_text_entity_fields(tmp_path: Path) -> None:
    doc = read_dxf(_make_dxf(tmp_path))
    text = _only(doc.texts, kind="TEXT")
    assert text.text == "图号：BLJG-201"
    assert text.layer == "BL-TEXT"
    assert text.x == pytest.approx(10.0)
    assert text.y == pytest.approx(20.0)
    assert text.height == pytest.approx(3.5)


def test_mtext_format_codes_stripped(tmp_path: Path) -> None:
    doc = read_dxf(_make_dxf(tmp_path))
    mtext = _only(doc.texts, kind="MTEXT")
    assert mtext.text == "FKJG-108J\n精磨四边"
    for code in ("\\H", "\\C", "\\P", "{", "}"):
        assert code not in mtext.text
    assert mtext.layer == "BL-TEXT"
    assert mtext.height == pytest.approx(2.5)    # MTEXT 字高取 char_height


def test_attrib_lands_in_both_blocks_and_texts(tmp_path: Path) -> None:
    doc = read_dxf(_make_dxf(tmp_path))

    assert len(doc.blocks) == 1
    block = doc.blocks[0]
    assert block.name == "TITLEBLOCK"
    assert block.layer == "FRAME"
    assert block.x == pytest.approx(100.0)
    assert block.y == pytest.approx(200.0)
    assert block.attributes == {"DWGNO": "JG-YBBL-NQ-05"}

    attrib = _only(doc.texts, kind="ATTRIB")
    assert attrib.text == "JG-YBBL-NQ-05"
    assert attrib.block_name == "TITLEBLOCK"
    assert attrib.tag == "DWGNO"
    assert attrib.layer == "FRAME"
    assert attrib.height == pytest.approx(4.0)


def test_dimension_keeps_override_text_only(tmp_path: Path) -> None:
    doc = read_dxf(_make_dxf(tmp_path))
    dims = [t for t in doc.texts if t.kind == "DIMENSION"]
    assert len(dims) == 1, "只有覆盖文本的标注才进 texts，测量值不许编造"
    assert dims[0].text == "1736"
    assert dims[0].x is not None and dims[0].y is not None


def test_read_dxf_collects_drawing_nos(tmp_path: Path) -> None:
    doc = read_dxf(_make_dxf(tmp_path))
    # 来自 TEXT / MTEXT / ATTRIB 三处；标注里的 1736 是尺寸不算图号
    assert doc.drawing_nos == ["BLJG-201", "FKJG-108J", "JG-YBBL-NQ-05"]


# ── 图号识别 ─────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "text, expected",
    [
        ("图号：BLJG-201", ["BLJG-201"]),
        ("图号: TBLJG-18", ["TBLJG-18"]),
        ("FKJG-108J", ["FKJG-108J"]),
        ("TBLJG-18", ["TBLJG-18"]),
        ("JG-YBBL-NQ-05", ["JG-YBBL-NQ-05"]),
        ("GL01a-01", ["GL01a-01"]),
        ("BL-JG-01", ["BL-JG-01"]),
        ("1736", []),                       # 纯尺寸数字
        ("图号：1736", []),                  # 有标签也不行，纯数字不是图号
        ("宽1736 高4653.8", []),
        ("Low-E", []),                      # 无数字：膜系词不是图号
        ("C-C", []),                        # 剖切符
        ("A-1", []),                        # 轴号（首段仅 1 字符）
        ("SGP-1.52", []),                   # 配置里的小数
        ("6+1.52PVB+6", []),                # 玻璃配置串
    ],
)
def test_drawing_no_recognition(text: str, expected: list[str]) -> None:
    assert extract_drawing_nos([text]) == expected


def test_drawing_nos_dedup_and_order() -> None:
    texts = [
        "图号：BLJG-201",
        "副框 FKJG-108J",
        "BLJG-201",                         # 重复，去重
        "TBLJG-18 与 JG-YBBL-NQ-05",         # 同一条文字内按出现顺序
    ]
    assert extract_drawing_nos(texts) == [
        "BLJG-201",
        "FKJG-108J",
        "TBLJG-18",
        "JG-YBBL-NQ-05",
    ]


def test_drawing_no_re_is_reusable_constant() -> None:
    assert DRAWING_NO_RE.search("BLJG-201") is not None
    assert DRAWING_NO_RE.search("1736") is None


# ── DWG 缩略图（真实样例）─────────────────────────────────────────────────


@pytest.mark.parametrize(
    "sample, expected_size",
    [
        (DWG_PNG_SAMPLE, (256, 112)),   # 内嵌就是 PNG，原样落盘
        (DWG_BMP_SAMPLE, (256, 125)),   # 内嵌裸 BMP，需补 14 字节文件头再转 PNG
    ],
)
def test_extract_dwg_thumbnail_on_samples(tmp_path: Path, sample: Path, expected_size) -> None:
    if not sample.is_file():
        pytest.skip("本机无样例 DWG")
    from PIL import Image

    out = tmp_path / f"{sample.stem}.png"
    saved = extract_dwg_thumbnail(sample, out)
    assert saved == str(out)
    assert out.is_file()
    assert out.stat().st_size > 0
    with Image.open(out) as im:
        im.load()
        assert im.format == "PNG"
        assert im.size == expected_size
        assert im.width > 0 and im.height > 0


def test_extract_dwg_thumbnail_returns_none_for_non_dwg(tmp_path: Path) -> None:
    junk = tmp_path / "不是图纸.txt"
    junk.write_text("随便写点什么", encoding="utf-8")
    assert extract_dwg_thumbnail(junk, tmp_path / "out.png") is None
    assert not (tmp_path / "out.png").exists()


def test_extract_dwg_thumbnail_returns_none_for_missing_file(tmp_path: Path) -> None:
    assert extract_dwg_thumbnail(tmp_path / "没有这个文件.dwg", tmp_path / "out.png") is None


# ── read_drawing 分发 ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "sample, version",
    [(DWG_PNG_SAMPLE, "AC1032"), (DWG_BMP_SAMPLE, "AC1024")],
)
def test_read_drawing_on_dwg_reports_instead_of_guessing(sample: Path, version: str) -> None:
    if not sample.is_file():
        pytest.skip("本机无样例 DWG")
    doc = read_drawing(sample)
    assert doc.source_format == "dwg"
    assert doc.dwg_version == version
    assert doc.warnings and "DWG 需先转 DXF" in doc.warnings[0]
    # 没转换就不许有内容——一条也不能编
    assert doc.texts == []
    assert doc.blocks == []
    assert doc.drawing_nos == []
    assert doc.entity_counts == {}
    assert doc.dxf_version == ""
    assert doc.thumbnail_path == ""      # 没给 thumbnail_dir 就不落盘


def test_read_drawing_on_dwg_can_save_thumbnail(tmp_path: Path) -> None:
    if not DWG_PNG_SAMPLE.is_file():
        pytest.skip("本机无样例 DWG")
    doc = read_drawing(DWG_PNG_SAMPLE, thumbnail_dir=tmp_path)
    assert doc.thumbnail_path
    assert Path(doc.thumbnail_path).is_file()
    assert doc.warnings == ["DWG 需先转 DXF，本次未读取图内文字"]      # 铁律 12：不带「见设置页」


def test_read_drawing_on_dxf_delegates(tmp_path: Path) -> None:
    doc = read_drawing(_make_dxf(tmp_path))
    assert doc.source_format == "dxf"
    assert doc.drawing_nos == ["BLJG-201", "FKJG-108J", "JG-YBBL-NQ-05"]


# ── 坏文件：中文人话报错 ──────────────────────────────────────────────────


def _assert_chinese_message(exc: pytest.ExceptionInfo) -> None:
    msg = str(exc.value)
    assert _CJK.search(msg), f"报错必须是中文人话：{msg!r}"
    for leak in ("Traceback", "Error:", "DXFStructureError", "Exception"):
        assert leak not in msg, f"异常类名/堆栈不许露给用户：{msg!r}"


def test_read_dxf_on_garbage_raises_chinese(tmp_path: Path) -> None:
    bad = tmp_path / "坏文件.dxf"
    bad.write_text("这压根不是 DXF 内容", encoding="utf-8")
    with pytest.raises(ValueError) as exc:
        read_dxf(bad)
    _assert_chinese_message(exc)
    assert "不是有效的 DXF 图纸" in str(exc.value)


def test_read_dxf_on_empty_file_raises_chinese(tmp_path: Path) -> None:
    empty = tmp_path / "空文件.dxf"
    empty.write_bytes(b"")
    with pytest.raises(ValueError) as exc:
        read_dxf(empty)
    _assert_chinese_message(exc)


def test_read_dxf_on_missing_file_raises_chinese(tmp_path: Path) -> None:
    with pytest.raises(ValueError) as exc:
        read_dxf(tmp_path / "没有这个文件.dxf")
    _assert_chinese_message(exc)
    assert "找不到" in str(exc.value)


def test_read_dxf_on_dwg_raises_chinese_hint() -> None:
    if not DWG_PNG_SAMPLE.is_file():
        pytest.skip("本机无样例 DWG")
    with pytest.raises(ValueError) as exc:
        read_dxf(DWG_PNG_SAMPLE)
    _assert_chinese_message(exc)
    assert "不能直接当 DXF 读" in str(exc.value)
    assert "请" not in str(exc.value) and "设置页" not in str(exc.value)   # 铁律 12：只说原因


def test_read_drawing_on_missing_file_raises_chinese(tmp_path: Path) -> None:
    with pytest.raises(ValueError) as exc:
        read_drawing(tmp_path / "没有这个文件.dwg")
    _assert_chinese_message(exc)


# ── 2026-09-21：图纸空间也要读、OCS 反向要纠正 ───────────────────────────


def test_paper_space_texts_and_blocks_are_read(tmp_path: Path) -> None:
    """真实编号图的 194 片玻璃（带属性的块）全在图纸空间布局里，只读 Model 就是 0 片。"""
    import ezdxf

    doc = ezdxf.new("R2013", setup=False)
    doc.modelspace().add_text("Model 里的字").set_placement((0, 0))
    blk = doc.blocks.new("PIECE")
    blk.add_attdef("BH", dxfattribs={"height": 100})
    lay = doc.layouts.new("玻璃编号")
    lay.add_text("BL-201").set_placement((10, 10))
    ins = lay.add_blockref("PIECE", (500, 500))
    ins.add_auto_attribs({"BH": "BL-105"})
    path = tmp_path / "两个空间.dxf"
    doc.saveas(str(path))

    out = read_dxf(path)
    assert out.layouts[0] == "Model" and "玻璃编号" in out.layouts   # ezdxf 新建的文档还带一个空的 Layout1
    by_text = {t.text: t for t in out.texts}
    assert by_text["Model 里的字"].space == "Model"
    assert by_text["BL-201"].space == "玻璃编号"
    assert by_text["BL-105"].space == "玻璃编号" and by_text["BL-105"].kind == "ATTRIB"
    assert [b.space for b in out.blocks] == ["玻璃编号"]
    assert "BL-105" in out.drawing_nos and "BL-201" in out.drawing_nos


def test_ocs_mirrored_text_lands_on_the_right_side(tmp_path: Path) -> None:
    """extrusion=(0,0,-1) 的实体存的 x 是反号的；真实加工图里一条文字因此偏了 35.4 米。"""
    import ezdxf

    doc = ezdxf.new("R2013", setup=False)
    txt = doc.modelspace().add_text("镜像层的字", dxfattribs={"extrusion": (0, 0, -1)})
    txt.set_placement((-700.0, 500.0))
    path = tmp_path / "镜像.dxf"
    doc.saveas(str(path))

    out = read_dxf(path)
    got = _only(out.texts, kind="TEXT")
    assert got.x == pytest.approx(700.0) and got.y == pytest.approx(500.0)


def test_proxy_entities_are_counted_in_warnings(tmp_path: Path) -> None:
    """天正 / 代理实体读不出字，要报数——「读出来的文字里没有它们，不是图上没有」。"""
    path = _make_dxf(tmp_path)
    out = read_dxf(path)
    assert not any("代理实体" in w for w in out.warnings)     # 夹具里没有，不许凭空说有


# ── 小工具 ───────────────────────────────────────────────────────────────


def _only(texts, kind: str):
    hits = [t for t in texts if t.kind == kind]
    assert len(hits) == 1, f"期望正好一条 {kind}，实际 {len(hits)} 条"
    return hits[0]
