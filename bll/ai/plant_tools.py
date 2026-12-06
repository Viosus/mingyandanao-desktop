# -*- coding: utf-8 -*-
"""明言AI「填设备参数」的三个工具（2026-11-15，工具组 `plant`）。

用户：「ai引导填设备参数的工作是要做的，只是现在根本不知道有哪些参数是要问客户要的，对于公司来讲什么是重要的大家也没概念」
→ 联网调研（`docs/设备参数调研/reports/玻璃深加工厂设备参数调研.md`）→ 拍板：问卷答案存知识页、估计值照常判、软上限每台设备都有、
超出 3C 证书范围判要确认、订单上不记外协（厂里有外协专用单）。

- `plant_params`（只读）：设备参数表每一格现在是什么、从哪来（问卷记下的 / 知识库里写的 / 还没填）、第几批问、怎么问；
- `plant_answer`（写）：把内勤的回答记进公司知识「本厂设备参数（问卷记下的）」那一页（`bll/inbox/plant_answers.save`）。
  第一次新建这一页只新增、直接做；之后改这一页（改已有的）弹确认卡、卡上逐格「原值 改成 新值」（铁律 2）；
- `plant_backtest`（只读）：拿最近做完的单子（文件夹里放了已制合同的）按现在的参数逐片重判，列出判成外协 / 要确认 / 判断不了的片，
  和每道工序厂里做过的最大一片——厂里做过的却判外协，多半是参数填小了或填错了。系统里不记哪几片外协（用户拍板：厂里有外协专用单），
  回测只列出来、由内勤对着外协单说是填错了还是那一片本来就外协了。

数都由程序判（`capability.judge_line`），模型只问、转述、把回答交给 `plant_answer`（数在那里由程序换算单位、核类型）。
"""

from __future__ import annotations

import datetime
import json
import logging

_log = logging.getLogger(__name__)

#: 回测最多看几单 / 列几片
_BACKTEST_MAX_ORDERS = 60
_BACKTEST_MAX_ROWS = 40


def _dump(obj) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _table():
    from bll.inbox import plant_answers

    return plant_answers.slots()


def _knowledge_values(conn) -> dict:
    """知识库里读出的那几格：工艺审核存着的那一份（模型复核过的）；还没有就程序直接按格式读一遍（没复核，只当参考）。"""
    from bll.inbox import plant_answers, plant_parse, process_review as pr

    record = pr.stored(conn)
    if isinstance(record, dict) and record.get("values"):
        return dict(record.get("values") or {})
    try:
        from bll.inbox.config import inbox_settings
        from bll.knowledge.sources import load_pages

        pages, _status = load_pages(conn, owner="")
        text, _inc = pr.knowledge_text(inbox_settings(), conn=conn,
                                       pages=[p for p in pages if not plant_answers.is_answer_page(p)])
    except Exception:  # noqa: BLE001
        _log.exception("填设备参数：读知识库出错")
        return {}
    table = _table()
    parsed = plant_parse.parse(text, [s.path for s in table], slots=table)
    raw = {"values": [{"path": p, "value": v, "quote": parsed.quotes.get(p, "")} for p, v in parsed.values.items()]}
    values, _q, _d = pr.gate(raw, table, text)
    return values


