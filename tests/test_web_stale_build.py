# -*- coding: utf-8 -*-
"""网页版发布之后浏览器还拿着上一版：侧栏点哪一页都没反应（2026-11-08 用户报「网页版的侧边栏根本没法用」查出）。

线上日志里那一下是：浏览器去取 `FormatPage-…js`、`CheckPage-…js`、`OrdersPage-…js` 全是 404——1.13.0 发布时 rsync --delete 把上一版的
页面脚本删光了，而服务端发首页时什么缓存头都不给，浏览器按启发式缓存一直用着旧首页与旧主脚本。三道一起修，这里各钉一道：
- 服务端：带指纹的 `assets/*` 长缓存、首页与别的文件 no-cache（`web/server/app.frontend_files`），304 那一条也带着；
- 发布：rsync 不删 `web/client/dist/assets/` 里上一版的文件，同步完删两周前的（`web/deploy/publish_web.sh`）；
- 前端：取不到按需加载的脚本就整页刷新一次、落到要去的那一页，30 秒内不刷第二次（`web/client/src/shell/staleBuild.ts`，路由里装上）。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

pytest.importorskip("fastapi")

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from web.server.app import ASSET_CACHE, PAGE_CACHE, frontend_files  # noqa: E402

CLIENT = ROOT / "web" / "client" / "src"


@pytest.fixture
def client(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<script src=\"assets/index-abc123.js\"></script>", encoding="utf-8")
    (dist / "assets" / "index-abc123.js").write_text("console.log(1)", encoding="utf-8")
    (dist / "logo.png").write_bytes(b"\x89PNG")
    app = FastAPI()
    app.mount("/", frontend_files(str(dist)), name="frontend")
    return TestClient(app)


def test_the_page_is_always_revalidated(client):
    for path in ("/", "/index.html", "/logo.png"):
        resp = client.get(path)
        assert resp.status_code == 200, path
        assert resp.headers["cache-control"] == PAGE_CACHE == "no-cache", path


def test_fingerprinted_assets_are_cached_for_good(client):
    resp = client.get("/assets/index-abc123.js")
    assert resp.status_code == 200
    assert resp.headers["cache-control"] == ASSET_CACHE
    assert "immutable" in ASSET_CACHE and "max-age=31536000" in ASSET_CACHE


def test_a_not_modified_answer_keeps_the_header(client):
    first = client.get("/")
    again = client.get("/", headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304
    assert again.headers["cache-control"] == PAGE_CACHE
    asset = client.get("/assets/index-abc123.js")
    asset_again = client.get("/assets/index-abc123.js", headers={"If-None-Match": asset.headers["etag"]})
    assert asset_again.status_code == 304
    assert asset_again.headers["cache-control"] == ASSET_CACHE


def test_a_missing_asset_is_still_404(client):
    assert client.get("/assets/OrdersPage-gone.js").status_code == 404


def test_the_real_app_mounts_the_frontend_through_it():
    text = (ROOT / "web" / "server" / "app.py").read_text(encoding="utf-8")
    assert 'app.mount("/", frontend_files(' in text
    assert "StaticFiles(directory=str(dist)" not in text


def test_deploy_keeps_last_weeks_page_scripts():
    text = (ROOT / "web" / "deploy" / "publish_web.sh").read_text(encoding="utf-8")
    rsync = next(line for line in text.splitlines() if line.startswith("RSYNC="))
    assert "--delete" in rsync
    assert "'--filter=P_/web/client/dist/assets/*'" in rsync
    # 同步之后才删两周前的；只删 assets 里的文件
    sync_at = text.index('"$RSYNC $STAGE/ $REMOTE/ >')
    prune_at = text.index("find $REMOTE/web/client/dist/assets -type f -mtime +14 -delete")
    assert prune_at > sync_at


def test_the_client_reloads_once_when_a_page_script_is_missing():
    stale = (CLIENT / "shell" / "staleBuild.ts").read_text(encoding="utf-8")
    router = (CLIENT / "router.ts").read_text(encoding="utf-8")
    # Vite 取不到按需加载的东西时发这个事件（页面脚本、它带的样式、按需开的小窗）
    assert "vite:preloadError" in stale
    assert "Failed to fetch dynamically imported module" in stale
    # 防打转：30 秒内不刷第二次、存不了 sessionStorage 就不刷
    assert "RELOAD_GAP_MS = 30 * 1000" in stale and "sessionStorage" in stale
    assert "location.reload()" in stale
    # 路由里装上，并且落到正要去的那一页
    assert "installStaleBuildReload(" in router and "router.onError(" in router
    assert "pendingTarget = to.fullPath" in router
