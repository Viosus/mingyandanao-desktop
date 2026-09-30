"""新规则和已有规则有没有冲突：**让模型按意思判断**，程序只管把规则摆给它、把它回的编号核实一遍。

由来：用户 2026-09-30「检测到新规则本身和已有规则冲突再提出二选一，这个检测完全要用语义去理解，
不要靠标签和模块」。营运部各人写了不少转换规则，升级时一起交成待确认的提议；两个人改同一条、
或者新写的一条和已有的一条说法相反，审核的人一条条看是看不出来的。

怎么做
------
- **不按标签预先筛**：待确认的每一条，和**全部**已有规则（随包的 + 公司库里已确认的）以及别的待确认规则
  一起交给模型；标签（用在哪、哪种单据、哪家客户）只当作这一条规则的说明文字摆给它看，
  「范围不重叠所以不冲突」这种判断也由模型按意思做，程序不替它做。
- 模型只回两类：**矛盾**（同一种情况下两条要求的做法不一样，照一条做就违反另一条）、
  **重复**（说的是同一件事，留一条就够）。都是「二选一」的事。
- **程序只做确定性的那一半**（铁律 1）：模型回的编号必须是这一次摆出去的，对不上的整条丢掉并数出来；
  「为什么」那句话剥掉格式记号（`bll/ai/sanitize`）；结果只当提醒，界面上一律标明「AI 看出来的，需人工核实」，
  二选一由有「审核确认」权限的人点。
- **按内容缓存**：同一批规则（编号、正文、状态都不变）问过一次就记在本机（快照同一个目录），
  审核的人反复打开页签不重复花钱；有一条变了就重问。

模型：缺省用 llm.yaml 的 text 段（强模型，判语义是长难活），`config/knowledge.yaml` 的 `conflicts.model` 可改；
思考链缺省关（同转格式那条：实测快一个数量级，判断不变差）。纯 bll、零 Qt。
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

from bll.knowledge.model import FEATURE_ZH, LAYOUT_ZH, STAGE_ZH, Page, priority_zh

KINDS = ("矛盾", "重复")
#: 缓存最多留几批（一批 = 一次提问的全部规则）
_CACHE_KEEP = 20


@dataclass
class Conflict:
    new_id: str        # 待确认那一条的 id（`db:12`）
    old_id: str        # 和它冲突的那一条（已有的，或另一条待确认的）
    kind: str          # 矛盾 / 重复
    why: str           # 模型的一句话（已剥格式记号）


@dataclass
class Report:
    ok: bool = False
    conflicts: list[Conflict] = field(default_factory=list)
    checked: list[str] = field(default_factory=list)      # 这一次查了哪几条待确认的
    dropped: int = 0                                       # 模型回的、编号对不上丢掉的条数
    model: str = ""
    cached: bool = False
    note: str = ""                                         # 没成时说给人听的一句

    def for_page(self, page_id: str) -> list[Conflict]:
        """跟这一条有关的冲突（它是新的那一条，或它被新的那一条冲突）。"""
        return [c for c in self.conflicts if page_id in (c.new_id, c.old_id)]


def _scope(p: Page) -> str:
    """规则的适用范围，写成人话摆给模型看（只当说明，不拿来筛）。"""
    bits = [f"用在：{FEATURE_ZH.get(p.feature, p.feature)}"]
    if p.layout not in ("", "any"):
        bits.append(f"单据：{LAYOUT_ZH.get(p.layout, p.layout)}")
    if p.stage not in ("", "global"):
        bits.append(f"阶段：{STAGE_ZH.get(p.stage, p.stage)}")
    if p.customer:
        bits.append(f"只对客户：{p.customer}")
    if p.match_terms:
        bits.append("原文出现这些词时才用：" + "、".join(p.match_terms))
    lvl = priority_zh(p)
    if lvl:
        bits.append(f"级别：{lvl}")
    return "；".join(bits)


def _block(code: str, p: Page) -> str:
    return f"[{code}]【{p.title}】（{_scope(p)}）\n{p.body.strip()}"


_PROMPT_HEAD = """你在帮一家玻璃厂审核「AI 规则」。AI 转单据、对话、核对时要照这些规则做。
下面先列【已有规则】，再列【待确认的新规则】（营运部的人刚交上来、还没生效的）。

请逐条判断：每一条待确认的新规则，和已有规则、以及和别的待确认新规则之间，有没有下面两种情况——
- 矛盾：同一种情况下两条要求的做法不一样，照其中一条做就违反另一条；
- 重复：两条说的是同一件事，留一条就够（写法不同、详略不同也算）。

