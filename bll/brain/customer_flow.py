# -*- coding: utf-8 -*-
"""「客户」页的判据与说法（2026-10-26 网页版第 1 期从 `activity/customers_activity.py` 挪出来）。

电脑版客户页与网页版客户页（`web/server/routers/brain_pages.py`）共用这一份：页面上的字、保存时先重读 / 冲突 / 不确定存上没有
那几道判据、「刷新列表」怎么认刚才建的那家。逐字照电脑版原来那几句，**改一句两边一起变**；电脑版
`activity/customers_activity.py` 里同名的常量与函数都是从这里转引的。口径（为什么这么判）写在那份文件头第 3、4 条，这里不抄第二份。

纯 bll：零 Qt、不碰本机库；`client` 是 `bll.brain.client.BrainClient`（或照它的样子写的假件）。
"""

from __future__ import annotations

import dataclasses
import re
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from bll.brain import present
from bll.brain.drafts import CustomerDraft, bank_info_of
from bll.brain.errors import BrainError

SEARCH_PLACEHOLDER = "搜索"
NEW_TEXT = "新建客户"
#: 两颗只有图标的键：悬停与读屏名都是这几个字（铁律 12：不接「：一句说明」，灰着也不换）
REFRESH_LABEL = "刷新"
LIST_LOADING = "正在从明言大脑取客户……"
LIST_FAILED = "客户列表没取回来："
MORE_FAILED = "下一页没取回来："
MORE_BUSY = "正在取下一页……"
#: 一家都没有：只说事实（铁律 12；原先接「点「新建客户」录入第一家……」）。管理员看得到全部销售的
NO_CUSTOMERS_SALES = "没有你名下的客户。"
NO_CUSTOMERS_ADMIN = "没有客户。"
UNNAMED = "未命名客户"

BACK_TEXT = "返回客户列表"
FIND_ORDERS_TEXT = "在资源里找这家的合同"
DELETE_MENU_TEXT = "删除客户…"
SAVE_TEXT = "保存"
DELETE_TEXT = "删除客户"
NEW_TITLE = "新建客户"
DETAIL_LOADING = "正在从明言大脑取这家客户……"
DETAIL_FAILED = "这家客户没取回来："
SAVING = "正在把改动存进明言大脑……"
SAVE_FAILED = "没存上："
DELETING = "正在从明言大脑删除……"
DELETE_FAILED = "没删掉："
NOTHING_TO_SAVE = "没有改动，不用保存。"
ALREADY_SAME = "服务器上那一份已经和你改的一样了，不用再存。"
RELOADED_TEXT = "已换成服务器上最新的一份（在别处改过的那一版），你刚才的改动没有保存。"
#: 正在写时键都灰着（不说为什么，铁律 12）；编辑区整块置灰时记下的原因（`CustomerEditor.set_disabled_reason`）
WRITING_REASON = "正在保存或删除"
#: 正在写时双击 / 菜单「打开」了一张卡片：结果 + 原因
BUSY_OPEN = "没打开：正在保存或删除。"
NO_ID_OPEN = "这家客户没有编号（服务器没给），打不开。"

#: 本机身份失效（离线太久、令牌过期……）时编辑区与列表上说的开头，后面接原因。
#: 「改动还留在这里」是事实（草稿没丢）；原先接的「重新登录同一个账号后接着改」是下一步，删掉
LOCKED_DETAIL = "暂时存不了（改动还留在这里）："
LOCKED_LIST = "列表是上一次取的，现在刷新不了："

