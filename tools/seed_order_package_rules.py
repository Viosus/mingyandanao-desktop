"""只把一家厂的订单包规则写进它的公司库，不碰联动调价台账（2026-12-12；缺省只列计划，一个字不写）。

    python tools/seed_order_package_rules.py --file <规则.yaml> --db <那一家的 db.yaml>            # 只列计划
    python tools/seed_order_package_rules.py --file <规则.yaml> --db <那一家的 db.yaml> --apply    # 真写，写完读回来对一遍

规则的读法与用法在 `bll/parsers/wl_settle.py`。台账与规则一起写用 `tools/seed_order_package.py`；这一份只管规则，
连法、计划与说法都借那一份（`_connect` / `plan_rules` / `describe_rules`），两份说的一样。

- `--db` **必给**（2026-12-12 复核）：收一份 db.yaml（公司云库，engine 要是 mysql）或一个已有的 SQLite 库文件。原先不给就写进
  这台电脑现在连着的那个库——开发机上多半是另一家厂的库，一家厂、一个项目的补单编号与送检编号就进了别家的公司库，
  别家的明言AI 当场摆出订单包那几个工具、照这一家的编号给提料单分类；
- 规则先照 `wl_settle.parse_rules` 校验，说不通当场停、一个字不写（认不得的项、不加引号的编号都拒收），返回 2；
- 库里已经有一份：列出现在的那一份，`--apply` 整份换掉；同一份不写；
- `--apply` 写完从库里读回来、和种子对一遍；对不上照实说，返回 1；
- 连公司云库时照写主机与库名，口令一个字不印；
- 种子跟着那一家的资料走、不随包发；写进真库之前先把这里列出来的给用户看。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def main(argv: list) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - 老环境、测试里接管的输出没有 reconfigure，照原样
        pass
    ap = argparse.ArgumentParser(description="只把一家厂的订单包规则写进它的公司库（缺省只列计划）")
    ap.add_argument("--file", required=True, help="规则 YAML")
    ap.add_argument("--db", required=True, help="目标公司库的 db.yaml（或一个已有的 SQLite 库文件）")
    ap.add_argument("--apply", action="store_true", help="真写（不带只列计划）")
    args = ap.parse_args(argv)

    from bll.parsers import wl_settle
    from tools.seed_order_package import _connect, _load_yaml, plan_rules

    try:
        seed = wl_settle.parse_rules(_load_yaml(args.file))
    except ValueError as exc:
        print(f"规则说不通，没写：{exc}")
        return 2
    conn, where = _connect(args.db)
    try:
        print(f"目标库：{where}")
        write, lines = plan_rules(conn, seed)
        print("\n".join(lines))
        if not args.apply:
            print("（只列了计划，没有写；真写加 --apply）")
            return 0
        if not write:
            print("没有要写的。")
            return 0
        wl_settle.save_rules(conn, seed.to_dict())
        if wl_settle.load_rules(conn) != seed:
            print("写了，但订单包规则读回来和种子对不上。")
            return 1
        print("已写进目标库：订单包规则，读回来对过了。")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
