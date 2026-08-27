"""话术库种子导入 CLI：解析 samples/ReportServer.pdf 的 380 张任务单备注并入话术库。

用法（仓库根目录）：
    .venv\\Scripts\\python.exe tools\\seed_remarks.py [--db 路径] [--pdf 路径]
幂等可重跑（已存在的条目只更新出现次数）。
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from bll.parsers.pdf_task_sheet import parse_task_sheets  # noqa: E402
from bll.remarks.seed import seed_templates  # noqa: E402
from bll.store import db  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description="话术库种子导入")
    ap.add_argument("--db", default=None, help="SQLite 库路径（缺省用 config data_root）")
    ap.add_argument("--pdf", default=str(ROOT / "samples" / "ReportServer.pdf"),
                    help="生产任务单 PDF 路径")
    args = ap.parse_args()

    pdf = Path(args.pdf)
    if not pdf.is_file():
        print(f"找不到任务单 PDF：{pdf}")
        sys.exit(1)

    t0 = time.time()
    sheets = parse_task_sheets(pdf)
    print(f"任务单解析完成：{len(sheets)} 张（{time.time() - t0:.1f}s）")

    conn = db.connect(args.db)
    try:
        stats = seed_templates(conn, sheets)
    finally:
        conn.close()

    print(f"话术种子入库完成：去重 {stats['unique']} 条，"
          f"新增 {stats['inserted']} 条，更新 {stats['updated']} 条")
    print("按工序分布：")
    for process, n in stats["by_process"].items():
        print(f"  {process or '（全局行）'}: {n}")


if __name__ == "__main__":
    main()
