"""识别结果的**确定性自检**：让 AI 抽出来的数字自己过一遍硬约束。

这是用户 2026-08-28 的原话落地：「可否施加硬约束，写一个检查逻辑的 prompt 或者
脚本，让它自己检查错误」。方向是对的，而且我们本来就有现成武器——核对引擎就是
一套确定性校验器，AI 抽出来的数字可以直接喂进去验算。

七类检查（都不调 LLM，纯确定性；参数在 `config/check_rules.yaml` 的 `scan` 段与
`rules.area-formula` 段，改完即生效；代码里另有同值缺省，升级上来的机器读不到新增的键也照查。
合计对账那条的相对容差原先是 `_check_totals` 里写死的 0.5%，2026-10-14 挪进 `scan.total_relative_tol`）：

| 类别 | 抓什么 |
|---|---|
| 格式 | 宽高必须纯数字、数量必须正整数 |
| 量纲 | 尺寸在合理区间；明显偏小的疑似把 cm 当 mm 读了 |
| 算术自洽 | 面积 ≈ 宽×高/1e6、总面积 = 单件×数量（判据与核对规则 area-formula 是同一句 `rules.area_off`） |
| 唯一性 | 同一张表里玻璃编号不许重复 |
| **合计对账** | Σ明细 vs 表上写的合计——**手绘单最有效的一条** |
| 枚举 | 厚度只能是常见档位 |
| 库内比对 | 编号/配置去库里找，**查无此名 = 高度可疑** |

**算术自洽的容差分两条路**（2026-10-04 卡顿与瘦身第五波，审计 F11-7）：
- **Excel 逐格读出来的行**（`verbatim=True`，`sheet_scan` 那条路）：有单件面积的行用核对规则 area-formula
  **自己的**容差（单件 `material_piece_tol` 0.001㎡、行总面积 `line_total_tol` 0.01㎡）。这些行没问题就
  默认勾上、可以直接存成本单料单或导出，存进去之后核对页就拿这两个数判它——自检放过的，核对页不该再报错误。
  原先这里写着「复用核对引擎的公式」，实际是自己另写的一份、容差 max(0.01㎡, 1%)：4㎡ 的一片宽松
  40 倍，2000×2000 写成 4.03 照样默认勾上、存进去、核对页再报「单件面积与宽×高不符」。
  真样本（samples / 规则用 下 15 份表）实测：Excel 那条路每一行都在 0.001 / 0.01 以内，收紧不多报一行。
- **视觉识别与手写的行**（`verbatim=False`）：仍是 max(`area_tolerance_m2`, 算出来的数 × `area_relative_tol`)。
  手写单的面积常常只写两位小数（1234×1234 写成 1.52），按 0.001 判会把大半行都标出来；这条路的行本来
  就不默认勾、要人逐格核。那个 1% 原先写死在代码里，现在是 `scan.area_relative_tol`（铁律 4）。
- **没有单件面积、拿 宽×高×数量 去核行总面积的那一句，核对规则里没有**（规则要单件面积那一格；厂里的
  订单版式、ERPF 自己导出的订单都只有「平方米」= 行总面积）。视觉那条路照上面取容差；Excel 那条路取
  `line_total_tol + 数量 × material_piece_tol`——**规则有单件那一格时最多能放过的差**：单件差 0.001 以内、
  行总面积差 0.01 以内，合起来 宽×高×数量 与行总面积最多差这么多；反过来差在这以内，就总找得到一个单件
  面积让规则放过。2026-10-04 复核指出第一版这里只用 `line_total_tol` 一格，比规则还严：客户料单按 3 位
  小数写单件（1234×1234 写 1.523、50 片、行总面积 76.15），规则放过；ERPF 从它导出的订单读回来，
  宽×高×数量 = 76.1378，差 0.0122 被标成「总面积对不上」、勾不上、转不出去。

**Excel 那条路收紧的代价，写在明处**（2026-10-04 复核要求）：算不平的行会被标出来、不默认勾上，而格式页
不许勾有问题的行（`format_activity._on_cell_edited`「先改好，自检过了才放行」），格式页走料单表的那几条
出口（转 PDF / Word / DXF 编号图、按版式摆表、存为本单料单）又只拿勾上的行——所以这种行**转不出去、
也存不进料单**，除非人把那一格改对。典型是单件面积只写两位小数的 Excel 料单（任务单口径，1234×1234 写
1.52）：原先按 1% 放过、默认勾上，现在每一行都会被标出来。这是有意的——它存进去，核对页同样报「单件面积
与宽×高不符」。真样本 15 份 0 行受影响。要不要让 Excel 那条路有问题的行也能勾上、带着提示转出去，是
format_activity 那边的事，等用户拍板。

数字一律按 `bll/numfmt.parse_num` 读（与存成料单的 `to_order`、转 DXF 编号图的 `ScanRow.number` 同一份判据：
「6，451」「6451．5」三条出口读出来一样），说给人听的数照原样写全（`numfmt.cell_text`），不再用 `%g`——
它只留 6 位有效数字，1197.919 会被说成 1197.92。`ScanRow.number` 是 2026-10-04 合并那一笔才换过来的：
在那之前它不认全角小数点，这里另有一道「两种读法要读得一样」的判断（`_readers_agree`）挡着，换过来之后恒同、删了。

**能挡什么、挡不住什么**（别对它期望过高）：
- 挡得住：算术错、量纲错、抄漏行、编号重复、编造出库里没有的名字；
- **挡不住「把 1200 抄成 1300」这种自洽的错**——那一行算得平、量纲对、库里也可能
  有这个编号。所以**合计对账那条最关键**（手写单几乎都写总数，抄错单行立刻暴露），
  且逐格人工核对这一步永远省不掉。

产出不是「全部标待核」（那等于没重点，人还得逐项看），而是**把注意力引到最可疑的
行上**：「这 3 行算得平、这 2 行合计对不上、这 1 行编号库里查无此名」。

2026-10-15 用户：界面上不留提醒（铁律 12 延伸）——问题那几句只说查出了什么，后面挂的猜测与叫人做事的
半句（「是不是把 cm 当 mm 读了？」「可能读错了」「多半是某一行抄错了或漏了一行」「请对着原件确认」）删了；
判据一条没动。
"""

