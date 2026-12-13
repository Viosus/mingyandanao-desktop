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

看得见另外半边屏幕（2026-12-12 用户第 8 条：「明言AI 不知道用户在哪一页、在做什么，起码要读得到另外半边屏幕上的任务」）
------------------------------------------------------------------------------------------------
- 壳层把**此刻摆在屏幕上的每一页**都交来（`screens`）：AI 栏开着时左边那一页、分屏的左右两格、单独窗口里的页、
  明言AI 占满窗口时底下压着的那一页、主窗口最小化前停着的那一页、眼睛小窗借着的那一页。每一页交几行**界面上看得见的字**
  （`lines`，每轮摆进这一段）与一份全的（`detail`，只在模型调 `screen_read` 时才交）。字由各页自己的 `env_screen()` 摘，
  界面线程上、不连库、不问模型、口令框一个字不取、没有看价权限不摘价（`activity/env_screen.py`）。
- `host`：明言AI 此刻在哪儿（panel 右半边 / page 占满窗口 / dock 眼睛的小窗 / closed）；`minimized`：主窗口最小化着没有。
- **没有 `screens` 时这一段与原先一个字不差**（网页版、老调用方不受影响）；有时把「用户此刻在明言AI 里说话（…）」与每一页一块
  摆在页名那一行的位置上，整段长度封顶（`agent.screen.note_chars`）：超了先从最后一个、不是他正在用的那一页的行起删，
  还超就一档档缩审单详情那一句与订单助手摆的项数（`_TAIL_STEPS`），最后才删他正在用的那一页（留 `PRIMARY_FLOOR` 行）；
  表头底下不空着，删光了写「这一页的字没摆下」（复核 2026-12-12：原先订单助手摆满 20 项时把正在用的那一页删得只剩表头、
  还超了上限）。「正在用」只标工作区里眼前那一格；明言AI 占满窗口底下压着的、最小化前停着的那一页不标，但排前面、最后删。
- `agent.env_note` 关着时屏幕上的字一个都不交：壳层不摘、`ChatService` 收到也拿掉（`_turn_env`）、`screen_read` 回没拿到。
- 上限在 `config/ai_routing.yaml` 的 `agent.screen`，代码层 `SCREEN_DEFAULT` 同值（老机器的 yaml 没有这一段）。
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
    #: 明言AI 此刻在哪儿（2026-12-12）：panel 右半边 / page 占满窗口 / dock 眼睛的小窗 / closed；空 = 没交
    host: str = ""
    #: 主窗口最小化着没有（2026-12-12）
    minimized: bool = False
    #: 此刻摆在屏幕上的每一页（2026-12-12）：[{key, title, role, active, lines: [str], detail: str}]，
    #: role = work / left / right / under / minimized / window / dock（`ROLE_HEADS`）
    screens: list = field(default_factory=list)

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
                   order_assist=dict(raw["order_assist"]) if isinstance(raw.get("order_assist"), dict) else {},
                   host=str(raw.get("host") or ""), minimized=bool(raw.get("minimized")),
                   screens=screens_of(raw.get("screens")))

    def empty(self) -> bool:
        return not (self.page_title or self.order.get("order_id") is not None or self.format_files
                    or self.knowledge_tab or self.pricing_tab or self.order_assist or self.screens)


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


#: 屏幕上的页摆多少（2026-12-12，`config/ai_routing.yaml` 的 `agent.screen` 同值；老机器的 yaml 没有这一段）：
#: pages_max 最多几页、page_lines 每一页摆几行、line_chars 每行最多几个字、note_chars 这一整段最多几个字、
#: detail_chars 每一页给 `screen_read` 的那一份最多几个字、budget_ms 壳层在界面线程上摘字最多花几毫秒（超了后面的页只交页名）
SCREEN_DEFAULT = {"pages_max": 4, "page_lines": 8, "line_chars": 160, "note_chars": 1800,
                  "detail_chars": 6000, "budget_ms": 40}

