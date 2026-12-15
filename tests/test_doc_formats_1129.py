"""单据格式：知识库里的一类页，一页写一家公司的一种单据怎么认、哪一格是什么（2026-11-29）。

用户：「从南玻信义等大公司来的单子很多都有自己的表达方式，从编号到长宽的表达到其他都会不一样。现在设想在知识库中
单开一个类，专门存储大公司相关的格式，帮助整理和审单等功能做识别和核对……有用户已经反映南玻的单子尺寸识别不到了。」

这里钉住的几件事：读法写错的页存不进去；程序照读法把逐片读成料单行（南玻那种：尺寸在一格里写成「宽*高」、一张工作表里
摞着几张加工单、另一张工作表是同一批货的平铺版）；原文认上了那一页才带给模型；审单里这几行算已收到、不再问模型；
以及顺着这两家的单据查出来的几处读法（配置写成全称的中空层与胶片、「半弯钢化」、括号里整个是膜系号）。

全程零模型 / 假模型，工作簿现造（不抄真单据的内容），库是临时 SQLite。
"""

from __future__ import annotations

import json

import pytest

from bll.knowledge import doc_formats
from bll.knowledge.model import FORMAT_DOC_KIND, FORMAT_KIND, Page, is_doc_format, normalize, validate_keys
from tests.every_row import every_row

CSG_BODY = """读法：
- 认这种单据：南玻；生产加工单
- 编号：标签
- 宽×高：产品规格
- 宽：宽度
- 高：高度
- 数量：片数
- 产品名称：产品描述、产品名称
- 图号：图号
- 箱号：箱号
- 弯钢半径：分组
- 需方：公司名称
- 项目名称：项目名称
- 下单日期：制单日期
说明：
「产品名称」是代号，照「产品描述」认。
"""

DESC_1 = "8mm超白弯钢化镀膜(TM174@)#2+12mm暖边条氩气(国产结构胶)+8mm超白弯钢化-凸胶深12.0mm"
DESC_2 = "6mm超白钢化/1.52mm透明/6mm超白钢化"


def _page(body=CSG_BODY, **kw) -> Page:
    base = dict(slug="fmt-x", title="南玻：生产加工单", body=body, kind=FORMAT_KIND, priority=3)
    base.update(kw)
    return normalize(Page(**base))


def _workbook(tmp_path, *, company="测试南玻节能玻璃有限公司", flat=True, name="生产加工单.xlsx"):
    """照那种单据的样子现造一份：一张工作表里两张加工单（产品不一样），另一张工作表是同一批货的平铺版。"""
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "新的工作表"
    head = ["箱号", "序号", "产品规格", "层：{宽(W)*高(H)/留边}", "层：{宽(W)*高(H)/留边}", "标签", "图号", "片数", "分组", "说明"]

    def form(order_no, code, desc, rows):
        ws.append(["生产加工单"])
        # 合并格里把同一个值写了几遍的那种导出：标签「公司名称：」连着写两格
        ws.append(["订单编号：", order_no, order_no, "公司名称：", "公司名称：", company, company])
        ws.append(["项目名称", "某某广场幕墙", "某某广场幕墙", "销售订单号", "TT0001-1", "片数", sum(r[3] for r in rows)])
        ws.append(["产品名称", code, code, "生产部门", "生产部", "制单日期", "2026-11-09"])
        ws.append(["产品描述", desc, desc])
        ws.append(["订单说明", "1.精磨边按延米"])
        ws.append(["层", "工序：{工艺要求}"])
        ws.append([1, "切片工序<>  磨边工序<磨边类型={粗磨}；>"])
        ws.append(head)
        for box, label, size, qty, group in rows:
            ws.append([box, "0001", size, f"1层：{{{size}}};", f"1层：{{{size}}};", label, "JG-A01", qty, group, ""])
        ws.append(["制单人：", "某人", None, "校对"])
        ws.append([])

    form("MB0001", "8(C)WM(TM174@)#2+12Er(国结)+8(C)W-《12.0", DESC_1,
         [(2611090001, "BL-A01", "1200*2400", 2, "层一R：2550；弓高：67"),
          (2611090002, "BL-A02", "1300*2500", 1, "")])
    form("MB0002", "6(C)G/1.52/6(C)G", DESC_2, [(2611090003, "BL-B01", "900*1800", 4, "")])
    if flat:
        ws2 = wb.create_sheet("新的工作表 (2)")
        ws2.append(["项目名称", "销售订单号", "产品名称", "订单编号：", "箱号", "序号", "产品规格", "标签", "宽度", "高度", "片数",
                    "图号", "分组", "说明"])
        for box, label, w, h, qty in ((2611090001, "BL-A01", 1200, 2400, 2), (2611090002, "BL-A02", 1300, 2500, 1),
                                     (2611090003, "BL-B01", 900, 1800, 4)):
            ws2.append(["某某广场幕墙", "TT0001-1", "8(C)W", "MB0001", box, "0001", f"{w}*{h}", label, w, h, qty, "JG-A01", "", ""])
    path = tmp_path / name
    wb.save(str(path))
    return path