from __future__ import annotations

import re
import sqlite3

from bll.check.rules import area_formula_params, area_off
from bll.config import load_check_rules
from bll.numfmt import cell_text, clean_text, fmt_num, parse_num
from bll.parsers.format_sheet import box_of
from bll.store import dbapi
from bll.parsers.scan_table import COLUMN_ZH, ScanRow, ScanTable

#: 兜底口径（config 缺失时用）。数值全放 config，这里只是不让程序崩。
#: **与 config/check_rules.example.yaml 的 scan 段逐个同值**（`area_relative_tol` 2026-10-04 才加进模板，
#: 装过老版本的机器上那份 check_rules.yaml 没有它，照这里的缺省查）。
_FALLBACK = {
    "size_min_mm": 100.0,
    "size_max_mm": 6000.0,
    "suspicious_small_mm": 20.0,
    "thickness_options": [5, 6, 8, 10, 12, 15, 19],
    "area_tolerance_m2": 0.01,
    "area_relative_tol": 0.01,
    "total_tolerance_m2": 0.05,
    "total_relative_tol": 0.005,
}


def _limits(cfg: dict | None = None) -> dict:
    """自检限值。先读 check_rules.yaml 的 scan 段，缺什么用兜底；顺带带上 area-formula 的容差。"""
    if cfg is None:
        try:
            cfg = load_check_rules() or {}
        except Exception:  # noqa: BLE001
            cfg = {}
    if not isinstance(cfg, dict):       # 整份写坏了（顶层是列表这类）：按兜底查，不让自检抛异常
        cfg = {}
    section = cfg.get("scan")
    if not isinstance(section, dict):
        section = {}
    out = dict(_FALLBACK)
    out.update({k: v for k, v in section.items() if v is not None})
    out["area_formula"] = area_formula_params(cfg)
    return out


