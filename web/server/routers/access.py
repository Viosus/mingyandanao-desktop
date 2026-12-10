"""侧栏「权限管理」那一页（2026-11-02 网页版，对齐电脑版 activity/access_activity.py，手册十七章）。

一页管本厂每个人的全部权限，外加每个订单文件夹和谁相关。判据、字、请求全在 bll 一份：
- 人员那一半：账号服务的 `GET /api/auth/access/members` 与 `POST /api/auth/access`（`bll/auth/access_admin`，只认 admin、
  只管这次登录连着的那家）；那六格勾选框的口径（`switches_of` / `set_switch`）、「能看到的文件夹」那一格的写法（`scope_text`）、
  能挑的人（`roster`）都在那里；
- 文件夹那一半：公司库里的数据（`access_admin.folder_rows` / `bll/store/folder_people.set_manual`）。

只给用公司账号登录的管理员（`access_admin.is_admin`，电脑版同一份）：别人进来一律 403 照实说一句。侧栏那一项也只对他们摆
（`routers/shell.py` 的 `admin`）。

保存：浏览器交回自己读进来那一刻的样子（`before`）与改完的样子（`after`），**只把这个人在页上真改了的那几格**套到账号服务此刻的
那一份上再比（`access_admin.changes`）——别的管理员同时改过的格子不会被这边读进来的旧值冲掉，账号服务认得、我们不认得的限制原样留着。
被改的人重新登录网页版（或电脑版重启 / 点「刷新配置」、手机重新打开 App）才生效。

岗位（2026-11-02，第三段「岗位」+ 人员那一段的「岗位」一列）：岗位表、人员下拉的选项、功能目录（`bll/auth/features.PAGES`，画勾选树用）、
恒勾着的那几页都在 `GET /api/access` 里；`POST /api/access/roles`（新建）、`PUT /api/access/roles/{id}`（只发改了的那几格，
`access_admin.role_changed`）、`DELETE /api/access/roles/{id}`（浏览器先问过一句；上面还有人账号服务拒绝、照它说）；给人改岗位照旧走
`POST /api/access/save` 的 `role`（`changes` 会比它）。字全是 `access_admin.ROLE_*`，判据与请求全在 bll。

新建账号（2026-11-02，人员那一段「新建账号」）：`POST /api/access/register` 转给账号服务（`bll/auth/outsource_admin.register_account`），
小窗上的字在 `GET /api/access` 的 `register` 里（同电脑版那一扇的 `outsource_admin.REGISTER_*`）。

等级与重置密码（2026-11-26，电脑版 activity/access_activity 同一份 `access_admin`）：
- 「等级」那一格：不是管理员、等级是普通 / 高级的人是下拉（`access_admin.MEMBERSHIP_CHOICES`），改了同别的格走 `POST /api/access/save`
  的 `membership`（`changes` 会比它；管理员账号由明之言发，账号服务也拒「改成管理员」）；
- 「重置密码」：`POST /api/access/reset-password` `{username, confirm}`——不带 `confirm` 先交回那一问（`access_admin.RESET_ASK`，
  问题 + 对象名），带了才转给账号服务（`access_admin.reset_password`：重置成统一的初始密码、那个人所有会话下线）；
  管理员那几行不发请求、照 `RESET_ADMIN` 说。

车间（2026-12-09，电脑版 activity/access_activity 第四段同一份，用户：「现在的车间功能没有进入到权限管理系统里供管理员发放」）：
`GET /api/access` 多 `shop`（公司库里的车间名单合上本公司账号，`bll/shop/service.crew_board` + `access_admin.shop_people`：外协不摆、
管理员恒是排单的人）、`shop_columns`、`shop_texts`、`shop_note`；表没建 / 库断了 `shop` 是 null、`shop_note` 是那一句原因。
`POST /api/access/shop` `{changes: [{username, name, role, steps, active}]}`（没改的那一格 null）逐个存（`service.save_crew`，
谁是排单的人只有管理员能改，判据在 `bll/shop/access.set_member`），结果一人一句写进 `shop_note`。
"""

