"""给程序写进 xlsx 的公式格补上算好的值（2026-10-23 比对组组7）。

由来：员工开的加工承揽合同面积、金额、合计、余款都是 Excel 公式（`=MAX(B8*C8/1000000,0.5)*D8`、`=E8*F8`、
`=SUM(G8:G18)`、`=G19-C20`），用户拍板转出来的合同也写成公式。openpyxl 写公式**只写公式不写值**
（`<f>…</f><v></v>`），Excel / WPS 打开时会自己算（工作簿带 `fullCalcOnLoad`），可是：
- 微信、手机上的预览、Windows 资源管理器的预览不算公式，面积和金额那几格是空的——合同多半就是这么发给客户看的；
- 程序自己再读这份文件（`data_only=True`，已制合同的对照、导入）读到的也是空（`xls_material._uncached_formula_warning`
  记过这种静默失真）。
所以落盘之后把这几格算好的值写进 `<v>`，与员工用 Excel 存出来的文件一样「有公式也有值」。值由调用方给
（程序本来就按同一个口径算过一遍），这里只管写进 zip 里的那张表；对不上公式的那一格调用方不该写成公式。

只动给出的那几格：格子不在、不是公式格、写不进去的跳过（返回写成了几格）。纯标准库、零 Qt。
"""

from __future__ import annotations

import os
import re
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

def _sheet_parts(z: zipfile.ZipFile) -> dict[str, str]:
    """工作表名 → zip 里那张表的路径（按 workbook.xml 与它的 rels 认，不按 sheet1.xml 这种文件名猜）。"""
    wb = z.read("xl/workbook.xml").decode("utf-8")
    rels = z.read("xl/_rels/workbook.xml.rels").decode("utf-8")
    targets = {}
    for m in re.finditer(r"<Relationship\b[^>]*>", rels):
        tag = m.group(0)
        rid = re.search(r'\bId="([^"]+)"', tag)
        target = re.search(r'\bTarget="([^"]+)"', tag)
        if rid and target:
            t = target.group(1)
            t = t.lstrip("/") if t.startswith("/") else "xl/" + t
            targets[rid.group(1)] = t
    out = {}
    for m in re.finditer(r"<sheet\b[^>]*>", wb):
        tag = m.group(0)
        name = re.search(r'\bname="([^"]*)"', tag)
        rid = re.search(r'\br:id="([^"]+)"', tag) or re.search(r'\bid="([^"]+)"', tag)
        if name and rid and rid.group(1) in targets:
            out[_unescape(name.group(1))] = targets[rid.group(1)]
    return out


def _unescape(text: str) -> str:
    return (text.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
            .replace("&apos;", "'").replace("&amp;", "&"))


def _num_text(value: float) -> str:
    """写进 `<v>` 的数：Excel 自己存的就是 double 的最短十进制写法，`repr` 给的正是这个。"""
    return repr(float(value))


def fill_cached_values(path: str | Path, values: dict[str, dict[str, float]]) -> int:
    """`values` = {工作表名: {"E8": 33.598459, …}}。把这几格（必须已经是公式格）的 `<v>` 写上算好的数。

    返回写成了几格。文件读不了、表不在的回 0，原文件不动。"""
    p = Path(path)
    if not values:
        return 0
    try:
        with zipfile.ZipFile(p) as z:
            parts = _sheet_parts(z)
            entries = [(info, z.read(info.filename)) for info in z.infolist()]
    except (OSError, KeyError, zipfile.BadZipFile):
        return 0
    done = 0
    patched: dict[str, bytes] = {}
    for title, cells in values.items():
        part = parts.get(title)
        if not part or not cells:
            continue
        data = next((d for info, d in entries if info.filename == part), None)
        if data is None:
            continue
        xml = data.decode("utf-8")
        for ref, value in cells.items():
            if value is None:
                continue
            pat = re.compile(r'(<c\b[^>]*\br="' + re.escape(ref) + r'"[^>]*>)(<f>.*?</f>)\s*(?:<v>[^<]*</v>|<v/>)?(</c>)',
                             re.S)
            new, n = pat.subn(lambda m: f"{m.group(1)}{m.group(2)}<v>{escape(_num_text(value))}</v>{m.group(3)}",
                              xml, count=1)
            if n:
                xml = new
                done += 1
        patched[part] = xml.encode("utf-8")
    if not done:
        return 0
    fd, tmp = tempfile.mkstemp(suffix=".xlsx", dir=str(p.parent))
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as out:
            for info, data in entries:
                out.writestr(info, patched.get(info.filename, data))
        os.replace(tmp, p)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass
        return 0
    return done
