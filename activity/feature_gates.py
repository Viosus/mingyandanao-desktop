"""页里的子功能按岗位开门关门：各页共用的一小截（2026-11-02）。

由来：用户「每一个能使用的功能都需要可以管理，若是有些功能不被允许使用，那么用户的界面上根本就不显示此功能
相应的选项和界面」「每一个功能下面的子功能的使用也要能管理」。**判据只在 `bll/auth/features.py`**（岗位随登录令牌下发），
这里只管「这一页上那几把钥匙此刻开不开」：建页时算一次、换身份（登录 / 登出 / 刷新配置，壳层逐页调 `on_identity_changed`）
再算一次，建菜单、摆键、硬调到时都问它——不在每一次右键、每一张卡片上重读一遍凭证。

口径（同 `features.py` 文件头）：
- 用不了 = **根本不摆**（`hide`），不是灰着；硬走到（AI 工具、`apply_params`、老调用）只回 `features.hidden_said` 那一句
  （结果 + 原因，不指路，铁律 12）。
- 单机 / 没登录 / admin / 没岗位 → 全有（`features.allowed` 自己判），所以老用户的界面一个像素不变。
- 目录外的键恒能用（不归岗位管）。
"""

from __future__ import annotations

from bll.auth import features


class PageFeatures:
    """一页登记的那几把钥匙此刻的开合。`keys` 是这一页要问的键；没登记的键现问 `features.allowed`。"""

    def __init__(self, *keys: str) -> None:
        self._keys: tuple[str, ...] = tuple(keys)
        self._off: set[str] = set()
        self.reload()

    def reload(self) -> set[str]:
        """按此刻的身份重算；返回用不了的那几个键。"""
        self._off = {k for k in self._keys if not features.allowed(k)}
        return set(self._off)

    def ok(self, key: str) -> bool:
        """这把钥匙开不开（登记过的按上次 `reload` 的结果，没登记的现问）。"""
        if key in self._keys:
            return key not in self._off
        return features.allowed(key)

    def off(self, key: str) -> bool:
        return not self.ok(key)

    @staticmethod
    def said(key: str) -> str:
        """硬走到一个用不了的功能时说的那一句。"""
        return features.hidden_said(key)

    def place(self, widget, key: str) -> bool:
        """按钥匙摆 / 藏一个控件（藏 = `hide()`，不是灰）。返回摆没摆。"""
        on = self.ok(key)
        if widget is not None:
            widget.setVisible(on)
        return on
