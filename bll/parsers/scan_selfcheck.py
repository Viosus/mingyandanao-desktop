"""识别结果的**确定性自检**：让 AI 抽出来的数字自己过一遍硬约束。

这是用户 2026-08-28 的原话落地：「可否施加硬约束，写一个检查逻辑的 prompt 或者
脚本，让它自己检查错误」。方向是对的，而且我们本来就有现成武器——核对引擎就是
一套确定性校验器，AI 抽出来的数字可以直接喂进去验算。

七类检查（都不调 LLM，纯确定性；参数全在 `config/check_rules.yaml` 与
`config/scan_check.yaml`，改完即生效）：

| 类别 | 抓什么 |
|---|---|
| 格式 | 宽高必须纯数字、数量必须正整数 |
| 量纲 | 尺寸在合理区间；明显偏小的疑似把 cm 当 mm 读了 |
| 算术自洽 | 面积 ≈ 宽×高/1e6、总面积 = 单件×数量（**复用核对引擎的公式**） |
| 唯一性 | 同一张表里玻璃编号不许重复 |
| **合计对账** | Σ明细 vs 表上写的合计——**手绘单最有效的一条** |
| 枚举 | 厚度只能是常见档位 |
| 库内比对 | 编号/配置去库里找，**查无此名 = 高度可疑** |

**能挡什么、挡不住什么**（别对它期望过高）：
- 挡得住：算术错、量纲错、抄漏行、编号重复、编造出库里没有的名字；
- **挡不住「把 1200 抄成 1300」这种自洽的错**——那一行算得平、量纲对、库里也可能
  有这个编号。所以**合计对账那条最关键**（手写单几乎都写总数，抄错单行立刻暴露），
  且逐格人工核对这一步永远省不掉。

产出不是「全部标待核」（那等于没重点，人还得逐项看），而是**把注意力引到最可疑的
行上**：「这 3 行算得平、这 2 行合计对不上、这 1 行编号库里查无此名」。
"""

from __future__ import annotations

import re
import sqlite3

from bll.config import load_check_rules
from bll.store import dbapi
from bll.parsers.scan_table import COLUMN_ZH, ScanRow, ScanTable

#: 兜底口径（config 缺失时用）。数值全放 config，这里只是不让程序崩。
_FALLBACK = {
    "size_min_mm": 100.0,
    "size_max_mm": 6000.0,
    "suspicious_small_mm": 20.0,
    "thickness_options": [5, 6, 8, 10, 12, 15, 19],
    "area_tolerance_m2": 0.01,
    "total_tolerance_m2": 0.05,
}


def _limits() -> dict:
    """自检限值。先读 check_rules.yaml 的 scan 段，缺什么用兜底。"""
    try:
        cfg = (load_check_rules() or {}).get("scan") or {}
    except Exception:  # noqa: BLE001
        cfg = {}
    out = dict(_FALLBACK)
    out.update({k: v for k, v in cfg.items() if v is not None})
    return out


_NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


def selfcheck(table: ScanTable, *, conn: sqlite3.Connection | None = None,
              verbatim: bool = False) -> ScanTable:
    """跑一遍自检，把问题写进每行的 `issues` 与整表的 `issues`。原地改并返回。

    verbatim=True（2026-09-16，格式页吃 Excel 那条路）：值是代码从电子表格逐格读出来的
    原文，不是模型认的。算术 / 量纲 / 编号重复 / 合计对账照跑（表本身写错了照样要人看），
    但**不做库内比对**（「可能读错了」对原文不成立，新单的新配置一律会被标成可疑），
    **编号为空不算问题**（厂里自己开的订单版明细行首列本来就常空）。
    """
    lim = _limits()
    table.issues = []

    for row in table.detail_rows:
        row.issues = []
        _check_format(row, lim)
        _check_dimensions(row, lim)
        _check_arithmetic(row, lim)
        _check_thickness(row, lim)

    _check_unique_glass_no(table, require_no=not verbatim)
    _check_totals(table, lim)
    if conn is not None and not verbatim:
        _check_against_db(table, conn)

    for row in table.detail_rows:
        row.sync_selection()
    return table


