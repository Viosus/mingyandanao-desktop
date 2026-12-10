# -*- coding: utf-8 -*-
"""网页版的主题与图标跟电脑版是同一份（2026-10-26 网页版第 0 期）。

- `web/client/src/theme/tokens.css` / `tokens.ts` 必须等于 `tools/make_web_theme.py` 按 `bll/widgets/theme.py` 现生成的——
  改了 theme.py 不重跑，这里就红；
- `web/client/src/icons/lineIcons.ts` 必须等于 `tools/make_web_icons.py` 按 `ui/widgets/line_icons.py` 现生成的；
- 侧栏上每一项的图标名（电脑版 `activity/nav_map`）网页版都有。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import make_web_icons, make_web_theme  # noqa: E402


def test_theme_files_are_generated_from_theme_py():
    for path, text in make_web_theme.outputs().items():
        assert path.is_file(), f"{path.relative_to(ROOT)} 没生成（跑 tools/make_web_theme.py）"
        assert path.read_text(encoding="utf-8") == text, \
            f"{path.relative_to(ROOT)} 与 theme.py 对不上（跑 tools/make_web_theme.py）"


def test_theme_skips_eye_tokens_and_keeps_every_other_key():
    from bll.widgets import theme

    css = make_web_theme.render_css()
    assert "--eye-" not in css
    for key in theme.LIGHT:
        if not key.startswith("eye."):
            assert make_web_theme.var_name(key) + ":" in css, key


def test_icons_are_generated_from_line_icons():
    assert make_web_icons.OUT.is_file()
    assert make_web_icons.OUT.read_text(encoding="utf-8") == make_web_icons.render(), \
        "lineIcons.ts 与 line_icons.py 对不上（跑 tools/make_web_icons.py）"


def test_every_sidebar_icon_exists_on_the_web():
    from activity.nav_map import NAV_BOTTOM, NAV_LINKS, NAV_SECTIONS

    icons = make_web_icons._literal("_ICONS")
    aliases = make_web_icons._literal("_ALIASES")
    names = {i for _t, items in NAV_SECTIONS for _k, _l, i in items} | {i for _k, _l, i in NAV_BOTTOM + NAV_LINKS}
    missing = [n for n in names if aliases.get(n, n) not in icons]
    assert not missing, missing


def test_arc_and_chevron_follow_the_desktop_geometry():
    # 左转：135 度起、逆时针 270 度——缺口朝上，起点在左上、终点在右上
    d = make_web_icons._arc(5.5, 5.5, 13, 13, 135, 270)
    assert d.startswith("M7.404 7.404 A6.5 6.5 0 1 0 16.596 7.404")
    # 右转：反方向扫，sweep-flag 换成 1
    assert " 0 1 1 " in make_web_icons._arc(5.5, 5.5, 13, 13, 45, -270)
    # 向左的折线箭头：尖在左边正中
    assert make_web_icons._chevron("left") == "M17.28 5.376 L6.72 12 L17.28 18.624"
