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

from web.server import features as fx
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


def _can_share_out() -> bool:
    """这个人有没有「外发给外协」（判据 `bll/auth/caps.has`；判不出来就不摆）。"""
    from bll.auth import caps

    try:
        return caps.has(caps.SHARE_OUT)
    except Exception:  # noqa: BLE001 - 判不出来就不摆
        return False


def _tab_ok(key: str) -> bool:
    from bll.auth import limits

    try:
        return limits.tab_visible(key)
    except Exception:  # noqa: BLE001 - 判不出来就照旧摆（同电脑版：判不出不另加限制）
        return True


def _kb_guide_ok(ident) -> bool:
    """「引导录入」摆不摆（同电脑版 `DictActivity._guide_allowed`）。判不出来照旧摆着。"""
    try:
        from bll.ai import work_modes

        return work_modes.kb_guide_allowed() and fx.allowed("chat", ident)
    except Exception:  # noqa: BLE001
        return True


def _kb_maintain_ok(ident) -> bool:
    """「AI 维护」摆不摆（同电脑版 `DictActivity._maintain_allowed`）。判不出来照旧摆着。"""
    try:
        from bll.ai import work_modes

        return work_modes.kb_maintain_allowed() and fx.allowed("chat", ident)
    except Exception:  # noqa: BLE001
        return True


def _price_maintain_ok(ident) -> bool:
    """报价页「价目表」那一段的「AI 维护」摆不摆（同电脑版 `PricingActivity._maintain_allowed`）：用得了「价目表维护」模式
    （岗位用得了价目表、又有「维护价格」）而且岗位用得了明言AI。**判不出来按没有**（价钱那一边一律 fail closed）。"""
    try:
        from bll.ai import work_modes

        return bool(work_modes.price_maintain_allowed() and fx.allowed("chat", ident))
    except Exception:  # noqa: BLE001
        return False


