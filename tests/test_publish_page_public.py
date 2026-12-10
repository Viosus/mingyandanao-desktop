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
    # 没有藏起来等脚本放出来的块（只认 HTML 的 hidden 属性；CSS 里的 overflow: hidden 不算）
    assert not re.search(r"<[^>]*\shidden(?:[\s=>])", page) and "[hidden]" not in page


def test_top_bar_links_the_company_site_manual_and_the_phone_page():
    """2026-11-17 用户「把电脑版和手机版的下载页和公司介绍页做链接，美术风格要统一」：四项与官网同序同字。"""
    from tools.publish_release import SITE_NAV

    page = _page()
    nav = page[page.index('<nav class="nav-links"'):page.index("</nav>")]
    assert [label for label, _ in SITE_NAV] == ["首页", "使用手册", "电脑版下载", "手机版下载"]
    at = [nav.index(f'href="{href}"') for _, href in SITE_NAV]
    assert at == sorted(at), "顶栏顺序要与官网一致"
    assert 'href="/erpf/" aria-current="page"' in nav            # 本页那一项标出来
    assert nav.count("aria-current") == 1
    assert 'href="/sales-mzy/dist"' in nav                      # 手机版指明之言那台，不是锦绣前程那台
    assert "锦绣" not in page and "/sales/dist" not in page
    # 标志是页内矢量（与官网同一组多边形），不引外部图片
    assert '<g id="mark">' in page and page.count('<use href="#mark"/>') == 2 and "<img" not in page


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
