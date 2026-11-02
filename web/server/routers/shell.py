"""外壳要的数据（2026-10-26 网页版第 0 期）：侧栏名册、底栏统计、Ctrl+K、关于。

一律从电脑版同一份判据取，前端不抄词表（计划第四节第 6 条「注册表驱动」）：
- 侧栏分组与项：`activity/nav_map.NAV_SECTIONS / NAV_BOTTOM`（纯数据、零 Qt）；页面中文名：`activity/ui_actions.PAGE_TITLES`；
- ERP 那一项只在本厂资料写了地址时才有（`bll/erp_web.configured_url` + `check_url`；网页上是新标签页打开，不起 Edge）；
- 底栏统计：`bll/store/stores.order_stats_text`（按这个人的限制数）；连不上库时说「公司数据库未连接：第一句」，全文另给；
- Ctrl+K：`bll/search/quick.search_local` + `match_pages`（页面名册 `activity/nav_map.SWITCHER_PAGES`，与电脑版同一份）；
- 关于：软件、数据库、CAD 通道三框（电脑版「关于」四框里的「文档」是装机目录里的文件，网页上没有，账本里记着）。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from web.server.deps import WebUser, current_user, no_user

router = APIRouter()

DB_DOWN_HEAD = "公司数据库未连接"


def _first_sentence(text: str) -> str:
    text = str(text or "").strip()
    for mark in "。！？":
        if mark in text:
            return text.split(mark, 1)[0]
    return text


@router.get("/health", dependencies=[Depends(no_user)])
def health(request: Request) -> dict:
    from bll.version import VERSION

    return {"ok": True, "version": VERSION, "company": request.app.state.brain.company}


def _tab_ok(key: str) -> bool:
    from bll.auth import limits

    try:
        return limits.tab_visible(key)
    except Exception:  # noqa: BLE001 - 判不出来就照旧摆（同电脑版：判不出不另加限制）
        return True


@router.get("/shell")
def shell(request: Request, user: WebUser = Depends(current_user)) -> dict:
    from activity.nav_map import FOLDED_OWNER, KNOWLEDGE_SEGMENTS, NAV_ADMIN, NAV_BOTTOM, NAV_LINKS, NAV_SECTIONS
    from bll.auth.access_admin import is_admin
    from activity.ui_actions import KNOWN_PAGES, PAGE_TITLES, open_page_target
    from bll import company
    from web.server.routers.home import cards_of_user
    from bll.erp_web import check_url, configured_url
    from bll.widgets import progress_text
    from bll.version import AI_NAME, APP_NAME, DISPLAY_VERSION, VENDOR_NAME, VERSION

    prof = company.profile()
    links = []
    url = configured_url(prof)
    if url and not check_url(url):
        for key, label, icon in NAV_LINKS:
            if key == "erp":
                links.append({"key": key, "label": label, "icon": icon, "url": url})

    def _items(items):
        return [{"key": k, "label": label, "icon": icon} for k, label, icon in items]

    return {
        "app_name": WEB_APP_NAME, "desktop_name": APP_NAME, "vendor": VENDOR_NAME, "ai_name": AI_NAME,
        "version": VERSION, "display_version": DISPLAY_VERSION,
        "company": {"id": request.app.state.brain.company,
                    "name": company.value_of("name", prof) or company.value_of("short_name", prof)},
        "nav": [{"title": title, "items": _items(items)} for title, items in NAV_SECTIONS],
        "bottom": _items(NAV_BOTTOM),
        # 只给本厂管理员摆的页（「权限管理」，摆在「设置」上方；电脑版 MainWindow._sync_admin_items 同一份判据）
        "admin": _items(NAV_ADMIN) if is_admin() else [],
        "links": links,
        "pages": dict(PAGE_TITLES),
        # 知识库的几段（电脑版 activity/nav_map.KNOWLEDGE_SEGMENTS 同一份）；看不到公司知识库 / AI 规则的人那几段不摆
        # （2026-11-01 权限管理，`bll/auth/limits.tab_visible`，电脑版知识库页同一份判据）
        "knowledge_segments": [{"key": k, "label": zh} for k, zh in KNOWLEDGE_SEGMENTS if _tab_ok(k)],
        # 首页「你还可以」那几张卡（电脑版 activity/home_actions.registry）：照这个人存下的两张单子排（2026-11-01，
        # `routers/home.py`），没存过照本厂 ui.yaml；网页版做得了哪几张由前端认（目标页做好了、那件事网页上也做得了才摆）
        "quick_actions": cards_of_user(),
        # 「打开某页」实际落到哪一页（关于 → 设置的「关于」一组、知识库 → dict），同电脑版 `ui_actions.open_page_target`
        "open_targets": {k: list(open_page_target(k)) for k in KNOWN_PAGES},
        # 收进别处的页 → 归哪一项（右键那一项时摆「打开『X』」，同电脑版 Sidebar._build_nav_menu）
        "folded": dict(FOLDED_OWNER),
        # 底栏那枚环旁边那一句的样子（电脑版 bll/widgets/progress_text 同一份，浏览器照它填空）
        "progress": dict(progress_text.TEMPLATES),
    }


@router.get("/footer")
def footer(user: WebUser = Depends(current_user)) -> dict:
    from bll.errtext import said
    from bll.store import db, stores

    try:
        conn = db.connect()
    except OSError as exc:
        full = said(exc)
        return {"stats": "", "alarm": f"{DB_DOWN_HEAD}：{_first_sentence(full)}", "alarm_full": full}
    try:
        return {"stats": stores.order_stats_text(conn), "alarm": "", "alarm_full": ""}
    finally:
        conn.close()


@router.get("/search")
def search(q: str = "", user: WebUser = Depends(current_user)) -> dict:
    from activity.nav_map import SWITCHER_PAGES
    from bll.errtext import said
    from bll.search import quick
    from bll.store import db

    text = (q or "").strip()[:60]
    hits = [] if not text else list(quick.match_pages(text, SWITCHER_PAGES))
    problems: list[str] = []
    if text:
        try:
            conn = db.connect()
        except OSError as exc:
            problems.append(said(exc))
        else:
            try:
                got, problems = quick.search_local(conn, text)
                hits = got + hits
            finally:
                conn.close()
    return {"q": text, "problems": problems,
            "hits": [{"group": h.group, "title": h.title, "subtitle": h.subtitle, "page": h.page,
                      "params": dict(h.params), "ask": h.ask} for h in hits]}


#: 网页版自己的名字（用户 2026-10-26 的说法「明言大脑的网页版」）：电脑版的 APP_NAME 是「明言大脑电脑版」，网页上不该自称电脑版
WEB_APP_NAME = "明言大脑网页版"


@router.get("/about")
def about(user: WebUser = Depends(current_user)) -> dict:
    from bll.version import DISPLAY_VERSION, VENDOR_NAME, VERSION

    return {"sections": [
        {"key": "app", "title": "软件",
         "rows": [["名称", f"{WEB_APP_NAME} {DISPLAY_VERSION}"], ["版本", VERSION], ["出品", f"{VENDOR_NAME}公司"]]},
        {"key": "db", "title": "数据库", "rows": _db_rows()},
        {"key": "cad", "title": "CAD 通道", "rows": _cad_rows()},
    ]}


def _db_rows() -> list[list[str]]:
    from bll.errtext import said
    from bll.store import db, dbapi

    try:
        conn = db.connect()
    except OSError as exc:
        return [["数据库", said(exc)]]
    try:
        kind = "公司云数据库" if dbapi.is_mysql(conn) else "本机库"
        bits = []
        for table, zh in (("orders", "订单"), ("contracts", "合同"), ("material_lines", "料单明细"),
                          ("task_sheets", "任务单"), ("files", "文件档案"), ("customers", "客户")):
            try:
                n = conn.execute(f"SELECT COUNT(1) FROM {table}").fetchone()[0]
            except Exception:  # noqa: BLE001 - 某张表读不出就不列
                continue
            bits.append(f"{zh} {n}")
        return [["数据库", kind], ["库内容", "　".join(bits) if bits else "空库"]]
    finally:
        conn.close()


def _cad_rows() -> list[list[str]]:
    from bll.dwg.service import channel_status

    st = channel_status()
    if st.get("ok"):
        return [["当前通道", str(st.get("label") or "")], ["状态", "已就绪"]]
    return [["当前通道", str(st.get("label") or "未配置")], ["状态", f"未就绪：{st.get('why') or '未配置'}"]]
