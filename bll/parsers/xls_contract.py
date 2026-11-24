"""加工承揽合同 XLS 解析器（OLE2+BIFF8 老格式，WPS 生成，xlrd==1.2.0 读取）。

口径（来自 samples/26.8.13山东冠鲁昌平区北七家镇歇甲庄村(A地块.xls 逐格实测，2026-08-26）：
- 单 Sheet 34 行 × 8 列；文件被大量嵌入图片撑大（xlrd 不读图片，忽略即可）；
- r3 col0「供方：…」、r4 col0「需方：…」+ col7「合同号：20260814051-1」；
- r5 col0「订货时间：2026 年 08月 14日」、col3「交货时间: 2026 年 09月 04日 …」——
  中文日期带随机空格，抽出来转 ISO。认法只认 `bll/dates.parse` 一份（2026-10-04 第五波 W21：
  原先这里一条只认「年月日」的正则，手敲的「2026.8.14」「2026-8-14」整格读成空串；
  年份只认四位，认不出照旧写空串；随机空格把日子劈开的「08月 1 4日」也当认不出，不读成 1 号）；
- r6 为价表表头（编号|高度H|宽度W|数量/片|面积|单价 元/㎡|金额/元），col7 同行是
  「提货方式：代办运输（ ） 自提（√）」，取带 √ 的选项；
- 价档区按两行一档：「产品名称：…」行（仅 col0）+ 尺寸档行（col0 尺寸档文字、
  col4 面积、col5 单价数字、col6 金额），数量列多为空——判据：单价列是数字单元格；
- 附加计费行（粘附框/切边）：col0「××共计156.55米」、col5 是文本「15元/米」、col6 金额
  ——判据：单价列是含「元/」的文本单元格；qty/unit 从 col0 的「共计<数><单位>」抽取；
- 「合    计」行（合计二字中间夹空格）：col4 总面积 1283.86…、col6 总金额 622384.45
  ——注意源文件真值是 622384.45 / 603384.45（口头常说 622384 是抹分后的约数，保留原值）；
- 「付款方式」行：「预付定金:」后跟数字 19000、「提(送)货前应结算货款：」后跟数字 603384.45；
- r7 col7 是「加工要求」大文本块（含项目名称、膜系、账号信息等），整块存 requirements_text，
  其中「项目名称：」行单独抽出存 project_name；
- 「备注：1.…6.…」整段条款存 terms_text；表尾双方落款不进契约。

坑：合同版式为人排版，行号会浮动，一律按内容（前缀文字/单元格类型）判别，不写死行号；
解析不出的字段留契约默认值（空串/None），绝不编数。
"""

from __future__ import annotations

import re

import xlrd

from bll import dates
from bll.parsers.extra_rows import read_fee_row
from schemas.order import Contract, ContractExtraRow, ContractPriceRow

_PICKUP_RE = re.compile(r"([一-龥]+)\s*[（(]\s*√\s*[)）]")


def _iso_date(text: str) -> str:
    """从「订货时间：2026 年 08月 14日」这类标签格里抽 ISO 日期；抽不出返回空串（不编）。
    认法走 `bll/dates.parse`（见文件头）。"""
    return dates.iso(dates.parse(text))


def _after_colon(text: str) -> str:
    """取中英文冒号后的内容（供方：/需方：/合同号：等标签行）。"""
    return re.split(r"[：:]", text, maxsplit=1)[-1].strip()


