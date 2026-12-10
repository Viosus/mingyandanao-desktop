"""侧栏「权限管理」那一页背后的东西（2026-11-01）：管理员一页管本公司每个人的全部权限。

由来
----
用户 2026-11-01：「给工厂的管理员做一个权限管理系统，管理所有业务人员和营运人员的访问权限：每一个人能看到和多少人
相关的云文件夹。管理系统需要在侧边栏上作为单独一个功能出现。」「能否看到公司知识库和 ai 规则也是需要做权限管理的。
这个权限管理需要手机版和电脑版共用。」拍板「全部权限一页管」：一个人一行——能看到哪些人的文件夹、看公司知识库、
看 AI 规则、只看收集完全、三项维护权限。

- 请求：账号服务 `D:\\GlassApp\\server\\access.py` 的 `GET /api/auth/access/members`、`POST /api/auth/access`
  （给了哪一格才改哪一格；只认 admin、只管这次登录连着的那家）。会话令牌与地址白名单走 `caps_admin._session`。
  **判不判权限不在这里**（服务器说了算）。改完之后被改的人**下次换令牌**（重启程序或点「刷新配置」）才生效。
- 「人」：账号服务的名单（`u:账号`，带姓名）∪ 公司库更改记录与「管理员指定」里出现过的人（`bll/store/folder_people`）；
  姓名对得上某个账号的并进那个账号（插件早先只按姓名记的「姓名-erp-extension」就是那个账号），对不上的单列成只有姓名的人
  （ERP 里的人没有明之言账号也能选：选了他，和他相关的文件夹就看得见）。
- 文件夹那一半（「和谁相关」）是公司库里的数据，读写在 `bll/store/folder_people.py`。
- 页上的字（表头、那几句）都在这里，界面只摆（网页版这一页用同一份）。

岗位（2026-11-02，用户：「管理员需要能管理人员名单，在名单中可以管理每一个用户的岗位和权限，管理人员可以创建和删除岗位，
然后单独管理每一个岗位用到的的权限……若是有些功能不被允许使用，那么用户的界面上根本就不显示此功能相应的选项和界面」）
-------------------------------------------------------------------------------------------------------------------
- 第三段「岗位」：一家公司的岗位名单（账号服务 `server/roles.py`，缺省种四个：营运、销售、外协人员、生产线），每个岗位一串
  能用的功能（目录与判据 `bll/auth/features.py`，两层：页面 → 子功能）；新建 / 改名 / 改功能 / 删除（上面还有人的删不了）。
- 人员那一段多一列「岗位」（一个人最多一个岗位；没岗位 = 不限）；改岗位同改别的格——「保存」只发改过的。
- 请求：`GET /api/auth/access/roles`、`POST /api/auth/access/roles`、`PUT /api/auth/access/roles/{id}`、
  `DELETE /api/auth/access/roles/{id}`；给人改岗位走 `POST /api/auth/access` 的 `role`（岗位 id，null = 没岗位）。
  改了岗位的功能，岗位上的每个人下次换令牌才生效（同能力 / 限制）。

等级、重置密码（2026-11-26，用户：「每个公司的管理员可以用权限分发新账号，并且重置密码为一个固定格式。但是注意，
管理员没法分发管理员账号，管理员没法观测到用户自己改的密码」；拍板统一 123456、等级能在普通 / 高级之间改）
---------------------------------------------------------------------------------------------------------
- 人员那一段「等级」那一格是下拉（普通 / 高级，`MEMBERSHIP_CHOICES`，同新建账号那两档）；改等级同改别的格——「保存」只发改过的
  （`POST /api/auth/access` 的 `membership`）。管理员那几行照旧只摆名字、不给改；账号服务那一侧也拒「改成管理员」。
- 「重置密码…」：把选中那个人的密码重置成统一的初始密码（`POST /api/auth/access/reset-password`，账号服务
  `server/passwords.py`）；他所有会话下线。管理员那几行（含自己）不给重置（自己的密码在设置页改，`bll/auth/password.py`）。
  结果那一句写着初始密码（数据：大家都知道的那一个）；本人改过的密码哪一处都看不到。
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from bll.auth import caps_admin
from bll.auth.caps import CAP_LABELS, CAPS
from bll.auth import features as _features
from bll.auth.limits import CONFIRMED_ONLY, KB_HIDDEN, RULES_HIDDEN
from bll.store import folder_people

_MEMBERS_PATH = "/api/auth/access/members"
_ASSIGN_PATH = "/api/auth/access"
_ROLES_PATH = "/api/auth/access/roles"
_RESET_PATH = "/api/auth/access/reset-password"
#: 「这一格没给」——发请求时不带这一格（服务器原样不动），区别于给 None（范围 = 全部）
UNCHANGED = object()

#: 表头：账号、姓名、等级、能看到的文件夹，再是三个「看 / 只看」开关与三项维护权限
VIEW_COLUMNS = (("kb", "看公司知识库"), ("rules", "看 AI 规则"), ("confirmed", "只看收集完全"))
SCOPE_ALL = "全部"
SCOPE_SELF = "只看自己的"
SCOPE_SOME = "自己 + {names}"
NO_CHANGE = "没有改动。"
NO_MEMBERS = "这家公司里没有能设的人。"

#: 页头三段、文件夹那一段的筛子、挑人小窗的两个选项与标题（电脑版 activity/access_activity 与网页版同一份，2026-11-02）
SEGMENTS = (("people", "人员"), ("roles", "岗位"), ("folders", "文件夹"), ("shop", "车间"))
#: 「车间」那一段（2026-12-09 用户：「现在的车间功能没有进入到权限管理系统里供管理员发放」）：谁是排单的人、谁做哪几道工序、
#: 谁停用——数据是公司库里的车间名单（`bll/shop/service.crew_board` / `save_crew`，车间页「车间名单」窗同一份）；
#: 岗位能不能用车间照旧在「岗位」那一段勾。改了没存、退出时说的那一句
SHOP_UNSAVED = "权限管理里车间名单改了还没保存"
#: 岗位那一段的字：没岗位那一格、几颗键、小窗标题、那几句结果
ROLE_NONE = "没有岗位"
ROLE_COLUMNS = ("岗位", "能用的功能", "人数")
ROLE_NEW = "新建岗位"
ROLE_DELETE = "删除岗位"
#: 删岗位之前问的那一句（确认框只剩问题 + 对象名，铁律 12）；岗位编辑区改了没存、退出时说的那一句
ROLE_DELETE_ASK = "删除岗位「{name}」？"
ROLE_UNSAVED = "权限管理里有一个岗位改了还没保存"
ROLE_SAVE = "保存这个岗位"
ROLE_NAME_LABEL = "岗位名"
#: 岗位上那一位「外协人员」的名字（勾了这个岗位的人就是外协：只看发给自己的文件，账号服务 `server/outsource.py` 派生）
ROLE_OUTSOURCER = "外协人员"
ROLE_FEATURES_TITLE = "「{name}」能用的功能"
ROLE_ALL = "全部"
ROLE_SAVED = "已保存岗位「{name}」。"
ROLE_CREATED = "已新建岗位「{name}」。"
ROLE_DELETED = "已删除岗位「{name}」。"
ROLE_HAS_MEMBERS = "「{name}」上还有 {n} 个人，没有删。"
ROLE_NAME_EMPTY = "岗位名是空的。"
ROLE_NAME_TAKEN = "已经有一个叫「{name}」的岗位。"
ROLE_NONE_SELECTED = "没有选中岗位。"
ROLE_NOTE = "共 {n} 个岗位。"
#: 岗位名最长几个字（账号服务同一个数）
ROLE_NAME_MAX = 32
FOLDER_FILTERS = (("all", "全部文件夹"), ("unknown", "认不出和谁相关的"))
SCOPE_ALL_CHOICE = "全部文件夹"
SCOPE_SOME_CHOICE = "只看和这些人相关的"
SCOPE_TITLE = "{name}能看到的文件夹"
ASSIGN_TITLE = "相关的人"
NOT_ADMIN = "这个账号不是本厂管理员。"
ADMIN_ALL_SCOPE = "管理员恒看全部文件夹。"
#: 「等级」那一格能改成的两档（管理员账号由明之言发，2026-11-26；同新建账号那两档）
MEMBERSHIP_CHOICES = (("basic", "普通"), ("pro", "高级"))
#: 「重置密码」（2026-11-26）：键名、问的那一句（问题 + 对象名，铁律 12）、结果、管理员那几行、老账号服务
RESET_BTN = "重置密码"
RESET_ASK = "把{name}的密码重置成初始密码？"
RESETTING = "正在重置密码…"
RESET_SAID = "已把{name}的密码重置成 {password}。"
RESET_ADMIN = "管理员的密码不能在这里重置。"
RESET_NOT_SUPPORTED = "账号服务还没有重置密码这一项。"
NO_PERSON_SELECTED = "没有选中人。"


def is_admin() -> bool:
    """用公司账号登录的管理员（单机模式没有公司账号服务可分配，不算）。判不出来就当不是。"""
    try:
        from bll.auth.service import current_identity

        ident = current_identity()
        return ident.via == "cloud" and ident.authenticated and str(ident.membership) == "admin"
    except Exception:  # noqa: BLE001 - 判不出来就不摆
        return False


def member_columns() -> tuple[str, ...]:
    return ("账号", "姓名", "等级", "岗位", "能看到的文件夹", *(zh for _k, zh in VIEW_COLUMNS),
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
    role: tuple | None = None         # (岗位 id, 岗位名)；None = 没岗位（不限）
    features: tuple | None = None     # 这个岗位能用的功能键（账号服务交回的，只做显示）；None = 不限
    membership: str = ""              # 等级的码（basic / pro / admin，2026-11-26 起能在 basic / pro 之间改）

    @property
    def key(self) -> str:
        return f"u:{self.username}"

    @property
    def role_id(self) -> int | None:
        return None if self.role is None else int(self.role[0])

    def payload(self) -> dict:
        """整份发出去的样子（比对改没改用）。"""
        return {"caps": sorted(self.caps), "limits": sorted(self.limits),
                "scope": None if self.scope is None else list(self.scope),
                "role": self.role_id, "membership": self.membership}

    @property
    def display(self) -> str:
        """摆出来的名字：姓名（账号），没有姓名摆账号。"""
        return f"{self.name}（{self.username}）" if self.name else self.username


@dataclass
class Role:
    id: int
    name: str
    features: tuple                   # 存着的那一串（`*` / `页.*` / 具体键）
    members: tuple = ()               # 这个岗位上的账号
    builtin: bool = False             # 账号服务种的缺省岗位（只做显示，照样能改能删）
    outsourcer: bool = False          # 这个岗位是外协人员（2026-11-02 外协：只看发给自己的文件）

    def granted(self) -> set:
        """展开成目录里的具体键（勾选框照它勾）。"""
        return _features.expand(self.features)

    def is_all(self) -> bool:
        return _features.is_all(self.features)


def _role_of(r) -> Role | None:
    if not isinstance(r, dict) or r.get("id") is None:
        return None
    try:
        rid = int(r.get("id"))
    except (TypeError, ValueError):
        return None
    return Role(id=rid, name=str(r.get("name") or ""),
                features=tuple(str(x) for x in (r.get("features") or []) if _features.valid_key(x)),
                members=tuple(str(x) for x in (r.get("members") or [])),
                builtin=bool(r.get("builtin")), outsourcer=bool(r.get("outsourcer")))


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
        role=_member_role(m.get("role")),
        features=None if m.get("features") is None else tuple(str(x) for x in (m.get("features") or [])),
        membership=str(m.get("membership") or ""),
    )


def _member_role(r) -> tuple | None:
    if not isinstance(r, dict) or r.get("id") is None:
        return None
    try:
        return (int(r.get("id")), str(r.get("name") or ""))
    except (TypeError, ValueError):
        return None


def _get(path: str, *, transport, timeout_s: float, base_url) -> tuple[dict | None, str]:
    """GET 一次账号服务，回 (JSON, 没成时那一句)。"""
    base, session, why = caps_admin._session(base_url)
    if why:
        return None, why
    try:
        with httpx.Client(trust_env=False, timeout=timeout_s, transport=transport) as client:
            resp = client.get(base + path, headers={"X-Token": session})
    except httpx.HTTPError:
        return None, "连不上账号服务。"
    if resp.status_code == 404:
        return None, "账号服务还没有权限管理这一项。"
    if resp.status_code != 200:
        return None, caps_admin._failed(resp)
    try:
        data = resp.json()
    except ValueError:
        return None, "账号服务回的不是能读的内容。"
    return (data if isinstance(data, dict) else {}), ""


def _send(method: str, path: str, body: dict | None, *, transport, timeout_s: float,
          base_url) -> tuple[dict | None, str]:
    """POST / PUT / DELETE 一次账号服务，回 (JSON, 没成时那一句)。"""
    base, session, why = caps_admin._session(base_url)
    if why:
        return None, why
    try:
        with httpx.Client(trust_env=False, timeout=timeout_s, transport=transport) as client:
            resp = client.request(method, base + path, headers={"X-Token": session}, json=body)
    except httpx.HTTPError:
        return None, "连不上账号服务。"
    if resp.status_code == 404 and method == "POST" and path == _ROLES_PATH:
        return None, "账号服务还没有岗位这一项。"
    if resp.status_code != 200:
        return None, caps_admin._failed(resp)
    try:
        data = resp.json()
    except ValueError:
        return None, "账号服务回的不是能读的内容。"
    return (data if isinstance(data, dict) else {}), ""


def list_members(*, transport: httpx.BaseTransport | None = None, timeout_s: float = 8.0,
                 base_url: str | None = None) -> tuple[list[Member] | None, str]:
    """本公司的人与他们的全部权限。失败返回 (None, 那一句)。"""
    data, why = _get(_MEMBERS_PATH, transport=transport, timeout_s=timeout_s, base_url=base_url)
    if data is None:
        return None, why
    members = data.get("members") or []
    return [_member_of(m) for m in members if isinstance(m, dict) and m.get("username")], ""


def list_roles(*, transport: httpx.BaseTransport | None = None, timeout_s: float = 8.0,
               base_url: str | None = None) -> tuple[list[Role] | None, str]:
    """本公司的岗位（照账号服务的先后：缺省四个在前、之后按建的先后）。失败返回 (None, 那一句)。"""
    data, why = _get(_ROLES_PATH, transport=transport, timeout_s=timeout_s, base_url=base_url)
    if data is None:
        return None, why
    out = []
    for r in data.get("roles") or []:
        role = _role_of(r)
        if role is not None:
            out.append(role)
    return out, ""


def create_role(name: str, features, *, outsourcer: bool = False, transport: httpx.BaseTransport | None = None,
                timeout_s: float = 8.0, base_url: str | None = None) -> tuple[Role | None, str]:
    """新建一个岗位。返回 (岗位, 没成时那一句)。"""
    name = str(name or "").strip()
    if not name:
        return None, ROLE_NAME_EMPTY
    body = {"name": name[:ROLE_NAME_MAX], "features": _clean_features(features), "outsourcer": bool(outsourcer)}
    data, why = _send("POST", _ROLES_PATH, body, transport=transport, timeout_s=timeout_s, base_url=base_url)
    if data is None:
        return None, why
    role = _role_of(data.get("role"))
    return (role, "") if role is not None else (None, "账号服务回的不是能读的内容。")


def update_role(role_id: int, *, name=UNCHANGED, features=UNCHANGED, outsourcer=UNCHANGED,
                transport: httpx.BaseTransport | None = None, timeout_s: float = 8.0,
                base_url: str | None = None) -> tuple[Role | None, str]:
    """改一个岗位的名字 / 能用的功能 / 是不是外协（没给的那一格服务器原样不动）。返回 (岗位, 没成时那一句)。"""
    body: dict = {}
    if name is not UNCHANGED:
        text = str(name or "").strip()
        if not text:
            return None, ROLE_NAME_EMPTY
        body["name"] = text[:ROLE_NAME_MAX]
    if features is not UNCHANGED:
        body["features"] = _clean_features(features)
    if outsourcer is not UNCHANGED:
        body["outsourcer"] = bool(outsourcer)
    if not body:
        return None, NO_CHANGE
    data, why = _send("PUT", f"{_ROLES_PATH}/{int(role_id)}", body, transport=transport, timeout_s=timeout_s,
                      base_url=base_url)
    if data is None:
        return None, why
    role = _role_of(data.get("role"))
    return (role, "") if role is not None else (None, "账号服务回的不是能读的内容。")


def delete_role(role_id: int, *, transport: httpx.BaseTransport | None = None, timeout_s: float = 8.0,
                base_url: str | None = None) -> tuple[bool, str]:
    """删一个岗位（上面还有人的账号服务拒绝、照它那一句说）。"""
    data, why = _send("DELETE", f"{_ROLES_PATH}/{int(role_id)}", None, transport=transport, timeout_s=timeout_s,
                      base_url=base_url)
    return (data is not None), why


def _clean_features(features) -> list[str]:
    """交给账号服务的那一串：只留写得对的键、去重、照原先后（`*` 单独一条）。"""
    out: list[str] = []
    for x in features or ():
        key = str(x or "").strip()
        if _features.valid_key(key) and key not in out:
            out.append(key)
    return out


def assign(username: str, *, caps=UNCHANGED, limits=UNCHANGED, scope=UNCHANGED, role=UNCHANGED,
           membership=UNCHANGED, transport: httpx.BaseTransport | None = None, timeout_s: float = 8.0,
           base_url: str | None = None) -> tuple[bool, str]:
    """给一个人改其中几格（没给的那一格服务器原样不动）。返回 (成了没有, 没成时那一句)。
    `role` = 岗位 id，None = 没岗位；`membership` = basic / pro（别的值不发，账号服务也拒）。"""
    body: dict = {"username": username}
    if caps is not UNCHANGED:
        body["caps"] = [c for c in CAPS if c in set(caps or ())]
        # 告诉账号服务这一版认得哪几项：它不认得的（老客户端没摆出来的）照原样留着、认得的没勾就是收回（2026-12-03）
        body["caps_known"] = list(CAPS)
    if limits is not UNCHANGED:
        body["limits"] = list(dict.fromkeys(str(x) for x in (limits or ())))
    if scope is not UNCHANGED:
        body["scope"] = None if scope is None else folder_people.clean_keys(scope)
    if role is not UNCHANGED:
        body["role"] = None if role is None else int(role)
    if membership is not UNCHANGED:
        if membership not in dict(MEMBERSHIP_CHOICES):
            return False, f"{username}：等级只能是普通或高级。"
        body["membership"] = str(membership)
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
    """改过的那几个人与改了哪几格：[(账号, {caps / limits / scope / role 里改了的那几格})]。admin 不算。"""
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


def reset_password(m: Member, *, transport: httpx.BaseTransport | None = None, timeout_s: float = 8.0,
                   base_url: str | None = None) -> tuple[bool, str]:
    """把这个人的密码重置成统一的初始密码。返回 (成了没有, 那一句)。管理员那几行不发请求。"""
    if m.fixed:
        return False, RESET_ADMIN
    base, session, why = caps_admin._session(base_url)
    if why:
        return False, why
    try:
        with httpx.Client(trust_env=False, timeout=timeout_s, transport=transport) as client:
            resp = client.post(base + _RESET_PATH, headers={"X-Token": session}, json={"username": m.username})
    except httpx.HTTPError:
        return False, "连不上账号服务。"
    if resp.status_code in (404, 405) and caps_admin._detail(resp) in ("", "Not Found", "Method Not Allowed"):
        return False, RESET_NOT_SUPPORTED          # 还没升级的账号服务：FastAPI 自己的 404 / 405
    if resp.status_code != 200:
        return False, f"{m.display}：{caps_admin._failed(resp)}"
    try:
        pw = str((resp.json() or {}).get("password") or "")
    except (ValueError, AttributeError):
        pw = ""
    return True, RESET_SAID.format(name=m.display, password=pw or "未提供")


def membership_text(m: Member) -> str:
    """「等级」那一格的字：码对得上就照两档的名字写，不然照账号服务给的叫法。"""
    return dict(MEMBERSHIP_CHOICES).get(m.membership, m.membership_label)


def set_membership(m: Member, code: str) -> None:
    """改一个人的等级（只改手上这一份，存的时候再发）。管理员那几行、认不得的码不改。"""
    if m.fixed or code not in dict(MEMBERSHIP_CHOICES):
        return
    m.membership = code
    m.membership_label = dict(MEMBERSHIP_CHOICES)[code]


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


def role_text(m: Member) -> str:
    """「岗位」那一格：岗位名；管理员那几行写「全部」（恒不限，同「能看到的文件夹」那一格），没岗位的写「没有岗位」。"""
    if m.fixed:
        return SCOPE_ALL
    return m.role[1] if m.role else ROLE_NONE


def shop_people(members, roles=()) -> list[dict]:
    """「车间」那一段摆哪几个本公司账号（2026-12-09）：外协人员不摆（外协账号用不了车间，`bll/shop/access.viewer`）；
    管理员恒是排单的人（`admin`）。一人一个 dict：username、name、admin、post（岗位那一格的字，同人员那一段）。
    交给 `bll/shop/service.crew_rows` 和车间名单合在一起。"""
    outsourcer = {int(r.id) for r in roles or () if getattr(r, "outsourcer", False)}
    out = []
    for m in members or ():
        if not getattr(m, "username", ""):
            continue
        if m.role_id is not None and m.role_id in outsourcer:
            continue
        out.append({"username": m.username, "name": m.name, "admin": bool(m.fixed), "post": role_text(m)})
    return out


def set_role(m: Member, role: Role | None) -> None:
    """改一个人的岗位（只改手上这一份，存的时候再发）。管理员那几行不改。"""
    if m.fixed:
        return
    m.role = None if role is None else (int(role.id), str(role.name))
    m.features = None if role is None else tuple(role.features)


def role_choices(roles: list[Role]) -> list[tuple[int | None, str]]:
    """人员那一段「岗位」下拉的选项：(岗位 id, 名字)，第一条是「没有岗位」。"""
    return [(None, ROLE_NONE)] + [(r.id, r.name) for r in roles]


def role_features_text(r: Role) -> str:
    """岗位表「能用的功能」那一格：全部 / 几页的名字（整页的写页名，只勾了几样的写「页（N 项）」）。"""
    if r.is_all():
        return ROLE_ALL
    got = r.granted()
    bits = []
    for page in _features.PAGES:
        if page.key not in got or page.key in _features.ALWAYS:
            continue
        subs = [k for k in page.sub_keys if k in got]
        if page.subs and len(subs) < len(page.sub_keys):
            bits.append(f"{page.label}（{len(subs)} 项）")
        else:
            bits.append(page.label)
    return "、".join(bits)


def role_changed(before: Role, name: str, keys, outsourcer: bool | None = None) -> dict:
    """岗位编辑那一段改了哪几格：{name / features / outsourcer 里改了的}（发 `update_role` 用）。
    `outsourcer` 不给 = 那一格没动。"""
    diff: dict = {}
    text = str(name or "").strip()
    if text and text != before.name:
        diff["name"] = text
    want = _features.compact(keys)
    if set(_features.expand(want)) != set(before.granted()):
        diff["features"] = want
    if outsourcer is not None and bool(outsourcer) != bool(before.outsourcer):
        diff["outsourcer"] = bool(outsourcer)
    return diff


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


def roles_note(n: int) -> str:
    return ROLE_NOTE.format(n=n)


# ---------------------------------------------------------------- 文件夹那一半

def folder_rows(conn) -> dict:
    """文件夹那一段的每一行与更改记录里出现过的人：{"rows": [{id, order_no, customer, project_name, auto, manual}], "seen": [...]}。
    交回 dict（不是三格元组）：电脑版 `upload_tasks` 把恰好三格的元组当成（结果, 那一句, 标志）拆开。"""
    from bll.auth import limits

    # 别人不公开的文件夹（2026-12-08，`order_private.py`）管理员也看不到——这一页一样不列
    where = limits.orders_where()
    rows = [dict(r) for r in conn.execute(
        "SELECT id, order_no, customer, project_name FROM orders"
        + (f" WHERE {where}" if where else "") + " ORDER BY updated_at DESC, id DESC")]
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
