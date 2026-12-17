"""格式页「任何文件 → 文字 / Excel」（2026-09-16 用户三条：提取所有格式的文字、所有图片转 CAD、
pdf/txt/word/图片 转 excel；同日拍板「qwen 是主线，模块只做省 token 与防幻觉」）。

三层各锁一条：
① `content.read_content`：txt / docx / xlsx / csv 读出文字与表，不认识的后缀与老 .doc 说人话；
② `ai_convert`：Excel 直接摆表不叫模型；文字来源让 qwen 整理（这里用桩），**数字回查**把原文里
   没有的数标出来；图片来源恒 needs_review；
③ `any_export`：产物落导出目录、登记 doc_kind='converted'（不是 export，别把交付判成 done）；
   格式页上两条出口跑在线程里、产物进右栏。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.probes_pages import wait_workers  # noqa: E402

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

openpyxl = pytest.importorskip("openpyxl")


# ---------------------------------------------------------------- ① 读内容

def test_read_content_txt_docx_xlsx_csv(tmp_path) -> None:
    from bll.formats.content import read_content

    txt = tmp_path / "说明.txt"
    txt.write_text("第一行\n第二行 1234", encoding="gbk")          # gbk 也得认（铁律 7 的兄弟）
    c = read_content(txt)
    assert c.ok and c.fmt == "txt" and "1234" in c.text and "直接" in c.method

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["编号", "宽", "高"])
    ws.append(["A1", 1000, 500])
    xlsx = tmp_path / "表.xlsx"
    wb.save(xlsx)
    c = read_content(xlsx)
    assert c.ok and c.fmt == "sheet" and len(c.grids) == 1
    assert c.grids[0][1][1][1] == "1000" and "1000" in c.text

    csv = tmp_path / "表.csv"
    csv.write_text("a,b\n1,2\n", encoding="utf-8-sig")
    c = read_content(csv)
    assert c.ok and c.grids and c.grids[0][1][1] == ["1", "2"]

    docx = pytest.importorskip("docx")
    d = docx.Document()
    d.add_paragraph("合同编号 20260916")
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text = "项目", "数"
    t.cell(1, 0).text, t.cell(1, 1).text = "面积", "12.5"
    path = tmp_path / "合同.docx"
    d.save(path)
    c = read_content(path)
    assert c.ok and c.fmt == "docx" and "20260916" in c.text and c.grids and c.grids[0][1][1][1] == "12.5"


def test_read_content_refuses_unknown_and_old_doc(tmp_path) -> None:
    """2026-09-16 起按内容判：一份内容是文字的文件**不管叫什么后缀都按文字读**
    （用户「不要让后缀影响功能」），所以「认不出」这一档要拿真二进制垃圾来试。"""
    from bll.formats.content import read_content

    odd = tmp_path / "x.zzz"
    odd.write_bytes(bytes(range(256)) * 4)
    c = read_content(odd)
    assert not c.ok and c.note and "Traceback" not in c.note
    readable = tmp_path / "y.zzz"
    readable.write_text("这是一段话\n第二行\n", encoding="utf-8")
    assert read_content(readable).ok                 # 后缀再怪，内容是文字就读得出来
    from bll.parsers.registry import _OLE2_MAGIC  # noqa: PLC2701 - 同仓，共用同一张魔数表

    doc = tmp_path / "老.doc"
    doc.write_bytes(_OLE2_MAGIC + "WordDocument".encode("utf-16-le"))
    c = read_content(doc)
    # 2026-10-25 起老版 .doc 读得了；这一份只有魔数与流名、没有正文，说清读不出（不教「另存为」，铁律 12）
    assert not c.ok and "老版 Word" in c.note and "另存" not in c.note
    assert not read_content(tmp_path / "没有.txt").ok


def test_content_module_never_calls_the_model() -> None:
    import re

    src = (ROOT / "bll" / "formats" / "content.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import)\s+bll\.ai\b", src, re.M)
    assert "llm_client" not in src


# ---------------------------------------------------------------- ② qwen 主线 + 防幻觉

def _stub_chat(monkeypatch, payload: str, seen: dict) -> None:
    import bll.ai.llm_client as client
    from bll.ai.llm_client import ChatResult

    def fake_chat(messages, **kw):
        seen["messages"] = messages
        seen.update(kw)
        cb = kw.get("stream_cb")
        if cb is not None:
            for i in range(0, len(payload), 30):
                cb(payload[i:i + 30])
        return ChatResult(content=payload, finish_reason="stop")

    monkeypatch.setattr(client, "chat", fake_chat)
    monkeypatch.setattr(client, "bytes_image_data_uri", lambda *a, **kw: "data:image/jpeg;base64,AA")


def test_sheet_is_laid_out_directly_without_model(monkeypatch, tmp_path) -> None:
    from bll.formats.ai_convert import to_table
    from bll.formats.content import read_content

    seen: dict = {}
    _stub_chat(monkeypatch, "{}", seen)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["编号", "宽"])
    ws.append(["A1", 1000])
    path = tmp_path / "表.xlsx"
    wb.save(path)
    t = to_table(read_content(path))
    assert t.ok and t.headers == ["编号", "宽"] and t.rows == [["A1", "1000"]]
    assert t.method == "直接摆表" and not t.needs_review
    assert "messages" not in seen                       # 一次模型都没调


def test_sheets_go_into_the_document_without_the_model(monkeypatch, tmp_path) -> None:
    """「读出全部有用信息」那条对 Excel 也不叫模型（2026-09-16）。

    本来就是表的东西，让模型再抄一遍只会多花 token、多一个编数的机会。
    比老的 `to_table` 多一样：那边只摆第一张工作表，这边几张摆几张。
    """
    from bll.formats.ai_convert import to_document
    from bll.formats.content import read_content

    seen: dict = {}
    _stub_chat(monkeypatch, "{}", seen)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "料单"
    ws.append(["编号", "宽"])
    ws.append(["A1", 1000])
    second = wb.create_sheet("价表")
    second.append(["档", "单价"])
    second.append(["4米以内", 610])
    path = tmp_path / "两张表.xlsx"
    wb.save(path)
    doc = to_document(read_content(path))
    assert doc.ok and doc.method == "直接摆表" and not doc.needs_review
    assert [t[0] for t in doc.tables] == ["料单", "价表"], "两张工作表都要摆出来"
    assert doc.main_table[1] == ["编号", "宽"]
    assert "messages" not in seen, "Excel 源一次模型都不该调"


def test_a_document_carries_fields_and_prose_not_just_numbers(monkeypatch, tmp_path) -> None:
    """用户 2026-09-16：「我不仅仅需要数字内容，更需要加工要求等文字信息」。

    平表 {headers, rows} 里没有加工要求、合同号、需方的位置，**结构里没有位置，
    模型就必然不给**——他报的「文字一点都没提取出来」是这么来的，不是模型不会。
    """
    from bll.formats.ai_convert import to_document
    from bll.formats.content import read_content

    seen: dict = {}
    _stub_chat(monkeypatch, json.dumps({
        "doc_type": "加工承揽合同",
        "fields": [{"name": "合同号", "value": "20260818051-1"},
                   {"name": "需方", "value": "河北金昌达"},
                   {"name": "没填的", "value": "未提供"}],
        "tables": [{"title": "明细", "headers": ["编号", "宽"], "rows": [["A1", "1000"]]}],
        "texts": [{"title": "加工要求", "body": "精磨四边；钢化打客户自带标。"}],
        "note": "一句话"}, ensure_ascii=False), seen)
    src = tmp_path / "合同.txt"
    src.write_text("合同号 20260818051-1 宽 1000 精磨四边", encoding="utf-8")
    doc = to_document(read_content(src))
    assert doc.ok and doc.doc_type == "加工承揽合同"
    assert ("加工要求", "精磨四边；钢化打客户自带标。") in doc.texts
    assert dict(doc.fields)["需方"] == "河北金昌达"
    assert "没填的" not in dict(doc.fields), "「未提供」这类占位话当成没有（铁律 3）"
    assert doc.needs_review, "模型挑出来的东西恒待核"


def test_a_flat_answer_is_still_taken(monkeypatch, tmp_path) -> None:
    """模型回成旧的平表 {headers, rows} 时收下当一张表——整份丢掉长得和「这份文件是空的」
    一模一样，那是最糟的一种失败。"""
    from bll.formats.ai_convert import to_document
    from bll.formats.content import read_content

    seen: dict = {}
    _stub_chat(monkeypatch, json.dumps({"headers": ["编号"], "rows": [["A1"]]},
                                       ensure_ascii=False), seen)
    src = tmp_path / "说明.txt"
    src.write_text("编号 A1", encoding="utf-8")
    doc = to_document(read_content(src))
    assert doc.ok and doc.main_table[1] == ["编号"]


def test_text_source_goes_to_qwen_and_numbers_are_checked(monkeypatch, tmp_path) -> None:
    from bll.formats.ai_convert import check_numbers, to_table
    from bll.formats.content import read_content

    txt = tmp_path / "合同.txt"
    txt.write_text("编号 A1 宽 1,000 高 500\n编号 A2 宽 800 高 600", encoding="utf-8")
    seen: dict = {}
    _stub_chat(monkeypatch, '{"headers": ["编号", "宽", "高"], "rows": [["A1", "1000", "500"], '
                            '["A2", "800", "650"]], "note": "两行"}', seen)
    t = to_table(read_content(txt), progress=lambda n: None)
    # 2026-10-15：读法与结果那句只说怎么读的、读出了什么，不写谁读的、不讲回查
    assert t.ok and t.method == "按文字整理" and len(t.rows) == 2
    assert "qwen" not in t.note and "回查" not in t.note and "模型说明" not in t.note
    assert seen.get("json_mode") is True and callable(seen.get("stream_cb"))   # 流式 + JSON
    assert seen.get("model") == ""        # formats.yaml model.text：2026-09-16 走 flash，2026-11-17 换 qwen4 时留空（= llm.yaml text 段）
    assert "1,000" in seen["messages"][0]["content"]                            # 原文进了提示词
    assert t.needs_review and len(t.flags) == 1 and "650" in t.flags[0] and "第 2 行" in t.flags[0]
    assert check_numbers([["1000"]], "宽 1,000") == []                           # 千分位逗号不算不同


def test_image_source_is_always_review(monkeypatch) -> None:
    from bll.formats.ai_convert import extract_text, to_table
    from bll.formats.content import Content

    seen: dict = {}
    _stub_chat(monkeypatch, '{"headers": ["a"], "rows": [["1"]], "text": "图上的字"}', seen)
    c = Content(path="p.png", fmt="image", images=[b"\x89PNG"], ok=True, note="一张图片")
    t = to_table(c)
    assert t.ok and t.method == "按图整理" and t.needs_review and seen.get("use_vision") is True
    x = extract_text(c)
    assert x.ok and x.needs_review and x.text == "图上的字" and x.method == "读图上的字"
    assert "人对着" not in x.note and "视觉" not in x.note      # 2026-10-15：不再说「每个字都要人对着原图核」


def test_text_source_extract_is_free(tmp_path) -> None:
    from bll.formats.ai_convert import extract_text
    from bll.formats.content import read_content

    txt = tmp_path / "a.txt"
    txt.write_text("原文", encoding="utf-8")
    x = extract_text(read_content(txt))
    assert x.ok and x.text == "原文" and not x.needs_review and "模型" not in x.note   # 2026-10-15 不讲经没经过模型


def test_model_failure_is_a_note_not_an_exception(monkeypatch, tmp_path) -> None:
    import bll.ai.llm_client as client
    from bll.formats.ai_convert import to_table
    from bll.formats.content import read_content

    def boom(*a, **kw):
        raise client.LlmError("模型响应超时了，请稍后重试")

    monkeypatch.setattr(client, "chat", boom)
    txt = tmp_path / "a.txt"
    txt.write_text("原文 12", encoding="utf-8")
    t = to_table(read_content(txt))
    assert not t.ok and "超时" in t.note


# ---------------------------------------------------------------- ③ 落文件 + 格式页

def _use_temp_db(monkeypatch, tmp_path):
    from bll.store import db as db_mod

    db_path = str(tmp_path / "fmt.db")
    db_mod.connect(db_path).close()
    real = db_mod.connect
    monkeypatch.setattr(db_mod, "connect", lambda p=None: real(db_path))
    monkeypatch.setattr("bll.exports.export_root", lambda: _mk(tmp_path / "exports"))
    return db_path


def _mk(p):
    p.mkdir(parents=True, exist_ok=True)
    return p


def test_exports_land_in_export_dir_and_register_as_converted(monkeypatch, tmp_path) -> None:
    from bll.formats.any_export import export_content_as, export_text_file
    from bll.store import db as db_mod

    _use_temp_db(monkeypatch, tmp_path)
    seen: dict = {}
    _stub_chat(monkeypatch, '{"headers": ["项", "值"], "rows": [["面积", "12.5"]]}', seen)
    src = tmp_path / "说明.txt"
    src.write_text("面积 12.5 平方", encoding="utf-8")
    conn = db_mod.connect()
    try:
        notes: list[str] = []
        path, said = export_text_file(src, conn=conn, progress=notes.append)
        assert path and Path(path).is_file() and "12.5" in Path(path).read_text(encoding="utf-8-sig")
        assert "已提取文字" in said and "模型" not in said and notes    # 2026-10-15 不讲经没经过模型
        path2, said2 = export_content_as(src, fmt="xlsx", conn=conn)
        assert path2 and Path(path2).suffix == ".xlsx" and "1 行" in said2
        wb = openpyxl.load_workbook(path2)
        assert wb.sheetnames == ["内容", "说明"]
        assert [c.value for c in wb["内容"][2]] == ["面积", "12.5"]
        # 2026-10-15：「数字回查：表里每个数字都在原文里找得到」那句不再写进说明页（回查照跑）
        assert not any("都在原文里找得到" in str(c.value) for row in wb["说明"].iter_rows() for c in row)
        kinds = [r[0] for r in conn.execute("SELECT doc_kind FROM files ORDER BY id")]
        assert kinds == ["converted", "converted"]
    finally:
        conn.close()


def test_image_for_cad_renders_pdf_first_page(monkeypatch, tmp_path) -> None:
    from bll.formats.any_export import image_for_cad
    from tests.test_orders_workbench_offscreen import _minimal_pdf

    _use_temp_db(monkeypatch, tmp_path)
    pdf = tmp_path / "扫描.pdf"
    _minimal_pdf(pdf)
    png, err = image_for_cad(pdf)
    assert not err and png.endswith(".png") and Path(png).read_bytes()[:4] == b"\x89PNG"
    real_png = tmp_path / "x.png"
    real_png.write_bytes(Path(png).read_bytes())
    same, err2 = image_for_cad(real_png)
    assert same == str(real_png) and not err2           # 原本就认的格式原样返回，不多转一道
    missing, why = image_for_cad(tmp_path / "没有这份.png")
    assert not missing and "找不到" in why              # 不存在就说不存在，别当成能用


def test_format_page_runs_both_exports_in_worker(monkeypatch, tmp_path) -> None:
    from tests.test_format_rework_offscreen import _page

    page, _db = _page(monkeypatch, tmp_path)
    seen: dict = {}
    _stub_chat(monkeypatch, '{"headers": ["项", "值"], "rows": [["宽", "1000"]]}', seen)
    src = tmp_path / "资料.txt"
    src.write_text("宽 1000", encoding="utf-8")
    page.open_path(str(src))
    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("text"))          # noqa: SLF001
    page._on_confirm()                                                            # noqa: SLF001
    wait_workers(page)
    assert page._product_rows and page._product_rows[0]["src_path"].endswith(".txt")   # noqa: SLF001
    page._fmt_combo.setCurrentIndex(page._fmt_combo.findData("xlsx"))          # noqa: SLF001
    page._on_confirm()                                                            # noqa: SLF001
    wait_workers(page)
    assert page._product_rows[0]["src_path"].endswith(".xlsx")                  # noqa: SLF001
    assert page._export_worker is None                                            # noqa: SLF001
    assert "1 行" in page._hint.text()                                            # noqa: SLF001


def test_the_factorys_own_account_never_lands_in_a_detail_row(monkeypatch) -> None:
    """2026-10-14 真跑：订货明细前两行的备注抄进了供方的开户行与账号（那串数本来在原文落款里，数字回查拦不住）。
    厂里版式的表体里，本厂自己的账号、税号、电话、地址那一截去掉；别的话照留。"""
    from bll import company
    from bll.formats import ai_convert

    prof = {"name": "某某玻璃有限公司", "bank_name": "中国银行青县支行", "bank_account": "5380 1201 9988",
            "phone": "0317-5281158", "tax_id": "91130922MA0000000X"}
    monkeypatch.setattr(company, "profile", lambda: prof)
    rows = [["BL-1", "1000", "2000", "精磨四边；开户行：中国银行青县支行；账号：538012019988"],
            ["BL-2", "1000", "2000", "电话 0317-5281158"],
            ["BL-3", "1000", "2000", "异形"]]
    assert ai_convert.strip_own_marks(rows) == 2
    assert rows[0][3] == "精磨四边；" and rows[1][3] == "" and rows[2][3] == "异形"
    monkeypatch.setattr(company, "profile", lambda: {})
    assert ai_convert.strip_own_marks([["x", "538012019988"]]) == 0, "本厂资料读不出就不拦"


def test_a_transcribed_html_table_is_laid_out_with_its_merged_cells(monkeypatch) -> None:
    """抄字的表格写成 HTML（2026-12-16 用户「表格抄成 HTML」）：表头「规 格」一格跨两列（下面分高度、宽度），原先抄成「|」只写一段，
    表头比数据行少一格、数量往后全错一位（订单组1 两张截图）。现在照 colspan 展开，表头与数据行逐格对齐；问法里写着要 HTML。"""
    from bll.formats.ai_convert import extract_text
    from bll.formats.content import Content

    seen: dict = {}
    html = ('订单<table><tr><td>序号</td><td>编号</td><td colspan="2">规 格</td><td>数量（块）</td><td>金额</td></tr>'
            '<tr><td></td><td></td><td>高度</td><td>宽度</td><td></td><td></td></tr>'
            '<tr><td>1</td><td>一层客厅南</td><td>2655</td><td>2957</td><td>1</td><td>4160.94</td></tr></table>注：自提')
    _stub_chat(monkeypatch, json.dumps({"text": html}, ensure_ascii=False), seen)
    x = extract_text(Content(path="p.png", fmt="image", images=[b"\x89PNG"], ok=True))
    rows = [ln.split("|") for ln in x.text.splitlines() if "|" in ln]
    assert rows[0] == ["序号", "编号", "规 格", "", "数量（块）", "金额"]
    assert rows[1] == ["", "", "高度", "宽度", "", ""], "行尾空格留着：每行一样宽、表不在半截断开"
    assert rows[2] == ["1", "一层客厅南", "2655", "2957", "1", "4160.94"]
    assert rows[0].index("数量（块）") == rows[2].index("1", 2)
    assert x.text.startswith("订单") and x.text.endswith("注：自提")
    assert "colspan" in json.dumps(seen["messages"], ensure_ascii=False)