# ---------------------------------------------------------------- 格式

def _check_format(row: ScanRow, lim: dict) -> None:
    for key in ("width_mm", "height_mm"):
        text = row.get(key)
        if not text:
            row.issues.append(f"{COLUMN_ZH[key]}没读出来")
        elif not _NUMBER_RE.match(text.replace(",", "")):
            row.issues.append(f"{COLUMN_ZH[key]}「{text}」不是纯数字")

    qty_text = row.get("qty")
    if not qty_text:
        row.issues.append("数量没读出来")
        return
    qty = row.number("qty")
    if qty is None:
        row.issues.append(f"数量「{qty_text}」不是数字")
    elif qty <= 0 or qty != int(qty):
        row.issues.append(f"数量「{qty_text}」不是正整数")


# ---------------------------------------------------------------- 量纲

def _check_dimensions(row: ScanRow, lim: dict) -> None:
    lo = float(lim["size_min_mm"])
    hi = float(lim["size_max_mm"])
    tiny = float(lim["suspicious_small_mm"])

    for key in ("width_mm", "height_mm"):
        value = row.number(key)
        if value is None:
            continue
        name = COLUMN_ZH[key]
        if value < tiny:
            # 手写单上「120」有时是 cm——比「超出范围」更具体的怀疑
            row.issues.append(
                f"{name} {value:g} 太小了，单位可疑（是不是把 cm 当 mm 读了？）")
        elif value < lo:
            row.issues.append(f"{name} {value:g} 小于常见下限 {lo:g}mm")
        elif value > hi:
            row.issues.append(f"{name} {value:g} 超过常见上限 {hi:g}mm")


# ---------------------------------------------------------------- 算术自洽

def _check_arithmetic(row: ScanRow, lim: dict) -> None:
    """面积公式。**与核对引擎同一套口径**（area-formula / qty-reconcile）。"""
    tol = float(lim["area_tolerance_m2"])
    w, h = row.number("width_mm"), row.number("height_mm")
    piece = row.number("piece_area_m2")
    total = row.number("total_area_m2")
    qty = row.number("qty")

    if w is not None and h is not None and piece is not None:
        expect = w * h / 1_000_000.0
        if abs(expect - piece) > max(tol, expect * 0.01):
            row.issues.append(
                f"单件面积对不上：{w:g}×{h:g} 应当是 {expect:.4f} ㎡，"
                f"图上写的是 {piece:g}")

    if piece is not None and qty is not None and total is not None:
        expect = piece * qty
        if abs(expect - total) > max(tol, expect * 0.01):
            row.issues.append(
                f"总面积对不上：{piece:g}×{qty:g} 应当是 {expect:.4f} ㎡，"
                f"图上写的是 {total:g}")

    # 只有宽高与总面积、没有单件面积时也能验
    if (piece is None and w is not None and h is not None
            and qty is not None and total is not None):
        expect = w * h / 1_000_000.0 * qty
        if abs(expect - total) > max(tol, expect * 0.01):
            row.issues.append(
                f"总面积对不上：{w:g}×{h:g}×{qty:g} 应当是 {expect:.4f} ㎡，"
                f"图上写的是 {total:g}")


# ---------------------------------------------------------------- 枚举

def _check_thickness(row: ScanRow, lim: dict) -> None:
    config = row.get("product_config")
    if not config:
        return
    options = [float(x) for x in (lim.get("thickness_options") or [])]
    if not options:
        return
    from bll.pricing.config_match import thickness_sequence

    seq = thickness_sequence(config)
    if not seq:
        return
    # 玻璃层厚度（第一个数）不在常见档位里 → 可疑
    first = seq[0]
    if first not in options and first > 3:
        row.issues.append(
            f"配置里的厚度 {first:g}mm 不在常见档位（"
            f"{'/'.join(str(int(o)) for o in options)}），可能读错了")


