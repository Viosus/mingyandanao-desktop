"""跨文件核对引擎：合同 × 料单 × 任务单 的确定性交叉校验入口。

定位：核对页/AI 工具层只调 `run_checks(ctx)`；规则实现与注册表在 bll/check/rules.py，
规则开关/severity/容差全部在 config/check_rules.yaml（缺省时现读 load_check_rules()，
真配置缺失自动回落 example，改完即生效，不缓存）。

口径（2026-08-26 拍板）：
- 缺件（如没有合同）→ 对应规则产出 severity=info 的「未提供，无法核对」发现，
  绝不静默跳过装没事（铁律 3）；
- passed = 无 error 级发现（warning/info 不拦截）；
- summary 用中文人话汇总（如「核对 N 条规则，发现 2 处错误、1 处提醒」）；
- findings 顺序按注册表顺序：rescale-gate（复尺闸门）置顶。
"""

from __future__ import annotations

from dataclasses import dataclass, field

from bll.check.rules import RULES
from bll.config import load_check_rules
from schemas.order import CheckFinding, CheckReport, Contract, MaterialList, TaskSheet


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

    summary, passed = summarize(findings, checked)
    return CheckReport(findings=findings, checked_rules=checked,
                       passed=passed, summary=summary)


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


def highlights(findings, *, limit: int = 4) -> list[str]:
    """把发现按规则归组，给出「哪一类、几处、举个例」——一眼能看出问题在哪儿。

    2026-09-11 用户：「核对功能没有出总结，很难一眼看出问题在哪里」。原先只有
    `summarize()` 那句计数（「发现 12 处错误、3 处提醒」），人还得自己去表里一行行翻
    才知道错在尺寸、面积还是图号。这里只做**归组与举例**，不重算对错、不改判严重度
    ——数字与措辞全用发现本身带的，一个字不编（铁律 3）。

    错误排在提醒前面，同级按条数多的在前；每组带一个真实例子（`where_text` 指到哪一片）。
    """
    order = {"error": 0, "warning": 1, "info": 2}

    def get(f, *names: str) -> str:
        """发现有两种形态：引擎里是 CheckFinding（出处字段叫 `where`），
        从库里取出来是字典（列名叫 `where_text`）。两边都要认。"""
        for name in names:
            value = f.get(name) if isinstance(f, dict) else getattr(f, name, None)
            if value:
                return str(value).strip()
        return ""

    groups: dict[str, list] = {}
    for f in findings:
        groups.setdefault(get(f, "rule_id"), []).append(f)

    def sort_key(item):
        rid, fs = item
        worst = min(order.get(get(f, "severity") or "error", 3) for f in fs)
        return (worst, -len(fs), rid)

    from bll.check.rules import rule_title

    out: list[str] = []
    for rid, fs in sorted(groups.items(), key=sort_key)[:limit]:
        head = f"{rule_title(rid)} {len(fs)} 处"
        bits = [b for b in (get(fs[0], "where", "where_text"), get(fs[0], "message")) if b]
        out.append(f"{head}（例：{'，'.join(bits)}）" if bits else head)
    left = len(groups) - len(out)
    if left > 0:
        out.append(f"另有 {left} 类没列出来，见下面的发现表")
    return out
