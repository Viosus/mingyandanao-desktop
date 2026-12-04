"""车间草稿本：谁看得见哪些任务单、谁能写哪一层——判据只此一处（2026-12-02）。

拍板（问过，别再问）
----
- **排单的人** = 管理员，或「车间名单里被管理员标成排单、没停用、岗位用得了 `shop.plan`」的账号。
  缺省岗位（营运、销售、生产线）都是全部功能，只按岗位管的话升级那天连平板上的工人账号都能排单——所以另要名单里那一格，
  而那一格只有管理员改得了。缺省就是安全的。
- **工人**：只看得见已下发的任务单，而且要「分到他」——这张单指定了只给某几个人时看他在不在里面；没指定时看任务单的
  工艺流程里有没有他的工序（车间名单里记着每个账号是哪几道工序的）。走完流程的、撤回的、ERP 里撤了的，列表里不再有。
- **写**：工人只能在「流程 ∩ 他的工序」那几层勾和写，而且岗位要有 `shop.mark`；排单的人每一层都能写，另有一层「排单」。
- 外协人员、没登录、岗位用不了 `shop` 的：什么都没有。单机模式：本机就是排单的人（只有电脑版，没有平板）。
- **车间的可见性只看排单，不看订单文件夹范围**（`limits.orders_where` 那一套）：这里只露出任务单与对上的图纸页，没有价格、没有别的文件。

这不是安全边界（同 `limits.py` / `features.py`）：电脑版上判过了挡不住懂行的人；网页版服务端与手机桥上跑的是同一份判据，那一处才是真闸。

纯 bll、零 Qt。
"""

from __future__ import annotations

from dataclasses import dataclass

from bll.shop import config as shop_config
from bll.shop import model, store, text

FEATURE_PAGE = "shop"
FEATURE_PLAN = "shop.plan"
FEATURE_MARK = "shop.mark"


@dataclass(frozen=True)
class Viewer:
    """这一次是谁在看车间。`ok` 为假时 `why` 是那一句原因，别的格都不作数。"""

    ok: bool = False
    why: str = ""
    username: str = ""
    name: str = ""
    admin: bool = False
    planner: bool = False
    can_mark: bool = False
    steps: tuple = ()
    listed: bool = False        # 车间名单里有没有他

    def to_dict(self) -> dict:
        return {"enabled": self.ok, "why": self.why, "username": self.username, "name": self.name or self.username,
                "planner": self.planner, "admin": self.admin, "can_mark": self.can_mark, "steps": list(self.steps)}


def _identity(ident=None):
    if ident is not None:
        return ident
    from bll.auth.service import current_identity

    return current_identity()


def _shown_name(ident) -> str:
    try:
        from bll.context import current

        ctx = current()
        if ctx is not None:
            return str(getattr(ctx, "display_name", "") or ident.username)
    except Exception:  # noqa: BLE001 - 没有上下文就照电脑版的取法
        pass
    try:
        from bll.auth.service import shown_name

        return shown_name(ident) or str(ident.username or "")
    except Exception:  # noqa: BLE001
        return str(getattr(ident, "username", "") or "")


def viewer(conn, ident=None, *, hello: bool = False) -> Viewer:
    """这个人在车间里是谁。`hello=True`（他打开了车间）时顺手在车间名单里自登记一行。

    读名单要过库；表没建、库断了时抛 `store.ShopUnavailable`（那一句原因在异常里）。"""
    from bll.auth import features, limits

    ident = _identity(ident)
    if getattr(ident, "via", "") == "standalone":
        who = str(getattr(ident, "username", "") or "本机")
        return Viewer(ok=True, username=who, name=who, admin=True, planner=True, can_mark=True, listed=True)
    if not getattr(ident, "authenticated", False):
        return Viewer(why=text.NO_LOGIN)
    if limits.is_outsourcer(ident):
        return Viewer(why=text.OUTSOURCER)
    if not features.allowed(FEATURE_PAGE, ident):
        return Viewer(why=text.NO_FEATURE)
    username = str(ident.username or "")
    name = _shown_name(ident)
    admin = str(getattr(ident, "membership", "") or "") == "admin"
    member = store.crew_hello(conn, username, name) if hello else store.member(conn, username)
    listed = member is not None
    active = bool(member.active) if member is not None else False
    planner = admin or (listed and active and member.role == store.ROLE_PLANNER
                        and features.allowed(FEATURE_PLAN, ident))
    return Viewer(ok=True, username=username, name=name, admin=admin, planner=planner,
                  can_mark=features.allowed(FEATURE_MARK, ident),
                  steps=tuple(member.steps) if (listed and active) else (), listed=listed)


