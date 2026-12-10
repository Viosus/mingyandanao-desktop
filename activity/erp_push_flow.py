"""「录进 ERP」那一串在界面上的走法（2026-11-18，`bll/erp_api`；代码地图 31 号）：资源页「已制合同」右键、文件夹那一行的
「录进 ERP」、明言AI 共用这一份——入口只管把这一单「已制合同」里那份合同读成待录入单（`draft`），连同它的文件编号交给
`ErpPushFlow.start`。

**只录已制合同里的合同**（2026-11-20 用户：「改成已制合同里面放了最终合同以后才能录入erp就行了」）：`final_id` 不是这一单
已制合同里的一份就不录（`bll/erp_entry.final_problem`）——读 ERP 之前问一次、真录之前再问一次（窗开着的时候合同可能被移出去了）。
整理页转出来的那一份、审单详情里的合同草稿、存着的待录入单都不再直接录。

一步一步：
0. 扫描件读出来的那一份（`draft["scanned"]`，2026-11-21）先弹「核对明细」（`ui/widgets/erp_scan_review_dialog`）：编号、尺寸、
   数量、单价、附加计费、抬头能改，每一行勾「核对过」才往下走（用户拍板「窗里能改、逐行勾核对」）；
1. `start(order_id, draft, final_id=)`：没有当前单、本厂资料没 ERP 地址、这台电脑没存 ERP 账号都不起，说原因；后台先核
   已制合同、这一单录过没有、有没有订单号，再开 ERP 会话、`order_push.make_plan`（读产品 / 客户 / 项目 / 销售合同、逐格对上）；
2. `_open`：弹 `ui/widgets/erp_push_dialog.ErpPushDialog` 给人看、挑；取消 = 什么都不写；
3. `go(plan)`：点了「录进 ERP」——再核一遍已制合同 → 存待录入单（录到一半记下的 ERP 单号照留）→ 后台 `push_for_order`
   （要新建的销售合同先建好审好、订单、明细、挂合同、回读、写回 JX、审到「审核到」那一级）→ 一句结果；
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
        self.last_review = None
        self._pending = None
        self._approve_args = None
        self._review_args = None

    # ---- 0：扫描件先逐行核对（2026-11-21）----
    def start(self, order_id, draft: dict, *, final_id=None) -> None:
        """`final_id`：读出这份待录入单的那份已制合同的文件编号（不是这一单已制合同里的一份就不录）。

        扫描件读出来的那一份（`draft["scanned"]`，`bll/erp_api/from_contract`）先弹「核对明细」：数是视觉模型认的，
        人改、逐行勾「核对过」之后才读 ERP（用户拍板「窗里能改、逐行勾核对」，同 2026-08-27 那条）。取消 = 什么都不录。
        离屏（`_exec_dialogs` 为 False）时窗建好留给用例（`last_review`），用例自己调 `review_go`。"""
        from bll.erp_api import scan_review

        if scan_review.needs_review(draft) and not draft.get("reviewed"):
            why = self._precheck(order_id)
            if why:
                self.say(why)
                return
            from ui.widgets.erp_scan_review_dialog import ErpScanReviewDialog

            dlg = ErpScanReviewDialog(draft, parent=self.page.dialog_parent())
            self.last_review = dlg
            self._review_args = (order_id, final_id)
            if not getattr(self.page, "_exec_dialogs", True):
                return
            try:
                if int(dlg.exec()) != 1 or dlg.result_draft() is None:
                    self._review_args = None
                    self.say(scan_review.CANCELLED)
                    return
                self.review_go(dlg.result_draft())
            finally:
                dlg.deleteLater()
            return
        self._read_erp(order_id, draft, final_id=final_id)

    def review_go(self, draft: dict) -> None:
        """「核对明细」点了「确定」：拿改好的那一份接着读 ERP。"""
        args, self._review_args = self._review_args, None
        if not args or not isinstance(draft, dict):
            return
        order_id, final_id = args
        self._read_erp(order_id, draft, final_id=final_id)

    # ---- 1 ----
    def _precheck(self, order_id) -> str:
        """读 ERP 之前就能判的那几样（不连网、不连库）：没有当前单、本厂资料没 ERP 地址、这台电脑没存 ERP 账号。能录回空串。
        扫描件先过这一道再弹「核对明细」：不然人逐行核完了才听说这台电脑录不了。"""
        from urllib.parse import urlsplit

        from bll.erp_api import account as erp_account
        from bll.erp_api import session as erp_session
        from bll.erp_web import configured_url

        if order_id is None:
            return "没有当前单，没有录进 ERP。"
        try:
            host = urlsplit(erp_session.origin_of(configured_url())).hostname or ""
        except erp_session.ErpError as exc:
            return exc.said
        if not erp_account.saved(host):
            return "这台电脑上还没有存 ERP 账号，没有录进 ERP。"
        return ""

    def _read_erp(self, order_id, draft: dict, *, final_id=None) -> None:
        from bll.erp_api import order_push
        from bll.erp_api import session as erp_session

        why = self._precheck(order_id)
        if why:
            self.say(why)
            return
        from activity import upload_tasks

        self.say("正在读 ERP 的产品、客户和销售合同")

        def job(conn, _report):
            # 这一单已经录进 ERP（待录入单记着 done）或已经有订单号（= ERP 里已经有这一单）：读 ERP 之前就停，
            # 不让人挑完一整窗才在存待录入单那一步被拦下（2026-11-19；`erp_entry.save` 那道闸照旧在）；
            # 要录的那一份不是这一单「已制合同」里的也停（2026-11-20）
            from bll import erp_entry
            from bll.store.order_ops import order_no_of
            from bll.widgets import erp_text

            saved = erp_entry.load(conn, order_id) or {}
            pending = erp_entry.approval_pending(saved)
            if pending:
                # 录进去了、审核没走完（ERP 拦了、有提醒没点「照样审核」、出错）：问要不要接着审（2026-12-04 复核）
                return {"approve": pending}, "", True
            if saved.get("status") == "done":
                parts = [str(p.get("djno") or "") for p in (saved.get("erp") or {}).get("parts") or []
                         if isinstance(p, dict) and p.get("djno")]
                return None, erp_text.already_pushed("、".join(parts) or str(saved.get("order_no") or "")), False
            has_no = order_no_of(conn, order_id)
            if has_no:
                return None, erp_text.has_order_no(has_no), False
            problem = erp_entry.final_problem(conn, order_id, final_id)
            if problem:
                return None, problem, False
            try:
                session = erp_session.open_session()
            except erp_session.ErpError as exc:
                return None, f"没有录进 ERP：{exc.said}", False
            # 合同上没写的业务员、交货日期、送货地址、包装、提货方式、联系人电话用这一单的审单详情补（2026-12-02 用户：
            # 「已经在审单详情里写过的业务员姓名根本没有自动写上」），ERP 客户编号用本机客户资料补
            from bll.erp_api import from_contract

            filled = from_contract.enrich(conn, order_id, draft)
            try:
                # 上一次在窗里改过加工要求、表头几格，没录完（存着的待录入单记着）：合同没换就接着用上次那一份
                plan = order_push.make_plan(session, order_push.carry_requirements(filled, saved), conn=conn)
            except erp_session.ErpError as exc:
                session.close()
                return None, f"没有录进 ERP：{exc.said}", False
            plan.resume_djno = "、".join(order_push.resume_numbers(saved.get("erp_state")))
            return (session, plan), "", True

        def done(payload, said, ok):
            if not ok or not payload:
                self.say(said or "没有读到 ERP。")
                return
            self.say("")
            if isinstance(payload, dict) and payload.get("approve"):
                self._ask_resume_approve(order_id, payload["approve"])
                return
            self._open(order_id, draft, *payload, final_id=final_id)

        upload_tasks.run_task(self.page, job, label="正在读 ERP", on_done=done, transfer=False, ask_on_quit=False)

    # ---- 2 ----
    def _conn(self):
        from bll.store import db

        try:
            return db.connect()
        except OSError:
            return None

    def _open(self, order_id, draft, session, plan, *, final_id=None) -> None:
        from ui.widgets.erp_push_dialog import ErpPushDialog

        dlg = ErpPushDialog(plan, session=session, conn_factory=self._conn, parent=self.page.dialog_parent())
        dlg._exec_layer_dialog = getattr(self.page, "_exec_dialogs", True)       # 「新建产品」那一窗同这一页的口径
        self.last_dialog = dlg
        self._pending = (order_id, draft, session, final_id)
        if not getattr(self.page, "_exec_dialogs", True):     # 离屏：窗建好留给用例，用例自己调 `go`
            return
        try:
            if int(dlg.exec()) != 1:
                self._pending = None
                session.close()
                self.say("没有录进 ERP。")
                return
            self.go(dlg.plan())
        finally:
            # 窗挂在页面底下：不删的话每录一次就多一扇藏着的窗（连同 ERP 客户、产品两份补全清单）留到程序退出
            dlg.deleteLater()

    # ---- 3 ----
    @staticmethod
    def _half_entered(conn, order_id) -> str:
        """没录成的那一下之后，ERP 里是不是已经留着没录完的单：是就回单号（表头建好之后的那几步才算；只取了号、表头建没建上
        说不准的不算；分几单录的几张都说，`order_push.half_entered`）。读不出回空串。"""
        from bll import erp_entry
        from bll.erp_api import order_push

        try:
            state = (erp_entry.load(conn, order_id) or {}).get("erp_state") or {}
        except Exception:  # noqa: BLE001 - 这一句只是多说一个事实，读不出就不说
            return ""
        return "、".join(order_push.half_entered(state))

    def go(self, plan) -> None:
        from bll import erp_entry
        from bll.erp_api import order_push
        from bll.erp_api.session import ErpError
        from bll.widgets import erp_text

        pending, self._pending = self._pending, None
        if not pending:
            return
        order_id, draft, session, final_id = pending
        conn = self._conn()
        if conn is None:
            session.close()
            self.say("没有录进 ERP：打不开数据库。")
            return
        try:
            # 窗开着的时候那份合同可能被移出了已制合同（别的电脑上、或人在资源页右键「移出」）：录之前再核一遍
            problem = erp_entry.final_problem(conn, order_id, final_id)
            if problem:
                session.close()
                self.say(problem)
                return
            # 存的是窗里那一份（人改过的加工要求连同合同上原来那几行一起存：没录完再开窗接着用，2026-11-23）
            erp_entry.save(conn, order_id, getattr(plan, "draft", None) or draft)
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
                return {}, erp_text.push_failed(exc.said, self._half_entered(conn, order_id)), False
            finally:
                session.close()

        def done(result, said, _ok):
            self.say(said)
            notify = getattr(self.page, "notify_stage_changed", None)
            if callable(notify):
                notify()
            approval = result.get("approval") if isinstance(result, dict) else None
            if approval and approval.get("warnings"):
                self._ask_approve(approval.get("waiting") or [result["djno"]], approval["warnings"], plan.settings,
                                  plan.approve_until, routes=result.get("routes"), order_id=order_id)

        upload_tasks.run_task(self.page, job, label="正在录进 ERP", on_done=done, transfer=False)

    # ---- 4 ----
    def _ask_resume_approve(self, order_id, erp: dict) -> None:
        """录进去了、审核没走完的那一单：问「接着审核？」，点了照上一次记下的审到哪一级、逐片要加的工序接着审
        （有提醒照旧再问「照样审核」）。"""
        from bll.erp_api.settings import order_settings
        from bll.widgets import erp_text
        from ui.widgets.confirm_dialog import ConfirmDialog

        djnos = [str(n) for n in erp.get("pending") or [] if n] or [str(erp.get("djno") or "")]
        settings = order_settings()
        until = str(erp.get("approve_until") or settings.get("approve_until") or "T")
        dlg = ConfirmDialog(self.page.dialog_parent(), erp_text.PUSH_TITLE,
                            erp_text.resume_approve_question("、".join(djnos)), confirm_text=erp_text.APPROVE_RESUME)
        self.last_approve = dlg
        self._approve_args = (djnos, settings, until, dict(erp.get("routes") or {}), order_id, False)
        if not getattr(self.page, "_exec_dialogs", True):
            return
        if int(dlg.exec()) != 1:
            self._approve_args = None
            return
        self.approve_go()

    def _ask_approve(self, djnos, warnings: list, settings: dict, until: str, *, routes=None, order_id=None) -> None:
        """有提醒没审的那几张（`djnos`，分几单录的可能几张）问一次「照样审核」，点了几张一起照样审。"""
        from bll.widgets import erp_text
        from ui.widgets.confirm_dialog import ConfirmDialog

        djnos = [djnos] if isinstance(djnos, str) else [str(n) for n in djnos or [] if n]
        dlg = ConfirmDialog(self.page.dialog_parent(), erp_text.PUSH_TITLE,
                            erp_text.approve_body("、".join(djnos), warnings), confirm_text=erp_text.APPROVE_ANYWAY)
        self.last_approve = dlg
        self._approve_args = (djnos, settings, until, routes or {}, order_id, True)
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
        djnos, settings, until, routes, order_id, accept = (tuple(args) + (None, True))[:6]
        djnos = [djnos] if isinstance(djnos, str) else list(djnos or [])
        from activity import upload_tasks

        def job(conn, report):
            # 审到了没有记进这一单（没审完下次再问「接着审核」）、ERP 生成的任务单号（JX….1…）也记上：`approve_entry` 做
            try:
                with erp_session.open_session() as session:
                    got = order_push.approve_entry(conn if order_id is not None else None, order_id, session, settings,
                                                   djnos=djnos, until=until, routes=routes, accept_warnings=bool(accept),
                                                   progress=lambda text: report(0, -1, text))
            except erp_session.ErpError as exc:
                return {}, f"没有审核：{exc.said}", False
            said = got.get("said") or ""
            return got, said if len(djnos) > 1 else f"{djnos[0] if djnos else ''}：{said}", bool(got.get("done"))

        def done(got, said, _ok):
            self.say(said)
            if isinstance(got, dict) and got.get("warnings") and not accept:
                self._ask_approve(got.get("waiting") or djnos, got["warnings"], settings, until, routes=routes,
                                  order_id=order_id)

        upload_tasks.run_task(self.page, job, label="正在审核", on_done=done, transfer=False)
