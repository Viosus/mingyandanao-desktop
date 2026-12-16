"""数字的读与写收成一份（2026-10-04 卡顿与瘦身第五波 W21「重复判据收成一份」）。

**不是全仓已经只剩这一份**：这一波收进来的是下面「用它的」那一串；还在外面的副本与理由见文件头末尾
「还没收进来的」（2026-10-04 复核指出原先这一行写着「全仓收成一份」，是夸大）。

为什么要有这个模块
------------------
2026-10-03 那轮审计数出来：「把文字读成数」写了十几份、「把数写成给人看的字」写了十几份、
「表格里一格转文字」写了三份，逗号、尾零、nan、科学计数法各管各的。后果是同一个坑一修再修：
**`%g` 只留 6 位有效数字**——122 万印成「1.23457e+06」、622384.45 与 622384.00 都印成「622384」，
仓库里为它记过六次（报价 engine 2026-08-28、forms、报价页、核对报告 rules 2026-09-15、
ai_form、明言大脑 present 2026-09-25 R1#5），每多写一个小函数就重新踩一遍。
`tests/test_shared_numbers.py` 从此盯着 activity/、bll/、ui/ 里所有 `g` 型格式说明，新写的一律红。

三个函数
--------
`parse_num(text)`        文字 → 数。读不出返回 None——**不猜、不拿 0 顶**（铁律 3）。
`fmt_num(value, max_dec)` 数 → 给人看的字。小数最多 `max_dec` 位、去掉尾零、整数不拖 `.0`，
                          **绝不出科学计数法**。`max_dec=None` = 一位都不截（见 cell_text）。
`cell_text(value)`       表格里一格 → 文字。数字去掉浮点噪声（1283.8600000000001 → 1283.86），
                          整数值的浮点写成整数；文字原样去掉首尾空白。

口径（别改松，也别改紧）
------------------------
- **parse_num 先把全角 / 半角形式折成普通写法**：全角数字「６４５１」、全角逗号「，」、全角小数点「．」、
  全角负号「－」、全角空格都折成半角；再去掉千分位逗号（「1，234」与「1,234」是同一个数——2026-10-03
  审出 `to_order._num` 只去半角逗号，识别表里写着「6，451」的那一行存成料单时宽高静默丢成空，而自检
  那边读得出 6451）。**只折这一类**（Unicode 分解标记是 `<wide>` / `<narrow>` 的字），**不做整套 NFKC**：
  NFKC 还会把上标、圈码、带点数字折成数字——「12²」读成 122、「⑫」读成 12、「①」读成 1、「⒈5」读成 1.5
  （2026-10-04 复核实测，第一版就是整套 NFKC）。单据上这些都不是数（「12²」多半是「12 平方」写漏了单位，
  ① 是条目序号），老的十几份读法一份都不认，这里也不认。
  **nan / inf / 带下划线的一律 None**：Python 的 float() 认它们，单据上没有这种数（`1_000` 是
  Python 的写法，不是人写的数）。科学计数法照 float() 的规矩认（老的十几份都认，这里不收紧）。
- **fmt_num 的「小数最多几位」由调用方定——那是各处记过的口径，收成一份不等于统一成一个精度**：
  报价 4 位（engine / 报价页 / 成本模型，2026-08-28）、核对报告那几句 3 位（rules 2026-09-15，
  `tests/test_check_report.py` 钉着）、Word 合同 2 位。缺值怎么说（「未提供」还是空着）也由调用方定：
  这里 None 回空串，各处自己接「未提供」。
  读不成数的**字符串原样返回**（老的几份都是这样：一格写着「另议」就印「另议」，不印空）。
- **cell_text 用 Excel 同一个口径：15 位有效数字**，不用 6 位小数——AI 核对的数字闸门按子串
  比对原文，8.0789968 截成 8.078997 就对不上了（2026-10-03 复核指出）。整数值且小于 2**53 的浮点
  写成整数（那个范围里浮点表示的整数是精确的）；更大的照 15 位有效数字写（Excel 存进去时本来
  就只留 15 位）。nan / inf 写成空串——表里不会有这种值，有也不是能给人看的数。

用它的（2026-10-04 这一笔换过来的）：报价 `pricing/engine._num`、报价页 `_fmt`、
核对报告 `check/rules._fmt`、`formats/ai_form`（`_num` / `_fmt`）、`form_check`、`sheet_facts`、
Word 合同 `exports_contract._fmt`、对账单 `exports_statement_xls`、立面图 `dwg/elevation._fmt`、
存成料单 `formats/to_order`、识别表自检 `parsers/scan_selfcheck`；格子转文字 `check/table_read`、
`parsers/sheet_scan`、`xls_material`、`piece_table`（2026-12-15 第三笔起 Excel 逐片由 `formats/table_rows` 读，同经这里）。
同日合并那一笔（各路的交接）又换过来几处：转 DXF 编号图的 `parsers/scan_table.ScanRow.number`、
通用表格比对 `check/generic_diff._num`、表单预填 `forms._num`（4 位）；写 `%g` 的残余
`dwg/pieces`（14 处）、`check/cross_box._sizes_text`、`dwg/service` 的自动读取上限也都换成了 `fmt_num`。

**有意没收进来的**（别「顺手」并掉）：`exports_order._num` 读不成数时原样交出原值（「数值原样」：
库里那一格写着字，单据上就照那几个字印，不变成空、也不变成 None）；
`formats/drawing_sheets._fmt_num` 给 xlsx 格子的是**数**不是字（换成字，格子类型就变了）；
对账单的 `yuan()` 是钱的写法（带角分的固定两位，17377.20 不去尾零，照原版）；
`dwg/pdf_vector` 那一处 `.6g` 是比例换算系数，本来就只要 6 位有效数字。

**还没收进来的**（不归这一波改，或另有口径；2026-10-04 列清楚，免得以为已经只剩一份）：
`check/ai_review._num`（严格正则版，本身没毛病）、`parsers/pdf_contract._to_num`、`parsers/pdf_task_sheet`、
`inbox/capability._num`、`brain/present._num`、`formats/ai_convert`。写 `%g` 的残余只剩 `inbox/glass_spec`
（归收件箱）与 `dwg/pdf_vector` 那一处有意的 `.6g`，`tests/test_shared_numbers.py` 的放行名单里一项一项记着。

纯 Python，零 Qt，零库。Win7 那套（Python 3.8）上同样能跑。
"""

