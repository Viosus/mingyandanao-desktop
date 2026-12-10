"""跨文件核对引擎：合同 × 料单 × 任务单 的确定性交叉校验入口。

定位：核对页/AI 工具层只调 `run_checks(ctx)`；规则实现与注册表在 bll/check/rules.py，
规则开关/severity/容差全部在 config/check_rules.yaml（缺省时现读 load_check_rules()，
真配置缺失自动回落 example，改完即生效，不缓存）。

口径（2026-08-26 拍板）：
- 缺件（如没有合同）→ 对应规则产出 severity=info 的「未提供，无法核对」发现，
  绝不静默跳过装没事（铁律 3）；
- passed = 无 error 级发现（warning/info 不拦截）；
- summary 用中文人话汇总（如「核对 N 条规则，发现 2 处错误、1 处提醒」）；
- findings 顺序按注册表顺序（rescale-gate 那条置顶闸门 2026-09-15 已按用户要求删除）。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from bll.check.rules import RULES
from bll.config import load_check_rules
from schemas.order import (CheckFinding, CheckReport, CheckTally, Contract,
                          MaterialList, TaskSheet)


@dataclass
class CheckContext:
    """一次核对的输入集合；哪份单据缺席就留 None/空列表，规则会如实报「未提供」。

    `drawings` 是 2026-08-30 加的（用户第 9 条：「核对需要核对的是客户或者销售给的
    图纸和料单」）——在此之前图纸完全不参与核对，drawing-ref 规则对的是任务单与
    料单两份**文字单据**，从不碰图纸文件。元素是 `bll.drawings.AnyDrawing`
    （统一入口 `open_any_drawing` 的产物，DWG/DXF/PDF/图片都认），
    读不出内容的（readable=False）也进列表，规则会如实说它没参与。
    """

    contract: Contract | None = None
    material_lists: list[MaterialList] = field(default_factory=list)
    task_sheets: list[TaskSheet] = field(default_factory=list)
    drawings: list = field(default_factory=list)   # list[bll.drawings.AnyDrawing]

    #: 规则往这里记「这一次真比了多少项」（`rules.tally()` 写，`run_checks` 收走）。
    #: 放在输入对象上是为了**不动规则的签名**——十条规则、两个入口、几十个用例
    #: 都按 `fn(ctx, params) -> list[CheckFinding]` 写着，改签名的代价远大于这件事本身。
    #: 规则不报就没有这一条，报告那边照旧说「跑完没报问题」，不反推（铁律 3）。
    tally: dict = field(default_factory=dict)
    #: 看这份报告的人看不看得到单价与金额（2026-11-24）：False 时合同与料单对账那一条的价档、金额不核、不写一个数
    #: （铁律：低权限账号不显示单价与金额）。缺省 True：按库里那一单核对、老用例行为不变；按框核对由 `run_box_check` 设
    money_ok: bool = True


def run_checks(ctx: CheckContext, rules_cfg: dict | None = None) -> CheckReport:
    """跑全部启用的规则，汇总为 CheckReport。

    rules_cfg 传 None 时现读 config/check_rules.yaml（回落 example）。
    结构：{"rules": {rule_id: {enabled/severity/容差参数...}}}。
    YAML 里没写的规则按启用处理（参数缺失会产出 info 级说明，不猜默认值）。
    """
    cfg = rules_cfg if rules_cfg is not None else load_check_rules()
    rules_section = (cfg or {}).get("rules") or {}

    findings: list[CheckFinding] = []
    checked: list[str] = []
    ctx.tally.clear()           # 同一个 ctx 跑第二遍时不许把上一遍的计数留着
    for rule_id, fn in RULES.items():
        params = rules_section.get(rule_id) or {}
        if not params.get("enabled", True):
            continue
        checked.append(rule_id)
        findings.extend(fn(ctx, params))

    summary, passed = summarize(findings, checked)
    return CheckReport(findings=findings, checked_rules=checked,
                       passed=passed, summary=summary,
                       tallies=collect_tallies(ctx))


def collect_tallies(ctx: CheckContext) -> list[CheckTally]:
    """把 `ctx.tally` 里规则记下的计数收成 `CheckTally` 列表（按规则注册表顺序）。

    只搬运，不换算、不补默认值——规则没记的规则就没有这一条。
    """
    out: list[CheckTally] = []
    for rule_id in RULES:
        got = ctx.tally.get(rule_id)
        if not isinstance(got, dict):
            continue
        out.append(CheckTally(rule_id=rule_id,
                              compared=int(got.get("compared") or 0),
                              skipped=int(got.get("skipped") or 0),
                              unit=str(got.get("unit") or "项"),
                              note=str(got.get("note") or "")))
    return out


def summarize(findings: list[CheckFinding],
              checked: list[str]) -> tuple[str, bool]:
    """(中文汇总, passed)。**口径只有一份**——按框核对（`bll/check/from_files.py`）
    把引擎的发现与跨框比对的发现并起来之后要重算一次汇总，两处算法必须是同一个函数，
    否则同一批发现在两个入口能报出两句不一样的话。"""
    n_err = sum(1 for f in findings if f.severity == "error")
    n_warn = sum(1 for f in findings if f.severity == "warning")
    n_info = sum(1 for f in findings if f.severity == "info")
    parts: list[str] = []
    if n_err:
        parts.append(f"{n_err} 处错误")
    if n_warn:
        parts.append(f"{n_warn} 处提醒")
    if n_info:
        parts.append(f"{n_info} 处说明")
    if parts:
        return f"核对 {len(checked)} 条规则，发现 " + "、".join(parts) + "。", n_err == 0
    return f"核对 {len(checked)} 条规则，全部通过。", True
