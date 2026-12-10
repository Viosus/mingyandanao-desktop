"""归一词典的「自动整理」：程序从库里找出像是同一个东西的几种写法，AI 判，记成待确认让人确认（2026-10-08）。

用户：「归一词典可以做一些自动化的总结，自动的去整理一些名词的替代写法，然后让人工确认」；拍板「程序找候选 + AI 判」。

分工（铁律 1：数字与落库不交给模型）：
1. **程序找候选**（`candidate_groups`，零模型）——从库里真出现过的写法里挑：
   - 客户名：订单、合同、任务单、客户资料里的客户名，外加客户资料里写明的简称（`customers.short_name`）；
   - 品名：料单的玻璃配置、任务单的产品名称。
   两种找法：①「写法只差空格、全半角、大小写、标点、mm」（`fold`）——几乎一定是同一个；②客户名去掉「有限公司 /
   有限责任公司 / 股份 / 集团 / 公司」之后，一个被另一个整个包住（简称与全称），或客户资料里写明的简称——**要 AI 判**。
2. **AI 判**（`judge`）：每一组是不是同一个东西、标准写法取哪一个、哪几个是它的别写法。**只许从这一组里挑**——
   标准写法与别写法都必须逐字是组里的某一个，挑出组外的字整组不收（`_take`）。AI 判「不是同一个」的整组不记。
3. **落库**（`propose`）：一律存成**待确认**（不看这个人有没有「维护 AI 规则」——自动整理出来的东西都要人过目），
   同一类型下这个别写法已经在词典里（不管生效还是待确认）就不再记。核对只认生效的（`semantics.Vocabulary.from_db`），
   待确认的不影响核对。
模型没配齐 / 没问成：只记①那一种（标准写法取出现次数最多的那个，一样多取最长的），②一组都不记。
2026-10-15 用户：界面上不说 AI 怎么干的活——结果那句不再接「这一次没让 AI 判（…）」「以前判过、这次没再问」。

一次最多交 `MAX_GROUPS` 组给模型（按出现次数排，先交最常见的），剩下的下一次再整理（已经记下的不会重复）。
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

#: 词典类型（与知识库「归一词典」页签那个下拉同名）
CUSTOMER = "客户名"
PRODUCT = "品名"

#: 一次最多交给模型几组
MAX_GROUPS = 40
#: 客户名去掉的公司后缀（只用来比「谁包住谁」，不改写任何一个原样的名字）
_SUFFIXES = ("股份有限公司", "有限责任公司", "有限公司", "集团", "股份", "公司")
_PUNCT = re.compile(r"[\s\-_.,，、·•()（）\[\]【】/／\\'\"“”‘’:：;；]+")


@dataclass
class Group:
    dict_type: str
    #: [(写法, 出现次数)]，次数多的在前
    members: list = field(default_factory=list)
    #: True = ①那一种（只差空格大小写这些），模型没配齐时也记
    certain: bool = False
    #: 程序给的缺省标准写法（①用）
    standard: str = ""


def fold(text: str, *, drop_mm: bool = False) -> str:
    """去空格、全半角、大小写、标点之后的样子（判「只差写法」用）。"""
    s = unicodedata.normalize("NFKC", str(text or "")).casefold()
    s = _PUNCT.sub("", s)
    if drop_mm:
        s = s.replace("mm", "")
    return s


def _core(name: str) -> str:
    """客户名去掉公司后缀之后的核心部分（判「简称被全称包住」用）。"""
    s = fold(name)
    changed = True
    while changed:
        changed = False
        for suf in _SUFFIXES:
            if s.endswith(suf) and len(s) > len(suf):
                s, changed = s[: -len(suf)], True
    return s


def gather(conn) -> tuple[dict[str, Counter], list[tuple[str, str]]]:
    """库里真出现过的写法：{类型: Counter(写法→次数)}，外加客户资料里写明的 (简称, 全称)。只读。"""
    def count(sql: str) -> Counter:
        out: Counter = Counter()
        try:
            rows = conn.execute(sql).fetchall()
        except Exception:  # noqa: BLE001 - 某张表读不出就少一个来源，不拦整理
            return out
        for r in rows:
            v = str(r[0] or "").strip()
            if v:
                out[v] += int(r[1] or 1)
        return out

    customers: Counter = Counter()
    for sql in ("SELECT customer, COUNT(1) FROM orders GROUP BY customer",
                "SELECT customer_raw, COUNT(1) FROM orders GROUP BY customer_raw",
                "SELECT customer, COUNT(1) FROM contracts GROUP BY customer",
                "SELECT customer, COUNT(1) FROM task_sheets GROUP BY customer",
                "SELECT name, COUNT(1) FROM customers GROUP BY name"):
        customers.update(count(sql))
    products: Counter = Counter()
    for sql in ("SELECT product_config, COUNT(1) FROM material_lines GROUP BY product_config",
                "SELECT product_name, COUNT(1) FROM task_sheets GROUP BY product_name"):
        products.update(count(sql))
    shorts: list[tuple[str, str]] = []
    try:
        for r in conn.execute("SELECT short_name, name FROM customers").fetchall():
            short, full = str(r[0] or "").strip(), str(r[1] or "").strip()
            if short and full and short != full:
                shorts.append((short, full))
                customers[short] += 0               # 简称也算出现过的写法（次数不加）
    except Exception:  # noqa: BLE001
        pass
    return {CUSTOMER: customers, PRODUCT: products}, shorts


def _known(conn) -> set[tuple[str, str]]:
    """词典里已经有的 (类型, 别写法)，不管生效还是待确认。"""
    try:
        return {(str(r[0] or ""), str(r[1] or "").strip())
                for r in conn.execute("SELECT dict_type, variant FROM normalize_dict").fetchall()}
    except Exception:  # noqa: BLE001
        return set()


def _pick_standard(members: list) -> str:
    """①那一种的缺省标准写法：出现次数最多的，一样多取最长的（全称通常更长），再一样按字面排第一个。"""
    return sorted(members, key=lambda m: (-m[1], -len(m[0]), m[0]))[0][0]


def candidate_groups(names: dict[str, Counter], shorts: list[tuple[str, str]],
                     known: set[tuple[str, str]] | None = None) -> list[Group]:
    """找候选组（零模型）。组里每个写法都已经是词典里的别写法时整组不要。按出现次数排、最多 `MAX_GROUPS` 组。"""
    known = known or set()
    groups: list[Group] = []
    seen_sets: set[frozenset] = set()

    def add(dict_type: str, members: list, certain: bool) -> None:
        members = sorted({m: c for m, c in members}.items(), key=lambda m: (-m[1], m[0]))
        if len(members) < 2:
            return
        key = frozenset(m for m, _c in members)
        if key in seen_sets:
            return
        std = _pick_standard(members)
        if all((dict_type, m) in known for m, _c in members if m != std):
            return                      # 这几种别写法词典里都已经有了
        seen_sets.add(key)
        groups.append(Group(dict_type=dict_type, members=members, certain=certain,
                            standard=_pick_standard(members)))

    for dict_type, counter in names.items():
        by_fold: dict[str, list] = {}
        for name, n in counter.items():
            f = fold(name, drop_mm=(dict_type == PRODUCT))
            if f:
                by_fold.setdefault(f, []).append((name, n))
        for members in by_fold.values():
            if len(members) > 1:
                add(dict_type, members, True)

    # 客户名：简称被全称包住（去掉公司后缀之后），或客户资料里写明的简称
    cust = names.get(CUSTOMER) or Counter()
    cores = [(name, _core(name), n) for name, n in cust.items()]
    for short, core_s, n_s in cores:
        if len(core_s) < 2:
            continue
        longer = [(name, n) for name, core, n in cores
                  if name != short and core != core_s and core_s in core]
        if longer:
            add(CUSTOMER, [(short, n_s), *longer], False)
    for short, full in shorts:
        add(CUSTOMER, [(short, cust.get(short, 0)), (full, cust.get(full, 0))], False)

    groups.sort(key=lambda g: -sum(n for _m, n in g.members))
    return groups[:MAX_GROUPS]


_PROMPT = """下面是一家玻璃深加工厂库里的几组写法，每一组是程序觉得「可能是同一个东西」的几种写法。
逐组判断，只输出一个 JSON 对象，不要别的字：
{{"groups": [{{"n": 组号, "same": true 或 false, "standard": "标准写法", "variants": ["别写法", ...]}}]}}

