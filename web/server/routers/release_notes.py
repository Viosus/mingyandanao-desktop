"""更新公告（2026-12-07，网页版底栏右边那颗「公告」），照电脑版标题栏那颗的口径（`bll/release_notes.py`）。

正文只有一份：随包 `config/prompt_release_notes.md`，两端读同一份。`/api/shell` 的 `release_notes` 交给浏览器：键与窗上的名字、
摆哪几节（不比这一版新的）、这个人有没有没看过的（有就挂红点、登录后弹一次）。看完 `POST /api/release-notes/seen` 记下。

- **看过按人记**：`<data_root>/web/users/<人>/release_notes.json`（`{"seen": "1.30.0"}`）。电脑版按「机器 + 账号」记在 ui.yaml，
  网页没有机器这一说。
- **新人不弹**：这个人目录里还没有他自己的东西（同新手引导 `routers/tour.py` 的判法）——第一次问的时候记成这一版看过；
  目录里已经有东西的老用户记成一版都没看过，这一版的公告弹一次。`/api/shell` 是登录后浏览器问的第一样，判在别的文件写进来之前。
- `release_notes.AUTO` 关着（测试）恒没有没看过的。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi import APIRouter, Depends

from bll import context
from web.server.deps import WebUser, current_user

router = APIRouter()

SEEN_FILE = "release_notes.json"
#: 判「这个人以前用过网页版」时不算数的（同 `routers/tour._NOT_EVIDENCE`，外加这一份自己与新手引导那一份）
_NOT_EVIDENCE = {SEEN_FILE, "onboarding.json", "staged", "excel"}


def _path() -> Path:
    return context.user_dir(SEEN_FILE)


def _evidence() -> bool:
    try:
        root = context.user_dir()
        if not root.is_dir():
            return False
        return any(p.name not in _NOT_EVIDENCE and not p.name.endswith(".tmp") for p in root.iterdir())
    except OSError:
        return False


def _write(version: str) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps({"seen": version}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def read_seen() -> str:
    """这个人看过的最新那一版；第一次问时按「老用户 / 新人」落一份（见文件头）。写不下只是下次再判一遍，不拦。"""
    from bll import release_notes

    path = _path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            return str(raw.get("seen") or "").strip()
    except FileNotFoundError:
        pass
    except (OSError, ValueError):
        return ""
    seen = "" if _evidence() else release_notes.current_version()
    try:
        _write(seen)
    except OSError:
        pass
    return seen


def notes_payload() -> dict:
    """`/api/shell` 的 `release_notes`。"""
    from bll import release_notes

    shown = release_notes.shown_sections()
    return {
        "button": release_notes.BUTTON_NAME, "title": release_notes.DIALOG_TITLE,
        "close": release_notes.CLOSE_NAME, "empty": release_notes.EMPTY_SAID,
        "sections": [{"heading": s.heading, "lines": list(s.lines)} for s in shown],
        "unseen": bool(release_notes.unseen_since(read_seen())),
    }


@router.post("/release-notes/seen")
def mark_seen(user: WebUser = Depends(current_user)) -> dict:
    from bll import release_notes

    now = release_notes.current_version()
    have = read_seen()
    if not have or release_notes.is_later(now, have):
        try:
            _write(now)
        except OSError:
            pass
    return {"ok": True}