from __future__ import annotations

from dataclasses import replace

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from web.server.db import bad_request, forbidden, open_conn
from web.server.deps import WRITABLE, WebUser, current_user

router = APIRouter()

#: 文件夹那一段一次最多指定几个
MAX_FOLDERS = 2000


def _require_admin() -> None:
    from bll.auth import access_admin

    if not access_admin.is_admin():
        raise forbidden(access_admin.NOT_ADMIN)


def _glass_args(request: Request) -> dict:
    """access_admin 用这个进程连账号服务的那个口（本机 8630）；测试里是假账号服务。"""
    glass = request.app.state.brain.glass
    return {"transport": getattr(glass, "_transport", None), "base_url": glass.base_url}


def _texts() -> dict:
    from bll.auth import access_admin

    return {
        "scope_all": access_admin.SCOPE_ALL, "scope_self": access_admin.SCOPE_SELF, "scope_some": access_admin.SCOPE_SOME,
        "all_choice": access_admin.SCOPE_ALL_CHOICE, "some_choice": access_admin.SCOPE_SOME_CHOICE,
        "scope_title": access_admin.SCOPE_TITLE, "assign_title": access_admin.ASSIGN_TITLE,
        "admin_all": access_admin.ADMIN_ALL_SCOPE, "no_change": access_admin.NO_CHANGE,
        # 岗位那一段的字（2026-11-02，电脑版 access_activity 同一份常量）
        "role_none": access_admin.ROLE_NONE, "role_new": access_admin.ROLE_NEW, "role_delete": access_admin.ROLE_DELETE,
        "role_save": access_admin.ROLE_SAVE, "role_name": access_admin.ROLE_NAME_LABEL,
        "role_features_title": access_admin.ROLE_FEATURES_TITLE, "role_all": access_admin.ROLE_ALL,
        "role_none_selected": access_admin.ROLE_NONE_SELECTED, "role_name_max": access_admin.ROLE_NAME_MAX,
        "role_outsourcer": access_admin.ROLE_OUTSOURCER,
        # 等级下拉与重置密码（2026-11-26）
        "reset": access_admin.RESET_BTN, "resetting": access_admin.RESETTING,
        "no_person": access_admin.NO_PERSON_SELECTED,
    }


def _register_texts() -> dict:
    """「新建账号」小窗上的字（2026-11-02，电脑版 ui/widgets/register_account_dialog.py 同一份 `outsource_admin` 常量）。"""
    from bll.auth import outsource_admin

    return {"title": outsource_admin.REGISTER_TITLE, "ok": outsource_admin.REGISTER_OK,
            "busy": outsource_admin.REGISTERING,
            "fields": {k: zh for k, zh in outsource_admin.REGISTER_FIELDS},
            "memberships": [{"key": k, "label": zh} for k, zh in outsource_admin.REGISTER_MEMBERSHIPS]}


def _member_view(m, people, members) -> dict:
    from bll.auth import access_admin

    return {"username": m.username, "name": m.name, "membership_label": access_admin.membership_text(m), "fixed": m.fixed,
            # 等级的码（2026-11-26）：普通 / 高级的人在页上是下拉（`editable_membership`），管理员与认不得的码只摆名字
            "membership": m.membership,
            "editable_membership": (not m.fixed) and m.membership in dict(access_admin.MEMBERSHIP_CHOICES),
            "key": m.key, "scope": None if m.scope is None else list(m.scope),
            "scope_text": access_admin.scope_text(m, people, members),
            "switches": access_admin.switches_of(m),
            # 岗位（2026-11-02）：id（null = 没岗位）与那一格的字（管理员写「全部」，同「能看到的文件夹」那一格）
            "role": m.role_id, "role_text": access_admin.role_text(m)}


