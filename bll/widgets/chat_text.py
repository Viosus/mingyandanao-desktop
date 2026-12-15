"""明言AI 对话上的字与判据：电脑版对话页与网页版用同一份（2026-10-27 网页版第 4 期从界面层挪来）。

原先都在 `activity/chat_activity.py`、`ui/widgets/chat_bubbles.py`、`ui/widgets/file_drop.py`、`ui/widgets/flow_label.py`
里；网页版服务端在 Linux 上没有 Qt，同一套说法与判据不能抄两份（2026-10-26 网页版第 1 期立的做法：网页要用的电脑版拼字
与判据先挪进 bll，电脑版转调同一份）。电脑版那几处原来的名字都还在（转引），行为逐字不变。

这里有的（改对话页上的字改这一份，两边一起变）：
- 空对话的问候与示例问题（`GREETING` / `EXAMPLE_QUESTIONS`，铁律 12 放行的那两样，`tests/hint_allowlist.py` 登着）；
- 对话列表上的名字（`session_label`：维护模式、别的工作模式加前缀，只用于显示）；
- 打开一个对话先摆几条（`history_render_turns`，ui.yaml `chat.history_render_turns`）；
- 工具条的参数 / 结果截到多长（`clip`）、一条记录里的工具记录（`tool_trace`）；
- 确认卡与工具条上逐项那几行的限值（`ROW_VALUE_LIMIT` 等，2026-12-06）；
- 回答里的网址（`link_parts`，2026-10-12 联网查：来源网址要点得开）；
- 放进对话的文件判读（`describe_file` 一族）与「解析入库」之后卡片上那句话（`import_said`）；
- 这个对话里放进来的文件哪几份算「最近那一批」（`context_rows` / `remember_row`，2026-10-14）。
零 Qt；只用标准库与 bll。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

#: 空对话的问候（2026-09-24 照抄得到，2026-09-28 删提示那一轮拍板留下）
GREETING = "你好，来和明言AI聊聊"

#: 空对话时摆出来的示例问题（点了就发这一句）
EXAMPLE_QUESTIONS = (
    "任务单 JX260801004.1 是哪个客户的？有几片玻璃？",
    "最近一次信息核对发现了什么问题？",
    "中空玻璃充氩气，AI 规则里是怎么写的",
    "把「客户带料要去掉切割工序」记进知识库",
)

#: 明言AI 的常用工具栏（2026-11-01，用户「平常收起为一个图标，点击可以展开」）：(键, 名字, 图标)。
#: 电脑版 `ui/widgets/chat_tools_bar` 与网页版 `/api/chat/meta` 同一份；以后新工具往这里加
#: 2026-11-22 加「知识库引导」：开一个「知识库引导」模式的新对话，明言AI 一类一类问该放什么（`bll/ai/work_modes.KB_GUIDE`）
#: 2026-11-24 加「知识库维护」：开一个「知识库维护」模式的新对话、不替人发话（`bll/ai/work_modes.KB_MAINTAIN`）
#: 2026-12-06 加「价目表维护」：开一个「价目表维护」模式的新对话、不替人发话（`bll/ai/work_modes.PRICE_MAINTAIN`）
#: 2026-12-15 加「创建助手」：开一个「创建助手」模式的新对话，明言AI 带着把他的一件活建成助手（`bll/ai/work_modes.AGENT_BUILD`）
CHAT_TOOLS = (("rule_optimize", "优化转换规则", "tune"), ("kb_guide", "知识库引导", "book"),
              ("kb_maintain", "知识库维护", "edit"), ("agent_build", "创建助手", "plus"),
              ("price_maintain", "价目表维护", "tag"))


def chat_tools() -> list[tuple[str, str, str]]:
    """这个人此刻能用的那几样：看不到 AI 规则的人（2026-11-01 权限管理）「优化转换规则」不摆；看不到公司知识库、
    岗位用不了知识库的人「知识库引导」不摆（`work_modes.kb_guide_allowed`）。判不出来照旧摆着。
    「价目表维护」只给岗位用得了价目表、又有「维护价格」的人（`work_modes.price_maintain_allowed`）：**判不出不摆**（价钱 fail closed）。
    「创建助手」只给建得了助手的人（`work_modes.agent_build_allowed`，判不出不摆）。"""
    try:
        from bll.auth import limits

        rules_ok = limits.can_view_rules()
    except Exception:  # noqa: BLE001 - 判不出来就照旧摆
        rules_ok = True
    try:
        from bll.ai import work_modes

        guide_ok = work_modes.kb_guide_allowed()
        maintain_ok = work_modes.kb_maintain_allowed()
    except Exception:  # noqa: BLE001
        guide_ok = maintain_ok = True
    try:
        from bll.ai import work_modes as _modes

        price_ok = _modes.price_maintain_allowed()
    except Exception:  # noqa: BLE001 - 判不出不摆
        price_ok = False
    try:
        from bll.ai import work_modes as _build

        build_ok = _build.agent_build_allowed()
    except Exception:  # noqa: BLE001 - 判不出不摆
        build_ok = False
    return [t for t in CHAT_TOOLS if (t[0] != "rule_optimize" or rules_ok) and (t[0] != "kb_guide" or guide_ok)
            and (t[0] != "kb_maintain" or maintain_ok) and (t[0] != "price_maintain" or price_ok)
            and (t[0] != "agent_build" or build_ok)]


def session_label(title: str, mode: str, names: dict | None = None) -> str:
    """会话在列表里的显示名。维护模式加纯文字前缀（铁律 5 禁图形记号）；别的工作模式（2026-10-16）
    前面加模式的名字（`names` = 模式键 → 名字；认不出的——人建的模式删了、是别人的——不加）。

    **只用于显示**：落库、重命名预填走原始标题，绝不能让「维护 · 」回流进库
    ——那样重命名一次就叠一层前缀。
    """
    if mode == "maintenance":
        return f"维护 · {title}"
    name = (names or {}).get(mode) if mode and mode != "normal" else ""
    return f"{name} · {title}" if name else title


#: 打开一个对话时先摆最后几条记录（一条 = chat_turns 的一行，连同它的工具条），更早的由消息列
#: 最上面那颗「更早的对话」一批一批往上补，一条都不丢（2026-10-04 用户拍板 D12「按推荐」）。
#: **ui.yaml 的 `chat.history_render_turns` 可改，这里是同一份缺省**（铁律 4）：装过的机器那份
#: ui.yaml 是当初写出来的，读不到这一格就照这个数摆。写坏了（不是整数）退回缺省，越界夹进范围。
HISTORY_RENDER_DEFAULT = 40
HISTORY_RENDER_LIMITS = (1, 1000)


def history_render_turns() -> int:
    """现读 `ui.yaml` 的 `chat.history_render_turns`：打开对话时先摆几条、每点一次「更早的对话」补几条。"""
    try:
        from bll.config import load_ui_config

        value = ((load_ui_config() or {}).get("chat") or {}).get(
            "history_render_turns", HISTORY_RENDER_DEFAULT)
        if isinstance(value, bool):        # YAML 里写个 yes，int(True) 是 1——那是写坏了，不是 1 条
            raise TypeError(value)
        number = int(value)
    except Exception:  # noqa: BLE001 - 配置坏了按缺省摆，不拦对话页
        number = HISTORY_RENDER_DEFAULT
    lo, hi = HISTORY_RENDER_LIMITS
    return max(lo, min(number, hi))


#: 订单助手卡与消息列之间那根上下可拖的分隔条（2026-12-12 用户第 7 条：「订单助手卡太小，有时滚不动」）：
#: 卡露出来时占消息列 + 卡这一块的几成（`assist_share`，人拖过就记下拖到的那一份）、消息列至少留多高、
#: 卡里面那一块（不收起时）至少多高（像素，按字号缩放）。**ui.yaml 的 `chat.*` 可改，这里是同一份缺省**（铁律 4），
#: 模板 `config/ui.example.yaml` 同值（`tests/test_order_assist_layout_offscreen.py` 钉着）
ASSIST_LAYOUT_DEFAULT = {"assist_share": 0.55, "messages_min_px": 120, "assist_min_px": 140}
ASSIST_LAYOUT_LIMITS = {"assist_share": (0.2, 0.85), "messages_min_px": (60, 400), "assist_min_px": (80, 400)}
#: 卡占满整个 AI 栏（消息列收没了）：2026-12-13 用户「显示的窗口太小，需要能沾满整个ai会话框，且调整大小的方法要更清晰可见，
#: 比如在边框上加一个双向箭头按键负责调整大小」——分隔条正中那颗双向箭头点一下占满、再点一下还原（拖到顶也算占满）。
#: 人点过就记进 ui.yaml 的 `chat.assist_full`；只认 YAML 的 true，别的一律当没占满。模板同值
ASSIST_FULL_DEFAULT = False


def assist_layout() -> dict:
    """现读 `ui.yaml` 的 `chat.assist_share / messages_min_px / assist_min_px / assist_full`：逐项读，写坏了的那一项退回缺省
    （YAML 里写个 yes 不算 1），越界夹进范围。老机器那份 ui.yaml 没有这几格就照缺省。`assist_full` 只认真的 true。"""
    try:
        from bll.config import load_ui_config

        chat = (load_ui_config() or {}).get("chat") or {}
        if not isinstance(chat, dict):
            chat = {}
    except Exception:  # noqa: BLE001 - 配置坏了按缺省摆，不拦对话页
        chat = {}
    out = {}
    for key, default in ASSIST_LAYOUT_DEFAULT.items():
        value = chat.get(key, default)
        try:
            if isinstance(value, bool):
                raise TypeError(value)
            number = float(value) if isinstance(default, float) else int(value)
            if number != number:            # NaN
                raise ValueError(value)
        except (TypeError, ValueError, OverflowError):
            number = default
        lo, hi = ASSIST_LAYOUT_LIMITS[key]
        out[key] = max(lo, min(number, hi))
    out["assist_full"] = chat.get("assist_full", ASSIST_FULL_DEFAULT) is True
    return out


def save_assist_full(full: bool) -> bool:
    """分隔条正中那颗双向箭头点了（或拖到顶、从顶上拖下来）：卡占不占满整个 AI 栏记进 `ui.yaml` 的 `chat.assist_full`。
    写不进去不抛（这一次照样是占满的样子，下次打开照缺省）。"""
    value = bool(full)
    try:
        from bll.config import update_ui_config

        update_ui_config(chat={"assist_full": value})
    except Exception:  # noqa: BLE001 - 记不住只是下次照缺省
        pass
    return value


def save_assist_share(share: float) -> float:
    """人拖了那根分隔条：把卡占的那几成记进 `ui.yaml` 的 `chat.assist_share`（夹进范围、留三位）。返回记下的数。
    写不进去不抛（这一次照样是拖到的那么高，下次打开照缺省）。"""
    lo, hi = ASSIST_LAYOUT_LIMITS["assist_share"]
    try:
        value = round(max(lo, min(float(share), hi)), 3)
    except (TypeError, ValueError, OverflowError):
        value = ASSIST_LAYOUT_DEFAULT["assist_share"]
    try:
        from bll.config import update_ui_config

        update_ui_config(chat={"assist_share": value})
    except Exception:  # noqa: BLE001 - 记不住只是下次照缺省
        pass
    return value


#: 工具条展开后参数、结果各摆多长（再长截掉，后面写「（已截断）」）
TOOL_ARG_LIMIT = 600
TOOL_RESULT_LIMIT = 800

#: 确认卡与工具条上「要做的事」那一句下面逐项「中文名：值」的几行（2026-12-06 用户：「每次都不用自然语言告诉用户执行的
#: 指令和代码是什么意思」；数据由 `bll/ai/tool_brief.py` 出，电脑版与网页版同一份）：
#: 值在行里最多摆几个字（再长截短，全文另给）、截短之后全文最多给几个字；逐件那几行（每格 / 每条一句）随对话存档时只留前几条
ROW_VALUE_LIMIT = 120
ROW_FULL_LIMIT = 2000
LINES_SHOWN = 8
#: 逐件那几行前 `LINES_SHOWN` 条直接摆，其余点一次「另有 N 格」再补一块，一块最多这么多条（一块一个标签，
#: 5000 格的表也不会建出几千个控件）
LINES_PAGE = 300

#: 那块原始参数（JSON）收在这颗平键后面（铁律 2：参数原值一字不差，只是不摆在面上）；多项卡每一项的逐项行能收起来
RAW_ARGS_OPEN = "展开原始参数"
RAW_ARGS_CLOSE = "收起原始参数"
ROWS_FOLD = "收起明细"
ROWS_UNFOLD = "展开明细"


def more_said(count: int, unit: str = "项") -> str:
    """逐件那几行还没摆出来的有几条：「另有 72 格」。"""
    return f"另有 {int(count)} {unit or '项'}"


def card_title(title: str) -> str:
    """确认卡的标题就是那一问：「确认改价？」。"""
    return f"确认{title}？"


def raw_args_text(arguments, limit: int = 0) -> str:
    """「展开原始参数」里摆的那一块：空的、只有一对花括号的不摆（回空串）；`limit` 给了就截长（只读工具条）。"""
    text = str(arguments or "").strip()
    if text in ("", "{}"):
        return ""
    return clip(text, limit) if limit else text


def brief_for_display(brief, tool: str, arguments) -> dict:
    """界面要摆的那一份 brief：对话服务交来的（事件里、存档里）形状对就用它；没有（只读工具、老记录）就按参数
    现算通用渲染——句子空着、逐项「中文名：值」（`bll/ai/tool_brief.payload`，不读库）。永不抛。

    电脑版工具条第一次点开时、网页版交给浏览器之前都调这一处，两端摆出来的是同一份。"""
    from bll.ai import tool_brief

    got = tool_brief.read(brief)
    if got is not None:
        return got
    try:
        args = json.loads(str(arguments or "") or "{}")
    except ValueError:
        args = {}
    made = tool_brief.read(tool_brief.payload(None, str(tool or ""), args if isinstance(args, dict) else {}))
    if made is not None:
        return made
    return {"title": "", "said": "", "rows": [], "lines": [], "unit": tool_brief.DEFAULT_UNIT, "more": 0}


def brief_text(brief) -> str:
    """那一句与逐项几行的纯文字（一行一条「名字：值」）。网页版确认卡的 `facts` 那一格摆它：还没刷新的老页面
    只认 `facts`，换了新页面的读 `brief`（留一个版本）。"""
    got = brief if isinstance(brief, dict) else {}
    out = [str(got.get("said") or "").strip()]
    out += [f"{row.get('name')}：{row.get('value')}" for row in got.get("rows") or [] if isinstance(row, dict)]
    return "\n".join(line for line in out if line)


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[:limit] + "…（已截断）"


def tool_trace(turn: dict) -> list[dict] | None:
    """一条记录里按 tool_calls_json 记下的工具调用：[{name, arguments, result, brief}]。

    `brief` = 写操作存档时一起记下的「要做的事」那一句与逐项几行（2026-12-06，`bll/ai/tool_brief.archived`）；
    只读工具、老记录没有这一格，是 None——**不现场重算**（对象可能已经改了、删了，重算出来的「从 A 改成 B」是假话）。
    形状不对的当没有（`tool_brief.read`）。

    记录坏了（不是 JSON、不是一列工具调用）回 None——调用方照样摆这一条，工具条那一格换成一句说明
    （2026-10-04 复核 #3：原先抛异常，点「更早的对话」撞上就是「点了没反应」）。"""
    try:
        from bll.ai.tool_brief import read as read_brief

        out = []
        for t in json.loads(turn.get("tool_calls_json") or "[]"):
            out.append({"name": str(t.get("name")), "arguments": str(t.get("arguments") or ""),
                        "result": str(t.get("result") or ""), "brief": read_brief(t.get("brief"))})
        return out
    except (ValueError, TypeError, AttributeError):
        return None


