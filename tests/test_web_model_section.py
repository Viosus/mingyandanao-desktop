# -*- coding: utf-8 -*-
"""设置 →「模型」那一组（2026-10-27 网页版第 8 期）：电脑版与网页版同一份字（`bll/widgets/model_text`）。

- 电脑版那几句挪进 bll 之后逐字不变（key 打码、缓存那一行、清掉之后那一句）；
- 网页上不摆主机、库名、桶名、endpoint 与 key 的任何字，缓存那一行不摆服务器上的目录；
- 「清理缓存」只给管理员（服务器上一家公司共用那一份），清掉的只是缓存目录下的东西。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def test_masking_and_cache_lines_read_like_the_desktop():
    from bll.widgets import model_text as mt

    assert mt.mask_key("") == "未配置" and mt.mask_key("TODO(plant)") == "未配置"
    assert mt.mask_key("sk-1234567890abcd") == "已配置（sk-1••••cd）"
    assert mt.mask_key("sk-1234567890abcd", ends=False) == "已配置（••••）"
    assert mt.cache_line(("", 0, 0)) == "云存储还没配好，本机还没有缓存目录。"
    assert mt.cache_line(("D:/c", 0, 0)) == "还没有缓存文件。目录：D:/c"
    assert mt.cache_line(("D:/c", 0, 0), show_root=False) == "还没有缓存文件。"
    assert mt.cache_line(("D:/c", 3, 2 * 1024 * 1024)) == "3 份、共 2.0 MB。目录：D:/c"
    assert mt.cache_line(("D:/c", 3, 2 * 1024 * 1024), show_root=False) == "3 份、共 2.0 MB。"
    assert mt.clear_cache(("", 0, 0)) == "本机没有缓存文件。"


def test_clear_cache_only_empties_the_cache_folder(tmp_path):
    from bll.widgets import model_text as mt

    root = tmp_path / "cache" / "blobs" / "bucket"
    (root / "a").mkdir(parents=True)
    (root / "a" / "x.bin").write_bytes(b"x" * 10)
    (root / "y.bin").write_bytes(b"y")
    keep = tmp_path / "archive" / "keep.xls"
    keep.parent.mkdir()
    keep.write_bytes(b"k")
    assert mt.clear_cache((str(root), 2, 11)) == "已清掉 2 份缓存。"
    assert root.is_dir() and not any(root.iterdir())
    assert keep.read_bytes() == b"k", "archive/ 一个字节都不碰"


def test_llm_rows_hide_hosts_and_keys_on_the_web():
    from bll.widgets import model_text as mt

    cfg = {"mock": False,
           "text": {"model": "qwen3.8-max", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
                    "api_key": "sk-secretsecretsecret"},
           "vision": {"model": "qwen3.8-flash", "base_url": "https://dashscope.aliyuncs.com/v1", "api_key": ""}}
    desk = dict(mt.llm_rows(cfg))
    assert desk["文本模型"] == "qwen3.8-max　@　https://dashscope.aliyuncs.com/compatible-mode/v1"
    assert desk["文本 key"] == "已配置（sk-s••••et）" and desk["视觉 key"] == "未配置"
    web = dict(mt.llm_rows(cfg, show_host=False, key_ends=False))
    assert web["文本模型"] == "qwen3.8-max" and web["文本 key"] == "已配置（••••）"
    assert web["运行模式"] == "联网调用真实模型"
    assert not any("aliyuncs" in v or "sk-" in v for v in web.values())


pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from web.server import testing  # noqa: E402

HTTPS = "https://testserver"


def _client(app, username="czzs", password="pw"):
    client = TestClient(app, base_url=HTTPS)
    resp = testing.login(client, username, password)
    assert resp.status_code == 200, resp.text
    return client, resp.json()["csrf"]


def test_everyone_sees_the_rows_but_only_admins_clear_the_cache():
    from bll.store import blobs
    from web.server.routers.settings_model import ADMIN_ONLY

    app, fake = testing.make_app()
    fake.users["czadm"] = testing.FakeUser("pw9", membership="admin", name="管理员", caps=None)
    plain, csrf = _client(app)
    admin, acsrf = _client(app, "czadm", "pw9")
    with plain, admin:
        got = plain.get("/api/settings/model").json()
        labels = [r[0] for r in got["rows"]]
        assert labels == ["运行模式", "文本模型", "文本 key", "视觉模型", "视觉 key", "公司数据库", "云存储"]
        assert got["can_clear"] is False
        assert all("　@　" not in r[1] for r in got["rows"]), "网页上不摆模型服务的地址"
        assert "目录" not in got["cache"]
        denied = plain.post("/api/settings/cache/clear", headers={"X-CSRF-Token": csrf})
        assert denied.status_code == 403 and denied.json()["detail"] == ADMIN_ONLY

        root = blobs.cache_root()
        root.mkdir(parents=True, exist_ok=True)
        (root / "one.bin").write_bytes(b"1")
        assert admin.get("/api/settings/model").json()["can_clear"] is True
        assert admin.get("/api/settings/model").json()["cache"].startswith("1 份、共 ")
        done = admin.post("/api/settings/cache/clear", headers={"X-CSRF-Token": acsrf}).json()
        assert done["said"] == "已清掉 1 份缓存。" and done["cache"] == "还没有缓存文件。"
        assert not any(root.iterdir())
