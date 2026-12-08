"""网页版服务端的 FastAPI 应用（2026-10-26 网页版第 0 期）。

`create_app()` 只组装、不碰进程级的东西（数据盘根换不换由 `web/server/boot.py` 管，测试用 conftest 那一份沙箱）。
启动就验的三件（不满足就拒绝启动、不降级成单机——网页版没有单机模式）：
1. 数据盘根在（同 2026-09-11 那条：指错了不许静默开空库）；
2. 本厂 `auth.yaml` 启用了账号、`cloud_secret` 与 `server_id` 都是真值；
3. 给了 `company`（生产由环境变量 `ERPF_WEB_COMPANY` 给）就必须等于 `auth.yaml` 的 `server_id`。

路由前缀一律 `/api`；前端打包产物（`web/client/dist`）在就挂在根上。错误一律回 `{"detail": 中文}`，异常原文只进日志。
一家厂照旧一个进程，对外只有一个网址（2026-11-08，`web/server/peers.py`）：同机另几家的端口在 `AppState.peers`，
登录时按账号把会话交给那一家（`routers/account.py`）。
"""

from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from web.server import peers as peer_ports
from web.server import settings as web_settings
from web.server.glassauth import GlassAuth
from web.server.jobs import JobRunner
from web.server.ratelimit import LoginLimiter
from web.server.sessions import SessionStore

_LOG = logging.getLogger(__name__)

DIST_DEFAULT = Path(__file__).resolve().parents[1] / "client" / "dist"


@dataclass
class AppState:
    company: str
    auth_cfg: dict
    settings: dict
    glass: GlassAuth
    sessions: SessionStore
    jobs: JobRunner
    limiter: LoginLimiter
    #: 同机另几家的网页版进程：{公司: 端口}（2026-11-08 只有一个网址，`web/server/peers.py`）
    peers: dict = field(default_factory=dict)
    #: 去那几家进程交会话用的 transport（测试注入；生产是 None = 真连 127.0.0.1）
    peer_transport: httpx.BaseTransport | None = None
    #: 去明言大脑服务器用的 transport（测试注入假服务器；生产是 None = 真连）
    brain_transport: httpx.BaseTransport | None = None
    #: 明言AI：一人一份对话服务（第 4 期，`web/server/chat.py`）
    chats: object | None = None
    #: AI 收件箱：整个进程一份（这一家厂的状态片与后台核对，第 7 期，`web/server/inbox.py`）
    inbox: object | None = None
    #: 合同草稿：整个进程一份，只给本机的手机服务端用（2026-11-08，`web/server/drafts.py`）
    drafts: object | None = None

    @property
    def cookie_name(self) -> str:
        return f"{self.settings['session']['cookie_name']}_{self.company}"

    @property
    def refresh_s(self) -> float:
        return float(self.settings["auth"]["refresh_minutes"]) * 60

    @property
    def secure_cookie(self) -> bool:
        return bool(self.settings["session"]["secure_cookie"])

    @property
    def max_age_s(self) -> int:
        return int(self.settings["session"]["absolute_days"]) * 86400


def _is_real(value) -> bool:
    text = str(value or "").strip()
    return bool(text) and not text.upper().startswith("TODO")


def check_startup(company: str | None) -> tuple[str, dict]:
    """启动前的三道检查；不过就抛 RuntimeError（中文原因）。回 (公司, auth 配置)。"""
    from bll.auth.service import load_auth_config
    from bll.config import data_root

    root = data_root()
    if not root.is_dir():
        raise RuntimeError(f"数据根目录 {root} 不存在")
    auth_cfg = load_auth_config()
    if not bool(auth_cfg.get("enabled")):
        raise RuntimeError("本厂 auth.yaml 没有启用账号，网页版不跑单机模式")
    if not _is_real(auth_cfg.get("cloud_secret")):
        raise RuntimeError("本厂 auth.yaml 的 cloud_secret 没配")
    sid = str(auth_cfg.get("server_id") or "").strip()
    if not _is_real(sid):
        raise RuntimeError("本厂 auth.yaml 的 server_id 没配")
    want = str(company or os.environ.get("ERPF_WEB_COMPANY") or "").strip()
    if want and want != sid:
        raise RuntimeError(f"这个进程是给「{want}」开的，可本厂 auth.yaml 写的是「{sid}」")
    return sid, auth_cfg


