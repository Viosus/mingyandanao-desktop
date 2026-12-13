"""订单助手的三个工具（2026-12-09，`bll/order_assist`）。登记在 `bll/ai/tools.TOOLS`、「订单与出单」那一组。

- `inbox_answer`（写）：替人补审单详情的几项——填写、确认推断、这一单不算缺、撤回。走资源页审单详情同一条路
  （`bll/inbox/actions.write` / `fill_many`：写进 `form_drafts`、记更改记录、当场零模型重算这一单）。
  **只新增的直接做**（2026-11-05 拍板）：填空着的、确认推断的不弹卡；改人答过的、撤回、这一单不算缺弹卡（`asks`）。
  弹卡之前认一遍（`precheck`）：项要在这一单的清单上、单选只许选清单上的选项、确认只给可推断的项、不算缺要判得。
  值只照用户说的或资料里写的填（提示词那一组写着）；程序不替模型补任何一个值。
- `contract_fill`（界面动作，只读）：同合同预览上「填写」——让整理功能照这一单的原件填合同预览（只产一份草稿，不登记）。
- `contract_finalize`（界面动作，写 → 恒弹卡）：同卡上「放进已制合同」——眼前这一份合同预览存进本单并改成已制合同。

界面动作两个的 handler 永远不会被调用（chat_service 见 surface="ui" 就改抛事件，资源页在主线程上做）。
"""

from __future__ import annotations

import json

from bll.ai.tool_brief import Brief, Row, order_arg

#: 怎么记 → 中文（卡上逐条摆）
ACTION_ZH = {"fill": "填写", "confirm": "确认", "waive": "这一单不算缺", "clear": "撤回"}
#: 要弹卡的几种（改已有的、让「不算缺」生效的）
_ASKING_ACTIONS = ("waive", "clear")
#: 会改审单详情的工具（对话页做成了这一样就告诉壳层重摆资源页那一单）
ASSIST_WRITE_TOOLS = ("inbox_answer",)


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def _answers(args) -> list[dict]:
    rows = (args or {}).get("answers") if isinstance(args, dict) else None
    out = []
    for r in rows if isinstance(rows, list) else []:
        if not isinstance(r, dict):
            continue
        out.append({"key": str(r.get("key") or "").strip(), "action": str(r.get("action") or "fill").strip() or "fill",
                    "value": str(r.get("value") or "").strip(), "detail": str(r.get("detail") or "").strip()})
    return out


def _evaluate(conn, args) -> tuple:
    """(结论, 订单那一行, 找不到时那一句)。"""
    from bll.ai.tools import find_order_arg
    from bll.inbox import actions

    order, why = find_order_arg(conn, args)
    if order is None:
        return None, None, why
    res, _change = actions.evaluate(conn, int(order["id"]))
    if res is None:
        return None, order, "这一单的审单详情没算出来"
    return res, order, ""


def _row(res, key: str):
    """按键找；键对不上再按名字找（模型照卡上抄了名字）。"""
    from bll.order_assist.items import norm

    rows = list(getattr(res, "items", None) or ())
    got = next((r for r in rows if r.spec.key == key), None)
    if got is None:
        got = next((r for r in rows if norm(r.spec.label) == norm(key)), None)
    return got


def _option_of(row, value: str) -> tuple[str, str]:
    """单选题的值 → (选项原文, 具体那一句)；对不上回 ("", "")。「其他：倒棱」拆成 ("其他…", "倒棱")。"""
    from bll.inbox import view
    from bll.order_assist.items import norm

    k = norm(value)
    for o in row.spec.options:
        if norm(o) == k or norm(view.option_name(o)) == k:
            return o, ""
    head, sep, detail = str(value).partition("：")
    if sep and detail.strip():
        for o in row.spec.options:
            if norm(view.option_name(o)) == norm(head) or norm(o) == norm(head):
                return o, detail.strip()
    return "", ""


