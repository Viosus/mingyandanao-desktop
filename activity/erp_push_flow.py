"""「录进 ERP」那一串在界面上的走法（2026-11-18，`bll/erp_api`；代码地图 31 号）：整理页「转出来的文件」右键、
资源页「已制合同」右键共用这一份——两处只管把手上那份单据收成待录入单（`draft`），交给 `ErpPushFlow.start`。

一步一步：
1. `start(order_id, draft)`：没有当前单、本厂资料没 ERP 地址、这台电脑没存 ERP 账号都不起，说原因；否则后台开 ERP 会话、
   `order_push.make_plan`（读产品 / 客户 / 项目 / 销售合同、逐格对上）；
2. `_open`：弹 `ui/widgets/erp_push_dialog.ErpPushDialog` 给人看、挑；取消 = 什么都不写；
3. `go(plan)`：点了「录进 ERP」——存待录入单（录到一半记下的 ERP 单号照留）→ 后台 `push_for_order`（要新建的销售合同先建好审好、
   订单、明细、挂合同、回读、写回 JX、审到「审核到」那一级）→ 一句结果；
4. 审核前 ERP 提醒了几句：`_ask_approve` 问「照样审核 JX…？」，点了 `approve_go` 才审。

后台活一律 `upload_tasks.run_task`（测试里 `SYNC` 同步跑）；页面上 `_exec_dialogs` 为 False（离屏）时窗建好不 exec，
用例拿 `last_dialog` / `last_approve` 去看、自己调 `go` / `approve_go`。ERP 会话由这一串开、用完关（取消也关）。
"""

from __future__ import annotations

from bll import errtext


