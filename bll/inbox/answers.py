"""AI 收件箱的人工填写与确认（2026-09-28 用户拍板「能直接填，也能确认」）；这一单的两种判断（2026-10-04 用户拍板）。

存在现有的 `form_drafts`（`form_key="inbox"`，一单一行，`values_json` = {项的键: 这一格}），
走 `bll/forms.save_draft` / `load_draft`——**不建新表、不用管理员**。一格长这样：

    {"mode": "fill" | "confirm" | "waive" | "ask", "value": "…", "by": "账号@机器", "at": "2026-09-28 10:30"}

- fill：人填的答案（没收到 / 有冲突时打电话问到了）。最可信，但与原文对不上时照样判冲突，不盖掉原文——
  **人填的那一刻文件上已经写着的几种说法除外**（2026-12-07）：页签上填一格时把那一行文件与订单资料上写着的几种值
  （`ItemResult.heard`）记进 `seen`，那几种从此不和人的答案比冲突（图纸上画着附框、实际不粘，人选「否」就是「否」）；
  他填了之后才出来的新说法照旧比。没有 `seen` 的老格子照旧判冲突，再选一次就记上了。老客户端不认 `seen`，照旧判冲突。
- confirm：人点了确认的推断值。推断值后来变了（又来了一份文件），确认就不再作数，回到「可推断」。
- waive（`waive()`）：**这一单不算缺**。`value` 空着，`why` 是理由（可以空着），`rule` 是从收件箱交上去的那条
  收件规则的编号（「以后都不算缺」又勾了「这一单也先不算缺」时才有，`rule_fates` 照它说那条规则后来怎样了）。
  **不写任何值、不进证据**：「无关紧要」不是「客户说不要」——手填「不需要」会被归成问卷选项「否」，这一格不会；
  之后来了真资料照常显示已收到，两份资料对不上照常是有冲突。判法在 `policy.apply`（只改「算不算缺」；
  判不得的项、依赖数超限的项在那里不生效并说原因，这里只管存）。
- ask（`ask()`）：**这一单还是要问**——逐单推翻收件规则的放宽，只管这一单。
waive 与 ask **不受按公司下发的收件规则开关管**（拍板第 4 条）：它们存在每一单自己这一格里，开关只管公司规则。
mode 的两个名字定义在 `bll/inbox/policy.py`（判据只此一处），这里引过来。

老客户端（0.10～0.12）怎么看这两种格（研究阶段实跑过）：`checklist._resolve_one` 只认 fill / confirm，
waive / ask 那一格在老判定里照旧是没收到、照旧算缺，不崩；老客户端改别的格时走的也是下面这条「先读、只合那一格」，
这一格原样保留；它的页签对这一行只给「填写」，填了就盖掉——那是人的意思。

`save_draft` 是整行覆盖，所以每次改一格都**先读、只合这一格、马上写**——两台机器同时改同一单的
不同格时互相盖掉的窗口压到最小（整行读出来改完再存，会把别人刚存的那一格冲掉）。
每次改动记一笔 `change_log`，**动作一律 `inbox_answer`**（老客户端认得的那一个，用备注分是哪一种）：fill / confirm
改前 / 改后是那一格的值；waive 改后写「不算缺：理由」、备注「标为这一单不算缺」，ask 改后写「这一单要问」、备注
「定了这一单要问」——这两种的 value 是空的，照值记就只剩一行「（空） → （空）」，看不出判过什么、为什么（2026-10-04 评审，
审计那一条）；撤回或被别的写法盖掉时，改前照这一格原来的样子写（`said`：「不算缺：理由」「这一单要问」）、备注「撤回」。
（2026-10-04 复核：原先 waive / ask 各记一个新动作码，0.10～0.12 的「更改记录」把它原样摆成英文。）
填空题不预填任何猜的值（铁律 3），清空 = 撤回。

2026-10-21（页签上直接勾「是 / 否」，选了「是」弹一扇小窗把跟着的几项一起填）：
- fill 那一格可以多一个 `detail`：选了「其他」「特殊包装」「原片要求：是」再写的那一句具体的；`value` 照旧是那个选项。
  更改记录里写成「其他：手工打标」。老客户端只认 `value`，照旧摆那个选项。
- `fill_many`：一次填几项（「是」那扇小窗里的父项 + 跟着的几项）——**读一次、合几格、写一次**，每一格各记一笔更改记录。
"""

from __future__ import annotations

import json
import sqlite3

from bll.inbox.policy import ASK, WAIVE