def _float(lim: dict, key: str) -> float:
    """限值读成数；配置里写坏了（不是数）就用兜底，不让自检整个抛异常。"""
    got = parse_num(lim.get(key))
    if got is None:
        got = parse_num(_FALLBACK.get(key))
    return float(got or 0.0)


def _area_tolerances(lim: dict, verbatim: bool) -> tuple[float, float, float]:
    """(单件面积容差, 行总面积容差, 相对容差)。两条路的分法见文件头「算术自洽的容差分两条路」。"""
    if verbatim:
        af = lim.get("area_formula") or area_formula_params()
        return float(af["material_piece_tol"]), float(af["line_total_tol"]), 0.0
    tol = _float(lim, "area_tolerance_m2")
    return tol, tol, _float(lim, "area_relative_tol")


def _n(row: ScanRow, key: str) -> float | None:
    """这一格读成数——与存成料单的 `to_order` 同一份判据（`numfmt.parse_num`）。"""
    return parse_num(row.get(key))


_NUMBER_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


def selfcheck(table: ScanTable, *, conn: sqlite3.Connection | None = None,
              verbatim: bool = False) -> ScanTable:
    """跑一遍自检，把问题写进每行的 `issues` 与整表的 `issues`。原地改并返回。

    verbatim=True（2026-09-16，格式页吃 Excel 那条路）：值是代码从电子表格逐格读出来的
    原文，不是模型认的。算术 / 量纲 / 编号重复 / 合计对账照跑（表本身写错了照样要人看），
    但**不做库内比对**（「可能读错了」对原文不成立，新单的新配置一律会被标成可疑），
    **编号为空不算问题**（厂里自己开的订单版明细行首列本来就常空）。
    2026-10-04 起面积算术也分两条路：verbatim 用核对规则 area-formula 自己的容差（见文件头）。
    """
    lim = _limits()
    table.issues = []

    for row in table.detail_rows:
        row.issues = []
        _check_format(row, lim)
        _check_dimensions(row, lim)
        _check_arithmetic(row, lim, verbatim=verbatim)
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
        elif not _NUMBER_RE.match(clean_text(text)):
            # 归一与 parse_num 同一份（全角半角逗号都算千分位）；转 DXF 编号图的 `ScanRow.number` 也是
            # parse_num（2026-10-04 合并那一笔换过来，原先那道「两条读法要读得一样」的 `_readers_agree` 随之删了）
            row.issues.append(f"{COLUMN_ZH[key]}「{text}」不是纯数字")

    qty_text = row.get("qty")
    if not qty_text:
        row.issues.append("数量没读出来")
        return
    qty = _n(row, "qty")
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
        value = _n(row, key)
        if value is None:
            continue
        name = COLUMN_ZH[key]
        if value < tiny:
            # 手写单上「120」有时是 cm——比「超出范围」更具体的怀疑
            row.issues.append(f"{name} {cell_text(value)} 太小了，单位可疑")
        elif value < lo:
            row.issues.append(f"{name} {cell_text(value)} 小于常见下限 {fmt_num(lo)}mm")
        elif value > hi:
            row.issues.append(f"{name} {cell_text(value)} 超过常见上限 {fmt_num(hi)}mm")


# ---------------------------------------------------------------- 算术自洽

