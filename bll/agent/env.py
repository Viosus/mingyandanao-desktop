"""环境快照：每一轮由程序拼一段「应用此刻的样子」给模型（2026-11-08，agent 层第 2 步）。

由来：用户问「我们现在的项目可以定义为 agent 嘛？」时查出来的第二样缺的东西——明言AI 每一轮额外拿到的只有北京时间、
刚放进来的文件、正在跑的优化任务这几句（`chat_service.now_note` / `context_files_note` / `optimize.note`）；人在哪一页、
开着哪一单、审单详情是什么、整理框里放着什么，它一概不知，人得自己说。

口径
----
- **全是程序交的事实**，一个字不问模型：页名（`activity/ui_actions.PAGE_TITLES`）、资源页的当前单（壳层 `order_context()`，
  那是 2026-09-28 起「点进去的那个文件夹」）、这一单审单详情的一句话（收件箱调度缓存里那一份 `InboxResult.summary()`，零查询）、
  整理页框里的文件名（只有名字，不带路径）。**不连库**：壳层拼这一段在界面线程上，每一轮都拼。
- 摆在用户那句话前面、不存历史、不进第一条 system（同 `now_note`：前面那段只往后长，前缀缓存接得上）。
- 没东西可说的格子不写；一样都没有回空串（对话页单独跑、网页版没交这一段时一个字不多发）。
- 开关 `config/ai_routing.yaml` 的 `agent.env_note`（代码层缺省开）。

字段（`Snapshot`）由壳层 `MainWindow.agent_env()` 填、对话页经 `env_provider` 取、`ChatService.run_turn(env=)` 收；
网页版第一版不交（浏览器那一侧没有「当前页」的概念，服务端照旧按没有这一段走）。纯 bll、只用标准库。
"""

from __future__ import annotations

from dataclasses import dataclass, field

#: 整理框里最多点名几份文件
FILES_MAX = 8


@dataclass
class Snapshot:
    page: str = ""              # 页面 key（chat / orders / format / …）
    page_title: str = ""        # 页名（给模型看的字）
    order: dict = field(default_factory=dict)      # {order_id, order_no, customer, project}
    inbox: str = ""             # 这一单审单详情那一句（数据）
    format_files: list = field(default_factory=list)   # 整理页框里的文件名
    format_notes: bool = False  # 整理页「临时信息」框里写了字没有
    #: 知识库页此刻在哪个页签、那个页签里选中的是哪一条（2026-11-24「知识库维护」：他说「这一条」时指的是它）
    knowledge_tab: str = ""
    knowledge_item: str = ""
    #: 报价页「价目表」那一段此刻在哪个页签、选中的是哪一行（2026-12-06「价目表维护」：他说「这一行」「这一格」时指的是它；
    #: 只有名字与编号、不带价——数要模型自己调工具拿）
    pricing_tab: str = ""
    pricing_item: str = ""
    #: 订单助手卡上此刻摆着的（2026-12-09，`bll/order_assist/card.env_payload`）：阶段、还要办的几项与核过的推荐、
    #: 合同预览空着哪几格、下一步。他说「照推荐来」「下一步」指的是它
    order_assist: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw) -> "Snapshot":
        raw = raw if isinstance(raw, dict) else {}
        order = raw.get("order") if isinstance(raw.get("order"), dict) else {}
        files = [str(x) for x in (raw.get("format_files") or []) if str(x or "").strip()]
        return cls(page=str(raw.get("page") or ""), page_title=str(raw.get("page_title") or ""),
                   order=dict(order), inbox=str(raw.get("inbox") or ""), format_files=files,
                   format_notes=bool(raw.get("format_notes")),
                   knowledge_tab=str(raw.get("knowledge_tab") or ""), knowledge_item=str(raw.get("knowledge_item") or ""),
                   pricing_tab=str(raw.get("pricing_tab") or ""), pricing_item=str(raw.get("pricing_item") or ""),
                   order_assist=dict(raw["order_assist"]) if isinstance(raw.get("order_assist"), dict) else {})

    def empty(self) -> bool:
        return not (self.page_title or self.order.get("order_id") is not None or self.format_files
                    or self.knowledge_tab or self.pricing_tab or self.order_assist)


def enabled() -> bool:
    """`ai_routing.yaml` 的 `agent.env_note`；没写、读不出都算开。只认写明了关的。"""
    try:
        from bll.config import load_ai_routing_config

        agent = (load_ai_routing_config() or {}).get("agent") or {}
    except Exception:  # noqa: BLE001
        return True
    if not isinstance(agent, dict):
        return True
    value = agent.get("env_note", True)
    return value is not False and str(value).strip().lower() not in ("false", "no", "off", "0", "关")