FORM_KEY = "inbox"
FILL = "fill"
CONFIRM = "confirm"

#: mode → (change_log 的动作, 备注)。撤回（这一格删掉）另记 inbox_answer / 撤回。
#: 四种都记 **inbox_answer**、用备注分（2026-10-04 复核：原先 waive / ask 各记一个新动作码，0.10～0.12 的「更改记录」
#: 翻不出就把 inbox_waive / inbox_ask 原样摆给人看，而「这一单不算缺」不受开关管、新版一装上就会写。设计稿原本就是
#: 「action=inbox_answer、note 写说法」；改后那一格已经写着「不算缺：理由」「这一单要问」，什么都不丢）
_LOGGED = {FILL: ("inbox_answer", "人工填写"), CONFIRM: ("inbox_answer", "确认推断"),
           WAIVE: ("inbox_answer", "标为这一单不算缺"), ASK: ("inbox_answer", "定了这一单要问")}


def load(conn: sqlite3.Connection, order_id: int, *, strict: bool = False) -> dict:
    """这一单的人工答案：{项的键: 一格}。读不出返回 {}——**写之前读（`strict=True`）读不出就抛**：
    当成「没人填过」再整行存回去，会把别人（或自己先前）填的几格一起冲掉，还没有更改记录（2026-09-28 复核）。"""
    from bll.forms import load_draft

    try:
        values, _ = load_draft(conn, FORM_KEY, order_id=int(order_id))
    except Exception:  # noqa: BLE001 - 看的时候读不出就当没人填过；写的时候不行
        if strict:
            raise
        return {}
    return {str(k): v for k, v in (values or {}).items() if isinstance(v, dict)}


def said(cell: dict | None) -> str:
    """这一格在更改记录里写成什么：填写 / 确认是那个值；不算缺是「不算缺：理由」（没写理由就「不算缺」）；
    要问是「这一单要问」。认不出的 mode 照值写。"""
    cell = cell if isinstance(cell, dict) else {}
    mode = str(cell.get("mode") or "")
    if mode == WAIVE:
        why = str(cell.get("why") or "").strip()
        return f"不算缺：{why}" if why else "不算缺"
    if mode == ASK:
        return "这一单要问"
    value = str(cell.get("value") or "")
    detail = str(cell.get("detail") or "").strip()
    return f"{value}：{detail}" if (value and detail) else value


#: 散件审单（2026-11-08，`bll/inbox/loose.py`）：几份还没放进任何文件夹的文件没有「这一单」可记，补答 / 确认 / 不算缺一律不收
NO_ORDER_SAID = "这几份文件还没放进云文件夹，不能补答"


def _no_order(order_id) -> bool:
    try:
        return order_id is None or int(order_id) <= 0
    except (TypeError, ValueError):
        return True


def _write(conn: sqlite3.Connection, order_id: int, key: str, cell: dict | None, *,
           label: str, actor: str) -> dict:
    from bll import clock
    from bll.forms import save_draft
    from bll.store import changelog

    if _no_order(order_id):
        raise ValueError(NO_ORDER_SAID)
    current = load(conn, order_id, strict=True)
    old = current.get(key) or {}
    if cell is None:
        current.pop(key, None)
    else:
        cell = dict(cell)
        cell["by"] = actor or changelog.actor_name()
        cell["at"] = clock.now_str()
        current[key] = cell
    save_draft(conn, FORM_KEY, current, order_id=int(order_id), title="AI收件箱")
    if cell is None:
        action, note = "inbox_answer", "撤回"
    else:
        action, note = _LOGGED.get(str(cell.get("mode") or ""), ("inbox_answer", ""))
    changelog.record(conn, action=action, entity_kind="order", entity_id=int(order_id),
                     order_id=int(order_id), field=label or key,
                     old=said(old), new="" if cell is None else said(cell), note=note, actor=actor)
    return current


def _fill_cell(value: str, detail: str = "", seen=()) -> dict | None:
    """填写那一格；值为空回 None（= 撤回）。`seen`：填的那一刻文件上写着的几种值（归一后），见文件头 fill 那一条。"""
    text = str(value or "").strip()
    if not text:
        return None
    cell = {"mode": FILL, "value": text}
    extra = str(detail or "").strip()
    if extra:
        cell["detail"] = extra
    heard = [str(v) for v in dict.fromkeys(seen or ()) if str(v)]
    if heard:
        cell["seen"] = heard
    return cell