#: 新建超时 / 断连：不确定存上没有，不给「重试」；「刷新列表」那颗键是动作（按名字把列表查一遍）
UNSURE_ACTION = "刷新列表"
_UNSURE_CAUSE = {"timeout": "明言大脑服务器太久没有回应", "offline": "和明言大脑服务器的连接断了"}
#: 新建那一趟没交代清楚时，人又点了「保存」：先按名字查一次，不直接再发一次新建（C11）。
#: 这句是查的时候转圈旁边那句的开头（原因）
UNSURE_SAVE_LEAD = "刚才那次新建不确定存上没有，"
#: 查过、列表里已经有了，人还点「保存」：这一下不存、说一句，再点才真的再建一家（C11，闸照旧）。
#: 2026-10-15 起只说结果与原因，「再存就会多建一家」那半句后果删了
FOUND_SAVE_TEXT = "没存：列表里已经有这家，多半是刚才那次存上的。"
#: 查过、说不准（看不出是不是刚才那一次 / 匹配太多没查完），人还点「保存」：这一下不存、说一句，再点才真的
#: 新建（第二轮核验：原先每次点保存都只是再查一遍，永远建不了）
UNDECIDED_SAVE_TEXT = "没存：刚才查过，还是看不出刚才那次存上没有。"
#: 「刷新列表」认「刚才建的」时，服务器建档时间最多比点保存那一刻早多少秒还算（两台机器的钟
#: 对不齐的余量，C10）。代码层缺省；`brain.yaml` 的 `customers.created_slack_s` 说了算（铁律 4）
CREATED_SLACK_S = 600

#: 保存（改已有客户）超时 / 断连：不确定存上没有，动作键是「重新读一遍」不是「重试」（C15）
REREAD_ACTION = "重新读一遍"
REREADING = "正在重新读一遍这家客户……"
REREAD_FAILED = "没读回来："
#: 重读回来的结论（结果；2026-09-28 铁律 12 起不接「可以再点「保存」」，旁边那颗「重试」就是再存一次）
UPDATE_NOT_SAVED = "重新读了一遍：服务器上还是原来的样子，刚才没存上。"
UPDATE_NOT_SAVED_CHANGED = "重新读了一遍：你改的那几格服务器上还不是你改的样子，刚才没存上。"
#: 上一趟其实存上了、人之后又改了几格（第二轮核验对 C15 的延伸）：不许当成「别处改过」
LANDED_THEN_EDITED = "重新读了一遍：刚才那次已经存上了；你之后又改的那几格还没存。"

#: 草稿处理完之后，提醒接着办刚才被挡下的新建（这颗键是动作：接着办那一次新建）
OFFER_ACTION = "去新建"

CONFLICT_TITLE = "这家客户在别处改过"
#: 确认框只留问题（2026-10-15 起不可逆那半句也删了）：两颗键是「仍然保存 / 重新载入」，重新载入就丢掉这次的改动
CONFLICT_BODY = "用你这份联系人清单覆盖别处的改动？"
#: 人已经切去别的页时撞上冲突：不当场弹框（C19），在编辑区写明（事实）、回到这一页再问；
#: 「现在决定」那颗键是动作（当场问）
CONFLICT_DEFERRED = "还没存：这家客户在别处改过。"
CONFLICT_DECIDE_ACTION = "现在决定"
DISCARD_TITLE = "改动还没保存"
DELETE_TITLE = "删除客户"
#: 冲突框的两颗键（电脑版 `confirm_overwrite` 那一问）
OVERWRITE_OK = "仍然保存"
OVERWRITE_RELOAD = "重新载入"
#: 删除 / 放弃改动两个确认框的键
DELETE_OK = "删除"
DELETE_CANCEL = "取消"
DISCARD_OK = "放弃改动"
DISCARD_CANCEL = "继续编辑"
#: 「刷新列表」查列表没成那句的开头
CHECK_FAILED = "列表没查成："
#: 电话查重没查成那句的开头
PHONE_CHECK_FAILED = "没查成这个号码登记过没有："

# ── 编辑区的名字（字段、分组、联系人那几颗键）──
GROUP_BASIC = "基本信息"
GROUP_BILLING = "开票信息"     # 2026-11-18 契约 v0.31 起（原「开票与账期」），同手机端
GROUP_CONTACTS = "联系人"
GROUP_HISTORY = "历史记录"

