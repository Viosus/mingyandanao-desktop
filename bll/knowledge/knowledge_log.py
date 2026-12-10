"""每次装配留一条回执：这一次给了模型哪几页、略去了哪几页、多少字、预算多少。

口径照 `bll/formats/convert_log.py` 那四条：① 写不下去绝不让业务失败；② 不记正文，只记页 id
与长度（页正文是厂里的资料，日志会在磁盘上留很久）；③ 落在数据盘 `<data_root>/知识引用记录.log`；
④ 一行一条 JSON，utf-8-sig 追加，超上限换一份。

为什么要记：「模型忘了哪条」在 2026-09-23 之前是量不出来的。有了这份回执，
「带了这几页有没有用」就从印象变成能数的东西。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

LOG_NAME = "知识引用记录.log"
MAX_BYTES = 4_000_000


def log_path() -> Path | None:
    try:
        from bll.config import data_root

        root = data_root()
        return root / LOG_NAME if root.is_dir() else None
    except Exception:  # noqa: BLE001
        return None


def _rotate(path: Path) -> None:
    try:
        if path.is_file() and path.stat().st_size > MAX_BYTES:
            old = path.with_name(path.stem + ".上一份" + path.suffix)
            old.unlink(missing_ok=True)
            path.rename(old)
    except OSError:
        pass


def record(*, feature: str, included: list[str], omitted: list[str], chars: int,
           budget: int, rules: list[str] | None = None, note: str = "",
           probe_hits: dict | None = None, retrieved: list[str] | None = None) -> Path | None:
    """记一条。返回写到哪儿；没记成返回 None（**绝不抛**）。

    `rules`：这一次带了哪几条规则（2026-09-30 起规则也从这里挑，一条不裁，所以只记带了哪几条）。
    `retrieved`：按问题从参考资料里检索出、交给模型的那几段的出处（2026-09-30 第二期）。"""
    try:
        from bll.rules.drafts import in_trial

        if in_trial():
            # 规则学习的试转（2026-10-16，`bll/rules/drafts.py`）不记：这份回执是规则效果账的真身
            return None
        path = log_path()
        if path is None:
            return None
        from bll import clock

        row = {
            "时间": clock.now_str(),
            "功能": feature,
            "带了哪几页": list(included),
            "为省篇幅略去": list(omitted),
            "知识页字数": int(chars),
            "预算": int(budget),
        }
        if rules:
            row["带了哪几条规则"] = list(rules)
        if probe_hits:
            row["命中词"] = {str(k): list(v) for k, v in probe_hits.items()}
        if retrieved:
            row["检索到的资料"] = list(retrieved)
        if note:
            row["说明"] = note
        _rotate(path)
        with open(path, "a", encoding="utf-8-sig", newline="\n") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return path
    except Exception as exc:  # noqa: BLE001
        print(f"[knowledge_log] 记不下来（不影响本次）: {exc!r}", file=sys.stderr, flush=True)
        return None
