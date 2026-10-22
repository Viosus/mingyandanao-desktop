"""规则中心的数据类：一条规则的身份（`Rule`）与它的每一版（`Version`）。

口径（2026-10-09，别改松）：
- **一条规则一个身份**：(归属, slug) 唯一。slug 等于随程序发的某一条时，这一行就是那一条在这家公司的改法 / 关法
  ——不再像 `knowledge_pages` 那样把改法另存成 S-2、S-3 再由程序猜哪几行是同一条（`bll/knowledge/versions.py`
  那一套就是因为当初没有版本表才绕的路）。
- **同一条最多一版在生效、一版在等审**（`live_version_id` / `pending_version_id`）。所以「同一条规则的两种写法
  一起发给模型」从结构上就不会发生。
- **每一版只增不改**：改一条规则 = 交一个新版本；确认 = 把它换上去，原来那一版记成「被替下」。
  回滚 = 把旧的某一版重新换上去（也要审核权限）。
- **发给模型的就是 `body`，一个字不改**。`source_text` 是写规则的人的原话，只留档，永不发给模型——
  评审时否掉的 DeepSeek 方案那一条（「运行时发编译产物」）就是在这里守住的。
- **用在哪、级别、怎么执行跟着版本走**：只改「用在哪」也是改规则，要重新审。

状态（身份上的那一格，由指针算出来，写库时一并存，方便按状态筛）：
- `pending`：还没有生效的版本，只有一份等审的（新提的规则）；
- `confirmed`：有生效的版本（可能还另有一份等审的改法）；
- `hidden`：关掉了（不发给模型；slug 是随包那一条时连它一起关）；
- `follow`：公司库里这一行只留着历史，生效的是随程序发的那一条（「退回随程序发的」之后）。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from bll.knowledge.model import INBOX_FEATURE, RULE_KIND, Page, norm_layout

#: 一版怎么执行：发给模型 / 程序执行（第 2 版做）/ 收件核对（程序照它判收件箱里哪一项算不算缺，也不发给模型）
ENFORCES = ("prompt", "program", "inbox")
ENFORCE_ZH = {"prompt": "发给模型", "program": "程序执行", "inbox": "收件核对"}

STATUSES = ("pending", "confirmed", "hidden", "follow")
STATUS_ZH = {"pending": "待确认", "confirmed": "已确认", "hidden": "已关掉", "follow": "照随程序发的"}

#: 一版的结局：空 = 还没定（等审的那一版）；confirmed = 换上去过；rejected = 被驳回；superseded = 被后来的替下
DECISIONS = ("", "confirmed", "rejected", "superseded")
DECISION_ZH = {"": "等审", "confirmed": "生效过", "rejected": "驳回", "superseded": "被替下"}

#: 列表里一条的编号：生效 / 关掉的规则记成 `rule:N`（N = 身份编号），等审的那一版记成 `ver:N`（N = 版本编号）。
#: 装配、回执、冲突记录认的都是 `rule:N`；等审的那一版不进装配
RULE_PREFIX = "rule:"
VERSION_PREFIX = "ver:"


def fingerprint(title: str, body: str) -> str:
    """一版的指纹：标题 + 正文，sha1 前 8 位。**与 `bll/knowledge/rule_stats.version_of` 同一个算法**
    （效果账与冲突决定都按它认「还是不是那一版」），用例钉着两边相等。"""
    text = f"{str(title or '').strip()}\n{str(body or '').strip()}"
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


@dataclass
class Version:
    """一条规则的一版。只增不改（`decision` / `decided_by` / `decided_at` 除外）。"""

    title: str
    body: str
    id: int | None = None
    rule_id: int | None = None
    no: int = 1
    enforce: str = "prompt"
    type_code: str = ""
    params: dict = field(default_factory=dict)
    feature: str = "any"
    layout: str = "any"
    stage: str = "global"
    doc_kind: str = ""
    priority: int = 2
    source_text: str = ""
    source_ref: str = ""
    fingerprint: str = ""
    decision: str = ""
    decided_by: str = ""
    decided_at: str = ""
    created_by: str = ""
    created_at: str = ""

    def fp(self) -> str:
        return self.fingerprint or fingerprint(self.title, self.body)


@dataclass
class Rule:
    """一条规则的身份 + 它现在生效的那一版、等审的那一版（读出来时一起带上）。"""

    slug: str
    owner: str = ""
    id: int | None = None
    closed: bool = False
    status: str = "pending"
    live_version_id: int | None = None
    pending_version_id: int | None = None
    legacy_ids: tuple[int, ...] = ()
    created_by: str = ""
    created_at: str = ""
    updated_at: str = ""
    live: Version | None = None
    pending: Version | None = None

    @property
    def ref(self) -> str:
        return f"{RULE_PREFIX}{self.id}"


def status_of(*, closed: bool, live: bool, pending: bool, shipped: bool) -> str:
    """身份上那一格状态由指针算出来（文件头「状态」）。判据只此一处。"""
    if closed:
        return "hidden"
    if live:
        return "confirmed"
    if pending:
        return "pending"
    return "follow" if shipped else "pending"


def enforce_of(feature: str, enforce: str = "") -> str:
    """一版怎么执行：「适用」是收件核对的一律是收件规则（老数据只有 feature 这一格）；别的照给的，认不得的当发给模型。"""
    if str(feature or "") == INBOX_FEATURE:
        return "inbox"
    return enforce if enforce in ENFORCES else "prompt"


def params_text(params) -> str:
    try:
        return json.dumps(params or {}, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return "{}"


def params_from(text) -> dict:
    try:
        got = json.loads(str(text or "") or "{}")
    except (TypeError, ValueError):
        return {}
    return got if isinstance(got, dict) else {}


def to_page(rule: Rule, version: Version | None, *, entry: str) -> Page:
    """转成装配与界面认的 `Page`。`entry`：live（生效的那一版）/ pending（等审的那一版）/ closed（关掉的）。

    - `id`：live / closed 记 `rule:N`，pending 记 `ver:N`；`db_id` 一律是身份编号（界面按它找规则）；
    - `status`：live 记 confirmed、pending 记 pending、closed 记 hidden——与 `knowledge_pages` 的三态同义，
      装配（`sources.merge`）与冲突、界面原样认；
    - `extra` 带着身份与版本的几样，界面、工具按它办事（快照不存 extra，装配用不着它）。"""
    v = version or Version(title="", body="")
    page = Page(slug=rule.slug, title=v.title, body=v.body)
    page.kind = RULE_KIND
    page.owner = rule.owner
    page.feature = v.feature or "any"
    page.layout = norm_layout(v.layout or "any")     # 几种版式接成一串（2026-10-21，`knowledge.model.norm_layout`）
    page.stage = v.stage or "global"
    page.doc_kind = v.doc_kind or ""
    try:
        page.priority = int(v.priority or 2)
    except (TypeError, ValueError):
        page.priority = 2
    page.source = "db"
    page.source_ref = v.source_ref or ""
    page.updated_at = rule.updated_at or v.created_at or ""
    page.updated_by = v.created_by or ""
    page.db_id = rule.id
    if entry == "pending":
        page.id = f"{VERSION_PREFIX}{v.id}"
        page.status = "pending"
    else:
        page.id = rule.ref
        page.status = "hidden" if entry == "closed" else "confirmed"
    page.extra = {
        "rule_id": rule.id,
        "version_id": v.id,
        "entry": entry,
        "enforce": enforce_of(page.feature, v.enforce),
        "type_code": v.type_code,
        "params": dict(v.params or {}),
        "source_text": v.source_text,
        "version_no": v.no,
        "fingerprint": v.fp() if (v.title or v.body) else "",
        "has_pending": bool(rule.pending_version_id) and entry != "pending",
        "live_version_id": rule.live_version_id,
    }
    return page


def ref_kind(ref: str) -> tuple[str, int | None]:
    """「rule:12」→ ("rule", 12)；「ver:57」→ ("ver", 57)；纯数字「12」当「rule:12」；认不出 → ("", None)。"""
    text = str(ref or "").strip()
    if text.isdigit():
        return "rule", int(text)          # 老说法：纯数字编号就是那一条规则（搬家时编号沿用）
    for prefix, kind in ((RULE_PREFIX, "rule"), (VERSION_PREFIX, "ver")):
        if text.startswith(prefix):
            try:
                return kind, int(text[len(prefix):])
            except ValueError:
                return "", None
    return "", None