#: 每一格夹在哪个范围里（配置写坏了也不许一段摆几万字、或一个字不摆）
_SCREEN_RANGE = {"pages_max": (1, 8), "page_lines": (1, 40), "line_chars": (20, 1000), "note_chars": (600, 8000),
                 "detail_chars": (500, 30000), "budget_ms": (5, 500)}

#: 每一种位置在这一段里怎么说（`{title}` 是页名）。work 那一种看明言AI 在哪儿：在右半边时那一页就在左边
ROLE_HEADS = {
    "work": "工作区「{title}」页此刻：",
    "left": "工作区左半边「{title}」页此刻：",
    "right": "工作区右半边「{title}」页此刻：",
    "under": "明言AI 占满窗口之前停在「{title}」页，那一页此刻：",
    "minimized": "主窗口最小化着，最小化前停在「{title}」页，那一页此刻：",
    "window": "单独窗口里的「{title}」页此刻：",
    "dock": "眼睛小窗里的「{title}」此刻：",
}
_WORK_BESIDE_PANEL = "左边「{title}」页此刻："

#: 明言AI 在哪儿（`host`）
HOST_SAID = {"panel": "在右半边", "page": "占满窗口", "dock": "在眼睛的小窗里"}

ACTIVE_MARK = "（他正在用的就是这一页）"
SCREEN_TAIL = "每一页只摆了前几行；要看全调 screen_read（page 写页名）。这些是他此刻看到的界面上的字，不是库里的记录。"
NO_SCREENS = "这一轮没有拿到屏幕上的内容。"
#: 一页的字一行都没摆下时那一块下面写的（表头底下不许空着，复核 2026-12-12）
TRIMMED_LINE = "  （这一页的字没摆下，要看调 screen_read）"
#: 一页本来就没摘到字（时间不够、摘不出、页上没字）时那一块下面写的
UNREAD_LINE = "  （这一页上没摘到字）"
#: 这一段封顶时依次怎么缩（审单详情那一句最多几个字、订单助手摆几项）：先删不是他正在用的那几页的行，
#: 还超就照这几档缩审单详情与订单助手，最后才删他正在用的那一页（留 `PRIMARY_FLOOR` 行）
_TAIL_STEPS = ((400, 20), (200, 20), (120, 14), (120, 10), (80, 6), (60, 3), (60, 0))
PRIMARY_FLOOR = 2
#: 明言AI 占满窗口时底下压着的、最小化前停着的那一页：看不见、不标「正在用」，可那是他刚才在做的，删的时候当正在用的那一页护着
_RECENT_ROLES = ("under", "minimized")


def screen_limits() -> dict:
    """`ai_routing.yaml` 的 `agent.screen`，逐格夹在范围里；没写、写坏的格子用 `SCREEN_DEFAULT`。永不抛。"""
    try:
        from bll.config import load_ai_routing_config

        agent = (load_ai_routing_config() or {}).get("agent") or {}
        got = agent.get("screen") if isinstance(agent, dict) else None
    except Exception:  # noqa: BLE001
        got = None
    got = got if isinstance(got, dict) else {}
    out = dict(SCREEN_DEFAULT)
    for key, (low, high) in _SCREEN_RANGE.items():
        raw = got.get(key)
        if raw is None or isinstance(raw, bool):
            continue
        try:
            value = int(float(raw))
        except (TypeError, ValueError, OverflowError):
            continue
        out[key] = max(low, min(high, value))
    return out


def _one_line(text, limit: int) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[: max(1, limit - 1)] + "…"


def screens_of(raw) -> list:
    """壳层交来的 `screens` 照样子收：不是表、缺页名的扔掉，每格都是字。"""
    out = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "").strip()
        title = str(item.get("title") or key).strip()
        if not title:
            continue
        lines = [str(x) for x in (item.get("lines") or []) if str(x or "").strip()]
        out.append({"key": key, "title": title, "role": str(item.get("role") or "work"),
                    "active": bool(item.get("active")), "lines": lines, "detail": str(item.get("detail") or "")})
    return out