LABELS = {
    "name": "客户名称",
    "short_name": "简称",
    "company_type": "客户类型",
    "enterprise_nature": "企业性质",
    "industry": "行业",
    "staff_size_text": "人员规模",
    "source_channel": "来源渠道",
    "address": "地址",
    "invoice_title": "发票抬头（名称）",
    "tax_no": "纳税人识别号（税号）",
    "invoice_address": "开票地址",
    "invoice_phone": "开票电话",
    "bank_name": "开户银行",
    "bank_account": "银行账号",
    "credit_note": "账期/信用备注",
}
CONTACT_LABELS = {
    "name": "姓名",
    "role": "职务",
    "phone": "电话",
    "wechat": "微信",
    "decision_role": "决策角色",
    "note": "备注",
}
PRIMARY_TEXT = "主联系人"
DELETE_CONTACT_TEXT = "删除"
ADD_CONTACT_TEXT = "添加联系人"
#: 一位联系人都没有：只说事实（铁律 12）
NO_CONTACTS_TEXT = "没有联系人"

_DIGITS_RE = re.compile(r"[0-9]+")


def empty_query_text(q: str) -> str:
    """搜不到：只说事实（铁律 12；原先接「换个关键词试试，或点「新建客户」建档」）。"""
    return f"没有找到和「{present.plain(q)}」匹配的客户。"


#: 两个确认框与「刷新列表」那句的样子（`{name}` / `{lead}` 是空位；网页版拿样子在浏览器上填，电脑版走下面的函数）
DELETE_BODY = "删除客户「{name}」？"
DISCARD_BODY = "放弃「{name}」的改动？"
CHECKING = "{lead}正在按「{name}」查客户列表……"


def delete_body(name: str) -> str:
    """删除确认框：问题 + 对象名（2026-10-15 起「删了之后怎样」那半句也删了）。"""
    return DELETE_BODY.format(name=name)


def discard_body(name: str) -> str:
    """放弃改动确认框：问题 + 对象名（2026-10-15 起不可逆那半句也删了）。"""
    return DISCARD_BODY.format(name=name)


def more_text(total: Optional[int]) -> str:
    """「加载更多」那颗键上的字（知道一共几家就带上）。"""
    return f"加载更多（共 {total} 家）" if total is not None else "加载更多"


def count_tip(n: int, query: str) -> str:
    """数目角标的悬停（数据）：搜着的说「和「X」匹配的一共 N 家」。"""
    return f"和「{present.plain(query)}」匹配的一共 {n} 家" if query else f"一共 {n} 家"


def locked_reason(why: str) -> str:
    """本机登录失效时编辑区整块置灰记下的原因（交给 `CustomerEditor.set_disabled_reason`，不上悬停）。"""
    return f"本机的登录状态失效了：{why}"


def unsure_cause(err: Any) -> str:
    """超时 / 断连说成人话；认不出的说「请求没拿到回应」。"""
    return _UNSURE_CAUSE.get(getattr(err, "kind", ""), "请求没拿到回应")


def is_unsure(err: Any) -> bool:
    """请求可能已经到了服务器、只是回应没到（超时 / 断连）：成没成说不准。"""
    return getattr(err, "kind", "") in _UNSURE_CAUSE


def create_unsure_text(cause: str) -> str:
    """新建超时 / 断连：「不确定存上没有」是事实（防重复建档，铁律 12 下照留）；旁边那颗「刷新列表」是动作。"""
    return f"不确定存上没有：{cause}。"


def update_unsure_text(cause: str) -> str:
    """改已有客户超时 / 断连：同上，旁边那颗是「重新读一遍」。"""
    return f"不确定存上没有：{cause}。"


def as_id(value: Any) -> Optional[int]:
    """外面交来的编号（客户、记录）→ 正整数；认得 `"12"` 这种整数字符串，别的一律 None。"""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and _DIGITS_RE.fullmatch(value.strip()):
        n = int(value.strip())
        return n if n > 0 else None
    return None


def new_request_text(params: dict) -> str:
    """一次「新建」请求说成人话：「为记录 #7 建档（「新客户甲」）」/「新建客户「X」」/「新建客户」。"""
    name = present.plain(params.get("name"))
    link = as_id(params.get("link_meeting_id"))
    if link is not None:
        return f"为记录 #{link} 建档" + (f"（「{name}」）" if name else "")
    return f"新建客户「{name}」" if name else "新建客户"