#: 回答里认作网址的那一段（2026-10-12 联网查）；尾巴上黏着的标点还给正文
#: （`sanitize` 把 `[字](网址)` 改成「字（网址）」，不还回去点开的是 `…）`）
URL_RE = re.compile(r"https?://\S+")
URL_TRAIL = "。，、；：！？）)]}>」』》\"'.,;:!?"


def link_parts(text: str) -> list[tuple[str, str]]:
    """一段纯文字切成 [("text", 字) | ("url", 网址)]；没有网址就是整段一个 ("text", …)。"""
    text = str(text or "")
    parts: list[tuple[str, str]] = []
    last = 0
    for m in URL_RE.finditer(text):
        url = m.group(0)
        trail = ""
        while url and url[-1] in URL_TRAIL:
            trail = url[-1] + trail
            url = url[:-1]
        before = text[last:m.start()] + ("" if url else trail)
        if before:
            parts.append(("text", before))
        if url:
            parts.append(("url", url))
            if trail:
                parts.append(("text", trail))
        last = m.end()
    if text[last:] or not parts:
        parts.append(("text", text[last:]))
    return parts


# ---------------------------------------------------------------- 放进对话的文件

FMT_ZH = {
    "xls": "老版 Excel", "xlsx": "Excel", "docx": "Word", "dxf": "DXF 图纸",
    "pdf_text": "PDF（有文字层）", "pdf_scan": "PDF（扫描件）",
    "dwg": "DWG 图纸", "image": "图片", "unknown": "认不出的格式",
    # 2026-10-04 换成按内容判档（sniff）之后多出来的几档
    "pdf_vector": "PDF（矢量图纸）", "pdf_scan_marked": "PDF（扫描件，上面描过线）",
    "csv": "CSV 表格", "doc": "老版 Word", "text": "文本", "xls_html": "网页表格改名的假 Excel",
    "rtf": "RTF 文档", "xml_sheet": "Excel 2003 XML 表格",      # 2026-10-25 老格式
    "archive": "压缩包",                                          # 2026-11-18
}
KIND_ZH = {
    "contract": "合同", "material_list": "料单", "task_sheet": "任务单", "base_sheet": "底单",
    "drawing": "图纸", "quote": "报价", "unknown": "未分类",
}


