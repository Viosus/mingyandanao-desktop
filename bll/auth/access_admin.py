"""侧栏「权限管理」那一页背后的东西（2026-11-01）：管理员一页管本公司每个人的全部权限。

由来
----
用户 2026-11-01：「给工厂的管理员做一个权限管理系统，管理所有业务人员和营运人员的访问权限：每一个人能看到和多少人
相关的云文件夹。管理系统需要在侧边栏上作为单独一个功能出现。」「能否看到公司知识库和 ai 规则也是需要做权限管理的。
这个权限管理需要手机版和电脑版共用。」拍板「全部权限一页管」：一个人一行——能看到哪些人的文件夹、看公司知识库、
看 AI 规则、只看收集完全、三项维护权限。

- 请求：账号服务 `D:\\GlassApp\\server\\access.py` 的 `GET /api/auth/access/members`、`POST /api/auth/access`
  （给了哪一格才改哪一格；只认 admin、只管这次登录连着的那家）。会话令牌与地址白名单同 `caps_admin`。
  **判不判权限不在这里**（服务器说了算）。改完之后被改的人**下次换令牌**（重启程序或点「刷新配置」）才生效。
- 「人」：账号服务的名单（`u:账号`，带姓名）∪ 公司库更改记录与「管理员指定」里出现过的人（`bll/store/folder_people`）；
  姓名对得上某个账号的并进那个账号（插件早先只按姓名记的「姓名-erp-extension」就是那个账号），对不上的单列成只有姓名的人
  （ERP 里的人没有明之言账号也能选：选了他，和他相关的文件夹就看得见）。
- 文件夹那一半（「和谁相关」）是公司库里的数据，读写在 `bll/store/folder_people.py`。
- 页上的字（表头、那几句）都在这里，界面只摆（同 `caps_admin` 那份，网页版做这一页时用同一份）。
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from bll.auth import caps_admin
from bll.auth.caps import CAP_LABELS, CAPS
from bll.auth.limits import CONFIRMED_ONLY, KB_HIDDEN, RULES_HIDDEN
from bll.store import folder_people

_MEMBERS_PATH = "/api/auth/access/members"
_ASSIGN_PATH = "/api/auth/access"
#: 「这一格没给」——发请求时不带这一格（服务器原样不动），区别于给 None（范围 = 全部）
UNCHANGED = object()

#: 表头：账号、姓名、等级、能看到的文件夹，再是三个「看 / 只看」开关与三项维护权限
VIEW_COLUMNS = (("kb", "看公司知识库"), ("rules", "看 AI 规则"), ("confirmed", "只看收集完全"))
SCOPE_ALL = "全部"
SCOPE_SELF = "只看自己的"
SCOPE_SOME = "自己 + {names}"
NO_CHANGE = "没有改动。"
NO_MEMBERS = "这家公司里没有能设的人。"

#: 页头两段、文件夹那一段的筛子、挑人小窗的两个选项与标题（电脑版 activity/access_activity 与网页版同一份，2026-11-02）
SEGMENTS = (("people", "人员"), ("folders", "文件夹"))
FOLDER_FILTERS = (("all", "全部文件夹"), ("unknown", "认不出和谁相关的"))
SCOPE_ALL_CHOICE = "全部文件夹"
SCOPE_SOME_CHOICE = "只看和这些人相关的"
SCOPE_TITLE = "{name}能看到的文件夹"
ASSIGN_TITLE = "相关的人"
NOT_ADMIN = "这个账号不是本厂管理员。"
ADMIN_ALL_SCOPE = "管理员恒看全部文件夹。"


def is_admin() -> bool:
    """用公司账号登录的管理员（单机模式没有公司账号服务可分配，不算）。判不出来就当不是。"""
    try:
        from bll.auth.service import current_identity

        ident = current_identity()
        return ident.via == "cloud" and ident.authenticated and str(ident.membership) == "admin"
    except Exception:  # noqa: BLE001 - 判不出来就不摆
        return False


def member_columns() -> tuple[str, ...]:
    return ("账号", "姓名", "等级", "能看到的文件夹", *(zh for _k, zh in VIEW_COLUMNS),
            *(CAP_LABELS[c] for c in CAPS))


def folder_columns() -> tuple[str, ...]:
    return ("订单号", "客户", "项目名称", "相关的人", "指定的人")


@dataclass
class Member:
    username: str
    name: str
    membership_label: str
    fixed: bool                       # admin：恒全有、恒全部，不给改
    caps: tuple
    limits: tuple
    scope: tuple | None               # None = 全部；否则存着的那几个人（不含自己）

    @property
    def key(self) -> str:
        return f"u:{self.username}"

    def payload(self) -> dict:
        """整份发出去的样子（比对改没改用）。"""
        return {"caps": sorted(self.caps), "limits": sorted(self.limits),
                "scope": None if self.scope is None else list(self.scope)}


@dataclass
class Person:
    key: str                          # u:账号 / n:姓名
    label: str                        # 摆出来的名字：姓名（同名的两个人带账号），没有姓名摆账号
    username: str = ""
    member: bool = False              # 本公司账号服务名单上的人


def _member_of(m: dict) -> Member:
    return Member(
        username=str(m.get("username") or ""),
        name=str(m.get("name") or ""),
        membership_label=str(m.get("membership_label") or m.get("membership") or ""),
        fixed=bool(m.get("fixed")),
        caps=tuple(c for c in (m.get("caps") or []) if c in CAPS),
        limits=tuple(str(x) for x in (m.get("limits") or [])),
        scope=None if m.get("scope") is None else tuple(folder_people.clean_keys(m.get("scope") or [])),
    )


def list_members(*, transport: httpx.BaseTransport | None = None, timeout_s: float = 8.0,
                 base_url: str | None = None) -> tuple[list[Member] | None, str]:
    """本公司的人与他们的全部权限。失败返回 (None, 那一句)。"""
    base, session, why = caps_admin._session(base_url)
    if why:
        return None, why
    try:
        with httpx.Client(trust_env=False, timeout=timeout_s, transport=transport) as client:
            resp = client.get(base + _MEMBERS_PATH, headers={"X-Token": session})
    except httpx.HTTPError:
        return None, "连不上账号服务。"
    if resp.status_code == 404:
        return None, "账号服务还没有权限管理这一项。"
    if resp.status_code != 200:
        return None, caps_admin._failed(resp)
    try:
        members = resp.json().get("members") or []
    except ValueError:
        return None, "账号服务回的不是能读的内容。"
    return [_member_of(m) for m in members if isinstance(m, dict) and m.get("username")], ""


def assign(username: str, *, caps=UNCHANGED, limits=UNCHANGED, scope=UNCHANGED,
           transport: httpx.BaseTransport | None = None, timeout_s: float = 8.0,
           base_url: str | None = None) -> tuple[bool, str]:
    """给一个人改其中几格（没给的那一格服务器原样不动）。返回 (成了没有, 没成时那一句)。"""
    body: dict = {"username": username}
    if caps is not UNCHANGED:
        body["caps"] = [c for c in CAPS if c in set(caps or ())]
    if limits is not UNCHANGED:
        body["limits"] = list(dict.fromkeys(str(x) for x in (limits or ())))
    if scope is not UNCHANGED:
        body["scope"] = None if scope is None else folder_people.clean_keys(scope)
    if len(body) == 1:
        return True, ""
    base, session, why = caps_admin._session(base_url)
    if why:
        return False, why
    try:
        with httpx.Client(trust_env=False, timeout=timeout_s, transport=transport) as client:
            resp = client.post(base + _ASSIGN_PATH, headers={"X-Token": session}, json=body)
    except httpx.HTTPError:
        return False, "连不上账号服务。"
    if resp.status_code != 200:
        return False, f"{username}：{caps_admin._failed(resp)}"
    return True, ""


def changes(before: list[Member], after: list[Member]) -> list[tuple[str, dict]]:
    """改过的那几个人与改了哪几格：[(账号, {caps / limits / scope 里改了的那几格})]。admin 不算。"""
    old = {m.username: m for m in before}
    out = []
    for m in after:
        if m.fixed or m.username not in old:
            continue
        was, now = old[m.username].payload(), m.payload()
        diff = {k: v for k, v in now.items() if was[k] != v}
        if diff:
            out.append((m.username, diff))
    return out


def save_many(changed, **kw) -> str:
    """只发改过的那几个人（`changes` 的结果）：一个人没保存成不拦其余的人，逐个说出来。返回一句结果。"""
    changed = list(changed or ())
    if not changed:
        return NO_CHANGE
    fails = []
    for username, diff in changed:
        ok, why = assign(username, **diff, **kw)
        if not ok:
            fails.append(why)
    saved = len(changed) - len(fails)
    return f"已保存 {saved} 人的权限。" + "".join(f"\n{w}" for w in fails)


# ---------------------------------------------------------------- 「人」

def roster(members: list[Member], seen_keys) -> list[Person]:
    """能选的人：本公司的账号（照名单先后）+ 更改记录里出现过、对不上任何账号的姓名（照出现的先后）。
    姓名对得上某个账号的并进那个账号；同名的两个账号各带上账号以示区别。"""
    names: dict[str, list[Member]] = {}
    for m in members:
        if m.name:
            names.setdefault(m.name, []).append(m)
    out: list[Person] = []
    for m in members:
        label = m.name or m.username
        if m.name and len(names.get(m.name, [])) > 1:
            label = f"{m.name}（{m.username}）"
        out.append(Person(key=m.key, label=label, username=m.username, member=True))
    have = {p.key for p in out}
    for key in folder_people.clean_keys(seen_keys):
        if key in have:
            continue
        if key.startswith("n:") and key[2:] in names:
            continue                     # 这个姓名就是某个账号
        label = key[2:]
        out.append(Person(key=key, label=label, username=key[2:] if key.startswith("u:") else ""))
        have.add(key)
    return out


def merge_key(key: str, members: list[Member]) -> str:
    """一个人的键并到账号上：`n:姓名` 正好是某个账号的姓名（只有一个）就换成那个账号的 `u:`。"""
    if key.startswith("n:"):
        hits = [m for m in members if m.name and m.name == key[2:]]
        if len(hits) == 1:
            return hits[0].key
    return key


def labels(keys, people: list[Person], members: list[Member] | None = None) -> list[str]:
    """一串人的键 → 摆出来的名字（并过账号、去重、照原先后）。"""
    by_key = {p.key: p.label for p in people}
    out: list[str] = []
    for k in keys or ():
        k = merge_key(k, members or [])
        name = by_key.get(k) or k[2:]
        if name not in out:
            out.append(name)
    return out


def scope_text(m: Member, people: list[Person], members: list[Member] | None = None) -> str:
    """「能看到的文件夹」那一格：全部 / 只看自己的 / 自己 + 某甲、某乙。"""
    if m.fixed or m.scope is None:
        return SCOPE_ALL
    others = labels([k for k in m.scope if k != m.key], people, members)
    return SCOPE_SOME.format(names="、".join(others)) if others else SCOPE_SELF


def view_on(m: Member, key: str) -> bool:
    """那三个开关此刻是不是勾着：看公司知识库 / 看 AI 规则（没有对应的「看不到」限制 = 勾着）、只看收集完全。"""
    if key == "kb":
        return KB_HIDDEN not in m.limits
    if key == "rules":
        return RULES_HIDDEN not in m.limits
    if key == "confirmed":
        return CONFIRMED_ONLY in m.limits
    return False


def set_view(m: Member, key: str, on: bool) -> None:
    """改那三个开关（只改手上这一份，存的时候再发）。"""
    lim = {"kb": KB_HIDDEN, "rules": RULES_HIDDEN, "confirmed": CONFIRMED_ONLY}[key]
    want_present = (not on) if key in ("kb", "rules") else on
    rest = tuple(x for x in m.limits if x != lim)
    m.limits = rest + ((lim,) if want_present else ())


def switch_columns() -> tuple[tuple[str, str], ...]:
    """人员表后面那六格勾选框：(键, 表头)。三个「看 / 只看」开关在前，三项维护权限在后（同 `member_columns` 的先后）。"""
    return tuple(VIEW_COLUMNS) + tuple((c, CAP_LABELS[c]) for c in CAPS)


def switches_of(m: Member) -> dict[str, bool]:
    """那六格此刻勾没勾。管理员：恒看得见、恒不受「只看收集完全」管、三项维护权限恒有。"""
    if m.fixed:
        out = {"kb": True, "rules": True, "confirmed": False}
        out.update({c: True for c in CAPS})
        return out
    out = {k: view_on(m, k) for k, _zh in VIEW_COLUMNS}
    out.update({c: c in m.caps for c in CAPS})
    return out


def set_switch(m: Member, key: str, on: bool) -> None:
    """改其中一格（只改手上这一份，存的时候再发）。认不出的键不动。管理员那几行不改。"""
    if m.fixed:
        return
    if key in dict(VIEW_COLUMNS):
        set_view(m, key, on)
    elif key in CAPS:
        m.caps = tuple(c for c in CAPS if (c in m.caps and c != key) or (c == key and on))


def members_note(n: int, people: int) -> str:
    return f"共 {n} 人；能选的人 {people} 个。"


# ---------------------------------------------------------------- 文件夹那一半

def folder_rows(conn) -> dict:
    """文件夹那一段的每一行与更改记录里出现过的人：{"rows": [{id, order_no, customer, project_name, auto, manual}], "seen": [...]}。
    交回 dict（不是三格元组）：电脑版 `upload_tasks` 把恰好三格的元组当成（结果, 那一句, 标志）拆开。"""
    rows = [dict(r) for r in conn.execute(
        "SELECT id, order_no, customer, project_name FROM orders ORDER BY updated_at DESC, id DESC")]
    people = folder_people.order_people(conn, [r["id"] for r in rows]) if rows else {}
    for r in rows:
        auto, manual = people.get(int(r["id"]), ([], []))
        r["auto"], r["manual"] = list(auto), list(manual)
    return {"rows": rows, "seen": folder_people.seen_names(conn)}


def unknown_folder(row: dict) -> bool:
    """认不出和谁相关：自动认的、指定的两格都空着。"""
    return not row.get("auto") and not row.get("manual")


def shown_folders(rows: list[dict], want: str) -> list[dict]:
    """筛子挑的那几行（`FOLDER_FILTERS` 的键；认不得的键当「全部」）。"""
    if want == "unknown":
        return [r for r in rows if unknown_folder(r)]
    return list(rows)

def folders_note(n: int, unknown: int) -> str:
    return f"共 {n} 个文件夹，其中 {unknown} 个认不出和谁相关。"


def assigned_said(n: int) -> str:
    return f"已改 {n} 个文件夹的相关的人。" if n else NO_CHANGE
