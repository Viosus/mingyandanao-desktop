# -*- coding: utf-8 -*-
"""明言AI 读写明言大脑服务器（客户页、会话记录页那一份数据）的工具处理函数（2026-10-14）。

由来
----
用户 2026-10-14 拍板：「明言AI 要能用应用里所有的工具」「删除要放开到所有」。在此之前对话里**一个读
明言大脑服务器的工具都没有**（`config/prompt_chat.md` 只许模型带人去客户页 / 会话记录页看），而客户、
会后待办、复盘纪要全在那台服务器上。本模块只写处理函数；工具注册（`bll/ai/tools.py` 的 ToolSpec、描述、
`needs_db=False`、写操作的确认卡片）由主会话做。

六个工具 + 两个确认卡预览
------------------------
只读（模型调了当场执行）：
- `brain_customers(conn, args)`：列客户（`keyword` 可空，服务器同时搜名称、简称、联系人姓名与电话；`limit` 缺省 20）；
- `brain_customer(conn, args)`：一家客户的详情 + 复盘摘要（`customer_recap`：未完成的会后待办、他关心的、
  我承诺的、没谈定的、关系线索、最近谈到的）+ 最近几场挂在这家名下的记录；
- `brain_meetings(conn, args)`：列会话记录（`customer_id` / `keyword` 可空，`limit` 缺省 20）。服务器的列表
  **不认关键词**，有关键词时本机在取回来的那一批（最多一页 500 场）里按 `present.matches` 筛，并照实说筛了几场；
- `brain_meeting(conn, args)`：一场记录的详情（状态、纪要、会后待办、要点、成交信号、高亮、订单信息、复盘点评……
  有什么给什么），整份超过 `MAX_CHARS` 字就把长段落与长列表截到开头、并说截了。
写（主会话先弹确认卡，用户点了确认才调）：
- `brain_customer_delete(conn, args)`：删手机端那家客户（客户页「删除客户」走的同一个 `BrainClient.delete_customer`）；
- `brain_meeting_delete(conn, args)`：删一场记录（会话记录页「删除这场录音」走的同一个 `BrainClient.delete_meeting`）。
确认卡预览（主会话弹卡之前调，每一行以「动的是：」或「删掉之后：」开头；查不到返回空列表，绝不抛）：
- `preview_brain_customer_delete(conn, args)`、`preview_brain_meeting_delete(conn, args)`。

口径（照 CLAUDE.md「客户与会话记录走明言大脑服务器」那一条与 docs/claude/平台/22，别改松）
------------------------------------------------------------------------------------------
- **拿客户端只走 `BrainClient.from_login()`**（`_new_client`，测试换掉它）：断网开关 → 地址没配 / 写坏 → 主机不在
  授权名单 → 本机身份（`session.current_session` → `current_identity()`，原因照搬 `why_not`），前三样不过一次请求都
  不发；判据一份都不在这里另写。
- **只有 401 算登录失效**（`BrainError.needs_login`：没会话与 401）；超时、502、连不上都只说连不上 / 太久没回应，
  原话就是 `bll/brain/errors.py` 那几句。
- 服务器回来的自由文本（客户名、联系人、纪要、待办……）一律过 `present.plain()`，**另外剥掉 HTML 标签**
  （`_TAG_RE`）：`plain()` 只剥 emoji 与 Markdown、不剥 HTML（CLAUDE.md 那条第 ④ 款自己写着），而写操作的
  结果与预览会印在对话页的确认卡上——那几个标签是 Qt 缺省的 AutoText，`<b>` 会被当富文本画出来。
- 认不出的状态码说人话（`present.status_label` 给「未知状态」），不显示原码；缺值写「未提供」（铁律 3）。
- **录音时长只对现场实时录音、已经正常结束的给**（`present.recording_length_text`，P8a 规矩 ④）；列表上不给。
- 读的结果是 `json.dumps(..., ensure_ascii=False)`；读失败、参数不对是一句中文（只回给模型）。
  写的结果会印到确认卡上，按铁律 12 **只说结果与原因**（「已删除客户「X」。」「没删成：原因」），不接下一步。
- 异常类名只进 stderr（`_log`），给人的是中文（铁律 6）。处理函数在工作线程里跑，**不碰任何 Qt**，bll 不 import
  ui / activity（铁律 9）；`conn` 一律不用（主会话注册时标 `needs_db=False`，传 None）。

删除那两条照着界面那条路
------------------------
- 删客户：客户页 `customers_activity.delete_customer` 删之前只查「正在写」「本机登录失效」两样（后一样就是
  `from_login` 那道闸），确认框正文是 `delete_body`「删除客户「X」？删了手机和电脑上都不再显示。」——预览的
  「删掉之后：」照这句写，再补两条对着服务器代码核过的事实：服务器是软删、挂在它名下的会话记录还在；本工具只动
  服务器，本机合同用的「客户资料」（`customers` 表）那一份不动（双端同步也不会把它建回手机端）。
  **同公司看得见、删不了**（2026-10-08 服务器放开「同公司都看全部客户」，改删照旧只认归属人与管理员，别人的回 404
  「客户不存在或已删除」）：删的那一步回 404 时再读一次这家，读得到就照实说「在 X 名下，只有归属人和管理员能删」，
  不把那句「不存在」当原因转给人（读不到才是真不在了）。
- 删记录：会话记录页 `meetings_activity.delete` 先拦「这一场的录音正从这台电脑上传」（`visit_list.UPLOADING_LINE`），
  确认框「删掉这场录音？删了找不回来。」。服务器（`routers/meetings.py::delete_meeting`）软删这一场、**真删录音原件**；
  销售删自己已共享给运营的场回 409「这场已经共享给运营了，先撤回共享再删」，删别人的 403——原话照转。
  还在「录音中 / 录音超时已停」、或者只存在手机上还没上传（share_state=local）的场，预览多一行
  「之后再传上来的录音收不进来」（手机上没传完的录音，这一场删了之后服务器不收）。
- **已知缺口：拿不到界面上「正在从这台电脑上传」的状态**。那是会话记录页内存里的 `_uploading`（页面状态，bll 够不着）。
  从服务器上看，正在从这台电脑上传的那一场是 `mode=imported`、`status=recording`、`has_audio=False`——可手机上导入还没
  传完的、从这台电脑传断了的也是这个样子，后两种界面上都许删，所以这里**不按形状拦**，只在预览里说「之后再传上来的
  录音收不进来」。真在传时删掉，界面那一趟上传会撞 404、照它自己的收尾说「那一场已经不在了」。要真拦，得由界面层
  把那一页的 `_uploading` 交给主会话、在弹卡之前判（本模块不做）。
- 超时 / 断连（`maybe_sent` 为真：请求可能已经到了服务器）落在**删的那一步**时说「不确定删掉没有」，落在删之前
  读那一家的那一步时照常说「没删成」（那时什么都还没删）。

做不到 / 没做的
--------------
- 会话记录列表**一律只见自己录的**（服务器口径，管理员也一样），列表与客户详情里的「最近的记录」都照实写明；
  团队共享（archive）没接。
- 写操作做完之后客户页 / 会话记录页上手的列表是旧的，要等它们下次刷新（页面状态由界面层管，这里通知不到）。
- `DEFAULT_LIMIT` / `MAX_CHARS` / `RECENT_MEETINGS` 写在本模块（同 `bll/ai/web_tools.MAX_CHARS` 的做法）；
  要进配置得加 `config/brain.example.yaml` 一段，本模块落地时只许动这一个文件。
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

from bll.brain import present
from bll.brain.client import MEETINGS_LIMIT_MAX, BrainClient
from bll.brain.errors import FALLBACK_MSG, BrainError

#: 列表缺省列几条
DEFAULT_LIMIT = 20
#: 详情（一家客户 / 一场记录）交回给模型最多多少字，超了截到开头并说截了
MAX_CHARS = 4000
#: 客户详情里「最近的记录」列几场
RECENT_MEETINGS = 5

UNKNOWN = present.UNKNOWN

#: HTML 标签（`plain()` 不剥它；确认卡上的标签是 AutoText，`<b>` 会被画成粗体）
_TAG_RE = re.compile(r"</?[A-Za-z][^<>]*>")

#: 删掉一家客户之后（照客户页删除确认框 `delete_body` 那句，再补两条核过的事实，见文件头）
AFTER_CUSTOMER_DELETE = ("删掉之后：手机和电脑上都不再显示（服务器上挂在它名下的会话记录还在，"
                         "本机「客户资料」里的那一份不动）")
#: 删掉一场记录之后（照会话记录页删除确认框「删了找不回来」，服务器真删录音原件）
AFTER_MEETING_DELETE = "删掉之后：这场的录音原件一起删掉，找不回来；手机和电脑上都不再显示这场记录"
#: 还在录 / 录音超时已停的场：手机上没传完的块，删了之后服务器不收
_STILL_UPLOADING_STATUSES = ("recording", "stopped")

#: 截断的几档：(一段文字最多几个字, 一张清单最多几条)，从宽到窄一档一档试
_SHRINK_STEPS: Tuple[Tuple[int, int], ...] = (
    (1000, 30), (500, 15), (250, 10), (120, 6), (60, 4), (30, 2))
#: 整块去掉时，「截断」那一格最多点几块的名字（多了说「等」，免得那一句自己就把字数顶满）
_DROPPED_NAMED = 5


def _log(msg: str) -> None:
    print(f"[ai.brain_tools] {msg}", file=sys.stderr, flush=True)


# ── 取值 ─────────────────────────────────────────────────────────────────

def _untag(text: str) -> str:
    return _TAG_RE.sub("", text or "").strip()


def _t(value: Any) -> str:
    """服务器的一格自由文本 → 纯文字（过 `present.plain()`、剥 HTML 标签）；没有值是空串。"""
    if value is None or isinstance(value, bool):
        return ""
    return _untag(present.plain(str(value)))


def _v(value: Any) -> str:
    """同 `_t`，空的写「未提供」。"""
    return _t(value) or UNKNOWN


def _when(value: Any) -> str:
    """服务器时间戳 → 精确到分钟；没有写「未提供」。"""
    return _untag(present.minute_label(value)) or UNKNOWN


def _dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def _id_arg(args: Any, key: str) -> Optional[int]:
    """参数里的编号 → 正整数；没给、给的不是编号（含布尔）→ None。字符串「12」「#12」也认。"""
    value = args.get(key) if isinstance(args, dict) else None
    if isinstance(value, bool):
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if isinstance(value, str):
        text = value.strip().lstrip("#").strip()
        value = int(text) if text.isdigit() else None
    if isinstance(value, int) and value > 0:
        return value
    return None


