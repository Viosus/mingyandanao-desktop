"""加工要求：几种玻璃写在一起、同一样不重复（2026-11-05 比对组组11，用户：「把程序的逻辑相关的部分写死，
比如“不要在加工要求中重复某一要求”」）。纯函数、零模型、零 Qt。

由来：组11 一张聊天截图里的表三行两种玻璃（两行 15+pvb+15 夹胶、一行 8+pvb+8+16A+12 夹胶中空），每一行的「备注」各写一遍
加工要求。整理加工要求那一步的模型**照原件一行一行写**——13 行里「精磨四边。」三遍、「钢化：不打任何钢化标；」两遍、
「夹层：PVB透明胶片；」三遍，程序原样印出去；哪一种不打钢化标、哪一种打 CCC 标也分不出来，包装那几行被并成一句
「木箱包装，自提。」（第三种明写「无需木箱包装」）。员工那份是：
「钢化：单夹胶玻璃不打任何钢化标，夹层中空玻璃打CCC标+代码；」「夹层：PVB透明胶片；单夹胶玻璃封靓边；」
「单夹胶玻璃木箱包装，中空夹层玻璃裸片，自提。」

分工（铁律 1）：
- **模型**说每一种玻璃要什么：几种都一样的写一份（`requirements`），某一种才有、或写法不一样的写在那一种下面（`by_product`）；
- **程序**排版：一字不差的只留一行，同一道工序（钢化、夹层、中空…）的几行并成一行、每一项只写一次，某一种自己的那几项
  前面写上是哪一种玻璃（`kind_label`：按产品名称数片、胶片、中空层，**不问模型**），包装按每一种各写各的。

这一份**只排版、不改字**：每一项的字原样留着，只去掉重复的、加上是哪一种。逐句核（数字、膜系号、钢化标……）在
`wording_pass` 里先做完再交到这里。
"""

from __future__ import annotations

import re

#: 加工要求里能并成一行的那几道工序（行首「工序：」）。膜系那一行「膜系X，膜面…；」不带冒号，按一字不差去重就够了
MERGE_HEADS = ("钢化", "彩釉", "均质", "夹层", "中空")
_HEAD_RE = re.compile(r"^(" + "|".join(MERGE_HEADS) + r")\s*[：:]\s*(.*)$")
#: 只写了工序名、后面什么都没有的一行（「中空；」，2026-11-17 换 qwen4-max 真跑组9 实见）
_BARE_RE = re.compile(r"^(" + "|".join(MERGE_HEADS) + r")\s*[；;。.，,]?\s*$")
_NO_RE = re.compile(r"^(\s*)(\d{1,2})(\s*[、.．]\s*)")
_ENDS = "。；;.，, "


def _strip_no(line: str) -> tuple[str, str]:
    """(去掉行首编号之后的行, 编号那一截；没有是空串)。"""
    m = _NO_RE.match(str(line or ""))
    if not m:
        return str(line or "").strip(), ""
    return str(line)[m.end():].strip(), m.group(0)


def key_of(line: str) -> str:
    """认「一字不差」用：去掉编号、空白、句末标点。"""
    body, _no = _strip_no(line)
    return re.sub(r"\s+", "", body).rstrip(_ENDS)


def head_of(line: str) -> str:
    """这一行是哪一道工序：行首「钢化：」这类回工序名；不带冒号的磨边那一行（「精磨四边。」「某某原片；精磨四边。」）回「磨边」；
    别的回空串（膜系、打孔开夹、成品质量、价格、包装提货……只按一字不差去重）。"""
    body, _no = _strip_no(line)
    m = _HEAD_RE.match(body)
    if m:
        return m.group(1)
    if "磨" in body and not body.startswith(("膜", "镀")) and len(body) <= 24 and "：" not in body:
        return "磨边"
    return ""


def _segments(body: str) -> list[str]:
    """「甲，乙；丙；」→ ["甲，乙", "丙"]（按分号切，每一截去掉首尾标点）。"""
    out = []
    for seg in re.split(r"[；;]", str(body or "")):
        seg = seg.strip().strip(_ENDS).strip()
        if seg:
            out.append(seg)
    return out


