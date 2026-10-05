"""把各人自己那份「个人转换规则」迁进规则库（2026-09-30 用户拍板）。

由来：用户 2026-09-30「个人转换规则是完全弃用的，这个东西不应该独立于 ai 规则存在」；
问「别的电脑上各人自己改过的那份怎么处理」，拍板**「升级后自动交成待确认的提议」**。

旧的那份在哪
------------
- 每台机器 `<data_root>/config/prompt_doc_format.md`（规则窗改的就是它，`## common` / `## contract` …
  分节、节里「一、二、」分条，格式见 `bll/formats/rules_doc.py`）；
- 0.10.0 起还有一份存在公司库 `erpf_doc_rules`（一人一行，规则窗「与公司库同步」推上去的）。

怎么迁
------
1. 两份都读，按旧格式拆成一条条（带序号的节按序号切；`order` / `statement` 这种按 `- ` 写的节
   **整节算一条**——随程序发的那一条就是整节并起来的，拆开交上去会把另一半盖没）。
2. **出厂原样的条目不交**：随程序发过的每一个版本（git 里 6 个）里出现过的条目，归一之后算指纹
   （`legacy_rule_hashes.SHIPPED`）；指纹对得上 = 这个人没改过，新版随包的那条已经替它了。
3. 改过的、新加的，交成**待确认的公司共享规则**（`kind = rule`、`feature = format`，版式按节名），
   由有「审核确认」权限的人确认。旧模板里就有的那几条用随包规则的 slug，确认之后**盖住**随包那一条
   （见下面「按位置认要过一道」）；新加的另起 slug。库里已经有一模一样的（别人先交过）就不再交，
   **驳回过的也不再交**（第 6 步）。
4. 正文里「第四条」「common 第四条」这种按旧序号互相指的话，换成那一条的标题——规则一条条挑，
   编号每次都会变，按序号指一定指错。换过的在来源里写一句。
5. **全部交成了才收尾**：本机那份改名 `.migrated-<日期>.bak`（留底、不删），公司库那一行不动，
   在 `<data_root>/config/rules_migrated.json` 记下这个人已经迁过。交的时候库出了错（表没建 / 没权限 /
   网断）就**什么都不改**，下次再试——宁可多试几次，不能丢一条。
6. 驳回过的提议（`store.reject_pending` / 二选一驳回 / 删掉待确认的规则，都在 `change_log` 记了
   `kb_rule_reject`，改后 = 正文）按正文的指纹跳过：别的电脑再迁一遍同样的内容，审核的人不用再驳一次。

纯 bll、零 Qt；启动时与设置页登录成功之后各在后台线程里跑一次（`bll/knowledge/startup.py`）。

2026-10-04 修补（审计 s4 / 序号撞号 / s1 边角，评审「没有只查不交」「启动与登录后可能同时跑」；用户拍板四条都按推荐）
--------------------------------------------------------------------------------------------
- **按位置认要过一道**：旧规则窗「新增一条」的序号是「这一节现有条数 + 1」，删过几条再新增就和出厂的某一条撞号
  ——审计实跑：新写的「送货地址照原件抄」挂到了 `fmt-delivery-date` 上，确认之后「交货时间原件没写就填 null」
  从填合同的规则里静默消失，AI 查冲突也查不出来（话题不同）。现在 `LEGACY_SLUGS` 只在两种情况下用：这一条的
  **标题**和那个位置出厂过的某一版逐字相同，或者**正文**（归一之后）和某一版的相似度过半（difflib）；否则按
  标题另起 slug。用了随包 slug 的，来历里写「确认后会接替随程序发的「…」」——审核的人看得见它要顶掉谁。
  出厂过的标题与正文在 `legacy_rule_hashes.LEGACY_TITLES / LEGACY_BODIES`（生成器 `tools/make_legacy_rule_hashes.py`），
  **只存指纹不存原文**：旧版本里写着某一家厂的客户名与红章对照（2026-09-28 挪出模板的那些），这份模块随程序
  发给每一家厂（「随包的东西只写每家厂都适用的」那条边界）。正文按字存短指纹，相似度照样逐字算。
- **来历带电脑名**（`socket.gethostname()`）：同一个人两台电脑交上来的，审核时分得清是哪台。
- **单机时迁过一次、后来才接上公司库的**：那时交进的是本机 SQLite，本机文件也改了名，之后连公司库什么都不交
  （审计 s4b）。标记多一格 `targets`（这台电脑上那份旧规则交进过哪几家公司库）：标记里「（本机）」真迁过、
  现在登录着连的是公司库、`targets` 里还没有这家，就从最新的 `.migrated-*.bak` 再走一遍计划（库里已有的、
  驳回过的自动跳过）。**老标记**（0.11～0.12 写的，没有 `targets`）里按人记过、真迁过的，一律当已迁过公司库
  （通配 `*`），不重读——第一台 10-01 那种；只记了「没有可迁的」不算迁过。单机时又迁了一份新的，`targets` 清空。
- **进程内一把锁**：启动时那一条线程与设置页登录成功后那一条可能同时跑，两边都在对方插入之前算好了已有指纹，
  同一份文件就交两遍（第二份 slug 补成 -2；本机 SQLite 上则是后写的那一条撞「库被锁住」没迁成）。锁里重读标记、
  重算已有指纹；同一进程、同一份数据盘、同一个登录名（连同一家公司库）迁成过一次就不再跑。从文件导入也走这把锁。
- **跨进程再一把**（2026-10-04 复核，两份真进程实跑复现过）：程序没有单实例闸门（双击两次、装完勾了「运行」又点了
  桌面图标），两份进程各自的那把进程内锁互相看不见，升级后第一次启动时同一份旧规则照样交两遍。`process_lock`
  在数据盘 config 下的 `rules_migrate.lock` 上加系统的文件锁（Windows `msvcrt.locking`、别处 `fcntl.flock`），
  拿着它的那份程序退出——哪怕是崩了——锁就放开，不会留下解不开的锁；后来的那份等它迁完（最多 `LOCK_WAIT_S` 秒）
  再重读标记，本机那份已经改了名、标记也记了，什么都不交。
- **驳回过的不看「指着哪一条」**（2026-10-04 复核）：第 4 步把「第四条」换成了被指的那一条的标题，各台电脑上那一条
  标题不一样，换出来的正文就不一样——驳回记下的是甲机换过的那一份，乙机原文逐字相同的同一条按指纹认不出、又交上来
  一次。比「驳回过没有」时两边的指路都换成同一个记号再比（`ref_free` / `loose_fingerprint`）；「库里已经有了」那一道
  不放宽（两条只差指着哪一条的，交上来由程序认版本、人二选一）。
- **从文件导入旧规则**（知识库「AI 规矩」页签的「从文件导入」认得旧格式就走这里）：用户原话「没法确认另外一台
  机子上是否有冲突的规则」——所以**先预检、不落库**（`preview_legacy`）：会交哪几条（标题、正文、slug、会不会
  接替随包规则）、几条出厂原样、几条库里已有、几条之前被驳回过、程序查得出的「同一条规则的两个版本」；模型可用时
  把这几条当内存里的待确认规则，连同库里待确认与已生效的规则让 AI 按意思查一遍冲突。人点「交上去」才
  `import_legacy` 写库，走的是和 `run` 同一份计划。来历写「由 X 从文件《…》导入（原是 Y 的）」，
  导入的人记在提议人那一格。
"""