# ---------------------------------------------------------------- 一页怎么写、写错了存不进去

def test_a_page_parses_into_recognition_words_and_labels():
    fmt, bad = doc_formats.parse(CSG_BODY, title="南玻：生产加工单")
    assert not bad
    assert fmt.match == (("南玻",), ("生产加工单",))
    assert fmt.of("glass_no") == ("标签",) and fmt.of("width_height") == ("产品规格",)
    assert fmt.of("config") == ("产品描述", "产品名称")          # 顿号隔开 = 按先后找
    assert fmt.reads_rows and "照「产品描述」认" in fmt.notes
    assert fmt.matches(doc_formats.fold("天津 南玻 节能\n生 产 加 工 单"))   # 折行、对齐的空格劈开了照样认
    assert not fmt.matches(doc_formats.fold("生产加工单"))                  # 几组词都要在
    assert not fmt.matches("")


@every_row("body, said", [
    ("没有那一段", "没有「读法：」"),
    ("读法：\n- 编号：标签\n- 宽×高：规格", "没写「认这种单据」"),
    ("读法：\n- 认这种单据：南玻\n- 编好：标签", "认不出"),
    ("读法：\n- 认这种单据：南\n", "太短"),
    ("读法：\n- 认这种单据：南玻\n- 数量：片数", "没写「编号」"),
    ("读法：\n- 认这种单据：南玻\n- 编号：标签\n- 宽：宽度", "没写尺寸"),
    ("读法：\n- 认这种单据：南玻\n- 编号：", "没写是单据上的哪一格"),
])
def test_a_wrong_reading_is_named(body, said):
    assert any(said in line for line in doc_formats.problems(body))


def test_a_page_with_only_recognition_and_notes_is_fine():
    """只写认法与说明的页（扫描件那种，逐片照旧由模型读）也能用：带给模型，只是程序不读表。"""
    fmt, bad = doc_formats.parse("读法：\n- 认这种单据：某某玻璃；加工单\n说明：\n「厚度」那一列是代号。")
    assert not bad and not fmt.reads_rows and fmt.matches(doc_formats.fold("某某玻璃 外协加工单"))


def test_the_times_sign_can_be_typed_any_way():
    for key in ("宽×高", "宽x高", "宽*高", "宽X高"):
        fmt, bad = doc_formats.parse(f"读法：\n- 认这种单据：南玻\n- 编号：标签\n- {key}：产品规格")
        assert not bad and fmt.of("width_height") == ("产品规格",)


def test_saving_gate_refuses_a_bad_reading_and_a_personal_page():
    assert validate_keys(_page()) == []
    assert any("认不出" in b for b in validate_keys(_page("读法：\n- 认这种单据：南玻\n- 编好：标签")))
    assert any("只能是公司共享" in b for b in validate_keys(_page(owner="someone")))


def test_normalize_pins_the_keys_old_clients_skip_on():
    """「单据」那一格恒填「单据格式」：老客户端不认这个类型，靠那一格跳过整页带（同参考资料的办法）。"""
    page = _page(feature="chat", layout="contract", stage="quote", customer="某客户", match_terms=("甲",))
    assert is_doc_format(page) and page.doc_kind == FORMAT_DOC_KIND
    assert (page.feature, page.layout, page.stage, page.customer, page.match_terms) == ("any", "any", "global", "", ())


