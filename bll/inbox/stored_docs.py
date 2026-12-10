"""文件夹里已经存进来的单据，摆进「文件」页签下面那张预览（2026-11-23）。

用户：「在整理界面可以直接修改输出的文件，包括文件名，然后在保存的时候可以直接把修改好的文件存进云文件夹，
并且在预览上也能看到」。在此之前那张预览只会照这一单的原件**重新填**一份（`contract_draft` / `doc_preview.build`）：
人在整理页转好、改过、存进来的那一份，预览上看到的却是另一份现填的——两份对不上，人改的也看不见。

做法：预览的版式下拉里，除了那几种版式，多出这一单里已存的 Excel 单据（「已存：文件名」，新的在前）；文件夹里有已存的
单据、人又没在这一单里挑过版式时，**先摆最新存的那一份**（也就不为它再叫一次模型）。摆的就是存着的那份文件本身
——照它的格子、样式、合并原样读出来（`doc_preview.read_sheets` 同一份读法），不经过模板、不经过模型、**只读**：
要改就在「文件」列表里打开它（或预览上那颗「修改」，资源页接到应用里的 Excel 页），保存时回传到库里那一行。

口径
1. 只认本系统出的 Excel 单据：`doc_kind` 在 `KINDS` 里（整理页转出来的 `converted`、接单页 / 预览「存进本单」出的 `export`）、
   名字是 `.xlsx`。台账、图纸文字清单、编号对照图、已制合同不算（它们各有各的页签或不是单据）。
2. **没有看价权限的账号不摆**（存着的单据带着单价与金额；同预览「没有看价权限：没有『存进本单』」那一条）——
   `choices(..., priced=False)` 交空名单，`build` 也照实说一句不读。
3. 文件得挂在这一单上（`files.order_id`）；不在了、换了单据类型的照实说，不摆别的单的文件。
4. 公式格：先照 `doc_preview.eval_formulas` 认得的那几样算；认不出的用文件里存着的算好的值（Excel / WPS 存盘时写的），
   两样都没有就空着——不当 0（铁律 3）。
5. 取件走 `blobs.materialize`（云端为真）；读不出照实说原因，不抛。
"""

from __future__ import annotations

from pathlib import Path

#: 版式下拉里「已存的单据」那几项的键前缀（后面跟库里的文件编号）
KEY_PREFIX = "file:"
#: 算「已存的单据」的单据类型
KINDS = ("converted", "export")
#: 下拉里最多摆几份（新的在前）
MAX_CHOICES = 6
TITLE_SHAPE = "已存：{name}"
#: 预览上那颗键在摆着已存的单据时叫什么（接到应用里的 Excel 页）
EDIT_LABEL = "修改"
NOT_HERE = "这一份已经不在这个文件夹里了。"
NO_PRICE = "这个账号看不了单价与金额，已存的单据没有摆。"


def key_for(file_id) -> str:
    return f"{KEY_PREFIX}{int(file_id)}"


def is_stored(key) -> bool:
    return file_id_of(key) is not None


def file_id_of(key) -> int | None:
    text = str(key or "")
    if not text.startswith(KEY_PREFIX):
        return None
    try:
        return int(text[len(KEY_PREFIX):])
    except ValueError:
        return None


def _name_of(row: dict) -> str:
    from bll.ai.tools import name_of

    return str(name_of(row) or "")


def _candidates(rows) -> list[dict]:
    """这一单的文件行里算「已存的单据」的那几份，新的在前（登记时间，再按编号）。"""
    picked = []
    for r in rows or ():
        if not isinstance(r, dict) or r.get("id") is None:
            continue
        if str(r.get("doc_kind") or "") not in KINDS:
            continue
        if not _name_of(r).lower().endswith(".xlsx"):
            continue
        picked.append(r)
    picked.sort(key=lambda r: (str(r.get("created_at") or ""), int(r.get("id") or 0)), reverse=True)
    return picked[:MAX_CHOICES]


def choices(rows, *, priced: bool = True) -> list[tuple[str, str]]:
    """版式下拉里多出来的几项 `(键, 名字)`：这一单里已存的 Excel 单据，新的在前。`rows` = 文件夹那一份文件行。"""
    if not priced:
        return []
    return [(key_for(r["id"]), TITLE_SHAPE.format(name=_name_of(r))) for r in _candidates(rows)]


def stamp(rows) -> tuple:
    """这几份此刻的样子（编号 + 内容指纹）：同一份文件人改过再存，编号不变、指纹变——预览要跟着重读。"""
    return tuple((int(r["id"]), str(r.get("sha256") or "")) for r in _candidates(rows))


def build(conn, order_id: int, file_id: int, *, priced: bool = True):
    """读出存着的那一份，交回一张只读的 `doc_preview.Preview`（`layout` = 这一份的键）。读不出照实说原因。"""
    from bll import errtext
    from bll.inbox import doc_preview as dp
    from bll.store import blobs

    oid, fid = int(order_id), int(file_id)
    key = key_for(fid)
    if not priced:
        return dp.Preview(False, NO_PRICE, order_id=oid, layout=key, priced=False)
    row = conn.execute("SELECT id, order_id, doc_kind FROM files WHERE id = ?", (fid,)).fetchone()
    if (row is None or row["order_id"] is None or int(row["order_id"]) != oid
            or str(row["doc_kind"] or "") not in KINDS):
        return dp.Preview(False, NOT_HERE, order_id=oid, layout=key)
    path, note = blobs.materialize(conn, {"id": fid})
    if not path or not Path(str(path)).is_file():
        return dp.Preview(False, str(note or NOT_HERE), order_id=oid, layout=key)
    try:
        sheets = dp.read_sheets(path, {}, data={}, values={}, keys={}, priced=True)
        _fill_cached(path, sheets)
    except Exception as exc:  # noqa: BLE001 - 读不出照实说（坏文件、不是真的 xlsx）
        return dp.Preview(False, errtext.said(exc), order_id=oid, layout=key)
    return dp.Preview(True, "", order_id=oid, layout=key, sheets=sheets, path=str(path), priced=True)


def _fill_cached(path, sheets) -> None:
    """公式格里 `eval_formulas` 没认出来的（摆成了空的）：用文件里存着的算好的值补上（口径 4）。"""
    blank = [(s, pos) for s in sheets for pos, cell in s.cells.items() if not cell.text]
    if not blank:
        return
    from openpyxl import load_workbook

    from bll.inbox.doc_preview import _shown  # noqa: PLC2701 - 同预览那一份「数怎么摆」

    try:
        wb = load_workbook(str(path), data_only=True)
    except Exception:  # noqa: BLE001 - 补不上就空着
        return
    by_title = {ws.title: ws for ws in wb.worksheets}
    for sheet, (r0, c0) in blank:
        ws = by_title.get(sheet.title)
        if ws is None:
            continue
        cell = ws.cell(row=r0 + 1, column=c0 + 1)
        if cell.value is not None:
            sheet.cells[(r0, c0)].text = _shown(cell.value, cell.number_format)