def _items(seg: str) -> list[str]:
    return [x.strip() for x in re.split(r"[，,、]", seg) if x.strip()]


def _dedupe_segments(segs: list[str]) -> list[str]:
    """同一项只留一次：一字不差的去掉；一截里的每一项另一截都写了的（「黑铝」对「黑铝，黑色结构胶」）也去掉。
    中空那一行的几项（「黑铝，黑色结构胶」与「折弯铝条」）不是重复，原样留着、交给调用方并成一截。"""
    kept: list[str] = []
    for seg in segs:
        core = re.sub(r"\s+", "", seg)
        if any(re.sub(r"\s+", "", k) == core for k in kept):
            continue
        mine = set(_items(seg))
        if mine and any(mine <= set(_items(k)) for k in kept):
            continue
        # 后来的一截把前面某一截整个包住了：留后来的那一截、去掉前面那一截
        kept = [k for k in kept if not (set(_items(k)) and set(_items(k)) < mine)]
        kept.append(seg)
    return kept


def _join_line(head: str, segs: list[str]) -> str:
    if head == "中空" and segs:
        # 中空那一行的第一截是一项一项的（铝条、结构胶、充氩气…），几截第一截并成一截、每一项只写一次（照 `program` 的先后）
        from bll.rules import program

        first: list[str] = []
        rest: list[str] = []
        for seg in segs:
            if not rest and not first:
                first.extend(_items(seg))
                continue
            items = _items(seg)
            if items and not any(re.search(r"飞边|见图纸", x) for x in items) and not rest:
                first.extend(items)
            else:
                rest.append(seg)
        first = list(dict.fromkeys(first))
        line = program._join_insulating("中空：", first, "；".join(rest) + ("；" if rest else ""))
        return line
    return f"{head}：" + "；".join(segs) + "；"


def merge_lines(lines: list[str]) -> list[str]:
    """**加工要求里同一样不写两遍**（程序逻辑，写死）：
    - 一字不差的行只留第一行（去掉编号与句末标点之后比）；
    - 同一道工序（`MERGE_HEADS`：钢化、彩釉、均质、夹层、中空）写了几行的并成一行，放在第一行的位置，每一项只写一次；
    - 原来带编号的（订单上「1、」「2、」那种），并完之后重新连号；
    - 只写了工序名、后面什么都没有的一行（「中空；」）并进同一道工序那一行，没有那一行就拿掉。
    别的一个字不动；先后不变（排先后是 `program.sort_by_process` 的事）。"""
    out: list[str] = []
    seen: set[str] = set()
    at: dict[str, int] = {}
    segs: dict[str, list[str]] = {}
    count: dict[str, int] = {}
    numbered = False
    for raw in lines or []:
        line = str(raw or "").rstrip()
        if not line.strip():
            continue
        body, no = _strip_no(line)
        numbered = numbered or bool(no)
        key = key_of(line)
        if key in seen:
            continue
        seen.add(key)
        bare = _BARE_RE.match(body)
        if bare:
            # 只写了工序名：说不出任何东西，并进同一道工序那一行（没有那一行就整行不要，见下面）
            head = bare.group(1)
            count[head] = count.get(head, 0) + 1
            if head not in at:
                at[head] = len(out)
                segs[head] = []
                out.append(no + body)
            continue
        m = _HEAD_RE.match(body)
        if m:
            head = m.group(1)
            count[head] = count.get(head, 0) + 1
            if head in at:
                segs[head].extend(_segments(m.group(2)))
                continue
            at[head] = len(out)
            segs[head] = _segments(m.group(2))
            out.append(no + body)
            continue
        out.append(no + body)
    for head, i in at.items():
        merged = _dedupe_segments(segs[head])
        _body, no = _strip_no(out[i])
        if not merged and _BARE_RE.match(_body):
            out[i] = None            # 这道工序哪一行都没写出东西：光秃秃的那一行拿掉
            continue
        if count[head] == 1 and merged == segs[head]:
            # 只有一行、里面也没有重复的：原样不动，只把句末的「。」写成「；」（工序那几行一律分号收尾，
            # 2026-11-05 真跑一遍写成「中空：…；飞边见图纸，飞边涂黑。」）
            if _body.endswith("。"):
                out[i] = no + _body[:-1] + "；"
            continue
        out[i] = no + (_join_line(head, merged) if merged else _body)
    out = [x for x in out if x is not None]
    if numbered:
        out = _renumber(out)
    return out