def sniff_fmt(path: str | Path) -> str:
    """按内容判档（`bll.formats.sniff`，pdfium，毫秒级），换成导入那一侧认的老格式名
    （`config/sources.yaml` 的 `auto_parse` 与上面的 `FMT_ZH` 都按这套词写着）。

    换名只此一处：`bll.parsers.registry.legacy_kind`（2026-10-04 W09 收回去的）。`pdf_vector`、`pdf_scan_marked`
    在 `auto_parse` 里没有，「解析入库」于是灰着——矢量图纸交给任务单解析器只会存出一张空壳任务单。
    """
    from bll.formats.sniff import sniff
    from bll.parsers.registry import legacy_kind

    return legacy_kind(sniff(path), path)


def describe_file(path: str | Path, *, name: str | None = None) -> tuple[str, str, str]:
    """(格式, 文档类型, 一行数据：格式 · 从文件名看像什么 · 大小)。认不出的如实说，不猜。

    `name`：文件名（网页版暂存的文件在磁盘上叫随机名，单据类型要照人放进来时的原名认）；不给就用路径的名字。
    2026-09-28 铁律 12：原先后面还接一句「扫描件与图片不能自动解析入库；点「让 AI 读」……」——灰着就是灰着。
    2026-10-04（卡顿与瘦身 W06）：判档换成 `sniff_fmt`（pdfium），不再走 pdfplumber。
    """
    from bll.sources.scanner import classify_doc_kind

    p = Path(path)
    fmt = sniff_fmt(p)
    kind = classify_doc_kind(name or p.name)

    fmt_zh = FMT_ZH.get(fmt, fmt)
    kind_zh = KIND_ZH.get(kind, kind)
    size_mb = 0.0
    try:
        size_mb = p.stat().st_size / (1024 * 1024)
    except OSError:
        pass

    bits = [fmt_zh]
    bits.append(f"看文件名像{kind_zh}" if kind != "unknown" else "从文件名看不出是什么单据")
    if size_mb >= 0.1:
        bits.append(f"{size_mb:.1f} MB")
    return fmt, kind, "　·　".join(bits)