def test_the_kind_is_offered_in_the_editors():
    from bll.knowledge.model import KIND_ZH, KNOWLEDGE_KINDS

    assert FORMAT_KIND in KNOWLEDGE_KINDS and KIND_ZH[FORMAT_KIND] == "单据格式"


# ---------------------------------------------------------------- 随程序发的那两页

def test_shipped_format_pages_load_and_read_cleanly():
    from bll.knowledge import pagefile, sources

    path = next(p for p, _src in sources.knowledge_files() if p.name == "prompt_knowledge_formats.md")
    pages, bad = pagefile.parse(path.read_text(encoding="utf-8-sig"), source="shipped", file_label="formats")
    assert not bad
    assert {p.slug for p in pages} == {"fmt-csg-work-order", "fmt-xinyi-outsource-order", "fmt-qibin-work-order"}
    for p in pages:
        assert is_doc_format(p) and p.status == "confirmed" and not p.owner and int(p.priority) == 3
        assert doc_formats.problems(p.body) == []
    loaded = {f.title for f in doc_formats.from_pages(pages)}
    assert loaded == {"南玻：生产加工单", "信义：外协产品加工单", "旗滨：生产加工单"}   # 旗滨 2026-12-07


def test_load_reads_the_shipped_pages_without_a_database():
    doc_formats.clear_cache()
    titles = {f.title for f in doc_formats.load()}
    assert {"南玻：生产加工单", "信义：外协产品加工单"} <= titles
    assert "南玻：生产加工单" in doc_formats.notes_for("天津南玻 生产加工单 订单编号")
    assert doc_formats.notes_for("一份普通的料单 玻璃编号 宽度 高度") == ""        # 没认上：一个字不发


def test_pending_personal_and_broken_pages_are_not_used():
    ok = _page()
    pending = _page(slug="fmt-p", status="pending")
    mine = Page(slug="fmt-m", title="我的", body=CSG_BODY, kind=FORMAT_KIND, owner="someone")
    broken = _page("读法：\n- 认这种单据：南玻\n- 编好：标签", slug="fmt-b")
    assert [f.title for f in doc_formats.from_pages([ok, pending, mine, broken])] == ["南玻：生产加工单"]


# ---------------------------------------------------------------- 程序照读法读表

def _formats():
    return doc_formats.from_pages([_page()])


def test_stacked_forms_are_read_row_by_row_with_their_own_product(tmp_path):
    from bll.parsers import format_sheet

    got = format_sheet.read_file(_workbook(tmp_path), _formats())
    assert got.fmt is not None and len(got.blocks) == 2
    lines = got.lines
    assert [(ln.glass_no, ln.width_mm, ln.height_mm, ln.qty) for ln in lines] == [
        ("BL-A01", 1200.0, 2400.0, 2), ("BL-A02", 1300.0, 2500.0, 1), ("BL-B01", 900.0, 1800.0, 4)]
    # 一张加工单一种产品：逐片的行算在它自己那一张的产品头上；「产品描述」先于「产品名称」
    assert [ln.product_config for ln in lines] == [DESC_1, DESC_1, DESC_2]
    assert lines[0].radius_mm == 2550.0 and lines[1].radius_mm is None
    assert "箱号 2611090001" in lines[0].remark and "层一R：2550" in lines[0].remark
    assert lines[0].drawing_no == "JG-A01"
    assert got.first("customer") == "测试南玻节能玻璃有限公司" and got.first("project") == "某某广场幕墙"
    assert got.first("order_date") == "2026-11-09"
    assert got.blocks[0].quotes == ["1200*2400", "1300*2500"]
    # 第二张工作表是同一批货的平铺版：只算一份，说一句
    assert any("同一批货" in n for n in got.notes)
    sheets = got.sheets()
    assert len(sheets) == 1 and sheets[0].sheet_name == "新的工作表" and len(sheets[0].lines) == 3