from __future__ import annotations

import contextlib
import copy
import difflib
import hashlib
import json
import os
import re
import socket
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

LEGACY_NAME = "prompt_doc_format.md"
MARKER_NAME = "rules_migrated.json"

#: 标记里单机（没登录）那一格的名字
LOCAL_KEY = "（本机）"
#: 标记里记「这个人那一次没东西可迁」的值（不算真迁过）
NOTHING = "没有可迁的"
#: 标记 `targets` 里的通配：老标记里按人记过、真迁过的，一律当已迁过公司库
ANY_COMPANY = "*"
#: 正文相似度过半才算出厂那一条的改法（2026-10-04 拍板「过半」）
SAME_RULE_RATIO = 0.5

#: 「AI 规矩」页签状态行上那一句：本机还留着没迁的旧文件（事实，不接下一步，铁律 12）
LEFTOVER_SAID = "这台电脑上还有旧的转换规则没交进规则库。"
#: 「公司知识」页签收到旧规则文件时说的那一句
NOT_KNOWLEDGE_SAID = "这份是旧的转换规则文件，公司知识这里不收。"

#: 旧节名 → 规则的版式
_LAYOUT_OF = {"common": "forms", "contract": "contract", "order": "order",
              "statement": "statement", "detail": "detail", "drawing": "drawing"}

#: 旧模板里就有的那几条（节 + 序号）→ 随包规则的 slug。整节算一条的节，序号记成 "all"。
#: **只在标题对得上或正文相似度过半时才用**（`legacy_slug`，文件头 2026-10-04 第一条）
LEGACY_SLUGS = {
    ("common", "一"): "fmt-customer-vs-project",
    ("common", "一之二"): "fmt-customer-on-stamp",
    ("common", "二"): "fmt-date-style",
    ("common", "三"): "fmt-product-config-full-name",
    ("common", "四"): "fmt-requirements-order",
    ("common", "五"): "fmt-delivery-mode",
    ("common", "六"): "fmt-delivery-date",
    ("contract", "一"): "fmt-contract-header",
    ("contract", "二"): "fmt-contract-requirements-column",
    ("contract", "三"): "fmt-contract-money-copy",
    ("order", "all"): "fmt-order-remarks-column",
    ("statement", "all"): "fmt-statement-no-requirements",
    ("drawing", "一"): "fmt-drawing-piece-rows",
    ("drawing", "二"): "fmt-drawing-requirements",
    ("drawing", "三"): "fmt-drawing-title-block",
    ("drawing", "四"): "fmt-drawing-no-size-on-process-drawing",
    ("drawing", "五"): "fmt-drawing-with-material-list",
}

_ORDINAL_RE = re.compile(r"^([一二三四五六七八九十百零〇]+(?:之[一二三四五六七八九十]+)?)[、.]\s*")
_REF_RE = re.compile(r"(?:(common)\s*|上面\s*)?第\s*([一二三四五六七八九十]+(?:之[一二三四五六七八九十]+)?)\s*条")
#: 旧规则窗导出的文件开头那一行来历（`<!-- erpf-rules {"from": …, "at": …} -->`）
_FRONT_RE = re.compile(r"\A<!--\s*erpf-rules\s*(\{.*?\})?\s*-->[ \t]*(?:\r?\n)?", re.S)
#: 公司知识导出文件开头那一行（`pagefile.export_text`）——它不是旧规则
_KB_HEAD_RE = re.compile(r"^<!--\s*erpf-knowledge")
#: 公司知识文件每一节标题下面紧跟的标签行（`pagefile._META_RE` 那几个名字）；旧规则的节里没有
_KB_META_RE = re.compile(r"^-\s*(适用|版式|阶段|单据|客户|命中词|级别|类型|状态|来源)\s*[：:]")


@dataclass
class LegacyEntry:
    section: str
    ordinal: str          # 「一」「一之二」；整节算一条的是 "all"，节开头的说明是 "lead"
    title: str
    text: str             # 旧文件里这一条的原文（逐字）

    @property
    def key(self) -> tuple[str, str]:
        return (self.section, self.ordinal)


def normalize_text(text: str) -> str:
    """算指纹前的归一：去掉首行的序号或条目符号、去掉 ** 与反引号、去掉所有空白。"""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    if lines:
        first = _ORDINAL_RE.sub("", lines[0].lstrip())
        lines[0] = re.sub(r"^-\s+", "", first)
    got = "\n".join(lines).replace("**", "").replace("`", "")
    return re.sub(r"\s+", "", got)


def fingerprint(section: str, text: str) -> str:
    return hashlib.sha1(f"{section}\n{normalize_text(text)}".encode("utf-8")).hexdigest()


#: 迁移时把「第四条」换成的那种写法（`_rewrite_refs`）：「「那一条的标题」那条」
_TITLE_REF_RE = re.compile(r"「[^「」\n]{1,80}」那条")
#: 两种指路的写法换成的同一个记号（只用在「驳回过没有」那一道比对里，不写进库）
_REF_MARK = "〔那条〕"


