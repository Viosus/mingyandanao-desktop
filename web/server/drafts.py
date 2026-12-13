"""合同草稿（电脑版 2026-10-21「收件齐了，后台先转一份合同草稿」）在网页版服务端的那一份——只给手机服务端用（2026-11-08）。

用户 2026-11-08 对手机那边拍板「没做的都做了」（手机的审单详情要有合同草稿）；**网页版界面上的合同草稿照旧不做**（2026-11-05 拍板：
自动调模型、服务器内存小）——这里只给本机的手机服务端经 `routers/mobile_bridge.py` 用，浏览器碰不到。

转法、要不要真转（指纹没变不重转、只转最近来过资料的、人自己转过就不转、没看价权限 / 模型用不上在调模型之前不转）、落在哪、
草稿说明（`draft.json`）全是电脑版那一份 `bll/formats/contract_draft.py`；这里只排队、跑、报状态：

- **一家厂整个进程一份**（同 `InboxHub`），挂 `AppState.drafts`。草稿落 `<data_root>/cache/contract_drafts/<库>/<单>/`，
  谁转的都是那一份（同电脑版一台机器一份）；看不到价的人碰不到（路由层拦：草稿上有单价金额）。
- **跑在 jobs 的重活池里**（`heavy=True`）：那台 ECS 只有 1.6G，`jobs.heavy_workers` 在那里是 1；转一份要取原件、调强模型、渲染。
  提交时 jobs 带着交它的那个人的上下文（看价闸门、更改记录、按人的模型配置都按他）。同一单排着 / 正在转时不再排第二件。
- **状态**（`state`）：排着 queued / 正在转 running / 有草稿 ready / 没转成 failed（`why`）/ 没有 none。有草稿的另交几点转好、
  每份的名字与还空着的格（`asks`）、原件变了没有（`contract_draft.is_stale`）。那一句照电脑版页签那一行（`view.draft_state_text`）。
- 进程重启：排着的那几件没了（同 jobs）；转好的草稿在盘上，`read_meta` 照读。
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

_LOG = logging.getLogger(__name__)

QUEUED, RUNNING, READY, FAILED, NONE = "queued", "running", "ready", "failed", "none"
#: 转的时候出错（`make` 本来永不抛；这是兜底）
BROKEN_SAID = "转这份合同的时候出错了。"


class DraftHub:
    """这一家厂的合同草稿：哪几单排着 / 正在转、这一进程里最近一次的结果（盘上的 `draft.json` 是正本）。"""

    def __init__(self, jobs) -> None:
        self._jobs = jobs
        self._lock = threading.Lock()
        self._active: dict[int, str] = {}
        self._last: dict[int, dict] = {}

    def active(self, order_id) -> str:
        with self._lock:
            return self._active.get(int(order_id), "")

    def request(self, owner: str, order_id, *, force: bool = False) -> bool:
        """排一件（`force` = 人点「重新转」：不看指纹、不看最近几天、不看人转过没有）。这一单已经排着 / 正在转回 False。"""
        oid = int(order_id)
        with self._lock:
            if oid in self._active:
                return False
            self._active[oid] = QUEUED

        def work(job):
            from bll.formats import contract_draft as cd
            from bll.store import db

            with self._lock:
                self._active[oid] = RUNNING
            made = None
            try:
                conn = db.connect()
                try:
                    made = cd.make(conn, oid, force=force, should_stop=job.should_stop)
                finally:
                    conn.close()
            except Exception:  # noqa: BLE001 - make 本来永不抛；连不上库之类的兜底
                _LOG.exception("合同草稿没转成 %s", oid)
            with self._lock:
                self._active.pop(oid, None)
                if made is None:
                    self._last[oid] = {"status": FAILED, "why": BROKEN_SAID}
                elif made.status in (READY, FAILED):
                    self._last[oid] = {"status": made.status, "why": str(made.why or "")}
                else:
                    self._last.pop(oid, None)       # skipped：没轮到转（齐了不够、太老、人转过……），不摆
            return {"status": made.status if made is not None else FAILED}

        try:
            self._jobs.submit(owner, "contract_draft", work, heavy=True)
        except Exception:
            with self._lock:
                self._active.pop(oid, None)
            raise
        return True

    def state(self, conn, order_id) -> dict:
        """这一单的草稿：{status, text, made_at, why, stale, answers_stale, files: [{name, asks, edited}]}。
        路径不交（服务器上的路径不出去）。"""
        from bll.formats import contract_draft as cd
        from bll.inbox import view

        oid = int(order_id)
        with self._lock:
            active = self._active.get(oid, "")
            last = dict(self._last.get(oid) or {})
        meta = cd.read_meta(oid) or {}
        files = [{"name": str(f.get("name") or ""), "asks": [str(a) for a in f.get("asks") or []],
                  "edited": bool(cd.edited_since_made(f))}
                 for f in meta.get("files") or [] if str(f.get("name") or "")]
        try:
            current = [int(r["id"]) for r in cd.originals(conn, oid)]
        except Exception:  # noqa: BLE001 - 判不出原件变没变就不判
            current = None
        stale = bool(cd.is_stale(meta, current)) if meta else False
        # 填完之后审单详情里人答的又改过（2026-12-12，`contract_draft.answers_stale`）：那一句后面接「审单详情改过」
        answers_stale = False
        if meta and meta.get("status") == READY:
            try:
                answers_stale = bool(cd.answers_stale(meta, *cd.answers_now(conn, oid)))
            except Exception:  # noqa: BLE001 - 判不出就不标
                answers_stale = False
        if active:
            status = active
        elif meta.get("status") in (READY, FAILED):
            status = str(meta["status"])
        else:
            status = str(last.get("status") or NONE)
        why = str(meta.get("why") or last.get("why") or "") if status == FAILED else ""
        text = "" if status == NONE else view.draft_state_text(
            {"status": status, "why": why, "made_at": meta.get("made_at") or "", "files": files, "stale": stale,
             "answers_stale": answers_stale})
        return {"status": status, "text": text, "made_at": str(meta.get("made_at") or ""), "why": why,
                "stale": stale, "answers_stale": answers_stale, "files": files}

    def file_path(self, order_id, name: str) -> Path | None:
        """草稿说明里记着的那一份（名字对得上、文件在、而且就在这一单的草稿目录里）；别的一律 None。"""
        from bll.formats import contract_draft as cd

        oid = int(order_id)
        meta = cd.read_meta(oid) or {}
        base = cd.draft_dir(oid).resolve()
        for f in meta.get("files") or []:
            if str(f.get("name") or "") != str(name or ""):
                continue
            path = Path(str(f.get("path") or "")).resolve()
            if path.is_file() and base in path.parents:
                return path
        return None

    def drop_file(self, order_id, name: str) -> None:
        """一份草稿存进本单了：从草稿里拿掉，旁边那份编号对照图一起；全拿完了连说明一起删
        （同电脑版 `activity/contract_drafts.DraftBoard.drop_file`）。"""
        from bll.formats import contract_draft as cd

        oid = int(order_id)
        path = self.file_path(oid, name)
        if path is None:
            return
        for gone in (str(path), cd.companion_of(path)):
            if not gone:
                continue
            try:
                Path(gone).unlink()
            except OSError:
                pass
        meta = cd.read_meta(oid)                 # 读的时候已经把不在了的那几份去掉
        if meta is not None and meta.get("files"):
            try:
                cd._write_meta(oid, meta)        # noqa: SLF001 - 同电脑版 drop_file：同一个功能的两半
            except OSError:
                pass
        else:
            cd.forget(oid)
            with self._lock:
                self._last.pop(oid, None)


__all__ = ["DraftHub", "QUEUED", "RUNNING", "READY", "FAILED", "NONE", "BROKEN_SAID"]
