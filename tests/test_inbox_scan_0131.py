"""收件箱后台「全查并补漏」（0.13.1；2026-10-04 用户在「照旧全查 / 全查并补漏 / 只查看得见的 / 点开才查」里选的）。

什么时候查、查哪些单不变；锁住补的那几处：
- 交给后台的顺序是**卡片的顺序**（屏幕上靠前的先核对），不是库里列出来的顺序；
- 一轮因 `scan.max_orders` 没轮到的变动单，后台停 `scan.continue_after_s` 秒**自己接着排**、直到排完；
  按了停止、关窗、换库、`AUTO` 关着都不排（计时器带代号，到点认不出就什么都不做）；
- 一时没读成（指纹只差 `|retry`）的单，`scan.retry_after_min` 分钟内**不自动重读**；资料变了照算，人点的不受限；
- 0.13.0 以前存的「没读成」（没有 `final` 那一格）**自动再读一次**，读完记成定了的；
- 新加的两格不进指纹（升级上来不整批重算）。

全部在临时库与假 worker 上跑，不碰真数据盘、不联网、不打真模型。
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from activity import inbox_board  # noqa: E402
from bll.ai import availability  # noqa: E402
from bll.inbox import ai_read, facts_store, service  # noqa: E402
from bll.inbox.config import INBOX_DEFAULTS, inbox_settings  # noqa: E402
from tests.test_inbox_perf_round import _seven  # noqa: E402
from tests.test_inbox_resources_offscreen import page  # noqa: E402,F401 - 同一个页面夹具


@pytest.fixture(scope="module", autouse=True)
def _app():
    return QApplication.instance() or QApplication([])


def _spin(seconds: float = 0.3) -> None:
    """让排着的计时器到点（接着排设成 0 秒，这里转一会儿事件循环）。"""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        time.sleep(0.01)


# ---------------------------------------------------------------- 交来的顺序 = 卡片的顺序

def test_the_background_check_goes_in_card_order(page, monkeypatch):
    """资源页交给后台的是卡片的顺序（`_order_rows`，屏幕上靠前的先核对），不是库里列出来的顺序。"""
    from bll.widgets import card_text

    real_sort = card_text.sort_orders
    monkeypatch.setattr(card_text, "sort_orders",
                        lambda orders, key=None, **kw: list(reversed(real_sort(orders, key, **kw))))
    got: list = []
    monkeypatch.setattr(page.inbox_board, "scan", lambda ids: got.append(list(ids)))
    page.refresh()
    want = [int(o["id"]) for o in page._order_rows]                    # noqa: SLF001
    assert len(want) >= 2 and got and got[-1] == want


# ---------------------------------------------------------------- worker：没轮到的交回去、冷却期内不排

def _worker_order(monkeypatch, ids, known, *, max_orders=30, cooling=(), force=()):
    ran: list = []

    class W(inbox_board.InboxWorker):
        def _one(self, conn, oid, *a):
            ran.append(oid)
            return False

    monkeypatch.setattr(service, "fingerprints", lambda conn, ids_, extra="": ({i: "new" for i in ids_}, {}))
    settings = inbox_settings({"scan": {"max_orders": max_orders}})
    monkeypatch.setattr("bll.inbox.config.inbox_settings", lambda cfg=None: settings)
    from bll.store import db

    conn = db.connect()
    try:
        w = W(ids, known=known, cooling=cooling, force=force)
        w._work(conn)                                                   # noqa: SLF001
    finally:
        conn.close()
    return w, ran


def test_orders_beyond_max_orders_are_handed_back_without_the_retry_marked(monkeypatch):
    w, ran = _worker_order(monkeypatch, [1, 2, 3, 4, 5],
                           {1: "old", 2: "old", 3: "old", 4: "new|retry", 5: "new"}, max_orders=2)
    assert ran == [1, 2]
    assert w.leftover == [3]                         # 4 只差 retry 记号不进这一串；5 指纹没变不算变动
    assert w.scan_cfg.get("max_orders") == 2


def test_a_cooling_order_is_skipped_unless_its_files_changed(monkeypatch):
    # 1：一时没读成、资料没变（已知 = 新指纹 + |retry），在冷却期 → 不排；2 一样但不在冷却期 → 排在最后
    # 3：在冷却期，但资料变了（已知那一份对不上新指纹）→ 照算
    w, ran = _worker_order(monkeypatch, [1, 2, 3, 4],
                           {1: "new|retry", 2: "new|retry", 3: "older|retry", 4: "old"}, cooling={1, 3})
    assert ran == [4, 2, 3] or ran == [4, 3, 2]
    assert 1 not in ran and set(ran) == {2, 3, 4}


def test_a_click_is_never_held_back_by_the_cooling(monkeypatch):
    _w, ran = _worker_order(monkeypatch, [1], {1: "new|retry"}, cooling={1}, force={1})
    assert ran == [1]


def test_a_non_positive_max_orders_still_makes_progress(monkeypatch):
    """写成负数时一轮也至少排一单：一单都不排的话，「接着排」交回的永远是同一批，原地打转。"""
    w, ran = _worker_order(monkeypatch, [1, 2, 3], {1: "old", 2: "old", 3: "old"}, max_orders=-1)
    assert ran == [1] and w.leftover == [2, 3]


# ---------------------------------------------------------------- 调度：接着排、冷却

def _board(monkeypatch, script):
    """`script(round_no, worker)` 决定这一轮交回什么（leftover / 一时没成）。"""
    monkeypatch.setattr(inbox_board, "AUTO", True)
    monkeypatch.setattr(inbox_board, "SYNC", True)
    monkeypatch.setattr(inbox_board, "db_key", lambda: "db-a")
    rounds: list = []

    class W(inbox_board.InboxWorker):
        def _execute(self):
            rounds.append({"ids": list(self._ids), "cooling": set(self._cooling), "force": set(self._force)})
            script(len(rounds), self)

    monkeypatch.setattr(inbox_board, "InboxWorker", W)
    return inbox_board.InboxBoard(), rounds


def test_leftover_orders_are_queued_again_by_themselves(monkeypatch):
    def script(n, w):
        w.scan_cfg = {"continue_after_s": 0}
        w.leftover = [3, 4] if n == 1 else []

    board, rounds = _board(monkeypatch, script)
    board.scan([1, 2, 3, 4])
    _spin()
    assert [r["ids"] for r in rounds] == [[1, 2, 3, 4], [3, 4]]
    assert not board.is_busy()


@pytest.mark.parametrize("after_first", ["stop", "shutdown", "switch_db", "auto_off"])
def test_nothing_is_queued_again_after_stop_close_or_db_switch(monkeypatch, after_first):
    def script(n, w):
        w.scan_cfg = {"continue_after_s": 0}
        w.leftover = [3, 4] if n == 1 else []

    board, rounds = _board(monkeypatch, script)
    board.scan([1, 2, 3, 4])                         # 第一轮跑完，接着排的计时器已经排上
    if after_first == "stop":
        board.stop()
    elif after_first == "shutdown":
        board.shutdown()
    elif after_first == "switch_db":
        monkeypatch.setattr(inbox_board, "db_key", lambda: "db-b")
    else:
        monkeypatch.setattr(inbox_board, "AUTO", False)
    _spin()
    assert [r["ids"] for r in rounds] == [[1, 2, 3, 4]]


def test_a_new_listing_supersedes_the_pending_continuation(monkeypatch):
    """新列的一批会把该核对的都交进来：上一批正等着「接着排」的那一串作废，不重复排一轮。"""
    def script(n, w):
        w.scan_cfg = {"continue_after_s": 0}
        w.leftover = [3, 4] if n == 1 else []

    board, rounds = _board(monkeypatch, script)
    board.scan([1, 2, 3, 4])
    board.scan([1, 2, 3, 4])                         # 计时器到点之前又列了一次
    _spin()
    assert [r["ids"] for r in rounds] == [[1, 2, 3, 4], [1, 2, 3, 4]]


def test_a_one_off_failure_cools_down_and_a_click_still_reads(monkeypatch):
    def script(n, w):
        w.scan_cfg = {"retry_after_min": 10, "continue_after_s": 0}
        if n == 1:
            w.retried.emit(1)                        # 第一轮：1 号一时没读成

    board, rounds = _board(monkeypatch, script)
    board.scan([1, 2])
    board.scan([1, 2])                               # 冷却期内再刷新：1 号交给 worker 时带着「在冷却」
    assert rounds[1]["cooling"] == {1}
    real = time.monotonic
    monkeypatch.setattr(inbox_board.time, "monotonic", lambda: real() + 11 * 60)
    board.scan([1, 2])                               # 过了 10 分钟：不再冷却
    assert rounds[2]["cooling"] == set()
    monkeypatch.setattr(inbox_board.time, "monotonic", real)
    board._retry_at[1] = real()                      # noqa: SLF001 - 又一时没成
    board.recheck(1)                                 # 人点的：不受冷却期管
    assert rounds[3]["force"] == {1} and 1 not in rounds[3]["cooling"]


def test_a_successful_read_leaves_the_cooling(monkeypatch):
    board, _rounds = _board(monkeypatch, lambda n, w: None)
    board._retry_at[7] = time.monotonic()           # noqa: SLF001

    class R:
        fingerprint = "abc"

        def chip(self):
            return "齐了", "ok"

        def tooltip(self):
            return ""

    board.put_result(7, R())
    assert 7 not in board._retry_at                  # noqa: SLF001


def test_cooling_zero_means_no_cooling(monkeypatch):
    def script(n, w):
        w.scan_cfg = {"retry_after_min": 0}
        if n == 1:
            w.retried.emit(1)

    board, rounds = _board(monkeypatch, script)
    board.scan([1])
    board.scan([1])
    assert rounds[1]["cooling"] == set()


# ---------------------------------------------------------------- worker：只有一时没成才进冷却期

@pytest.mark.parametrize("transient, expect", [(True, True), (False, False)])
def test_the_worker_reports_only_one_off_failures(tmp_path, monkeypatch, transient, expect):
    conn, oid, _loose = _seven(tmp_path)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    monkeypatch.setattr(ai_read, "read_one",
                        lambda *a, **k: ai_read.FileFacts(ok=False, note="连不上", retry=transient))
    got: list = []
    w = inbox_board.InboxWorker([oid], known={}, force=[oid])
    w.retried.connect(lambda o: got.append(o))
    w._work(conn)                                                       # noqa: SLF001
    assert (got == [oid]) is expect


# ---------------------------------------------------------------- 老的「没读成」自动再读一次

def test_old_failures_are_read_again_once_and_new_ones_are_final(tmp_path, monkeypatch):
    from bll.inbox import evidence

    conn, oid, loose = _seven(tmp_path)
    settings = inbox_settings()
    ver = int(settings.get("spec_version") or 1)
    data = evidence.load(conn, oid)
    by_id = {int(f["id"]): f for f in data.files}
    old, final, good = (by_id[i] for i in loose)
    # 0.13.0 以前存的「没读成」（没有 final）、0.13.1 起存的（有 final）、读成了的
    facts_store.put(conn, ai_read.fact_key(old), {"items": [], "note": "文件取不回来", "ok": False}, model="m",
                    spec_version=ver)
    facts_store.put(conn, ai_read.fact_key(final), {"items": [], "note": "模型这次没有按格式回答", "ok": False,
                                                     "final": True}, model="m", spec_version=ver)
    facts_store.put(conn, ai_read.fact_key(good), {"items": [], "note": "", "ok": True, "rev": ai_read.READER_REV},
                    model="m",
                    spec_version=ver)
    data = evidence.load(conn, oid)
    # `_seven` 里那张 DWG 2026-10-11 起也排进待读（图纸也交给 AI 读），这条看的是「没读成」那几份，把它滤掉
    todo, _n_old = ai_read.pending_files(conn, data, settings)
    assert [int(f["id"]) for f in todo if not ai_read.is_drawing(f)] == [int(old["id"])]   # 只有老的那份自动再读
    todo_all, _ = ai_read.pending_files(conn, data, settings, include_old=True)
    assert ({int(f["id"]) for f in todo_all if not ai_read.is_drawing(f)}
            == {int(old["id"]), int(final["id"])})                                   # 点「让 AI 读一遍」两份都读

    # 再读一次还是没读成（重来多半一样的那种）：记成定了的，之后不再自动读
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    monkeypatch.setattr(ai_read, "read_one", lambda *a, **k: ai_read.FileFacts(ok=False, note="模型这次没有按格式回答"))
    ai_read.read_order(conn, oid)
    data = evidence.load(conn, oid)
    stored = ai_read.known_facts(conn, data, settings, fresh=True)[ai_read.fact_key(old)]
    assert stored.get("ok") is False and stored.get("final") is True
    assert ai_read.pending_files(conn, data, settings)[0] == []


def test_a_fresh_one_off_failure_is_still_not_stored(tmp_path, monkeypatch):
    """一时没成（连不上）仍旧不存：老记录还在、还是没有 final，下一次照样自动再读（受调度的冷却期管）。"""
    from bll.inbox import evidence

    conn, oid, loose = _seven(tmp_path)
    settings = inbox_settings()
    ver = int(settings.get("spec_version") or 1)
    data = evidence.load(conn, oid)
    first = next(f for f in data.files if int(f["id"]) == loose[0])
    facts_store.put(conn, ai_read.fact_key(first), {"items": [], "note": "连不上模型服务", "ok": False}, model="m",
                    spec_version=ver)
    monkeypatch.setattr(availability, "llm_available", lambda *a, **k: (True, ""))
    monkeypatch.setattr(ai_read, "read_one", lambda *a, **k: ai_read.FileFacts(ok=False, note="连不上", retry=True))
    report = ai_read.read_order(conn, oid)
    assert report.retry
    data = evidence.load(conn, oid)
    stored = ai_read.known_facts(conn, data, settings, fresh=True)[ai_read.fact_key(first)]
    assert stored.get("ok") is False and not stored.get("final")


# ---------------------------------------------------------------- 指纹：新加的两格不进去

def test_the_two_new_scan_settings_never_touch_the_fingerprint():
    settings = inbox_settings()
    assert settings["scan"]["continue_after_s"] == INBOX_DEFAULTS["scan"]["continue_after_s"] == 5
    assert settings["scan"]["retry_after_min"] == INBOX_DEFAULTS["scan"]["retry_after_min"] == 10
    without = dict(settings, scan={"max_orders": settings["scan"]["max_orders"]})
    tuned = dict(settings, scan=dict(settings["scan"], continue_after_s=30, retry_after_min=60))
    tag = service.global_tag(settings, {}, True)
    assert tag == service.global_tag(without, {}, True) == service.global_tag(tuned, {}, True)
    assert service.global_tag(dict(settings, scan=dict(settings["scan"], max_orders=5)), {}, True) != tag
    assert inbox_board.CONTINUE_AFTER_S == INBOX_DEFAULTS["scan"]["continue_after_s"]
    assert inbox_board.RETRY_AFTER_MIN == INBOX_DEFAULTS["scan"]["retry_after_min"]


# ---------------------------------------------------------------- 独立复查补的几条

def test_a_changed_retry_marked_order_still_joins_the_continuation(monkeypatch):
    # 4：带着 |retry 记号，但资料又变了（已知那份对不上新指纹 + |retry）→ 照进接着排；5：只差记号 → 不进
    w, ran = _worker_order(monkeypatch, [1, 2, 3, 4, 5],
                           {1: "old", 2: "old", 3: "old", 4: "older|retry", 5: "new|retry"}, max_orders=2)
    assert ran == [1, 2] and w.leftover == [3, 4]


def _board_with_worker_that_finishes_later(monkeypatch):
    """worker 起跑后先不收尾（真线程那样），由用例决定什么时候 `_on_finished`。"""
    monkeypatch.setattr(inbox_board, "AUTO", True)
    monkeypatch.setattr(inbox_board, "SYNC", True)
    monkeypatch.setattr(inbox_board, "db_key", lambda: "db-a")
    rounds: list = []

    class W(inbox_board.InboxWorker):
        def start(self, *a):
            rounds.append(list(self._ids))
            self.scan_cfg = {"continue_after_s": 0}
            self.leftover = [3, 4] if len(rounds) == 1 else []

    monkeypatch.setattr(inbox_board, "InboxWorker", W)
    return inbox_board.InboxBoard(), rounds


def test_stop_then_a_click_does_not_revive_the_stopped_rounds_leftover(monkeypatch):
    board, rounds = _board_with_worker_that_finishes_later(monkeypatch)
    board.scan([1, 2, 3, 4])                         # 这一轮在跑
    board.stop()                                     # 按了停止
    board.recheck(9)                                 # 线程还没退，人又点进一单（`_stopped` 复位了）
    board._on_finished()                             # noqa: SLF001 - 停下的那一轮收尾
    board._on_finished()                             # noqa: SLF001 - 点的那一单收尾
    _spin()
    assert rounds == [[1, 2, 3, 4], [9]]


def test_a_new_listing_while_a_round_runs_drops_that_rounds_leftover(monkeypatch):
    board, rounds = _board_with_worker_that_finishes_later(monkeypatch)
    board.scan([1, 2, 3, 4])                         # 宽的那一批在跑
    board.scan([7])                                  # 人筛到了一家客户
    board._on_finished()                             # noqa: SLF001 - 宽的那一轮收尾：交回的 [3, 4] 作废
    board._on_finished()                             # noqa: SLF001 - [7] 那一轮
    _spin()
    assert rounds == [[1, 2, 3, 4], [7]]


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), "很快", None])
def test_a_bad_setting_falls_back_to_the_default(monkeypatch, bad):
    board, _rounds = _board(monkeypatch, lambda n, w: None)
    board._scan_cfg = {"continue_after_s": bad, "retry_after_min": bad}      # noqa: SLF001
    assert board._scan_number("continue_after_s", 5, 600) == 5             # noqa: SLF001
    assert board._scan_number("retry_after_min", 10, 1440) == 10           # noqa: SLF001


def test_an_old_failure_past_the_auto_read_window_is_not_called_unread(tmp_path, monkeypatch):
    """登记超过自动读天数的那份：老的「没读成」照失败说，不再算进「太老没自动读」。"""
    from bll.inbox import evidence

    conn, oid, loose = _seven(tmp_path)
    conn.execute("UPDATE files SET created_at = '2020-01-01 00:00:00' WHERE id = ?", (loose[0],))
    conn.commit()
    settings = inbox_settings()
    ver = int(settings.get("spec_version") or 1)
    data = evidence.load(conn, oid)
    first = next(f for f in data.files if int(f["id"]) == loose[0])
    facts_store.put(conn, ai_read.fact_key(first), {"items": [], "note": "文件取不回来", "ok": False}, model="m",
                    spec_version=ver)
    data = evidence.load(conn, oid)
    todo, n_old = ai_read.pending_files(conn, data, settings)
    assert loose[0] not in [int(f["id"]) for f in todo] and n_old == 0


def test_the_logic_version_moved_so_upgraded_machines_recompute_once():
    assert service.LOGIC_VERSION >= 2
