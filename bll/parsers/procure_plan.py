"""《非集采材料批次采购计划表》解析器（五局装饰发给中融的订单包「…表头.xls」，2026-12）。

一个订单包的四件套：批次采购计划表（表头）+ 玻璃提料单（xls/pdf）+ 玻璃加工图（dwg/pdf）+ plot.log。
本模块读表头。中建五局装饰幕墙有限公司「材料招标管理表格 · 非集采材料批次采购计划表」的版式
（案例1-五局-正奇未来城 37 个订单包逐格实测）：
- 表名行 + 「表格编号」标签（值在它**下面一格**，形如 ZQWL-BLT-101）；
- 「项目名称：」「送货地址：」「供应商：」标签行：值在同标签行右侧；
  「送货地址」行上还带着收货人（有「收货人:」前缀，或直接跟人名，如「…项目部    文敬  」）与 11 位电话；
  「供应商」行上带「联系人：」「联系电话：」；
- 明细表头行：材料名称/规格型号(mm)/单位/总需用量/累计供货量/本次计划量/单价/金额/
  材料加工及技术参数要求/计划到货时间/备注/使用位置——**列位置按表头文字动态定位**（同 xls_material 口径）；
- 明细只有一行「玻璃 / 详见提料单ZQWL-BLT-xxx」；「计划到货时间」是 Excel 日期序列（46157 → 2026-05-15）；
- 其余行是审批占位（项目生产技术员/项目商务经理/项目经理）与说明文字。

铁律 3：读不出就留空（"" / None），不编数；识别不了的行如实跳过。
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, Field

from bll.numfmt import cell_text

_PHONE_RE = re.compile(r"1\d{10}")
_SERIAL_MIN, _SERIAL_MAX = 40000, 60000  # Excel 日期序列的合理区间（1900 年制）


class ProcurePlan(BaseModel):
    """批次采购计划表一张表读出的内容（zr 接单侧用，尚未入契约名册）。"""

    source_file: str = ""
    form_no: str = ""                    # 表格编号（ZQWL-BLT-101）
    project_name: str = ""               # 项目名称
    delivery_address: str = ""           # 送货地址
    receiver: str = ""                   # 收货人
    receiver_phone: str = ""             # 收货人电话
    supplier: str = ""                   # 供应商
    supplier_contact: str = ""           # 供应商联系人
    supplier_phone: str = ""             # 供应商联系电话
    material_name: str = ""              # 材料名称（明细行）
    spec_text: str = ""                  # 规格型号（明细行，通常「详见提料单ZQWL-BLT-xxx」）
    total_demand: float | None = None    # 总需用量
    cum_supplied: float | None = None    # 累计供货量
    plan_qty: float | None = None        # 本次计划量
    unit_price: float | None = None      # 单价
    amount: float | None = None          # 金额
    requirements: str = ""               # 材料加工及技术参数要求
    arrival_date: str = ""               # 计划到货时间，ISO YYYY-MM-DD；读不出留空
    note: str = ""                       # 备注
    usage_position: str = ""             # 使用位置（如「1A栋」）
    warnings: list[str] = Field(default_factory=list)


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
    """xls（xlrd）与 xlsx（openpyxl）的同一副面孔：按行列取文本 / 数字。"""

    nrows: int
    ncols: int

    def text(self, r: int, c: int) -> str: ...  # pragma: no cover
    def num(self, r: int, c: int) -> float | None: ...  # pragma: no cover


class _XlrdSheet(_Sheet):
    def __init__(self, sheet) -> None:
        self._s = sheet
        self.nrows, self.ncols = sheet.nrows, sheet.ncols

    def text(self, r: int, c: int) -> str:
        if c >= self.ncols or r >= self.nrows:
            return ""
        cell = self._s.cell(r, c)
        if cell.ctype == 1:  # XL_CELL_TEXT
            return str(cell.value).strip()
        if cell.ctype == 2:  # XL_CELL_NUMBER
            return cell_text(float(cell.value))
        return ""

    def num(self, r: int, c: int) -> float | None:
        if c >= self.ncols or r >= self.nrows:
            return None
        cell = self._s.cell(r, c)
        # 2 = XL_CELL_NUMBER，3 = XL_CELL_DATE（计划到货时间在真表头里是日期格，值仍是序列浮点）
        if cell.ctype in (2, 3):
            return float(cell.value)
        return None


class _OpenpyxlSheet(_Sheet):
    def __init__(self, ws) -> None:
        self._s = ws
        self.nrows = ws.max_row or 0
        self.ncols = ws.max_column or 0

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
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, datetime):
            return float((v - datetime(1899, 12, 30)).days)  # 日期格 → Excel 序列（整天）
        return None

    def _val(self, r: int, c: int) -> Any:
        if c >= self.ncols or r >= self.nrows:
            return None
        try:
            return self._s.cell(r + 1, c + 1).value
        except Exception:  # noqa: BLE001 - 越界读不到就当没有
            return None


def _open(path: str) -> tuple[list[tuple[str, _Sheet]], Callable[[], None]]:
    p = Path(path)
    if p.suffix.lower() == ".xls":
        import xlrd

        wb = xlrd.open_workbook(str(p))
        sheets = [(str(s.name), _XlrdSheet(s)) for s in wb.sheets()]
        return sheets, lambda: None
    from openpyxl import load_workbook

    wb = load_workbook(str(p), data_only=True, read_only=True)
    return [(str(ws.title), _OpenpyxlSheet(ws)) for ws in wb.worksheets], wb.close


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


def parse_procure_plan(path: str) -> ProcurePlan:
    """读一份《批次材料采购计划表》（.xls/.xlsx）。找不到表头时返回 warnings 里有说明的空表。"""
    result = ProcurePlan(source_file=str(Path(path).name))
    sheets, close = _open(path)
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

        for r in range(min(target.nrows, 60)):
            row = _row_text(target, r)
            if "表格编号" in row:
                label_c = next((c for c in range(target.ncols) if "表格编号" in target.text(r, c)), None)
                if label_c is not None:
                    below = target.text(r + 1, label_c)
                    if below.startswith("ZQWL"):
                        result.form_no = below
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
                        # 没写「收货人」的，人名直接跟在地址后面（「…项目部    文敬」）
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
            result.spec_text = target.text(data_row, cols["spec_text"])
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
            result.warnings.append("没读到表格编号（ZQWL-…）。")
        if not result.arrival_date:
            result.warnings.append("没读到计划到货时间。")
        return result
    finally:
        close()