def _limit_arg(args: Any) -> int:
    """`limit` → [1, 服务器一页最多几条]；没给或认不出 → `DEFAULT_LIMIT`。"""
    value = args.get("limit") if isinstance(args, dict) else None
    n: Optional[int] = None
    if isinstance(value, bool):
        n = None
    elif isinstance(value, int):
        n = value
    elif isinstance(value, float) and value.is_integer():
        n = int(value)
    elif isinstance(value, str) and value.strip().lstrip("-").isdigit():
        n = int(value.strip())
    if n is None:
        return DEFAULT_LIMIT
    return max(1, min(MEETINGS_LIMIT_MAX, n))


def _text_arg(args: Any, key: str) -> str:
    value = args.get(key) if isinstance(args, dict) else None
    return value.strip() if isinstance(value, str) else ""


# ── 客户端 ────────────────────────────────────────────────────────────────

def _new_client() -> BrainClient:
    """按本机登录状态建客户端（判据全在 `BrainClient.from_login`，见文件头）。测试换掉这一个。"""
    return BrainClient.from_login()


def _call(job: Callable[[BrainClient], Any]) -> Tuple[Any, Optional[BrainError]]:
    """建客户端、跑 job、关客户端。失败一律交回 `BrainError`（中文原因），不抛；类名只进日志。"""
    try:
        client = _new_client()
    except BrainError as err:
        return None, err
    except Exception as exc:  # noqa: BLE001 - 建客户端这一步漏出来的（配置读坏……）不许原样冒上去
        _log(f"建明言大脑客户端出错：{type(exc).__name__}: {exc}")
        return None, BrainError("server", FALLBACK_MSG)
    try:
        return job(client), None
    except BrainError as err:
        return None, err
    except Exception as exc:  # noqa: BLE001 - 库里漏出来的异常一律说人话
        _log(f"取明言大脑的数据时漏出一个没翻译的异常：{type(exc).__name__}: {exc}")
        return None, BrainError("server", FALLBACK_MSG)
    finally:
        client.close()


