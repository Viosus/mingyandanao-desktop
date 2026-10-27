"""新手引导（2026-10-27 网页版第 8 期），照电脑版 `activity/tour_controller.py` 的口径。

文案只有一份：`config/prompt_tour.md`（`bll/onboarding/tour.py` 读）——界面上的气泡与明言AI 的 `app_guide` 读同一份，
所以「忘了就在明言AI 里问我」在网页上也是真的。这里只把那一份整理成浏览器好摆的样子，外加「这个人看过哪几样」。

- **看过按账号记**：`<data_root>/web/users/<人>/onboarding.json`（`{"seen": [...]}`），key 同电脑版
  （`app` = 认门那一圈、各页的 key、`"*"` = 全看过）。电脑版按「机器 + 账号」记在 ui.yaml，网页没有机器这一说，
  同一个人在网页上第一次登录看一遍（一分钟、可跳过），同电脑版「换一台新电脑会再看一遍」。
- **老用户**：这一版之前就在网页上用过的人（目录里已经有他自己的东西：外观、待办、对话名单…）第一次问的时候一次性
  标成全看过，同电脑版 `seen.mark_existing_machine` 的意思；目录里什么都没有的是新人，当场写一份空的
  ——不写的话他下一次登录时目录里已经有了东西，就被当成老用户。
- **锚**：每一步交给浏览器要找哪几个 `data-tour` 记号、先在页面里找还是在侧栏找、找不到跳过还是居中摆
  （照电脑版 `_target_widget` / `_resolve_raw`）：`sidebar:<页>` 找侧栏那一项（别名两个名字都试），找不到跳过；
  `account` / `search` 在某一页的引导里先找这一页上同名的记号、再找侧栏的；页面控件找不到居中摆。
  **网页上没有小眼睛**（用户 2026-10-26 排除），`eye` 那几步不交。
- 键上的名字（下一步 / 跳过 / 知道了）取 `tour.BTN_*`，与电脑版气泡同一份。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from bll import context
from web.server.deps import WebUser, current_user

router = APIRouter()

SEEN_FILE = "onboarding.json"
#: 判「这个人以前用过网页版」时不算数的：引导自己那份、交上来还没用的文件、Excel 页的工作副本（都不是人留下的东西）
_NOT_EVIDENCE = {SEEN_FILE, "staged", "excel"}


def _path() -> Path:
    return context.user_dir(SEEN_FILE)


def _evidence() -> list[str]:
    """这个人目录里他自己留下的东西（有就是老用户）。"""
    try:
        root = context.user_dir()
        if not root.is_dir():
            return []
        return sorted(p.name for p in root.iterdir() if p.name not in _NOT_EVIDENCE and not p.name.endswith(".tmp"))
    except OSError:
        return []


def _write(keys: list[str]) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"seen": keys}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def read_seen() -> list[str]:
    """看过的 key；第一次问时按「老用户 / 新人」落一份（见文件头）。写不下只是下次再判一遍，不拦。"""
    from bll.onboarding import seen as seen_mod

    path = _path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        keys = raw.get("seen") if isinstance(raw, dict) else None
        if isinstance(keys, list):
            return [str(k) for k in keys if str(k or "").strip()]
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        return []
    keys = [seen_mod.ALL] if _evidence() else []
    try:
        _write(keys)
    except OSError:
        pass
    return keys


def _step(anchor: str, text: str, *, in_page: bool) -> dict | None:
    from bll.onboarding import tour

    kind, arg = tour.anchor_kind(anchor)
    if kind == "eye":
        return None
    if kind == "sidebar":
        names = [f"sidebar:{arg}"] + [f"sidebar:{alias}" for alias, real in tour.PAGE_ALIASES.items() if real == arg]
        return {"anchor": anchor, "text": text, "page": [], "shell": names, "missing": "skip"}
    if kind in ("account", "search"):
        return {"anchor": anchor, "text": text, "page": [anchor] if in_page else [], "shell": [anchor],
                "missing": "skip"}
    return {"anchor": anchor, "text": text, "page": [anchor], "shell": [], "missing": "center"}


def _steps(steps, *, in_page: bool) -> list[dict]:
    out = []
    for s in steps:
        one = _step(s.anchor, s.text, in_page=in_page)
        if one is not None:
            out.append(one)
    return out


def tour_payload() -> dict:
    from bll.onboarding import seen as seen_mod
    from bll.onboarding import tour

    t = tour.load_tour()
    return {
        "app": _steps(t.app, in_page=False),
        "pages": {key: _steps(steps, in_page=True) for key, steps in t.pages.items()},
        # 网页上的页 key（路由名）→ 文案里的页 key（kb → dict，同电脑版 tour.page_key）
        "aliases": dict(tour.PAGE_ALIASES),
        "seen": read_seen(),
        "all": seen_mod.ALL,
        "app_key": seen_mod.APP,
        "buttons": {"next": tour.BTN_NEXT, "skip": tour.BTN_SKIP, "done": tour.BTN_DONE},
        "note": t.note,
    }


@router.get("/tour")
def get_tour(user: WebUser = Depends(current_user)) -> dict:
    return tour_payload()


class SeenBody(BaseModel):
    keys: list[str]


@router.post("/tour/seen")
def mark_seen(body: SeenBody, user: WebUser = Depends(current_user)) -> dict:
    have = read_seen()
    for k in body.keys:
        k = str(k or "").strip()[:40]
        if k and k not in have:
            have.append(k)
    _write(have)
    return {"seen": have}


@router.post("/tour/reset")
def reset(user: WebUser = Depends(current_user)) -> dict:
    """设置 → 外观「重新看一遍」：清掉这个人的记录（同电脑版 `seen.clear_seen`），之后进每一页的引导也重新出现。"""
    _write([])
    return tour_payload()
