# -*- coding: utf-8 -*-
"""全自动算价（成本模型）：价目表里对不上的配置，按《产品报价说明》逐层算出 元/㎡ 基价。

2026-10-21 起算法本身搬进 `bll/quote_core/cost.py`（每一层是计算明细里的一个节点，内部核算才看得到），
拆层搬进 `bll/quote_core/layers.py`。这里留下：读库里的价表格子（`load_cost_cells`，要连库，不能进那个纯包），
以及原来的名字（`parse_layers` / `auto_unit_price` / `find_cell` …）转引——收件箱、报价页、AI 工具、测试一个不用改。

定位与口径留档（2026-09-08 用户拍板「做全自动算价」）
------------------------------------------------------
真实的定价（samples/2026年价格表.pdf、samples/Copy of 报价.xlsx）不是一张成品价目表，而是**成本逐层加总**：

    单片钢化价 = 原片(元/吨) × 吨/㎡ ÷ 取材率 ÷ 破损率(0.97) ÷ 利润系数(按厚度×长边档)
    成品 元/㎡  = Σ 各玻璃层单片价 + Σ 胶片(PVB 按层 / SGP 按长宽档×胶片厚) + Σ 中空(按间隔条×长边档)
                 + 镀膜(单银/双银 按厚度×长边档 ÷0.7) + 均质(元/mm/㎡×厚度) + 防火 + 弯钢(元/mm/㎡×厚度)

三条硬口径：算不出就不猜（铁律 3）；每一分钱可追溯；零 Qt、参数不写死（铁律 4、9）。

价表在哪：存云库 price_rules 的「成本模型（自动算价）」价目表（每格一条规则，condition_json 带 `charge`
与匹配键）。`bll.pricing.engine.seed_cost_model_book` 把 config/cost_model.yaml 的种子写进去。
带 `charge` 的规则**不参加**逐行加价循环（`quote_core.match.is_cost_cell`），只由成本模型消费。

配置文法（parse_layers）：`8超白+1.9PVB+8超白（双银Low-E）+18Ar+…` 按 `+` 拆段，每段开头的数字是厚度；
含 PVB/SGP → 胶片层；形如 `18Ar`/`12A` → 中空间隔层；其余 → 玻璃层。均质/防火/弯钢若只写在整条末尾，
视为对每片玻璃都适用。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

from bll.numfmt import fmt_num
from bll.quote_core.cost import COST_BOOK_NAME, build_unit_price, find_cell  # noqa: F401
from bll.quote_core.layers import Film, Layers, Pane, Spacer, parse_layers  # noqa: F401
from bll.quote_core.match import is_cost_cell  # noqa: F401
from bll.quote_core.tree import Builder


def _cond(rule: dict) -> dict:
    try:
        cond = json.loads(rule.get("condition_json") or "{}")
    except (ValueError, TypeError):
        return {}
    return cond if isinstance(cond, dict) else {}


def load_cost_cells(conn: sqlite3.Connection) -> list[dict]:
    """从云库读成本模型价目表的全部格子。没导入过返回空表（调用方如实说「未导入」）。"""
    book = conn.execute(
        "SELECT id FROM price_books WHERE name = ? AND enabled = 1 ORDER BY id DESC LIMIT 1",
        (COST_BOOK_NAME,)).fetchone()
    if book is None:
        return []
    cells: list[dict] = []
    for r in conn.execute(
            "SELECT id, kind, amount, condition_json FROM price_rules"
            " WHERE price_book_id = ? AND enabled = 1 ORDER BY seq, id", (int(book["id"]),)):
        cond = _cond(dict(r))
        if not cond.get("charge"):
            continue
        cell = dict(cond)
        cell["amount"] = r["amount"]
        cell["unit"] = r["kind"]
        cell["rule_id"] = int(r["id"])
        cells.append(cell)
    return cells


@dataclass
class Step:
    """一步算价（老界面「计算过程」里的一句）。与 engine.TraceStep 同形。"""

    label: str
    detail: str
    source: str = ""
    value: float | None = None


def _fmt(v) -> str:
    """算价留痕里的数：小数最多 4 位、整数不拖 `.0`（写法是 `bll/numfmt.fmt_num`）；缺值说「未提供」。"""
    if isinstance(v, str) and not v:
        return v
    return fmt_num(v, 4) or "未提供"


def auto_unit_price(row: dict, cells: list[dict], params: dict, *,
                    yield_rate: float | None = None) -> tuple[float | None, list[Step], str]:
    """料单一行 → (元/㎡, 留痕, 缺项原因)。算不出时价为 None、原因非空。（老接口，算法在 quote_core.cost）"""
    b = Builder({"coef:yield": yield_rate} if yield_rate is not None else None)
    out = build_unit_price(b, "unit", row, cells, params)
    steps = [Step(label, detail, source, None if v is None else float(v)) for label, detail, source, v in out.steps]
    if not out.key:
        return None, steps, out.why
    return float(b.nodes["unit"].value), steps, ""
