"""报价读表：读出来的料单 → 报价条目，Excel、PDF / Word / 抄出来的表、核对框那一套同一个口径（2026-12-07 起；
2026-12-16 第四笔 B2 改成只认 `column_map` 读出来的）。

由来
----
2026-12-07 用户：「有人反映报价功能里面有大量条目读不出来的情况」。当时报价自己写了一套按表头认列的读法（一张词表 `HEADS`：
「材料编号 / 规格型号 / 宽（W）」「玻璃编码 / 规格配置 + 厚度」「种类 + 厚度」「产品名称：」写在表头上面……），料单解析器、
核对框读不出的再按它认一遍。2026-12-15 起 Excel 的「哪一列、哪一行是什么」交给模型（`bll/formats/column_map`），12-16 第四笔 B
把 PDF、Word、抄出来的表也接过去（`column_map.read_grids`），报价这套词表就成了第二份判据（铁律 14 第 2 条），B2 换掉：
- **表格**（CSV、网页表格之外的：Word / PDF 上划出来的表、扫描件抄出来的「|」表）交 `column_map.read_grids`（`items_from_grids`）；
  Excel、CSV、网页表格走 `inputs.items_from_sheet`（`column_map.read_material`）；核对框那一套（`box_items`）读出的料单同样经这里。
- 原先按词认的几样，现在由认表 / 认行那两问说：配置分在几列写的（「厚度 | 规格配置」「种类 | 厚度」）模型说哪几列、照什么先后连，
  程序照连（`table_rows._joined_config`，数后面补「mm」）；「产品名称：」写在表头上面、表体里的分组行，合计、小计、落款，
  都是认行那一问说的；价目表那种「尺寸」写着「4米以内」的不是逐片明细，认表那一问不交它。
- 那张词表（`HEADS` / `read_table` / `role_of` / `with_headers`）合同读法 `contract_diff._pieces_from_any_table` 借用到 2026-12-16
  第四笔 B3，那一道量过不出力删了，词表跟着整段删了。

口径（`items_from_material`，2026-12-07 拍板「别退回去的」②，照留）
-----------------------------------------------------------------
- 每一格照抄读出来的料单行，出处是调用方给的（「原件」「扫描件」「图片」）。
- **拼出来的配置**（几列连起来的，`MaterialLine.config_joined`）、**宽写成「1555+1955」挑大的当宽**（梯形、异形的外接矩形；
  原文留在备注里，`MaterialLine.width_text`）、**合并格往下带的配置**（PDF、抄出来的表只有每组第一行有字，`carry`）
  标「程序推」，要人勾（`service.NEEDS_LOOK`）。
- 宽高没写全的那几片照样列上（缺的格空着），说一句是哪几行。
- 表上写着的单价、金额**不用**（价照价目表 / 成本模型算）；没写片数、只写了这一行面积的按面积报（`total_area_m2`）。
- 宽高写在同一格、两个数后面还写着字的（「3890×3270 R≥4000」）那截写进备注（`MaterialLine.size_rest`），加工图号也写进备注
  （「加工图 XX」）；备注、编号、配置里写着的孔、门夹、贴膜、弯弧半径照 `inputs.fill_processes` 认。

纯 bll、零 Qt；问模型只经 `column_map`（会打网，调用方都在后台：报价 job、按订单文件夹报价）。不写库、不写文件。
"""

from __future__ import annotations

import re
from decimal import Decimal

from bll.quote_core.model import QuoteItem, Source
from bll.quote_core.num import D

FROM_TEXT = "原件"
GUESSED = "程序推"

#: 「1555+1955」：一格里用加号连着的几个尺寸
_PLUS_RE = re.compile(r"^\s*\d+(?:\.\d+)?(?:\s*[+＋]\s*\d+(?:\.\d+)?)+\s*$")
_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def _plus_max(text: str) -> Decimal | None:
    """「1555+1955」里大的那个；不是这种写法回 None。"""
    if not text or not _PLUS_RE.match(text):
        return None
    nums = [x for x in (D(n) for n in _NUM_RE.findall(text)) if x is not None]
    return max(nums) if nums else None


def _rows_text(rows: list, cap: int = 8) -> str:
    """「第 3、5 行」/「第 3、5、…、20 等 12 行」。"""
    shown = "、".join(str(r) for r in rows[:cap])
    return f"第 {shown} 等 {len(rows)} 行" if len(rows) > cap else f"第 {shown} 行"


