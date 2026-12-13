"""AI 收件箱页签上人点的那几下（2026-10-27 网页版第 7 期从 `activity/orders_activity.py` 挪过来，电脑版与网页版同一份）。

页签上的补答、确认、撤回、「不算缺」（只这一单 / 以后都不算缺）、「这一单还是要问」、几项一次记下、一句话写规则：
写进去走 `bll/inbox/answers`（这一单那一格，存 form_drafts、记更改记录）与规则中心（`bll/rules/store`，收件规则一律先待确认），
写完**当场零模型算一遍这一单**（`evaluate`：`service.evaluate` + 按结论标订单状态 `status_sync` + 认出的客户名建档 / 记别名
`customer_link`），说给人听的那一句照重算之后的结论说（2026-10-04 复核：标了「不算缺」、重算之后这一项照旧算缺时不说「已标」）。

「审几个文件」那一页（2026-12-12，散件，`bll/inbox/loose_answers`）：`write_loose` / `fill_many_loose`，只有填写、确认、撤回，
按审单键存，写完当场零模型重算这几份（电脑版 AI审单页、网页版 `web/server/routers/audit.py`）。

调用方（电脑版资源页、网页版 `web/server/routers/inbox.py`）只做两件事：交「页签上此刻摆着的那一份结论」进来（`shown`——
摆的不是这一单就不写，免得把别的单的答案记到这一单上），把回来的 `Outcome`（那一句、新算的结论、订单状态改动）摆上去。
闸门全在这里与 bll 那几处（`policy.waivable`、`store.add_page` 的收件规则那一道、`plain.commit`），两边一道不少。
说给人听的字只说结果与原因（铁律 12），出错的原文只进日志（铁律 6）。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Callable

from bll import errtext

_log = logging.getLogger(__name__)


@dataclass
class Outcome:
    """人点了一下之后：那一句（`said`）、做成没有（`ok`）、写完当场算的那一份结论（`result`，没算成是 None）、
    订单状态改动（`change`，`status_sync.sync` 的结果；没改是 None）。`stale_view` = 页签上摆的不是这一单（没写，
    调用方该把页签重摆一遍）。"""

    said: str
    ok: bool = False
    result: Any = None
    change: Any = None
    stale_view: bool = False
    extra: dict = field(default_factory=dict)


def _connect():
    from bll.store import db

    return db.connect()


def evaluate(conn, oid):
    """在调用方给的连接上零模型算这一单（后台线程上也能调：`service.evaluate` 不碰 Qt），再按结论标订单状态
    （`status_sync.sync`，2026-10-24）。返回 (结论, 状态改动或 None)。收件规则读一次（`policy.load`）交进去；
    这一单的行自己 `evidence.load` 一次交给 evaluate 与 sync 共用（基线与人工答案都在里面，不多查）。
    出错返回 (None, None)（堆栈进日志），页签照「还没核对」摆。"""
    from bll.inbox import customer_link, evidence, policy, service, status_sync

    try:
        rules = policy.load(conn)
        data = evidence.load(conn, oid)
        if data is None:
            return None, None
        res = service.evaluate(conn, oid, rules=rules, data=data)
    except Exception:  # noqa: BLE001 - 读坏了：堆栈进日志，页签说没核对成
        _log.exception("收件箱当场核对出错")
        return None, None
    change = status_sync.sync(conn, res, data=data, settings=getattr(rules, "settings", None))
    customer_link.sync(conn, res)          # 认出的客户名建档 / 记别名（2026-10-25，同后台那条 `_deliver`）
    return res, change


def evaluate_now(oid, conn=None):
    """`evaluate` 自己开库的那种：连不上 / 出错回 (None, None)（堆栈进日志），页签那边照「还没核对」摆、「重新核对」能点。"""
    own = conn is None
    try:
        if own:
            conn = _connect()
        try:
            return evaluate(conn, oid)
        finally:
            if own:
                conn.close()
    except Exception:  # noqa: BLE001 - 连不上：堆栈进日志，页签说没核对成
        _log.exception("收件箱当场核对出错")
        return None, None


def item_of(res, key: str):
    """一份结论里这一项的那一行（`ItemResult`）；没有回 None。"""
    return next((r for r in (res.items if res is not None else []) if r.spec.key == key), None)


def label_of(res, key: str) -> str:
    """这一项叫什么（页签上摆着的名字）；不在这一份结论里就用键。"""
    row = item_of(res, key)
    return row.spec.label if row is not None else key


def waivable(res, key: str, settings=None) -> tuple:
    """这一单能不能标这一项「不算缺」：(能不能, 只放过没收齐那一半, 不能时的原因)。判据在 `policy.waivable`
    （判不得的项、依赖数超限的项只在它正没收齐时能标）；写之前先问一遍，过不了只说原因、不写库。"""
    from bll.inbox import policy
    from bll.inbox.config import inbox_settings

    row = item_of(res, key)
    if row is None:
        return False, False, "页签上没有这一项"
    return policy.waivable(row, [r.spec for r in res.items], settings if settings is not None else inbox_settings())


def waive_missed(after, key: str) -> str | None:
    """刚标了「这一单不算缺」、重算之后这一项**还算不算缺**：不算了回 None；还算缺回原因（悬停里「没用上：」后面那一截，
    找不到就空串）。提示条照它说，不照「写进去了」说（2026-10-04 复核：模板上可不填、被「算缺」规则收紧成必答的项上
    原先一个字不变地说「已标…不算缺」，这一项却照旧在「没收到」里）。`after` 是写完重算的那一份；重算没成（None）不下结论。"""
    if after is None:
        return None
    row = item_of(after, key)
    if row is None or not row.counts_as_missing:
        return None
    return next((n.split("没用上：", 1)[1] for n in row.rule_notes if "没用上：" in n), "")


def followers(res, key: str) -> list:
    """这一项（控制项）这一单整项不算缺之后，跟着不问的下游那几项的名字（`service._follow_excused` 改过说明的那几行）。"""
    me = item_of(res, key)
    if me is None or not me.excused_kind or me.required is not False:
        return []
    return [r.spec.label for r in res.items
            if r.status == "pending" and key in (r.spec.when or {})
            and r.note.startswith(f"「{me.spec.label}」") and r.note.endswith("跟着不问")]


def _same_order(shown, oid) -> bool:
    return oid is not None and shown is not None and int(getattr(shown, "order_id", -1)) == int(oid)


def heard_of(shown, key: str) -> list:
    """页签上这一行此刻文件与订单资料上写着的几种值（`ItemResult.heard`）：人在这一行上填的答案把它记进那一格
    （`answers` 的 `seen`），这几种说法从此不和他的答案比冲突（2026-12-07）。"""
    row = next((r for r in (getattr(shown, "items", None) or []) if r.spec.key == key), None)
    return list(getattr(row, "heard", ()) or ()) if row is not None else []


def seen_for(shown, key: str, told=None) -> list:
    """人填这一格时记进 `seen` 的那几种（2026-12-12 复核）：这一行此刻文件上写着的几种（`heard_of`）里、**人当时在页面上看见过的**。
    `told`：页面交回它摆着的那一份 `heard`（网页版浏览器、明言AI 的确认卡）；不给 = 页面摆的就是 `shown` 这一份（电脑版的面板）。
    在他看过之后才冒出来的说法不记——那几种照旧和他的答案比冲突（人的一选只定他当时看见的那几种）。"""
    now = heard_of(shown, key)
    if told is None:
        return now
    seen = {str(x) for x in (told or ()) if str(x)}
    return [v for v in now if v in seen]


def _waived_said(label: str, half: bool, missed, after, key: str, *, head: str = "已标", tail: str = "") -> str:
    if missed is not None:
        # 照重算之后的结论说（2026-10-04 复核：原先无条件写「已标…不算缺」，这一项却照旧算缺）
        return f"已记下「{label}」这一单不算缺，这一项照旧算缺" + (f"：{missed}" if missed else "")
    said = f"{head}「{label}」这一单{'没收齐' if half else ''}不算缺{tail}"
    follow = followers(after, key) if after is not None else []
    if follow:
        said += f"（{'、'.join(f'「{x}」' for x in follow)}跟着不问）"
    return said


def write(oid, shown, key: str, action: str, value: str = "", *, label: str | None = None,
          connect: Callable | None = None, heard=None) -> Outcome:
    """把一格补答写进 `form_drafts`（`bll/inbox/answers`），再当场零模型算一遍这一单。

    `action`：fill（填）/ confirm（确认推断）/ waive（这一单不算缺，`value` 是理由；写之前先过 `policy.waivable`，
    过不了只说原因、不写库）/ ask（这一单还是要问）/ clear、unwaive、unask（撤回那几种格，都走 `answers.clear`）。
    `shown`：页签上此刻摆着的那一份结论——摆的不是这一单就不写。`heard`：页面上摆着的这一行的 `heard`（见 `seen_for`）。"""
    from bll.inbox import answers

    label = label if label is not None else label_of(shown, key)
    if not _same_order(shown, oid):
        # 页签上摆的不是这一单（连库失败、换单的一瞬间）：不写，免得把别的单的答案记到这一单上
        return Outcome(f"「{label}」没记下：页签上摆的不是这一单", stale_view=True)
    if action in ("fill", "confirm") and not str(value or "").strip():
        # 空着的「填写」在 `answers.fill` 那边就是撤回（2026-12-12）：不许借填写把人填过的那一格悄悄清掉
        return Outcome(f"「{label}」没记下：空着")
    half = False
    if action == "waive":
        ok, half, why = waivable(shown, key)
        if not ok:
            return Outcome(f"「{label}」没标不算缺：{why}")
    try:
        conn = (connect or _connect)()
    except OSError as exc:
        return Outcome(f"「{label}」没记下：{errtext.said(exc)}")
    try:
        if action == "fill":
            answers.fill(conn, oid, key, value, label=label, seen=seen_for(shown, key, heard))
        elif action == "confirm":
            answers.confirm(conn, oid, key, value, label=label)
        elif action == "waive":
            answers.waive(conn, oid, key, value, label=label)
        elif action == "ask":
            answers.ask(conn, oid, key, label=label)
        else:                                            # clear / unwaive / unask：撤回这一格
            answers.clear(conn, oid, key, label=label)
        # 写完当场零模型算一遍（不排队：后台正跑一整轮时，人刚填的那一格要立刻看得见）
        res, change = evaluate_now(oid, conn)
    except Exception:  # noqa: BLE001 - 堆栈只进日志，界面给人话（铁律 6）
        _log.exception("收件箱补答写库出错")
        return Outcome(f"「{label}」没记下：写库出错了")
    finally:
        conn.close()
    if action == "waive":
        said = _waived_said(label, half, waive_missed(res, key), res if res is not None else shown, key)
    else:
        said = _written_said(action, label, value)
    return Outcome(said, ok=True, result=res, change=change)


def _written_said(action: str, label: str, value: str) -> str:
    """写成了之后那一句（订单那一页与「审几个文件」那一页同一份字）。"""
    return {"fill": f"已记下「{label}」：{value}", "confirm": f"已确认「{label}」：{value}",
            "ask": f"已标「{label}」这一单还是要问", "unwaive": f"已撤回「{label}」的不算缺",
            "unask": f"已撤回「{label}」的还是要问"}.get(action, f"已撤回「{label}」")


def _many_said(picks: dict, labels: dict) -> str:
    """「是」那扇小窗存成了之后那一句（订单与散件同一份）。"""
    def one(key) -> str:
        value, detail = (tuple(picks[key]) + ("", ""))[:2]
        return f"{labels[key]}：{value}" + (f"：{detail}" if detail else "")

    return "已记下" + "；".join(f"「{one(k)}」" for k in picks)


def fill_many(oid, shown, picks: dict, *, labels: dict | None = None, connect: Callable | None = None,
              heard: dict | None = None) -> Outcome:
    """页签上点「是」那扇小窗里保存的几项（2026-10-21）：{项的键: (值, 具体)}，读一次、写一次（`answers.fill_many`），
    当场零模型重算这一单。页签摆的不是这一单就不写（同 `write`）。`heard`：{项的键: 页面上摆着的那一行的 `heard`}（`seen_for`）。"""
    from bll.inbox import answers

    picks = {str(k): v for k, v in dict(picks or {}).items()}
    if not picks:
        return Outcome("")
    labels = dict(labels) if labels else {key: label_of(shown, key) for key in picks}
    first = labels[next(iter(picks))]
    if not _same_order(shown, oid):
        return Outcome(f"「{first}」没记下：页签上摆的不是这一单", stale_view=True)
    try:
        conn = (connect or _connect)()
    except OSError as exc:
        return Outcome(f"「{first}」没记下：{errtext.said(exc)}")
    try:
        answers.fill_many(conn, oid, picks, labels=labels,
                          seen={key: seen_for(shown, key, (heard or {}).get(key)) for key in picks})
        res, change = evaluate_now(oid, conn)
    except Exception:  # noqa: BLE001 - 堆栈只进日志，界面给人话（铁律 6）
        _log.exception("收件箱补答写库出错")
        return Outcome(f"「{first}」没记下：写库出错了")
    finally:
        conn.close()
    return Outcome(_many_said(picks, labels), ok=True, result=res, change=change)


# ---------------------------------------------------------------- 「审几个文件」那一页（2026-12-12，`bll/inbox/loose_answers`）
#
# 用户：「审单查出几份文件说法不一样时，人要能在审单里挑对的那一个」——AI审单页「审几个文件」那一半（散件，还没放进任何文件夹）
# 同样能挑、能填。答案按审单键存（`loose_answers`），写完当场零模型重算这几份（`loose.audit`）；只有填写、确认、撤回三种
# （「不算缺」「还是要问」是这一单的判断，散件没有这一单）。`shown` 是页面上此刻摆着的那一份结论（网页版不记，给 None
# 就当场算一份）：摆的不是这几份文件（审单键对不上）就不写。

#: 散件那一页能写的几种
LOOSE_ACTIONS = ("fill", "confirm", "clear")
#: 散件那一页上点了这一页没有的那几种（「不算缺」「还是要问」）时那一句的原因（结果 + 原因，不指路）
LOOSE_NO_ORDER = "这几份文件还没放进云文件夹"


def _same_loose(shown, audit_key: str) -> bool:
    key = str(audit_key or "")
    return bool(key) and shown is not None and bool(getattr(shown, "loose", False)) \
        and str(getattr(shown, "audit_key", "") or "") == key


def _loose_round(file_ids, audit_key: str, shown, username: str, label: str, connect: Callable | None, write):
    """散件那一页写一下的共用那一截：开库、按这个人重新收一遍这几份文件、核审单键、交 `write(conn, data, shown)` 写、
    当场零模型重算。回 (Outcome 或 None, 结论)：Outcome 不是 None = 没写成（那一句已经在里面）。"""
    from bll.inbox import loose

    try:
        conn = (connect or _connect)()
    except OSError as exc:
        return Outcome(f"「{label}」没记下：{errtext.said(exc)}"), None
    try:
        data = loose.load(conn, file_ids, username=username)
        if shown is None and data.files:
            shown = loose.evaluate(conn, data)
        if not data.files or data.audit_key != str(audit_key or "") or not _same_loose(shown, audit_key):
            # 框里的文件变了 / 这个人看不见其中几份：页面上摆的不是这几份文件，不写
            return Outcome(f"「{label}」没记下：页面上摆的不是这几份文件", stale_view=True), None
        write(conn, data, shown)
        _data, res = loose.audit(conn, file_ids, username=username)
    except Exception:  # noqa: BLE001 - 堆栈只进日志，界面给人话（铁律 6）
        _log.exception("散件审单补答写库出错")
        return Outcome(f"「{label}」没记下：写库出错了"), None
    finally:
        conn.close()
    return None, res


def write_loose(file_ids, audit_key: str, shown, key: str, action: str, value: str = "", *, username: str = "",
                label: str | None = None, connect: Callable | None = None, heard=None) -> Outcome:
    """「审几个文件」那一页上补答一格：fill / confirm / clear（`loose_answers`），写完当场零模型重算这几份。
    `file_ids` 是框里那几份散件的编号，`audit_key` 是页面上摆着的那一份结论的审单键。
    `heard`：页面上摆着的这一行的 `heard`（网页版：浏览器交回，`shown` 是 None 时这里当场现算一份，`seen_for` 只认人看见过的）。"""
    from bll.inbox import loose

    label = label if label is not None else label_of(shown, key)
    if action not in LOOSE_ACTIONS:
        return Outcome(f"「{label}」没标：{LOOSE_NO_ORDER}")
    if action in ("fill", "confirm") and not str(value or "").strip():
        return Outcome(f"「{label}」没记下：空着")

    def put(conn, data, now) -> None:
        from bll.inbox import loose_answers

        files = [loose.content_key(f) for f in data.files]
        if action == "fill":
            loose_answers.fill(conn, data.audit_key, key, value, seen=seen_for(now, key, heard), files=files)
        elif action == "confirm":
            loose_answers.confirm(conn, data.audit_key, key, value, files=files)
        else:
            loose_answers.clear(conn, data.audit_key, key, files=files)

    bad, res = _loose_round(file_ids, audit_key, shown, username, label, connect, put)
    if bad is not None:
        return bad
    return Outcome(_written_said(action, label, value), ok=True, result=res)


def fill_many_loose(file_ids, audit_key: str, shown, picks: dict, *, username: str = "", labels: dict | None = None,
                    connect: Callable | None = None, heard: dict | None = None) -> Outcome:
    """「审几个文件」那一页上点「是」那扇小窗里保存的几项：{项的键: (值, 具体)}，一次写下（`loose_answers.fill_many`），
    当场零模型重算这几份。"""
    from bll.inbox import loose

    picks = {str(k): v for k, v in dict(picks or {}).items()}
    if not picks:
        return Outcome("")
    labels = dict(labels) if labels else {key: label_of(shown, key) for key in picks}
    first = labels[next(iter(picks))]

    def put(conn, data, now) -> None:
        from bll.inbox import loose_answers

        loose_answers.fill_many(conn, data.audit_key, picks,
                                seen={key: seen_for(now, key, (heard or {}).get(key)) for key in picks},
                                files=[loose.content_key(f) for f in data.files])

    bad, res = _loose_round(file_ids, audit_key, shown, username, first, connect, put)
    if bad is not None:
        return bad
    return Outcome(_many_said(picks, labels), ok=True, result=res)


def save_temper(oid, shown, groups: dict | None, pieces: dict | None, *, connect: Callable | None = None) -> Outcome:
    """审单里逐片、逐层选的钢化（2026-12-07 用户第 12 条，`bll/inbox/temper_pick`）：窗里摆着的那几条一次存下，
    当场零模型重算这一单。`groups` / `pieces` = {键: [每一片的选择]}，只认窗里摆着的键（`temper_pick.clean_submit`）。
    页签摆的不是这一单就不写（同 `write`）。"""
    from bll.inbox import temper_pick

    label = f"{label_of(shown, temper_pick.ITEM_KEY)}（逐片）"
    if not _same_order(shown, oid):
        return Outcome(f"「{label}」没记下：页签上摆的不是这一单", stale_view=True)
    data = temper_pick.dialog_data(getattr(shown, "temper", None))
    groups, pieces = temper_pick.clean_submit(data, groups, pieces)
    if not groups and not pieces:
        return Outcome(f"「{label}」没有改动")
    try:
        conn = (connect or _connect)()
    except OSError as exc:
        return Outcome(f"「{label}」没记下：{errtext.said(exc)}")
    try:
        _saved, changed = temper_pick.save(conn, oid, groups, pieces, labels=temper_pick.labels_from_dialog(data),
                                           seen=temper_pick.heard_now(shown))
        if not changed:
            return Outcome(f"「{label}」没有改动")
        res, change = evaluate_now(oid, conn)
    except ValueError as exc:
        return Outcome(f"「{label}」没记下：{exc}")
    except Exception:  # noqa: BLE001 - 堆栈只进日志，界面给人话（铁律 6）
        _log.exception("收件箱逐片选钢化写库出错")
        return Outcome(f"「{label}」没记下：写库出错了")
    finally:
        conn.close()
    return Outcome(f"已记下「{label}」：改了 {changed} 条", ok=True, result=res, change=change)


# ---------------------------------------------------------------- 「不算缺」小窗与收件规则（2026-10-04）
#
# 用户拍板：「是否无关紧要用户也需要判断」——一项没收到要不要紧由人当场判。只这一单：存进这一单那一格（waive）；
# 以后都不算缺：交一条待确认的收件规则（按公司下发的开关打开时才有这一档），这一单也先标上。判法全在 bll/inbox/policy.py。

def rules_visible() -> bool:
    """这个人看得见 AI 规则（2026-11-01 权限管理，`bll/auth/limits.can_view_rules`）：看不见的人收件箱里不写收件规则
    （「以后都不算缺」那一档不摆、一句话写规则不收）——收件规则就是 AI 规则。判不出就当看得见（同 limits 那边）。"""
    try:
        from bll.auth import limits

        return limits.can_view_rules()
    except Exception:  # noqa: BLE001
        return True


RULES_HIDDEN_SAID = "这个账号看不到 AI 规则。"


def rules_on() -> bool:
    """按公司下发的收件规则开关（2026-10-04 拍板第 4 条，`policy.switch_on`：只读本机那份本厂资料，不去服务器取）。
    判不出就当关着。"""
    try:
        from bll.inbox import policy

        return policy.switch_on()
    except Exception:  # noqa: BLE001
        return False


def excuse_context(shown, oid, key: str, others=(), *, who: str = "", at: str = "") -> dict | None:
    """「不算缺」小窗要的数据（`InboxExcuseDialog` 的关键字参数）：开关、范围里的客户、条件能摆的值（这一单已着落的）、
    能交哪几种处理、试跑（这一单与这次核对过的另外几单，`others` 是那几单的结论）、规则全文与存不进去的原因。
    页签上摆的不是这一单时回 None（小窗只有「只这一单」，写的时候那道闸照样拦）。"""
    from bll.inbox import policy
    from bll.inbox.checklist import PARTIAL
    from bll.inbox.config import inbox_settings

    if oid is None or not _same_order(shown, oid):
        return None
    res = shown
    row = item_of(res, key)
    if row is None:
        return None
    settings = inbox_settings()
    specs = [r.spec for r in res.items]
    labels = {s.key: s.label for s in specs}
    acts = []
    if policy.can_relax(key, specs, settings)[0]:
        acts.append((policy.EXCUSE, policy.ACTION_ZH[policy.EXCUSE]))
    if row.status == PARTIAL:
        acts.append((policy.PARTIAL_OK, policy.ACTION_ZH[policy.PARTIAL_OK]))
    classes = [(k, labels.get(k, k), tuple(v)) for k, v in (res.class_values or {}).items() if k != key and v]
    # 客户名：结论本身带着订单与客户名的几种写法（`InboxResult.canonical_customer`），不带库连接、不逐单查库
    mine = (list(res.items), policy.customer_names(res, res.items))
    more = []
    for other in others or ():
        if other is not None and other.items and int(other.order_id) != int(oid):
            more.append((list(other.items), policy.customer_names(other, other.items)))
    order_no = str((res.order or {}).get("order_no") or "")
    lex = policy.lexicon(None, settings)        # 这扇窗开着时清单读一次共用（每敲一个字都要拼一遍全文）

    def preview(rule) -> list:
        return policy.trial_lines(rule, mine, more, settings)

    def compose(rule) -> tuple:
        from bll.inbox import plain

        page = policy.make_page(rule, updated_by=who, order=order_no, at=at, lex=lex)
        # 第一行是大白话（2026-10-18），下面照旧是程序将来照着执行的那六行
        return "\n".join(s for s in (plain.explain(rule, plex=lex), page.body) if s), policy.check_page(page, lex=lex)

    return dict(label=row.spec.label, key=key,
                allow_rule=rules_on() and rules_visible() and bool(acts), customer=res.customer_label,
                classes=classes, actions=acts,
                preview=preview, compose=compose)


def propose(oid, shown, key: str, opts: dict, *, who: str, label: str | None = None,
            connect: Callable | None = None) -> Outcome:
    """「以后都不算缺」：交一条待确认的收件规则，勾了「这一单也先不算缺」的再标这一单（`answers.waive` 记着那条规则的编号，
    审核的人驳回之后这一单的悬停照它说一句）。
    - 同一项、同一个范围、同样处理的已经有了：不再交，说出那一条的编号与状态；
    - 同一项同一个范围说法相反的已经有了：照交（2026-10-15 起结果里不再接一句那一条：界面上不留提醒）；
    - 表没建：转述那一句，这一单的不算缺照样记下；
    - 规则交进去了、后面标这一单那一步出错：照实说规则交了、这一单没标成（2026-10-04 复核：原先一律说「没交」）；
    - 这一单那一格标上之后照重算的结论说（`waive_missed`），不照「写进去了」说。"""
    if not rules_visible():
        return Outcome(RULES_HIDDEN_SAID)
    from bll.inbox import answers, policy
    from bll.knowledge.model import STATUS_ZH
    from bll.rules import store                       # 2026-10-09 起收件规则在规则中心

    label = label if label is not None else label_of(shown, key)
    if not _same_order(shown, oid):
        return Outcome(f"「{label}」没交：页签上摆的不是这一单", stale_view=True)
    rule = opts["rule"]
    also = bool(opts.get("also_waive"))
    waive_ok, half, waive_why = waivable(shown, key) if also else (False, False, "")
    order_no = str((shown.order or {}).get("order_no") or "")
    said: list = []
    submitted = False
    res = change = None
    try:
        conn = (connect or _connect)()
    except OSError as exc:
        return Outcome(f"「{label}」没交：{errtext.said(exc)}")
    try:
        pol = policy.load(conn)
        same, _opposite = policy.find_same(pol, rule)
        rule_id = None
        if same:
            hit = same[0]
            said.append(f"没再交：同一项、同一个范围、同样处理的「{hit.name}」（编号 {hit.page_id}，"
                        f"{STATUS_ZH.get(hit.status, hit.status)}）已经有了")
            rule_id = hit.page_id if hit.status == "pending" else None
        else:
            page = policy.make_page(rule, updated_by=who, order=order_no)
            ok, msg = store.add_page(conn, page, updated_by=who, order_id=int(oid))
            if ok:
                submitted = True
                rule_id = page.db_id
                said.append(f"已交待确认的收件规则「{page.title}」（编号 {page.db_id}）")
            else:
                msg = str(msg or "").rstrip("。")
                if msg.startswith("没存："):                 # store 写入口那一道的说法自带「没存：」
                    msg = msg[len("没存："):]
                said.append(f"规则没交：{msg}")
        if also and waive_ok:
            answers.waive(conn, oid, key, rule.reason, label=label, rule_id=rule_id)
        res, change = evaluate_now(oid, conn)
    except Exception:  # noqa: BLE001 - 堆栈只进日志，界面给人话（铁律 6）
        _log.exception("收件箱交收件规则出错")
        if submitted:
            # 规则已经交进库里了（`add_page` 自己提交），出错的是后面标这一单那一步：照实说规则交了、这一单没标成
            tail = ["这一单没标成不算缺：写库出错了"] if also and waive_ok else []
            return Outcome("；".join(said + tail), ok=True)
        return Outcome(f"「{label}」没交：写库出错了")
    finally:
        conn.close()
    if also and waive_ok:
        missed = waive_missed(res, key)
        if missed is not None:
            bit = "这一单记下了不算缺，这一项照旧算缺" + (f"：{missed}" if missed else "")
        else:
            bit = f"这一单已标{'没收齐' if half else ''}不算缺"
            follow = followers(res if res is not None else shown, key)
            if follow:
                bit += f"（{'、'.join(f'「{x}」' for x in follow)}跟着不问）"
        said.append(bit)
    elif also:
        said.append(f"这一单没标不算缺：{waive_why}")
    return Outcome("；".join(said), ok=True, result=res, change=change)


def excuse(oid, shown, key: str, opts, *, who: str, label: str | None = None,
           connect: Callable | None = None) -> Outcome:
    """「不算缺」小窗点了「确定」：只这一单 → 标这一格；以后都不算缺 → 交规则（`propose`）。"""
    opts = opts if isinstance(opts, dict) else {}
    if opts.get("mode") == "rule" and opts.get("rule") is not None:
        return propose(oid, shown, key, opts, who=who, label=label, connect=connect)
    return write(oid, shown, key, "waive", str(opts.get("why") or ""), label=label, connect=connect)


# ---------------------------------------------------------------- 一句话写规则（2026-10-18，`bll/inbox/plain`）

def say_order(shown, oid, others=()) -> dict | None:
    """这一句是在哪一单上说的：那一单的结论（`plain.order_ctx`）；页签上摆的不是这一单回 None。"""
    from bll.inbox import plain

    if oid is None or not _same_order(shown, oid):
        return None
    more = [o for o in others or () if o is not None and o.items and int(o.order_id) != int(oid)]
    return plain.order_ctx(shown, more)


def say_draft(conn, text: str, *, order=None, who: str = ""):
    """那一句交给模型翻译（一次模型调用），回 `plain.Draft`（程序读到的那一句；人点「存」才走 `say_commit`）。"""
    from bll.inbox import plain, policy

    pol = policy.load(conn)
    return plain.draft(text, pol=pol, settings=pol.settings, order=order, who=who)


def say_commit(oid, shown, draft, *, who: str, connect: Callable | None = None) -> Outcome:
    """人点了「存」：只这一单的走补答那条路（当场重算）；别的交给 `plain.commit`，存成了当场重算眼前这一单。
    `Outcome.extra["rescan"]` 为真 = 规矩变了，调用方让收件箱把列着的单按新规矩重算。"""
    from bll.inbox import plain

    if draft.kind == plain.ONCE:
        out = write(oid, shown, draft.item, "waive", draft.reason, connect=connect)
        out.extra["once"] = True
        return out
    if not rules_visible():
        return Outcome(RULES_HIDDEN_SAID)       # 写的是收件规则 / 检查项（AI 规则），看不到 AI 规则的人不给（2026-11-01）
    try:
        conn = (connect or _connect)()
    except OSError as exc:
        return Outcome(f"没存：{errtext.said(exc)}")
    res = change = None
    try:
        ok, said = plain.commit(conn, draft, who=who, order_id=oid)
        if ok and oid is not None:
            res, change = evaluate_now(oid, conn)
    finally:
        conn.close()
    if not ok:
        return Outcome(f"没存：{said}")
    return Outcome(said, ok=True, result=res, change=change, extra={"rescan": True})


__all__ = [
    "Outcome", "evaluate", "evaluate_now", "excuse", "excuse_context", "fill_many", "followers", "item_of",
    "label_of", "propose", "rules_on", "say_commit", "say_draft", "say_order", "waivable", "waive_missed", "write",
    "LOOSE_ACTIONS", "LOOSE_NO_ORDER", "fill_many_loose", "write_loose", "seen_for",
]