def _why(err: Any) -> str:
    """BrainError 的那句中文（服务器原话已在 errors 里过过 plain，这里再剥一道 HTML 标签）。"""
    return _untag(str(getattr(err, "message", "") or "")) or FALLBACK_MSG


def _read_failed(err: Any) -> str:
    return f"没取到明言大脑的数据：{_why(err)}"


# ── 截断 ─────────────────────────────────────────────────────────────────

def _shrink(obj: Any, cap: int, items: int) -> Any:
    if isinstance(obj, str):
        return obj if len(obj) <= cap else obj[:cap] + "……"
    if isinstance(obj, list):
        head = [_shrink(x, cap, items) for x in obj[:items]]
        if len(obj) > items:
            head.append(f"（后面还有 {len(obj) - items} 条没给）")
        return head
    if isinstance(obj, dict):
        return {k: _shrink(v, cap, items) for k, v in obj.items()}
    return obj


def _fit(out: Dict[str, Any], keep: int, limit: int = MAX_CHARS) -> Dict[str, Any]:
    """整份超过 `limit` 字时：先一档一档把长段落、长清单截到开头；还不够就从后往前去掉整块
    （前 `keep` 个键是抬头，不去）。截过就在最前面加一格「截断」说清楚截了什么。"""
    total = len(_dump(out))
    if total <= limit:
        return out
    head = f"这一份一共约 {total} 字，超过 {limit} 字，长段落与长清单只给了开头"
    for cap, items in _SHRINK_STEPS:
        trial = {"截断": head + "。", **_shrink(out, cap, items)}
        if len(_dump(trial)) <= limit:
            return trial
    cap, items = _SHRINK_STEPS[-1]
    body = _shrink(out, cap, items)
    keys = list(body.keys())
    dropped: List[str] = []

    def note() -> str:
        if not dropped:
            return head + "。"
        names = list(reversed(dropped))        # 按原来的先后
        shown = "、".join(names[:_DROPPED_NAMED]) + (" 等" if len(names) > _DROPPED_NAMED else "")
        return head + f"；后面 {len(names)} 块整块没给：{shown}。"

    while len(keys) > keep and len(_dump({"截断": note(), **body})) > limit:
        key = keys.pop()
        body.pop(key, None)
        dropped.append(key)
    return {"截断": note(), **body}


