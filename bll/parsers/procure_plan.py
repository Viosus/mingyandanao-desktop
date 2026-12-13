"""《批次材料采购计划表》解析器（总包随订单包发来的「…表头.xls」，2026-12）。

一个订单包的四件套：批次采购计划表（表头）+ 玻璃提料单（xls/pdf）+ 玻璃加工图（dwg/pdf）+ plot.log。
本模块读表头。版式照 2026-12 中融驻场时拿到的一家总包「材料招标管理表格 · 非集采材料批次采购计划表」
37 个订单包逐格实测（样本在 `docs/案例1-五局-正奇未来城/`）：
- 表名行 + 「表格编号」标签（值在它**下面一格**）；
- 「项目名称：」「送货地址：」「供应商：」标签行：值在同标签行右侧；
  「送货地址」行上还带着收货人（有「收货人:」前缀，或直接跟人名）与 11 位电话；
  「供应商」行上带「联系人：」「联系电话：」；
- 明细表头行：材料名称/规格型号(mm)/单位/总需用量/累计供货量/本次计划量/单价/金额/
  材料加工及技术参数要求/计划到货时间/备注/使用位置——**列位置按表头文字动态定位**（同 xls_material 口径）；
- 明细只有一行「玻璃 / 详见提料单…」；「计划到货时间」是 Excel 日期格（序列 46157 → 2026-05-15）；
- 其余行是审批占位（项目生产技术员/项目商务经理/项目经理）与说明文字。

铁律 3：读不出就留空（"" / None），不编数；识别不了的行如实跳过。

2026-12-12 细化（用户拍板「细化中融那一笔」）：
- **表格编号不认哪一家的前缀**：原先只收以那个项目的编号前缀开头的值（写死在代码里，别的项目一个都认不出）；
  现在「表格编号」下面那一格写着带字母或数字的就是它，写的是一句话（补单表头写「破损补单」）照旧不算编号、说一句写的是什么。
- **按内容开表，不看后缀**（`_open(path, fmt)`）：云端取回来的文件按对象键命名、可能没有后缀，原先按后缀挑 xlrd / openpyxl，
  没后缀的 xls 交给 openpyxl 当场打不开，判档跟着认不出、落到料单那条路上。openpyxl 也按后缀拦，交给它一个文件对象。
- **xlsx 一行只读一遍**（`_OpenpyxlSheet`）：只读模式下 `ws.cell()` 每取一格都从表头重新解析到那一行，
  判档（每一份 xlsx 导入都要看一眼表头）一份 6 张 2000 行的表要 5 秒多，一张 300 行的提料单要读 96 秒；
  现在顺着往下读、读过的行记着，用到第几行读到第几行。
- pydantic 字段写 `Optional` / `List`（Win7 那套 Python 3.8 上不靠 eval_type_backport 也认得）。
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, List, Optional

from pydantic import BaseModel, Field

from bll.numfmt import cell_text

_PHONE_RE = re.compile(r"1\d{10}")
_SERIAL_MIN, _SERIAL_MAX = 40000, 60000  # Excel 日期序列的合理区间（1900 年制）
#: 「表格编号」那一格写的算不算编号：带字母或数字
_CODE_CHAR_RE = re.compile(r"[0-9A-Za-z]")


class ProcurePlan(BaseModel):
    """批次采购计划表一张表读出的内容（尚未入契约名册）。"""

    source_file: str = ""
    form_no: str = ""                    # 表格编号
    project_name: str = ""               # 项目名称
    delivery_address: str = ""           # 送货地址
    receiver: str = ""                   # 收货人
    receiver_phone: str = ""             # 收货人电话
    supplier: str = ""                   # 供应商
    supplier_contact: str = ""           # 供应商联系人
    supplier_phone: str = ""             # 供应商联系电话
    material_name: str = ""              # 材料名称（明细行）
    spec_text: str = ""                  # 规格型号（明细行，通常「详见提料单…」）
    total_demand: Optional[float] = None    # 总需用量
    cum_supplied: Optional[float] = None    # 累计供货量
    plan_qty: Optional[float] = None        # 本次计划量
    unit_price: Optional[float] = None      # 单价
    amount: Optional[float] = None          # 金额
    requirements: str = ""               # 材料加工及技术参数要求
    arrival_date: str = ""               # 计划到货时间，ISO YYYY-MM-DD；读不出留空
    note: str = ""                       # 备注
    usage_position: str = ""             # 使用位置（如「1A栋」）
    warnings: List[str] = Field(default_factory=list)


#: 表头关键词 -> 逻辑列名（按「包含」匹配，表头文字先去空白；同 xls_material 口径）
_HEADER_KEYS = [
    ("材料名称", "material_name"),
    ("规格型号", "spec_text"),
    ("单位", "unit"),
    ("总需用量", "total_demand"),
    ("累计供货量", "cum_supplied"),
    ("本次计划量", "plan_qty"),
    ("单价", "unit_price"),
    ("金额", "amount"),
    ("材料加工及技术参数要求", "requirements"),
    ("计划到货时间", "arrival"),
    ("备注", "note"),
    ("使用位置", "usage_position"),
]


class _Sheet:
    """xls（xlrd）与 xlsx（openpyxl）的同一副面孔：按行列取文本 / 数字。

    列号给 None（表头里没有这一列）、越界：文本回空串、数字回 None（2026-12-12：原先 None 当场抛 TypeError，
    少一列「加工图」「备注」的提料单整份读不出）。"""

    nrows: int
    ncols: int

    def text(self, r: int, c: int) -> str: ...  # pragma: no cover
    def num(self, r: int, c: int) -> float | None: ...  # pragma: no cover


class _XlrdSheet(_Sheet):
    def __init__(self, sheet) -> None:
        self._s = sheet
        self.nrows, self.ncols = sheet.nrows, sheet.ncols

    def text(self, r: int, c: int) -> str:
        if c is None or r < 0 or c < 0 or c >= self.ncols or r >= self.nrows:
            return ""
        cell = self._s.cell(r, c)
        if cell.ctype == 1:  # XL_CELL_TEXT
            return str(cell.value).strip()
        if cell.ctype == 2:  # XL_CELL_NUMBER
            return cell_text(float(cell.value))
        return ""

    def num(self, r: int, c: int) -> float | None:
        if c is None or r < 0 or c < 0 or c >= self.ncols or r >= self.nrows:
            return None
        cell = self._s.cell(r, c)
        # 2 = XL_CELL_NUMBER，3 = XL_CELL_DATE（计划到货时间在真表头里是日期格，值仍是序列浮点）
        if cell.ctype in (2, 3):
            return float(cell.value)
        return None


class _OpenpyxlSheet(_Sheet):
    """openpyxl 只读模式下的一张表。**顺着往下读、读过的行记着**（见文件头）：用到第几行读到第几行，
    判档只看前十几行就只读前十几行。表上没写尺寸（`max_row` 读不出）的整张读完再数。"""

    def __init__(self, ws) -> None:
        self._rows: list = []
        self._gen = ws.iter_rows(values_only=True)
        self.nrows = ws.max_row or 0
        self.ncols = ws.max_column or 0
        if not self.nrows or not self.ncols:
            self._fill(None)
            self.nrows = len(self._rows)
            self.ncols = max((len(row) for row in self._rows), default=0)

    def _fill(self, upto: int | None) -> None:
        """读到第 `upto` 行（从 0 数，含）为止；None = 读完。"""
        while self._gen is not None and (upto is None or len(self._rows) <= upto):
            try:
                self._rows.append(next(self._gen))
            except StopIteration:
                self.release()

    def release(self) -> None:
        """不再往下读：放掉读表的那一路（关工作簿之前调，别让读到一半的那一路攥着文件）。"""
        gen, self._gen = self._gen, None
        if gen is not None:
            gen.close()

    def text(self, r: int, c: int) -> str:
        v = self._val(r, c)
        if v is None:
            return ""
        if isinstance(v, str):
            return v.strip()
        if isinstance(v, (int, float)):
            return cell_text(float(v))
        if isinstance(v, datetime):
            return v.strftime("%Y-%m-%d")
        return str(v).strip()

    def num(self, r: int, c: int) -> float | None:
        v = self._val(r, c)
        if isinstance(v, bool):
            return None
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, datetime):
            return float((v - datetime(1899, 12, 30)).days)  # 日期格 → Excel 序列（整天）
        return None

    def _val(self, r: int, c: int) -> Any:
        if c is None or r < 0 or c < 0 or c >= self.ncols or r >= self.nrows:
            return None
        self._fill(r)
        if r >= len(self._rows):
            return None
        row = self._rows[r] or ()
        return row[c] if c < len(row) else None


def _book_format(p: Path, fmt: str = "") -> str:
    """xls 还是 xlsx：调用方按内容判过的（`fmt`）照用，没给就看魔数（`formats.sniff.sheet_format`），
    再判不出才看后缀。"""
    if fmt in ("xls", "xlsx"):
        return fmt
    from bll.formats.sniff import sheet_format

    got = sheet_format(p)
    if got in ("xls", "xlsx"):
        return got
    return "xls" if p.suffix.lower() == ".xls" else "xlsx"


def _open(path: str, fmt: str = "") -> tuple[list[tuple[str, _Sheet]], Callable[[], None]]:
    """打开一份表：回 ([(表名, 表)…], 关的那一下)。**按内容挑读法**（见文件头）；打不开照抛，调用方说原因。"""
    p = Path(path)
    if _book_format(p, fmt) == "xls":
        import xlrd

        wb = xlrd.open_workbook(str(p))
        sheets = [(str(s.name), _XlrdSheet(s)) for s in wb.sheets()]
        return sheets, lambda: None
    from openpyxl import load_workbook

    fh = p.open("rb")
    try:
        wb = load_workbook(fh, data_only=True, read_only=True)
        sheets = [(str(ws.title), _OpenpyxlSheet(ws)) for ws in wb.worksheets]
    except Exception:
        fh.close()
        raise

    def close() -> None:
        try:
            for _name, sheet in sheets:
                sheet.release()
            wb.close()
        finally:
            fh.close()

    return sheets, close


def _row_text(sheet: _Sheet, r: int) -> str:
    return " ".join(sheet.text(r, c) for c in range(sheet.ncols))


def _serial_to_iso(value: float) -> str:
    """Excel 日期序列 → ISO 日期；不在合理区间返回空串（不猜）。"""
    if not (_SERIAL_MIN < value < _SERIAL_MAX):
        return ""
    try:
        return (datetime(1899, 12, 30) + timedelta(days=value)).date().isoformat()
    except Exception:  # noqa: BLE001 - 转不动就留空
        return ""


def _split_phone(tail: str) -> tuple[str, str]:
    """一段文字里的 11 位手机号与它前面的名字：回 (名字, 手机号)；没有手机号回 ("", "")。"""
    m = _PHONE_RE.search(tail)
    if m is None:
        return "", ""
    head = tail[: m.start()]
    if "收货人" in head:
        head = head.split("收货人", 1)[1].lstrip(":： ")
    head = re.split(r"联系电话", head, maxsplit=1)[0]
    head = re.sub(r"[:：]\s*$", "", head).strip()
    name = head.split()[-1] if head.split() else ""
    return name, m.group(0)


def _find_header(sheet: _Sheet) -> tuple[int, dict[str, int]] | None:
    """定位明细表头行并按文字建 逻辑列名->列号 映射；找不到返回 None。"""
    for r in range(min(sheet.nrows, 15)):
        texts = {c: re.sub(r"\s+", "", sheet.text(r, c)) for c in range(sheet.ncols)}
        joined = "".join(texts.values())
        if "材料名称" not in joined or "规格型号" not in joined:
            continue
        cols: dict[str, int] = {}
        for c, t in texts.items():
            if not t:
                continue
            for key, name in _HEADER_KEYS:
                if key in t and name not in cols:
                    cols[name] = c
                    break
        if "material_name" in cols and "usage_position" in cols:
            return r, cols
    return None


def parse_procure_plan(path: str, fmt: str = "") -> ProcurePlan:
    """读一份《批次材料采购计划表》（.xls/.xlsx，按内容认；`fmt` = 调用方判过的 xls / xlsx）。
    找不到表头时返回 warnings 里有说明的空表。"""
    result = ProcurePlan(source_file=str(Path(path).name))
    sheets, close = _open(path, fmt)
    try:
        target: _Sheet | None = None
        header_row: int | None = None
        cols: dict[str, int] = {}
        for name, sheet in sheets:
            found = _find_header(sheet)
            if found is not None:
                target, (header_row, cols) = sheet, found
                break
        if target is None:
            result.warnings.append("没找到《批次材料采购计划表》表头（材料名称/规格型号/使用位置）。")
            return result

        form_cell = ""
        for r in range(min(target.nrows, 60)):
            row = _row_text(target, r)
            if "表格编号" in row and not result.form_no:
                label_c = next((c for c in range(target.ncols) if "表格编号" in target.text(r, c)), None)
                if label_c is not None:
                    below = target.text(r + 1, label_c)
                    if below and "表格编号" not in below:
                        if _CODE_CHAR_RE.search(below):
                            result.form_no = below
                        else:
                            form_cell = below
            if "项目名称" in row:
                m = re.search(r"项目名称[:：]\s*(.*)", row)
                if m:
                    result.project_name = m.group(1).strip()
            if "送货地址" in row:
                m = re.search(r"送货地址[:：]\s*(.*)", row)
                if m:
                    tail = m.group(1).strip()
                    name, num = _split_phone(tail)
                    result.receiver_phone, result.receiver = num, name
                    addr = _PHONE_RE.sub("", tail)
                    if "收货人" in addr:
                        addr = addr.split("收货人", 1)[0]
                    elif name and addr.rstrip().endswith(name):
                        # 没写「收货人」的，人名直接跟在地址后面（「…项目部    某某」）
                        addr = addr.rstrip()[: -len(name)]
                    addr = re.sub(r"[:：]\s*$", "", addr).strip()
                    result.delivery_address = addr
            if "供应商" in row and "联系人" in row:
                m = re.search(r"供应商[:：]\s*(.*?)\s*联系人", row)
                if m:
                    result.supplier = m.group(1).strip()
                mc = re.search(r"联系人[:：]\s*(.*)", row)
                if mc:
                    name, num = _split_phone(mc.group(1))
                    head = re.split(r"联系电话", mc.group(1), maxsplit=1)[0].strip()
                    result.supplier_contact = name or head
                    result.supplier_phone = num

        data_row = None
        for r in range(header_row + 1, min(target.nrows, header_row + 8)):
            if target.text(r, cols["material_name"]):
                data_row = r
                break
        if data_row is not None:
            result.material_name = target.text(data_row, cols["material_name"])
            result.spec_text = target.text(data_row, cols["spec_text"]) if "spec_text" in cols else ""
            for key in ("total_demand", "cum_supplied", "plan_qty", "unit_price", "amount"):
                if key in cols:
                    setattr(result, key, target.num(data_row, cols[key]))
            if "requirements" in cols:
                result.requirements = target.text(data_row, cols["requirements"])
            if "arrival" in cols:
                v = target.num(data_row, cols["arrival"])
                result.arrival_date = _serial_to_iso(v) if v is not None else ""
            if "note" in cols:
                result.note = target.text(data_row, cols["note"])
            if "usage_position" in cols:
                result.usage_position = target.text(data_row, cols["usage_position"])
        else:
            result.warnings.append("表头下面没读到明细行。")

        if not result.form_no:
            result.warnings.append(f"「表格编号」那一格写的是「{form_cell}」，不是编号。" if form_cell
                                   else "没读到表格编号。")
        if not result.arrival_date:
            result.warnings.append("没读到计划到货时间。")
        return result
    finally:
        close()