def ref_free(text: str) -> str:
    """正文里按序号 / 按标题指着别的条目的地方，一律换成同一个记号（2026-10-04 复核）。

    迁移时「按上面第四条排好」换成了「按「那一条的标题」那条排好」——各台电脑上被指的那一条标题不一样，换出来的
    正文就不一样：驳回记下的是甲机换过的那一份，乙机原文逐字相同的同一条按指纹认不出、又交上来一次，审核的人得再驳
    一次。比「驳回过没有」时两边都换成这个记号再比。"""
    return _TITLE_REF_RE.sub(_REF_MARK, _REF_RE.sub(_REF_MARK, str(text or "")))


def loose_fingerprint(section: str, text: str) -> str:
    """不看「指着哪一条」的指纹（`ref_free` 之后再算）。只拿来认驳回过的正文。"""
    return fingerprint(section, ref_free(text))


def title_fingerprint(title: str) -> str:
    """一条的标题（`entries_of` 取出来的那样）的指纹：只比「逐字相同」，不存原文。"""
    return hashlib.sha1(str(title or "").encode("utf-8")).hexdigest()


def body_tokens(text: str) -> str:
    """归一之后的正文逐字换成短指纹（每个字取 sha1 的前 4 位十六进制，连成一串）。

    比相似度用：一个字对一个短指纹，difflib 在指纹串上算出来的就是逐字的相似度（文件头 2026-10-04 第一条：
    出厂过的旧版本里有某一家厂的名字，随包的模块里只存指纹不存原文）。"""
    return "".join(hashlib.sha1(ch.encode("utf-8")).hexdigest()[:4] for ch in normalize_text(text))


def _token_list(tokens: str) -> list[str]:
    return [tokens[i:i + 4] for i in range(0, len(tokens), 4)]


def body_similarity(text: str, legacy_bodies) -> float:
    """这一条正文（归一之后）和出厂过的那几版里最像的那一版有多像：difflib 的 ratio，0～1。"""
    mine = _token_list(body_tokens(text))
    best = 0.0
    for other in legacy_bodies or ():
        theirs = _token_list(str(other or ""))
        if not mine or not theirs:
            continue
        best = max(best, difflib.SequenceMatcher(None, mine, theirs, autojunk=False).ratio())
    return best


def _title_of(first_line: str) -> str:
    # 条目符号后面可以不带空格（2026-10-01 营运部一台机器真迁出来一条标题「-加工要求规则按此顺序」）。
    # **只改标题，不改 `normalize_text`**——指纹靠它算，一动就和 `legacy_rule_hashes.SHIPPED` 对不上了
    got = _ORDINAL_RE.sub("", first_line.strip())
    got = re.sub(r"^-\s*", "", got).replace("**", "").replace("`", "").strip()
    got = got.rstrip("。；;，,:：").strip()
    return (got[:60] + "…") if len(got) > 60 else got


def entries_of(text: str) -> list[LegacyEntry]:
    """旧格式整份 → 一条条（见文件头第 1 步）。永不抛。"""
    from bll.formats import rules_doc

    out: list[LegacyEntry] = []
    doc = rules_doc.parse(text or "")
    for sec in doc.sections:
        key = sec.key
        if not key:
            continue
        if not rules_doc.uses_ordinals(sec):
            body = "\n".join(sec.lead + [ln for e in sec.entries for ln in e.lines]).strip()
            if body:
                first = next((ln for ln in body.splitlines() if ln.strip()), "")
                title = f"{sec.title or key}：{_title_of(first)}" if sec.title else _title_of(first)
                out.append(LegacyEntry(key, "all", title[:60], body))
            continue
        lead = "\n".join(sec.lead).strip()
        if lead:
            out.append(LegacyEntry(key, "lead", f"{sec.title or key}（开头的说明）", lead))
        for entry in sec.entries:
            body = entry.text.strip()
            if not body:
                continue
            first = body.splitlines()[0]
            got = _ORDINAL_RE.match(first.strip())
            ordinal = got.group(1) if got else ""
            out.append(LegacyEntry(key, ordinal, _title_of(first) or f"{key} {ordinal}", body))
    return out


def legacy_slug(entry: LegacyEntry) -> str:
    """这一条按位置是出厂的哪一条（随包规则的 slug）；位置对上了、内容对不上（序号撞号）就回空串。

    判据（2026-10-04 用户拍板）：标题和那个位置出厂过的某一版逐字相同，或正文相似度过半。"""
    slug = LEGACY_SLUGS.get(entry.key, "")
    if not slug:
        return ""
    from bll.knowledge.legacy_rule_hashes import LEGACY_BODIES, LEGACY_TITLES

    if title_fingerprint(entry.title) in LEGACY_TITLES.get(entry.key, ()):
        return slug
    if body_similarity(entry.text, LEGACY_BODIES.get(entry.key, ())) > SAME_RULE_RATIO:
        return slug
    return ""


# ---------------------------------------------------------------- 旧格式认不认得

def split_header(text: str) -> tuple[str, dict, bool]:
    """旧规则窗导出的文件开头那一行来历注释拿掉：(正文, 来历 {from, at, name}, 有没有那一行)。带 BOM 也认。"""
    raw = (text or "").lstrip("﻿")
    got = _FRONT_RE.match(raw)
    if got is None:
        return raw, {}, False
    meta: object = {}
    if got.group(1):
        try:
            meta = json.loads(got.group(1))
        except ValueError:
            meta = {}
    return raw[got.end():], meta if isinstance(meta, dict) else {}, True


def looks_legacy(text: str) -> bool:
    """这份是不是旧的转换规则：旧规则窗导出的（开头一行 `<!-- erpf-rules … -->`），或数据盘上那份
    `prompt_doc_format.md` 原样（`## common` 这类节、节里一条条规矩）。公司知识的导出文件不算。永不抛。"""
    try:
        body, _meta, tagged = split_header(text)
        if tagged:
            return True
        first = next((ln.strip() for ln in body.splitlines() if ln.strip()), "")
        if _KB_HEAD_RE.match(first):
            return False
        from bll.formats import rules_doc

        doc = rules_doc.parse(body)
        if not any(sec.key in _LAYOUT_OF for sec in doc.sections):
            return False
        for sec in doc.sections:
            lines = [ln for ln in sec.lead + [x for e in sec.entries for x in e.lines] if ln.strip()]
            if lines and _KB_META_RE.match(lines[0].strip()):
                return False
        return bool(entries_of(body))
    except Exception:  # noqa: BLE001 - 认不出就当不是
        return False


