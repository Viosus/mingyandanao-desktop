"""规则中心五张表的唯一写入口（界面、对话工具、收件箱交规则、搬家共用；SQL 不许散到别处）。

函数返回人话（铁律 12：只说结果与原因）。改动一律在一个事务里，出错先回滚。

权限（2026-09-29 拍板的那三项，`bll/auth/caps.py`；自己的个人规则一律不拦）：
- **提议人人可**：新提一条、给已有的规则交一份改法，都是等审的一版，不生效。
  2026-10-09 起「给已有的规则交改法」也算提议——原先改一条公司规则要「维护 AI 规则」权限，没有的人只能另起一条，
  同一件事于是越攒越多条（规则中心重做时查出来的成因之一）。替掉**别人**交的那份等审的改法仍要「维护 AI 规则」；
- **确认、驳回、回滚**要「审核确认」；
- **关掉、退回随程序发的、重新打开、删掉**要「维护 AI 规则」。

两条特殊的：
- **我自己的规则**（归属是现在登录的这个人、不是收件规则）：提了、改了都直接生效，不等审核（2026-10-08 用户拍板）；
- **收件规则**（「适用」是收件核对）：一律存成等审；确认时再核一遍句式与「和已确认的收件规则说法相反没有」
  （`bll/inbox/policy`）；每一次变动照旧记一笔 `change_log`（收件箱按它认「是从哪一单交的」「被驳回了」）。

纯 bll、零 Qt。
"""

from __future__ import annotations

import logging
from dataclasses import replace

from bll import clock
from bll.knowledge.model import (
    INBOX_SENTINEL,
    RULE_KIND,
    Page,
    is_inbox_page,
    normalize,
    slugify,
    validate_keys,
)
from bll.rules.model import (
    STATUS_ZH,
    Rule,
    Version,
    enforce_of,
    fingerprint,
    params_from,
    params_text,
    ref_kind,
    status_of,
    to_page,
)

RULES = "rules"
VERSIONS = "rule_versions"
EVENTS = "rule_events"
CONFLICTS = "rule_conflicts"
USAGE = "rule_usage"
_TABLES = (RULES, VERSIONS, EVENTS, CONFLICTS, USAGE)

#: 驳回 / 收件规则那几笔照旧记进 change_log 的动作名（与 `bll/knowledge/store` 原先那几个**同名**：
#: 收件箱 `bll/inbox/answers` 认的就是它们，「更改记录」里的中文名也在 `bll/store/changelog.ACTION_ZH`）
REJECT_ACTION = "kb_rule_reject"
INBOX_ACTIONS = {"add": "kb_inbox_rule_add", "edit": "kb_inbox_rule_edit", "confirmed": "kb_inbox_rule_confirm",
                 "hidden": "kb_inbox_rule_hide", "pending": "kb_inbox_rule_pending", "delete": "kb_inbox_rule_delete"}

MISSING_SAID = "公司库里还没有规则中心的那几张表（erpf_rules 等），规则存不进去也读不出来。"
DENIED_SAID = "应用账号没有公司库里规则中心那几张表（erpf_rules 等）的权限。"

_LOG = logging.getLogger(__name__)


# ---------------------------------------------------------------- 出错时怎么说

def is_missing_table(exc: Exception) -> bool:
    said = str(exc).lower()
    return any(t in said for t in _TABLES) and ("no such table" in said or "doesn't exist" in said
                                                or "1146" in said)


def is_denied(exc: Exception) -> bool:
    said = str(exc).lower()
    return any(t in said for t in _TABLES) and ("1142" in said or "command denied" in said)


def _trouble(exc: Exception, what: str) -> str:
    if is_missing_table(exc):
        return MISSING_SAID
    if is_denied(exc):
        return f"{what}：{DENIED_SAID}"
    _LOG.warning("规则中心：%s：%s: %s", what, type(exc).__name__, exc)
    return f"{what}。"


def _rollback(conn) -> None:
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001 - 连接已断 / 测试替身没有这个方法
        pass


# ---------------------------------------------------------------- 是谁、能不能

def _me() -> str:
    try:
        from bll.knowledge.sources import current_owner_name

        return current_owner_name()
    except Exception:  # noqa: BLE001 - 认不出是谁就当谁都不是（闸门往紧的方向错）
        return ""


def _denied(cap: str, owners) -> str:
    """维护权限的闸门：公司共享的（归属为空）与别人的要这一项，**自己的个人规则不拦**。返回拒绝的那句；空串 = 放行。"""
    from bll.auth import caps

    me = _me()
    owners = list(owners)
    if owners and all(o and o == me for o in owners):
        return ""
    ok, why = caps.check(cap)
    return "" if ok else why


def own(owner: str, page=None) -> bool:
    """是不是「我自己」的规则：归属是现在登录的这个人，并且不是收件规则（收件规则只能是公司共享）。"""
    owner = str(owner or "")
    if not owner or owner != _me():
        return False
    return page is None or not is_inbox_page(page)


# ---------------------------------------------------------------- 读

def _version_from_row(row) -> Version:
    get = (lambda k: row[k]) if not isinstance(row, dict) else row.get
    v = Version(title=str(get("title") or ""), body=str(get("body") or ""))
    v.id = int(get("id"))
    v.rule_id = int(get("rule_id"))
    v.no = int(get("version_no") or 1)
    v.enforce = str(get("enforce") or "prompt")
    v.type_code = str(get("type_code") or "")
    v.params = params_from(get("params_json"))
    v.feature = str(get("feature") or "any")
    v.layout = str(get("layout") or "any")
    v.stage = str(get("stage") or "global")
    v.doc_kind = str(get("doc_kind") or "")
    try:
        v.priority = int(get("priority") or 2)
    except (TypeError, ValueError):
        v.priority = 2
    v.source_text = str(get("source_text") or "")
    v.source_ref = str(get("source_ref") or "")
    v.fingerprint = str(get("fingerprint") or "")
    v.decision = str(get("decision") or "")
    v.decided_by = str(get("decided_by") or "")
    v.decided_at = str(get("decided_at") or "")
    v.created_by = str(get("created_by") or "")
    v.created_at = str(get("created_at") or "")
    return v


def _rule_from_row(row) -> Rule:
    get = (lambda k: row[k]) if not isinstance(row, dict) else row.get
    r = Rule(slug=str(get("slug") or ""), owner=str(get("owner") or ""))
    r.id = int(get("id"))
    r.closed = bool(int(get("closed") or 0))
    r.status = str(get("status") or "pending")
    lv, pv = get("live_version_id"), get("pending_version_id")
    r.live_version_id = int(lv) if lv not in (None, "") else None
    r.pending_version_id = int(pv) if pv not in (None, "") else None
    r.legacy_ids = tuple(int(x) for x in str(get("legacy_ids") or "").split(",") if x.strip().isdigit())
    r.created_by = str(get("created_by") or "")
    r.created_at = str(get("created_at") or "")
    r.updated_at = str(get("updated_at") or "")
    return r