def saved_text(name: str) -> str:
    return f"已保存「{name}」。"


def already_saved_text(name: str) -> str:
    """重读回来的那份已经是人要改成的样子（C15）。"""
    return f"已经存上了「{name}」：重新读了一遍，服务器上已经是你改的样子。"


def deleted_text(name: str) -> str:
    return f"已删除「{name}」。"


def delete_failed_text(name: str, message: str) -> str:
    """从列表上删、人已经走开时攒着的那一句（C16）。没带原因就只说没删掉。"""
    msg = str(message or "").strip()
    return f"没删掉「{name}」：{msg}" if msg else f"没删掉「{name}」。"


def checking_text(name: str, lead: str = "") -> str:
    """「刷新列表」查的时候转圈旁边那句。"""
    return CHECKING.format(lead=lead, name=present.plain(name) or NEW_TITLE)


def overwrite_patch(draft: CustomerDraft, original: Any, fresh: Any) -> Dict[str, Any]:
    """冲突时点了「仍然保存」要发的 PATCH：拿重读回来的那一份（fresh）重新对齐（P8a 复核 R1#3）。

    - 联系人：草稿里 id 在 fresh 里已经不存在的（手机上删掉了），去掉 id、当新建发；
    - 标量字段：只发**人这次改过的**（对打开时那一份 `original` 的差），而且和 fresh 还不一样的；
    - 开户行与账号（服务器上是同一格 `bank_info`，整格替换）：按子格算（P8a 第二轮复核 C4）。
    返回空 dict = 服务器上已经是人要的样子了，不用再发。
    """
    mine = draft.diff_patch(original)
    alive = {c.id for c in (getattr(fresh, "contacts", None) or []) if c.id is not None}
    aligned = dataclasses.replace(draft, contacts=[
        dataclasses.replace(c, id=c.id if c.id in alive else None) for c in draft.contacts])
    again = aligned.diff_patch(fresh)
    out = {k: v for k, v in again.items() if k in mine and k != "bank_info"}
    if "bank_info" in mine:
        merged = draft.merged_bank_info(original, fresh)
        if merged != bank_info_of(fresh):
            out["bank_info"] = merged
    return out


# ── 写请求的那一段（线程里跑；电脑版 `_send_update` / `_send_create` 的 job 就是这两个） ─────────────


def update_job(client: Any, cid: int, patch: Dict[str, Any], *, draft: Optional[CustomerDraft] = None,
               original: Any = None, reread: bool = False) -> Tuple[str, Any, Any]:
    """PATCH 一家已有的客户。`reread=True` 先重读一次（带联系人、或开户行账号时）：

    - 服务器上的改动时间没变：照发（开户行账号按子格与重读的那份合并，C4）；
    - 变了、而服务器上那份已经是人要改成的样子：`("already", fresh, None)`，不进冲突框（C15）；
    - 变了、带着联系人：`("conflict", fresh, 要发的那份)`（回去问人）；只带开户行账号：按子格合并好照发。
    成了 `("saved", 服务器回的那一份, None)`。
    """
    send = dict(patch)
    if reread and draft is not None and original is not None:
        expected = getattr(original, "updated_at", None)
        fresh = client.get_customer(cid)
        if (fresh.updated_at or "") != (expected or ""):
            if draft.settled_on(original, fresh):
                return ("already", fresh, None)
            if "contacts" in send:
                return ("conflict", fresh, send)
        send = draft.diff_patch(original, fresh=fresh)
    return ("saved", client.update_customer(cid, send), None)


def create_job(client: Any, payload: Dict[str, Any], link: Optional[int]) -> Tuple[str, Any, Any]:
    """新建一家；带着 `link`（记录编号）时建好再把那场关联过去。关联没成不抛，第三格交回那个错。
    服务器没给回新客户的编号就不去关联（R2#12）：拿 None 去 PATCH 等于解除关联。"""
    created = client.create_customer(payload)
    link_err = None
    cid = created.id
    if link is not None and isinstance(cid, int) and not isinstance(cid, bool):
        try:
            client.patch_meeting(link, customer_id=cid)
        except BrainError as exc:
            link_err = exc
    return ("created", created, link_err)


