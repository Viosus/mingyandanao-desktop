# -*- coding: utf-8 -*-
"""下载页要登录才能下（2026-11-08 安全评估：用户「担心网页上的下载包被解析」→「不考虑任何未登录的使用情况」）。

页面本身公开；安装包由 nginx 在下载前问账号服务。页上先是登录框，登录 → 换下载票 → 注销会话 → 摆出卡片。
"""
from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.publish_release import VARIANTS, build_download_page  # noqa: E402

_NOW = datetime(2026, 11, 8, 15, 0)
_INFO = {"size": 84738666, "sha": "a" * 64, "zip": True}


def _page() -> str:
    return build_download_page("1.13.0", _NOW, [(VARIANTS["win10"], _INFO), (VARIANTS["win7"], _INFO)])


def test_the_download_cards_are_hidden_until_login():
    page = _page()
    login = page.index('id="login"')
    files = page.index('<div id="files" hidden>')
    assert login < files < page.index(VARIANTS["win10"].latest)
    assert 'type="password"' in page and 'autocomplete="current-password"' in page


def test_the_script_logs_in_trades_for_a_ticket_and_logs_out():
    page = _page()
    script = page[page.index("<script>"):page.index("</script>")]
    assert '"/api/auth/login"' in script and 'client: "download"' in script
    assert script.index('"/api/auth/download-ticket"') < script.index('"/api/auth/logout"')
    assert '"X-Token": tok' in script
    # 会话令牌只在内存里过一下，不进 cookie / localStorage
    assert "document.cookie" not in script and "localStorage" not in script and "sessionStorage" not in script


def test_no_external_resources_and_a_strict_policy():
    page = _page()
    assert not re.search(r"<script[^>]+src=", page)
    assert not re.search(r"""(?:src|href)=["']https?://""", page)
    assert "Content-Security-Policy" in page and "connect-src 'self'" in page and "base-uri 'none'" in page


def test_the_old_help_text_is_still_there():
    page = _page()
    for word in ("winver", "仍然保留", "代码签名证书", "覆盖安装"):
        assert word in page