def order_line(order: dict) -> str:
    """「客户 X · 项目 Y · 订单号 JX…（编号 12）」；没号写未提供（铁律 3）。"""
    from bll.store.order_ops import order_no_text

    order = order or {}
    if order.get("order_id") is None:
        return ""
    bits = [b for b in (str(order.get("customer") or "").strip(), str(order.get("project") or "").strip()) if b]
    who = " · ".join(bits) if bits else "客户与项目未提供"
    return f"{who} · 订单号{order_no_text(order)}（order_id {int(order['order_id'])}）"


#: 订单助手那一段最多点名几项
ASSIST_ITEMS_MAX = 20


def assist_lines(assist: dict) -> list[str]:
    """订单助手卡上此刻摆着的（给模型看的几行）；没有回空表。"""
    a = assist if isinstance(assist, dict) else {}
    rows = [r for r in (a.get("items") or []) if isinstance(r, dict)]
    nxt = [str(x) for x in (a.get("next") or []) if str(x or "").strip()]
    flow = a.get("flow") if isinstance(a.get("flow"), dict) else {}
    if not rows and not nxt and not a.get("state") and not flow:
        return []
    out = ["订单助手卡上此刻摆着这一单还要办的（程序照审单详情算的，推荐的值已由程序核过、还没写进去）："]
    if a.get("state"):
        out.append("  这一单现在：" + " ".join(str(a["state"]).split())[:200])
    for r in rows[:ASSIST_ITEMS_MAX]:
        rec = str(r.get("recommended") or "")
        bit = f"  [{r.get('key')}] {r.get('label')}（{r.get('group')}；现在：{r.get('value') or '未提供'}）"
        if rec:
            bit += f"，推荐：{rec}" + (f"（{r.get('why')}）" if r.get("why") else "")
        out.append(bit)
    for g in (a.get("glass") or [])[:6]:
        out.append(f"  世上没有的玻璃：{g}")
    if nxt:
        out.append("  下一步能做的：" + "、".join(nxt))
    if flow.get("title"):
        # 订单助手的「一次问一题」（2026-12-12）：卡上此刻问他的那一题（程序照这一单的阶段排的）
        bit = f"  卡上眼下问他的（{flow.get('step') or '订单助手'}）：{flow['title']}"
        if flow.get("head"):
            bit += f"；这一项现在：{' '.join(str(flow['head']).split())[:120]}"
        out.append(bit)
        opts = [str(x) for x in (flow.get("options") or []) if str(x or "").strip()]
        if opts:
            out.append("    选项：" + " / ".join(opts))
        tail = f"    还有 {int(flow.get('left') or 0)} 题"
        if flow.get("skipped"):
            tail += f"，跳过了 {int(flow['skipped'])} 题"
        out.append(tail + "。他在卡上点了哪一个，对话里会多一行「订单助手：…」，那是他自己定的，照它办、不再问一遍。")
    out.append("  他说「照推荐来」= 用 inbox_answer 把上面标了推荐的那几项照推荐的值填进去（只填他点到的，没说就是全部）；"
               "「下一步」= 上面那几样；放进已制合同、录进 ERP 只在他明说时发起。")
    return out


def note(snap) -> str:
    """那一条 system 的正文；一样都没有回空串。"""
    s = snap if isinstance(snap, Snapshot) else Snapshot.from_dict(snap)
    if s.empty():
        return ""
    lines = ["【应用此刻的样子（系统照界面状态写的，只给你看）】"]
    if s.page_title:
        lines.append(f"用户此刻在「{s.page_title}」页。")
    line = order_line(s.order)
    if line:
        lines.append("资源页打开着的订单文件夹（当前单）：" + line + "。")
        if s.inbox:
            lines.append("这一单的审单详情：" + " ".join(s.inbox.split())[:400] + "。")
        lines += assist_lines(s.order_assist)
    elif s.page:
        lines.append("资源页没有打开哪一单的文件夹，眼下没有当前单。")
    if s.knowledge_tab:
        lines.append(f"知识库页此刻在「{s.knowledge_tab}」页签" + (f"，选中的是{s.knowledge_item}" if s.knowledge_item else "")
                     + "。")
    if s.pricing_tab:
        lines.append(f"报价页此刻在「价目表」的「{s.pricing_tab}」页签" + (f"，选中的是{s.pricing_item}" if s.pricing_item else "")
                     + "。")
    if s.format_files:
        shown = "、".join(s.format_files[:FILES_MAX])
        more = f" 等 {len(s.format_files)} 份" if len(s.format_files) > FILES_MAX else ""
        lines.append(f"整理页「要转的文件」框里放着：{shown}{more}" + ("；「临时信息」框里写了字" if s.format_notes else "") + "。")
    lines.append("用户说「这一单」「这个文件夹」「当前单」「框里的文件」"
                 + ("「这一条」" if (s.knowledge_item or s.pricing_item) else "")
                 + ("「这一行」「这一格」" if s.pricing_item else "")
                 + "指的就是上面这些；工具要 order_id / order_no 而他没说时，用当前单的；别的页上的东西他没提就别碰。")
    return "\n".join(lines)