def _role_view(r) -> dict:
    """岗位表的一行：名字、能用的功能（存着的那一串、展开的具体键、那一格的字）、上面有几个人。"""
    from bll.auth import access_admin

    return {"id": int(r.id), "name": r.name, "features": list(r.features), "granted": sorted(r.granted()),
            "all": bool(r.is_all()), "text": access_admin.role_features_text(r),
            "members": list(r.members), "count": len(r.members), "builtin": bool(r.builtin),
            # 这个岗位是不是外协人员（2026-11-05，同电脑版编辑区那一格「外协人员」）
            "outsourcer": bool(r.outsourcer)}


def _catalog() -> list[dict]:
    """功能目录（`bll/auth/features.PAGES`）：浏览器照它画勾选树，一页一个父勾、下面是子功能；`always` 里的那一页恒勾着、灰着。"""
    from bll.auth import features

    return [{"key": p.key, "label": p.label, "subs": [{"key": k, "label": zh} for k, zh in p.subs]} for p in features.PAGES]


def _roles(request: Request) -> tuple[list | None, str]:
    from bll.auth import access_admin

    return access_admin.list_roles(**_glass_args(request))


def _folder_view(r: dict, people, members) -> dict:
    from bll.auth import access_admin
    from bll.store.order_ops import order_no_text

    return {"id": int(r["id"]), "order_no": order_no_text(r), "customer": str(r.get("customer") or ""),
            "project_name": str(r.get("project_name") or ""),
            "auto_text": "、".join(access_admin.labels(r.get("auto"), people, members)),
            "manual_text": "、".join(access_admin.labels(r.get("manual"), people, members)),
            "manual": list(r.get("manual") or ()), "unknown": access_admin.unknown_folder(r)}


def _folders() -> tuple[dict | None, str]:
    """(文件夹那一段, 读不出来时那一句)。连不上公司库只让这一半空着，人员那一半照摆。"""
    from bll.auth import access_admin
    from bll.errtext import said
    from bll.store import db

    try:
        conn = db.connect()
    except OSError as exc:
        return None, said(exc)
    try:
        return access_admin.folder_rows(conn), ""
    finally:
        conn.close()


def _shop(members, roles) -> tuple[dict | None, str]:
    """(车间那一段, 读不出来时那一句)：公司库里的车间名单合上本公司账号（外协不摆，管理员恒是排单的人）。"""
    from bll.auth import access_admin
    from bll.errtext import said
    from bll.shop import service, store
    from bll.store import db

    try:
        conn = db.connect()
    except OSError as exc:
        return None, said(exc)
    try:
        return service.crew_board(conn, access_admin.shop_people(members or [], roles or [])), ""
    except store.ShopUnavailable as exc:
        return None, said(exc)
    finally:
        conn.close()


def _shop_texts() -> dict:
    from bll.shop import text as shop_text

    return {"steps": shop_text.CREW_STEPS_CAPTION, "save": shop_text.CREW_SAVE, "same": shop_text.CREW_SAME}


def _shop_columns() -> list[str]:
    from bll.shop import text as shop_text

    return [shop_text.CREW_COL_USER, shop_text.CREW_COL_NAME, shop_text.CREW_COL_POST,
            shop_text.CREW_COL_PLANNER, shop_text.CREW_COL_STOPPED]