规则：
- same：这一组是不是同一个客户 / 同一种玻璃配置。拿不准就 false——认错了会把两家客户、两种玻璃当成一个。
- standard 与 variants 只能**原样**从这一组里挑，一个字都不许改、不许自己拼新写法。
- 客户名的标准写法取公司全称；玻璃配置的标准写法取写得最完整、最规范的那一个。
- variants 是要归到标准写法上的那几个（不含标准写法本身）；同一组里有不是同一个东西的，别放进 variants。

{body}"""


def _render(groups: list[Group]) -> str:
    lines = []
    for i, g in enumerate(groups, 1):
        lines.append(f"第 {i} 组（{g.dict_type}）：" + " / ".join(f"「{m}」" for m, _n in g.members))
    return "\n".join(lines)


def _take(group: Group, item: dict) -> list[tuple[str, str, str]]:
    """模型对一组的回答 → [(类型, 别写法, 标准写法)]。标准写法、别写法都得逐字是组里的；不是同一个就空。"""
    if not isinstance(item, dict) or item.get("same") is not True:
        return []
    names = {m for m, _n in group.members}
    standard = str(item.get("standard") or "")
    if standard not in names:
        return []
    variants = item.get("variants")
    if not isinstance(variants, list) or not variants:
        return []
    got = [str(v) for v in variants]
    if any(v not in names or v == standard for v in got):
        return []                       # 挑出组外的字 / 把标准写法当别写法：整组不收
    return [(group.dict_type, v, standard) for v in dict.fromkeys(got)]


def judge(groups: list[Group], *, cfg: dict | None = None, should_stop=None) -> tuple[list, str]:
    """让 AI 判几组。返回 ([(类型, 别写法, 标准写法)], 没让 AI 判时的原因——空串 = 判过了)。**会打网**，后台线程里调。

    ①那一种（只差空格、大小写、标点、mm）一律由程序定、不交给模型；只有别的几种问模型。
    没让 AI 判（模型没配齐、没问成、回的不是 JSON）：只收①那一种，原因交回去。"""
    from bll.knowledge.rule_keys import model_ready

    # ①那一种（只差空格、大小写、标点、mm）不问模型、由程序定（2026-10-14 真跑：「12mm超白钢化」×4 /「12超白钢化」×2 /
    # 「12MM 超白钢化」×1 交给模型，它挑了最少见、最不规范的那个当标准写法，常用的那个反倒成了它的待确认别写法）
    sure = [(g.dict_type, m, g.standard) for g in groups if g.certain
            for m, _n in g.members if m != g.standard]
    groups = [g for g in groups if not g.certain]

    def certain_only(why: str) -> tuple[list, str]:
        return list(sure), why

    if not groups:
        return list(sure), ""
    ok, why = model_ready(cfg)
    if not ok:
        return certain_only(why)
    from bll.ai import llm_client

    try:
        result = llm_client.chat([{"role": "user", "content": _PROMPT.format(body=_render(groups))}],
                                 cfg=cfg, temperature=0.0, thinking=False, should_stop=should_stop)
    except Exception as exc:  # noqa: BLE001 - 模型那头的错退回只收①
        first = (str(exc).strip().splitlines() or ["出错了"])[0][:60]
        return certain_only(f"没问成模型（{first}）")
    obj = llm_client.extract_json_object(str(getattr(result, "content", "") or ""))
    items = obj.get("groups") if isinstance(obj, dict) else None
    if not isinstance(items, list):
        return certain_only("模型回的不是那一份 JSON")
    out: list = []
    for item in items:
        try:
            n = int(item.get("n"))
        except (AttributeError, TypeError, ValueError):
            continue
        if 1 <= n <= len(groups):
            out += _take(groups[n - 1], item)
    return list(sure) + out, ""


def propose(conn, pairs: list[tuple[str, str, str]]) -> int:
    """记成待确认（不看权限：自动整理出来的都要人过目）。词典里已经有这个别写法的不记。返回记了几条。"""
    known = _known(conn)
    rows = []
    for dict_type, variant, standard in pairs:
        variant, standard = str(variant).strip(), str(standard).strip()
        if not variant or not standard or variant == standard or (dict_type, variant) in known:
            continue
        known.add((dict_type, variant))
        rows.append((dict_type, variant, standard, "pending"))
    if rows:
        conn.executemany(
            "INSERT INTO normalize_dict(dict_type, variant, standard, status) VALUES(?,?,?,?)", rows)
        conn.commit()
    return len(rows)


def tidy(conn, *, cfg: dict | None = None, should_stop=None) -> str:
    """整理一遍：找候选 → AI 判 → 记成待确认。返回一句中文结果。**会打网**（模型配齐时），后台线程里调。"""
    names, shorts = gather(conn)
    groups = candidate_groups(names, shorts, _known(conn))
    if not groups:
        return "没找到新的替代写法。"
    # AI 判过「不是同一个」的那几组记在本机，组里的写法没变就不再问（2026-10-14 真跑：每整理一次都把同几组再问一遍）
    seen = _judged_not_same()
    skipped = [g for g in groups if not g.certain and _group_key(g) in seen]
    ask = [g for g in groups if g not in skipped]
    pairs, why = judge(ask, cfg=cfg, should_stop=should_stop) if ask else ([], "")
    if not why:
        # 只看模型那一半的回答：只差空格大小写的那几组由程序定，它们的别写法也可能出现在别的组里
        by_program = {(g.dict_type, m) for g in ask if g.certain for m, _n in g.members if m != g.standard}
        took = {(t, v) for t, v, _s in pairs} - by_program
        _remember_not_same([g for g in ask if not g.certain
                            and not any((g.dict_type, m) in took for m, _n in g.members)])
    added = propose(conn, pairs)
    # 2026-10-15 用户：界面上不说 AI 怎么干的活——原先接「其中 N 组以前判过不是同一个，这次没再问」
    # 「这一次没让 AI 判（…），只记了…那几组」，删了；判法（问不问、只收哪几组）一点没变
    return f"找出 {len(groups)} 组可能是同一个东西的写法，记成待确认 {added} 条。"


_JUDGED_NAME = "normalize_not_same.json"


def _group_key(g: Group) -> str:
    return g.dict_type + "|" + "\x1f".join(sorted(m for m, _n in g.members))


def _judged_path():
    """按库分开（2026-11-15）：判过「不是同一个」的组是这家公司词典里的词，换一家公司不算数。"""
    try:
        from bll.knowledge import snapshot

        d = snapshot.shared_dir()
        return d / _JUDGED_NAME if d is not None else None
    except Exception:  # noqa: BLE001
        return None


def _judged_not_same() -> set[str]:
    import json

    path = _judged_path()
    try:
        got = json.loads(path.read_text(encoding="utf-8-sig")) if path is not None and path.is_file() else []
    except (OSError, ValueError):
        return set()
    return {str(x) for x in got} if isinstance(got, list) else set()


def _remember_not_same(groups: list[Group]) -> None:
    """记下这几组「不是同一个」。写不下去就算了：下次多问一遍而已。"""
    import json

    path = _judged_path()
    if path is None or not groups:
        return
    keys = sorted(_judged_not_same() | {_group_key(g) for g in groups})[-2000:]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(keys, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        pass