def _marks(n: int) -> str:
    return ",".join("?" * n)


def _attach_versions(conn, rules: list[Rule]) -> list[Rule]:
    """把每条规则生效的那一版、等审的那一版一次读回来挂上（一条 IN 查询）。"""
    ids = sorted({i for r in rules for i in (r.live_version_id, r.pending_version_id) if i})
    if not ids:
        return rules
    by_id: dict[int, Version] = {}
    for start in range(0, len(ids), 900):
        chunk = ids[start:start + 900]
        for row in conn.execute(f"SELECT * FROM {VERSIONS} WHERE id IN ({_marks(len(chunk))})", chunk).fetchall():
            v = _version_from_row(row)
            by_id[v.id] = v
    for r in rules:
        r.live = by_id.get(r.live_version_id) if r.live_version_id else None
        r.pending = by_id.get(r.pending_version_id) if r.pending_version_id else None
    return rules


def load_rules(conn, *, owners=None, statuses=None) -> list[Rule]:
    """读规则（连同生效的那一版、等审的那一版）。`owners`：只要这几个归属的；`statuses`：只要这几种状态的。
    **会抛**——调用方各自兜（读不出说什么因场景而异）。"""
    sql = f"SELECT * FROM {RULES} WHERE 1=1"
    params: list = []
    if owners is not None:
        owners = sorted({str(o or "") for o in owners}) or [""]
        sql += f" AND owner IN ({_marks(len(owners))})"
        params += owners
    if statuses:
        statuses = list(statuses)
        sql += f" AND status IN ({_marks(len(statuses))})"
        params += statuses
    sql += " ORDER BY id"
    return _attach_versions(conn, [_rule_from_row(r) for r in conn.execute(sql, params).fetchall()])


def get_rule(conn, rule_id: int) -> Rule | None:
    row = conn.execute(f"SELECT * FROM {RULES} WHERE id = ?", (int(rule_id),)).fetchone()
    if row is None:
        return None
    return _attach_versions(conn, [_rule_from_row(row)])[0]


def find_slot(conn, owner: str, slug: str) -> Rule | None:
    """(归属, slug) 这个位置上的规则（唯一索引管着，最多一条）。"""
    row = conn.execute(f"SELECT * FROM {RULES} WHERE owner = ? AND slug = ?", (owner or "", slug)).fetchone()
    if row is None:
        return None
    return _attach_versions(conn, [_rule_from_row(row)])[0]


def get_version(conn, version_id: int) -> Version | None:
    row = conn.execute(f"SELECT * FROM {VERSIONS} WHERE id = ?", (int(version_id),)).fetchone()
    return _version_from_row(row) if row is not None else None


def versions_of(conn, rule_id: int) -> list[Version]:
    """这一条的每一版，按版本号排（工作台的版本对比、回滚用）。"""
    rows = conn.execute(f"SELECT * FROM {VERSIONS} WHERE rule_id = ? ORDER BY version_no, id", (int(rule_id),)).fetchall()
    return [_version_from_row(r) for r in rows]


def events_of(conn, rule_id: int) -> list[dict]:
    rows = conn.execute(f"SELECT * FROM {EVENTS} WHERE rule_id = ? ORDER BY id", (int(rule_id),)).fetchall()
    return [dict(r) if not isinstance(r, dict) else r for r in rows]


def _shipped_slugs() -> dict[str, str]:
    """随程序发的规则：slug → 标题（只读安装目录里那几份，见 `bll/knowledge/versions.shipped_titles`）。"""
    try:
        from bll.knowledge.versions import shipped_titles

        return shipped_titles()
    except Exception:  # noqa: BLE001 - 读不出就当没有
        return {}


def entries_of(rule: Rule) -> list[Page]:
    """一条规则在列表上摆成几行：生效 / 关掉的那一行（`rule:N`）+ 等审的那一版（`ver:N`）。"""
    out: list[Page] = []
    if rule.closed:
        shown = rule.live or rule.pending
        if shown is not None or rule.slug:
            out.append(to_page(rule, shown, entry="closed"))
    elif rule.live is not None:
        out.append(to_page(rule, rule.live, entry="live"))
    if rule.pending is not None:
        out.append(to_page(rule, rule.pending, entry="pending"))
    return out


def list_entries(conn, *, owner: str | None = None, status: str = "", feature: str = "", layout: str = "",
                 keyword: str = "", limit: int = 500) -> tuple[list[Page], str]:
    """界面列表用：(行, 读不出的原因)。`owner=None` = 公司共享的 + 所有人的（管理视角）；传字串 = 公司的 + 这个人的。
    等审的排最前，其次新的在前。`status` 按行筛（pending / confirmed / hidden）。"""
    try:
        if owner is None:
            rules = load_rules(conn)
        else:
            rules = load_rules(conn, owners=["", owner])
    except Exception as exc:  # noqa: BLE001
        return [], _trouble(exc, "从公司库读规则没成")
    rows: list[Page] = []
    key = str(keyword or "").strip()
    for r in rules:
        for p in entries_of(r):
            if status and p.status != status:
                continue
            if feature and p.feature != feature:
                continue
            if layout and p.layout != layout:
                continue
            if key and key not in p.title and key not in p.body:
                continue
            rows.append(p)
    rows.sort(key=lambda p: (0 if p.status == "pending" else 1, -int(p.db_id or 0)))
    return rows[:max(1, int(limit))], ""


def live_pages(conn, owner: str = "") -> tuple[list[Page], str]:
    """装配要用的规则：公司共享的 + 这个人自己的，生效的那一版（status confirmed）与关掉的标记（status hidden，
    `sources.merge` 按它把同 slug 的随包规则一起关掉）。等审的与「照随程序发的」不在里面。返回 (页, 读不出的原因)。"""
    try:
        rules = load_rules(conn, owners=["", owner or ""], statuses=("confirmed", "hidden"))
    except Exception as exc:  # noqa: BLE001 - 表没建 / 库不通都不该让装配崩
        return [], _trouble(exc, "从公司库读规则没成")
    out: list[Page] = []
    for r in rules:
        if r.closed:
            out.append(to_page(r, r.live or r.pending, entry="closed"))
        elif r.live is not None:
            out.append(to_page(r, r.live, entry="live"))
    return out, ""


def page_of(conn, ref: str) -> Page | None:
    """「rule:12」→ 这一条现在生效 / 关掉的那一行；「ver:57」→ 那一版（不管定没定）。找不到回 None。"""
    kind, num = ref_kind(ref)
    if kind == "rule":
        rule = get_rule(conn, num)
        if rule is None:
            return None
        got = entries_of(rule)
        return got[0] if got else to_page(rule, rule.pending, entry="pending")
    if kind == "ver":
        v = get_version(conn, num)
        if v is None:
            return None
        rule = get_rule(conn, v.rule_id)
        if rule is None:
            return None
        entry = "pending" if v.id == rule.pending_version_id else ("closed" if rule.closed else "live")
        return to_page(rule, v, entry=entry)
    return None