# ---------------------------------------------------------------- 唯一性

def _check_unique_glass_no(table: ScanTable, *, require_no: bool = True) -> None:
    seen: dict[str, int] = {}
    for row in table.detail_rows:
        no = row.get("glass_no")
        if not no:
            if require_no:
                row.issues.append("玻璃编号没读出来")
            continue
        if no in seen:
            row.issues.append(f"玻璃编号「{no}」跟第 {seen[no] + 1} 行重复了")
        else:
            seen[no] = row.index


# ---------------------------------------------------------------- 合计对账

def _check_totals(table: ScanTable, lim: dict) -> None:
    """**手绘单最有效的一条**：手写单几乎都写总数，AI 抄错单行立刻暴露。"""
    total_row = table.total_row
    if total_row is None:
        return
    tol = float(lim["total_tolerance_m2"])

    written_area = total_row.number("total_area_m2")
    if written_area is not None:
        got = sum(r.number("total_area_m2") or 0.0 for r in table.detail_rows)
        missing = [r for r in table.detail_rows if r.number("total_area_m2") is None]
        if missing:
            table.issues.append(
                f"有 {len(missing)} 行的总面积没读出来，没法跟合计对账")
        elif abs(got - written_area) > max(tol, written_area * 0.005):
            table.issues.append(
                f"合计面积对不上：明细加起来是 {got:.2f} ㎡，"
                f"图上合计写的是 {written_area:g} ㎡，差 {abs(got - written_area):.2f} ㎡"
                f"——多半是某一行抄错了或漏了一行")

    written_qty = total_row.number("qty")
    if written_qty is not None:
        got_qty = sum(r.number("qty") or 0 for r in table.detail_rows)
        if abs(got_qty - written_qty) > 0.5:
            table.issues.append(
                f"合计数量对不上：明细加起来是 {got_qty:g} 片，"
                f"图上合计写的是 {written_qty:g} 片")


# ---------------------------------------------------------------- 库内比对

def _check_against_db(table: ScanTable, conn: sqlite3.Connection) -> None:
    """抽出来的编号/配置去库里找。**查无此名 = 高度可疑**。

    2026-08-27 那个编造出来的「临清市宏程玻璃有限责任公司」正是这么露馅的：
    库里根本没有这家。不过要分清「新单据本来就有新编号」与「模型编造」——
    所以这里只提示、不当硬错，措辞也说清了是「库里没见过」而不是「错了」。
    """
    try:
        known_configs = {
            str(r[0]).strip() for r in conn.execute(
                "SELECT DISTINCT product_config FROM material_lines"
                " WHERE TRIM(product_config) <> ''")}
    except dbapi.Error:
        return
    if not known_configs:
        return          # 库是空的，比不了

    from bll.pricing.config_match import same_product

    for row in table.detail_rows:
        config = row.get("product_config")
        if not config:
            continue
        if any(same_product(known, config) for known in known_configs):
            continue
        row.issues.append(
            f"配置「{config[:24]}…」库里没见过——可能是新配置，"
            f"也可能是读错了，请对着原件确认" if len(config) > 24 else
            f"配置「{config}」库里没见过——可能是新配置，也可能是读错了，请对着原件确认")


# ---------------------------------------------------------------- 报告

def report_text(table: ScanTable) -> str:
    """自检结论，中文人话。**把注意力引到可疑的行上**。"""
    lines = [table.summary_text()]
    if table.issues:
        lines.append("")
        lines.append("整表：")
        lines.extend(f"  · {t}" for t in table.issues)
    bad = table.problem_rows
    if bad:
        lines.append("")
        lines.append("逐行：")
        for row in bad:
            no = row.get("glass_no") or f"第 {row.index + 1} 行"
            for issue in row.issues:
                lines.append(f"  · {no}：{issue}")
    return "\n".join(lines)