def routed(v: Viewer, sheet) -> bool:
    """这张任务单分没分到他（不看状态）：指定了只给某几个人时看名单；没指定时看流程里有没有他的工序。"""
    if not v.ok:
        return False
    if v.planner:
        return True
    if sheet.only:
        return v.username in sheet.only
    return bool(set(v.steps) & set(sheet.flow))


def can_view(v: Viewer, sheet) -> bool:
    """他现在看不看得见这张任务单：排单的人全看得见；工人只看分到他、而且已下发的。"""
    if not v.ok:
        return False
    if v.planner:
        return True
    return sheet.state == model.RELEASED and routed(v, sheet)


def can_follow(v: Viewer, sheet) -> bool:
    """他能不能接着问这张任务单「现在怎样了」（只给状态、不给内容）：分到过他的单被撤回 / 走完流程 / ERP 里撤了，
    正开着它的平板要问得到那一句，才知道把它标红。"""
    return v.ok and (v.planner or routed(v, sheet))


def all_layers(sheet, conf: dict | None = None) -> list:
    """这张任务单有哪几层：工艺流程里的每道工序，外加「排单」。"""
    return [str(s) for s in sheet.flow] + [shop_config.planner_layer(conf)]


def layers(v: Viewer, sheet, conf: dict | None = None) -> list:
    """他现在能写这张任务单的哪几层（空 = 只能看）。

    排单的人：待下发与已下发时每一层都能写；工人：已下发、分到他、岗位能勾单时，流程 ∩ 他的工序那几层。"""
    if not v.ok:
        return []
    if v.planner:
        return all_layers(sheet, conf) if sheet.state in (model.DRAFT, model.RELEASED) else []
    if sheet.state != model.RELEASED or not v.can_mark or not routed(v, sheet):
        return []
    mine = set(v.steps)
    return [str(s) for s in sheet.flow if str(s) in mine]


def why_not_writable(v: Viewer, sheet) -> str:
    """一层都写不了时的那一句原因。"""
    if not v.ok:
        return v.why
    if sheet.state != model.RELEASED and not (v.planner and sheet.state == model.DRAFT):
        return text.MARK_STATE.format(why=text.state_why(sheet.state))
    if not v.planner and not v.can_mark:
        return text.MARK_NO_FEATURE
    return text.MARK_NO_LAYER


def visible_sheets(conn, v: Viewer, *, states=None) -> list:
    """他看得见的任务单，照先后。工人恒只有已下发的；排单的人按 `states` 筛（不给 = 全部）。"""
    if not v.ok:
        return []
    if v.planner:
        return store.list_sheets(conn, states=states)
    return [s for s in store.list_sheets(conn, states=[model.RELEASED]) if routed(v, s)]


# ---------------------------------------------------------------- 排单的人做的事（闸在这里）

def need_planner(v: Viewer) -> str:
    """要排单的人才能做的事：能做回空串，不能做回那一句原因。"""
    if not v.ok:
        return v.why
    return "" if v.planner else text.NOT_PLANNER


def set_member(conn, v: Viewer, username: str, *, name=None, role=None, steps=None, active=None,
               known_steps=None) -> tuple:
    """改车间名单里的一行。排单的人能改名字、工序、停用；**谁是排单的人只有管理员能改**。交回 (成没成, 那一句)。"""
    why = need_planner(v)
    if why:
        return False, why
    username = str(username or "").strip()
    if not username or len(username) > 64 or any(ch.isspace() for ch in username):
        return False, text.CREW_BAD_USER
    if role is not None and not v.admin:
        current = store.member(conn, username)
        if (current.role if current is not None else store.ROLE_WORKER) != role:
            return False, text.NOT_ADMIN
        role = None
    if steps is not None and known_steps is not None:
        known = set(known_steps)
        for step in steps:
            if str(step) not in known:
                return False, text.CREW_BAD_STEP.format(step=step)
    member = store.crew_set(conn, username, name=name, role=role, steps=steps, active=active, by=v.username)
    said = []
    if member.role == store.ROLE_PLANNER:
        said.append(text.CREW_PLANNER)
    said.append("、".join(member.steps) if member.steps else text.CREW_NO_STEPS)
    if not member.active:
        said.append(text.CREW_STOPPED)
    return True, text.CREW_SAVED.format(name=member.name or member.username, said="，".join(said))