# ---------------------------------------------------------------- 写的零件（都在调用方的事务里）

def _event(conn, rule_id, version_id, action: str, *, actor: str = "", note: str = "",
           order_id: int | None = None) -> None:
    conn.execute(f"INSERT INTO {EVENTS}(at, actor, rule_id, version_id, action, order_id, note)"
                 " VALUES(?,?,?,?,?,?,?)",
                 (clock.now_str(), actor, rule_id, version_id, action, order_id, note))


def _changelog(conn, action: str, rule_id: int, page: Page, *, old: str = "", note: str = "",
               order_id: int | None = None) -> None:
    """照旧记进 change_log 的那几笔（收件规则的变动、驳回）。`changelog.record` 本身绝不抛。"""
    from bll.store import changelog

    changelog.record(conn, action=action, entity_kind="rule", entity_id=rule_id, order_id=order_id,
                     field=page.title, old=old, new=page.body, note=note, commit=False)


def _status_for(conn, rule_id: int, shipped: dict) -> str:
    row = conn.execute(f"SELECT slug, closed, live_version_id, pending_version_id FROM {RULES} WHERE id = ?",
                       (rule_id,)).fetchone()
    if row is None:
        return ""
    return status_of(closed=bool(int(row["closed"] or 0)), live=row["live_version_id"] is not None,
                     pending=row["pending_version_id"] is not None, shipped=str(row["slug"] or "") in shipped)


def _restatus(conn, rule_id: int, shipped: dict) -> str:
    """按指针重算身份上那一格状态并写回（每一次改指针之后都调）。回新状态。"""
    status = _status_for(conn, rule_id, shipped)
    if status:
        conn.execute(f"UPDATE {RULES} SET status = ?, updated_at = ? WHERE id = ?",
                     (status, clock.now_str(), rule_id))
    return status


def unique_slug(conn, owner: str, slug: str, *, avoid=()) -> str:
    """同一个归属下 slug 唯一；撞了补 -2 / -3。`avoid`：另外要躲开的（随程序发的那几个 slug——新提的规则
    恰好起了个和随包规则一样的名字，不能因此就盖住它）。"""
    base = slug or "rule"
    got, n = base, 1
    avoid = set(avoid or ())
    while got in avoid or conn.execute(f"SELECT id FROM {RULES} WHERE owner = ? AND slug = ?",
                                       (owner or "", got)).fetchone() is not None:
        n += 1
        got = f"{base}-{n}"
    return got


def _insert_version(conn, rule_id: int, page: Page, *, created_by: str, source_text: str = "") -> int:
    row = conn.execute(f"SELECT MAX(version_no) AS n FROM {VERSIONS} WHERE rule_id = ?", (rule_id,)).fetchone()
    no = int((row["n"] if row is not None else 0) or 0) + 1
    extra = page.extra or {}
    enforce = enforce_of(page.feature, str(extra.get("enforce") or ""))
    cur = conn.execute(
        f"INSERT INTO {VERSIONS}(rule_id, version_no, enforce, type_code, params_json, title, body, feature, layout, stage,"
        " doc_kind, priority, source_text, source_ref, fingerprint, created_by, created_at)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (rule_id, no, enforce, str(extra.get("type_code") or "") if enforce == "program" else "",
         params_text(extra.get("params") if enforce == "program" else {}), page.title, page.body, page.feature,
         page.layout, page.stage, page.doc_kind, int(page.priority), str(source_text or ""), page.source_ref,
         fingerprint(page.title, page.body), created_by, clock.now_str()))
    return int(cur.lastrowid)


def _decide(conn, version_id, decision: str, who: str) -> None:
    if version_id:
        conn.execute(f"UPDATE {VERSIONS} SET decision = ?, decided_by = ?, decided_at = ? WHERE id = ?",
                     (decision, who, clock.now_str(), int(version_id)))


def _named(rule: Rule, page: Page | None = None) -> str:
    title = (page.title if page is not None else "") or (rule.live.title if rule.live else "") \
        or (rule.pending.title if rule.pending else "") or rule.slug
    return f"「{title}」（编号 {rule.id}）"


# ---------------------------------------------------------------- 收件规则那一道（`bll/inbox/policy`）

def _inbox_problems(page: Page) -> list[str]:
    """写入口那一道：带着收件规则的记号就交给 `policy.write_problems`（开关、句式、列值）。不带记号的回空。"""
    from bll.inbox import policy

    problems = list(policy.write_problems(page))
    if problems or not policy.looks_inbox(page):
        return problems
    extra = [t for t in page.match_terms if t != INBOX_SENTINEL]
    if extra:
        problems.append(f"收件规则不用命中词，这一格写着「{'、'.join(extra)}」")
    return problems


def _joined(problems) -> str:
    return "；".join(str(p).rstrip("。") for p in problems)


def _live_inbox_pages(conn) -> list[Page]:
    from bll.knowledge.model import is_inbox_rule

    out = []
    for r in load_rules(conn, owners=[""], statuses=("confirmed",)):
        if r.live is not None and not r.closed:
            p = to_page(r, r.live, entry="live")
            if is_inbox_rule(p):
                out.append(p)
    return out


def _inbox_confirm_holds(conn, cands: list[tuple[Rule, Page]]) -> dict[int, str]:
    """确认收件规则之前再核一遍：句式与开关（`write_problems`），再看和已确认的收件规则说法相反没有
    （`policy.review_conflicts` 的「矛盾」），同一批里互相说法相反的几条都不确认。回 {身份编号: 没确认的原因}。"""
    from bll.inbox import policy

    holds: dict[int, str] = {}
    ready: list[tuple[Rule, Page]] = []
    for rule, page in cands:
        problems = policy.write_problems(page)
        if problems:
            holds[rule.id] = f"{_named(rule, page)}没确认：{_joined(problems)}。"
        else:
            ready.append((rule, page))
    if not ready:
        return holds
    mine = {f"cand:{rule.id}": (rule, replace(page, id=f"cand:{rule.id}", status="pending")) for rule, page in ready}
    live = [p for p in _live_inbox_pages(conn) if p.db_id not in {r.id for r, _p in ready}]
    by_id = {**{k: v[1] for k, v in mine.items()}, **{p.id: p for p in live}}   # Win7 那套是 Python 3.8，别用 |
    pairs: list[tuple[str, str]] = []
    against: dict[str, list[Page]] = {}
    for c in policy.review_conflicts([v[1] for v in mine.values()], live):
        if c.kind != "矛盾":
            continue
        a, b = str(c.new_id), str(c.old_id)
        if a in mine and b in mine:
            pairs.append((a, b))
        elif a in mine and b in by_id:
            against.setdefault(a, []).append(by_id[b])
        elif b in mine and a in by_id:
            against.setdefault(b, []).append(by_id[a])
    for key, others in against.items():
        rule, page = mine[key]
        names = "、".join(f"「{o.title}」（编号 {o.db_id}）" for o in others)
        holds[rule.id] = f"{_named(rule, page)}和已确认的{names}说法相反，这一条没确认。"
    for a, b in pairs:
        if mine[a][0].id in holds or mine[b][0].id in holds:
            continue
        both = "和".join(_named(*mine[k]) for k in (a, b))
        holds[mine[a][0].id] = holds[mine[b][0].id] = f"{both}都没确认：这几条说法相反，这一次一起选了。"
    return holds