def fill(conn: sqlite3.Connection, order_id: int, key: str, value: str, *,
         label: str = "", actor: str = "", detail: str = "", seen=()) -> dict:
    """人工填一格。值为空 = 撤回这一格。`detail`：选项后面那一句具体的（2026-10-21）。
    `seen`：页签上这一行此刻文件上写着的几种值（`ItemResult.heard`，2026-12-07）。"""
    cell = _fill_cell(value, detail, seen)
    if cell is None:
        return clear(conn, order_id, key, label=label, actor=actor)
    return _write(conn, order_id, key, cell, label=label, actor=actor)


def fill_many(conn: sqlite3.Connection, order_id: int, picks: dict, *, labels: dict | None = None,
              actor: str = "", seen: dict | None = None) -> dict:
    """一次填几项（2026-10-21：页签上点「是」那扇小窗）。`picks` = {项的键: (值, 具体)}，值为空的那一格不动
    （小窗里空着的就是没填，不是撤回）。读一次、合这几格、写一次；每一格各记一笔更改记录（同 `_write`）。
    `seen` = {项的键: 那一行此刻文件上写着的几种值}（同 `fill`）。"""
    seen = seen or {}
    from bll import clock
    from bll.forms import save_draft
    from bll.store import changelog

    if _no_order(order_id):
        raise ValueError(NO_ORDER_SAID)
    cells = {}
    for key, pick in (picks or {}).items():
        if isinstance(pick, (tuple, list)):
            value = pick[0] if pick else ""
            detail = pick[1] if len(pick) > 1 else ""
        else:
            value, detail = pick, ""
        cell = _fill_cell(value, detail, seen.get(str(key)) or ())
        if cell is not None:
            cells[str(key)] = cell
    if not cells:
        return load(conn, order_id)
    labels = labels or {}
    current = load(conn, order_id, strict=True)
    old = {key: current.get(key) or {} for key in cells}
    who = actor or changelog.actor_name()
    at = clock.now_str()
    for key, cell in cells.items():
        cell["by"] = who
        cell["at"] = at
        current[key] = cell
    save_draft(conn, FORM_KEY, current, order_id=int(order_id), title="AI收件箱")
    action, note = _LOGGED[FILL]
    for key, cell in cells.items():
        changelog.record(conn, action=action, entity_kind="order", entity_id=int(order_id), order_id=int(order_id),
                         field=labels.get(key) or key, old=said(old[key]), new=said(cell), note=note, actor=actor)
    return current


def confirm(conn: sqlite3.Connection, order_id: int, key: str, shown_value: str, *,
            label: str = "", actor: str = "") -> dict:
    """确认一格推断值（记下确认时看到的那个值，值变了确认就不作数）。"""
    return _write(conn, order_id, key, {"mode": CONFIRM, "value": str(shown_value or "")},
                  label=label, actor=actor)


def waive(conn: sqlite3.Connection, order_id: int, key: str, why: str = "", *,
          label: str = "", actor: str = "", rule_id: int | None = None) -> dict:
    """这一单不算缺（2026-10-04）。`why` 是理由，可以空着；`rule_id`：同一个窗里还交了一条收件规则时给那条的编号
    （那条规则后来被驳回、关掉，这一单的悬停照它说一句，`rule_fates`）。
    判不判得了（判不得的项、依赖数超限的项）由调用方先问 `policy.waivable` / `can_relax`，这里只管存；
    存进去了 `policy.apply` 照样再核一遍，过不了就不生效并说原因。"""
    cell = {"mode": WAIVE, "value": "", "why": str(why or "").strip()}
    if rule_id is not None:
        cell["rule"] = int(rule_id)
    return _write(conn, order_id, key, cell, label=label, actor=actor)


def ask(conn: sqlite3.Connection, order_id: int, key: str, *, label: str = "", actor: str = "") -> dict:
    """这一单还是要问（2026-10-04）：收件规则把这一项放宽了，这一单照样算缺。"""
    return _write(conn, order_id, key, {"mode": ASK, "value": ""}, label=label, actor=actor)


def clear(conn: sqlite3.Connection, order_id: int, key: str, *, label: str = "", actor: str = "") -> dict:
    """撤回这一格（人工填写、确认、这一单不算缺、这一单还是要问都撤）。"""
    return _write(conn, order_id, key, None, label=label, actor=actor)