def _renumber(lines: list[str]) -> list[str]:
    """带编号的那几行重新从 1 连号（编号样子照第一行的；不带编号的行不动）。"""
    out: list[str] = []
    n = 0
    for line in lines:
        m = _NO_RE.match(line)
        if not m:
            out.append(line)
            continue
        n += 1
        out.append(f"{m.group(1)}{n}{m.group(3)}{line[m.end():]}")
    return out


# ---------------------------------------------------------------- 是哪一种玻璃

def _layers(config: str) -> tuple[int, int, int]:
    """(玻璃几片, 胶片几层, 中空层几层)；认不出回 (0, 0, 0)。"""
    from bll.formats import sheet_facts as sf

    parts = [sf._norm_config(p).strip() for p in sf._split_top(sf.layer_text(str(config or "")))]
    if not parts or any(not p for p in parts):
        return 0, 0, 0
    films = sum(1 for p in parts if sf._is_film(p))
    gaps = sum(1 for p in parts if sf._GAP_LAYER_RE.match(p)) + len(sf._cavity_like(parts))
    panes = sum(1 for p in parts if sf._GLASS_HEAD_RE.match(p) and not sf._is_film(p) and not sf._GAP_LAYER_RE.match(p))
    return panes, films, gaps


def kind_label(config: str) -> str:
    """一种玻璃叫什么（只看产品名称里几片、几层胶片、几个中空层）：夹层中空玻璃 / 三玻两腔中空玻璃 / 中空玻璃 /
    夹胶玻璃 / 单片玻璃；认不出回空串。"""
    from bll.formats.sheet_facts import structure_label

    panes, films, gaps = _layers(config)
    if not panes:
        return ""
    if gaps and films:
        return "夹层中空玻璃"
    if gaps:
        label = structure_label(config)
        return f"{label}中空玻璃" if label else "中空玻璃"
    if films:
        return "夹胶玻璃"
    return "单片玻璃"


def _thickness_tag(config: str) -> str:
    """几片玻璃的厚度连起来（「15+15」）：两种玻璃叫法撞了时用来分开。"""
    from bll.formats import sheet_facts as sf

    out = []
    for p in sf._split_top(sf.layer_text(str(config or ""))):
        p = sf._norm_config(p).strip()
        g = sf._GLASS_HEAD_RE.match(p)
        if g and not sf._is_film(p) and not sf._GAP_LAYER_RE.match(p):
            out.append(g.group(2))
    return "+".join(out)


def labels_for(configs: list[str]) -> dict[str, str]:
    """每一种玻璃写在加工要求里叫什么（{产品名称: 叫法}）。只夹胶的那一种和夹层中空的那一种在同一单里时，前者叫「单夹胶玻璃」
    （员工合同的叫法，免得「夹胶玻璃」被读成两种都算）；两种叫法撞了的前面接厚度（「15+15夹胶玻璃」），还撞就用产品名称本身。
    认不出的那一种用产品名称本身。"""
    configs = [c for c in dict.fromkeys(str(c or "").strip() for c in configs or []) if c]
    kinds = {c: kind_label(c) for c in configs}
    if any(k == "夹层中空玻璃" for k in kinds.values()):
        kinds = {c: ("单夹胶玻璃" if k == "夹胶玻璃" else k) for c, k in kinds.items()}
    out: dict[str, str] = {}
    for c in configs:
        k = kinds[c]
        if not k:
            out[c] = c
            continue
        if sum(1 for v in kinds.values() if v == k) > 1:
            tag = _thickness_tag(c)
            k = f"{tag}{k}" if tag else c
        out[c] = k
    seen: dict[str, int] = {}
    for c, k in out.items():
        seen[k] = seen.get(k, 0) + 1
    return {c: (c if seen[k] > 1 else k) for c, k in out.items()}


def _norm(s: str) -> str:
    return re.sub(r"[\s（）()]", "", str(s or "")).upper()


