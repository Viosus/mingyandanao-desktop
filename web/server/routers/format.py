"""整理页（2026-10-27 网页版第 5 期），照电脑版 `activity/format_activity.py`：左边「要转的文件」（几份 + 框底下「临时信息」），
中间「确认转换」+「转成什么格式」+ 下面那个框，右边转换队列 +「转出来的文件」。

判据全是 bll（电脑版同一份）：能选哪几条 / 为什么转不了 / 走哪条出口 / 带哪些规则在 `bll/formats/planner.py`，一次转换的活本身在
`bll/formats/convert_jobs.py`，队里一条任务在 `bll/formats/convert_queue.py`，页上的字在 `bll/widgets/format_text.py`。
眼前这一份（框里记着的文件、料单表、队、转出来的文件）在 `web/server/format_work.py`，一人一份、在内存里。

- `GET format/meta`：六个目标、那几句话与名字；
- `GET format/context`：当前单（点名交过来的那一单 > 资源页开着的文件夹 > 检索栏写全的订单号）+ 右上角那一行；
  `POST format/carry`：这一单 AI 收件箱读到的资料（带进「临时信息」那一段，`bll/inbox/handoff`，零模型，后台任务）；
- `POST format/add`：放进框（库里的在后台取回来，按原名挂一份，判档）；回每一份是什么、那一句结果；
  `POST format/folder`：拖进框的文件夹里哪几份算单据（同电脑版摊平文件夹那一套口径，2026-11-05）；
- `POST format/sync`：框里此刻装着什么 → 第二个框摆哪几条、选哪一条、为什么转不了、确认键上写什么、料单表（Excel 料单逐格读）；
- `POST format/convert`：「确认转换」。照 `planner.route` 走；要人先定的（方向确认、逐格核对、几份图纸分开还是并成一份、
  按图上的比例那两步式）先交回问题，浏览器问完带着答案再交一次；定好了就排进这个人的队（一次转一条）；
- `GET format/queue`：队与转出来的文件；`POST format/queue/{n}/stop|drop|answers`、`GET format/queue/{n}/asks`（待补 N 格那一扇）；
- `GET format/table`、`POST format/table/cell|tick|reviewed`：逐格核对识别结果；`POST format/save_material`：存为本单料单；
- 转出来的文件：预览 / 下载走 `preview/src/<来源>/content`（没登记进库的挂在暂存号上 `staged-<号>`，登记进库的读库里那一份
  `lib-<编号>`）；`POST format/products/{id}/edit`（「修改」：交回库里的编号，浏览器进 Excel 编辑页）、
  `POST format/products/{id}/rename`（「改名」）、`POST format/products/drop`（「从列表里拿掉」）——2026-11-23，同电脑版；
  `POST format/products/{id}/erp`：录入 ERP（先回显原值，点了才存）；`GET format/compare`、`GET format/compare/side`：对照；
- `POST format/template`：「其他」那张空白表；`GET format/order_files`：从这一单的文件里选（含云端，产物也列）；
- `POST format/rules`：「转换规则」小窗摆哪一类、列哪几条；
- `GET format/folders?mode=existing|new` + `POST format/save_all`：「存进文件夹」（2026-11-23 起整理页只有这一颗；原 11-02
  中间「放进云文件夹」与 11-17 右栏「存进云文件夹」）——框里的全部文件加转出来的每一份，存进挑的那一单或新建的一单
  （后台；判据 `bll/formats/to_folder.put_all_into_folder`，电脑版同一份）；`POST format/folder_prefill`：新建那一扇预填的客户与交期。

**服务器上的路径不上屏**：交出去的话里的路径一律换成原名（同核对页 `_plain`）。
"""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from web.server import staging
from web.server.db import bad_request, not_found, open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.format_work import ECHO_GUARD_S, FETCH_VERB, MAX_SOURCES, Entry, now, session_of
from web.server.routers.check import FolderBody, _named_link, _plain, _swaps
from web.server.routers.preview import parse_source
from web.server.routers.resources import _file_row, _locked_order, _visible_order
from web.server import features as fx
from web.server.features import require_feature

# 岗位用不了「整理」这一页的人（2026-11-02，`bll/auth/features`）：整个 router 403、照实说一句；
# 页里的子功能（六个目标 `format.<目标>`、转换规则、存为本单料单、录入 ERP）各在那一条接口上再拦一道
router = APIRouter(dependencies=[Depends(require_feature("format"))])

#: 会去读 PDF 内容的那几个目标（方向确认窗只为它们问；转 DXF 不在里面——矢量图纸那条自己按 /Rotate 算坐标）
ROTATE_TARGETS = ("text", "xlsx", "pdf", "docx", "image")


# ── 请求体 ───────────────────────────────────────────────────────────────


class SourceIn(BaseModel):
    src: str
    name: str = ""
    sheets: list[str] | None = None
    pages: list[int] | None = None


class BoxBody(BaseModel):
    sources: list[SourceIn] = Field(default_factory=list)
    notes: str = ""
    #: 框里那段临时信息里 AI 收件箱带进来、原样没动的那一段（「临时信息这一次没用上」只为人自己写的字说）
    carried: str = ""
    target: str = "xlsx"
    option: str = ""
    #: 人明确点过的那一条（换了目标再换回来要接着选上）
    keep: str = ""
    order_id: int | None = None
    template: str = ""
    #: 「当版式的空白表」那个框里勾了哪几张工作表（None / 空 = 没勾过，照打开时那一张；同电脑版 `_sheet_picks` 把
    #: 那个框的勾选并进这一次转换的 `sheet_pick.only`，`custom_form.read_blank_form` 按 `first_kept` 用勾的那一张）
    template_sheets: list[str] | None = None
    #: 「其他」那张空白表是什么单据（2026-11-13 放表后的小窗定的版式 key；空 = 没定，只带「都适用」的规则）
    template_kind: str = ""


class ConvertBody(BoxBody):
    #: 方向确认窗的答案：{来源: {页序号（原件里从 0 数）: 顺时针度数}}；None = 还没问
    rotations: dict[str, dict[str, int]] | None = None
    #: 几份图纸转 PDF：split / merge；空 = 还没问
    merge: str = ""
    #: 「按图上的比例」：回显过的比例原文（按它转）
    scale: str = ""
    #: 首页交接直接开跑那一趟：框里的临时信息这一趟不用
    ignore_notes: bool = False


# ── 名字与当前单 ─────────────────────────────────────────────────────────


