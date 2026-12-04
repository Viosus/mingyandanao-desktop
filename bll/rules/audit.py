"""规则体检：已生效的规则之间、待确认的与已生效的之间、规则与程序护栏之间，有没有说法打架（2026-10-09）。

由来：规则中心重做时在公司库里查到，**已经生效的规则之间就在打架**——同一件事两条规则各说各的、只管合同的空泛口号
压过了写得具体的细则、规则让模型补缺省值而护栏要它留空——而原先 AI 查冲突（`bll/knowledge/conflicts.check`）
只拿「待确认」对「已生效」比，生效之后谁都不再查；当场生效、批量确认的规则从来没进过任何一次检查。
真模型基线（三份有真值的单据各 3 遍）照出来的后果：同一份原件，加工要求那一栏这一遍照这条、下一遍照那条
（金昌达那条免责条款 3 遍里丢了 2 遍）。

口径（同 9-30「冲突完全要用语义去理解，不要靠标签和模块」）：
- **不按标签预先筛**：全部已生效的、全部待确认的、规则推翻不了的程序护栏，一次摆给模型；标签只写成人话当说明；
  「两条根本不会同时用上所以不冲突」也由模型按意思判。收件规则不放（程序另查，`bll/inbox/policy.review_conflicts`）。
- 模型只回三种：**矛盾**（同一种情况下两条要的做法不一样）、**重复**（说的是同一件事）、**与护栏相反**
  （规则要模型做的，正是护栏不许的——比如要它自己算价、自己编一个原文和规则里都没有的值）。
  **规则写明的本厂写法与缺省不算**（2026-10-16 真千问跑「总结规则」照出来的）：10-15 护栏改成「原文里没有提供信息的
  一律填 null」、转格式那边前言写明「规则写明了『原文没写就按某某』的，原文没写也算提供了信息」，可这里的问法还留着
  10-09 的例子「规则却要 AI 原文没写时补一个默认值」——用户点名「质量要求一律写『成品质量符合国标。』」被判成与护栏相反，
  对话里的规则助手照「与护栏相反的不交」把它从规则里拿掉了。现在问法写明：「原文没写就写某某」「一律写某某」是规则给了
  信息；只有要 AI 自己猜、自己编、自己算的才算与护栏相反。
- **程序只做确定性的那一半**（铁律 1）：编号必须是这一次摆出去的，对不上整条丢掉并数出来；「与护栏相反」的另一边
  必须是护栏、规则之间的不许是它；理由里的编号换成标题；怎么处理由人定。（原先结果恒标「AI 看出来的，需人工核实」；
  2026-10-15 用户：界面上不说 AI 怎么干的活、不留提醒（铁律 12 延伸）——那个标、「没能让 AI 体检」这类说明都删了，
  没体检成的原因改成「没体检成：原因」，只交给对话里的规则助手。）
- **按内容缓存**：同一批（规则的编号、正文、范围、状态，护栏的原文，模型）问过一次就记在本机，不重复花钱；
  人的决定（不算冲突 / 二选一）记在公司库 `rule_conflicts`，按两边各自那一版的指纹认，任一边改了就重开。
- **说出打架的是哪一句**（2026-10-12 用户：「需要有一个办法搞清楚AI规则之间的冲突具体在哪里，可以有一个小窗口，
  左边放原文，右边放和其起冲突的规则」）：模型另回 `a_text` / `b_text`——从两边正文里**逐字**摘出打架的那一句；
  程序核对（去掉空白之后逐字在那一条正文 / 护栏原文里才留，对不上就清空，发现本身照留），对照窗按它标亮。
  缓存指纹带 `AUDIT_VERSION`：老版本缓存里没有摘句，换版本之后那一批重查一次。

纯 bll、零 Qt。
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from bll.knowledge.model import (FEATURE_ZH, STAGE_ZH, Page, is_inbox_rule, layout_set, layout_zh,
                                  priority_zh)

KINDS = ("矛盾", "重复", "与护栏相反")
#: 体检的问法版本：问法 / 回的格式变了就加一（进缓存指纹，老结果作废重查）。2 = 2026-10-12 加摘句；
#: 3 = 2026-10-16 本厂写法 / 缺省不算与护栏相反（见文件头末段）
AUDIT_VERSION = 3
#: 摘句去掉空白之后至少几个字才算（一两个字逐字「找得到」不说明什么）
QUOTE_MIN_CHARS = 4
GUARD_KIND = "与护栏相反"
GUARD_PREFIX = "guard:"
_CACHE_KEEP = 20
_CACHE_FILE = "rule_audit.json"


@dataclass(frozen=True)
class Guard:
    """一条程序护栏：编号（`guard:format-1`）、它管哪个功能、原文。"""

    code: str
    feature: str
    text: str


@dataclass
class Finding:
    a: str            # 一条规则的编号（`rule:N` / `ver:N` / 随包的 `shipped:…`）
    b: str            # 另一条规则，或一条护栏（`guard:…`）
    kind: str         # 矛盾 / 重复 / 与护栏相反
    why: str
    by: str = "ai"
    a_text: str = ""  # a 那一条里打架的那一句（逐字摘的、程序核过；核不过是空串）
    b_text: str = ""  # b 那一条（或护栏）里打架的那一句

    @property
    def pair(self) -> tuple[str, str]:
        """不分先后的一对（护栏那一种护栏恒在后）。"""
        if self.b.startswith(GUARD_PREFIX):
            return self.a, self.b
        return tuple(sorted((self.a, self.b)))


@dataclass
class Audit:
    ok: bool = False
    findings: list[Finding] = field(default_factory=list)
    checked: int = 0                 # 摆出去了几条规则
    dropped: int = 0                 # 模型回的、对不上丢掉的条数
    model: str = ""
    cached: bool = False
    note: str = ""                   # 没成时说给人听的一句


# ---------------------------------------------------------------- 护栏（只此一份：取自真正发给模型的那几句）

def _chat_guards() -> list[str]:
    """对话那三条（`chat_service._HARD_RULES`，任何提示词都不能取消）。按「一、二、三」那几行拆出来。"""
    try:
        from bll.ai import chat_service

        text = chat_service._HARD_RULES  # noqa: SLF001 - 读同一份原文，不另抄
    except Exception:  # noqa: BLE001
        return []
    out = []
    for line in str(text).splitlines():
        m = re.match(r"^\s*[一二三四五六七八九十]+、(.+?)。?\s*$", line)
        if m:
            out.append(m.group(1))
    return out


def _hard_guards() -> list[Guard]:
    """程序规则里标了必守的那几条（2026-10-12：随程序发的规则成了程序规则，本厂规则和它说法不一样时以本厂的为准，
    **必守的除外**——提货方式只在原文明说时才填这类）。它们和护栏一样推不翻，体检拿规则对着查。
    别的程序规则不进体检：本厂规则和它们说法不一样是允许的（本厂的为准），不算冲突。"""
    try:
        from bll.knowledge.model import is_hard_rule
        from bll.knowledge.sources import load_shipped

        pages, _problems = load_shipped()
    except Exception:  # noqa: BLE001
        return []
    out: list[Guard] = []
    for p in pages:
        if not is_hard_rule(p) or int(p.priority or 0) < 3 or is_inbox_rule(p):
            continue
        lines = [line.strip().lstrip("-").strip() for line in p.body.splitlines() if line.strip()]
        text = (f"{p.title}：" + " ".join(lines)).replace("**", "")
        out.append(Guard(f"{GUARD_PREFIX}{p.feature}-{p.slug}", p.feature, text))
    return out


def guardrails() -> list[Guard]:
    """规则推翻不了的护栏：转格式那两条（`ai_form.guardrails`）+ 程序规则里必守的那几条（`_hard_guards`）+ 对话那三条。"""
    out: list[Guard] = []
    try:
        from bll.formats import ai_form

        out += [Guard(f"{GUARD_PREFIX}format-{i}", "format", t) for i, t in enumerate(ai_form.guardrails(), start=1)]
    except Exception:  # noqa: BLE001
        pass
    out += _hard_guards()
    out += [Guard(f"{GUARD_PREFIX}chat-{i}", "chat", t) for i, t in enumerate(_chat_guards(), start=1)]
    return out


# ---------------------------------------------------------------- 问法

def ai_batch(pages) -> list[Page]:
    """交给模型的那一批里不放收件规则（程序另查），也不放「读图纸」那一类（这家图纸的读法，说的是程序怎么读图，
    和转单据的写法、护栏都不沾边，2026-11-28），也不放「绘图标准」（这家画图的标准，2026-12-02，同理）。"""
    from bll.dwg.conventions import is_convention_rule
    from bll.dwg.draw.company import is_standard_rule
    from bll.formats.company_templates import is_template_rule

    # 「出单格式」（2026-12-03，`bll/formats/company_templates`）同理：说的是单据长什么样，不是模型怎么写
    return [p for p in (pages or [])
            if not is_inbox_rule(p) and not is_convention_rule(p) and not is_standard_rule(p)
            and not is_template_rule(p)]


def _scope(p: Page) -> str:
    """规则的适用范围，写成人话摆给模型看（只当说明，不拿来筛）。2026-10-09 从 `bll/knowledge/conflicts.py` 搬来
    （那个模块随「只拿待确认对已生效比」的旧查法删了）。规则不再有客户与命中词（2026-10-08），不写。"""
    bits = [f"用在：{FEATURE_ZH.get(p.feature, p.feature)}"]
    if layout_set(p.layout) is not None:
        bits.append(f"单据：{layout_zh(p.layout)}")
    if p.stage not in ("", "global"):
        bits.append(f"阶段：{STAGE_ZH.get(p.stage, p.stage)}")
    lvl = priority_zh(p)
    if lvl:
        bits.append(f"级别：{lvl}")
    if ((getattr(p, "extra", None) or {}).get("enforce")) == "program":
        # 2026-10-16 真跑：一条「原件没写质量要求就补一行」的程序执行规则也被判成与护栏相反——护栏管的是 AI 怎么写，
        # 程序照参数补的、问的不归它管（要写明，不然模型只看正文分不出谁在补）
        bits.append("由程序执行，不发给 AI")
    return "；".join(bits)


_PROMPT_HEAD = """你在帮一家玻璃厂体检「AI 规则」。AI 转单据、对话、核对时要照这些规则做；另有几条程序写死的护栏，
规则推翻不了它们。下面列出【程序护栏】【已生效的规则】【待确认的规则】（待确认的是刚交上来、还没生效的）。