def can_parse(fmt: str) -> bool:
    """这一档能不能「解析入库」（扫描件、图片、矢量图纸不能：`scanner.can_auto_parse`）。
    压缩包能（2026-11-18）：拆开、里面每一份照各自的档解析（`importer._import_archive`），解析不了的那几份只登记。"""
    from bll.sources.scanner import can_auto_parse

    return fmt == "archive" or can_auto_parse(fmt)


def pdf_pages(path: str | Path) -> int:
    """这份 PDF 几页；数不出来是 0（那就不摆选页那一格）。"""
    try:
        from bll.formats.pdf_rotate import page_count

        return int(page_count(path) or 0)
    except Exception:  # noqa: BLE001 - 数不出页就当没得选，不拦着放文件
        return 0


#: 放进对话的文件那张卡片最下面一行：排着 / 正在登记上云（2026-12-13 用户：放进去就默认让 AI 读，不要人确认；
#: 电脑版卡片上「让 AI 读 / 解析入库… / 取消」三颗键撤了，`ui/widgets/file_drop.py` 文件头）
DROP_QUEUED = "等着放进对话"
DROP_RUNNING = "正在放进对话"


def import_said(conn, result, action: str, asked_order_id, where_said: str) -> str:
    """卡片上那句话：干了什么 **＋ 东西到了哪儿**（2026-09-20 用户「完全不知道解析成什么样、到了哪里」）。

    `result.message` 本来就说清了「解析成什么、几行」，缺的一直是去向。所以这里一律照 `result.order_id`
    ——**真正落到的那一单**——说话，选的和落的不是同一单时再由 `elsewhere_note` 点名（一份任务单写着
    几个订单号会分到几单；先前挂过别的单的那份文件照旧挂在那一单），照「我让它挂哪」说话就是报了个假位置。
    2026-10-23 起合同上的合同号不读：合同也挂到选的那一单；没号的单照 `order_said` 用客户与项目认。
    2026-09-28 铁律 12：只说结果与去向，不接下一步。
    """
    from bll.sources.importer import elsewhere_note
    from bll.store.order_ops import order_said_of

    bits = [str(result.message or "").strip()]
    if not result.ok:
        return " ".join(b for b in bits if b)
    if action == "register" and result.file_id:
        bits.append(f"文件编号 #{int(result.file_id)}。")
    if action == "parse":
        if result.order_id:
            bits.append(f"已归到{order_said_of(conn, result.order_id)}名下。")
        else:
            bits.append("还没挂到任何一单。"
                        + (f"（这次选的是：{where_said}）" if where_said else ""))
        note = elsewhere_note(conn, [result], asked_order_id)
        if note:
            bits.append(note.strip())
    if getattr(result, "cloud_note", ""):
        # 入库成功而只存在这台机器上，是「换台机器就看不见」的隐性失败（铁律 3）
        bits.append(f"还没上云：{result.cloud_note}")
    return " ".join(b for b in bits if b)


