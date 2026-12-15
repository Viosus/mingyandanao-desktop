"""明言AI 提议启用某个助手（2026-12-14 用户第 1、3 条）。

用户原话：「1. 没有在ai会话界面直接进入订单助手的途径。」「3. 当提起任何工作相关的流程的时候，相关的助手已经可以跳出来和用户确认
要不要启用助手了。」

做法（模型判断该提哪个，程序只给工具、核参数——用户 2026-12-14「死板是最大的问题」：不按关键词预选）：
- 工具 `assistant_offer`（常驻，只读，`bll/ai/tools.py`）：模型听出人说的事对得上某个助手（订单助手 = 某一单的审单、出合同、录 ERP
  这一串；总结规则、填设备参数、知识库引导 / 维护、价目表维护、人建的工作模式），而眼前这个对话不在那个助手里时调它；
- handler 在后台线程上核：这个人用得了这个助手（`work_modes.available` 那一份名单，维护模式不提——要口令）、订单助手要认得出
  是哪一单（`tools.find_order_arg`，看不见的单当没有）；核上了往 `ctx.outputs` 交一项 `{"offer": {...}}`，对话页摆一张小卡
  「启用订单助手：客户 · 项目 · 订单号？」两颗键「启用」「不用」（`ui/widgets/assistant_offer.py`）——**人点了才换**，模型不替人换；
- 只在电脑版（`needs_data="desktop"`：网页版没有那张卡，也没有订单助手卡）。
纯 bll、零 Qt。
"""

from __future__ import annotations

#: 订单助手在参数里怎么写都认
_ORDER_KEYS = ("order_flow", "order", "订单助手")
#: 提不了的：普通对话（不是助手）、维护模式（要口令，人自己从「模式切换」进）
_NOT_OFFERED = ("normal", "maintenance")

PROPS = {
    "assistant": {"type": "string",
                  "description": "提哪个助手：order_flow（订单助手，要带 order_no 或 order_id）、rule_learn（总结规则）、"
                                 "plant（填设备参数）、kb_guide（知识库引导）、kb_maintain（知识库维护）、"
                                 "price_maintain（价目表维护）、agent_build（创建助手），"
                                 "或用户自己建的助手的键（custom:<编号>，【他能用的助手】那一段列着）"},
    "order_no": {"type": "string", "description": "订单助手：哪一单（订单号，JX 开头）"},
    "order_id": {"type": "integer", "description": "订单助手：哪一单（没有订单号的单用订单编号）"},
}


def _order_title(order) -> str:
    """那一单叫什么：客户 · 项目 · 订单号（没号写「未提供」）。"""
    def get(key: str) -> str:
        try:
            return str(order[key] or "").strip()
        except (KeyError, IndexError, TypeError):
            return ""

    return " · ".join(x for x in (get("customer"), get("project_name"), get("order_no") or "未提供") if x)


def assistant_offer(conn, args: dict, ctx=None) -> str:
    """核参数，核上了往对话里交一张「启用 X？」的小卡（见文件头）。回给模型的那一句只说摆没摆、为什么没摆。"""
    from bll.ai import work_modes
    from bll.ai.tools import find_order_arg

    args = args if isinstance(args, dict) else {}
    want = str(args.get("assistant") or "").strip()
    if not want:
        return "没说提哪个助手，没有摆卡。"
    outputs = getattr(ctx, "outputs", None)
    if want in _ORDER_KEYS:
        if not work_modes.order_flow_allowed():
            return "这个账号用不了订单助手，没有摆卡。"
        order, why = find_order_arg(conn, args)
        if order is None:
            return f"{why}，没有摆卡。" if why else "认不出是哪一单，没有摆卡。"
        title = _order_title(order)
        offer = {"kind": work_modes.ORDER_FLOW, "name": work_modes.ORDER_FLOW_TITLE, "order_id": int(order["id"]),
                 "title": title}
    else:
        key = work_modes.normalize_key(want)
        if key in _NOT_OFFERED:
            return "这个不是能提的助手，没有摆卡。"
        modes, _why = work_modes.available(conn)
        mode = next((m for m in modes if m.key == key and m.key != work_modes.ORDER_FLOW), None)
        if mode is None:
            return f"这个账号没有「{want}」这个助手，没有摆卡。"
        if ctx is not None and getattr(ctx, "mode", "") == mode.key:
            return f"眼前这个对话已经是「{mode.name}」，没有再摆卡。"
        offer = {"kind": mode.key, "name": mode.name, "order_id": None, "title": ""}
    if outputs is None:
        return "这里摆不了卡。"
    outputs.append({"offer": offer})
    shown = f"「启用{offer['name']}" + (f"：{offer['title']}" if offer["title"] else "") + "」"
    return f"已在对话里摆出{shown}那张卡，用户点「启用」才换过去；接着照常回答他这一句。"