def legacy_text_of(raw: bytes) -> str | None:
    """一份文件的字节：认得出是旧规则就回解出来的字，认不出回 None。

    记事本另存的 UTF-8 带 BOM、「ANSI」就是本机代码页（GBK）——旧规则窗导入时就是这么兜的。"""
    tries = []
    for enc in ("utf-8-sig", "gbk"):
        try:
            tries.append(raw.decode(enc))
        except (UnicodeDecodeError, AttributeError):
            continue
    if not tries:
        tries.append(bytes(raw or b"").decode("utf-8-sig", errors="replace"))
    for text in tries:
        if looks_legacy(text):
            return text
    return None


def _legacy_body(text: str) -> str:
    return split_header(text)[0]


def _rewrite_refs(entry: LegacyEntry, titles: dict[tuple[str, str], str]) -> tuple[str, int]:
    """正文里「第四条」「common 第四条」换成那一条的标题。返回 (新正文, 换了几处)。"""
    count = 0

    def repl(m: re.Match) -> str:
        nonlocal count
        section = "common" if m.group(1) else entry.section
        title = titles.get((section, m.group(2))) or titles.get(("common", m.group(2)))
        if not title:
            return m.group(0)
        count += 1
        return f"「{title}」那条"

    return _REF_RE.sub(repl, entry.text), count


def _page_body(entry: LegacyEntry, text: str) -> str:
    """规则正文：首行去掉旧序号（标题另摆在【】里）；首行就是标题本身时不重复它。"""
    lines = text.strip().split("\n")
    first = _ORDINAL_RE.sub("", lines[0].strip())
    if entry.ordinal == "all":
        return text.strip()
    if _title_of(first) == entry.title and len(lines) > 1 and len(first) <= 40:
        return "\n".join(lines[1:]).strip()
    lines[0] = first
    return "\n".join(lines).strip()


def _how(origin: str) -> str:
    """来历的前半句：调用方给的是整句（「从…迁来」「由…导入」，`versions.is_moved` 认得的那两种）就原样用，
    只给了「从哪儿」就补成「从…迁来」。"""
    from bll.knowledge import versions

    text = str(origin or "").strip()
    return text if versions.is_moved(text) else f"从{text}迁来"


def _shipped_rule_titles() -> dict[str, str]:
    try:
        from bll.knowledge import versions

        return versions.shipped_titles()
    except Exception:  # noqa: BLE001 - 读不出就不写「接替」那一句（slug 照样对）
        return {}


@dataclass
class Plan:
    """要交的提议与跳过的原因（给人看、给测试看）。"""

    pages: list = field(default_factory=list)
    unchanged: int = 0         # 出厂原样，不交
    duplicate: int = 0         # 库里已经有一模一样的，不交
    rejected: int = 0          # 之前被驳回过，不交（文件头第 6 步）


def plan(texts: list[tuple[str, str]], *, known: frozenset, existing: set[str],
         rejected: set[str] | frozenset = frozenset(), shipped_priority: dict[str, int] | None = None,
         shipped_titles: dict[str, str] | None = None,
         rejected_loose: set[str] | frozenset = frozenset()) -> Plan:
    """几份旧规则（(来历, 原文)）→ 要交的提议。`known`：出厂过的指纹；`existing`：库里已有规则的指纹；
    `rejected`：驳回过的正文的指纹（`existing` 里也可以含着它们，这里先按驳回数）；
    `rejected_loose`：驳回过的正文不看「指着哪一条」的指纹（`loose_fingerprint`，2026-10-04 复核）。

    来历给整句（「从 X 这台电脑（Y）上的转换规则迁来」「由 X 从文件《…》导入」）就原样写进来源，
    只给「从哪儿」就补成「从…迁来」。"""
    from bll.knowledge.model import RULE_KIND, Page, slugify

    out = Plan()
    seen: set[str] = set(existing)
    refused = set(rejected)
    refused_loose = set(rejected_loose)
    titles_of_shipped = _shipped_rule_titles() if shipped_titles is None else shipped_titles
    for origin, text in texts:
        how = _how(origin)
        entries = entries_of(_legacy_body(text))
        titles = {e.key: e.title for e in entries if e.ordinal not in ("all", "lead")}
        for entry in entries:
            fp = fingerprint(entry.section, entry.text)
            if fp in known:
                out.unchanged += 1
                continue
            body_text, refs = _rewrite_refs(entry, titles)
            body = _page_body(entry, body_text)
            body_fp = fingerprint(entry.section, body)
            if fp in refused or body_fp in refused or loose_fingerprint(entry.section, body) in refused_loose:
                out.rejected += 1
                seen.update({fp, body_fp})
                continue
            if fp in seen or body_fp in seen:
                out.duplicate += 1
                continue
            seen.update({fp, body_fp})
            legacy = legacy_slug(entry)
            slug = legacy or slugify(entry.title)
            note = f"{how}（旧 {entry.section} 节" + (
                f"第{entry.ordinal}条" if entry.ordinal not in ("", "all", "lead") else "") + "）"
            if refs:
                note += f"；正文里按旧序号指的 {refs} 处换成了标题"
            if legacy and titles_of_shipped.get(legacy):
                note += f"；确认后会接替随程序发的「{titles_of_shipped[legacy]}」"
            out.pages.append(Page(
                slug=slug, title=entry.title or slug, body=body, feature="format",
                layout=_LAYOUT_OF.get(entry.section, "forms"), kind=RULE_KIND,
                priority=(shipped_priority or {}).get(slug, 2), owner="", status="pending",
                source="db", source_ref=note))
    return out


def _skipped_parts(got: Plan) -> list[str]:
    parts = [f"{got.unchanged} 条是出厂原样（新版随包的已经替它了）", f"{got.duplicate} 条库里已经有了"]
    if got.rejected:
        parts.append(f"{got.rejected} 条之前被驳回过")
    return parts


def summary(got: Plan, kept: int | None = None) -> str:
    """「交了 2 条待确认的提议，16 条是出厂原样（新版随包的已经替它了），1 条库里已经有了。」
    `kept` 不给就说「会交」（预检那一句）。"""
    head = (f"会交 {len(got.pages)} 条待确认的提议" if kept is None
            else f"交了 {kept} 条待确认的提议")
    return "，".join([head] + _skipped_parts(got)) + "。"


