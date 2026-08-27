"""山东冠鲁全套样例的金标准集成测试：解析器 × 核对引擎 联通。

口径：合同↔带价料单的数值对称已人工核实 100% 自洽（8 价档、1283.86㎡、622,384.45 元），
因此对真实数据跑核对引擎，数值类规则必须零错误；复尺闸门必须出现（5 表各 1 条提醒）。
samples/ 不进 git：本机无样例时跳过。
"""

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SAMPLES = ROOT / "samples"
PRICED = SAMPLES / "26.8.13山东冠鲁歇甲城料单带单价.xls"
CONTRACT = SAMPLES / "26.8.13山东冠鲁昌平区北七家镇歇甲庄村(A地块.xls"

pytestmark = pytest.mark.skipif(
    not (PRICED.is_file() and CONTRACT.is_file()), reason="本机无山东冠鲁样例"
)


def test_contract_vs_material_gold() -> None:
    from bll.check.engine import CheckContext, run_checks
    from bll.parsers.xls_contract import parse_contract
    from bll.parsers.xls_material import parse_material_list

    contract = parse_contract(CONTRACT)
    priced = parse_material_list(PRICED)
    report = run_checks(CheckContext(contract=contract, material_lists=[priced]))

    errors = [f for f in report.findings if f.severity == "error"]
    assert errors == [], [f"{f.rule_id}: {f.message}" for f in errors]

    gate = [f for f in report.findings if f.rule_id == "rescale-gate"]
    assert len(gate) == 5  # 5 个工作表各有一条"待现场复尺"备注

    # 有任务单相关规则因缺件产出 info 属正常；info 不影响 passed
    assert report.passed
