"""车间草稿本：界面与接口调的那一层（2026-12-02）。

电脑版的车间页、网页版服务端的接口、手机桥都只调这里——「这个人现在能看到什么、点了这一下成没成、说哪一句」只此一份。
判据在 `access.py`，存取在 `store.py` / `marks.py`，这里把它们串起来并给出那一句结果（`text.py`）。

- `me`：他在车间里是谁（顺手自登记进车间名单）、车间用不用得了、轮询多久一次、笔有哪几档。
- `list_sheets` / `open_sheet` / `page_path`：列表、打开一张、取一张页图（页图要在这张单他看得见的那一版清单里）。
- `release` / `withdraw` / `finish` / `reopen` / `move` / `set_only`：排单的人做的事，闸在 `access.need_planner`。
- 标注的读写直接用 `marks.append` / `marks.since`（它们自己过权限）。

所有函数永不把库的异常原样抛给界面：表没建、库断了时交回的是 `store.ShopUnavailable` 里那一句。纯 bll、零 Qt。
"""

from __future__ import annotations

from bll.shop import access, ink, manifest as mf, marks, model, pages, store, text
from bll.shop import config as shop_config

#: 列表上的三段
SEG_DRAFT = "draft"
SEG_RELEASED = "released"
SEG_DONE = "done"
SEGMENTS = (SEG_DRAFT, SEG_RELEASED, SEG_DONE)
SEGMENT_ZH = {SEG_DRAFT: "待下发", SEG_RELEASED: "已下发", SEG_DONE: "完工"}


def segment_of(sheet) -> str:
    """一张任务单摆在哪一段：ERP 里撤了的留在它撤之前那一段（已下发过的留在「已下发」里标红）。"""
    state = sheet.state if sheet.state != model.GONE else (sheet.prev_state or model.DRAFT)
    if state == model.DONE:
        return SEG_DONE
    if state == model.RELEASED:
        return SEG_RELEASED
    return SEG_DRAFT


def me(conn, ident=None, *, hello: bool = True) -> dict:
    """他在车间里是谁。表没建 / 库断了：`{"enabled": False, "ready": False, "why": 那一句}`。"""
    conf = shop_config.settings()
    try:
        v = access.viewer(conn, ident, hello=hello)
    except store.ShopUnavailable as exc:
        return {"enabled": False, "ready": False, "why": str(exc)}
    out = v.to_dict()
    out.update(ready=True, poll_s=conf["marks"]["poll_s"], max_points=conf["marks"]["max_points"],
               max_batch=conf["marks"]["max_batch"], pen_widths=list(ink.PEN_WIDTHS),
               planner_layer=shop_config.planner_layer(conf))
    return out


def _summary(v, sheet, conf=None) -> dict:
    out = sheet.summary()
    out["segment"] = segment_of(sheet)
    out["writable"] = access.layers(v, sheet, conf)
    return out


def list_sheets(conn, v, *, segment: str = "") -> list:
    """他看得见的任务单（一行一个 dict，照先后）。排单的人按段筛；工人恒只有已下发的。"""
    conf = shop_config.settings()
    sheets = access.visible_sheets(conn, v)
    if v.planner and segment in SEGMENTS:
        sheets = [s for s in sheets if segment_of(s) == segment]
    return [_summary(v, s, conf) for s in sheets]


def open_sheet(conn, v, sheet_id) -> dict | None:
    """打开一张任务单：这一版的清单（照这个人能看的裁过）、有哪几层、他能写哪几层、现在的状态。
    没有这张单、或它现在不给他看：None（接口回 404，不说有没有）。"""
    conf = shop_config.settings()
    sheet = store.get_sheet(conn, sheet_id)
    if sheet is None or not access.can_view(v, sheet):
        return None
    manifest = mf.for_viewer(store.manifest_of(conn, sheet.id), planner=v.planner)
    return {"sheet": _summary(v, sheet, conf), "manifest": manifest, "layers": access.all_layers(sheet, conf),
            "writable": access.layers(v, sheet, conf), "head": marks.head_of(sheet)}