请把下面三种情况都找出来：
- 矛盾：两条规则在同一种情况下要的做法不一样，照其中一条做就违反另一条（已生效的两条之间也要查）；
- 重复：两条规则说的是同一件事，留一条就够（写法不同、详略不同也算）；
- 与护栏相反：一条规则要 AI 做的，正是某条护栏不许的（比如护栏要求钱不要自己算，规则却要 AI 先算好价格；
  护栏要求原文里没有提供信息的留空，规则却要 AI 自己猜、自己编一个原文和规则里都没有的值）。

判断的要求：
1. 只看意思，不要看标题像不像、编号挨不挨着；
2. 每条后面括号里写着它用在哪、哪种单据——两条根本不会同时用上的（比如一条只管对账单、一条只管图纸），不算矛盾；
   护栏也写着它管哪个功能，规则用不到那个功能的，不算与护栏相反；
3. 一条比另一条写得更细、但不打架（是补充），不算矛盾，也不算重复；
4. 规则里写好了固定的字的本厂写法——「原文没写磨边就写『精磨四边』」「质量要求一律写『成品质量符合国标。』」
   「这一格固定写某某」——是规则给了信息，不算与「原文里没有提供信息的一律填 null」相反；
   要 AI 自己算（金额、面积、合计）、自己推、自己编（订单号、日期、品牌）的，照样算与护栏相反；
   括号里标着「由程序执行」的规则是程序照参数补、照参数问的，不是 AI 写的，也不算与护栏相反；