def clip_screen(raw, limits: dict | None = None) -> dict:
    """一页交来的字按上限收：最多 `page_lines` 行、每行 `line_chars` 字（空白并成一个）、`detail` 最多 `detail_chars` 字。"""
    lim = dict(SCREEN_DEFAULT) if limits is None else {**SCREEN_DEFAULT, **limits}
    raw = raw if isinstance(raw, dict) else {}
    lines = []
    for text in raw.get("lines") or []:
        line = _one_line(text, int(lim["line_chars"]))
        if line:
            lines.append(line)
        if len(lines) >= int(lim["page_lines"]):
            break
    detail = str(raw.get("detail") or "").strip()
    cap = int(lim["detail_chars"])
    if len(detail) > cap:
        detail = detail[:cap] + "…"
    return {"lines": lines, "detail": detail}


def _screen_head(item: dict, host: str) -> str:
    role = item.get("role") or "work"
    if role == "work" and host == "panel":
        head = _WORK_BESIDE_PANEL
    else:
        head = ROLE_HEADS.get(role, ROLE_HEADS["work"])
    out = head.format(title=item.get("title") or item.get("key") or "")
    # 「正在用」只给工作区里眼前那一格：明言AI 占满窗口底下压着的、最小化前停着的看不见，表头自己说「之前停在」
    if item.get("active") and role not in _RECENT_ROLES:
        tail = "此刻："
        out = (out[: -len(tail)] + ACTIVE_MARK + tail) if out.endswith(tail) else out + ACTIVE_MARK
    return out


def _primary(item: dict) -> bool:
    """他正在用的那一页，或明言AI 占满窗口 / 主窗口最小化之前他停着的那一页：排前面、删的时候最后删。"""
    return bool(item.get("active")) or str(item.get("role") or "") in _RECENT_ROLES


def _ordered(screens: list) -> list:
    """他正在用的（或刚才停着的）那一页排前面，别的照壳层交来的先后。"""
    return [s for s in screens if _primary(s)] + [s for s in screens if not _primary(s)]


def _screen_blocks(snap: "Snapshot") -> list:
    """[(表头, 缩进两格的那几行, 是不是要护着的那一页)]：每一页一块。"""
    lim = screen_limits()
    out = []
    for item in _ordered(snap.screens)[: int(lim["pages_max"])]:
        clipped = clip_screen(item, lim)
        out.append((_screen_head(item, snap.host), ["  " + x for x in clipped["lines"]], _primary(item)))
    return out


def _fit(head: list, blocks: list, tail: list, cap: int, floor: int = 0) -> list:
    """整段超过 `cap` 个字时，从最后一个、不是要护着的那一页起一行一行删，再删要护着的那一页（留 `floor` 行）。
    表头底下不空着：删光了写 `TRIMMED_LINE`、本来就没字写 `UNREAD_LINE`。"""
    work = [(hdr, list(body), bool(body), keep) for hdr, body, keep in blocks]

    def render() -> list:
        out = list(head)
        for hdr, body, had, _keep in work:
            out.append(hdr)
            out += body or [TRIMMED_LINE if had else UNREAD_LINE]
        return out + tail

    def size() -> int:
        return len("\n".join(render()))

    order = [(i, 0) for i in range(len(work) - 1, -1, -1) if not work[i][3]] + \
            [(i, max(0, int(floor))) for i in range(len(work) - 1, -1, -1) if work[i][3]]
    for i, keep_n in order:
        while size() > cap and len(work[i][1]) > keep_n:
            work[i][1].pop()
    return render()