def _problem(res, ans: dict) -> str:
    """这一条记不了的原因；记得了回空串。"""
    from bll.inbox import actions

    key, action = ans["key"], ans["action"]
    if action not in ACTION_ZH:
        return f"「{key}」怎么记只能是：" + "、".join(f"{k}（{v}）" for k, v in ACTION_ZH.items())
    row = _row(res, key)
    if row is None:
        return f"这一单的审单详情里没有「{key}」这一项"
    label = row.spec.label
    if action == "fill":
        if not ans["value"]:
            return f"「{label}」没给要填的值"
        if row.spec.kind == "choice" and row.spec.options:
            option, _detail = _option_of(row, ans["value"])
            if not option:
                return f"「{label}」只能选：" + " / ".join(row.spec.options)
    if action == "confirm" and row.status != "inferred":
        return f"「{label}」不是可推断的项，没有可确认的推断值"
    if action == "waive":
        ok, _half, why = actions.waivable(res, row.spec.key)
        if not ok:
            return f"「{label}」这一单不能标不算缺：{why}"
    return ""


def precheck_inbox_answer(conn, args: dict) -> str:
    """弹卡之前认一遍：一条记不了就整趟不做、原因回给模型（别让人确认一个做不成的操作）。"""
    answers = _answers(args)
    if not answers:
        return "没给要记的项"
    res, _order, why = _evaluate(conn, args)
    if why:
        return why
    problems = [p for p in (_problem(res, a) for a in answers) if p]
    return "；".join(problems)


def asks_inbox_answer(conn, args: dict) -> bool:
    """要不要弹卡：撤回、这一单不算缺，或改人已经填过 / 确认过的那一格——弹；填空着的、确认推断的直接做。
    有冲突的那一项（2026-12-12）也弹：几份资料说法不一样，AI 替人挑一个就是改了这一单上写着的东西（铁律 2），
    人点了确认才算定下。"""
    answers = _answers(args)
    if any(a["action"] in _ASKING_ACTIONS for a in answers):
        return True
    res, _order, why = _evaluate(conn, args)
    if why or res is None:
        return True
    for a in answers:
        row = _row(res, a["key"])
        if row is None or row.status in ("manual", "confirmed", "conflict"):
            return True
    return False


def _others_said(row, value: str) -> list:
    """有冲突的那一项：几份资料上写着、和这一次要填的不一样的那几种（`view.said_values`）。"""
    from bll.inbox import view
    from bll.order_assist.items import norm

    if getattr(row, "status", "") != "conflict":
        return []
    option, _detail = _option_of(row, value) if row.spec.kind == "choice" else ("", "")
    mine = {norm(value), norm(option)} - {""}
    return [s.label for s in view.said_values(row) if norm(s.value) not in mine and norm(s.label) not in mine]


def _value_said(row, ans: dict) -> str:
    action = ans["action"]
    if action == "confirm":
        return f"确认：{row.value}"
    if action == "fill":
        said = ans["value"] + (f"：{ans['detail']}" if ans["detail"] else "")
        others = _others_said(row, ans["value"])
        return said + (f"（文件上另写着：{'、'.join(others)}）" if others else "")
    return ACTION_ZH.get(action, action) + (f"：{ans['value']}" if action == "waive" and ans["value"] else "")


#: 确认卡 / 工具条那一句（`brief_inbox_answer`，执行之前算好）算的那一刻每一项文件上写着的几种（`heard`，2026-12-12 复核）：
#: 点了确认之后写进 `seen` 的只认卡上摆过的那几种（`actions.seen_for`）——卡摆出来之后后台才读出来的说法照旧和定下的比冲突
#: （人的一选只定他当时看见的那几种）。按（单, 项, 值）记在这个进程里（不写库），执行时取走；最多留 `_CARD_HEARD_MAX` 条
_CARD_HEARD: dict = {}
_CARD_HEARD_MAX = 200


def _remember_heard(order, row, ans: dict) -> None:
    if order is None or row is None or ans.get("action") != "fill":
        return
    _CARD_HEARD[(int(order["id"]), row.spec.key, str(ans.get("value") or ""))] = tuple(getattr(row, "heard", ()) or ())
    while len(_CARD_HEARD) > _CARD_HEARD_MAX:
        _CARD_HEARD.pop(next(iter(_CARD_HEARD)))