def follow(conn, v, sheet_id, after: int = 0) -> dict | None:
    """打开着一张单时每隔几秒问一次：它现在的状态，外加序号大于 `after` 的标注。
    分到过他的单被撤回 / 走完流程 / ERP 里撤了：只给状态、不给标注（客户端据此把它标红、停笔）。没分到他：None。"""
    sheet = store.get_sheet(conn, sheet_id)
    if sheet is None or not access.can_follow(v, sheet):
        return None
    head = marks.head_of(sheet)
    if not access.can_view(v, sheet):
        return {"head": head, "marks": [], "next": int(after or 0), "more": False}
    got, nxt, more = marks.since(conn, sheet.id, after)
    if not more:
        # 序号会留空档（重发的、已经勾过的那几条预留了没用上）：这一次答全了，就把游标抬到这张单现在的序号——
        # 不抬的话客户端手上的游标永远追不上，网页版那边「没变化就不连库」的近路回回走不到。安全：预留序号与存标注
        # 在同一笔事务里，上面的 head 又读在标注之前，序号不超过它的标注都在这一批里了。只给状态的那一种（上面那一支）不抬。
        nxt = max(int(nxt), int(head["mark_seq"]))
    return {"head": head, "marks": got, "next": nxt, "more": more}


def page_path(conn, v, sheet_id, sha: str) -> tuple:
    """这张单的一张页图在本机的路径（没有就从云上取回来）。页图要在他看得见的这一版清单里，不然当没有。
    交回 (路径 | None, 那一句)。"""
    sheet = store.get_sheet(conn, sheet_id)
    if sheet is None or not access.can_view(v, sheet):
        return None, text.NO_SHEET
    if str(sha) not in mf.shas(store.manifest_of(conn, sheet.id), planner=v.planner):
        return None, pages.NOT_HERE
    return pages.fetch(str(sha))


# ---------------------------------------------------------------- 排单的人做的事

def _reach(conn, sheet) -> int:
    """这张单下发之后有几个车间账号看得到（没停用的工人里：指定了只给谁就数名单，否则数工序对得上的）。"""
    members = [m for m in store.crew(conn) if m.active and m.role == store.ROLE_WORKER]
    if sheet.only:
        return len([m for m in members if m.username in sheet.only])
    flow = set(sheet.flow)
    return len([m for m in members if flow & set(m.steps)])


def _planner_sheet(conn, v, sheet_id):
    why = access.need_planner(v)
    if why:
        return None, why
    sheet = store.get_sheet(conn, sheet_id)
    if sheet is None:
        return None, text.NO_SHEET
    return sheet, ""


def release(conn, v, sheet_id) -> tuple:
    """下发：待下发 / 撤回的单变成已下发，工人那里按工序出现。还没有排好的页、ERP 里撤了的不许下发。"""
    try:
        sheet, why = _planner_sheet(conn, v, sheet_id)
        if sheet is None:
            return False, why
        if sheet.state == model.RELEASED:
            return True, text.RELEASED_SAME.format(task_no=sheet.task_no)
        if sheet.state == model.GONE:
            return False, text.RELEASE_GONE.format(task_no=sheet.task_no)
        if sheet.cur_rev <= 0:
            return False, text.RELEASE_NO_PAGES.format(task_no=sheet.task_no)
        if not store.set_state(conn, sheet, model.RELEASED, by=v.username):
            return False, text.RACE
        return True, text.RELEASED_OK.format(task_no=sheet.task_no, people=_reach(conn, sheet))
    except store.ShopUnavailable as exc:
        return False, str(exc)


def withdraw(conn, v, sheet_id) -> tuple:
    """撤回：已下发的单从工人那里收回来（勾与手写都留着）。"""
    try:
        sheet, why = _planner_sheet(conn, v, sheet_id)
        if sheet is None:
            return False, why
        if sheet.state != model.RELEASED:
            return True, text.WITHDRAWN_SAME.format(task_no=sheet.task_no)
        ticks = sum(int(n) for n in (sheet.progress.get("ticks") or {}).values())
        if not store.set_state(conn, sheet, model.WITHDRAWN, by=v.username):
            return False, text.RACE
        return True, text.WITHDRAWN_OK.format(task_no=sheet.task_no, ticks=ticks)
    except store.ShopUnavailable as exc:
        return False, str(exc)