def _match(item: dict, want: str, host: str) -> bool:
    if not want:
        return True
    key, title, role = item.get("key") or "", item.get("title") or "", item.get("role") or ""
    if want in (key, title) or (title and (want in title or title in want)):
        return True
    words = {"左边": ("left",) + (("work",) if host == "panel" else ()), "右边": ("right",),
             "工作区": ("work", "left", "right"), "单独窗口": ("window",), "窗口": ("window",),
             "小窗": ("dock",), "眼睛": ("dock",), "最小化": ("minimized",), "底下": ("under",)}
    for word, roles in words.items():
        if word in want and role in roles:
            return True
    # 「这一页」：他正在用的那一页；明言AI 占满窗口 / 最小化着时是他刚才停着的那一页
    return want in ("这一页", "当前页", "正在用的") and _primary(item)


def screen_text(raw, page: str = "") -> str:
    """`screen_read` 交给模型的那一份：`page` 认页 key、页名或 左边 / 右边 / 工作区 / 单独窗口 / 小窗；
    不给就交全部在屏幕上的页（他正在用的那一页在前）。认不出的照实说此刻屏幕上有哪几页。"""
    snap = raw if isinstance(raw, Snapshot) else Snapshot.from_dict(raw)
    if not snap.screens:
        return NO_SCREENS
    lim = screen_limits()
    want = str(page or "").strip().strip("「」『』\"'").strip()
    if want.endswith("页") and len(want) > 1 and want not in ("这一页", "当前页"):
        want = want[:-1]
    hits = [s for s in _ordered(snap.screens) if _match(s, want, snap.host)]
    if not hits:
        shown = "、".join(f"「{s['title']}」" for s in _ordered(snap.screens))
        return f"此刻屏幕上没有「{want}」页；在屏幕上的是：{shown}。"
    parts = []
    for item in hits[: int(lim["pages_max"])]:
        clipped = clip_screen({"lines": item.get("lines"), "detail": item.get("detail")},
                              {**lim, "page_lines": 40})
        body = clipped["detail"] or "\n".join(clipped["lines"]) or "（这一页上没摘到字）"
        parts.append(_screen_head(item, snap.host) + "\n" + body)
    return "这是发这一句（或点确认卡）那一刻屏幕上的界面文字，不是库里的记录：\n\n" + "\n\n".join(parts)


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


def assist_lines(assist: dict, max_items: int = ASSIST_ITEMS_MAX) -> list[str]:
    """订单助手卡上此刻摆着的（给模型看的几行）；没有回空表。`max_items` 比缺省少（这一段封顶时缩的，`note`）
    时没摆下的几项说一句有几项。"""
    a = assist if isinstance(assist, dict) else {}
    rows = [r for r in (a.get("items") or []) if isinstance(r, dict)]
    nxt = [str(x) for x in (a.get("next") or []) if str(x or "").strip()]
    flow = a.get("flow") if isinstance(a.get("flow"), dict) else {}
    if not rows and not nxt and not a.get("state") and not flow:
        return []
    out = ["订单助手卡上此刻摆着这一单还要办的（程序照审单详情算的，推荐的值已由程序核过、还没写进去）："]
    if a.get("state"):
        out.append("  这一单现在：" + " ".join(str(a["state"]).split())[:200])
    shown = max(0, min(int(max_items), ASSIST_ITEMS_MAX))
    for r in rows[:shown]:
        rec = str(r.get("recommended") or "")
        bit = f"  [{r.get('key')}] {r.get('label')}（{r.get('group')}；现在：{r.get('value') or '未提供'}）"
        if rec:
            bit += f"，推荐：{rec}" + (f"（{r.get('why')}）" if r.get("why") else "")
        out.append(bit)
    if shown < ASSIST_ITEMS_MAX and len(rows) > shown:
        out.append(f"  另有 {len(rows) - shown} 项这里没摆下（卡上都有；要看全调 inbox_status）。")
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
    """那一条 system 的正文；一样都没有回空串。没有 `screens` 时与 2026-12-12 之前一个字不差。"""
    s = snap if isinstance(snap, Snapshot) else Snapshot.from_dict(snap)
    if s.empty():
        return ""
    lines = ["【应用此刻的样子（系统照界面状态写的，只给你看）】"]
    where = HOST_SAID.get(s.host) if s.screens else ""
    if where:
        lines.append(f"用户此刻在明言AI 里说话（明言AI {where}）。")
    elif s.page_title:
        lines.append(f"用户此刻在「{s.page_title}」页。")
    head = list(lines)
    blocks = _screen_blocks(s) if s.screens else []
    if not blocks:
        return "\n".join(head + _rest(s, blocks))
    # 封顶（复核 2026-12-12：订单助手摆 20 项时后面那一截就把整段顶满，原先只会删屏幕上的行，把他正在用的那一页删得
    # 只剩表头、还超了上限）：先删不是他正在用的那几页的行，还超就一档档缩审单详情与订单助手，最后才删他正在用的那一页
    cap = int(screen_limits()["note_chars"])
    out: list = []
    for inbox_chars, assist_max in _TAIL_STEPS:
        out = _fit(head, blocks, _rest(s, blocks, inbox_chars, assist_max), cap, floor=PRIMARY_FLOOR)
        if len("\n".join(out)) <= cap:
            return "\n".join(out)
    # 缩到头还超（上限配得极小）：他正在用的那一页至少留第一行——宁可超一点，也不让模型读到一页空的
    inbox_chars, assist_max = _TAIL_STEPS[-1]
    return "\n".join(_fit(head, blocks, _rest(s, blocks, inbox_chars, assist_max), cap, floor=1))