def create_app(*, company: str | None = None, glassauth_transport: httpx.BaseTransport | None = None,
               brain_transport: httpx.BaseTransport | None = None,
               settings: dict | None = None, serve_frontend: bool = True,
               peers: dict | None = None, peer_transport: httpx.BaseTransport | None = None) -> FastAPI:
    """`peers`：同机另几家 {公司: 端口}；不给就看数据盘根旁边那几家的 port.env（`peers.discover`，测试里不找）。"""
    sid, auth_cfg = check_startup(company)
    conf = web_settings.normalize(settings) if settings is not None else web_settings.load()
    from bll.config import data_path

    glass = GlassAuth(auth_cfg, sid, base_url=conf["auth"]["base_url"],
                      timeout_s=float(conf["auth"]["timeout_s"]), transport=glassauth_transport)
    store = SessionStore(Path(data_path("web", "sessions.sqlite")),
                         idle_s=float(conf["session"]["idle_hours"]) * 3600,
                         absolute_s=float(conf["session"]["absolute_days"]) * 86400)
    runner = JobRunner(heavy_workers=int(conf["jobs"]["heavy_workers"]),
                       light_workers=int(conf["jobs"]["light_workers"]),
                       keep_finished_s=float(conf["jobs"]["keep_finished_minutes"]) * 60)
    state = AppState(company=sid, auth_cfg=auth_cfg, settings=conf, glass=glass, sessions=store,
                     jobs=runner, limiter=LoginLimiter(window_s=float(conf["auth"]["login_window_s"]),
                                                       max_attempts=int(conf["auth"]["login_max_attempts"])),
                     brain_transport=brain_transport,
                     peers=peer_ports.clean(peers if peers is not None else peer_ports.discover(), sid),
                     peer_transport=peer_transport)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        store.purge()
        from web.server import staging

        staging.sweep_all(float(conf["uploads"]["keep_hours"]) * 3600)
        yield
        if state.inbox is not None:
            state.inbox.shutdown()
        runner.shutdown()

    from bll.version import VERSION

    app = FastAPI(title="明言大脑网页版", version=VERSION, lifespan=lifespan,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.brain = state

    @app.exception_handler(Exception)
    async def _unhandled(_request: Request, exc: Exception):   # noqa: ANN202
        from bll.errtext import said

        _LOG.exception("网页版接口出错")
        return JSONResponse(status_code=500, content={"detail": said(exc)})

    from web.server.chat import ChatHub
    from web.server.routers import (account, badges, brain_pages, chat as chat_router, check, customer_profiles,
                                    excel as excel_router, exports, format as format_router, forms,
                                    jobs as jobs_router, knowledge, preview,
                                    prices, quote, resources, resources_write, settings_model, shell, todos, tour,
                                    uploads)

    state.chats = ChatHub()
    from web.server.inbox import InboxHub

    state.inbox = InboxHub(company=sid, auto=bool(conf["inbox"]["auto"]))

    # 第 2 期：资源页的写、预览窗、客户资料与双端同步、Excel 编辑页、交付页 / 台账 / 出订单合同的前置、表单页
    for module in (account, shell, jobs_router, todos, badges, resources, knowledge, brain_pages, uploads,
                   customer_profiles, resources_write, preview, excel_router, exports, forms,
                   # 第 3 期：核对页
                   check,
                   # 第 4 期：明言AI
                   chat_router,
                   # 第 8 期：新手引导、设置「模型」那一组
                   tour, settings_model,
                   # 第 6 期：报价页、设置「价目表」
                   quote, prices,
                   # 第 5 期：整理页
                   format_router):
        app.include_router(module.router, prefix="/api")
    # 第 7 期：资源页「AI收件箱」页签与检查项窗、知识库「AI 规矩」「公司知识」「行业通识」的维护
    from web.server.routers import inbox as inbox_router, knowledge_maintain

    for module in (inbox_router, knowledge_maintain):
        app.include_router(module.router, prefix="/api")
    # 2026-11-08：知识库「公司知识」「行业通识」的文件夹、标签、原件与整理分类（`bll/knowledge/classify.py` / `originals.py` / `sorting.py`）
    from web.server.routers import knowledge_classify

    app.include_router(knowledge_classify.router, prefix="/api")
    # 2026-11-05：资源页文件夹「文件」页签下面那张合同预览（电脑版 2026-11-04 那一笔，`bll/inbox/doc_preview`）
    from web.server.routers import doc_preview as doc_preview_router

    app.include_router(doc_preview_router.router, prefix="/api")
    # 2026-11-01：首页「你还可以」的「管理」与右键「不显示」（按人存）
    from web.server.routers import home as home_router

    app.include_router(home_router.router, prefix="/api")
    # 2026-11-02：侧栏「权限管理」（只给本厂管理员，同电脑版 activity/access_activity）
    from web.server.routers import access as access_router

    app.include_router(access_router.router, prefix="/api")
    # 2026-11-02：侧栏「外协管理」（只给有「外发给外协」权限的人，`bll/store/file_shares` + `bll/auth/outsource_admin`）
    from web.server.routers import outsource as outsource_router

    app.include_router(outsource_router.router, prefix="/api")
    # 2026-11-08：本机的手机服务端调的那几条（手机审单详情叫这一份收件箱读文件、排合同草稿；只认本机直连，见那个文件头）
    from web.server.drafts import DraftHub
    from web.server.routers import mobile_bridge

    state.drafts = DraftHub(runner)
    app.include_router(mobile_bridge.router, prefix="/api")
    # 2026-11-08：「AI审单」页「审几个文件」（几份散件先审、不建单，`bll/inbox/loose.py`；云文件夹那一半照资源页那一条）
    from web.server.routers import audit as audit_router

    app.include_router(audit_router.router, prefix="/api")
    # 2026-12-02：车间草稿本——浏览器会话门（/api/shop/*）与本机手机桥（/api/bridge/shop/*）共用 `shop_api` 一份处理函数；
    # 取增量靠的版本板是全进程一份（`shop_hub`，一家公司一个进程），建应用时清空
    from web.server import shop_hub
    from web.server.routers import shop as shop_router, shop_bridge

    shop_hub.reset()
    app.include_router(shop_router.router, prefix="/api")
    app.include_router(shop_bridge.router, prefix="/api")
    # 2026-12-04：手机报价（App 报价页、录音实时报价卡、导出合同都交给这里算，`bll/quote/mobile.py`）
    from web.server.routers import quote_bridge

    app.include_router(quote_bridge.router, prefix="/api")
    # 2026-12-07：更新公告（底栏「公告」，正文同电脑版 config/prompt_release_notes.md；`/api/shell` 交摆哪几节、有没有没看过的）
    from web.server.routers import release_notes as release_notes_router

    app.include_router(release_notes_router.router, prefix="/api")
    # 2026-12-07：资源页文件夹「外协」「返利明细」两个页签（`bll/store/outsource_tab.py`、`bll/rebate_form.py`）
    from web.server.routers import folder_tabs

    app.include_router(folder_tabs.router, prefix="/api")

    if serve_frontend:
        dist = Path(conf["frontend"]["dist"]) if conf["frontend"]["dist"] else DIST_DEFAULT
        if (dist / "index.html").is_file():
            app.mount("/", frontend_files(str(dist)), name="frontend")
    return app


#: 前端产物的缓存头（2026-11-08 用户报「网页版的侧边栏根本没法用」查出）：原先什么缓存头都不给，浏览器按启发式缓存把
#: 旧的首页与主脚本留着用，一次发布之后它去取的上一版页面脚本全是 404，点哪一页都没反应。
#: 带指纹的 `assets/*`（文件名里就是内容的哈希）长缓存、不再问；别的（首页 index.html、logo）每次都问一声（no-cache = 照用缓存之前先问，
#: 没变回 304，不是不缓存）。发布时上一版的 assets 留两周（`web/deploy/publish_web.sh`），前端取不到还会自己刷新一次（`shell/staleBuild.ts`）
ASSET_CACHE = "public, max-age=31536000, immutable"
PAGE_CACHE = "no-cache"


def frontend_files(directory: str):
    """挂前端打包产物的 StaticFiles，按路径补缓存头（见 `ASSET_CACHE` / `PAGE_CACHE`）。"""
    from fastapi.staticfiles import StaticFiles

    class FrontendFiles(StaticFiles):
        async def get_response(self, path, scope):
            response = await super().get_response(path, scope)
            head = path.replace(os.sep, "/").split("/", 1)[0]
            response.headers["Cache-Control"] = ASSET_CACHE if head == "assets" else PAGE_CACHE
            return response

    return FrontendFiles(directory=directory, html=True)
