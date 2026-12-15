# -*- coding: utf-8 -*-
"""取件主机名单挡得住「长得像」的主机名（`blobs._url_bytes` 那道闸门）。

2026-10-04：`bll/erp_link/drawings.host_allowed` 与它的写死名单生产代码零调用（真闸门是
`blobs.fetch_hosts()`，读 config/oss.yaml 的 fetch_hosts、按公司登录下发），连同
tests/test_erp_link.py 里那几条断言一起删。那几条里有一条是**唯一**锁着「后缀伪装」的：
`<允许的主机>.evil.com`。真闸门今天是逐字比（`host not in allowed`），所以是安全的；
这里把那条搬过来锁在真闸门上——哪天有人把判据改成 endswith / 子串包含，当场红。

零联网：名单打桩、httpx.get 打桩成一调用就红。
"""

from __future__ import annotations

import pytest

from bll.store import blobs
from tests.every_row import every_row

_GOOD = "oceanjacy-big-event.oss-cn-beijing.aliyuncs.com"


@pytest.fixture(autouse=True)
def _allow_only_good(monkeypatch):
    monkeypatch.setattr(blobs, "fetch_hosts", lambda: [_GOOD])
    import httpx

    def _never(*a, **k):
        raise AssertionError("名单之外的主机不许发请求")

    monkeypatch.setattr(httpx, "get", _never)


@every_row("url", [
    f"https://{_GOOD}.evil.com/a.pdf",          # 后缀伪装
    f"https://evil-{_GOOD}/a.pdf",              # 前缀粘连
    f"https://x{_GOOD}/a.pdf",                  # 前面多一个字
    f"https://{_GOOD}@evil.com/a.pdf",          # 用户信息段里写允许的主机
    "https://aliyuncs.com/a.pdf",               # 只给上级域
])
def test_a_lookalike_host_is_refused(url):
    data, _name, why = blobs.content_for_upload({"src_path": url})
    assert data is None
    assert "不在允许的取件主机名单里" in why