@router.get("/shell")
def shell(request: Request, user: WebUser = Depends(current_user)) -> dict:
    from activity.nav_map import (AI_MAINTAIN_NAME, FOLDED_OWNER, KNOWLEDGE_GUIDE_NAME, KNOWLEDGE_MAINTAIN_NAME,
                                  KNOWLEDGE_SEGMENTS, NAV_ADMIN, NAV_BOTTOM, NAV_CAPPED, NAV_LINKS, NAV_SECTIONS)
    from bll.auth.access_admin import is_admin
    from activity.ui_actions import KNOWN_PAGES, PAGE_TITLES, open_page_target
    from bll import company
    from web.server.routers.home import cards_of_user
    from bll.erp_web import check_url, configured_url
    from bll.widgets import progress_text
    from bll.version import AI_NAME, APP_NAME, DISPLAY_VERSION, VENDOR_NAME, VERSION

    prof = company.profile()
    ident = user.ctx.identity
    links = []
    url = configured_url(prof)
    if url and not check_url(url) and fx.page_allowed("erp", ident):
        for key, label, icon in NAV_LINKS:
            if key == "erp":
                links.append({"key": key, "label": label, "icon": icon, "url": url})

    def _items(items):
        # 岗位用不了的页不摆（2026-11-02，`bll/auth/features.page_allowed`；电脑版壳层 `_sync_feature_items` 同一份判据）
        return [{"key": k, "label": label, "icon": icon} for k, label, icon in items if fx.page_allowed(k, ident)]

    return {
        "app_name": WEB_APP_NAME, "desktop_name": APP_NAME, "vendor": VENDOR_NAME, "ai_name": AI_NAME,
        "version": VERSION, "display_version": DISPLAY_VERSION,
        "company": {"id": request.app.state.brain.company,
                    "name": company.value_of("name", prof) or company.value_of("short_name", prof)},
        "nav": [{"title": title, "items": _items(items)} for title, items in NAV_SECTIONS],
        "bottom": _items(NAV_BOTTOM),
        # 只给本厂管理员摆的页（「权限管理」，摆在「设置」上方；电脑版 MainWindow._sync_admin_items 同一份判据）
        "admin": _items(NAV_ADMIN) if is_admin() else [],
        # 只给有「外发给外协」能力的人摆的页（2026-11-02 外协，`nav_map.NAV_CAPPED`；电脑版 `_sync_admin_items` 同一份判据：
        # `caps.has(SHARE_OUT)`，外协人员自己恒没有）。服务端不 import 那一页的模块（带 Qt）
        "capped": _items(NAV_CAPPED) if _can_share_out() else [],
        "links": links,
        "pages": {k: v for k, v in PAGE_TITLES.items() if fx.allowed(k, ident)},
        # 知识库的几段（电脑版 activity/nav_map.KNOWLEDGE_SEGMENTS 同一份）；看不到公司知识库 / AI 规则的人那几段不摆
        # （2026-11-01 权限管理，`bll/auth/limits.tab_visible`，电脑版知识库页同一份判据）；岗位用不了的那几段也不摆（`kb.<段>`）
        "knowledge_segments": [{"key": k, "label": zh} for k, zh in KNOWLEDGE_SEGMENTS
                               if _tab_ok(k) and fx.allowed(f"kb.{k}", ident)],
        # 知识库页头「引导录入」那颗键的名字（2026-11-22，电脑版 `knowledge_header.GUIDE_NAME` 同一份）：这个人用不了
        # 知识库引导（看不到公司知识库、岗位用不了知识库或明言AI）时是空串、不摆
        "kb_guide": KNOWLEDGE_GUIDE_NAME if _kb_guide_ok(ident) else "",
        # 它左边那颗「AI 维护」（2026-11-24，电脑版 `knowledge_header.MAINTAIN_NAME` 同一份）：用不了知识库维护时空串、不摆
        "kb_maintain": KNOWLEDGE_MAINTAIN_NAME if _kb_maintain_ok(ident) else "",
        # 报价页「价目表」那一段页头的「AI 维护」（2026-12-06，电脑版 `pricing_activity` 同一个名字）：用不了价目表维护时空串、不摆
        "price_maintain": AI_MAINTAIN_NAME if _price_maintain_ok(ident) else "",
        # 首页「你还可以」那几张卡（电脑版 activity/home_actions.registry）：照这个人存下的两张单子排（2026-11-01，
        # `routers/home.py`），没存过照本厂 ui.yaml；网页版做得了哪几张由前端认（目标页做好了、那件事网页上也做得了才摆）；
        # 岗位用不了那一页 / 那一件事的卡不摆
        "quick_actions": [c for c in cards_of_user() if _quick_ok(c, ident)],
        # 「打开某页」实际落到哪一页（关于 → 设置的「关于」一组、知识库 → dict），同电脑版 `ui_actions.open_page_target`
        "open_targets": {k: list(open_page_target(k)) for k in KNOWN_PAGES if fx.allowed(k, ident)},
        # 收进别处的页 → 归哪一项（右键那一项时摆「打开『X』」，同电脑版 Sidebar._build_nav_menu）
        "folded": dict(FOLDED_OWNER),
        # 底栏那枚环旁边那一句的样子（电脑版 bll/widgets/progress_text 同一份，浏览器照它填空）
        "progress": dict(progress_text.TEMPLATES),
        # 首页会话框「收入文件夹」（2026-11-05，同电脑版 `home_activity.build_into_folder_menu`）：键名与菜单那两项；
        # 这个账号不能新建（岗位用不了「新建订单」、或只看标过「信息收集完全」）时第二项空着、不摆
        "into_folder": _into_folder_words(ident),
        # 岗位（2026-11-02，`bll/auth/features`）：用不了的全部键（页 + 子功能；页面 key 的别名也在，浏览器 `session.can(key)`
        # 一查就行）、岗位名（没岗位是空串）、登录后落在哪一页（首页用不了就落在能用的第一页）
        "hidden": hidden_keys(ident),
        "role": fx_role_name(ident),
        "first_page": fx_first_page(ident),
        # 更新公告（2026-12-07，`routers/release_notes.py`）：底栏「公告」那颗的名字、摆哪几节、这个人有没有没看过的
        "release_notes": _release_notes(),
    }


