"""订单助手的控制器（2026-12-09，`bll/order_assist`）：壳层里跟订单助手有关的逻辑全在这里，`MainWindow` 只留几行转调。

做五件事：
1. **跟着资源页那个文件夹拼卡**：资源页发 `folder_state_changed(单)`（进了文件夹、审单详情重算、合同预览拼好 / 在填、
   放进了已制合同；出了文件夹发 -1）→ 问它要「此刻的样子」（`assist_facts`，不连库）→ `card.build` → 摆进明言AI 那一格；
2. **自动打开 / 挂红点**（2026-12-09 拍板）：这一单有事要办、AI 栏没开着时——设置开着（`settings.auto_open`）、今天还没给这一单
   自动开过（`settings.should_auto_open`）、对话闲着（`ChatActivity.assist_idle`）、主窗口在最前面且不在后台运行，就打开右边 AI 栏
   （`open_ai_panel(focus=False)`，不抢光标）并记下「今天开过」；否则只给明言AI 键挂红点，人点开就灭。
   **2026-12-12 用户第 2 条「出现新的冲突时明言助手要自己弹出来」**：冲突记号（`flow.conflict_marks`）里冒出没见过的，今天开过了
   也照样自动打开一次；新冒出来的那几项的题排到最前面（`_front`）；
3. **一次问一题**（2026-12-12 用户第 3 条，`bll/order_assist/flow.py`）：进文件夹（这一单有事要办）就替人换到这一单的订单助手对话
   （`ChatActivity.enter_order_flow(auto=True)`：对话闲着、眼前这个对话是空的或本来就是订单助手对话才换）；卡上摆程序排好的眼前这一题。
   人点了哪一个（`_on_answered`）：项的题照资源页现成的那几条路写（`assist_pick` 同审单详情那一格的下拉、`assist_excuse`），
   写成了才记一行「订单助手：磨边：精磨四边」进对话（`record_flow_line`，不问模型）；动作题（复制追问、信息收集完全、填写合同、
   放进已制合同、录进 ERP）照卡上原来那几颗键走，人点的那一下就是确认（放进已制合同不再多问一句），结果接在那一行后面。
   跳过的题记在对话的任务里（`save_flow_state`），「跳过的 N 题」拿回来；
4. **问模型要推荐**（拍板「每次弹出先问模型」）：卡片真摆在人眼前（AI 栏开着）、这一单还有要人办的项、而这几项里有没问过的材料
   （`advise.item_hashes`：2026-12-12 起按材料指纹记问过没有——新冒出来的冲突是新材料，问一次；人答了一项、别的没变不再问）
   ——在后台线程上读这家客户以前几单的值、`advise.advise_order`（缓存够用不问；演示模式 / 没配齐不问），回来按代号丢旧的；
   线程以主窗口为父，关窗时 `stop_child_threads` 请停、等停。推荐只摆在题的选项上，一题最多一个（程序核过的那一个）；
5. 每一下的那一句结果（资源页提示条上那一句）也写在对话底下那一行；
6. **一题点了没过去**（2026-12-13 用户：「订单助手在产品的页面点了确定但是陷入了轮回……会话有义务让用户知道问题在哪里，
   并且给出解决方案」，`bll/order_assist/stuck.py`）：每点一下记一笔 `Attempt`（按 `flow.slot_of` 一样一笔）；卡上摆的那一题
   还是同一样（在后台做的——读 ERP、录进 ERP、填写合同、放进已制合同——做完了回来的也算），就照这一笔说出问题在哪、
   卡上那一题下面摆一块（`stuck` 交给卡片）、对话里记一行；那一块上的键（`_on_fix`）照资源页现成的路走。
   录进 ERP 那一串每一句结果都听着（`ErpPushFlow.listeners`），后台没成那一句换进那一笔、重摆卡片（原先读 ERP 没成，
   卡上一直摆着「正在读 ERP」）。这一样答成了（不再出现）那一笔就扔掉。

7. **挂在项目里的一批**（2026-12-14 用户：「按照A改，助手需要能帮助用户在项目的时间线里新加子项目并且进行文件加工」，
   `bll/order_assist/project_flow.py`）：资源页说这个文件夹挂在哪个项目里（`assist_project`，不连库）——是的话不问三十一项清单、
   不问模型要推荐，后台读这一批（`_load_batch` → `project_flow.load`，文件夹里的文件变了再读一遍），卡上换成五格
   （核这一批 → 定待定事项 → 文件加工 → 记发货 → 对账）、最后一题「在项目里新建一批」。人点的（`_project_answer`）：
   改一批 / 改几行 / 出对账单在后台照 `project_tools.apply_batch / apply_lines / statement_file` 做（同明言AI 那几个工具），
   画图、填订单、存进本单、新建一批、打开项目照资源页现成的那几条路走。

用不了的人（`settings.usable`：岗位用不了明言AI 或「订单助手」、外协人员、`agent.order_assist` 关着）卡片不摆、不自动开、不挂红点。
测试与自检 `settings.AUTO = False`：照样拼卡（用例要看），绝不自动打开 AI 栏、不自动换对话。
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QThread, Signal


class _AdviseWorker(QThread):
    """后台读这家客户以前几单的值，要的话再问一次模型要推荐（`advise.advise_order`，永不抛）。"""

    done = Signal(int, int, object, object, bool)    # (代号, 单, 以前几单的值, 推荐或 None, 要没要模型)

    def __init__(self, gen: int, res, want_model: bool, parent=None) -> None:
        super().__init__(parent)
        self._gen = gen
        self._res = res
        self._want_model = want_model

    def run(self) -> None:  # noqa: D401 - QThread 的入口
        history: dict = {}
        advice = None
        try:
            from bll.order_assist import advise, history as hist, items as items_mod
            from bll.store import db

            conn = db.connect()
            try:
                history = hist.values_for(conn, self._res)
                if self._want_model and not self.isInterruptionRequested():
                    rows = items_mod.collect(self._res, history=history)
                    if rows:
                        advice = advise.advise_order(conn, self._res, rows, history,
                                                     glass=items_mod.glass_lines(self._res),
                                                     checks=items_mod.check_lines(self._res),
                                                     should_stop=self.isInterruptionRequested)
            finally:
                conn.close()
        except Exception as exc:  # noqa: BLE001 - 连不上库、读坏了：卡上照程序那一份摆
            import sys

            print(f"[order_assist] 推荐没取到: {exc!r}", file=sys.stderr, flush=True)
        self.done.emit(self._gen, int(getattr(self._res, "order_id", 0) or 0), history, advice, self._want_model)


class OrderAssistController(QObject):
    def __init__(self, window) -> None:
        super().__init__(window)
        self._win = window
        self._chat = window._chat
        self._orders = window._pages.get("orders")
        self._card_w = getattr(self._chat, "order_card", None)
        self._oid: int | None = None
        self._card = None
        self._view = None                    # 眼下摆的那一份「一次问一题」（`flow.View`）
        self._questions: list = []           # 眼下这一单要问的全部题（`flow.questions`）
        self._history: dict = {}             # 单 → 以前几单的值
        self._advice: dict = {}              # 单 → 推荐（`advise.Advice`）
        self._asked: dict = {}               # 单 → 这一次进文件夹已经问过模型的那几份材料指纹（`advise.item_hashes` 的值）
        self._loaded: set = set()            # 这一次进文件夹已经读过以前几单的单
        self._front: dict = {}               # 单 → 新冒出来的冲突那几项的键（题排到最前面）
        self._entered: set = set()           # 这一次进文件夹已经试过自动换到订单助手对话的单
        self._attempts: dict = {}            # 单 → {一样（`flow.slot_of`）: 点过的那一下（`stuck.Attempt`）}
        self._stuck = None                   # 卡上此刻摆着的「这一题没过去」：(点过的那一下, `stuck.Stuck`)
        self._batches: dict = {}             # 单 → 项目里的一批（`project_flow.BatchFacts`；False = 不在项目里）
        self._batch_stamps: dict = {}        # 单 → 读那一批时文件夹里文件的样子（变了再读）
        self._loading: set = set()           # 正在后台读的那几批
        self._proc = None                    # 眼下这一批文件加工到了哪儿（`project_flow.Processing`）
        self._in_refresh = False
        self._again = False
        self._gen = 0
        self._worker: _AdviseWorker | None = None
        if self._orders is not None and hasattr(self._orders, "folder_state_changed"):
            self._orders.folder_state_changed.connect(self.on_folder_state)
        if self._card_w is not None:
            self._card_w.choice_picked.connect(self._on_choice)
            self._card_w.answered.connect(self._on_answered)
            self._card_w.skipped.connect(self._on_skipped)
            self._card_w.bring_back.connect(self._on_bring_back)
            self._card_w.enter_requested.connect(self._on_enter)
        if hasattr(self._chat, "order_changed") and self._orders is not None:
            self._chat.order_changed.connect(self._orders.on_order_changed_outside)
        if hasattr(self._chat, "flow_changed"):
            self._chat.flow_changed.connect(self.on_flow_changed)
        if self._card_w is not None and hasattr(self._card_w, "fix_picked"):
            self._card_w.fix_picked.connect(self._on_fix)
        if self._orders is not None:
            # 「录进 ERP」读完 ERP 交给这里一项一项问（2026-12-13，`ErpPushFlow._hand_to_assist`）
            self._orders.erp_ask_handler = self.take_erp_ask
            flow_of = getattr(self._orders, "erp_flow", None)
            pusher = flow_of() if callable(flow_of) else None
            if pusher is not None and hasattr(pusher, "listeners"):
                pusher.listeners.append(self._on_erp_said)

    # ---- 用不用得了 ----

    @staticmethod
    def usable() -> bool:
        from bll.order_assist import settings

        return settings.usable()

    def chat_visible(self) -> bool:
        try:
            return self._win.chat_mode() in ("panel", "page", "dock")
        except Exception:  # noqa: BLE001
            return False

    # ---- 跟着文件夹拼卡 ----

    def on_folder_state(self, oid: int) -> None:
        if oid is None or int(oid) < 0 or self._orders is None or not self.usable():
            self._clear()
            return
        oid = int(oid)
        if oid != self._orders.assist_folder():
            return
        if oid != self._oid:
            # 进了另一个文件夹：这一次进文件夹还没问过、还没读过、还没试过换对话
            self._oid = oid
            self._asked.pop(oid, None)
            self._loaded.discard(oid)
            self._entered.discard(oid)
            self._front.pop(oid, None)
            self._attempts.pop(oid, None)
            self._batches.pop(oid, None)
            self._batch_stamps.pop(oid, None)
            self._stop_worker()
        self.refresh()

    def refresh(self) -> None:
        """照此刻的样子重拼卡、决定开不开 / 挂不挂红点 / 换不换对话 / 问不问模型，最后摆眼前这一题。"""
        if self._in_refresh:
            self._again = True
            return
        self._in_refresh = True
        try:
            self._refresh_once()
            if self._again:
                self._again = False
                self._render()
        finally:
            self._in_refresh = False
            self._again = False

    def _refresh_once(self) -> None:
        from bll.order_assist import advise, card as card_mod, items as items_mod

        oid = self._oid
        if oid is None or self._orders is None:
            return
        res, facts = self._orders.assist_facts(oid)
        if facts is None:
            self._clear()
            return
        if self._project_card(oid, res, facts):
            self._decide(res)
            self._render()
            return
        history = self._history.get(oid)
        advice = self._advice.get(oid)
        if advice is not None and res is not None:
            advice = advise.current(advice, items_mod.collect(res, history=history), history,
                                    items_mod.doc_sentences(res))
        self._card = card_mod.build(res, facts, history=history, advice=advice)
        self._decide(res)
        self._render()

    def on_flow_changed(self) -> None:
        """换了一个对话 / 换了模式：卡上照眼前这个对话重摆（是这一单的订单助手对话就摆题）。"""
        if self._in_refresh:
            self._again = True
            return
        self._render()

    def _in_flow(self) -> bool:
        getter = getattr(self._chat, "flow_order", None)
        if self._oid is None or not callable(getter):
            return False
        try:
            return getter() == self._oid
        except Exception:  # noqa: BLE001
            return False

    def _render(self) -> None:
        """照眼前这张卡与这个对话摆卡片（不连库；是订单助手对话时读一次它的状态，之后在内存里）。"""
        from bll.order_assist import flow

        if self._card_w is None:
            return
        card = self._card
        if card is None or self._oid is None:
            self._card_w.show_card(None)
            return
        in_flow = self._in_flow()
        state = self._chat.flow_state() if in_flow else {}
        if card.project:
            from bll.order_assist import project_flow

            bf = self._batches.get(self._oid) or None
            self._questions = project_flow.questions(bf, self._proc, state)
            self._view = flow.view(self._questions, state, in_flow=in_flow)
            if bf is not None and not bf.why:
                card.step = project_flow.step_index(flow.open_questions(self._questions, state))
            self._stuck = None
            self._card_w.show_card(card, self._view, stuck=None)
            return
        res, facts = self._orders.assist_facts(self._oid) if self._orders is not None else (None, None)
        self._questions = flow.questions(card, facts, state, front=self._front.get(self._oid, ()))
        self._view = flow.view(self._questions, state, in_flow=in_flow)
        stuck = self._stuck_now(card, res, facts) if in_flow else None
        self._card_w.show_card(card, self._view, stuck=stuck)

    def _stuck_now(self, card, res, facts):
        """卡上摆的那一题若还是点过的那一样（`stuck` 文件头）：交回那一块（`stuck.Stuck`），第一次摆出来时对话里记一行。
        先扔掉已经答成的那几笔（这一样不在要问的题里了）——正在后台做着（卡上摆着「正在…」、合同正在填、还在读文件）时不扔。"""
        from bll.order_assist import erp_ask, flow, stage as st, stuck as stuck_mod

        self._stuck = None
        oid = self._oid
        atts = self._attempts.get(oid) if oid is not None else None
        if not atts:
            return None
        qs = self._questions
        busy = (any(flow.is_busy(q) for q in qs) or card.stage == st.READING
                or str(getattr(facts, "draft", "") or "") in (st.DRAFT_QUEUED, st.DRAFT_RUNNING))
        if not busy:
            live = {flow.slot_of(q) for q in qs}
            for slot in [s for s in atts if s not in live]:
                del atts[slot]
        q = self._view.question if self._view is not None else None
        if q is None or flow.is_busy(q):
            return None
        att = atts.get(flow.slot_of(q))
        if att is None:
            return None
        row = None
        if q.item_key and res is not None:
            row = next((r for r in (getattr(res, "items", None) or []) if r.spec.key == q.item_key), None)
        got = stuck_mod.explain(att, q, row=row, facts=facts, erp_open=erp_ask.active(oid) is not None)
        if not att.recorded:
            att.recorded = True
            self._record(stuck_mod.line(got, q.title))
        self._stuck = (att, got)
        return got

    def _remember(self, att) -> None:
        """记下点过的这一下（同一样只留最新那一笔）。"""
        if self._oid is None or att is None or not att.slot:
            return
        self._attempts.setdefault(self._oid, {})[att.slot] = att

    def _decide(self, res=None) -> None:
        from bll.order_assist import flow, settings, stage as st

        card = self._card
        oid = self._oid
        if card is None or oid is None:
            return
        marks = flow.conflict_marks(card)
        new = settings.new_conflicts(oid, marks)
        # 第一次摆这一单时冲突都没见过，但那不叫「冒出来」：照程序的先后问；记过之后再冒出来的才排到最前面
        surfaced = new if settings.has_record(oid) else set()
        visible = self.chat_visible()
        if card.attention and not visible:
            opened = False
            if (settings.AUTO and settings.auto_open() and settings.should_auto_open(oid, marks)
                    and self._chat.assist_idle() and self._window_in_front()):
                why = self._win.open_ai_panel(focus=False)
                opened = self.chat_visible()
                if opened:
                    settings.mark_seen(oid, marks)
                elif why:
                    import sys

                    print(f"[order_assist] 没打开 AI 栏：{why}", file=sys.stderr, flush=True)
            self._set_dot(not opened)
            visible = opened
        else:
            self._set_dot(False)
            if visible and card.stage != st.READING and (new or not settings.has_record(oid)):
                # 卡片摆在人眼前（AI 栏本来就开着）：记一笔「摆过」与此刻的冲突（2026-12-12 复核）。原先只在有新冲突时记，
                # 头一回摆出来时没有冲突的单就永远没有记录，之后冒出来的冲突排不到最前面。只记摆过、不算「今天自动开过」；
                # 记过了、又没有新冲突就不再写（这一下每次后台重算都会走到）
                settings.mark_seen(oid, marks, opened=False)
        if surfaced and visible:
            # 新冒出来的冲突（第 2 条）：那几项的题排到最前面；已经试过换对话也再试一次（对话闲着、眼前是空的或订单助手对话才换）
            self._front[oid] = set(self._front.get(oid, set())) | {flow.mark_key(m) for m in surfaced}
            self._entered.discard(oid)
        self._auto_enter()
        if card.stage == st.READING or card.project:
            return                          # 项目里的一批不问模型要推荐、不读以前几单的值（没有那三十一项）
        want_model = visible and card.stage == st.GAPS and self._new_material(res)
        want_history = oid not in self._loaded
        if (want_model or want_history) and self._worker is None:
            self._start_worker(want_model)

    def _auto_enter(self) -> None:
        """进文件夹（这一单有事要办）就替人换到这一单的订单助手对话（2026-12-12 第 3 条）。一次进文件夹只试一次。"""
        from bll.order_assist import settings, stage as st

        card = self._card
        oid = self._oid
        if (oid is None or card is None or oid in self._entered or not card.attention or card.stage == st.READING
                or not (settings.AUTO and settings.auto_open())):
            return
        self._entered.add(oid)
        if self._in_flow():
            return
        enter = getattr(self._chat, "enter_order_flow", None)
        if not callable(enter):
            return
        why = enter(oid, card.head, auto=True)
        if why:
            import sys

            print(f"[order_assist] 没换到订单助手对话：{why}", file=sys.stderr, flush=True)

    def _hashes(self, res) -> set:
        """这一单此刻卡上那几项的材料指纹（问过模型没有按它认）。"""
        from bll.order_assist import advise, items as items_mod

        if res is None:
            return set()
        history = self._history.get(self._oid)
        rows = items_mod.collect(res, history=history)
        return set(advise.item_hashes(rows, history, items_mod.doc_sentences(res)).values())

    def _new_material(self, res) -> bool:
        if res is None:
            return False
        got = self._hashes(res)
        return bool(got) and not got <= self._asked.get(self._oid, set())

    def on_chat_visibility(self) -> None:
        """AI 栏开了 / 收了（壳层 `_sync_chrome_state` 转调）：开着就灭红点、该问模型就问；
        收了而这一单还有事要办，明言AI 键挂红点（2026-12-09 用户「一不小心关掉了助手界面」：关了得找得回来）。
        收起不算「自动开过」之外的又一次：不再自动打开，只挂红点。"""
        if self.chat_visible():
            self._set_dot(False)
            if self._card is not None and self._orders is not None and self._oid is not None:
                res, _facts = self._orders.assist_facts(self._oid)
                self._decide(res)
        else:
            self._set_dot(bool(self._card is not None and self._card.attention))

    def _window_in_front(self) -> bool:
        w = self._win
        try:
            if w.in_background() or w.isMinimized() or not w.isVisible():
                return False
            return bool(w.isActiveWindow())
        except Exception:  # noqa: BLE001
            return False

    def _set_dot(self, on: bool) -> None:
        header = getattr(self._win, "_content_header", None)
        if header is not None and hasattr(header, "set_chat_dot"):
            header.set_chat_dot(bool(on))

    def _clear(self) -> None:
        self._oid = None
        self._card = None
        self._view = None
        self._questions = []
        self._attempts.clear()
        self._stuck = None
        self._stop_worker()
        if self._card_w is not None:
            self._card_w.show_card(None)
        self._set_dot(False)

    # ---- 后台：以前几单的值 + 推荐 ----

    def _start_worker(self, want_model: bool) -> None:
        res, _facts = self._orders.assist_facts(self._oid)
        if res is None:
            return
        self._gen += 1
        if want_model:
            self._asked.setdefault(self._oid, set()).update(self._hashes(res))
        worker = _AdviseWorker(self._gen, res, want_model, self._win)     # 以主窗口为父：关窗时 stop_child_threads 等它
        worker.done.connect(self._on_worker_done)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        if want_model and self._card_w is not None:
            self._card_w.set_busy(True)
        worker.start()

    def _on_worker_done(self, gen: int, oid: int, history, advice, want_model: bool = False) -> None:
        self._worker = None
        if self._card_w is not None:
            self._card_w.set_busy(False)
        if gen != self._gen:
            return
        self._loaded.add(oid)
        self._history[oid] = history if isinstance(history, dict) else {}
        if advice is not None:
            self._advice[oid] = advice
        if oid == self._oid:
            if want_model and self._orders is not None:
                # 问模型那一趟是带着以前几单的值问的：照同一份材料记下问过（不然读回以前几单的值之后指纹一变又问一趟）
                res, _facts = self._orders.assist_facts(oid)
                self._asked.setdefault(oid, set()).update(self._hashes(res))
            self.refresh()

    def _stop_worker(self) -> None:
        self._gen += 1
        w = self._worker
        self._worker = None
        if w is not None:
            try:
                w.requestInterruption()
            except RuntimeError:
                pass
        if self._card_w is not None:
            self._card_w.set_busy(False)

    # ---- 一次问一题：人点的那几下（2026-12-12 第 3 条） ----

    def _row_sig(self, key: str) -> tuple:
        """审单详情这一项此刻的样子（写成没有按它前后比）。"""
        if self._orders is None or self._oid is None or not key:
            return ()
        res, _facts = self._orders.assist_facts(self._oid)
        row = next((r for r in (getattr(res, "items", None) or []) if r.spec.key == key), None)
        if row is None:
            return ()
        return (row.status, str(row.value or ""), str(getattr(row, "waived_by", "") or ""),
                str(getattr(row, "excused_kind", "") or ""), str(getattr(row, "asked_by", "") or ""))

    def _on_answered(self, qid: str, key: str, text: str = "", *, plan: dict | None = None) -> None:
        from bll.inbox import view as inbox_view
        from bll.order_assist import flow, stuck as stuck_mod

        oid = self._oid
        q = next((x for x in self._questions if x.qid == qid), None)
        if oid is None or q is None or self._orders is None or not self._in_flow():
            return
        refusal = getattr(self._chat, "flow_refusal", None)
        if callable(refusal) and refusal():
            return                          # 正在回答：原因已写在对话底下那一行
        if self._card is not None and self._card.project:
            self._project_answer(q, key, text)
            return
        plan = plan or flow.answer_plan(q, key, text)
        if plan is None:
            return
        do = plan["do"]
        att = stuck_mod.Attempt(qid=q.qid, slot=flow.slot_of(q), title=q.title, shown=str(plan.get("shown") or ""),
                                key=str(key or ""), text=str(text or ""))
        if do == flow.DO_EACH:
            self._save_state(dict(self._chat.flow_state(), each=True))
            self._record(flow.answer_line(q, plan))
            self.refresh()
            return
        if do in (flow.DO_VALUE, flow.DO_EXCUSE):
            before = self._row_sig(q.item_key)
            if do == flow.DO_VALUE:
                did = self._orders.assist_pick(oid, q.item_key, plan["value"])
            else:
                did = self._orders.assist_excuse(oid, q.item_key)
            said = self._orders_said()
            self._say(said)
            att.changed = self._row_sig(q.item_key) != before
            att.said = said
            if att.changed:
                self._record(flow.answer_line(q, plan))
            if att.changed or did in ("fill", "confirm", "save", "once", "rule"):
                # 人定下了（弹出来的小窗点了保存也算）；小窗里点了取消的不算点过（那是人自己不往下走）
                self._remember(att)
            self.refresh()
            return
        if do == flow.DO_ERP_ANSWER:
            self._erp_answer(q, plan)
            return
        o = self._orders
        handlers = {flow.DO_COPY: o.assist_followup, flow.DO_COMPLETE: o.assist_mark_complete,
                    flow.DO_FILL: o.assist_fill_contract, flow.DO_REFILL: o.assist_fill_contract,
                    flow.DO_FINAL: lambda: o.assist_finalize(ask=False, on_said=self._on_async_said),
                    flow.DO_ERP: o.assist_push_erp}
        fn = handlers.get(do)
        if fn is None:
            return
        att.pending = do in (flow.DO_FILL, flow.DO_REFILL, flow.DO_FINAL, flow.DO_ERP)
        self._remember(att)                 # 先记上：后台做完那一句（`_on_erp_said` / `_on_async_said`）换进这一笔
        said = fn()
        said = said if isinstance(said, str) and said else self._orders_said()
        if not att.said:
            att.said = said
        self._say(said)
        if do == flow.DO_COPY:
            copied, ok_said = inbox_view.followup(self._orders.assist_facts(oid)[0])
            if copied and said == ok_said:          # 真复制上了：这一题不再问（缺的那几项等客户回话）
                self._save_state(flow.mark_done(self._chat.flow_state(), q))
        self._record(flow.answer_line(q, plan, said))
        self.refresh()

    def _on_erp_said(self, text: str) -> None:
        """录进 ERP 那一串说了一句（`ErpPushFlow.say`）：点过「录进 ERP」那一笔换成这一句（后台没成时卡上照它说为什么），
        再排一次重摆（读 ERP 没成时原先卡上一直摆着「正在读 ERP」——没有人叫它重摆）。

        **录成了（`order_push.pushed`）那一笔就扔掉**、那一句（带 JX 号）在对话里记一行（2026-12-15 排查）：文件夹里还有一份
        已制合同没录时，卡上接着摆「录进 ERP？」问下一份——同一样，原先当成这一下没过去，卡上与对话里都说「上一次点了
        「录进 ERP」，没做成」，录成的 JX 号只在资源页提示条上闪一下；人以为没录上，再去 ERP 里手录一遍就是重单。"""
        from bll.erp_api import order_push
        from bll.order_assist import flow

        oid = self._oid
        slot = ("act", flow.STEP_ERP)
        atts = self._attempts.get(oid) if oid is not None else None
        att = atts.get(slot) if atts else None
        said = str(text or "").strip()
        if att is not None and said:
            if order_push.pushed(said):
                del atts[slot]
                self._record(flow.with_said(att.shown, said))
            else:
                att.said = said
        self._refresh_later()

    def _on_async_said(self, text: str) -> None:
        """放进已制合同在后台做完那一句：换进点过的那一笔（没放成时卡上照它说为什么）。"""
        from bll.order_assist import flow

        oid = self._oid
        att = (self._attempts.get(oid) or {}).get(("act", flow.STEP_FINAL)) if oid is not None else None
        if att is not None and str(text or "").strip():
            att.said = str(text)
        self._refresh_later()

    def _refresh_later(self) -> None:
        from PySide6.QtCore import QTimer

        QTimer.singleShot(0, self._refresh_safe)

    def _refresh_safe(self) -> None:
        try:
            if self._oid is not None:
                self.refresh()
        except RuntimeError:                # 卡片 / 页面在等的时候已经拆掉了（关窗）
            return

    # ---- 「这一题没过去」那一块上的几颗键（2026-12-13，`bll/order_assist/stuck.py`）----

    def _on_fix(self, qid: str, do: str, key: str = "", label: str = "") -> None:
        from bll.order_assist import erp_ask, flow, stuck as stuck_mod

        oid = self._oid
        q = next((x for x in self._questions if x.qid == qid), None)
        if oid is None or q is None or self._orders is None or self._stuck is None:
            return
        att, got = self._stuck
        if do == stuck_mod.DO_ANSWER:
            if q.step == flow.STEP_ERP:
                self._erp_answer(q, {"do": flow.DO_ERP_ANSWER, "key": key, "shown": label or key})
            else:
                self._on_answered(qid, key)
        elif do == stuck_mod.DO_RETRY:
            self._on_answered(qid, att.key, att.text)
        elif do == stuck_mod.DO_EXCUSE:
            self._on_answered(qid, "excuse")
        elif do == stuck_mod.DO_WINDOW:
            if erp_ask.active(oid) is not None:
                self._erp_answer(q, {"do": flow.DO_ERP_ANSWER, "key": "window:", "shown": label})
        elif do == stuck_mod.DO_INBOX:
            self._say(self._orders.assist_show_item(oid, q.item_key))
        elif do == stuck_mod.DO_PREVIEW:
            self._say(self._orders.assist_show_preview(oid))
        elif do == stuck_mod.DO_ERP_ACCOUNT:
            go = getattr(self._orders, "go", None)
            if callable(go):
                go("settings", {"focus": "account"})
        elif do == stuck_mod.DO_ASK_AI:
            submit = getattr(self._chat, "submit", None)
            if callable(submit):
                submit(stuck_mod.ask_ai_text(att, got, q.title))

    # ---- 录进 ERP 那一步一项一题（2026-12-13，`bll/order_assist/erp_ask.py`）----

    def take_erp_ask(self, ask) -> bool:
        """「录进 ERP」读完 ERP（`ErpPushFlow._hand_to_assist`）：收下这一份、打开右边明言AI、换到这一单的订单助手对话，
        卡上一项一项问（用户 2026-12-13「有很多不清楚不明白的地方直接通过ai窗口问用户就行了」）。用不了、不在这一单的文件夹里、
        AI 栏没打开、对话正忙换不过去：回假（发起那一串照旧弹「录进 ERP」窗，会话留给它用）。"""
        from bll.order_assist import erp_ask, text as T

        if not self.usable() or self._orders is None or self._chat is None:
            return False
        try:
            oid = int(ask.order_id)
        except (TypeError, ValueError):
            return False
        if self._orders.assist_folder() != oid:
            return False
        erp_ask.hold(ask)
        if not self.chat_visible():
            self._win.open_ai_panel(focus=False)
        if not self.chat_visible():
            erp_ask.drop(oid, close=False)
            return False
        if self._oid != oid:
            self.on_folder_state(oid)
        enter = getattr(self._chat, "enter_order_flow", None)
        head = self._card.head if self._card is not None else ""
        why = enter(oid, head, auto=False) if callable(enter) else "没有订单助手。"
        if why or not self._in_flow():
            erp_ask.drop(oid, close=False)
            return False
        self.refresh()
        n = erp_ask.open_count(ask)
        self._say(T.ERP_READ_DONE.format(n=n) if n else T.ERP_READ_READY)
        return True

    def _erp_answer(self, q, plan: dict) -> None:
        """录进 ERP 那一步的一题点了：「录进 ERP」交给 `ErpPushFlow.push_ask`，「打开录进 ERP 窗」交给 `open_ask`；
        别的在后台线程上照 `erp_ask.apply` 改那一份（挑客户要重取项目、新建产品要读 ERP），改成了记一行进对话、重摆卡。"""
        from activity import upload_tasks
        from bll.order_assist import erp_ask, flow

        oid = self._oid
        ask = erp_ask.active(oid)
        if ask is None or ask.busy or self._orders is None:
            return
        key, text = str(plan.get("key") or ""), str(plan.get("text") or "")
        act = erp_ask.action_of(key)
        if act:
            from bll.order_assist import stuck as stuck_mod

            erp_ask.drop(oid, close=False)              # 会话交给录 / 开窗那一串，它们用完自己关
            pusher = self._orders.erp_flow()
            self._record(flow.answer_line(q, plan))
            if act == "go":
                # 后台录：没录成回到「录进 ERP？」那一题时照录那一串说的那一句说为什么（`_on_erp_said`）
                self._remember(stuck_mod.Attempt(qid=q.qid, slot=("act", flow.STEP_ERP), title=q.title,
                                                 shown=str(plan.get("shown") or ""), key="erp", pending=True))
                pusher.push_ask(ask)
            else:
                pusher.open_ask(ask)
            self.refresh()
            return
        ask.busy = erp_ask.busy_said(q.step)
        self.on_flow_changed()                      # 卡上先摆「正在记下」（不读那一份 plan）

        def job(conn, _report):
            got = erp_ask.apply(ask, q.qid, key, text, conn=conn)
            return got, got.said, True

        def done(got, said, ok):
            from bll.order_assist import stuck as stuck_mod

            ask.busy = ""
            if ok and getattr(got, "changed", False):
                self._record(flow.answer_line(q, plan, got.said))
            if said:
                self._say(said)
            back = tuple(getattr(got, "back", ()) or ())
            self._remember(stuck_mod.Attempt(
                qid=q.qid, slot=("erp", *back) if len(back) == 2 else flow.slot_of(q), title=q.title,
                shown=str(plan.get("shown") or ""), key=key, text=text, said=str(said or ""),
                changed=bool(getattr(got, "changed", False)), cause=str(getattr(got, "cause", "") or ""),
                fixes=list(getattr(got, "fixes", None) or ())))
            self.refresh()

        upload_tasks.run_task(self._orders, job, label=erp_ask.busy_said(q.step), on_done=done, transfer=False,
                              ask_on_quit=False)

    def _on_skipped(self, qid: str) -> None:
        from bll.order_assist import flow

        q = next((x for x in self._questions if x.qid == qid), None)
        if q is None or not self._in_flow():
            return
        self._save_state(flow.skip(self._chat.flow_state(), q))
        self._render()

    def _on_bring_back(self) -> None:
        from bll.order_assist import flow

        if not self._in_flow():
            return
        self._save_state(flow.bring_back(self._chat.flow_state()))
        self._render()

    def _on_enter(self) -> None:
        """卡上那颗「订单助手」（眼前是别的对话时）：换到这一单的订单助手对话。"""
        if self._oid is None or self._card is None:
            return
        enter = getattr(self._chat, "enter_order_flow", None)
        if callable(enter):
            enter(self._oid, self._card.head, auto=False)

    def _save_state(self, state: dict) -> None:
        saver = getattr(self._chat, "save_flow_state", None)
        if callable(saver):
            saver(state)

    def _record(self, line: str) -> None:
        recorder = getattr(self._chat, "record_flow_line", None)
        if callable(recorder) and line:
            recorder(line)

    # ---- 挂在项目里的一批（2026-12-14，`bll/order_assist/project_flow.py`）----

    def _project_card(self, oid: int, res, facts) -> bool:
        """这个文件夹挂在项目里：拼项目那一张卡（还没读这一批就在后台读）、回真；不在项目里回假（照原先那一路）。"""
        from bll.order_assist import card as card_mod, project_flow

        asker = getattr(self._orders, "assist_project", None)
        key = asker(oid) if callable(asker) else ""
        if not key or self._batches.get(oid) is False:
            return False
        stamp = self._files_stamp(oid)
        seen = self._batch_stamps.get(oid)
        if oid in self._batches and stamp is not None and seen is not None and stamp != seen:
            self._batches.pop(oid, None)            # 文件夹里的文件变了（新放进来、画好了一份、存了订单）：再读一遍
        if stamp is not None:
            self._batch_stamps[oid] = stamp
        if oid not in self._batches and oid not in self._loading:
            self._load_batch(oid)
            if self._batches.get(oid) is False:     # 当场读完了（测试里），而它已经不在项目里
                return False
        bf = self._batches.get(oid) or None
        self._proc = self._orders.assist_processing(oid, facts)
        self._card = project_flow.build(bf, order_id=oid, project=key, head=card_mod.head_of(res), proc=self._proc)
        return True

    def _files_stamp(self, oid: int):
        getter = getattr(self._orders, "assist_files", None)
        files = getter(oid) if callable(getter) else None
        if files is None:
            return None
        return tuple(sorted((str(f.get("id")), str(f.get("sha256") or "")) for f in files if isinstance(f, dict)))

    def _load_batch(self, oid: int) -> None:
        """后台读这一批（`project_flow.load`，整个项目算一遍再挑这一批）；读完重拼卡。"""
        from activity import upload_tasks
        from bll.order_assist import project_flow, text as T

        self._loading.add(oid)

        def job(conn, _report):
            return project_flow.load(conn, oid), "", True

        def done(bf, said, ok):
            self._loading.discard(oid)
            if not ok:
                bf = project_flow.BatchFacts(order_id=oid, why=str(said or T.NOT_PROVIDED))
            self._batches[oid] = bf if bf is not None else False
            if oid == self._oid and not self._in_refresh:
                self._refresh_later()

        upload_tasks.run_task(self._orders, job, label=T.P_LOADING, on_done=done, transfer=False, ask_on_quit=False)

    def _project_answer(self, q, key: str, text: str) -> None:
        """项目里的一批：人点了哪一个（`project_flow.answer_plan`）。写库的在后台做；别的照资源页现成的路走。"""
        from bll.order_assist import flow, project_flow as pf

        plan = pf.answer_plan(q, key, text)
        if plan is None:
            return
        do, args = plan["do"], dict(plan.get("args") or {})
        if do == pf.DO_BAD:
            self._say(plan.get("said") or "")
            return
        if do == pf.DO_CHECKED:
            self._save_state(flow.mark_done(self._chat.flow_state(), q))
            self._record(flow.answer_line(q, plan))
            self.refresh()
            return
        if do in pf.WRITES:
            self._project_write(q, plan)
            return
        o = self._orders
        handlers = {pf.DO_OPEN: lambda: o.assist_open_project(str(args.get("project") or "")),
                    pf.DO_DRAW: lambda: o.assist_redraw(args.get("file_id"), str(args.get("which") or "in")),
                    pf.DO_ORDER_FILL: o.assist_fill_order, pf.DO_ORDER_SAVE: o.assist_save_preview,
                    pf.DO_NEW: lambda: o.add_project_batch(str(args.get("project") or ""))}
        fn = handlers.get(do)
        if fn is None:
            return
        said = fn()
        said = said if isinstance(said, str) and said else self._orders_said()
        self._say(said)
        self._record(flow.answer_line(q, plan, said))
        self.refresh()

    def _project_write(self, q, plan: dict) -> None:
        """改一批 / 改几行 / 出对账单：后台照 `project_tools` 那几条做（同明言AI 的工具，判据一份），做成了记一行进对话、
        重读这一批；对账单出好了打开它（同项目页那几颗导出键）。"""
        from activity import upload_tasks
        from bll.order_assist import flow, project_flow as pf, text as T

        oid = self._oid
        do, args = plan["do"], dict(plan.get("args") or {})

        def job(conn, _report):
            from bll.ai import project_tools as pt

            if do == pf.DO_STATEMENT:
                path, said = pt.statement_file(conn, args)
                return path, said, bool(path)
            ok, said = (pt.apply_lines if do == pf.DO_LINES else pt.apply_batch)(conn, args)
            return None, said, ok

        def done(path, said, ok):
            self._say(said)
            if ok:
                self._record(flow.answer_line(q, plan, "" if q.item_key else said))
                if do == pf.DO_STATEMENT and path:
                    self._open_file(str(path))
                if oid is not None:
                    self._batches.pop(oid, None)            # 改过了：这一批重读
            if oid == self._oid:
                self._refresh_later()

        upload_tasks.run_task(self._orders, job, label=T.ERP_APPLYING, on_done=done, transfer=False,
                              ask_on_quit=False)

    def _open_file(self, path: str) -> None:
        from bll.files_open import open_file

        ok, why = open_file(path)
        if not ok:
            self._say(why)

    # ---- 说一句结果、给某一项写一个值 ----

    def _say(self, said) -> None:
        if isinstance(said, str) and said and hasattr(self._chat, "show_hint"):
            self._chat.show_hint(said)

    def _orders_said(self) -> str:
        return self._orders.last_said() if hasattr(self._orders, "last_said") else ""

    def _on_choice(self, key: str, value: str) -> None:
        if self._oid is not None:
            self._orders.assist_pick(self._oid, key, value)
            self._say(self._orders_said())

    # ---- 给环境快照 ----

    def env(self) -> dict:
        from bll.order_assist import card as card_mod, flow

        if self._card is None or self._oid is None:
            return {}
        out = card_mod.env_payload(self._card, self._batches.get(self._oid) or None)
        part = flow.env_part(self._view) if self._view is not None else {}
        if out and part:
            out["flow"] = part
        return out