def _check_arithmetic(row: ScanRow, lim: dict, *, verbatim: bool = False) -> None:
    """面积公式。判据是核对规则 area-formula 那一句 `rules.area_off`；容差分两条路（见文件头）。"""
    piece_tol, total_tol, rel = _area_tolerances(lim, verbatim)
    w, h = _n(row, "width_mm"), _n(row, "height_mm")
    piece = _n(row, "piece_area_m2")
    total = _n(row, "total_area_m2")
    qty = _n(row, "qty")

    if w is not None and h is not None and piece is not None:
        expect = w * h / 1_000_000.0
        if area_off(expect, piece, piece_tol, rel):
            row.issues.append(
                f"单件面积对不上：{cell_text(w)}×{cell_text(h)} 应当是 {expect:.4f} ㎡，"
                f"图上写的是 {cell_text(piece)}")

    if piece is not None and qty is not None and total is not None:
        expect = piece * qty
        if area_off(expect, total, total_tol, rel):
            row.issues.append(
                f"总面积对不上：{cell_text(piece)}×{cell_text(qty)} 应当是 {expect:.4f} ㎡，"
                f"图上写的是 {cell_text(total)}")

    # 只有宽高与总面积、没有单件面积时也能验。核对规则没有这一句；Excel 那条路的容差取「规则有单件
    # 那一格时最多能放过的差」，只用 line_total_tol 会比规则还严（文件头「容差分两条路」第三条）
    if (piece is None and w is not None and h is not None
            and qty is not None and total is not None):
        expect = w * h / 1_000_000.0 * qty
        tol = total_tol + abs(qty) * piece_tol if verbatim else total_tol
        if area_off(expect, total, tol, rel):
            row.issues.append(
                f"总面积对不上：{cell_text(w)}×{cell_text(h)}×{cell_text(qty)} 应当是 {expect:.4f} ㎡，"
                f"图上写的是 {cell_text(total)}")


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
            f"配置里的厚度 {fmt_num(first)}mm 不在常见档位（"
            f"{'/'.join(fmt_num(o) for o in options)}）")


# ---------------------------------------------------------------- 唯一性

def _check_unique_glass_no(table: ScanTable, *, require_no: bool = True) -> None:
    """同一张表里玻璃编号不许重复。

    **箱号不同不算重复**（2026-11-29 用户拍板，同核对的 `rules.check_material_dup`）：照「单据格式」读出来的料单一箱一行，
    同一个编号在几个箱里各一行是常态——两行备注里都记着箱号（`format_sheet.box_of`）而且不一样就不标；
    箱号一样、或有一行没写箱号，照旧标。南玻那份真样本 79 行原先 72 行被标成重复、缺省不勾。
    """
    seen: dict[str, list[tuple[int, str]]] = {}
    for row in table.detail_rows:
        no = row.get("glass_no")
        if not no:
            if require_no:
                row.issues.append("玻璃编号没读出来")
            continue
        box = box_of(row.get("remark")).casefold()
        clash = next((i for i, b in seen.get(no, []) if not (box and b and box != b)), None)
        if clash is not None:
            row.issues.append(f"玻璃编号「{no}」跟第 {clash + 1} 行重复了")
        seen.setdefault(no, []).append((row.index, box))


# ---------------------------------------------------------------- 合计对账

def _check_totals(table: ScanTable, lim: dict) -> None:
    """**手绘单最有效的一条**：手写单几乎都写总数，AI 抄错单行立刻暴露。"""
    total_row = table.total_row
    if total_row is None:
        return
    tol = _float(lim, "total_tolerance_m2")
    rel = _float(lim, "total_relative_tol")

    written_area = _n(total_row, "total_area_m2")
    if written_area is not None:
        got = sum(_n(r, "total_area_m2") or 0.0 for r in table.detail_rows)
        missing = [r for r in table.detail_rows if _n(r, "total_area_m2") is None]
        if missing:
            table.issues.append(
                f"有 {len(missing)} 行的总面积没读出来，没法跟合计对账")
        elif abs(got - written_area) > max(tol, written_area * rel):
            table.issues.append(
                f"合计面积对不上：明细加起来是 {got:.2f} ㎡，"
                f"图上合计写的是 {cell_text(written_area)} ㎡，差 {abs(got - written_area):.2f} ㎡")

    written_qty = _n(total_row, "qty")
    if written_qty is not None:
        got_qty = sum(_n(r, "qty") or 0 for r in table.detail_rows)
        if abs(got_qty - written_qty) > 0.5:
            table.issues.append(
                f"合计数量对不上：明细加起来是 {fmt_num(got_qty)} 片，"
                f"图上合计写的是 {cell_text(written_qty)} 片")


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
            f"配置「{config[:24]}…」库里没见过" if len(config) > 24 else
            f"配置「{config}」库里没见过")
