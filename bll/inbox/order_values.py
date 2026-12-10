"""这一单审单详情里某一格最可信的值（2026-12-02）。零 Qt、零模型。

用户 2026-12-02：「录入erp时，已经在审单详情里写过的业务员姓名根本没有自动写上」「系统性查找审单详情和几个导出功能和格式转化功能的
交互问题，我怀疑它和录入erp的功能根本就没有接通」。查下来录进 ERP 那一条一处都不读审单详情，资源页表单预填也不读；
整理页那一份走的是 `handoff`（拼成临时信息给模型看）。别的地方要「这一单某一格」时一律走这里，不各写一份。

先后（`order_values`）：
1. **人在审单详情里填的、确认的**（`answers` 那一格 fill / confirm）——哪怕和某一份原件对不上（页签上那一行是「有冲突」），
   人填的就是这一单要的。选择题写问卷上的选项名（「（附位置）」这类括号去掉）、选了「其他 / 是」又写了具体的只写具体那一句。
2. **有着落的**（已收到 / 人工填写 / 已确认）——`handoff.item_value` 那一份（可推断、有冲突、没收到一律不给；
   出处是「订单信息」、按玻璃配置推出来的不给）。
没有就不给，一个值都不补（铁律 3）。

回 {键: (值, 出处)}，出处是「审单详情」——给人看的数据（录单窗那一格旁边、结果里），不是提示。
"""

from __future__ import annotations

SOURCE = "审单详情"


def _manual_text(spec, cell: dict) -> str:
    from bll.inbox import handoff

    value = str(cell.get("value") or "").strip()
    detail = str(cell.get("detail") or "").strip()
    if not value:
        return ""
    if spec is not None and getattr(spec, "kind", "") == "choice":
        option = handoff._OPTION_NOTE_RE.sub("", value).strip() or value
        text = handoff._with_detail(option, detail)
        return "" if text in handoff._VAGUE_OPTIONS else text
    return f"{value}：{detail}" if detail else value


def evaluate(conn, order_id: int):
    """零模型算这一单的收件结论（同 `handoff.for_order`：收件规则、收件检查项一起套）。库里没有这一单回 None。"""
    from bll.inbox import policy, service
    from bll.inbox.config import inbox_settings

    rules = policy.load(conn)
    settings = rules.settings or inbox_settings()
    return service.evaluate(conn, int(order_id), settings=settings, rules=rules), settings


def order_values(conn, order_id, keys=None, *, result=None, settings=None) -> dict:
    """{项的键: (值, 出处)}。`keys` 不给 = 全部；`result` / `settings` 给了就不再算一遍（调用方手上已经有收件结论）。
    读不出（库连不上、这一单不在）回 {}，不抛——这里只是补空格，补不上照旧。"""
    try:
        oid = int(order_id)
    except (TypeError, ValueError):
        return {}
    if oid <= 0:
        return {}
    wanted = set(keys) if keys else None
    from bll.inbox import answers, handoff

    try:
        if result is None:
            result, settings = evaluate(conn, oid)
    except Exception:  # noqa: BLE001 - 算不出收件结论就只看人填的那几格
        import logging

        logging.getLogger(__name__).warning("审单详情读不出：订单 %s", oid, exc_info=True)
        result = None
    specs = {}
    out: dict = {}
    for item in (getattr(result, "items", None) or []):
        spec = getattr(item, "spec", None)
        key = str(getattr(spec, "key", "") or "")
        if not key or (wanted is not None and key not in wanted):
            continue
        specs[key] = spec
        try:
            text = handoff.item_value(item, settings or {})
        except Exception:  # noqa: BLE001 - 一项拼不出就不给这一项
            text = ""
        if text:
            out[key] = (text, SOURCE)
    try:
        cells = answers.load(conn, oid)
    except Exception:  # noqa: BLE001
        cells = {}
    for key, cell in cells.items():
        if wanted is not None and key not in wanted:
            continue
        if str(cell.get("mode") or "") not in (answers.FILL, answers.CONFIRM):
            continue
        text = _manual_text(specs.get(key), cell)
        if text:
            out[key] = (text, SOURCE)            # 人填的压过原件读到的
    return out


def value_of(values: dict, key: str) -> str:
    """`order_values` 那一份里这一格的值（没有回空串）。"""
    got = values.get(key) if isinstance(values, dict) else None
    return str(got[0]).strip() if got else ""


__all__ = ["SOURCE", "evaluate", "order_values", "value_of"]