def items_from_material(ml, *, name: str, key_prefix: str = "S", source_kind: str = "sheet",
                        status: str = FROM_TEXT, prefer_given_area: bool = False, carry: bool = False,
                        start: int = 0) -> tuple[list[QuoteItem], list[str]]:
    """读出来的料单（`MaterialList`）→ (条目, 要人看的那几句)。口径见文件头。
    `prefer_given_area`：area_first 口径（老算法）原件写了单片面积就用原件的；`carry`：配置那一格空着、上一行写着的往下带、
    标「程序推」（打成 PDF、抄出来的表合并格只有第一行有字；Excel 的合并区 `column_map` 已经照合并区读了，不带）；
    `start`：键从第几号往后接（一个框里几份料单）。"""
    from bll.quote.inputs import fill_processes, process_text

    items: list[QuoteItem] = []
    problems: list[str] = []
    for sheet in (ml.sheets if ml is not None else []):
        last_cfg = ""
        no_size: list[int] = []
        for ln in sheet.lines:
            n = start + len(items) + 1
            where = (f"「{name}」{sheet.sheet_name} 第 {ln.seq} 行" if ln.seq and sheet.sheet_name
                     else f"「{name}」第 {n} 行")
            st: dict[str, str] = {}
            notes: list[str] = []
            w, h = D(ln.width_mm), D(ln.height_mm)
            for side, text in (("宽", ln.width_text), ("高", ln.height_text)):
                got = _plus_max(text)
                if got is None:
                    continue
                if side == "宽" and w is None:
                    w, st["width"] = got, GUESSED
                elif side == "高" and h is None:
                    h, st["height"] = got, GUESSED
                notes.append(f"{side} {text}")
            cfg = str(ln.product_config or "").strip()
            carried = carry and not cfg and bool(last_cfg) and (w is not None or h is not None)
            if cfg:
                last_cfg = cfg
            config = cfg or (last_cfg if carried else "")
            qty = ln.qty if isinstance(ln.qty, int) and ln.qty > 0 else None
            piece, total = D(ln.piece_area_m2), D(ln.total_area_m2)
            use_total = qty is None and total is not None and total > 0
            use_given = (not use_total and piece is not None and piece > 0
                         and (prefer_given_area or w is None or h is None))
            for field_name, present in (("glass_no", bool(str(ln.glass_no or "").strip())), ("config", bool(config)),
                                        ("width", w is not None), ("height", h is not None), ("qty", qty is not None),
                                        ("area", use_total or use_given)):
                if present:
                    st.setdefault(field_name, status)
            if config and (carried or ln.config_joined):
                st["config"] = GUESSED
            remark = [*notes, str(ln.size_rest or "").strip(), str(ln.remark or "").strip()]
            if str(ln.drawing_no or "").strip():
                remark.append(f"加工图 {str(ln.drawing_no).strip()}")
            item = QuoteItem(
                key=f"{key_prefix}{n}", glass_no=str(ln.glass_no or "").strip(), config=config, width_mm=w,
                height_mm=h, qty=qty, piece_area_m2=piece if use_given else None,
                total_area_m2=total if use_total else None, remark="；".join(x for x in remark if x),
                source=Source(source_kind, f"{name}#{key_prefix}{n}", where), status=st)
            items.append(fill_processes(item, process_text(item)))
            if w is None or h is None:
                no_size.append(ln.seq or n)
        if no_size:
            problems.append(f"「{name}」{sheet.sheet_name + ' ' if sheet.sheet_name else ''}{_rows_text(no_size)}没读出尺寸")
    return items, problems


def items_from_grids(grids, *, name: str, key_prefix: str = "G", source_kind: str = "sheet",
                     status: str = FROM_TEXT) -> tuple[list[QuoteItem], list[str]]:
    """几张表（[(表名, 格子)] 或 `table_read.read_grids` 那种四元组：Word / PDF 上划出来的表、抄出来的表）→ (条目, 要人看的那几句)。
    交 `column_map.read_grids` 认表、认行（没写全宽高的也收），读出来的照 `items_from_material` 换成条目；合并格往下带。
    一张都没认成逐片的回 ([], [没问成模型的原因]) 或 ([], [])。"""
    from bll.check.box_content import _unique, usable_grids  # noqa: PLC2701 - 表名各不相同、空行不要，同核对框
    from bll.formats import column_map

    named = _unique(usable_grids([(t[0], t[1]) if isinstance(t, (tuple, list)) and len(t) >= 2 else ("", t)
                                  for t in grids or []]))
    if not named:
        return [], []
    got = column_map.read_grids(name, named, with_unsized=True)
    if got.ml is None:
        return [], ([f"「{name}」：{got.told.rstrip('。')}。"] if got.told else [])
    items, problems = items_from_material(got.ml, name=name, key_prefix=key_prefix, source_kind=source_kind,
                                          status=status, carry=True)
    if not items:
        return [], []
    said = [f"「{name}」：{w}" for w in got.ml.warnings or []]
    if got.problem:
        said.append(f"「{name}」：{got.problem.rstrip('。')}。")
    return items, said + problems
