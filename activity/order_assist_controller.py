"""订单助手的控制器（2026-12-09，`bll/order_assist`）：壳层里跟订单助手有关的逻辑全在这里，`MainWindow` 只留几行转调。

做四件事：
1. **跟着资源页那个文件夹拼卡**：资源页发 `folder_state_changed(单)`（进了文件夹、审单详情重算、合同预览拼好 / 在填、
   放进了已制合同；出了文件夹发 -1）→ 问它要「此刻的样子」（`assist_facts`，不连库）→ `card.build` → 摆进明言AI 那一格；
2. **自动打开 / 挂红点**（2026-12-09 拍板）：这一单有事要办、AI 栏没开着时——设置开着（`settings.auto_open`）、今天还没给这一单
   自动开过（`settings.seen_today`）、对话闲着（`ChatActivity.assist_idle`）、主窗口在最前面且不在后台运行，就打开右边 AI 栏
   （`open_ai_panel(focus=False)`，不抢光标）并记下「今天开过」；否则只给明言AI 键挂红点，人点开就灭；
3. **问模型要推荐**（拍板「每次弹出先问模型」）：卡片真摆在人眼前（AI 栏开着）、这一单还有要人办的项、这一次进文件夹还没问过
   ——在后台线程上读这家客户以前几单的值、`advise.advise_order`（缓存够用不问；演示模式 / 没配齐不问），回来按代号丢旧的；
   线程以主窗口为父，关窗时 `stop_child_threads` 请停、等停；
4. **卡上点的那几下**转给资源页现成的那几条路（`assist_pick` / `assist_answer` / `assist_excuse` / `assist_followup` /
   `assist_mark_complete` / `assist_fill_contract` / `assist_finalize` / `assist_push_erp`），那一句结果也写在对话底下那一行。

用不了的人（岗位用不了明言AI 或「订单助手」、外协人员、`agent.order_assist` 关着）卡片不摆、不自动开、不挂红点。
测试与自检 `settings.AUTO = False`：照样拼卡（用例要看），绝不自动打开 AI 栏。
"""

from __future__ import annotations

from PySide6.QtCore import QObject, QThread, Signal


class _AdviseWorker(QThread):
    """后台读这家客户以前几单的值，要的话再问一次模型要推荐（`advise.advise_order`，永不抛）。"""

    done = Signal(int, int, object, object)          # (代号, 单, 以前几单的值, 推荐或 None)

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
        self.done.emit(self._gen, int(getattr(self._res, "order_id", 0) or 0), history, advice)