def _rest(s: "Snapshot", blocks: list, inbox_chars: int = 400, assist_max: int = ASSIST_ITEMS_MAX) -> list:
    """页名那一行（与屏幕上的几页）之后的那几行：当前单、审单详情、订单助手、知识库 / 报价页签、整理框、末尾两句。
    缺省两格时与原先一个字不差；`note` 封顶时传小的进来缩。"""
    lines: list = []
    line = order_line(s.order)
    if line:
        if str(s.order.get("source") or "") == "search":
            lines.append("资源页检索栏「订单号」里填着这一单（当前单）：" + line + "。")
        else:
            lines.append("资源页打开着的订单文件夹（当前单）：" + line + "。")
        if s.inbox:
            lines.append("这一单的审单详情：" + " ".join(s.inbox.split())[:int(inbox_chars)] + "。")
        lines += assist_lines(s.order_assist, assist_max)
    elif s.page:
        lines.append("资源页没有打开哪一单的文件夹，眼下没有当前单。")
    if s.knowledge_tab:
        lines.append(f"知识库页此刻在「{s.knowledge_tab}」页签" + (f"，选中的是{s.knowledge_item}" if s.knowledge_item else "")
                     + "。")
    if s.pricing_tab:
        lines.append(f"报价页此刻在「价目表」的「{s.pricing_tab}」页签" + (f"，选中的是{s.pricing_item}" if s.pricing_item else "")
                     + "。")
    # 整理页摆在屏幕上、那一块里已经有它摘的字（框里的文件名在里面）时，不再另说一遍
    format_shown = any(x.get("key") == "format" and x.get("lines") for x in s.screens)
    if s.format_files and not format_shown:
        shown = "、".join(s.format_files[:FILES_MAX])
        more = f" 等 {len(s.format_files)} 份" if len(s.format_files) > FILES_MAX else ""
        lines.append(f"整理页「要转的文件」框里放着：{shown}{more}" + ("；「临时信息」框里写了字" if s.format_notes else "") + "。")
    if blocks:
        lines.append(SCREEN_TAIL)
    lines.append("用户说「这一单」「这个文件夹」「当前单」「框里的文件」"
                 + ("「这一页」「屏幕上的」「这个」「左边那个」" if blocks else "")
                 + ("「这一条」" if (s.knowledge_item or s.pricing_item) else "")
                 + ("「这一行」「这一格」" if s.pricing_item else "")
                 + "指的就是上面这些"
                 + ("（从这里说起，别反问他在哪一页）" if blocks else "")
                 + "；工具要 order_id / order_no 而他没说时，用当前单的；别的页上的东西他没提就别碰。")
    return lines