class ErpPushFlow:
    """`page`：发起的页面（进度圈、模态窗的父件、`_exec_dialogs` 都看它）；`say`：结果写到哪儿（提示条的 setText）。"""

    def __init__(self, page, say) -> None:
        self.page = page
        self.say = say
        self.last_dialog = None
        self.last_approve = None
        self._pending = None
        self._approve_args = None

    # ---- 1 ----
    def start(self, order_id, draft: dict) -> None:
        from urllib.parse import urlsplit

        from bll.erp_api import account as erp_account
        from bll.erp_api import order_push
        from bll.erp_api import session as erp_session
        from bll.erp_web import configured_url

        if order_id is None:
            self.say("没有当前单，没有录进 ERP。")
            return
        try:
            host = urlsplit(erp_session.origin_of(configured_url())).hostname or ""
        except erp_session.ErpError as exc:
            self.say(exc.said)
            return
        if not erp_account.saved(host):
            self.say("这台电脑上还没有存 ERP 账号，没有录进 ERP。")
            return
        from activity import upload_tasks

        self.say("正在读 ERP 的产品、客户和销售合同")

        def job(conn, _report):
            # 这一单已经录进 ERP（待录入单记着 done）或已经有订单号（= ERP 里已经有这一单）：读 ERP 之前就停，
            # 不让人挑完一整窗才在存待录入单那一步被拦下（2026-11-19；`erp_entry.save` 那道闸照旧在）
            if conn is not None:
                from bll import erp_entry
                from bll.store.order_ops import order_no_of
                from bll.widgets import erp_text

                saved = erp_entry.load(conn, order_id) or {}
                if saved.get("status") == "done":
                    return None, erp_text.already_pushed(str(saved.get("order_no") or "")), False
                has_no = order_no_of(conn, order_id)
                if has_no:
                    return None, erp_text.has_order_no(has_no), False
            try:
                session = erp_session.open_session()
            except erp_session.ErpError as exc:
                return None, f"没有录进 ERP：{exc.said}", False
            try:
                plan = order_push.make_plan(session, draft, conn=conn)
            except erp_session.ErpError as exc:
                session.close()
                return None, f"没有录进 ERP：{exc.said}", False
            return (session, plan), "", True

        def done(payload, said, ok):
            if not ok or not payload:
                self.say(said or "没有读到 ERP。")
                return
            self.say("")
            self._open(order_id, draft, *payload)

        upload_tasks.run_task(self.page, job, label="正在读 ERP", on_done=done, transfer=False, ask_on_quit=False)

    # ---- 2 ----
    def _conn(self):
        from bll.store import db

        try:
            return db.connect()
        except OSError:
            return None

    def _open(self, order_id, draft, session, plan) -> None:
        from ui.widgets.erp_push_dialog import ErpPushDialog

        dlg = ErpPushDialog(plan, session=session, conn_factory=self._conn, parent=self.page.dialog_parent())
        self.last_dialog = dlg
        self._pending = (order_id, draft, session)
        if not getattr(self.page, "_exec_dialogs", True):     # 离屏：窗建好留给用例，用例自己调 `go`
            return
        if int(dlg.exec()) != 1:
            self._pending = None
            session.close()
            self.say("没有录进 ERP。")
            return
        self.go(dlg.plan())

    # ---- 3 ----
    def go(self, plan) -> None:
        from bll import erp_entry
        from bll.erp_api import order_push
        from bll.erp_api.session import ErpError

        pending, self._pending = self._pending, None
        if not pending:
            return
        order_id, draft, session = pending
        conn = self._conn()
        if conn is None:
            session.close()
            self.say("没有录进 ERP：打不开数据库。")
            return
        try:
            erp_entry.save(conn, order_id, draft)
        except (ValueError, OSError) as exc:
            session.close()
            self.say(f"没有录进 ERP：{errtext.said(exc)}")
            return
        finally:
            conn.close()
        from activity import upload_tasks

        self.say("正在录进 ERP")

        def job(conn, report):
            try:
                result, said = order_push.push_for_order(conn, order_id, session, plan,
                                                         progress=lambda text: report(0, -1, text))
                return result, said, True
            except ErpError as exc:
                return {}, f"没有录进 ERP：{exc.said}", False
            finally:
                session.close()

        def done(result, said, _ok):
            self.say(said)
            notify = getattr(self.page, "notify_stage_changed", None)
            if callable(notify):
                notify()
            approval = result.get("approval") if isinstance(result, dict) else None
            if approval and approval.get("warnings"):
                self._ask_approve(result["djno"], approval["warnings"], plan.settings, plan.approve_until,
                                  routes=result.get("routes"), order_id=order_id)

        upload_tasks.run_task(self.page, job, label="正在录进 ERP", on_done=done, transfer=False)

    # ---- 4 ----
    def _ask_approve(self, djno: str, warnings: list, settings: dict, until: str, *, routes=None, order_id=None) -> None:
        from bll.widgets import erp_text
        from ui.widgets.confirm_dialog import ConfirmDialog

        dlg = ConfirmDialog(self.page.dialog_parent(), erp_text.PUSH_TITLE, erp_text.approve_body(djno, warnings),
                            confirm_text=erp_text.APPROVE_ANYWAY)
        self.last_approve = dlg
        self._approve_args = (djno, settings, until, routes or {}, order_id)
        if not getattr(self.page, "_exec_dialogs", True):
            return
        if int(dlg.exec()) != 1:
            self._approve_args = None
            return
        self.approve_go()

    def approve_go(self) -> None:
        from bll.erp_api import order_push
        from bll.erp_api import session as erp_session

        args, self._approve_args = self._approve_args, None
        if not args:
            return
        djno, settings, until, routes, order_id = (tuple(args) + (None,))[:5]
        from activity import upload_tasks

        def job(conn, report):
            from bll import erp_entry

            try:
                with erp_session.open_session() as session:
                    got = order_push.approve_only(session, djno, settings, until=until, accept_warnings=True,
                                                  progress=lambda text: report(0, -1, text), routes=routes)
            except erp_session.ErpError as exc:
                return {}, f"没有审核：{exc.said}", False
            if got.get("tasks") and order_id is not None and conn is not None:
                erp_entry.note_tasks(conn, order_id, got["tasks"])     # ERP 生成的任务单号（JX….1…）记进这一单
            return got, f"{djno}：{got.get('said') or ''}", bool(got.get("done"))

        upload_tasks.run_task(self.page, job, label="正在审核", on_done=lambda _r, said, _ok: self.say(said),
                              transfer=False)