def test_the_flat_sheet_alone_is_read_by_its_own_columns(tmp_path):
    """只有平铺的那一张时照它自己的「宽度」「高度」两列读（分开的两格先认）。"""
    from openpyxl import load_workbook

    from bll.parsers import format_sheet

    path = _workbook(tmp_path)
    wb = load_workbook(str(path))
    ws = wb["新的工作表 (2)"]
    ws["A20"] = "生产加工单 测试南玻"                      # 认法要的字照样得在这个工作簿里
    del wb["新的工作表"]
    wb.save(str(path))
    got = format_sheet.read_file(path, _formats())
    assert [(ln.glass_no, ln.width_mm, ln.height_mm, ln.qty) for ln in got.lines] == [
        ("BL-A01", 1200.0, 2400.0, 2), ("BL-A02", 1300.0, 2500.0, 1), ("BL-B01", 900.0, 1800.0, 4)]
    assert got.lines[0].product_config == "8(C)W"         # 平铺的那张只有代号这一列
    assert got.first("project") == "某某广场幕墙"


def test_a_workbook_that_does_not_match_is_left_alone(tmp_path):
    from bll.parsers import format_sheet

    assert not format_sheet.read_file(_workbook(tmp_path, company="某某玻璃有限公司"), _formats()).blocks
    assert not format_sheet.read_file(tmp_path / "没有这份.xlsx", _formats()).blocks      # 打不开：空结果，不抛


def test_height_first_cells_are_split_the_other_way(tmp_path):
    from openpyxl import Workbook

    from bll.parsers import format_sheet

    wb = Workbook()
    ws = wb.active
    ws.append(["某某玻璃 加工单"])
    ws.append(["编号", "规格", "数量"])
    ws.append(["A-1", "2400×1200", 3])
    ws.append(["A-2", "见图", 1])                         # 尺寸读不出：这一行照留、宽高空着（缺值如实）
    ws.append(["合计", None, 4])                          # 编号那一格写着「合计」、没有尺寸：合计行，不是一片玻璃
    path = tmp_path / "x.xlsx"
    wb.save(str(path))
    fmt, bad = doc_formats.parse("读法：\n- 认这种单据：某某玻璃；加工单\n- 编号：编号\n- 高×宽：规格\n- 数量：数量")
    assert not bad
    lines = format_sheet.read_file(path, [fmt]).lines
    assert (lines[0].width_mm, lines[0].height_mm, lines[0].qty) == (1200.0, 2400.0, 3)
    assert (lines[1].glass_no, lines[1].width_mm, lines[1].height_mm) == ("A-2", None, None)
    assert len(lines) == 2


def test_the_format_reader_goes_first(tmp_path):
    """单据格式（厂里自己写进知识库的读法）先读，认上了就照它（第三笔起它是唯一的固定版式）；没认上的照单据格式一行都没有、
    不猜，交给 `column_map` 问模型认表头。整理、核对、报价、导入读料单走的都是 `column_map.read_material` 这一个入口。"""
    from bll.formats import column_map
    from bll.parsers.xls_material import read_by_formats

    doc_formats.clear_cache()
    ml = read_by_formats(str(_workbook(tmp_path)))               # 随程序发的那一页认得上
    assert [len(s.lines) for s in ml.sheets] == [3]
    assert ml.project_name == "某某广场幕墙"
    assert any("同一批货" in w for w in ml.warnings)
    asked: list[str] = []
    got = column_map.read_material(_workbook(tmp_path, name="a2.xlsx"), ask=lambda q: asked.append(q) or {})
    assert got.fixed and asked == []
    other = read_by_formats(str(_workbook(tmp_path, company="某某玻璃有限公司", name="b.xlsx")))
    assert not any(s.lines for s in other.sheets)                 # 没认上：照单据格式一行都没有，不猜


def test_unpicked_sheets_are_not_read(tmp_path):
    from bll.formats import sheet_pick
    from bll.parsers import format_sheet

    path = _workbook(tmp_path)
    with sheet_pick.only({str(path): ["新的工作表 (2)"]}):
        got = format_sheet.read_file(path, _formats())
    assert {b.sheet for b in got.blocks} <= {"新的工作表 (2)"}


