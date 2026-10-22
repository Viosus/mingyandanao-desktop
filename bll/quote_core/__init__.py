"""报价算法（2026-10-21 起，电脑版与销售服务端同一份）。

一份报价 = 一棵「计算明细」：每一个金额是一个节点，写着符号公式、代进去的数、出处；点开到底是
价目表某一行、成本表某一格、本厂资料某一项或本单人填的数。本单能改的参数改了就整棵重算。

- `build_ledger(items, tables, params, overrides=)` → (Ledger, 成本模型给老界面的逐句步骤)
- `view_of(ledger, view, role=)` → 按客户版 / 销售版 / 内部核算裁好的树（判据只此一处）
- `diff_ledgers(old, new)` → 两版之间变了的格子

**只用标准库、不引用应用里别的模块**（铁律 9 之外的另一条：这个包要原样带到销售服务端；
`tests/test_quote_core_purity.py` 盯着）。口径留档见各模块文件头与 docs/claude/阶段/04-报价.md。
"""

from .version import CORE_VERSION
from .model import Ledger, Node, QuoteItem, QuoteParams, Source, Tables
from .build import RULE_KIND_ZH, build_ledger
from .views import VIEW_ZH, VIEWS, can_edit, clamp_view, max_view, view_of
from .diff import diff_ledgers

__all__ = [
    "CORE_VERSION", "Ledger", "Node", "QuoteItem", "QuoteParams", "Source", "Tables",
    "build_ledger", "RULE_KIND_ZH", "view_of", "VIEWS", "VIEW_ZH", "can_edit", "clamp_view", "max_view",
    "diff_ledgers",
]
