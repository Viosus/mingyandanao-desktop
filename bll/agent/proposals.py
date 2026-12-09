"""事件驱动的提议：导入资料之后收件箱判出缺重要项 / 有冲突、自动核对报出错误，程序把下一步写成一条待办（2026-11-08，agent 层第 3 步）。

由来：用户问「我们现在的项目可以定义为 agent 嘛？」时查出来的第三样缺的东西——收件箱判出缺重要项、核对报错、新文件进文件夹，
都只是变一下卡片颜色，明言AI 从不自己开口。拍板时说的是「明言AI 只许做一件事：起草下一步，落成一条待办或一张卡，人点了才执行」。
**2026-12-09 起订单文件夹里是例外**（用户：「理想情况是在订单文件夹里明言助手会自动弹出帮助用户查缺补漏…」）：进文件夹、
这一单有事要办时明言AI 那一栏自动打开、摆订单助手卡（`bll/order_assist`）；写进去的照旧要人点（卡上点值、确认卡片）。
这里的待办提议不变。

口径（别退回去）
----------------
- **只对人自己这一下引起的事提**：资源页导入完、收件箱对那一单当场核出的结论（`activity/orders_activity` 记着「刚导过哪几单」）；
  明言AI 里解析入库之后那一趟自动核对报出的错误（`bll/workflow/pipeline.after_import`）。后台扫全库的那一轮不提——一百多单一开机
  全提一遍就是噪音。
- **提议由程序照收件箱 / 核对的结论拼**（`from_inbox` / `from_check`），一个模型都不叫、一个数不编：缺哪几项照 `ItemResult.spec.label`
  写，错几处照核对记录写。字只是「要干的那件事」（待办本来就是这个）。
- **一单一种事只提一次**（`offer`）：账记在公司库 `form_drafts(form_key="agent-proposal", order_id=那一单)`，`values_json` =
  {谁: {键: 时间}}，键里带着缺的是哪几项——换了缺的项就是新的一件事；同一个人同一单同一件事不再提。零 DDL，老版本看不见这几行。
- 落成**手写待办**（`TodoFeed.add_manual`，登录着存服务器、手机也看得见；没登录落本机），字里带着是哪一单。待办没有跳转，人看了去做。
- 开关 `config/ai_routing.yaml` 的 `agent.proposals`（代码层缺省开）；外协人员不提（他没有待办页也没有明言AI）。

纯 bll、只用标准库；连接由调用方给（界面那边在后台线程上跑 `offer`）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass

#: `form_drafts.form_key`（一单一行，`order_id` = 那一单）
FORM_KEY = "agent-proposal"
KIND_INBOX = "inbox"
KIND_CHECK = "check"
#: 一条待办最多几个字（待办那一行要看得全）
TITLE_MAX = 120
#: 每人每单最多记多少条账（老的丢）
LEDGER_KEEP = 40


@dataclass(frozen=True)
class Proposal:
    kind: str
    key: str            # 去重键（同一个人同一单同一个键只提一次）
    title: str          # 待办那一句（数据：哪一单、要干什么）
    order_id: int

    def to_dict(self) -> dict:
        return {"kind": self.kind, "key": self.key, "title": self.title, "order_id": int(self.order_id)}


def enabled() -> bool:
    """`ai_routing.yaml` 的 `agent.proposals`；没写、读不出都算开。只认写明了关的。"""
    try:
        from bll.config import load_ai_routing_config

        agent = (load_ai_routing_config() or {}).get("agent") or {}
    except Exception:  # noqa: BLE001
        return True
    if not isinstance(agent, dict):
        return True
    value = agent.get("proposals", True)
    return value is not False and str(value).strip().lower() not in ("false", "no", "off", "0", "关")


def _who() -> str:
    """账记在谁名下：登录名；单机 / 没登录 = 本机。"""
    try:
        from bll.knowledge.sources import current_owner_name

        return current_owner_name() or "本机"
    except Exception:  # noqa: BLE001
        return "本机"


def _said(order: dict) -> str:
    from bll.store.order_ops import order_said

    return order_said({"order_no": (order or {}).get("order_no"), "customer": (order or {}).get("customer"),
                       "project_name": (order or {}).get("project_name") or (order or {}).get("project")})


def _title(text: str) -> str:
    one = " ".join(str(text or "").split())
    return one if len(one) <= TITLE_MAX else one[:TITLE_MAX - 1] + "…"


# ---------------------------------------------------------------- 从结论拼提议

def from_inbox(res, order: dict) -> Proposal | None:
    """收件箱这一单的结论 → 提议；只在缺重要的项、或有冲突时有（别的情形回 None，什么都不提）。

    `res` 是 `bll/inbox/service.InboxResult`；`order` 是订单那一行（order_no / customer / project_name）。"""
    if res is None or not getattr(res, "items", None) or getattr(res, "done", False) or getattr(res, "reading", False):
        return None
    oid = getattr(res, "order_id", None)
    if oid is None:
        return None
    from bll.inbox.checklist import CONFLICT, MISSING, PARTIAL

    tally = getattr(res, "tally", None)
    important = [r for r in res.items
                 if r.status in (MISSING, PARTIAL) and r.effective_required and getattr(r.spec, "important", False)]
    if tally is not None and getattr(tally, "important_missing", 0) and important and getattr(res, "files", None):
        labels = [str(r.spec.label or r.spec.key) for r in important]
        key = "inbox:important:" + ",".join(sorted(str(r.spec.key) for r in important))
        return Proposal(KIND_INBOX, key, _title(f"{_said(order)}：向客户要 {'、'.join(labels)}"), int(oid))
    conflicts = [r for r in res.items if r.status == CONFLICT]
    if conflicts:
        labels = [str(r.spec.label or r.spec.key) for r in conflicts]
        key = "inbox:conflict:" + ",".join(sorted(str(r.spec.key) for r in conflicts))
        return Proposal(KIND_INBOX, key, _title(f"{_said(order)}：{'、'.join(labels)} 两份资料说得不一样，核一下哪个对"),
                        int(oid))
    return None


def from_check(order: dict, order_id, errors: int) -> Proposal | None:
    """自动核对报出的错误数 → 提议；零处回 None。"""
    try:
        n = int(errors or 0)
        oid = int(order_id)
    except (TypeError, ValueError):
        return None
    if n <= 0:
        return None
    return Proposal(KIND_CHECK, f"check:errors:{n}", _title(f"{_said(order)}：核对出 {n} 处错误要处理"), oid)


# ---------------------------------------------------------------- 账

def _ledger(conn, order_id: int) -> tuple[dict, int | None]:
    row = conn.execute("SELECT id, values_json FROM form_drafts WHERE form_key = ? AND order_id = ?",
                       (FORM_KEY, int(order_id))).fetchone()
    if row is None:
        return {}, None
    try:
        raw = json.loads(row["values_json"] or "{}")
    except (TypeError, ValueError):
        raw = {}
    return (raw if isinstance(raw, dict) else {}), int(row["id"])


def already(conn, proposal: Proposal, who: str | None = None) -> bool:
    ledger, _id = _ledger(conn, proposal.order_id)
    mine = ledger.get(who or _who())
    return isinstance(mine, dict) and proposal.key in mine


def offer(conn, proposals, who: str | None = None) -> list[Proposal]:
    """过一遍账：没提过的记下、交回；提过的不交。自己提交。出错一条不交（账没记下就不提，免得明天又提一遍）。"""
    from bll import clock

    out: list[Proposal] = []
    who = who or _who()
    for p in [x for x in (proposals or ()) if isinstance(x, Proposal)]:
        try:
            ledger, db_id = _ledger(conn, p.order_id)
            mine = ledger.get(who) if isinstance(ledger.get(who), dict) else {}
            if p.key in mine:
                continue
            mine = dict(mine)
            mine[p.key] = clock.now_str()
            if len(mine) > LEDGER_KEEP:
                for old in sorted(mine, key=lambda k: mine[k])[:len(mine) - LEDGER_KEEP]:
                    mine.pop(old, None)
            ledger[who] = mine
            payload = json.dumps(ledger, ensure_ascii=False)
            if db_id is None:
                conn.execute("INSERT INTO form_drafts(form_key, order_id, title, values_json, updated_at) VALUES(?,?,?,?,?)",
                             (FORM_KEY, int(p.order_id), "", payload, clock.now_str()))
            else:
                conn.execute("UPDATE form_drafts SET values_json = ?, updated_at = ? WHERE id = ?",
                             (payload, clock.now_str(), db_id))
            conn.commit()
            out.append(p)
        except Exception as exc:  # noqa: BLE001 - 账没记下就不提
            import sys

            print(f"[agent] 提议的账没记下: {exc!r}", file=sys.stderr, flush=True)
            try:
                conn.rollback()
            except Exception:  # noqa: BLE001
                pass
    return out


def order_row(conn, order_id) -> dict:
    """拼提议要的那几格（没有这一单回空字典）。"""
    row = conn.execute("SELECT id, order_no, customer, project_name FROM orders WHERE id = ?", (int(order_id),)).fetchone()
    return dict(row) if row is not None else {}


def offer_inbox(conn, res, order: dict | None = None) -> list[Proposal]:
    """收件箱结论 → 过账 → 要提的那几条。"""
    if not enabled() or res is None:
        return []
    order = order or order_row(conn, getattr(res, "order_id", None))
    p = from_inbox(res, order)
    return offer(conn, [p]) if p is not None else []


def offer_check(conn, order_id, errors: int) -> list[Proposal]:
    """自动核对的错误数 → 过账 → 要提的那几条。"""
    if not enabled() or not errors:
        return []
    p = from_check(order_row(conn, order_id), order_id, errors)
    return offer(conn, [p]) if p is not None else []


def said(made: list) -> str:
    """底栏那一句（结果）：记了几条待办。"""
    n = len(made or [])
    if not n:
        return ""
    first = made[0].title if isinstance(made[0], Proposal) else str((made[0] or {}).get("title") or "")
    return f"已记一条待办：{first}" if n == 1 else f"已记 {n} 条待办：{first}…"