# ── 客户 ─────────────────────────────────────────────────────────────────

def _customer_row(c: Any) -> Dict[str, Any]:
    primary = c.primary_contact
    return {
        "id": c.id,
        "名称": _v(c.name),
        "简称": _v(c.short_name),
        "主联系人": _v(primary.name) if primary is not None else UNKNOWN,
        "电话": _v(primary.phone) if primary is not None else UNKNOWN,
        "联系人数": len(c.contacts),
        "归属人": _v(c.owner_username),
        "最近联系": _when(c.last_contact_at),
        "最近更新": _when(c.updated_at),
    }


def brain_customers(conn: Any, args: dict) -> str:  # noqa: ARG001 - 不碰库：needs_db=False
    """列手机端（明言大脑）的客户。args：keyword（可空）、limit（缺省 20，最多一页 500）。"""
    keyword = _text_arg(args, "keyword")
    limit = _limit_arg(args)
    page, err = _call(lambda cl: cl.list_customers(q=keyword, limit=limit))
    if err is not None:
        return _read_failed(err)
    rows = [_customer_row(c) for c in page.items[:limit]]
    total = page.total
    out: Dict[str, Any] = {}
    if keyword:
        out["关键词"] = keyword
    out["客户"] = rows
    out["列出"] = len(rows)
    out["服务器一共"] = total if total is not None else UNKNOWN
    if not rows:
        out["说明"] = (f"没有找到和「{keyword}」匹配的客户。" if keyword
                     else "明言大脑上没有这个账号看得见的客户。")
    elif total is not None and total > len(rows):
        out["说明"] = f"服务器一共 {total} 家，这里列了前 {len(rows)} 家（按最近联系排）。"
    return _dump(out)


def _contact_row(p: Any) -> Dict[str, Any]:
    return {
        "姓名": _v(p.name),
        "职务": _v(p.role),
        "决策角色": _v(p.decision_role),
        "主联系人": "是" if p.is_primary else "否",
        "电话": _v(p.phone),
        "微信": _v(p.wechat),
        "备注": _v(p.note),
    }


def _recap_text(item: Any) -> str:
    text = _t(item.text)
    meta = _untag(present.recap_item_meta(item))
    out = text + (f"（{meta}）" if meta else "")
    if not item.is_verbatim:
        out += f"（{present.NOT_VERBATIM_NOTE}）"
    return out


def _recap_block(recap: Any, err: Any) -> Any:
    if err is not None:
        return f"没取到：{_why(err)}"
    if present.recap_scanned(recap) == 0:
        return present.RECAP_NONE_SCANNED
    titles = present.RECAP_TITLES
    empty = present.RECAP_EMPTY
    scanned = present.recap_scanned(recap)
    todos = []
    for card in recap.todos_open:
        payload = card.payload if isinstance(card.payload, dict) else {}
        todos.append({
            "待办": _t(card.title) or "（这条待办没有标题）",
            "记录编号": card.meeting_id if card.meeting_id is not None else UNKNOWN,
            "日期": _untag(present.recap_todo_meta(card)) or UNKNOWN,
            "时间要求": _v(payload.get("due_text")),
        })
    block: Dict[str, Any] = {"看了几场已复盘的记录": scanned if scanned is not None else UNKNOWN}
    block[titles["todos_open"]] = todos or empty["todos_open"]
    for key in ("concerns", "promises", "open_questions", "cues"):
        lines = [_recap_text(x) for x in getattr(recap, key)]
        block[titles[key]] = [x for x in lines if x] or empty[key]
    topics = [{"记录编号": t.meeting_id if t.meeting_id is not None else UNKNOWN,
               "时间": _when(t.started_at), "议题": _v(t.title), "详情": _v(t.detail)}
              for t in recap.recent_topics]
    if topics:
        block["最近谈到的"] = topics
    return block


