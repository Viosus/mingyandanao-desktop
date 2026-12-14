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

**一个文件夹几份已制合同各录一次**（2026-12-12 用户第 1 条：「一个订单文件夹可以对应几个 ERP 的订单号，文件夹里几份
已制合同各录一次 ERP，录出来的号都记在这个文件夹上」）：读、存、录、审、记账都按这一份已制合同（`final_id`）走
（`bll/erp_entry` 一份一行）。只拦这一份自己已经录过的（`erp_entry.pushed_said`）；文件夹上有认不出是哪一份录出来的号
（人手填的、老版本录的、那一份已移出已制合同——`erp_entry.unaccounted_numbers`）时读 ERP 之前问一句
「这一单已有订单号 …，照样把「…」录成一张新单？」，点「录成新单」（`numbered_go`）才往下走，取消什么都不录。
**入口在取回、读那份合同之前就先问**（复核：扫描件要问视觉模型、还要逐行核对明细，问在后头那些都白做）：资源页
`_erp_push_gate` 用 `ask_new_order`（点了入口接着取件读、`start(numbered_ok=True)` 不再问）；录完了审核没走完的那一份用
`resume_approval` 直接问「接着审核？」（接着审用不上那份合同）。`_read_erp` 里那一问照旧在，兜底。
录成了叫发起那一页的 `after_erp_push`（资源页重列：「已制合同」那几行录到哪儿、文件夹上的号都换成新的）。

**几份合成一张录、各录一张**（2026-12-14 用户：「已制合同里面只读取一份文件用于录入erp是不合理的，有时需要录入多份」，
拍板两样都要、挑几份时人定）：合成一张的那份待录入单带 `final_ids`（几份都在，第一份就是 `final_id`），读 ERP 之前、真录之前
都过 `erp_entry.plan_group`（几份都还在已制合同里；有一份在 ERP 里有单、这一次挑的又和那一张不一样的不录），存的时候连同这几份存
（`erp_entry.save(members=)`）。单份录的也过它：合进了别的一张的那一份不许单独录。各录一张由入口排好（`queue`）：正在录的那一份
录成了接着起下一份，没录成、取消就停在那儿（剩下的人再点）。