# ---------------------------------------------------------------- 提议（新提一条 / 给已有的交一份改法）

def propose(conn, page: Page, *, base: str | Page | None = None, updated_by: str = "", source_text: str = "",
            order_id: int | None = None) -> tuple[bool, str, str]:
    """交一版。返回 (成没成, 那一句, 这一版的编号 `ver:N`；我自己的规则直接生效时是 `rule:N`)。

    `base`：改的是哪一条——空 = 新提一条；`rule:N` / `ver:N` = 已有的那一条；随程序发的那一条传它的 `Page`
    （来源是 shipped / local），公司库里没有那个位置就建一行。
    `source_text`：写规则的人的原话（对话里的规则助手给），只留档、永不发给模型。
    `order_id`：从哪一单交上来的（收件箱里交收件规则时给），记进审计与 change_log。"""
    page = replace(page)
    page.kind = RULE_KIND
    page.extra = dict(page.extra or {})
    if str(page.extra.get("enforce") or "") == "program":
        # 程序执行的规则（`bll/rules/program.py`）：参数过程序校验；人看到的那句话由程序按参数写，
        # 不收人或模型写的那一段——正文写的和程序做的对不上，比没有这条规则还糟
        from bll.rules import program

        type_code = str(page.extra.get("type_code") or "")
        params = page.extra.get("params") if isinstance(page.extra.get("params"), dict) else {}
        bad = program.validate(type_code, params)
        if bad:
            return False, "程序规则的参数不对：" + "；".join(bad) + "。", ""
        page.title, page.body = program.render(type_code, params)
    normalize(page)
    page.status = "pending"
    bad = validate_keys(page)
    if bad:
        return False, "；".join(bad), ""
    problems = _inbox_problems(page)
    if problems:
        return False, f"没存：{_joined(problems)}。", ""
    inbox = is_inbox_page(page)
    if inbox:
        page.match_terms = (INBOX_SENTINEL,)
    shipped = _shipped_slugs()
    try:
        rule, slot_note = _target_rule(conn, page, base, shipped)
        if isinstance(rule, str):
            _rollback(conn)
            return False, rule, ""
        if rule is not None and rule.pending is not None and rule.pending.created_by != updated_by:
            why = _denied(_rules_edit_cap(), [rule.owner])
            if why:
                _rollback(conn)
                by = f"（{rule.pending.created_by} 交的）" if rule.pending.created_by else ""
                return False, f"{_named(rule)}已经有一份等审的改法{by}，这一份没存：{why}。", ""
        now = clock.now_str()
        new_rule = rule is None
        if new_rule:
            slug = unique_slug(conn, page.owner, page.slug or slugify(page.title), avoid=shipped)
            cur = conn.execute(f"INSERT INTO {RULES}(slug, owner, closed, status, created_by, created_at, updated_at)"
                               " VALUES(?,?,?,?,?,?,?)", (slug, page.owner, 0, "pending", updated_by, now, now))
            rule = Rule(slug=slug, owner=page.owner, id=int(cur.lastrowid), status="pending")
        page.slug = rule.slug
        vid = _insert_version(conn, rule.id, page, created_by=updated_by, source_text=source_text)
        if rule.pending_version_id:
            _decide(conn, rule.pending_version_id, "superseded", updated_by)
        conn.execute(f"UPDATE {RULES} SET pending_version_id = ? WHERE id = ?", (vid, rule.id))
        _event(conn, rule.id, vid, "propose" if new_rule else "propose_change", actor=updated_by,
               note=slot_note, order_id=order_id)
        mine = own(page.owner, page)
        if mine:
            _make_live(conn, rule.id, vid, updated_by, shipped, note="我自己的规则，不用审核")
        _restatus(conn, rule.id, shipped)
        if inbox:
            _changelog(conn, INBOX_ACTIONS["add" if new_rule else "edit"], rule.id, page, order_id=order_id,
                       old=(rule.live.body if rule.live else ""), note="；".join(s for s in ("状态：待确认", updated_by) if s))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return False, _trouble(exc, "没存进公司库"), ""
    if mine:
        return True, f"已记下「{page.title}」（编号 {rule.id}，我自己的规则，直接生效）。", rule.ref
    what = "收件规则" if inbox else "这一版"
    use = "拿来判缺" if inbox else "发给 AI"
    head = f"已记下「{page.title}」（编号 {rule.id}，待确认）" if new_rule \
        else f"已交上「{page.title}」的改法（编号 {rule.id}，待确认）"
    return True, f"{head}，{what}确认之前不会{use}。", f"ver:{vid}"


def _rules_edit_cap() -> str:
    from bll.auth import caps

    return caps.RULES_EDIT


def _target_rule(conn, page: Page, base, shipped: dict) -> tuple[Rule | str | None, str]:
    """`propose` 改的是哪一条：(规则 / 拒绝的那句 / None = 新提, 记进审计的来历)。"""
    if base is None or base == "":
        return None, ""
    if isinstance(base, Page) and getattr(base, "source", "") in ("shipped", "local"):
        slug = base.slug
        owner = page.owner or ""
        rule = find_slot(conn, owner, slug)
        if rule is not None:
            return rule, ""
        now = clock.now_str()
        cur = conn.execute(f"INSERT INTO {RULES}(slug, owner, closed, status, created_by, created_at, updated_at)"
                           " VALUES(?,?,?,?,?,?,?)", (slug, owner, 0, "follow", "", now, now))
        where = "本机文件里的" if base.source == "local" else "随程序发的"
        return get_rule(conn, int(cur.lastrowid)), f"改{where}「{base.title}」"
    ref = base.id if isinstance(base, Page) else str(base)
    kind, num = ref_kind(ref)
    if kind == "rule":
        rule = get_rule(conn, num)
    elif kind == "ver":
        v = get_version(conn, num)
        rule = get_rule(conn, v.rule_id) if v is not None else None
    else:
        return f"认不出要改的是哪一条（{ref}）。", ""
    if rule is None:
        return f"没有编号为 {num} 的规则。", ""
    if (rule.owner or "") != (page.owner or ""):
        # 归属跟着身份走：改一条公司共享的规则交上来的还是公司共享的那一条的改法
        page.owner = rule.owner
    return rule, ""


