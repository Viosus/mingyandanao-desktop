"""AI 收件箱认出客户名之后，对上客户档案、推简写、散户先问、对不上就建档（2026-10-25 用户三条里的第 2、3 条）。

用户原话：「在识别客户名称的时候自动从客户的数据库里找对应，找不到名字就先推测是否是某个客户的简写，不是简写就自动新建客户。」
「散户的名称格式是地区+姓名，遇到这个格式的输入时自动问用户这是不是客户名称。」

判法全在 `bll/store/customer_match.resolve`（程序的，铁律 1）；这里只做两件事：
- **判**（`decide`，零写库，`service.evaluate` 每次都算）：拿这一单「客户名称」那一项**有着落**的几种写法（订单信息、合同需方、
  任务单客户、文件里读到的、人填的），取最长的那一个当这一单的客户名、其余当它的别名，对客户名册认一遍。结果挂在
  `InboxResult.customer_link`，「说明」里说一句（对上了简写、可能是哪几家、还没有档案）；逐字对上的一句不说。
  **散户写法**（`WALKIN`）：那一项若是从文件 / 订单信息读到的（已收到），改成「可推断」、说明写「像是地区 + 姓名的散户写法」
  ——页签上那一行要人点「确认」或「填写」，这就是问人；人确认过（`answers` 里 confirm 且值没变）或人自己填的（人工填写）才往下走。
- **写**（`sync` → `apply`，只在交出结论那一刻、与 `status_sync.sync` 并排）：简写 → 把这个写法记进那一家的别名
  （`customers.aliases_json`）；对不上、不像散户、人确认了的散户 → `customers.create_customer(source="inbox")`，别的写法一起记成别名。
  每一笔记 `change_log`（`customer_alias` / `create_customer`）。幂等：同名档案已有就不再建、别名已有就不再加。
  写完 `evidence.forget_customer_names()`，下一次算这一单时按新档案认。

**不做的**：不改 `orders.customer`（人建单时敲的字照旧）；可能是哪几家（`AMBIGUOUS`）一个都不替人挑——人在页签上「填写」
全称，下一次就逐字对上了；像测试单的名字（`JUNK`）不建档、不说。
纯 bll、零 Qt。
"""

from __future__ import annotations

import dataclasses
import logging
from dataclasses import dataclass, field

from bll.inbox.checklist import CONFIRMED, INFERRED, MANUAL, RECEIVED, SETTLED
from bll.store import customer_match as cm

_log = logging.getLogger(__name__)

CUSTOMER_KEY = "customer"
#: 自动建的档案的来源码（`customers.SOURCE_ZH` 翻成「AI收件箱」）
SOURCE = "inbox"
#: 更改记录的动作（`bll/store/changelog.ACTION_ZH` 里有中文）
ACTION_ALIAS = "customer_alias"
ACTION_CREATE = "create_customer"


@dataclass
class Link:
    """这一单的客户名对客户档案的结果。"""

    name: str = ""                     # 这一单的客户名（有着落的写法里最长的那个）；空 = 这一单还没有客户名
    kind: str = ""                     # customer_match 的几种：exact / abbrev / ambiguous / walkin / new / junk
    customer: str = ""                 # 对上的那一家（标准名）
    candidates: list = field(default_factory=list)
    aliases: list = field(default_factory=list)       # 这一单里别的写法（对上 / 建档时一起记成别名）
    why: str = ""                      # 散户 / 测试名的说法
    confirmed: bool = False            # 散户写法人已经确认是客户名
    said: str = ""                     # 「说明」里那一句（空 = 不说）
    done: str = ""                     # `apply` 写了什么（空 = 没写）

    @property
    def actionable(self) -> bool:
        """这一刻该不该写库：简写要记别名；对不上、或散户人确认了要建档。"""
        if self.kind == cm.ABBREV:
            return True
        if self.kind == cm.NEW:
            return True
        return self.kind == cm.WALKIN and self.confirmed


def writings(res) -> list[str]:
    """「客户名称」那一项有着落的几种写法（去重、按长到短）。人填的排第一（最可信），再按长度。"""
    if res is None or res.status not in SETTLED:
        return []
    out: list[str] = []
    manual = [str(e.value).strip() for e in res.evidences if e.kind == MANUAL and str(e.value or "").strip()]
    rest = [str(e.value).strip() for e in res.evidences
            if e.kind == RECEIVED and not e.partial and not getattr(e, "blank", False) and str(e.value or "").strip()]
    for name in manual + sorted(set(rest), key=lambda s: (-len(s), s)):
        if name not in out:
            out.append(name)
    return out


def _own_names() -> list[str]:
    try:
        from bll import company

        prof = company.profile()
        return [company.value_of(k, prof) for k in ("name", "short_name") if company.value_of(k, prof)]
    except Exception:  # noqa: BLE001 - 本厂资料读不出只是少一道拦截
        return []


def decide(items: list, variants, *, answer: dict | None = None, params: dict | None = None,
           own=None) -> Link | None:
    """判这一单的客户名落在哪一种，**并在 `items` 里把散户写法那一行改成「可推断」**（要人确认）。
    `variants`：客户名册（`evidence.CustomerNames.variants()`）；`answer`：人工答案里「客户名称」那一格。
    返回 Link；这一单没有有着落的客户名回 None。永不抛（判不出就当没有）。"""
    try:
        return _decide(items, variants, answer or {}, params or cm.load_params(), _own_names() if own is None else own)
    except Exception:  # noqa: BLE001 - 旁路：判不出就不说，别让整份结论出不来
        _log.exception("收件箱认客户名出错")
        return None