class OrderAssistController(QObject):
    def __init__(self, window) -> None:
        super().__init__(window)
        self._win = window
        self._chat = window._chat
        self._orders = window._pages.get("orders")
        self._card_w = getattr(self._chat, "order_card", None)
        self._oid: int | None = None
        self._card = None
        self._history: dict = {}             # 单 → 以前几单的值
        self._advice: dict = {}              # 单 → 推荐（`advise.Advice`）
        self._asked: set = set()             # 这一次进文件夹已经问过模型的单
        self._loaded: set = set()            # 这一次进文件夹已经读过以前几单的单
        self._gen = 0
        self._worker: _AdviseWorker | None = None
        if self._orders is not None and hasattr(self._orders, "folder_state_changed"):
            self._orders.folder_state_changed.connect(self.on_folder_state)
        if self._card_w is not None:
            self._card_w.choice_picked.connect(self._on_choice)
            self._card_w.fill_requested.connect(self._on_fill)
            self._card_w.excuse_requested.connect(self._on_excuse)
            self._card_w.ask_ai.connect(self._on_ask_ai)
            self._card_w.action_requested.connect(self._on_action)
        if hasattr(self._chat, "order_changed") and self._orders is not None:
            self._chat.order_changed.connect(self._orders.on_order_changed_outside)

    # ---- 用不用得了 ----

    @staticmethod
    def usable() -> bool:
        from bll.auth import features, limits
        from bll.order_assist import settings

        try:
            if limits.is_outsourcer():
                return False
        except Exception:  # noqa: BLE001
            return False
        return settings.enabled() and features.allowed("chat") and features.allowed("chat.assist")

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
            # 进了另一个文件夹：这一次进文件夹还没问过、还没读过
            self._oid = oid
            self._asked.discard(oid)
            self._loaded.discard(oid)
            self._stop_worker()
        self.refresh()

    def refresh(self) -> None:
        """照此刻的样子重拼卡、决定开不开 / 挂不挂红点 / 问不问模型。"""
        from bll.order_assist import advise, card as card_mod, items as items_mod

        oid = self._oid
        if oid is None or self._orders is None:
            return
        res, facts = self._orders.assist_facts(oid)
        if facts is None:
            self._clear()
            return
        history = self._history.get(oid)
        advice = self._advice.get(oid)
        if advice is not None and res is not None:
            advice = advise.current(advice, items_mod.collect(res, history=history), history,
                                    items_mod.doc_sentences(res))
        self._card = card_mod.build(res, facts, history=history, advice=advice)
        if self._card_w is not None:
            self._card_w.show_card(self._card)
        self._decide()

    def _decide(self) -> None:
        from bll.order_assist import settings, stage as st

        card = self._card
        if card is None or self._oid is None:
            return
        visible = self.chat_visible()
        if card.attention and not visible:
            opened = False
            if (settings.AUTO and settings.auto_open() and not settings.seen_today(self._oid)
                    and self._chat.assist_idle() and self._window_in_front()):
                why = self._win.open_ai_panel(focus=False)
                opened = self.chat_visible()
                if opened:
                    settings.mark_seen(self._oid)
                elif why:
                    import sys

                    print(f"[order_assist] 没打开 AI 栏：{why}", file=sys.stderr, flush=True)
            self._set_dot(not opened)
            visible = opened
        else:
            self._set_dot(False)
        if card.stage == st.READING:
            return
        want_model = visible and card.stage == st.GAPS and self._oid not in self._asked
        want_history = self._oid not in self._loaded
        if (want_model or want_history) and self._worker is None:
            self._start_worker(want_model)

    def on_chat_visibility(self) -> None:
        """AI 栏开了 / 收了（壳层 `_sync_chrome_state` 转调）：开着就灭红点、该问模型就问；
        收了而这一单还有事要办，明言AI 键挂红点（2026-12-09 用户「一不小心关掉了助手界面」：关了得找得回来）。
        收起不算「自动开过」之外的又一次：不再自动打开，只挂红点。"""
        if self.chat_visible():
            self._set_dot(False)
            if self._card is not None:
                self._decide()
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
            self._asked.add(self._oid)
        worker = _AdviseWorker(self._gen, res, want_model, self._win)     # 以主窗口为父：关窗时 stop_child_threads 等它
        worker.done.connect(self._on_worker_done)
        worker.finished.connect(worker.deleteLater)
        self._worker = worker
        if want_model and self._card_w is not None:
            self._card_w.set_busy(True)
        worker.start()

    def _on_worker_done(self, gen: int, oid: int, history, advice) -> None:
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

    # ---- 卡上点的那几下 ----

    def _say(self, said) -> None:
        if isinstance(said, str) and said and hasattr(self._chat, "show_hint"):
            self._chat.show_hint(said)

    def _orders_said(self) -> str:
        return self._orders.last_said() if hasattr(self._orders, "last_said") else ""

    def _on_choice(self, key: str, value: str) -> None:
        if self._oid is not None:
            self._orders.assist_pick(self._oid, key, value)
            self._say(self._orders_said())

    def _on_fill(self, key: str) -> None:
        if self._oid is not None:
            self._orders.assist_answer(self._oid, key)
            self._say(self._orders_said())

    def _on_excuse(self, key: str) -> None:
        if self._oid is not None:
            self._orders.assist_excuse(self._oid, key)
            self._say(self._orders_said())

    def _on_ask_ai(self, _key: str, label: str) -> None:
        from bll.order_assist import text as TX

        said = self._chat.prefill_input(TX.ASK_AI_TEXT.format(label=label))
        self._say(said)

    def _on_action(self, action: str) -> None:
        o = self._orders
        handlers = {"copy_ask": o.assist_followup, "complete": o.assist_mark_complete,
                    "fill": o.assist_fill_contract, "refill": o.assist_fill_contract,
                    "final": o.assist_finalize, "erp": o.assist_push_erp}
        fn = handlers.get(action)
        if fn is None:
            return
        said = fn()
        self._say(said if isinstance(said, str) and said else self._orders_said())

    # ---- 给环境快照 ----

    def env(self) -> dict:
        from bll.order_assist import card as card_mod

        if self._card is None or self._oid is None:
            return {}
        return card_mod.env_payload(self._card)