def brief_inbox_answer(conn, args: dict, ctx=None) -> Brief:
    """卡上 / 工具条上那一句：给哪一单的审单详情记几项，下面一项一行「名字：值」。
    顺手记下卡上这几项此刻文件上写着的几种（`_CARD_HEARD`，只在这个进程里）：执行时照它记 `seen`。"""
    answers = _answers(args)
    _order, who = order_arg(conn, args)
    res = order = None
    if conn is not None:
        try:
            res, order, _why = _evaluate(conn, args)
        except Exception:  # noqa: BLE001 - 认不出照参数摆
            res = None
    lines = []
    for a in answers:
        row = _row(res, a["key"]) if res is not None else None
        if row is None:
            lines.append(f"{a['key'] or '未提供'}：{a['value'] or ACTION_ZH.get(a['action'], a['action'])}")
        else:
            _remember_heard(order, row, a)
            lines.append(f"{row.spec.label}：{_value_said(row, a)}")
    said = f"给{who or '这一单'}的审单详情记 {len(answers)} 项。"
    return Brief(said, rows=(Row("哪一单", who or "未提供"),), lines=tuple(lines), unit="项")


def inbox_answer(conn, args: dict) -> str:
    """照用户说的补审单详情几项。几项填写一次写完（`fill_many`），确认 / 不算缺 / 撤回逐项写。"""
    from bll.inbox import actions

    answers = _answers(args)
    if not answers:
        return "没给要记的项"
    res, order, why = _evaluate(conn, args)
    if why:
        return why
    problems = [p for p in (_problem(res, a) for a in answers) if p]
    if problems:
        return "没记：" + "；".join(problems)
    oid = int(order["id"])
    said: list[str] = []
    fills = {}
    labels = {}
    heard = {}
    for a in answers:
        row = _row(res, a["key"])
        if a["action"] != "fill":
            continue
        if row.spec.kind == "choice" and row.spec.options:
            option, detail = _option_of(row, a["value"])
            fills[row.spec.key] = (option, a["detail"] or detail)
        else:
            fills[row.spec.key] = (a["value"], a["detail"])
        labels[row.spec.key] = row.spec.label
        told = _CARD_HEARD.pop((oid, row.spec.key, str(a["value"] or "")), None)
        if told is not None:
            heard[row.spec.key] = list(told)        # 卡上摆过的那几种（`brief_inbox_answer` 记的）
    shown = res
    if fills:
        out = actions.fill_many(oid, shown, fills, labels=labels, heard=heard or None)
        said.append(out.said)
        if out.result is not None:
            shown = out.result
    for a in answers:
        if a["action"] == "fill":
            continue
        row = _row(shown, a["key"]) or _row(res, a["key"])
        if row is None:
            said.append(f"「{a['key']}」没记：这一项不在了")
            continue
        value = row.value if a["action"] == "confirm" else a["value"]
        action = {"clear": "clear"}.get(a["action"], a["action"])
        out = actions.write(oid, shown, row.spec.key, action, value, label=row.spec.label)
        said.append(out.said)
        if out.result is not None:
            shown = out.result
    tail = ""
    try:
        tail = shown.headline()
    except Exception:  # noqa: BLE001
        tail = ""
    return _dump({"结果": "；".join(s for s in said if s), "这一单现在": tail})


def _order_brief(conn, args: dict, verb: str) -> Brief:
    _order, who = order_arg(conn, args)
    return Brief(f"{verb}：{who or '这一单'}。", rows=(Row("哪一单", who or "未提供"),))


def brief_contract_finalize(conn, args: dict, ctx=None) -> Brief:
    """卡上那一句：把哪一单的合同预览放进已制合同。"""
    return _order_brief(conn, args, "把合同预览放进已制合同")


def brief_contract_fill(conn, args: dict, ctx=None) -> Brief:
    return _order_brief(conn, args, "让整理功能填合同预览")


__all__ = ["ACTION_ZH", "ASSIST_WRITE_TOOLS", "asks_inbox_answer", "brief_contract_fill", "brief_contract_finalize",
           "brief_inbox_answer", "inbox_answer", "precheck_inbox_answer"]
