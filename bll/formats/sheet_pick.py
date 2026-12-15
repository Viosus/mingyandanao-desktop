"""文件框里每份 Excel 读哪几张工作表（2026-10-21）。

用户原话：「不管任何功能里，都在文件框放入excel文件后在文件名的下面出现一个可下拉选项，勾选需要读取的sheet，
默认是所有sheet。」——整理页、核对框、眼睛的「新建订单文件夹」那几个文件框一律有（`ui/widgets/check_drop_box.py`）。

**怎么让下游只读勾上的那几张**：读工作簿的地方不止一处（`table_read.read_grids / read_tables`、
`column_map.read_material`（原 `xls_material.parse_material_list`）、`xls_contract.parse_contract`、自定义版式 `custom_form`），一路往下传参数要改
十几个签名，而且漏一处就是「勾了不管用」而一句话都不说。所以照规则草稿 `drafts.drafted` 那个办法：调用方（页面的后台
线程、核对框的 `read_box`）在干活之前 `with sheet_pick.only({路径: [勾的那几张]}):`，读工作簿的那几处问一句
`keep(路径, 表名)`。**只在这条线程、这个 with 里头生效**：收件箱、资源页导入这些别的路不受影响，同一份文件放在两个框里
各勾各的也互不相干。没进 with、或这份文件没勾过（= 全部）→ 一张不少，行为与以前逐字相同。

键按路径认（`key`：绝对路径、Windows 下不分大小写）——框里存的、交给读的那一侧的，是同一条路径。

另有两样给框用的：`probe`（这份文件是工作簿还是 PDF、有哪几张表 / 几页——放进框那一刻判，只看文件头几个字节，
不判整份）与 `pages_text`（「1-3、7」这种页码写法，PDF 选页那一格摆它）。

纯 bll、零 Qt。
"""

from __future__ import annotations

import os
import re
import sys
import threading
import zipfile
from contextlib import contextmanager
from pathlib import Path

_LOCAL = threading.local()

#: OLE2（老 xls / 老 doc）与 ZIP（xlsx / docx）的文件头
_OLE2 = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP = b"PK\x03\x04"
_SHEET_RE = re.compile(rb"<(?:\w+:)?sheet\b[^>]*?\bname=\"([^\"]*)\"")


def key(path) -> str:
    """路径当键：绝对路径、Windows 下大小写与正反斜杠一视同仁。"""
    try:
        return os.path.normcase(os.path.abspath(str(path)))
    except (TypeError, ValueError):
        return str(path)


def _current() -> dict:
    return getattr(_LOCAL, "picks", None) or {}


@contextmanager
def only(picks: dict | None):
    """这条线程上、这个 with 里头：`picks` 里点名的文件只读勾上的那几张表。

    `picks` = {路径: [表名, …]}；值空或 None 的那一份照全读。可以套着用，里层的把外层同一份文件的那一项盖住。"""
    prev = _current()
    merged = dict(prev)
    for path, names in (picks or {}).items():
        if names:
            merged[key(path)] = tuple(str(n) for n in names)
    _LOCAL.picks = merged
    try:
        yield
    finally:
        _LOCAL.picks = prev


def picked(path) -> tuple[str, ...] | None:
    """这份文件这一刻只许读哪几张（None = 全读）。"""
    return _current().get(key(path))


def keep(path, sheet_name) -> bool:
    """这一张表读不读。没点名的文件、没进 `only` 的线程一律读。"""
    names = picked(path)
    return names is None or str(sheet_name) in names


def first_kept(path, names) -> str | None:
    """一份工作簿里该先看的那一张：勾了的话是勾的里面排最前的，没勾就是 None（调用方照旧用它原来那一张）。"""
    want = picked(path)
    if want is None:
        return None
    for name in names:
        if str(name) in want:
            return str(name)
    return None


# ---------------------------------------------------------------- 放进框那一刻判

def probe(path, *, sheets: bool = True, pages: bool = True) -> tuple[str, object]:
    """这份文件能选什么：("sheets", [表名, …]) / ("pages", 页数) / ("", None)。只看文件头，读不出就当没得选。
    `sheets` / `pages` 关掉的那一种不看（不选页的框不去数 PDF 页数）。"""
    p = Path(str(path))
    try:
        with open(p, "rb") as f:
            head = f.read(8)
    except OSError:
        return "", None
    if head.startswith(b"%PDF"):
        if not pages:
            return "", None
        from bll.formats.pdf_rotate import page_count

        return "pages", page_count(p)
    if not sheets:
        return "", None
    if head.startswith(_OLE2) or head.startswith(_ZIP):
        names = sheet_names(p)
        return ("sheets", names) if names else ("", None)
    return "", None


def sheet_names(path) -> list[str]:
    """一份工作簿里的工作表名，按表里的次序。不是工作簿、读不出 → []。

    xlsx 只读 `xl/workbook.xml` 那一小段（不打开整份）；xls 用 xlrd 的按需打开（不解析每一张表）。"""
    p = Path(str(path))
    try:
        with open(p, "rb") as f:
            head = f.read(8)
    except OSError:
        return []
    if head.startswith(_ZIP):
        try:
            with zipfile.ZipFile(p) as z:
                if "xl/workbook.xml" not in z.namelist():
                    return []              # docx / 别的 zip
                data = z.read("xl/workbook.xml")
        except (OSError, zipfile.BadZipFile, KeyError):
            return []
        from html import unescape

        return [unescape(m.decode("utf-8", errors="replace")) for m in _SHEET_RE.findall(data)]
    if head.startswith(_OLE2):
        try:
            import xlrd

            book = xlrd.open_workbook(str(p), on_demand=True)
            try:
                return [str(n) for n in book.sheet_names()]
            finally:
                book.release_resources()
        except Exception as exc:  # noqa: BLE001 - 老 doc 也是 OLE2，读不出就当不是工作簿
            print(f"[sheet_pick] 读不出工作表名 {p.name}: {exc!r}", file=sys.stderr, flush=True)
            return []
    return []


def pages_text(pages, total: int) -> str:
    """页码写成人看的样子（从 1 数）：[0,1,2,6] → 「1-3、7」。"""
    nums = sorted({int(i) + 1 for i in (pages or ()) if 0 <= int(i) < max(int(total), 0) or not total})
    if not nums:
        return ""
    runs: list[str] = []
    start = prev = nums[0]
    for n in nums[1:]:
        if n == prev + 1:
            prev = n
            continue
        runs.append(f"{start}-{prev}" if prev > start else str(start))
        start = prev = n
    runs.append(f"{start}-{prev}" if prev > start else str(start))
    return "、".join(runs)