def plant_params(conn, args: dict) -> str:
    """设备参数表（只读）。args：batch（1 / 2 / 全部，缺省全部）、only_missing（缺省 true：只列还没填的）、device（设备名或键，可空）。"""
    from bll.errtext import said
    from bll.inbox import plant_answers as pa

    table = _table()
    try:
        page, answered = pa.latest(conn)
    except Exception as exc:  # noqa: BLE001
        return f"读不出问卷那一页：{said(exc)}"
    kb = _knowledge_values(conn)
    batch = str(args.get("batch") or "").strip()
    only_missing = args.get("only_missing", True) not in (False, "false", "否", 0, "0")
    device = str(args.get("device") or "").strip()
    absent = {p.split(".")[1] for p, v in {**kb, **answered}.items() if p.endswith(".present") and v is False}
    rows: list = []
    missing = {1: 0, 2: 0}
    for slot in table:
        parts = slot.path.split(".")
        dev = parts[1] if parts[0] == "equipment" else ""
        if dev in absent and not slot.path.endswith(".present"):
            continue                                  # 没有这台设备，它的参数不用问
        if slot.path in answered:
            value, where = answered[slot.path], "问卷" + ("" if page is None or page.status == "confirmed" else "（待确认）")
        elif slot.path in kb:
            value, where = kb[slot.path], "知识库"
        else:
            value, where = None, "还没填"
            missing[slot.batch] += 1
        if batch in ("1", "2") and str(slot.batch) != batch:
            continue
        if only_missing and value is not None:
            continue
        if device and device not in slot.title and device != dev:
            continue
        rows.append({"path": slot.path, "名字": slot.title, "现在": pa.shown(slot, value), "从哪来": where,
                     "第几批": slot.batch, "单位": slot.unit or ("能 / 不能" if slot.kind == "flag" else ""),
                     "怎么问": slot.ask or ""})
    out = {"第一批还没填": missing[1], "第二批还没填": missing[2], "问卷那一页": pa.TITLE if page else "还没建",
           "列出": len(rows), "参数": rows[:150]}
    if len(rows) > 150:
        out["还有"] = f"{len(rows) - 150} 格没列出（缩小 batch / device 再查）"
    return _dump(out)


def plant_answer(conn, args: dict) -> str:
    """记下回答（写）。args：answers（[{path, value}]，path 照 plant_params 交回的抄）。"""
    from bll.inbox import plant_answers as pa
    from bll.knowledge.sources import current_proposer_label

    answers = args.get("answers")
    if not isinstance(answers, list) or not answers:
        return "参数缺失：answers（[{path, value}]），没有记。"
    _ok, said = pa.save(conn, answers, updated_by=current_proposer_label())
    return said


def plant_answer_asks(conn, args: dict) -> bool:
    """第一次新建那一页只新增（不弹卡）；那一页已经在了就是改（弹卡）。判不出一律弹卡。"""
    from bll.knowledge import store
    from bll.inbox import plant_answers as pa

    try:
        page, said = store.find_by_slug(conn, "", pa.SLUG)
    except Exception:  # noqa: BLE001
        return True
    return bool(said) or page is not None


def brief_plant_answer(conn, args: dict, ctx=None):
    """「记设备参数」那一句（`ToolSpec.brief`，2026-12-06）：往公司知识那一页里记几格，逐格一行「名字：原值 改成 新值」
    ——并法就是 `plant_answers.save` 用的那一份 `merge`。那一页读不出来时只说要记几项。"""
    from bll.ai.tool_brief import Brief
    from bll.inbox import plant_answers as pa

    where = f"公司知识「{pa.TITLE}」"
    answers = args.get("answers")
    if not isinstance(answers, list) or not answers:
        return Brief(said=f"往{where}里记设备参数（没给要记哪几格）。", unit="格")
    try:
        _page, current = pa.latest(conn)
        _merged, changes, problems = pa.merge(current, answers)
    except Exception:  # noqa: BLE001 - 那一页读不出来：照参数说要记几项
        return Brief(said=f"往{where}里记 {len(answers)} 项设备参数。", unit="格")
    lines = tuple(pa.change_lines(changes))
    bad = f"另有 {len(problems)} 项记不了。" if problems else ""
    if not lines:
        why = f"{len(problems)} 项都记不了。" if problems else "和已经记下的一样，没有要改的。"
        return Brief(said=f"往{where}里记设备参数：{why}", unit="格")
    return Brief(said=f"往{where}里记 {len(lines)} 格。{bad}", lines=lines, unit="格")