def find_created(client: Any, name: str, limit: int,
                 cancel: Callable[[], bool] = lambda: False) -> Tuple[List[Any], bool, str]:
    """「刷新列表」：按名字把列表**查完**（翻页，C10）。回 (同名候选, 查完没有, 这一次请求的账号)。"""
    items: List[Any] = []
    offset = 0
    complete = False
    while True:
        page = client.list_customers(q=name, limit=limit, offset=offset)
        got = list(getattr(page, "items", None) or [])
        total = getattr(page, "total", None)
        items += got
        offset += len(got)
        if isinstance(total, int) and not isinstance(total, bool):
            if offset >= total:
                complete = True
                break
            if not got:
                break                       # 服务器说还有、却一行都不给：没查完
        elif len(got) < limit:
            complete = True
            break
        if cancel():
            break
    return items, complete, str(getattr(client, "username", "") or "")


def created_slack_s(settings: Any) -> int:
    """认「刚才建的」的余量（秒）：设置里有 `created_slack_s` 就用它（铁律 4），没有用代码层缺省。"""
    raw = getattr(settings, "created_slack_s", None)
    if isinstance(raw, int) and not isinstance(raw, bool) and raw >= 0:
        return raw
    return CREATED_SLACK_S


@dataclasses.dataclass(frozen=True)
class CreatedVerdict:
    """「刷新列表」查回来的结论。`state`：found（已经有了）/ undecided（说不准）/ ""（查清了：没存上）。
    `act`：要不要再摆「刷新列表」那颗键；`tone`：info / warn。"""

    state: str
    note: str
    act: bool
    tone: str


def created_verdict(name: str, since: Optional[datetime], items: Sequence[Any], complete: bool,
                    me: str, *, slack_s: int, link_meeting_id: Optional[int] = None) -> CreatedVerdict:
    """「刷新列表」查回来之后下结论（C10）。只认**自己名下、建档时间不早于点保存那一刻**（留 `slack_s` 的余量）
    的同名客户是「刚才那一次」；说不准就如实说说不准。说法与结论一致：查清了才算结论。"""
    shown = present.plain(name) or NEW_TITLE
    same = [c for c in items if str(c.name or "").strip() == name]
    mine = [c for c in same if not me or not c.owner_username or c.owner_username == me]
    floor = since - timedelta(seconds=slack_s) if since is not None else None
    recent, unknown, older = [], [], []
    for c in mine:
        ts = present.parse_ts(c.created_at)
        if ts is None or floor is None:
            unknown.append(c)
        elif ts >= floor:
            recent.append(c)
        else:
            older.append(c)
    if recent:
        when = present.when_label(max(recent, key=lambda c: present.parse_ts(c.created_at)).created_at)
        msg = (f"列表里已经有 {len(recent)} 家叫「{shown}」、{when} 刚建的客户，"
               "多半就是刚才那一次，已经存上了。")
        if link_meeting_id is not None:
            msg += f"记录 #{link_meeting_id} 还没关联。"
        return CreatedVerdict("found", msg, False, "warn")
    if unknown:
        return CreatedVerdict(
            "undecided", (f"列表里有 {len(unknown)} 家叫「{shown}」的客户，但服务器没给建档时间，"
                          "看不出是不是刚才那一次。"), True, "warn")
    if not complete:
        return CreatedVerdict(
            "undecided", f"和「{shown}」匹配的客户太多，只查了 {len(items)} 家，没能确认刚才存上没有。",
            True, "warn")
    if same:
        parts = []
        if older:
            last = max(older, key=lambda c: present.parse_ts(c.created_at))
            parts.append(f"最近的一家是 {present.when_label(last.created_at)} 建的")
        if len(same) > len(mine):
            parts.append(f"{len(same) - len(mine)} 家不在你名下")
        return CreatedVerdict(
            "", f"列表里叫「{shown}」的 {len(same)} 家都不是刚才建的（{'，'.join(parts)}），刚才没存上。",
            False, "warn")
    return CreatedVerdict("", f"列表里没有叫「{shown}」的客户，刚才没存上。", False, "info")


