"""把两个来源的知识页合成一份：随程序发的 `config/prompt_knowledge_*.md` + 公司库 `knowledge_pages`。

两种维护方式在这里汇合（2026-09-26 用户「两者都要」）：
- **开发者**写随包的 md（装机即有、只读；文件名必须 `prompt_` 开头才进安装包，
  `tests/test_packaging.py` 锁着）；
- **内勤**在「知识库 · 公司知识」里增删改，写进公司库。
库里同 `(owner, slug)` 的页**覆盖**随包那页（同「用户配置目录覆盖仓库 config」的优先级）；
状态 `hidden` 的库行把同 slug 的随包页**关掉**——随包文件在应用里删不了，这是唯一的例外。

库读不到（没连接 / 表没建 / 网断）就读本机快照（`snapshot.py`），并把原因说出来；
有连接、读成了，快照比 `refresh_minutes` 旧就顺手刷一次。

既有的两个注入点（转换规矩 md、skill_entries；read_hints 2026-09-28 已删）**不在这里**——它们各自的
渲染逐字不变、一条不裁（见包的 `__init__`）。
"""

from __future__ import annotations

import sys
from pathlib import Path

from bll.knowledge import snapshot
from bll.knowledge.model import Page

SHIPPED_GLOB = "prompt_knowledge_*.md"


def current_owner_name() -> str:
    """现在登录的是谁（个人页归他）。单机 / 没登录 = 空串 = 只看公司共享的页。"""
    try:
        from bll.formats.rules_store import current_owner

        return str(current_owner().username or "")
    except Exception:  # noqa: BLE001 - 账号模块取不到就当没登录
        return ""


def shipped_files() -> list[Path]:
    """随包的知识文件：仓库 config 下的，加上用户配置目录里同名 / 新增的（后者覆盖前者）。"""
    from bll import config as _cfg

    seen: dict[str, Path] = {}
    try:
        for p in sorted(_cfg._CONFIG_DIR.glob(SHIPPED_GLOB)):     # noqa: SLF001 - 同包内的路径
            seen[p.name] = p
    except OSError:
        pass
    try:
        user_dir = _cfg.user_config_dir()
        for p in sorted(user_dir.glob(SHIPPED_GLOB)):
            seen[p.name] = p
    except Exception:  # noqa: BLE001 - data_root 读不到就只用仓库那几份
        pass
    return [seen[k] for k in sorted(seen)]


def load_shipped() -> tuple[list[Page], list[str]]:
    """随包的页。返回 (页, 问题)。文件坏了跳过那一份并点名。"""
    from bll.knowledge import pagefile

    pages: list[Page] = []
    problems: list[str] = []
    for path in shipped_files():
        try:
            text = path.read_text(encoding="utf-8-sig")
        except OSError as exc:
            problems.append(f"{path.name} 读不出来（{exc.__class__.__name__}），这一份没接进去")
            continue
        label = path.name.replace("prompt_knowledge_", "").replace(".md", "")
        got, bad = pagefile.parse(text, source="shipped", file_label=label)
        pages.extend(got)
        problems.extend(bad)
    return pages, problems


def load_db(conn, owner: str, *, cfg: dict | None = None) -> tuple[list[Page], str, str]:
    """库里的页。返回 (页, 要说给人听的原因, 走的是哪条路：db / snapshot / none)。"""
    from bll.knowledge import store
    from bll.knowledge.config import settings

    if conn is not None:
        pages, why = store.load_for_prompt(conn, owner)
        if not why:
            _maybe_refresh_snapshot(pages, settings(cfg))
            return pages, "", "db"
        pages, taken = snapshot.read()
        pages = [p for p in pages if p.owner in ("", owner)]
        if pages:
            return pages, f"{why} 这一次用的是本机 {taken or '（时间不明）'} 的快照。", "snapshot"
        return [], why, "none"
    pages, taken = snapshot.read()
    pages = [p for p in pages if p.owner in ("", owner)]
    if not pages:
        return [], "", "none"
    stale_h = float((settings(cfg).get("stale_hours") or 24))
    age = snapshot.age_minutes(taken)
    why = ""
    if age is not None and age > stale_h * 60:
        why = f"公司知识用的是本机 {taken} 的快照（已 {age / 60:.0f} 小时没刷），登录或打开知识库页会刷新。"
    return pages, why, "snapshot"


def _maybe_refresh_snapshot(pages: list[Page], cfg: dict) -> None:
    _old, taken = snapshot.read()
    age = snapshot.age_minutes(taken)
    try:
        every = float(cfg.get("refresh_minutes") or 10)
    except (TypeError, ValueError):
        every = 10.0
    if not taken or age is None or age >= every:
        snapshot.write(pages)


def refresh_snapshot(conn, owner: str = "") -> tuple[bool, str]:
    """知识库页保存 / 确认之后、登录之后调：把库里的页立刻写成快照。返回 (成没成, 一句话)。"""
    from bll.knowledge import store

    pages, why = store.load_for_prompt(conn, owner)
    if why:
        return False, why
    path = snapshot.write(pages)
    if path is None:
        return False, "快照没写成（取不到数据盘）。"
    return True, f"已把 {len(pages)} 页写成本机快照。"


def merge(shipped: list[Page], db_pages: list[Page]) -> list[Page]:
    """库里的页按 (owner, slug) 覆盖随包的；hidden 的库行把同 slug 的随包页关掉、自己也不出场。"""
    by_key: dict[tuple[str, str], Page] = {(p.owner, p.slug): p for p in shipped}
    for p in db_pages:
        key = (p.owner, p.slug)
        if p.status == "hidden":
            by_key.pop(key, None)
            # 个人 hidden 也能关掉公司共享 / 随包那页（对他自己而言）
            by_key.pop(("", p.slug), None)
            continue
        by_key[key] = p
    return list(by_key.values())


def load_pages(conn=None, *, owner: str | None = None,
               cfg: dict | None = None) -> tuple[list[Page], dict[str, str]]:
    """两个来源合成一份。返回 (页, {"shipped": 说明, "db": 说明, "how": db/snapshot/none})。"""
    who = current_owner_name() if owner is None else owner
    status: dict[str, str] = {}
    shipped, problems = load_shipped()
    if problems:
        status["shipped"] = "随程序发的知识文件里有几页没接进去：" + "；".join(problems)
        print(f"[knowledge] {status['shipped']}", file=sys.stderr, flush=True)
    db_pages, why, how = load_db(conn, who, cfg=cfg)
    status["how"] = how
    if why:
        status["db"] = why
    return merge(shipped, db_pages), status
