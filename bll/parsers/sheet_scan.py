"""Excel 料单 / 合同表体 → ScanTable：格式页的「转格式」链路从这里吃进 xls / xlsx（数逐格取自原件）。

定位（2026-09-16 用户「xls 需要能提取内容啊，需要能从 xls 转格式啊」）：格式页原先只收
图片与扫描件 PDF——所有转换（转 PDF / Word / DXF 编号图 / 存为本单料单）都从识别出来的
`ScanTable` 出发，Excel 拖进去只得到一句「去接单页导入」。而 Excel 本来就是**最不该经过
模型的输入**：仓库里早有代码解析器 `xls_material.parse_material_list`（第三笔起删了，见下；厂里自己开的订单 /
加工承揽合同的逐片明细表体与客户料单两种版式都认，导入链路与核对框用的就是它），
逐格读出来的值是原文，不存在「认错」。这里只做一件事：把它读出的 `MaterialList` 摆成
格式页那条链路要的 `ScanTable`，后面的自检、勾选、四条导出出口一个都不用改。

2026-12-15 第二笔：读法换成 `bll/formats/column_map.read_material`（与导入、核对、报价同一份）——固定版式照列位读；
客户的表头照记下的读、没记过的问一次模型「哪一列是什么」（用户「宽和高的这些表头……模型一定是读的明白语义的，就不用管
词语对应了」），**数照样由程序逐格取自原件**，模型不抄数、不算。原先 `xls_material` 按词表认客户的列，删了。
所以这一步会打网：整理页在后台线程上调（`activity/format_activity._read_sheet_path` 经 `upload_tasks.run_task`），
网页版在请求线程上调。

口径：
- **本模块自己不 import 模型那一层**（测试锁定：不 import `bll.ai`）；问模型只经 `column_map`。
- 值原样转文字：数字去掉无意义的尾零（1626.0 → 1626），空值留空串——铁律 3，不编数。
  `piece_area_m2` 源表通常没有（厂里的表写的是该行总面积），留空由自检按宽×高×数量核。
  2026-10-04 起格子转文字走 `bll/numfmt.cell_text`（这一波收成的那一份，Excel 同口径 15 位有效数字）：
  原先这里自己截到 6 位小数，8.0789968 成了 8.078997，存成料单、导出去的都是截过的数。
- 自检 `verbatim=True` 的面积算术用核对规则 area-formula 自己的容差（2026-10-04，见
  `scan_selfcheck` 文件头）：算不平的行不再被默认勾上；格式页不许勾有问题的行，所以这种行要人把那一格
  改对才转得出去（例如单件面积只写两位小数的料单，那份文件头里写着代价）。
- 自检走 `scan_selfcheck.selfcheck(verbatim=True)`：算术 / 量纲 / 编号重复 / 合计对账照跑
  （2026-09-15 冠鲁那单料单里 BL-503 / BL-504 写了两遍，这一条能当场抓出来），
  但**不做库内比对、编号为空不算问题**——「可能读错了」对逐格读出来的值不成立，
  厂里自己开的订单版明细行首列本来就常空。
- 没问题的行**默认勾上**：识别件要人逐格核过才勾，是因为模型不可信；这里的值是文件里
  写的什么就是什么，再让人逐行点一遍勾是把人当校验器用。有问题的行照旧不勾、要人处理。
- 多张工作表按顺序并成一张（冠鲁料单是「1-玻璃单」「4-南立面玻璃」两张），
  合计行只在**每张有明细的表都写了合计**时才合成一行（缺一张就不合成，免得对账对着半个数）。
- 2026-10-11 铁律 12：没读出逐片明细那一句只说事实（原先教人表头怎么摆、还说「转不了」，而通用转换照样走得通）。
"""

from __future__ import annotations

from pathlib import Path

from bll.numfmt import cell_text
from bll.parsers.scan_table import COLUMNS, ScanCell, ScanRow, ScanTable

#: 这条路认的后缀（xlrd 1.2 两种都读）
SHEET_SUFFIXES = frozenset({".xls", ".xlsx"})


def _text(value) -> str:
    """格子的值转成人看的文字：整数不拖 .0，小数照原样（去掉浮点噪声）；None → 空串。见 `numfmt.cell_text`。"""
    return cell_text(value)