def _uploading_here(mid: Any) -> Dict[str, Any]:
    """这一场正从这台电脑上传（会话记录页交到 `bll/brain/upload_state` 的那一份，2026-10-14 用户「这台电脑正在上传的状态
    还是要显示的」）：有就多一格「这台电脑上」，没有就什么都不加。"""
    from bll.brain import upload_state

    line = upload_state.line_for(mid)
    return {"这台电脑上": line} if line else {}


def _meeting_brief(m: Any) -> Dict[str, Any]:
    return {"id": m.id, "标题": _v(m.title), "时间": _when(m.started_at),
            "状态": present.status_label(m.status, m.share_state, m.mode), **_uploading_here(m.id)}


def brain_customer(conn: Any, args: dict) -> str:  # noqa: ARG001 - 不碰库：needs_db=False
    """一家手机端客户的详情 + 复盘摘要 + 最近几场挂在这家名下的记录。args：customer_id（必填）。"""
    cid = _id_arg(args, "customer_id")
    if cid is None:
        return "参数缺失：customer_id（手机端客户的编号，brain_customers 列得出来）"

    def job(cl: BrainClient) -> Tuple[Any, Any, Any, Any, Any]:
        customer = cl.get_customer(cid)
        recap = recap_err = recent = recent_err = None
        try:
            recap = cl.customer_recap(cid)
        except BrainError as err:
            if err.needs_login:
                raise
            recap_err = err
        try:
            recent = cl.list_meetings(customer_id=cid, limit=RECENT_MEETINGS)
        except BrainError as err:
            if err.needs_login:
                raise
            recent_err = err
        return customer, recap, recap_err, recent, recent_err

    res, err = _call(job)
    if err is not None:
        return _read_failed(err)
    c, recap, recap_err, recent, recent_err = res
    out: Dict[str, Any] = {
        "id": c.id,
        "名称": _v(c.name),
        "简称": _v(c.short_name),
        "客户类型": _v(c.company_type),
        "企业性质": _v(c.enterprise_nature),
        "行业": _v(c.industry),
        "人员规模": _v(c.staff_size_text),
        "来源渠道": _v(c.source_channel),
        "地址": _v(c.address),
        "税号": _v(c.tax_no),
        "开户银行": _v(c.bank_name),
        "银行账号": _v(c.bank_account),
        "账期/信用备注": _v(c.credit_note),
        "归属人": _v(c.owner_username),
        "建档时间": _when(c.created_at),
        "最近更新": _when(c.updated_at),
        "最近联系": _when(c.last_contact_at),
    }
    keep = len(out)
    out["联系人"] = [_contact_row(p) for p in c.contacts] or "没有联系人"
    out["复盘摘要"] = _recap_block(recap, recap_err)
    if recent_err is not None:
        out["最近的记录（你录的）"] = f"没取到：{_why(recent_err)}"
    else:
        rows = [_meeting_brief(m) for m in recent.items[:RECENT_MEETINGS]]
        out["最近的记录（你录的）"] = rows or "你录的记录里没有挂在这家名下的"
    return _dump(_fit(out, keep))


# ── 会话记录 ──────────────────────────────────────────────────────────────

def _kind_of(m: Any) -> str:
    if m.is_phone:
        return present.PHONE_RECORDING
    return {"note": present.NOTE_TAG, "imported": present.IMPORTED_TAG,
            "realtime": "现场录音"}.get(str(m.mode or ""), UNKNOWN)


def _meeting_row(m: Any) -> Dict[str, Any]:
    return {
        "id": m.id,
        "标题": _v(m.title),
        "目的": _v(m.visit_purpose),
        "客户": _untag(present.customer_name_for(m)) or UNKNOWN,
        "客户编号": m.customer_id if m.customer_id is not None else UNKNOWN,
        "联系人": _v(m.contact_name),
        "类型": _kind_of(m),
        "状态": present.status_label(m.status, m.share_state, m.mode),
        "时间": _when(m.started_at),
        **_uploading_here(m.id),
    }