from __future__ import annotations

import math
import re
import unicodedata
from decimal import Decimal, InvalidOperation

#: 浮点能精确表示的整数上限：再往上 str(int(x)) 会把噪声当成数字写出来
_EXACT_INT = 2 ** 53

#: 只折这两类兼容形式（全角、半角）。上标 <super>、圈码 <circle>、带点数字 <compat>、
#: 分数 <fraction>、㎡ 这类 <square> 一律不折——见文件头「口径」第一条
_WIDTH_TAGS = ("<wide>", "<narrow>")


def _fold_width(s: str) -> str:
    """全角 / 半角形式折成普通写法：「６４５１」「，」「．」「－」、全角空格。别的字一个不动。"""
    if s.isascii():
        return s
    return "".join(
        unicodedata.normalize("NFKC", ch)
        if unicodedata.decomposition(ch).startswith(_WIDTH_TAGS) else ch
        for ch in s)


def clean_text(text) -> str:
    """数字文字的归一：全角 / 半角形式折成普通写法、去掉千分位逗号、去掉首尾空白。

    「这一格算不算纯数字」那种判断（`scan_selfcheck._check_format`）要和 `parse_num`
    用同一个归一，否则会出现「判成纯数字、却读不出来」或者反过来的两套说法。
    **不做整套 NFKC**（2026-10-04 复核）：那会把「12²」折成「122」、「⑫」折成「12」。
    """
    s = _fold_width(str(text if text is not None else ""))
    return s.replace(",", "").strip()


def parse_num(text) -> float | None:
    """文字（或本来就是数）→ float。读不出、或读出来是 nan / inf，返回 None。

    布尔值不算数（一个勾不是 1）。数字类型原样转 float。
    """
    if text is None or isinstance(text, bool):
        return None
    if isinstance(text, (int, float)):
        try:
            got = float(text)
        except (OverflowError, ValueError):
            return None
        return got if math.isfinite(got) else None
    s = clean_text(text)
    if not s or "_" in s:
        return None
    try:
        got = float(s)
    except (TypeError, ValueError, OverflowError):
        return None
    return got if math.isfinite(got) else None


#: 抄字时把格子上手写、画上去的记号写在那一格的数后面的括号里（「1（√）」「2684（画了三角）」，随包规则
#: 「改过的单子与手写记号」）：括号里不带数字才算记号（「1200(1180)」是两个数，不认）
_MARK_TAIL_RE = re.compile(r"^(.*?\d)\s*[（(][^（()）\d]*[）)]$")


def mark_num(text) -> float | None:
    """一格里的数，后面可以跟一段括号里、不带数字的记号（抄字时把格子上的记号写成「1（√）」「2684（画了三角）」）；
    别的同 `parse_num`。读一片玻璃的宽、高、数量、面积、单价、金额只经它（`table_rows`，2026-12-16 第四笔 B1）。"""
    got = parse_num(text)
    if got is not None or text is None or isinstance(text, (bool, int, float)):
        return got
    m = _MARK_TAIL_RE.match(clean_text(text))
    return parse_num(m.group(1)) if m else None


#: `num_and_unit` 认的写法：数前面那一段（「约」「R」「R=」）、数后面的单位
_LEAD_LABEL_RE = re.compile(r"^[^\d]*[：:]")
_ABOUT_RE = re.compile(r"^(?:约|大约)")
_RADIUS_MARK_RE = re.compile(r"^[Rr][=:：]?")
_NUM_HEAD_RE = re.compile(r"^(-?\d+(?:\.\d+)?)(.*)$")
_UNIT_RE = re.compile(r"^[^\d/]{0,4}$")