def test_check_box_reads_the_rows_as_a_material_list(tmp_path):
    from bll.check import from_files

    doc_formats.clear_cache()
    box = from_files.read_box([str(_workbook(tmp_path))], label="核对框 1")
    assert "料单" in box.summary_text() and "3 行" in box.summary_text()


# ---------------------------------------------------------------- 认上了才带给模型

def test_assemble_carries_the_page_only_when_the_source_matches():
    from bll.knowledge.assemble import Context, assemble

    pages = [_page()]
    hit = assemble(Context(feature="format", layout="contract", text_probe="天津南玻节能 生产加工单 订单编号"),
                   pages=pages)
    assert "南玻：生产加工单" in hit.knowledge_text and "- 编号：标签" in hit.knowledge_text
    for probe in ("一份普通料单", "只提到南玻原片", ""):
        assert assemble(Context(feature="format", layout="contract", text_probe=probe), pages=pages).knowledge_text == ""
    # 哪个功能都一样（核对、识图、对话）；个人的、待确认的不带
    assert assemble(Context(feature="check", text_probe="南玻 生产加工单"), pages=pages).knowledge_text
    assert not assemble(Context(feature="check", text_probe="南玻 生产加工单"),
                        pages=[_page(status="pending")]).knowledge_text


# ---------------------------------------------------------------- 审单：程序读的那几行算已收到

class _FakeModel:
    def __init__(self, items):
        self.items, self.prompts = items, []

    def __call__(self, messages, **kw):
        from bll.ai.llm_client import ChatResult

        self.prompts.append(messages[-1]["content"])
        return ChatResult(content=json.dumps({"items": self.items}, ensure_ascii=False), finish_reason="stop")


def _order_with_workbook(tmp_path):
    from tests.inbox_builders import add_file, add_order, new_db

    conn = new_db(tmp_path)
    oid = add_order(conn, customer="", project="")
    path = _workbook(tmp_path)
    fid = add_file(conn, oid, path.name, kind="xlsx")
    conn.execute("UPDATE files SET src_path = ? WHERE id = ?", (str(path), fid))
    conn.commit()
    return conn, oid, fid


def test_inbox_takes_program_rows_as_received_and_stops_asking_the_model(tmp_path, monkeypatch):
    from bll.ai import availability, llm_client
    from bll.inbox import ai_read, service
    from bll.inbox.checklist import RECEIVED
    from tests.inbox_builders import item

    doc_formats.clear_cache()
    # 模型照老样子交一条尺寸、一个错的需方（项目名里的另一家公司）：这几项程序读了，它交的不要
    fake = _FakeModel([{"key": "sizes", "value": "9×9", "quote": "某某广场幕墙"},
                       {"key": "customer", "value": "某某广场", "quote": "某某广场幕墙"},
                       {"key": "edge", "value": "粗磨四边", "quote": "磨边工序<磨边类型={粗磨}；>"}])
    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    conn, oid, _fid = _order_with_workbook(tmp_path)
    report = ai_read.read_order(conn, oid)
    assert report.read == 1 and not report.failed
    prompt = fake.prompts[0]
    assert "〔这份单据的格式 · 南玻：生产加工单〕" in prompt
    assert "- sizes｜" not in prompt and "- product_detail｜" not in prompt and "- customer｜" not in prompt
    res = service.evaluate(conn, oid)
    sizes, detail, customer = item(res, "sizes"), item(res, "product_detail"), item(res, "customer")
    assert sizes.status == RECEIVED and "3 行" in sizes.value
    assert detail.status == RECEIVED and "2 种" in detail.value
    assert customer.status == RECEIVED and customer.value == "测试南玻节能玻璃有限公司"
    pieces = [(p.no, p.width, p.height, p.qty, p.review) for p in res.products if p.width]
    assert pieces == [("BL-A01", "1200", "2400", "2", False), ("BL-A02", "1300", "2500", "1", False),
                      ("BL-B01", "900", "1800", "4", False)]