def match_config(name: str, configs: list[str]) -> str:
    """模型在 `by_product` 里写的那一种（照配置原样抄的）对上配置清单里的哪一种；对不上回空串。
    先一字不差，再去掉空白括号大小写；再看数字：厚度、中空层那几个数一样、清单里只有一种对得上的也算。"""
    name = str(name or "").strip()
    if not name:
        return ""
    for c in configs:
        if c == name:
            return c
    for c in configs:
        if _norm(c) == _norm(name):
            return c
    nums = re.findall(r"\d+(?:\.\d+)?", name)
    hits = [c for c in configs if nums and re.findall(r"\d+(?:\.\d+)?", c) == nums]
    return hits[0] if len(hits) == 1 else ""


# ---------------------------------------------------------------- 原件表格里哪一行是哪一种

_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


def _signature(config: str) -> list[str]:
    """一种玻璃的数字指纹：产品名称里的数按先后（「15mm超白钢化+PVB(透明)+15mm超白钢化」→ 15、15）。"""
    return _NUM_RE.findall(str(config or ""))


def _owners_of_line(line: str, sigs: dict[str, list[str]]) -> set[str]:
    """原件这一行写的是哪几种玻璃：这一种的数字指纹连着出现在这一行的数里（「15+pvb+15双超白…|2978|1169|…」）。"""
    nums = _NUM_RE.findall(line)
    out = set()
    for cfg, sig in sigs.items():
        if not sig or len(sig) > len(nums):
            continue
        if any(nums[i:i + len(sig)] == sig for i in range(len(nums) - len(sig) + 1)):
            out.add(cfg)
    return out


def attribute(common: list[str], groups: list[tuple[str, str, list[str]]], source: str
              ) -> tuple[list[str], list[tuple[str, str, list[str]]]]:
    """「都一样」那几行里**只在某几种玻璃那几行原件里写着**的项，挪到那几种下面（2026-11-05 比对组组11 真跑：表里只有
    15+pvb+15 那两行的备注写「封靓边」，模型三遍里两遍把「夹层：PVB透明胶片，封靓边；」写在都一样的那一份里，
    合同上看不出只有单夹胶玻璃封边）。判据只用原件：这一项的字逐字出现在原件的哪几行、那几行各是哪一种玻璃
    （按产品名称里的数认，一行认出两种的那一行不算）；出现的每一行都只认出一种、合起来又不是每一种都有，才挪。
    只管能并成一行的那几道工序（`MERGE_HEADS`）；对不上就原样不动。"""
    configs = [cfg for cfg, _lab, _ls in groups]
    if len(configs) < 2 or not str(source or "").strip():
        return common, groups
    sigs = {cfg: _signature(cfg) for cfg in configs}
    if any(not v for v in sigs.values()) or len({tuple(v) for v in sigs.values()}) < len(sigs):
        return common, groups
    lines = [re.sub(r"\s+", "", ln) for ln in str(source).splitlines() if ln.strip()]
    owned = [(ln, _owners_of_line(ln, sigs)) for ln in lines]
    moved: dict[str, list[str]] = {}
    kept: list[str] = []
    for line in common:
        body, no = _strip_no(line)
        m = _HEAD_RE.match(body)
        if not m:
            kept.append(line)
            continue
        head, stay = m.group(1), []
        for item in _items_of(_segments(m.group(2))):
            key = re.sub(r"\s+", "", item)
            hits = [own for ln, own in owned if key and key in ln]
            owners = set().union(*hits) if hits else set()
            if hits and all(len(own) == 1 for own in hits) and owners and owners != set(configs):
                for cfg in owners:
                    moved.setdefault(cfg, []).append(f"{head}：{item}；")
            else:
                stay.append(item)
        if stay:
            kept.append(no + f"{head}：" + "，".join(stay) + "；")
    if not moved:
        return common, groups
    return kept, [(cfg, lab, list(ls) + moved.get(cfg, [])) for cfg, lab, ls in groups]


# ---------------------------------------------------------------- 拼成一份

_EXCLUSIVE = {"中空": "gaps", "夹层": "films"}