def parse_contract(path: str, *, all_fees: bool = False) -> Contract:
    """解析加工承揽合同 XLS 为 Contract。行号浮动，全部按内容判别。"""
    from bll.formats.sheet_pick import first_kept

    book = xlrd.open_workbook(str(path))
    # 文件框里只勾了几张表时（2026-10-21，`bll/formats/sheet_pick`）看勾的里面排最前的那一张，不然照旧看第一张
    picked = first_kept(path, book.sheet_names())
    sheet = book.sheet_by_name(picked) if picked else book.sheet_by_index(0)
    contract = Contract(source_file=str(path), fees_complete=True if all_fees else None)

    # 价表表头行与列位（编号/面积/单价/金额），按文字定位
    header_row = -1
    area_c, price_c, amount_c = 4, 5, 6
    for r in range(sheet.nrows):
        texts = {
            c: re.sub(r"\s+", "", str(sheet.cell_value(r, c)))
            for c in range(sheet.ncols)
            if sheet.cell(r, c).ctype == xlrd.XL_CELL_TEXT
        }
        if "编号" in texts.values() and any("面积" in t for t in texts.values()):
            header_row = r
            for c, t in texts.items():
                if t.startswith("面积"):
                    area_c = c
                elif t.startswith("单价"):
                    price_c = c
                elif t.startswith("金额"):
                    amount_c = c
            break

    pending_config = ""  # 当前价档所属「产品名称」（两行一档）
    table_done = False   # 「合计」行之后价表结束，防止付款方式等行误入价档
    for r in range(sheet.nrows):
        for c in range(sheet.ncols):
            cell = sheet.cell(r, c)
            if cell.ctype != xlrd.XL_CELL_TEXT:
                continue
            text = str(cell.value).strip()
            if not text:
                continue
            compact = re.sub(r"\s+", "", text)

            if c == 0:
                if compact.startswith("供方") and not contract.supplier and "单位" not in compact:
                    contract.supplier = _after_colon(text)
                elif compact.startswith("需方") and not contract.customer and "单位" not in compact:
                    contract.customer = _after_colon(text)
                elif compact.startswith("订货时间"):
                    contract.order_date = _iso_date(text)
                elif compact.startswith("产品名称") and r > header_row >= 0:
                    pending_config = _after_colon(text)
                elif compact.startswith("备注") and re.search(r"\d", compact):
                    contract.terms_text = text
                elif compact == "合计":
                    table_done = True
                    v = sheet.cell(r, area_c)
                    if v.ctype == xlrd.XL_CELL_NUMBER:
                        contract.total_area_m2 = float(v.value)
                    v = sheet.cell(r, amount_c)
                    if v.ctype == xlrd.XL_CELL_NUMBER:
                        contract.total_amount = float(v.value)
                elif header_row >= 0 and r > header_row and pending_config and not table_done:
                    # 尺寸档行 / 附加计费行：看单价列单元格类型分流
                    price_cell = sheet.cell(r, price_c)
                    amount_cell = sheet.cell(r, amount_c)
                    if price_cell.ctype == xlrd.XL_CELL_NUMBER:
                        contract.price_rows.append(ContractPriceRow(
                            product_config=pending_config,
                            size_tier=text,
                            area_m2=float(sheet.cell(r, area_c).value)
                            if sheet.cell(r, area_c).ctype == xlrd.XL_CELL_NUMBER else None,
                            unit_price=float(price_cell.value),
                            amount=float(amount_cell.value)
                            if amount_cell.ctype == xlrd.XL_CELL_NUMBER else None,
                        ))
                    else:
                        # 附加计费行：认法只在 `extra_rows.read_fee_row` 一份。今天那一条（名目带「共计」、单价写「元/」）缺省就认；
                        # 不带「共计」的整笔运费、木箱这些只在 `all_fees=True`（导入、重解析、核对框）时认，没写金额的另放（不落库）
                        price_text = str(price_cell.value)
                        amount = float(amount_cell.value) if amount_cell.ctype == xlrd.XL_CELL_NUMBER else None
                        # 原来这一处认「元/」要连着写（与 `piece_table` 那一处的口径差一点，各自照旧）
                        got = (read_fee_row(text, price_text=price_text, amount=amount, strict=True)
                               if "元/" in re.sub(r"\s+", "", price_text) else None)
                        if got is None and all_fees:
                            got = read_fee_row(text, price_text=price_text if price_cell.ctype == xlrd.XL_CELL_TEXT else "",
                                               amount=amount, strict=False)
                        if got is not None:
                            bucket, fee = got
                            extra = ContractExtraRow(name=fee.name, qty=fee.qty, unit=fee.unit,
                                                     unit_price=fee.unit_price, amount=fee.amount)
                            (contract.unpriced_extras if bucket == "unpriced" else contract.extra_rows).append(extra)
                continue

            # 非首列的标签单元格
            if "合同号" in compact:
                pass        # 合同上印的合同号 2026-10-23 起不读（用户「只用订单号」）；这一格照旧不当别的字段认
            elif compact.startswith("交货时间"):
                contract.delivery_date = _iso_date(text)
            elif compact.startswith("提货方式"):
                m = _PICKUP_RE.search(text)
                if m:
                    contract.pickup_method = m.group(1)
            elif compact.startswith("加工要求") and not contract.requirements_text:
                contract.requirements_text = text
                pm = re.search(r"项目名称[：:]\s*(.+)", text)
                if pm:
                    contract.project_name = pm.group(1).strip()
            elif "定金" in compact:
                # 付款方式行：「预付定金:」右邻数字 = 定金；「应结算货款：」右邻数字 = 余款
                deposit_seen = balance_seen = False
                for cc in range(sheet.ncols):
                    cell2 = sheet.cell(r, cc)
                    if cell2.ctype == xlrd.XL_CELL_TEXT:
                        t2 = re.sub(r"\s+", "", str(cell2.value))
                        if "定金" in t2:
                            deposit_seen, balance_seen = True, False
                        elif "结算" in t2:
                            deposit_seen, balance_seen = False, True
                    elif cell2.ctype == xlrd.XL_CELL_NUMBER:
                        if deposit_seen and contract.deposit is None:
                            contract.deposit = float(cell2.value)
                        elif balance_seen and contract.balance_due is None:
                            contract.balance_due = float(cell2.value)

    if not contract.price_rows and contract.supplier:
        _fill_price_rows_from_pieces(sheet, contract, all_fees=all_fees)
    return contract