def test_only_sheets_that_lost_their_sizes_are_read_again(monkeypatch):
    from bll.inbox import ai_read

    # 2026-12-03 起（`_REV_INVOICE`）一条客户那几项都没有的老记录也再读——另一条原因，关掉
    monkeypatch.setattr(ai_read, "_REV_INVOICE", 0)
    lost = {"ok": True, "rev": 10, "items": [], "dropped": ["尺寸「1169*4044」：数量「1」不在原文片段里"]}
    fine = {"ok": True, "rev": 10, "items": [], "dropped": []}
    xls, pdf = {"src_path": r"C:\\资料\\加工单.xls"}, {"src_path": r"C:\\资料\\加工单.pdf"}
    assert ai_read.stale(lost, xls, None) == ai_read.STALE_REV
    assert ai_read.stale(fine, xls, None) == ""                    # 没丢过这两项的照用
    assert ai_read.stale(lost, pdf, None) == ""                    # 不是 Excel 的不为它重读
    assert ai_read.stale(dict(lost, rev=ai_read.READER_REV), xls, None) == ""


# ---------------------------------------------------------------- 顺着这两家的单据查出来的几处读法

def test_glass_spec_reads_a_spelled_out_description():
    from bll.inbox import glass_spec

    spec = glass_spec.read("10mm超白半弯钢化/3.04mm透明/10mm超白半弯钢化镀膜(BJ42N9/TB)#2"
                           "+12mm暖边条氩气(国产结构胶)+10mm超白弯钢化")
    assert spec.process == "夹层中空"
    assert [(p.thickness_mm, p.temper) for p in spec.panes] == [(10.0, "半钢"), (10.0, "半钢"), (10.0, "全钢")]
    assert [(f.thickness_mm, f.kind, f.color) for f in spec.films] == [(3.04, "", "透明")]      # 类别没写：不猜
    assert [(s.mm, s.argon) for s in spec.spacers] == [(12.0, True)]
    assert glass_spec.coating_marks(spec.config) == (["BJ42N9/TB"], ["#2"])
    # 原来读得出的照旧
    assert glass_spec.read("6钢+12A+6钢").process == "中空" and not glass_spec.read("6钢+12A+6钢").spacers[0].argon
    assert glass_spec.read("3.2mm超白钢化").process == "钢化单片"                             # 一片玻璃不当胶片
    assert glass_spec.read("12铝条").unreadable                                              # 只有一段间隔层：读不出玻璃


def test_config_evidence_no_longer_says_no_lamination_or_missing_film_marks():
    from bll.inbox import evidence

    got = evidence.config_evidence("10mm超白半弯钢化/3.04mm透明/10mm超白半弯钢化镀膜(BJ42N9/TB)#2"
                                   "+12mm暖边条氩气(国产结构胶)+10mm超白弯钢化", 1, dict(source="x"))
    by = {(e.key, getattr(e, "aspect", "") or ""): e.value for e in got}
    assert by[("laminated", "")] == "是" and by[("insulated", "")] == "是" and by[("temper", "")] == "弯钢"
    assert by[("coating", "series")] == "BJ42N9/TB" and by[("coating", "surface")] == "#2"
    assert not any(e.key == "film_type" for e in got)            # PVB 还是 SGP 单据上没写


def test_product_names_keep_their_codes_whole():
    from bll.formats import sheet_facts as sf

    # 括号里整个是膜系号：整对括号拿掉，不留半截
    name, _ = sf.canonical_config("8mm超白弯钢化镀膜(TMSE174@)#2+12mm暖边条氩气(国产结构胶)+8mm超白弯钢化")
    assert "TMSE" not in name and "@" not in name and "(N" not in name and name.startswith("8mm超白镀膜弯钢化")
    # 「半弯钢化」是一个整的钢化程度：镀膜挪到它前面，不插到「半」和「弯钢化」中间
    assert sf._coating_before_temper("10mm超白半弯钢化镀膜") == "10mm超白镀膜半弯钢化"      # noqa: SLF001
    # 一整段都是这家自己的代号：一个字不动
    for code in ("15Y0(CH)GM(XD68118-00-T)#2+12Ar+15Y0(CH)G_JN", "15Y0(CH)GM(XD68118-00-T)_J"):
        assert sf.canonical_config(code)[0] == code
    # 原来认得的照旧：厚度后面直接接膜系号的一片
    assert "QDE11" not in sf.canonical_config("8QDE11-58(T)半钢弯钢+12A+8钢化")[0]


