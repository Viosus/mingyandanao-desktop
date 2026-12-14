"""对话里明言AI 做出来的那份文件「存进文件夹」（2026-12-03）。

由来：用户报「使用了明言大脑自带的 AI 规则维护功能，却没能把改好的文件真正上传进文件夹」。查实是设计上的缺口：
「优化转换规则 / 总结规则」里明言AI 照新规则重转出来的那一份按设计只落本机缓存（`bll/rules/trial.out_dir`，不登记、不上云、
不挂单）；对话里「给你做好的文件」那张卡片只有「打开」与右键「另存为」；明言AI 能把文件归到某一单的工具（`assign_to_order`）
要库里的编号，试转那一份没有编号——人看到了改好的合同，却没有任何办法把它放进云文件夹。用户拍板：卡片上加「存进文件夹」，
点了弹三项「存进本单 / 存进已有文件夹 / 新建文件夹」，同整理页右栏那一颗（名单 `format_text.products_folder_menu`）。

判据一样都不另写，全是整理页那一套：存走 `bll/formats/to_folder.put_all_into_folder`（挑单 / 建单那道闸、登记上云、
在别的文件夹里的不挪，都在它里面）。这一份文件：
- **库里有编号的**（转格式那几条出口登记成 `converted` 的）当「框里的库里文件」交（`to_folder.BoxFile`）：没挂单的归到这一单，
  在别的文件夹里的不挪、点名；
- **没有编号的**（试转出来的那一份、依据表）当「转出来的文件」交（`to_folder.Made`，单据类型 `converted`，同整理页转出来的合同）：
  登记、上云、挂到这一单。

页面只管弹菜单与两扇窗、在后台跑、把那一句结果交回去（`say`）。挑单那一扇与新建那一扇同整理页（`OrderPickerDialog` /
`NewOrderDialog`）；页面的 `_exec_dialogs` 关着（离屏用例）时两扇都当取消。

一次放几份（`save_files`，2026-12-13 用户：「一次性放入的文件不管有多少个都要提供新建文件夹然后放入的快捷功能」）：对话里一次放进来的
那一批下面「新建文件夹放入」走它，一批只挑 / 建一次单、一起放进去；`save_file` 是只放一份的那一种。`on_saved(成没成)` 在每条收尾的路上
都调一次（取消、列不出、放没成也调），页面靠它放开那颗键。
"""

from __future__ import annotations

from pathlib import Path

from bll.widgets import format_text as ft

#: 没有编号的那一份按什么单据类型登记（同整理页转出来的合同 / 订单：交付阶段数的是 export，转出来的不算交付）
MADE_KIND = "converted"


def build_menu(page, act):
    """「存进文件夹」那三项：存进本单（当前单；没有当前单时灰着，不说为什么）/ 存进已有文件夹 / 新建文件夹。
    岗位用不了「存进本单」（`format.save_material`，同整理页）、不能新建的人那一项不摆。点了交给 `act(键)`。"""
    from PySide6.QtWidgets import QMenu

    from bll.auth import features
    from bll.formats.to_folder import can_new_folder

    menu = QMenu(page.dialog_parent())
    for key, label in ft.products_folder_menu(can_save=features.allowed("format.save_material"),
                                              can_new=can_new_folder()):
        action = menu.addAction(label)
        action.triggered.connect(lambda _=False, k=key: act(k))
        if key == "order":
            action.setEnabled(page.order_context().get("order_id") is not None)
    return menu


def save_file(page, how: str, *, path: str, name: str, file_id: int | None, say) -> str:
    """把这一份存进文件夹。`how`：order（当前单）/ existing（挑一单）/ new（新建一单）。`say(一句话)` 收结果。
    回当场能说的那一句（后台跑着时是「正在…」）。"""
    return save_files(page, how, [{"path": path, "name": name, "file_id": file_id}], say=say)


def save_files(page, how: str, items: list, *, say, on_saved=None) -> str:
    """把这几份一起存进同一个文件夹（只挑 / 建一次单）。`items` 每份 {path, name, file_id}（有编号的按编号归，没有的照本机那份登记）。
    `on_saved(成没成)`：每条收尾的路上调一次。回当场能说的那一句。"""
    items = [dict(it) for it in (items or ()) if isinstance(it, dict) and (it.get("path") or it.get("file_id") is not None)]

    def tell(text: str, ok: bool = False) -> str:
        if on_saved is not None:
            on_saved(ok)
        return _tell(say, text)

    if not items:
        return tell(ft.SAVE_NOTHING)

    def store(*, order_id: int | None = None, new_order: dict | None = None) -> str:
        return _store(page, items, order_id=order_id, new_order=new_order, say=say, on_saved=on_saved)

    if how == "order":
        oid = page.order_context().get("order_id")
        if oid is None:
            return tell(f"{ft.NO_CURRENT.rstrip('。')}，没有存进文件夹。")
        return store(order_id=int(oid))
    return _pick(page, how, store, tell)


