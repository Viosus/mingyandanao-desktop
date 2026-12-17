"""加工承揽合同 Excel（xls / xlsx）→ `Contract`：哪一行、哪一格是什么交给模型认，程序照它取数（2026-12-15 第三笔）。

由来
----
原先这里一套标签词按字认（首列「供方」「需方」「订货时间」「产品名称」「备注」「合计」，别的列「交货时间」「提货方式」「加工要求」
「定金」「结算」），价表表头要有「编号」与「面积」、尺寸档要单价那一格是数字格，附加计费照 `extra_rows` 的费用词认；
逐片明细的合同另走 `piece_table` 的 Excel 读法（这两样第三笔都删了）。用户 2026-12-15：「其实能让模型判的，就让模型判，语义理解的部分模型绝对比
程序优秀，只是算数方面要程序。」——一律经 `bll/formats/column_map.read_material(tiers=True)`：表头哪一列是什么（同一种表头只问
一次、记下来）、哪一行是尺寸档 / 分组 / 附加计费 / 合计 / 定金余款 / 抬头上的供方需方日期提货方式项目名称（`table_rows`，每份
问一次），程序核模型指的格子、照它取数。标签词全删了。

口径（照旧）
----------
- 只看一张表：文件框里勾了的工作表里，排最前、读出了尺寸档或逐片明细的那一张（原先只看勾的里面排最前那一张）。
- 尺寸档（「产品名称：…」下面「3米以内具体尺寸见料单 | 面积 | 单价 | 金额」）→ `price_rows`，`size_tier` 是那一档的原文。
- 没有尺寸档、表体是一片片玻璃的合同（`26.8.19北京米兰之窗节能建材有限公司.xls`）：**有供方才算合同**（不然厂里自己开的
  订单会被抢去当合同），明细按「产品名称 + 单价」并成配置行（`piece_table.merge_piece_rows`），`size_tier` 留空——合同上没写
  尺寸档，编一句「具体尺寸见料单」就是替客户说话（铁律 3）；合计不在这里算，取「合计」那一行的原值。
- 附加计费分三档（`table_rows.Fee.bucket`）：数量、单价都读得出的缺省就收；只读得出金额的只在 `all_fees`（导入、重解析、核对框）
  时收进 `extra_rows`；金额也没有的只在 `all_fees` 时收进 `unpriced_extras`（不落库）。
- 订货、交货日期照 `bll/dates.parse` 认（年份只认四位），认不出写空串；提货方式交的是打了勾的那一项（模型交了整格
  「代办运输（ ） 自提（√）」的照勾取那一项）；加工要求、条款存那一大格的原文。合同上印的合同号 2026-10-23 起不读。
- 读不出的一律留契约默认值（空串 / None），绝不编数。

线程：认表、认行会问模型（会打网），只在后台线程里调（导入、整理、核对、比对工具都在后台）。
"""

from __future__ import annotations

import re

from bll import dates
from schemas.order import Contract, ContractExtraRow, ContractPriceRow

#: 提货方式那一格写全了几个选项时，打了勾的那一项（「代办运输（ ） 自提（√）」）
_PICKUP_RE = re.compile(r"([一-龥]+)\s*[（(]\s*√\s*[)）]")


def _pickup(text: str) -> str:
    m = _PICKUP_RE.search(text or "")
    return m.group(1) if m else (text or "").strip()


def _extra(fee) -> ContractExtraRow:
    return ContractExtraRow(name=fee.name, qty=fee.qty, unit=fee.unit, unit_price=fee.unit_price, amount=fee.amount)


def parse_contract(path: str, *, all_fees: bool = False, ask=None, ask_rows=None, conn=None) -> Contract:
    """读一份加工承揽合同 Excel 为 `Contract`（见文件头）。`ask` / `ask_rows` / `conn` 照 `column_map.read_material`
    （不给：问 `column_map.ask_model`，表头记在自己开的那条库连接上）。读不出的留空，不抛。"""
    from bll.formats import column_map
    from bll.formats.table_rows import piece_table
    from bll.parsers.piece_table import merge_piece_rows

    contract = Contract(source_file=str(path), fees_complete=True if all_fees else None)
    got = column_map.read_material(path, ask=ask, ask_rows=ask_rows, conn=conn, all_fees=all_fees, tiers=True)
    # 没有一张读出尺寸档或逐片的（空着的合同模板），抬头上写着的照样交（HEAD 的读法也交）
    sr = (next((r for r in got.reads if r.tiers or r.lines), None)
          or next((r for r in got.reads if r.fields), None))
    if sr is None:
        return contract
    f = sr.fields
    # 模型说了这份不是合同（委外单、订货单、料单……）就不认供方、不把逐片并成价表：导入靠「有价档或有供方」认合同，
    # 委外单上写着「受托方：锦绣前程」，供方认得没错，可它不是我们的合同（2026-12-15 真跑组2）
    not_contract = bool(got.doc) and got.doc != "合同"
    contract.supplier = "" if not_contract else f.get("supplier", "")
    # 需方是本厂自己的不收（「甲方：锦绣前程（盖章）」那种，本厂在别家模板上是甲方）：空着问人（程序核，判据在 `company.is_own_name`）
    from bll import company

    customer = f.get("customer", "")
    contract.customer = "" if company.is_own_name(customer) else customer
    contract.order_date = dates.iso(dates.parse(f.get("order_date", "")))
    contract.delivery_date = dates.iso(dates.parse(f.get("delivery_date", "")))
    contract.pickup_method = _pickup(f.get("pickup_method", ""))
    contract.project_name = f.get("project_name", "")
    contract.requirements_text = f.get("requirements", "")
    contract.terms_text = f.get("terms", "")
    contract.total_area_m2, contract.total_amount = sr.total_area_m2, sr.total_amount
    contract.deposit, contract.balance_due = sr.deposit, sr.balance_due
    contract.price_rows = [ContractPriceRow(product_config=config, size_tier=label, area_m2=area, unit_price=price,
                                            amount=amount) for config, label, area, price, amount in sr.tiers]
    if not contract.price_rows and contract.supplier and sr.lines:
        contract.price_rows = [ContractPriceRow(product_config=m.product_config, size_tier="", area_m2=m.area_m2,
                                                unit_price=m.unit_price, amount=m.amount)
                               for m in merge_piece_rows(piece_table(sr).rows)]
    # 附加计费每一张表都收（合同那张没写、写在明细那张的也收，2026-12-07 用户第 10 条；原先 `contract_diff._extras_from_cells`
    # 按「××共计N米」补读，2026-12-16 第四笔 B3 删了挪到这里），同一个名目只收一次
    fees, names = [], set()
    for one in [sr] + [r for r in got.reads if r is not sr]:
        for fee in one.fees:
            key = "".join(str(fee.name or "").split())
            if key and key not in names:
                names.add(key)
                fees.append(fee)
    contract.extra_rows = [_extra(fee) for fee in fees
                           if fee.bucket == "priced" or (all_fees and fee.bucket == "more")]
    if all_fees:
        contract.unpriced_extras = [_extra(fee) for fee in fees if fee.bucket == "unpriced"]
    return contract