def finish(conn, v, sheet_id) -> tuple:
    """排单的人手工标完工（ERP 读不出流程进度时的退路；读得出时由同步自动转）。"""
    try:
        sheet, why = _planner_sheet(conn, v, sheet_id)
        if sheet is None:
            return False, why
        if sheet.state != model.DONE:
            before = sheet.state
            if not store.set_state(conn, sheet, model.DONE, by=v.username):
                return False, text.RACE
            store.touch(conn, sheet.id, extra={"done_by": model.DONE_BY_PLANNER, "done_from": before, "keep_open": False})
        return True, text.DONE_OK.format(task_no=sheet.task_no)
    except store.ShopUnavailable as exc:
        return False, str(exc)


def reopen(conn, v, sheet_id) -> tuple:
    """完工的单退回已下发。它是照 ERP 转的完工时记一笔 `keep_open`：ERP 还说走完了，同步也不再把它转回完工。"""
    try:
        sheet, why = _planner_sheet(conn, v, sheet_id)
        if sheet is None:
            return False, why
        if sheet.state == model.DONE:
            by_erp = sheet.extra.get("done_by") == model.DONE_BY_ERP
            if not store.set_state(conn, sheet, model.RELEASED, by=v.username):
                return False, text.RACE
            store.touch(conn, sheet.id, extra={"done_by": "", "done_from": "", "keep_open": by_erp})
        return True, text.REOPENED_OK.format(task_no=sheet.task_no)
    except store.ShopUnavailable as exc:
        return False, str(exc)


def move(conn, v, sheet_id, delta: int) -> tuple:
    """调先后：在它那一段里往前（-1）或往后（+1）挪一位。只改这一行的 sort_no（取两边的中间值）。"""
    try:
        sheet, why = _planner_sheet(conn, v, sheet_id)
        if sheet is None:
            return False, why
        peers = [s for s in store.list_sheets(conn) if segment_of(s) == segment_of(sheet)]
        ids = [s.id for s in peers]
        at = ids.index(sheet.id)
        to = min(max(at + (1 if delta > 0 else -1), 0), len(peers) - 1)
        if to != at:
            if to < at:
                before = peers[to - 1].sort_no if to > 0 else peers[to].sort_no - 2.0
                sort_no = (before + peers[to].sort_no) / 2.0
            else:
                after = peers[to + 1].sort_no if to + 1 < len(peers) else peers[to].sort_no + 2.0
                sort_no = (peers[to].sort_no + after) / 2.0
            store.set_sort(conn, sheet.id, sort_no)
        return True, text.MOVED_OK.format(task_no=sheet.task_no, pos=to + 1)
    except store.ShopUnavailable as exc:
        return False, str(exc)


# ---------------------------------------------------------------- 车间名单（2026-12-09）
# 车间页「车间名单」窗与侧栏「权限管理」的「车间」那一段同一份：读、合、存都在这里，判据照旧在 `access.set_member`。

def _get(m, key: str, default=None):
    return m.get(key, default) if isinstance(m, dict) else getattr(m, key, default)