def _make_live(conn, rule_id: int, version_id: int, who: str, shipped: dict, *, note: str = "",
               action: str = "confirm") -> None:
    """把这一版换上去（在调用方的事务里）：原来生效的那一版记成被替下，这一版记成生效过；它若是等审的那一版就清掉等审指针。"""
    row = conn.execute(f"SELECT live_version_id, pending_version_id FROM {RULES} WHERE id = ?", (rule_id,)).fetchone()
    old_live = row["live_version_id"] if row is not None else None
    if old_live and int(old_live) != int(version_id):
        _decide(conn, old_live, "superseded", who)
    _decide(conn, version_id, "confirmed", who)
    pending = row["pending_version_id"] if row is not None else None
    if pending is not None and int(pending) == int(version_id):
        conn.execute(f"UPDATE {RULES} SET live_version_id = ?, pending_version_id = NULL, closed = 0 WHERE id = ?",
                     (version_id, rule_id))
    else:
        conn.execute(f"UPDATE {RULES} SET live_version_id = ?, closed = 0 WHERE id = ?", (version_id, rule_id))
    _event(conn, rule_id, version_id, action, actor=who, note=note)
    _restatus(conn, rule_id, shipped)


# ---------------------------------------------------------------- 确认 / 驳回 / 回滚（要「审核确认」）

def _pending_targets(conn, refs) -> tuple[list[tuple[Rule, Version]], list[str]]:
    """`ver:N`（等审的那一版）或 `rule:N`（它等审的那一版）→ [(规则, 那一版)]，认不出的说一句。"""
    out: list[tuple[Rule, Version]] = []
    notes: list[str] = []
    seen: set[int] = set()
    for ref in refs or []:
        kind, num = ref_kind(str(ref))
        rule = None
        if kind == "ver":
            v = get_version(conn, num)
            rule = get_rule(conn, v.rule_id) if v is not None else None
            if rule is None or rule.pending_version_id != num:
                notes.append(f"编号 {num} 那一版不是等审的，没动。")
                continue
        elif kind == "rule":
            rule = get_rule(conn, num)
            if rule is None or rule.pending is None:
                notes.append(f"编号 {num} 没有等审的版本，没动。")
                continue
        else:
            notes.append(f"认不出「{ref}」是哪一条，没动。")
            continue
        if rule.id in seen:
            continue
        seen.add(rule.id)
        out.append((rule, rule.pending))
    return out, notes


def confirm(conn, refs, *, updated_by: str = "") -> str:
    """把等审的那一版换上去（确认）。要「审核确认」（自己的个人规则不拦）；收件规则再过一道（`_inbox_confirm_holds`）。"""
    from bll.auth import caps

    try:
        targets, notes = _pending_targets(conn, refs)
        if not targets:
            return " ".join(notes) or "没有选中任何等审的规则。"
        why = _denied(caps.KB_REVIEW, [r.owner for r, _v in targets])
        if why:
            return f"{why}，没有确认。"
        shipped = _shipped_slugs()
        cands = [(r, to_page(r, v, entry="pending")) for r, v in targets]
        inbox = [(r, p) for r, p in cands if is_inbox_page(p)]
        holds = _inbox_confirm_holds(conn, inbox) if inbox else {}
        for rule, v in targets:
            if v.enforce == "program":
                # 程序执行的规则确认时再核一遍参数（库里的那一版可能是老版本客户端或手工改过的）
                from bll.rules import program

                bad = program.validate(v.type_code, v.params)
                if bad:
                    holds[rule.id] = f"{_named(rule)}没确认：程序规则的参数不对（{'；'.join(bad)}）。"
        done: list[tuple[Rule, Page]] = []
        for rule, page in cands:
            if rule.id in holds:
                continue
            _make_live(conn, rule.id, rule.pending.id, updated_by, shipped)
            if is_inbox_page(page):
                _changelog(conn, INBOX_ACTIONS["confirmed"], rule.id, page, note=f"从待确认改成已确认；{updated_by}")
            done.append((rule, page))
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return _trouble(exc, "没确认成")
    said = []
    if done:
        when = _takes_effect([p for _r, p in done])
        said.append(f"已确认 {len(done)} 条，{when}。")
    said += list(dict.fromkeys(holds.values())) + notes
    return " ".join(said) or "已确认 0 条。"


def _takes_effect(pages) -> str:
    pages = list(pages)
    inbox = any(is_inbox_page(p) for p in pages)
    other = not pages or any(not is_inbox_page(p) for p in pages)
    if inbox and other:
        return "下一次装配与下一轮收件核对开始生效"
    return "下一轮收件核对开始生效" if inbox else "下一次装配开始生效"


def confirm_now(conn, ref: str, *, updated_by: str = "") -> tuple[bool, str]:
    """存完当场确认一条（格式页「转换规则」小窗：有「审核确认」的人存一条就生效）。只走 `confirm` 那一条路。
    返回 (这一条现在是不是在生效, 那一句)。"""
    said = confirm(conn, [ref], updated_by=updated_by)
    try:
        kind, num = ref_kind(ref)
        if kind == "ver":
            v = get_version(conn, num)
            rule = get_rule(conn, v.rule_id) if v is not None else None
            return bool(rule is not None and rule.live_version_id == num), said
        rule = get_rule(conn, num) if kind == "rule" else None
        return bool(rule is not None and rule.status == "confirmed"), said
    except Exception as exc:  # noqa: BLE001
        _LOG.warning("规则中心：确认之后读状态没成：%s: %s", type(exc).__name__, exc)
        return False, said


def reject(conn, refs, *, updated_by: str = "") -> str:
    """驳回等审的那一版（要「审核确认」）。新提的规则驳回之后这一条整个没了（历史留在版本与审计里）；
    给已有的规则交的改法驳回之后，生效的那一版不动。每一笔照旧记 change_log（`REJECT_ACTION`）。"""
    from bll.auth import caps

    try:
        targets, notes = _pending_targets(conn, refs)
        if not targets:
            return " ".join(notes) or "没有选中任何等审的规则。"
        why = _denied(caps.KB_REVIEW, [r.owner for r, _v in targets])
        if why:
            return f"{why}，没有驳回。"
        shipped = _shipped_slugs()
        gone: list[Page] = []
        for rule, v in targets:
            page = to_page(rule, v, entry="pending")
            _decide(conn, v.id, "rejected", updated_by)
            _event(conn, rule.id, v.id, "reject", actor=updated_by)
            _changelog(conn, REJECT_ACTION, rule.id, page,
                       note="；".join(s for s in (f"提议人 {v.created_by}" if v.created_by else "",
                                                 f"驳回 {updated_by}" if updated_by else "",
                                                 v.source_ref, f"slug {rule.slug}") if s))
            if rule.live is None and not rule.closed and rule.slug not in shipped:
                conn.execute(f"DELETE FROM {RULES} WHERE id = ?", (rule.id,))
            else:
                conn.execute(f"UPDATE {RULES} SET pending_version_id = NULL WHERE id = ?", (rule.id,))
                _restatus(conn, rule.id, shipped)
            gone.append(page)
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return _trouble(exc, "没驳回成")
    return " ".join([f"已驳回 {len(gone)} 条。", _proposed_tail(conn, gone), *notes]).strip()


