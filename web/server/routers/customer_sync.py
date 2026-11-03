"""客户页的「双端同步」（2026-10-26 网页版第 2 期），照电脑版 `activity/customers_activity.py` 那一段与清单窗
`ui/widgets/brain/customer_sync_dialog.py`：手机端（明言大脑服务器）⇄ 本厂公司库的 `customers` 表。

判据与写法一个字不在这里：读两边 / 算清单 / 照清单写在 `bll/brain/sync_customers.py`（口径全在它的文件头，那七条与两轮
复核一条不少），页面与清单窗上的字、每一格摆什么、两段后台活（线程里自己开本机库、出错说人话）在 `bll/brain/sync_view.py`
——电脑版与这里调的是同一份。这里只做电脑版界面线程上做的那几件：

- **先读、再看、点了才写**：`POST read` 起一件后台任务读两边、算第一份清单，一个字不写；读好了这一份（快照 + 清单 +
  人认过的几对）记在服务端内存里，按「这一次登录的会话」分（公司|账号|会话），换了账号、重新登录都是另一份，
  上一个人的清单不会摆给下一个人；`POST decide` 每认一对就拿同一份快照重算（不联网，「像不像」比过的记在快照上）；
  `POST totals` 照现在的勾选与选择说会写多少；`POST close` 点「同步」才起写的那一段（`sync=false` = 关掉，一个都没写）。
- **读完没有要人看的不弹清单**：同一件任务里接着照缺省写一趟（只补记对应关系，不改任何一格；人没看过清单，没勾的不记成
  「人没勾」），同电脑版。
- **「只在电脑端的建到手机端」只有管理员能做**：判据在快照上（`/api/me` 的 membership），不是管理员时那一页整个是空的，
  写的那一段也不建（`sync_customers.build_plan` / `apply_plan` 自己就守着）。
- **写的结果永远不丢**：两段活收尾时把那一句话记在这一份里（`notice`），浏览器跟着任务的就当场摆，切走了的回到客户页时摆，
  摆过了 `POST ack` 清掉。停在半路也照样有那一句（任务器在叫停之后会把结果当「已停下」丢掉，所以话不放在任务结果里）。
- 正在读或写的时候再点「双端同步」只回一句「已经在同步客户了。」；读好了还没看的时候再点 = 丢掉那一份、重读（隔久了的清单
  不拿来写）。写完调 `invalidate_stages()`（本机客户表变了，侧栏角标下一次重算）。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from web.server.deps import WebUser, current_user
from web.server.features import require_feature

# 岗位用不了「双端同步」（`customers.sync`，2026-11-02）的人：这一套接口（含 meta）403、照实说一句；浏览器那颗键也不摆
router = APIRouter(dependencies=[Depends(require_feature("customers.sync"))])

#: 读好了没人看的那一份最多留多久（秒）；在读 / 在写的不清
KEEP_S = 6 * 3600
#: 五个页签的键（与 `sync_view.TABS` 同序）
TAB_KEYS = ("candidates", "server_only", "local_only", "changes", "conflicts")

_LOCK = threading.Lock()
_STATES: Dict[str, "SyncState"] = {}


@dataclass
class SyncState:
    """一份同步（一次登录的会话一份）。`phase`：空 / reading / review / writing。"""

    phase: str = ""
    job_id: str = ""
    gen: int = 0
    review: Any = None
    plan: Any = None
    same: List[Tuple[int, int]] = field(default_factory=list)
    not_same: set = field(default_factory=set)
    shown: list = field(default_factory=list)
    notice: Optional[dict] = None
    touched: float = field(default_factory=time.time)
    lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def drop_review(self) -> None:
        self.review = None
        self.plan = None
        self.same = []
        self.not_same = set()
        self.shown = []


def _key(user: WebUser) -> str:
    return f"{user.key}|{user.sid_hash}"


def _state(user: WebUser) -> SyncState:
    now = time.time()
    with _LOCK:
        for k in [k for k, s in _STATES.items()
                  if s.phase not in ("reading", "writing") and now - s.touched > KEEP_S]:
            del _STATES[k]
        st = _STATES.get(_key(user))
        if st is None:
            st = _STATES[_key(user)] = SyncState()
        st.touched = now
        return st


def reset_for_tests() -> None:
    """测试之间清掉进程里记着的那几份。"""
    with _LOCK:
        _STATES.clear()


# ════════════════════════════════════════════════════════════════════ 人在清单上做的决定


class ChoiceBody(BaseModel):
    ticks: Dict[str, bool] = {}
    picks: Dict[str, str] = {}


class DecideBody(ChoiceBody):
    lid: int
    sid: int
    value: str = ""


class CloseBody(ChoiceBody):
    sync: bool = False


def _choices(st: SyncState, body: ChoiceBody, *, reviewed: bool = True):
    """浏览器交来的勾选与选择 → `Choices`（选择只认那两样；认定「不是」的以服务端记着的为准）。"""
    from bll.brain.sync_customers import PICK_LOCAL, PICK_SERVER, Choices

    ticks = {str(k): bool(v) for k, v in (body.ticks or {}).items()}
    picks = {str(k): str(v) for k, v in (body.picks or {}).items() if v in (PICK_LOCAL, PICK_SERVER)}
    return Choices(ticks=ticks, picks=picks, not_same=set(st.not_same), reviewed=reviewed)


def _plain(text: Any) -> str:
    from bll.brain.present import plain

    return plain(text or "")


def _view(st: SyncState, choices: Any) -> dict:
    """清单窗要摆的全部（字与判据都出自 `sync_view`，同电脑版那扇窗）。格子里的字过一遍 `plain`（服务器来的自由文本）。"""
    from bll.brain import sync_view as sv

    plan = st.plan
    counts = sv.tab_counts(plan, len(st.shown))
    tabs = [{"key": key, "name": name, "title": sv.tab_title(name, n), "count": n}
            for key, name, n in zip(TAB_KEYS, sv.TABS, counts)]
    candidates = []
    for cand in st.shown:
        lt, srv, why, in_plan = sv.candidate_cells(plan, cand)
        decision = "same" if cand.key in st.same else ("not_same" if cand.key in st.not_same else "")
        candidates.append({"lid": cand.lid, "sid": cand.sid, "local": _plain(lt), "server": _plain(srv),
                           "why": _plain(why), "decision": decision,
                           "enabled": sv.candidate_enabled(cand.key, in_plan, st.same, st.not_same)})

    def one_side(items, local: bool) -> list:
        return [{"key": o.key, "on": bool(o.default_on),
                 "cells": [_plain(x) for x in sv.one_side_cells(o, local=local)]} for o in items]

    changes = [{"key": c.key, "on": True, "cells": [_plain(x) for x in sv.change_cells(pair, c)]}
               for pair in plan.pairs for c in pair.changes]
    conflicts = [{"key": cf.key, "cells": [_plain(x) for x in sv.conflict_cells(pair, cf)]}
                 for pair in plan.pairs for cf in pair.conflicts]
    return {"head": sv.head_text(plan), "tabs": tabs, "candidates": candidates,
            "server_only": one_side(plan.server_only, False),
            "local_only": one_side(plan.local_only, True) if plan.admin else [],
            "changes": changes, "conflicts": conflicts, "totals": sv.totals_text(plan, choices)}


def _need_review(st: SyncState) -> None:
    from bll.brain.sync_view import SYNC_DROPPED

    if st.phase != "review" or st.plan is None or st.review is None:
        raise HTTPException(status_code=409, detail=SYNC_DROPPED)


# ════════════════════════════════════════════════════════════════════ 两段后台活


def _finish(st: SyncState, gen: int, text: str, tone: str, *, phase: str = "") -> bool:
    """一段活收尾：还是这一代的才动（重读过、关掉过的那一份不管）。回动没动。"""
    with st.lock:
        if st.gen != gen:
            return False
        st.phase = phase
        st.notice = {"text": text, "tone": tone} if text else None
        if phase != "review":
            st.drop_review()
        return True


def _applied(st: SyncState, gen: int, result: Any) -> dict:
    from bll.brain.sync_view import applied_notice
    from web.server.routers.badges import invalidate_stages

    text, warn = applied_notice(result)
    invalidate_stages()
    _finish(st, gen, text, "warn" if warn else "info")
    return {"stage": "applied", "text": text, "tone": "warn" if warn else "info"}


def _apply_with(st: SyncState, gen: int, client: Any, plan: Any, choices: Any, job) -> dict:
    """照清单写（`sync_view.sync_apply_job`）。`BrainError` 一律说「没同步成：原因」（含账号变了那一句、库写到一半那一句）。"""
    from bll.brain import sync_view as sv
    from bll.brain.errors import BrainError

    try:
        result = sv.sync_apply_job(plan, choices)(client, job.should_stop, lambda text: job.progress(text=text))
    except BrainError as err:
        text = sv.failed_notice(err)
        _finish(st, gen, text, "warn")
        return {"stage": "failed", "text": text, "tone": "warn"}
    return _applied(st, gen, result)


def _read_job(state: Any, st: SyncState, gen: int):
    def run(job) -> dict:
        from bll.brain import sync_view as sv
        from bll.brain.errors import BrainError
        from web.server import brain

        try:
            client = brain.client(state)
        except BrainError as err:
            text = sv.failed_notice(err)
            _finish(st, gen, text, "warn")
            return {"stage": "failed", "text": text, "tone": "warn"}
        try:
            try:
                review = sv.sync_read_job(client, job.should_stop, lambda text: job.progress(text=text))
            except BrainError as err:
                if getattr(err, "kind", "") == "cancelled":
                    text, tone = sv.read_stopped_notice(err), "info"
                else:
                    text, tone = sv.failed_notice(err), "warn"
                _finish(st, gen, text, tone)
                return {"stage": "failed", "text": text, "tone": tone}
            if not review.plan.has_work():
                # 没有要人看的：照缺省写一趟（只会补记对应关系，不改任何一格）；人没看过清单，没勾的不记成「人没勾」
                with st.lock:
                    if st.gen != gen:
                        return {"stage": "dropped"}
                    st.phase = "writing"
                job.progress(text=f"{sv.SYNCING}……")
                return _apply_with(st, gen, client, review.plan, None, job)
            with st.lock:
                if st.gen != gen:
                    return {"stage": "dropped"}
                st.review = review
                st.plan = review.plan
                st.same, st.not_same = [], set()
                st.shown = sv.merge_shown([], review.plan)
                st.phase = "review"
                st.notice = None
            return {"stage": "review"}
        except Exception:
            # 意外（bug）：别让这一份卡在「正在读」——任务器会把原因说成一句人话
            _finish(st, gen, "", "info")
            raise
        finally:
            client.close()

    return run


def _apply_job(state: Any, st: SyncState, gen: int, plan: Any, choices: Any):
    def run(job) -> dict:
        from bll.brain import sync_view as sv
        from bll.brain.errors import BrainError
        from web.server import brain

        try:
            client = brain.client(state)
        except BrainError as err:
            text = sv.failed_notice(err)
            _finish(st, gen, text, "warn")
            return {"stage": "failed", "text": text, "tone": "warn"}
        try:
            return _apply_with(st, gen, client, plan, choices, job)
        except Exception:
            _finish(st, gen, "", "info")
            raise
        finally:
            client.close()

    return run


# ════════════════════════════════════════════════════════════════════ 接口


@router.get("/customer_sync/meta")
def meta(user: WebUser = Depends(current_user)) -> dict:
    """键与窗上的名字、几句结果（同电脑版，出自 `sync_view`）。"""
    from bll.brain import sync_view as sv

    return {
        "label": sv.SYNC_LABEL, "title": sv.TITLE, "sync": sv.SYNC_TEXT, "cancel": sv.CANCEL_TEXT,
        "stop": sv.SYNC_STOP_ACTION, "review_action": sv.SYNC_REVIEW_ACTION,
        "said": {"reading": f"{sv.SYNC_READING}……", "syncing": f"{sv.SYNCING}……", "running": sv.SYNC_RUNNING,
                 "ready": sv.SYNC_READY, "dropped": sv.SYNC_DROPPED},
        "tabs": [{"key": k, "name": n} for k, n in zip(TAB_KEYS, sv.TABS)],
        "heads": {"candidates": list(sv.HEAD_CANDIDATES), "server_only": list(sv.HEAD_SERVER_ONLY),
                  "local_only": list(sv.HEAD_LOCAL_ONLY), "changes": list(sv.HEAD_CHANGES),
                  "conflicts": list(sv.HEAD_CONFLICTS)},
        "decisions": [{"value": v, "text": t} for v, t in sv.DECISIONS],
        "picks": [{"value": v, "text": t} for v, t in sv.PICKS],
    }


@router.get("/customer_sync/state")
def get_state(user: WebUser = Depends(current_user)) -> dict:
    """这一份同步现在在哪一步：正在读 / 正在写（跟哪件任务）、读好了等人看、有没有一句还没摆的结果。"""
    st = _state(user)
    with st.lock:
        return {"phase": st.phase, "job": st.job_id if st.phase in ("reading", "writing") else "",
                "waiting": st.phase == "review" and st.plan is not None, "notice": st.notice}


@router.post("/customer_sync/ack")
def ack(user: WebUser = Depends(current_user)) -> dict:
    st = _state(user)
    with st.lock:
        st.notice = None
    return {"ok": True}


@router.post("/customer_sync/read")
def read(request: Request, user: WebUser = Depends(current_user)) -> dict:
    """「双端同步」第一段：起一件后台任务读两边、算清单（一个字不写）。连不上明言大脑就把原因当结果说，不起任务。"""
    from bll.brain import sync_view as sv
    from bll.brain.errors import BrainError
    from web.server import brain

    state = request.app.state.brain
    st = _state(user)
    with st.lock:
        if st.phase in ("reading", "writing"):
            return {"started": False, "text": sv.SYNC_RUNNING, "tone": "info", "job": st.job_id}
    try:
        brain.client(state).close()          # 会话、地址、断网开关这几道先过一遍（同电脑版 `_sync_button_reason`）
    except BrainError as err:
        return {"started": False, "text": sv.failed_notice(err), "tone": "warn"}
    with st.lock:
        if st.phase in ("reading", "writing"):
            return {"started": False, "text": sv.SYNC_RUNNING, "tone": "info", "job": st.job_id}
        st.drop_review()                     # 读好了还没看的那一份：丢掉、重读
        st.notice = None
        st.phase = "reading"
        st.gen += 1
        gen = st.gen
    job = state.jobs.submit(user.key, "customer_sync_read", _read_job(state, st, gen))
    with st.lock:
        if st.gen == gen:
            st.job_id = job.id
    return {"started": True, "job": job.id, "text": f"{sv.SYNC_READING}……", "tone": "info"}


@router.post("/customer_sync/review")
def review(body: ChoiceBody, user: WebUser = Depends(current_user)) -> dict:
    """读好的那一份清单（照现在的勾选与选择说会写多少）。"""
    st = _state(user)
    with st.lock:
        _need_review(st)
        return _view(st, _choices(st, body))


@router.post("/customer_sync/decide")
def decide(body: DecideBody, user: WebUser = Depends(current_user)) -> dict:
    """认一对（`same` / `not_same` / 空串 = 未定），拿同一份快照重算清单（同电脑版 `_on_decide`：按认定的先后记）。"""
    from bll.brain import sync_view as sv
    from bll.brain.sync_customers import build_plan

    st = _state(user)
    with st.lock:
        _need_review(st)
        key = (int(body.lid), int(body.sid))
        if key not in {c.key for c in st.shown}:
            raise HTTPException(status_code=400, detail=sv.SYNC_DROPPED)
        if key in st.same:
            st.same.remove(key)
        st.not_same.discard(key)
        if body.value == "same":
            st.same.append(key)
        elif body.value == "not_same":
            st.not_same.add(key)
        r = st.review
        st.plan = build_plan(r.snapshot, same=st.same, not_same=st.not_same, params=r.params, limits=r.limits)
        sv.merge_shown(st.shown, st.plan)
        return _view(st, _choices(st, body))


@router.post("/customer_sync/totals")
def totals(body: ChoiceBody, user: WebUser = Depends(current_user)) -> dict:
    from bll.brain import sync_view as sv

    st = _state(user)
    with st.lock:
        _need_review(st)
        return {"totals": sv.totals_text(st.plan, _choices(st, body))}


@router.post("/customer_sync/close")
def close(body: CloseBody, request: Request, user: WebUser = Depends(current_user)) -> dict:
    """清单窗关了：点了「同步」就起写的那一段，没点就什么都不写（同电脑版 `finish_sync_review`）。"""
    from bll.brain import sync_view as sv

    state = request.app.state.brain
    st = _state(user)
    with st.lock:
        if not body.sync:
            if st.phase == "review":
                st.phase = ""
                st.drop_review()
            return {"started": False, "text": sv.SYNC_DROPPED, "tone": "info"}
        _need_review(st)
        plan, choices = st.plan, _choices(st, body)
        st.phase = "writing"
        st.gen += 1
        gen = st.gen
        st.notice = None
    job = state.jobs.submit(user.key, "customer_sync_apply", _apply_job(state, st, gen, plan, choices))
    with st.lock:
        if st.gen == gen:
            st.job_id = job.id
    return {"started": True, "job": job.id, "text": f"{sv.SYNCING}……", "tone": "info"}
