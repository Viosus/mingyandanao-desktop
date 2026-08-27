"""跨文件核对引擎：合同 × 料单 × 任务单 的确定性交叉校验入口。

定位：核对页/AI 工具层只调 `run_checks(ctx)`；规则实现与注册表在 bll/check/rules.py，
规则开关/severity/容差全部在 config/check_rules.yaml（缺省时现读 load_check_rules()，
真配置缺失自动回落 example，改完即生效，不缓存）。

口径（2026-08-26 拍板）：
- 缺件（如没有合同）→ 对应规则产出 severity=info 的「未提供，无法核对」发现，
  绝不静默跳过装没事（铁律 3）；
- passed = 无 error 级发现（warning/info 不拦截）；
- summary 用中文人话汇总（如「核对 10 条规则，发现 2 处错误、1 处提醒」）；
- findings 顺序按注册表顺序：rescale-gate（复尺闸门）置顶。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from bll.check.rules import RULES
from bll.config import load_check_rules
from schemas.order import CheckFinding, CheckReport, Contract, MaterialList, TaskSheet


@dataclass
class CheckContext:
    """一次核对的输入集合；哪份单据缺席就留 None/空列表，规则会如实报「未提供」。"""

    contract: Contract | None = None
    material_lists: list[MaterialList] = field(default_factory=list)
    task_sheets: list[TaskSheet] = field(default_factory=list)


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
    for rule_id, fn in RULES.items():
        params = rules_section.get(rule_id) or {}
        if not params.get("enabled", True):
            continue
        checked.append(rule_id)
        findings.extend(fn(ctx, params))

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
        summary = f"核对 {len(checked)} 条规则，发现 " + "、".join(parts) + "。"
    else:
        summary = f"核对 {len(checked)} 条规则，全部通过。"

    return CheckReport(findings=findings, checked_rules=checked,
                       passed=(n_err == 0), summary=summary)
