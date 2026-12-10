"""知识库「公司知识」「行业通识」两个页签的文件夹、标签、原件与「整理分类」（2026-11-08 网页版），照电脑版
`activity/knowledge_classify_pane.py`（树、标签下拉、右键）+ `activity/kb_sort_dialog.py`（整理分类的审核窗）+ 编辑小窗「原件」那一排。

用户 2026-11-07：「现在知识库所有的知识都没有储存原来的格式，且所有知识都没有被分类，所以需要 oss 的一个新分区存储，
也需要一个用文件夹和 tag 分类的知识管理格式。」判据与写库全在 bll（电脑版同一份）：
- `bll/knowledge/classify.py`：两张可选表的唯一写入口——建 / 改名 / 删文件夹、放进文件夹、加 / 去标签、标签改名与从所有页去掉；
  权限（文件夹结构与改公司页要「维护知识库」，自己的个人页不要；外协、看不到知识库、岗位用不了那一段的一律不写）在它那一道；
- `bll/knowledge/originals.py`：「补上原件 / 换一份」（拷进知识库分区、登记、上传、挂上；换一份 = 另挂一行，旧行不动）；
- `bll/knowledge/sorting.py`：「整理分类」——模型只交建议、程序核、人勾了才放。
这里只做浏览器那一侧做不了的：
- 闸：整个 router `require_feature("kb")`；每个接口先 `_section`（只认 pages / industry；看不到这一段、岗位用不了的 403，
  同 `knowledge.require_tab`），每一个都挂 `WRITABLE`（外协人员只能看；整理分类的建议也算这一趟写的开头）；
- 页按编号认、**只认这个人在这一页签上看得见的那几条**（`knowledge_maintain._picked`：浏览器交来的编号不信）；
- 删文件夹、从所有页去掉一个标签：不带 `confirm` 先回那一问（`maintain.folder_delete_question` / `tag_drop_question`，
  只有问题与对象名）；不能动的人不问、直接说为什么没动；
- 补上原件：浏览器先把文件交进暂存拿号，这里起一件任务（`originals.attach_path`）；
- 整理分类：`sort/suggest` 是后台任务（问模型，几十秒；范围 = 选中的那几页，没选 = 这一页签「未分类」里的全部）；
  `sort/apply` 收浏览器勾了的那几条，**服务端整份重新核**（`sorting.apply`：闸、这一棵树、名字与层数、新文件夹的个数）。
界面上的字只许名字、数据、一句结果（铁律 12），不说 AI 怎么干的活（2026-10-15）。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from web.server.db import bad_request, not_found, open_conn
from web.server.deps import WRITABLE, WebUser, current_user
from web.server.features import require_feature

# 岗位用不了「知识库」这一页的人（2026-11-02）：整个 router 403；每一段再过 `require_tab`（含 `kb.<段>`）
router = APIRouter(dependencies=[Depends(require_feature("kb"))])

#: 「删除文件夹」那一问的确认键（窗题是动作的名字 `maintain.MENU_DEL_FOLDER`，同电脑版 `knowledge_classify_pane.delete_folder`）
ASK_DELETE_OK = "删除"
#: 「从所有页去掉」那一问的确认键（窗题 `maintain.MENU_REMOVE_TAG`，同电脑版 `knowledge_classify_pane.drop_tag`）
ASK_DROP_OK = "去掉"
#: 整理分类那件任务：任务器里按「这个前缀 + 哪一棵树」认（同一个人同一棵树上同时只跑一件；两棵树互不顶替）
SORT_KIND = "knowledge_sort"
#: 浏览器交来的路径最长多少个字（再长的不是一条正常的路径：最多 6 层、每层最多 60 个字，`classify.settings`）
_PATH_CHARS = 400


class FolderBody(BaseModel):
    tab: str = "pages"
    name: str = ""
    #: 建在哪一层下面：0 = 顶层
    parent_id: int = 0


class FolderIdBody(BaseModel):
    tab: str = "pages"
    id: int = 0
    #: 改名：新的名字
    name: str = ""
    #: 删除：带上才删（不带先回那一问）
    confirm: bool = False


class LabelsBody(BaseModel):
    tab: str = "pages"
    ids: list = []
    #: 放进哪个文件夹：编号，0 = 放回未分类；None = 不动文件夹
    folder_id: int | None = None
    add: list[str] = []
    remove: list[str] = []
    #: 整个换成这几个（给了就不看 add / remove）；None = 不整个换
    replace: list[str] | None = None


class TagBody(BaseModel):
    tab: str = "pages"
    tag: str = ""
    #: 改名：新的标签名
    new: str = ""
    #: 从所有页去掉：带上才去掉（不带先回那一问）
    confirm: bool = False


class OriginalBody(BaseModel):
    tab: str = "pages"
    #: 那一页的编号（列表上那一行的 id：`db:N`）
    id: str = ""
    #: 暂存号（浏览器先把文件交进暂存，`web/server/staging.py`）
    token: str = ""
    name: str = ""


class SortBody(BaseModel):
    tab: str = "pages"
    #: 选中的那几行；空 = 这一页签「未分类」里的全部
    ids: list = []


class SortItem(BaseModel):
    id: str = ""
    #: 文件夹：编号（0 = 未分类）/ 路径（「工艺 / 钢化」，新建的那种）/ 几层名字 / None（未分类）
    folder: Any = None
    tags: list[str] = []


class SortApplyBody(BaseModel):
    tab: str = "pages"
    items: list[SortItem] = []


def _section(tab: str) -> str:
    """这一页签就是这一棵树（`classify.SECTIONS`：pages / industry）。别的页签 400；看不到这一段的 403（`require_tab`）。"""
    if tab not in ("pages", "industry"):
        raise bad_request("认不得这一页。")
    from web.server.routers.knowledge import require_tab

    require_tab(tab)
    return tab


def _who() -> str:
    from bll.knowledge import maintain

    return maintain.who_label()


def _visible_rows(tab: str) -> list:
    """这一页签上（不筛）他看得见的每一条（公司共享的、他自己的个人页、文件里的页）。"""
    from web.server.routers.knowledge import rows_for

    return rows_for(tab)[0]


def _picked(tab: str, ids) -> list:
    """浏览器交来的那几条：按编号认、只认这一页签上他看得见的，认不出的丢掉；同一条交两次只算一次。"""
    by_id = {str(p.id): p for p in _visible_rows(tab)}
    out: list = []
    seen: set = set()
    for i in ids or []:
        key = str(i)
        if key in by_id and key not in seen:
            seen.add(key)
            out.append(by_id[key])
    return out


def _own_folder(conn, section: str, folder_id: int):
    """读两张表、核这个文件夹在这一棵树上：不在、在另一棵树上 404「这个文件夹已经不在了。」。表没建时交回那份 `Shelf`
    （`ok` 为假，后面的 bll 照说那一句）。"""
    from bll.knowledge import classify

    shelf = classify.load(conn)
    if shelf.ok:
        f = shelf.folders.get(int(folder_id or 0))
        if f is None or f.section != section:
            raise not_found(classify.GONE_SAID)
    return shelf


# ---------------------------------------------------------------- 文件夹

@router.post("/knowledge/folders", dependencies=WRITABLE)
def folder_add(body: FolderBody, user: WebUser = Depends(current_user)) -> dict:
    """「新建文件夹」（树上全部 / 未分类那一格、树上方那颗图标键）/「新建子文件夹」（文件夹那一格，`parent_id`）。"""
    from bll.knowledge import classify

    section = _section(body.tab)
    with open_conn() as conn:
        fid, said = classify.add_folder(conn, section, body.name, parent_id=max(0, int(body.parent_id or 0)),
                                        updated_by=_who())
    return {"result": said, "ok": fid is not None, "id": fid}


@router.post("/knowledge/folders/rename", dependencies=WRITABLE)
def folder_rename(body: FolderIdBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.knowledge import classify

    section = _section(body.tab)
    with open_conn() as conn:
        _own_folder(conn, section, body.id)
        ok, said = classify.rename_folder(conn, body.id, body.name, updated_by=_who())
    return {"result": said, "ok": bool(ok)}


@router.post("/knowledge/folders/delete", dependencies=WRITABLE)
def folder_delete(body: FolderIdBody, user: WebUser = Depends(current_user)) -> dict:
    """「删除文件夹」：连子文件夹一起删，里面的页挪到上一层（顶层的进未分类），页本身一个字不动。不带 `confirm` 先回那一问
    （「删除文件夹「工艺」？」）；动不了文件夹的人不问，直接说为什么没删（bll 那一道）。"""
    from bll.knowledge import classify, maintain

    section = _section(body.tab)
    with open_conn() as conn:
        shelf = _own_folder(conn, section, body.id)
        if shelf.ok and not body.confirm and classify.can_edit(section):
            return {"ask": maintain.folder_delete_question(shelf.path_text(body.id)), "title": maintain.MENU_DEL_FOLDER,
                    "ok_text": ASK_DELETE_OK}
        ok, said = classify.delete_folder(conn, body.id, updated_by=_who())
    return {"result": said, "ok": bool(ok)}


# ---------------------------------------------------------------- 放进文件夹、加 / 去标签

@router.post("/knowledge/labels", dependencies=WRITABLE)
def labels(body: LabelsBody, user: WebUser = Depends(current_user)) -> dict:
    """「放进文件夹」（右键、把行拖到树上某一格）与「加标签 / 去掉标签」：只改分类行，页本身一个字不动、不退回待确认。
    两样一起给就两样都做、两句接起来。"""
    from bll.knowledge import classify

    _section(body.tab)
    pages = _picked(body.tab, body.ids)
    if not pages:
        return {"result": classify.NOTHING_SAID, "ok": False}
    if (body.add and not any(str(t).strip() for t in body.add) and not body.remove and body.replace is None
            and body.folder_id is None):
        # 「加标签…」什么都没写就点了确定（同电脑版，2026-11-26）
        return {"result": classify.EMPTY_TAG_SAID, "ok": False}
    said: list = []
    ok = True
    who = _who()
    with open_conn() as conn:
        if body.folder_id is not None:
            done, told = classify.set_folder(conn, pages, int(body.folder_id), updated_by=who)
            said.append(told)
            ok = ok and bool(done)
        if body.replace is not None or body.add or body.remove:
            done, told = classify.change_tags(conn, pages, add=[str(t) for t in body.add],
                                              remove=[str(t) for t in body.remove],
                                              replace=None if body.replace is None else [str(t) for t in body.replace],
                                              updated_by=who)
            said.append(told)
            ok = ok and bool(done)
    if not said:
        return {"result": "没有改动。", "ok": False}
    return {"result": " ".join(s for s in said if s), "ok": ok}


@router.post("/knowledge/tags/rename", dependencies=WRITABLE)
def tag_rename(body: TagBody, user: WebUser = Depends(current_user)) -> dict:
    """标签下拉右键「改名」：这一页签上他看得见的页里带着这个标签的，改成新的名字（只动他改得动的，`classify.rename_tag`）。"""
    from bll.knowledge import classify

    _section(body.tab)
    rows = _visible_rows(body.tab)
    with open_conn() as conn:
        ok, said = classify.rename_tag(conn, rows, body.tag, body.new, updated_by=_who())
    return {"result": said, "ok": bool(ok)}


@router.post("/knowledge/tags/remove", dependencies=WRITABLE)
def tag_remove(body: TagBody, user: WebUser = Depends(current_user)) -> dict:
    """标签下拉右键「从所有页去掉」：不带 `confirm` 先回那一问（「从所有页去掉标签「中空」？」），问过才去掉。"""
    from bll.knowledge import classify, maintain

    _section(body.tab)
    tag = classify.norm_tag(body.tag)
    if tag and not body.confirm:
        return {"ask": maintain.tag_drop_question(tag), "title": maintain.MENU_REMOVE_TAG, "ok_text": ASK_DROP_OK}
    rows = _visible_rows(body.tab)
    with open_conn() as conn:
        ok, said = classify.remove_tag(conn, rows, body.tag, updated_by=_who())
    return {"result": said, "ok": bool(ok)}


# ---------------------------------------------------------------- 原件：补上 / 换一份

@router.post("/knowledge/original", dependencies=WRITABLE)
def original(body: OriginalBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """编辑小窗「补上原件 / 换一份」：浏览器先把文件交进暂存拿号；这里起一件任务 `originals.attach_path`（同一份内容已经有一行
    就用那一行；改已有的公司页要「维护知识库」，自己的个人页不要——bll 那一道）。做完交回 {result, ok}。"""
    from bll.knowledge import originals
    from web.server import staging

    _section(body.tab)
    pages = _picked(body.tab, [body.id])
    if not pages:
        raise not_found("这一页已经不在列表里了。")
    page = pages[0]
    if page.db_id is None:
        return {"job": "", "result": originals.NOT_DB_PAGE_SAID, "ok": False}
    path = staging.take(user, [body.token])[0]
    name = str(body.name or "").strip() or path.name
    who = _who()

    def work(_job) -> dict:
        from bll.store import db

        conn = db.connect()
        try:
            ok, said = originals.attach_path(conn, page, str(path), name=name, updated_by=who)
        finally:
            conn.close()
        return {"result": said, "ok": bool(ok)}

    return {"job": request.app.state.brain.jobs.submit(user.key, "knowledge_original", work).id}


# ---------------------------------------------------------------- 整理分类

def sort_kind(section: str) -> str:
    """整理分类那件任务在任务器里的名字：带上是哪一棵树（`knowledge_sort:pages` / `knowledge_sort:industry`）。"""
    return f"{SORT_KIND}:{section}"


def _suggestion_json(s) -> dict:
    """一页的建议交给审核窗的样子：编号、标题、现在在哪、建议放哪（已有的给编号，新建的给路径）、标签框预填什么、改没改。"""
    return {"id": str(getattr(s.page, "id", "") or ""), "title": s.title, "current_path": s.current_path,
            "current_tags": list(s.current_tags), "folder": list(s.folder), "folder_id": s.folder_id,
            "folder_text": s.folder_text, "new": bool(s.new), "tags": list(s.tags), "prefill": list(s.prefill),
            "changed": bool(s.changed)}


def _folder_choices(shelf, section: str, new_paths) -> list:
    """审核窗「文件夹」那一格的下拉：已有的（`id:编号`，含未分类）+ 这一次建议新建的（`new:路径`，名字后面带「（新建）」）。"""
    from bll.knowledge import classify, sorting

    out = [{"key": f"id:{int(fid)}", "label": path} for fid, path in shelf.choices(section)]
    for parts in new_paths or ():
        text = classify.PATH_SEP.join(parts)
        out.append({"key": f"new:{text}", "label": text + sorting.NEW_MARK})
    return out


@router.post("/knowledge/sort/suggest", dependencies=WRITABLE)
def sort_suggest(body: SortBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「整理分类」第一步（后台任务：问模型，几十秒）：范围 = 选中的那几页；没选 = 这一页签「未分类」里的全部（`sorting.scope_pages`，
    最多 `sort_max_pages` 页）。做完交回 {ok, result, items, folders, can_create}——`items` 只是建议，人勾了才放（`sort/apply`）。"""
    from bll.knowledge import classify, sorting

    section = _section(body.tab)
    rows = _visible_rows(body.tab)
    by_id = {str(p.id): p for p in rows}
    picked = [by_id[str(i)] for i in body.ids or [] if str(i) in by_id]
    if body.ids and not picked:
        return {"job": "", "ok": False, "result": classify.NOTHING_SAID}
    state = request.app.state.brain
    kind = sort_kind(section)
    for job in state.jobs.list(user.key):
        # 只认同一棵树上还在跑的那一件：另一个页签（比如另开的浏览器标签页里的「行业通识」）正在整理，不能拿它顶替——
        # 顶替了，审核窗按这一页签开、摆的却是另一棵树的建议，「应用选中」一条都对不上
        if job.kind == kind and job.state not in ("done", "error", "stopped"):
            return {"job": job.id}

    def work(job) -> dict:
        from bll.store import db

        conn = db.connect()
        try:
            shelf = classify.load(conn)
            if not shelf.ok:
                return {"ok": False, "result": shelf.said}
            pages, note = sorting.scope_pages(shelf, rows, section, selected=picked or None)
            if not pages:
                return {"ok": False, "result": sorting.NOTHING_SAID}
            got = sorting.suggest(conn, pages, section=section, shelf=shelf, should_stop=job.should_stop,
                                  progress=lambda done, total: job.progress(done=done, total=total))
        finally:
            conn.close()
        if not got.ok:
            return {"ok": False, "result": got.said, "stopped": bool(got.stopped)}
        said = " ".join(s for s in (note, got.said) if s)
        if not got.items:
            return {"ok": False, "result": said or sorting.NOTHING_SAID}
        return {"ok": True, "result": said, "items": [_suggestion_json(s) for s in got.items],
                "folders": _folder_choices(shelf, section, got.new_paths), "can_create": bool(got.can_create)}

    return {"job": state.jobs.submit(user.key, kind, work, heavy=True).id}