def test_a_project_code_is_not_cut_off_as_a_date():
    """项目名称后面带着对方的项目编号（字母接一串数字）：末尾六位不是日期，不切。真是日期的照旧切。"""
    from bll.formats.form_check import trim_project_name

    assert trim_project_name("某某广场外幕墙(某某装饰)TTYG2505001", []) == "某某广场外幕墙(某某装饰)TTYG2505001"
    assert trim_project_name("某某项目20261350", []) == "某某项目20261350"          # 13 月 50 日不是日子
    for name in ("某某项目_20260919", "某某项目-260919", "某某项目 2026.09.19", "某某项目260919"):
        assert trim_project_name(name, []) == "某某项目"


def test_an_unconfirmed_edit_does_not_switch_the_shipped_page_off() -> None:
    """厂里点开随程序发的那一页改了、还没确认：合页时它顶掉了随程序发的那一份，程序照旧用随程序发的；关掉的不放回来。"""
    from bll.knowledge import doc_formats, sources
    from bll.knowledge.model import FORMAT_KIND, Page

    shipped = [p for p in sources.load_shipped()[0] if p.kind == FORMAT_KIND]
    csg = next(p for p in shipped if p.slug == "fmt-csg-work-order")
    edit = Page(id="db:9", slug=csg.slug, title=csg.title, kind=FORMAT_KIND, owner="", status="pending",
                body=csg.body.replace("编号：标签", "编号：标签、编号"))
    merged = sources.merge(shipped, [edit])
    assert not [f for f in doc_formats.from_pages(merged) if f.title == csg.title]
    kept = doc_formats.from_pages(doc_formats.with_shipped_fallback(merged, shipped))
    mine = [f for f in kept if f.title == csg.title]
    assert len(mine) == 1 and mine[0].of("glass_no") == ("标签",)

    confirmed = Page(id="db:9", slug=csg.slug, title=csg.title, kind=FORMAT_KIND, owner="", status="confirmed", body=edit.body)
    merged = sources.merge(shipped, [confirmed])
    mine = [f for f in doc_formats.from_pages(doc_formats.with_shipped_fallback(merged, shipped)) if f.title == csg.title]
    assert len(mine) == 1 and mine[0].of("glass_no") == ("标签", "编号")

    closed = Page(id="db:9", slug=csg.slug, title=csg.title, kind=FORMAT_KIND, owner="", status="hidden", body=csg.body)
    merged = sources.merge(shipped, [closed])
    assert not [f for f in doc_formats.from_pages(doc_formats.with_shipped_fallback(merged, shipped)) if f.title == csg.title]


def test_box_numbers_are_written_and_read_back_in_one_place(tmp_path) -> None:
    """箱号记进备注、再从备注里读回来，写与读只此一处（核对的重复提醒与整理页自检靠它分清一箱一行）。"""
    from bll.parsers import format_sheet
    from tests.probes_column_map import read as parse_material_list

    assert format_sheet.box_of("层一R：2550；弓高：67；箱号 2611090969") == "2611090969"
    assert format_sheet.box_of("箱号 ２６１１０９０９６９；加急") == "2611090969", "全角折成半角"
    assert format_sheet.box_of("另装一箱号牌") == "" and format_sheet.box_of(None) == ""

    doc_formats.clear_cache()
    ml = parse_material_list(str(_workbook(tmp_path)))
    lines = [ln for s in ml.sheets for ln in s.lines]
    assert lines and all(format_sheet.box_of(ln.remark) for ln in lines), [ln.remark for ln in lines]


