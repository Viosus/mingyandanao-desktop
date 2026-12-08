"""行业术语库：同物异名、缩写、代号 → 标准写法（2026-12-05）。

由来
----
用户：「现在归一词典根本没有在用，考虑将其做成一个行业通用的术语对应库，之前我给过了几家公司的编号含义文件，
可否全部整理成归一词典。以及现在根本不知道归一词典有没有在各大功能里面投入使用。」

查下来：归一词典（`normalize_dict`）只有核对里「普通表格逐格比」那一处在读，库里是空的；整理、AI审单、报价、
录进 ERP、读图、明言AI 一处都没接，各自写着自己的正则与词表。拍板三条（问过，别再问）：
**随程序发 + 公司库叠加**；编号含义文件就两份（信义膜系热工参数表、一家厂自己的性能参数报告）；
**四处都接**——读原件时交给 AI、审单认代号、程序把代号写成全称、核对逐片比配置。

两层
----
1. **随程序发的那一份** `config/terms.example.yaml`：每家厂都一样的叫法（`general`）与上游大厂自己的代号
   （`scopes`，只写那家公司的资料上自己对照得出来的）。程序读的永远是模板本身（`load_template_yaml`），
   装机那天抄出去的副本不读——发版就更新。
2. **公司库的归一词典** `normalize_dict`（零 DDL，照旧那四列）：各厂自己的写法。同一个词（哪家的写法 + 原词）
   公司库里写了的以公司的为准。这一层有连接的路读库（核对、知识库页），没连接的路读本机快照
   （`<data_root>/knowledge/by_db/<库>/terms.json`，同转格式「不在转换那一刻走 RDS」的口径）。

一条术语（`Term`）
------------------
- `rel`：`same` 原词和标准写法是同一个意思；`is_a` 原词是标准写法的一种（「XETN0187」是「单银Low-E」的一种）。
- `scope`「哪家的写法」：空 = 行业通用 / 本厂自己的；写了就只在**认得出原件是这家的**时候才用
  （同一个代号两家意思不一样：一家的 C 是白玻，另一家的 C 是超白）。认法两层（`Library._usable`）：
  整份原件对上了这家的认法（`Library.active`：随程序发的 `when`，或公司库里另写的那家的名字出现在原文里），
  这家的词条全用；没对上时，这家**独有的代号**（`identify`，膜系号这种）照样认，而且同一串配置里出现了它，
  这一串里这家的短代号也认（「6CH XETN0080-T#2+12A+6CH」）。只在原文别处提了一句这家的膜系号，
  不许拿这家的「C」去读整份单据——那多半是本厂自己的写法。
- `where`：空 = 普通叫法（核对比字时整格相等才算）；`token` = 代号（前面不挨字母、后面不挨字母数字才认，
  前面挨着厚度数字照认：「6XETN0187-T#2」）；`after_thickness` = 紧跟在厚度后面才认的代号（「6CH」）。
- 公司库那四列装不下「哪家的写法」与「厚度后面」，写在原词那一格里：`〈厚〉CH〔信义〕`（`encode_variant` /
  `decode_variant`）。1.28.0 及以前的程序把它当成一个普通的词，哪儿都对不上，等于不用——不会用错。

谁在用（改这一份之前先看）
--------------------------
- 核对：`Library.maps()` → `semantics.Vocabulary`（`bll/check/orchestrate.vocabulary`、明言AI 的核对工具）；
  逐片比玻璃时 `expand_config` 先把代号写成标准写法（`bll/check/glass_diff.py`）。
- 给模型：`note_for(原文)`——原文里出现了、模型自己猜不准的代号才摆（`bll/knowledge/assemble`、收件箱读文件）。
  没有命中一个字不发，提示词逐字节不变。
- 审单：`expand_config` 之后再交给 `glass_spec.read`（膜系号认成几银、代号认成颜色）。
- 整理：`config_words` / `spell_coats` 交给 `sheet_facts.canonical_config`（产品名称里的代号由程序写成全称）。
- 录进 ERP：`erp_name`——上游大厂自己的产品结构代号（旗滨「10(C)WM(KNG178W)#2+12E(国结)+…」）照那家的写法规则
  （`structure.py`，模板里那一家的 `structure`）写成 ERP 那边的产品名再去对（`order_push.make_plan`，2026-12-08）。

口径（别改松）
--------------
1. **不猜**：术语只来自随包文件与公司库里已确认的行；待确认的不参与。带「哪家的写法」的没认出是哪家就不用。
2. 程序只换**整个代号**，数字一个不动；`after_thickness` 那一种借 `program_more.apply_words`（同「产品名称的本厂写法」）。
3. 读不出随包文件、读不到公司库都不抛：少一层术语，照旧走各功能原来的读法。

纯 bll、零 Qt、零模型。
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import unicodedata
from dataclasses import dataclass

SAME = "same"
IS_A = "is_a"

TOKEN = "token"
AFTER_THICKNESS = "after_thickness"

SHIPPED = "shipped"
COMPANY = "company"

#: 公司库里上下位那一类的 `dict_type`（只此一份：`bll/check/semantics.IS_A`；界面上叫「上下位」）
from bll.check.semantics import IS_A as IS_A_TYPE  # noqa: E402 - semantics 是纯字符串加工，不连库不碰 Qt

IS_A_KIND = "上下位"

#: 原词那一格里记「厚度后面才认」的记号、「哪家的写法」的括号
THICK_MARK = "〈厚〉"
_SCOPE_RE = re.compile(r"^(.*?)〔([^〔〕]+)〕\s*$")

#: 公司库里这几类不摆给模型（客户名另有客户资料那一套；单位是换算）
NOT_TOLD_KINDS = ("客户名", "单位")
#: 带「哪家的写法」的公司词条，代号够这么长才当它是那家独有的（原文里出现了就认作那家的）
IDENTIFY_MIN = 6

SNAPSHOT_NAME = "terms.json"
#: 给模型看的那一段的抬头（只给模型看）
NOTE_HEAD = "〔术语对照：原文里出现了下面这几个代号 / 叫法，照这里认〕"
#: 一次最多摆几条（`knowledge.yaml` 的 `terms.max_told`，`bll/knowledge/config.DEFAULTS` 同值）
MAX_TOLD = 30

_CJK_RE = re.compile(r"[一-鿿]")
_ALNUM_RE = re.compile(r"[A-Za-z0-9]")
_GROUP_SPLIT = re.compile(r"[；;]")
_WORD_SPLIT = re.compile(r"[、,，]")


def norm(text) -> str:
    """比代号用：全角转半角、字母大写。空白照留（代号前后挨不挨着字母数字要看原样）。"""
    return unicodedata.normalize("NFKC", str(text or "")).upper()


def fold(text) -> str:
    """比词用：全角转半角、大小写折叠、去掉全部空白。"""
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(text or "")).casefold())


def code_like(term: str) -> bool:
    """是不是字母数字的代号（一个汉字都没有、至少有一个字母或数字）。"""
    text = str(term or "")
    return bool(text) and not _CJK_RE.search(text) and bool(_ALNUM_RE.search(text))


def encode_variant(term: str, scope: str = "", after_thickness: bool = False) -> str:
    """公司库原词那一格怎么写：`〈厚〉CH〔信义〕`。两样都没有就是原词本身。"""
    out = str(term or "").strip()
    if after_thickness and out:
        out = THICK_MARK + out
    scope = str(scope or "").strip().replace("〔", "").replace("〕", "")
    return f"{out}〔{scope}〕" if scope and out else out


def decode_variant(variant: str) -> tuple[str, str, bool]:
    """公司库原词那一格拆成 (原词, 哪家的写法, 是不是厚度后面才认)。"""
    text = str(variant or "").strip()
    scope = ""
    m = _SCOPE_RE.match(text)
    if m:
        text, scope = m.group(1).strip(), m.group(2).strip()
    after = text.startswith(THICK_MARK)
    if after:
        text = text[len(THICK_MARK):].strip()
    return text, scope, after


@dataclass(frozen=True)
class Term:
    kind: str
    term: str
    standard: str
    rel: str = SAME
    scope: str = ""
    where: str = ""
    tails: tuple = ()
    identify: bool = False
    tell: bool = False
    source: str = SHIPPED
    status: str = "confirmed"
    id: int = 0

    @property
    def key(self) -> tuple:
        """同一条的判据：哪家的写法 + 原词 + 是不是厚度后面的（公司库里同一条顶掉随程序发的）。"""
        return fold(self.scope), fold(self.term), self.where == AFTER_THICKNESS

    def pattern(self) -> re.Pattern | None:
        """在归一过的原文（`norm`）里找这个代号的正则；普通叫法没有（照字找）。"""
        return _pattern(self.term, self.where, self.tails)


_PATTERNS: dict[tuple, re.Pattern] = {}
#: 厚度（数字，后面可带 mm / 厘）：`after_thickness` 那一种要紧跟在它后面
_THICK_RE = r"(?<![\d.A-Z])\d+(?:\.\d+)?\s*(?:MM|毫米|厘)?\s*"


def _pattern(term: str, where: str, tails: tuple) -> re.Pattern | None:
    if where not in (TOKEN, AFTER_THICKNESS):
        return None
    key = (term, where, tails)
    got = _PATTERNS.get(key)
    if got is None:
        body = re.escape(norm(term))
        if where == AFTER_THICKNESS:
            got = re.compile(_THICK_RE + "(" + body + r")(?![A-Z])")
        else:
            tail = "(?:" + "|".join(re.escape(norm(t)) for t in tails) + ")?" if tails else ""
            # 前面：代号以字母开头的不许挨着字母（挨着厚度数字照认，「6XETN0187」）；以数字开头的字母数字都不许挨
            left = r"(?<![A-Z])" if norm(term)[:1].isalpha() else r"(?<![A-Z0-9])"
            got = re.compile(left + "(" + body + tail + r")(?![A-Z0-9])")
        _PATTERNS[key] = got
    return got


@dataclass(frozen=True)
class Scope:
    """一家的写法怎么认。`when`：几条认法任一条成立就算；一条里分号隔开的几组都要出现、组里任一个词出现就算。"""

    name: str
    when: tuple = ()
    basis: str = ""
    #: 这家产品结构代号的写法规则（`bll/terms/structure.GRAMMARS` 的键；空 = 没有，2026-12-08）
    structure: str = ""

    def matches(self, folded: str) -> bool:
        return bool(folded) and any(
            rule and all(any(w in folded for w in group) for group in rule) for rule in self.when)


def _rules(raw) -> tuple:
    out = []
    for line in raw or ():
        groups = []
        for part in _GROUP_SPLIT.split(str(line or "")):
            words = tuple(w for w in (fold(x) for x in _WORD_SPLIT.split(part)) if len(w) >= 2)
            if words:
                groups.append(words)
        if groups:
            out.append(tuple(groups))
    return tuple(out)


def _entry_terms(entry, scope: str = "") -> list[Term]:
    """模板里的一条 → 几条术语（格子的意思见 `config/terms.example.yaml` 文件头）。"""
    if not isinstance(entry, dict):
        return []
    kind = str(entry.get("kind") or "").strip() or "其他"
    standard = str(entry.get("standard") or "").strip()
    if not standard:
        return []
    tails = tuple(str(t).strip() for t in entry.get("tails") or () if str(t).strip())
    identify = entry.get("identify") is True
    tell = entry.get("tell") is True
    out: list[Term] = []

    def add(words, rel: str, where: str) -> None:
        for raw in words or ():
            word = str(raw).strip()
            if not word or (rel == SAME and where == "" and fold(word) == fold(standard)):
                continue
            out.append(Term(kind=kind, term=word, standard=standard, rel=rel, scope=scope, where=where,
                            tails=tails if where == TOKEN else (), identify=identify and where == TOKEN,
                            tell=tell))

    add(entry.get("same"), SAME, "")
    add(entry.get("kinds"), IS_A, "")
    add(entry.get("codes"), SAME, TOKEN)
    add(entry.get("kind_codes"), IS_A, TOKEN)
    add(entry.get("after_thickness"), SAME, AFTER_THICKNESS)
    return out


def from_template(data) -> tuple[list[Term], dict[str, Scope]]:
    """随程序发的那一份读成 (术语, 各家的认法)。格式不对的那一条跳过。"""
    data = data if isinstance(data, dict) else {}
    terms: list[Term] = []
    scopes: dict[str, Scope] = {}
    for entry in data.get("general") or ():
        terms += _entry_terms(entry)
    for block in data.get("scopes") or ():
        if not isinstance(block, dict):
            continue
        name = str(block.get("name") or "").strip()
        if not name:
            continue
        scopes[fold(name)] = Scope(name=name, when=_rules(block.get("when")),
                                   basis=str(block.get("basis") or "").strip(),
                                   structure=str(block.get("structure") or "").strip())
        for entry in block.get("terms") or ():
            terms += _entry_terms(entry, scope=name)
    return terms, scopes


def term_of_row(row) -> Term | None:
    """公司库归一词典的一行 → 一条术语。原词或标准写法空着的不算。"""
    get = row.get if isinstance(row, dict) else (lambda k, d=None: row[k] if k in row.keys() else d)
    dict_type = str(get("dict_type") or "").strip()
    standard = str(get("standard") or "").strip()
    term, scope, after = decode_variant(get("variant") or "")
    if not term or not standard:
        return None
    rel = IS_A if dict_type == IS_A_TYPE else SAME
    kind = IS_A_KIND if rel == IS_A else (dict_type or "其他")
    code = code_like(term)
    where = AFTER_THICKNESS if after else (TOKEN if code else "")
    try:
        rid = int(get("id") or 0)
    except (TypeError, ValueError):
        rid = 0
    return Term(kind=kind, term=term, standard=standard, rel=rel, scope=scope, where=where,
                identify=bool(scope) and code and not after and len(term) >= IDENTIFY_MIN,
                tell=code and kind not in NOT_TOLD_KINDS, source=COMPANY,
                status=str(get("status") or "confirmed").strip() or "confirmed", id=rid)


class Library:
    """合好的一份术语：随程序发的 + 公司库里已确认的（同一条以公司的为准）。"""

    def __init__(self, terms=(), scopes: dict | None = None) -> None:
        self.scopes: dict[str, Scope] = dict(scopes or {})
        company = {t.key for t in terms if t.source == COMPANY and t.status != "pending"}
        self.terms: tuple[Term, ...] = tuple(
            t for t in terms
            if t.status != "pending" and (t.source == COMPANY or t.key not in company))
        self._vocab = None

    # ---- 核对的词表

    def maps(self) -> tuple[dict, dict]:
        """(同义：原词 → 标准写法, 上下位：窄 → [宽])，给 `semantics.Vocabulary`。

        带「哪家的写法」的只收那家独有的代号（`identify`：膜系号这种哪家的单据上出现都是同一个意思）；
        「C」这类几家各有各的意思的不进——词表不知道眼前是哪家的单据。"""
        syn: dict[str, str] = {}
        is_a: dict[str, list[str]] = {}
        for t in self.terms:
            if t.where == AFTER_THICKNESS or (t.scope and not t.identify):
                continue
            if t.rel == IS_A:
                is_a.setdefault(t.term, []).append(t.standard)
            else:
                syn[t.term] = t.standard
        return syn, is_a

    def _vocabulary(self):
        if self._vocab is None:
            from bll.check.semantics import Vocabulary

            self._vocab = Vocabulary(*self.maps())
        return self._vocab

    # ---- 眼前这份原件是哪几家的写法

    def active(self, text: str) -> frozenset:
        """原文认得出是哪几家的写法（回 `fold` 过的名字）。

        随程序发的那几家：原文对上了它的认法（`when`）。
        公司库里另写的「哪家的写法」：那家随程序发过认法的照上面认；没发过的，原文里出现了这个名字就算。"""
        folded = fold(text)
        if not folded:
            return frozenset()
        out = {key for key, scope in self.scopes.items() if scope.matches(folded)}
        for t in self.terms:
            key = fold(t.scope)
            if key and key not in out and key not in self.scopes and key in folded:
                out.add(key)
        return frozenset(out)

    def _identified(self, text: str) -> set:
        """这一串字里出现了哪几家独有的代号（`identify`）。"""
        upper = norm(text)
        out: set = set()
        if not upper.strip():
            return out
        for t in self.terms:
            if not t.identify or fold(t.scope) in out:
                continue
            rx = t.pattern()
            if rx is not None and rx.search(upper):
                out.add(fold(t.scope))
        return out

    def _usable(self, context: str, local: str = "") -> list[Term]:
        """眼前用得上的词条：不分哪家的；整份原件（`context`）认得出是那家的；那家独有的代号本身；
        `local`（正在读的那一串配置）里出现了那家独有的代号时，那家别的词条也用。"""
        on = set(self.active(context)) | self._identified(local)
        return [t for t in self.terms if not t.scope or t.identify or fold(t.scope) in on]

    # ---- 给模型的那一段

    def hits(self, text: str) -> list[Term]:
        """原文里出现了、要摆给模型看的那几条（照术语的先后，同一个原词只摆一次）。"""
        upper, folded = norm(text), fold(text)
        if not folded:
            return []
        out: list[Term] = []
        seen: set = set()
        for t in self._usable(text):          # 短代号只在整份原件认得出是那家的时候才摆（不看 local）
            if not t.tell or (fold(t.term), fold(t.standard)) in seen:
                continue
            rx = t.pattern()
            found = bool(rx.search(upper)) if rx is not None else fold(t.term) in folded
            if found:
                seen.add((fold(t.term), fold(t.standard)))
                out.append(t)
        return out

    def note_for(self, text: str, limit: int = MAX_TOLD) -> str:
        """接进提示词的一段；一条都没命中回空串（一个字不发）。"""
        hit = self.hits(text)[:max(1, int(limit or MAX_TOLD))]
        if not hit:
            return ""
        lines = [NOTE_HEAD]
        for t in hit:
            what = f"{t.standard} 的一种" if t.rel == IS_A else t.standard
            where = "（紧跟在厚度后面时）" if t.where == AFTER_THICKNESS else ""
            whose = f"（{t.scope}的写法）" if t.scope else ""
            lines.append(f"- 「{t.term}」{where}：{what}{whose}")
        return "\n".join(lines)

    # ---- 程序把代号写成标准写法

    def config_words(self, context: str, config: str = "") -> list[dict]:
        """产品名称里「厚度后面的代号」怎么写（`sheet_facts.canonical_config(words=)` 要的 [{find, replace, where}]）。
        `context`：整份原文；`config`：眼前这一串配置（认是哪家的写法用，见 `_usable`）。
        过不了「产品名称的本厂写法」那道校验的不交（带数字的、太长的）。"""
        from bll.rules.program_more import validate

        out: list[dict] = []
        for t in self._usable(context, config):
            if t.where != AFTER_THICKNESS or t.rel != SAME:
                continue
            word = {"find": t.term, "replace": t.standard, "where": AFTER_THICKNESS}
            if not validate("config_word", word):
                out.append(word)
        return out

    def _is_coat(self, t: Term) -> bool:
        """是不是镀膜代号（膜系号）：代号那一类、标准写法照这份术语库自己的上下位是镀膜玻璃的一种
        （「单银Low-E」「双银」「阳光控制镀膜」…），不靠类别那一格的名字。"""
        if t.where != TOKEN:
            return False
        vocab = self._vocabulary()
        return vocab.normalize(t.standard) == vocab.normalize("镀膜玻璃") or vocab.is_a(t.standard, "镀膜玻璃")

    def spell_coats(self, piece: str, context: str = "") -> str:
        """一片玻璃里认得的膜系号写成它是哪一种镀膜（「8XETN0080-T钢化」→「8单银Low-E钢化」），号外面那对括号一起拿掉。
        整理页写产品名称用（`sheet_facts._strip_name_extras`）：膜系号本来就不写进产品名称，认得的写成几银，
        不认得的照旧只写「Low-E」。没有认得的号原样交回。"""
        usable = [t for t in self._usable(context, piece) if self._is_coat(t)]
        return _replace_tokens(str(piece or ""), usable, unwrap=True) if usable else str(piece or "")

    def erp_name(self, config: str, context: str = ""):
        """上游大厂自己的产品结构代号写成 ERP 产品名（`structure.Expanded`：名字、胶深、产品特征）：原文（`context`）认得出是
        那家的（`active`）、那家有写法规则（`structure`）、整串都读得懂才写；不然回 None（照原样去对，对不上摆候选）。"""
        from bll.terms import structure

        for key in sorted(self.active(context)):
            grammar = structure.GRAMMARS.get(getattr(self.scopes.get(key), "structure", "") or "")
            got = grammar(config) if grammar is not None else None
            if got is not None:
                return got
        return None

    def expand_config(self, config: str, context: str = "") -> str:
        """一串玻璃配置里认得出的代号写成标准写法，交给各功能原来的读法去读（审单、核对）。

        只换两样：厚度后面的代号（「6CH」→「6超白」）、代号那一类（「XETN0187-T」→「单银Low-E」，连同前面的空白与
        后面可带的尾巴）。数字一个不动；认不出是哪家写法的、没登记的代号原样留着。全角转半角是唯一的副作用。"""
        text = unicodedata.normalize("NFKC", str(config or ""))
        if not text.strip():
            return text
        usable = self._usable(context, config)
        words = [{"find": t.term, "replace": t.standard, "where": AFTER_THICKNESS}
                 for t in usable if t.where == AFTER_THICKNESS and t.rel == SAME]
        if words:
            from bll.rules.program_more import apply_words

            text = apply_words(text, words)
        # 行业通用的那几个字母代号（TP / HS / Ar）各功能的读法本来就认，不在这里换
        return _replace_tokens(text, [t for t in usable if t.where == TOKEN and (t.scope or t.source != SHIPPED)])


def _replace_tokens(text: str, terms, *, unwrap: bool = False) -> str:
    """把一串字里的代号换成标准写法（连同代号前面的空白与后面可带的尾巴）。`unwrap`：号外面那对括号一起拿掉
    （全角半角都算）。**别的字一个不动**：找的时候看 `norm`（全角转半角、大写）之后的那一份，换的时候照位置换原串——
    没有认得的代号时原串逐字交回（全角括号不许顺手变成半角：整理页拿它写产品名称）。"""
    text = str(text or "")
    for t in terms:
        rx = t.pattern()
        if rx is None:
            continue
        upper = norm(text)
        if len(upper) != len(text) or not rx.search(upper):
            continue                    # 归一之后长度变了的（「㎡」这类）位置对不上，不换
        out, last = [], 0
        for m in rx.finditer(upper):
            start, end = m.start(1), m.end(1)
            if start < last:
                continue
            if unwrap and start > last and upper[start - 1] == "(" and end < len(upper) and upper[end] == ")":
                start, end = start - 1, end + 1
            while start > last and text[start - 1].isspace():
                start -= 1
            out.append(text[last:start])
            out.append(t.standard)
            last = end
        out.append(text[last:])
        text = "".join(out)
    return text


# ---------------------------------------------------------------- 取这家厂现在的术语库

_LOCK = threading.Lock()
_SHIPPED: dict = {"sig": None, "terms": [], "scopes": {}}
_SNAP: dict = {"sig": None, "rows": []}


def _shipped() -> tuple[list[Term], dict[str, Scope]]:
    """随程序发的那一份（按文件的改动时间与大小记着，没变不重读）。读不出回空。"""
    try:
        from bll import config

        path = config._CONFIG_DIR / "terms.example.yaml"      # noqa: SLF001 - 模板在哪儿只此一处
        st = path.stat()
        sig = (str(path), st.st_mtime_ns, st.st_size)
        with _LOCK:
            if _SHIPPED["sig"] == sig:
                return list(_SHIPPED["terms"]), dict(_SHIPPED["scopes"])
        terms, scopes = from_template(config.load_template_yaml("terms"))
        with _LOCK:
            _SHIPPED.update(sig=sig, terms=list(terms), scopes=dict(scopes))
        return terms, scopes
    except Exception as exc:  # noqa: BLE001 - 读不出只是少一层术语
        print(f"[terms] 随程序发的术语库没读出来：{exc!r}", file=sys.stderr, flush=True)
        return [], {}


def _snapshot_path():
    try:
        from bll.knowledge import snapshot

        shared = snapshot.shared_dir()
        return shared / SNAPSHOT_NAME if shared is not None else None
    except Exception:  # noqa: BLE001
        return None


def _plain_rows(rows) -> list[dict]:
    out = []
    for r in rows or ():
        row = dict(r) if not isinstance(r, dict) else r
        out.append({"id": row.get("id"), "dict_type": str(row.get("dict_type") or ""),
                    "variant": str(row.get("variant") or ""), "standard": str(row.get("standard") or ""),
                    "status": str(row.get("status") or "confirmed")})
    return out


def _write_snapshot(rows: list[dict]) -> None:
    """公司库那一层写成本机快照（内容没变不写）。写不下去不抛。"""
    target = _snapshot_path()
    if target is None:
        return
    try:
        body = json.dumps({"rows": rows}, ensure_ascii=False, indent=1)
        if target.is_file() and target.read_text(encoding="utf-8") == body:
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f"{target.name}.{os.getpid()}-{threading.get_ident()}.tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(body)
        os.replace(tmp, target)
    except Exception as exc:  # noqa: BLE001
        print(f"[terms] 术语快照没写成（不影响本次）: {exc!r}", file=sys.stderr, flush=True)


def _read_snapshot() -> list[dict]:
    target = _snapshot_path()
    if target is None or not target.is_file():
        return []
    try:
        st = target.stat()
        sig = (str(target), st.st_mtime_ns, st.st_size)
        with _LOCK:
            if _SNAP["sig"] == sig:
                return list(_SNAP["rows"])
        rows = [r for r in (json.loads(target.read_text(encoding="utf-8")).get("rows") or [])
                if isinstance(r, dict)]
        with _LOCK:
            _SNAP.update(sig=sig, rows=list(rows))
        return rows
    except (OSError, ValueError, AttributeError):
        return []


def company_rows(conn) -> tuple[list[dict], str]:
    """公司库归一词典全表（含待确认的）。回 (行, 没读成的原因)；读成了顺手刷本机快照。"""
    try:
        from bll.store.normalize_dict import list_entries

        rows = _plain_rows(list_entries(conn))
    except Exception as exc:  # noqa: BLE001 - 表读不到就只用随程序发的那一份
        from bll import errtext

        return [], errtext.said(exc)
    _write_snapshot(rows)
    return rows, ""


def listing(rows) -> list[dict]:
    """知识库「归一词典」那张表摆的每一行：公司库的在前（照读回来的先后），随程序发的在后（公司库里已确认的
    同一条顶掉的那几条不摆）。每行 {id, kind, scope, term, standard, status, source}：随程序发的 id 是 0、
    status 是 `shipped`；「厚度后面才认」的原词前面带着「〈厚〉」。电脑版与网页版同一份。"""
    out: list[dict] = []
    taken: set = set()
    for r in rows or ():
        row = dict(r) if not isinstance(r, dict) else r
        t = term_of_row(row)
        status = str(row.get("status") or "confirmed").strip() or "confirmed"
        try:
            rid = int(row.get("id") or 0)
        except (TypeError, ValueError):
            rid = 0
        if t is None:
            out.append({"id": rid, "kind": str(row.get("dict_type") or ""), "scope": "",
                        "term": str(row.get("variant") or ""), "standard": str(row.get("standard") or ""),
                        "status": status, "source": COMPANY})
            continue
        if status != "pending":
            taken.add(t.key)
        out.append({"id": rid, "kind": t.kind, "scope": t.scope,
                    "term": (THICK_MARK if t.where == AFTER_THICKNESS else "") + t.term,
                    "standard": t.standard, "status": status, "source": COMPANY})
    for t in _shipped()[0]:
        if t.key in taken:
            continue
        out.append({"id": 0, "kind": IS_A_KIND if t.rel == IS_A and t.where == "" else t.kind, "scope": t.scope,
                    "term": (THICK_MARK if t.where == AFTER_THICKNESS else "") + t.term,
                    "standard": f"{t.standard} 的一种" if t.rel == IS_A else t.standard,
                    "status": SHIPPED, "source": SHIPPED})
    return out


def refresh(conn) -> None:
    """公司库的归一词典改过之后、刷知识快照的时候调：把那一层写成本机快照。"""
    company_rows(conn)


_LIB: dict = {"sig": None, "lib": None}


def library() -> Library:
    """这家厂现在的术语库：随程序发的 + 本机快照里公司库的那一层（**不连库**，同转格式那条路）。永不抛。
    两份文件都没变就交回上一次合好的那一份（审单一单几百行配置，每行都要问它）。"""
    terms, scopes = _shipped()
    rows = _read_snapshot()
    with _LOCK:
        sig = (_SHIPPED["sig"], _SNAP["sig"] if rows else None)
        if _LIB["lib"] is not None and _LIB["sig"] == sig and sig[0] is not None:
            return _LIB["lib"]
    company = [t for t in (term_of_row(r) for r in rows) if t is not None]
    lib = Library(list(terms) + company, scopes)
    with _LOCK:
        _LIB.update(sig=sig, lib=lib)
    return lib


#: 公司库那一层没读到时核对那一句的开头（后面接原因；随程序发的那一份照用）
VOCAB_MISSED = "这一次没用上知识库「归一词典」里本厂的词条："


def vocabulary(conn=None):
    """核对用的语义词表：随程序发的 + 公司库里已确认的。回 (`semantics.Vocabulary`, 公司库那一层没读到时的那一句)。

    `conn` 给了读公司库；读不到（表没建、连接坏了）退回本机快照并把原因交回去——**要说出来**：
    只用了随程序发的那一份却不说，核对的措辞会像查过本厂的词典一样（2026-09-17 那条教训）。"""
    from bll.check.semantics import Vocabulary

    terms, scopes = _shipped()
    why = ""
    if conn is not None:
        rows, why = company_rows(conn)
        if why:
            rows = _read_snapshot()
    else:
        rows = _read_snapshot()
    company = [t for t in (term_of_row(r) for r in rows) if t is not None]
    lib = Library(list(terms) + company, scopes)
    return Vocabulary(*lib.maps()), (VOCAB_MISSED + why if why else "")


def note_for(text: str) -> str:
    """原文里出现的代号对照（接进提示词；没命中回空串）。只读本机，不连库。"""
    if not str(text or "").strip():
        return ""
    try:
        from bll.knowledge.config import settings

        limit = int((settings().get("terms") or {}).get("max_told") or MAX_TOLD)
    except Exception:  # noqa: BLE001
        limit = MAX_TOLD
    try:
        return library().note_for(text, limit)
    except Exception as exc:  # noqa: BLE001 - 术语对照出错绝不能拦住主业务
        print(f"[terms] 术语对照没拼出来：{exc!r}", file=sys.stderr, flush=True)
        return ""


def erp_name(config: str, context: str = ""):
    """上游大厂的产品结构代号写成 ERP 产品名（`Library.erp_name`；只读本机，不连库；出错回 None）。"""
    try:
        return library().erp_name(config, context)
    except Exception as exc:  # noqa: BLE001 - 写不成就照原样去对，绝不能拦住录 ERP
        print(f"[terms] 产品结构代号没写成 ERP 产品名：{exc!r}", file=sys.stderr, flush=True)
        return None


def expand_config(config: str, context: str = "") -> str:
    """一串玻璃配置里认得出的代号写成标准写法（只读本机，不连库；出错原样交回）。"""
    try:
        return library().expand_config(config, context)
    except Exception as exc:  # noqa: BLE001
        print(f"[terms] 代号没展开：{exc!r}", file=sys.stderr, flush=True)
        return str(config or "")


__all__ = ["SAME", "IS_A", "TOKEN", "AFTER_THICKNESS", "SHIPPED", "COMPANY", "IS_A_TYPE", "IS_A_KIND", "THICK_MARK",
           "Term", "Scope", "Library", "norm", "fold", "code_like", "encode_variant", "decode_variant",
           "from_template", "term_of_row", "company_rows", "listing", "refresh", "library", "vocabulary",
           "VOCAB_MISSED", "note_for", "expand_config", "erp_name"]
