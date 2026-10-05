"""把「转换规则」那份知识库拆成一条条条目，再原样拼回去。

2026-09-18 用户：「修改规则一栏显示了裸露的 prompt，应该按序号显示为一条条的条目，
可以选择新增或者删除条目。」——在此之前那扇窗直接摆一个大文本框，
里面是发给模型的原始 markdown，厂里的人看到的是一堆 `##`、反引号和缩进。

**2026-09-30 起只剩迁移在用**：转换规则并进 AI 规则库、规则窗撤掉之后，这里只给
`bll/knowledge/migrate_rules.py` 拆旧的 `prompt_doc_format.md`（`parse` / `uses_ordinals`）；
`build` 留着是往返用例的对照（拆错一行，迁过去的就是半条规则）。规则窗用的编辑件
（`make_entry` / `set_entry_text` / `NEW_BODY` / `_cn_number`）2026-10-04 卡顿与瘦身第五波删了：
规则窗删掉那天它们就没了调用方，连用例都一起删了。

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
删掉一条就跟着把序号顺下来，会把那些指路悄悄指到别的条上去。序号是正文的一部分，原样留着。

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
