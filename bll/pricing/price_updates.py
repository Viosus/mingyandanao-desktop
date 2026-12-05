"""成本模型价表的改价：直接改一格并留历史、按厂家与生效日期加价、调价单读成改动、再导种子不冲掉改过的（2026-12-02）。

用户 2026-12-02：「我担心的是原片的价格和玻璃辅材的价格是浮动的，需要有办法去实时更新。」拍板四样都做、**只有管理员能改**：
设置「价目表」里成本模型那本双击改一格（改了全公司立刻用新价，每次改留一笔历史）、调价单整列导入（读成「哪几格从多少改到多少」，
点了才改）、原片价按厂家分并带生效日期（报价时选用哪家）、明言AI 读调价通知提议改哪几格（弹卡片确认才改）。
算的时候挑哪一格在 `bll/quote_core/prices.py`；这里只管写。

存在哪：都在云库 `price_rules` 里成本模型那本的格子上，**零 DDL**（`erpf_app` 没有 ALTER）——
- 历史记在那一格 `condition_json` 的 `history`（最近 `HISTORY_KEEP` 笔：哪天、谁、从多少改成多少、一句来由）；
- 厂家记 `supplier`、生效日期记 `valid_from`（YYYY-MM-DD）；
- 不是种子文件导进来的格子记 `source`（edit / import / ai），再导种子时照留。
更改记录（change_log）不记这些：它谁都看得到，价钱是敏感的（同报价页改一格那条口径）。

改一格的两种做法（`plan`）：
- 没写生效日期、或生效日期不晚于今天：**就地改**那一格的金额，历史里记一笔（写了日期的记进来由）；
- 生效日期在今天之后：**另加一格**同样的、带那个日期，到那天起自动用新价，在那之前照旧（`prices.in_force`）。
原片价写了厂家而那家这一种还没有格子：另加一格（带厂家）。

零 Qt；读文件只经 `bll.formats.content.read_content`。会上屏的话只说结果与原因（铁律 12）。
"""

from __future__ import annotations

import datetime as _dt
import json
import logging
import re
from dataclasses import dataclass, field

from bll.numfmt import fmt_num
from bll.quote_core.prices import date_of, identity, in_force

log = logging.getLogger(__name__)

#: 每一格留最近几笔历史
HISTORY_KEEP = 50
#: 不是种子文件导进来的格子的来历（再导种子时照留）
SOURCE_EDIT = "edit"
SOURCE_IMPORT = "import"
SOURCE_AI = "ai"
#: 结果那几句（铁律 12：只说结果与原因）
NOT_ADMIN = "没有「维护价格」权限，成本模型价表改不了。"
NO_BOOK = "成本模型价表还没导入。"
#: 原片厂家的常见叫法（调价单里认厂家用；价表里已有的厂家也认）
KNOWN_SUPPLIERS = ("河北南玻", "咸宁南玻", "吴江南玻", "成都南玻", "南玻", "天津信义", "信义", "山东金晶", "滕州金晶", "金晶",
                   "河南安彩", "安彩", "廊坊金彪", "金彪", "秦皇岛奥华", "奥华", "旗滨", "台玻")

_GLASS_WORDS = (("超白", "超白"), ("普白", "白玻"), ("白玻", "白玻"), ("浮法白", "白玻"))


def _num(value) -> float | None:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v


def _fmt(value) -> str:

    return fmt_num(value, 4) or "未提供"


