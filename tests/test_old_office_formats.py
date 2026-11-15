"""老格式读得了（2026-10-25）：老版 Word（.doc）、RTF、网页表格改名的假 Excel、Excel 2003 XML 表格，
外加两种认得出但读不了的说法（.xlsb、加了密的 Office 文件）。

用户：「解决 AI 对话界面读不了各种老格式的文件的问题，特别是 doc 和一些老 excel 文件」。
.doc 用手造的 OLE2 + Word 二进制（分片表、段落属性 PAPX）钉住每一步；真实样本
（`docs/锦绣前程加工工艺/*.doc`，不进 git）在这台机器上时也过一遍。全程不联网、不碰库。
"""

from __future__ import annotations

import io
import json
import struct
import zipfile
from pathlib import Path

import pytest

from bll.formats.content import read_content
from bll.formats.sniff import sniff

ROOT = Path(__file__).resolve().parents[1]
_END, _FREE, _FATSECT = 0xFFFFFFFE, 0xFFFFFFFF, 0xFFFFFFFD
_OLE2 = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


# ---------------------------------------------------------------- 手造 OLE2 与 Word 二进制

def ole2(streams: list[tuple[str, bytes]]) -> bytes:
    """最小的复合文档：扇区 512、所有流都走常规 FAT（小流门槛写 0），目录是一条右链。"""
    ss = 512
    sectors: list[bytes] = []
    fat: list[int] = []
    chains: dict[str, tuple[int, int]] = {}
    for name, data in streams:
        n = max(1, (len(data) + ss - 1) // ss)
        start = len(sectors)
        for i in range(n):
            sectors.append(data[i * ss:(i + 1) * ss].ljust(ss, b"\0"))
            fat.append(start + i + 1 if i < n - 1 else _END)
        chains[name] = (start, len(data))

    def entry(name: str, kind: int, *, right: int = _FREE, child: int = _FREE,
              start: int = 0, size: int = 0) -> bytes:
        raw = bytearray(128)
        enc = name.encode("utf-16-le") + b"\0\0"
        raw[:len(enc)] = enc
        struct.pack_into("<H", raw, 0x40, len(enc))
        raw[0x42] = kind
        raw[0x43] = 1
        struct.pack_into("<III", raw, 0x44, _FREE, right, child)
        struct.pack_into("<II", raw, 0x74, start, size)
        return bytes(raw)

    names = [n for n, _d in streams]
    ents = [entry("Root Entry", 5, child=1 if names else _FREE)]
    for i, name in enumerate(names):
        start, size = chains[name]
        ents.append(entry(name, 2, right=i + 2 if i + 1 < len(names) else _FREE, start=start, size=size))
    directory = b"".join(ents)
    ndir = max(1, (len(directory) + ss - 1) // ss)
    dir_start = len(sectors)
    for i in range(ndir):
        sectors.append(directory[i * ss:(i + 1) * ss].ljust(ss, b"\0"))
        fat.append(dir_start + i + 1 if i < ndir - 1 else _END)
    fat_start = len(sectors)
    nfat = 1
    while len(fat) + nfat > nfat * (ss // 4):
        nfat += 1
    fat.extend([_FATSECT] * nfat)
    while len(fat) % (ss // 4):
        fat.append(_FREE)
    fat_bytes = struct.pack("<%dI" % len(fat), *fat)
    for i in range(nfat):
        sectors.append(fat_bytes[i * ss:(i + 1) * ss])
    header = bytearray(ss)
    header[:8] = _OLE2
    struct.pack_into("<H", header, 0x18, 0x3E)
    struct.pack_into("<H", header, 0x1A, 3)
    struct.pack_into("<H", header, 0x1C, 0xFFFE)
    struct.pack_into("<H", header, 0x1E, 9)
    struct.pack_into("<H", header, 0x20, 6)
    struct.pack_into("<I", header, 0x2C, nfat)
    struct.pack_into("<I", header, 0x30, dir_start)
    struct.pack_into("<I", header, 0x38, 0)
    struct.pack_into("<I", header, 0x3C, _END)
    struct.pack_into("<I", header, 0x44, _END)
    struct.pack_into("<109I", header, 0x4C, *([fat_start + i for i in range(nfat)] + [_FREE] * (109 - nfat)))
    return bytes(header) + b"".join(sectors)


_TEXT_AT = 0x400          # 正文从 WordDocument 流的这个字节起（FIB 在前面）


def _papx(kinds: list[str]) -> bytes:
    """一段的 PAPX（istd 两个字节 + sprm）：cell = fInTable，row = fInTable + fTtp。"""
    grpprl = b""
    if "cell" in kinds or "row" in kinds:
        grpprl += b"\x16\x24\x01"                      # sprmPFInTable = 1
    if "row" in kinds:
        grpprl += b"\x17\x24\x01"                      # sprmPFTtp = 1
    body = b"\x00\x00" + grpprl
    if len(body) % 2:
        return bytes([(len(body) + 1) // 2]) + body     # 2*cb - 1 == len(body)
    return b"\x00" + bytes([len(body) // 2]) + body     # cb == 0：下一个字节 cb'，长度 2*cb'


def make_doc(text: str, kinds: list[str] | None, *, compressed: bool = False,
             encrypted: bool = False, which_table: int = 0) -> bytes:
    """一份 Word 97 二进制：正文一片、分片表在表流里；`kinds` 给了就连段落属性（FKP）一起造，
    每个 0x0D / 0x07 结束符按顺序对应一项（"" / "cell" / "row"）；None = 不写 PAPX 索引（退回只看字）。"""
    marks = [i for i, ch in enumerate(text) if ch in ("\r", "\x07")]
    if kinds is not None:
        assert len(kinds) == len(marks), "kinds 要和结束符一一对应"
    if compressed:
        body = text.encode("cp1252")
        width = 1
    else:
        body = text.encode("utf-16-le")
        width = 2
    word = bytearray(_TEXT_AT) + body
    fc_end = _TEXT_AT + len(body)
    pn = (len(word) + 511) // 512
    word += b"\0" * (pn * 512 - len(word))

    table = bytearray()
    papx_at = papx_lcb = 0
    if kinds is not None:
        fkp = bytearray(512)
        starts = [_TEXT_AT] + [_TEXT_AT + (m + 1) * width for m in marks]
        cpara = len(marks)
        struct.pack_into("<%dI" % (cpara + 1), fkp, 0, *starts)
        pos = 510
        where: dict[str, int] = {}
        for k, kind in enumerate(kinds):
            boff = 0
            if kind:
                if kind not in where:
                    blob = _papx([kind])
                    pos -= len(blob)
                    if pos % 2:
                        pos -= 1
                    fkp[pos:pos + len(blob)] = blob
                    where[kind] = pos // 2
                boff = where[kind]
            fkp[4 * (cpara + 1) + k * 13] = boff
        fkp[511] = cpara
        word += bytes(fkp)
        papx_at = len(table)
        table += struct.pack("<IIIi", _TEXT_AT, fc_end, pn, 0)[:12]
        papx_lcb = 12
    clx_at = len(table)
    fc_field = (_TEXT_AT * 2) | 0x40000000 if compressed else _TEXT_AT
    plc = struct.pack("<II", 0, len(text)) + struct.pack("<HIH", 0, fc_field, 0)
    clx = b"\x02" + struct.pack("<I", len(plc)) + plc
    table += clx

    struct.pack_into("<HH", word, 0, 0xA5EC, 0xC1)
    flags = (0x0100 if encrypted else 0) | (0x0200 if which_table else 0)
    struct.pack_into("<H", word, 0x0A, flags)
    struct.pack_into("<II", word, 0x18, _TEXT_AT, fc_end)
    struct.pack_into("<H", word, 0x20, 14)
    struct.pack_into("<H", word, 0x3E, 22)
    struct.pack_into("<I", word, 0x4C, len(text))
    struct.pack_into("<H", word, 0x98, 0xA4)
    struct.pack_into("<II", word, 0x102, papx_at, papx_lcb)
    struct.pack_into("<II", word, 0x1A2, clx_at, len(clx))
    return ole2([("WordDocument", bytes(word)), ("1Table" if which_table else "0Table", bytes(table))])


#: 一份带域、图片、表格（格子里按过回车）的正文，与每个结束符的段落属性
_TEXT = ("标题\r第一段\x13 HYPERLINK http://x \x14链接文字\x15\r图\x01片\r"
         "甲\x07乙\x07\x07丙\r丁\x07戊\x07\x07尾段\r")
_KINDS = ["", "", "", "cell", "cell", "row", "cell", "cell", "cell", "row", ""]


# ---------------------------------------------------------------- 老版 Word

def test_doc_paragraphs_tables_fields_and_pictures_follow_the_paragraph_properties(tmp_path) -> None:
    from bll.parsers.doc_io import read_doc

    p = tmp_path / "下单资料.doc"
    p.write_bytes(make_doc(_TEXT, _KINDS))
    got = read_doc(p)
    assert got.ok, got.note
    assert got.paragraphs == ["标题", "第一段链接文字", "图片", "尾段"]       # 域只留结果、图片占位丢掉
    assert got.tables == [[["甲", "乙"], ["丙\n丁", "戊"]]]                    # 格子里按过回车的那一段归那一格
    assert [k for k, _b in got.blocks] == ["p", "p", "p", "table", "p"]
    assert got.pictures == 1 and any("1 张图片" in f for f in got.flags)
    assert not any("段落属性读不出" in f for f in got.flags)


def test_doc_without_paragraph_properties_still_keeps_every_word(tmp_path) -> None:
    from bll.parsers.doc_io import read_doc

    p = tmp_path / "老.doc"
    p.write_bytes(make_doc(_TEXT, None))
    got = read_doc(p)
    assert got.ok
    joined = "\n".join(got.paragraphs) + "\n" + "\n".join("\t".join(r) for t in got.tables for r in t)
    for word in ("标题", "第一段链接文字", "图片", "甲", "乙", "丙", "丁", "戊", "尾段"):
        assert word in joined, word
    assert "HYPERLINK" not in joined
    assert got.tables and got.tables[0][0] == ["甲", "乙"]
    assert any("段落属性读不出" in f for f in got.flags)


def test_doc_compressed_pieces_decode_as_cp1252_and_the_other_table_stream_is_honoured(tmp_path) -> None:
    from bll.parsers.doc_io import read_doc

    p = tmp_path / "west.doc"
    p.write_bytes(make_doc("Hello\rWorld \u2013 x\r", ["", ""], compressed=True, which_table=1))   # 短横在 cp1252 里是 0x96
    got = read_doc(p)
    assert got.ok and got.paragraphs == ["Hello", "World – x"]


def test_content_reads_old_word_with_tables_in_order(tmp_path) -> None:
    p = tmp_path / "资料"                                   # 云端取回的文件没有后缀：按内容认
    p.write_bytes(make_doc(_TEXT, _KINDS))
    got = sniff(p)
    assert got.kind == "doc" and got.why == ""              # 读得了，why 里不再有「读不了」
    c = read_content(p)
    assert c.ok and c.kind == "doc" and c.fmt == "doc", c.note
    assert "读出 4 段文字、1 张表格" in c.note
    lines = c.text.splitlines()
    assert lines[:3] == ["标题", "第一段链接文字", "图片"]
    assert "【表格1】" in lines and "甲\t乙" in lines and lines[-1] == "尾段"
    assert c.grids == [("表格1", [["甲", "乙"], ["丙 丁", "戊"]])]
    assert any("图片" in f for f in c.flags)
    assert "另存" not in c.note and "Traceback" not in c.note


def test_encrypted_and_broken_old_word_say_why_without_a_next_step(tmp_path) -> None:
    locked = tmp_path / "锁.doc"
    locked.write_bytes(make_doc("x\r", [""], encrypted=True))
    c = read_content(locked)
    assert not c.ok and "密码" in c.note and "老版 Word" in c.note and "另存" not in c.note

    broken = tmp_path / "坏.doc"
    broken.write_bytes(ole2([("WordDocument", b"\x11" * 300), ("0Table", b"\0" * 8)]))
    c = read_content(broken)
    assert not c.ok and "老版 Word" in c.note and "另存" not in c.note and "Traceback" not in c.note

    bare = tmp_path / "只有魔数.doc"
    bare.write_bytes(_OLE2 + b"\0" * 100)
    c = read_content(bare)
    assert not c.ok and "老版 Word" in c.note and "另存" not in c.note


def test_check_box_reads_old_word_as_text(tmp_path) -> None:
    from bll.check.from_files import Box, read_into

    p = tmp_path / "说明.doc"
    p.write_bytes(make_doc(_TEXT, _KINDS))
    box = Box(label="核对框 1")
    read_into(box, p)
    assert box.files and box.files[0].fmt == "doc" and box.files[0].read
    # 2026-11-04 起照整理页那样段落与表分开读：表那一行进文字比对时格与格之间是制表符，表本身另当普通表格比
    assert "第一段链接文字" in box.texts and any("甲" in t and "乙" in t for t in box.texts)
    assert box.tables and box.tables[0].headers == ["甲", "乙"]


def test_knowledge_import_reads_old_word(tmp_path) -> None:
    from bll.knowledge import doc_import

    p = tmp_path / "工艺.doc"
    p.write_bytes(make_doc("一、目的\r规范操作。\r甲\x07乙\x07\x07", ["", "", "cell", "cell", "row"]))
    got = doc_import.from_file(p)
    assert got.ok and got.page is not None, got.note
    assert "规范操作" in got.page.body and "甲 | 乙" in got.page.body


def test_chat_read_file_tool_hands_the_model_the_old_word_text(tmp_path, monkeypatch) -> None:
    from bll.ai import file_tools

    p = tmp_path / "下单资料.doc"
    p.write_bytes(make_doc(_TEXT, _KINDS))
    monkeypatch.setattr(file_tools, "_fetch",
                        lambda conn, ids, **kw: (file_tools.Got([str(p)], [p.name], []), ""))
    out = json.loads(file_tools.read_file(None, {"file_id": 7}, None))
    assert out["这份是"] == "老版 Word（.doc）" and out.get("读出来了吗") != "没有"
    assert "第一段链接文字" in out["正文"] and out["表格"][0]["行"][0] == ["甲", "乙"]


_REAL_DOCS = sorted((ROOT / "docs" / "锦绣前程加工工艺").glob("*.doc"))


@pytest.mark.skipif(not _REAL_DOCS, reason="真实样本不在这台机器上")
def test_real_factory_docs_read_through(tmp_path) -> None:
    """厂里的六份作业指导书（真实 .doc，不进 git）：每份都读出文字与至少一张表，没有一份说读不了。"""
    for p in _REAL_DOCS:
        c = read_content(p)
        assert c.ok and c.kind == "doc", (p.name, c.note)
        assert len(c.text) > 300 and c.grids, p.name
        assert "读不出来" not in c.note


# ---------------------------------------------------------------- RTF

_RTF = (b"{\\rtf1\\ansi\\ansicpg936\\deff0{\\fonttbl{\\f0\\fnil\\fcharset134 " + "宋体".encode("gbk")
        + b";}}{\\colortbl;\\red0\\green0\\blue0;}{\\*\\generator Riched20;}"
        b"\\pard\\f0 \\'b1\\'e0\\'ba\\'c5\\'3a BL-01\\par"
        b" \\u25968?\\u37327?\\tab 12\\par"
        b" {\\*\\unknowndest junk}\\trowd\\intbl \\'bc\\'d7\\cell \\'d2\\'d2\\cell\\row"
        b" the \\{end\\}\\par}")


def test_rtf_is_sniffed_and_decoded_into_plain_text(tmp_path) -> None:
    p = tmp_path / "说明.doc"                                 # 客户把 RTF 叫成 .doc 发来的也有：看内容
    p.write_bytes(_RTF)
    got = sniff(p)
    assert got.kind == "rtf" and got.zh == "RTF 文档"
    c = read_content(p)
    assert c.ok and c.fmt == "rtf", c.note
    lines = c.text.splitlines()
    assert lines[0] == "编号: BL-01" and lines[1] == "数量\t12"
    assert "甲\t乙" in lines and "the {end}" in lines
    assert "junk" not in c.text and "fonttbl" not in c.text and "Riched20" not in c.text


def test_check_box_reads_rtf_line_by_line(tmp_path) -> None:
    from bll.check.from_files import Box, read_into

    p = tmp_path / "备注.rtf"
    p.write_bytes(_RTF)
    box = Box(label="核对框 2")
    read_into(box, p)
    assert box.files and box.files[0].fmt == "rtf" and box.files[0].read
    assert box.documents and "BL-01" in box.documents[0].text and "\\par" not in box.documents[0].text


# ---------------------------------------------------------------- 网页表格改名的假 Excel

_HTML = ("<html><head><meta charset=\"gb2312\"></head><body><table>"
         "<tr><th>编号</th><th>宽</th><th>高</th></tr>"
         "<tr><td>BL-01</td><td>1,200</td><td colspan=\"2\">2400</td></tr>"
         "</table></body></html>")


def test_fake_excel_from_an_erp_export_is_read_as_a_table(tmp_path) -> None:
    p = tmp_path / "导出.xls"
    p.write_bytes(_HTML.encode("gbk"))                       # ERP 导出常是 gb2312，按声明的 charset 解
    assert sniff(p).kind == "xls_html"
    c = read_content(p)
    assert c.ok and c.fmt == "sheet", c.note
    assert c.grids == [("导出", [["编号", "宽", "高"], ["BL-01", "1,200", "2400"]])]   # 右边全空的列去掉
    assert "BL-01\t1,200\t2400" in c.text and "网页表格" in c.method


def test_check_box_reads_the_fake_excel_as_a_generic_table(tmp_path) -> None:
    from bll.check.from_files import Box, read_into

    p = tmp_path / "2fe81941a9f7"                            # 云端缓存按对象键命名，没有后缀
    p.write_bytes(_HTML.encode("gbk"))                       # 网页里声明的是 gb2312，按它写、按它解
    box = Box(label="核对框 1")
    read_into(box, p)
    assert box.tables and box.tables[0].headers == ["编号", "宽", "高"] and len(box.tables[0].rows) == 1
    assert box.files[0].fmt == "xls_html" and "网页表格" in box.files[0].note and ".xls" not in box.files[0].note
    assert not box.documents


def test_table_read_takes_html_and_xmlss_by_format_not_suffix(tmp_path) -> None:
    from bll.check.table_read import read_grids, read_tables

    p = tmp_path / "表"
    p.write_bytes(_HTML.encode("gbk"))
    grids = read_grids(p, fmt="html")
    assert grids and grids[0][1][1][:3] == ["BL-01", "1,200", "2400"]
    tables = read_tables(p, fmt="html")
    assert tables and tables[0].ok and tables[0].headers == ["编号", "宽", "高"]


# ---------------------------------------------------------------- Excel 2003 XML 表格

_XMLSS = """<?xml version="1.0" encoding="UTF-8"?>
<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"
 xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">
 <Worksheet ss:Name="料单"><Table>
  <Row><Cell><Data ss:Type="String">编号</Data></Cell><Cell><Data ss:Type="String">宽</Data></Cell>
       <Cell ss:Index="4"><Data ss:Type="String">交期</Data></Cell></Row>
  <Row ss:Index="3"><Cell><Data ss:Type="String">BL-01</Data></Cell><Cell><Data ss:Type="Number">1200</Data></Cell>
       <Cell ss:MergeAcross="1"><Data ss:Type="DateTime">2026-10-27T00:00:00.000</Data></Cell></Row>
 </Table></Worksheet>
 <Worksheet ss:Name="备注"><Table><Row><Cell><Data ss:Type="String">自提</Data></Cell></Row></Table></Worksheet>
</Workbook>
"""


def test_excel_2003_xml_is_read_sheet_by_sheet(tmp_path) -> None:
    p = tmp_path / "料单.xml"
    p.write_text(_XMLSS, encoding="utf-8")
    got = sniff(p)
    assert got.kind == "xml_sheet" and got.zh == "Excel 2003 XML 表格"
    c = read_content(p)
    assert c.ok and c.fmt == "sheet", c.note
    assert c.grids[0] == ("料单", [["编号", "宽", "", "交期"], ["BL-01", "1200", "2026/10/27", ""]])
    assert c.grids[1] == ("备注", [["自提"]])
    assert "【工作表 料单】" in c.text and "BL-01\t1200\t2026/10/27" in c.text


# ---------------------------------------------------------------- 认得出但读不了的，说在明处

def test_xlsb_and_password_protected_office_files_say_exactly_why(tmp_path) -> None:
    xlsb = tmp_path / "表.xlsb"
    with zipfile.ZipFile(xlsb, "w") as z:
        z.writestr("xl/workbook.bin", b"\0" * 32)
        z.writestr("[Content_Types].xml", "<Types/>")
    got = sniff(xlsb)
    assert got.kind == "unknown" and "xlsb" in got.why and "程序读不了" in got.why
    assert not read_content(xlsb).ok and "xlsb" in read_content(xlsb).note

    locked = tmp_path / "合同.xlsx"                          # 加了打开密码的 xlsx 外面套的是 OLE2
    locked.write_bytes(ole2([("EncryptedPackage", b"\0" * 64), ("EncryptionInfo", b"\0" * 64)]))
    got = sniff(locked)
    assert got.kind == "unknown" and "密码" in got.why
    assert "密码" in read_content(locked).note


def test_every_layer_names_the_new_kinds_in_plain_words() -> None:
    from bll import readout
    from bll.formats.sniff import KIND_ZH
    from bll.widgets import chat_text

    for kind in ("doc", "rtf", "xml_sheet", "xls_html"):
        assert kind in KIND_ZH and kind in chat_text.FMT_ZH and kind in readout._FMT_ZH   # noqa: SLF001
    assert "不在这里解析" in readout.skip_reason("doc", registered=True)
    assert "读不了" not in readout.skip_reason("doc", registered=True)