# ---------------------------------------------------------------- 交上去的收件规则后来怎样了
#
# 评审第 12 条：小窗里「以后都不算缺」缺省勾着「这一单也先不算缺」，提议的那一单立刻被人工格放过；审核的人认为
# 这一项要紧、驳回了规则，那一单仍是不算缺——审核的人的判断回不到触发它的那一单，提议的人也看不到被驳回。
# 两头各补一句数据：那一单「不算缺」那一格的悬停写「交的规则……已驳回」（`rule_fates` + `fate_said`，评估时现查，
# 不往那一格里写字）；驳回 / 关掉 / 删掉的结果后面接「是从哪一单交的，那一单还标着不算缺」（`proposed_said`）。

def _gone_fate() -> dict:
    """规则那一行不在了时，change_log 里最后一笔是什么 → 结局（动作名取 `bll/rules/store` 那一份，不另抄；
    2026-10-09 起规则在规则中心，动作名与原先 `bll/knowledge/store` 那几个同名）。"""
    from bll.rules import store

    return {store.REJECT_ACTION: "驳回", store.INBOX_ACTIONS["delete"]: "删掉"}


#: change_log 里规则那几笔的实体类型：搬家前记成 knowledge_page、规则中心记成 rule（编号沿用，两种都认）
_RULE_ENTITIES = ("knowledge_page", "rule")


def _rules_alive(conn, ids: list[int]) -> dict:
    """这几个编号的规则现在的样子：{编号: (状态, 标题)}。搬家前的旧编号按 `rules.legacy_ids` 认到搬过去的那一条。"""
    rows = conn.execute(
        "SELECT r.id, r.status, r.legacy_ids, v.title FROM rules r"
        " LEFT JOIN rule_versions v ON v.id = COALESCE(r.live_version_id, r.pending_version_id)").fetchall()
    by_id: dict = {}
    for r in rows:
        state = (str(r["status"] or ""), str(r["title"] or ""))
        by_id[int(r["id"])] = state
        for old in str(r["legacy_ids"] or "").split(","):
            if old.strip().isdigit():
                by_id.setdefault(int(old.strip()), state)
    return {i: by_id[i] for i in ids if i in by_id}


def _rule_of(cell) -> int | None:
    """这一格是「这一单不算缺」、又记着同一个窗里交上去的那条收件规则：那条的编号；否则 None。"""
    if not isinstance(cell, dict) or str(cell.get("mode") or "") != WAIVE:
        return None
    try:
        return int(cell.get("rule"))
    except (TypeError, ValueError):
        return None


def rule_fates(conn: sqlite3.Connection, cells: dict) -> dict:
    """这一单「不算缺」那几格记着的收件规则后来怎样了：{项的键: (编号, 标题, 结局)}，结局是
    驳回 / 删掉 / 关掉 / 不在了；还待审核、已确认的不在里面（`policy.apply` 自己写「待审核」「按规则本来不算缺」）。
    一格都没记规则编号就不查库；读不出（表没建、没权限）当没有，不抛——它只是悬停里的一行。"""
    wanted: dict = {}
    for key, cell in (cells or {}).items():
        rid = _rule_of(cell)
        if rid is not None:
            wanted[str(key)] = rid
    if not wanted:
        return {}
    ids = sorted(set(wanted.values()))
    try:
        fates = _gone_fate()
        alive = _rules_alive(conn, ids)
        gone = [i for i in ids if i not in alive]
        logged: dict = {}
        if gone:
            marks = ",".join("?" * len(gone))
            for r in conn.execute(
                    f"SELECT entity_id, action, field FROM change_log WHERE entity_kind IN (?, ?)"
                    f" AND action IN ({','.join('?' * len(fates))}) AND entity_id IN ({marks}) ORDER BY id",
                    list(_RULE_ENTITIES) + list(fates) + gone):
                logged[int(r["entity_id"])] = (str(r["action"] or ""), str(r["field"] or ""))   # 留最后一笔
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).warning("收件箱查交上去的收件规则没查成", exc_info=True)
        return {}
    out: dict = {}
    for key, rid in wanted.items():
        if rid in alive:
            status, title = alive[rid]
            if status == "hidden":
                out[key] = (rid, title, "关掉")
            continue
        action, title = logged.get(rid, ("", ""))
        out[key] = (rid, title, fates.get(action, "不在了"))
    return out


def fate_said(rid: int, title: str, fate: str) -> str:
    """「交的规则「收件：封胶不算缺」（编号 15）已驳回」；标题查不到时只写编号。"""
    name = f"「{title}」（编号 {rid}）" if title else f"（编号 {rid}）"
    if fate == "不在了":
        return f"交的规则{name}已经不在规则库里了"
    return f"交的规则{name}已{fate}"