def read_sheet_table(path: str | Path, *, conn=None) -> ScanTable:
    """读一份 xls / xlsx 的逐片明细成 ScanTable（已自检、无问题的行已勾选）。

    读不出时返回空表 + 中文 note，不抛（同识别那条路的约定：辅助功能不挡主流程）。
    `conn`：记下的表头在哪个库（`column_map`；不给它自己开一条、认过的自己提交；给了记在它上面，调用方提交）。
    """
    from bll.formats import column_map
    from bll.parsers.scan_selfcheck import selfcheck

    p = Path(str(path))
    table = ScanTable(source_path=str(p))
    if not p.is_file():
        table.note = f"找不到文件：{p.name}"
        return table
    if p.suffix.lower() not in SHEET_SUFFIXES:
        # **后缀不对不等于不是 Excel**（2026-09-16 用户「不要让后缀影响功能」）：
        # 云端取回的文件按 oss_key 命名、天然没有原后缀。按内容再判一次，
        # 真是表格就照读；真不是才说那句话。
        from bll.formats.sniff import sniff

        got = sniff(p)
        if not got.is_table_file:
            table.note = (f"「{p.name}」看内容是{got.zh}，不是 Excel 表格，"
                          "这条路要的是逐片明细的表。")
            return table

    got = column_map.read_material(p, conn=conn)          # 永不抛（细节进日志）
    ml = got.ml
    sheets = [s for s in ml.sheets if s.lines] if ml is not None else []
    if not sheets:
        if got.why == column_map.UNREADABLE:
            # 2026-09-28 铁律 12：只说原因，「请用 Excel 另存一份再试」删了
            table.note = "这份 Excel 打不开或读不了（文件损坏、加了密，或者不是 Excel 格式）。"
            return table
        # 提醒自己已经以「。」收尾，拼之前去掉（2026-11-09：原先拼出「…缺失）。。」）
        why = "；".join(w.rstrip("。") for w in ml.warnings) if ml is not None and ml.warnings else ""
        # 2026-10-11 铁律 12：只说没读出，不教表头怎么摆；「转不了」也删了——通用转换照样走得通。
        # 没读成的事实原因（没问成模型、公式格没有算好的值，`Reading.told`）照说
        reason = f"（{got.told.rstrip('。')}）" if got.told else ""
        table.note = f"这份 Excel 里没读出逐片明细{reason}。" + (f"解析时的提示：{why}。" if why else "")
        return table

    index = 0
    for sheet in sheets:
        for ln in sheet.lines:
            row = ScanRow(index=index)
            index += 1
            values = {
                "glass_no": ln.glass_no,
                "product_config": ln.product_config,
                "width_mm": ln.width_mm,
                "height_mm": ln.height_mm,
                "qty": ln.qty,
                "piece_area_m2": ln.piece_area_m2,
                "total_area_m2": ln.total_area_m2,
                "remark": ln.remark,
            }
            for key, _zh in COLUMNS:
                text = _text(values.get(key))
                if text:
                    # confidence 不给 high（scan_table 的不变量），这里用 medium；
                    # 值是不是可信不由这个字段说，由 note 里「代码解析、不经模型」那句说。
                    row.cells[key] = ScanCell(key=key, raw=text, confidence="medium")
            table.rows.append(row)

    if all(s.total_area_m2 is not None for s in sheets):
        total = ScanRow(index=index, is_total=True)
        total.cells["total_area_m2"] = ScanCell(
            key="total_area_m2", raw=_text(sum(float(s.total_area_m2) for s in sheets)),
            confidence="medium")
        if all(s.total_qty is not None for s in sheets):
            total.cells["qty"] = ScanCell(key="qty", raw=_text(sum(int(s.total_qty) for s in sheets)),
                                          confidence="medium")
        table.rows.append(total)

    selfcheck(table, conn=None, verbatim=True)
    for row in table.detail_rows:
        row.selected = not row.issues

    n = len(table.detail_rows)
    n_issues = sum(1 for r in table.detail_rows if r.issues)
    # 2026-10-15：「（代码解析，不经模型）」那半句删了（用户：界面上不说 AI 怎么干的活）
    parts = [f"从 Excel 直接读出 {n} 行明细"
             + (f"（{len(sheets)} 张工作表并成一张）" if len(sheets) > 1 else "")]
    if ml.has_price:
        parts.append("源表带单价，这条路只带明细不带价")
    hints = list(ml.warnings or []) + ([got.problem] if got.problem and not got.fixed else [])
    if hints:
        # 提醒自己已经以「。」收尾，下面再用「。」拼一次就成了「。。」（2026-11-09），拼之前去掉
        parts.append("解析提示：" + "；".join(str(w).rstrip("。") for w in hints))
    parts.append(f"自检 {n_issues} 行有问题（未勾选）" if n_issues else "自检没发现问题，已全部勾上")
    table.note = "。".join(parts) + "。"
    return table
