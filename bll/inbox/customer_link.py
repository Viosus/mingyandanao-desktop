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

**2026-12-03 起多两样**（用户「读出来客户以后并没有和客户管理功能做关联，理论上地址、银行账号这些应该都能对应上才对」
「没有测试过有没有自动把订单归档到客户名下」）：订单上客户名称**空着**就填成认出的那一家（`fill_order_customer`；人建单时
敲过的字照旧不改）；那一家客户资料里**空着的**税号、开户行、账号、地址、电话、联系人从审单详情补（`fill_archive`，只用
已收到 / 人填 / 人确认的，扫描件截图抄来的没确认不补；客户资料自己那一条不算；本厂自己的不补）。读的那一侧在
`service.bring_customer`：订单上没写客户、资料里的客户名对上了档案，就把档案带进来判（开票信息、电话照客户资料补上）。
**不做的**：可能是哪几家（`AMBIGUOUS`）一个都不替人挑——人在页签上「填写」全称，下一次就逐字对上了；
像测试单的名字（`JUNK`）不建档、不说；客户资料里人写过的一格不覆盖。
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
#: 从审单详情补客户资料里空着的格（2026-12-03）
ACTION_FILL = "customer_fill"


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
    if res.status == CONFIRMED and str(res.value or "").strip():
        # 人在页签上点了「确认」的（截图上抄来的客户名只算可推断，确认之后证据还是可推断那几条，2026-12-03 补）
        manual.append(str(res.value).strip())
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


def settled_customer(link: Link | None) -> str:
    """这一单落到哪一家客户档案（标准名）：逐字对上 / 简写 → 那一家；还没有档案（已建）/ 散户人确认了 → 资料里的写法；
    可能是哪几家、测试名回空串。"""
    if link is None:
        return ""
    if link.kind in (cm.EXACT, cm.ABBREV):
        return str(link.customer or "")
    if link.kind == cm.NEW or (link.kind == cm.WALKIN and link.confirmed):
        return str(link.name or "")
    return ""


def fill_order_customer(conn, order_id, name: str, current: str = "") -> str:
    """订单上客户名称空着就填成认出的那一家（2026-12-03 用户「没有测试过有没有自动把订单归档到客户名下」：原先
    从不碰 `orders.customer`，资料里认出了客户、文件夹却挂不到那一家名下——客户页「找订单」、检索栏按客户筛都找不到它）。
    **只填空的**：人建单时敲过字的照旧（与原先口径一样不改人写的）。条件 UPDATE、看 rowcount（两台机器只有一台写得进）；
    不碰 `updated_at`（同 `status_sync`：那是指纹里的订单戳，碰了自己触发下一轮）。记一笔 `update_order_field`。返回那一句。"""
    name = " ".join(str(name or "").split())
    try:
        oid = int(order_id)
    except (TypeError, ValueError):
        return ""
    if not name or oid <= 0 or str(current or "").strip():
        return ""
    from bll.store import changelog

    cur = conn.execute("UPDATE orders SET customer = ? WHERE id = ? AND TRIM(COALESCE(customer, '')) = ''", (name, oid))
    if not getattr(cur, "rowcount", 0):
        conn.commit()
        return ""
    conn.commit()
    changelog.record(conn, action="update_order_field", entity_kind="order", entity_id=oid, order_id=oid,
                     field="客户名称", old="", new=name, note="审单详情里认出的客户")
    return f"这一单归到客户「{name}」名下"


#: 从审单详情补进客户资料的几格（客户资料的列 → 审单详情里哪一项、开票信息里哪一格）
_FILL_FROM_INVOICE = ("tax_no", "address", "phone", "bank", "bank_account")


def _phone_parts(text: str) -> tuple[str, str, str]:
    """「李总 13910301219」→（联系人, 手机, 座机）。认不出的那一格空着。"""
    import re

    t = str(text or "")
    mobile = next(iter(re.findall(r"(?<!\d)1[3-9]\d{9}(?!\d)", t)), "")
    rest = t.replace(mobile, " ") if mobile else t
    land = next(iter(re.findall(r"(?<!\d)0\d{2,3}[\s\-]?\d{7,8}(?!\d)", rest)), "")
    words = [w for w in re.findall(r"[一-鿿]{2,4}", t)
             if not any(x in w for x in ("电话", "手机", "联系", "接货", "收货", "座机", "号码"))]
    return (words[0] if len(words) == 1 else ""), mobile, re.sub(r"\s", "", land)


def _item(result, key: str):
    return next((r for r in getattr(result, "items", None) or [] if getattr(r.spec, "key", "") == key), None)


def _texts_of(res) -> list[str]:
    """这一项能拿来补客户资料的几句：人填 / 人确认的那一句；已收到的取文件里读到的那几条（**客户资料自己的不算**）。
    可推断（扫描件、截图抄来的，没确认）、有冲突、没收到的一句都不给（2026-08-27 视觉口径：模型认的字不自己落库）。"""
    from bll.inbox.evidence import CUSTOMER_SOURCE

    if res is None or res.status not in SETTLED:
        return []
    if res.status in (MANUAL, CONFIRMED):
        return [str(res.value or "").strip()] if str(res.value or "").strip() else []
    return [str(e.value).strip() for e in res.evidences
            if e.kind == RECEIVED and not e.partial and e.source != CUSTOMER_SOURCE and str(e.value or "").strip()]