# ---------------------------------------------------------------- 读两份旧的、交上去

@dataclass
class Result:
    done: bool = False        # 这个人的迁移收尾了（交完了或本来就没东西可交）
    proposed: int = 0
    said: str = ""


def _config_dir() -> Path | None:
    """数据盘的 config 目录（= `<data_root>/config`）。走 `user_config_dir`：测试里它被隔离到临时目录，
    这里跟着它，验证动作就碰不到开发机数据盘上那份旧规则与标记。"""
    try:
        from bll.config import user_config_dir

        return user_config_dir()
    except Exception:  # noqa: BLE001
        return None


def leftover_here() -> bool:
    """这台电脑的数据盘上还留着没迁的旧规则文件吗（「AI 规矩」页签状态行看它）。永不抛。"""
    cfg_dir = _config_dir()
    try:
        return cfg_dir is not None and (cfg_dir / LEGACY_NAME).is_file()
    except OSError:
        return False


def _marker(cfg_dir: Path) -> dict:
    try:
        got = json.loads((cfg_dir / MARKER_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def _save_marker(cfg_dir: Path, data: dict) -> None:
    try:
        (cfg_dir / MARKER_NAME).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as exc:
        print(f"[rules-migrate] 记不下迁移标记：{exc!r}", file=sys.stderr, flush=True)


def _is_stamp(value) -> bool:
    """标记里的这一格是不是一次真迁过（记的是时间，不是「没有可迁的」）。"""
    return bool(value) and str(value) != NOTHING


def _targets(marker: dict) -> list[str]:
    """这台电脑上那份旧规则交进过哪几家公司库。老标记（没有这一格）里按人记过、真迁过的，一律当已迁过公司库。"""
    got = marker.get("targets")
    if isinstance(got, list):
        return [str(x) for x in got]
    owners = marker.get("owners") or {}
    old_done = isinstance(owners, dict) and any(
        _is_stamp(v) for k, v in owners.items() if k != LOCAL_KEY)
    return [ANY_COMPANY] if old_done else []


def _bak_pending(marker: dict, company: str) -> bool:
    """单机时迁过一次（交进的是本机库、本机文件也改了名），而这家公司库还没交过。"""
    owners = marker.get("owners") or {}
    if not company or not isinstance(owners, dict) or not _is_stamp(owners.get(LOCAL_KEY)):
        return False
    targets = _targets(marker)
    return ANY_COMPANY not in targets and company not in targets


def _latest_bak(cfg_dir: Path) -> Path | None:
    try:
        baks = sorted(p for p in cfg_dir.glob(f"{LEGACY_NAME}.migrated-*.bak") if p.is_file())
    except OSError:
        return None
    return baks[-1] if baks else None


def _company_of(conn) -> str:
    """这一条连接是不是登录着连上的公司库：是就回这家公司的标识（gls1 的 s，没写就回「公司库」），
    单机 SQLite、没登录都回空串（那时迁进去的只在这台电脑上）。永不抛。"""
    try:
        from bll.store import dbapi

        if not dbapi.is_mysql(conn):
            return ""
        from bll.auth.service import current_identity

        who = current_identity()
    except Exception:  # noqa: BLE001
        return ""
    if getattr(who, "via", "") != "cloud":
        return ""
    return str(getattr(who, "server_id", "") or "") or "公司库"


def _host() -> str:
    try:
        return socket.gethostname() or ""
    except OSError:
        return ""


def _label(owner: str) -> str:
    try:
        from bll.knowledge.sources import current_proposer_label

        return current_proposer_label() if owner else "本机"
    except Exception:  # noqa: BLE001
        return owner or "本机"


def _cloud_text(conn, owner: str) -> str:
    """这个人在公司库 erpf_doc_rules 里那一份。表没建 / 没权限 / 没有这一行都算没有。"""
    try:
        row = conn.execute("SELECT body FROM doc_rules WHERE owner = ? AND name = ?"
                           " ORDER BY id DESC LIMIT 1", (owner, LEGACY_NAME)).fetchone()
    except Exception:  # noqa: BLE001 - 旧表可有可无
        return ""
    return str(row["body"] or "") if row is not None else ""


def _fingerprints_of(body: str, layout: str = "") -> set[str]:
    """一份规则正文在每一节下的指纹（节名算进指纹里，库里的页不记它出自哪一节，就每一节都算）。"""
    return {fingerprint(section, body) for section in (*_LAYOUT_OF, layout) if section}


def _reject_bodies(conn) -> list[str]:
    """驳回过的提议的正文（`change_log` 里 `kb_rule_reject` 那几行的「改后」）。读不出就当没有。"""
    from bll.knowledge.store import REJECT_ACTION

    try:
        rows = conn.execute("SELECT new_value FROM change_log WHERE action = ?", (REJECT_ACTION,)).fetchall()
    except Exception as exc:  # noqa: BLE001 - 读不出驳回记录只是少跳过几条，不拦迁移
        print(f"[rules-migrate] 读不出驳回记录：{exc!r}", file=sys.stderr, flush=True)
        return []
    return [body for body in (str(r["new_value"] or "") for r in rows) if body.strip()]


def _rejected_fingerprints(conn, bodies: list[str] | None = None) -> set[str]:
    """驳回过的提议的正文的指纹（每一节下都算，同 `_fingerprints_of`）。读不出就当没有。"""
    out: set[str] = set()
    for body in (_reject_bodies(conn) if bodies is None else bodies):
        out |= _fingerprints_of(body)
    return out


def _rejected_loose(bodies: list[str]) -> set[str]:
    """驳回过的正文不看「指着哪一条」的指纹（`loose_fingerprint`，每一节下都算）。"""
    return {loose_fingerprint(section, body) for body in bodies for section in _LAYOUT_OF}


def _existing_fingerprints(conn, bodies: list[str] | None = None) -> set[str]:
    """库里已有规则的指纹（各种状态、各个人的都算），连同驳回过的正文（文件头第 6 步）。"""
    from bll.knowledge import store

    pages, _why = store.list_pages(conn, owner=None, rules=True, limit=5000)
    out: set[str] = set()
    for p in pages:
        out |= _fingerprints_of(p.body, p.layout)
    return out | _rejected_fingerprints(conn, bodies)


def _plan_now(conn, texts: list[tuple[str, str]]) -> Plan:
    """照库里**现在**的样子算一份计划（预检、导入、启动迁移同一份）。"""
    from bll.knowledge.legacy_rule_hashes import SHIPPED
    from bll.knowledge.sources import load_shipped

    shipped, _problems = load_shipped()
    priority = {p.slug: int(p.priority or 2) for p in shipped}
    bodies = _reject_bodies(conn)
    return plan(texts, known=SHIPPED, existing=_existing_fingerprints(conn),
                rejected=_rejected_fingerprints(conn, bodies), shipped_priority=priority,
                rejected_loose=_rejected_loose(bodies))


def _submit(conn, texts: list[tuple[str, str]], updated_by: str) -> tuple[Plan, int, str]:
    """按计划交成待确认的提议。返回 (计划, 交了几条, 库那边出错时那一句——空串 = 都交成了)。"""
    from bll.knowledge import store

    got = _plan_now(conn, texts)
    kept = 0
    for page in got.pages:
        ok, said, db_failed = store._add_page(conn, page, updated_by)   # noqa: SLF001 - 只要提议，不经权限降级
        if db_failed:
            # 库那边出错（表没建 / 没权限 / 断了）：停下，照实说交到了第几条
            return got, kept, (f"交了 {kept} 条之后停下了：{said}" if kept else said)
        if ok:
            kept += 1
    return got, kept, ""


#: 进程内的锁与「迁成过」名册（文件头 2026-10-04 第四条）：(数据盘 config 目录, 登录名, 公司)
_RUN_LOCK = threading.Lock()
_RAN: set[tuple[str, str, str]] = set()

#: 跨进程那一把锁落在数据盘 config 下的这个空文件上（文件头 2026-10-04 复核那一条）。文件本身留着，锁由系统管：
#: 拿着锁的那份程序退出（哪怕是崩了）锁就自动放开，不会留下一把永远解不开的锁
LOCK_NAME = "rules_migrate.lock"
#: 启动 / 登录后那一条（后台线程）等另一份程序迁完最多等几秒：那一份在等公司库，几秒就完；等不到这一次就不迁，下次再试
LOCK_WAIT_S = 60.0
#: 「从文件导入」（界面线程上点的）最多等几秒
IMPORT_LOCK_WAIT_S = 10.0
#: 等不到那一把锁时说的那一句（事实，不接下一步）
BUSY_SAID = "另一份程序正在迁旧的转换规则，这一次没迁。"


def _try_lock(fh) -> bool:
    """在锁文件的第一个字节上加一把排他锁，拿不到立刻回 False（不等）。"""
    try:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False


def _unlock(fh) -> None:
    try:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass


@contextlib.contextmanager
def process_lock(cfg_dir: Path | None, wait_s: float | None = None):
    """跨进程的那一把（2026-10-04 复核：程序没有单实例闸门，双击两次、装完勾了「运行」又点了图标，就是两份进程；
    进程内那把 `_RUN_LOCK` 管不到，两份都在对方插入之前算好了已有指纹，同一份旧规则交两遍）。
    `yield True` = 拿到了（或者没有数据盘 config 目录、锁文件开不了——那时只剩进程内那一把，同原先）；
    `yield False` = 另一份程序一直占着、等了 `wait_s` 秒（不给就是 `LOCK_WAIT_S`）还没放。"""
    if wait_s is None:
        wait_s = LOCK_WAIT_S
    fh = None
    if cfg_dir is not None:
        try:
            fh = open(cfg_dir / LOCK_NAME, "a+b")
        except OSError:
            fh = None
    if fh is None:
        yield True
        return
    got = False
    try:
        deadline = time.monotonic() + max(0.0, float(wait_s))
        while True:
            got = _try_lock(fh)
            if got or time.monotonic() >= deadline:
                break
            time.sleep(0.1)
        yield got
    finally:
        if got:
            _unlock(fh)
        fh.close()


def run(conn, owner: str) -> Result:
    """迁这个人的：本机那份 + 公司库里他那一行 + 单机时迁过、还没交进这家公司库的那份留底。永不抛。

    进程内一把锁（启动时与登录成功后两条线程可能同时跑）、跨进程一把锁（两份程序同时启动，`process_lock`）：
    锁里重读标记、重算库里已有的指纹；同一进程、同一份数据盘、同一个登录名（连同一家公司库）迁成过一次就不再跑。"""
    with _RUN_LOCK:
        cfg_dir = _config_dir()
        company = _company_of(conn)
        key = (str(cfg_dir or ""), owner or LOCAL_KEY, company)
        if key in _RAN:
            return Result(done=True)
        try:
            with process_lock(cfg_dir) as got:
                if not got:
                    return Result(said=BUSY_SAID)
                out = _run(conn, owner, cfg_dir, company)
        except Exception as exc:  # noqa: BLE001 - 迁不成下次再试，绝不拖垮调用方
            print(f"[rules-migrate] 这一次没迁成：{exc!r}", file=sys.stderr, flush=True)
            return Result(said="旧的转换规则这一次没迁成。")
        if out.done:
            _RAN.add(key)
        return out


def _run(conn, owner: str, cfg_dir: Path | None, company: str) -> Result:
    out = Result()
    if cfg_dir is None or not cfg_dir.is_dir():
        out.said = "找不到数据盘的 config 目录，这一次不迁。"
        return out
    marker = _marker(cfg_dir)
    targets = _targets(marker)
    label = _label(owner)
    host = _host()
    here = f"{label} 这台电脑（{host}）上的转换规则" if host else f"{label} 这台电脑上的转换规则"
    local = cfg_dir / LEGACY_NAME
    texts: list[tuple[str, str]] = []
    took_local = took_bak = False
    if local.is_file():
        try:
            texts.append((here, local.read_text(encoding="utf-8-sig")))
            took_local = True
        except OSError as exc:
            out.said = f"读不出本机那份转换规则：{exc}"
            return out
    if owner and _bak_pending(marker, company):
        bak = _latest_bak(cfg_dir)
        if bak is not None:
            try:
                texts.append((here, bak.read_text(encoding="utf-8-sig")))
                took_bak = True
            except OSError as exc:
                print(f"[rules-migrate] 读不出单机时迁过的那份留底 {bak.name}：{exc!r}", file=sys.stderr, flush=True)
    owner_key = owner or LOCAL_KEY
    owners = marker.get("owners") if isinstance(marker.get("owners"), dict) else {}
    cloud_done = owner_key in owners
    if not cloud_done:
        got = _cloud_text(conn, owner)
        if got.strip():
            texts.append((f"{label} 存在公司库里的转换规则", got))
    if not texts:
        if not cloud_done:
            owners[owner_key] = NOTHING
            marker["owners"] = owners
            marker["targets"] = targets
            _save_marker(cfg_dir, marker)
        out.done = True
        return out

    got_plan, kept, failed = _submit(conn, texts, label)
    out.proposed = kept
    if failed:
        out.said = failed
        return out
    from bll import clock

    stamp = clock.now_str()
    if took_local and local.is_file():
        try:
            local.rename(local.with_name(f"{LEGACY_NAME}.migrated-{clock.today_str().replace('-', '')}.bak"))
        except OSError as exc:
            print(f"[rules-migrate] 本机那份改名没成（下次启动会认出已交过的，不会重复交）：{exc!r}",
                  file=sys.stderr, flush=True)
    owners[owner_key] = stamp
    marker["owners"] = owners
    if company and (took_local or took_bak):
        if company not in targets:
            targets.append(company)
    elif took_local and not company:
        targets = []          # 单机时又迁了一份新的：这一份还没交进任何一家公司库
    marker["targets"] = targets
    _save_marker(cfg_dir, marker)
    out.done = True
    out.said = "旧的转换规则已迁进规则库：" + summary(got_plan, kept)
    return out


# ---------------------------------------------------------------- 从文件导入：先预检、不落库

def import_origin(who: str, file_name: str, owner_of_file: str = "") -> str:
    """「由 X 从文件《…》导入（原是 Y 的）」——导入的人 X 记在提议人那一格，这份原是谁的写在来历里。"""
    head = f"由 {who or '本机'} 从文件《{file_name}》导入"
    owner_of_file = str(owner_of_file or "").strip()
    return head + (f"（原是 {owner_of_file} 的）" if owner_of_file else "")


@dataclass
class PreviewItem:
    """预检里要交的一条（还没进库）。"""

    page: object                                   # bll.knowledge.model.Page
    slug: str = ""                                 # 真交的时候会存成的 slug（撞名补 -2 照实算）
    replaces: str = ""                             # 确认之后会接替随程序发的哪一条（标题；不接替就空）
    version_root: str = ""                         # 程序查出的「同一条规则的两个版本」那一组的基名
    versions: list = field(default_factory=list)   # 和它是同一条规则两个版本的那几条（库里的 / 这份文件里的）
    ai: list = field(default_factory=list)         # AI 看出来的冲突（需人工核实）：(类型, 对方, 为什么)

    def _named(self, other) -> str:
        if getattr(other, "db_id", None) is not None and int(other.db_id) > 0:
            from bll.knowledge.model import STATUS_ZH

            return f"「{other.title}」#{other.db_id}（{STATUS_ZH.get(other.status, other.status)}）"
        return f"「{other.title}」（这份文件里的）"

    def conflict_cell(self) -> str:
        """表里「冲突」那一格：程序查出的在前（同面板 `_conflict_cell` 的写法），AI 的跟在后面。"""
        cells = []
        if self.versions:
            more = f" 等 {len(self.versions)} 条" if len(self.versions) > 1 else ""
            cells.append(f"两个版本（程序查出）：{self._named(self.versions[0])}{more}")
        if self.ai:
            kind, other, _why = self.ai[0]
            more = f" 等 {len(self.ai)} 处" if len(self.ai) > 1 else ""
            cells.append(f"{kind}：{other}{more}")
        return "；".join(cells)

    def detail_lines(self, shipped_titles: dict[str, str] | None = None) -> list[str]:
        """选中这一条时摆出来的几行（数据）：存成什么、来历、程序查出的、AI 看出来的。"""
        page = self.page
        out = [f"存成 {self.slug}　来历：{getattr(page, 'source_ref', '')}"]
        if self.versions:
            names = "、".join(self._named(o) for o in self.versions)
            title = (shipped_titles or {}).get(self.version_root, "")
            if title:
                out.append(f"程序查出来的：它和{names}都是随程序发的「{title}」的改法。")
            else:
                out.append(f"程序查出来的：它和{names}是同一条规则的两个版本。")
        for kind, other, why in self.ai:
            out.append(f"AI 看出来的，需人工核实：它和{other}{kind}——{why}")
        return out


@dataclass
class Preview:
    """「从文件导入」旧规则之前给人看的那一份（一个字都没写进库）。"""

    origin: str = ""
    items: list = field(default_factory=list)      # PreviewItem
    unchanged: int = 0
    duplicate: int = 0
    rejected: int = 0
    meta: dict = field(default_factory=dict)       # 旧规则窗导出时记的来历 {from, at}
    shipped_titles: dict = field(default_factory=dict)
    ai_pending: list = field(default_factory=list)     # 让 AI 查冲突的那一批：库里待确认的 + 这几条
    ai_existing: list = field(default_factory=list)    # 已生效的规则（同查冲突的口径，`conflicts.gather`）
    ai_ok: bool = False
    ai_note: str = ""
    said: str = ""                                  # 库那边出错、预检没做成时的原因

    def _plan(self) -> Plan:
        return Plan(pages=[it.page for it in self.items], unchanged=self.unchanged,
                    duplicate=self.duplicate, rejected=self.rejected)

    def summary(self) -> str:
        return summary(self._plan())

    def skipped(self) -> str:
        """一条都不交的时候那一句：「16 条是出厂原样（…），2 条库里已经有了。」"""
        return "，".join(_skipped_parts(self._plan())) + "。"

    def meta_said(self) -> str:
        who, when = str(self.meta.get("from") or ""), str(self.meta.get("at") or "")
        if not (who or when):
            return ""
        return f"文件里记着：来自 {who or '未写'}，{when or '未写时间'}。"

    def version_count(self) -> int:
        pairs = {frozenset((it.page.id, o.id)) for it in self.items for o in it.versions}
        return len(pairs)


def _simulate(conn, pages: list) -> list:
    """要交的这几条照真交时的样子摆一遍：slug 撞名补 -2（`store.unique_slug` 同一口径）、
    编号用负数占位（`new:1` …）。**不写库**。"""
    from bll.knowledge import store
    from bll.knowledge.model import normalize, slugify

    try:
        rows = conn.execute(f"SELECT slug FROM {store.TABLE} WHERE owner = ?", ("",)).fetchall()
        taken = {str(r["slug"] or "") for r in rows}
    except Exception:  # noqa: BLE001 - 读不出就当没有占着的（版本冲突那一格可能少算，预检照样能看）
        taken = set()
    out = []
    for i, page in enumerate(pages, 1):
        sim = normalize(copy.copy(page))
        base = sim.slug or slugify(sim.title)
        slug, n = base, 1
        while slug in taken:
            n += 1
            slug = f"{base}-{n}"
        taken.add(slug)
        sim.slug, sim.db_id, sim.id = slug, -i, f"new:{i}"
        out.append(sim)
    return out


def preview_legacy(conn, text: str, *, origin: str, owner: str = "", ai: bool = True,
                   chat_fn=None, llm_cfg: dict | None = None, cfg: dict | None = None) -> Preview:
    """一份旧规则交上去之前先看一眼：**一个字都不写库**。永不抛。

    `ai=False` 只做程序那一半（界面上 AI 那一步放到后台线程里跑，`apply_ai` 收结果）；
    `chat_fn` / `llm_cfg` / `cfg` 原样交给 `conflicts.check`（测试塞假模型用）。"""
    from bll.knowledge import conflicts, store, versions

    out = Preview(origin=origin)
    body, meta, _tagged = split_header(text)
    out.meta = meta
    try:
        got = _plan_now(conn, [(origin, body)])
        out.unchanged, out.duplicate, out.rejected = got.unchanged, got.duplicate, got.rejected
        out.shipped_titles = versions.shipped_titles()
        sims = _simulate(conn, got.pages)
        pool = [r for r in store._rule_rows(conn, [""])               # noqa: SLF001 - 同一份判据要的那几行
                if r.status in versions.LIVE_STATUSES]
        for sim in sims:
            item = PreviewItem(page=sim, slug=sim.slug)
            root = versions.shipped_root(sim, out.shipped_titles)
            if root:
                item.replaces = out.shipped_titles.get(root, "")
            partners = [r for r in pool if versions.same_rule(sim, r, out.shipped_titles)]
            partners += [o for o in sims if o is not sim and versions.same_rule(sim, o, out.shipped_titles)]
            if partners:
                item.version_root = versions.same_rule(sim, partners[0], out.shipped_titles)
                item.versions = partners
            out.items.append(item)
        if out.items:
            pending, existing, _why = conflicts.gather(conn, owner)
            out.ai_pending = list(pending) + sims
            out.ai_existing = list(existing)
    except Exception as exc:  # noqa: BLE001 - 库那边出错：预检没做成，什么都没写
        print(f"[rules-migrate] 预检没做成：{exc!r}", file=sys.stderr, flush=True)
        out.items = []
        out.said = "这份旧规则这一次没预检成（读不了公司库里的规则）。"
        return out
    if ai and out.items:
        report = conflicts.check(out.ai_pending, out.ai_existing, cfg=cfg, llm_cfg=llm_cfg, chat_fn=chat_fn)
        apply_ai(out, report)
    return out


def apply_ai(preview: Preview, report) -> None:
    """AI 查冲突的结果并进预检：只留和这几条要交的有关的；程序已经查出同一对的就不再摆（程序的优先）。"""
    from bll.knowledge.model import SOURCE_ZH, STATUS_ZH

    if report is None or not getattr(report, "ok", False):
        preview.ai_ok = False
        preview.ai_note = str(getattr(report, "note", "") or "这一次没能让 AI 查冲突。")
        return
    by_id = {p.id: p for p in list(preview.ai_existing) + list(preview.ai_pending)}
    mine = {it.page.id: it for it in preview.items}

    def name(pid: str) -> str:
        p = by_id.get(pid)
        if p is None:
            return "另一条"
        if pid in mine:
            return f"「{p.title}」（这份文件里的）"
        if p.db_id is not None:
            return f"「{p.title}」#{p.db_id}（{STATUS_ZH.get(p.status, p.status)}）"
        return f"「{p.title}」（{SOURCE_ZH.get(p.source, p.source)}）"

    for it in preview.items:
        it.ai = []
    found = 0
    for c in getattr(report, "conflicts", []) or []:
        shown = False
        for pid in (c.new_id, c.old_id):
            it = mine.get(pid)
            if it is None:
                continue
            other = c.old_id if pid == c.new_id else c.new_id
            if any(o.id == other for o in it.versions):
                continue              # 程序已经查出同一对（两个版本）：程序的优先，不再摆一遍
            it.ai.append((c.kind, name(other), c.why))
            shown = True
        found += 1 if shown else 0
    preview.ai_ok = True
    n = len(preview.items)
    preview.ai_note = (f"AI 按意思查了这 {n} 条要交的规则："
                       + (f"{found} 处和别的规则冲突（AI 看出来的，需人工核实）。" if found else "没有发现冲突。"))


def import_legacy(conn, text: str, *, origin: str, updated_by: str = "") -> Result:
    """一份旧规则（别的电脑拷来的 / 旧规则窗导出的）交成待确认的提议：和 `run` 同一份计划（出厂原样的不交、
    库里已有的不交、驳回过的不交）、同一把锁（后台正在迁的时候等它迁完再算已有指纹，同一份内容不交两遍）。
    不碰迁移标记、不改任何文件。永不抛。"""
    out = Result()
    body = _legacy_body(text)
    if not entries_of(body):
        out.said = "这份文件里没有认得出的转换规则。"
        return out
    try:
        with _RUN_LOCK, process_lock(_config_dir(), IMPORT_LOCK_WAIT_S) as locked:
            if not locked:
                out.said = "另一份程序正在迁旧的转换规则，这一次没交。"
                return out
            got, kept, failed = _submit(conn, [(origin, body)], updated_by)
    except Exception as exc:  # noqa: BLE001
        print(f"[rules-migrate] 导入旧规则没成：{exc!r}", file=sys.stderr, flush=True)
        out.said = "这份旧规则这一次没交成。"
        return out
    out.proposed = kept
    if failed:
        out.said = failed
        return out
    out.done = True
    out.said = summary(got, kept)
    return out