def crew_rows(crew, people=()) -> list[dict]:
    """车间名单摆出来的那几行：名单里的人照账号排，后面接 `people` 里名单上还没有的本公司账号。

    `crew`：`store.crew(conn)` 那一份（`Member` 或同样几格的 dict）；`people`：权限管理交来的本公司账号，一人一个 dict
    （username、name、admin、post——岗位那一格的字）。一行：username、name、role、steps、active、listed（名单里有没有这一行：
    没有的没改就不存）、admin（管理员恒是排单的人，排单那一格不给改）、post。"""
    by_user = {}
    for p in people or ():
        user = str(_get(p, "username", "") or "").strip()
        if user:
            by_user[user] = p
    rows, seen = [], set()
    for m in crew or ():
        user = str(_get(m, "username", "") or "").strip()
        if not user or user in seen:
            continue
        seen.add(user)
        p = by_user.get(user) or {}
        role = str(_get(m, "role", store.ROLE_WORKER) or store.ROLE_WORKER)
        rows.append({"username": user, "name": str(_get(m, "name", "") or "") or str(_get(p, "name", "") or ""),
                     "role": role if role in store.ROLES else store.ROLE_WORKER,
                     "steps": [str(s) for s in (_get(m, "steps", ()) or ()) if str(s)],
                     "active": bool(_get(m, "active", True)), "listed": True,
                     "admin": bool(_get(p, "admin", False)), "post": str(_get(p, "post", "") or "")})
    for user, p in by_user.items():
        if user in seen:
            continue
        rows.append({"username": user, "name": str(_get(p, "name", "") or ""), "role": store.ROLE_WORKER,
                     "steps": [], "active": True, "listed": False,
                     "admin": bool(_get(p, "admin", False)), "post": str(_get(p, "post", "") or "")})
    return rows


def crew_board(conn, people=()) -> dict:
    """车间名单那一份：`{"rows": crew_rows(...), "steps": 能挑的工序}`。表没建、库断了抛 `store.ShopUnavailable`。"""
    return {"rows": crew_rows(store.crew(conn), people), "steps": store.known_steps(conn)}


def crew_note(rows) -> str:
    """读回来几个人（数据）：几个账号、几个在名单里、几个排单的人（管理员算排单的人）。"""
    rows = list(rows or ())
    listed = sum(1 for r in rows if r.get("listed"))
    planners = sum(1 for r in rows if r.get("admin") or (r.get("listed") and r.get("role") == store.ROLE_PLANNER))
    return text.CREW_NOTE.format(n=len(rows), listed=listed, planners=planners)


def save_crew(conn, changes, ident=None) -> dict:
    """存车间名单里改过的那几个人：`changes` 一人一个 dict（username，外加改过的 name / role / steps / active，没改的是 None）。
    交回 `{"lines": 一人一句, "saved": 存成了的账号}`。权限照 `access.set_member`（谁是排单的人只有管理员能改）。永不抛。"""
    changes = [c for c in (changes or ()) if isinstance(c, dict) and str(c.get("username") or "").strip()]
    if not changes:
        return {"lines": [text.CREW_SAME], "saved": []}
    from bll.errtext import said

    try:
        v = access.viewer(conn, ident)
    except store.ShopUnavailable as exc:
        return {"lines": [said(exc)], "saved": []}
    if not v.ok:
        return {"lines": [v.why], "saved": []}
    lines, saved = [], []
    try:
        known = store.known_steps(conn)
        for c in changes:
            steps = c.get("steps")
            ok, line = access.set_member(conn, v, str(c["username"]).strip(), name=c.get("name"), role=c.get("role"),
                                         steps=steps, active=c.get("active"),
                                         known_steps=known if steps is not None else None)
            lines.append(str(line or ""))
            if ok:
                saved.append(str(c["username"]).strip())
    except store.ShopUnavailable as exc:
        lines.append(said(exc))
    return {"lines": lines, "saved": saved}


def set_only(conn, v, sheet_id, usernames) -> tuple:
    """这张单只给某几个账号看（空 = 回到按工序分）。只认车间名单里有的账号。"""
    try:
        sheet, why = _planner_sheet(conn, v, sheet_id)
        if sheet is None:
            return False, why
        crew = {m.username: m for m in store.crew(conn)}
        names = []
        for user in usernames or ():
            user = str(user).strip()
            if not user:
                continue
            if user not in crew:
                return False, text.CREW_NO_USER
            names.append(user)
        store.set_only(conn, sheet.id, names)
        if not names:
            return True, text.ONLY_CLEARED.format(task_no=sheet.task_no)
        said = "、".join(crew[u].name or u for u in sorted(set(names)))
        return True, text.ONLY_OK.format(task_no=sheet.task_no, people=said)
    except store.ShopUnavailable as exc:
        return False, str(exc)