#: 「解析入库 · 挂到哪一单」那扇窗里选的是哪一种（`where_said` 的第一个参数）
WHERE_CURRENT, WHERE_PICK, WHERE_NONE = "current", "pick", "none"


def where_said(choice: str, label: str = "") -> str:
    """「挂到哪一单」选了什么，说成一句（卡片上「还没挂到任何一单。（这次选的是：…）」的括号里用）。
    `label`：当前这一单的订单号（没号给空），或挑中的那一单在列表上的那一行字。"""
    if choice == WHERE_CURRENT:
        return f"挂到当前这一单「{label or '订单号未提供'}」名下"
    if choice == WHERE_PICK and label:
        return f"挂到「{label}」名下"
    return "先不挂单"


def remember_row(rows: list, file_id: int, name: str, seq: int, pick: dict | None = None,
                 role: str = "") -> list:
    """这个对话的文件名单里记下一份拿到了编号的文件（就地改 `rows` 并交回）。

    同一份放两次只记一次，但挪到最后——「刚放进来的」按最近那次算。`seq` = 放的时候这个对话里已经发过几句话；
    `pick` = PDF 选了页时的 {"pages": [从 0 数], "page_total": N}（2026-10-24），卡片上「核对项」勾过时多一格
    `check`（2026-11-04）；
    `role` = 「优化转换规则」里这一份是人工做的还是输入（2026-11-01，`bll/rules/optimize.ROLE_HUMAN` / `ROLE_INPUT`），别的对话空着。"""
    rows[:] = [r for r in rows if r.get("file_id") != int(file_id)]
    row = {"file_id": int(file_id), "name": str(name or ""), "seq": int(seq or 0)}
    row.update(pick or {})
    if role:
        row["role"] = str(role)
    rows.append(row)
    return rows


