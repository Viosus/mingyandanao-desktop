"""录进 ERP 的加工要求按工序排、写全（2026-12-02）。零 Qt。

用户 2026-12-02：「在录入erp时会填写细节加工要求，此时加工要求需要按顺序包含所有的工艺步骤，包括打孔、夹层合片、夹层下架等等
在合同上不会写的步骤……明言大脑需要能自动识别所有的工艺步骤，然后自动把没写到的补充进加工要求，方便人工修改。」
拍板写法：**每道工序一行，合同上说这道工序的那句接在后面**（「磨边：精磨四边」「夹层合片：PVB透明胶片」）；合同没写的只写工序名
（「切割」「夹层下架」）；膜系这类不属于哪道工序、排在合同前头的照旧排最前，固定话术这类排在后头的排最后；几种玻璃工序不同时，
只有部分玻璃做的那一道后面写是哪一种（「夹层合片（夹层中空玻璃）」，叫法同 `req_assemble.labels_for`）。

工序从哪来（全是 ERP 自己的，程序不编一道）
------------------------------------------
- 每一行 ERP 产品各层的工艺流程（`/BaseItem/Line` 每一层的 Wip，「切割,磨边,钢化,夹层合片,夹层下架,中空,包装」）并起来；
  要新建的产品用草稿里拿来的那几层（`new_product.ProductDraft.layers`）；同一个产品只读一次。
- 再并上这一行审核时要逐片加的（`fees.routes` 打孔、`processes.routes` 彩釉 / 均质 / 外协镀膜），插法同 `processes.insert_wip`。
- 先后按 ERP 工序字典（`/BaseItem/ProDict` 的 FLine，`processes.wip_order`）；字典里先后是 0 的几道（外协钢化单片、防火…）跟在它在
  工艺流程里前一道的后面。

合同那几行归到哪一道（`classify`，确定性）
------------------------------------------
1. 整行就是一道工序名（可带「（叫法）」）→ 那一道（只写工序名的那几行：程序补的，`bare_step`）；
2. 行首「前缀：」：前缀正是一道工序名 → 那一道；否则照 `remark_slots` 的 `process_aliases`（「夹胶」→ 夹层）与
   `flow_to_remark` 反查（夹层 → 夹层合片 / 夹层下架…，取这一单的工序里先做的那一道）；
3. 没有前缀按关键字（`remark_slots.keyword_steps`，代码层同缺省 `KEYWORDS`：精磨 → 磨边、PVB → 夹层、暖边 → 中空、裸片 / 自提 → 包装…）。
归不到哪一道的：在合同上排在第一句归到工序的那一行前面的放最前，其余放最后。归到了、这一单的工序里却没有那一道的，同样当归不到。

`arrange` 幂等（排过一遍再排一遍一字不差）；人在窗里改过之后只用 `insert_missing` 把新冒出来的工序名插到该在的位置、原来的字不动。
"""

from __future__ import annotations

import re

#: 没有前缀时按这些字认是哪一道（键是 `remark_slots` 里的工序组名）；配置 `remark_slots.keyword_steps` 盖上去
KEYWORDS: dict = {
    "包装": ("包装", "裸片", "裸包", "木箱", "铁架", "贴膜", "珍珠棉", "自提", "送至", "送到", "送货", "装柜"),
    "粘副框": ("副框", "附框"),
    "中空": ("中空", "暖边", "铝条", "间隔条", "结构胶", "充氩", "氩气", "丁基"),
    "夹层": ("PVB", "SGP", "EVA", "胶片", "夹层", "夹胶"),
    "均质": ("均质",),
    "彩釉": ("彩釉", "烤漆", "丝印"),
    "钢化": ("钢化", "CCC", "3C", "钢标", "打标"),
    "打孔": ("打孔", "开孔", "钻孔", "开夹", "挖缺", "门夹"),
    "磨边": ("精磨", "粗磨", "磨边", "磨四边", "倒角", "倒棱"),
    "切边": ("切边",),
}
#: `remark_slots` 读不到时的缺省（与 config/remark_slots.example.yaml 同值）
ALIASES: dict = {"切割": "切割", "切边": "切边", "磨边": "磨边", "打孔": "打孔", "彩釉": "彩釉", "钢化": "钢化",
                 "均质": "均质", "夹层": "夹层", "夹胶": "夹层", "中空": "中空", "粘副框": "粘副框", "附框": "粘副框",
                 "膜系": "膜系", "镀膜": "膜系", "包装": "包装", "U槽": "U槽", "标签": "标签"}