def rollback(conn, rule_ref: str, version_id: int, *, updated_by: str = "") -> tuple[bool, str]:
    """把这一条的某个旧版本重新换上去（要「审核确认」：换上去的就是要发给模型的）。只认生效过 / 被替下的版本。"""
    from bll.auth import caps

    kind, num = ref_kind(rule_ref)
    try:
        rule = get_rule(conn, num) if kind == "rule" else None
        if rule is None:
            return False, f"没有编号为 {num} 的规则。"
        why = _denied(caps.KB_REVIEW, [rule.owner])
        if why:
            return False, f"{why}，没有回滚。"
        v = get_version(conn, int(version_id))
        if v is None or v.rule_id != rule.id:
            return False, f"第 {version_id} 版不是{_named(rule)}的。"
        if v.decision not in ("confirmed", "superseded"):
            return False, f"第 {v.no} 版没生效过，不能回滚到它；它要先确认。"
        if rule.live_version_id == v.id:
            return False, f"{_named(rule)}现在生效的就是第 {v.no} 版。"
        _make_live(conn, rule.id, v.id, updated_by, _shipped_slugs(), action="rollback",
                   note=f"回滚到第 {v.no} 版")
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return False, _trouble(exc, "没回滚成")
    return True, f"{_named(rule)}已回滚到第 {v.no} 版，下一次装配开始生效。"


# ---------------------------------------------------------------- 关掉 / 退回随程序发的 / 重新打开 / 删掉（要「维护 AI 规则」）

def _rule_targets(conn, refs) -> tuple[list[Rule], list[str]]:
    out: list[Rule] = []
    notes: list[str] = []
    seen: set[int] = set()
    for ref in refs or []:
        kind, num = ref_kind(str(ref))
        rule = None
        if kind == "rule":
            rule = get_rule(conn, num)
        elif kind == "ver":
            v = get_version(conn, num)
            rule = get_rule(conn, v.rule_id) if v is not None else None
        if rule is None:
            notes.append(f"认不出「{ref}」是哪一条，没动。")
            continue
        if rule.id not in seen:
            seen.add(rule.id)
            out.append(rule)
    return out, notes


def close(conn, refs, *, updated_by: str = "", with_shipped: bool = False) -> str:
    """关掉生效的规则（不再发给模型）。

    **随程序发的那一条在这家公司的改法**：缺省是「退回随程序发的」（改法不再生效、随包原条照常生效，改法留在历史里，
    能重新确认回来）；`with_shipped=True` 才连随包那一条一起关。还没生效过的（只有等审的那一版）不关——那要驳回。"""
    try:
        rules, notes = _rule_targets(conn, refs)
        if not rules:
            return " ".join(notes) or "没有选中任何规则。"
        why = _denied(_rules_edit_cap(), [r.owner for r in rules])
        if why:
            return f"{why}，没有关。"
        shipped = _shipped_slugs()
        closed, reverted = [], []
        for rule in rules:
            if rule.closed:
                notes.append(f"{_named(rule)}本来就关着。")
                continue
            if rule.live is None:
                notes.append(f"{_named(rule)}还没生效过，要不要就驳回它那一版。")
                continue
            page = to_page(rule, rule.live, entry="live")
            if rule.slug in shipped and not with_shipped and not rule.owner:
                conn.execute(f"UPDATE {RULES} SET live_version_id = NULL WHERE id = ?", (rule.id,))
                _decide(conn, rule.live.id, "superseded", updated_by)
                _event(conn, rule.id, rule.live.id, "revert", actor=updated_by, note="退回随程序发的")
                reverted.append(page)
            else:
                conn.execute(f"UPDATE {RULES} SET closed = 1 WHERE id = ?", (rule.id,))
                _event(conn, rule.id, rule.live.id, "close", actor=updated_by,
                       note="连随程序发的那一条一起关" if rule.slug in shipped else "")
                if is_inbox_page(page):
                    _changelog(conn, INBOX_ACTIONS["hidden"], rule.id, page, note=f"从已确认改成已关掉；{updated_by}")
                closed.append(page)
            _restatus(conn, rule.id, shipped)
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return _trouble(exc, "没关成")
    said = []
    if closed:
        said.append(f"已关掉 {len(closed)} 条，{_takes_effect(closed)}。")
        tail = _proposed_tail(conn, closed)
        if tail:
            said.append(tail)
    if reverted:
        said.append(f"已退回随程序发的 {len(reverted)} 条，下一次装配开始用随程序发的写法。")
    return " ".join(said + notes) or "关掉 0 条。"


def close_file_rule(conn, page: Page, *, owner: str = "", updated_by: str = "") -> tuple[bool, str]:
    """关掉文件里的一条（随程序发的 / 本机文件）：在这个位置上记一行「已关掉」。`owner` 给了就只对这个人关
    （个人那一份关掉公司那一条，只对他自己生效，`sources.merge` 的口径）。"""
    why = _denied(_rules_edit_cap(), [owner])
    if why:
        return False, f"{why}，「{page.title}」没有关掉。"
    try:
        rule = find_slot(conn, owner, page.slug)
        if rule is not None:
            if rule.closed:
                return False, f"「{page.title}」本来就关着。"
            if rule.live is not None:
                return False, f"「{page.title}」没关：它现在已经被{_named(rule)}盖住了，要关就关那一条。"
            conn.execute(f"UPDATE {RULES} SET closed = 1 WHERE id = ?", (rule.id,))
            rid = rule.id
        else:
            now = clock.now_str()
            cur = conn.execute(f"INSERT INTO {RULES}(slug, owner, closed, status, created_by, created_at, updated_at)"
                               " VALUES(?,?,?,?,?,?,?)", (page.slug, owner, 1, "hidden", updated_by, now, now))
            rid = int(cur.lastrowid)
        where = "本机文件里的" if getattr(page, "source", "") == "local" else "随程序发的"
        _event(conn, rid, None, "close", actor=updated_by, note=f"关掉{where}「{page.title}」")
        _restatus(conn, rid, _shipped_slugs())
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return False, _trouble(exc, "没存进公司库")
    who = "（只对你自己）" if owner else ""
    return True, f"已关掉「{page.title}」{who}，下一次装配开始生效。"