def context_rows(rows: list) -> list[dict]:
    """名单 → 每轮随消息交给对话服务的那一份，**新的在前**。每份带 `batch`：最近那一批（seq 最大的那几份，
    即最近一次放文件那一回放进来的）为真，工具不传编号时只用它们（2026-10-14 用户「正确读取用户最近发的文件」）。"""
    if not rows:
        return []
    top = max(int(r.get("seq") or 0) for r in rows)
    out = []
    for r in reversed(rows):
        one = {"file_id": r["file_id"], "name": r.get("name") or "",
               "batch": int(r.get("seq") or 0) == top}
        if r.get("pages"):
            # 卡片上选了页的那一份（2026-10-24）：工具只取那几页，给模型的提示里也说一句
            one["pages"] = list(r["pages"])
            one["page_total"] = int(r.get("page_total") or 0)
        if r.get("role"):
            # 「优化转换规则」里人工做的 / 输入（2026-11-01）：工具不写编号时按它挑
            one["role"] = str(r["role"])
        if isinstance(r.get("check"), dict) and r["check"]:
            # 卡片上「核对项」勾过的（2026-11-04）：check_files 只核那几行、那几样
            one["check"] = {k: list(v) for k, v in r["check"].items()}
        out.append(one)
    return out


# ---------------------------------------------------------------- 功能栏、「问 AI」


