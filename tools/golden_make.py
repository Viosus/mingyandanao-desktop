# -*- coding: utf-8 -*-
"""黄金集：从比对组仿制出一套「认不出是谁」的单据、标准与本厂资料，给 Claude 对照用（2026-12-14 用户拍板）。

由来：用户分不清「读取不全、理解不全」是 qwen / kimi 不够强，还是工作流的问题，拍板「可以建，单据和标准根据我给你的文件来。
和最强模型对照是必要的」，仿制程度选「换掉认得出是谁的」：公司名、项目名、人名、电话、地址、账号税号换成假的，单价金额换成
别的数；尺寸、数量、玻璃配置、工艺照原样留；照片和截图里这些字涂掉、贴上假的。

**仿制只认人写的表，不猜**：哪个字换成哪个字、哪个价换成哪个价、图上哪一块涂掉写什么，都写在 `docs/黄金集/仿制表/` 里
（和黄金集一起 gitignore——表里一半是真名）：
- `共用.json`：`换字`（[真, 假] 对，单据、标准、本厂资料、规则快照一律照它换，同一个客户在规则里和单据里换成同一个假名，
  只管这家客户的规则才照样对得上）、`去掉的键`（company.yaml 里整项不带的，如 logo、erp）、
  `去掉的客户`（只管这几家客户的规则页整页不带）。
- `<比对组的键>.json` 一组一份：`键`、`名字`、`类别`、`换价`（{真价: 假价}）、`价列`（{输入文件: {工作表: [列]}}）、
  `图`（{输入文件: [{框: [左, 上, 右, 下], 写, 字号, 对齐, 色, 底}]}）、另加的 `换字`。

出来的东西（都在 `docs/黄金集/`）：`<键>/` 输入、`标准/<键>.json`、`本厂资料/`（company.yaml + pages.json）、`清单.json`
（`run_compare_groups.py --groups-file` 认的形状）、`待核.md`（换完还像真名、电话、账号、价钱的字，给人逐条看）。

- Excel 在 XML 那一层改：只换字、换价列里的价、重算受价影响的公式格存着的值，别的逐字节不动（openpyxl 存一遍会把公式格算好的值
  丢掉，程序读出来就是空的——`xls_material._uncached_formula_warning` 那个坑）。文件属性里的作者、公司清空（真撞上过手机号邮箱）。
  公式只认 + - * /、SUM / MAX / MIN / ROUND 与本表的格子；认不出的公式在受价影响时停下说清，不悄悄留着旧值。
- 图：框里的先涂掉（底色缺省取框边一圈的中位色）再写假字；所有图的 EXIF / 文字块一律去掉（照片里可能带定位）；没框的图不重编码。
- 标准：字照 `换字` 换、单价照 `换价` 换（标准里有个价不在 `换价` 里就停下）；换过价的合计金额、预付定金改成不核（null）。
- 员工那份不带（标准判硬数据就够；员工的合同上有本厂的账号与红章，仿制面太大）。
- **漏网检查**：出来的每一份文字（Excel 的每一个 XML、标准、清单、本厂资料、文件名）里还有任何一个 `换字` 的真名就整体不成、退出码 1。
  图里的字查不了，留给人看。
- `仿制核过`：清单里每一组与顶上的「本厂资料核过」缺省 false；人看过改成 true，`--claude` 才发。重出一遍时这一组出来的东西
  与上次一模一样（`仿制指纹`）才留着 true，变了就退回 false。

用法：
    .venv\\Scripts\\python.exe -X utf8 tools\\golden_make.py              # 仿制表里有的每一组都出
    .venv\\Scripts\\python.exe -X utf8 tools\\golden_make.py --group g1   # 只出这几组（本厂资料照样重出）
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import statistics
import sys
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT, ROOT / "tools"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import measure_doc_fill as mdf  # noqa: E402
import run_compare_groups as rcg  # noqa: E402

TABLE_DIR_NAME = "仿制表"
SHARED_NAME = "共用.json"
MATERIALS_NAME = "本厂资料"
REVIEW_NAME = "待核.md"
#: 规则快照里这几格不进提示词、只记谁改的从哪来（人名、账号、文件名），一律清空
PAGE_FIELDS_CLEARED = ("owner", "updated_by", "source_ref", "file_id")
#: 文件属性里这几样清空（作者、改的人、公司……）
CORE_TAGS = ("dc:creator", "cp:lastModifiedBy", "dc:title", "dc:subject", "cp:keywords", "dc:description",
             "cp:category", "cp:contentStatus")
APP_TAGS = ("Company", "Manager", "HyperlinkBase")
#: JPEG 里要去掉的段：APP1（EXIF、XMP，照片的定位在这里）、APP3～APP13（厂家段、IPTC）、注释
JPEG_DROP = frozenset({0xE1, *range(0xE3, 0xEE), 0xFE})
FONTS = ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/simsun.ttc")
#: 换完还像真东西的字（给人逐条看，不拦）
SUSPECTS = {
    "公司名": r"[\u4e00-\u9fa5（）()]{2,24}?(?:有限责任公司|股份有限公司|有限公司|集团)",
    "电话": r"(?<!\d)1[3-9]\d{9}(?!\d)|(?<!\d)0\d{2,3}-\d{7,8}(?!\d)",
    "邮箱": r"[\w.+-]+@[\w-]+\.[\w.]+",
    "长号码": r"(?<![\dA-Za-z.])\d[\d ]{13,}\d(?![\dA-Za-z])",        # 小数点后面那一长串不算
    "价钱": r"\d+(?:\.\d+)?\s*元",
}


class Refused(Exception):
    """仿制做不下去（表里没写到、公式认不出、漏网）：说清哪一处，整体不出。"""


# ---------------------------------------------------------------- 换字、换价

class Swap:
    """一张换字表：一遍扫过去，长的先认（「华晶」别把「天津市华晶玻璃有限公司」切开），换上去的假字不会再被换一次。"""

    def __init__(self, pairs: list[list[str]]) -> None:
        self.map: dict[str, str] = {}
        for pair in pairs:
            real, fake = str(pair[0]), str(pair[1])
            if not real or real == fake:
                raise Refused(f"换字表里这一对不成：{pair}")
            if self.map.get(real, fake) != fake:
                raise Refused(f"换字表里「{real}」写了两个不同的假名")
            self.map[real] = fake
        words = sorted(self.map, key=len, reverse=True)
        self._re = re.compile("|".join(re.escape(w) for w in words)) if words else None
        self._xml_re = (re.compile("|".join(re.escape(escape(w)) for w in words)) if words else None)
        self._xml_map = {escape(k): escape(v) for k, v in self.map.items()}

    def text(self, s: str) -> str:
        return self._re.sub(lambda m: self.map[m.group(0)], s) if self._re and s else s

    def xml(self, s: str) -> str:
        """XML 正文里的字（`&` `<` `>` 是转义过的）。"""
        return self._xml_re.sub(lambda m: self._xml_map[m.group(0)], s) if self._xml_re and s else s

    def deep(self, value):
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, list):
            return [self.deep(v) for v in value]
        if isinstance(value, dict):
            return {self.text(k) if isinstance(k, str) else k: self.deep(v) for k, v in value.items()}
        return value

    def leaks(self, s: str) -> list[str]:
        return sorted({m.group(0) for m in self._re.finditer(s)}) if self._re and s else []


def price_map(raw: dict) -> dict[float, float]:
    out = {float(k): float(v) for k, v in (raw or {}).items()}
    clash = set(out) & set(out.values())
    if clash:
        raise Refused(f"换价表里这几个数既是真价又是假价，分不清：{sorted(clash)}")
    return out


def _num_text(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else repr(float(x))


def swap_prices_in_text(s: str, prices: dict[float, float]) -> str:
    """一段话（临时信息）里单独出现的价换掉；数字的一部分（19mm 的 19、6810 里的 68）不动。"""
    if not prices or not s:
        return s

    def one(m: re.Match) -> str:
        got = prices.get(float(m.group(0)))
        if got is None:
            return m.group(0)
        return _num_text(got) if "." not in m.group(0) else f"{got:.{len(m.group(0).split('.')[1])}f}"

    return re.sub(r"(?<![\d.])\d+(?:\.\d+)?(?![\d.])", one, s)


# ---------------------------------------------------------------- Excel（XML 那一层）

_CELL = r"([A-Z]{1,3})(\d+)"


def _coord(col: str, row: int) -> str:
    return f"{col}{row}"


def _split(coord: str) -> tuple[str, int]:
    m = re.fullmatch(_CELL, coord.replace("$", ""))
    if not m:
        raise Refused(f"认不出这个格子：{coord}")
    return m.group(1), int(m.group(2))


def _col_num(col: str) -> int:
    n = 0
    for ch in col:
        n = n * 26 + ord(ch) - 64
    return n


def _col_name(n: int) -> str:
    out = ""
    while n:
        n, r = divmod(n - 1, 26)
        out = chr(65 + r) + out
    return out


class Sheet:
    """一张表的格子：公式、存着的值，按需重算（只认 + - * /、SUM / MAX / MIN / ROUND、本表格子）。"""

    FUNCS = {"SUM": "_sum", "MAX": "_max", "MIN": "_min", "ROUND": "_round"}

    def __init__(self, formulas: dict[str, str], values: dict[str, object]) -> None:
        self.formulas, self.values = formulas, dict(values)
        self.changed: dict[str, float] = {}
        self._memo: dict[str, object] = {}

    def _python(self, formula: str) -> str:
        expr = formula.lstrip("=")
        if "!" in expr or "\"" in expr:
            raise Refused(f"公式引用了别的表或写了字，认不出：={expr}")
        for name, py in self.FUNCS.items():
            expr = re.sub(rf"\b{name}\(", f"{py}(", expr)
        expr = re.sub(r"\$?([A-Z]{1,3})\$?(\d+):\$?([A-Z]{1,3})\$?(\d+)",
                      lambda m: f"_rng('{m[1]}{m[2]}','{m[3]}{m[4]}')", expr)
        expr = re.sub(r"(?<!['A-Za-z_])\$?([A-Z]{1,3})\$?(\d+)(?![\d(])", lambda m: f"_c('{m[1]}{m[2]}')", expr)
        bare = re.sub(r"_(?:sum|max|min|round|rng|c)\(|'[A-Z]{1,3}\d+'", "", expr)
        if re.search(r"[A-Za-z]", bare):
            raise Refused(f"公式里有认不出的函数：={formula.lstrip('=')}")
        return expr

    def value(self, coord: str, *, fresh: bool):
        """`fresh=False`：用存着的值算（核这份算法对不对）；`True`：用换过价之后的值算。"""
        if coord in self.changed and fresh:
            return self.changed[coord]
        if coord not in self.formulas:
            return self.values.get(coord)
        key = f"{fresh}:{coord}"
        if key not in self._memo:
            self._memo[key] = self._eval(self.formulas[coord], fresh)
        return self._memo[key]

    def _eval(self, formula: str, fresh: bool):
        def cell(c: str):
            v = self.value(c, fresh=fresh)
            if v is None:
                return 0
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise Refused(f"公式 ={formula.lstrip('=')} 用到的 {c} 不是数")
            return v

        def rng(a: str, b: str) -> list:
            (ca, ra), (cb, rb) = _split(a), _split(b)
            out = []
            for r in range(min(ra, rb), max(ra, rb) + 1):
                for n in range(min(_col_num(ca), _col_num(cb)), max(_col_num(ca), _col_num(cb)) + 1):
                    v = self.value(_coord(_col_name(n), r), fresh=fresh)
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        out.append(v)
            return out

        def flat(args) -> list:
            out = []
            for a in args:
                out.extend(a if isinstance(a, list) else [a])
            return out

        env = {"_c": cell, "_rng": rng, "_sum": lambda *a: sum(flat(a)), "_max": lambda *a: max(flat(a)),
               "_min": lambda *a: min(flat(a)), "_round": lambda x, n=0: round(x, int(n)), "__builtins__": {}}
        try:
            return eval(self._python(formula), env)  # noqa: S307 - 只剩数字、四则与上面几个函数（_python 核过）
        except Refused:
            raise
        except Exception as exc:  # noqa: BLE001
            raise Refused(f"公式 ={formula.lstrip('=')} 算不出：{exc}") from exc


def _sheet_parts(zf: zipfile.ZipFile) -> dict[str, str]:
    """工作表名 → 它那份 XML 在压缩包里的路径。"""
    book = zf.read("xl/workbook.xml").decode("utf-8")
    rels = zf.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    targets = {}
    for m in re.finditer(r"<Relationship\b[^>]*>", rels):
        rid = re.search(r'\bId="([^"]+)"', m.group(0))
        tgt = re.search(r'\bTarget="([^"]+)"', m.group(0))
        if rid and tgt:
            t = tgt.group(1).lstrip("/")
            targets[rid.group(1)] = t if t.startswith("xl/") else "xl/" + t
    out = {}
    for m in re.finditer(r"<sheet\b[^>]*>", book):
        name = re.search(r'\bname="([^"]*)"', m.group(0))
        rid = re.search(r'\br:id="([^"]+)"', m.group(0))
        if name and rid and rid.group(1) in targets:
            from xml.sax.saxutils import unescape

            out[unescape(name.group(1), {"&quot;": '"', "&apos;": "'"})] = targets[rid.group(1)]
    return out


def _set_value(xml: str, coord: str, value: float) -> str:
    """把一格存着的值换掉（`<c r="G2" …><v>430</v></c>`）；那一格不在、不是数就停下。"""
    pat = re.compile(rf'<c r="{coord}"(?=[\s>/])[^>]*?(?:/>|>.*?</c>)', re.S)
    hits = pat.findall(xml)
    if len(hits) != 1:
        raise Refused(f"{coord} 在表里找到 {len(hits)} 处，没法换")
    cell = hits[0]
    if re.search(r'\bt="(?:s|str|inlineStr|b|e)"', cell.split(">", 1)[0]):
        raise Refused(f"{coord} 存的不是数，没法换价")
    if "<v>" not in cell:
        new = cell.replace("</c>", f"<v>{_num_text(value)}</v></c>") if cell.endswith("</c>") else \
            cell[:-2] + f"><v>{_num_text(value)}</v></c>"
    else:
        new = re.sub(r"<v>[^<]*</v>", f"<v>{_num_text(value)}</v>", cell, count=1)
    return xml.replace(cell, new, 1)


def plain_refs(xml: str) -> str:
    """`&#22825;` / `&#x5929;` 这种写法的非 ASCII 字还原成字本身（UTF-8 的 XML 里它们不用转义）：有的写法（openpyxl 的
    行内字串就是）整句都这么存，不还原换字换不到、漏网检查也看不见。ASCII 那几个（`&#38;` 之类）照留。"""
    def one(m: re.Match) -> str:
        code = int(m.group(1)[1:], 16) if m.group(1)[0] in "xX" else int(m.group(1))
        return chr(code) if code > 127 else m.group(0)

    return re.sub(r"&#([xX][0-9A-Fa-f]+|\d+);", one, xml)


def _blank_tags(xml: str, tags: tuple[str, ...]) -> str:
    for tag in tags:
        # 开头那个标签的属性照留（有的写法把命名空间声明在它自己身上，去了整份属性就坏了）
        xml = re.sub(rf"<{tag}((?:\s[^>]*)?)>.*?</{tag}>", rf"<{tag}\1></{tag}>", xml, flags=re.S)
    return xml


def fake_xlsx(src: Path, dst: Path, swap: Swap, price_cols: dict[str, list[str]],
              prices: dict[float, float]) -> list[str]:
    """一份 Excel 仿制成 `dst`；回几句做了什么。"""
    from openpyxl import load_workbook

    said = []
    edits: dict[str, dict[str, float]] = {}          # 工作表名 → {格: 新存的值}
    if price_cols:
        wf, wv = load_workbook(str(src), data_only=False), load_workbook(str(src), data_only=True)
        for title, cols in price_cols.items():
            if title not in wf.sheetnames:
                raise Refused(f"{src.name} 里没有「{title}」这张表")
            ws_f, ws_v = wf[title], wv[title]
            formulas = {c.coordinate: str(c.value) for row in ws_f.iter_rows() for c in row
                        if c.data_type == "f" or (isinstance(c.value, str) and c.value.startswith("="))}
            values = {c.coordinate: c.value for row in ws_v.iter_rows() for c in row if c.value is not None}
            sheet = Sheet(formulas, values)
            for col in cols:
                for r in range(1, ws_f.max_row + 1):
                    coord = f"{col}{r}"
                    raw = ws_f[coord].value
                    if coord in formulas or not isinstance(raw, (int, float)) or isinstance(raw, bool):
                        continue
                    if float(raw) not in prices:
                        raise Refused(f"{src.name}「{title}」{coord} 的价 {raw} 换价表里没有")
                    sheet.changed[coord] = prices[float(raw)]
            moved = dict(sheet.changed)
            for coord in formulas:
                old = values.get(coord)
                try:
                    again = sheet.value(coord, fresh=False)
                    new = sheet.value(coord, fresh=True)
                except Refused:
                    if old is not None and _touches(formulas[coord], sheet):
                        raise
                    continue
                if isinstance(old, (int, float)) and not isinstance(old, bool):
                    if abs(float(again) - float(old)) > 1e-6 * max(1.0, abs(float(old))):
                        raise Refused(f"{src.name}「{title}」{coord} 的公式照存着的值算出 {again}，表里存的是 {old}："
                                      "这份算法和 Excel 对不上")
                    if abs(float(new) - float(old)) > 1e-9:
                        moved[coord] = float(new)
            edits[title] = moved
            said.append(f"{src.name}「{title}」换了 {len(sheet.changed)} 格价、重算了 {len(moved) - len(sheet.changed)} 格公式存的值")
    dst.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(src) as zin:
        parts = _sheet_parts(zin)
        by_part = {parts[t]: cells for t, cells in edits.items()}
        with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
            for info in zin.infolist():
                data = zin.read(info.filename)
                name = info.filename
                if name.endswith((".xml", ".rels", ".vml")):
                    text = plain_refs(data.decode("utf-8"))
                    for coord, value in (by_part.get(name) or {}).items():
                        text = _set_value(text, coord, value)
                    if name == "docProps/core.xml":
                        text = _blank_tags(text, CORE_TAGS)
                    elif name == "docProps/app.xml":
                        text = _blank_tags(text, APP_TAGS)
                    elif name == "docProps/custom.xml":
                        text = re.sub(r"(<vt:lpwstr>).*?(</vt:lpwstr>)", r"\1\2", text, flags=re.S)
                    text = swap.xml(text)
                    data = text.encode("utf-8")
                elif name.startswith(("docProps/", "xl/media/", "xl/embeddings/")) and not name.endswith("/"):
                    # 缩略图、嵌着的图与文件：里面的字查不了也换不了，宁可不出
                    raise Refused(f"{src.name} 里带着 {name}，还没写怎么仿制")
                zout.writestr(info, data)
    return said


def _touches(formula: str, sheet: Sheet) -> bool:
    """这条公式（直接或隔着别的公式）用没用到换过价的格子：认不出的公式只在这时才拦。"""
    refs = set()
    for m in re.finditer(r"\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d+))?", formula):
        if m.group(3):
            for r in range(int(m.group(2)), int(m.group(4)) + 1):
                for n in range(_col_num(m.group(1)), _col_num(m.group(3)) + 1):
                    refs.add(_coord(_col_name(n), r))
        else:
            refs.add(f"{m.group(1)}{m.group(2)}")
    return any(r in sheet.changed or (r in sheet.formulas and _touches(sheet.formulas[r], sheet)) for r in refs)


# ---------------------------------------------------------------- 图

def strip_image_meta(raw: bytes) -> bytes:
    """去掉 JPEG 的 EXIF / XMP / IPTC / 厂家段与注释（色彩配置与 Adobe 段留着，去了颜色会变）、PNG 的文字与 EXIF 块；
    图本身一个字节不动。"""
    if raw[:2] == b"\xff\xd8":
        out, i = bytearray(raw[:2]), 2
        while i + 4 <= len(raw) and raw[i] == 0xFF:
            marker = raw[i + 1]
            if marker in (0xD9, 0xDA):                      # 到图像数据了：后面原样带上
                break
            size = int.from_bytes(raw[i + 2:i + 4], "big")
            if marker not in JPEG_DROP:
                out += raw[i:i + 2 + size]
            i += 2 + size
        return bytes(out + raw[i:])
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        out, i = bytearray(raw[:8]), 8
        while i + 8 <= len(raw):
            size = int.from_bytes(raw[i:i + 4], "big")
            kind = raw[i + 4:i + 8]
            if kind not in (b"tEXt", b"iTXt", b"zTXt", b"eXIf", b"tIME"):
                out += raw[i:i + 12 + size]
            i += 12 + size
        return bytes(out)
    raise Refused("只会仿制 JPEG 与 PNG 的图")


def _font(size: int):
    from PIL import ImageFont

    for f in FONTS:
        if Path(f).is_file():
            return ImageFont.truetype(f, size)
    raise Refused("这台机器上找不到中文字体（微软雅黑 / 黑体 / 宋体）")


def _edge_color(img, box: list[int]) -> tuple:
    x0, y0, x1, y1 = box
    px = img.load()
    ring = [px[x, y] for x in range(x0, x1) for y in (y0, y1 - 1)] + [px[x, y] for y in range(y0, y1) for x in (x0, x1 - 1)]
    return tuple(int(statistics.median(c[i] for c in ring)) for i in range(3))


def fake_image(src: Path, dst: Path, boxes: list[dict]) -> list[str]:
    raw = src.read_bytes()
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not boxes:
        dst.write_bytes(strip_image_meta(raw))
        return [f"{src.name}：没有要涂的，只去掉了图里的附带信息"]
    from PIL import Image, ImageColor, ImageDraw

    img = Image.open(io.BytesIO(raw))
    fmt = (img.format or "").upper()
    img = img.convert("RGB")
    draw = ImageDraw.Draw(img)
    for b in boxes:
        x0, y0, x1, y1 = (int(v) for v in b["框"])
        if not (0 <= x0 < x1 <= img.width and 0 <= y0 < y1 <= img.height):
            raise Refused(f"{src.name} 的框 {b['框']} 出了图（图是 {img.width}×{img.height}）")
        back = ImageColor.getrgb(b["底"]) if b.get("底") else _edge_color(img, [x0, y0, x1, y1])
        draw.rectangle([x0, y0, x1 - 1, y1 - 1], fill=back)
        words = str(b.get("写") or "")
        if words:
            font = _font(int(b.get("字号") or max(12, (y1 - y0) * 2 // 3)))
            left, top, right, bottom = draw.textbbox((0, 0), words, font=font)
            w, h = right - left, bottom - top
            x = {"中": x0 + (x1 - x0 - w) // 2, "右": x1 - w}.get(str(b.get("对齐") or "左"), x0) - left
            y = y0 + (y1 - y0 - h) // 2 - top
            draw.text((x, y), words, font=font, fill=ImageColor.getrgb(b.get("色") or "#1a1a1a"))
    out = io.BytesIO()
    if fmt == "PNG":
        img.save(out, format="PNG")
    else:
        img.save(out, format="JPEG", quality=95, subsampling=0)
    dst.write_bytes(out.getvalue())
    return [f"{src.name}：涂了 {len(boxes)} 块"]


# ---------------------------------------------------------------- 标准、本厂资料

def fake_standard(data: dict, swap: Swap, prices: dict[float, float], source: str) -> dict:
    products = []
    for n, prod in enumerate(data.get("产物") or []):
        new = {}
        for key, value in prod.items():
            if key == "逐片":
                rows = []
                for row in value or []:
                    row = swap.deep(dict(row))
                    price = row.get("单价")
                    if isinstance(price, (int, float)) and not isinstance(price, bool):
                        if float(price) not in prices:
                            raise Refused(f"{source} 标准产物 {n} 里的单价 {price} 换价表里没有")
                        row["单价"] = int(prices[float(price)]) if prices[float(price)].is_integer() else prices[float(price)]
                    rows.append(row)
                new[key] = rows
            elif key in ("合计金额", "预付定金") and prices and value is not None:
                new[key] = None                                # 换过价：这两样不核
            elif key == "附加计费" and value:
                raise Refused(f"{source} 标准里有附加计费，还没写怎么仿制")
            else:
                new[key] = swap.deep(value)
        products.append(new)
    return {"说明": f"仿制自比对组 {source} 的标准：字照仿制表换过、单价照换价表换过"
                    + ("；换过价的合计金额与预付定金不核" if prices else "") + "。",
            "认定自": f"比对组 {source}", "产物": products}


def fake_materials(src_dir: Path, dst_dir: Path, swap: Swap, shared: dict) -> list[str]:
    import yaml

    dst_dir.mkdir(parents=True, exist_ok=True)
    company = yaml.safe_load((src_dir / "company.yaml").read_text(encoding="utf-8-sig")) or {}
    for key in shared.get("去掉的键") or []:
        company.pop(key, None)
    company = swap.deep(company)
    (dst_dir / "company.yaml").write_text(yaml.safe_dump(company, allow_unicode=True, sort_keys=False), encoding="utf-8")

    snap = json.loads((src_dir / "pages.json").read_text(encoding="utf-8"))
    dropped_customers = set(shared.get("去掉的客户") or [])
    kept, dropped = [], []
    for page in snap.get("pages") or []:
        if str(page.get("customer") or "") in dropped_customers:
            dropped.append(str(page.get("id")))
            continue
        page = dict(page)
        for field in PAGE_FIELDS_CLEARED:
            if field in page:
                page[field] = None if field == "file_id" else ""
        kept.append(swap.deep(page))
    snap["pages"] = kept
    (dst_dir / "pages.json").write_text(json.dumps(snap, ensure_ascii=False, indent=1), encoding="utf-8")
    return [f"本厂资料：去掉了 {'、'.join(shared.get('去掉的键') or []) or '没有'}，别的照换字表换",
            f"规则快照：留下 {len(kept)} 页，去掉只管那几家客户的 {len(dropped)} 页（{'、'.join(dropped) or '没有'}）"]


# ---------------------------------------------------------------- 一组、整套

def _sha(paths: list[Path]) -> str:
    h = hashlib.sha256()
    for p in sorted(paths):
        h.update(p.name.encode("utf-8"))
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def make_case(table: dict, source: str, spec: dict, expect: dict | None, golden: Path, shared_swap: Swap) -> dict:
    """一组：输入、标准仿制好落进黄金集，回清单里这一组那一项（带 `_说` 几句做了什么、`_出` 出了哪些文件）。"""
    key = str(table.get("键") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_]+", key):
        raise Refused(f"{source} 的仿制表要写「键」（字母数字下划线）")
    swap = Swap([*(table.get("换字") or []), *[[k, v] for k, v in shared_swap.map.items()]])
    prices = price_map(table.get("换价") or {})
    images = table.get("图") or {}
    price_cols = table.get("价列") or {}
    unknown = sorted((set(images) | set(price_cols)) - set(spec.get("inputs") or []))
    if unknown:
        raise Refused(f"{source} 的仿制表写了不是这一组输入的文件：{'、'.join(unknown)}")
    said, made, inputs = [], [], []
    for rel in spec.get("inputs") or []:
        src = rcg.GROUP_DIR / rel
        dst = golden / key / swap.text(Path(rel).name)
        kind = src.suffix.lower()
        if kind == ".xlsx":
            said += fake_xlsx(src, dst, swap, price_cols.get(rel) or {}, prices)
        elif kind in (".jpg", ".jpeg", ".png"):
            said += fake_image(src, dst, images.get(rel) or [])
        else:
            raise Refused(f"{source} 的 {rel}：{kind} 还不会仿制（现在只会 xlsx、jpg、png）")
        made.append(dst)
        inputs.append(f"{key}/{dst.name}")
    notes = swap_prices_in_text(swap.text(str(spec.get("notes") or "")), prices)
    item = {"name": str(table.get("名字") or key), "来源": source, "类别": list(table.get("类别") or []),
            "layout": spec.get("layout") or "contract", "inputs": inputs, "human": [], "仿制核过": False}
    if notes:
        item["notes"] = notes
    if expect is not None:
        std = golden / rcg.EXPECT_DIR_NAME / f"{key}.json"
        std.parent.mkdir(parents=True, exist_ok=True)
        std.write_text(rcg._dump_expect(fake_standard(expect, swap, prices, source)), encoding="utf-8")  # noqa: SLF001
        made.append(std)
    item["仿制指纹"] = _sha(made)
    item["_说"], item["_出"], item["_换字"] = said, made, swap
    return item


def _texts_of(path: Path) -> list[tuple[str, str]]:
    """一份出来的文件里所有的字（漏网检查用）：Excel 拆开每一个 XML，别的按文字读，图不读。"""
    if path.suffix.lower() == ".xlsx":
        with zipfile.ZipFile(path) as zf:
            return [(f"{path.name}:{n}", plain_refs(zf.read(n).decode("utf-8", "replace"))) for n in zf.namelist()
                    if n.endswith((".xml", ".rels", ".vml"))]
    if path.suffix.lower() in (".json", ".yaml", ".md", ".txt"):
        return [(path.name, path.read_text(encoding="utf-8-sig"))]
    return []


def leak_lines(paths: list[Path], swap: Swap) -> list[str]:
    out = []
    for p in paths:
        for where, text in [(f"文件名 {p.name}", p.name), *_texts_of(p)]:
            got = swap.leaks(text)
            if got:
                out.append(f"{where}：还有 {'、'.join(got)}")
    return out


def suspect_lines(paths: list[Path], swap: Swap) -> list[str]:
    fakes = set(swap.map.values())
    out = []
    for p in paths:
        for where, text in _texts_of(p):
            for label, pat in SUSPECTS.items():
                found = sorted({m.group(0) for m in re.finditer(pat, text)} - fakes)
                # 假名本身、或前头连着几个字的整个假公司名（正则从句子里多抓了几个字）不算；只含一截短假名的照列
                found = [f for f in found if not any(f in fake or (f.endswith(fake) and fake.endswith(("公司", "集团")))
                                                     for fake in fakes)]
                if found:
                    out.append(f"- {where}｜{label}：{'、'.join(found[:30])}")
    return out


def build(sources: list[str] | None = None, golden: Path | None = None) -> int:
    golden = golden or rcg.GOLDEN_DIR
    tables = golden / TABLE_DIR_NAME
    shared_file = tables / SHARED_NAME
    if not shared_file.is_file():
        print(f"没有 {shared_file}：先照文件头写好共用的换字表")
        return 2
    shared = json.loads(shared_file.read_text(encoding="utf-8-sig"))
    swap = Swap(shared.get("换字") or [])
    groups = rcg.load_groups()
    picked = sources or sorted(p.stem for p in tables.glob("*.json") if p.name != SHARED_NAME)
    old = {}
    manifest = golden / rcg.GOLDEN_FILE.name
    if manifest.is_file():
        old = json.loads(manifest.read_text(encoding="utf-8-sig"))
    out_groups = dict((old.get("groups") or {}) if sources else {})
    every: list[Path] = []
    try:
        said = fake_materials(mdf.TEST_PROFILE_DIR, golden / MATERIALS_NAME, swap, shared)
        every += [golden / MATERIALS_NAME / "company.yaml", golden / MATERIALS_NAME / "pages.json"]
        materials_sha = _sha(every)
        for source in picked:
            table_file = tables / f"{source}.json"
            if source not in groups or not table_file.is_file():
                raise Refused(f"比对组里没有 {source}，或没有它的仿制表 {table_file.name}")
            table = json.loads(table_file.read_text(encoding="utf-8-sig"))
            spec = groups[source]
            item = make_case(table, source, spec, _expect_of(source), golden, swap)
            key = table["键"]
            before = (old.get("groups") or {}).get(key) or {}
            if before.get("仿制核过") is True and before.get("仿制指纹") == item["仿制指纹"]:
                item["仿制核过"] = True
            said += [f"{key}（{source}）：" + s for s in item.pop("_说")]
            made = item.pop("_出")
            leaks = leak_lines(made, item.pop("_换字"))          # 这一组另加的换字也要查
            if leaks:
                raise Refused("仿制完还有真名：\n" + "\n".join(leaks))
            every += made
            out_groups[key] = item
        leaks = leak_lines(every, swap)
        if leaks:
            raise Refused("仿制完还有真名：\n" + "\n".join(leaks))
    except Refused as exc:
        print("没出成：", exc)
        return 1
    keep_materials = old.get("本厂资料核过") is True and old.get("本厂资料指纹") == materials_sha
    data = {"说明": "黄金集：从比对组仿制的单据与标准（tools/golden_make.py 出，别手改；要改改仿制表再出一遍）。"
                    "人看过每一组的输入、标准与本厂资料，把仿制核过 / 本厂资料核过改成 true，run_compare_groups --claude 才发。",
            "本厂资料": MATERIALS_NAME, "本厂资料核过": keep_materials, "本厂资料指纹": materials_sha,
            "groups": out_groups}
    manifest.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    review = suspect_lines(every + [manifest], swap)
    (golden / REVIEW_NAME).write_text(
        "# 换完还像真东西的字（逐条看：是真的就把它加进仿制表的换字再出一遍；不是就不用管）\n\n"
        + ("\n".join(review) if review else "没有。") + "\n\n图里的字查不了，逐张看。\n", encoding="utf-8")
    for line in said:
        print(" ", line)
    print(f"清单 {manifest}；待核 {len(review)} 条写在 {golden / REVIEW_NAME}")
    return 0


def _expect_of(source: str) -> dict | None:
    f = rcg.GROUP_DIR / rcg.EXPECT_DIR_NAME / f"{source}.json"
    return json.loads(f.read_text(encoding="utf-8-sig")) if f.is_file() else None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="从比对组仿制黄金集（照 docs/黄金集/仿制表/ 换字、换价、涂图）")
    ap.add_argument("--group", default="", help="只出这几组（比对组的键，逗号隔开）；缺省仿制表里有的每一组")
    args = ap.parse_args(argv)
    picked = [w.strip() for w in args.group.replace("，", ",").split(",") if w.strip()]
    return build(picked or None)


if __name__ == "__main__":
    raise SystemExit(main())
