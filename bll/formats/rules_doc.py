"""把「转换规则」那份知识库拆成一条条条目，再原样拼回去。

2026-09-18 用户：「修改规则一栏显示了裸露的 prompt，应该按序号显示为一条条的条目，
可以选择新增或者删除条目。」——在此之前那扇窗直接摆一个大文本框，
里面是发给模型的原始 markdown，厂里的人看到的是一堆 `##`、反引号和缩进。

**最要紧的一条：往返不许丢内容。**
这份文件装的是厂里的人一条条攒出来的规矩（需方怎么认、日期怎么写、哪几条不往合同上印），
解析再重组要是丢一行，丢的就是别人现场踩出来的经验，而且**没有任何一处会报错**
——下一次转出来的单据只是「格式有点不对」，没人会想到是编辑器吃掉的。
所以这里的做法是**只给行分组，不改写任何一行**：`parse` 把行分到「文件开头 / 每一节 /
每一条」几个筐里，`build` 按原顺序把筐倒回去。

**准确的不变量**（别把它说大了——说了没做到的话比没说更糟）：
**每一行的内容逐字保留、顺序不变**；归一的只有两样——**CRLF 行尾变成 LF**，
**文件末尾没有换行的补一个**。都只动空白、不动内容，而且**跑第二遍一个字符都不再动**
（末尾那几个空行原样保留——第一版用 `"\n".join` 会每跑一遍吃掉一个，
用例当场抓到，改成了逐行带换行）。真文件上是逐字相同的，`tests/test_rules_doc.py` 钉着。

**条目怎么切**（按人在文件里看到的样子，不是按 markdown 语法）：
- 一节里只要出现过「一、」「二、」这种中文序号开头的行，就**只按它们切**
  ——那几行下面的 `- ` 是这一条的细则，不该各自成条；
- 一节里没有中文序号（`order` / `statement` 就是这样），才按顶格的 `- ` 切。

**不替人重排序号**：正文里有「按上面第四条排好」「照 common 第四条排」这种互相指路的说法，
删掉一条就跟着把序号顺下来，会把那些指路悄悄指到别的条上去。序号是正文的一部分，
界面上另给一列显示用的编号（1 / 2 / 3），两者互不相干。

纯 bll：零 Qt、不联网、不落库。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

#: 一节的开头。`## <键> <中文标题>`，解析只认第一个词（与 `ai_form._sections` 同一口径）
_SECTION_RE = re.compile(r"^##\s+(\S+)\s*(.*)$")

#: 中文序号开头的一行：「一、」「二、」「一之二、」。**只认顶格的**，缩进的是细则
_ORDINAL_RE = re.compile(r"^[一二三四五六七八九十百零〇]+(?:之[一二三四五六七八九十]+)?[、.]")

#: 顶格的条目符号
_BULLET_RE = re.compile(r"^-\s+\S")

#: 新增一条时的正文（人一看就知道该往哪儿写）。**开头那个记号由 `make_entry` 按这一节
#: 的切法补**——少了它，这一条下次解析时会被并进上一条，加了等于没加，而且不会报错。
NEW_BODY = ("新的一条规矩：写给模型看，一条一行、说人话。\n"
            "- 依据：（从哪一单、哪两份文件比出来的；只有一份样本就写「样本 1 份」）")

_CN_DIGITS = "零一二三四五六七八九"


def _cn_number(n: int) -> str:
    """1→一、10→十、11→十一、21→二十一。只管到 99，够用（一节几十条已经很多了）。"""
    if n <= 0:
        return "一"
    if n < 10:
        return _CN_DIGITS[n]
    if n < 20:
        return "十" + (_CN_DIGITS[n % 10] if n % 10 else "")
    if n < 100:
        return _CN_DIGITS[n // 10] + "十" + (_CN_DIGITS[n % 10] if n % 10 else "")
    return str(n)


@dataclass
class Entry:
    """一条规矩。`lines` 是它在文件里占的那几行，**逐字保留**。"""

    lines: list[str] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    @property
    def label(self) -> str:
        """列表里显示的那一行：第一行非空的内容，**把 markdown 记号擦掉**。

        用户点名要改掉的就是「裸露的 prompt」——列表里摆着 `**加粗**` 和反引号，
        看着还是一段代码。**只擦显示用的这一份**：`lines` 里那些记号一个字符都不动，
        它们是发给模型的正文（强调是有意写的），擦掉就等于把规矩改了。
        """
        for line in self.lines:
            got = line.strip()
            if not got:
                continue
            got = re.sub(r"^[-*]\s+", "", got)
            got = got.replace("**", "").replace("`", "")
            return got
        return "（空的一条）"


@dataclass
class Section:
    """一节 = 一种版式的规矩。`key` 就是版式的 key（common / contract / …）。"""

    key: str = ""
    title: str = ""
    header: str = ""                       # `## …` 那一行，逐字保留
    lead: list[str] = field(default_factory=list)   # 节名与第一条之间的那几行
    entries: list[Entry] = field(default_factory=list)

    @property
    def label(self) -> str:
        return f"{self.key}　{self.title}".strip()


@dataclass
class RulesDoc:
    """整份文件。`head` 是第一个 `##` 之前的那一段（写给改文件的人看的说明）。"""

    head: list[str] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)

    def section(self, key: str) -> Section | None:
        return next((s for s in self.sections if s.key == key), None)


def _split_entries(body: list[str]) -> tuple[list[str], list[Entry]]:
    """一节的正文 → (节名下面那几行, 一条条条目)。**只分组，不改写**。"""
    starts = [i for i, ln in enumerate(body) if _ORDINAL_RE.match(ln)]
    if not starts:
        starts = [i for i, ln in enumerate(body) if _BULLET_RE.match(ln)]
    if not starts:
        return list(body), []
    lead = list(body[:starts[0]])
    entries: list[Entry] = []
    for n, at in enumerate(starts):
        end = starts[n + 1] if n + 1 < len(starts) else len(body)
        entries.append(Entry(lines=list(body[at:end])))
    return lead, entries


def parse(text: str) -> RulesDoc:
    """把整份 md 拆开。永不抛——拆不出节就整份当 `head`（那时界面上一条都不显示，
    而不是把人的文件吃掉）。"""
    lines = (text or "").splitlines()
    doc = RulesDoc()
    at = 0
    while at < len(lines) and not _SECTION_RE.match(lines[at]):
        doc.head.append(lines[at])
        at += 1
    while at < len(lines):
        got = _SECTION_RE.match(lines[at])
        header = lines[at]
        key, title = (got.group(1), got.group(2).strip()) if got else ("", "")
        at += 1
        body: list[str] = []
        while at < len(lines) and not _SECTION_RE.match(lines[at]):
            body.append(lines[at])
            at += 1
        lead, entries = _split_entries(body)
        doc.sections.append(Section(key=key, title=title, header=header,
                                    lead=lead, entries=entries))
    return doc


def build(doc: RulesDoc) -> str:
    """拼回去。与 `parse` 严格互逆（只要没人动过内容）。"""
    out: list[str] = list(doc.head)
    for sec in doc.sections:
        out.append(sec.header)
        out.extend(sec.lead)
        for entry in sec.entries:
            out.extend(entry.lines)
    # **每行各带一个换行，别用 `"\n".join`**：join 的写法会把「末尾那几个空行」
    # 每跑一遍就吃掉一个（用例当场抓到的），于是人每开一次这扇窗、文件就被磨掉一行空白。
    # 这个写法对「末尾本来就有换行」的文件是逐字还原，对没有换行的补一个，且跑第二遍不再动。
    return "".join(line + "\n" for line in out)


def uses_ordinals(sec: Section) -> bool:
    """这一节是按中文序号切的，还是按顶格 `- ` 切的。"""
    return any(entry.lines and _ORDINAL_RE.match(entry.lines[0]) for entry in sec.entries)


def make_entry(sec: Section) -> Entry:
    """给这一节造一条新的，**开头那个记号跟着这一节的切法走**。

    2026-09-18 用例当场抓到的：新条目若以普通文字开头，在按序号切的那种节里
    **会被并进上一条**——列表上看着加了一条，存完再打开就没了，而且一处都不会报错。
    所以序号节补「N、」、条目节补「- 」。
    **序号只是新造这一条的起手**，别处的序号一个字都不动（正文里有「按上面第四条」
    这种互相指路的说法）；号码撞了人一眼看得见，自己改就是了。
    """
    if not uses_ordinals(sec):
        # 按 `- ` 切的节里，新条目的第二行「- 依据：」也是顶格条目符号，会被切成**第二条**
        # （2026-09-23 修掉换节写错节那个 bug 之后才暴露：原先 order 那一节先被 common 的
        # 序号条目顶掉、变成按序号切，用例是靠那个 bug 过的）。缩进两格就是这一条的细则。
        body = NEW_BODY.replace("\n- ", "\n  - ")
        return Entry(lines=("- " + body).split("\n") + [""])
    if uses_ordinals(sec):
        head = _cn_number(len(sec.entries) + 1) + "、"
    else:
        head = "- "
    return Entry(lines=(head + NEW_BODY).split("\n") + [""])


def set_entry_text(entry: Entry, text: str) -> None:
    """人在编辑框里改完一条：换掉它占的那几行。

    **末尾那个空行留着**——条与条之间靠它隔开，吃掉之后存回去的文件会越来越挤，
    而且下一次解析仍然认得出来，所以不会有任何一处报错（那正是最难发现的那种走样）。
    """
    lines = (text or "").rstrip("\n").split("\n")
    had_blank = bool(entry.lines) and not entry.lines[-1].strip()
    entry.lines = lines + ([""] if had_blank else [])