FLOW_TO_GROUP: dict = {"切割": "切割", "切边": "切边", "磨边": "磨边", "打孔": "打孔", "彩釉": "彩釉", "钢化": "钢化",
                       "外协钢化": "钢化", "均质": "均质", "夹层合片": "夹层", "夹层下架": "夹层", "外协夹胶": "夹层",
                       "中空": "中空", "外协中空": "中空", "粘副框": "粘副框", "包装": "包装"}
#: ERP 工序字典读不到时认「只写工序名」用的那几道（2026-11-19 真 ERP 的字典）
KNOWN_STEPS = ("切割", "磨边", "切边", "打孔", "彩釉", "钢化", "外协钢化", "均质", "外协镀膜", "夹层合片", "夹层下架", "中空",
               "粘副框", "包装", "外协中空", "防火", "来料", "外协夹胶", "外协钢化单片")

_PREFIX_RE = re.compile(r"^([^\s：:，,；;。（(]{1,10})(?:[（(]([^）)]{1,40})[）)])?\s*[：:]\s*(.*)$")
_BARE_RE = re.compile(r"^([^\s：:，,；;。（(]{1,10})(?:[（(]([^）)]{1,40})[）)])?$")
_ENDS = "。；;，, "


def _s(value) -> str:
    return str(value).strip() if value is not None else ""


def vocabulary() -> tuple[dict, dict, dict]:
    """(前缀 → 工序组, ERP 工序 → 工序组, 工序组 → 关键字)。配置盖在代码缺省上（升级机器读不到新增段）。"""
    aliases, flow, words = dict(ALIASES), dict(FLOW_TO_GROUP), {k: tuple(v) for k, v in KEYWORDS.items()}
    try:
        from bll.config import load_remark_slots

        slots = load_remark_slots() or {}
    except Exception:  # noqa: BLE001 - 读不到配置照代码缺省
        slots = {}
    for key, value in (slots.get("process_aliases") or {}).items():
        if _s(key) and _s(value):
            aliases[_s(key)] = _s(value)
    for key, value in (slots.get("flow_to_remark") or {}).items():
        if _s(key) and _s(value):
            flow[_s(key)] = _s(value)
    for key, value in (slots.get("keyword_steps") or {}).items():
        if _s(key) and isinstance(value, (list, tuple)):
            words[_s(key)] = tuple(_s(v) for v in value if _s(v))
    return aliases, flow, words


# ---- 工序路线 ----
def merge_routes(routes: list[list[str]], order: dict) -> list[str]:
    """几条工艺流程并成一条：各自的先后都留着（一道没见过就插在它在自己那条里前一道的后面），再按 ERP 字典的先后排稳
    （先后是 0 / 字典里没有的跟在前一道后面）。"""
    merged: list[str] = []
    for route in routes:
        for idx, wip in enumerate(route):
            if not wip or wip in merged:
                continue
            prev = next((route[j] for j in range(idx - 1, -1, -1) if route[j] in merged), None)
            if prev is None:
                merged.insert(0, wip) if idx == 0 and merged else merged.append(wip)
            else:
                merged.insert(merged.index(prev) + 1, wip)
    keys: dict = {}
    last = 0.0
    for wip in merged:
        line = order.get(wip)
        if line:
            last = float(line)
            keys[wip] = last
        else:
            keys[wip] = last + 0.5
    return sorted(merged, key=lambda w: keys[w])


def layer_route(rows: list[dict]) -> list[str]:
    """ERP 产品各层（`/BaseItem/Line` 那几行）的工艺流程并成一条（不排序；排序在 `merge_routes`）。"""
    out: list[str] = []
    ordered = sorted(rows or [], key=lambda r: float(r.get("FLine") or 0))
    for row in ordered:
        wips = [w.strip() for w in _s(row.get("Wip")).replace("，", ",").split(",") if w.strip()]
        for idx, wip in enumerate(wips):
            if wip in out:
                continue
            prev = next((wips[j] for j in range(idx - 1, -1, -1) if wips[j] in out), None)
            if prev is None:
                out.append(wip)
            else:
                out.insert(out.index(prev) + 1, wip)
    return out


