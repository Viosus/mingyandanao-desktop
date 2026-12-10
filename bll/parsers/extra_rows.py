# -*- coding: utf-8 -*-
"""附加计费行（打孔、开夹、副框、切边、木箱、包装、运费、安装、调弧…）认法只此一份（2026-11-24）。

由来：用户「核对功能里面对于价格的理解有很大问题，只算了玻璃本身的价格，没有把包装、运输、额外加工费算进去」。
查实核对比钱只有一处（`rules.check_contract_vs_material` 的合计自洽 = Σ价档 + Σ**读出来的**附加计费 vs 合同合计），
合同纸面的合计含全部附加费，解析器却只认一种窄格式（名目带「共计」、单价格写「元/」）：比对组组2 的两份 PDF 合同一行附加计费
都读不出（「木箱 900.00」「运费 1000.00」），核对报一条假的「合同金额不自洽」，差的正好是那几行；
Excel 里「运费 | | 7500」「木箱 | 300元/个 | 600」「J弯调弧共4个」、程序自己出的整笔附加费行也全丢。

三档（`read_fee_row` 回 (档, ExtraRow)，认不出回 None）：
- `strict`：今天那条，逐字照搬 `piece_table._read_extra_row`（名目带「共计」、单价那一格写着「元」和「/」）。
  **缺省读法只收这一档**——ERP 直连录入（`contract_diff.read_contract` → `order_push`：一条新认出来的整笔运费没有数量单价，
  会拦住现在能录的单）、整理页取合同原件的钱（`sheet_facts._take_money`）读到的一行不多。
- `more`：新认的、写着金额的：「共」代替「共计」、附加费词 + 「元/」的单价、「共计」+ 金额、附加费词 + 金额的整笔（「运费 7500」）。
- `unpriced`：新认的、没写金额的。调用方放进 `Contract.unpriced_extras`（**不落库**：`signed_contract_total` 与 `sheet_facts`
  见到附加计费金额空着就整个放弃，进了 `extra_rows` 会让它们回退）。
后两档只在导入、重解析与核对框读文件（各解析器的 `all_fees=True`）时收。

名目的闸（宁可漏认、不可错认：错认一行玻璃当附加费，片数面积全错）：不空、不长（`max_name_chars`）、去掉括号之后中间没有冒号与句读、
不以 注 / 备注 / 说明 / 以下 / 产品名称 / 加工要求 / 项目名称 开头、不含「含 / 不含 / 另计 / 承担 / 要求…」这类（「含税含运费到北京」
「运费另计」「装箱要求：木箱包装」说的是钱在不在合计里、怎么装，不是一行费用）、不像玻璃编号（字母接数字、数字-数字：「N-BL-06；粘附框」
是一片带副框的玻璃）；没写「元/」的那一行不许有面积（写了面积的是玻璃）；名目里要有附加费词、或「共 N 个」、或单价写着「元/」。

`fee_key`：两边对附加费名目（核对两框金额对账 `bll/check/box_money`）——去「共计 N 个」、去开头「成品」、去结尾「费」，再按同义词归一
（运费 / 运输 / 送货，木箱 / 木箱包装，粘附框 / 副框 / 附框，打孔 / 开孔，开夹 / 门夹…，词表在 `box_money.MONEY_DEFAULTS`）；
逐字对不上时名目里含某一组两个字以上的写法、恰好只落进一组的也归过去（「J弯调弧」→「调弧」）。

词表在 `config/check_rules.yaml` 的 `fee_rows` 段，代码层 `FEE_DEFAULTS` 同值（升级上来的机器读不到新增的段）。纯函数，零 I/O（配置现读）。
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

#: 今天那条认法里的数量与单价（逐字同 2026-11-24 之前的 `piece_table.EXTRA_QTY_RE` / `EXTRA_PRICE_RE`）
LEGACY_QTY_RE = re.compile(r"共计\s*([\d.]+)\s*([一-龥]?)")
PRICE_RE = re.compile(r"([\d.]+)\s*元\s*/\s*([一-龥]+)")
#: 新认法里的「共 N 个」「共计 N 延米」
_QTY_RE = re.compile(r"共计?\s*(\d+(?:\.\d+)?)\s*(延米|平方米|[一-龥]?)")
#: 名目末尾写着的数量（「木箱2个」）
_TRAIL_QTY_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(延米|个|只|套|块|片|根|处|箱|米|件)$")
_PAREN_RE = re.compile(r"[（(][^（）()]*[)）]")
_LEAD_NOT = ("注", "备注", "说明", "以下", "产品名称", "加工要求", "项目名称", "合计", "小计", "总计")

#: 词表的缺省（`config/check_rules.yaml` 的 `fee_rows` 段逐项同值，测试钉着）
FEE_DEFAULTS: dict = {
    "fee_words": ["打孔", "开孔", "钻孔", "孔", "开夹", "门夹", "成品夹", "副框", "附框", "粘附框", "切边", "磨边费", "调弧",
                  "弯弧", "开槽", "挖缺", "倒角", "加工费", "木箱", "铁架", "包装", "装箱", "运费", "运输", "送货", "配送", "安装",
                  "吊装", "上楼", "搬运", "费"],
    "not_fee_words": ["含", "另计", "承担", "要求", "说明", "注意", "以下", "空白", "合计", "小计", "总计", "预付", "定金", "订金",
                      "余款", "余额", "结算", "付款", "备注", "单价", "金额", "面积", "数量", "编号"],
    "max_name_chars": 16,
}


@dataclass
class ExtraRow:
    """附加计费行（调弧/成品孔/成品夹/粘附框/切边/木箱/运费…）：按个、按米或整笔，不按平方。"""

    name: str = ""
    qty: float | None = None
    unit: str = ""
    unit_price: float | None = None
    amount: float | None = None


def fee_params(cfg: dict | None = None) -> dict:
    """`config/check_rules.yaml` 的 `fee_rows` 段，缺的格按 `FEE_DEFAULTS`；词表写成空列表 = 这一条闸不要。
    `cfg` 给了就用它（整份 check_rules 或这一段都认）、不去读文件。"""
    out = {k: (list(v) if isinstance(v, list) else v) for k, v in FEE_DEFAULTS.items()}
    raw = cfg
    if raw is None:
        try:
            from bll.config import load_check_rules

            raw = load_check_rules() or {}
        except Exception:  # noqa: BLE001 - 配置读不出就按缺省
            raw = {}
    if isinstance(raw, dict) and isinstance(raw.get("fee_rows"), dict):
        raw = raw.get("fee_rows")
    if not isinstance(raw, dict):
        return out
    for key in ("fee_words", "not_fee_words"):
        words = raw.get(key)
        if isinstance(words, (list, tuple)):
            out[key] = [str(w).strip() for w in words if isinstance(w, str) and str(w).strip()]
    cap = raw.get("max_name_chars")
    if isinstance(cap, int) and not isinstance(cap, bool) and 2 <= cap <= 60:
        out["max_name_chars"] = cap
    return out


def _bare(name) -> str:
    """比名目用的写法：NFKC、去空白、去括号里的话、去结尾冒号。"""
    n = re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(name or "")))
    return _PAREN_RE.sub("", n).rstrip("：:")


def _glass_like(n: str) -> bool:
    return bool(re.search(r"[A-Za-z]+-?\d", n) or re.search(r"\d-\d", n))


def _name_ok(n: str, prm: dict) -> bool:
    if not n or len(n) > int(prm["max_name_chars"]):
        return False
    if re.search(r"[，,。；;：:]", n):
        return False
    if n.startswith(_LEAD_NOT):
        return False
    if any(w and w in n for w in prm["not_fee_words"]):
        return False
    return not _glass_like(n)


def read_fee_row(name, *, price_text="", amount=None, qty=None, area=None, unit_price=None,
                 strict: bool = True, params: dict | None = None):
    """一行是不是附加计费：回 (档, ExtraRow)，认不出回 None。档见文件头（strict / more / unpriced）。
    `price_text`：单价那一格的字（只在那一格是文字时给）；`amount` / `qty` / `area` / `unit_price`：同一行金额、数量、面积、
    数字单价那几格读到的数。`strict=True` 只认今天那一条。"""
    raw = str(name or "").strip()
    compact = re.sub(r"\s+", "", raw)
    ptext = str(price_text or "")
    # 今天那一条（逐字照搬 `piece_table._read_extra_row`：不做 NFKC，名目、单价都照原样认）
    if compact and "共计" in compact and "元" in ptext and "/" in re.sub(r"\s+", "", ptext):
        row = ExtraRow(name=raw)
        m = LEGACY_QTY_RE.search(compact)
        if m:
            row.qty = float(m.group(1))
            row.unit = m.group(2)
        m = PRICE_RE.search(ptext)
        if m:
            row.unit_price = float(m.group(1))
            if not row.unit:
                row.unit = m.group(2)
        row.amount = amount
        return "strict", row
    if strict:
        return None
    prm = params if params is not None else fee_params()
    n = _bare(raw)
    if not _name_ok(n, prm):
        return None
    price_hit = PRICE_RE.search(unicodedata.normalize("NFKC", ptext)) or PRICE_RE.search(n)
    if area is not None and not price_hit:
        return None
    fee_word = any(w and w in n for w in prm["fee_words"])
    q = _QTY_RE.search(n) if "共" in n else None
    if not (fee_word or q or price_hit):
        return None
    if unit_price is not None and not (fee_word or price_hit):
        return None
    row = ExtraRow(name=raw)
    if q:
        row.qty, row.unit = float(q.group(1)), q.group(2)
    else:
        t = _TRAIL_QTY_RE.search(n)
        if t:
            row.qty, row.unit = float(t.group(1)), t.group(2)
    if row.qty is None and qty is not None:
        row.qty = float(qty)
    if price_hit:
        row.unit_price = float(price_hit.group(1))
        row.unit = row.unit or price_hit.group(2)
    elif unit_price is not None:
        row.unit_price = float(unit_price)
    row.amount = amount
    return ("more" if amount is not None else "unpriced"), row


def fee_like(name, params: dict | None = None) -> bool:
    """没写宽高的一行像不像附加计费（扫描件、Word、AI 认的表里：「木箱2个」「成品打孔共计36个」不当一片玻璃）。"""
    prm = params if params is not None else fee_params()
    n = _bare(name)
    if not _name_ok(n, prm):
        return False
    return any(w and w in n for w in prm["fee_words"]) or bool("共" in n and _QTY_RE.search(n))


def fee_key(name, synonyms: dict | None = None) -> str:
    """两边对附加费名目用的写法：「成品打孔共计36个」→「打孔」，「运输费」→ 同义词归到「运费」。"""
    n = _bare(name)
    n = re.split(r"共计?", n, maxsplit=1)[0]
    n = re.sub(r"\d+(?:\.\d+)?(?:延米|个|只|套|块|片|根|处|箱|米|件)?$", "", n)
    if n.startswith("成品") and len(n) > 3:
        n = n[2:]
    if n.endswith("费用") and len(n) >= 4:
        n = n[:-2]
    elif n.endswith("费") and len(n) >= 3:
        n = n[:-1]
    groups = [(str(canon), [str(canon)] + [str(a) for a in (alts or [])]) for canon, alts in (synonyms or {}).items()]
    for canon, names in groups:
        if n in names:
            return canon
    # 逐字对不上时看名目里含不含某一组的写法（「J弯调弧」含「调弧」）：只认两个字以上的写法、恰好落进一组才算
    hit = {canon for canon, names in groups if any(len(x) >= 2 and x in n for x in names)}
    return hit.pop() if len(hit) == 1 else n
