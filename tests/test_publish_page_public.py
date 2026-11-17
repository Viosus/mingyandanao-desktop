# -*- coding: utf-8 -*-
"""下载页不用登录（2026-11-17 用户「下载页要账号密码登录，其实完全没必要」）。

2026-11-08 安全评估加过登录框 + 下载票脚本，这次整段拿掉：打开页面就看得到下载卡片，与手机版下载页一样。
"""
from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.publish_release import VARIANTS, build_download_page  # noqa: E402

_NOW = datetime(2026, 11, 17, 15, 0)
_INFO = {"size": 84738666, "sha": "a" * 64, "zip": True}


def _page() -> str:
    return build_download_page("1.16.0", _NOW, [(VARIANTS["win10"], _INFO), (VARIANTS["win7"], _INFO)])


def test_the_download_links_show_without_logging_in():
    page = _page()
    assert f'href="{VARIANTS["win10"].latest}"' in page and f'href="{VARIANTS["win7"].latest}"' in page
    assert " hidden" not in page and "[hidden]" not in page


def test_no_login_form_and_no_script():
    page = _page()
    for word in ('type="password"', "<form", "<input", "<script", "/api/auth/", "登录"):
        assert word not in page, word


def test_no_external_resources_and_a_strict_policy():
    page = _page()
    assert not re.search(r"""(?:src|href)=["']https?://""", page)
    assert "Content-Security-Policy" in page and "base-uri 'none'" in page
    assert "script-src" not in page   # 页上没有脚本，CSP 也不给内联脚本开口子


def test_the_old_help_text_is_still_there():
    page = _page()
    for word in ("winver", "仍然保留", "代码签名证书", "覆盖安装"):
        assert word in page