def _done_orders(conn, days: int, limit: int) -> list[int]:
    from bll.store.customer_overview import FINAL_CONTRACT_KIND
    from bll import clock

    since = (clock.now() - datetime.timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    rows = conn.execute(
        "SELECT order_id, MAX(created_at) AS at FROM files WHERE doc_kind = ? AND order_id IS NOT NULL"
        " AND created_at >= ? GROUP BY order_id ORDER BY at DESC", (FINAL_CONTRACT_KIND, since)).fetchall()
    return [int(r["order_id"]) for r in rows][:limit]


def plant_backtest(conn, args: dict) -> str:
    """拿做完的单子回测（只读）。args：days（看最近几天放了已制合同的单，缺省 180）、limit（最多几单，缺省 30）。"""
    from bll.errtext import said
    from bll.inbox import evidence, plant_answers as pa, process_review as pr, service
    from bll.inbox.capability import CONFIRM, OK, OUTSOURCE, UNKNOWN
    from bll.inbox.glass_spec import read as read_spec

    try:
        days = max(1, min(730, int(args.get("days") or 180)))
        limit = max(1, min(_BACKTEST_MAX_ORDERS, int(args.get("limit") or 30)))
    except (TypeError, ValueError):
        return "参数不对：days、limit 要是数。"
    try:
        from bll.knowledge.sources import load_pages

        oids = _done_orders(conn, days, limit)
        pages, _status = load_pages(conn, owner="")
        record = pr.stored(conn) or {"ok": False}
        answers, _q, version = pa.effective(pages)
        record = pr.overlay(record, answers, version)          # 刚记下的答案也算上（只在这一次里，不存）
    except Exception as exc:  # noqa: BLE001
        return f"回测没跑成：{said(exc)}"
    if not oids:
        return f"最近 {days} 天没有放了已制合同的单子，没得回测。"
    counts = {OK: 0, OUTSOURCE: 0, CONFIRM: 0, UNKNOWN: 0}
    flagged: list = []
    missing: dict = {}
    biggest: dict = {}
    judged = 0
    for oid in oids:
        try:
            data = evidence.load(conn, oid)
            if data is None:
                continue
            result = service.evaluate(conn, oid, data=data)
            if result is None or not result.products:
                continue
            rv = pr.review(data, result.items, result.products, record, result.capability, said=result.requirements)
        except Exception:  # noqa: BLE001 - 一单出岔子不拦别的单
            _log.exception("回测第 %s 单出错", oid)
            continue
        if rv is None:
            continue
        judged += 1
        order = data.order or {}
        name = (str(order.get("order_no") or "").strip()
                or " ".join(x for x in (str(order.get("customer") or ""), str(order.get("project_name") or "")) if x)
                or f"编号 {oid}")
        for t in rv.missing:
            missing[t] = missing.get(t, 0) + 1
        for r in rv.rows:
            counts[r.status] = counts.get(r.status, 0) + 1
            if r.status != OK and len(flagged) < _BACKTEST_MAX_ROWS:
                flagged.append({"订单": name, "编号": r.no, "尺寸": r.size, "配置": r.name or "未提供",
                                "判成": r.status_zh, "理由": "；".join(r.reasons) or "未提供"})
            spec = read_spec(r.name or "")
            proc = spec.process or "读不出配置"
            try:
                w, h = (float(x) for x in r.size.replace(" ", "").split("×"))
            except ValueError:
                continue
            long_, short = max(w, h), min(w, h)
            top = biggest.setdefault(proc, {"最长边": 0.0, "最宽短边": 0.0, "最厚": 0.0})
            top["最长边"] = max(top["最长边"], long_)
            top["最宽短边"] = max(top["最宽短边"], short)
            if spec.panes:
                top["最厚"] = max(top["最厚"], max(float(p.thickness_mm) for p in spec.panes))
    if not judged:
        return f"最近 {days} 天放了已制合同的 {len(oids)} 单里，没有一单读得出逐片尺寸，没得回测。"
    total = sum(counts.values())
    out = {"看了几单": judged, "一共几片": total,
           "能做": counts[OK], "外协": counts[OUTSOURCE], "要确认": counts[CONFIRM], "判断不了": counts[UNKNOWN],
           "判成外协、要确认、判断不了的片": flagged,
           "缺的参数（几单用到了）": dict(sorted(missing.items(), key=lambda kv: -kv[1])[:20]),
           "每种玻璃厂里做过的最大一片": {k: {kk: int(vv) if vv == int(vv) else vv for kk, vv in v.items()}
                                     for k, v in biggest.items()}}
    if counts[OUTSOURCE] + counts[CONFIRM] + counts[UNKNOWN] > len(flagged):
        out["没列出的"] = f"另有 {counts[OUTSOURCE] + counts[CONFIRM] + counts[UNKNOWN] - len(flagged)} 片没列出"
    return _dump(out)


__all__ = ["plant_params", "plant_answer", "plant_answer_asks", "brief_plant_answer", "plant_backtest"]
