"""对话里用一句话改收件核对的规矩（2026-10-18，`bll/inbox/plain`）。

两个工具，登记在 `bll/ai/tools.TOOLS`、「知识库与规则」那一组：
- `inbox_rule_draft`（只读）：把用户那一句交给同一套翻译与核对，交回程序读到的那一句大白话、试跑、存不进去的原因，
  以及一份结构化的草稿；给了 `order_no`（订单号；还没有订单号的单给 `order_id`）就带着那一单的数据
  （「只这一单不算缺」要它）。要花一次模型调用。
- `inbox_rule_save`（写操作，过确认卡片）：把草稿原样交回来，程序**重新认一遍**（零模型）再存；卡片上摆的就是那一句
  大白话（`brief`）；认不出、存不进去的拦在卡片之前（`precheck`），原因回给模型。
页签那一侧（资源页 AI收件箱）走的是同一个模块，两边同一句话得出同一个结果。
"""

from __future__ import annotations

import json

from bll.ai.tool_brief import Brief, Row, order_arg


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


def _who() -> str:
    try:
        from bll.knowledge.sources import current_proposer_label

        return f"对话（{current_proposer_label()}）"
    except Exception:  # noqa: BLE001
        return "对话"


def _order_of(conn, args: dict) -> tuple:
    """(这一单的数据, 订单 id, 找不到时那一句)。order_no / order_id 都没给就 (None, None, "")。"""
    from bll.ai.tools import find_order_arg
    from bll.inbox import plain, policy, service

    if not str(args.get("order_no") or "").strip() and args.get("order_id") in (None, ""):
        return None, None, ""
    order, why = find_order_arg(conn, args)
    if order is None:
        return None, None, why
    res = service.evaluate(conn, int(order["id"]), rules=policy.load(conn))
    return plain.order_ctx(res), int(order["id"]), ""


def _draft_of(conn, args: dict, *, ask: bool, ctx=None):
    """(草稿, 订单 id, 拦下的那一句)。`ask=True` 问模型翻译；False 按交回来的草稿重新认。"""
    from bll.inbox import plain, policy

    order, oid, why = _order_of(conn, args)
    if why:
        return None, None, why
    pol = policy.load(conn)
    if ask:
        d = plain.draft(str(args.get("text") or ""), pol=pol, settings=pol.settings, order=order, who=_who(),
                        should_stop=getattr(ctx, "should_stop", None))
    else:
        d = plain.from_args(args, pol, settings=pol.settings, order=order, who=_who())
    return d, oid, ""


def inbox_rule_draft(conn, args: dict, ctx=None) -> str:
    """一句话 → 程序读到的那一份（只读）。"""
    from bll.inbox import plain

    if not str(args.get("text") or "").strip():
        return "参数缺失：text（用户那一句）"
    d, _oid, why = _draft_of(conn, args, ask=True, ctx=ctx)
    if why:
        return why
    out = {"种类": plain.KIND_ZH.get(d.kind, d.kind), "读到的": d.readout or "未提供"}
    if d.trial:
        out["试跑"] = list(d.trial)
    if d.question:
        out["要问用户的"] = d.question
    if d.problems:
        out["存不进去"] = [str(p) for p in d.problems]
    if d.ok:
        draft = d.to_args()
        if args.get("order_no"):
            draft["order_no"] = str(args.get("order_no"))
        elif args.get("order_id") not in (None, ""):
            draft["order_id"] = args.get("order_id")
        out["草稿"] = draft
        out["怎么存"] = "把「读到的」那一句念给用户听，他点头了再把「草稿」原样交给 inbox_rule_save（一字不改）"
    return _dump(out)


def inbox_rule_save(conn, args: dict, ctx=None) -> str:
    """把草稿存进去（写操作）。程序重新认一遍再存，认不出就不存。"""
    from bll.inbox import plain

    d, oid, why = _draft_of(conn, args, ask=False, ctx=ctx)
    if why:
        return why
    if not d.ok:
        return "没存：" + ("；".join(str(p) for p in d.problems) or d.question or "这一份认不出")
    ok, said = plain.commit(conn, d, who=_who(), order_id=oid)
    return said if ok else f"没存：{said}"


def brief_inbox_rule_save(conn, args: dict, ctx=None) -> Brief:
    """确认卡上那一句（`ToolSpec.brief`）：就是程序照草稿重新认出来的那一句大白话（与 handler 同一份 `_draft_of`），
    下面逐条摆试跑。认不出的（弹卡前的检查那一道已经拦了）只说没认出来。"""
    try:
        d, _oid, why = _draft_of(conn, args, ask=False)
    except Exception as exc:  # noqa: BLE001 - 认不出就只说没认出来
        import sys

        print(f"[inbox-tools] 确认卡上认草稿出错: {exc!r}", file=sys.stderr, flush=True)
        d, why = None, "认不出"
    if why or d is None or not str(d.readout or "").strip():
        return Brief("存一条收件规矩（这一份没认出来）。")
    said = str(d.readout).strip()
    if said[-1] not in "。！？":
        said += "。"
    _order, who = order_arg(conn, args)
    return Brief(said, rows=(Row("哪一单", who),), lines=tuple(str(t) for t in d.trial if str(t).strip()), unit="条")


def precheck_inbox_rule_save(conn, args: dict) -> str:
    """弹卡之前认一遍：认不出、存不进去的回原因，不弹卡。"""
    d, _oid, why = _draft_of(conn, args, ask=False)
    if why:
        return why
    if not d.ok:
        return "这一份存不了：" + ("；".join(str(p) for p in d.problems) or d.question or "认不出要改什么")
    return ""


__all__ = ["inbox_rule_draft", "inbox_rule_save", "brief_inbox_rule_save", "precheck_inbox_rule_save"]