def _fill_price_rows_from_pieces(sheet: xlrd.sheet.Sheet, contract: Contract, *, all_fees: bool = False) -> None:
    """表体是**逐片明细**的合同：把明细并成配置行，补进 price_rows。

    2026-09-07 补（用户报「合同和料单的功能没有正常的运作」）：真实签回的合同有两种表体——
    大合同那种「产品名称 + X米以内具体尺寸见料单 + 面积/单价/金额」的尺寸档，
    和这种一行一片玻璃的逐片明细（`26.8.19北京米兰之窗节能建材有限公司.xls`）。
    上面那套判据认的是尺寸档（首列有文字），逐片明细行首列是空的，于是读出了合同号
    却是 0 行价档，入库就是个空壳。

    并档口径照 CLAUDE.md 数据口径那条「有料单就把逐片明细并成配置行」：按
    **产品名称 + 单价**归并，面积与金额逐行相加。`size_tier` 留空——合同上没写尺寸档，
    编一句「具体尺寸见料单」就是替客户说话（铁律 3）。合计不在这里算，
    仍取合同「合计」行的原值。逐片明细本身由料单那条路另存，不在这里丢掉。

    只在「确实是合同」（有合同号或供方）时才走，否则厂里自己开的订单会被抢去当合同。
    """
    from bll.parsers.piece_table import find_piece_table, merge_piece_rows

    table = find_piece_table(sheet, all_fees=all_fees)
    if table is None or not table.rows:
        return

    for merged in merge_piece_rows(table.rows):
        contract.price_rows.append(ContractPriceRow(
            product_config=merged.product_config, size_tier="",
            area_m2=merged.area_m2, unit_price=merged.unit_price, amount=merged.amount))

    if not contract.extra_rows:
        for extra in table.extras + (table.more_extras if all_fees else []):
            contract.extra_rows.append(ContractExtraRow(
                name=extra.name, qty=extra.qty, unit=extra.unit,
                unit_price=extra.unit_price, amount=extra.amount))
    if all_fees and not contract.unpriced_extras:
        contract.unpriced_extras = [ContractExtraRow(name=e.name, qty=e.qty, unit=e.unit, unit_price=e.unit_price,
                                                     amount=e.amount) for e in table.unpriced_extras]
    if contract.total_area_m2 is None:
        contract.total_area_m2 = table.total_area_m2
    if contract.total_amount is None:
        contract.total_amount = table.total_amount
    if contract.deposit is None:
        contract.deposit = table.deposit
    if contract.balance_due is None:
        contract.balance_due = table.balance_due