def _labeled(label: str, seg: str, labels: set[str]) -> str:
    """一截前面写上是哪一种玻璃；模型已经写了某一种的叫法（「单夹胶玻璃封靓边」）就不再写。"""
    if any(seg.startswith(x) for x in labels if x):
        return seg
    return f"{label}{seg}"


def assemble(common: list[str], groups: list[tuple[str, str, list[str]]]) -> list[str]:
    """拼成一份加工要求（不含包装提货那一行，那一行由 `wording_pass.pack_line_by_product` 写）。

    `common`：几种都一样的那几行；`groups`：[(产品名称, 叫法, 只有这一种的那几行)]。
    - 同一道工序（`MERGE_HEADS` 与磨边）：每一种都一样 → 写一份不带叫法；不一样 → 一行里先写几种都一样的那几项，
      再写「〈叫法〉〈这一种自己的〉」，几种之间用「，」接。只有一种有、而按产品名称也只可能是它的（中空只有一种是中空玻璃、
      夹层只有一种有胶片）不写叫法。
    - 别的行：几种都写了一样的一份；只有某几种写了的前面写上叫法。
    最后过一遍 `merge_lines`（同一样不写两遍）。"""
    labels = {lab for _c, lab, _ls in groups if lab}
    structure = {cfg: _layers(cfg) for cfg, _lab, _ls in groups}
    n_products = len(groups)
    # 每一行认工序；同一道工序收齐「都一样的那几截」和「每一种自己的那几截」
    order: list[str] = []                          # 工序（或别的行的键）第一次出现的先后
    common_segs: dict[str, list[str]] = {}
    per: dict[str, dict[str, list[str]]] = {}      # 工序 → 叫法 → 几截
    plain: dict[str, str] = {}                     # 不并的行：键 → 原样那一行
    plain_who: dict[str, list[str]] = {}           # 不并的行：键 → 哪几种写了（空 = 都一样那一份里写的）

    def take(line: str, label: str | None) -> None:
        body, _no = _strip_no(line)
        if not body:
            return
        head = head_of(body)
        if head:
            m = _HEAD_RE.match(body)
            segs = _segments(m.group(2)) if m else [body.strip().strip(_ENDS)]
            if head not in order:
                order.append(head)
            if label is None:
                common_segs.setdefault(head, []).extend(segs)
            else:
                per.setdefault(head, {}).setdefault(label, []).extend(segs)
            return
        k = key_of(body)
        if k not in order:
            order.append(k)
            plain[k] = body
        if label is None:
            plain_who[k] = []
        elif plain_who.get(k) != []:
            plain_who.setdefault(k, []).append(label)

    for line in common or []:
        take(line, None)
    for _cfg, label, lines in groups:
        for line in lines or []:
            take(line, label)

    out: list[str] = []
    for k in order:
        if k in plain:
            who = plain_who.get(k, [])
            if not who or len(set(who)) >= n_products or set(who) >= set(_plain_eligible(plain[k], groups)):
                out.append(plain[k])
            else:
                out.append("，".join(_labeled(w, plain[k].strip().rstrip(_ENDS), labels) for w in dict.fromkeys(who))
                           + _end_of(plain[k]))
            continue
        head = k
        # 这一道工序哪几种玻璃会有：中空只有中空玻璃、夹层只有带胶片的；别的每一种都可能有
        eligible = _eligible(head, groups, structure)
        if head == "中空":
            out.extend(_insulating_lines(common_segs.get(head, []), per.get(head) or {}, eligible, labels))
            continue
        # 按「项」比（「夹层：PVB透明胶片，封靓边；」对「夹层：PVB透明胶片；」）：每一种会有的都写了的那几项是都一样的，
        # 剩下的才是这一种自己的（2026-11-05 真跑：模型把「PVB透明胶片」在两种下面各写了一遍）
        shared = _items_of(common_segs.get(head, []))
        mine = {lab: [x for x in _items_of(segs) if x not in shared] for lab, segs in (per.get(head) or {}).items()}
        mine = {lab: v for lab, v in mine.items() if v}
        if eligible and set(mine) >= set(eligible):
            first = mine[eligible[0]]
            inter = [x for x in first if all(x in mine[lab] for lab in eligible)]
            shared += [x for x in inter if x not in shared]
            mine = {lab: [x for x in v if x not in inter] for lab, v in mine.items()}
            mine = {lab: v for lab, v in mine.items() if v}
        if mine and list(mine) == eligible and len(eligible) == 1:
            # 这一道工序只可能是这一种的（中空只有一种中空玻璃、夹层只有一种带胶片）：不写叫法
            shared += mine[eligible[0]]
            mine = {}
        if head == "磨边":
            out.extend(_grind_lines(shared, mine, labels))
            continue
        labeled = [_labeled(lab, "，".join(v), labels) for lab, v in mine.items()]
        segs = (["，".join(shared)] if shared else []) + (["，".join(labeled)] if labeled else [])
        if segs:
            out.append(_join_line(head, segs))
    return merge_lines(out)


