"""公司库里知识页的本机快照：`<data_root>/knowledge/by_db/<库的短名>/pages.json`。

为什么要有它：转格式那条路**不在转换那一刻走 RDS**（2026-09-20 立的口径：「转一份文书要读
规则，走一次 RDS 往返等于把『模型慢』变成『连库慢也算进去』，而网断了本来就该照上一次的
规矩接着转」）。所以公司库是真身、这里是工作副本：有连接的路（对话、识图）读库并顺手刷新
快照，没连接的路（转格式、AI 核对）只读快照。

快照带 `taken_at`，超过 `stale_hours` 装配时在提示里说一句——甲刚确认的页乙这台机器
可能还没带上，人得知道自己看的是几点的东西。

只存库里的页（`source == "db"`）：随包的页从文件读，永远是新的。

**网页版按人各存一份**（2026-11-01）：快照里装的是「公司共享 + 刷它那个人自己的规则」，读的时候按人筛（`sources.load_db`）。
电脑版一台机器一个人，一份就够；网页版一个服务进程里好几个人，全公司共用一份的话，谁最后刷谁的个人规则才在里面，
别人转格式时「我自己」的规则就带不上。所以绑着网页请求上下文（`bll/context`，有账号）时快照落在这个人自己的目录
（`<data_root>/web/users/<人>/knowledge/pages.json`）；没绑（电脑版、网页的后台那一个系统账号）照旧 `<data_root>/knowledge/`。
体检缓存、规则用量的上传记账跟着公司走，取 `shared_dir()`，不按人分（按人分会让同一批用量重复上传）。

**电脑版按库各存一份**（2026-11-15）：`<data_root>/knowledge/by_db/<库的短名>/pages.json`，见 `shared_dir`。
同一台电脑先后登录几家公司，每家读自己那一份；2026-11-15 之前那份 `<data_root>/knowledge/pages.json` 认不出是哪家的，不读。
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


#: 按库分开存的那一层目录名（2026-11-15）：`<data_root>/knowledge/by_db/<库的短名>/`
BY_DB = "by_db"


def shared_dir() -> Path | None:
    """这家公司（这个库）共用的那一处：`<data_root>/knowledge/by_db/<库的短名>`（快照、体检缓存、用量记账放这儿）。
    取不到数据盘就返回 None。

    **按库分开**（2026-11-15 用户：「ai规则也是必须分家的，后续会有别的公司加入明言大脑」）：原先整台电脑一份
    `<data_root>/knowledge/pages.json`，同一台电脑先登锦绣前程、再登明之言，明之言转格式读到的就是锦绣前程的规则
    （启动那一下刷快照没刷成时）；用量记账也会把一家的回执补传进另一家的库。现在按连的是哪个库
    （`bll.store.db_identity.db_key`，库的配置摘要、不含口令）各存一份；老的那一份认不出是哪家的，不再读。"""
    try:
        from bll.config import data_root
        from bll.store.db_identity import db_key

        root = data_root()
        return root / "knowledge" / BY_DB / db_key() if root.is_dir() else None
    except Exception:  # noqa: BLE001 - 配置坏了就不记
        return None


def path() -> Path | None:
    """快照在哪儿。取不到数据盘就返回 None（不记，也不报错）。网页请求上下文里按人各一份（见文件头）。"""
    shared = shared_dir()
    if shared is None:
        return None
    try:
        from bll import context

        ctx = context.current()
        if ctx is not None and ctx.username:
            return context.user_dir("knowledge", FILE_NAME, ctx=ctx)
    except Exception:  # noqa: BLE001 - 认不出是谁就照公司那一份
        pass
    return shared / FILE_NAME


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