def _state(request: Request, *, people_said: str = "", folders_said: str = "", roles_said: str = "",
           shop_said: str = "") -> dict:
    from bll.auth import access_admin, features
    from bll.shop import service

    members, why = access_admin.list_members(**_glass_args(request))
    roles, roles_why = _roles(request)
    data, folders_why = _folders()
    shop, shop_why = _shop(members, roles)
    rows = (data or {}).get("rows") or []
    seen = (data or {}).get("seen") or []
    listed = members or []
    people = access_admin.roster(listed, seen)
    if members is None:
        people_note = people_said or why
    elif not members:
        people_note = people_said or access_admin.NO_MEMBERS
    else:
        people_note = people_said or access_admin.members_note(len(members), len(people))
    if data is None:
        folder_note = folders_said or folders_why
    elif rows:
        folder_note = folders_said or access_admin.folders_note(len(rows), sum(1 for r in rows if access_admin.unknown_folder(r)))
    else:
        folder_note = folders_said
    role_note = roles_said or (roles_why if roles is None else access_admin.roles_note(len(roles)))
    return {
        "segments": [{"key": k, "label": zh} for k, zh in access_admin.SEGMENTS],
        "filters": [{"key": k, "label": zh} for k, zh in access_admin.FOLDER_FILTERS],
        "member_columns": list(access_admin.member_columns()),
        "switch_keys": [k for k, _zh in access_admin.switch_columns()],
        "folder_columns": list(access_admin.folder_columns()),
        "texts": _texts(),
        "members": None if members is None else [_member_view(m, people, listed) for m in listed],
        "people": [{"key": p.key, "label": p.label} for p in people],
        "people_note": people_note,
        "folders": None if data is None else [_folder_view(r, people, listed) for r in rows],
        "folder_note": folder_note,
        # 岗位那一段（2026-11-02）：岗位表、人员那一段「岗位」下拉的选项、功能目录（画勾选树）、恒勾着的那几页
        "roles": None if roles is None else [_role_view(r) for r in roles],
        "role_columns": list(access_admin.ROLE_COLUMNS),
        "role_choices": [{"id": rid, "label": label} for rid, label in access_admin.role_choices(roles or [])],
        "catalog": _catalog(),
        "always": sorted(features.ALWAYS),
        "role_note": role_note,
        # 「新建账号」小窗（2026-11-02）：窗题、那颗键、几格的名字、等级的两个选项（岗位下拉用上面的 role_choices）
        "register": _register_texts(),
        # 人员那一段「等级」下拉的两个选项（2026-11-26，`access_admin.MEMBERSHIP_CHOICES`）
        "memberships": [{"key": k, "label": zh} for k, zh in access_admin.MEMBERSHIP_CHOICES],
        # 车间那一段（2026-12-09）：名单的每一行（username / name / role / steps / active / listed / admin / post）与能挑的工序
        "shop": shop,
        "shop_columns": _shop_columns(),
        "shop_texts": _shop_texts(),
        "shop_note": shop_said or (shop_why if shop is None else service.crew_note(shop.get("rows") or [])),
    }