后台活一律 `upload_tasks.run_task`（测试里 `SYNC` 同步跑）；页面上 `_exec_dialogs` 为 False（离屏）时窗建好不 exec，
用例拿 `last_dialog` / `last_approve` / `last_numbered` 去看、自己调 `go` / `approve_go` / `numbered_go`。
ERP 会话由这一串开、用完关（取消也关）。
"""

from __future__ import annotations

from bll import errtext


class ErpPushFlow:
    """`page`：发起的页面（进度圈、模态窗的父件、`_exec_dialogs` 都看它）；`say`：结果写到哪儿（提示条的 setText）。"""

    def __init__(self, page, say) -> None:
        self.page = page
        self._sink = say
        #: 每一句结果也交给它们（2026-12-13 订单助手：录进 ERP 在后台没成、回到「录进 ERP？」那一题时，卡上要说为什么）
        self.listeners: list = []
        self.last_dialog = None
        self.last_approve = None
        self.last_review = None
        self.last_numbered = None
        self.last_ask = None            # 交给订单助手一项一项问的那一份（2026-12-13，`_hand_to_assist`）
        self._pending = None
        self._approve_args = None
        self._review_args = None
        self._numbered_args = None
        #: 各录一张（2026-12-14）：正在录的那一项（它的那几份编号；录成了才接着下一项）与排着的后几项 [(编号, 起录的那一下)]
        self._queue_head = None
        self._queue: list = []

    def say(self, text: str) -> None:
        """一句结果写到发起那一页的提示条上，也交给 `listeners`（谁听着谁接；听的那一头出错不拦这一串）。"""
        self._sink(text)
        for fn in list(self.listeners):
            try:
                fn(text)
            except Exception:  # noqa: BLE001 - 听的那一头的毛病不拦录 ERP
                import logging

                logging.getLogger(__name__).warning("录进 ERP 那一句没交给听的那一头", exc_info=True)

    # ---- 取件、读文件之前就能问的（2026-12-12 复核）----
    def ask_new_order(self, order_id, numbers, name: str, then) -> None:
        """入口在取回、读那份已制合同之前（扫描件要问视觉模型、还要逐行核对明细）就先问「录成新单？」：文件夹上有认不出是哪一份
        录出来的号时。点了「录成新单」叫 `then()`（入口接着取件、读，交给 `start(numbered_ok=True)`）；取消什么都不做。
        这台电脑录不了（没 ERP 地址、没存账号）先说原因、不问。`_read_erp` 那一问照旧在（兜底：问过之后别的电脑又填了号）。"""
        why = self._precheck(order_id)
        if why:
            self.say(why)
            return
        self._show_numbered(numbers, name, then)

    def resume_approval(self, order_id, final_id, pending: dict) -> None:
        """这一份录完了、审核没走完：入口直接问「接着审核？」——接着审用不上那份合同（不取件、不读、不弹核对明细）。"""
        why = self._precheck(order_id)
        if why:
            self.say(why)
            return
        self._ask_resume_approve(order_id, pending, file_id=final_id)

    # ---- 0：扫描件先逐行核对（2026-11-21）----
    def start(self, order_id, draft: dict, *, final_id=None, numbered_ok: bool = False) -> None:
        """`final_id`：读出这份待录入单的那份已制合同的文件编号（不是这一单已制合同里的一份就不录）。
        `numbered_ok`：入口已经问过「录成新单？」、人点了（`ask_new_order`），这一串不再问。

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
            self._review_args = (order_id, final_id, bool(numbered_ok))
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
        self._read_erp(order_id, draft, final_id=final_id, numbered_ok=numbered_ok)

    def review_go(self, draft: dict) -> None:
        """「核对明细」点了「确定」：拿改好的那一份接着读 ERP。"""
        args, self._review_args = self._review_args, None
        if not args or not isinstance(draft, dict):
            return
        order_id, final_id, numbered_ok = (tuple(args) + (False,))[:3]
        self._read_erp(order_id, draft, final_id=final_id, numbered_ok=numbered_ok)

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

    def _read_erp(self, order_id, draft: dict, *, final_id=None, numbered_ok: bool = False) -> None:
        from bll.erp_api import order_push
        from bll.erp_api import session as erp_session

        why = self._precheck(order_id)
        if why:
            self.say(why)
            return
        from activity import upload_tasks
        from bll.order_assist import erp_ask

        self.say("正在读 ERP 的产品、客户和销售合同")
        erp_ask.mark_reading(order_id, True)        # 订单助手卡上摆「正在读 ERP」（2026-12-13）

        box = {"cleared": ""}

        def job(conn, _report):
            # 这一份已制合同已经录进 ERP（它那一份待录入单记着 done）：读 ERP 之前就停，不让人挑完一整窗才在存待录入单
            # 那一步被拦下（2026-11-19；`erp_entry.save` 那道闸照旧在）；要录的那一份不是这一单「已制合同」里的也停
            # （2026-11-20）。2026-12-12 起一份已制合同一份：文件夹上已有别的已制合同录出来的号不拦；有认不出是哪一份
            # 录出来的号（人手填的…）先问一句，点了「录成新单」才往下（`numbered_ok`）
            from bll import erp_entry
            from bll.erp_api import gone

            saved = erp_entry.load(conn, order_id, file_id=final_id) or {}
            session = None
            # 这一份记着 ERP 里有单（录完的、录到一半的、审核没走完的）：先到 ERP 里核它还在不在（2026-12-13 用户：「在erp里删除了
            # 订单以后订单文件夹的订单号和录入状态都没刷新」）——ERP 里删掉了的，订单号与录入状态清掉，接着照新单录。
            # 核不成（连不上 ERP）不改，照记着的走（录完了的照旧不再录）
            if erp_entry.recorded_orders(saved):
                try:
                    session = erp_session.open_session()
                    box["cleared"] = gone.check_order(session, conn, order_id, file_id=final_id)
                except erp_session.ErpError:
                    import logging

                    logging.getLogger(__name__).warning("录进 ERP 之前核 ERP 里的单没成", exc_info=True)
                if box["cleared"]:
                    saved = erp_entry.load(conn, order_id, file_id=final_id) or {}

            def stop(payload, said, ok):
                """这一回到这儿：ERP 会话交给窗用的才留着，别的都关。"""
                if session is not None and not (ok and isinstance(payload, tuple)):
                    session.close()
                return payload, said, ok

            pending = erp_entry.approval_pending(saved)
            if pending:
                # 录进去了、审核没走完（ERP 拦了、有提醒没点「照样审核」、出错）：问要不要接着审（2026-12-04 复核）
                return stop({"approve": pending}, "", True)
            if saved.get("status") == "done":
                name = str(draft.get("source_file") or saved.get("source_file") or "")
                return stop(None, erp_entry.pushed_said(name, erp_entry.entry_numbers(saved)), False)
            # 几份合成一张录的那几份都还在已制合同里、没有一份另录出过单（2026-12-14）；单份录的：没合进别的一张
            _order, problem = erp_entry.plan_group(conn, order_id, _members(draft, final_id))
            if problem:
                return stop(None, problem, False)
            if not numbered_ok:
                left = erp_entry.unaccounted_numbers(conn, order_id)
                if left:
                    return stop({"ask_numbered": left}, "", True)
            if session is None:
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
                return stop(None, f"没有录进 ERP：{exc.said}", False)
            plan.resume_djno = "、".join(order_push.resume_numbers(saved.get("erp_state")))
            return (session, plan), "", True

        def done(payload, said, ok):
            erp_ask.mark_reading(order_id, False)
            cleared = box["cleared"]
            if cleared:
                # ERP 里删掉的单已经清掉：发起那一页重列（文件夹上的号、「已制合同」那一行录到哪儿），再说那一句
                after = getattr(self.page, "after_erp_push", None)
                if callable(after):
                    after()
            if not ok or not payload:
                self.say(f"{cleared}{said or '没有读到 ERP。'}")
                self._advance(final_id, False)          # 各录一张排着的：这一份没读成就不往下录
                return
            self.say(cleared)
            if isinstance(payload, dict) and payload.get("approve"):
                self._ask_resume_approve(order_id, payload["approve"], file_id=final_id)
                return
            if isinstance(payload, dict) and payload.get("ask_numbered"):
                self._ask_numbered(order_id, draft, final_id, payload["ask_numbered"])
                return
            self._open(order_id, draft, *payload, final_id=final_id, numbered_ok=numbered_ok)

        upload_tasks.run_task(self.page, job, label="正在读 ERP", on_done=done, transfer=False, ask_on_quit=False)

    def _ask_numbered(self, order_id, draft: dict, final_id, numbers) -> None:
        """文件夹上有认不出是哪一份已制合同录出来的号：问「照样把「…」录成一张新单？」（2026-12-12），点了才读 ERP。"""
        self._show_numbered(numbers, str((draft or {}).get("source_file") or ""),
                            lambda: self._read_erp(order_id, draft, final_id=final_id, numbered_ok=True))

    def _show_numbered(self, numbers, name: str, then) -> None:
        """「录成新单？」那一问：点了叫 `then()`，取消说一句、什么都不做。
        离屏（`_exec_dialogs` 为 False）时窗建好留给用例（`last_numbered`），用例自己调 `numbered_go`。"""
        from bll.widgets import erp_text
        from ui.widgets.confirm_dialog import ConfirmDialog

        nos = "、".join(str(n) for n in numbers or [] if str(n or "").strip())
        dlg = ConfirmDialog(self.page.dialog_parent(), erp_text.PUSH_TITLE,
                            erp_text.numbered_question(nos, str(name or "")),
                            confirm_text=erp_text.NUMBERED_OK)
        self.last_numbered = dlg
        self._numbered_args = then
        if not getattr(self.page, "_exec_dialogs", True):
            return
        if int(dlg.exec()) != 1:
            self._numbered_args = None
            self.say(erp_text.NOT_PICKED)
            return
        self.numbered_go()

    def numbered_go(self) -> None:
        """「录成新单」点了：照样往下走（读 ERP、弹「录进 ERP」那一窗；存待录入单时不再拦这几个认不出的号）。"""
        then, self._numbered_args = self._numbered_args, None
        if callable(then):
            then()

    # ---- 2 ----
    def _conn(self):
        from bll.store import db

        try:
            return db.connect()
        except OSError:
            return None

    def _hand_to_assist(self, order_id, draft, session, plan, *, final_id=None, numbered_ok: bool = False) -> bool:
        """读完 ERP：交给订单助手一项一项问（2026-12-13 用户：「有很多不清楚不明白的地方直接通过ai窗口问用户就行了」，拍板问完了
        卡上最后一题直接录、资源页那颗键也走这里）。发起那一页装了 `erp_ask_handler`（订单助手的控制器装的）、它收下了回真；
        没装、用不了（岗位、外协、订单助手关着、对话正忙）回假，照旧弹窗。"""
        handler = getattr(self.page, "erp_ask_handler", None)
        if not callable(handler):
            return False
        from bll.order_assist.erp_ask import ErpAsk

        ask = ErpAsk(order_id=int(order_id), draft=draft, session=session, plan=plan, final_id=final_id,
                     numbered_ok=bool(numbered_ok))
        try:
            taken = bool(handler(ask))
        except Exception:  # noqa: BLE001 - 交不出去就照旧弹窗
            import logging

            logging.getLogger(__name__).warning("录进 ERP 没交给订单助手", exc_info=True)
            taken = False
        if taken:
            self.last_ask = ask
        return taken

    def push_ask(self, ask) -> None:
        """订单助手最后一题点了「录进 ERP」：照这一份录（同窗里点「录进 ERP」那一下，`go`）。"""
        self._pending = (ask.order_id, ask.draft, ask.session, ask.final_id, bool(ask.numbered_ok))
        self.go(ask.plan)

    def open_ask(self, ask) -> None:
        """订单助手那一题点了「打开录进 ERP 窗」：拿这一份（人在卡上答过的都在）开窗，窗里点「录进 ERP」才录。"""
        self._open(ask.order_id, ask.draft, ask.session, ask.plan, final_id=ask.final_id,
                   numbered_ok=bool(ask.numbered_ok), window=True)

    def _open(self, order_id, draft, session, plan, *, final_id=None, numbered_ok: bool = False,
              window: bool = False) -> None:
        from ui.widgets.erp_push_dialog import ErpPushDialog

        if not window and self._hand_to_assist(order_id, draft, session, plan, final_id=final_id,
                                               numbered_ok=numbered_ok):
            return
        dlg = ErpPushDialog(plan, session=session, conn_factory=self._conn, parent=self.page.dialog_parent())
        dlg._exec_layer_dialog = getattr(self.page, "_exec_dialogs", True)       # 「新建产品」那一窗同这一页的口径
        self.last_dialog = dlg
        self._pending = (order_id, draft, session, final_id, bool(numbered_ok))
        if not getattr(self.page, "_exec_dialogs", True):     # 离屏：窗建好留给用例，用例自己调 `go`
            return
        try:
            if int(dlg.exec()) != 1:
                self._pending = None
                session.close()
                self.say("没有录进 ERP。")
                self._advance(final_id, False)
                return
            self.go(dlg.plan())
        finally:
            # 窗挂在页面底下：不删的话每录一次就多一扇藏着的窗（连同 ERP 客户、产品两份补全清单）留到程序退出
            dlg.deleteLater()

    # ---- 3 ----
    @staticmethod
    def _half_entered(conn, order_id, file_id=None) -> str:
        """没录成的那一下之后，ERP 里是不是已经留着没录完的单：是就回单号（表头建好之后的那几步才算；只取了号、表头建没建上
        说不准的不算；分几单录的几张都说，`order_push.half_entered`）。读不出回空串。`file_id`：哪一份已制合同的（2026-12-12）。"""
        from bll import erp_entry
        from bll.erp_api import order_push

        try:
            state = (erp_entry.load(conn, order_id, file_id=file_id) or {}).get("erp_state") or {}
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
        order_id, draft, session, final_id, numbered_ok = (tuple(pending) + (False,))[:5]
        conn = self._conn()
        if conn is None:
            session.close()
            self.say("没有录进 ERP：打不开数据库。")
            return
        try:
            # 窗开着的时候那份合同可能被移出了已制合同（别的电脑上、或人在资源页右键「移出」）：录之前再核一遍
            members = _members(draft, final_id)
            _order, problem = erp_entry.plan_group(conn, order_id, members)
            if problem:
                session.close()
                self.say(problem)
                self._advance(final_id, False)
                return
            # 存的是窗里那一份（人改过的加工要求连同合同上原来那几行一起存：没录完再开窗接着用，2026-11-23）；
            # 存进这一份已制合同自己那一份（2026-12-12，`file_id`）；窗开着的时候别的电脑往文件夹上填了号，这里照样拦
            # （没点过「录成新单」的）
            erp_entry.save(conn, order_id, getattr(plan, "draft", None) or draft, file_id=final_id,
                           numbered_ok=bool(numbered_ok), members=members)
        except (ValueError, OSError) as exc:
            session.close()
            text = errtext.said(exc)
            # 那一句自己已经说了没录（「…已经录进 ERP 了…，没有再录。」「…，没有录进 ERP。」）就不再接一个头
            self.say(text if text.endswith(("没有录进 ERP。", "没有再录。")) else f"没有录进 ERP：{text}")
            self._advance(final_id, False)
            return
        finally:
            conn.close()
        from activity import upload_tasks
        from bll.order_assist import erp_ask

        self.say("正在录进 ERP")
        # 订单助手卡上摆「正在录进 ERP」（2026-12-13：原先录着的时候卡上马上又摆回「录进 ERP？」，看着像没点上）
        erp_ask.mark_pushing(order_id, True)

        def job(conn, report):
            try:
                result, said = order_push.push_for_order(conn, order_id, session, plan,
                                                         progress=lambda text: report(0, -1, text), file_id=final_id)
                return result, said, True
            except ErpError as exc:
                return {}, erp_text.push_failed(exc.said, self._half_entered(conn, order_id, final_id)), False
            finally:
                session.close()

        def done(result, said, ok):
            erp_ask.mark_pushing(order_id, False)
            # 录过了（成了，或录到一半记下了号）：发起那一页重列——「已制合同」那几行录到哪儿、文件夹上的号都换成新的，
            # 再点「录进 ERP」看到的是这一回之后的样子（2026-12-12）。先重列再说那一句（重列会动提示条）
            after = getattr(self.page, "after_erp_push", None)
            if callable(after):
                after()
            self.say(said)
            notify = getattr(self.page, "notify_stage_changed", None)
            if callable(notify):
                notify()
            approval = result.get("approval") if isinstance(result, dict) else None
            if approval and approval.get("warnings"):
                self._ask_approve(approval.get("waiting") or [result["djno"]], approval["warnings"], plan.settings,
                                  plan.approve_until, routes=result.get("routes"), order_id=order_id,
                                  file_id=final_id)
            nxt = self._advance(final_id, bool(ok))
            if nxt:
                self._sink(f"{said}{nxt}")       # 录成的那一句别被下一份「正在取回…」盖掉

        upload_tasks.run_task(self.page, job, label="正在录进 ERP", on_done=done, transfer=False)

    # ---- 各录一张（2026-12-14）----
    def queue(self, head, rest) -> None:
        """各录一张：`head` 那一项（一份的编号，或几份合成一张的那几份）录成了，接着起 `rest` 里下一项
        （[(那一项的编号或几份, 起录的那一下)]）。入口每起一回都重排（`rest` 空 = 不接着录）：人中途另点了别的，排着的不会冒出来。"""
        rest = [(_ids(ids), run) for ids, run in rest or () if callable(run)]
        self._queue_head = _ids(head) if rest else None
        self._queue = rest

    def _advance(self, final_id, ok: bool) -> str:
        """录完一项（`go` 的结果）：是排着的那一串正在录的那一项——录成了起下一项、交回下一项起录那一下说的话；
        没录成就不往下录（排着的清掉）。不是那一项（人另点的）什么都不做。"""
        head = self._queue_head
        if not head or not _ids(final_id) or _ids(final_id)[0] not in head:
            return ""
        if not ok or not self._queue:
            self.queue(None, [])
            return ""
        ids, run = self._queue.pop(0)
        self._queue_head = ids if self._queue else None
        return str(run() or "")

    # ---- 4 ----
    def _ask_resume_approve(self, order_id, erp: dict, *, file_id=None) -> None:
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
        self._approve_args = (djnos, settings, until, dict(erp.get("routes") or {}), order_id, False, file_id)
        if not getattr(self.page, "_exec_dialogs", True):
            return
        if int(dlg.exec()) != 1:
            self._approve_args = None
            return
        self.approve_go()

    def _ask_approve(self, djnos, warnings: list, settings: dict, until: str, *, routes=None, order_id=None,
                     file_id=None) -> None:
        """有提醒没审的那几张（`djnos`，分几单录的可能几张）问一次「照样审核」，点了几张一起照样审。"""
        from bll.widgets import erp_text
        from ui.widgets.confirm_dialog import ConfirmDialog

        djnos = [djnos] if isinstance(djnos, str) else [str(n) for n in djnos or [] if n]
        dlg = ConfirmDialog(self.page.dialog_parent(), erp_text.PUSH_TITLE,
                            erp_text.approve_body("、".join(djnos), warnings), confirm_text=erp_text.APPROVE_ANYWAY)
        self.last_approve = dlg
        self._approve_args = (djnos, settings, until, routes or {}, order_id, True, file_id)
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
        # 第 7 格是哪一份已制合同录出来的（2026-12-12）；老的六格照认
        djnos, settings, until, routes, order_id, accept, file_id = (tuple(args) + (None, True, None))[:7]
        djnos = [djnos] if isinstance(djnos, str) else list(djnos or [])
        from activity import upload_tasks

        def job(conn, report):
            # 审到了没有记进这一单（没审完下次再问「接着审核」）、ERP 生成的任务单号（JX….1…）也记上：`approve_entry` 做
            try:
                with erp_session.open_session() as session:
                    got = order_push.approve_entry(conn if order_id is not None else None, order_id, session, settings,
                                                   djnos=djnos, until=until, routes=routes, accept_warnings=bool(accept),
                                                   progress=lambda text: report(0, -1, text), file_id=file_id)
            except erp_session.ErpError as exc:
                return {}, f"没有审核：{exc.said}", False
            said = got.get("said") or ""
            return got, said if len(djnos) > 1 else f"{djnos[0] if djnos else ''}：{said}", bool(got.get("done"))

        def done(got, said, _ok):
            self.say(said)
            if isinstance(got, dict) and got.get("warnings") and not accept:
                self._ask_approve(got.get("waiting") or djnos, got["warnings"], settings, until, routes=routes,
                                  order_id=order_id, file_id=file_id)

        upload_tasks.run_task(self.page, job, label="正在审核", on_done=done, transfer=False)


def _members(draft, final_id) -> list:
    """这一回要录的那几份已制合同：几份合成一张的照待录入单里的 `final_ids`（2026-12-14），单份的就是 `final_id` 那一份。"""
    raw = draft.get("final_ids") if isinstance(draft, dict) else None
    ids = [x for x in raw or () if x not in (None, "") and not isinstance(x, bool)]
    return ids or [final_id]


def _ids(value) -> list:
    """一个编号或几个编号 → 编号的列表（认不出的不要）。"""
    raw = value if isinstance(value, (list, tuple, set)) else [value]
    out = []
    for x in raw:
        if x in (None, "") or isinstance(x, bool):
            continue
        try:
            out.append(int(x))
        except (TypeError, ValueError):
            continue
    return out