def brain_meetings(conn: Any, args: dict) -> str:  # noqa: ARG001 - 不碰库：needs_db=False
    """列会话记录（只见自己录的）。args：customer_id（可空）、keyword（可空，本机筛）、limit（缺省 20）。"""
    cid = _id_arg(args, "customer_id")
    raw_cid = args.get("customer_id") if isinstance(args, dict) else None
    if cid is None and raw_cid not in (None, ""):
        return "参数不对：customer_id 不是一个客户编号"
    keyword = _text_arg(args, "keyword")
    limit = _limit_arg(args)
    fetch = MEETINGS_LIMIT_MAX if keyword else limit
    page, err = _call(lambda cl: cl.list_meetings(customer_id=cid, limit=fetch))
    if err is not None:
        return _read_failed(err)
    got = list(page.items)
    hits = [m for m in got if present.matches(m, keyword)] if keyword else got
    rows = [_meeting_row(m) for m in hits[:limit]]
    total = page.total
    out: Dict[str, Any] = {}
    if cid is not None:
        out["客户编号"] = cid
    if keyword:
        out["关键词"] = keyword
    out["记录"] = rows
    out["列出"] = len(rows)
    out["服务器一共"] = total if total is not None else UNKNOWN
    notes = ["会话记录只列这个账号自己录的，管理员账号同样如此"]
    if keyword:
        note = (f"服务器不认关键词，是本机按标题、标签、客户、联系人、目的、时间在取回来的 {len(got)} 场里筛的，"
                f"筛出 {len(hits)} 场")
        if total is not None and total > len(got):
            note += f"；服务器一共 {total} 场，更早的 {total - len(got)} 场没筛"
        notes.append(note)
    elif total is not None and total > len(rows):
        notes.append(f"服务器一共 {total} 场，这里列了最新的 {len(rows)} 场")
    if not rows:
        notes.append(f"没有找到和「{keyword}」匹配的记录" if keyword else "没有记录")
    out["说明"] = "；".join(notes) + "。"
    return _dump(out)


def _note_rows(rows: Any) -> List[str]:
    out = []
    for r in rows:
        text = _untag(r.text)
        line = (f"{_untag(r.tag)}：" if r.tag else "") + (f"「{text}」" if text else "")
        if r.clock:
            line += f"（录音 {r.clock}）"
        if r.note:
            line += f"（{_untag(r.note)}）"
        if line:
            out.append(line)
    return out


def _minutes_block(m: Any) -> Any:
    minutes = m.minutes
    if minutes is None:
        return "这场还没生成纪要。" if m.status == "analyzed" else None
    topics = [{"议题": _untag(title), "详情": _untag(detail) or UNKNOWN}
              for title, detail in present.minutes_topics(minutes)]
    decisions = _note_rows(present.decision_rows(minutes))
    warnings = [_untag(w) for w in present.warnings_of(minutes)]
    if not topics and not decisions and not warnings:
        return present.MINUTES_EMPTY
    block: Dict[str, Any] = {}
    if warnings:
        block["提醒"] = warnings
    if topics:
        block["议题"] = topics
    if decisions:
        block["定下的事"] = decisions
    return block


def _summary_block(m: Any) -> Optional[Tuple[str, Any]]:
    s = m.summary
    if s is None:
        return None
    cues = [c for c in (_t(x) for x in (s.get("relationship_cues") or []) if isinstance(x, str)) if c]
    warnings = [_untag(w) for w in present.warnings_of(s)]
    if m.minutes is not None:
        # 纪要已经在了：界面上这一块只留关系线索（visit_detail._summary_block 同口径）
        if not cues and not warnings:
            return None
        block: Dict[str, Any] = {}
        if warnings:
            block["提醒"] = warnings
        block["原话摘录"] = cues or "本场没有提炼出关系线索"
        return "关系线索", block
    topics = [{"要点": _untag(title), "详情": _untag(detail) or UNKNOWN}
              for title, detail in present.minutes_topics(s)]
    if not topics and not cues and not warnings:
        return "本场要点", "本场没有提炼出要点"
    block = {}
    if warnings:
        block["提醒"] = warnings
    if topics:
        block["要点"] = topics
    if cues:
        block["关系线索（原话摘录）"] = cues
    return "本场要点", block


def _todos_block(m: Any) -> Optional[List[Dict[str, Any]]]:
    todos = [c for c in m.cards if c.kind == "todo"]
    if not todos:
        return None
    out = []
    for card in todos:
        row: Dict[str, Any] = {"卡片编号": card.id if card.id is not None else UNKNOWN,
                               "待办": _t(card.title) or "（这条待办没有标题）",
                               "完成了": "是" if card.resolved else "否"}
        details = [_untag(d) for d in present.todo_details(card)]
        if details:
            row["详情"] = "；".join(d for d in details if d)
        out.append(row)
    return out


def _facts_block(m: Any) -> Any:
    if m.order_context_skipped:
        return "本场未谈明细"
    if m.facts is None:
        return None
    block: Dict[str, Any] = {}
    groups = present.facts_groups(m.facts, customer_name=_t(m.customer_name),
                                  contact_name=_t(m.contact_name))
    for title, kvs in groups:
        block[title] = {k: (_untag(v) or UNKNOWN) for k, v in kvs}
    items = [f"{_untag(head)}：{_untag(detail)}" for head, detail in present.facts_item_rows(m.facts)]
    block["玻璃明细"] = items or present.FACTS_ITEMS_EMPTY
    return block