def with_extras(route: list[str], extras: list, order: dict) -> list[str]:
    """这一行审核时要逐片加的几道（[[工序, 排在哪道后面, …]…]）插进路线；插不进去的接在最后。"""
    from bll.erp_api.processes import insert_wip

    out = list(route)
    for entry in extras or []:
        wip = _s(entry[0]) if entry else ""
        if not wip or wip in out:
            continue
        after = _s(entry[1]) if len(entry) > 1 else ""
        got = insert_wip(out, wip, after, order)
        out = got if got is not None else out + [wip]
    return out


# ---- 合同那几行归到哪一道 ----
def known_steps(order: dict | None = None, routes=None) -> set:
    names = set(KNOWN_STEPS) | set((order or {}).keys())
    for route in (routes or {}).values() if isinstance(routes, dict) else (routes or []):
        names.update(route)
    return names


def bare_step(line: str, steps) -> bool:
    """这一行是不是只写了一道工序名（可带「（叫法）」）：程序补的那种，不拿去认工序与包装。"""
    m = _BARE_RE.match(_s(line).rstrip(_ENDS))
    return bool(m and m.group(1) in set(steps))


def content_lines(lines, steps) -> list[str]:
    """去掉只写了工序名的那几行（`processes.plan_needs`、`pack_parts`、胶深用）。"""
    return [ln for ln in (lines or []) if not bare_step(ln, steps)]


def classify(line: str, route: list[str], vocab=None) -> tuple[str, str, str]:
    """(哪一道, 接在工序名后面的那句, 原来写着的叫法)；归不到回 ("", 原行, "")。`route` = 这一单并起来的工序。"""
    aliases, flow, words = vocab or vocabulary()
    text = _s(line)
    if not text:
        return "", "", ""
    bare = _BARE_RE.match(text.rstrip(_ENDS))
    if bare and bare.group(1) in route:
        return bare.group(1), "", _s(bare.group(2))

    def first_of(group: str) -> str:
        if group in route:
            return group
        return next((w for w in route if flow.get(w) == group), "")

    m = _PREFIX_RE.match(text)
    if m:
        head, label, body = m.group(1), _s(m.group(2)), _s(m.group(3)).rstrip(_ENDS)
        if head in route:
            return head, body, label
        group = aliases.get(head) or flow.get(head) or ""
        if group:
            step = first_of(group)
            return (step, body, label) if step else ("", text, "")
    upper = text.upper()
    for group, keys in words.items():
        if any(k and k.upper() in upper for k in keys):
            step = first_of(group)
            if step:
                return step, text.rstrip(_ENDS), ""
            break
    return "", text, ""


def _suffix(step: str, line_routes: dict, labels: dict, products: dict) -> str:
    """只有部分玻璃做的那一道后面写是哪一种：「（夹层中空玻璃）」；每一种都做回空串。"""
    known = {i: r for i, r in line_routes.items() if r}
    if not known:
        return ""
    having = [i for i, r in known.items() if step in r]
    kinds_all = {products.get(i, "") for i in known}
    kinds_with = {products.get(i, "") for i in having}
    if not having or kinds_with == kinds_all:
        return ""
    names = [labels.get(p) or p for p in dict.fromkeys(products.get(i, "") for i in having) if p]
    return f"（{'、'.join(names)}）" if names else ""


def arrange(lines, line_routes: dict, products: dict | None = None, order: dict | None = None) -> list[str]:
    """合同那几行 → 按工序一道一行（见文件头）。`line_routes`：{第几行明细: [工序…]}；`products`：{第几行明细: 产品名称}
    （叫法用）。一道工序都不知道（产品都没对上、ERP 读不出）原样交回。幂等。"""
    from bll.formats.req_assemble import labels_for

    lines = [_s(x) for x in (lines or []) if _s(x)]
    route = merge_routes([r for r in line_routes.values() if r], order or {})
    if not route:
        return lines
    products = products or {}
    labels = labels_for(list(dict.fromkeys(products.values())))
    vocab = vocabulary()
    front: list[str] = []
    back: list[str] = []
    bucket: dict = {}
    seen_step = False
    for line in lines:
        step, body, label = classify(line, route, vocab)
        if not step:
            (back if seen_step else front).append(line)
            continue
        seen_step = True
        bucket.setdefault(step, []).append((body, label))
    out = list(front)
    for step in route:
        suffix = _suffix(step, line_routes, labels, products)
        got = bucket.get(step) or [("", "")]
        for body, label in got:
            tag = f"（{label}）" if label else suffix
            out.append(f"{step}{tag}：{body}" if body else f"{step}{tag}")
    out.extend(back)
    return list(dict.fromkeys(out))


