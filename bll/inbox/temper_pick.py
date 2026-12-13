"""审单里逐片、逐层选钢化（2026-12-07 用户第 12 条）。

用户原话：「在ai审单界面，每一片玻璃都应该能单独选择钢化类型，包括每一片玻璃里的不同片也有不同的钢化类型。
当然，肯定需要保留现在的一起选钢化类型的模式。」

怎么摆
------
「钢化」那一行照旧有一起选的下拉（就是这一项本来的答案：`answers` 里 `temper` 那一格）；旁边「逐片…」打开一扇窗：
同一种玻璃配置的几行一组（`groups_of`，按产品名称归一后分），每组每一片玻璃一个下拉（全钢 / 半钢 / 弯钢 / 不钢化），
组能展开到每一行单改。哪一级算数（`prepare`）：**单行 > 组 > 一起选 > 资料里读到的**。

存哪
----
`form_drafts` 里单独一行 `form_key="inbox-temper"`（零 DDL；老版本不读这一行、也碰不到它，「inbox」那一行照旧）：

    {"groups": {组键: {"layers": [每一片的选择…], "label": 配置原文, "by", "at"}},
     "pieces": {行键: {"layers": […], "label": "BL-01 1200×800", "by", "at"}},
     "seen": [选的那一刻文件上写着的几种钢化说法]}

空串 = 这一片在这一级没选（照上一级）。组键 = 产品名称归一（`checklist.norm_text`）；行键 = 组键 + 编号 + 宽×高。
存是「先读、只换窗里摆着的那几条、马上写」（`save`）：资料变了、对不上现在这几组 / 几行的老选择**不删**，
结论的「说明」里说一句没用上（`stale_said`）——不悄悄丢。

往哪儿用
--------
- 「钢化」那一项（`rewrite`，在 `checklist.resolve` 之前换证据；`mark_manual` 在判完之后）：人碰过的那几组照算出来的写
  （人定的那几片照人的，没定的照资料；还有一片两边都没有的照旧算没收齐）；**每一组都由人碰过、每一片都有着落 = 人工答过**
  （MANUAL；一起选那一格折进每一组里、不再单独比冲突；选的那一刻文件上已经写着的几种说法不和人比冲突，同 2026-12-07 `seen`）。
  只碰了几组 = 别的照资料，整单写的说法照常比冲突。
- 工艺审核（`process_review.review` 的 `tempers`）：判每一片时照人定的钢化程度（`apply_to_spec`）。
- 整理 / 合同预览：临时信息里多一段「钢化逐片选：」（`notes_lines`，`handoff.notes_block` 摆进去），
  填表时程序照这一段改每一行产品名称里各片的钢化程度（`temper_said.apply_picks`，`ai_form._build` 调）。
- ERP：经已制合同的产品名称拿到，这里不管。

纯 bll、零 Qt、零模型。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

FORM_KEY = "inbox-temper"
ITEM_KEY = "temper"
#: 能选的四种（= 收件箱「钢化」那一项的选项，`config/inbox.example.yaml`）
LABELS = ("全钢", "半钢", "弯钢", "不钢化")
#: 窗里一组最多摆几行（同页签「尺寸」展开的上限）；再多的照旧按组那一级算
MAX_ROWS = 500
#: 临时信息里那一段的标题行（程序照它认，`parse_notes`）
NOTES_HEAD = "钢化逐片选："
#: 临时信息里那一段最多写几行单行的（再多的写一句「另有 N 行」，程序照组那一级改）
MAX_NOTE_ROWS = 300
#: 更改记录那一格写多长
_SAID_MAX = 300
#: 那扇窗上的字（电脑版 `ui/widgets/temper_pick_dialog`、网页版经 `dialog_data` 拿到，同一份；只有名字与数据，铁律 12）。
#: 下拉第一项（这一级不选、照上一级）的写法：组那一级「资料：全钢」（一起选过「一起选：全钢」），行那一级「同组：全钢」
TEXTS = {
    "title": "逐片选钢化",
    "glass": "玻璃",
    "pane": "第{i}片",
    "unreadable": "读不出几片玻璃",
    "more": "还有 {n} 行",
    "group": "{config}（{n} 行）",
    "group_doc": "资料：{x}",
    "group_all": "一起选：{x}",
    "row": "同组：{x}",
    "blank": "没写",
}


@dataclass
class Layer:
    """一片玻璃：给人看的名字（「第1片 6mm」）与资料里读到的钢化程度（四种之一，空 = 没写）。"""

    name: str
    doc: str = ""


@dataclass
class Row:
    """一行（一片或同尺寸的几片）：行键、编号、宽、高（原样的字）、数量、出处。"""

    key: str
    no: str = ""
    width: str = ""
    height: str = ""
    qty: str = ""
    source: str = ""

    @property
    def label(self) -> str:
        size = f"{self.width}×{self.height}" if self.width and self.height else ""
        return " ".join(x for x in (self.no, size) if x)


@dataclass
class Group:
    """同一种玻璃配置：组键、配置原文（第一次见到的那种写法）、每一片、这一种下面的行。
    `unkeyed`：这一种里认不出是哪一行的（没编号也没尺寸），只能照组那一级算。"""

    key: str
    config: str
    layers: list = field(default_factory=list)
    rows: list = field(default_factory=list)
    unkeyed: int = 0

    @property
    def readable(self) -> bool:
        return bool(self.layers)

    @property
    def lines(self) -> int:
        return len(self.rows) + self.unkeyed


@dataclass
class State:
    """这一单逐片选钢化算出来的那一份（`prepare`）。`by_group` / `by_row`：每一片最后算哪一种（组那一级 / 每一行）；
    `decided`：组那一级每一片是不是人定的（组的选择或一起选）；`touched`：这一组人碰过（组那一级有一片是人定的，或有一行
    单独选过）；`resolved`：这一组每一行每一片都有着落（人定的或资料写着的）；
    `picked`：存着的选择里至少有一条对得上现在的组 / 行；`stale`：对不上的那几条的名字。"""

    groups: list = field(default_factory=list)
    picks: dict = field(default_factory=dict)
    all_value: str = ""
    by_group: dict = field(default_factory=dict)
    by_row: dict = field(default_factory=dict)
    decided: dict = field(default_factory=dict)
    touched: dict = field(default_factory=dict)
    resolved: dict = field(default_factory=dict)
    picked: bool = False
    stale: list = field(default_factory=list)

    def counted(self) -> list:
        """算进「都选过了没有」的那几组：读得出几片的、或者下面有行的（读不出又没有行的多半只是个产品名，不算）。"""
        return [g for g in self.groups if g.layers or g.rows]

    def all_touched(self) -> bool:
        """每一组人都碰过（一起选也算碰过每一组）。"""
        groups = self.counted()
        return bool(groups) and all(self.touched.get(g.key) for g in groups)

    def all_resolved(self) -> bool:
        """每一组每一片都有着落。"""
        groups = self.counted()
        return bool(groups) and all(self.resolved.get(g.key) for g in groups)

    def source_text(self) -> str:
        """「从哪来」那一格：人工逐片选（谁 什么时候，取最近的一条）。"""
        latest = ("", "")
        for part in ("groups", "pieces"):
            for v in (self.picks.get(part) or {}).values():
                at = str(v.get("at") or "")
                if at >= latest[1]:
                    latest = (str(v.get("by") or ""), at)
        who = latest[0].split("@")[0]
        tail = " ".join(x for x in (who, latest[1][:16]) if x)
        return f"人工逐片选（{tail}）" if tail else "人工逐片选"


# ---------------------------------------------------------------- 键

def group_key(config) -> str:
    from bll.inbox.checklist import norm_text

    return norm_text(config)


def _norm_num(text) -> str:
    """宽 / 高比较用：1200.0 与 1200 是同一个数；认不出原样（去空白）。"""
    s = re.sub(r"\s+", "", str(text or ""))
    try:
        v = float(s)
    except ValueError:
        return s
    if v.is_integer():
        return str(int(v))
    from bll.numfmt import fmt_num

    return fmt_num(v, 3)


def row_key(gkey: str, no, width, height) -> str:
    from bll.inbox.checklist import norm_text

    return "|".join((gkey, norm_text(no), _norm_num(width), _norm_num(height)))


def combo(labels) -> str:
    """几片的钢化程度收成一句（按四种的先后、去重）：「全钢」「全钢+半钢」。有一片没定（空）的不写进去。"""
    got = {str(x) for x in labels or () if str(x)}
    return "+".join(x for x in LABELS if x in got)


def _fit(layers, n: int) -> list:
    return (list(layers or ()) + [""] * n)[:n]


# ---------------------------------------------------------------- 分组

def _layer_name(i: int, pane) -> str:
    from bll.inbox.glass_spec import fmt_mm

    try:
        thick = f"{fmt_mm(float(pane.thickness_mm))}mm"
    except (TypeError, ValueError):
        thick = ""
    return f"第{i}片 {thick}".strip()


def groups_of(pieces) -> list[Group]:
    """这一单的产品（`products.Piece`）按配置分组；每一组读出几片玻璃与资料里各片的钢化程度（`glass_spec`，零模型）。
    逐片的行（`row`）按「编号 + 宽 × 高」认，几份文件写的同一行只算一行；没编号也没尺寸的数进 `unkeyed`。"""
    from bll.inbox import glass_spec

    order: list[Group] = []
    by_key: dict[str, Group] = {}
    seen_rows: dict[str, set] = {}
    for p in pieces or ():
        name = str(getattr(p, "name", "") or "").strip()
        gk = group_key(name) if name else ""
        if not gk:
            continue
        g = by_key.get(gk)
        if g is None:
            spec = glass_spec.read(name)
            layers = [] if spec.unreadable else [Layer(_layer_name(i, pane), glass_spec.temper_label(pane))
                                                 for i, pane in enumerate(spec.panes, 1)]
            g = Group(gk, name, layers)
            by_key[gk] = g
            seen_rows[gk] = set()
            order.append(g)
        if not getattr(p, "row", False):
            continue
        no = str(getattr(p, "no", "") or "").strip()
        w = str(getattr(p, "width", "") or "").strip()
        h = str(getattr(p, "height", "") or "").strip()
        if not no and not (w and h):
            g.unkeyed += 1
            continue
        rk = row_key(gk, no, w, h)
        if rk in seen_rows[gk]:
            continue
        seen_rows[gk].add(rk)
        g.rows.append(Row(rk, no, w, h, str(getattr(p, "qty", "") or "").strip(),
                          str(getattr(p, "source", "") or "").strip()))
    return order


# ---------------------------------------------------------------- 存取

def _clean_layers(raw) -> list:
    out = []
    for x in raw if isinstance(raw, (list, tuple)) else ():
        s = str(x or "").strip()
        out.append(s if s in LABELS else "")
    return out


def normalize(values) -> dict:
    """存着的那一行 → {"groups", "pieces", "seen"}；认不出的格、一片都没选的条丢掉。"""
    values = values if isinstance(values, dict) else {}

    def part(name: str) -> dict:
        got = values.get(name)
        out: dict = {}
        for k, v in (got.items() if isinstance(got, dict) else ()):
            if not isinstance(v, dict):
                continue
            layers = _clean_layers(v.get("layers"))
            if any(layers):
                out[str(k)] = {"layers": layers, "label": str(v.get("label") or ""),
                               "by": str(v.get("by") or ""), "at": str(v.get("at") or "")}
        return out

    seen = [str(x) for x in (values.get("seen") or ()) if str(x)] if isinstance(values.get("seen"), list) else []
    return {"groups": part("groups"), "pieces": part("pieces"), "seen": list(dict.fromkeys(seen))}


def load(conn, order_id: int, *, strict: bool = False) -> dict:
    """这一单存着的逐片选择。读不出：看的时候当没选过，写之前（`strict`）照抛——当成没选过再整行存回去会冲掉别人的。"""
    from bll.forms import load_draft

    try:
        values, _ = load_draft(conn, FORM_KEY, order_id=int(order_id))
    except Exception:  # noqa: BLE001 - 看的时候读不出就当没选过；写的时候不行
        if strict:
            raise
        return normalize({})
    return normalize(values)


def _said_one(label: str, layers) -> str:
    parts = [f"第{i}片{x}" for i, x in enumerate(layers or (), 1) if x]
    return f"{label}：{'、'.join(parts)}" if parts else f"{label}：照上一级"


def _join(parts: list) -> str:
    text = "；".join(parts)
    if len(text) <= _SAID_MAX:
        return text
    return text[:_SAID_MAX].rstrip("；") + f"……（共 {len(parts)} 条）"


def save(conn, order_id: int, groups: dict | None = None, pieces: dict | None = None, *,
         labels: dict | None = None, seen=(), actor: str = "") -> tuple[dict, int]:
    """存窗里摆着的那几条：`groups` / `pieces` = {键: [每一片的选择]}（一片都没选 = 撤回那一条）；
    `labels` = {键: 给人看的名字}；`seen` = 选的那一刻文件上写着的几种钢化说法（并进存着的那一份）。
    窗里没摆的键原样留着。一条都没变什么都不写。记一笔更改记录（`inbox_answer`，老客户端认得的那一个）。
    回（存完的那一份, 改了几条）。"""
    from bll import clock
    from bll.forms import save_draft
    from bll.inbox.answers import NO_ORDER_SAID
    from bll.store import changelog

    try:
        if order_id is None or int(order_id) <= 0:
            raise ValueError(NO_ORDER_SAID)
    except (TypeError, ValueError):
        raise ValueError(NO_ORDER_SAID) from None
    current = load(conn, order_id, strict=True)
    labels = labels or {}
    who = actor or changelog.actor_name()
    at = clock.now_str()
    old_said: list[str] = []
    new_said: list[str] = []
    for part, given in (("groups", groups), ("pieces", pieces)):
        store = current[part]
        for key, layers in (given or {}).items():
            key = str(key)
            layers = _clean_layers(layers)
            before = store.get(key)
            label = str(labels.get(key) or (before or {}).get("label") or key)
            if any(layers):
                if before is not None and before["layers"] == layers:
                    continue
                store[key] = {"layers": layers, "label": label, "by": who, "at": at}
                old_said.append(_said_one(label, before["layers"]) if before else f"{label}：照上一级")
                new_said.append(_said_one(label, layers))
            elif before is not None:
                store.pop(key)
                old_said.append(_said_one(label, before["layers"]))
                new_said.append(f"{label}：照上一级")
    if not new_said:
        return current, 0
    current["seen"] = list(dict.fromkeys([*current.get("seen", []), *(str(x) for x in seen or () if str(x))]))
    save_draft(conn, FORM_KEY, current, order_id=int(order_id), title="AI收件箱")
    changelog.record(conn, action="inbox_answer", entity_kind="order", entity_id=int(order_id),
                     order_id=int(order_id), field="钢化（逐片）", old=_join(old_said), new=_join(new_said),
                     note="人工逐片选", actor=actor)
    return current, len(new_said)


# ---------------------------------------------------------------- 哪一级算数

def all_value_of(answers: dict | None) -> str:
    """一起选的那一个：「钢化」那一格是人填的、正好是四种之一（确认推断、写了别的字的不算）。"""
    cell = (answers or {}).get(ITEM_KEY) if isinstance((answers or {}).get(ITEM_KEY), dict) else {}
    if str((cell or {}).get("mode") or "") != "fill":
        return ""
    value = str((cell or {}).get("value") or "").strip()
    return value if value in LABELS else ""


def prepare(pieces, picks: dict | None, answers: dict | None = None) -> State:
    """分组、套上存着的选择与一起选，算出每一组 / 每一行每一片最后算哪一种。"""
    groups = groups_of(pieces)
    picks = normalize(picks)
    st = State(groups=groups, picks=picks, all_value=all_value_of(answers))
    used_g: set = set()
    used_r: set = set()
    for g in groups:
        n = len(g.layers)
        stored = picks["groups"].get(g.key)
        gp = _fit((stored or {}).get("layers"), n)
        if stored is not None and n:
            used_g.add(g.key)
        level = [gp[i] or st.all_value or g.layers[i].doc for i in range(n)]
        decided = [bool(gp[i] or st.all_value) for i in range(n)]
        st.by_group[g.key] = level
        st.decided[g.key] = decided
        touched = any(decided) or (n == 0 and bool(st.all_value))
        if not n:
            resolved = bool(st.all_value)
        else:
            # 认不出是哪一行的、没有行的照组那一级算；每一行照它自己（下面）
            resolved = all(level) if (g.unkeyed or not g.rows) else True
        for r in g.rows:
            got = picks["pieces"].get(r.key)
            rp = _fit((got or {}).get("layers"), n)
            if got is not None and n:
                used_r.add(r.key)
                touched = True
            st.by_row[r.key] = [rp[i] or level[i] for i in range(n)]
            if not all(st.by_row[r.key]):
                resolved = False
        st.touched[g.key] = touched
        st.resolved[g.key] = bool(resolved)
    st.picked = bool(used_g or used_r)
    st.stale = ([str(v.get("label") or k) for k, v in picks["groups"].items() if k not in used_g]
                + [str(v.get("label") or k) for k, v in picks["pieces"].items() if k not in used_r])
    return st


def stale_said(st: State | None) -> str:
    """资料变过、对不上现在这几组 / 几行的老选择（数据，进「说明」组）；没有回空串。"""
    if st is None or not st.stale:
        return ""
    names = "、".join(st.stale[:5]) + ("等" if len(st.stale) > 5 else "")
    return f"逐片选的钢化有 {len(st.stale)} 条对不上这一单现在的玻璃，没有用上：{names}"


def _scope_key(scope: str) -> str:
    """证据上那一组配置的写法 → 组键。"""
    return group_key(scope)


#: 人碰过的那一组还有几片两边都没有着落（人没定、资料也没写）：那一条证据的 `partial`（同 `evidence.config_evidence` 的说法）
_UNSET_PART = "有几片没定钢不钢"


def group_evidence(st: State, g: Group, source: str) -> list:
    """人碰过的这一组 → 「钢化」那一项的几条证据（已收到；每一行最后算的收成几种，按先出现的先后）：几片都有着落的写
    「全钢」「全钢+半钢」；还有一片没着落的写有着落的那几片、`partial` 说还有几片没定（一片都没着落的写「没写」、只算占位）。
    读不出几片的组只在一起选过时有一条（一起选的那一种）。"""
    from bll.inbox.checklist import RECEIVED, Evidence

    counts: dict[tuple, int] = {}
    if not g.layers:
        if st.all_value:
            counts[(st.all_value, False)] = g.lines
    else:
        lists = [st.by_row.get(r.key) or [] for r in g.rows]
        if g.unkeyed or not g.rows:
            lists += [st.by_group.get(g.key) or []] * max(1, g.unkeyed)
        for labels in lists:
            slot = (combo(labels), not all(labels))
            counts[slot] = counts.get(slot, 0) + 1
        if not g.rows and not g.unkeyed:
            counts = {k: 0 for k in counts}          # 没有行的组（只有价档 / 只有产品名）：不写行数
    out = []
    for (text, missing), n in counts.items():
        # 同一组里几行选得不一样（一行全钢、一行半钢）是几片玻璃，不是一组两种说法：各给一个范围，彼此不比冲突
        # （`checklist._overlap`）；整单写的说法照旧和每一种比
        scope = g.config if len(counts) == 1 else f"{g.config}｜{text or TEXTS['blank']}"
        if text:
            out.append(Evidence(ITEM_KEY, text, kind=RECEIVED, source=source, scope=scope, lines=int(n),
                                partial=_UNSET_PART if missing else ""))
        else:
            out.append(Evidence(ITEM_KEY, TEXTS["blank"], kind=RECEIVED, source=source, scope=scope,
                                lines=int(n), partial=_UNSET_PART, blank=True))
    return out


def rewrite(found: list, answers: dict, st: State | None, *, spec=None, synonyms: dict | None = None,
            negations: dict | None = None) -> tuple[list, dict]:
    """在 `checklist.resolve` 之前换「钢化」那一项的证据（见文件头「往哪儿用」）。没有逐片选过（只有一起选）原样回。
    - 人碰过的那几组：资料里那一组的证据换成算出来的（`group_evidence`）；
    - 每一组都碰过：一起选那一格的答案已经折进每一组（`prepare`），不再单独作一条证据（不然整单的「全钢」和某一组的「半钢」
      当场比成冲突）；整单写的说法里，人选的那一刻已经写着的（`seen`）拿掉、不和人比冲突，之后才来的照常比。
    `spec` / `synonyms` / `negations`：认整单写的说法是哪一种（`checklist.evidence_norm`）。"""
    if st is None or not st.picked:
        return found, answers
    from bll.inbox.products import name_without_size

    touched = {g.key for g in st.counted() if st.touched.get(g.key)}
    if not touched:
        return found, answers

    def superseded(e) -> bool:
        if e.key != ITEM_KEY or not str(e.scope or "").strip():
            return False
        scope = str(e.scope)
        return _scope_key(scope) in touched or _scope_key(name_without_size(scope)) in touched

    kept = [e for e in found if not superseded(e)]
    source = st.source_text()
    for g in st.groups:
        if g.key in touched:
            kept.extend(group_evidence(st, g, source))
    if st.all_touched():
        cell = (answers or {}).get(ITEM_KEY) if isinstance((answers or {}).get(ITEM_KEY), dict) else {}
        seen = list(dict.fromkeys([*((cell or {}).get("seen") or ()), *st.picks.get("seen", [])]))
        answers = {**(answers or {}), ITEM_KEY: ({"seen": seen} if seen else {})}
        if seen and spec is not None:
            from bll.inbox.checklist import MANUAL, evidence_norm

            known = set(seen)
            kept = [e for e in kept if not (e.key == ITEM_KEY and not str(e.scope or "").strip() and e.kind != MANUAL
                                             and evidence_norm(spec, e, synonyms or {}, negations) in known)]
    return kept, answers


def mark_manual(items: list, st: State | None) -> None:
    """判完之后：每一组都由人碰过、每一片都有着落、判出来是已收到的，「钢化」那一项算人工答过（MANUAL）——
    状态只在这两种之间换，取值、证据、说明一个字不动（跟着问的几项判条件时这两种一样看，`checklist._condition`）。"""
    if st is None or not st.picked or not st.all_touched() or not st.all_resolved():
        return
    from bll.inbox.checklist import MANUAL, RECEIVED

    for r in items or []:
        if r.spec.key == ITEM_KEY and r.status == RECEIVED:
            r.status = MANUAL


def heard_now(result) -> list[str]:
    """存逐片选择时记下的「那一刻文件上写着的几种钢化说法」：「钢化」那一项的 `heard`，加上每一组资料里各片收成的那一句
    （每一组都选过之后那几条证据被换掉了，`heard` 里就没有它们）。"""
    item = next((r for r in (getattr(result, "items", None) or []) if r.spec.key == ITEM_KEY), None)
    out = [str(x) for x in (getattr(item, "heard", None) or ()) if str(x)]
    st = getattr(result, "temper", None)
    for g in (st.groups if st is not None else []):
        c = combo(layer.doc for layer in g.layers)
        if c:
            out.append(c)
    return list(dict.fromkeys(out))


# ---------------------------------------------------------------- 窗里摆什么（电脑版、网页版同一份）

def pickable(result) -> bool:
    """「钢化」那一行旁边摆不摆「逐片…」：这一单至少有一种读得出几片玻璃的配置。"""
    st = getattr(result, "temper", None)
    return st is not None and any(g.layers for g in st.groups)


def dialog_data(st: State | None) -> dict:
    """那扇窗要的数据：每一组（配置、几行、每一片的名字与资料里读到的、组那一级存着的选择与算出来的）、
    每一行（行键、编号与尺寸、数量、出处、存着的选择）。读不出几片又没有行的组不摆（多半只是个产品名）。"""
    if st is None:
        return {"options": list(LABELS), "all": "", "groups": [], "stale": 0, "texts": dict(TEXTS)}
    groups = []
    for g in st.groups:
        if not g.layers and not g.rows:
            continue
        n = len(g.layers)
        gp = _fit((st.picks["groups"].get(g.key) or {}).get("layers"), n)
        rows = []
        for r in g.rows[:MAX_ROWS]:
            label = r.label
            rows.append({"key": r.key, "label": label, "qty": r.qty, "source": r.source,
                         "text": f"{label} × {r.qty}" if r.qty else label,
                         "picks": _fit((st.picks["pieces"].get(r.key) or {}).get("layers"), n)})
        groups.append({"key": g.key, "config": g.config, "lines": g.lines, "readable": g.readable,
                       "text": TEXTS["group"].format(config=g.config, n=g.lines),
                       "layers": [{"name": layer.name, "doc": layer.doc} for layer in g.layers],
                       "picks": gp, "level": list(st.by_group.get(g.key) or [""] * n),
                       "rows": rows, "more": max(0, len(g.rows) - MAX_ROWS)})
    return {"options": list(LABELS), "all": st.all_value, "groups": groups, "stale": len(st.stale),
            "texts": dict(TEXTS)}


def fallback_text(level_label: str, *, all_value: str = "", group: bool) -> str:
    """下拉里第一项（这一级不选、照上一级）的名字（`TEXTS`）：组那一级是「资料：全钢」（一起选过就是「一起选：全钢」），
    行那一级是「同组：全钢」。没写写「没写」。"""
    shown = level_label or TEXTS["blank"]
    if group:
        return TEXTS["group_all"].format(x=all_value) if all_value else TEXTS["group_doc"].format(x=shown)
    return TEXTS["row"].format(x=shown)


def labels_from_dialog(data: dict) -> dict:
    """窗里每一条的名字（存的时候记进更改记录与那一条的 `label`）。"""
    out: dict = {}
    for g in (data or {}).get("groups") or []:
        out[str(g.get("key"))] = str(g.get("config") or "")
        for r in g.get("rows") or []:
            out[str(r.get("key"))] = f"{r.get('label') or ''}（{g.get('config') or ''}）"
    return out


def clean_submit(data: dict, groups: dict | None, pieces: dict | None) -> tuple[dict, dict]:
    """浏览器 / 窗交回来的选择只认窗里摆着的键、只认四种说法、按那一组有几片截齐。"""
    sizes: dict = {}
    row_group: dict = {}
    for g in (data or {}).get("groups") or []:
        sizes[str(g.get("key"))] = len(g.get("layers") or [])
        for r in g.get("rows") or []:
            row_group[str(r.get("key"))] = str(g.get("key"))
    out_g = {str(k): _fit(_clean_layers(v), sizes[str(k)]) for k, v in (groups or {}).items()
             if str(k) in sizes and sizes[str(k)]}
    out_p = {str(k): _fit(_clean_layers(v), sizes[row_group[str(k)]]) for k, v in (pieces or {}).items()
             if str(k) in row_group and sizes.get(row_group[str(k)])}
    return out_g, out_p


# ---------------------------------------------------------------- 临时信息里那一段

def _layers_text(labels) -> str:
    return "，".join(f"第{i}片{x or '没写'}" for i, x in enumerate(labels or (), 1))


def notes_lines(st: State | None, *, whole: bool = False) -> list[str]:
    """临时信息里「钢化逐片选：」那一段（`handoff.notes_block` 摆进去；整理与合同预览填表时程序照它改产品名称）。
    只写人定过的：组那一级有一片是人定的（组的选择或一起选）就写这一组每一片；单独改过的行一行一行写。
    没有逐片选过（只有一起选）回空——那时「钢化：全钢」那一行就够了。
    `whole`（2026-12-12 复核）：「钢化」那一项是人在几份资料的不同说法里定下的（`handoff` 那一段）、只用了一起选：
    照一起选的那一个把每一种配置每一片写出来——产品名称里的钢化程度由程序写，光一句「钢化：半钢」改不动它。"""
    if st is None or not (st.picked or (whole and st.all_value)):
        return []
    lines: list[str] = []
    rows_written = 0
    rows_left = 0
    for g in st.groups:
        if not g.layers:
            continue
        if any(st.decided.get(g.key) or ()):
            lines.append(f"{g.config}：{_layers_text(st.by_group.get(g.key))}")
        for r in g.rows:
            if r.key not in st.picks["pieces"]:
                continue
            if rows_written >= MAX_NOTE_ROWS:
                rows_left += 1
                continue
            head = f"编号 {r.label}" if r.no else f"尺寸 {r.label}"
            lines.append(f"{head}：{_layers_text(st.by_row.get(r.key))}")
            rows_written += 1
    if rows_left:
        lines.append(f"另有 {rows_left} 行单独选过，没有写在这里")
    return [NOTES_HEAD] + lines if lines else []


_LAYERS_RE = re.compile(r"第\s*(\d+)\s*片\s*(全钢|半钢|弯钢|不钢化|没写)")
_ROW_HEAD_RE = re.compile(r"^(编号|尺寸)\s*(.+)$")
_SIZE_TAIL_RE = re.compile(r"(?:^|\s)(\d+(?:\.\d+)?)\s*[×xX*＊]\s*(\d+(?:\.\d+)?)\s*$")


@dataclass
class NotePicks:
    """临时信息里那一段读出来的：几种配置每一片（[(配置原文, [每一片])]）、几行每一片（[(编号, 宽, 高, [每一片])]）。"""

    groups: list = field(default_factory=list)
    rows: list = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.groups or self.rows)


def parse_notes(text: str) -> NotePicks:
    """从临时信息里读「钢化逐片选：」那一段（`notes_lines` 写的样子；人改过也照改过的读）。一行认不出就跳过那一行。"""
    out = NotePicks()
    started = False
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not started:
            started = line == NOTES_HEAD
            continue
        if not line:
            break
        head, sep, body = line.rpartition("：")
        if not sep:
            head, sep, body = line.rpartition(":")
        if not sep:
            break
        found = _LAYERS_RE.findall(body)
        if not found:
            break
        n = max(int(i) for i, _x in found)
        labels = [""] * n
        for i, x in found:
            labels[int(i) - 1] = "" if x == "没写" else x
        m = _ROW_HEAD_RE.match(head.strip())
        if m:
            rest = m.group(2).strip()
            size = _SIZE_TAIL_RE.search(rest)
            w, h = (size.group(1), size.group(2)) if size else ("", "")
            no = rest[:size.start()].strip() if (size and m.group(1) == "编号") else ("" if m.group(1) == "尺寸" else rest)
            out.rows.append((no, w, h, labels))
        else:
            out.groups.append((head.strip(), labels))
    return out


# ---------------------------------------------------------------- 工艺审核用

def labels_for(st: State | None, pieces) -> list | None:
    """几份文件里写的同一片（`process_review._same_pieces` 那一组）最后算哪几种：先认行（编号 + 宽 × 高），再认组；
    人一样都没定过（没逐片选、没一起选）回 None——照资料判，一个字不动。"""
    if st is None or not (st.picked or st.all_value):
        return None
    group_hit = None
    for p in pieces or ():
        gk = group_key(getattr(p, "name", "") or "")
        rk = row_key(gk, getattr(p, "no", ""), getattr(p, "width", ""), getattr(p, "height", ""))
        if rk in st.by_row:
            return list(st.by_row[rk])
        if group_hit is None and gk in st.by_group:
            group_hit = list(st.by_group[gk])
    return group_hit


def apply_to_spec(spec, labels):
    """一种配置读出来的样子（`glass_spec.GlassSpec`）里每一片的钢化程度换成 `labels`（空串 = 这一片不动）；
    片数对不上、读不出的原样回。弯钢 = 钢化（原来是半钢的还是半钢）+ 弯；全钢 / 半钢 = 平的。"""
    import dataclasses

    from bll.inbox import glass_spec as gs

    if not labels or getattr(spec, "unreadable", "") or len(labels) != len(spec.panes):
        return spec
    panes = []
    changed = False
    for pane, want in zip(spec.panes, labels):
        if not want or want == gs.temper_label(pane):
            panes.append(pane)
            continue
        changed = True
        if want == gs.TEMPER_FULL:
            pane = dataclasses.replace(pane, temper=gs.TEMPER_FULL, bend="")
        elif want == gs.TEMPER_HALF:
            pane = dataclasses.replace(pane, temper=gs.TEMPER_HALF, bend="")
        elif want == gs.TEMPER_BENT:
            temper = pane.temper if pane.temper in (gs.TEMPER_FULL, gs.TEMPER_HALF) else gs.TEMPER_FULL
            pane = dataclasses.replace(pane, temper=temper, bend=pane.bend or "弯")
        elif want == gs.TEMPER_NONE:
            pane = dataclasses.replace(pane, temper=gs.TEMPER_NONE)
        panes.append(pane)
    return dataclasses.replace(spec, panes=panes) if changed else spec