@router.get("/format/meta")
def meta(request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.formats import convert_queue as cq
    from bll.formats import planner
    from bll.formats.content import NOTES_NAME
    from bll.check import orchestrate as orc
    from bll.formats import rules_window
    from bll.formats.pdf_rotate import turn_text
    from bll.sources.scanner import skip_patterns
    from bll.widgets import format_text as ft
    from web.server.routers.uploads import _limits

    # 岗位用不了的目标不摆（`format.<目标>`，2026-11-02）：判据只在 `planner.targets_for`（电脑版整理页同一份）
    ident = user.ctx.identity
    max_bytes, _keep_s = _limits(request)
    return {
        "page_title": ft.PAGE_TITLE,
        # 往框里交文件（2026-11-09，同核对页 `check/meta`）：一份最多多大，超过的浏览器先不传、点名说原因；
        # 拖进来的文件夹里名字对得上这几个模式的先不传（`scanner.skip_patterns`：锁文件、CAD 的 .bak 自动备份…，
        # format/folder 照旧再挑一遍）
        "upload_max_bytes": max_bytes,
        "folder_skip": list(skip_patterns()),
        "targets": [{"value": v, "label": label} for v, label in planner.targets_for(ident)],
        "names": {
            "source": ft.SOURCE_BOX, "notes": NOTES_NAME, "template": ft.TEMPLATE_BOX, "caption": ft.FORMAT_CAPTION,
            "confirm": ft.CONFIRM, "stop": ft.STOP, "stopping": ft.STOPPING_BUTTON, "save_material": ft.SAVE_MATERIAL,
            "rules": ft.RULES, "products": ft.PRODUCTS, "cancel": ft.CANCEL,
            # 一颗「存进文件夹」（2026-11-23，同电脑版）与「转出来的文件」下面那两颗、右键那一项、改名那一扇的字
            "save_to_folder": ft.SAVE_TO_FOLDER, "product_edit": ft.PRODUCT_EDIT,
            "product_rename": ft.PRODUCT_RENAME, "product_drop": ft.PRODUCT_DROP,
            "rename_title": ft.RENAME_TITLE, "rename_field": ft.RENAME_FIELD,
            "order_files_title": ft.ORDER_FILES_TITLE, "order_files_ok": ft.ORDER_FILES_OK,
            "review_title": ft.REVIEW_TITLE, "review_ok": ft.REVIEW_OK,
            "drawings_pdf_title": ft.DRAWINGS_PDF_TITLE, "erp_title": ft.ERP_TITLE, "erp_confirm": ft.ERP_CONFIRM,
            "compare_original": ft.COMPARE_ORIGINAL, "compare_product": ft.COMPARE_PRODUCT,
        },
        "product_columns": list(ft.PRODUCT_COLUMNS),
        # 「存进文件夹」点了弹的那几项（2026-11-23 起整理页只有这一颗，同电脑版 `build_folder_menu`）：存进本单 /
        # 存进已有文件夹 / 新建文件夹；岗位用不了「存进本单」、不能新建的人那一项不摆（`format_text.products_folder_menu`）
        "products_folder_menu": [{"key": k, "label": label} for k, label in ft.products_folder_menu(
            can_save=fx.allowed("format.save_material", ident), can_new=_can_new_folder(ident))],
        # 文件名下面那一格（勾哪几张工作表）：同核对页 `orchestrate.SHEETS_ALL / SHEETS_SOME`
        "sheets_all": orc.SHEETS_ALL, "sheets_some": orc.SHEETS_SOME,
        "source_menu": [{"key": k, "label": label} for k, label in ft.SOURCE_MENU],
        "queue_menu": [{"key": k, "label": label} for k, label in ft.QUEUE_MENU],
        # 「录入 ERP」那一项：岗位用不了（`format.erp_entry`）、本厂资料有 ERP 地址（程序直连 ERP 录的厂，2026-11-20 起
        # 只录这一单「已制合同」里的合同，在电脑版资源页录）就不摆
        "product_menu": [{"key": k, "label": label} for k, label in ft.PRODUCT_MENU
                         if k != "erp" or (fx.allowed("format.erp_entry", ident) and not _erp_direct())],
        "drawings_pdf_choices": [{"value": v, "label": label} for v, label in ft.DRAWINGS_PDF_CHOICES],
        "rules_window": {"columns": list(rules_window.SCOPE_COLUMNS),
                         "tabs": [{"key": k, "label": label} for k, label in rules_window.OWNER_TABS]},
        "steps": {"done": "done", "now": "now", "todo": "todo"},
        "rotate": {
            "title": ft.ROTATE_TITLE, "ok": ft.ROTATE_OK, "cancel": ft.CANCEL, "no_render": ft.ROTATE_NO_RENDER,
            "one": [{"key": k, "label": label, "deg": d} for k, label, d in ft.ROTATE_ONE],
            "all": [{"key": k, "label": label, "deg": d} for k, label, d in ft.ROTATE_ALL],
            # 浏览器里填空：{index} {total} / {name} / {n}，转了多少的说法照 pdf_rotate.turn_text
            "title_many": ft.rotate_title(7, 9).replace("7", "{index}", 1).replace("9", "{total}", 1),
            "question": ft.rotate_question("{name}"),
            "page": ft.rotate_page_label(6).replace("7", "{n}", 1),
            "turns": {str(d): turn_text(d) for d in (90, 180, 270)},
            "note_none": ft.rotate_note("", 0, []),
            "note_turn": ft.rotate_note("{turn}", 0, []),
            "note_count": ft.ROTATE_COUNT,
            "note_suggested": ft.ROTATE_SUGGESTED,
        },
        "open_states": list(cq.OPEN_STATES),
        "said": {
            "no_current": ft.NO_CURRENT, "cancelled": ft.CANCELLED, "rotation_cancelled": ft.ROTATION_CANCELLED,
            "finding_scale": ft.FINDING_SCALE, "stopping": ft.STOPPING, "stopping_keep": ft.STOPPING_KEEP,
            "template_gone": ft.TEMPLATE_GONE, "erp_skipped": ft.ERP_SKIPPED,
            "review_cancelled": ft.review_cancelled("转"), "review_cancelled_save": ft.review_cancelled("存"),
            "save_cancelled": ft.SAVE_CANCELLED, "save_nothing": ft.SAVE_NOTHING,
            "pick_one_product": ft.PICK_ONE_PRODUCT,
            # 一份没传上去（同核对框那一句 `orchestrate.box_upload_failed`）与超过上传上限那一句（`staging.TOO_LARGE`）
            "upload_failed": orc.box_upload_failed("{name}", "{why}"),
            "too_large": staging.TOO_LARGE.format(mb=max_bytes // (1024 * 1024)),
        },
    }


def _context_of(row: dict | None, review: str = "") -> dict:
    from bll.store.order_ops import order_said
    from bll.widgets import format_text as ft

    if not row:
        return {"order_id": None, "line": ft.context_line(None), "who": ""}
    ctx = {"order_id": int(row["id"]), "order_no": str(row.get("order_no") or ""),
           "customer": str(row.get("customer") or ""), "project": str(row.get("project_name") or "")}
    return {**ctx, "line": ft.context_line(ctx, review),
            "who": order_said({"order_no": row.get("order_no"), "customer": row.get("customer"),
                               "project_name": row.get("project_name")})}


def _order_row(conn, oid) -> dict | None:
    if oid is None:
        return None
    try:
        return _visible_order(conn, int(oid))
    except Exception:  # noqa: BLE001 - 看不见 / 删了：当没有
        return None


@router.get("/format/context")
def context(order_id: int | None = Query(None), folder: int | None = Query(None), order_no: str = Query(""),
            review: str = Query(""), user: WebUser = Depends(current_user)) -> dict:
    """当前单：点名交过来的那一单 > 资源页开着的那个文件夹 > 检索栏「订单号」里写全的那一单；都没有回 order_id 空。
    点名的那一单看不见（只看已确认的账号、删了）照实说一句、不钉。"""
    from bll.auth import limits

    said = ""
    with open_conn() as conn:
        row = None
        if order_id is not None:
            got = conn.execute("SELECT id, status FROM orders WHERE id = ?", (int(order_id),)).fetchone()
            if got is None:
                said = "库里没有这一单。"
            elif not limits.can_see(conn, dict(got)):
                said = limits.hidden_said() + "。"
            else:
                row = _order_row(conn, order_id)
        if row is None and folder:
            row = _order_row(conn, folder)
        if row is None and not said:
            row = _locked_order(conn, order_no)
    out = _context_of(row, review)
    if said:
        out["said"] = said
    return out


class CarryBody(BaseModel):
    order_id: int


@router.post("/format/carry")
def carry(body: CarryBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """这一单 AI 收件箱读到的资料（零模型）：回 {block, review}；没算成回空。浏览器照电脑版 `_apply_carry` 放进临时信息。"""
    with open_conn() as conn:
        _visible_order(conn, int(body.order_id))
    oid = int(body.order_id)

    def work(job):
        from bll.inbox import handoff
        from bll.store import db

        conn = db.connect()
        try:
            block, review = handoff.for_order(conn, oid)
        finally:
            conn.close()
        return {"order_id": oid, "block": str(block or ""), "review": str(review or "")}

    return {"job_id": request.app.state.brain.jobs.submit(user.key, "format_carry", work).id}


# ── 放进框 ───────────────────────────────────────────────────────────────


def _sniff(path: Path):
    from bll.formats.sniff import sniff

    try:
        return sniff(path)
    except Exception:  # noqa: BLE001 - 判不出就只显示文件名
        from bll.formats.sniff import Sniff

        return Sniff(path=str(path), kind="unknown", why="这种文件还不会读")


def _describe(path: Path, got) -> tuple[int, list]:
    """PDF 几页（不止一页才摆选页那一格）、工作簿几张表（不止一张才摆选表那一格）。"""
    pages, sheets = 0, []
    try:
        if got is not None and got.is_pdf:
            from bll.formats import pdf_rotate

            pages = int(pdf_rotate.page_count(path) or 0)
        elif got is not None and got.kind in ("sheet", "csv"):
            from bll.formats.sheet_pick import sheet_names

            names = sheet_names(path)
            sheets = names if len(names) > 1 else []
    except Exception:  # noqa: BLE001 - 数不出就不摆那一格
        pass
    return pages, sheets


def _without_archives(user, entries: list) -> tuple[list, str]:
    """压缩包换成里面的一份份（2026-11-18，同电脑版 `check_drop_box.add_paths` → `from_files.expand_paths`）：每一份挂一个暂存号
    （`staging.adopt`），浏览器的框里摆的就是它们（`take` 按服务器交回的条目摆）。解不开的照原样留着，那一句说原因。"""
    out: list = []
    saids: list[str] = []
    for e in entries:
        if getattr(e.sniff, "kind", "") != "archive":
            out.append(e)
            continue
        # 解与挂号只此一份（`staging.expand_members`，核对页同用，2026-11-24）
        members, said, opened = staging.expand_members(user, Path(e.path), e.name)
        if said:
            saids.append(said)
        if not opened:
            out.append(e)
            continue
        for token, staged, name in members:
            got = _sniff(staged)
            pages, sheets = _describe(staged, got)
            out.append(Entry(src=f"staged-{token}", name=name, path=str(staged), fid=None, sniff=got,
                             pages=pages, sheets=sheets))
    return out, "　".join(saids)


def _accept_said(entry: Entry) -> str:
    from bll.formats.content import READABLE_KINDS
    from bll.widgets import format_text as ft

    got = entry.sniff
    if getattr(got, "kind", "") not in READABLE_KINDS:
        return ft.unreadable(entry.name, getattr(got, "why", ""))
    return ft.accepted(entry.name, getattr(got, "zh", ""))


class AddBody(BaseModel):
    sources: list[SourceIn] = Field(default_factory=list)
    #: 「当版式的空白表」那个框（「其他」）：只收一份 xlsx
    template: bool = False


@router.post("/format/add")
def add(body: AddBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """放进框。暂存的当场判档；库里的在后台取回来（进度交给底栏的环），再按原名挂一份、判档。
    回 {entries:[{src,name,kind,zh,pages,sheets}], said}（或 {job_id}，结果同样子）。"""
    if len(body.sources) > MAX_SOURCES:
        raise bad_request("一次放进来的文件太多了，没有收。")
    sess = session_of(request.app.state.brain, user)
    staged_items, lib_items = [], []
    with open_conn() as conn:
        for s in body.sources:
            kind, value = parse_source(s.src)
            if kind == "lib":
                from bll.ai.file_tools import KB_NOT_CONVERTED_SAID
                from bll.ai.tools import name_of
                from bll.store.customer_overview import is_kb_original

                row = _file_row(conn, int(value))
                if is_kb_original(row):
                    # 知识库原件不进整理那个框（2026-11-08 终审）：「存进本单」会把转出来的东西登记成一单的业务文件，看得见那一单的人
                    # （看不到公司知识库的也算）就读得到原件的内容——同明言AI `convert_file`、Excel 页「转成 xlsx」那两道
                    raise bad_request(KB_NOT_CONVERTED_SAID)
                lib_items.append({"src": s.src, "fid": int(value), "name": name_of(row) or s.name or f"文件{value}",
                                  "size": int(row.get("size_bytes") or 0)})
            else:
                path = staging.take(user, [value])[0]
                staged_items.append({"src": s.src, "path": path, "name": s.name or path.name})

    def finish(entries: list[Entry], failed: list[str]) -> dict:
        saids = []
        entries, archive_said = _without_archives(user, entries)
        if archive_said:
            saids.append(archive_said)
        for e in entries:
            if body.template:
                from bll.formats.custom_form import read_blank_form
                from bll.widgets import format_text as ft

                got = read_blank_form(e.path)
                saids.append(got.why if not got.ok else ft.template_read(got.nrows, got.ncols, len(got.printed),
                                                                         got.truncated))
                with sess.lock:
                    sess.template = e if got.ok else None
                    if got.ok:
                        sess.template_kind = ""       # 换一份空白表，类型等小窗重新问（2026-11-13）
            else:
                sess.remember(e)
                if getattr(e.sniff, "kind", "") not in ("sheet", "csv", "archive"):
                    saids.append(_accept_said(e))
        if failed:
            saids.append("没取回来：" + "；".join(failed))
        swaps = _swaps({e.path: {"name": e.name} for e in entries})
        return _plain({"entries": [e.public() for e in entries], "said": "　".join(s for s in saids if s),
                       "template_ok": bool(body.template and sess.template is not None)}, swaps)

    staged_entries = []
    for it in staged_items:
        got = _sniff(it["path"])
        pages, sheets = _describe(it["path"], got)
        staged_entries.append(Entry(src=it["src"], name=it["name"], path=str(it["path"]), fid=None, sniff=got,
                                    pages=pages, sheets=sheets))
    if not lib_items:
        return finish(staged_entries, [])

    def work(job):
        from bll.store import blobs, db

        total = sum(int(it["size"]) for it in lib_items)
        done_before = 0
        entries = list(staged_entries)
        failed: list[str] = []
        conn = db.connect()
        try:
            for it in lib_items:
                if job.should_stop():
                    return {"stopped": True}

                def shifted(sent, one_total, *_a, base=done_before, who=it["name"]):
                    if total:
                        job.progress(done=min(total, base + max(0, int(sent))), total=total, label=who, verb=FETCH_VERB)
                    else:
                        job.progress(done=int(sent), total=int(one_total or 0), label=who, verb=FETCH_VERB)

                try:
                    local, why = blobs.materialize(conn, {"id": it["fid"]}, progress=shifted)
                except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
                    import sys

                    print(f"[web.format] 取文件失败 {it['fid']}: {exc!r}", file=sys.stderr, flush=True)
                    local, why = "", "取这份文件时出错了"
                done_before += int(it["size"])
                if not local:
                    failed.append(f"{it['name']}（{why or '找不到实体'}）")
                    continue
                path = _named_link(it["fid"], it["name"], Path(str(local)))
                got = _sniff(path)
                pages, sheets = _describe(path, got)
                entries.append(Entry(src=it["src"], name=it["name"], path=str(path), fid=it["fid"], sniff=got,
                                     pages=pages, sheets=sheets))
        finally:
            conn.close()
        # 先后照交上来的先后（主文件 = 最后放进来的那份）
        order = [s.src for s in body.sources]
        entries.sort(key=lambda e: order.index(e.src) if e.src in order else len(order))
        return finish(entries, failed)

    return {"job_id": request.app.state.brain.jobs.submit(user.key, "format_add", work, heavy=False).id}


# ── 框里此刻装着什么 → 两个框、闸门、确认键 ─────────────────────────────


def _picks(entries: list[Entry], body: BoxBody) -> tuple[dict, dict]:
    """每份 Excel 勾了哪几张表（路径 → 表名），每份 PDF 选了哪几页（来源 → 页序号）。None / 空 = 全部。"""
    by_src = {s.src: s for s in body.sources}
    sheets, pages = {}, {}
    for e in entries:
        s = by_src.get(e.src)
        if s is None:
            continue
        if s.sheets is not None and e.sheets:
            sheets[e.path] = list(s.sheets)
        if s.pages and e.pages:
            pages[e.src] = sorted({int(i) for i in s.pages if 0 <= int(i) < e.pages})
    return sheets, pages


def _state(sess, body: BoxBody) -> dict:
    """第二个框、闸门、确认键、料单表。改了框、换了目标、勾了表都走这一条（零模型、只读、毫秒级；读 Excel 料单是逐格读）。"""
    from bll.formats import planner

    # 「其他」那张空白表是什么单据（2026-11-13 放表后的小窗定的）：客户端每次交下来都带上，这里记进这一趟的会话
    with sess.lock:
        sess.template_kind = str(body.template_kind or "").strip()
    entries = sess.resolve([s.model_dump() for s in body.sources])
    sheets, _pages = _picks(entries, body)
    table_said = sess.sync_table(entries, sheets)
    box = sess.box(entries, body.notes)
    target = body.target if body.target in {v for v, _l in planner.TARGETS} else "xlsx"
    opts = planner.options_for(box, target)
    option = planner.pick_option(opts, body.option or body.keep)
    blocked = planner.convert_blocked(box, target, option) if target else "没选要转的格式。"
    primary = entries[-1] if entries else None
    table = sess.table_payload() if sess.has_table_for(primary) else None
    return {
        "options": [{"value": v, "label": label, "ok": bool(ok)} for v, label, ok in opts],
        "option": option,
        "option_label": planner.option_label(target, opts),
        "show_option": len(opts) > 1,
        "blocked": blocked,
        "confirm": sess.pending_label(primary, target, option),
        "table": ({"count": table["count"], "reviewed": table["reviewed"], "note": table["note"]} if table else None),
        "save_material": bool(table),
        "template": bool(len(opts) > 1 and option == planner.CUSTOM_LAYOUT),
        "table_said": table_said,
        "known": [e.src for e in entries],
        "busy": sess.running is not None,
    }


@router.post("/format/sync")
def sync(body: BoxBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    sess = session_of(request.app.state.brain, user)
    entries = sess.resolve([s.model_dump() for s in body.sources])
    swaps = _swaps({e.path: {"name": e.name} for e in entries})
    return _plain(_state(sess, body), swaps)


# ── 确认转换 ─────────────────────────────────────────────────────────────


def _confirm_rotation_on() -> bool:
    try:
        from bll.config import load_formats_config

        return bool(((load_formats_config() or {}).get("pdf") or {}).get("confirm_rotation", True))
    except Exception:  # noqa: BLE001 - 配置读不出就按问处理
        return True


def _confirm_missing_on() -> bool:
    from bll.formats.content import load_formats_config

    got = (load_formats_config() or {}).get("confirm_missing")
    return True if got is None else bool(got)


def _job_name(entries: list[Entry], *, multi: bool, notes: str, title: str, label: str) -> str:
    from bll.formats.content import NOTES_NAME

    pairs = [(e.src, e.name) for e in entries]
    if not multi and entries:
        pairs = [(entries[-1].src, entries[-1].name)]
    if pairs:
        head = pairs[-1][1] + (f" 等 {len(pairs)} 份" if len(pairs) > 1 else "")
    elif notes:
        head = NOTES_NAME
    else:
        head = ""
    return " · ".join(x for x in (head, title or label) if x)


def _own_notes(body: BoxBody) -> str:
    text = str(body.notes or "").strip()
    carried = str(body.carried or "").strip()
    if carried and carried in text:
        text = text.replace(carried, "", 1).strip()
    return text


@router.post("/format/convert")
def convert(body: ConvertBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「确认转换」。要人先定的先交回问题（`ask`），定好了排进队（`queued`）；转不了交回原因（`said`）。"""
    from bll.formats import pdf_rotate, planner
    from bll.formats.any_export import TABLE_FORMATS
    from bll.widgets import format_text as ft

    # 岗位用不了这一个目标（`format.<目标>`，2026-11-02）：硬调到也拦住、照实说一句
    fx.check(f"format.{str(body.target or '')}", user.ctx.identity)

    state = request.app.state.brain
    sess = session_of(state, user)
    entries = sess.resolve([s.model_dump() for s in body.sources])
    swaps = _swaps({e.path: {"name": e.name} for e in entries})
    st = _state(sess, body)
    target, option = body.target, st["option"]
    if st["blocked"]:
        return _plain({"said": st["blocked"], "state": st}, swaps)
    box = sess.box(entries, body.notes)
    primary = entries[-1] if entries else None
    sheets, pages = _picks(entries, body)
    notes_run = "" if body.ignore_notes else str(body.notes or "").strip()
    own = _own_notes(body)
    by_value = {o["value"]: o["label"] for o in st["options"]}
    t_label = dict(planner.TARGETS).get(target, target)
    title = t_label + (" · " + by_value.get(option, "") if st["options"] else "")

    # 选了页的 PDF 先抽成只有那几页的副本（方向确认窗只问这几页）
    paged: dict[str, str] = {}
    said_bits: list[str] = []
    for e in entries:
        if e.src in pages:
            out, why = pdf_rotate.pages_copy(e.path, pages[e.src], name=e.name)
            if str(out) != str(e.path):
                paged[e.src] = str(out)
            elif why:
                said_bits.append(f"{e.name}：{why}")

    # 方向先确认，再转（2026-09-18 用户拍板；躺着的页转出来的表是转置的、数字可能是倒的）
    rotated: dict[str, str] = {}
    if target in ROTATE_TARGETS and _confirm_rotation_on():
        pdfs = [e for e in entries if pdf_rotate.is_pdf(e.path)]
        if pdfs and body.rotations is None:
            from bll.formats.auto_orient import text_turns

            asks = []
            for e in pdfs:
                base = paged.get(e.src) or e.path
                shown = pages.get(e.src) or list(range(max(1, int(e.pages or pdf_rotate.page_count(e.path) or 1))))
                try:
                    turns, _unsure, _total = text_turns(base)
                except Exception:  # noqa: BLE001 - 判不出就不替人摆
                    turns = {}
                suggested = {str(shown[int(i)]): int(t) for i, t in (turns or {}).items() if 0 <= int(i) < len(shown)}
                asks.append({"src": e.src, "name": e.name, "pages": shown, "total": int(e.pages or len(shown)),
                             "suggested": suggested})
            return _plain({"ask": "rotation", "pdfs": asks}, swaps)
        for e in pdfs:
            turns_in = (body.rotations or {}).get(e.src) or {}
            shown = pages.get(e.src)
            turns = {}
            for k, deg in turns_in.items():
                try:
                    orig, d = int(k), int(deg) % 360
                except (TypeError, ValueError):
                    continue
                if not d:
                    continue
                idx = shown.index(orig) if shown else orig
                if shown and orig not in shown:
                    continue
                turns[idx] = d
            if not turns:
                continue
            base = paged.get(e.src) or e.path
            out, why = pdf_rotate.apply_turns(base, turns)
            if str(out) != str(base):
                rotated[e.src] = str(out)
            if why:
                said_bits.append(f"{e.name}：{why}")

    def effective(e: Entry) -> str:
        return rotated.get(e.src) or paged.get(e.src) or e.path

    r = planner.route(box, target, option)

    def queue(kind: str, label: str, *, params: dict, fn=None, multi: bool = False, notes: str = "") -> dict:
        name = _job_name(entries, multi=multi, notes=notes, title=title, label=label)
        job = sess.new_job(kind, label, name=name, params=params, fn=fn,
                           sources=[(e.src, e.name) for e in (entries if multi else entries[-1:])], notes=notes)
        dup = sess.same_open(job)
        if dup:
            return {"said": dup}
        busy = sess.open_jobs() > 0
        job.solo = not busy
        with sess.lock:
            sess.jobs.append(job)
            sess.cq.prune_finished(sess.jobs)
        _pump(state, user, sess)
        pre = "　".join(said_bits)
        return {"queued": job.seq, "said": " ".join(x for x in (pre, ft.QUEUED if busy else ft.STARTED) if x)}

    def need_review(doing: str = "转") -> dict | None:
        if sess.needs_review(primary):
            return {"ask": "review"}
        why = sess.reviewed_ok(doing)
        return {"said": why} if why else None

    from bll.formats import convert_jobs as cj

    unused = bool(own)
    if r.kind == "text_ai":
        from bll.formats.any_export import export_content_as

        fmt, label = r.args
        params = {"fn": export_content_as, "src": [effective(e) for e in entries], "sheets": sheets,
                  "kwargs": {"fmt": fmt, "layout_key": "", **({"notes": notes_run} if notes_run else {})},
                  "unused": bool(own) and not notes_run, "doc_kind": "converted"}
        out = queue("export", label, params=params, fn=export_content_as, multi=True, notes=notes_run)
    elif r.kind == "text_raw":
        from bll.formats.any_export import export_text_file

        params = {"fn": export_text_file, "src": [effective(e) for e in entries], "sheets": sheets, "kwargs": {},
                  "unused": unused, "doc_kind": "converted"}
        out = queue("export", "文字（txt）", params=params, fn=export_text_file, multi=True)
    elif r.kind == "dxf":
        how = r.args[0]
        src = paged.get(primary.src) or primary.path if primary else ""
        if how == planner.REDRAW:
            # 手画图转绘（2026-12-02）这一期只在电脑版：对着原图逐格确认的那扇窗网页版还没有。网页版的框不报
            # 这家公司有没有绘图标准（那一条恒灰着），这一支只兜硬交过来的请求——别让它掉进下面按比例那一支
            return _plain({"said": "网页版还没有「手画图转绘」，要在电脑版上做。", "state": st}, swaps)
        if how == "numbering":
            got = need_review()
            if got:
                return _plain({**got, "state": st}, swaps)
            params = {"fn": cj.dxf_numbering, "src": "", "kwargs": {"scan_table": sess.table_copy()},
                      "unused": unused, "doc_kind": "export", "sheets": sheets}
            out = queue("dxf", "DXF（编号图）", params=params, fn=cj.dxf_numbering)
        elif how == "underlay":
            out = queue("dxf", "DXF（描图底）", params={"fn": cj.dxf_underlay, "src": src, "kwargs": {},
                                                    "unused": unused, "doc_kind": "export", "sheets": sheets},
                        fn=cj.dxf_underlay)
        elif how == "sketch":
            out = queue("dxf", "DXF（自动描线）", params={"fn": cj.dxf_sketch, "src": src, "kwargs": {},
                                                     "unused": unused, "doc_kind": "export", "sheets": sheets},
                        fn=cj.dxf_sketch)
        elif how == "pdf_raw":
            out = queue("dxf", "DXF（PDF 图纸）", params={"fn": cj.dxf_pdf, "src": src, "kwargs": {"mm_per_pt": None},
                                                       "unused": unused, "doc_kind": "export", "sheets": sheets},
                        fn=cj.dxf_pdf)
        else:   # pdf_scaled：两步式——第一下找比例回显在键上，第二下按回显过的那个比例转
            from web.server.format_work import _stamp

            with sess.lock:
                pend = sess.pending_scale
            if (pend and body.scale and body.scale == pend["note"] and primary is not None
                    and pend["src"] == primary.src and pend["stamp"] == _stamp(primary.path)):
                if now() - float(pend["at"]) < ECHO_GUARD_S:
                    return _plain({"said": "", "state": st}, swaps)        # 连点的第二下：比例才刚摆出来，不算确认
                with sess.lock:
                    sess.pending_scale = None
                out = queue("dxf", "DXF（PDF 图纸·按比例）",
                            params={"fn": cj.dxf_pdf, "src": src, "kwargs": {"mm_per_pt": pend["mm"]},
                                    "unused": unused, "doc_kind": "export", "sheets": sheets}, fn=cj.dxf_pdf)
            else:
                return _plain(_find_scale(state, user, sess, primary, src), swaps)
    elif r.kind == "drawing_render":
        from bll.formats.any_export import export_drawing_images, export_drawing_pdf

        tgt, mode = r.args
        fn = export_drawing_pdf if tgt == "pdf" else export_drawing_images
        out = queue("export", "PDF（图纸）" if tgt == "pdf" else "图片（图纸）",
                    params={"fn": fn, "src": effective(primary), "kwargs": {"page_mode": mode}, "unused": unused,
                            "doc_kind": "converted", "sheets": sheets}, fn=fn)
    elif r.kind == "drawings_pdf":
        if body.merge not in (ft.SPLIT, ft.MERGE):
            n = len(entries)
            return _plain({"ask": "merge", "count": n, "question": ft.drawings_pdf_question(n)}, swaps)
        merge = body.merge == ft.MERGE
        out = queue("export", "PDF（图纸，并成一份）" if merge else "PDF（图纸）",
                    params={"fn": cj.drawings_pdf, "src": [effective(e) for e in entries], "sheets": sheets,
                            "kwargs": {"merge": merge, "names": [e.name for e in entries], "page_mode": r.args[0]},
                            "unused": unused, "doc_kind": "converted"}, fn=cj.drawings_pdf, multi=True)
    elif r.kind == "pdf_images":
        out = queue("export", "图片（PDF 逐页）", params={"fn": cj.images_pdf, "src": effective(primary), "kwargs": {},
                                                    "unused": unused, "doc_kind": "converted", "sheets": sheets},
                    fn=cj.images_pdf)
    elif r.kind == "takeoff":
        src = [e.path for e in entries] if box.all_cad else [primary.path]
        out = queue("takeoff", "Excel（玻璃尺寸统计）", params={"src": src if len(src) > 1 else src[0], "unused": unused,
                                                         "doc_kind": "converted"}, multi=True)
    elif r.kind == "detail_takeoff":
        # 加工图（一片一张的详图）→ 玻璃尺寸表（2026-11-09 武清，零模型）：同电脑版，走普通的转换任务。
        # 条目的原名一起交下去（工作表名、说明页、进度、产物名用它，同电脑版，2026-11-09 复核 takeoff-2）
        from bll.formats.detail_takeoff import export_detail_takeoff_xlsx

        picked = list(entries) if box.all_cad else [primary]
        src = [e.path for e in picked]
        out = queue("export", "Excel（玻璃尺寸表）",
                    params={"fn": export_detail_takeoff_xlsx, "src": src if len(src) > 1 else src[0],
                            "kwargs": {"names": [e.name for e in picked]},
                            "unused": unused, "doc_kind": "converted", "sheets": {}},
                    fn=export_detail_takeoff_xlsx, multi=True)
    elif r.kind == "sheet_index":
        src = [e.path for e in entries] if box.all_cad else [primary.path]
        out = queue("sheet", "Excel（图纸清单：玻璃 / 小图 / 图号对照）",
                    params={"src": src if len(src) > 1 else src[0], "unused": unused, "doc_kind": "drawing_sheets"},
                    multi=True)
    elif r.kind == "pdf_same":
        out = queue("export", "Excel（照原样排版）", params={"fn": cj.pdf_same, "src": effective(primary), "kwargs": {},
                                                       "unused": unused, "doc_kind": "converted", "sheets": sheets},
                    fn=cj.pdf_same)
    elif r.kind == "table":
        got = need_review()
        if got:
            return _plain({**got, "state": st}, swaps)
        tgt, opt = r.args
        what = TABLE_FORMATS.get(tgt, tgt)
        if opt:
            from bll.formats.any_export import export_scan_table_as

            out = queue("export", f"{what}（{by_value.get(opt, opt)}）",
                        params={"fn": export_scan_table_as, "src": primary.path, "sheets": sheets,
                                "kwargs": {"fmt": tgt, "layout_key": opt, "scan_table": sess.table_copy(),
                                           "source_name": primary.name},
                                "unused": unused, "doc_kind": "converted"}, fn=export_scan_table_as)
        else:
            from bll.formats import exporters

            fn = {"xlsx": exporters.export_scan_xlsx, "pdf": exporters.export_scan_pdf,
                  "docx": exporters.export_scan_docx}[tgt]
            out = queue("table", {"xlsx": "Excel", "pdf": "PDF", "docx": "Word"}[tgt],
                        params={"fn": fn, "table": sess.table_copy(), "unused": unused, "doc_kind": "export"})
    elif r.kind == "content":
        tgt, opt = r.args
        if planner.is_doc_plan(tgt, opt) or (tgt == "xlsx" and opt == "detail" and not box.is_final_sheet()):
            # 订货明细（2026-11-13 用户：与转 excel-合同的工作流一致）也走「跑两遍 → 问缺漏 → 落文件」；
            # 带「原始表」的工作簿照旧一次写成同一份工作簿的「最终表」
            template = None
            if opt == planner.CUSTOM_LAYOUT:
                with sess.lock:
                    tpl = sess.template
                if tpl is None or tpl.src != body.template:
                    return _plain({"said": ft.NO_TEMPLATE, "state": st}, swaps)
                template = tpl.path
                picked_tpl = [n for n in (body.template_sheets or []) if n in (tpl.sheets or [])]
                if picked_tpl:
                    sheets = {**sheets, tpl.path: picked_tpl}
            reviewed = None
            if (opt not in (planner.CUSTOM_LAYOUT, "detail") and len(entries) == 1
                    and sess.has_table_for(primary) and not sess.needs_review(primary)):
                reviewed = sess.table_copy()
            out = queue("plan", planner.doc_label(opt),
                        params={"src": [effective(e) for e in entries], "layout_key": opt, "template": template,
                                "notes": notes_run or None, "reviewed": reviewed, "sheets": sheets,
                                "unused": bool(own) and not notes_run, "file_ids": [e.fid for e in entries],
                                # 「其他」那张空白表是什么单据（2026-11-13 放表后的小窗定的），交给填表那一步挑规则
                                "template_kind": (body.template_kind
                                                  if opt == planner.CUSTOM_LAYOUT else "")},
                        multi=True, notes=notes_run)
        else:
            from bll.formats.any_export import export_content_as

            what = TABLE_FORMATS.get(tgt, tgt)
            label = f"{what}（qwen 整理·{by_value.get(opt, opt)}）" if opt else f"{what}（qwen 整理）"
            out = queue("export", label,
                        params={"fn": export_content_as, "src": [effective(e) for e in entries], "sheets": sheets,
                                "kwargs": {"fmt": tgt, "layout_key": opt, **({"notes": notes_run} if notes_run else {})},
                                "unused": bool(own) and not notes_run, "doc_kind": "converted"},
                        fn=export_content_as, multi=True, notes=notes_run)
    else:
        out = {"said": r.said}
    out["state"] = _state(sess, body)
    return _plain(out, swaps)


def _find_scale(state, user, sess, primary: Entry, look: str) -> dict:
    """「按图上的比例」第一下：在后台找比例（稠密图纸一秒多），找到了记下、回显在确认键上。"""
    from bll.formats import convert_jobs as cj
    from bll.widgets import format_text as ft
    from web.server.format_work import _stamp

    with sess.lock:
        if sess.scale_busy:
            return {"said": ft.FINDING_SCALE}
        sess.scale_busy = True
        sess.pending_scale = None
    src, stamp = primary.src, _stamp(primary.path)

    def work(job):
        try:
            found = cj.find_scale(look)
        finally:
            with sess.lock:
                sess.scale_busy = False
        if found is None:
            return {"said": ft.SCALE_FAILED, "confirm": ft.CONFIRM}
        if not found.found:
            return {"said": found.say, "confirm": ft.CONFIRM}
        with sess.lock:
            sess.pending_scale = {"src": src, "stamp": stamp, "mm": found.mm_per_pt, "note": found.note_text,
                                  "at": now()}
        return {"said": ft.scale_said(found.note_text), "confirm": ft.scale_button(found.note_text),
                "scale": found.note_text}

    return {"scale_job": state.jobs.submit(user.key, "format_scale", work, heavy=True).id, "said": ft.FINDING_SCALE}


# ── 队：一次转一条 ───────────────────────────────────────────────────────


def _pump(state, user, sess) -> None:
    """队里第一条排着的开跑（前一条完了才放下一条）。"""
    cq = sess.cq
    with sess.lock:
        if sess.running is not None:
            return
        nxt = next((j for j in sess.jobs if j.state == cq.QUEUED), None)
        if nxt is None:
            return
        nxt.start()
        sess.running = nxt

    def work(rjob):
        try:
            _run(state, user, sess, nxt, rjob)
        except Exception:  # noqa: BLE001 - 细节进日志，界面给人话；这一条作废，队接着往下
            import logging

            from bll.widgets import format_text as ft

            logging.getLogger(__name__).exception("整理页的转换没做成：%s", nxt.name)
            with sess.lock:
                if nxt.is_open() and nxt.state != cq.AWAITING:
                    nxt.finish([], ft.CONVERT_FAILED)
        finally:
            with sess.lock:
                if sess.running is nxt:
                    sess.running = None
            _pump(state, user, sess)
        return {"seq": nxt.seq}

    rjob = state.jobs.submit(user.key, "format_convert", work, heavy=True)
    with sess.lock:
        nxt.worker = rjob.id


def _land(user, sess, job, path: str, said: str, label: str, doc_kind: str, *, erp=None) -> list:
    """一条任务交回来的产物（几份图纸分开转时是用换行接起来的一串）摆进「转出来的文件」。回路径的列表。"""
    paths = [p for p in str(path or "").split("\n") if p]
    for one in paths:
        sess.add_product(user, one, label, doc_kind=doc_kind, job=job, erp=erp)
    if paths:
        from web.server.routers.badges import invalidate_stages

        invalidate_stages()
    return paths


def _run(state, user, sess, job, rjob) -> None:
    from bll.formats import convert_jobs as cj
    from bll.widgets import format_text as ft

    p = job.params
    if job.kind not in ("dxf", "sheet", "takeoff"):
        # 转格式只读本机快照（2026-11-01）：网页没有电脑版「启动时刷一次」那一下，快照没有或旧了先刷这个人那一份
        from bll.knowledge import sources as ksources

        ksources.freshen(user.ctx.username)

    def progress(text="", *_a, **_k):
        job._web_progress = str(text or "")
        job.note_progress(text)

    def should_stop() -> bool:
        return bool(job.stop_requested or rjob.should_stop())

    if job.kind in ("export", "dxf"):
        path, said = cj.export_job(p["fn"], p["src"], dict(p.get("kwargs") or {}), progress=progress,
                                   should_stop=should_stop, sheets=dict(p.get("sheets") or {}))
        job.got(bool(path))
        said = ft.notes_unused_said(path, said, bool(p.get("unused")))
        paths = _land(user, sess, job, path, said, job.label, p.get("doc_kind") or "converted")
        with sess.lock:
            job.finish(paths, said)
    elif job.kind in ("sheet", "takeoff"):
        fn = cj.sheet_index if job.kind == "sheet" else cj.takeoff
        path, said = fn(p["src"], progress=progress, should_stop=should_stop)
        job.got(bool(path))
        said = ft.notes_unused_said(path, said, bool(p.get("unused")))
        paths = _land(user, sess, job, path, said, job.label, p.get("doc_kind") or "converted")
        with sess.lock:
            job.finish(paths, said)
    elif job.kind == "table":
        from bll import errtext
        from bll.store import db

        try:
            conn = db.connect()
        except OSError as exc:
            with sess.lock:
                job.finish([], f"打不开数据库：{errtext.said(exc)}")
            return
        try:
            path, said = p["fn"](p["table"], conn=conn)
        finally:
            conn.close()
        job.got(bool(path))
        said = ft.notes_unused_said(path, said, bool(p.get("unused")))
        paths = _land(user, sess, job, path, said, job.label, p.get("doc_kind") or "export")
        with sess.lock:
            job.finish(paths, said)
    elif job.kind == "plan":
        plan, why = cj.plan_docs(p["src"], progress=progress, should_stop=should_stop,
                                 sheets=dict(p.get("sheets") or {}), order_file_ids=list(p.get("file_ids") or ()),
                                 layout_key=p["layout_key"], template=p.get("template"), notes=p.get("notes"),
                                 reviewed=p.get("reviewed"), template_kind=p.get("template_kind"))
        if should_stop():
            with sess.lock:
                job.finish([], ft.STOPPING)
            return
        job.plan, job.why = plan, str(why or "")
        plans = plan if isinstance(plan, list) else [plan]
        asks = sum(len(getattr(x, "asks", None) or []) for x in plans if x is not None and getattr(x, "ok", False))
        job.got(any(x is not None and getattr(x, "ok", False) for x in plans))
        ask_missing = bool(asks) and _confirm_missing_on()
        # 外协单（2026-11-23）：落文件之前恒要人在确认窗里定（勾哪几片外协、补外协厂家与单价），同电脑版
        to_confirm = any(_is_outsource(x) for x in plans)
        if ask_missing or to_confirm:
            from bll.inbox.outsource_doc import WAITING_TEXT

            with sess.lock:
                job.await_answers(asks, "" if ask_missing else WAITING_TEXT)
            return
        _finish_plan(user, sess, job, None)
    else:
        with sess.lock:
            job.finish([], ft.CONVERT_FAILED)


def _plans_of(job) -> list:
    plan = job.plan
    return plan if isinstance(plan, list) else [plan]


def _is_outsource(plan) -> bool:
    """填好了的外协单那一条（`any_export.OUTSOURCE_LAYOUT`，2026-11-23）。"""
    return plan is not None and bool(getattr(plan, "ok", False)) and getattr(plan, "kind", "") == "outsource"


def _outsource_answer(raw) -> dict | None:
    """浏览器交回来的外协单确认（`outsource_doc.apply_answer` 认的样子）：只收那四样、收成字。没交回 None（照工艺审核的缺省出）。"""
    if not isinstance(raw, dict):
        return None
    return {"picked": [str(k) for k in raw.get("picked") or []], "defaults": [str(k) for k in raw.get("defaults") or []],
            "head": {str(k): str(v) for k, v in (raw.get("head") or {}).items()},
            "prices": {str(k): str(v) for k, v in (raw.get("prices") or {}).items()}}


def _render_one(user, sess, job, plan, why: str, answer: dict | None) -> tuple:
    """一份填好的单据落文件：回 (路径, 那一句, 出没出成)。`answer` = 人在缺漏确认窗里答的（None = 没弹窗）。"""
    from bll.formats.any_export import discard_plan, render_plan
    from bll.widgets import format_text as ft

    if plan is None or not getattr(plan, "ok", False):
        return "", why or getattr(plan, "note", "") or "没填出这份单据。", False
    filled: dict = dict(getattr(plan, "remembered", {}) or {})
    remember: dict = {}
    outsource = None
    if _is_outsource(plan) and answer is not None:
        if answer.get("cancel"):
            # 外协单的确认窗点了取消：真的不出
            from bll.inbox.outsource_doc import NOT_CONFIRMED_SAID

            discard_plan(plan)
            return "", NOT_CONFIRMED_SAID, False
        outsource = _outsource_answer(answer.get("outsource"))
    if answer is not None and plan.asks:
        if answer.get("cancel"):
            discard_plan(plan)
            return "", ft.missing_skipped(len(plan.asks)), False
        filled = {k: str(v).strip() for k, v in (answer.get("filled") or {}).items() if str(v or "").strip()}
        remember = ft.to_remember(filled, answer.get("keep") or {}, getattr(plan, "remembered", {}) or {})
    from bll import errtext
    from bll.store import db

    try:
        conn, no_db = db.connect(), ""
    except OSError as exc:
        conn, no_db = None, errtext.said(exc)
    try:
        # `outsource` 只给外协单那一条传（别的版式的落文件不认这个参数的替身照旧能用）
        extra = {"outsource": outsource} if _is_outsource(plan) else {}
        path, said = render_plan(plan, conn=conn, filled=filled, **extra)
        if path and remember:
            said += "　" + _remember_answers(conn, plan, remember)
    except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
        import sys

        print(f"[web.format] 落单据异常: {exc!r}", file=sys.stderr, flush=True)
        return "", ft.WRITE_FAILED, False
    finally:
        if conn is not None:
            conn.close()
    if path and no_db:
        said += ft.not_registered(no_db)
    if path:
        # 读 render_plan 挂回来的真印出去的那一份（人在缺漏确认窗里补过的，2026-11-02），没有才退回填表那一刻的
        form = getattr(plan, "form", None)
        data = getattr(plan, "final_data", None)
        if not isinstance(data, dict):
            data = getattr(form, "data", None)
        values = getattr(plan, "final_values", None)
        if not isinstance(values, dict):
            values = getattr(form, "values", None)
        erp = ({"layout": str(getattr(plan, "layout_key", "") or ""), "data": dict(data),
                "values": dict(values) if isinstance(values, dict) else {}}
               if getattr(plan, "kind", "") == "layout" and isinstance(data, dict) else None)
        sess.add_product(user, path, job.label, doc_kind="converted", job=job, erp=erp)
    return path, said, bool(path)


def _remember_answers(conn, plan, remember: dict) -> str:
    from bll.widgets import format_text as ft

    if conn is None:
        return ft.REMEMBER_NO_DB
    from bll.knowledge import memory

    conf = memory.settings()
    personal = set(conf.get("personal_keys") or ())
    done, failed = [], []
    for key, value in remember.items():
        ok, said = memory.save(conn, key=key, value=value, feature="format", layout=plan.layout_key,
                               customer="" if key in personal else plan.customer,
                               source_ref=f"format:{plan.layout_key}")
        (done if ok else failed).append(said if not ok else value)
    return ft.remembered_said(len(done), failed)


def _finish_plan(user, sess, job, answers: dict | None) -> None:
    """问过缺漏（或不用问）之后落文件。几份委外单分开出时一份一份落，哪一份「先不出」就只少那一份。"""
    from bll.widgets import format_text as ft

    plans = _plans_of(job)
    paths, saids = [], []
    for i, plan in enumerate(plans):
        no = str(getattr(plan, "outsource_no", "") or "")
        answer = None
        if answers is not None:
            answer = answers.get(str(i)) or answers.get(i) or ({"cancel": False} if plan is not None else None)
        path, said, _ok = _render_one(user, sess, job, plan, job.why, answer)
        if path:
            paths.append(path)
        saids.append(ft.outsource_said(no, said) if len(plans) > 1 else said)
    said = "　".join(x for x in saids if x)
    if paths:
        said = ft.notes_unused_said(paths[0], said, bool(job.params.get("unused")))
        from web.server.routers.badges import invalidate_stages

        invalidate_stages()
    with sess.lock:
        job.finish(paths, said)


@router.get("/format/queue")
def queue_state(request: Request, user: WebUser = Depends(current_user)) -> dict:
    sess = session_of(request.app.state.brain, user)
    return {"jobs": sess.queue_payload(), "products": sess.products_payload(), "busy": sess.running is not None,
            "scale_busy": sess.scale_busy}


@router.post("/format/queue/{seq}/stop")
def queue_stop(seq: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.widgets import format_text as ft

    state = request.app.state.brain
    sess = session_of(state, user)
    job = sess.job_of(seq)
    if job is None:
        raise not_found("队里没有这一条。")
    cq = sess.cq
    with sess.lock:
        if job.state != cq.RUNNING:
            return {"said": ""}
        job.stop_requested = True
        rid = job.worker
    if rid:
        state.jobs.stop(rid, user.key)
    keep = job.kind in ("sheet",) or job.kind == "dxf"
    return {"said": ft.STOPPING_KEEP if keep else ft.STOPPING}


@router.post("/format/queue/{seq}/drop")
def queue_drop(seq: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """拿掉一条（同电脑版 `format_activity._drop_job`）：排着的就不转了；待补的作废（那几份填好的单据挂着的编号对照图
    临时文件跟着删）；转完了 / 没转成 / 停下了的从队里收走（转出来的文件照旧留在「转出来的文件」里）。在转的那一条拿不掉（先停）。"""
    sess = session_of(request.app.state.brain, user)
    job = sess.job_of(seq)
    if job is None:
        raise not_found("队里没有这一条。")
    cq = sess.cq
    with sess.lock:
        if job.state == cq.RUNNING or job not in sess.jobs:
            return {"said": ""}
        from bll.formats.any_export import discard_plan

        for plan in _plans_of(job):
            if plan is not None:
                discard_plan(plan)
        sess.jobs.remove(job)
    return {"said": ""}


@router.get("/format/queue/{seq}/asks")
def queue_asks(seq: int, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """待补 N 格那一条：每一份要问的那几格（`format_text.missing_payload`，电脑版那扇窗同一套规矩）。"""
    from bll.widgets import format_text as ft
    from bll.widgets.date_kind import looks_like_date

    sess = session_of(request.app.state.brain, user)
    job = sess.job_of(seq)
    if job is None or job.state != sess.cq.AWAITING:
        raise not_found("这一条不在等补格子。")
    out = []
    plans = _plans_of(job)
    for i, plan in enumerate(plans):
        outsource = _is_outsource(plan)
        if plan is None or not getattr(plan, "ok", False) or not (plan.asks or outsource):
            continue
        no = str(getattr(plan, "outsource_no", "") or "")
        title = f"{plan.title}（委外单 {no}）" if no else plan.title
        entry = {"index": i, **ft.missing_payload(
            title, plan.asks, remembered=getattr(plan, "remembered", {}) or {},
            rememberable=getattr(plan, "rememberable", []) or [], factory=getattr(plan, "factory", {}) or {},
            choices=getattr(plan, "choices", {}) or {}, looks_like_date=looks_like_date)}
        if outsource:
            # 外协单的确认窗要摆的那一份（能挑的行、工艺审核对每一行的结论、抬头那几格）；没有要补的格时 rows 是空的，
            # 浏览器直接开确认窗
            from bll.formats.any_export import outsource_choice
            from bll.inbox.outsource_doc import choice_payload

            entry["outsource"] = choice_payload(outsource_choice(plan))
        out.append(entry)
    return {"seq": job.seq, "name": job.name, "plans": out}


class AnswersBody(BaseModel):
    #: {份的序号: {cancel, filled: {格: 值}, keep: {格: 勾没勾}, outsource: {picked, defaults, head, prices}}}
    answers: dict[str, dict] = Field(default_factory=dict)


@router.post("/format/queue/{seq}/answers")
def queue_answers(seq: int, body: AnswersBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    sess = session_of(request.app.state.brain, user)
    job = sess.job_of(seq)
    if job is None or job.state != sess.cq.AWAITING:
        raise not_found("这一条不在等补格子。")
    with sess.lock:
        job.state = sess.cq.RUNNING           # 落文件的这一下（几百毫秒）算在转
    _finish_plan(user, sess, job, {str(k): dict(v or {}) for k, v in body.answers.items()})
    return {"said": job.said, "jobs": sess.queue_payload(), "products": sess.products_payload()}


# ── 逐格核对 / 存为本单料单 ─────────────────────────────────────────────


@router.get("/format/table")
def table(request: Request, user: WebUser = Depends(current_user)) -> dict:
    sess = session_of(request.app.state.brain, user)
    got = sess.table_payload()
    if got is None:
        raise not_found("还没有料单表。")
    return got


class CellBody(BaseModel):
    row: int
    key: str = ""
    value: str = ""
    checked: bool | None = None


@router.post("/format/table/cell")
def table_cell(body: CellBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    sess = session_of(request.app.state.brain, user)
    said = ""
    if body.checked is not None:
        said = sess.tick(body.row, bool(body.checked))
    else:
        sess.edit_cell(body.row, body.key, body.value)
    got = sess.table_payload() or {}
    return {**got, "said": said}


@router.post("/format/table/reviewed")
def table_reviewed(request: Request, user: WebUser = Depends(current_user)) -> dict:
    sess = session_of(request.app.state.brain, user)
    sess.mark_reviewed()
    return {"ok": True}


class SaveMaterialBody(BaseModel):
    order_id: int | None = None
    sources: list[SourceIn] = Field(default_factory=list)


@router.post("/format/save_material", dependencies=[Depends(require_feature("format.save_material"))])
def save_material(body: SaveMaterialBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「存为本单料单」：勾选过的行登记为当前单的料单并上云。没有当前单不存；没核对过先弹核对窗。"""
    from bll import errtext
    from bll.formats.to_order import save_scan_as_order_material
    from bll.store import db
    from bll.widgets import format_text as ft

    sess = session_of(request.app.state.brain, user)
    entries = sess.resolve([s.model_dump() for s in body.sources])
    primary = entries[-1] if entries else None
    if not sess.has_table_for(primary):
        return {"said": ft.NO_TABLE}
    if body.order_id is None:
        return {"said": ft.no_order_saved()}
    with open_conn() as conn:
        _visible_order(conn, int(body.order_id))
    if sess.needs_review(primary):
        return {"ask": "review"}
    why = sess.reviewed_ok("存")
    if why:
        return {"said": why}
    try:
        conn = db.connect()
    except OSError as exc:
        return {"said": f"打不开数据库：{errtext.said(exc)}"}
    try:
        path, said = save_scan_as_order_material(sess.table_copy(), conn, order_id=int(body.order_id),
                                                 source_path=primary.path, source_file_id=primary.fid)
    finally:
        conn.close()
    if path:
        sess.add_product(user, path, "Excel（本单料单）", doc_kind="export")
        from web.server.routers.badges import invalidate_stages

        invalidate_stages()
    swaps = _swaps({primary.path: {"name": primary.name}})
    return _plain({"said": said, "products": sess.products_payload()}, swaps)


# ── 转出来的文件 ─────────────────────────────────────────────────────────


class SaveAllBody(BaseModel):
    sources: list[SourceIn] = Field(default_factory=list)
    #: 存进已有的那一单（「存进本单」就是当前单）
    order_id: int | None = None
    #: 新建一单再存（customer / order_no / project_name / order_date / delivery_date）；给了它就不看 order_id
    new_order: dict[str, str | bool] | None = None
    #: 「发送到 ▸ 云文件夹…」（2026-12-07）：只带「转出来的文件」里这几份（编号）；None = 「存进文件夹」存全部
    products: list[str] | None = None


def _keep_unsynced(conn, paths: list[str]) -> None:
    """暂存的那几份登记进了库却没上成云：打「用过」的记号，扫暂存时别把唯一那一份删了（`staging.mark_used`）。
    上了云的不动——框里还摆着它（还要转），照常过 `uploads.keep_hours` 没人用再扫。"""
    for path in paths:
        row = conn.execute("SELECT oss_key FROM files WHERE src_path = ? ORDER BY id DESC LIMIT 1",
                           (str(path),)).fetchone()
        if row is None:
            continue
        key = str((row["oss_key"] if hasattr(row, "keys") else row[0]) or "").strip()
        if not key:
            staging.mark_used(Path(path))


@router.post("/format/save_all", dependencies=WRITABLE)
def save_all(body: SaveAllBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「存进文件夹」（2026-11-23，整理页只有这一颗，同电脑版 `format_activity._store_all`）：页面上此刻的全部文件——
    框里的（临时信息那段字不算）加「转出来的文件」里的每一份——存进挑的那一单，或新建一单再存（后台；判据
    `bll/formats/to_folder.put_all_into_folder`，电脑版同一份）。框里本机交上来的走导入，库里的按编号看在哪儿
    （散件归过来、在别的文件夹里的不挪）；转出来的按各自的单据类型登记上云，登记过的那一行就地挂单、换名字
    （`keep_row`：内容以库里那一行为准——人在 Excel 编辑页改的是那一行，不拿服务器上转出来时的那一份去换）。
    交回 `{said, ok, order, products}`；存成了浏览器把那一单钉成这一页的当前单。"""
    from bll.formats.to_folder import BoxFile, Made
    from bll.widgets import format_text as ft

    state = request.app.state.brain
    sess = session_of(state, user)
    entries = sess.resolve([s.model_dump() for s in body.sources])
    if body.new_order is None and body.order_id is None:
        return {"said": ft.TO_FOLDER_NO_TARGET, "ok": False}
    order_id = None if body.new_order is not None else int(body.order_id)
    prods = sess.products_to_store(order_id)
    if body.products is not None:
        want = {str(x) for x in body.products}
        prods = [p for p in prods if str(p.id) in want]
    if not entries and not prods:
        return {"said": ft.SAVE_NOTHING, "ok": False}
    if body.new_order is not None:
        # 岗位用不了「新建订单」：403 照实说（同首页「收入文件夹」）；只看标过「信息收集完全」的账号由 `order_ops.create_order` 说原因
        fx.check("orders.new", user.ctx.identity)
    sheets, _pages = _picks(entries, body)
    files = [BoxFile(path=e.path, name=e.name, file_id=e.fid) for e in entries]
    made = [Made(path=p.path, doc_kind=p.doc_kind, name=p.name, was=list(p.was), keep_row=True) for p in prods]
    staged = [e.path for e in entries if e.fid is None]
    swaps = _swaps({**{e.path: {"name": e.name} for e in entries}, **{p.path: {"name": p.name} for p in prods}})
    new_order = dict(body.new_order) if body.new_order is not None else None

    def work(job):
        from bll.formats import to_folder as tf
        from bll.store import db

        def progress(done, total, name=""):
            job.progress(done=max(0, int(done or 0)), total=int(total or 0), label=str(name or ""), verb=ft.SAVE_VERB)

        conn = db.connect()
        try:
            got = tf.put_all_into_folder(conn, files, made, order_id=order_id, new_order=new_order, sheets=sheets,
                                         progress=progress)
            if got.ok and staged:
                _keep_unsynced(conn, staged)
        finally:
            conn.close()
        if got.ok:
            sess.mark_stored((got.order or {}).get("order_id"), got.product_ids or {})
            from web.server.routers.badges import invalidate_stages

            invalidate_stages()
        return _plain({"said": got.said, "ok": bool(got.ok), "order": got.order,
                       "products": sess.products_payload()}, swaps)

    return {"job_id": state.jobs.submit(user.key, "format_save_all", work, heavy=True).id,
            "said": ft.save_started(len(files) + len(made))}


@router.post("/format/folder_prefill")
def folder_prefill(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """新建文件夹那一扇预填的客户与交货日期（2026-11-23 用户：「在整理功能中，如果已经在转格式的时候填写过客户信息和交期，
    就自动在此界面中新建文件夹的操作中填写」；同电脑版 `format_activity._prefill_for_page`，判据在
    `bll/formats/to_folder.new_folder_prefill`）：这一趟要存的那几份转出来的单据真印出去的那两格，几份说法不一样的空着。
    只读这个人眼前这一份记着的产物，不连库、不碰文件。交回 `{values: {customer, delivery_date}}`。"""
    from bll.formats import to_folder as tf

    sess = session_of(request.app.state.brain, user)
    return {"values": tf.new_folder_prefill([p.erp for p in sess.products_to_store(None)])}


# ── 「转出来的文件」：修改、改名、从列表里拿掉（2026-11-23，同电脑版） ─────────────


@router.post("/format/products/{pid}/edit", dependencies=WRITABLE)
def edit_product(pid: str, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「修改」：交回这一份在库里登记着的那一行的编号，浏览器按它进 Excel 编辑页（保存就回传到那一行）。
    没登记过就按它的单据类型登记一行（不挂单；之后「存进文件夹」把这一行挂到那一单上，不另登记）。只认 .xlsx
    （别的格式网页上改不了，浏览器不摆这一项）。"""
    from bll.formats.to_folder import registered_rows
    from bll.store import stores
    from bll.widgets import format_text as ft

    sess = session_of(request.app.state.brain, user)
    prod = sess.product(pid)
    if prod is None:
        return {"said": ft.PICK_ONE_PRODUCT}
    if not Path(prod.path).is_file():
        return {"said": ft.product_gone(prod.name)}
    if not prod.name.lower().endswith(".xlsx"):
        return {"said": ft.EDIT_NOT_EXCEL}
    with open_conn() as conn:
        rows = registered_rows(conn, prod.path, prod.was)
        fid = int(rows[0]["id"]) if rows else stores.register_export(conn, prod.path,
                                                                     doc_kind=str(prod.doc_kind or "export"))
    if fid is None:
        return {"said": ft.EDIT_NOT_REGISTERED}
    with sess.lock:
        prod.file_id = int(fid)
    return {"file_id": int(fid), "products": sess.products_payload()}


class RenameBody(BaseModel):
    name: str = ""


@router.post("/format/products/{pid}/rename", dependencies=WRITABLE)
def rename_product(pid: str, body: RenameBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「改名」：给一份转出来的文件换名字（后缀不动；判据 `bll/formats/product_files.rename`，电脑版同一份）。
    库里已经登记着它的那一行名字当场跟着换（只换名字，内容以库里为准）。交回 `{said, ok, products}`。"""
    from bll.formats import product_files
    from bll.widgets import format_text as ft

    sess = session_of(request.app.state.brain, user)
    prod = sess.product(pid)
    if prod is None:
        return {"said": ft.PICK_ONE_PRODUCT, "ok": False}
    old = prod.path
    new_path, said = product_files.rename(old, body.name)
    swaps = _swaps({old: {"name": Path(old).name}})
    if not new_path:
        return _plain({"said": said, "ok": False}, swaps)
    with sess.lock:
        prod.was = [*prod.was, old]
        prod.path = str(new_path)
        prod.name = Path(str(new_path)).name
        for job in sess.jobs:
            paths = getattr(job, "products", None)
            if isinstance(paths, list):
                job.products = [str(new_path) if str(x) == old else x for x in paths]
    staging.rename(user, prod.id, prod.name)
    if prod.file_id:
        from bll.store import stores

        with open_conn() as conn:
            if stores.update_export(conn, int(prod.file_id), str(new_path), content=False):
                with sess.lock:
                    prod.was = []
                    if isinstance(prod.stored, dict):
                        prod.stored = {**prod.stored, "path": prod.path}
    swaps = _swaps({old: {"name": Path(old).name}, str(new_path): {"name": prod.name}})
    return _plain({"said": said, "ok": True, "products": sess.products_payload()}, swaps)


class ProductIdsBody(BaseModel):
    ids: list[str] = Field(default_factory=list)


@router.post("/format/products/drop")
def drop_products(body: ProductIdsBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「从列表里拿掉」：只是不在这张表里列了（服务器上那一份、已经存进文件夹的那一份都不动）。"""
    from bll.widgets import format_text as ft

    sess = session_of(request.app.state.brain, user)
    gone = sess.drop_products(body.ids)
    if not gone:
        return {"said": ft.PICK_ONE_PRODUCT, "products": sess.products_payload()}
    for prod in gone:
        staging.drop(user, prod.id)
    return {"said": ft.product_dropped([p.name for p in gone]), "products": sess.products_payload()}


class ErpBody(BaseModel):
    order_id: int | None = None
    confirm: bool = False


def _erp_direct() -> bool:
    """本厂资料有 ERP 地址（程序直连 ERP 录的厂）：整理页不存待录入单（2026-11-20：只录「已制合同」里的合同）。"""
    from bll.erp_web import configured_url

    try:
        return bool(configured_url())
    except Exception:  # noqa: BLE001 - 本厂资料读不出：照老的「录入 ERP」
        return False


@router.post("/format/products/{pid}/erp", dependencies=[Depends(require_feature("format.erp_entry"))])
def product_erp(pid: str, body: ErpBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「录入 ERP…」：先把那几格原值回显（铁律 2），点了「存为待录入单」才存（`bll/erp_entry`）。
    本厂资料有 ERP 地址的厂不存（只录「已制合同」里的合同，2026-11-20）。"""
    from bll import erp_entry, errtext
    from bll.widgets import erp_text
    from bll.widgets import format_text as ft

    if _erp_direct():
        return {"said": erp_text.NOT_FINAL_ENTRY}
    sess = session_of(request.app.state.brain, user)
    prod = sess.product(pid)
    erp = (prod.erp if prod is not None else None) or {}
    if not erp or not isinstance(erp.get("data"), dict):
        return {"said": ft.ERP_NOT_LAYOUT}
    if body.order_id is None:
        return {"said": ft.ERP_NO_ORDER}
    with open_conn() as conn:
        _visible_order(conn, int(body.order_id))
        customer_no = erp_entry.customer_no_for(conn, erp["data"].get("customer"))
        draft = erp_entry.draft_from_form(erp["data"], layout_key=str(erp.get("layout") or ""),
                                          source_file=prod.name, customer_no=customer_no, values=erp.get("values"))
        if not body.confirm:
            return {"ask": "confirm", "title": ft.ERP_TITLE, "body": "\n".join(erp_entry.summary_lines(draft)),
                    "confirm": ft.ERP_CONFIRM}
        try:
            _did, said = erp_entry.save(conn, int(body.order_id), draft)
        except (ValueError, OSError) as exc:
            said = f"没有存待录入单：{errtext.said(exc)}"
    return {"said": said}


@router.get("/format/compare")
def compare(request: Request, job: int | None = Query(None), product: str = Query(""),
            user: WebUser = Depends(current_user)) -> dict:
    """对照：左边原件（框里那几份当时的样子，来源）、右边产物（暂存号）。"""
    sess = session_of(request.app.state.brain, user)
    if product:
        prod = sess.product(product)
        if prod is None:
            raise not_found("这份文件已经不在了。")
        return {"title": prod.name, "originals": [{"src": s, "name": n} for s, n in prod.sources],
                "products": [{"src": prod.src(), "name": prod.name}], "notes": prod.notes}
    got = sess.job_of(job) if job is not None else None
    if got is None:
        raise not_found("队里没有这一条。")
    prods = [p for p in sess.products if p.job == got.seq]
    return {"title": got.name, "originals": [{"src": s, "name": n} for s, n in got.sources],
            "products": [{"src": p.src(), "name": p.name} for p in prods], "notes": got.notes}


@router.get("/format/compare/side")
def compare_side(src: str = Query(...), merges: bool = Query(False), user: WebUser = Depends(current_user)) -> dict:
    """一边要摆的东西（`bll/formats/compare_view.read_side`）：PDF / 图片交回 kind，浏览器按来源开预览窗；表格、文字交回内容。"""
    from bll.formats.compare_view import cut_note, read_side
    from web.server.routers.preview import source_path

    path, _ident, name = source_path(user, src)
    kind, payload = read_side(str(path), merges=bool(merges))
    if kind in ("pdf", "image"):
        return {"kind": kind, "name": name}
    if kind == "table":
        grid = payload.get("grid") or []
        rows = int(payload.get("rows") or len(grid))
        # 只摆了前几行时表下面那一句「前 N 行 / 共 M 行」（同电脑版对照窗，`compare_view.cut_note` 一份）
        return {"kind": "table", "name": name, "grid": grid, "spans": payload.get("spans") or [],
                "rows": rows, "cols": int(payload.get("cols") or 0),
                "sheet": str(payload.get("sheet") or ""), "note": cut_note(len(grid), rows)}
    if kind == "text":
        return {"kind": "text", "name": name, "text": str(payload or "")}
    return _plain({"kind": "none", "name": name, "why": str(payload or "")}, [(str(path), name)])


# ── 「其他」那张空白表、从这一单的文件里选 ─────────────────────────────


@router.get("/format/order_files")
def order_files(order_id: int = Query(...), user: WebUser = Depends(current_user)) -> dict:
    """这一单名下可转的文件（五路并集 + 本系统出的产物，新的在前；同电脑版 `_order_files`）。"""
    from bll.check import orchestrate as orc
    from bll.store.order_file_choices import choice_label, list_order_files

    with open_conn() as conn:
        who = _context_of(_visible_order(conn, int(order_id)))["who"]
    rows, why = list_order_files(int(order_id), include_outputs=True)
    rows.reverse()
    if why:
        return {"rows": [], "result": why, "who": who}
    if not rows:
        return {"rows": [], "result": orc.order_files_none(who), "who": who}
    return {"who": who, "rows": [{"id": int(r["id"]), "name": str(r.get("name") or ""), "label": choice_label(r)}
                                 for r in rows]}


@router.post("/format/folder")
def folder(body: FolderBody, user: WebUser = Depends(current_user)) -> dict:
    """拖进「要转的文件」框的一个文件夹（2026-11-05 网页版对齐电脑版 `check_drop_box.add_paths` → `from_files.expand_paths`）：
    浏览器把文件夹里的文件一份份交进暂存，这里照电脑版摊平文件夹那一套口径挑哪几份算单据（`scanner.scan_uploaded`：
    跳过临时文件与认不出格式的、单次上限在 config/sources.yaml），不收的当场从暂存里删掉。回收下的那几个号与那一句
    （`from_files.folder_note`）。判据与核对页「整个文件夹都放进来…」同一份（`routers/check.folder` 也走 `scan_uploaded`），
    这里只是不挂核对页的门。"""
    if len(body.entries) > MAX_SOURCES * 5:
        raise bad_request("一次放进来的文件太多了，没有收。")
    return staging.keep_folder(user, body.folder, body.entries)


class TemplateDropBody(BaseModel):
    src: str = ""


@router.post("/format/template/drop")
def template_drop(body: TemplateDropBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.widgets import format_text as ft

    sess = session_of(request.app.state.brain, user)
    with sess.lock:
        if sess.template is not None and (not body.src or sess.template.src == body.src):
            sess.template = None
            sess.template_kind = ""
    return {"said": ft.TEMPLATE_GONE}


# ── 「转换规则」小窗 ─────────────────────────────────────────────────────


class RulesBody(BoxBody):
    #: 窗刚打开：先把本机快照刷成库里现在的样子（同电脑版小窗一打开那一下：转格式只读快照，列出来的「已确认」才是下一次真会带的）
    fresh: bool = False


class RulesSaveBody(BoxBody):
    #: 在哪一栏写的：mine（我自己，存了就生效）/ shared（公司共享，有「审核确认」的存了就生效，没有的待确认）
    tab: str = "mine"
    #: 改的是哪一条（列表上那一行的编号）；空 = 新加一条
    edit_id: str = ""
    title: str = ""
    text: str = ""
    #: 版式（勾选的几种，`any` / 一种 / 逗号接的几种）；空 = 新的一条照这一条转换的那一种、改的那一条照它原来的
    layout: str = ""


def _rules_scope(sess, body: BoxBody):
    """(小窗的标题, `planner.rules_scope` 那一份, 换原名的表)。判据同电脑版 `format_activity._rules_scope`（`bll/formats/planner`）。"""
    from bll.formats import planner

    entries = sess.resolve([s.model_dump() for s in body.sources])
    st = _state(sess, body)
    box = sess.box(entries, body.notes)
    option = st["option"]
    by_value = {o["value"]: o["label"] for o in st["options"]}
    title = dict(planner.TARGETS).get(body.target, body.target)
    if st["options"]:
        title += " · " + by_value.get(option, "")
    if option == planner.CUSTOM_LAYOUT and body.template_kind:
        # 空白表定成了哪一种单据，窗名里带上它（2026-11-13，同电脑版）
        from bll.formats.ai_form import _DOC_ZH

        title += " · " + _DOC_ZH.get(body.template_kind, body.template_kind)
    scope = planner.rules_scope(box, body.target, option, busy=sess.running is not None, blocked=st["blocked"])
    return title, scope, _swaps({e.path: {"name": e.name} for e in entries})


def _rules_ctx(scope):
    from bll.knowledge.assemble import Context

    return Context(feature="format", layout=scope.layout, drawing=scope.drawing)


def _rule_lines(ctx, me: str, *, fresh: bool = False) -> tuple[list, list, bool]:
    """这一条转换的全部规则行、要说的几句、是不是连不上公司库（`rules_window.gather`，电脑版小窗同一份）。连不上公司库摆本机快照、只能看。"""
    from bll.formats import rules_window
    from bll.knowledge import maintain
    from bll.store import db

    try:
        conn = db.connect()
    except OSError as exc:
        from bll.errtext import said

        lines, notes, offline = rules_window.gather(None, ctx, me)
        return lines, [said(exc), *notes], offline
    try:
        lines, notes, offline = rules_window.gather(conn, ctx, me)
        if fresh:
            snap = maintain.snapshot_said(conn)
            if snap and snap not in notes:
                notes.append(snap)
    finally:
        conn.close()
    return lines, notes, offline


def _rules_visible(user: WebUser = Depends(current_user)) -> None:
    """看不到 AI 规则的人（2026-11-01 权限管理，`bll/auth/limits.can_view_rules`）：「转换规则」小窗的两条接口 403
    （同电脑版 `format_activity._sync_rule_entries`：那颗键根本不摆；转换照样按规则转，只管看）。"""
    from fastapi import HTTPException

    from bll.auth import limits

    if not limits.can_view_rules():
        raise HTTPException(status_code=403, detail=limits.VIEW_HIDDEN_SAID[limits.RULES_HIDDEN] + "。")


@router.post("/format/rules", dependencies=[Depends(require_feature("format.rules")), Depends(_rules_visible)])
def rules(body: RulesBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「转换规则」小窗：这一条转换叫什么、带不带规则（不带时那一句事实或原因）、带的话列哪几条（`rules_window.gather`，
    生效的那几条照装配合页算、待确认的接在后面；判据同电脑版小窗）、两栏各能不能新加、一栏一条都没有时那一句、下一次会带几条几字。
    每一行带着在这里能不能改（`rules_window.editable`：程序执行的规则两栏都只能看）。"""
    from bll.formats import rules_window
    from bll.knowledge import maintain

    sess = session_of(request.app.state.brain, user)
    title, scope, swaps = _rules_scope(sess, body)
    if not scope.carries:
        return _plain({"title": title, "said": scope.said, "rules": []}, swaps)
    ctx = _rules_ctx(scope)
    me = maintain.owner_name()
    lines, notes, offline = _rule_lines(ctx, me, fresh=body.fresh)
    rows = [rules_window.row_json(line, tab="mine" if line.page.owner else "shared", me=me, offline=offline)
            for line in rules_window.tab_lines(lines, me, "shared") + rules_window.tab_lines(lines, me, "mine")]
    said, over = rules_window.count_line(ctx)
    from bll.knowledge.model import LAYOUT_ZH, PICK_LAYOUTS

    return _plain({
        "title": title, "said": "", "rules": rows, "count_line": said, "over": over,
        "count": sum(1 for r in rows if r["carried"]),
        "tab": rules_window.first_tab(me),
        "tabs": {k: {"can_add": rules_window.can_add(tab=k, me=me, offline=offline),
                     "empty": rules_window.EMPTY_SAID[k]} for k, _label in rules_window.OWNER_TABS},
        "offline": offline, "note": " ".join(s for s in notes if s),
        "layout": rules_window.scope_layout(ctx),
        "layouts": [{"key": k, "label": LAYOUT_ZH[k]} for k in PICK_LAYOUTS],
        "rows_min": rules_window.SCOPE_ROWS, "body_lines": rules_window.SCOPE_BODY_LINES,
    }, swaps)


@router.post("/format/rules/save", dependencies=[Depends(require_feature("format.rules")), Depends(_rules_visible)])
def rules_save(body: RulesSaveBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「转换规则」小窗里「保存这一条」（同电脑版小窗：`rules_window.page_for_window` → `store_window_page`）。
    我自己的存了就生效；公司共享的新加 / 改都是交一份改法，有「审核确认」的当场生效、没有的待确认（替掉别人那份等审的改法要
    「维护 AI 规则」，`store.propose` 那道闸）；程序执行的规则、连不上公司库、没登录时「我自己」那一栏一律不存；一格没改不存。
    存是后台任务（规则存之前让 AI 定阶段与级别，几秒）；做完交回 {result, ok, id}。"""
    from bll.formats import rules_window
    from bll.knowledge import maintain

    if body.tab not in {k for k, _label in rules_window.OWNER_TABS}:
        raise bad_request("认不得这一栏。")
    sess = session_of(request.app.state.brain, user)
    _title, scope, _swaps_ = _rules_scope(sess, body)
    if not scope.carries:
        raise bad_request(scope.said or rules_window.CANT_EDIT_SAID)
    ctx = _rules_ctx(scope)
    me = maintain.owner_name()
    lines, _notes, offline = _rule_lines(ctx, me)
    row = None
    if body.edit_id:
        row = next((line.page for line in rules_window.tab_lines(lines, me, body.tab)
                    if str(line.page.id or "") == body.edit_id), None)
        if row is None:
            raise not_found("这一条已经不在列表里了。")
    if not rules_window.editable(row, tab=body.tab, me=me, offline=offline):
        return {"job": "", "result": rules_window.CANT_EDIT_SAID, "ok": False}
    page = rules_window.page_for_window(ctx, row, edit_id=body.edit_id, title=body.title, body=body.text,
                                        layout=body.layout, tab=body.tab, me=me)
    if not page.title.strip():
        raise bad_request("标题空着。")
    if rules_window.unchanged(row, page):
        return {"job": "", "result": rules_window.unchanged_said(page.title), "ok": False}
    fallback, ask = maintain.judge_plan(page, row, rules=True)
    who = maintain.who_label()
    review = maintain.can("KB_REVIEW")
    state = request.app.state.brain

    def work(job) -> dict:
        from bll.store import db

        if ask:
            maintain.judge_keys(page, fallback, should_stop=job.should_stop)
        conn = db.connect()
        try:
            ok, said = rules_window.store_window_page(conn, ctx, page, body.edit_id, who=who, review=review)
        finally:
            conn.close()
        return {"result": said, "ok": bool(ok), "id": str(page.id or "")}

    return {"job": state.jobs.submit(user.key, "format_rules_save", work, heavy=bool(ask)).id}


# ── 首页「导出合同」「图纸信息提取」：先挑云文件夹 ─────────────────────


@router.get("/format/folders")
def folders(what: str = Query(""), current: int | None = Query(None), mode: str = Query(""),
            user: WebUser = Depends(current_user)) -> dict:
    """挑云文件夹（= 一单）那一扇要摆的：标题、三颗键、每一单一行（同电脑版 home_activity.pick_folder → OrderPickerDialog）。
    列不出来不等于没有单：说真原因。

    `mode=existing` / `mode=new`：整理页「存进文件夹」菜单里的「存进已有文件夹」（只挑一单，不摆第三颗键）/「新建文件夹」
    （只要新建那一扇的几格与客户名册，不列订单；不能新建时没有 `new`，`to_folder.can_new_folder`）。
    不带 `mode`：首页「导出合同」「图纸信息提取」先挑云文件夹那一扇。
    拼法在 `web/server/folder_pick.py`（首页会话框「收入文件夹」同一份）。"""
    from web.server import folder_pick

    if mode == "existing":
        return folder_pick.payload(current=current, pack=True, can_new=False, new_form=False)
    if mode == "new":
        return folder_pick.payload(pack=True, can_new=_can_new_folder(user.ctx.identity), rows=False, new_form=True)
    return folder_pick.payload(what=what, current=current)


def _can_new_folder(ident) -> bool:
    """「新建文件夹」摆不摆（判据只在 `bll/formats/to_folder.can_new_folder`，电脑版同一份）。"""
    from web.server.routers.resources_write import _can_new_folder as can

    return can(ident)


# ── 方向确认窗的缩略图与大预览 ───────────────────────────────────────────


@router.get("/format/page")
def page_image(request: Request, src: str = Query(...), n: int = Query(0), px: int = Query(400),
               user: WebUser = Depends(current_user)):
    """框里那一份 PDF 第 n 页（从 0 数）的图（渲的就是放进框时取回来的那一份，不再取件；同预览窗的缓存与上限）。"""
    from web.server.format_work import _stamp
    from web.server.routers.preview import _render_page

    sess = session_of(request.app.state.brain, user)
    entry = sess.entry(src)
    if entry is None:
        raise not_found("那份文件已经不在框里了。")
    return _render_page(Path(entry.path), f"fmt|{entry.src}|{_stamp(entry.path)}", int(n), int(px))