def proposed_said(conn: sqlite3.Connection, pages) -> str:
    """收件规则被驳回、关掉、删掉之后接在结果后面的那一句：它是从哪一单交上来的、那一单是不是还标着这一单不算缺——
    「「收件：封胶不算缺」是从 JX261001001 那一单交的，那一单的「封胶」还标着这一单不算缺。」
    两个来源：交规则那一笔 change_log 挂着的单（`store.add_page(order_id=)`）、「不算缺」那一格记着的规则编号。
    订单已经删了的不说；一单都对不上、读不出都回空串（这是结果后面接的一句数据，不许把驳回本身拦下来）。"""
    pages = [p for p in pages or [] if getattr(p, "db_id", None) is not None]
    if not pages:
        return ""
    ids = sorted({int(p.db_id) for p in pages})
    try:
        from bll.rules import store

        holes = ",".join("?" * len(ids))
        orders: dict = {i: [] for i in ids}                      # 规则编号 → [订单 id]
        for r in conn.execute(
                f"SELECT entity_id, order_id FROM change_log WHERE entity_kind IN (?, ?) AND action = ?"
                f" AND order_id IS NOT NULL AND entity_id IN ({holes}) ORDER BY id",
                list(_RULE_ENTITIES) + [store.INBOX_ACTIONS["add"]] + ids):
            got = orders[int(r["entity_id"])]
            if int(r["order_id"]) not in got:
                got.append(int(r["order_id"]))
        waived: dict = {}                                         # (规则编号, 订单 id) → [项的键]
        for r in conn.execute("SELECT order_id, values_json FROM form_drafts WHERE form_key = ?"
                              " AND order_id IS NOT NULL AND values_json LIKE ?", (FORM_KEY, f"%{WAIVE}%")):
            try:
                cells = json.loads(r["values_json"] or "{}")
            except (TypeError, ValueError):
                continue
            for key, cell in (cells.items() if isinstance(cells, dict) else ()):
                rid = _rule_of(cell)
                if rid not in orders:
                    continue
                oid = int(r["order_id"])
                if oid not in orders[rid]:
                    orders[rid].append(oid)
                waived.setdefault((rid, oid), []).append(str(key))
        every = sorted({o for got in orders.values() for o in got})
        if not every:
            return ""
        marks = ",".join("?" * len(every))
        # 2026-10-23：一单只认订单号（用户「合同号和任务单号都弃用，只用订单号」）；没号的用客户与项目认
        numbers = {int(r["id"]): _order_name(r)
                   for r in conn.execute(f"SELECT id, order_no, customer, project_name FROM orders"
                                         f" WHERE id IN ({marks})", every)}
    except Exception:  # noqa: BLE001
        import logging

        logging.getLogger(__name__).warning("查收件规则是从哪一单交的没查成", exc_info=True)
        return ""
    labels = _labels()
    out: list = []
    for p in sorted(pages, key=lambda x: int(x.db_id)):
        rid = int(p.db_id)
        known = [o for o in orders.get(rid, []) if o in numbers]
        if not known:
            continue
        line = f"「{p.title}」是从 {'、'.join(numbers[o] for o in known)} {'那一单' if len(known) == 1 else '这几单'}交的"
        held = [(o, key) for o in known for key in waived.get((rid, o), [])]
        if held and len(known) == 1:
            line += "，那一单的" + "、".join(f"「{labels.get(k, k)}」" for _o, k in held) + "还标着这一单不算缺"
        elif held:
            line += "；" + "；".join(f"{numbers[o]} 的「{labels.get(k, k)}」还标着这一单不算缺" for o, k in held)
        out.append(line + "。")
    return "".join(out)


def _order_name(row) -> str:
    """说「从哪一单交的」时那一单的叫法：订单号；没号用「客户 · 项目」接「（订单号未提供）」。"""
    from bll.store.order_ops import NO_ORDER_NO

    no = str(row["order_no"] or "").strip()
    if no:
        return no
    who = " · ".join(x for x in (str(row["customer"] or "").strip(),
                                 str(row["project_name"] or "").strip()) if x)
    return f"「{who}」（订单号{NO_ORDER_NO}）" if who else f"订单号{NO_ORDER_NO}的一单"


def _labels() -> dict:
    """项的键 → 名字（这台电脑的收件清单）。读不出就空着，调用方退回写键。"""
    try:
        from bll.inbox import checklist
        from bll.inbox.config import inbox_settings

        return {s.key: s.label for s in checklist.load_specs(inbox_settings())}
    except Exception:  # noqa: BLE001
        return {}