def _cond(row: dict) -> dict:
    try:
        got = json.loads(row.get("condition_json") or "{}")
    except (TypeError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


# ---------------------------------------------------------------- 读

def cost_book_id(conn) -> int | None:
    from bll.pricing.cost_model import COST_BOOK_NAME

    row = conn.execute("SELECT id FROM price_books WHERE name = ? ORDER BY id DESC LIMIT 1", (COST_BOOK_NAME,)).fetchone()
    return None if row is None else int(row["id"])


def book_cells(conn, book_id: int) -> list[dict]:
    """成本模型那本**全部**的格子（含还没到日子的、停用的不算）：条件 + amount + rule_id + name。"""
    cells: list[dict] = []
    for r in conn.execute("SELECT id, name, kind, amount, condition_json FROM price_rules"
                          " WHERE price_book_id = ? AND enabled = 1 ORDER BY seq, id", (int(book_id),)):
        r = dict(r)
        cond = _cond(r)
        if not cond.get("charge"):
            continue
        cell = dict(cond)
        cell.update(amount=r.get("amount"), unit=r.get("kind"), rule_id=int(r["id"]), name=str(r.get("name") or ""))
        cells.append(cell)
    return cells


def history_lines(cell: dict) -> list[str]:
    """一格的历史，新的在前：「2026-12-02 15:30 张三：1700 改成 1750（来由）」。"""
    out = []
    for h in reversed([h for h in (cell.get("history") or []) if isinstance(h, dict)]):
        old = "" if h.get("from") is None else f"{_fmt(h.get('from'))} 改成 "
        note = f"（{h['note']}）" if h.get("note") else ""
        out.append(f"{h.get('at') or ''} {h.get('by') or ''}：{old}{_fmt(h.get('to'))}{note}".strip())
    return out


def label_of(cell: dict) -> str:
    """给人看的一格：「12mm超白原片（信义）」「PVB 胶片 8米以内」……照价表格子的名字，原片那一类另写好读一点。"""
    from bll.pricing.engine import _cost_cell_name  # noqa: PLC2701 - 同一份格子叫法

    if cell.get("charge") == "raw_glass":
        t = _num(cell.get("thickness_mm"))
        thick = "" if t is None else (f"{int(t)}mm" if t == int(t) else f"{t}mm")
        sup = f"（{cell['supplier']}）" if cell.get("supplier") else ""
        when = f" {date_of(cell)}起" if date_of(cell) else ""
        return f"{thick}{cell.get('glass') or ''}原片{sup}{when}"
    # 开头那个类别码换成中文名（2026-12-03：表上原先摆的是「insulate 12A L≤6米」）
    from bll.pricing.cost_schema import CHARGES, charge_zh

    name = _cost_cell_name(cell)
    code = str(cell.get("charge") or "")
    if code in CHARGES and name.startswith(code):
        name = charge_zh(code) + name[len(code):]
    return name


# ---------------------------------------------------------------- 直接改一格

def _actor() -> str:
    try:
        from bll.auth import service

        name = service.shown_name()
        if name:
            return name
    except Exception:  # noqa: BLE001 - 取不到名字就记账号@机器
        pass
    from bll.store.changelog import actor_name

    return actor_name()


def _with_history(cond: dict, old, new, note: str = "") -> dict:
    from bll import clock

    cond = dict(cond)
    hist = [h for h in (cond.get("history") or []) if isinstance(h, dict)]
    entry = {"at": clock.now_str()[:16], "by": _actor(), "from": old, "to": new}
    if note:
        entry["note"] = note
    hist.append(entry)
    cond["history"] = hist[-HISTORY_KEEP:]
    return cond


def _amount_problem(cell: dict, amount) -> str:
    v = _num(amount)
    if v is None:
        return "金额要是数。"
    if v < 0:
        return "金额不能是负数。"
    if v == 0 and cell.get("charge") in ("raw_glass",):
        return "原片价要大于 0。"
    return ""


def edit_amount(conn, rule_id: int, amount, *, note: str = "") -> tuple[bool, str]:
    """设置页双击改一格：就地改金额、历史记一笔。只给有「维护价格」的人（管理员恒有）。回 (成没成, 一句)。"""
    from bll.pricing.books import can_edit_prices

    if not can_edit_prices():
        return False, NOT_ADMIN
    book = cost_book_id(conn)
    if book is None:
        return False, NO_BOOK
    row = conn.execute("SELECT id, name, amount, condition_json FROM price_rules WHERE id = ? AND price_book_id = ?",
                       (int(rule_id), book)).fetchone()
    if row is None:
        return False, f"成本模型价表里没有编号 {rule_id} 那一格。"
    row = dict(row)
    cond = _cond(row)
    cell = dict(cond, amount=row.get("amount"))
    why = _amount_problem(cell, amount)
    if why:
        return False, why
    new = float(amount)
    old = _num(row.get("amount"))
    if old is not None and abs(old - new) < 1e-9:
        return False, "金额和原来一样，没有改。"
    cond = _with_history(cond, old, new, note)
    cond.setdefault("source", SOURCE_EDIT)
    conn.execute("UPDATE price_rules SET amount = ?, condition_json = ? WHERE id = ?",
                 (new, json.dumps(cond, ensure_ascii=False), int(rule_id)))
    conn.commit()
    return True, f"已把「{label_of(dict(cond, amount=new))}」从 {_fmt(old)} 改成 {_fmt(new)}。"


# ---------------------------------------------------------------- 加一格（2026-12-03）

def cell_problem(charge: str, values: dict, amount) -> tuple[dict, str]:
    """加一格之前核（不连库）：回 (整理好的条件, 一句原因)。原因空串 = 可以加。

    只收这一类认的那几格（`cost_schema.keys_of`）；是数的那几格要是数；空着的不写（= 不按它分档）。"""
    from bll.pricing import cost_schema

    if charge not in cost_schema.CHARGES:
        return {}, "没有这一类价表格子。"
    cond: dict = {"charge": charge}
    for key in cost_schema.keys_of(charge):
        raw = (values or {}).get(key)
        if raw is None or str(raw).strip() == "":
            continue
        if key in cost_schema.NUMERIC:
            v = _num(str(raw).replace(",", "").replace("，", "").strip())
            if v is None or v != v:
                return {}, f"「{cost_schema.KEY_ZH.get(key, key)}」要是数。"
            if v < 0:
                return {}, f"「{cost_schema.KEY_ZH.get(key, key)}」不能是负数。"
            cond[key] = int(v) if v == int(v) else v
        else:
            cond[key] = str(raw).strip()
    for lo, hi in (("length_min_m", "length_max_m"), ("length_min_mm", "length_max_mm"),
                   ("width_min_m", "width_max_m"), ("thickness_min", "thickness_max"),
                   ("dia_min_mm", "dia_max_mm"), ("r_min_mm", "r_max_mm")):
        if lo in cond and hi in cond and cond[lo] >= cond[hi]:
            return {}, f"「{cost_schema.KEY_ZH[lo]}」要小于「{cost_schema.KEY_ZH[hi]}」。"
    why = _amount_problem(cond, amount)
    if why:
        return {}, why
    return cond, ""


def add_cell(conn, charge: str, values: dict, amount, *, note: str = "") -> tuple[int | None, str]:
    """设置页「加一格」：往成本模型那本里加一格（没有那本就先建一本空的）。只给有「维护价格」的人。回 (编号, 一句)。

    已经有完全一样的一格（同一类、每一格都一样、都没写生效日期）就不加、说那一格的编号——要改价在那一格上改。
    新加的那一格记 `source` = edit（再导种子时照留）、历史里记一笔「新加」。"""
    from bll.pricing import cost_schema
    from bll.pricing.books import UNIT_ZH, can_edit_prices
    from bll.pricing.company_params import ensure_cost_book
    from bll.pricing.engine import _cost_cell_name  # noqa: PLC2701 - 同一份格子叫法

    if not can_edit_prices():
        return None, NOT_ADMIN
    cond, why = cell_problem(charge, values, amount)
    if why:
        return None, why
    book = ensure_cost_book(conn)
    want = identity(cond)
    for c in book_cells(conn, book):
        if identity(c) == want and not date_of(c):
            conn.rollback()
            return None, f"价表里已经有这一格了（编号 {c['rule_id']}），要改价在那一格上改。"
    new = float(amount)
    cond = _with_history(cond, None, new, note or "新加")
    cond["source"] = SOURCE_EDIT
    row = conn.execute("SELECT MAX(seq) AS m FROM price_rules WHERE price_book_id = ?", (book,)).fetchone()
    seq = int((row["m"] if row is not None else 0) or 0) + 1
    cur = conn.execute("INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq, note)"
                       " VALUES(?,?,?,?,?,1,?,?)",
                       (book, _cost_cell_name(cond), cost_schema.unit_of(charge), new,
                        json.dumps(cond, ensure_ascii=False), seq, "设置里加的"))
    conn.commit()
    unit = UNIT_ZH.get(cost_schema.unit_of(charge), "")
    return int(cur.lastrowid), f"已加一格「{label_of(cond)}」：{_fmt(new)} {unit}。"


# ---------------------------------------------------------------- 再导种子：不冲掉改过的

def _kept_by_app(cell: dict) -> bool:
    """这一格是在应用里改过 / 加的（种子文件里没有它的这一份）：有历史、记着来历、或带着生效日期。"""
    return bool(cell.get("history") or cell.get("source") or date_of(cell))


def _seed_key(cell: dict) -> str:
    return identity(cell) + "|" + date_of(cell)


def merge_seed(conn, book_id: int, good: list[tuple[dict, float]], version: str, name_of) -> dict:
    """种子文件的格子并进云库那本（`engine.seed_cost_model_book` 调）。回 {added, changed, removed, kept}。

    - 种子里有、库里也有同一格：库里那一格**在应用里改过**的照留（金额不动），没改过的照种子的金额与条件；
    - 种子里有、库里没有：加；
    - 库里有、种子里没有：在应用里改过 / 加的照留，别的去掉（价表换版时删掉的格子）。"""
    existing: dict[str, list[dict]] = {}
    for r in conn.execute("SELECT id, name, kind, amount, condition_json FROM price_rules WHERE price_book_id = ?"
                          " ORDER BY seq, id", (int(book_id),)):
        r = dict(r)
        cond = _cond(r)
        if not cond.get("charge") or cond.get("charge") in ("mat_cat", "mat_price"):
            continue                    # 「成本模型系数」那一行、流动价格表的行（2026-12-04，`brand_table`）：种子不管它
        cell = dict(cond, amount=r.get("amount"), rule_id=int(r["id"]))
        existing.setdefault(_seed_key(cell), []).append(cell)
    counts = {"added": 0, "changed": 0, "removed": 0, "kept": 0}
    seq = 0
    note = f"成本模型 {version}"
    for c, amount in good:
        seq += 1
        cond = {k: v for k, v in c.items() if k not in ("amount", "unit")}
        rows = existing.get(_seed_key(c)) or []
        if rows:
            old = rows.pop(0)
            if _kept_by_app(old):
                counts["kept"] += 1
                conn.execute("UPDATE price_rules SET seq = ? WHERE id = ?", (seq, old["rule_id"]))
                continue
            same = (abs((_num(old.get("amount")) or 0) - amount) < 1e-9
                    and {k: v for k, v in old.items() if k not in ("amount", "rule_id")} == cond)
            if not same:
                counts["changed"] += 1
            conn.execute("UPDATE price_rules SET name = ?, kind = ?, amount = ?, condition_json = ?, enabled = 1,"
                         " seq = ?, note = ? WHERE id = ?",
                         (name_of(c), str(c.get("unit") or "per_m2"), amount, json.dumps(cond, ensure_ascii=False),
                          seq, note, old["rule_id"]))
            continue
        counts["added"] += 1
        conn.execute("INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq, note)"
                     " VALUES(?,?,?,?,?,1,?,?)",
                     (int(book_id), name_of(c), str(c.get("unit") or "per_m2"), amount,
                      json.dumps(cond, ensure_ascii=False), seq, note))
    drop: list[int] = []
    for rows in existing.values():
        for cell in rows:
            if _kept_by_app(cell):
                counts["kept"] += 1
            else:
                drop.append(cell["rule_id"])
    for i in range(0, len(drop), 900):
        chunk = drop[i:i + 900]
        conn.execute(f"DELETE FROM price_rules WHERE id IN ({','.join('?' * len(chunk))})", chunk)
    counts["removed"] = len(drop)
    return counts


def merge_said(counts: dict) -> str:
    parts = [f"{word} {counts[k]} 格" for k, word in (("added", "新加"), ("changed", "改了"), ("removed", "去掉了"))
             if counts.get(k)]
    if counts.get("kept"):
        parts.append(f"设置里改过或按调价单加的 {counts['kept']} 格照留")
    return "，".join(parts)


# ---------------------------------------------------------------- 一批改动：调价单 / 明言AI

@dataclass
class Change:
    """要改的一格。按编号（`rule_id`）指一格；或按原片的玻璃、厚度、厂家指（只认原片价那一类）。
    `amount` 写新价，或 `delta` 写涨跌多少（「上调 50」= 50，「下调 30」= -30）。"""
    rule_id: int | None = None
    charge: str = ""
    glass: str = ""
    thickness_mm: float | None = None
    supplier: str = ""
    amount: float | None = None
    delta: float | None = None
    valid_from: str = ""
    text: str = ""                 # 原文那一句（摆出来给人对）


@dataclass
class Planned:
    change: Change
    action: str = ""               # update 就地改 / dated 另加一格到日子生效 / new 新加一格 / ""（做不了，见 why）
    rule_id: int | None = None
    label: str = ""
    old: float | None = None
    new: float | None = None
    valid_from: str = ""
    why: str = ""
    cond: dict = field(default_factory=dict)
    unit: str = ""

    def line(self) -> str:
        """「12mm超白原片（信义）：1650 改成 1700（2026-12-10 起）」；做不了的「X：原因」。"""
        if not self.action:
            return f"{self.label or self.change.text or '这一行'}：{self.why}"
        when = f"（{self.valid_from} 起）" if self.valid_from else ""
        if self.action == "new":
            return f"{self.label}：新加 {_fmt(self.new)}{when}"
        return f"{self.label}：{_fmt(self.old)} 改成 {_fmt(self.new)}{when}"


def _norm_date(text: str) -> str:
    text = str(text or "").strip()[:10]
    if not text:
        return ""
    try:
        return _dt.date.fromisoformat(text).isoformat()
    except ValueError:
        return "?"


def _same_thick(a, b) -> bool:
    x, y = _num(a), _num(b)
    return x is not None and y is not None and abs(x - y) < 1e-6


def plan(cells: list[dict], changes: list[Change], *, today: _dt.date) -> list[Planned]:
    """一批改动 → 每一格怎么改（不写库）。`cells` 是成本模型那本全部的格子（`book_cells`）。"""
    live = in_force(cells, today) or []
    by_id = {c["rule_id"]: c for c in cells if c.get("rule_id") is not None}
    day = today.isoformat()
    out: list[Planned] = []
    for ch in changes:
        p = Planned(change=ch)
        out.append(p)
        when = _norm_date(ch.valid_from)
        if when == "?":
            p.why = f"生效日期「{ch.valid_from}」认不出（要写成 2026-12-10 这样）"
            continue
        target = None
        if ch.rule_id is not None:
            target = by_id.get(int(ch.rule_id))
            if target is None:
                p.why = f"成本模型价表里没有编号 {ch.rule_id} 那一格"
                continue
        else:
            if (ch.charge or "raw_glass") != "raw_glass" or not ch.glass or ch.thickness_mm is None:
                p.why = "只按编号、或按原片的玻璃（白玻 / 超白）与厚度认得出是哪一格"
                continue
            sup = str(ch.supplier or "").strip()
            hits = [c for c in live if c.get("charge") == "raw_glass" and c.get("glass") == ch.glass
                    and _same_thick(c.get("thickness_mm"), ch.thickness_mm)
                    and str(c.get("supplier") or "").strip() == sup]
            if len(hits) > 1:
                p.why = "价表里这一种原片有好几格，分不清改哪一格"
                continue
            target = hits[0] if hits else None
            if target is None:
                if ch.amount is None:
                    t = _num(ch.thickness_mm)
                    p.label = label_of({"charge": "raw_glass", "glass": ch.glass, "thickness_mm": t, "supplier": sup})
                    p.why = "价表里还没有这一种原片的价，涨跌多少算不出新价"
                    continue
                cond = {"charge": "raw_glass", "glass": ch.glass, "thickness_mm": ch.thickness_mm}
                if sup:
                    cond["supplier"] = sup
                if when:
                    cond["valid_from"] = when
                p.action, p.cond, p.unit, p.valid_from = "new", cond, "per_ton", when
                p.new = float(ch.amount)
                p.label = label_of(dict(cond, valid_from=""))
                if p.new <= 0:
                    p.action, p.why = "", "原片价要大于 0"
                continue
        old = _num(target.get("amount"))
        new = float(ch.amount) if ch.amount is not None else (None if old is None or ch.delta is None
                                                                else old + float(ch.delta))
        p.label = label_of(dict(target, valid_from=""))
        p.rule_id, p.old, p.unit = int(target["rule_id"]), old, str(target.get("unit") or "")
        if new is None:
            p.why = "没写新价，也没写涨跌多少"
            continue
        why = _amount_problem(target, new)
        if why:
            p.why = why.rstrip("。")
            continue
        p.new = round(new, 4)
        if when and when > day:
            cond = {k: v for k, v in target.items() if k not in ("amount", "unit", "rule_id", "name", "history",
                                                                  "source", "valid_from")}
            cond["valid_from"] = when
            p.action, p.cond, p.valid_from = "dated", cond, when
            continue
        if old is not None and abs(old - p.new) < 1e-9:
            p.why = "和现在的价一样"
            continue
        p.action, p.valid_from = "update", when
    return out


def apply(conn, planned: list[Planned], *, source: str = SOURCE_IMPORT, note: str = "") -> tuple[int, str]:
    """照 `plan` 的结果写库（只写有 action 的那几条）。只给有「维护价格」的人。回 (改了几格, 一句)。"""
    from bll.pricing.books import can_edit_prices
    from bll.pricing.engine import _cost_cell_name  # noqa: PLC2701 - 同一份格子叫法

    if not can_edit_prices():
        return 0, NOT_ADMIN
    book = cost_book_id(conn)
    if book is None:
        return 0, NO_BOOK
    todo = [p for p in planned if p.action]
    if not todo:
        return 0, "没有要改的格子。"
    seq_row = conn.execute("SELECT COALESCE(MAX(seq), 0) FROM price_rules WHERE price_book_id = ?", (book,)).fetchone()
    seq = int(seq_row[0] or 0)
    for p in todo:
        why_note = "；".join(x for x in (note, f"{p.valid_from} 起" if p.valid_from and p.action == "update" else "")
                             if x)
        if p.action == "update":
            row = conn.execute("SELECT condition_json FROM price_rules WHERE id = ? AND price_book_id = ?",
                               (p.rule_id, book)).fetchone()
            if row is None:
                continue
            cond = _with_history(_cond(dict(row)), p.old, p.new, why_note)
            cond.setdefault("source", source)
            conn.execute("UPDATE price_rules SET amount = ?, condition_json = ? WHERE id = ?",
                         (p.new, json.dumps(cond, ensure_ascii=False), p.rule_id))
            continue
        seq += 1
        cond = _with_history(dict(p.cond, source=source), None, p.new, note)
        unit = p.unit or "per_ton"
        conn.execute("INSERT INTO price_rules(price_book_id, name, kind, amount, condition_json, enabled, seq, note)"
                     " VALUES(?,?,?,?,?,1,?,?)",
                     (book, _cost_cell_name(cond), unit, p.new, json.dumps(cond, ensure_ascii=False), seq,
                      note or "价格维护"))
    conn.commit()
    return len(todo), f"已改 {len(todo)} 格价表。"


# ---------------------------------------------------------------- 调价单：零模型读成改动

_THICK_UNIT_RE = re.compile(r"(?<![\d.])(\d{1,2}(?:\.\d)?)(?:\s*(?:[-~～至到/、,，]\s*(\d{1,2}(?:\.\d)?)))?\s*(?:mm|MM|毫米|厘)")
_PRICE_RE = re.compile(r"(?<![\d.])(\d{3,5}(?:\.\d+)?)\s*(?:元)?\s*(?:/|每)?\s*吨")
_PRICE_BARE_RE = re.compile(r"[:：]\s*(\d{3,5}(?:\.\d+)?)\s*(?:元)?\s*$")
_DELTA_RE = re.compile(r"(上调|上涨|涨价|提价|涨|下调|下降|降价|下浮|降)\s*(\d{1,4}(?:\.\d+)?)\s*(?:元)?")
_DATE_FULL_RE = re.compile(r"(20\d{2})\s*[年.\-/]\s*(\d{1,2})\s*[月.\-/]\s*(\d{1,2})\s*日?")
_DATE_SHORT_RE = re.compile(r"(?<![\d年])(\d{1,2})\s*月\s*(\d{1,2})\s*日")


@dataclass
class Notice:
    changes: list[Change] = field(default_factory=list)
    unread: list[str] = field(default_factory=list)     # 写着价钱、却认不出是哪一种原片的几行
    supplier: str = ""                                    # 通篇只提到一家厂时是那一家
    valid_from: str = ""                                  # 通篇写的「X 月 X 日起」


def _glasses(text: str) -> list[str]:
    found: list[str] = []
    rest = text
    for word, glass in _GLASS_WORDS:
        if word in rest:
            if glass not in found:
                found.append(glass)
            rest = rest.replace(word, " ")
    return found


def _thicknesses(text: str, known: list[float]) -> list[float]:
    out: list[float] = []
    for m in _THICK_UNIT_RE.finditer(text):
        a, b = float(m.group(1)), m.group(2)
        if b is not None and re.search(r"[-~～至到]", text[m.start(1):m.end()]):
            hi = float(b)
            vals = [t for t in known if a - 1e-6 <= t <= hi + 1e-6] or [a, hi]
        elif b is not None:
            vals = [a, float(b)]
        else:
            vals = [a]
        for v in vals:
            if v not in out:
                out.append(v)
    return out


def notice_date(text: str, today: _dt.date) -> str:
    m = _DATE_FULL_RE.search(text)
    if m:
        try:
            return _dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except ValueError:
            return ""
    m = _DATE_SHORT_RE.search(text)
    if m and re.search(r"起|开始|执行|生效", text[m.end():m.end() + 8]):
        try:
            return _dt.date(today.year, int(m.group(1)), int(m.group(2))).isoformat()
        except ValueError:
            return ""
    return ""


def notice_supplier(text: str, extra: list[str] | None = None) -> str:
    names = list(dict.fromkeys(list(extra or []) + list(KNOWN_SUPPLIERS)))
    hits: list[str] = []
    for n in sorted(names, key=len, reverse=True):
        if n and n in text and not any(n in h for h in hits):
            hits.append(n)
    return hits[0] if len(hits) == 1 else ""


def parse_text(text: str, *, known_thick: list[float] | None = None) -> Notice:
    """一段调价通知（微信文字、粘贴的几行）→ 改动。只认原片价：一行里写着白玻 / 超白、几 mm（或厘）、
    几元 / 吨（或「上调 50 元」这种涨跌）。认不出的写着价钱的行列进 `unread`。"""
    out = Notice()
    known = sorted(set(known_thick or []))
    for raw in str(text or "").splitlines():
        line = raw.strip()
        if not line:
            continue
        thick = _thicknesses(line, known)
        glasses = _glasses(line)
        delta = None
        dm = _DELTA_RE.search(line)
        if dm:
            delta = float(dm.group(2)) * (-1 if dm.group(1) in ("下调", "下降", "降价", "下浮", "降") else 1)
        pm = _PRICE_RE.search(line) or _PRICE_BARE_RE.search(line)
        amount = float(pm.group(1)) if (pm and delta is None) else None
        if amount is None and delta is None:
            continue
        if not thick or not glasses:
            out.unread.append(line)
            continue
        for g in glasses:
            for t in thick:
                out.changes.append(Change(charge="raw_glass", glass=g, thickness_mm=t, amount=amount, delta=delta,
                                          text=line))
    return out


def _cell_text(v) -> str:
    return re.sub(r"\s+", "", str(v if v is not None else ""))


def parse_grids(grids: list, *, known_thick: list[float] | None = None) -> Notice:
    """调价单 Excel 的表：表头里认「厚度」那一列与「白玻 / 超白」那两列（或一列「价格」+ 一列写着白玻超白的），
    下面一行一个厚度。两行表头（「价格」下面一行写白玻、超白）也认。"""
    out = Notice()
    for _name, rows in grids or []:
        rows = [[_cell_text(c) for c in r] for r in rows or []]
        if not rows:
            continue
        head_end, cols = None, {}
        for i in range(min(6, len(rows))):
            heads = [" ".join(rows[j][c] if c < len(rows[j]) else "" for j in range(max(0, i - 1), i + 1))
                     for c in range(max(len(r) for r in rows[max(0, i - 1):i + 1]))]
            t_col = next((c for c, h in enumerate(heads) if "厚" in h), None)
            if t_col is None:
                continue
            g_cols = {}
            for c, h in enumerate(heads):
                if c == t_col:
                    continue
                for g in _glasses(h):
                    g_cols.setdefault(g, c)
            if g_cols:
                head_end, cols = i, {"t": t_col, **g_cols}
                break
        if head_end is None:
            continue
        for r in rows[head_end + 1:]:
            if cols["t"] >= len(r):
                continue
            tm = re.search(r"(\d{1,2}(?:\.\d)?)", r[cols["t"]])
            if not tm:
                continue
            t = float(tm.group(1))
            for g in ("白玻", "超白"):
                c = cols.get(g)
                if c is None or c >= len(r) or not r[c]:
                    continue
                cell = r[c]
                dm = re.fullmatch(r"([+\-＋－])(\d{1,4}(?:\.\d+)?)", cell)
                if dm:
                    sign = -1 if dm.group(1) in "-－" else 1
                    out.changes.append(Change(charge="raw_glass", glass=g, thickness_mm=t,
                                              delta=sign * float(dm.group(2)), text=f"{fmt_num(t, 1)}mm{g} {cell}"))
                    continue
                vm = re.fullmatch(r"(\d{3,5}(?:\.\d+)?)(?:元.*)?", cell)
                if vm:
                    out.changes.append(Change(charge="raw_glass", glass=g, thickness_mm=t, amount=float(vm.group(1)),
                                              text=f"{fmt_num(t, 1)}mm{g} {cell}"))
    return out


def read_notice(path, *, today: _dt.date, suppliers: list[str] | None = None,
                known_thick: list[float] | None = None) -> tuple[Notice, str]:
    """调价单文件（Excel / Word / 文字版 PDF / txt）→ (改动, 读不出时的一句)。零模型：图片、扫描件不读，那种交给明言AI。"""
    from bll.formats import content as content_mod

    try:
        c = content_mod.read_content(path)
    except Exception as exc:  # noqa: BLE001 - read_content 说好不抛
        log.exception("读调价单失败：%s", path)
        from bll import errtext

        return Notice(), f"读不出来：{errtext.said(exc)}"
    if not c.ok:
        return Notice(), f"读不出来：{c.note or '没读出内容'}"
    if c.images and not (c.text or "").strip():
        return Notice(), "这是图片或扫描件，程序不认图上的字。"
    got = parse_grids(c.grids, known_thick=known_thick)
    if not got.changes:
        got = parse_text(c.text or "", known_thick=known_thick)
    got.supplier = notice_supplier(c.text or "", suppliers)
    got.valid_from = notice_date(c.text or "", today)
    return got, ""


def notice_from_text(text: str, *, today: _dt.date, suppliers: list[str] | None = None,
                     known_thick: list[float] | None = None) -> Notice:
    got = parse_text(text, known_thick=known_thick)
    got.supplier = notice_supplier(text, suppliers)
    got.valid_from = notice_date(text, today)
    return got


def known_thicknesses(cells: list[dict]) -> list[float]:
    return sorted({float(c["thickness_mm"]) for c in cells if c.get("charge") == "raw_glass"
                   and _num(c.get("thickness_mm")) is not None})


def with_defaults(changes: list[Change], *, supplier: str = "", valid_from: str = "") -> list[Change]:
    """调价单通篇的厂家与生效日期补到每一条上（这一条自己写了的不动）。"""
    out = []
    for ch in changes:
        out.append(Change(**{**ch.__dict__,
                             "supplier": ch.supplier or (supplier if ch.rule_id is None else ""),
                             "valid_from": ch.valid_from or valid_from}))
    return out