def _folder_value(raw):
    """审核窗交回来的那一格：编号（整数，0 = 未分类）/ 路径（字符串）/ 几层名字 / None。别的样子一律 400（服务端整份重新核：
    认不认得这个文件夹、名字与层数合不合规、新文件夹超没超数，由 `sorting.apply` 再判）。**只有整数算编号**（名字可能就是「2024」）。"""
    if raw is None:
        return None
    if isinstance(raw, bool):
        raise bad_request("认不得这个文件夹。")
    if isinstance(raw, int):
        if raw < 0:
            raise bad_request("认不得这个文件夹。")
        return raw
    if isinstance(raw, str):
        if len(raw) > _PATH_CHARS:
            raise bad_request("认不得这个文件夹。")
        return raw
    if isinstance(raw, list) and all(isinstance(x, str) for x in raw) and sum(len(x) for x in raw) <= _PATH_CHARS:
        return tuple(raw)
    raise bad_request("认不得这个文件夹。")


@router.post("/knowledge/sort/apply", dependencies=WRITABLE)
def sort_apply(body: SortApplyBody, user: WebUser = Depends(current_user)) -> dict:
    """「应用选中」：浏览器交回勾了的那几条（编号、文件夹、标签框里写的），**服务端整份重新核**——页只认这一页签上他看得见的、
    文件夹与标签交给 `sorting.apply`（闸、这一棵树、名字与层数、新文件夹的个数、没有「维护知识库」时带新文件夹的不放）。"""
    from bll.knowledge import classify, sorting

    section = _section(body.tab)
    cap = classify.settings()["sort_max_pages"]
    if len(body.items) > cap:
        raise bad_request(f"一次最多整理 {cap} 页。")
    by_id = {str(p.id): p for p in _visible_rows(body.tab)}
    choices: list = []
    seen: set = set()
    for item in body.items:
        page = by_id.get(str(item.id))
        if page is None or str(item.id) in seen:
            continue
        seen.add(str(item.id))
        choices.append((page, _folder_value(item.folder), [str(t) for t in item.tags]))
    if not choices:
        return {"result": classify.NOTHING_SAID, "ok": False}
    with open_conn() as conn:
        ok, said = sorting.apply(conn, choices, section=section, updated_by=_who())
    return {"result": said, "ok": bool(ok)}
