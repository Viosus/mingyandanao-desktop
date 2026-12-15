"""样例导入 CLI：把 samples/ 的山东冠鲁全套单据解析入库并跑一次核对。

用法（在仓库根目录）：
    .venv\\Scripts\\python.exe tools\\import_samples.py [--db 路径]

导入内容：
    带价料单 + 提料分单（`bll/formats/column_map`：客户的表头没记过的问一次模型）、加工承揽合同（xls_contract）、
    ReportServer.pdf 380 张生产任务单（pdf_task_sheet），随后 run_checks 出核对报告。
扫描版回传合同只登记档案不解析（电子原件就是合同 XLS，扫描件仅作签章凭证）。
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.check.engine import CheckContext, run_checks  # noqa: E402
from bll.parsers.pdf_task_sheet import parse_task_sheets  # noqa: E402
from bll.parsers.xls_contract import parse_contract  # noqa: E402
from bll.formats import column_map  # noqa: E402
from bll.store import db, stores  # noqa: E402

SAMPLES = ROOT / "samples"

PRICED_LIST = SAMPLES / "26.8.13山东冠鲁歇甲城料单带单价.xls"
CONTRACT = SAMPLES / "26.8.13山东冠鲁昌平区北七家镇歇甲庄村(A地块.xls"
SCAN_PDF = SAMPLES / "26.8.17山东冠鲁回传合同.pdf"
SPLIT_LIST = (
    SAMPLES / "T6-01 玻璃提料单-0804" / "T6-01 玻璃提料单-0804"
    / "T6-01 玻璃提料单-分单-0804.xls"
)
REPORT_PDF = SAMPLES / "ReportServer.pdf"


def _material(conn, path: Path):
    """客户料单经 `column_map`（与导入同一份读法）；没读出来就停下说原因。"""
    got = column_map.read_material(path, conn=conn)
    if got.ml is None:
        raise SystemExit(f"{path.name} 没读出料单：{got.why}")
    return got.ml


def main() -> None:
    ap = argparse.ArgumentParser(description="导入样例单据并跑核对")
    ap.add_argument("--db", default=None, help="SQLite 库路径（缺省用 config data_root）")
    args = ap.parse_args()

    conn = db.connect(args.db)
    t0 = time.time()

    contract = parse_contract(CONTRACT)
    # 2026-10-23 只用订单号：合同上的合同号不读，样例单另立一单（订单号空着）
    order_id = stores.insert_order(
        conn,
        customer=contract.customer,
        project_name=contract.project_name,
    )
    fid = stores.register_file(conn, src_path=CONTRACT, kind="contract_xls", order_id=order_id)
    stores.save_contract(conn, contract, order_id=order_id, file_id=fid)
    print(f"合同已入库：客户 {contract.customer or '未提供'}（价档 {len(contract.price_rows)} 行）")

    priced = _material(conn, PRICED_LIST)
    fid = stores.register_file(conn, src_path=PRICED_LIST, kind="material_xls", order_id=order_id)
    stores.save_material_list(conn, priced, order_id=order_id, file_id=fid)
    n_lines = sum(len(s.lines) for s in priced.sheets)
    print(f"带价料单已入库：{len(priced.sheets)} 表 {n_lines} 行")

    split = _material(conn, SPLIT_LIST)
    fid = stores.register_file(conn, src_path=SPLIT_LIST, kind="material_xls", order_id=order_id)
    stores.save_material_list(conn, split, order_id=order_id, file_id=fid)
    print(f"提料分单已入库：{len(split.sheets)} 表（无价版：{not split.has_price}）")

    stores.register_file(
        conn, src_path=SCAN_PDF, kind="contract_scan", order_id=order_id,
        parse_status="scan_only",
    )
    print("扫描版回传合同已登记档案（签章凭证，不解析）")

    sheets = parse_task_sheets(REPORT_PDF)
    fid = stores.register_file(conn, src_path=REPORT_PDF, kind="task_sheet_pdf")
    for ts in sheets:
        stores.save_task_sheet(conn, ts, file_id=fid)
    print(f"生产任务单已入库：{len(sheets)} 张")

    conn.commit()

    ctx = CheckContext(contract=contract, material_lists=[priced, split], task_sheets=sheets)
    report = run_checks(ctx)
    stores.save_check_report(conn, report, order_id=order_id)
    conn.commit()

    print(f"\n核对完成：{report.summary}")
    errors = [f for f in report.findings if f.severity == "error"]
    warnings = [f for f in report.findings if f.severity == "warning"]
    for f in errors[:20]:
        print(f"  [错误] {f.rule_id} {f.where}：{f.message}")
    if len(errors) > 20:
        print(f"  …另有 {len(errors) - 20} 处错误，见核对页/数据库")
    for f in warnings[:10]:
        print(f"  [提醒] {f.rule_id} {f.where}：{f.message}")
    print(f"\n耗时 {time.time() - t0:.1f}s；库：{args.db or db.default_db_path()}")
    conn.close()


if __name__ == "__main__":
    main()
