"""合同加工要求里的工序，录进 ERP 时对上每一行每一片的工艺流程（2026-11-18，用户：「彩釉、外协镀膜等也要对上每一行的工艺」）。零 Qt。

真 ERP 里是怎么记的（2026-11-18 拿锦绣前程最近 300 张已工艺确认的订单，逐片比「这一片的工艺流程」与「产品那一层自带的」）：
- 彩釉、均质、外协镀膜这几道**跟着产品走**：ERP 产品层名里写着「彩釉」「均质」「镀膜」，那一层的工艺流程就带这一道
  （「8mm超白彩釉钢化」= 切割,磨边,彩釉,钢化,…；「15mm超白钢化镀膜」= …,钢化,外协镀膜,…）；300 张里员工没有一张逐片手加它们。
- 员工逐片手加的是打孔（`fees.routes`）、外协中空、夹层下架、包装。
- 我们合同的产品名称**不写彩釉**（2026-11-14 拍板，彩釉在加工要求「彩釉：」那一行）；均质、先钢后镀有时只写在加工要求里。

所以两步（铁律 1：哪几片、哪一道由程序按加工要求认，认不出的由人在录单窗里挑）：
1. **挑产品**（`apply_variants`）：这一种玻璃要做的那几片，照 ERP 的写法把工序字样插进层名（本厂资料 `erp.processes` 的 `name` / `at`：
   彩釉写在钢化前、均质写在钢化后），ERP 里**逐字有**这个产品就用它——和员工挑的是同一个；没有就照合同上那个名字对。
   人挑过的、记住的、要新建的那几行不动。
2. **改工艺流程**（`routes` → `approve.edit_processes`）：审核时尺寸确认之后、工艺确认之前，那几片的工艺流程里还没有这一道的，
   按 ERP 工序字典的先后插进去（`/BaseItem/ProDict` 的 BaseWip.FLine，各产品类别同一份：切割 10 < 磨边 28 < 打孔 80 < 彩釉 100 <
   钢化 160 < 均质 170 < 外协镀膜 175 < 夹层 201 < 中空 300 < 包装 400；字典里先后是 0 的几道外协要在本厂资料写 `after`）。
   产品自带的不重复加；**产品自带的哪一道都不删**。

做在哪几片（`panes`，本厂资料里每一道工序配一种）：
- faces：那一句写了第几面（「彩釉面在室外看第二面」「第一面和第二面」）：第 n 面是第 ⌈n/2⌉ 片（每片两个面，从室外往室内数）；
  没写面、这一种只有一片就是它；不止一片又没写 → 由人挑（第几片 / 每一片都做 / 不录进 ERP）。
- tempered：这一种里钢化（含半钢化）的那几片；那一句写了厚度（「10mm全钢化做均质处理」）只算那几个厚度的。
- coated：产品名称里写着 Low-E / 镀膜 / 几银的那几片。
- all：每一片。
几种玻璃的单子，那一句里写着是哪一种（`req_assemble.labels_for` 的「夹层中空玻璃」这类）只算那一种。
认它的字前面紧挨着「不」「无需」这类（`process_not_words`）算不做。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

SKIP = "-"
ALL = "all"
_SEG_SPLIT = re.compile(r"[；;。\n]")
_CLAUSE_SPLIT = re.compile(r"[，,]")
_FACE_RE = re.compile(r"第\s*([0-9]{1,2}|[一二三四五六七八九十]{1,3})\s*面")
_THICK_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:mm|MM|㎜|毫米|厘)")
_TEMPER_RE = re.compile(r"弯半钢化|弯钢化|半钢化|钢化")
#: 「彩釉：无」这种：认它的字后面紧跟着的是「不做」
_NONE_AFTER = ("无", "否", "不做", "不需要", "不要", "没有")
_CN = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def _cn_num(text: str) -> int | None:
    if text.isdigit():
        return int(text)
    if text == "十":
        return 10
    if len(text) == 1:
        return _CN.get(text)
    if len(text) == 2 and text[0] == "十":
        return 10 + (_CN.get(text[1]) or 0)
    if len(text) == 2 and text[1] == "十":
        return (_CN.get(text[0]) or 0) * 10
    return None


@dataclass
class ProcessNeed:
    """合同上一种玻璃（同名的几行）要做的一道工序。target：""（还没挑）/ SKIP（不录进 ERP）/ ALL / "0" / "0,2"（第几片，从 0 数）。"""
    key: str                 # 本厂资料里的名字（彩釉）
    wip: str                 # ERP 工序名
    after: str               # 排在哪道后面（空 = 照 ERP 工序字典的先后）
    product: str             # 合同上的产品名称
    panes: list = field(default_factory=list)       # 这一种每一片的名字（认不出是空）
    quote: str = ""          # 加工要求里认出它的那一句
    target: str = ""
    options: list = field(default_factory=list)     # [(target, 给人看的)]

    def pane_list(self) -> list[int] | None:
        """要做的那几片（从 0 数）；None = 每一片。没挑 / 不录回 []。"""
        if self.target == ALL:
            return None
        if not self.target or self.target == SKIP:
            return []
        return [int(x) for x in self.target.split(",") if x.isdigit()]


def panes_of(product: str) -> list[str]:
    """这一种玻璃每一片的名字（`sheet_facts.split_panes`）；认不出回 []。"""
    from bll.formats.sheet_facts import split_panes

    got = split_panes(product)
    if got is None:
        return []
    raw, idx = got
    return [raw[i].strip() for i in idx]


def _said(text: str, word: str, not_words) -> bool:
    """这一截里写了 word、而且不是「不做 word」。"""
    start = 0
    while True:
        at = text.find(word, start)
        if at < 0:
            return False
        before = text[max(0, at - 5):at].rstrip("：: ")
        bare = before.rstrip("做要需加进行")           # 「不用做」「无需」「不需要做」：去掉后面那几个字再看是不是「不」
        after = text[at + len(word):].strip("：: ；;。.，,")
        if not any(before.endswith(n) or bare.endswith(n) for n in not_words if n) and after not in _NONE_AFTER:
            return True
        start = at + len(word)


def _faces(text: str) -> list[int]:
    out = []
    for m in _FACE_RE.finditer(text):
        n = _cn_num(m.group(1))
        if n:
            out.append(n)
    return out


def _thicks(text: str) -> set[str]:
    return {m.group(1).rstrip("0").rstrip(".") if "." in m.group(1) else m.group(1) for m in _THICK_RE.finditer(text)}


def _pane_pick(mode: str, product: str, clause: str, segment: str):
    """按本厂资料里配的那种认法，这一句要做的那几片（从 0 数，一个 set）；认不出 / 定不了回 None；
    这一句说的不是这一种（写了厚度、这一种没有那个厚度的玻璃）回 "skip"。"""
    from bll.formats.sheet_facts import glass_layers

    names = panes_of(product)
    layers = glass_layers(product) or []
    count = len(names)
    if mode == "all":
        return set(range(count)) if count else None
    if mode == "faces":
        faces = _faces(clause) or _faces(segment)
        if faces:
            picked = {(n + 1) // 2 - 1 for n in faces}
            return picked if count and all(0 <= i < count for i in picked) else None
        return {0} if count == 1 else None
    if mode == "coated":
        picked = {i for i, layer in enumerate(layers) if layer.get("coated")}
        return picked or None
    if mode == "tempered":
        picked = {i for i, layer in enumerate(layers) if layer.get("temper")}
        thicks = _thicks(clause) or _thicks(segment)
        if thicks:
            if layers and not any(str(layer.get("thick")) in thicks for layer in layers):
                return "skip"
            picked = {i for i in picked if str(layers[i].get("thick")) in thicks}
        return picked or None
    return None


def _options(names: list[str], picked: set[int] | None) -> list[tuple[str, str]]:
    out = [(str(i), f"第 {i + 1} 片：{n}") for i, n in enumerate(names)]
    if picked and len(picked) > 1 and len(picked) < len(names):
        key = ",".join(str(i) for i in sorted(picked))
        out.append((key, "第 " + "、".join(str(i + 1) for i in sorted(picked)) + " 片"))
    out.append((ALL, "每一片都做"))
    out.append((SKIP, "不录进 ERP"))
    return out


def plan_needs(requirements, products: list[str], settings: dict) -> list[ProcessNeed]:
    """合同加工要求 → 每一种玻璃要做的工序（纯函数）。`products`：这一单的产品名称（同名的几行算一种）。"""
    from bll.formats.req_assemble import labels_for
    from bll.formats.sheet_facts import structure_label

    specs = settings.get("processes") or {}
    if not specs:
        return []
    not_words = list(settings.get("process_not_words") or [])
    lines = requirements if isinstance(requirements, list) else str(requirements or "").splitlines()
    kinds = [p for p in dict.fromkeys(_s(p) for p in products) if p]
    labels = labels_for(kinds) if len(kinds) > 1 else {}
    structs = {p: structure_label(p) for p in kinds} if len(kinds) > 1 else {}
    found: dict = {}                    # (key, product) -> [picked set | None, quote]
    for raw in lines:
        for segment in _SEG_SPLIT.split(_s(raw)):
            segment = segment.strip()
            if not segment:
                continue
            for key, spec in specs.items():
                for clause in _CLAUSE_SPLIT.split(segment):
                    if not any(_said(clause, w, not_words) for w in spec["words"]):
                        continue
                    scope = [p for p in kinds if labels.get(p) and labels[p] in clause] or \
                            [p for p in kinds if structs.get(p) and structs[p] in clause] or \
                            [p for p in kinds if labels.get(p) and labels[p] in segment] or kinds
                    for product in scope:
                        picked = _pane_pick(spec["panes"], product, clause, segment)
                        if picked == "skip":
                            continue
                        slot = found.setdefault((key, product), [set(), segment, False])
                        if picked is None:
                            slot[2] = True             # 这一句定不了是哪几片
                        else:
                            slot[0] |= picked
    out = []
    for (key, product), (picked, quote, unsure) in found.items():
        spec = specs[key]
        names = panes_of(product)
        need = ProcessNeed(key=key, wip=spec["wip"], after=spec.get("after", ""), product=product, panes=names,
                           quote=quote, options=_options(names, picked or None))
        if picked and not unsure:
            need.target = ALL if len(picked) == len(names) and len(names) > 1 else ",".join(str(i) for i in sorted(picked))
        out.append(need)
    return out


def problems(needs: list[ProcessNeed]) -> list[str]:
    return [f"加工要求里的「{n.key}」（{n.product or '未提供'}）还没挑做在哪几片" for n in needs if not n.target]


def choose(need: ProcessNeed, target: str) -> bool:
    if target in dict(need.options):
        need.target = target
        return True
    return False


# ---- 挑产品：ERP 里有现成的带这道工序的产品就用它 ----
def _insert(part: str, word: str, at: str) -> str:
    if word in part:
        return part
    paren = part.find("(") if "(" in part else part.find("（")
    head, tail = (part[:paren], part[paren:]) if paren > 0 else (part, "")
    m = _TEMPER_RE.search(head)
    if m is None:
        return head + word + tail
    if at == "before_temper":
        return head[:m.start()] + word + head[m.start():] + tail
    return head[:m.end()] + word + head[m.end():] + tail


def variant_name(product: str, needs: list[ProcessNeed], settings: dict) -> str:
    """照 ERP 的写法把这一种要做的工序字样插进那几片的层名；没有要插的、认不出这一种回空串。"""
    from bll.formats.sheet_facts import split_panes

    specs = settings.get("processes") or {}
    got = split_panes(product)
    if got is None:
        return ""
    raw, idx = got
    parts = [p.strip() for p in raw]
    changed = False
    for need in needs:
        spec = specs.get(need.key) or {}
        word, at = spec.get("name") or "", spec.get("at") or ""
        if not word or not at:
            continue
        panes = need.pane_list()
        for k, i in enumerate(idx):
            if panes is None or k in panes:
                new = _insert(parts[i], word, at)
                changed = changed or new != parts[i]
                parts[i] = new
    return "+".join(parts) if changed else ""


def apply_variants(plan) -> None:
    """按定了的工序给每一行挑 ERP 产品：带工序字样的那个名字 ERP 里逐字有（恰好一个，或按胶深挑得出一个）就用它；
    不然回到照合同上的名字对出来的那个。人挑过的（chosen）、记住的（remembered）、要新建的那几行不动。"""
    from bll.erp_api import match
    from bll.erp_api.order_push import is_new_item

    catalog = getattr(plan, "catalog", None) or []
    by_product: dict = {}
    for need in plan.processes:
        by_product.setdefault(match.norm(need.product), []).append(need)
    cache: dict = {}
    for line in plan.lines:
        how = line.get("how", "")
        if how in ("chosen", "remembered", "contract") or is_new_item(line.get("item")):
            continue                    # contract：跟着挑着的销售合同换上的产品（2026-12-04），工序照加在工艺流程里
        key = match.norm(line["product"])
        if key not in cache:
            name = variant_name(line["product"], by_product.get(key, []), plan.settings)
            hit = match.match_product(name, catalog, glue_depth=getattr(plan, "glue", "")) if name else {"item": None}
            cache[key] = (name, hit.get("item"))
        name, item = cache[key]
        if item is not None:
            if how != "process":
                line["plain"] = (line["item"], list(line["candidates"]), how)
            line.update(item=item, candidates=[], how="process", variant=name)
        elif how == "process":
            plain_item, plain_cands, plain_how = line.pop("plain", (None, [], ""))
            line.update(item=plain_item, candidates=plain_cands, how=plain_how)
            line.pop("variant", None)


def routes(needs: list[ProcessNeed], lines: list[dict], line_ids: dict) -> dict:
    """定了的工序 → {明细 ID（字）: [[工序, 排在哪道后面（空 = 照 ERP 先后）, 第几片（None = 每一片）]…]}。"""
    from bll.erp_api import match

    out: dict = {}
    for need in needs:
        if not need.target or need.target == SKIP:
            continue
        panes = need.pane_list()
        for index, line in enumerate(lines):
            sid = line_ids.get(index)
            if sid and match.norm(line["product"]) == match.norm(need.product):
                entry = [need.wip, need.after, panes]
                if entry not in out.setdefault(str(sid), []):
                    out[str(sid)].append(entry)
    return out


def skipped(needs: list[ProcessNeed]) -> list[str]:
    return [f"{n.key}（{n.product}）" for n in needs if n.target == SKIP]


# ---- 改工艺流程时用：ERP 那边每一片是第几片、工序先后 ----
def glass_tags(session, item_id) -> list[str]:
    """ERP 产品各层（`/BaseItem/Line`）里玻璃那几层的层号，按层的先后（= 从室外往室内）。"""
    from bll.erp_api import catalog

    rows = catalog.records(session.get_json("/BaseItem/Line", {"itemid": item_id}))
    rows = sorted(rows, key=lambda r: float(r.get("FLine") or 0))
    return [_s(r.get("ItemTag")) for r in rows if _s(r.get("LayType")) == "玻璃"]


def wip_dict(session) -> tuple[dict, list[str]]:
    """ERP 工序字典：({工序名: FLine}（先后是 0 的不算）, 全部工序名）。全部工序名照 ERP「工艺流程」窗那一排勾选框的先后
    （字典交回的先后；2026-12-08 读真 ERP：防火、来料、外协夹胶…先后是 0 的几道排在前头，切割 10 …终止工序 600）。"""
    got = session.post_form("/BaseItem/ProDict", {"KindNo": ""}) or {}
    order: dict = {}
    names: list[str] = []
    for w in got.get("BaseWip") or []:
        name = _s(w.get("WipName"))
        if not name or name in names:
            continue
        names.append(name)
        try:
            line = float(w.get("FLine"))
        except (TypeError, ValueError):
            continue
        if line > 0:
            order[name] = line
    return order, names


def wip_order(session) -> dict:
    """ERP 工序字典里每一道工序的先后（{工序名: FLine}；先后是 0 的不算）。"""
    return wip_dict(session)[0]


def insert_wip(wips: list[str], wip: str, after: str, order: dict) -> list[str] | None:
    """把 wip 插进这一片的工艺流程：写了 after 插在它后面（没有那一道回 None）；没写照 ERP 工序字典的先后
    （插在先后不大于它的最后一道后面）。已经有这一道原样交回。"""
    if wip in wips:
        return list(wips)
    out = list(wips)
    if after:
        if after not in out:
            return None
        out.insert(out.index(after) + 1, wip)
        return out
    if wip not in order:
        return None
    at = 0
    for j, w in enumerate(out):
        if w in order and order[w] <= order[wip]:
            at = j + 1
    out.insert(at, wip)
    return out
