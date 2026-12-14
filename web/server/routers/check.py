"""核对页（2026-10-26 网页版第 3 期），照电脑版 `activity/check_activity.py`：几个核对框（范本 / 被查 / 也参与），
放进文件就按框核对；「···」里导入文件到这一单、刷新库里的核对结果、看已忽略的发现；报告一列、分区、双击跳原件。

真干活的都是 bll（与电脑版同一份，`bll/check/orchestrate.py`），路由只组装：
- `GET check/meta`：框的名字与角色、两个菜单、分区的名字、那几句话、去抖多久（模型用得上 1500 毫秒、用不上 250，判据只在
  `availability.llm_available`）；
- `GET check/context`：当前单（电脑版 `order_context`：开着的那个文件夹，否则检索栏「订单号」里写全的那一单）；
- 核对要求（2026-11-04）：`check/run` 收「核对要求」那一格打的字（`focus`）与每份文件「核对项」勾的（`Source.pick`），
  交给 `orchestrate.run_boxes`（判据在 `bll/check/focus`，电脑版同一份）；结果里多一份 `catalogs`（每份文件读出来的、可以挑的东西，
  「核对项」那一扇照它摆）。名字与那几句在 `check/meta` 的 `focus` 里。
- `POST check/run`：按框核对一趟（任务）。框里的文件是**来源**：`lib-<文件编号>`（库里的，跑的时候取回来，进度交给底栏的环，
  动词同电脑版「正在取回文件」）或 `staged-<号>`（这个人交上来还在暂存目录里的，`web/server/staging.py`）。
  库里那一份取回来是按内容命名的缓存，报告里会是一串哈希——所以在这个人自己的目录里按原名挂一个硬链接（挂不上就复制一份）
  再读（电脑版云端文件在报告里一直是哈希名，这里不跟）。报告交出去之前把服务器上的路径一律换成原名（服务器的目录不上屏）；
  原样那一份留在内存里（每人最近 4 趟），双击跳原件按它算；
- `GET check/latest`：库里最近那一次（按库里那一单核对）的报告；`POST check/dismiss`：忽略 / 恢复；
- `POST check/locate`：双击一条 → 打开什么、停在哪（`locate.plan_for`；库里那一单的发现要取件，在任务里跑）；
- `GET check/order_files`：「从这一单的文件里选（含云端）」那一扇（`bll/store/order_file_choices`，与整理页同一份）；
- `POST check/import`：「导入文件到这一单…」（同资源页那条 `importer.import_paths`），导完交回要重跑的那一单；
  `POST check/rerun`：按库里那一单重跑（`orchestrate.run_check_now`）。

**只读文件、一个字节都不写**（按框核对不落库、不归档、不上云）——同电脑版。
"""

from __future__ import annotations

import os
import secrets
import shutil
import threading
from collections import OrderedDict
from pathlib import Path

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from web.server import staging
from web.server.db import bad_request, not_found, open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.routers.preview import parse_source
from web.server.routers.resources import _file_row, _locked_order, _visible_order
from web.server import features as fx
from web.server.features import require_feature

# 岗位用不了「核对」这一页的人（2026-11-02，`bll/auth/features`）：整个 router 403、照实说一句；
# 「AI 核对」（`check.ai`）按岗位关掉那条路、「导入文件到这一单」（`check.import`）在那一条接口上再拦一道
router = APIRouter(dependencies=[Depends(require_feature("check"))])

#: 取回库里的文件那一趟底栏上的动词（同电脑版「从这一单的文件里选」取件那一句）
FETCH_VERB = "正在取回文件"
#: 导入那一趟（同电脑版核对页 `import_paths`）
IMPORT_VERB = "正在导入"
#: 每人在内存里留几趟按框核对的原样结果（双击跳原件用）
KEEP_RUNS = 4
#: 一个框最多几份、一趟最多几个框（防一次交上来几千个号）
MAX_SOURCES = 200
MAX_BOXES = 12
#: 那一趟的结果不在了（服务进程重启过、或已经被后来的几趟挤掉）
RUN_GONE = "这一趟核对的结果已经不在了，再核对一次。"

_RUNS: dict = {}
_RUNS_LOCK = threading.Lock()