def num_and_unit(text) -> tuple[float | None, str]:
    """一格里带字的那一个数和它的单位（2026-12-15 表格语义交给模型之后：模型只指是哪一格，数由这里读）。

    认的样子：前面可以有一段以冒号结尾、不带数字的名字（「单价:1175」「预付定金：19000」，委外单小计行显示格式里的名字），
    可以有「约」「R」「R=」（「约1200」「R1578」）；后面可以跟单位（「1200mm」「3个」「156.55米」）或「元/单位」「/单位」
    （「300元/个」交 (300, "个")）。整格只认一个数：「12mm切边共计3米」这种两个数的交 (None, "")——哪个是数量由模型指那一截字，
    不由这里猜。读不出交 (None, "")。数字照 `clean_text` 归一（全角、千分位）。"""
    s = clean_text(text).replace(" ", "").replace("　", "")
    if not s:
        return None, ""
    s = _LEAD_LABEL_RE.sub("", s, count=1)
    s = _RADIUS_MARK_RE.sub("", _ABOUT_RE.sub("", s, count=1), count=1)
    m = _NUM_HEAD_RE.match(s)
    if m is None:
        return None, ""
    rest = m.group(2)
    if rest.startswith("元/"):
        rest = rest[2:]
    elif rest.startswith("/"):
        rest = rest[1:]
    if not _UNIT_RE.match(rest):
        return None, ""
    got = parse_num(m.group(1))
    return (got, rest) if got is not None else (None, "")


#: 一格里第一个「A×B」（乘号几种写法；后面可以还有字：「1169*4044 R≥4000」）。宽高写在同一格的那一列只经它读
#: （`size_pair`；`quote/grid_items` 认那一列也用它）
SIZE_PAIR_RE = re.compile(r"(?<![0-9.])(\d+(?:\.\d+)?)\s*(?:mm)?\s*[×xX*＊]\s*(\d+(?:\.\d+)?)")


def size_pair(text) -> tuple[float, float] | None:
    """一格里写着的「A×B」两个数，照写的先后交 (A, B)（哪个是宽由表头或本厂规则定，不在这里猜）；没有或有一个不大于 0 交 None。"""
    m = SIZE_PAIR_RE.search(clean_text(text).translate(str.maketrans("＊×", "**")))
    if m is None:
        return None
    a, b = parse_num(m.group(1)), parse_num(m.group(2))
    return (a, b) if a and b and a > 0 and b > 0 else None


def size_rest(text) -> str:
    """一格里「A×B」两个数以外写着的字（「3890×3270 R≥4000」里的「R≥4000」，2026-12-16 第四笔 B2：报价拿它认弯弧半径）；
    没有「A×B」交整格。"""
    s = clean_text(text)
    m = SIZE_PAIR_RE.search(s.translate(str.maketrans("＊×", "**")))
    return s.strip() if m is None else (s[:m.start()] + " " + s[m.end():]).strip()


def _faithful(num: float) -> str:
    """一个有限浮点 → 不截小数的写法：15 位有效数字，去尾零，不出科学计数法。"""
    if num.is_integer() and abs(num) < _EXACT_INT:
        return str(int(num))
    text = f"{num:.15g}"
    if "e" in text or "E" in text:
        try:
            text = format(Decimal(text), "f")
        except InvalidOperation:          # 理论上到不了：.15g 出来的总是合法的十进制写法
            return text
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def fmt_num(value, max_dec: int | None = None) -> str:
    """数 → 给人看的字。

    - `max_dec`：小数最多留几位（定点四舍五入后去尾零）；None = 一位都不截，照 15 位有效数字
      写全（同 `cell_text` 对数字的写法）。
    - None → 空串；nan / inf → 空串（不是能给人看的数）。缺值怎么说由调用方接。
    - 字符串先按 `parse_num` 读；读不成数的**原样返回**。
    - 整数（含布尔）直接写成整数，不经浮点。
    """
    if value is None:
        return ""
    if isinstance(value, str):
        num = parse_num(value)
        if num is None:
            return value
    elif isinstance(value, int):          # 含 bool：True → "1"（老的几份都是这样）
        return str(int(value))
    else:
        try:
            num = float(value)
        except (TypeError, ValueError, OverflowError):
            return str(value)
        if not math.isfinite(num):
            return ""
    if max_dec is None:
        return _faithful(num)
    text = f"{num:.{max(0, int(max_dec))}f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def cell_text(value) -> str:
    """表格里一格（xlrd / openpyxl / csv 读出来的值）→ 文字。**不动内容**，只去掉浮点噪声。

    - None → 空串；文字去掉首尾空白；日期这类对象照 `str()`（日期保持原样）；
    - 布尔照 `str()`（True / False——几处老写法都是这样，别改成 1 / 0）；
    - 整数原样；浮点见 `fmt_num(..., None)`：4653.799999999999 → 4653.8、1626.0 → 1626。
    """
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return fmt_num(value, None)
    return str(value).strip()
