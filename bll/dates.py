"""认一个日子、写成 ISO 或厂里那种写法（2026-10-04 卡顿与瘦身第五波 W21，F11-9）。

**从原文里认日子的判据只此一份**：合同（xls / pdf）、任务单、AI 填表、若依班组订单这五家解析与归一
都走 `parse`。还没收进来的：收件箱 `bll/inbox/evidence.norm_date`（另一会话的文件，已交接）；
导出那一侧把库里的 ISO 日期写成单据格子的 `bll/exports_order.zh_date`（接单页按库里那一单出合同 /
订单 Excel，印「2026 年 08 月 14 日」，月、日前后都有空格）与 `bll/exports_piece_sheet.delivery_text`
（交货时间那一格先看是不是 ISO 再交给 zh_date）——那两处吃的是库里已经归一过的 ISO 串，不认原文。

为什么要有这个模块
------------------
此前五处各带一条日期正则，同一个串问出四种答案（2026-10-03 审出，两名复核各自实跑复现）：
合同的两个解析器（xls / pdf，正则逐字抄了两份）只认「2026 年 08月 14日」，手敲的「2026.8.14」
「2026-8-14」整格读成空——这就是 2026-09-08「读出来的日期没走到订单上」那一类；任务单解析器的
正则不许空格；收件箱要 20 打头的年份；AI 填表那条认两位年份、却会把「13.5.2026」读成 2013-05-20；
若依订单那条只截前 10 个字。真实样本（3 份合同、380 张任务单）都读对了——这是**手敲日期**上的
潜在缺口，不是已经见过的错数。

口径
----
- `parse(value)` → `datetime.date` 或 None。认 `年 月 日` 与 `.` `-` `/` 三种分隔（可以混着写），
  分隔两边可以有空格，「日」「号」可有可无；**取文中第一个像日子的地方**（标签格「订货时间：…」
  就是这么读的）。`date` / `datetime` 原样认（若依那条从库里拿到的是 DATETIME）。
- **年份默认只认四位，而且只认 1900～2099**（2026-10-04 复核加的窗口）：「规格 2400/12/6」这种
  尺寸写法不会被读成 2400 年 12 月 6 日，「0026-08-14」也不会被补成 2026 年。窗口外的四位数
  **不算一个日子**（照常往后找），不是「坏掉的日子」。两位年份（「26.8.14」→ 2026-08-14）要调用方
  自己开 `two_digit_year=True`——只有 AI 填表那一处开（模型抄回来的写法五花八门）；合同、任务单这些
  解析器读的是正式单据，两位年份更可能是别的数（「13.5.2026」那种日在前的写法、编号里的数字）。
  只有真的认成两位年份时才补 2000。
- **数字两边不许紧挨着别的数字**：「20260814051-1」这种合同号里不会抠出一个日子来，
  「13.5.2026」也不会被读成 2013 年。
- **「日」被空格劈成两截的不认**（2026-10-04 复核）：厂里的日期带随机空格，「2026 年 08月 1 4日」
  照字面只认得出「1」，第一版会读成 08-01——比读不出更糟（错日子会写进合同、回填到订单上、印在导出的
  合同里）。认出的日子只有一位、后面隔着空格又是一位数字再跟「日 / 号」的，整个当认不出（None），
  交给调用方的退路。只看一位跟一位：「2026.8.14 15号楼」里日子已经是两位，后面那串不可能是它的一半。
- **只认第一处，认不出就是 None**：第一处是「2026 年 13 月 40 日」这种不存在的日子、或上面那种
  劈开的日子时返回 None，**不往后找第二处**——合同那行「订货时间：… 交货时间：…」里订货时间写坏了，
  往后找就会把交货时间当成订货时间。
- 认不出时怎么办由调用方定，**各家原样保留自己写明的退路**：合同解析器写空串、任务单解析器留原文、
  AI 填表留原文、若依那条按原先的截 10 个字。本模块不替谁编一个日子（铁律 3）。
- `iso(d)` → `2026-08-14`；`zh(d)` → AI 填表那条用的写法 `2026 年 08月 14日`（2026-09-18
  「日期一律『2026 年 09月 18日』」那条，规矩写在 prompt_doc_format.md）。None 一律回空串。
  接单页按库里那一单出单据走的是 `exports_order.zh_date`（月、日前后都留空格），两种写法并存，
  本模块不管那一处。

纯函数，零 Qt、不读库、不读配置。
"""

from __future__ import annotations

import re
from datetime import date, datetime

#: 四位年份（1900～2099）：前后不许紧挨着数字；年与月、月与日之间是「年 / 月」或「. - /」，两边可以有空格
_DATE4_RE = re.compile(r"(?<!\d)((?:19|20)\d{2})\s*[.\-/年]\s*(\d{1,2})\s*[.\-/月]\s*(\d{1,2})(?!\d)")
#: 两位或四位年份（调用方开了 `two_digit_year` 才用）；四位的照样只认 1900～2099
_DATE24_RE = re.compile(
    r"(?<!\d)((?:19|20)\d{2}|\d{2})\s*[.\-/年]\s*(\d{1,2})\s*[.\-/月]\s*(\d{1,2})(?!\d)")
#: 认出的「日」只有一位、后面隔着空格又是一位数字再跟「日 / 号」：日子被空格劈开了（「08月 1 4日」）
_SPLIT_DAY_RE = re.compile(r"\s+\d\s*[日号]")


def parse(value, *, two_digit_year: bool = False) -> date | None:
    """文中第一个日子 → `date`；认不出（含不存在的日子、被空格劈开的日子）返回 None。见文件头口径。"""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value)
    if not text.strip():
        return None
    got = (_DATE24_RE if two_digit_year else _DATE4_RE).search(text)
    if not got:
        return None
    if len(got.group(3)) == 1 and _SPLIT_DAY_RE.match(text, got.end()):
        return None                  # 「1 4日」：日子被空格劈开了，认出来的「1」不是它
    year_text, month, day = got.group(1), int(got.group(2)), int(got.group(3))
    year = int(year_text)
    if len(year_text) == 2:          # 只有开了 two_digit_year 的那条正则才认得出两位年份
        year += 2000
    try:
        return date(year, month, day)
    except ValueError:
        return None


def iso(d: date | None) -> str:
    """`2026-08-14`；None 回空串。"""
    return f"{d.year:04d}-{d.month:02d}-{d.day:02d}" if d is not None else ""


def zh(d: date | None) -> str:
    """AI 填表那条的写法 `2026 年 08月 14日`（见文件头）；None 回空串。"""
    return f"{d.year} 年 {d.month:02d}月 {d.day:02d}日" if d is not None else ""