5. 没有问题的不要列；拿不准的不要列；
6. 「why」用一句中文说清两条哪里说得不一样（或说的是同一件事、或违反了护栏的哪一点），要让审核的人一眼看懂；
   why 里提到哪一条就写它的标题，不要写 E3、N1、G2 这种编号（审核的人看不到编号）；
7. 编号只能用方括号里的那些（护栏 G 开头、已生效的 E 开头、待确认的 N 开头），不要自己编；
   「与护栏相反」那一种，b 写护栏的编号；另外两种，a、b 都写规则的编号；
8. 「a_text」「b_text」：从 a、b 的正文（护栏就是护栏那一句）里**一字不改地照抄**打架的那一句或那几个字，
   不要概括、不要改写、不要加省略号，抄不出来就写空串。

只输出一个 JSON 对象，不要写别的话：
{"conflicts": [{"a": "E 或 N 开头的编号", "b": "E、N 或 G 开头的编号", "kind": "矛盾 或 重复 或 与护栏相反", "why": "一句话",
"a_text": "a 正文里打架的那一句（照抄）", "b_text": "b 正文里打架的那一句（照抄）"}]}
没有问题就输出 {"conflicts": []}。
"""


def build_prompt(live: list[Page], pending: list[Page], guards: list[Guard]) -> tuple[str, dict[str, str]]:
    """问法与编号表（编号 → 规则编号 / 护栏编号）。"""
    codes: dict[str, str] = {}
    g_lines, e_lines, n_lines = [], [], []
    for i, g in enumerate(guards, start=1):
        codes[f"G{i}"] = g.code
        g_lines.append(f"[G{i}]（管：{FEATURE_ZH.get(g.feature, g.feature)}）{g.text}")
    for i, p in enumerate(live, start=1):
        codes[f"E{i}"] = p.id
        e_lines.append(f"[E{i}]【{p.title}】（{_scope(p)}）\n{p.body.strip()}")
    for i, p in enumerate(pending, start=1):
        codes[f"N{i}"] = p.id
        n_lines.append(f"[N{i}]【{p.title}】（{_scope(p)}）\n{p.body.strip()}")
    text = (_PROMPT_HEAD
            + "\n【程序护栏】\n" + ("\n".join(g_lines) if g_lines else "（没有）")
            + "\n\n【已生效的规则】\n" + ("\n\n".join(e_lines) if e_lines else "（没有）")
            + "\n\n【待确认的规则】\n" + ("\n\n".join(n_lines) if n_lines else "（没有）") + "\n")
    return text, codes


_CODE_RE = re.compile(r"(?<![A-Za-z0-9]) ?([EGN]\d{1,4})(?![0-9]) ?")


def _named(why: str, codes: dict[str, str], titles: dict[str, str]) -> str:
    """理由里模型还是写了「E7」「G1」这种编号（实测会写）：换成标题 / 护栏原文的开头。对不上的原样留着。"""
    def repl(m: re.Match) -> str:
        ref = codes.get(m.group(1))
        title = titles.get(ref or "")
        return f"「{title}」" if title else m.group(0)

    return _CODE_RE.sub(repl, why)


def _clean_why(text) -> str:
    try:
        from bll.ai.sanitize import sanitize_reply

        return sanitize_reply(str(text or "")).strip()
    except Exception:  # noqa: BLE001
        return str(text or "").strip()


def _squash(text: str) -> str:
    return re.sub(r"\s+", "", str(text or ""))


def verified_quote(quote, body: str) -> str:
    """模型摘的那一句：去掉空白之后逐字在正文里、又不短于 `QUOTE_MIN_CHARS` 才留，否则空串。留下的照模型写的原样
    （首尾空白去掉）——对照窗按「中间可以夹空白」去正文里找它。"""
    q = str(quote or "").strip()
    flat = _squash(q)
    if len(flat) < QUOTE_MIN_CHARS or flat not in _squash(body):
        return ""
    return q


def parse(obj, codes: dict[str, str], titles: dict[str, str],
          bodies: dict[str, str] | None = None) -> tuple[list[Finding], int]:
    """模型回的 JSON → 发现。编号对不上、自己对自己、种类对不上（护栏那一种另一边不是护栏、规则之间写成护栏那一种）、
    没写理由的，都丢掉并计数；同一对正反报两次只留一条。`bodies`（编号 → 正文 / 护栏原文）给了就核摘句，
    没给（老调用方）摘句一律清空。"""
    out: list[Finding] = []
    dropped = 0
    seen: set[tuple] = set()
    items = obj.get("conflicts") if isinstance(obj, dict) else None
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            dropped += 1
            continue
        a = codes.get(str(item.get("a") or "").strip().upper())
        b = codes.get(str(item.get("b") or "").strip().upper())
        kind = str(item.get("kind") or "").strip()
        why = _named(_clean_why(item.get("why")), codes, titles)
        a_text, b_text = item.get("a_text"), item.get("b_text")
        if a is not None and a.startswith(GUARD_PREFIX) and b is not None and not b.startswith(GUARD_PREFIX):
            a, b = b, a                                  # 护栏写在前面了：换个位置
            a_text, b_text = b_text, a_text
        guard_side = b is not None and b.startswith(GUARD_PREFIX)
        if (not a or not b or a == b or a.startswith(GUARD_PREFIX) or kind not in KINDS or not why
                or guard_side != (kind == GUARD_KIND)):
            dropped += 1
            continue
        f = Finding(a, b, kind, why,
                    a_text=verified_quote(a_text, (bodies or {}).get(a, "")) if bodies else "",
                    b_text=verified_quote(b_text, (bodies or {}).get(b, "")) if bodies else "")
        key = (kind,) + f.pair
        if key in seen:
            continue
        seen.add(key)
        out.append(f)
    return out, dropped


# ---------------------------------------------------------------- 缓存

def cache_path() -> Path | None:
    try:
        from bll.knowledge import snapshot

        d = snapshot.shared_dir()
        return d / _CACHE_FILE if d is not None else None
    except Exception:  # noqa: BLE001
        return None


def fingerprint(live: list[Page], pending: list[Page], guards: list[Guard], model: str) -> str:
    rows = [(p.id, p.title, p.body, p.feature, p.layout, p.stage, int(p.priority or 0), p.status)
            for p in live + pending]
    raw = json.dumps({"v": AUDIT_VERSION, "m": model, "g": [(g.code, g.feature, g.text) for g in guards],
                      "r": rows}, ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _cache_read(key: str) -> dict | None:
    path = cache_path()
    if path is None or not path.is_file():
        return None
    try:
        got = json.loads(path.read_text(encoding="utf-8")).get(key)
    except (OSError, ValueError):
        return None
    return got if isinstance(got, dict) else None


def _cache_write(key: str, value: dict) -> None:
    path = cache_path()
    if path is None:
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        if not isinstance(data, dict):
            data = {}
        data.pop(key, None)
        data[key] = value
        while len(data) > _CACHE_KEEP:
            data.pop(next(iter(data)))
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
    except (OSError, ValueError) as exc:
        print(f"[rule-audit] 缓存写不下（不影响这一次）: {exc!r}", file=sys.stderr, flush=True)


def _from_cache(hit: dict) -> list[Finding]:
    out = []
    for c in hit.get("findings") or []:
        if isinstance(c, dict) and all(k in c for k in ("a", "b", "kind", "why")):
            out.append(Finding(str(c["a"]), str(c["b"]), str(c["kind"]), str(c["why"]),
                               a_text=str(c.get("a_text") or ""), b_text=str(c.get("b_text") or "")))
    return out


# ---------------------------------------------------------------- 跑

def _same_rule(a: Page | None, b: Page | None) -> bool:
    """两行是不是同一条规则（生效的那一版 `rule:N` 与它等审的改法 `ver:M`，身份编号一样）。"""
    if a is None or b is None or a.db_id is None or b.db_id is None:
        return False
    refs = (str(a.id), str(b.id))
    return a.db_id == b.db_id and all(r.startswith(("rule:", "ver:")) for r in refs)


def _settings(cfg: dict | None = None) -> dict:
    """`config/knowledge.yaml` 的 `conflicts` 段（模型名、思考链；段名沿用原先 AI 查冲突那一段，老配置照读）。"""
    from bll.knowledge.config import settings

    got = settings(cfg).get("conflicts") or {}
    return got if isinstance(got, dict) else {}


def _model_of(cfg: dict | None, llm_cfg: dict | None) -> tuple[str, dict, str]:
    """(配置里写的模型名, 模型配置, 实际会用的模型名)。缓存按「实际会用的」那个名字分开记——体检、读缓存、
    合并稿（`bll/rules/merge.py`）都从这里取，算出来的指纹才对得上。"""
    model = str(_settings(cfg).get("model") or "").strip()
    try:
        from bll.ai import llm_client

        llm_cfg = llm_cfg if llm_cfg is not None else llm_client.load_llm_config()
    except Exception:  # noqa: BLE001
        llm_cfg = llm_cfg or {}
    shown = model or str(((llm_cfg or {}).get("text") or {}).get("model") or "")
    return model, llm_cfg or {}, shown


def cached(live: list[Page], pending: list[Page], *, guards: list[Guard] | None = None, cfg: dict | None = None,
           llm_cfg: dict | None = None) -> Audit:
    """只读缓存、不调模型（对话里确认之前看一眼）。没查过 `ok` 为假。"""
    live, pending = ai_batch(live), ai_batch(pending)
    guards = guardrails() if guards is None else guards
    out = Audit(checked=len(live) + len(pending))
    _model, _cfg, shown = _model_of(cfg, llm_cfg)
    out.model = shown
    hit = _cache_read(fingerprint(live, pending, guards, shown))
    if hit is None:
        out.note = "这一批规则还没体检过。"
        return out
    out.ok, out.cached = True, True
    out.findings = _from_cache(hit)
    out.dropped = int(hit.get("dropped") or 0)
    return out


def run(live: list[Page], pending: list[Page], *, guards: list[Guard] | None = None, cfg: dict | None = None,
        llm_cfg: dict | None = None, chat_fn=None, should_stop=None, use_cache: bool = True,
        remember: bool = True) -> Audit:
    """体检一次。永不抛：没成就在 `note` 里说清为什么。`chat_fn` 留给测试塞假模型。
    `remember=False`：查完不写缓存（对话里的规则助手查一份草稿用：草稿每次都不一样，写进去只会把页签那一批挤出缓存）。"""
    live, pending = ai_batch(live), ai_batch(pending)
    guards = guardrails() if guards is None else guards
    out = Audit(checked=len(live) + len(pending))
    if len(live) + len(pending) < 1:
        out.ok = True
        return out
    conf = _settings(cfg)
    thinking = conf.get("thinking", False)
    thinking = None if thinking is None else bool(thinking)
    model, llm_cfg, shown = _model_of(cfg, llm_cfg)
    out.model = shown
    key = fingerprint(live, pending, guards, shown)
    if use_cache:
        hit = _cache_read(key)
        if hit is not None:
            out.ok, out.cached = True, True
            out.findings = _from_cache(hit)
            out.dropped = int(hit.get("dropped") or 0)
            return out
    if (llm_cfg or {}).get("mock"):
        out.note = "没体检：演示模式不调用模型。"
        return out
    prompt, codes = build_prompt(live, pending, guards)
    fn = chat_fn
    if fn is None:
        from bll.ai.llm_client import chat as fn
    try:
        result = fn([{"role": "user", "content": prompt}], cfg=llm_cfg, temperature=0.0,
                    model=model, thinking=thinking, should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001 - 连不上 / 超时都只说没查成
        print(f"[rule-audit] 让 AI 体检规则没成: {exc!r}", file=sys.stderr, flush=True)
        out.note = "没体检成：连不上模型服务或超时了。"
        return out
    if getattr(result, "stopped", False):
        out.note = "体检停下来了。"
        return out
    if getattr(result, "truncated", False):
        out.note = getattr(result, "truncated_note", "") or "没体检成：回答被截断了。"
        return out
    from bll.ai.llm_client import extract_json_object

    obj = extract_json_object(str(getattr(result, "content", "") or ""))
    if obj is None:
        out.note = "没体检成：回的不是能读的结果。"
        return out
    titles = {p.id: p.title for p in live + pending}
    titles.update({g.code: (g.text[:16] + ("…" if len(g.text) > 16 else "")) for g in guards})
    bodies = {p.id: p.body for p in live + pending}
    bodies.update({g.code: g.text for g in guards})
    out.findings, out.dropped = parse(obj, codes, titles, bodies)
    # 一条规则生效的那一版和它自己等审的改法本来就不一样（那就是改法）：模型报成矛盾也不算，丢掉不计数
    by_ref = {p.id: p for p in live + pending}
    out.findings = [f for f in out.findings if not _same_rule(by_ref.get(f.a), by_ref.get(f.b))]
    out.ok = True
    if remember:
        _cache_write(key, {"model": shown, "dropped": out.dropped,
                           "findings": [{"a": f.a, "b": f.b, "kind": f.kind, "why": f.why,
                                         "a_text": f.a_text, "b_text": f.b_text} for f in out.findings]})
    return out


# ---------------------------------------------------------------- 取数与筛掉判过的（界面、对话共用这一份）

def gather(conn, owner: str = "") -> tuple[list[Page], list[Page], str]:
    """体检要看的规则：(已生效的, 等审的, 读不出的原因)。

    已生效的 = 本机文件里的与公司库里生效的合在一起（`sources.merge`：库里的改法盖住文件里那一条、
    关掉的把它也关掉），只留状态是已确认的；等审的 = 公司库里列表上「待确认」那几行。收件规则都不在里面。
    **程序规则（随程序发的那几条，2026-10-12）不在里面**：本厂规则和它们说法不一样时以本厂的为准，那不算冲突；
    必守的那几条当护栏查（`_hard_guards`）。"""
    from bll.knowledge.model import is_hard_rule, is_rule
    from bll.knowledge.sources import load_shipped, merge
    from bll.rules import store

    files, _problems = load_shipped()
    live, why = store.live_pages(conn, owner)
    rows, why2 = store.list_entries(conn, owner=owner, limit=5000)
    effective = [p for p in merge([p for p in files if is_rule(p)], live)
                 if is_rule(p) and p.status == "confirmed" and not is_hard_rule(p)]
    pending = [p for p in rows if p.status == "pending"]
    return ai_batch(effective), ai_batch(pending), " ".join(s for s in (why, why2) if s)


def page_fp(page: Page) -> str:
    """一行的指纹（与 `rule_stats.version_of` 同一个算法）。"""
    from bll.rules.model import fingerprint as fp

    return fp(page.title, page.body)


def guard_fp(guard: Guard) -> str:
    from bll.rules.model import fingerprint as fp

    return fp(guard.code, guard.text)


def open_findings(found: Audit, pages: list[Page], guards: list[Guard] | None, dismissed: set) -> list[Finding]:
    """体检结果里还没判过「不算冲突」的那几条。`dismissed` 来自 `store.dismissed_keys`（按两边各自那一版的指纹认）。"""
    from bll.rules.store import pair_key

    guards = guardrails() if guards is None else guards
    fps = {p.id: page_fp(p) for p in pages}
    fps.update({g.code: guard_fp(g) for g in guards})
    out = []
    for f in found.findings:
        key = pair_key(f.a, fps.get(f.a, ""), f.b, fps.get(f.b, ""), f.kind)
        if key not in dismissed:
            out.append(f)
    return out