def _items_of(segs: list[str]) -> list[str]:
    """几截拆成一项一项（按逗号、顿号、分号），去重、保序。"""
    out: list[str] = []
    for seg in segs:
        for x in _items(seg):
            if x not in out:
                out.append(x)
    return out


def _plain_eligible(line: str, groups) -> list[str]:
    """不并的那一行哪几种玻璃会有（叫法）：膜系、膜面那一行只有镀了膜的才有，别的每一种都可能有。
    2026-11-14 武清：四种玻璃里两种中空 Low-E 各写了一句一模一样的「膜系Low-e，膜面在室外看第二面」，原先因为不是四种都写了就各自
    前面接叫法——两种都叫「三玻两腔中空玻璃」、连厚度也一样，叫法退成整串产品名称，印出来一行两串产品名称。"""
    body, _no = _strip_no(line)
    if body.strip().startswith(("膜系", "膜面")):
        from bll.formats.sheet_facts import _COATING_TOKEN_RE  # noqa: PLC2701 - 同仓，判据只此一份

        return [lab for cfg, lab, _ls in groups if _COATING_TOKEN_RE.search(str(cfg or ""))]
    return [lab for _cfg, lab, _ls in groups]


def _eligible(head: str, groups, structure: dict) -> list[str]:
    """这一道工序哪几种玻璃会有（叫法，按 `groups` 的先后）：中空 = 有中空层的，夹层 = 有胶片的，别的 = 每一种。"""
    if head in _EXCLUSIVE:
        idx = 2 if _EXCLUSIVE[head] == "gaps" else 1
        return [lab for cfg, lab, _ls in groups if structure.get(cfg, (0, 0, 0))[idx]]
    return [lab for _cfg, lab, _ls in groups]


def _insulating_lines(common: list[str], per: dict, eligible: list[str], labels: set[str]) -> list[str]:
    """中空那一行（几截之间用分号、第一截一项一项）：都一样的写一份；只有一种中空玻璃的不写叫法；几种中空玻璃写法不一样的
    「中空：〈叫法〉…，〈叫法〉…；」。"""
    shared = _dedupe_segments(list(common))
    mine = {lab: [x for x in _dedupe_segments(v) if x not in shared] for lab, v in per.items()}
    mine = {lab: v for lab, v in mine.items() if v}
    if mine and (len(eligible) <= 1 or len({tuple(v) for v in mine.values()}) == 1 and set(mine) >= set(eligible)):
        shared = _dedupe_segments(shared + [x for v in mine.values() for x in v])
        mine = {}
    segs = list(shared)
    if mine:
        segs.append("，".join(_labeled(lab, "，".join(v), labels) for lab, v in mine.items()))
    return [_join_line("中空", segs)] if segs else []


def _grind_lines(shared: list[str], mine: dict[str, list[str]], labels: set[str]) -> list[str]:
    """磨边那一行不带冒号（「精磨四边。」）：都一样写一份；不一样的「〈叫法〉精磨四边，〈叫法〉粗磨四边。」。"""
    if not mine:
        return ["；".join(shared) + "。"] if shared else []
    parts = (["；".join(shared)] if shared else []) + [_labeled(lab, "，".join(segs), labels) for lab, segs in mine.items()]
    return ["，".join(parts) + "。"]


def _end_of(line: str) -> str:
    s = str(line or "").rstrip()
    return s[-1] if s and s[-1] in "。；;" else "。"