def archive_fields(result, archive_name: str, *, own=None) -> dict:
    """审单详情里能补进这一家客户资料的几格 {列: 值}（只看有着落的、只看文件里读到的 / 人填的）。
    开票信息上写着别的单位名称（不是这一家）的那一句不用；本厂自己的税号、账号、电话不用；同一格几句说法不一样不用。"""
    from bll.inbox import invoice
    from bll.inbox.checklist import _same_company   # noqa: PLC2701 - 同一份「是不是同一家」判据

    if own is None:
        try:
            from bll.inbox.ai_read import own_values

            own = own_values()
        except Exception:  # noqa: BLE001
            own = []
    own_bare = {invoice.bare(o) for o in own or [] if invoice.bare(o)}
    got: dict[str, set] = {}
    shown: dict[str, str] = {}
    for text in _texts_of(_item(result, "invoice_info")):
        fields = invoice.parse(text)
        name = str(fields.get("name") or "")
        if name and archive_name and name != archive_name and not _same_company(name, archive_name):
            continue                                       # 别家的开票资料
        for col in _FILL_FROM_INVOICE:
            v = str(fields.get(col) or "").strip()
            if not v or invoice.bare(v) in own_bare:
                continue
            got.setdefault(col, set()).add(invoice._key(col, v))   # noqa: SLF001
            shown.setdefault(col, v)
    for text in _texts_of(_item(result, "contact_phone")):
        who, mobile, land = _phone_parts(text)
        for col, v in (("contact", who), ("mobile", mobile), ("phone", land)):
            if v and invoice.bare(v) not in own_bare:
                got.setdefault(col, set()).add(invoice._key("phone" if col != "contact" else "name", v))   # noqa: SLF001
                shown.setdefault(col, v)
    return {col: shown[col] for col, keys in got.items() if len(keys) == 1}


def fill_archive(conn, name: str, result, *, order_id=None) -> str:
    """客户资料里空着的格从审单详情补（2026-12-03 用户「理论上地址、银行账号这些应该都能对应上才对」）：
    **只补空的**，人写过的、ERP 导进来的一格不动；联系人那一组（联系人、手机、座机）要三格都空着才补（这一单的接货人
    未必是公司的联系人，有了就别添一个对不上的）。每补一格记一笔 `customer_fill`。返回那一句（空串 = 没补）。"""
    from bll.store import changelog, customers

    name = str(name or "").strip()
    if not name:
        return ""
    want = archive_fields(result, name)              # 先看审单详情里有没有能补的（没有就不查库：每交一次结论都走这里）
    if not want:
        return ""
    row = conn.execute("SELECT * FROM customers WHERE name = ?", (name,)).fetchone()
    if row is None:
        return ""
    row = dict(row)
    if any(str(row.get(c) or "").strip() for c in ("contact", "mobile", "phone")):
        want = {c: v for c, v in want.items() if c not in ("contact", "mobile")}
    want = {c: v for c, v in want.items() if not str(row.get(c) or "").strip()}
    done = customers.fill_blanks(conn, int(row["id"]), want)
    if not done:
        return ""
    from bll.inbox import evidence

    evidence.forget_customer_names()
    labels = dict(customers.EDITABLE_FIELDS)
    for col, value in done.items():
        changelog.record(conn, action=ACTION_FILL, entity_kind="customer", entity_id=int(row["id"]), order_id=order_id,
                         field=labels.get(col, col), new=value, note=f"客户档案「{name}」，从审单详情补")
    return f"客户档案「{name}」补上了{'、'.join(labels.get(c, c) for c in done)}"


def sync(conn, result) -> str:
    """交出结论那一刻调（与 `status_sync.sync` 并排）：该写的写了，把做了什么接进结论的「说明」。返回那一句。
    散件审单（2026-11-08，`bll/inbox/loose.py`）不写：几份还没放进任何文件夹的文件，读出来的客户名不算数，放进文件夹之后那一单照常建档。

    2026-12-03 起多两样（都只填空的）：订单上客户名称空着就填成认出的那一家（`fill_order_customer`）；那一家的客户资料里
    空着的税号、开户行、账号、地址、电话从审单详情补（`fill_archive`）。"""
    if getattr(result, "loose", False):
        return ""
    link = getattr(result, "customer_link", None)
    oid = getattr(result, "order_id", None)
    said = apply(conn, link, order_id=oid)
    bits = [said] if said else []
    name = settled_customer(link)
    if name and (link.kind != cm.NEW or link.done or _archive_exists(conn, name)):
        try:
            got = fill_order_customer(conn, oid, name, str((getattr(result, "order", None) or {}).get("customer") or ""))
            if got:
                bits.append(got)
        except Exception:  # noqa: BLE001 - 旁路：填不上不拦结论
            _log.exception("收件箱给订单填客户出错")
            _rollback(conn)
        try:
            got = fill_archive(conn, name, result, order_id=oid)
            if got:
                bits.append(got)
        except Exception:  # noqa: BLE001
            _log.exception("收件箱补客户资料出错")
            _rollback(conn)
    text = "；".join(bits)
    if text:
        notes = getattr(result, "notes", None)
        if isinstance(notes, list):
            if link is not None and link.said in notes:
                notes.remove(link.said)
            notes.append(text)
    return text


def _archive_exists(conn, name: str) -> bool:
    try:
        return conn.execute("SELECT 1 FROM customers WHERE name = ?", (name,)).fetchone() is not None
    except Exception:  # noqa: BLE001
        return False


def _rollback(conn) -> None:
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001
        pass


__all__ = ["Link", "CUSTOMER_KEY", "SOURCE", "ACTION_ALIAS", "ACTION_CREATE", "ACTION_FILL", "writings", "decide", "apply",
           "settled_customer", "fill_order_customer", "archive_fields", "fill_archive", "sync"]