@router.get("/access")
def access_state(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """进门 / 「刷新」：本公司的人与他们的全部权限、能挑的人、每个订单文件夹和谁相关。"""
    _require_admin()
    return _state(request)


class MemberEdit(BaseModel):
    username: str = ""
    switches: dict[str, bool] = Field(default_factory=dict)
    scope: list[str] | None = None
    #: 岗位 id（2026-11-02）；null = 没岗位
    role: int | None = None
    #: 等级的码（2026-11-26）：basic / pro；空 = 老页面没发这一格（不动）
    membership: str = ""


class SaveBody(BaseModel):
    before: list[MemberEdit] = Field(default_factory=list)
    after: list[MemberEdit] = Field(default_factory=list)


@router.post("/access/save")
def access_save(body: SaveBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「保存」：只发改过的那几个人、改过的那几格；一个人没存成不拦其余的人（同电脑版 `save_many`）。存完再读一遍。
    岗位那一格（2026-11-02）同别的格：页上改过才发；改成的那个岗位此刻已经没了就不动它。"""
    from bll.auth import access_admin

    _require_admin()
    args = _glass_args(request)
    fresh, why = access_admin.list_members(**args)
    if fresh is None:
        return _state(request, people_said=why)
    roles, _roles_why = _roles(request)
    by_role = {int(r.id): r for r in roles or []}
    loaded = {e.username: e for e in body.before}
    now = {m.username: m for m in fresh}
    after = []
    for edit in body.after:
        base, was = now.get(edit.username), loaded.get(edit.username)
        if base is None or was is None or base.fixed:
            continue
        m = replace(base)
        for key, on in edit.switches.items():
            if bool(was.switches.get(key)) != bool(on):
                access_admin.set_switch(m, key, bool(on))
        if (was.scope is None) != (edit.scope is None) or list(was.scope or ()) != list(edit.scope or ()):
            m.scope = None if edit.scope is None else tuple(edit.scope)
        if was.role != edit.role and (edit.role is None or edit.role in by_role):
            access_admin.set_role(m, None if edit.role is None else by_role[edit.role])
        if edit.membership and was.membership != edit.membership:
            access_admin.set_membership(m, edit.membership)       # 只在普通 / 高级之间改，别的码不动
        after.append(m)
    said = access_admin.save_many(access_admin.changes(fresh, after), **args)
    return _state(request, people_said=said)


# ---------------------------------------------------------------- 新建账号（2026-11-02）

class RegisterBody(BaseModel):
    username: str = ""
    name: str = ""
    #: basic（普通）/ pro（高级）；别的账号服务拒绝、照它那一句说
    membership: str = "basic"
    #: 顺手分的岗位 id；null = 没有岗位
    role_id: int | None = None
    #: 空着 = 账号服务生成
    password: str = ""


@router.post("/access/register")
def access_register(body: RegisterBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「新建账号」：本厂管理员帮新员工（或外协人员）在账号服务里建账号（`outsource_admin.register_account`，只认 admin、
    建进这次登录连着的那家）。成了回那一句（带初始密码，只回这一次）与重读的整页（人员那一段的结果行就是那一句）；
    没成回原因、`state` 为 null——浏览器把原因写在小窗里、小窗不关，页上手里改着的一格都不动。"""
    from bll.auth import outsource_admin

    _require_admin()
    ok, said, password = outsource_admin.register_account(body.username, body.name, body.membership, body.role_id,
                                                          body.password, **_glass_args(request))
    return {"ok": ok, "said": said, "password": password,
            "state": _state(request, people_said=said) if ok else None}


# ---------------------------------------------------------------- 重置密码（2026-11-26）

class ResetBody(BaseModel):
    username: str = ""
    #: 浏览器问过那一句了没有；没问过先交回那一问
    confirm: bool = False


@router.post("/access/reset-password")
def access_reset_password(body: ResetBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「重置密码」：把本公司一个人的密码重置成统一的初始密码（`access_admin.reset_password`）。
    不带 `confirm` → `{"ask": 那一问}`；带了 → `{"ok", "said"}`（结果行就是那一句）。管理员那几行、名单上没有的人不发请求。"""
    from bll.auth import access_admin

    _require_admin()
    args = _glass_args(request)
    members, why = access_admin.list_members(**args)
    if members is None:
        raise bad_request(why)
    m = next((x for x in members if x.username == str(body.username or "").strip()), None)
    if m is None:
        raise bad_request(access_admin.NO_PERSON_SELECTED)
    if m.fixed:
        raise bad_request(access_admin.RESET_ADMIN)
    if not body.confirm:
        return {"ask": access_admin.RESET_ASK.format(name=m.display), "confirm": access_admin.RESET_BTN}
    ok, said = access_admin.reset_password(m, **args)
    return {"ok": ok, "said": said}


# ---------------------------------------------------------------- 岗位（2026-11-02）

class RoleBody(BaseModel):
    name: str = ""
    #: 勾选树上勾着的具体键（`bll/auth/features` 目录里的键；存进岗位时按 `compact` 收成 `*` / `页.*` / 具体键）
    keys: list[str] = Field(default_factory=list)
    #: 这个岗位是不是外协人员（2026-11-05，同电脑版那一格）；null = 那一格没动（老页面不发它）
    outsourcer: bool | None = None


@router.post("/access/roles")
def role_create(body: RoleBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「新建岗位」：名字 + 勾着的功能（`access_admin.create_role`，账号服务那一句原样说）。"""
    from bll.auth import access_admin, features

    _require_admin()
    role, why = access_admin.create_role(body.name, features.compact(body.keys), outsourcer=bool(body.outsourcer),
                                         **_glass_args(request))
    if role is None:
        return _state(request, roles_said=why)
    return _state(request, roles_said=access_admin.ROLE_CREATED.format(name=role.name))


@router.put("/access/roles/{role_id}")
def role_update(role_id: int, body: RoleBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「保存这个岗位」：只发改了的那几格（名字 / 功能，`access_admin.role_changed`）；一格没改说「没有改动」。"""
    from bll.auth import access_admin

    _require_admin()
    roles, why = _roles(request)
    before = next((r for r in roles or [] if int(r.id) == int(role_id)), None)
    if roles is None:
        return _state(request, roles_said=why)
    if before is None:
        return _state(request, roles_said=access_admin.ROLE_NONE_SELECTED)
    diff = access_admin.role_changed(before, body.name, body.keys, outsourcer=body.outsourcer)
    if not diff:
        return _state(request, roles_said=access_admin.NO_CHANGE)
    role, why = access_admin.update_role(int(role_id), **diff, **_glass_args(request))
    if role is None:
        return _state(request, roles_said=why)
    return _state(request, roles_said=access_admin.ROLE_SAVED.format(name=role.name))


@router.delete("/access/roles/{role_id}")
def role_delete(role_id: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「删除岗位」（浏览器先问过「删除岗位「X」？」）：上面还有人的账号服务拒绝、照它那一句说。"""
    from bll.auth import access_admin

    _require_admin()
    roles, why = _roles(request)
    before = next((r for r in roles or [] if int(r.id) == int(role_id)), None)
    if roles is None:
        return _state(request, roles_said=why)
    if before is None:
        return _state(request, roles_said=access_admin.ROLE_NONE_SELECTED)
    ok, why = access_admin.delete_role(int(role_id), **_glass_args(request))
    return _state(request, roles_said=access_admin.ROLE_DELETED.format(name=before.name) if ok else why)


class AssignBody(BaseModel):
    ids: list[int] = Field(default_factory=list)
    people: list[str] = Field(default_factory=list)


class CrewChange(BaseModel):
    username: str = ""
    #: 没改的那一格是 null
    name: str | None = None
    role: str | None = None
    steps: list[str] | None = None
    active: bool | None = None


class ShopBody(BaseModel):
    changes: list[CrewChange] = Field(default_factory=list)


@router.post("/access/shop", dependencies=[*WRITABLE])
def access_shop(body: ShopBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「车间」那一段的「保存」：改过的那几个人逐个存（`service.save_crew`），结果一人一句写进 `shop_note`，存完整页重读。"""
    from bll.shop import service

    _require_admin()
    changes = [c.model_dump() for c in body.changes if c.username.strip()]
    with open_conn() as conn:
        result = service.save_crew(conn, changes)
    return _state(request, shop_said="\n".join(str(x) for x in result.get("lines") or [] if str(x)))


@router.post("/access/assign")
def access_assign(body: AssignBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「指定相关的人…」：给选中的几个文件夹整份换掉「指定的人」（一个都不勾 = 清掉），每单记一笔更改记录。"""
    from bll.auth import access_admin
    from bll.store import folder_people

    _require_admin()
    ids = sorted({int(i) for i in body.ids})[:MAX_FOLDERS]
    if not ids:
        raise bad_request(access_admin.NO_CHANGE)
    keys = folder_people.clean_keys(body.people)
    members, _why = access_admin.list_members(**_glass_args(request))
    with open_conn() as conn:
        data = access_admin.folder_rows(conn)
        have = {int(r["id"]) for r in data["rows"]}
        ids = [i for i in ids if i in have]
        people = access_admin.roster(members or [], data["seen"])
        names = "、".join(access_admin.labels(keys, people, members or []))
        n = folder_people.set_manual(conn, ids, keys, said_people=names) if ids else 0
    return _state(request, folders_said=access_admin.assigned_said(n))