def _debrief_block(m: Any) -> Any:
    if m.debrief is None:
        return present.DEBRIEF_MISSING_TITLE if m.status == "analyzed" else None
    out = []
    for sec in present.debrief_sections(m.debrief):
        row: Dict[str, Any] = {"节": sec.title, "内容": _untag(sec.content) or "（本节暂无内容）"}
        if not sec.ok:
            row["资料不全"] = _untag(sec.missing_text)
        out.append(row)
    return out


def _alerts_block(m: Any) -> Optional[List[str]]:
    out = []
    for c in m.cards:
        if c.kind == "todo":
            continue
        title = _t(c.title)
        body = _t(c.body)
        out.append(f"【{present.card_kind_label(c.kind)}】{title}" + (f"：{body}" if body else ""))
    return out or None


def _chapters_block(m: Any) -> Optional[List[str]]:
    ch = m.chapters
    if not isinstance(ch, dict) or not isinstance(ch.get("items"), list):
        return None
    out = []
    for it in ch["items"]:
        if not isinstance(it, dict):
            continue
        rng = present.chapter_range(it)
        title = _t(it.get("title")) or "（这一章没有标题）"
        summary = _t(it.get("summary"))
        out.append((f"{rng} " if rng else "") + title + (f"：{summary}" if summary else ""))
    return out or None


def brain_meeting(conn: Any, args: dict) -> str:  # noqa: ARG001 - 不碰库：needs_db=False
    """一场会话记录的详情。args：meeting_id（必填）。超过 `MAX_CHARS` 字截到开头并说截了。"""
    mid = _id_arg(args, "meeting_id")
    if mid is None:
        return "参数缺失：meeting_id（会话记录的编号，brain_meetings 列得出来）"
    m, err = _call(lambda cl: cl.get_meeting(mid))
    if err is not None:
        return _read_failed(err)
    out: Dict[str, Any] = {
        "id": m.id,
        "标题": _v(m.title),
        "客户": _untag(present.customer_name_for(m)) or UNKNOWN,
        "客户编号": m.customer_id if m.customer_id is not None else UNKNOWN,
        "联系人": _v(m.contact_name),
        "时间": _when(m.started_at),
        "类型": _kind_of(m),
        "状态": present.status_label(m.status, m.share_state, m.mode),
        **_uploading_here(m.id),
        "存放": present.share_state_label(m.share_state),
        "目的": _v(m.visit_purpose),
        "对话性质": present.kind_text(m.conversation_kind),
        "录音时长": present.recording_length_text(m),
        "标签": [_untag(x) for x in present.topic_tags(m)] or UNKNOWN,
    }
    if m.status == "failed":
        out["失败原因"] = _t(m.fail_reason) or "服务器没有说明原因。"
    elif m.status == "stopped":
        out["提醒"] = present.STOPPED_NOTE
    keep = len(out)
    sections: List[Tuple[str, Any]] = [("纪要", _minutes_block(m)), ("会后待办", _todos_block(m))]
    summary = _summary_block(m)
    if summary is not None:
        sections.append(summary)
    if m.is_note:
        sections.append(("笔记原文", _t(m.note_text) or "（空）"))
    sections += [
        (present.SIGNALS_TITLE, _note_rows(present.signal_rows(m.deal_signals)) or None),
        (present.HIGHLIGHTS_TITLE, _note_rows(present.highlight_rows(m.highlights)) or None),
        (present.ORDER_CHECK_TITLE, _facts_block(m)),
        (present.DEBRIEF_GROUP_TITLE, _debrief_block(m)),
        ("过程提醒", _alerts_block(m)),
        ("本场章节", _chapters_block(m)),
    ]
    for key, value in sections:
        if value is not None:
            out[key] = value
    return _dump(_fit(out, keep))


# ── 删除（写；主会话先弹确认卡） ──────────────────────────────────────────────

def _delete_failed(err: Any, *, at_delete: bool) -> str:
    """删除没做成那一句（会印在确认卡上：只说结果与原因）。请求可能已经到了服务器、又落在删的那一步时
    说「不确定删掉没有」——那时服务器可能已经删了，说「没删成」是假话。"""
    kind = str(getattr(err, "kind", "") or "")
    if at_delete and getattr(err, "maybe_sent", False) and kind in ("timeout", "offline"):
        return f"不确定删掉没有：{_why(err)}"
    return f"没删成：{_why(err)}"


def _customer_name(c: Any, cid: int) -> str:
    return _t(getattr(c, "name", None)) or f"客户 #{cid}"


