"""把一家厂的一个项目文件夹（一份框架合同）写进它的公司库（2026-12-13；缺省只列计划，一个字不写）。

    python tools/seed_project.py --db <那一家的 db.yaml>             # 只列计划
    python tools/seed_project.py --db <那一家的 db.yaml> --apply     # 真写，写完从库里读回来对一遍

--db 收一份 db.yaml（公司云库，engine 要是 mysql）或一个已有的 SQLite 库文件（试跑用），连法借 `tools/seed_order_package.py`
（口令一个字不印）。种子缺省跟着中融那一家的资料走（不随包发）：
`docs/案例1-五局-正奇未来城/中融知识库种子/项目-正奇未来城.yaml`（`key` / `title` / `project`，写法照 `bll/projects/model.parse_project`）；
别的厂另写自己的一份，用 --project-file 指过去。

2026-12-14 起不再写工作模式（用户：「中融接单的模式其实并不是一个需要特别进入的模式，因为这个是每个玻璃厂的固定工作模式，
只要把文件放进去，或者提出一些流程中的需求，比如调价，就自动进入工作回路。所以『中融接单』这个概念要抹除掉。」）：
接单、核价、对账的用法在 `config/prompt_chat.md`（【工具分组】与「## 工具组：project」），每一家厂同一份；
一家厂、一份合同自己的事（发运地、交期、账期、条款）进那一家的公司知识。

口径（同 `seed_order_package.py`）：
- 先照程序的读法把种子校一遍（`parse_project`），说不通当场停、一个字不写，返回 2；
- 库里没有这个编号才写；一样的不写；**不一样的不动、只列出来**——库里那一份可能已经在明言AI 里改过（`project_set`）；
- **写进真库之前先把这里列出来的清单给用户看**。`--apply` 写完读回来对，对不上返回 1。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

SEED_DIR = ROOT / "docs" / "案例1-五局-正奇未来城" / "中融知识库种子"
DEFAULT_PROJECT_FILE = SEED_DIR / "项目-正奇未来城.yaml"
#: 写进 updated_by 的来历
BY = "种子脚本（tools/seed_project.py）"


def plan_project(conn, seed: dict) -> tuple[bool, list[str]]:
    """(要不要写, 计划那几行)。"""
    from bll.projects import store
    from bll.projects.model import parse_project, project_dict

    key, title, raw = seed["key"], seed["title"], seed["project"]
    want = parse_project(key, raw, title=title)
    lines = [f"项目「{want.name}」（编号 {key}）：需方 {want.customer or '未提供'}，合同号 {want.contract_no or '未提供'}，"
             f"合同额 {want.contract_amount}，补充协议 {len(want.supplements)} 份，暂估量 {len(want.quantities)} 个规格，"
             f"附加计费 {'、'.join(x.name for x in want.extras) or '无'}，联动调价台账 {want.ledger or '未提供'}，"
             f"认批次的提料单编号前缀 {'、'.join(want.takeoff_prefixes) or '无'}，备料算不算钱 "
             f"{'未定' if want.settings.bill_spare is None else ('算' if want.settings.bill_spare else '不算')}。"]
    row = store.project_row(conn, key)
    if row is None:
        lines.append("库里没有这个项目：写。")
        return True, lines
    try:
        have = parse_project(key, json.loads(row["values_json"] or "{}"), title=row["title"] or "")
    except ValueError as exc:
        lines.append(f"库里那一份读不出（{exc}）：不动。")
        return False, lines
    if project_dict(have) == project_dict(want) and have.name == want.name:
        lines.append("库里那一份和种子一样：不写。")
        return False, lines
    lines.append("库里已经有这个项目、和种子不一样（可能已经在明言AI 里改过）：不动。")
    return False, lines


def main(argv: list) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - 老环境、测试里接管的输出没有 reconfigure
        pass
    ap = argparse.ArgumentParser(description="把一家厂的项目文件夹写进它的公司库（缺省只列计划）")
    ap.add_argument("--db", required=True, help="目标公司库的 db.yaml（或一个已有的 SQLite 库文件）")
    ap.add_argument("--project-file", default=str(DEFAULT_PROJECT_FILE), help="项目种子 YAML（key / title / project）")
    ap.add_argument("--apply", action="store_true", help="真写（不带只列计划）")
    args = ap.parse_args(argv)

    from bll.projects import store
    from bll.projects.model import parse_project, project_dict
    from tools.seed_order_package import _connect, _load_yaml

    seed = _load_yaml(args.project_file)
    try:
        if set(seed) - {"key", "title", "project"} or not isinstance(seed.get("project"), dict):
            raise ValueError("项目种子要写成 key / title / project 三项")
        want = parse_project(str(seed.get("key") or ""), seed["project"], title=str(seed.get("title") or ""))
    except ValueError as exc:
        print(f"种子说不通，一个字没写：{exc}")
        return 2
    conn, where = _connect(args.db)
    try:
        print(f"目标库：{where}")
        print()
        print(f"【项目文件夹】（种子：{args.project_file}）")
        write_project, lines = plan_project(conn, seed)
        print("\n".join(lines))
        print()
        if not args.apply:
            print("（只列了计划，没有写；真写加 --apply）")
            return 0
        if not write_project:
            print("没有要写的。")
            return 0
        store.save_project(conn, want.key, seed["project"], title=str(seed.get("title") or ""), note=BY)
        back, why = store.load_project(conn, want.key)
        if back is None or project_dict(back) != project_dict(want):
            print(f"写了，但项目读回来和种子对不上（{why or '内容不一样'}）。")
            return 1
        print("已写进目标库：项目文件夹，读回来对过了。")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
