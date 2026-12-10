"""按内容判文件 + 导出 Excel 的版式（2026-09-16 用户两条）。

用户原话：「不要让后缀影响功能，就算我没放『料单』的后缀，也要可以正常转格式」；
「此选择框下面再加一个框，用来选择导出 excel 的格式，目前我们有合同和订单的格式，
可以选择性的喂给 ai」。

锁两件事：
① `bll/formats/sniff.py` 认的是内容不是后缀——把 xls 改名叫 `表.txt`、docx 改名叫 `东西.dat`、
   PDF 去掉后缀、DXF 改名叫 `图.bin`，一律照旧认得出；反过来把一份 Markdown 改名叫 `a.xls`
   **不许**被当成 Excel（那会让下游拿它当表读，读出一堆空）。
② `bll/formats/excel_layouts.py` 的列名**现读 templates/ 那份原版**，不在 YAML 里另抄一份——
   三种单据的表头逐字不同（合同「高度H（mm）」/ 订单「高度（mm）」/ 明细「高度(mm)」，
   明细的宽度列还多一个 W）；合同最右那栏是整块文书（带占位符），不许被当成一列。
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SAMPLES = ROOT / "samples"
pytestmark = pytest.mark.skipif(not SAMPLES.is_dir(), reason="samples/ 不在（真实客户数据，不进 git）")


def _s(name: str) -> Path:
    p = SAMPLES / name
    if not p.is_file():
        pytest.skip(f"没有这份样例：{name}")
    return p


# ---------------------------------------------------------------- ① 按内容判

def test_sniff_reads_content_not_suffix(tmp_path) -> None:
    from bll.formats.sniff import sniff

    cases = [
        (_s("26.8.17金昌达合同带料钢均质夹胶.pdf"), "料单", "pdf_text"),       # 后缀整个没有
        (_s("26.8.13山东冠鲁歇甲城料单带单价.xls"), "表.txt", "sheet"),        # 后缀是错的
        (ROOT / "docs" / "下单信息表.docx", "东西.dat", "docx"),
        (ROOT / "templates" / "订单.xlsx", "noext", "sheet"),
        (ROOT / "CONVENTIONS.md", "a.xls", "text"),                        # 反过来：别当成 Excel
    ]
    for src, newname, want in cases:
        if not src.is_file():
            continue
        dst = tmp_path / newname
        shutil.copy(src, dst)
        got = sniff(dst)
        assert got.kind == want, f"{src.name} 改名叫 {newname} 之后判成了 {got.kind}"
        assert got.zh and "认不出" not in got.zh


def test_sniff_pdf_kinds_and_helpers() -> None:
    from bll.formats.sniff import sniff

    text_pdf = sniff(_s("26.8.17金昌达合同带料钢均质夹胶.pdf"))
    assert text_pdf.kind == "pdf_text" and text_pdf.is_pdf
    assert not text_pdf.is_image_like          # 文字版 PDF 不该被送去打视觉模型
    scan = sniff(_s("26.8.17山东冠鲁回传合同.pdf"))
    assert scan.kind == "pdf_scan" and scan.is_image_like
    sheet = sniff(_s("26.8.13山东冠鲁歇甲城料单带单价.xls"))
    assert sheet.is_table_file and not sheet.is_pdf


def test_sniff_says_why_when_it_cannot_tell(tmp_path) -> None:
    from bll.formats.sniff import sniff

    missing = sniff(tmp_path / "没有.pdf")
    assert missing.kind == "unknown" and "找不到" in missing.why
    empty = tmp_path / "空.txt"
    empty.write_bytes(b"")
    assert sniff(empty).kind == "unknown" and "空文件" in sniff(empty).why
    blob = tmp_path / "乱码.bin"
    blob.write_bytes(bytes(range(256)) * 4)
    got = sniff(blob)
    assert got.kind == "unknown" and got.why and "Traceback" not in got.why


def test_sniff_finds_csv_and_dxf_without_suffix(tmp_path) -> None:
    from bll.formats.sniff import sniff

    csv_path = tmp_path / "随便.dat"
    csv_path.write_text("编号,宽,高\nA1,1000,500\nA2,800,600\n", encoding="utf-8")
    assert sniff(csv_path).kind == "csv"
    prose = tmp_path / "一段话.dat"
    prose.write_text("这是一段话，不是表格。\n第二行也是话。\n", encoding="utf-8")
    assert sniff(prose).kind == "text"


# ---------------------------------------------------------------- ② 导出版式

def test_layouts_read_real_headers_from_templates() -> None:
    from bll.formats.excel_layouts import available, load_layout

    keys = {lay.key for lay in available()}
    assert {"order", "contract", "detail"} <= keys

    order = load_layout("order")
    assert order.ok and order.columns[:2] == ["序号", "编号"]
    assert "高度（mm）" in order.columns and order.columns[-1] == "备注"

    contract = load_layout("contract")
    assert contract.ok and contract.columns[0] == "编号"
    assert "高度H（mm）" in contract.columns          # 合同的表头逐字与订单不同
    # 合同最右那栏是「提货方式：…{{占位符}}」整块文书，不是逐行的列，不许混进来
    assert not any("提货" in c for c in contract.columns)
    assert contract.columns[-1] == "金额/元"

    detail = load_layout("detail")
    assert detail.ok and "宽度W(mm)" in detail.columns   # 原版就多一个 W，照抄不改


def test_layout_prompt_pins_columns_and_forbids_making_numbers_up() -> None:
    from bll.formats.excel_layouts import load_layout, prompt_block

    block = prompt_block(load_layout("contract"))
    assert "「编号」" in block and "「高度H（mm）」" in block
    assert "绝不算、绝不补、绝不编" in block      # 铁律 3
    assert "不要增加列" in block
    assert prompt_block(load_layout("nope")) == ""     # 取不到版式就不喂，别瞎编一段


def test_missing_layout_is_reported_not_guessed(monkeypatch) -> None:
    from bll.formats import excel_layouts

    monkeypatch.setattr(excel_layouts, "_declared",
                        lambda: [{"key": "ghost", "title": "不存在的单据", "template": "没有这份.xlsx"}])
    lay = excel_layouts.load_layout("ghost")
    assert not lay.ok and not lay.columns
    assert "找不到版式模板" in lay.why and "不指定" in lay.why
    assert excel_layouts.prompt_block(lay) == ""