def test_a_blank_box_cell_means_the_same_box_as_the_row_above(tmp_path) -> None:
    """一箱里装了两种规格时对方只在第一行写箱号：空着的那一行照上一行；新的一张加工单不借上一张的。"""
    from openpyxl import Workbook

    from bll.parsers import format_sheet
    from tests.probes_column_map import read as parse_material_list

    head = ["箱号", "序号", "产品规格", "标签", "图号", "片数", "分组", "说明"]
    wb = Workbook()
    ws = wb.active
    for order_no, rows in (("MB0001", [(2608170249, "1713*1163", "BL-C01", 15), (None, "1713*1199", "BL-C02", 4)]),
                           ("MB0002", [(None, "1713*1199", "BL-C02", 4), (2608140223, "1713*1199", "BL-C02", 4)])):
        ws.append(["生产加工单"])
        ws.append(["订单编号：", order_no, "公司名称：", "测试南玻节能玻璃有限公司"])
        ws.append(head)
        for box, size, label, qty in rows:
            ws.append([box, "0001", size, label, "JG-C01", qty, "", ""])
        ws.append(["制单人：", "某人"])
        ws.append([])
    path = tmp_path / "生产加工单.xlsx"
    wb.save(str(path))

    doc_formats.clear_cache()
    ml = parse_material_list(str(path))
    got = [(ln.glass_no, format_sheet.box_of(ln.remark)) for s in ml.sheets for ln in s.lines]
    assert got == [("BL-C01", "2608170249"), ("BL-C02", "2608170249"), ("BL-C02", ""), ("BL-C02", "2608140223")], got


@every_row("header", [True, False], ids=["header_matches", "only_the_workbook_matches"])
def test_a_workbook_already_imported_as_a_material_list_still_gets_its_format(tmp_path, monkeypatch, header) -> None:
    """导入时 `xls_material` 已经照单据格式把这份读成了料单（2026-12-02 复核）：审单详情读它时
    这一份算「解析过的」，交给模型的是库里那几段正文——原先按那几段认单据格式，认不上，说明不进提示词，
    需方、项目名称、下单日期也不由程序交；认得上时（抬头落款那一段带着「南玻」「生产加工单」）又会照读法
    再读一遍逐片，同一批玻璃在产品明细里摆两遍。现在按原件认：说明照带、整份一个值的几格由程序交，逐片只算料单那一份。"""
    from bll.ai import availability, llm_client
    from bll.inbox import ai_read, service
    from bll.inbox.checklist import RECEIVED
    from tests.probes_column_map import read as parse_material_list
    from bll.store import stores
    from tests.inbox_builders import item

    doc_formats.clear_cache()
    fake = _FakeModel([{"key": "customer", "value": "某某广场", "quote": "某某广场幕墙"},
                       {"key": "edge", "value": "粗磨四边", "quote": "磨边工序<磨边类型={粗磨}；>"}])
    monkeypatch.setattr(llm_client, "chat", fake)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    if not header:
        # 抬头落款那一段里没有认单据的字（几张工作表、前面一张是别的表）：按原件那个工作簿再认
        monkeypatch.setattr(ai_read, "_head_and_tail", lambda *a, **k: "联系人：张总")
    conn, oid, fid = _order_with_workbook(tmp_path)
    path = conn.execute("SELECT src_path FROM files WHERE id = ?", (fid,)).fetchone()[0]
    ml = parse_material_list(str(path))
    assert sum(len(s.lines) for s in ml.sheets) == 3
    stores.save_material_list(conn, ml, order_id=oid, file_id=fid)
    conn.commit()

    report = ai_read.read_order(conn, oid)
    assert report.read == 1 and not report.failed
    prompt = fake.prompts[0]
    assert "〔这份单据的格式 · 南玻：生产加工单〕" in prompt
    assert "- customer｜" not in prompt                             # 需方由程序照读法交，不再问模型
    res = service.evaluate(conn, oid)
    customer = item(res, "customer")
    assert customer.status == RECEIVED and customer.value == "测试南玻节能玻璃有限公司"
    pieces = sorted((p.no, p.width, p.height, p.qty) for p in res.products if p.width)
    assert pieces == [("BL-A01", "1200", "2400", "2"), ("BL-A02", "1300", "2500", "1"),
                      ("BL-B01", "900", "1800", "4")], pieces        # 料单那一份，不再照读法多摆一遍
