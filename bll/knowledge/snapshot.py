"""公司库里知识页的本机快照：`<data_root>/knowledge/pages.json`。

为什么要有它：转格式那条路**不在转换那一刻走 RDS**（2026-09-20 立的口径：「转一份文书要读
规则，走一次 RDS 往返等于把『模型慢』变成『连库慢也算进去』，而网断了本来就该照上一次的
规矩接着转」）。所以公司库是真身、这里是工作副本：有连接的路（对话、识图）读库并顺手刷新
快照，没连接的路（转格式、AI 核对）只读快照。

快照带 `taken_at`，超过 `stale_hours` 装配时在提示里说一句——甲刚确认的页乙这台机器
可能还没带上，人得知道自己看的是几点的东西。

只存库里的页（`source == "db"`）：随包的页从文件读，永远是新的。
写是原子的（先写 .tmp 再 replace，同 `bll/config._save_yaml`）。**写不下去不抛**——
记快照这一步绝不能成为第二个故障点。
"""

from __future__ import annotations

import json
import os
import sys
import threading
from dataclasses import asdict
from pathlib import Path

from bll.knowledge.model import Page

FILE_NAME = "pages.json"


def path() -> Path | None:
    """快照在哪儿。取不到数据盘就返回 None（不记，也不报错）。"""
    try:
        from bll.config import data_root

        root = data_root()
        return root / "knowledge" / FILE_NAME if root.is_dir() else None
    except Exception:  # noqa: BLE001 - 配置坏了就不记
        return None


#: 规则页的 `extra` 里要跟着快照走的几格（2026-10-09 规则中心）：怎么执行、程序规则的类型与参数——
#: 转格式只读快照，丢了它们，程序执行的规则在转格式里就认不出、也用不上
_KEEP_EXTRA = ("enforce", "type_code", "params", "rule_id", "version_id", "fingerprint")


def _to_json(page: Page) -> dict:
    row = asdict(page)
    row["match_terms"] = list(page.match_terms or ())
    extra = row.pop("extra", None) or {}
    kept = {k: extra[k] for k in _KEEP_EXTRA if k in extra}
    if kept:
        row["extra"] = kept
    return row


def _from_json(row: dict) -> Page | None:
    try:
        page = Page(slug=str(row.get("slug") or ""), title=str(row.get("title") or ""),
                    body=str(row.get("body") or ""))
        for key, value in row.items():
            if key == "extra":
                if isinstance(value, dict):
                    page.extra = {k: value[k] for k in _KEEP_EXTRA if k in value}
                continue
            if key in ("slug", "title", "body"):
                continue
            if key == "match_terms":
                page.match_terms = tuple(str(t) for t in (value or ()))
            elif hasattr(page, key):
                setattr(page, key, value)
        return page
    except Exception:  # noqa: BLE001 - 一行坏了跳过这一行，别让整份快照作废
        return None


def write(pages: list[Page]) -> Path | None:
    """把库里的页写成快照。返回写到哪儿；没写成返回 None（绝不抛）。"""
    target = path()
    if target is None:
        return None
    try:
        from bll import clock

        target.parent.mkdir(parents=True, exist_ok=True)
        body = {"taken_at": clock.now_str(),
                "pages": [_to_json(p) for p in pages if p.source == "db"]}
        # 临时文件名带上进程号与线程号（2026-10-13）：启动刷快照、拖进公司知识导完刷快照都在后台线程里写，
        # 与界面线程同时写同一个 .tmp 会互相截断、把半截 JSON 换成快照
        tmp = target.with_name(f"{target.name}.{os.getpid()}-{threading.get_ident()}.tmp")
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(body, f, ensure_ascii=False, indent=1)
        os.replace(tmp, target)
        return target
    except Exception as exc:  # noqa: BLE001
        print(f"[knowledge] 快照没写成（不影响本次）: {exc!r}", file=sys.stderr, flush=True)
        return None


def read() -> tuple[list[Page], str]:
    """读快照。返回 (页, 拍快照的时间)；没有快照返回 ([], "")。"""
    target = path()
    if target is None or not target.is_file():
        return [], ""
    try:
        body = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], ""
    pages = [p for p in (_from_json(r) for r in (body.get("pages") or []) if isinstance(r, dict))
             if p is not None]
    return pages, str(body.get("taken_at") or "")


def age_minutes(taken_at: str) -> float | None:
    """快照多旧（分钟）。时间读不出返回 None。"""
    if not taken_at:
        return None
    try:
        from datetime import datetime

        from bll import clock

        then = datetime.strptime(taken_at[:19], "%Y-%m-%d %H:%M:%S")
        now = clock.now().replace(tzinfo=None)
        return max(0.0, (now - then).total_seconds() / 60.0)
    except Exception:  # noqa: BLE001
        return None
