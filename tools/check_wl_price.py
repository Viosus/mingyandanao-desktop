# -*- coding: utf-8 -*-
"""联动调价试算 CLI（零联网，不碰库）。

算原片价 B（元/重箱，人工在原片价格网站查得后传入）触发不触发阈值、各规格新单价，
并出《价格确认书（草案）》xlsx（价格书 3 版式）。**价格数字需人工核对确认后生效。**

台账从一份 YAML 读（`--ledger`，缺省是中融那一份合同的种子
`docs/案例1-五局-正奇未来城/中融知识库种子/调价台账.yaml`）。2026-12-12 起台账存在各厂自己的公司库里
（`bll/pricing/price_adjust.py`），随包的 `config/pricing.example.yaml` 不再有这一段，这里也不再读配置。
实现全在 `bll/pricing/wl_draft.py`（明言AI 工具 `wl_price_draft` 与这里共用一份）。
用法：
  python tools/check_wl_price.py --b-per-crate 73 --order-date 2025-10-28 --out 草案.xlsx
  python tools/check_wl_price.py --ledger 另一份台账.yaml --b-per-crate 73 --order-date 2025-10-28 --out 草案.xlsx
"""

from __future__ import annotations

import argparse
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import yaml  # noqa: E402

from bll.pricing.price_adjust import parse_adjust_config  # noqa: E402
from bll.pricing.wl_draft import (  # noqa: E402
    _int_said,
    _params_for,
    as_date,
    build_draft_xlsx,
    new_price_rows,
)
from bll.quote_core.num import q  # noqa: E402

#: 缺省读的台账：中融那一份合同的种子（不随包发）
DEFAULT_LEDGER = ROOT / "docs" / "案例1-五局-正奇未来城" / "中融知识库种子" / "调价台账.yaml"


def load_ledger_file(path):
    """读一份台账 YAML（`{"wl_adjust": {...}}` 或台账本身）并解析校验；读不出抛 ValueError（中文）。"""
    p = Path(path)
    if not p.is_file():
        raise ValueError(f"台账文件不在：{p}")
    try:
        cfg = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except (yaml.YAMLError, UnicodeDecodeError) as exc:
        raise ValueError(f"台账文件读不出（不是 UTF-8 的 YAML）：{p}") from exc
    return parse_adjust_config(cfg)


def _fmt(v, dec: int) -> str:
    return "未提供" if v is None else format(q(v, dec), "f")


def main(argv=None) -> int:
    # 控制台代码页不一定是中文（cp1252 上打印中文会崩）：stdout 能重配置就换 UTF-8
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001 - 老环境没有 reconfigure，照原样
        pass
    parser = argparse.ArgumentParser(
        description="联动调价试算：算原片价 B 触发不触发阈值、各规格新单价，并出《价格确认书（草案）》xlsx。"
                    "价格数字需人工核对确认后生效。")
    parser.add_argument("--ledger", default=str(DEFAULT_LEDGER),
                        help="台账 YAML（缺省：中融那一份合同的种子）")
    parser.add_argument("--b-per-crate", required=True, type=Decimal,
                        help="原片价 B（元/重箱），人工查得后传入")
    parser.add_argument("--order-date", required=True,
                        help="下单日期 YYYY-MM-DD（草案备注里原片价的发布日期与生效日期都按它填，实际发布日人工核对）")
    parser.add_argument("--out", required=True, help="《价格确认书（草案）》xlsx 输出路径")
    args = parser.parse_args(argv)

    try:
        ledger = load_ledger_file(args.ledger)
        d = as_date(args.order_date)
        if d is None:
            print(f"订单日期读不出：{args.order_date}，要 YYYY-MM-DD。")
            return 2
        triggered, pct, b_per_ton, rows = new_price_rows(ledger, args.b_per_crate, args.order_date)
        f = _params_for(ledger, args.order_date)
        a = f.a_price_per_ton
        print("联动调价试算（零联网，B 由人工查得后传入）")
        print(f"台账: {args.ledger}（{ledger.contract or '合同名未提供'}）")
        print(f"订单日期: {args.order_date}")
        print(f"原片价 B: {_int_said(args.b_per_crate)} 元/重箱 = {_int_said(b_per_ton)} 元/吨")
        print(f"基准 A: {_int_said(a)} 元/吨（{_int_said(a / 20)} 元/重箱），阈值 ±{_int_said(f.threshold_pct)}%")
        print(f"涨跌幅: (B-A)/A = {_fmt(pct * 100, 2)}%")
        print("触发调价: " + ("是（|涨跌| 超过阈值，按公式调价）" if triggered
                              else "否（未超阈值，单价调回原合同价）"))
        print()
        print("规格 | 原合同价 | 现单价(按台账) | 厚度mm | 价差(B-A) | 调差 | 新单价")
        for r in rows:
            print(f"{r['key']} | {_fmt(r['base'], 2)} | {_fmt(r['current'], 2)} | "
                  f"{_fmt(r['thickness'], 2)} | {_fmt(r['diff'], 2)} | {_fmt(r['delta'], 4)} | {_fmt(r['new'], 2)}")
        summary = build_draft_xlsx(ledger, args.order_date, args.b_per_crate, args.out,
                                   rows=rows, triggered=triggered, b_per_ton=b_per_ton)
        print()
        print(f"草案已存: {summary['path']}")
        print("注意: 价格数字需人工核对确认后生效。")
        return 0
    except (ValueError, OSError) as exc:
        print(f"做不成：{exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
