"""车间草稿本：排单的人手工定图纸对应（2026-12-02）。

自动对图只在「行上的图号一字不差、全订单只对上一张」时才直接给工人；别的要排单的人来定（`match.py` 的判定表）。
他能做的五件事都存在这一单的 `form_drafts(shop-pin:<订单号>)`（`store.load_pins` / `save_pins`，零 DDL），
任务单出新版、重新自动对图之后它们照样在：

- **指定到行**（`set_row`）：这一行用哪几页图；
- **指定到整张任务单**（`set_sheet`）：这张任务单另挂哪几页图（不属于哪一行）；
- **核过**（`set_checked`）：等点过的那几页（一号多图、按编号对上的、PDF 上找到的）里，哪几页给工人；
- **这张没有图**（`set_none`）：这张任务单一页图都不挂，压过自动对上的；
- **这一单的图纸全给每张任务单**（`set_all`）。

改完要重新对图、把变了的任务单出新版——那一步读图、出页、传云，在后台线程里做（`sync.rematch_order`，
电脑版由 `activity/shop_board.ShopBoard.rematch` 排队）；这里只改那份记录并说一句。

`choices` 列出这一单文件夹里能挑的全部图纸页（要读图纸索引，放后台线程）。闸只有一道：排单的人（`access.need_planner`）。
纯 bll、零 Qt。
"""

from __future__ import annotations

from bll.shop import access, model, store, text


def _clean_keys(keys) -> list:
    out: list = []
    for key in keys or ():
        key = str(key or "").strip()
        if key and key not in out:
            out.append(key)
    return out


def _edit(conn, v, order_no: str, change) -> tuple:
    """读出这一单的记录 → `change(pins)` 就地改 → 变了才存。交回 (成没成, 那一句)。"""
    why = access.need_planner(v)
    if why:
        return False, why
    order_no = model.clean_no(order_no)
    if not order_no:
        return False, text.NO_SHEET
    try:
        pins = store.load_pins(conn, order_no)
        before = repr(sorted(pins.items()))
        change(pins)
        if repr(sorted(pins.items())) == before:
            return True, text.PINS_SAME.format(order_no=order_no)
        store.save_pins(conn, order_no, pins)
    except store.ShopUnavailable as exc:
        return False, str(exc)
    return True, text.PINS_KEPT.format(order_no=order_no)


def _put(section: dict, task_no: str, value) -> None:
    """按任务单号存一格；空的就把那一格拿掉（不留空壳）。"""
    task_no = model.clean_no(task_no)
    for old in [k for k in section if model.clean_no(k) == task_no]:
        del section[old]
    if value:
        section[task_no] = value


def set_row(conn, v, order_no: str, task_no: str, row_key: str, page_keys) -> tuple:
    """这一行用哪几页图（空 = 不再指定，回到自动对上的）。"""
    keys = _clean_keys(page_keys)

    def change(pins: dict) -> None:
        rows = pins["rows"]
        no = model.clean_no(task_no)
        mine = dict(next((val for k, val in rows.items() if model.clean_no(k) == no and isinstance(val, dict)), {}))
        if keys:
            mine[str(row_key)] = keys
        else:
            mine.pop(str(row_key), None)
        _put(rows, task_no, mine)

    return _edit(conn, v, order_no, change)


def set_sheet(conn, v, order_no: str, task_no: str, page_keys) -> tuple:
    """这张任务单另挂哪几页图（空 = 不挂）。"""
    keys = _clean_keys(page_keys)
    return _edit(conn, v, order_no, lambda pins: _put(pins["sheets"], task_no, keys))


def set_checked(conn, v, order_no: str, task_no: str, page_keys) -> tuple:
    """这张任务单上等点过的图纸页里，哪几页核过了（给工人）。整份换。"""
    keys = _clean_keys(page_keys)
    return _edit(conn, v, order_no, lambda pins: _put(pins["checked"], task_no, keys))


def set_none(conn, v, order_no: str, task_no: str, on: bool) -> tuple:
    """这张任务单没有图（压过自动对上的与「全给每张任务单」）；`on=False` 撤掉这个标记。"""
    no = model.clean_no(task_no)

    def change(pins: dict) -> None:
        kept = [t for t in pins["none"] if model.clean_no(t) != no]
        pins["none"] = kept + [no] if on else kept

    return _edit(conn, v, order_no, change)


def set_all(conn, v, order_no: str, on: bool) -> tuple:
    """这一单的图纸全给每张任务单。"""

    def change(pins: dict) -> None:
        pins["all"] = bool(on)

    return _edit(conn, v, order_no, change)


def choices(conn, v, order_no: str, *, should_stop=None, progress=None) -> dict:
    """这一单文件夹里能挑的全部图纸页，给「指定图纸」那扇窗摆：

    `{"ok", "said", "pages": [{"key", "file_id", "file", "page", "title", "unused"}], "notes": [...], "pins": 现在的记录}`。
    `unused` = 现在没有哪张任务单用到它（图纸在文件夹里、一行都没对上，多半要人来指定）。要读图纸索引：放后台线程调。"""
    from bll.shop import match, sync

    why = access.need_planner(v)
    if why:
        return {"ok": False, "said": why, "pages": [], "notes": [], "pins": {}}
    order_no = model.clean_no(order_no)
    try:
        out = sync.OrderSync(order_no=order_no)
        run = sync._Run(conn, should_stop=should_stop, progress=progress)  # noqa: SLF001 - 同一个包里共用那一轮的取件与索引
        tasks = []
        for sheet in store.list_sheets(conn, order_no=order_no):
            if sheet.state == model.GONE or not sheet.cur_rev:
                continue
            src = store.manifest_of(conn, sheet.id).get("src")
            if isinstance(src, dict):
                tasks.append(model.ShopTask.from_dict(src))
        head = tasks[0] if tasks else model.ShopTask()
        indexes, borrowed = sync._project_drawings(run, out, sync._order_id(conn, order_no),  # noqa: SLF001
                                                   customer=head.customer, project=head.project)
        pins = store.load_pins(conn, order_no)
        matches = (match.match_order(tasks, list(indexes.values()), pins, conf=run.conf, borrowed=borrowed)
                   if tasks else {})
        unused = {index.page_key(page.page_no) for index, page in match.unused_pages(list(indexes.values()), matches)}
    except sync.Stopped:
        return {"ok": False, "said": text.SYNC_STOPPED.format(order_no=order_no), "pages": [], "notes": [], "pins": {}}
    except store.ShopUnavailable as exc:
        return {"ok": False, "said": str(exc), "pages": [], "notes": [], "pins": {}}
    pages = []
    for fid in sorted(indexes, key=lambda f: (f in borrowed, f)):     # 本单的在前
        index = indexes[fid]
        for page in index.pages:
            key = index.page_key(page.page_no)
            name = (text.FROM_ORDER.format(name=index.name, order_no=borrowed[fid]) if fid in borrowed
                    else index.name)
            pages.append({"key": key, "file_id": int(fid), "file": name, "page": int(page.page_no),
                          "title": str(page.title or ""), "unused": key in unused and fid not in borrowed})
    return {"ok": True, "said": "" if pages else text.PINS_NO_DRAWINGS.format(order_no=order_no), "pages": pages,
            "notes": list(out.notes), "pins": pins}