def _release_notes() -> dict:
    try:
        from web.server.routers.release_notes import notes_payload

        return notes_payload()
    except Exception:  # noqa: BLE001 - 公告读不出不拦外壳，键照摆、一节都没有
        from bll import release_notes

        return {"button": release_notes.BUTTON_NAME, "title": release_notes.DIALOG_TITLE,
                "close": release_notes.CLOSE_NAME, "empty": release_notes.EMPTY_SAID, "sections": [], "unseen": False}


def _into_folder_words(ident) -> dict:
    from bll.widgets import format_text as ft
    from web.server.routers.resources_write import _can_new_folder

    return {"name": ft.INTO_FOLDER, "existing": ft.INTO_EXISTING,
            "new": ft.TO_FOLDER_NEW if _can_new_folder(ident) else "", "nothing": ft.TO_FOLDER_NOTHING}


#: 首页「你还可以」每一张卡是哪个子功能的门（`activity/home_actions` 的卡 key → `bll/auth/features` 的键）；
#: 没在这里的卡只看它去的那一页用不用得了
QUICK_FEATURES = {
    "new_order_folder": "orders.new", "add_customer": "customers.new", "add_knowledge": "kb.pages",
    "export_contract": "format.xlsx", "export_order": "format.xlsx", "drawing_extract": "format.xlsx",
}


def _quick_ok(card: dict, ident) -> bool:
    need = QUICK_FEATURES.get(str(card.get("key") or ""))
    return fx.page_allowed(str(card.get("page") or ""), ident) and (not need or fx.allowed(need, ident))


def hidden_keys(ident) -> list:
    """他用不了的全部键，外加指向用不了那一页的别名（`dict` / `about` / `deliver` / `excel` / `form`）。"""
    from bll.auth import features

    try:
        hidden = list(features.hidden_keys(ident))
    except Exception:  # noqa: BLE001 - 判不出不另加限制
        return []
    gone = set(hidden)
    hidden.extend(alias for alias, target in features.PAGE_ALIASES.items() if target in gone)
    # 外协人员看不到文件夹里那张合同预览（2026-11-05，`routers/doc_preview._not_outsourcer`）：岗位勾了也不摆
    from bll.auth import limits

    if limits.is_outsourcer(ident) and "orders.preview" not in gone:
        hidden.append("orders.preview")
    # 看不到 AI 规则的人：整理页「转换规则」那颗键不摆（同电脑版 `format_activity._sync_rule_entries` 两道任一不过就不摆）
    try:
        rules_hidden = not limits.can_view_rules(ident)
    except Exception:  # noqa: BLE001 - 判不出来就照旧摆着（同电脑版）
        rules_hidden = False
    if rules_hidden and "format.rules" not in gone:
        hidden.append("format.rules")
    return hidden


def fx_role_name(ident) -> str:
    from bll.auth import features

    try:
        return features.role_name(ident)
    except Exception:  # noqa: BLE001
        return ""


def fx_first_page(ident) -> str:
    from bll.auth import features

    try:
        return features.first_page(ident)
    except Exception:  # noqa: BLE001
        return "home"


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
    # 框里什么都没打：列出全部页面、不查库（2026-11-05 对齐电脑版 quick_switcher._render：空词那一次 match_pages 交回全部）
    hits = list(quick.match_pages(text, SWITCHER_PAGES))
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
    # 岗位用不了那一页的结果不摆（2026-11-02；同电脑版 Ctrl+K 不列用不了的页）
    ident = user.ctx.identity
    return {"q": text, "problems": problems,
            "hits": [{"group": h.group, "title": h.title, "subtitle": h.subtitle, "page": h.page,
                      "params": dict(h.params), "ask": h.ask} for h in hits
                     if not h.page or fx.page_allowed(h.page, ident)]}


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