def recheck_verdict(cur: CustomerDraft, sent: Optional[CustomerDraft], original: Any,
                    fresh: Any) -> Tuple[str, Any]:
    """「重新读一遍」读回来下结论（C15）。拿**人现在这份**草稿（`cur`）比；`sent` 是上一趟没交代清楚时发出去的
    那一份（没有就 None）。回 (结论, 附带)：

    - `("already", None)`：服务器上已经是人要的样子（含上一趟落地、之后没再改）；
    - `("rebased", 换了底的草稿)`：上一趟落地了、人之后又改了几格——以服务器现在那份为底、只留之后改的；
    - `("conflict", 要发的 patch)`：服务器上动过、又不是人要的样子，而这次要带联系人清单（全量）；
    - `("not_saved", None)` / `("not_saved_changed", None)`：没存上（服务器上没动过 / 动过但这次只改标量）。
    """
    if sent is not None:
        rebased = cur.rebase_after(sent, original, fresh)
        if rebased is not None:
            if not rebased.diff_patch(fresh):
                return ("already", None)
            return ("rebased", rebased)
    if cur.settled_on(original, fresh):
        return ("already", None)
    patch = cur.diff_patch(original)
    untouched = (getattr(fresh, "updated_at", None) or "") == (getattr(original, "updated_at", None) or "")
    if not untouched and "contacts" in patch:
        return ("conflict", patch)
    return ("not_saved" if untouched else "not_saved_changed", None)


def created_message(name: str, link: Optional[int], new_id: Any, link_err: Any) -> Tuple[str, bool]:
    """新建成了那一句（结果 + 原因，不接下一步，2026-09-28 铁律 12）。回 (话, 关联成了没有)；
    关联成了的那一句末尾不带句号（电脑版跳去「会话记录」时整句带过去，留在本页时补一个句号）。"""
    if link is None:
        return f"已新建客户「{name}」。", False
    if not isinstance(new_id, int) or isinstance(new_id, bool):
        return (f"已新建客户「{name}」，但服务器没给回这家客户的编号，没能把记录 #{link} 关联过去。", False)
    if link_err is None:
        return f"已新建客户「{name}」并把记录 #{link} 关联到这家", True
    if is_unsure(link_err):
        return (f"已新建客户「{name}」；不确定记录 #{link} 关联上没有（{unsure_cause(link_err)}）。", False)
    return f"已新建客户「{name}」，但没能把记录 #{link} 关联过去：{link_err.message}", False


def phone_notes(hits: Sequence[Any], own: Optional[int]) -> str:
    """电话查重：这个号码已经挂在别家名下的那几条（自己这一家不算），最多三条。"""
    found = [h for h in (hits or []) if own is None or h.customer_id != own]
    notes = []
    for h in found[:3]:
        who = present.plain(h.customer_name) or (f"客户 #{h.customer_id}" if h.customer_id else "别的客户")
        contact = present.plain(h.contact_name) or present.UNKNOWN
        notes.append(f"这个号码已是「{who}」的联系人 {contact}")
    return "；".join(notes)


def card_parts(c: Any, admin: bool) -> Tuple[str, Tuple[str, ...], str]:
    """一张客户卡片上的字：(客户名（空 = 没起名）, 下面几行, 页脚)。服务器来的字一律过 plain()。
    管理员看得到全部销售的客户，页脚接「· 归属 某某」。"""
    name = present.plain(c.name)
    lines = tuple(x for x in (present.plain(line) for line in present.customer_card_lines(c)) if x)
    footer = present.plain(present.last_contact_label(c.last_contact_at))
    if admin:
        footer += f" · 归属 {present.plain(c.owner_username) or present.UNKNOWN}"
    return name, lines, footer


def empty_list_text(query: str, admin: bool) -> str:
    """列表一家都没有时那一句（搜着的 / 没搜）。"""
    if query:
        return empty_query_text(query)
    return NO_CUSTOMERS_ADMIN if admin else NO_CUSTOMERS_SALES