def reopen(conn, refs, *, updated_by: str = "") -> str:
    """重新打开关掉的规则：有生效过的那一版就照它生效；只是一行关掉随包规则的标记的，删掉这一行（随包那条照常生效）。"""
    try:
        rules, notes = _rule_targets(conn, refs)
        if not rules:
            return " ".join(notes) or "没有选中任何规则。"
        why = _denied(_rules_edit_cap(), [r.owner for r in rules])
        if why:
            return f"{why}，没有改。"
        shipped = _shipped_slugs()
        done = 0
        for rule in rules:
            if not rule.closed:
                notes.append(f"{_named(rule)}没关着。")
                continue
            if rule.live is None and rule.pending is None and not rule_versions_exist(conn, rule.id):
                conn.execute(f"DELETE FROM {RULES} WHERE id = ?", (rule.id,))
            else:
                conn.execute(f"UPDATE {RULES} SET closed = 0 WHERE id = ?", (rule.id,))
                _restatus(conn, rule.id, shipped)
            _event(conn, rule.id, rule.live_version_id, "reopen", actor=updated_by)
            done += 1
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return _trouble(exc, "没改成")
    return " ".join([f"已重新打开 {done} 条，下一次装配开始生效。" if done else "", *notes]).strip() \
        or "重新打开 0 条。"


def rule_versions_exist(conn, rule_id: int) -> bool:
    return conn.execute(f"SELECT id FROM {VERSIONS} WHERE rule_id = ? LIMIT 1", (int(rule_id),)).fetchone() is not None


def delete(conn, refs, *, updated_by: str = "") -> str:
    """删掉规则（要「维护 AI 规则」）。这一条从此不在列表上、不发给模型；它的每一版与审计留着（查得回来是谁、什么时候删的）。
    删掉随程序发的那一条的改法 / 关法 = 随包原条照常生效（随包的本身删不了）。"""
    try:
        rules, notes = _rule_targets(conn, refs)
        if not rules:
            return " ".join(notes) or "没有选中任何规则。"
        why = _denied(_rules_edit_cap(), [r.owner for r in rules])
        if why:
            return f"{why}，没有删。"
        gone: list[Page] = []
        for rule in rules:
            shown = rule.live or rule.pending
            page = to_page(rule, shown, entry="live") if shown is not None else Page(slug=rule.slug, title=rule.slug,
                                                                                   body="")
            conn.execute(f"DELETE FROM {RULES} WHERE id = ?", (rule.id,))
            _event(conn, rule.id, rule.live_version_id or rule.pending_version_id, "delete", actor=updated_by,
                   note=f"slug {rule.slug}")
            if shown is not None and is_inbox_page(page):
                _changelog(conn, INBOX_ACTIONS["delete"], rule.id, page, note=updated_by)
            elif rule.live is None and rule.pending is not None:
                _changelog(conn, REJECT_ACTION, rule.id, page, note=f"删掉待确认的；{updated_by}")
            gone.append(page)
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return _trouble(exc, "没删成")
    return " ".join([f"已删掉 {len(gone)} 条。", _proposed_tail(conn, gone), *notes]).strip()


def _proposed_tail(conn, pages) -> str:
    """收件规则驳回 / 关掉 / 删掉之后接的那一句：它是从哪一单交的（`bll/inbox/answers.proposed_said`）。读不出回空。"""
    inbox = [p for p in pages or [] if p is not None and p.db_id is not None and is_inbox_page(p)]
    if not inbox:
        return ""
    try:
        from bll.inbox import answers

        return answers.proposed_said(conn, inbox)
    except Exception:  # noqa: BLE001
        _LOG.warning("收件规则是从哪一单交的没说成", exc_info=True)
        return ""


def status_zh(status: str) -> str:
    return STATUS_ZH.get(status, status)


# ---------------------------------------------------------------- 体检的决定（`bll/rules/audit.py`）
#
# 只记「不算冲突」这一种：二选一会直接改规则本身（关掉 / 驳回一条），下一次体检那一对自然就没了。
# 按两边各自那一版的指纹记——任一边改过，这一对重新冒出来（同 `rule_stats` 认「还是不是那一版」的口径）。

def pair_key(a_ref: str, a_fp: str, b_ref: str, b_fp: str, kind: str) -> tuple:
    """不分先后的一对（护栏那一种护栏恒在后）。"""
    if str(b_ref).startswith("guard:"):
        return (a_ref, a_fp, b_ref, b_fp, kind)
    (x_ref, x_fp), (y_ref, y_fp) = sorted(((a_ref, a_fp), (b_ref, b_fp)))
    return (x_ref, x_fp, y_ref, y_fp, kind)


def dismissed_keys(conn) -> tuple[set, str]:
    """已经判过「不算冲突」的那几对。返回 (集合, 读不出的原因)。"""
    try:
        rows = conn.execute(f"SELECT a_ref, a_fp, b_ref, b_fp, kind FROM {CONFLICTS} WHERE status = 'dismissed'"
                            ).fetchall()
    except Exception as exc:  # noqa: BLE001
        return set(), _trouble(exc, "从公司库读体检的决定没成")
    return {pair_key(r["a_ref"], r["a_fp"], r["b_ref"], r["b_fp"], r["kind"]) for r in rows}, ""


def _rule_id_of(ref: str) -> int | None:
    kind, num = ref_kind(ref)
    return num if kind == "rule" else None


