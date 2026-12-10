"""新手引导的文案：`config/prompt_tour.md` 怎么读（2026-10-11）。

这一份文案**只有一处**：界面上的气泡（`ui/widgets/coach_mark.py`）与明言AI 的 `app_guide` 工具读的都是它，
所以「忘了就在明言AI 里问我」是真的——问出来的和当初看到的一个字不差。放在 `prompt_*.md` 名下：
两份 spec 与两份 iss 的 `config/prompt_*.md` 通配自动打包，`tests/test_no_stale_page_names.py` 逐行扫它
（文案里只许用侧栏上现在的页名），`tests/test_packaging.py` 盯着它不带厂名与内部地址。

格式（`parse`）：
- `## app` 一节是认门那一圈；`## page:<页key>` 一节是进那一页时的几步；页 key 用栈里的 key（`dict` 不是 `kb`），
  `PAGE_ALIASES` 把 AI 契约里的别名换过来；
- 每一步一行 `- 锚 | 文案`；锚的语法在 `anchor_kind`：`sidebar:<页key>` / `account` / `search` / `eye` /
  其余是页面里打了 `tourAnchor` 记号的控件名（认不认得出由界面那边定，这里不判）；
- `#` 开头的行是注释；空行跳过；认不出的行记进 `Tour.problems`、不抛——文案写坏了只是少一步，程序照起。

读的顺序同别的提示词（`bll.config.prompt_search_paths`）：用户配置目录那份优先、再仓库 config——
但**程序不写它**（2026-09-30 起不写任何一份提示词）。读不到交回空的 Tour 并把原因写进 `note`。

纯 bll、零 Qt。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from bll import errtext

COPY_FILE = "prompt_tour.md"
#: 认门那一节的名字
APP = "app"
#: AI 契约里的页 key → 栈里的页 key（与 `activity/ui_actions._OPEN_PAGE_ALIASES` 对齐，用例钉着；bll 不 import activity）
PAGE_ALIASES = {"kb": "dict", "about": "settings"}
#: 页 key → 侧栏上的名字（给 `guide_text` 用；与 `activity/ui_actions.PAGE_TITLES` 的子集，用例钉着）
PAGE_ZH = {
    "home": "首页", "todos": "待办", "orders": "资源", "audit": "AI审单", "pricing": "报价", "chat": "明言AI",
    "format": "整理", "check": "核对",
    "dict": "知识库", "customers": "客户", "meetings": "会话记录", "shop": "车间", "settings": "设置",
}
#: 页在侧栏哪一组（空串 = 最上面那几项；与 `activity/nav_map.NAV_SECTIONS` 对齐，用例钉着）
SIDEBAR_GROUP = {
    "home": "", "todos": "", "orders": "", "audit": "", "chat": "",
    "format": "文件与知识", "check": "文件与知识", "pricing": "文件与知识", "dict": "文件与知识",
    "customers": "客户与拜访", "meetings": "客户与拜访",
    "shop": "生产",
    "settings": "最下面",
}
#: 页 key → 它在《使用手册》里是哪一节（标题路径，编号去掉；用例钉着这几节在手册里都有）。网页版请求里
#: `guide_text` 拿它问 `manual.missing_on_web`：网页版那一份把这一节整节换掉了，就是网页上还没有这一页
#: （2026-10-27 网页版第 8 期）
PAGE_MANUAL_PATH = {
    "home": ("首页",), "todos": ("待办",), "orders": ("资源",), "audit": ("资源", "AI审单"),
    "pricing": ("资源", "报价页"),
    "chat": ("明言AI",), "format": ("整理",), "check": ("核对",), "dict": ("知识库",),
    "customers": ("客户",), "meetings": ("会话记录",), "shop": ("车间",), "settings": ("设置",),
}
#: 气泡上那两颗键的名字（写在这里，界面与自检共用）
BTN_NEXT, BTN_SKIP, BTN_DONE = "下一步", "跳过", "知道了"

_SECTION_RE = re.compile(r"^##\s+(\S+)\s*$")
_STEP_RE = re.compile(r"^-\s+([^|]+?)\s*\|\s*(.+?)\s*$")


@dataclass(frozen=True)
class Step:
    anchor: str
    text: str


@dataclass
class Tour:
    app: tuple = ()                       # tuple[Step, ...]
    pages: dict = field(default_factory=dict)   # 页key → tuple[Step, ...]
    problems: list = field(default_factory=list)
    note: str = ""                        # 整份读不到时的原因

    def steps_for(self, page: str) -> tuple:
        return tuple(self.pages.get(page_key(page), ()))


def page_key(page: str) -> str:
    """把 AI 契约里的别名（kb / about）换成栈里的页 key；别的原样。"""
    key = str(page or "").strip()
    return PAGE_ALIASES.get(key, key)


def anchor_kind(anchor: str) -> tuple:
    """锚是哪一种：(种类, 参数)。`sidebar:orders` → ("sidebar", "orders")；`eye` → ("eye", "")；
    别的 → ("widget", 原名)。"""
    a = str(anchor or "").strip()
    if a.startswith("sidebar:"):
        return "sidebar", page_key(a.split(":", 1)[1])
    if a in ("account", "search", "eye"):
        return a, ""
    return "widget", a


def parse(text: str) -> Tour:
    """解析整份文案。永不抛：认不出的行记进 `problems`。"""
    tour = Tour()
    section = ""
    for n, raw in enumerate(str(text or "").replace("\r\n", "\n").split("\n"), start=1):
        line = raw.strip()
        if not line or (line.startswith("#") and not line.startswith("##")):
            continue
        got = _SECTION_RE.match(line)
        if got:
            name = got.group(1).strip()
            if name == APP:
                section = APP
            elif name.startswith("page:") and name[5:].strip():
                section = page_key(name[5:])
                tour.pages.setdefault(section, ())
            else:
                section = ""
                tour.problems.append(f"第 {n} 行：认不出的节名「{name}」")
            continue
        step = _STEP_RE.match(line)
        if not step:
            tour.problems.append(f"第 {n} 行：不是「- 锚 | 文案」的样子")
            continue
        if not section:
            tour.problems.append(f"第 {n} 行：这一步不在任何一节里")
            continue
        one = Step(step.group(1).strip(), step.group(2).strip())
        if section == APP:
            tour.app = tuple(tour.app) + (one,)
        else:
            tour.pages[section] = tuple(tour.pages[section]) + (one,)
    return tour


def copy_path() -> Path | None:
    """文案文件在哪：用户配置目录那份优先，再仓库 config；都没有回 None。"""
    try:
        from bll.config import prompt_search_paths

        for p in prompt_search_paths(COPY_FILE):
            if p.is_file():
                return p
    except Exception:  # noqa: BLE001 - 配置模块出错也不该让引导把程序拖垮
        return None
    return None


_CACHE: dict = {}


def load_tour() -> Tour:
    """读文案（按文件改动时间缓存一份；文件没了交回空的 Tour 并说原因）。"""
    path = copy_path()
    if path is None:
        return Tour(note=f"找不到新手引导文案 {COPY_FILE}")
    try:
        stamp = (str(path), path.stat().st_mtime_ns)
        hit = _CACHE.get("tour")
        if hit and hit[0] == stamp:
            return hit[1]
        tour = parse(path.read_text(encoding="utf-8-sig"))
        _CACHE["tour"] = (stamp, tour)
        return tour
    except OSError as exc:
        return Tour(note=f"读不出新手引导文案 {path.name}：{errtext.said(exc)}")


def app_steps() -> tuple:
    return tuple(load_tour().app)


def steps_for(page: str) -> tuple:
    return load_tour().steps_for(page)


def page_keys() -> tuple:
    """文案里写了引导的那几页（栈里的 key）。"""
    return tuple(load_tour().pages.keys())


def where_line(key: str) -> str:
    """「『整理』在侧栏「文件与知识」那一组」这一句；认不得的页回空串。"""
    key = page_key(key)
    zh = PAGE_ZH.get(key)
    if not zh:
        return ""
    group = SIDEBAR_GROUP.get(key, "")
    if group == "最下面":
        return f"「{zh}」在侧栏最下面。"
    if group:
        return f"「{zh}」在侧栏「{group}」那一组。"
    return f"「{zh}」在侧栏最上面那几项里。"


def _resolve_name(page: str) -> str:
    """页名（中文）或 key → 栈里的 key；认不得回空串。"""
    want = str(page or "").strip()
    if not want:
        return ""
    key = page_key(want)
    if key in PAGE_ZH:
        return key
    for k, zh in PAGE_ZH.items():
        if want == zh:
            return k
    return ""


def _web_missing(key: str) -> str:
    """网页版请求里这一页网页上还没有 → 手册网页版那一份的说法；电脑版、或网页上有，交空串。"""
    path = PAGE_MANUAL_PATH.get(key)
    if not path:
        return ""
    from bll.onboarding import manual

    return manual.missing_on_web(path)


def guide_text(page: str = "") -> str:
    """给明言AI 的 `app_guide` 工具：某一页在哪、怎么用，逐条纯文字。
    不给页就每页一行「在哪」；认不得的页说认不得并列出能答的；文案读不到说原因。
    网页版请求里网页上还没有的页（`_web_missing`）不列「在哪」，问到它就交手册网页版那一份的原话。"""
    tour = load_tour()
    if tour.note and not tour.app and not tour.pages:
        return tour.note
    if not str(page or "").strip():
        lines = [where_line(k) for k in PAGE_ZH if where_line(k) and not _web_missing(k)]
        return "\n".join(lines)
    key = _resolve_name(page)
    if not key:
        names = "、".join(PAGE_ZH.values())
        return f"没有「{page}」这一页的引导。能答的页：{names}。"
    missing = _web_missing(key)
    if missing:
        return missing
    lines = [where_line(key)]
    steps = tour.steps_for(key)
    if steps:
        lines.append(f"「{PAGE_ZH[key]}」怎么用：")
        lines.extend(f"{i}. {s.text}" for i, s in enumerate(steps, start=1))
    else:
        app_line = next((s.text for s in tour.app if anchor_kind(s.anchor) == ("sidebar", key)), "")
        if app_line:
            lines.append(app_line)
    return "\n".join(ln for ln in lines if ln)