def _tell(say, text: str) -> str:
    say(text)
    return text


def _pick(page, how: str, store, tell) -> str:
    """先在后台列订单文件夹与客户名册，回来弹挑单（existing）或新建（new）那一扇，定了交给 `store`；
    列不出、取消交给 `tell(一句话)`（它连着 `on_saved(False)`）。"""
    from activity import upload_tasks

    def job(conn, _report):
        from bll.formats.to_folder import can_new_folder
        from bll.store import customer_overview, order_ops

        orders = order_ops.orders_for_selector(conn, []) if how != "new" else []
        customers = list(customer_overview.customer_choices(conn)) if how == "new" else []
        return {"orders": orders, "customers": customers, "can_new": can_new_folder()}, "", True

    outcome: list = []

    def on_done(payload, said, ok):
        if not ok or not isinstance(payload, dict):
            outcome.append(tell(ft.to_folder_list_failed(str(said or "").strip() or ft.SAVE_CANCELLED)))
            return
        if how == "new":
            fields = _ask_new_folder(page, list(payload.get("customers") or ())) if payload.get("can_new") else None
            outcome.append(store(new_order=fields) if fields is not None else tell(ft.SAVE_CANCELLED))
            return
        oid = _ask_folder(page, list(payload.get("orders") or ()))
        outcome.append(store(order_id=oid) if oid is not None else tell(ft.SAVE_CANCELLED))

    upload_tasks.run_task(page, job, label="正在列订单文件夹", on_done=on_done, transfer=False, ask_on_quit=False)
    return outcome[0] if outcome else ""


def _ask_folder(page, orders: list) -> int | None:
    """挑一单（当前单先高亮）；取消、离屏用例回 None。"""
    if not getattr(page, "_exec_dialogs", True):
        return None
    from ui.widgets.order_picker_dialog import OrderPickerDialog

    current = page.order_context().get("order_id")
    try:
        current = int(current) if current is not None else None
    except (TypeError, ValueError):
        current = None
    dlg = OrderPickerDialog(orders, page.dialog_parent(), title=ft.TO_FOLDER_TITLE,
                            confirm_text=ft.TO_FOLDER_CONFIRM, current_id=current)
    try:
        if not dlg.exec():
            return None
        try:
            return int((dlg.chosen() or {})["id"])
        except (KeyError, TypeError, ValueError):
            return None
    finally:
        dlg.deleteLater()


def _ask_new_folder(page, customers: list) -> dict | None:
    """新建一单的那几格（同整理页、资源页「新建订单」那一扇）；取消、离屏用例回 None。"""
    if not getattr(page, "_exec_dialogs", True):
        return None
    from ui.widgets.new_order_dialog import NewOrderDialog

    dlg = NewOrderDialog(page.dialog_parent(), title=ft.NEW_FOLDER_TITLE, confirm_text=ft.NEW_FOLDER_CREATE,
                         customers=customers)
    try:
        return dlg.values() if dlg.exec() else None
    finally:
        dlg.deleteLater()


def _store(page, items: list, *, order_id: int | None, new_order: dict | None, say, on_saved=None) -> str:
    """后台存（`to_folder.put_all_into_folder`），跑完把那一句交给 `say`；存成了通知首页、资源页、角标重算。"""
    from activity import upload_tasks

    def job(conn, report):
        from bll.formats import to_folder

        files, made = [], []
        for it in items:
            path = str(it.get("path") or "")
            shown = str(it.get("name") or "") or Path(path).name
            if it.get("file_id") is not None:
                files.append(to_folder.BoxFile(path=path, name=shown, file_id=int(it["file_id"])))
            else:
                made.append(to_folder.Made(path=path, doc_kind=MADE_KIND, name=shown))
        fn = to_folder.put_all_into_folder              # 调用那一刻才取，用例 monkeypatch 得进来
        got = fn(conn, files, made, order_id=order_id, new_order=new_order, progress=report)
        return got, got.said, bool(got.ok)

    outcome: list = []

    def on_done(got, said, ok):
        outcome.append(_tell(say, str(said or "") or ft.SAVE_CANCELLED))
        if on_saved is not None:
            on_saved(bool(ok))
        if ok:
            try:
                page.notify_stage_changed()           # 库里多了文件（也可能多了一单）
            except RuntimeError:
                pass                                  # 页面已经没了（关主窗口时）

    upload_tasks.run_task(page, job, label=ft.SAVE_VERB, on_done=on_done)
    if outcome:                                       # 当场跑完了（SYNC）
        return outcome[0]
    return _tell(say, ft.save_started(len(items)))
