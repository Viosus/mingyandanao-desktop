"""半自动流水线第一节：导入成功后自动接力（用户反馈 v0.4 第 4 条）。

用户的方向：「最终是从 sales 那边拿到各种格式的客户订单以后自动生成合同
（除了盖章）」。2026-08-30 拍板本轮做第一节——**导入之后自动做「读 + 算」**，
每步中文报告、出错即停；任何落库/产文件仍要人确认：

    导入成功 ──→ 自动跑核对（run_check_from_db，会落一次 check_run）
        └─ 有错误 → 停：先处理错误再往下
        └─ 无错误 → 自动试算报价（quote_for_order，**纯计算不落库**）
              └─ 算得出 → 建议「打开合同表单预填」（按钮，人点了才开）
              └─ 算不出 → 如实报缺什么，不猜价（铁律 3）

**流水线不越权**：自动的只有核对与试算；生成合同、存正式报价、改任何数据
都在人点确认之后。这是通往全自动的第一节，后面的路（sales 源文件夹自动监听、
合同 docx 草稿自动产出）见实施计划 v0.5 展望。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field


@dataclass
class PipelineOutcome:
    """一次接力的结果：逐步的中文报告 + 下一步建议。"""

    steps: list[str] = field(default_factory=list)
    #: 建议动作："open_contract_form" 或空串（没有建议就不硬凑）。键上只写名字（「打开合同表单」，
    #: 对话页自己摆）；原先另有 `suggestion_label`（「打开合同表单（已按库里的数据预填）」），
    #: 2026-09-28 起界面不用、2026-10-15 删了
    suggestion: str = ""
    #: 核的是哪一单、核出几处错误（2026-11-08 agent 层：错误数拼成一条待办的提议）
    order_id: int | None = None
    errors: int = 0
    #: 这一趟要提的待办（`bll/agent/proposals.Proposal.to_dict()`，已过账、同一件事不再提）；对话页交给壳层记成待办
    proposals: list = field(default_factory=list)


def after_import(conn: sqlite3.Connection,
                 order_id: int | None = None) -> PipelineOutcome:
    """导入成功后的自动接力。绝不抛——任何一步炸了都收进报告里如实说。"""
    out = PipelineOutcome(order_id=int(order_id) if order_id is not None else None)

    # 第 1 步：核对
    try:
        from bll.check.from_db import run_check_from_db

        run_id, said = run_check_from_db(conn, order_id)
    except Exception as exc:  # noqa: BLE001 - 细节进日志，报告给人话
        import sys

        print(f"[pipeline] 自动核对异常: {exc!r}", file=sys.stderr, flush=True)
        # 2026-09-28 铁律 12：每一步只说结果与原因（对话页逐条摆成一行）；
        # 原先接的「请到核对页…」「去报价页…」「点下面的按钮…」这些下一步都删了
        out.steps.append("自动核对没跑成（内部出错）。")
        return out
    out.steps.append(f"已自动核对:{said}")
    if run_id is None:
        return out

    n_err = conn.execute(
        "SELECT COUNT(*) FROM check_findings WHERE check_run_id = ?"
        " AND severity = 'error' AND dismissed = 0", (run_id,)).fetchone()[0]
    out.errors = int(n_err or 0)
    if n_err:
        out.steps.append(f"核对有 {n_err} 个错误，流水线停在这里。")
        if order_id is not None:
            # 提议（2026-11-08 agent 层）：核出错误写成一条待办，一单一种事只提一次。提不成不拦接力
            try:
                from bll.agent import proposals

                out.proposals = [p.to_dict() for p in proposals.offer_check(conn, order_id, out.errors)]
            except Exception as exc:  # noqa: BLE001
                import sys

                print(f"[pipeline] 提议没记下: {exc!r}", file=sys.stderr, flush=True)
        return out

    # 第 2 步：报价试算（纯计算不落库）
    try:
        from bll.check.from_db import pick_order_id
        from bll.pricing.engine import quote_for_order

        oid = order_id if order_id is not None else pick_order_id(conn)
        if oid is None:
            out.steps.append("库里没有订单，报价这步跳过。")
            return out
        quote = quote_for_order(conn, oid)
    except Exception as exc:  # noqa: BLE001
        import sys

        print(f"[pipeline] 自动试算异常: {exc!r}", file=sys.stderr, flush=True)
        out.steps.append("报价试算没跑成（内部出错）。")
        return out

    needs = [ln for ln in quote.lines if getattr(ln, "needs_input", False)]
    if not quote.lines:
        out.steps.append("报价试算:没有可计价的料单行。")
        return out
    if needs:
        # 算不出的行不猜价，整单合计也不给（v0.2 拍板口径）
        out.steps.append(
            f"报价试算:{len(quote.lines)} 行里有 {len(needs)} 行算不出"
            "（缺价目表匹配或参数），没有给合计。")
        return out

    total = getattr(quote, "total_amount", None)
    out.steps.append(
        "报价试算完成:全部 "
        f"{len(quote.lines)} 行都算得出"
        + (f"，合计 {total:,.2f} 元" if isinstance(total, (int, float)) else "")
        + "。")
    # 2026-10-15 用户：界面上不留提醒（铁律 12 延伸）——合计后面那句「（试算结果，未存为正式报价）」删了；
    # 试算不落库这件事本身没变（`quote_for_order` 纯计算）

    # 第 3 步：建议开合同表单（不自动开——产文件要人发起）
    out.suggestion = "open_contract_form"
    out.steps.append("核对无错误、报价算得平。")
    return out
