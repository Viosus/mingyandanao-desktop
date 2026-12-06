"""价目表三处搜索的判据（2026-12-06 用户：「现在条目太多，需要有搜索条目的功能」）。

报价页「价目表」那一段的流动价格、加工费、约定价三个页签各能搜条目；电脑版、网页版、明言AI 的搜价目表都调这里，
判据只此一份：

- 一段字先折一下再比：NFKC（全角半角、兼容字）+ casefold（大小写）+ 去掉全部空白——「６ 超白」与「6超白」是一回事；
- 搜索词按空白拆成几个词，**每个词都要有**才算搜到（「6超白 12A」搜得到「6超白钢化+12A+6超白钢化」；
  只当一整串比就搜不到）；空的搜索词 = 不筛；
- 一行拿哪几段字去比由调用方给（`texts(row)`），各段之间不连着比——上一段的尾巴和下一段的头拼不成一个词。

**搜哪几段**定在各自的 bll 模块里，两端同一份：流动价格搜类别名、种类、品牌名、「其他」的成员名（不搜价：不然双击改完价，
那一行自己就从结果里消失了，`brand_table.flat_rows`）；加工费搜「哪一格」与「厂家」（`books.COST_FIND_COLS`）；
约定价搜价目表名、给谁用、每一条读成的那一句（`agreed.page` / `agreed.hit_row`：一条可以连着它所在价目表的名字一起对，
但至少一个词要落在这一条自己身上）。

纯标准库、零 Qt。
"""

from __future__ import annotations

import unicodedata

#: 几段字之间垫的那一个字（折过的字里不会有它：空白都去掉了）
_GAP = "\n"


def fold(text) -> str:
    """一段字折成比的时候用的样子：NFKC + casefold + 去掉全部空白。"""
    return "".join(unicodedata.normalize("NFKC", str(text or "")).casefold().split())


def terms(query) -> tuple:
    """搜索词 → 要找的几个词（按空白拆、各自折过、去重、照写的先后）。空的 = 不筛。"""
    out: list = []
    for word in unicodedata.normalize("NFKC", str(query or "")).split():
        word = fold(word)
        if word and word not in out:
            out.append(word)
    return tuple(out)


def hit(texts, want: tuple) -> bool:
    """这几段字里是不是每个词都有。`want` 是 `terms()` 交的；空的恒算搜到。"""
    if not want:
        return True
    hay = _GAP.join(fold(t) for t in (texts or ()))
    return all(w in hay for w in want)


def keep(rows: list, query, texts) -> list:
    """留下搜得到的那几行（先后不变）。`texts(row)` 交这一行拿去比的几段字；搜索词空着原样交回（新的一份列表）。"""
    want = terms(query)
    if not want:
        return list(rows or [])
    return [r for r in (rows or []) if hit(texts(r), want)]


__all__ = ["fold", "terms", "hit", "keep"]