def side_context(conn) -> dict:
    """功能栏「当前上下文」：这一单是谁、卡在哪一步——只摆数据（2026-09-28 铁律 12）。

    回 {}（没有订单）或 {order_id, who, no, stage}；`stage` 可能是空串（算不出当前阶段）。
    只看标过「信息收集完全」的文件夹的账号（2026-10-20）只摆他看得见的单；没号的单写「订单号：未提供」。"""
    from bll.auth import limits
    from bll.workflow.stages import current_stage, stage_states

    row = conn.execute(
        "SELECT id, order_no, customer FROM orders WHERE 1 = 1" + limits.order_clause()
        + " ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        return {}
    no = str(row["order_no"] or "").strip()
    out = {"order_id": int(row["id"]), "who": row["customer"] or "未提供客户名",
           "no": no or "订单号：未提供", "stage": ""}
    cur = current_stage(stage_states(conn))
    if cur is not None:
        out["stage"] = f"当前：{cur.title}——{cur.detail}"
    return out


def default_question(label: str, rows: list[dict]) -> str:
    """表格右键「问 AI」没给专门问句时的兜底：把能认出的标识列出来，认不出就说几条。

    **不编内容**——只用行里真有的字段，一个字都不猜（铁律 3）。2026-10-23 只用订单号：订单行认 order_no；
    任务单号排在后面——它是单据上的字，不是号。"""
    keys = ("order_no", "glass_no", "drawing_no", "task_no", "rule_id",
            "title", "name", "text")
    marks = []
    for row in rows[:5]:
        for key in keys:
            value = str(row.get(key) or "").strip()
            if value:
                marks.append(value)
                break
    if not marks:
        return f"选中的这 {len(rows)} 条{label}，帮我看看有没有问题？"
    tail = "、".join(marks) + ("等" if len(rows) > len(marks) else "")
    return f"关于{label}{tail}，帮我看看有没有问题？"