判断的要求：
1. 只看规则的意思，不要看标题像不像、编号挨不挨着；
2. 每条后面括号里写着它用在哪、哪种单据、哪家客户——两条根本不会同时用上的（比如一条只管对账单、一条只管图纸），
   不算矛盾；
3. 一条比另一条写得更细、但不打架（是补充），不算矛盾，也不算重复；
4. 没有冲突的不要列；拿不准的不要列；
5. 「why」用一句中文说清两条哪里说得不一样（或说的是同一件事），要能让审核的人一眼看懂；
   why 里提到哪一条就写它的标题，不要写 N1、E3 这种编号（审核的人看不到编号）；
6. 编号只能用下面方括号里的那些（新规则是 N 开头，已有规则是 E 开头），不要自己编。

只输出一个 JSON 对象，不要写别的话：
{"conflicts": [{"new": "N 开头的编号", "old": "E 或 N 开头的编号", "kind": "矛盾 或 重复", "why": "一句话"}]}
没有冲突就输出 {"conflicts": []}。
"""


def build_prompt(pending: list[Page], existing: list[Page]) -> tuple[str, dict[str, str]]:
    """问法与编号表（编号 → 规则 id）。"""
    codes: dict[str, str] = {}
    old_lines, new_lines = [], []
    for i, p in enumerate(existing, start=1):
        codes[f"E{i}"] = p.id
        old_lines.append(_block(f"E{i}", p))
    for i, p in enumerate(pending, start=1):
        codes[f"N{i}"] = p.id
        new_lines.append(_block(f"N{i}", p))
    text = (_PROMPT_HEAD
            + "\n【已有规则】\n" + ("\n\n".join(old_lines) if old_lines else "（没有）")
            + "\n\n【待确认的新规则】\n" + "\n\n".join(new_lines) + "\n")
    return text, codes


def _settings(cfg: dict | None = None) -> dict:
    from bll.knowledge.config import settings

    got = settings(cfg).get("conflicts") or {}
    return got if isinstance(got, dict) else {}


def _fingerprint(pending: list[Page], existing: list[Page], model: str) -> str:
    rows = [(p.id, p.title, p.body, p.feature, p.layout, p.stage, p.customer,
             list(p.match_terms), int(p.priority or 0), p.status) for p in existing + pending]
    raw = json.dumps({"m": model, "n": [p.id for p in pending], "r": rows}, ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def batch_key(pending: list[Page], existing: list[Page]) -> str:
    """这一批规则的指纹（界面拿它认「查回来的结果是不是眼前这一批的」）。"""
    return _fingerprint(pending, existing, "")


def cache_path() -> Path | None:
    """缓存落在快照同一个目录（`<data_root>/knowledge/`）；测试里那个目录是隔离的。"""
    try:
        from bll.knowledge import snapshot

        p = snapshot.path()
        return p.parent / "rule_conflicts.json" if p is not None else None
    except Exception:  # noqa: BLE001
        return None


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
        print(f"[rule-conflicts] 缓存写不下（不影响这一次）: {exc!r}", file=sys.stderr, flush=True)


def _clean_why(text) -> str:
    try:
        from bll.ai.sanitize import sanitize_reply

        return sanitize_reply(str(text or "")).strip()
    except Exception:  # noqa: BLE001
        return str(text or "").strip()


#: 理由里的编号（连同模型在它前后空的那一格：「N1 要求…」换完是「「标题」要求…」，不留空格）
_CODE_RE = re.compile(r"(?<![A-Za-z0-9]) ?([EN]\d{1,4})(?![0-9]) ?")


def _named(why: str, codes: dict[str, str], titles: dict[str, str]) -> str:
    """理由里模型还是写了「E7」「N2」这种编号（实测会写）：换成那一条的标题——审核的人看不到编号。
    对不上的编号原样留着（不猜）。"""
    def repl(m: re.Match) -> str:
        pid = codes.get(m.group(1))
        title = titles.get(pid or "")
        return f"「{title}」" if title else m.group(0)

    return _CODE_RE.sub(repl, why)


def parse(obj, codes: dict[str, str], pending_ids: set[str],
          titles: dict[str, str] | None = None) -> tuple[list[Conflict], int]:
    """模型回的 JSON → 冲突。编号对不上、自己冲突自己、新的那一格不是待确认的，都丢掉并计数。
    `titles`：规则 id → 标题，给理由里的编号换标题用。"""
    out: list[Conflict] = []
    dropped = 0
    seen: set[tuple] = set()
    items = obj.get("conflicts") if isinstance(obj, dict) else None
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            dropped += 1
            continue
        new_id = codes.get(str(item.get("new") or "").strip().upper())
        old_id = codes.get(str(item.get("old") or "").strip().upper())
        kind = str(item.get("kind") or "").strip()
        why = _named(_clean_why(item.get("why")), codes, titles or {})
        if (not new_id or not old_id or new_id == old_id or new_id not in pending_ids
                or kind not in KINDS or not why):
            dropped += 1
            continue
        key = (kind,) + tuple(sorted((new_id, old_id)))
        if key in seen:                       # 两条待确认的互相冲突，模型常常正反各报一次
            continue
        seen.add(key)
        out.append(Conflict(new_id, old_id, kind, why))
    return out, dropped


def check(pending: list[Page], existing: list[Page], *, cfg: dict | None = None,
          llm_cfg: dict | None = None, chat_fn=None, should_stop=None,
          use_cache: bool = True) -> Report:
    """查一批待确认的规则。永不抛：没成就在 `note` 里说清为什么。`chat_fn` 留给测试塞假模型。"""
    out = Report(checked=[p.id for p in pending])
    if not pending:
        out.ok = True
        return out
    conf = _settings(cfg)
    model = str(conf.get("model") or "").strip()
    thinking = conf.get("thinking", False)
    thinking = None if thinking is None else bool(thinking)
    try:
        from bll.ai import llm_client

        llm_cfg = llm_cfg if llm_cfg is not None else llm_client.load_llm_config()
    except Exception:  # noqa: BLE001
        llm_cfg = llm_cfg or {}
    shown = model or str(((llm_cfg or {}).get("text") or {}).get("model") or "")
    out.model = shown
    key = _fingerprint(pending, existing, shown)
    if use_cache:
        hit = _cache_read(key)
        if hit is not None:
            out.ok, out.cached = True, True
            out.conflicts = [Conflict(**c) for c in hit.get("conflicts") or [] if isinstance(c, dict)]
            out.dropped = int(hit.get("dropped") or 0)
            return out
    if (llm_cfg or {}).get("mock"):
        out.note = "现在是 mock 模式，没有真的让 AI 查冲突。"
        return out
    prompt, codes = build_prompt(pending, existing)
    fn = chat_fn
    if fn is None:
        from bll.ai.llm_client import chat as fn
    try:
        result = fn([{"role": "user", "content": prompt}], cfg=llm_cfg, temperature=0.0,
                    model=model, thinking=thinking, should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001 - 连不上 / 超时都只说没查成
        print(f"[rule-conflicts] 让 AI 查冲突没成: {exc!r}", file=sys.stderr, flush=True)
        out.note = "这一次没能让 AI 查冲突（连不上模型或超时了）。"
        return out
    if getattr(result, "stopped", False):
        out.note = "查冲突停下来了。"
        return out
    if getattr(result, "truncated", False):
        out.note = getattr(result, "truncated_note", "") or "AI 的回答被截断了，这一次没查成。"
        return out
    from bll.ai.llm_client import extract_json_object

    obj = extract_json_object(str(getattr(result, "content", "") or ""))
    if obj is None:
        out.note = "AI 回的不是能读的结果，这一次没查成。"
        return out
    titles = {p.id: p.title for p in existing + pending}
    out.conflicts, out.dropped = parse(obj, codes, set(out.checked), titles)
    out.ok = True
    _cache_write(key, {"model": shown,
                       "conflicts": [c.__dict__ for c in out.conflicts], "dropped": out.dropped})
    return out


def gather(conn, owner: str = "") -> tuple[list[Page], list[Page], str]:
    """这一次要查的：(待确认的规则, 已有规则, 取不到公司库时的原因)。

    已有规则 = 随包（含本机文件）的规则 + 公司库里已确认的规则，库里同 slug 的盖住文件里的、
    「已关掉」的把文件里的关掉（同装配时的口径，`sources.merge`）。**一条都不按标签筛**。"""
    from bll.knowledge import store
    from bll.knowledge.model import is_rule
    from bll.knowledge.sources import load_shipped, merge

    files, _problems = load_shipped()
    db_rules, why = store.list_pages(conn, owner=owner, rules=True, limit=5000)
    confirmed = [p for p in db_rules if p.status in ("confirmed", "hidden")]
    existing = [p for p in merge([p for p in files if is_rule(p)], confirmed)
                if is_rule(p) and p.status == "confirmed"]
    pending = [p for p in db_rules if p.status == "pending"]
    return pending, existing, why