def _decide(items: list, variants, answer: dict, params: dict, own) -> Link | None:
    idx = next((i for i, r in enumerate(items) if r.spec.key == CUSTOMER_KEY), None)
    if idx is None:
        return None
    res = items[idx]
    names = writings(res)
    if not names:
        return None
    # 先把每一种写法逐字对一遍：有一种逐字对上档案，这一单的客户就是那一家，别的写法当它的别名
    matches = [cm.resolve(n, variants, params, own=own) for n in names]
    exact = next((m for m in matches if m.kind == cm.EXACT), None)
    if exact is not None:
        others = [n for n in names if n != exact.name]
        return Link(name=exact.name, kind=cm.EXACT, customer=exact.customer, aliases=others)
    main = matches[0]
    link = Link(name=main.name, kind=main.kind, customer=main.customer, candidates=list(main.candidates),
                aliases=[n for n in names[1:]], why=main.why)
    if main.kind == cm.ABBREV:
        link.said = f"客户「{main.name}」是客户档案「{main.customer}」的简写"
    elif main.kind == cm.AMBIGUOUS:
        link.said = f"客户「{main.name}」可能是：{'、'.join(main.candidates)}"
    elif main.kind == cm.NEW:
        link.said = f"客户「{main.name}」还没有档案"
    elif main.kind == cm.WALKIN:
        _ask_walkin(items, idx, link, answer)
    return link


def _ask_walkin(items: list, idx: int, link: Link, answer: dict) -> None:
    """散户写法：从文件 / 订单信息读到的那一行改成「可推断」（页签上要人确认 / 填写）；人填的、人确认了的算定了。"""
    from bll.inbox import checklist

    res = items[idx]
    if res.status == MANUAL:
        link.confirmed = True
        return
    if res.status == CONFIRMED:
        link.confirmed = True
        return
    mode = str((answer or {}).get("mode") or "")
    if mode == "confirm" and checklist._same_shown(str((answer or {}).get("value") or ""), res.value):  # noqa: SLF001
        link.confirmed = True
        items[idx] = dataclasses.replace(res, status=CONFIRMED, note=checklist._answer_source(answer))  # noqa: SLF001
        return
    items[idx] = dataclasses.replace(res, status=INFERRED, note=link.why)
    link.said = f"客户「{link.name}」{link.why}"


# ---------------------------------------------------------------- 写

def apply(conn, link: Link | None, *, order_id=None, params: dict | None = None) -> str:
    """按 `decide` 的结果写库：记别名 / 建档。返回做了什么（空串 = 什么都没做）。永不抛（写不成只进日志）。"""
    if link is None or not link.actionable:
        return ""
    params = params or cm.load_params()
    if not params.get("enabled", True):
        return ""
    try:
        said = _apply(conn, link, order_id, params)
    except Exception:  # noqa: BLE001 - 旁路：建不成档不拦结论
        _log.exception("收件箱记客户档案出错")
        try:
            conn.rollback()
        except Exception:  # noqa: BLE001
            pass
        return ""
    if said:
        from bll.inbox import evidence

        evidence.forget_customer_names()
    link.done = said
    return said


def _apply(conn, link: Link, order_id, params: dict) -> str:
    from bll.store import changelog, customers

    if link.kind == cm.ABBREV:
        added = [a for a in [link.name, *link.aliases] if cm.add_alias(conn, link.customer, a)]
        if not added:
            return ""
        for alias in added:
            changelog.record(conn, action=ACTION_ALIAS, entity_kind="customer", order_id=order_id,
                             field="别名", new=alias, note=f"客户档案「{link.customer}」", actor="")
        return f"「{'、'.join(added)}」已记成客户档案「{link.customer}」的别名"
    if not params.get("auto_create", True):
        return ""
    row = conn.execute("SELECT id FROM customers WHERE name = ?", (link.name,)).fetchone()
    if row is not None:
        return ""                                  # 别的机器 / 上一趟刚建过：幂等
    cid, _said = customers.create_customer(conn, link.name, source=SOURCE)
    changelog.record(conn, action=ACTION_CREATE, entity_kind="customer", entity_id=cid, order_id=order_id,
                     field="客户名称", new=link.name,
                     note="收件箱按资料里的客户名建档" + ("（散户写法，人确认过）" if link.kind == cm.WALKIN else ""))
    for alias in link.aliases:
        if cm.add_alias(conn, link.name, alias):
            changelog.record(conn, action=ACTION_ALIAS, entity_kind="customer", entity_id=cid, order_id=order_id,
                             field="别名", new=alias, note=f"客户档案「{link.name}」")
    return f"已新建客户档案「{link.name}」" + (f"，别名「{'、'.join(link.aliases)}」" if link.aliases else "")


def sync(conn, result) -> str:
    """交出结论那一刻调（与 `status_sync.sync` 并排）：该写的写了，把做了什么接进结论的「说明」。返回那一句。
    散件审单（2026-11-08，`bll/inbox/loose.py`）不写：几份还没放进任何文件夹的文件，读出来的客户名不算数，放进文件夹之后那一单照常建档。"""
    if getattr(result, "loose", False):
        return ""
    link = getattr(result, "customer_link", None)
    said = apply(conn, link, order_id=getattr(result, "order_id", None))
    if said:
        notes = getattr(result, "notes", None)
        if isinstance(notes, list):
            if link.said in notes:
                notes.remove(link.said)
            notes.append(said)
    return said


__all__ = ["Link", "CUSTOMER_KEY", "SOURCE", "ACTION_ALIAS", "ACTION_CREATE", "writings", "decide", "apply", "sync"]
