"""AI 工具的岗位硬闸：这个岗位用不了那个子功能，工具开头就回那一句（2026-11-02）。

判据只在 `bll/auth/features.py`（岗位随登录令牌下发）；这里只是给 `library_tools` / `biz_tools` / `brain_tools`
里对应着界面子功能的那几个 handler 一行闸——界面上根本不摆的功能，模型替人点了也一样不做。
回话照它们现在没权限时的写法：原因 + 「，没有删。」这类结果（铁律 12：不指路）。
`bll/ai/tools.py` 那一层按工具组、常驻工具另有一道（`features.tool_allowed`），两道并存。
"""

from __future__ import annotations

from bll.auth import features


def deny(key: str, tail: str = "") -> str:
    """空串 = 放行；否则「这个岗位用不了「X」」接上 `tail`（「，没有删。」这类结果）。"""
    if features.allowed(key):
        return ""
    return f"{features.hidden_said(key)}{tail}"