def brain_customer_delete(conn: Any, args: dict) -> str:  # noqa: ARG001 - 不碰库：needs_db=False
    """删手机端（明言大脑）的一家客户。args：customer_id（必填）。返回句印在确认卡上。"""
    cid = _id_arg(args, "customer_id")
    if cid is None:
        return "没删成：没给客户编号。"
    stage = {"at_delete": False}

    def job(cl: BrainClient) -> str:
        name = _customer_name(cl.get_customer(cid), cid)
        stage["at_delete"] = True
        try:
            cl.delete_customer(cid)
        except BrainError as err:
            if err.kind != "not_found":
                raise
            # 同公司看得见、删不了：服务器对不在自己名下的回 404「客户不存在或已删除」（见文件头）
            stage["at_delete"] = False
            try:
                again = cl.get_customer(cid)
            except BrainError:
                raise err from None
            owner = _t(again.owner_username)
            raise BrainError("forbidden", (f"「{name}」在 {owner} 名下，只有归属人和管理员能删。" if owner
                                           else f"「{name}」不在这个账号名下，只有归属人和管理员能删。")) from None
        return name

    name, err = _call(job)
    if err is not None:
        return _delete_failed(err, at_delete=stage["at_delete"])
    return f"已删除客户「{name}」。"


def _meeting_label(m: Any, mid: int) -> str:
    title = _t(getattr(m, "title", None))
    return f"记录 #{mid}" + (f"「{title}」" if title else "")


def precheck_brain_meeting_delete(conn: Any, args: dict) -> str:  # noqa: ARG001
    """弹确认卡之前先看一眼：这一场正从这台电脑上传就不让删（同会话记录页 `_refuse_uploading`：服务器上它这会儿
    还没有录音，删了只会把一段正在传的录音弄坏）。回一句原因 = 拦下；空串 = 放行。不发请求。"""
    from bll.brain import upload_state

    mid = _id_arg(args, "meeting_id")
    line = upload_state.line_for(mid) if mid is not None else ""
    return f"记录 #{mid} 没删：{line}。" if line else ""


def brain_meeting_delete(conn: Any, args: dict) -> str:  # noqa: ARG001 - 不碰库：needs_db=False
    """删一场会话记录（服务器真删录音原件）。args：meeting_id（必填）。返回句印在确认卡上。"""
    mid = _id_arg(args, "meeting_id")
    if mid is None:
        return "没删成：没给记录编号。"
    held = precheck_brain_meeting_delete(conn, args)
    if held:
        return held                  # 卡片弹出来之后才开始传的那一场：确认了也照样不删
    stage = {"at_delete": False}

    def job(cl: BrainClient) -> str:
        label = _meeting_label(cl.get_meeting(mid), mid)
        stage["at_delete"] = True
        cl.delete_meeting(mid)
        return label

    label, err = _call(job)
    if err is not None:
        return _delete_failed(err, at_delete=stage["at_delete"])
    return f"已删除这场录音：{label}。"


# ── 确认卡预览（查不到返回空列表，绝不抛） ──────────────────────────────────────

def preview_brain_customer_delete(conn: Any, args: dict) -> List[str]:  # noqa: ARG001
    """删客户的确认卡上摆的几行（「动的是：」「删掉之后：」开头）。查不到 / 出错 → []。"""
    try:
        cid = _id_arg(args, "customer_id")
        if cid is None:
            return []
        c, err = _call(lambda cl: cl.get_customer(cid))
        if err is not None or c is None:
            return []
        owner = _t(c.owner_username)
        head = (f"动的是：删除手机端客户「{_customer_name(c, cid)}」（编号 {cid}"
                + (f"，归属人 {owner}" if owner else "") + "）")
        return [head, AFTER_CUSTOMER_DELETE]
    except Exception as exc:  # noqa: BLE001 - 预览只是补几行，出错不拦确认
        _log(f"删客户预览出错：{type(exc).__name__}: {exc}")
        return []


def preview_brain_meeting_delete(conn: Any, args: dict) -> List[str]:  # noqa: ARG001
    """删会话记录的确认卡上摆的几行（「动的是：」「删掉之后：」开头）。查不到 / 出错 → []。"""
    try:
        mid = _id_arg(args, "meeting_id")
        if mid is None:
            return []
        m, err = _call(lambda cl: cl.get_meeting(mid))
        if err is not None or m is None:
            return []
        status = present.status_label(m.status, m.share_state, m.mode)
        facts = [_untag(present.customer_name_for(m)) or UNKNOWN, _when(m.started_at), status]
        if m.share_state == "shared":
            facts.append(present.share_state_label("shared"))
        lines = [f"动的是：删除会话记录 {_meeting_label(m, mid)}（{'，'.join(facts)}）", AFTER_MEETING_DELETE]
        if m.status in _STILL_UPLOADING_STATUSES or m.share_state == "local":
            lines.append(f"删掉之后：这场还在「{status}」，之后再传上来的录音收不进来")
        return lines
    except Exception as exc:  # noqa: BLE001 - 预览只是补几行，出错不拦确认
        _log(f"删记录预览出错：{type(exc).__name__}: {exc}")
        return []