def _remember(user_key: str, memo: dict) -> str:
    token = secrets.token_hex(8)
    with _RUNS_LOCK:
        runs = _RUNS.setdefault(user_key, OrderedDict())
        runs[token] = memo
        while len(runs) > KEEP_RUNS:
            runs.popitem(last=False)
    return token


def _recall(user_key: str, token: str) -> dict | None:
    with _RUNS_LOCK:
        return (_RUNS.get(user_key) or {}).get(str(token or ""))


# ── 名字、角色、那几句话 ────────────────────────────────────────────────


@router.get("/check/meta")
def meta(request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.ai.availability import llm_available
    from bll.check import orchestrate as orc
    from bll.sources.scanner import skip_patterns
    from web.server.routers.uploads import _limits

    ident = user.ctx.identity
    # 岗位用不了「AI 核对」（`check.ai`，2026-11-02）的人：这一页按模块核对，去抖也按不叫模型那一档
    use_ai = llm_available()[0] and fx.allowed("check.ai", ident)
    max_bytes, _keep_s = _limits(request)
    return {
        "column": orc.REPORT_COLUMN,
        "min_boxes": orc.MIN_BOXES,
        "max_boxes": MAX_BOXES,
        "debounce_ms": orc.AI_DEBOUNCE_MS if use_ai else orc.DEBOUNCE_MS,
        # 往框里交文件（2026-11-09 武清 checkui-3）：一份最多多大（同 `api/uploads` 那一道，超过的浏览器先不传，原因是 said.too_large）；
        # 文件夹里名字对得上这几个模式的浏览器先不传（`scanner.skip_patterns`：锁文件、CAD 的 .bak 自动备份…，check/folder 照旧再挑一遍）
        "upload_max_bytes": max_bytes,
        "folder_skip": list(skip_patterns()),
        # 「导入文件到这一单」那一项：岗位用不了（`check.import`）就不摆
        "page_menu": [{"key": k, "label": label} for k, label in orc.PAGE_MENU
                      if k != "import" or fx.allowed("check.import", ident)],
        # 网页上「整个文件夹都放进来…」= 浏览器挑一个文件夹（里面的文件一份份交上来），同电脑版那一项
        "box_menu": [{"key": k, "label": label} for k, label in orc.BOX_MENU],
        "buckets": [{"key": k, "label": label} for k, label in orc.BUCKETS],
        "pick_ok": orc.PICK_OK,
        # 框的标题与角色（浏览器里填 {n}，拼出来与电脑版 `box_title` / `box_role_text` 逐字相同）
        "box_title": orc.box_title(7).replace("7", "{n}", 1),
        "roles": [orc.box_role_text(i) for i in (1, 2, 3)],
        "said": {
            "empty": orc.EMPTY_BOXES, "started": orc.STARTED, "progress": orc.PROGRESS, "no_result": orc.NO_RESULT,
            "not_done": orc.BOX_NOT_DONE, "stale": orc.BOX_STALE, "stale_auto": orc.stale_note(True),
            "header_line": orc.HEADER_LINE, "no_report": orc.NO_REPORT, "no_ids": orc.NO_IDS,
            "rerun_busy": orc.RERUN_BUSY, "rerun_progress": orc.RERUN_PROGRESS, "rerun_started": orc.RERUN_STARTED,
            "no_order_import": orc.NO_ORDER_IMPORT, "no_order": orc.NO_ORDER, "no_file_picked": orc.NO_FILE_PICKED,
            "already": orc.BOX_ALREADY, "nothing": orc.BOX_NOTHING,
            "upload_failed": orc.box_upload_failed("{name}", "{why}"),
            # 超过上传上限那一句（服务端收到超大的那一份时回的就是它，`staging.TOO_LARGE`）
            "too_large": staging.TOO_LARGE.format(mb=max_bytes // (1024 * 1024)),
            # 填空的几句：{n}、{title}、{why}、{who}、{text}
            "box_files": orc.box_files_said(9, "{why}").replace("9", "{n}", 1),
            "box_reading": orc.box_reading(9).replace("9", "{n}", 1),
            "box_added": orc.box_added("{title}", 9).replace("9", "{n}", 1),
            "order_files_title": orc.order_files_title("{title}"),
            "order_files_head": orc.order_files_head("{who}", 9).replace("9", "{n}", 1),
            "order_files_none": orc.order_files_none("{who}"),
            "copied": orc.copied_said("x\ny").replace("2", "{n}", 1),
            "key_changed": orc.key_changed_said("{key}"),
            "key_auto": orc.key_changed_said(""),
        },
        "bucket_tpl": orc.bucket_label("{label}", 9, False).replace("9", "{n}", 1),
        "bucket_current": orc.bucket_label("", 0, True)[len(orc.bucket_label("", 0, False)):],
        "filters": {k: orc.filter_label(k) for k in orc.SEVERITY_ZH},
        # 核对要求（2026-11-04）：那一格的名字、「核对项」那一扇的几个名字、那一格上的字（照 focus.picks_said 填空）
        "focus": _focus_meta(),
        # 右键「忽略 / 恢复」那一项（电脑版 `orchestrate.dismiss_label` 同几句；浏览器照选中那几条的级别填空）
        "dismiss": {"one": orc.DISMISS_ONE, "many": orc.DISMISS_MANY, "restore_one": orc.RESTORE_ONE,
                    "restore_many": orc.RESTORE_MANY, "kinds": dict(orc.DISMISS_KINDS), "other": orc.DISMISS_KIND_OTHER},
    }


def _focus_meta() -> dict:
    from bll.check import focus as fm

    return {"name": fm.FOCUS_NAME, "items_title": fm.ITEMS_TITLE, "search": fm.SEARCH, "all_on": fm.ALL_ON,
            "all_off": fm.ALL_OFF, "ok": fm.OK, "cancel": fm.CANCEL, "aspects": dict(fm.ASPECTS),
            "picks_all": fm.PICKS_ALL, "picks_prefix": fm.PICKS_PREFIX, "picks_items": fm.PICKS_ITEMS,
            "picks_of": fm.PICKS_OF, "picks_sep": fm.PICKS_SEP}


def _catalog_json(fc, swaps: list[tuple[str, str]] | None = None) -> dict:
    """一份文件读出来的、可以挑的东西（「核对项」那一扇摆的）。

    每一行另带 `hay`：那几格各自过 `focus.fold`（NFKC + 小写 + 去空白）再接起来——「搜索」那一格比的就是它，
    同电脑版 `check_items_dialog._filter_rows`（「BL 501」找得到「BL501」，全角半角、大小写不算不一样）。
    `swaps`：先把格子里服务器上的路径换成原名再折（折过的字后面的 `_plain` 认不出来）。"""
    from bll.check.focus import fold

    def row(r) -> dict:
        cells = [_plain(str(r.cells.get(h, "") or ""), swaps or []) for h in fc.show]
        return {"key": r.key, "cells": cells, "hay": "".join(fold(c) for c in cells)}

    return {"kind": fc.kind, "key_header": fc.key_header, "show": list(fc.show), "aspects": list(fc.aspects),
            "columns": list(fc.columns), "total": len(fc.keys()),
            "rows": [row(r) for r in fc.rows[:MAX_PICK_ROWS]]}


#: 「核对项」那一扇一份文件最多摆几行（一份料单几千行时浏览器摆不动；超出的照样核，只是挑不着）
MAX_PICK_ROWS = 3000


# ── 当前单 ───────────────────────────────────────────────────────────────


def _context_of(row: dict | None) -> dict:
    from bll.store.order_ops import order_said

    if not row:
        return {"order_id": None, "who": "", "customer": ""}
    return {"order_id": int(row["id"]), "customer": str(row.get("customer") or ""),
            "who": order_said({"order_no": row.get("order_no"), "customer": row.get("customer"),
                               "project_name": row.get("project_name")})}


@router.get("/check/context")
def context(folder: int | None = Query(None), order_no: str = Query(""), user: WebUser = Depends(current_user)) -> dict:
    """当前单：开着的那个文件夹（看得见才算），否则检索栏「订单号」里写全的那一单；都没有回 order_id 空。"""
    with open_conn() as conn:
        row = None
        if folder:
            try:
                row = _visible_order(conn, int(folder))
            except Exception:        # noqa: BLE001 - 那一单看不见 / 删了：退回检索栏那一格
                row = None
        if row is None:
            row = _locked_order(conn, order_no)
    return _context_of(row)


# ── 按框核对 ─────────────────────────────────────────────────────────────


class Source(BaseModel):
    src: str
    sheets: list[str] | None = None
    #: 「核对项」勾的（2026-11-04）：{"items": [...], "aspects": [...], "columns": [...]}；没勾 = 全部核
    pick: dict | None = None


class BoxIn(BaseModel):
    sources: list[Source] = Field(default_factory=list)


class RunBody(BaseModel):
    boxes: list[BoxIn] = Field(default_factory=list)
    key_column: str = ""
    #: 「核对要求」那一格打的字（2026-11-04）
    focus: str = Field("", max_length=400)


def _named_link(fid: int, name: str, path: Path) -> Path:
    """库里那一份（缓存里按内容命名）在这个人自己的目录里按原名挂一份：报告里写的就是原名。"""
    from bll.context import user_dir

    folder = Path(user_dir("check_files", str(int(fid))))
    target = folder / staging.safe_name(name or path.name)
    try:
        if target.is_file() and os.path.samefile(target, path):
            return target
    except OSError:
        pass
    if target.is_file():
        st, src = target.stat(), path.stat()
        if st.st_size == src.st_size and st.st_mtime_ns >= src.st_mtime_ns:
            return target
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.iterdir():
        if old.is_file():
            old.unlink(missing_ok=True)
    try:
        os.link(path, target)
    except OSError:
        shutil.copy2(path, target)
    return target


def _plain(value, swaps: list[tuple[str, str]]):
    """把服务器上的路径换成原名（报告、悬停、框上那几句交出去之前；服务器的目录不上屏）。"""
    if isinstance(value, str):
        for old, new in swaps:
            if old and old in value:
                value = value.replace(old, new)
        return value
    if isinstance(value, dict):
        return {k: _plain(v, swaps) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v, swaps) for v in value]
    return value


def _swaps(path_map: dict) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for p, info in path_map.items():
        name = str(info.get("name") or Path(p).name)
        for v in {p, p.replace("\\", "/"), p.replace("/", "\\")}:
            out.append((v, name))
    out.sort(key=lambda s: len(s[0]), reverse=True)        # 长的先换（目录是路径的前缀时别先把目录换掉）
    return out


def _same(a: str, b: str) -> bool:
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


@router.post("/check/run")
def run(body: RunBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """按框核对一趟（任务）。框按交上来的先后编号（核对框 1 = 范本）；空框照样占一个号（同电脑版：框是编号的，不是按有没有文件）。"""
    from bll.check import orchestrate as orc

    if len(body.boxes) > MAX_BOXES or any(len(b.sources) > MAX_SOURCES for b in body.boxes):
        raise bad_request("一次交上来的文件太多了，没有核对。")
    # 先在请求里认来源：库里的看不看得见、暂存的号还在不在（不在就整批拒，少一份而没人发现是最凶的那种）
    plan: list[tuple[str, list[dict]]] = []
    with open_conn() as conn:
        for i, box in enumerate(body.boxes, start=1):
            items: list[dict] = []
            for s in box.sources:
                kind, value = parse_source(s.src)
                if kind == "lib":
                    from bll.ai.tools import name_of

                    row = _file_row(conn, int(value))
                    items.append({"src": s.src, "fid": int(value), "name": name_of(row) or f"文件{value}",
                                  "size": int(row.get("size_bytes") or 0), "sheets": s.sheets, "pick": s.pick})
                else:
                    path = staging.take(user, [value])[0]
                    items.append({"src": s.src, "path": path, "name": path.name, "sheets": s.sheets, "pick": s.pick})
            if items:           # 空框不参与（同电脑版：只交有文件的框；框名照它自己的编号）
                plan.append((orc.box_title(i), items))
    if not any(items for _label, items in plan):
        return {"job_id": None, "result": orc.EMPTY_BOXES}
    key_column = str(body.key_column or "").strip()
    focus_text = str(body.focus or "").strip()
    # 岗位用不了「AI 核对」（`check.ai`）：这一趟按模块核对（在请求里判好，任务线程上不再问身份）
    ai_ok = fx.allowed("check.ai", user.ctx.identity)

    def work(job):
        from bll.ai.availability import llm_available
        from bll.store import blobs, db

        path_map: dict = {}
        failed: list[str] = []
        jobs: list = []
        picks: dict = {}
        lib = [it for _l, items in plan for it in items if "fid" in it]
        total = sum(int(it["size"]) for it in lib)
        done_before = 0
        conn = db.connect() if lib else None
        try:
            for label, items in plan:
                paths: list[str] = []
                sheets: dict = {}
                for it in items:
                    if job.should_stop():
                        return {"stopped": True}
                    if "fid" in it:
                        def shifted(sent, one_total, *_a, base=done_before, who=it["name"]):
                            if total:
                                job.progress(done=min(total, base + max(0, int(sent))), total=total, label=who,
                                             verb=FETCH_VERB)
                            else:
                                job.progress(done=int(sent), total=int(one_total or 0), label=who, verb=FETCH_VERB)

                        try:
                            local, why = blobs.materialize(conn, {"id": it["fid"]}, progress=shifted)
                        except Exception as exc:  # noqa: BLE001 - 细节进日志，界面给人话
                            import sys

                            print(f"[web.check] 取文件失败 {it['fid']}: {exc!r}", file=sys.stderr, flush=True)
                            local, why = "", "取这份文件时出错了"
                        done_before += int(it["size"])
                        if not local:
                            failed.append(f"{it['name']}（{why or '找不到实体'}）")
                            continue
                        path = _named_link(it["fid"], it["name"], Path(str(local)))
                    else:
                        path = Path(it["path"])
                    paths.append(str(path))
                    path_map[str(path)] = {"src": it["src"], "name": it["name"],
                                           "fid": it.get("fid")}
                    if it.get("sheets") is not None:
                        sheets[str(path)] = list(it["sheets"])
                    if isinstance(it.get("pick"), dict):
                        picks[str(path)] = it["pick"]
                if paths:
                    jobs.append((label, paths, sheets) if sheets else (label, paths))
        finally:
            if conn is not None:
                conn.close()
        if not jobs:
            return {"ok": False, "result": "选中的文件一份都没取回来：" + "；".join(failed)}
        use_ai = llm_available()[0] and ai_ok
        if use_ai:
            # AI 核对只读本机快照（2026-11-01）：快照没有或旧了先刷这个人那一份，同整理页
            from bll.knowledge import sources as ksources

            ksources.freshen(user.ctx.username)
        job.progress(phase="reading", text=orc.PROGRESS)

        def first(got) -> None:
            # 核对员还在查：规则与初看的结果先交给页面摆上，跑完 done 那一份整份换（2026-12-14 用户
            # 「可以先摆常规检查结果」，电脑版同）
            if got.report is not None and not job.should_stop():
                job.progress(phase="partial", result=payload(got, path_map, failed))

        # 跑到哪了、已用多久、预计还要多久，每秒一句（`bll/check/progress`，电脑版核对页提示条同一句）
        got = orc.run_boxes(jobs, use_ai=use_ai, key_column=key_column, should_stop=job.should_stop,
                            focus_text=focus_text, picks=picks,
                            progress=lambda line: job.progress(phase="checking", text=line), partial=first)
        if job.should_stop():
            return {"stopped": True}
        return payload(got, path_map, failed)

    def payload(got, path_map: dict, failed: list) -> dict:
        """一趟（或先摆的那一份）交给页面的样子。"""
        # 库里放进来的是压缩包时，跑核对那一下才解开（`read_box`）：里面那几份落在服务器的压缩包缓存里，
        # 也按文件名换掉，服务器上的目录不上屏（2026-11-24）
        from bll import archive

        for box in got.boxes:
            for f in box.files:
                if archive.is_member(f.path) and not any(_same(p, f.path) for p in path_map):
                    path_map[str(f.path)] = {"src": "", "name": Path(f.path).name, "fid": None}
        swaps = _swaps(path_map)
        fails_said = ("　另有 {} 份没取回来：".format(len(failed)) + "；".join(failed)) if failed else ""
        if got.report is None:
            return {"ok": False, "result": (got.error or orc.NO_RESULT) + fails_said}
        rows = [f.model_dump() for f in got.report.findings]
        from bll.check.from_files import describe_boxes

        scope = describe_boxes(got.boxes)
        view = orc.view_payload(rows, rules=list(got.report.checked_rules),
                                tallies=list(getattr(got.report, "tallies", []) or []), scope=scope,
                                heading=orc.BOX_HEADING, focus_lines=list(got.focus_lines))
        raw_rows = view.pop("rows")
        token = _remember(user.key, {"rows": raw_rows, "path_map": path_map})
        boxes_out = []
        for box in got.boxes:
            label = box.label
            files = []
            for f in box.files:
                info = next((v for p, v in path_map.items() if _same(p, f.path)), None)
                files.append({"src": info["src"] if info else "", "name": info["name"] if info else f.name,
                              "note": f.note})
            boxes_out.append({"label": label, "summary": box.summary_text(), "files": files})
        keys = orc.key_choices(got.boxes, key_column)
        # 每份文件读出来的、可以挑的东西（「核对项」那一扇），按来源交
        catalogs: dict = {}
        for path, info in path_map.items():
            if not info.get("src"):
                continue            # 库里那个压缩包里解出来的几份：没有自己的来源号，不摆「核对项」那一格
            fc = got.catalog.file(path) if got.catalog is not None else None
            if fc is not None and (fc.rows or len(fc.aspects) > 1 or fc.columns):
                catalogs[info["src"]] = _catalog_json(fc, swaps)
        return _plain({
            "ok": True, "run": token, "view": view, "boxes": boxes_out, "catalogs": catalogs,
            "summary": orc.summary_line(got.boxes), "scope_tip": orc.SCOPE_PREFIX + scope,
            "result": orc.result_sentence(got.boxes, got.row_note, got.vocab_note) + fails_said,
            "key": {"visible": keys.visible, "items": [{"label": a, "value": b} for a, b in keys.items],
                    "selected": keys.selected, "why": keys.why},
        }, swaps)

    state = request.app.state.brain
    return {"job_id": state.jobs.submit(user.key, "check_boxes", work, heavy=True).id}


# ── 整个文件夹都放进来 ──────────────────────────────────────────────────


class FolderEntry(BaseModel):
    token: str
    rel: str = ""


class FolderBody(BaseModel):
    folder: str = ""
    entries: list[FolderEntry] = Field(default_factory=list)


@router.post("/check/folder")
def folder(body: FolderBody, user: WebUser = Depends(current_user)) -> dict:
    """浏览器交上来的一个文件夹里，哪几份算单据（`scanner.scan_uploaded`，同电脑版拖文件夹进框那套口径）；
    不收的那几份当场从暂存里删掉。收下的里面有压缩包的换成里面的一份份（`staging.expand_archives`，同电脑版
    `from_files.expand_paths` 扫完文件夹再拆）。回收下的那几个号与那一句（`from_files.folder_note`）。"""
    if len(body.entries) > MAX_SOURCES * 5:
        raise bad_request("一次交上来的文件太多了，没有核对。")
    got = staging.keep_folder(user, body.folder, body.entries)
    opened = staging.expand_archives(user, got.get("keep") or [])
    note = "　".join(x for x in (got.get("note") or "", opened["note"]) if x)
    return {"keep": opened["keep"], "note": note}


class TakeEntry(BaseModel):
    token: str
    name: str = ""


class TakeBody(BaseModel):
    entries: list[TakeEntry] = Field(default_factory=list)


@router.post("/check/take")
def take_files(body: TakeBody, user: WebUser = Depends(current_user)) -> dict:
    """浏览器把几份文件放进核对框（已经交进暂存）：压缩包换成里面的一份份、各挂一个号（2026-11-24，同电脑版框里
    `from_files.expand_paths`），框里摆的就是服务器交回的这几个号。不是压缩包的原样交回。"""
    if len(body.entries) > MAX_SOURCES * 5:
        raise bad_request("一次交上来的文件太多了，没有核对。")
    return staging.expand_archives(user, body.entries)


# ── 文件名下面那一格：勾哪几张工作表 ──────────────────────────────────


@router.get("/check/sheets")
def sheets(src: str = Query(...), user: WebUser = Depends(current_user)) -> dict:
    """这一份工作簿有哪几张表（`sheet_pick.sheet_names`，只看文件头）；不是工作簿、只有一张回空列表（不摆那一格）。
    库里那一份只在名字像表格时才去取（PDF、图片不为这一格取件）。"""
    from bll.check import orchestrate as orc
    from bll.formats.sheet_pick import sheet_names
    from web.server.routers.preview import source_path

    kind, value = parse_source(src)
    if kind == "lib":
        from bll.ai.tools import name_of

        with open_conn() as conn:
            name = name_of(_file_row(conn, int(value))) or ""
        if not name.lower().endswith((".xls", ".xlsx", ".xlsm")):
            return {"names": []}
    path, _ident, _name = source_path(user, src)
    names = sheet_names(path)
    return {"names": names if len(names) > 1 else [], "all": orc.SHEETS_ALL, "some": orc.SHEETS_SOME}


# ── 库里那一次（按库里那一单核对） ──────────────────────────────────────


@router.get("/check/latest")
def latest(dismissed: bool = Query(False), user: WebUser = Depends(current_user)) -> dict:
    from bll.check import orchestrate as orc

    with open_conn() as conn:
        got = orc.latest_run(conn, show_dismissed=bool(dismissed))
    if not got.found:
        return {"found": False}
    view = orc.view_payload(got.rows, rules=got.rules, tallies=[], scope=got.scope, heading=got.heading)
    view.pop("rows")
    return {"found": True, "summary": got.summary, "tip": got.tip, "result": got.said, "view": view}


def _visible_finding_ids(conn, ids: list[int]) -> list[int]:
    """这几条发现里他看得见的（只看已确认的账号只看得见他看得见的单的核对，同 `latest_run`）。"""
    from bll.auth import limits

    if not ids:
        return []
    marks = ",".join("?" * len(ids))
    rows = conn.execute(
        f"SELECT f.id FROM check_findings f JOIN check_runs r ON r.id = f.check_run_id WHERE f.id IN ({marks})"
        + limits.order_id_clause("r.order_id"), [int(i) for i in ids]).fetchall()
    return [int(r["id"] if hasattr(r, "keys") else r[0]) for r in rows]


class DismissBody(BaseModel):
    ids: list[int] = Field(default_factory=list)
    restore: bool = False


@router.post("/check/dismiss", dependencies=WRITABLE)
def dismiss(body: DismissBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.check import orchestrate as orc
    from bll.check.dismiss import dismiss_findings, restore_findings

    ids = [int(i) for i in body.ids or []]
    if not ids:
        return {"result": orc.NO_IDS}
    with open_conn() as conn:
        ids = _visible_finding_ids(conn, ids)
        said = (restore_findings if body.restore else dismiss_findings)(conn, ids)
    return {"result": said}


# ── 双击跳原件 ───────────────────────────────────────────────────────────


class LocateBody(BaseModel):
    run: str = ""
    index: int = -1
    finding_id: int | None = None


def _plan_json(plan, src: str, name: str) -> dict:
    return {"ok": bool(plan.ok), "said": plan.said, "kind": plan.kind, "src": src, "name": name,
            "file_id": plan.file_id, "page": plan.page, "sheet": plan.sheet_name,
            "row": plan.row_no if plan.depth == "row" else None, "highlight": plan.highlight,
            # 两框图纸逐处比对那一条带的位置（2026-12-14）：在 `page` 那一页（图片就是那一张）上直接点亮的几块 [x, y, 宽, 高]
            "rects": [[float(v) for v in r] for r in (plan.rects or [])]}


@router.post("/check/locate")
def locate(body: LocateBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """双击一条发现 → 打开什么、停在哪。按框核对的那一条当场算（出处就是那一趟读过的文件，不碰库）；
    库里那一单的发现要查页码、取件，在任务里跑（同电脑版 `_locate_in_background`）。"""
    from bll.check import orchestrate as orc
    from bll.check.locate import plan_for

    cfg = orc.report_cfg()
    if body.finding_id is None:
        memo = _recall(user.key, body.run)
        if memo is None:
            return {"ok": False, "said": RUN_GONE}
        rows = memo["rows"]
        if not 0 <= int(body.index) < len(rows):
            return {"ok": False, "said": orc.HEADER_LINE}
        plan = plan_for(dict(rows[int(body.index)]), None, cfg=cfg)
        if not plan.ok:
            return _plain({"ok": False, "said": plan.said}, _swaps(memo["path_map"]))
        info = next((v for p, v in memo["path_map"].items() if _same(p, plan.path)), None)
        if info is None:
            return {"ok": False, "said": orc.NO_FILE_TO_OPEN}
        return _plain(_plan_json(plan, info["src"], info["name"]), _swaps(memo["path_map"]))

    fid = int(body.finding_id)
    with open_conn() as conn:
        if not _visible_finding_ids(conn, [fid]):
            raise not_found("这一条发现已经不在了。")
        row = conn.execute("SELECT id, file_id, severity, rule_id, where_text, message, expected, actual"
                           " FROM check_findings WHERE id = ?", (fid,)).fetchone()
    row = dict(row)

    def work(job):
        from bll.ai.tools import name_of
        from bll.store import db

        conn = db.connect()
        try:
            def progress(sent, total, *_a):
                job.progress(done=int(sent), total=int(total or 0), label="", verb=FETCH_VERB)

            plan = plan_for(row, conn, cfg=cfg, progress=progress)
            if not plan.ok or plan.file_id is None:
                return {"ok": False, "said": plan.said or orc.NO_FILE_TO_OPEN}
            frow = conn.execute("SELECT * FROM files WHERE id = ?", (int(plan.file_id),)).fetchone()
            name = name_of(dict(frow)) if frow is not None else ""
        finally:
            conn.close()
        out = _plan_json(plan, f"lib-{int(plan.file_id)}", name)
        # 服务器上取回来的那条路径不上屏（plan.said 里写的是名字；保险起见再换一遍）
        return _plain(out, [(str(plan.path), name), (str(plan.path).replace("\\", "/"), name)])

    state = request.app.state.brain
    return {"job_id": state.jobs.submit(user.key, "check_locate", work).id}


# ── 从这一单的文件里选（含云端） ────────────────────────────────────────


@router.get("/check/order_files")
def order_files(order_id: int = Query(...), user: WebUser = Depends(current_user)) -> dict:
    from bll.check import orchestrate as orc
    from bll.store.customer_overview import CHECK_PICKER_SKIPS
    from bll.store.order_file_choices import choice_label, list_order_files

    with open_conn() as conn:
        ctx = _context_of(_visible_order(conn, int(order_id)))
    rows, why = list_order_files(int(order_id), skip_kinds=CHECK_PICKER_SKIPS)
    if why:
        return {"rows": [], "result": why, "who": ctx["who"]}
    if not rows:
        return {"rows": [], "result": orc.order_files_none(ctx["who"]), "who": ctx["who"]}
    return {"who": ctx["who"], "head": orc.order_files_head(ctx["who"], len(rows)),
            "rows": [{"id": int(r["id"]), "name": str(r.get("name") or ""), "label": choice_label(r)} for r in rows]}


# ── 导入文件到这一单 / 重跑 ────────────────────────────────────────────


class ImportBody(BaseModel):
    tokens: list[str] = Field(default_factory=list)
    order_id: int


@router.post("/check/import", dependencies=[Depends(require_feature("check.import")), *WRITABLE])
def import_files(body: ImportBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「导入文件到这一单…」：与资源页同一条导入路，导完说汇总；收到了单据就交回要重跑的那一单（落到的那一单）。"""
    from web.server.routers.resources_write import _reporter, _settle_staged

    paths = staging.take(user, body.tokens)
    with open_conn() as conn:
        row = _visible_order(conn, int(body.order_id))
    oid = int(body.order_id)
    customer = str(row.get("customer") or "").strip()

    def work(job):
        from bll.check import orchestrate as orc
        from bll.sources import importer
        from bll.store import db

        conn = db.connect()
        try:
            results, said, parsed_any = importer.import_paths(
                conn, [str(p) for p in paths], customer=customer, order_id=oid, progress=_reporter(job, IMPORT_VERB))
            _settle_staged(conn, paths)
        finally:
            conn.close()
        if parsed_any:
            return {"result": said, "rerun": orc.rerun_target(oid, results)}
        if results:
            said = f"{said}{orc.ONLY_REGISTERED}".strip()
        return {"result": said, "rerun": None}

    state = request.app.state.brain
    return {"job_id": state.jobs.submit(user.key, "check_import", work, heavy=True).id}


class RerunBody(BaseModel):
    order_id: int


@router.post("/check/rerun")
def rerun(body: RerunBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    from bll.check import orchestrate as orc

    with open_conn() as conn:
        _visible_order(conn, int(body.order_id))
    oid = int(body.order_id)

    def work(_job):
        run_id, said = orc.run_check_now(oid)
        return {"run_id": run_id, "result": said}

    state = request.app.state.brain
    return {"job_id": state.jobs.submit(user.key, "check_rerun", work, heavy=True).id}
