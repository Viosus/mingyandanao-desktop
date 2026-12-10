"""「AI审单」审几个文件的三步工作流程：每一步做完了怎么算、那一句结果怎么说（2026-11-24，零 Qt）。

用户：「把ai审单界面做成用户可以看到过程的工作流程，先用核对功能确认文件之间信息对称，然后提取信息找出缺少的项，最后工艺审核。
注意，先只对ai审单界面做修改。」拍板：只改电脑版「审几个文件」；第 1 步核对出对不上的**停在第一步等人**，人点「接着审」才往下。

三步：
1. **核对文件**（`bll/check/orchestrate.run_boxes`，一份文件一个框，`cross_box` 两两比；同核对页按框核对，只读、一个字节不写）。
   对不上 = 报告里有分在「要处理的」那一区的发现（`present.bucket_of`，判据同核对页的分区）——有就停下等人；
   这一趟没核成（读不出、出错）不算对不上，照样往下走，原因写在这一步的那一句上。
2. **找缺项**：收件箱那一轮读文件、套检查清单（`bll/inbox/loose` 那一份散件审单，判法一个字不改）；这一步看清单那几组。
3. **工艺审核**：同一轮里后面那一截——不存在的玻璃、工艺审核、工厂能不能做、与内控标准 / 国标不同。

那一句只写结果与数（铁律 12；不写 AI 在干什么，2026-10-15），字在 `bll/widgets/audit_text.py`。
"""

from __future__ import annotations

from bll.widgets import audit_text as at

#: 四种状态（同 `ui/widgets/step_row`）
TODO, NOW, DONE, PROBLEM = "todo", "now", "done", "problem"


def _cfg(cfg):
    if cfg is not None:
        return cfg
    try:
        from bll.check.orchestrate import report_cfg

        return report_cfg()
    except Exception:  # noqa: BLE001 - 配置读不出按缺省分区
        return {}


def problem_findings(report, cfg: dict | None = None) -> list:
    """报告里算「对不上」的那几条：照级别分在「要处理的」那一区的（核对页的分区判据 `present.bucket_of`，error / warning）。
    **不带 rule_id 问**：AI 看出来的 info（「两份说的是一个意思」这类）在核对页一律摆进要处理的、好让人看见，可它不是对不上，
    拿它停下等人就是凭一句「一个意思」把流程卡住。"""
    from bll.check.present import bucket_of

    cfg = _cfg(cfg)
    out = []
    for f in list(getattr(report, "findings", None) or ()):
        sev = getattr(f, "severity", None)
        sev = getattr(sev, "value", sev)
        if bucket_of(str(sev or ""), cfg=cfg) == "todo":
            out.append(f)
    return out


def check_result(run, n_files: int, cfg: dict | None = None) -> tuple[str, str]:
    """第 1 步跑完：(状态, 那一句)。对不上 → problem（停下等人）；没核成 → done（照样往下走）。"""
    report = getattr(run, "report", None)
    if report is None:
        return DONE, at.check_failed(getattr(run, "error", "") or "")
    bad = problem_findings(report, cfg)
    if bad:
        return PROBLEM, at.check_problems(len(bad))
    if int(n_files or 0) < 2:
        return DONE, at.CHECK_SINGLE
    return DONE, at.CHECK_CLEAN


def blocks(status: str) -> bool:
    """这一步的结果要不要停下等人（只有第 1 步对不上才停）。"""
    return status == PROBLEM


def items_result(res) -> tuple[str, str]:
    """第 2 步（清单那几组）：(状态, 那一句)。缺项、有冲突 → problem；不停（拍板只在第 1 步停）。"""
    t = getattr(res, "tally", None)
    if res is None or t is None:
        return TODO, ""
    bits = []
    if t.missing:
        bits.append(f"缺 {t.missing} 项" + (f"（重要 {t.important_missing}）" if t.important_missing else ""))
    if t.conflict:
        bits.append(f"有冲突 {t.conflict} 项")
    if t.to_confirm:
        bits.append(f"待确认 {t.to_confirm} 项")
    if bits:
        return (PROBLEM if (t.missing or t.conflict) else DONE), "、".join(bits)
    if t.optional_missing:
        return DONE, f"{at.ALL_THERE}，可不填的缺 {t.optional_missing} 项"
    return DONE, at.ALL_THERE


def review_result(res) -> tuple[str, str]:
    """第 3 步（工艺那几组）：(状态, 那一句)。不存在的玻璃、外协、要确认、与内控标准 / 国标不同 → problem。"""
    if res is None:
        return TODO, ""
    from bll.inbox.capability import CONFIRM, OK, OUTSOURCE

    bits = []
    if getattr(res, "nonexistent", None):
        from bll.inbox.glass_exists import summary_text

        bits.append(summary_text(res.nonexistent))
    rv, cap = getattr(res, "review", None), getattr(res, "capability", None)
    rows = list(getattr(rv, "rows", None) or ())
    if rows:
        for code, word in ((OUTSOURCE, "外协"), (CONFIRM, "要确认")):
            n = sum(1 for r in rows if getattr(r, "status", "") == code)
            if n:
                bits.append(f"{word} {n} 片")
    elif cap is not None:
        for code, word in ((OUTSOURCE, "外协"), (CONFIRM, "要确认")):
            n = sum(1 for g in (getattr(cap, "groups", None) or ()) if getattr(g, "status", "") == code)
            if n:
                bits.append(f"{word} {n} 种")
    for found, word in ((getattr(res, "internal", None), "与内控标准不同"), (getattr(res, "standards", None), "与国标不同")):
        n = sum(1 for d in (found or ()) if getattr(d, "different", False))
        if n:
            bits.append(f"{word} {n} 处")
    if bits:
        return PROBLEM, "、".join(bits)
    if rows and all(getattr(r, "status", "") == OK for r in rows):
        return DONE, at.REVIEW_FINE
    # 有判断不了的片（多半是设备参数没填全）：照实说几片能做、几片判断不了，不说「都能做」（2026-12-02）
    summary = str(getattr(rv, "summary", "") or "").strip()
    return DONE, summary or "没得判"


__all__ = ["TODO", "NOW", "DONE", "PROBLEM", "problem_findings", "check_result", "blocks", "items_result",
           "review_result"]
