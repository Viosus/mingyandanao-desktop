"""按问题从《使用手册》里找几节原文，交给明言AI 照着转述（2026-10-14）。

由来：用户 2026-10-14 问「用户问使用应用相关的疑问时，明言AI 能不能回答」。对话里的 `app_guide` 原先只读新手引导
文案 `config/prompt_tour.md`（十来页、每页两三行），而提示词要求模型「它没写的一个字不补」——于是「怎么设提醒时间」
「报价在哪」「怎么改订单状态」「怎么分屏」「CAD 转换器怎么装」这类问题答不上。安装包里本来就带着 `docs/使用手册.md`
（写给内勤 / 销售看的客户文档），这里按问题从它里面挑最相关的几节原文，`app_guide` 多一个 `question` 参数时交给模型。

**口径**：
- 模型只能照这几节原文转述，**手册没写的不补**（`config/prompt_chat.md` 第七条「不许描述界面」的例外只到原文为止）；
- **手册与界面不符时以界面为准**——所以手册要跟着界面改：改了按钮名、删了功能，同一笔把手册那一节改掉，
  不然模型会照着一份过期的说明把人领错路；
- 零模型、零依赖、确定性（铁律 1）：同一个问题两次挑出同样的几节。中文按相邻两字切、字母数字按词，打分用
  `bll/knowledge/retrieve.py` 那一套 BM25 与「覆盖率」（分词、同义词扩展、索引都直接复用，不抄第二份），
  标题命中加权；**找不到就交空**：最好的那一节没有一个词落在它的标题上、正文覆盖率也不够时一节都不交，
  别把不相干的说明塞给模型（它会照着编）。

**手册在哪**（`manual_path`）：源码运行时在仓库 `docs/使用手册.md`。冻结包里**不在 `_internal` 下**——两份 spec
（`ERPF.spec` / `ERPF_win7.spec`）的 datas 都没带 docs，是两份安装脚本（`installer/erpf.iss` / `erpf_win7.iss`）的
[Files] 把它装到 `{app}\\docs\\使用手册.md`，与 `ERPF.exe` 同级的 docs 目录，所以按 `Path(sys.executable).parent / "docs"`
找；再退一步按 `bll/config` 的仓库根往上一级找（冻结包里那一级就是 `{app}`）。都找不到交 None，`sections()` 交空列表、不抛。

同义说法（「闹钟」→「提醒」）的小词表写在代码里（`SYNONYMS`）：这是检索调参，不是业务限值，不进 config。

**网页版**（2026-10-27 网页版第 8 期）：绑了网页请求上下文（`bll.context.current()` 不是 None）时，同名的节换成
`docs/使用手册_网页版.md` 里那一节的说法——网页上没有的东西（页签、分屏、小眼睛、还没做到网页上的整理页…）
不能照电脑版的原文教人。那一份只写和电脑版不一样的节，标题与《使用手册》一字不差；正文里带 `WHOLE_MARK`
（「整节替换」那个记号）的连它下面的小节一起换掉（`merge`）。电脑版（没绑上下文）一个字不变。
`missing_on_web` 给新手引导的 `guide_text` 认「这一页网页上还没有」。`tests/test_web_manual.py` 盯着两份对得上。

纯 bll、零 Qt。
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, replace
from pathlib import Path

from bll.knowledge import retrieve

MANUAL_NAME = "使用手册.md"
#: 网页版那一份（只写和电脑版不一样的节）
WEB_MANUAL_NAME = "使用手册_网页版.md"
#: 网页版那一份里一节带着它 = 连同下面的小节一起换掉
WHOLE_MARK = "<!-- 整节替换 -->"
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
#: 标题路径里各级之间的分隔（显示用）
PATH_SEP = " › "
#: 交给模型那一段里每一节的抬头
CITE_HEAD = "使用手册"

#: 一节的标题行：`#` 到 `####`；更深的当正文
_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*#*\s*$")
#: 标题前面的编号（「四、」「十二、」「1. 」「1、」）——路径里不要它，问的人不会说「四、资源」
_NUMBERING_RE = re.compile(r"^(?:[一二三四五六七八九十百]+、|\d{1,2}[.、]\s*)\s*")
_RULE_LINE_RE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
_FENCE_RE = re.compile(r"^\s*(```|~~~)")
#: 前后都不是汉字的一个汉字（问句里落单的字，见 `_query_text`）
_LONE_CJK_RE = re.compile(r"(?<![一-鿿])[一-鿿](?![一-鿿])")

#: 问句里只表示「我在问」的说法：分词之前换成空格，免得和后面的字拼成两字组（「如何设」「可以改」）
#: 把覆盖率拉低。只删这几种，内容词一个不碰。
_QUESTION_WORDS = (
    "请问", "请教", "如何", "怎么样", "怎么", "怎样", "咋样", "咋", "在哪里", "在哪儿", "在哪", "哪里", "哪儿",
    "能不能", "能否", "可不可以", "可以", "是不是", "有没有", "为什么", "为啥", "一下", "我想", "我要", "想要",
    "需要", "应该", "要怎么", "该怎么", "到底", "是干什么的", "干什么的", "是做什么的", "有什么用", "有什么",
    "是什么", "干什么", "做什么", "干嘛", "什么", "呢", "吗", "啊", "呀",
)

#: 同义说法：问句里出现左边的写法，就补上手册里的写法再找（写法 → 补的词；按原问句认，见 `_query_text`）
SYNONYMS = {
    "闹钟": "提醒", "定时": "提醒", "到点": "提醒", "提醒我": "提醒 待办", "备忘": "待办",
    "删掉": "删除", "去掉": "删除", "移除": "删除", "删了": "删除",
    "撤销": "撤回", "改回来": "撤回",
    "改名": "重命名", "名字改": "重命名",
    "拖出来": "开到单独的窗口", "拖出去": "开到单独的窗口", "单独窗口": "开到单独的窗口",
    "多开": "开到单独的窗口", "新窗口": "开到单独的窗口", "弹出来": "开到单独的窗口",
    "并排": "分屏", "左右两个": "分屏", "两个页面": "分屏",
    "标签页": "页签", "标签": "页签",
    "订单状态": "改状态", "改状态": "改状态",
    "价格": "报价", "算价": "报价", "定价": "报价", "单价": "报价",
    "升级": "更新", "新版": "更新", "最新版": "更新",
    "转换器": "CAD 转换器", "oda": "CAD 转换器", "dwg": "CAD 转换器 图纸",
    "装": "安装", "安装": "安装",
    "截图": "图片", "照片": "图片", "拍照": "图片",
    "登陆": "登录", "密码": "登录", "账户": "账号", "注销": "登出", "退出登录": "登出",
    "字太小": "字号", "字体大小": "字号", "字大": "字号", "看不清": "字号",
    "深色": "主题", "暗色": "主题", "夜间": "主题", "黑色": "主题",
    "悬浮球": "小眼睛", "眼睛": "小眼睛",
    "教程": "新手引导", "引导": "新手引导", "教学": "新手引导",
    "快捷键": "Ctrl", "查找": "搜索", "找不到": "搜索",
    "闪退": "出问题", "报错": "出问题", "出错": "出问题", "打不开": "出问题",
    "录音": "会话记录 录音", "拜访": "会话记录",
    "合同模板": "加工承揽合同", "对账": "对账单",
    "联网": "联网查", "上网": "联网查",
    "看pdf": "预览窗", "打开pdf": "预览窗", "看图片": "预览窗", "预览": "预览窗",
    "改excel": "Excel 编辑页", "excel怎么改": "Excel 编辑页", "改表格": "Excel 编辑页", "编辑excel": "Excel 编辑页",
}

#: 「找到了」的门槛（检索调参）：最好的那一节覆盖率至少这么多；**并且**要么有一个词落在它的标题路径上，
#: 要么正文覆盖率够 `BODY_COVERAGE`——问句里一个词都没落在任何一节标题上、正文也只沾到一点边的，算没找到
MIN_COVERAGE = 0.2
BODY_COVERAGE = 0.6
#: 标题（这一节自己的名字）在打分里按几倍算；上级标题按 2 倍（`retrieve.Index` 的口径）。手册的小节名就是
#: 「这一节讲什么」，比国标条款名更该压过正文里顺带提到的词，所以比参考资料那边的 3 倍重
TITLE_WEIGHT = 6.0


@dataclass(frozen=True)
class Section:
    path: tuple            # 各级标题（不含文档总标题），如 ("资源", "订单文件夹列表")
    body: str              # 这一节自己的正文（不含下级小节），原文
    level: int             # 标题级别 2～4（文档总标题与它下面那段导言不成节）
    order: int             # 第几节（从 0 起，按出现顺序）

    @property
    def title(self) -> str:
        return self.path[-1] if self.path else ""

    @property
    def path_text(self) -> str:
        """「资源 › 订单文件夹列表」。"""
        return PATH_SEP.join(self.path)


def _frozen() -> bool:
    """是不是 PyInstaller 打出来的包（测试换这一个，不去 sys 上造一个 frozen）。"""
    return bool(getattr(sys, "frozen", False))


def manual_path() -> Path | None:
    """《使用手册》在哪；都找不到交 None（见文件头）。"""
    return _find(MANUAL_NAME)


def web_manual_path() -> Path | None:
    """网页版那一份在哪（同《使用手册》放在一起）；找不到交 None。"""
    return _find(WEB_MANUAL_NAME)


def _find(name: str) -> Path | None:
    candidates: list[Path] = []
    if _frozen():
        candidates.append(Path(sys.executable).resolve().parent / "docs" / name)
    try:
        from bll.config import _ROOT

        root = Path(_ROOT)
        candidates += [root / "docs" / name, root.parent / "docs" / name]
    except Exception:  # noqa: BLE001 - 配置模块出错也不该让找手册把对话拖垮
        candidates.append(Path(__file__).resolve().parents[2] / "docs" / name)
    for p in candidates:
        try:
            if p.is_file():
                return p
        except OSError:
            continue
    return None


def _clean_title(text: str) -> str:
    title = _NUMBERING_RE.sub("", str(text or "").strip()).strip()
    # `retrieve.Index` 按「>」分标题层级；标题里本身带「>」的换成全角，别被拆成两级
    return title.replace(">", "＞")


def _clean_body(lines: list[str]) -> str:
    kept = [ln.rstrip() for ln in lines if not _RULE_LINE_RE.match(ln)]
    text = "\n".join(kept).strip("\n")
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def parse(text: str) -> list[Section]:
    """按 `##` 到 `####` 标题切节，路径是各级标题（编号去掉）。文档总标题（`#`）不进路径，它下面、第一个 `##`
    之前那段导言路径为空，不交；正文为空的节（标题下面紧跟下级标题）不交；代码块里的 `#` 不当标题。"""
    out: list[Section] = []
    stack: list[tuple[int, str]] = []     # (级别, 标题)
    cur_level = 1
    body: list[str] = []
    in_fence = False

    def flush() -> None:
        path = tuple(t for _lv, t in stack)
        content = _clean_body(body)
        if path and content:
            out.append(Section(path=path, body=content, level=cur_level, order=len(out)))

    for raw in str(text or "").replace("\r\n", "\n").split("\n"):
        if _FENCE_RE.match(raw):
            in_fence = not in_fence
            body.append(raw)
            continue
        got = None if in_fence else _HEADING_RE.match(raw)
        if not got:
            body.append(raw)
            continue
        flush()
        body = []
        level = len(got.group(1))
        cur_level = level
        if level == 1:
            stack = []                    # 文档总标题：不进路径
            continue
        title = _clean_title(got.group(2))
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, title))
    flush()
    return out


def overlay(text: str) -> list[tuple[Section, bool]]:
    """网页版那一份切好的节：(节, 是否连下面的小节一起换)。正文里的 HTML 注释（含那个记号）去掉。"""
    out = []
    for sec in parse(text):
        whole = WHOLE_MARK in sec.body
        body = re.sub(r"\n{3,}", "\n\n", _COMMENT_RE.sub("", sec.body)).strip()
        if body:
            out.append((replace(sec, body=body), whole))
    return out


def merge(desk: list[Section], over: list[tuple[Section, bool]]) -> list[Section]:
    """电脑版那一份按网页版那一份换：同名的节换正文；带记号的连下面的小节一起换（换下来的那一节摆在原来的位置）；
    电脑版没有的节（标题对不上）不收——`tests/test_web_manual.py` 盯着不许有。"""
    by_path = {sec.path: (sec, whole) for sec, whole in over}
    out: list[Section] = []
    used: set = set()

    def put(sec: Section, body: str) -> None:
        out.append(replace(sec, body=body, order=len(out)))

    for sec in desk:
        owner = next((sec.path[:n] for n in range(1, len(sec.path))
                      if sec.path[:n] in by_path and by_path[sec.path[:n]][1]), None)
        if owner is not None:
            if owner not in used:          # 电脑版那一节本身没有正文（只有小节）：网页版那一节摆在第一个小节的位置
                o = by_path[owner][0]
                put(replace(o, level=len(owner) + 1), o.body)
                used.add(owner)
            continue
        if sec.path in by_path:
            put(sec, by_path[sec.path][0].body)
            used.add(sec.path)
            continue
        put(sec, sec.body)
    return out


def _web() -> bool:
    """这一次是不是网页版的请求（绑了网页请求上下文）。"""
    try:
        from bll import context

        return context.current() is not None
    except Exception:  # noqa: BLE001 - 判不出就按电脑版
        return False


def _stamp(path: Path | None) -> tuple:
    if path is None:
        return ()
    try:
        st = path.stat()
        return (str(path), st.st_mtime_ns, st.st_size)
    except OSError:
        return ()


def _read(path: Path | None) -> str:
    if path is None:
        return ""
    try:
        return path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return ""


_CACHE: dict = {}


def _overlay_now() -> list[tuple[Section, bool]]:
    """网页版那一份（按文件改动时间缓存）；找不到交空列表。"""
    path = web_manual_path()
    key = ("overlay", _stamp(path))
    got = _CACHE.get("overlay")
    if got is not None and got[0] == key:
        return got[1]
    over = overlay(_read(path))
    _CACHE["overlay"] = (key, over)
    return over


def _load() -> tuple[list[Section], object]:
    """读手册并建索引（按文件路径 + 改动时间 + 大小缓存；网页版另缓存一份）。读不到交 ([], None)，永不抛。"""
    path = manual_path()
    if path is None:
        return [], None
    stamp = _stamp(path)
    if not stamp:
        return [], None
    web = _web()
    key = (stamp, _stamp(web_manual_path()) if web else None)
    slot = "web" if web else "desk"
    got = _CACHE.get(slot)
    if got is not None and got[0] == key:
        return got[1], got[2]
    text = _read(path)
    if not text:
        return [], None
    secs = parse(text)
    if web:
        secs = merge(secs, _overlay_now())
    chunks = [retrieve.Chunk(page_id="manual", page_title="", heading=" > ".join(s.path), text=s.body,
                             order=s.order) for s in secs]
    index = retrieve.Index(chunks, title_weight=TITLE_WEIGHT) if chunks else None
    _CACHE[slot] = (key, secs, index)
    return secs, index


def missing_on_web(path: tuple) -> str:
    """网页版请求里，这一节（连同下面的小节）在网页版那一份里整节换掉了 → 交网页版那一节的正文；别的情况交空串。
    新手引导的 `guide_text` 拿它认「这一页网页上还没有」。"""
    if not _web():
        return ""
    for sec, whole in _overlay_now():
        if whole and sec.path == tuple(path):
            return sec.body
    return ""


def sections() -> list[Section]:
    """整份手册切好的各节（按文件改动时间缓存）。手册找不到交空列表。"""
    return list(_load()[0])


def _bare_question(question: str) -> str:
    """问句去掉只表示「我在问」的说法、丢掉落单的一个汉字之后剩下的（折叠过大小写与全半角）。

    落单的汉字（「核对怎么用」去掉「怎么」剩下的「用」）不当检索词：手册那一边按两字切，单字只在标点夹着的地方才是
    一个词，越罕见 idf 越高，一个「用」就能把不相干的一节顶到第一（实测）。"""
    q = retrieve.fold(question)
    for w in _QUESTION_WORDS:
        q = q.replace(w, " ")
    return _LONE_CJK_RE.sub(" ", q)


def _query_text(question: str) -> str:
    """检索用的那一串：`_bare_question` 再按同义词补上手册里的写法。同义词按**原问句**认（「怎么装」里的「装」
    先补成「安装」再丢），所以单字的说法照样找得到。"""
    raw = retrieve.fold(question)
    extra = [str(v) for k, v in SYNONYMS.items() if retrieve.fold(k) in raw and str(v).strip()]
    return " ".join([_bare_question(question)] + extra)


def search(question: str, top_k: int = 3) -> list[Section]:
    """按问题挑最相关的几节（最多 `top_k` 节，按相关程度排）。找不到交空列表，永不抛。"""
    try:
        k = max(0, int(top_k))
    except (TypeError, ValueError):
        k = 3
    if k == 0 or not str(question or "").strip():
        return []
    secs, index = _load()
    if not secs or index is None:
        return []
    asked = _query_text(question)
    q_tokens = set(retrieve.tokens(asked, query=True))
    if not q_tokens:
        return []
    # 问的就是某一节的名字（「整理在哪」「核对怎么用」去掉问话只剩「整理」「核对」）：那一节排最前——
    # 一章的导言最短，正文里反复提到这个词的别的小节会靠词频压过它。只在去掉问话后**只剩这一个词**时才这样：
    # 「待办怎么设置提醒时间」剩下两截，问的是待办里的一件事，不该把「待办」那一章的导言顶上来
    words = [w for w in _bare_question(question).split() if w]
    words = set(words) if len(words) == 1 else set()
    passed: list[tuple[int, int, Section]] = []
    for rank, (_score, cov, i) in enumerate(index.score(asked)):
        if cov < MIN_COVERAGE:
            continue
        sec = secs[i]
        on_title = q_tokens & set(retrieve.tokens(" ".join(sec.path)))
        if not on_title and cov < BODY_COVERAGE:
            continue
        named = 0 if retrieve.fold(sec.title) in words else 1
        passed.append((named, rank, sec))
    passed.sort(key=lambda t: (t[0], t[1]))
    return [sec for _named, _rank, sec in passed[:k]]


def render(found: list[Section], max_chars: int = 3000) -> str:
    """交给模型的那一段：每节一行「【使用手册 › 标题路径】」+ 原文，总长不超过 `max_chars`。
    放不下的节整节不放；第一节自己就放不下时截到上限、末尾加「…」。"""
    try:
        limit = max(0, int(max_chars))
    except (TypeError, ValueError):
        limit = 3000
    parts: list[str] = []
    used = 0
    for sec in found:
        block = f"【{CITE_HEAD}{PATH_SEP}{sec.path_text}】\n{sec.body}"
        sep = 2 if parts else 0           # 节与节之间空一行
        if used + sep + len(block) <= limit:
            parts.append(block)
            used += sep + len(block)
            continue
        if not parts and limit > 1:
            parts.append(block[:limit - 1] + "…")
        break
    return "\n\n".join(parts)


def answer_text(question: str, top_k: int = 3, max_chars: int = 3000) -> str:
    """按问题挑几节、拼成交给模型的那一段；没找到交空串。"""
    return render(search(question, top_k=top_k), max_chars=max_chars)
