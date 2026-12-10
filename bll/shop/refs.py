"""任务单行的加工要求里的「图号」怎么读、怎么比（2026-12-02）。

任务单每一行的加工要求里写着这一片的加工图：`图号：BLJG-201`。样例 1653 行里 548 行有，写法不止一种：
`图号：BLJG-201`、`图号BLJG-201`（没有冒号）、`图号：飞边FKJG-106J`（前面带一个工艺词）、`图号: A-01/A-02`（两张）。
核对规则里那条 `图号[：:]\\s*([A-Za-z0-9\\-]+)` 漏掉其中一成，所以这里另写一份宽的，只给车间对图用（不动核对的判据）。

- `refs_in`：一段加工要求里的全部图号（去重、照出现的先后）。
- `candidates`：一个图号拿去对图框图号时的几种写法——原样、去掉开头的汉字（「飞边FKJG-106J」→「FKJG-106J」）。
  对图一律**整词相等**（`norm`之后），不做子串匹配：BLJG-1 不许对上 BLJG-10。

纯 bll，只 import 标准库。
"""

from __future__ import annotations

import re
import unicodedata

_REF_RE = re.compile(r"图\s*号\s*[：:]?\s*([^\s，,；;。、（(）)]+)")
_SPLIT_RE = re.compile(r"[/／\\]")
_LEAD_CJK_RE = re.compile(r"^[一-鿿]+")
_HAS_ALNUM_RE = re.compile(r"[A-Za-z0-9]")
_MAX_LEN = 40


def norm(text) -> str:
    """图号怎么比：全角折半角、去空白、大写。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or ""))).upper()


def refs_in(text) -> list:
    """一段加工要求里写着的图号。带「/」的拆成几张；没有字母数字的（「图号：见图」）不算。"""
    out: list = []
    for m in _REF_RE.finditer(unicodedata.normalize("NFKC", str(text or ""))):
        for part in _SPLIT_RE.split(m.group(1)):
            ref = norm(part)
            if ref and len(ref) <= _MAX_LEN and _HAS_ALNUM_RE.search(ref) and ref not in out:
                out.append(ref)
    return out


def candidates(ref) -> list:
    """一个图号拿去对图框图号时试哪几种写法：原样，再试去掉开头那几个汉字的。"""
    ref = norm(ref)
    if not ref:
        return []
    out = [ref]
    bare = _LEAD_CJK_RE.sub("", ref)
    if bare and bare != ref and _HAS_ALNUM_RE.search(bare):
        out.append(bare)
    return out