def dismiss_pair(conn, a_ref: str, a_fp: str, b_ref: str, b_fp: str, kind: str, why: str = "", *,
                 updated_by: str = "") -> tuple[bool, str]:
    """把一对判成「不算冲突」（要「审核确认」：这就是审核）。同一对再判一次只回一句已经判过。"""
    from bll.auth import caps

    why_not = _denied(caps.KB_REVIEW, [""])
    if why_not:
        return False, f"{why_not}，没有记下。"
    key = pair_key(a_ref, a_fp, b_ref, b_fp, kind)
    try:
        hit = conn.execute(f"SELECT id FROM {CONFLICTS} WHERE a_ref = ? AND a_fp = ? AND b_ref = ? AND b_fp = ?"
                           " AND kind = ? AND status = 'dismissed'", key).fetchone()
        if hit is not None:
            return False, "这一对已经判过不算冲突。"
        now = clock.now_str()
        conn.execute(f"INSERT INTO {CONFLICTS}(a_ref, a_fp, b_ref, b_fp, kind, why, found_by, status, found_at,"
                     " decided_by, decided_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                     (*key[:4], kind, why, "ai", "dismissed", now, updated_by, now))
        for ref in (key[0], key[2]):
            rid = _rule_id_of(ref)
            if rid is not None:
                _event(conn, rid, None, "dismiss_conflict", actor=updated_by,
                       note=f"{kind}：{key[0]} 与 {key[2]} 不算冲突")
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return False, _trouble(exc, "没记下")
    return True, "已记下：这一对不算冲突，两条都不改。"


# ---------------------------------------------------------------- 二选一 / 用合并稿（要「审核确认」：这就是审核）

def _retire(conn, drop: Page, who: str, shipped: dict, *, keep_owner: str = "") -> str:
    """不要的那一条退场（在调用方的事务里）。回一句「它怎么了」。
    - 等审的那一版：驳回（新提的整条没了，改法驳回之后生效的那一版不动）；
    - 生效的那一条：关掉（随包规则的改法连随包那一条一起关——要的就是它不再生效）；
    - 文件里的那一条（随程序发的 / 本机文件）：在那个位置记一行「已关掉」；
    - **留下的是自己的个人规则、不要的是公司共享的**：只在自己名下记一行「已关掉」（对他自己生效），不动全公司那一条。"""
    me = _me()
    personal = bool(keep_owner) and keep_owner == me and not (drop.owner or "")
    source = getattr(drop, "source", "")
    kind, num = ref_kind(drop.id)
    if personal:
        slot = find_slot(conn, me, drop.slug)
        if slot is None:
            now = clock.now_str()
            cur = conn.execute(f"INSERT INTO {RULES}(slug, owner, closed, status, created_by, created_at, updated_at)"
                               " VALUES(?,?,?,?,?,?,?)", (drop.slug, me, 1, "hidden", who, now, now))
            _event(conn, int(cur.lastrowid), None, "close", actor=who, note=f"只对自己关掉「{drop.title}」")
        elif not slot.closed:
            conn.execute(f"UPDATE {RULES} SET closed = 1 WHERE id = ?", (slot.id,))
            _restatus(conn, slot.id, shipped)
        return f"「{drop.title}」只对你自己关掉了"
    if kind == "ver":
        v = get_version(conn, num)
        rule = get_rule(conn, v.rule_id) if v is not None else None
        if rule is None or rule.pending_version_id != num:
            return f"「{drop.title}」已经不是等审的了，没动"
        _decide(conn, num, "rejected", who)
        _event(conn, rule.id, num, "reject", actor=who, note="二选一没选它")
        _changelog(conn, REJECT_ACTION, rule.id, drop, note=f"二选一不要；{who}")
        if rule.live is None and not rule.closed and rule.slug not in shipped:
            conn.execute(f"DELETE FROM {RULES} WHERE id = ?", (rule.id,))
        else:
            conn.execute(f"UPDATE {RULES} SET pending_version_id = NULL WHERE id = ?", (rule.id,))
            _restatus(conn, rule.id, shipped)
        return f"「{drop.title}」驳回了"
    if kind == "rule":
        rule = get_rule(conn, num)
        if rule is None:
            return f"「{drop.title}」已经不在了"
        conn.execute(f"UPDATE {RULES} SET closed = 1 WHERE id = ?", (rule.id,))
        _event(conn, rule.id, rule.live_version_id, "close", actor=who, note="二选一没选它")
        _restatus(conn, rule.id, shipped)
        return f"「{drop.title}」关掉了"
    if source in ("shipped", "local"):
        slot = find_slot(conn, "", drop.slug)
        if slot is None:
            now = clock.now_str()
            cur = conn.execute(f"INSERT INTO {RULES}(slug, owner, closed, status, created_by, created_at, updated_at)"
                               " VALUES(?,?,?,?,?,?,?)", (drop.slug, "", 1, "hidden", who, now, now))
            _event(conn, int(cur.lastrowid), None, "close", actor=who, note=f"二选一没选「{drop.title}」")
        else:
            conn.execute(f"UPDATE {RULES} SET closed = 1 WHERE id = ?", (slot.id,))
            _event(conn, slot.id, slot.live_version_id, "close", actor=who, note="二选一没选它")
            _restatus(conn, slot.id, shipped)
        return f"「{drop.title}」关掉了"
    return f"认不出「{drop.title}」是哪一条，没动"


def _keep_live(conn, keep: Page, who: str, shipped: dict) -> str:
    """留下的那一条若还在等审就换上去（在调用方的事务里）。"""
    kind, num = ref_kind(keep.id)
    if kind == "ver":
        v = get_version(conn, num)
        rule = get_rule(conn, v.rule_id) if v is not None else None
        if rule is not None and rule.pending_version_id == num:
            _make_live(conn, rule.id, num, who, shipped, note="二选一选了它")
            return f"「{keep.title}」确认了"
    return f"「{keep.title}」留着"


def _pair_gate(keep: Page, drop: Page) -> str:
    """二选一 / 合并的方向闸：不许「留收件规则、关别的规则」（收件规则只管收件箱催不催，管不着写单据与对话的规则）。"""
    if is_inbox_page(keep) and not is_inbox_page(drop):
        return "收件规则只管收件箱，留它关掉一条写单据或对话的规则不对，没有改。"
    return ""


def resolve_pair(conn, keep: Page, drop: Page, *, updated_by: str = "") -> tuple[bool, str]:
    """二选一：留 `keep`、`drop` 退场（`_retire`）。要「审核确认」。"""
    from bll.auth import caps

    why = _denied(caps.KB_REVIEW, [keep.owner or "", drop.owner or ""])
    if why:
        return False, f"{why}，没有改。"
    gate = _pair_gate(keep, drop)
    if gate:
        return False, gate
    try:
        shipped = _shipped_slugs()
        a = _keep_live(conn, keep, updated_by, shipped)
        b = _retire(conn, drop, updated_by, shipped, keep_owner=keep.owner or "")
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return False, _trouble(exc, "没改成")
    return True, f"{a}，{b}，下一次装配开始生效。"


def merge_pair(conn, keep: Page, drop: Page, title: str, body: str, *, updated_by: str = "",
               source_note: str = "") -> tuple[bool, str]:
    """用合并稿：合并后的正文作为 `keep` 那一条的新一版直接生效，`drop` 退场。要「审核确认」——
    审核的人读过合并稿、点了才换，换上去的就是他读过的那一段。"""
    from bll.auth import caps

    why = _denied(caps.KB_REVIEW, [keep.owner or "", drop.owner or ""])
    if why:
        return False, f"{why}，没有改。"
    gate = _pair_gate(keep, drop)
    if gate:
        return False, gate
    page = replace(keep, title=str(title or "").strip(), body=str(body or "").strip())
    page.kind = RULE_KIND
    page.extra = {}
    normalize(page)
    page.status = "pending"
    bad = validate_keys(page)
    if bad:
        return False, "；".join(bad)
    shipped = _shipped_slugs()
    try:
        base = keep if getattr(keep, "source", "") in ("shipped", "local") else keep.id
        rule, _note = _target_rule(conn, page, base, shipped)
        if isinstance(rule, str) or rule is None:
            _rollback(conn)
            return False, rule if isinstance(rule, str) else "认不出要留的是哪一条，没有改。"
        vid = _insert_version(conn, rule.id, page, created_by=updated_by,
                              source_text=source_note or "体检的合并稿，审核的人读过点了才换")
        if rule.pending_version_id:
            _decide(conn, rule.pending_version_id, "superseded", updated_by)
            conn.execute(f"UPDATE {RULES} SET pending_version_id = NULL WHERE id = ?", (rule.id,))
        _make_live(conn, rule.id, vid, updated_by, shipped, action="merge", note=f"和「{drop.title}」合并")
        b = _retire(conn, drop, updated_by, shipped, keep_owner=keep.owner or "")
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return False, _trouble(exc, "没改成")
    return True, f"「{page.title}」换上了合并稿，{b}，下一次装配开始生效。"
