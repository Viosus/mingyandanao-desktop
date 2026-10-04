"""业务阶段状态：从库里**算**出每一步做到哪儿了。

定位（2026-08-28 用户反馈第 9 条）：订单/核对/图纸本是线性流程，v0.1 却做成了八个
并列页面，用户在页面之间迷路。参照达芬奇（Media→Cut→Edit→Color→Deliver 按制作
顺序排列）改成五个阶段：**接单 → 格式 → 核对 → 报价 → 交付**
（「格式」是 2026-08-30 按用户第 11 条插进来的：手写件转成能核对的格式；
「图纸」阶段 2026-09-05 裁掉——用户：格式与图纸本是一个功能，把各种格式的表格和
图纸转成 Excel 与 CAD，格式页已覆盖）。

三条硬口径：

1. **阶段状态恒由本模块从库里算，不接受任何人写入**——尤其不接受 AI 写入。
   AI 可以带用户跳到某个阶段，但不能替用户宣布「这步做完了」（拍板：ui_action
   只能切页/定位/开表单）。完成与否只看库里有没有那份数据。
2. **纯 bll，零 Qt**（铁律 9）。角标是纯文字，不带图标（铁律 5）。
3. **算不出就如实说**，不猜、不用「大概完成」这种话（铁律 3）。定价表还没落地时
   报价阶段直说「定价模块尚未启用」，而不是假装通过。

`order_id` 为空时按全库算——v0.2 还没有「当前订单」的概念，先给出全局视图；
接单页做出订单选择器后传具体 id 即可，本模块无需改动。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

#: 阶段顺序就是业务顺序，别调整——阶段条按这个顺序画，「下一步」也按它推。
STAGE_ORDER = ("intake", "format", "check", "quote", "deliver")

STAGE_TITLES = {
    "intake": "接单",
    "format": "格式",
    "check": "核对",
    "quote": "报价",
    "deliver": "交付",
}

#: 阶段 → 承载它的页面。接单/报价页 P2 才落地，先落到最接近的现有页。
STAGE_PAGES = {
    "intake": "orders",
    "format": "format",
    "check": "check",
    "quote": "pricing",
    # v0.4 第 5 条：接单与交付分家——接单从链接文件夹拉取（订单页），
    # 交付输出到指定文件夹（交付页）
    "deliver": "deliver",
}

#: 状态取值：
#: - done     做完了
#: - active   当前该做这步
#: - pending  还没轮到（前面的没走完）
#: - blocked  卡住了，要人处理完才准往下
#: - skipped  **本单用不上这步**（如料单里压根没点名任何图号）
#:
#: skipped 是 2026-08-28 补的第五种：没有它，「这步无事可做」只能在 done（撒谎，
#: 铁律 3）和 active（把用户停在一个干不了任何事的阶段）之间二选一。它在推进上
#: 跟 done 一样被跳过，但不计入完成数、显示上也跟做完了区分开。
STATES = ("done", "active", "pending", "blocked", "skipped")

#: 推进时可以跳过的状态（轮到它时不停下来）
_PASSABLE = ("done", "skipped")


@dataclass
class StageState:
    key: str
    title: str
    state: str = "pending"
    #: 角标：短到能塞进标签里的一句，如「8 个错误」「46/48 已关联」。纯文字。
    badge: str = ""
    #: 详情：一句中文人话，鼠标悬停或底栏显示
    detail: str = ""
    #: 下一步该干什么（给底栏的引导用），空串表示没有建议
    next_hint: str = ""
    #: **这一步归哪个页面管**——阶段条靠它判断「用户正站在哪一步」。
    #: 这是阶段的身份，任何分支都不许改它（2026-08-28 踩过：当年的图纸阶段在缺料单
    #: 明细时把 page 改成 "orders" 去指导入口，结果站在那页时阶段条整条不亮）。
    page: str = ""
    #: 跳转参数（配 page 用）
    params: dict = field(default_factory=dict)
    #: 「下一步」按钮跳去哪页。空则跳 `page` 本身——引导的落点常常**不是**本阶段
    #: 的页面（缺料单时要去接单页导入），所以必须与 `page` 分开。
    next_page: str = ""
    #: 「下一步」的跳转参数（空则用 `params`）
    next_params: dict = field(default_factory=dict)

    @property
    def hint_target(self) -> tuple[str, dict]:
        """「下一步」按钮真正的落点。"""
        return (self.next_page or self.page, dict(self.next_params or self.params))

    @property
    def done(self) -> bool:
        return self.state == "done"


def _count(conn: sqlite3.Connection, sql: str, params: tuple = ()) -> int:
    row = conn.execute(sql, params).fetchone()
    return int(row[0]) if row else 0


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    from bll.store.dbapi import table_exists   # sqlite 查 sqlite_master，MySQL 查 information_schema

    return table_exists(conn, name)


def _where_order(order_id: int | None, column: str = "order_id") -> tuple[str, tuple]:
    """拼「限定某订单」的 WHERE 片段。order_id 为空 → 不限定（全库）。"""
    if order_id is None:
        return "", ()
    return f" WHERE {column} = ?", (order_id,)


# ------------------------------------------------------------------ 各阶段

def _stage_intake(conn: sqlite3.Connection, order_id: int | None) -> StageState:
    """接单：有订单 ∧ 有合同 ∧ 至少一份料单，三者齐了才算这步做完。"""
    st = StageState("intake", STAGE_TITLES["intake"], page=STAGE_PAGES["intake"])

    if order_id is None:
        orders = _count(conn, "SELECT COUNT(*) FROM orders")
        contracts = _count(conn, "SELECT COUNT(*) FROM contracts")
        lists = _count(conn, "SELECT COUNT(*) FROM material_lists")
    else:
        orders = _count(conn, "SELECT COUNT(*) FROM orders WHERE id = ?", (order_id,))
        contracts = _count(
            conn, "SELECT COUNT(*) FROM contracts WHERE order_id = ?", (order_id,))
        lists = _count(
            conn, "SELECT COUNT(*) FROM material_lists WHERE order_id = ?", (order_id,))

    if not orders:
        st.state = "active"
        # 2026-09-28 铁律 12：detail 会上屏（对话侧栏「当前：…」、首页待办），
        # 只说做到哪儿、卡在哪儿；「把…导进来就算…」「先处理…再往下走」「在…能找回」这类
        # 下一步与说明一律不接（下面各档同此）
        st.detail = "库里还没有订单。"
        st.next_hint = "导入第一份单据"
        st.params = {"focus": "import"}
        return st

    missing = []
    if not contracts:
        missing.append("合同")
    if not lists:
        missing.append("料单")
    if missing:
        st.state = "active"
        st.badge = f"缺{'、'.join(missing)}"
        st.detail = f"已有 {orders} 个订单，但还缺{'、'.join(missing)}。"
        st.next_hint = f"补上{'、'.join(missing)}"
        st.params = {"focus": "import"}
        return st

    st.state = "done"
    st.badge = f"{orders} 单"
    st.detail = f"已入库 {orders} 个订单、{contracts} 份合同、{lists} 份料单。"
    return st



def _stage_format(conn: sqlite3.Connection, order_id: int | None) -> StageState:
    """格式：手写/拍照的单据，有没有全部经人逐格核对完。

    判据（2026-08-30，按对抗核验订正后的七档）：
    - `wanted` = 需要人工核对的识别件数。**显式白名单**：doc_kind='handwritten'
      或 kind='image'。刻意不用 kind LIKE '%scan%'——那会把合同扫描件捞进来，
      而合同扫描件归 pdf_scan 那条链路管（有电子原件一律用原件，拍板口径）。
    - wanted == 0 → skipped：本单的单据都是电子原件，用不上这一步。
    - 有 review_status='rejected' → blocked（这一档要**先于**「核了一半」判，
      否则部分完成会把「有废件」盖过去）。
    - done_n < wanted → active，角标「done_n/wanted」。
    - done_n == wanted → done。
    每一档都显式给 detail——阶段底栏会把空 detail 直接拼进「当前：格式——」。
    """
    st = StageState("format", STAGE_TITLES["format"], page=STAGE_PAGES["format"])
    where, params = _where_order(order_id)
    base = ("FROM files" + (where + " AND" if where else " WHERE")
            + " (doc_kind = 'handwritten' OR kind = 'image')")

    wanted = _count(conn, "SELECT COUNT(*) " + base, params)
    if not wanted:
        st.state = "skipped"
        st.detail = "本单的单据都是电子原件，用不上格式转换这一步。"
        return st

    rejected = _count(conn, "SELECT COUNT(*) " + base
                      + " AND review_status = 'rejected'", params)
    if rejected:
        st.state = "blocked"
        st.badge = f"{rejected} 张废件"
        st.detail = f"有 {rejected} 张识别件被标记为不可用（照片太糊或不是料单）。"
        st.next_hint = "去整理页处理"
        return st

    done_n = _count(conn, "SELECT COUNT(*) " + base
                    + " AND review_status = 'done'", params)
    if done_n < wanted:
        st.state = "active"
        st.badge = f"{done_n}/{wanted}"
        st.detail = f"有 {wanted - done_n} 张手写/拍照单据还没人逐格核对完。"
        st.next_hint = "去整理页核对"
        st.next_page = "format"
        return st

    st.state = "done"
    st.badge = f"{wanted} 张"
    st.detail = f"{wanted} 张手写/拍照单据都已人工核对完毕。"
    return st


def _stage_check(conn: sqlite3.Connection, order_id: int | None) -> StageState:
    """核对：看最近一次核对运行。有 error 就是 blocked——错了不许往下走。"""
    st = StageState("check", STAGE_TITLES["check"], page=STAGE_PAGES["check"])

    where, params = _where_order(order_id)
    run = conn.execute(
        "SELECT id, passed, summary FROM check_runs" + where +
        " ORDER BY id DESC LIMIT 1", params
    ).fetchone()
    if run is None:
        st.state = "pending"
        # 2026-09-14：原先这里写「还没跑过核对。」+ 按钮「跑一次核对」，而核对页上
        # **早就没有这个按钮了**（2026-09-11 改成拖进框自动核对）。更糟的是按框核对
        # 按铁律不落库，于是核对页明明出了结论，阶段条却说「还没跑过」——两处打脸。
        # 行为不改（不落库这条锁着测试），改说辞：说清「留档」才算数，并指向真实的去处。
        # 括号里是原因（为什么核对页出过结论、这里仍说没有），不是下一步，留着
        st.detail = "这一单还没有留档的核对记录（按框比对的结果不写进数据库）。"
        st.next_hint = "去核对页把单据拖进框"
        return st

    # 已忽略的不算数（v0.4.1 用户右键忽略过的），但 detail 里如实带一句
    errors = _count(
        conn,
        "SELECT COUNT(*) FROM check_findings WHERE check_run_id = ?"
        " AND severity = 'error' AND dismissed = 0",
        (run["id"],))
    warnings = _count(
        conn,
        "SELECT COUNT(*) FROM check_findings WHERE check_run_id = ?"
        " AND severity = 'warning' AND dismissed = 0",
        (run["id"],))
    ignored = _count(
        conn,
        "SELECT COUNT(*) FROM check_findings WHERE check_run_id = ? AND dismissed = 1",
        (run["id"],))
    ignored_note = f"（另有 {ignored} 条已忽略）" if ignored else ""

    if errors:
        st.state = "blocked"
        st.badge = f"{errors} 个错误"
        st.detail = f"最近一次核对有 {errors} 个错误、{warnings} 条提醒。{ignored_note}"
        st.next_hint = "看看错在哪"
        st.params = {"focus": "errors"}
        return st

    if not run["passed"] and ignored:
        # 核对时有错误（所以 passed=0），但后来被用户逐条忽略掉了——
        # 忽略的意思就是「判过了，不算事」，不再挡推进；但要如实说明白。
        st.state = "done"
        st.badge = "已人工放行"
        st.detail = f"最近一次核对的错误都已忽略（共 {ignored} 条）；提醒还有 {warnings} 条。"
        return st

    if not run["passed"]:
        # 没有 error 却没通过：规则本身判了不通过，如实转述，不替它下结论
        st.state = "blocked"
        st.badge = "未通过"
        st.detail = (run["summary"] or "").strip() or "最近一次核对未通过。"
        st.next_hint = "看看核对结论"
        return st

    st.state = "done"
    st.badge = f"{warnings} 条提醒" if warnings else "通过"
    st.detail = (
        f"核对通过，另有 {warnings} 条提醒。" if warnings else "核对全部通过。")
    return st


def _stage_quote(conn: sqlite3.Connection, order_id: int | None) -> StageState:
    """报价：定价模块（P2）落地前如实说未启用，绝不假装通过。"""
    st = StageState("quote", STAGE_TITLES["quote"], page=STAGE_PAGES["quote"])

    where, params = _where_order(order_id)
    # 先数、数不出来再问表在不在（2026-10-04 卡顿与瘦身 W04）：quotes 在 `db._TABLES` 必需名单里，
    # SQLite 上 `ensure_schema` 必建、MySQL 上 `verify_schema` 缺它就连不上，所以正常库里它恒在——
    # 原先每算一次阶段都先问一趟 information_schema，公司库上白跑一个来回。
    # 表真不在（老库升级过来那一刻）只在报错这条路上才问，降级说法一字不变；表在而数不出就照原样抛。
    try:
        n = _count(conn, "SELECT COUNT(*) FROM quotes" + where, params)
    except Exception:
        if _table_exists(conn, "quotes"):
            raise
        st.state = "pending"
        st.detail = "定价模块尚未启用，暂时还不能在这里算价。"
        return st
    if not n:
        st.state = "active"
        st.detail = "还没出过报价。"
        st.next_hint = "算一次价"
        return st

    st.state = "done"
    st.badge = f"{n} 版"
    st.detail = f"已有 {n} 版报价。"
    return st


def _stage_deliver(conn: sqlite3.Connection, order_id: int | None) -> StageState:
    """交付：有没有真的产出过给车间/客户的文件。"""
    st = StageState("deliver", STAGE_TITLES["deliver"], page=STAGE_PAGES["deliver"])

    where, params = _where_order(order_id)
    n = _count(
        conn,
        "SELECT COUNT(*) FROM files" + (where + " AND" if where else " WHERE") +
        " doc_kind = 'export'", params)
    if not n:
        st.state = "active"
        st.detail = "还没导出过提料分单或任务单。"
        st.next_hint = "导出提料分单"
        return st

    st.state = "done"
    st.badge = f"{n} 份"
    st.detail = f"已导出 {n} 份交付文件。"
    return st


_BUILDERS = {
    "intake": _stage_intake,
    "format": _stage_format,
    "check": _stage_check,
    "quote": _stage_quote,
    "deliver": _stage_deliver,
}


# ------------------------------------------------------------------ 对外

def stage_states(
    conn: sqlite3.Connection, order_id: int | None = None
) -> list[StageState]:
    """算出各阶段（STAGE_ORDER，现为五个）的状态，按业务顺序返回。

    「当前阶段」的判定：**第一个还没做完的阶段**。前面卡住（blocked）时后面的
    一律置 pending——错着的数据往下走只会把错扩散出去（铁律 1）。
    """
    states = [_BUILDERS[key](conn, order_id) for key in STAGE_ORDER]

    blocked_at = -1
    for i, st in enumerate(states):
        if st.state == "blocked":
            blocked_at = i
            break

    if blocked_at >= 0:
        # 卡住那步之后的全部退回 pending，并说清为什么不往下走
        # （用不上的那步保持 skipped——它本来就不等谁）
        for st in states[blocked_at + 1:]:
            if st.state == "skipped":
                continue
            st.state = "pending"
            st.next_hint = ""
            if not st.detail:
                st.detail = f"「{states[blocked_at].title}」那一步卡住了。"
        return states

    # 没卡住：第一个走不过去的就是当前阶段，其余未完成的置 pending
    seen_active = False
    for st in states:
        if st.state in _PASSABLE:
            continue
        if not seen_active:
            st.state = "active"
            seen_active = True
        else:
            st.state = "pending"
            st.next_hint = ""
    return states


def current_stage(states: list[StageState]) -> StageState | None:
    """当前该做的那一步（blocked 优先于 active——卡住的最要紧）。"""
    for st in states:
        if st.state == "blocked":
            return st
    for st in states:
        if st.state == "active":
            return st
    return states[-1] if states else None


def summary_text(states: list[StageState]) -> str:
    """一句话总览，给底栏用。用不上的阶段单独说，不混进完成数里充数。"""
    done = sum(1 for s in states if s.done)
    skipped = [s.title for s in states if s.state == "skipped"]
    cur = current_stage(states)
    if cur is None:
        return "未提供"

    if all(s.state in _PASSABLE for s in states):
        tail = f"（「{'、'.join(skipped)}」本单用不上）" if skipped else ""
        return f"{len(states)} 个阶段全部走完{tail}。"

    tail = f" · 「{'、'.join(skipped)}」本单用不上" if skipped else ""
    return f"{done}/{len(states)} 步已完成 · 当前：{cur.title}——{cur.detail}{tail}"
