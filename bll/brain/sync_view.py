# -*- coding: utf-8 -*-
"""客户双端同步：页面上的字、清单窗上的字、两段后台活（2026-10-26 网页版第 2 期从电脑版挪进 bll）。

判据与写法在 `bll/brain/sync_customers.py`（读两边 / 算清单 / 照清单写，口径全在它的文件头）；这一份只放
「人看到的那一半」——原先分在两处：
- 客户页（`activity/customers_activity.py`）：「双端同步」那颗键、状态条上那几句、读与写两段后台活
  （`sync_read_job` / `sync_apply_job`：线程里自己开本机库、出错说人话）；
- 清单窗（`ui/widgets/brain/customer_sync_dialog.py`）：五个页签的名字、表头、两种下拉的几项、最上面那一行
  读到了多少、最下面那一行照现在的勾选会写多少、每一格摆什么。

网页版客户页与清单窗（`web/server/routers/customer_sync.py`、`web/client/src/components/CustomerSyncDialog.vue`）
摆的是同一份——改一句两边一起变。电脑版那两个模块转引这里的名字（`ca.SYNC_*`、`m.TAB_*`、`m.brief` 照旧取得到）。

窗上的字只有名字与数据（铁律 12）：页签名带条数、表头是名字、下拉项是名字；「读到：…」「要写：…」两行是数据。
服务器来的字上界面前一律过 `present.plain()`（这里拼出来的格子不预先剥：电脑版的格子在 `_item` 里剥，
网页版在接口里剥，同一次剥法；`brief` 里每个值本来就先剥过）。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from bll import errtext
from bll.brain.errors import BrainError
from bll.brain.present import plain
from bll.brain.sync_customers import COL_ZH, KIND_LOCAL_DUP, KIND_SERVER_DUP, PICK_LOCAL, PICK_SERVER

# ════════════════════════════════════════════════════════════════════ 客户页上的字

#: 「双端同步」图标键（2026-09-25 拍板「客户列表从明言大脑同步进本机表」；2026-10-03 改双向）
SYNC_LABEL = "双端同步"
SYNC_READING = "正在读两边的客户"
SYNCING = "正在同步客户"
SYNC_FAILED = "没同步成："
#: 同步正在跑时又叫了一次（那颗键此刻灰着）：结果
SYNC_RUNNING = "已经在同步客户了。"
#: 读好了、清单还没人看（人当时不在这一页）：结果 + 一颗打开清单的键（动作）
SYNC_READY = "两边的客户读好了，还没同步。"
SYNC_REVIEW_ACTION = "看清单"
#: 清单关掉、没点「同步」：结果
SYNC_DROPPED = "没同步：一个都没写。"
#: 读完一看两边已经一样（没有要人看的）：结果（与 bll 那一句同一句，`sync_customers.ALL_SAME`）
SYNC_NOTHING = "两边已经一样了。"
#: 读 / 写的时候状态条上那颗键（动作：读的时候停 = 一个都没写，写的时候停在手上这一家）
SYNC_STOP_ACTION = "停止"
#: 写的时候退出：退出确认框里那一句（只说正在做什么；2026-10-15 起「退出会停在手上这一家……」那半句删了）
SYNC_QUIT_TEXT = "正在双端同步客户，还没做完。"
#: 本机库打不开（连不上库之外的错：SQLite 抛的是 sqlite3.OperationalError）：异常名只进日志，这句上界面
#: （结果 + 原因；2026-09-28 铁律 12 起不接「请检查数据盘后重试 / 联系管理员」）
SYNC_DB_OPEN_FAILED = "本机数据库打不开，这一次没同步。"
#: 写本机客户表时出错（一批一提交：出错之前那几批已经写进去了，别说成「一个都没存」）
SYNC_DB_FAILED = "本机客户表写到一半出错了：出错之前那几批已经写进本机，后面的没同步。"

# ════════════════════════════════════════════════════════════════════ 清单窗上的字

TITLE = "双端同步"
SYNC_TEXT = "同步"
CANCEL_TEXT = "取消"

TAB_CANDIDATES = "可能是同一家"
TAB_SERVER_ONLY = "只在手机端"
TAB_LOCAL_ONLY = "只在电脑端"
TAB_CHANGES = "补格子"
TAB_CONFLICTS = "两边不一样"
#: 五个页签的先后（电脑版 QTabWidget 的先后、网页版页签的先后同一份）
TABS: Tuple[str, ...] = (TAB_CANDIDATES, TAB_SERVER_ONLY, TAB_LOCAL_ONLY, TAB_CHANGES, TAB_CONFLICTS)

#: 「是不是同一家」那一格的三项（值 → 字）
DECISIONS: Tuple[Tuple[str, str], ...] = (("", "未定"), ("same", "是同一家"), ("not_same", "不是"))
#: 「用哪边」那一格的三项（值与 `sync_customers.PICK_LOCAL / PICK_SERVER` 相同）
PICKS: Tuple[Tuple[str, str], ...] = (("", "不动"), (PICK_LOCAL, "用电脑端的"), (PICK_SERVER, "用手机端的"))
SIDE_ZH = {"local": "电脑端", "server": "手机端"}

HEAD_CANDIDATES = ("电脑端", "手机端", "依据", "是不是同一家")
HEAD_SERVER_ONLY = ("建到电脑端", "客户", "归属", "资料")
HEAD_LOCAL_ONLY = ("建到手机端", "客户", "资料", "建在谁名下")
HEAD_CHANGES = ("写", "电脑端客户", "手机端客户", "对上的依据", "哪一格", "写到", "原来", "改成")
HEAD_CONFLICTS = ("电脑端客户", "手机端客户", "对上的依据", "哪一格", "电脑端", "手机端", "上次同步时", "用哪边")

#: 资料那一格摆哪几样、按什么顺序
BRIEF_COLS = ("short_name", "contact", "mobile", "tax_no", "address", "bank", "bank_account", "customer_no")


def _col_zh(col: str) -> str:
    return COL_ZH.get(col, col)


def brief(fields: Dict[str, str]) -> str:
    """一家客户的资料摆成一行（数据）：有值的那几格「名 值」用全角空格隔开。"""
    parts = []
    for col in BRIEF_COLS:
        value = plain(fields.get(col) or "").strip()
        if value:
            parts.append(f"{_col_zh(col)} {value}")
    return "　".join(parts)


def tab_title(name: str, n: int) -> str:
    return f"{name}（{n}）"


def tab_counts(plan: Any, shown_candidates: int) -> Tuple[int, int, int, int, int]:
    """五个页签各有几条（与 `TABS` 同序）。「可能是同一家」数的是摆过的那几对（只增不减，见清单窗文件头）；
    不是管理员时「只在电脑端」恒 0（整个藏起来：销售只看得到自己名下的客户，往手机端建会多出别人名下早有的客户）。"""
    return (int(shown_candidates), len(plan.server_only), len(plan.local_only) if plan.admin else 0,
            len(plan.changes()), len(plan.conflicts()))


def head_text(plan: Any) -> str:
    """最上面那一行：读到了多少（数据）。"""
    server = f"手机端 {plan.server_total} 家" + ("" if plan.admin else "（这个账号名下的）")
    return f"读到：{server}，电脑端 {plan.local_total} 家。"


def totals_text(plan: Any, choices: Any) -> str:
    """最下面那一行：照现在的勾选与选择会写多少（数据）。"""
    ch = choices
    local_new = sum(1 for o in plan.server_only if ch.on(o.key, o.default_on))
    server_new = sum(1 for o in plan.local_only if plan.admin and ch.on(o.key, o.default_on))
    local_cells = server_cells = 0
    for c in plan.changes():
        if ch.on(c.key, True):
            if c.side == "local":
                local_cells += 1
            else:
                server_cells += 1
    left = 0
    for cf in plan.conflicts():
        pick = ch.picks.get(cf.key, "")
        if pick == PICK_SERVER:
            local_cells += len(cf.server_cells)
        elif pick == PICK_LOCAL:
            server_cells += len(cf.local_cells)
        else:
            left += 1
    text = (f"要写：电脑端新建 {local_new} 家、补改 {local_cells} 格；"
            f"手机端新建 {server_new} 家、补改 {server_cells} 格。")
    if left:
        text += f"两边不一样不动的 {left} 处。"
    undecided = len(plan.candidates)
    if undecided:
        text += f"还没认定的 {undecided} 对两边都不动。"
    return text


def linked_note(plan: Any, cand: Any) -> Tuple[str, str]:
    """这一对里已经对上了别的那一家：(电脑端那一格后面接的, 手机端那一格后面接的)。数据，不是说明。"""
    if cand.kind == KIND_LOCAL_DUP:
        pair = next((p for p in plan.pairs if p.sid == cand.sid), None)
        if pair is not None:
            return "", f"已对上电脑端「{pair.name}」"
    if cand.kind == KIND_SERVER_DUP:
        pair = next((p for p in plan.pairs if p.lid == cand.lid), None)
        if pair is not None:
            return f"已对上手机端「{pair.server_name}」", ""
        return "已对上手机端这个账号看不到的一家", ""
    return "", ""


def merge_shown(shown: List[Any], plan: Any) -> List[Any]:
    """「可能是同一家」那一页摆过的每一对（**只增不减**）：接上这一份清单里新冒出来的几对，原样回同一个 list。"""
    have = {c.key for c in shown}
    for cand in plan.candidates:
        if cand.key not in have:
            shown.append(cand)
            have.add(cand.key)
    return shown


def candidate_cells(plan: Any, cand: Any) -> Tuple[str, str, str, bool]:
    """「可能是同一家」那一页的一行：(电脑端那一格, 手机端那一格, 依据, 这一对还在不在现在的清单里)。
    还在的按现在的清单写（已对上了哪一家会变）；已经不成问题的那几对照摆过的样子写。"""
    current = {c.key: c for c in plan.candidates}
    shown = current.get(cand.key, cand)
    l_note, s_note = linked_note(plan, shown)
    lt = "\n".join(x for x in (shown.lf["name"], brief(shown.lf), l_note) if x)
    st = "\n".join(x for x in (shown.sf["name"], brief(shown.sf), s_note) if x)
    return lt, st, "、".join(shown.why), cand.key in current


def candidate_enabled(cand_key: Tuple[int, int], in_plan: bool, same: Sequence[Tuple[int, int]],
                      not_same: Any) -> bool:
    """那一对的下拉能不能选：认过的（是 / 不是）改得回来；没认过的只有还在清单里才能认（已经不成问题的灰掉）。"""
    decided = cand_key in same or cand_key in not_same
    return bool(decided or in_plan)


def one_side_cells(o: Any, *, local: bool) -> Tuple[str, str, str]:
    """「只在手机端」/「只在电脑端」一行勾选之后那三格（与 `HEAD_SERVER_ONLY` / `HEAD_LOCAL_ONLY` 第 2～4 列同序）。"""
    info = brief(o.fields)
    if local:
        return o.name, info, o.owner
    return o.name, o.owner, info


def change_cells(pair: Any, c: Any) -> Tuple[str, str, str, str, str, str, str]:
    """「补格子」一行勾选之后那七格（与 `HEAD_CHANGES` 第 2～8 列同序）。"""
    return (pair.name, pair.server_name, pair.how, _col_zh(c.col), SIDE_ZH[c.side], c.old, c.new)


def conflict_cells(pair: Any, cf: Any) -> Tuple[str, str, str, str, str, str, str]:
    """「两边不一样」一行下拉之前那七格（与 `HEAD_CONFLICTS` 前 7 列同序）。"""
    return (pair.name, pair.server_name, pair.how, _col_zh(cf.col), cf.local, cf.server, cf.base or "")


def read_progress_text(n: int, total: int) -> str:
    """读手机端的时候状态条上那一句（数据：读到第几家）。"""
    return f"{SYNC_READING}……手机端已读 {n}" + (f" / {total}" if total else "") + " 家"


#: 读完手机端、正在两两比的那一句
MATCHING_TEXT = f"{SYNC_READING}……正在对两边"


def writing_progress_text(done: int, total: int) -> str:
    return f"{SYNCING}……{done} / {total}"


# ════════════════════════════════════════════════════════════════════ 两段后台活


def _log(msg: str) -> None:
    print(f"[customers] {msg}", file=sys.stderr, flush=True)


def open_local_db() -> Any:
    """线程里开本机库（界面线程上的连接不许跨线程用）。失败一律变成 `BrainError`（中文一句话）：
    连不上库 / 没配好（`DbUnavailable`，消息已是人话）原样交出；别的（SQLite 的 OperationalError 这种）
    → `SYNC_DB_OPEN_FAILED`，异常名只进日志。"""
    from bll.store import db as _db
    from bll.store.dbapi import DbUnavailable

    try:
        return _db.connect()
    except DbUnavailable as exc:
        raise BrainError("server", errtext.said(exc)) from None
    except Exception as exc:  # noqa: BLE001 - SQLite 那条路抛的是 sqlite3.OperationalError，不是 OSError（复核 F9）
        _log(f"双端同步：开本机库出错：{type(exc).__name__}: {exc}")
        raise BrainError("server", SYNC_DB_OPEN_FAILED) from None


@dataclass
class SyncReview:
    """读好的两边与第一份清单（在线程里算好：认「像不像」要两两比，几百家乘几百家放在界面线程上会卡一下）。"""

    snapshot: Any
    plan: Any
    params: Any
    limits: Dict[str, int]


def sync_read_job(client: Any, cancel: Callable[[], bool], progress: Callable[[str], None]) -> SyncReview:
    """「双端同步」第一段（后台线程里）：读两边、算清单，**一个字不写**。
    服务器那边的 `BrainError` 原样往上抛（停下的是 `cancelled`）；本机库出错变成人话。"""
    from bll.brain.sync_customers import (
        CANCELLED_BEFORE_WRITE,
        build_plan,
        column_limits,
        load_params,
        read_snapshot,
    )
    from bll.store.dbapi import DbUnavailable

    conn = open_local_db()
    try:
        def said(n: int, total: int) -> None:
            progress(read_progress_text(n, total))

        snapshot = read_snapshot(conn, client, cancel=cancel, progress=said)
        if cancel():
            raise BrainError("cancelled", CANCELLED_BEFORE_WRITE)
        progress(MATCHING_TEXT)
        params, limits = load_params(), column_limits()
        plan = build_plan(snapshot, params=params, limits=limits, cancel=cancel)
        if cancel():
            raise BrainError("cancelled", CANCELLED_BEFORE_WRITE)
        return SyncReview(snapshot=snapshot, plan=plan, params=params, limits=limits)
    except BrainError:
        raise
    except DbUnavailable as exc:           # 共库中途断了：原因已是人话
        raise BrainError("server", errtext.said(exc)) from None
    except Exception as exc:  # noqa: BLE001 - 库错误：异常名只进日志
        _log(f"双端同步：读本机客户表出错：{type(exc).__name__}: {exc}")
        raise BrainError("server", SYNC_DB_OPEN_FAILED) from None
    finally:
        try:
            conn.close()
        except Exception:  # noqa: BLE001
            pass


def sync_apply_job(plan: Any, choices: Any) -> Callable[..., Any]:
    """「双端同步」第二段：照人在清单上的决定写两边（`apply_plan`），回 `ApplyResult`。
    手机端出错不抛（记在结果里）；跑这一段的账号与读清单时不是同一个 → `BrainError`（一个字没写）；
    本机库写到一半出错 → `SYNC_DB_FAILED`（发请求之前都提交过，出错之前做的已经在库里，那句话得说对），
    手机端那一半已经做了的接在后面说（复核：原先只怪本机库，手机端真改了的一个字不提）。"""

    def job(client: Any, cancel: Callable[[], bool], progress: Callable[[str], None]) -> Any:
        from bll.brain import sync_customers
        from bll.brain.sync_customers import SyncAborted
        from bll.store.dbapi import DbUnavailable

        conn = open_local_db()
        try:
            return sync_customers.apply_plan(conn, client, plan, choices, cancel=cancel,
                                             progress=lambda done, total: progress(writing_progress_text(done, total)))
        except BrainError:
            raise
        except SyncAborted as ab:
            done = ab.result.server_done_text()
            if isinstance(ab.cause, DbUnavailable):     # 共库中途断了：原因已是人话
                raise BrainError("server", f"{ab.cause}{done}") from None
            _log(f"双端同步：写本机库出错：{type(ab.cause).__name__}: {ab.cause}")
            raise BrainError("server", f"{SYNC_DB_FAILED}{done}") from None
        except DbUnavailable as exc:
            raise BrainError("server", errtext.said(exc)) from None
        except Exception as exc:  # noqa: BLE001 - 库错误：异常名只进日志
            _log(f"双端同步：写本机库出错：{type(exc).__name__}: {exc}")
            raise BrainError("server", SYNC_DB_FAILED) from None
        finally:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass

    return job


def applied_notice(result: Any) -> Tuple[str, bool]:
    """写的收尾那一句：(话, 要不要用警示的语气)。什么都没写时那一句由 bll 定（`ALL_SAME` 只在两边真没留着不一样的时候说）。"""
    message = str(getattr(result, "message", "") or "").strip() or SYNC_NOTHING
    warn = bool(getattr(result, "server_error", "") or getattr(result, "cancelled", False))
    return message, warn


def failed_notice(err: Any) -> str:
    """一段活没成的那一句：「没同步成：原因」。"""
    return f"{SYNC_FAILED}{getattr(err, 'message', '') or err}"


def read_stopped_notice(err: Any) -> str:
    """读的那一段被叫停：说 bll 给的那句（一个都没写）。"""
    return str(getattr(err, "message", "") or SYNC_DROPPED)