def insert_missing(lines, line_routes: dict, products: dict | None = None, order: dict | None = None) -> list[str]:
    """人改过的那几行：只把这一单的工序里还没写到的那几道（只写工序名）插到该在的位置，原来的字一个不动。"""
    from bll.formats.req_assemble import labels_for

    lines = [_s(x) for x in (lines or []) if _s(x)]
    route = merge_routes([r for r in line_routes.values() if r], order or {})
    if not route:
        return lines
    products = products or {}
    labels = labels_for(list(dict.fromkeys(products.values())))
    vocab = vocabulary()
    steps_of = [classify(ln, route, vocab)[0] for ln in lines]
    out, tags = list(lines), list(steps_of)
    for k, step in enumerate(route):
        if step in tags:
            continue
        before = set(route[:k])
        at = max((i for i, t in enumerate(tags) if t in before), default=-1) + 1
        if at == 0:
            after = set(route[k + 1:])
            later = [i for i, t in enumerate(tags) if t in after]
            at = later[0] if later else len(out)
        out.insert(at, step + _suffix(step, line_routes, labels, products))
        tags.insert(at, step)
    return out


# ---- 工艺流程打勾（2026-12-07 第 7 条）----
#: 这两组的工序不能新勾上：中空、夹层是产品结构定的（ERP「工艺流程」窗存的时候自己也拦：产品结构里没有中空 / 夹层，
#: 工序里就不许有中空 / 夹层；2026-12-08 读的 ERP 前端 `saveWip`）。产品自带的照样能勾掉
LOCKED_GROUPS = ("中空", "夹层")


def lock_reason(wip: str, order: dict) -> str:
    """这道工序为什么不能新勾上（这一种产品原本没有它）；能勾上回 ""。"""
    group = FLOW_TO_GROUP.get(wip) or ALIASES.get(wip) or ""
    if group in LOCKED_GROUPS or any(g in wip for g in LOCKED_GROUPS):
        return f"「{wip}」是产品结构定的，这一种产品不能新加"
    if wip not in (order or {}):
        return f"「{wip}」在 ERP 工序字典里没有先后，排不进去"
    return ""


def picked_route(base: list[str], picks: dict | None, order: dict) -> list[str]:
    """一行的工艺流程照人在「工艺流程」表里勾的改：`off` 里的拿掉，`on` 里的照 ERP 字典的先后插（插不进去的不加）。"""
    picks = picks or {}
    off = {_s(w) for w in picks.get("off") or []}
    out = [w for w in base if w not in off]
    from bll.erp_api.processes import insert_wip

    for wip in picks.get("on") or []:
        wip = _s(wip)
        if not wip or wip in out or wip in off:
            continue
        got = insert_wip(out, wip, "", order or {})
        if got is not None:
            out = got
    return out


def drop_bare(lines, removed) -> list[str]:
    """勾掉的那几道：只写了这道工序名的那几行（可带「（叫法）」）拿掉；写了别的字的行一个字不动。"""
    removed = {_s(w) for w in removed or [] if _s(w)}
    out = []
    for line in lines or []:
        m = _BARE_RE.match(_s(line).rstrip(_ENDS))
        if m and m.group(1) in removed:
            continue
        out.append(line)
    return out


__all__ = ["KEYWORDS", "KNOWN_STEPS", "LOCKED_GROUPS", "arrange", "bare_step", "classify", "content_lines", "drop_bare",
           "insert_missing", "known_steps", "layer_route", "lock_reason", "merge_routes", "picked_route", "vocabulary",
           "with_extras"]
