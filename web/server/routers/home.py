"""首页「你还可以」那一排（2026-11-01 网页版跟上电脑版 2026-10-26 那一笔）：「管理」窗、卡片右键「不显示「X」」。

两张单子按人存进这个人的偏好（`web/server/prefs.py`：`quick_actions` 摆的那几张按先后、`quick_actions_hidden` 关掉的那几张），
同电脑版 ui.yaml 的 `home.quick_actions` / `home.quick_actions_hidden`；**没存过就照本厂 ui.yaml**（`activity/home_actions.home_setting`）。
怎么合、管理窗交回来的怎么收、右键「不显示」怎么挪、那几个名字与那一句结果，全在 `bll/widgets/quick_actions.py`（电脑版首页同一份）；
卡片名册在 `activity/home_actions.py`。浏览器交上来的单子照 `quick_actions.tidy` 收：名册上没有的 key 不收。

- `GET home/quick`：这个人现在摆的那几张、「管理」窗要列的全名册（摆不摆）、那几个名字；
- `PUT home/quick`：「管理」点了「确定」（{shown, hidden}）；
- `POST home/quick/hide`：卡片右键「不显示「X」」（{key}）。
后两个交回同样那一份，外加 `result`（那一句结果，写在卡片下面那一行）。`/api/shell` 的 `quick_actions` 也照这个人的两张单子排。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from web.server import prefs as prefs_file
from web.server.deps import WebUser, current_user
from web.server.features import require_feature

# 岗位用不了首页「你还可以」（`home.quick`，2026-11-02）的人：这三条接口 403、照实说一句；首页那一排也不摆
router = APIRouter(dependencies=[Depends(require_feature("home.quick"))])

ORDER_KEY = "quick_actions"
HIDDEN_KEY = "quick_actions_hidden"


class LayoutBody(BaseModel):
    shown: list[str] = []
    hidden: list[str] = []


class HideBody(BaseModel):
    key: str = ""


def lists_of_user() -> tuple:
    """这个人存下的两张单子；没存过的那一张交 None（= 照本厂 ui.yaml）。"""
    from bll.widgets import quick_actions as qa

    raw = prefs_file.read()
    order = qa.key_list(raw[ORDER_KEY]) if isinstance(raw.get(ORDER_KEY), list) else None
    hidden = qa.key_list(raw[HIDDEN_KEY]) if isinstance(raw.get(HIDDEN_KEY), list) else None
    return order, hidden


def card_json(action) -> dict:
    return {"key": action.key, "title": action.title, "icon": action.icon, "page": action.page}


def cards_of_user() -> list[dict]:
    """这个人首页上摆的那几张（`/api/shell` 也用它）。"""
    from activity.home_actions import registry
    from activity.ui_actions import KNOWN_PAGES

    order, hidden = lists_of_user()
    return [card_json(a) for a in registry(KNOWN_PAGES, order=order, hidden=hidden)]


def _payload(result: str = "") -> dict:
    from activity.home_actions import catalog
    from activity.ui_actions import KNOWN_PAGES
    from bll.widgets import quick_actions as qa

    order, hidden = lists_of_user()
    entries = catalog(KNOWN_PAGES, order=order, hidden=hidden)
    return {
        "cards": [card_json(a) for a, on in entries if on],
        "catalog": [{**card_json(a), "shown": bool(on)} for a, on in entries],
        "words": {"manage": qa.MANAGE, "title": qa.MANAGE_TITLE, "manage_menu": qa.MANAGE_MENU,
                  "up": qa.MOVE_UP, "down": qa.MOVE_DOWN, "ok": qa.OK, "cancel": qa.CANCEL,
                  "edges": dict(qa.EDGE_NAMES),
                  # 卡片右键第一项：浏览器照它填空（{title}），填出来与电脑版逐字一样
                  "hide": qa.hide_label("{title}")},
        "result": result,
    }


def _save(shown, hidden) -> str:
    from activity.home_actions import known_keys, registry
    from activity.ui_actions import KNOWN_PAGES
    from bll.widgets import quick_actions as qa

    shown, hidden = qa.tidy(shown, hidden, known_keys())
    prefs_file.update({ORDER_KEY: shown, HIDDEN_KEY: hidden})
    return qa.shown_said(len(registry(KNOWN_PAGES, order=shown, hidden=hidden)))


@router.get("/home/quick")
def quick(user: WebUser = Depends(current_user)) -> dict:
    return _payload()


@router.put("/home/quick")
def quick_save(body: LayoutBody, user: WebUser = Depends(current_user)) -> dict:
    """「管理」点了「确定」：两张单子照 `quick_actions.tidy` 收一遍再存。"""
    return _payload(_save(body.shown, body.hidden))


@router.post("/home/quick/hide")
def quick_hide(body: HideBody, user: WebUser = Depends(current_user)) -> dict:
    """卡片右键「不显示「X」」：这一张挪进关掉的那一张单子，别的照原样（`quick_actions.hide_one`）。"""
    from activity.home_actions import catalog
    from activity.ui_actions import KNOWN_PAGES
    from bll.widgets import quick_actions as qa

    order, hidden = lists_of_user()
    shown, off = qa.hide_one(catalog(KNOWN_PAGES, order=order, hidden=hidden), body.key)
    return _payload(_save(shown, off))
