"""照用户 2026-12-04 给的那张「材料类别」表建流动价格表（价格全空、不设缺省），并补本厂参数的三道阀门。

缺省只列计划（连库读，不写）；`--apply` 才写。每家公司（锦绣前程、明之言）各跑一次，**动手前问用户**。
跑在哪家公司的库：这台电脑现在登录着哪家就是哪家（`db.connect()`，同应用）；单机库照 data_root。

- 表：`SPEC`（照用户那张图逐行抄；名称后面的厚度区间是原片那几类的计价区间）。已经有同名的类别不重复建、已经有的品牌不重复加
  （`brand_table.seed`）。价格一格都不填——发版前由厂里在报价页「价目表」→「流动价格」里填；空着的那一类报价算不出、说清缺哪一格。
- 本厂参数：`thin_as_mm` 8、`thick_manual_above_mm` 19、`film_splice_over_mm` 2400、`unnamed_glass` 超白（用户原话里的数），
  公司库里已经写了的不动。`profit_default`（缺省利润系数）**只在给了 `--profit-default` 时写**：计划里列出存着的老利润系数表里
  出现过的系数供参考，不替厂里挑。

用法：
    .venv\\Scripts\\python.exe tools\\seed_brand_table.py            # 只列计划
    .venv\\Scripts\\python.exe tools\\seed_brand_table.py --apply --profit-default 0.7
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

#: 用户 2026-12-04 那张「材料类别」表（序号 1～9；22、23 两行是空的）
SPEC = [
    {"kind": "raw_glass", "name": "8mm-12mm超白", "glass": "超白", "thickness_min": 8, "thickness_max": 12,
     "brands": ["金晶", "其他"]},
    {"kind": "raw_glass", "name": "15超白", "glass": "超白", "thickness_min": 15, "thickness_max": 15,
     "brands": ["金晶", "其他"]},
    {"kind": "raw_glass", "name": "19超白", "glass": "超白", "thickness_min": 19, "thickness_max": 19,
     "brands": ["金晶", "奥华", "咸宁"]},
    {"kind": "spacer_alu", "name": "铝条", "brands": ["国产"]},
    {"kind": "spacer_steel", "name": "不锈钢条", "brands": ["国产", "进口"]},
    {"kind": "spacer_warm", "name": "暖边条", "brands": ["国产", "进口"]},
    {"kind": "sealant", "name": "结构胶", "brands": ["国产", "进口"]},
    {"kind": "pvb", "name": "胶片PVB", "brands": ["国产", "进口杜邦", "进口佳士福"]},
    {"kind": "sgp", "name": "胶片SGP", "brands": ["群安普通", "群安高透", "进口", "金福", "其他"]},
]
#: 本厂参数的几道阀门（公司库里已经写了的不动）
PARAM_DEFAULTS = {"thin_as_mm": 8, "thick_manual_above_mm": 19, "film_splice_over_mm": 2400, "unnamed_glass": "超白"}


def plan(conn) -> tuple[list[str], dict]:
    """(计划那几行, 要补的本厂参数)。不写库。"""
    from bll.pricing import brand_table as bt
    from bll.pricing import company_params as cp

    rows = bt.rows(conn)
    have = {bt.B.category_name(c): c for c in bt.B.categories(rows)}
    lines = []
    for blk in SPEC:
        cat = have.get(blk["name"])
        if cat is None:
            lines.append(f"新建「{blk['name']}」（{bt.B.KINDS[blk['kind']][0]}）：{'、'.join(blk['brands'])}")
            continue
        names = bt.B.brand_names(rows, cat.get("cat"))
        more = [b for b in blk["brands"] if b not in names]
        lines.append(f"已有「{blk['name']}」" + (f"，加：{'、'.join(more)}" if more else "，不动"))
    stored = (cp.stored(conn) or {}).get("cost_model") or {}
    params = {k: v for k, v in PARAM_DEFAULTS.items() if stored.get(k) in (None, "")}
    for k, v in params.items():
        lines.append(f"本厂参数「{cp._label('cost_model', k)}」写 {v}")  # noqa: SLF001 - 同一份名字
    factors = sorted({str(r.get("factor")) for r in (stored.get("profit") or []) if isinstance(r, dict)})
    if stored.get("profit_default") in (None, ""):
        lines.append("缺省利润系数没填（老利润系数表里出现过：" + ("、".join(factors) or "没有") + "）")
    return lines, params


def apply(conn, params: dict, profit_default: str = "") -> list[str]:
    from bll.pricing import brand_table as bt
    from bll.pricing import company_params as cp

    out = []
    _made, said = bt.seed(conn, SPEC)
    out.append(said)
    if profit_default:
        params = dict(params, profit_default=profit_default)
    if params:
        current = cp.stored(conn) or {}
        merged = {sec: dict(current.get(sec) or {}) for sec in cp.SECTIONS}
        merged["cost_model"].update(params)
        ok, said = cp.save(conn, merged, note="流动价格表上线")
        out.append(said)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="建流动价格表（价格全空）并补本厂参数的阀门")
    ap.add_argument("--apply", action="store_true", help="真写（缺省只列计划）")
    ap.add_argument("--profit-default", default="", help="缺省利润系数（大于 0、不大于 1；不给就不写）")
    args = ap.parse_args(argv)
    from bll.store import db

    conn = db.connect()
    try:
        lines, params = plan(conn)
        print("\n".join(lines))
        if not args.apply:
            print("（只列了计划，没有写；真写加 --apply）")
            return 0
        for line in apply(conn, params, args.profit_default.strip()):
            print(line)
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
