"""知识库的文件夹与标签：两张可选表 `knowledge_folders` / `knowledge_labels` 的唯一写入口（2026-11-08）。

用户 2026-11-07：「现在知识库所有的知识都没有储存原来的格式，且所有知识都没有被分类，所以需要 oss 的一个新分区存储，
也需要一个用文件夹和 tag 分类的知识管理格式。」拍板（问过的都按推荐）：只管「公司知识」「行业通识」两个页签；
左边文件夹树 + 右边列表；导入时**不让 AI 自动归类**——选了文件夹进那个文件夹，没选进「未分类」；归类靠「整理分类」
（AI 出建议、人勾了才放，`sorting.py`）。电脑版与网页版同一份（网页服务端也 import 这里，只用 Python 3.10 的写法）。

几条口径（计划第一节，别改松）：
- **分类一个字都不写 `knowledge_pages`**：写了就把页退回待确认、老客户端也会看见改动。分类只给人管资料、给明言AI 查资料，
  装配、检索、本机快照、`model.Page` 一处不改（哪一页进提示词照旧只按那几个键挑）。
- **两棵树**：`section` = 页签键 `pages`（公司知识）/ `industry`（行业通识）。一页在哪棵树按 `model.is_industry` 现算、不存；
  读的时候文件夹不在、或在另一棵树上，一律算「未分类」（老客户端 `set_industry` 挪了段也不出错；挪回原来那一边回到原文件夹）。
- 顶层 `parent_id = 0`（唯一索引放过多个 NULL）；「全部」「未分类」是程序拼的节点（键 `all` / `none`），不是行。
- **一页按 `page_ref` 认**（`ref_of`）：库里的页一律 `db:<编号>` 现组（`.erpfkb.md` 导入时被跳过的页带着假 id `db:<slug>`，
  不许拿它写分类行）；随程序发 / 本机文件的页照它自己的 id（`shipped:<文件>/<slug>`）也能分类。
- 个人页可以放进公司的文件夹，没有个人文件夹；树上的数只数看的人看得见的页（`nodes` 只数交进来的行）。
- 名字：NFKC、去控制符与 emoji、合并空白；不许空、不许带「/」「\\」、不许叫「全部」「未分类」，≤ `name_chars` 字；
  同一层按 `name_key`（NFKC + casefold + 去掉空白）不重名；层数 ≤ `max_depth`、每棵树 ≤ `max_folders`。
- 标签：`model.split_terms` 切；NFKC、去开头的「#」、合并空白、去 emoji、≤ `tag_chars` 字；按 casefold 去重、与已有标签同名照已有写法；
  每页 ≤ `max_tags`（人填超了拒收并说一句，导入 / AI 来的截掉并报数）；存 `model.join_terms`。改标签按页「后写的为准」
  （不在 MySQL 那一格不分大小写的 TEXT 上做比较交换）。
- 「已有的标签」（「同名照已有写法」、补全词表、整理分类交给模型的那一行）**只算看的人看得见的那几页上的**：公司共享的、
  他自己的个人页、文件里的页（`Shelf.known_tags(行)` 只看交进来的行，`vocabulary` 替没有行的调用方挑）。2026-11-08 复核：
  原先拿 `labels` 里每一页的标签当词表，别人的个人页上的标签进了交给百炼的提示词、也成了别人写标签时的写法。
- 并发：写分类行先按 page_ref 读出哪几页已经有行，有的更新、没有的插；插的时候撞上唯一索引（另一台机器刚写了）再按行更新。
  建文件夹撞上唯一索引按 `name_key` 回读：人点的说「同一层已经有「X」」，`ensure_path` 直接复用那一个。

闸（计划第三节「闸」）：外协与看不到公司知识库的人一律不写；岗位那一段（`features.allowed('kb.'+段)`）用不了不写；
文件夹结构（建、改名、删）要「维护知识库」；改已有公司页的文件夹 / 标签要「维护知识库」，自己的个人页不要；
`label_new`（刚存进库的页一次写好文件夹、标签、原件指纹）不要权限——它是「新增人人可」的一部分，只由服务端内部拿
`add_page` 刚交回的页调，不收浏览器交来的编号。

两张表还没建、或应用账号没有它们的权限时：读（`load`）回 `ok=False` + 那一句（`MISSING_SAID` / `DENIED_SAID`）；
人点的分类动作照说那一句；`label_new` / `note_original` / `forget` **不说话**（只进运行记录），导入的结果句不多一句。

纯 bll、零 Qt。SQL 两边库都跑（`bll/store/dbapi`）：不写 `列 IS ?`、带参数的语句里不写字面量 %、IN 每批不超过 900 个参数。
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field

from bll import clock

FOLDERS = "knowledge_folders"
LABELS = "knowledge_labels"
#: 两棵树（= 知识库那两个页签的键）
SECTIONS = ("pages", "industry")
SECTION_ZH = {"pages": "公司知识", "industry": "行业通识"}
#: 程序拼的两个节点
ALL_KEY, NONE_KEY = "all", "none"
ALL_NAME, NONE_NAME = "全部", "未分类"
RESERVED_NAMES = (ALL_NAME, NONE_NAME)
#: 路径摆给人看时的分隔
PATH_SEP = " / "
#: MySQL 上 page_ref 是 VARCHAR(191)：更长的写不进去（`_MYSQL_COLUMN_TYPES`）
MAX_REF_CHARS = 191
#: name_key 在 MySQL 上是 VARCHAR(100)
MAX_KEY_CHARS = 100
#: 一句 IN 里最多几个参数（老 SQLite 一句最多 999 个，后面还要拼别的）
_IN_CHUNK = 800

#: 两张表还没建时说的那一句（结果与原因，不指路，铁律 12）
MISSING_SAID = ("公司库里还没有存知识库文件夹与标签的那两张表（erpf_knowledge_folders、erpf_knowledge_labels），"
                "文件夹和标签建不了、存不进去。")
#: 应用账号没有这两张表的权限（1142）。**不说「表已经建了」**（MySQL 对一张不存在又没授过权的表同样回 1142，同 store.py）
DENIED_SAID = ("应用账号没有公司库里存知识库文件夹与标签的那两张表（erpf_knowledge_folders、erpf_knowledge_labels）的权限，"
               "可能是表还没建，也可能是建了没授权。")
GONE_SAID = "这个文件夹已经不在了。"
NOTHING_SAID = "没有选中任何页。"
#: 「加标签…」「改名」那一扇里什么都没写就点了确定（2026-11-26：原先一个字都不说，同「文件夹名是空的。」）
EMPTY_TAG_SAID = "标签名是空的。"
EMPTY_NEW_TAG_SAID = "新的标签名是空的。"

#: 代码层缺省（升级上来的机器上 knowledge.yaml 没有 `classify` 这一段；覆盖安装不合并配置）。模板那一段与它逐项相等
DEFAULTS: dict = {
    "max_depth": 4,               # 文件夹最多几层
    "max_folders": 300,           # 一棵树最多几个文件夹
    "name_chars": 30,             # 文件夹名最多几个字
    "tag_chars": 16,              # 一个标签最多几个字
    "max_tags": 8,                # 一页最多几个标签
    "sort_batch": 30,             # 整理分类每次问模型几页
    "sort_excerpt_chars": 300,    # 整理分类交给模型的正文开头多少字
    "sort_max_pages": 200,        # 整理分类一次最多整理几页
    "sort_new_folders": 20,       # 整理分类一次最多提议几个新文件夹
    "sort_model": "",             # 留空 = ai_routing.yaml 的 fast_model，再空 = llm.yaml 的 text 段
}
#: (键, 下限, 上限)：数字越界夹回去
_CLAMPS = (("max_depth", 1, 6), ("max_folders", 10, 2000), ("name_chars", 4, 60), ("tag_chars", 2, 30),
           ("max_tags", 1, 20), ("sort_batch", 5, 60), ("sort_excerpt_chars", 100, 2000),
           ("sort_max_pages", 10, 1000), ("sort_new_folders", 0, 50))

_LOG = logging.getLogger(__name__)


def settings(cfg: dict | None = None) -> dict:
    """`knowledge.yaml` 的 `classify` 段，逐项盖在代码缺省上；数字越界夹回去、写坏了按缺省（铁律 4）。"""
    out = dict(DEFAULTS)
    try:
        from bll.knowledge.config import settings as _knowledge_settings

        got = (_knowledge_settings(cfg) or {}).get("classify") or {}
    except Exception:  # noqa: BLE001 - 配置坏了按缺省
        got = {}
    if isinstance(got, dict):
        for key in DEFAULTS:
            if key in got and got[key] is not None:
                out[key] = got[key]
    for key, lo, hi in _CLAMPS:
        try:
            value = float(out[key])
            if value != value:      # NaN
                raise ValueError
            out[key] = int(min(max(value, lo), hi))
        except (TypeError, ValueError, OverflowError):
            out[key] = DEFAULTS[key]
    out["sort_model"] = str(out.get("sort_model") or "").strip()
    return out


# ---------------------------------------------------------------- 名字与标签

#: 控制符、零宽字符、方向符（复制粘贴时常夹带）
_CONTROL_RE = re.compile("[\u0000-\u001f\u007f-\u009f​-‏ -‮⁠-⁯﻿]")
_DIGITS_RE = re.compile(r"(\d+)")


def _nfkc(text) -> str:
    return unicodedata.normalize("NFKC", str(text or ""))


def _clean(text) -> str:
    """NFKC、去 emoji 与控制符、合并空白。"""
    from bll.ai.sanitize import strip_emoji

    got = strip_emoji(_nfkc(text))
    got = _CONTROL_RE.sub(" ", got)
    return " ".join(got.split())


def fold(text) -> str:
    """比名字、比标签用的那一份：NFKC + casefold + 合并空白。"""
    return " ".join(_nfkc(text).casefold().split())


def name_key(name) -> str:
    """同一层不重名按它认：NFKC + casefold + 去掉全部空白（「工 艺」与「工艺」是同一个名字）。"""
    return "".join(_nfkc(name).casefold().split())[:MAX_KEY_CHARS]


def natural(text) -> tuple:
    """按名字排、名字里的数字按数比（「工艺 2」排在「工艺 10」前面）。"""
    parts = []
    for i, piece in enumerate(_DIGITS_RE.split(fold(text))):
        if not piece:
            continue
        parts.append((0, int(piece), "") if i % 2 else (1, 0, piece))
    return tuple(parts)


def norm_name(text, conf: dict | None = None) -> tuple[str, str]:
    """文件夹名归一。返回 (名字, 不合规时那一句)；那一句非空时名字不能用。"""
    conf = conf or settings()
    name = _clean(text)
    if not name:
        return "", "文件夹名是空的。"
    if "/" in name or "\\" in name:
        return name, "文件夹名里不能有斜杠。"
    if name in RESERVED_NAMES:
        return name, f"文件夹不能叫「{name}」。"
    if len(name) > conf["name_chars"]:
        return name, f"文件夹名最多 {conf['name_chars']} 个字。"
    return name, ""


#: 一条路径里各层之间的分隔（「工艺/钢化」「工艺 / 钢化」「工艺／钢化」都认）
_PATH_SPLIT_RE = re.compile(r"\s*[/／\\]\s*")


def split_path(path, conf: dict | None = None) -> tuple[tuple[str, ...], str]:
    """一条路径 → 各层的名字。认三种写法：「工艺 / 钢化」、["工艺", "钢化"]、空 / 「未分类」（= 一层都没有）。
    返回 (各层, 不合规时那一句)。"""
    conf = conf or settings()
    if path is None:
        return (), ""
    if isinstance(path, (list, tuple)):
        pieces = [str(p) for p in path]
    else:
        text = _clean(path)
        if not text or text in (NONE_NAME, ALL_NAME):
            return (), ""
        pieces = _PATH_SPLIT_RE.split(text)
    names: list[str] = []
    for piece in pieces:
        if not _clean(piece):
            continue
        name, why = norm_name(piece, conf)
        if why:
            return (), why
        names.append(name)
    if len(names) > conf["max_depth"]:
        return (), f"文件夹最多 {conf['max_depth']} 层。"
    return tuple(names), ""


def norm_tag(text) -> str:
    """一个标签归一：NFKC、去开头的「#」（全角的 NFKC 之后也是它）、合并空白、去 emoji。长短不在这里管。"""
    got = _clean(text)
    while got.startswith("#"):
        got = got[1:].strip()
    return got


def norm_tags(raw, *, known=()) -> list[str]:
    """一串标签（字符串按 `model.split_terms` 切，或几个字符串）→ 归一、按 casefold 去重、与已有标签同名的照已有写法。
    长短与个数不在这里管（人填的用 `tag_problem` 拒，导入 / AI 来的用 `fit_tags` 截）。"""
    from bll.knowledge.model import split_terms

    if raw is None:
        return []
    pieces = list(split_terms(raw)) if isinstance(raw, str) else [x for item in raw for x in split_terms(item)]
    spelled: dict[str, str] = {}
    for t in known or ():
        t = norm_tag(t)
        if t:
            spelled.setdefault(fold(t), t)
    out: list[str] = []
    seen: set[str] = set()
    for piece in pieces:
        tag = norm_tag(piece)
        key = fold(tag)
        if not tag or key in seen:
            continue
        seen.add(key)
        out.append(spelled.get(key, tag))
    return out


def tag_problem(tags, conf: dict | None = None) -> str:
    """人填的标签合不合规：太长、太多都拒收并说一句；空串 = 合规。"""
    conf = conf or settings()
    for tag in tags:
        if len(tag) > conf["tag_chars"]:
            return f"标签「{tag}」超过 {conf['tag_chars']} 个字。"
    if len(tags) > conf["max_tags"]:
        return f"一页最多 {conf['max_tags']} 个标签。"
    return ""


def fit_tags(tags, conf: dict | None = None) -> tuple[list[str], int]:
    """导入 / AI 来的标签：太长的不要、多出来的截掉。返回 (留下的, 去掉了几个)。"""
    conf = conf or settings()
    kept = [t for t in tags if len(t) <= conf["tag_chars"]]
    dropped = len(tags) - len(kept)
    if len(kept) > conf["max_tags"]:
        dropped += len(kept) - conf["max_tags"]
        kept = kept[:conf["max_tags"]]
    return kept, dropped


# ---------------------------------------------------------------- 一页在哪棵树、按什么认

def section_of(page) -> str:
    """一页在哪棵树：行业通识（`model.is_industry`）在 industry，别的在 pages。现算、不存。"""
    from bll.knowledge.model import is_industry

    return "industry" if is_industry(page) else "pages"


def ref_of(page) -> str:
    """一页的 page_ref：库里的页 `db:<编号>`（按 `db_id` 现组），随程序发 / 本机文件的页照它自己的 id；
    认不出（库里还没存成、或 `.erpfkb.md` 被跳过的页那种假 id）回空串——空串不许写。"""
    if isinstance(page, str):
        if page.startswith("db:"):
            return page if page[3:].isdigit() else ""
        return page if page.startswith(("shipped:", "local:")) else ""
    db_id = getattr(page, "db_id", None)
    if db_id is not None:
        try:
            return f"db:{int(db_id)}"
        except (TypeError, ValueError):
            return ""
    pid = str(getattr(page, "id", "") or "")
    return pid if pid.startswith(("shipped:", "local:")) else ""


# ---------------------------------------------------------------- 读

@dataclass
class Folder:
    id: int
    section: str
    parent_id: int
    name: str
    name_key: str
    sort_order: int = 0


@dataclass
class Label:
    page_ref: str
    folder_id: int = 0
    tags: tuple[str, ...] = ()
    orig_sha256: str = ""
    orig_name: str = ""


@dataclass
class Node:
    """树上的一格：全部 / 未分类 / 一个文件夹。`folder_id` None = 全部、0 = 未分类。"""

    key: str
    name: str
    count: int
    depth: int = 0
    folder_id: int | None = None
    parent: str = ""
    path: str = ""


def node_key(folder_id) -> str:
    """文件夹编号 → 树上那一格的键：None = 全部、0 = 未分类、别的是编号本身。"""
    if folder_id is None:
        return ALL_KEY
    try:
        fid = int(folder_id)
    except (TypeError, ValueError):
        return ALL_KEY
    return NONE_KEY if fid == 0 else str(fid)


def node_folder(node) -> int | None:
    """树上那一格的键（或编号）→ 文件夹编号：None = 全部、0 = 未分类。认不出当全部。"""
    if node is None or node == "" or node == ALL_KEY:
        return None
    if node == NONE_KEY:
        return 0
    if isinstance(node, bool):
        return None
    if isinstance(node, int):
        return max(0, node)
    text = str(node).strip()
    if text.startswith("folder:"):
        text = text[len("folder:"):]
    return int(text) if text.isdigit() else None


@dataclass
class Shelf:
    """两张表读出来的样子（`load`）。`ok` 为假时两样都是空的，`said` 是为什么（`missing` / `denied` 分得清是哪一种）。"""

    ok: bool = True
    said: str = ""
    missing: bool = False
    denied: bool = False
    folders: dict = field(default_factory=dict)
    labels: dict = field(default_factory=dict)

    # -- 一页 --

    def label_of(self, page) -> Label | None:
        ref = ref_of(page)
        return self.labels.get(ref) if ref else None

    def folder_of(self, page) -> int:
        """这一页在哪个文件夹（0 = 未分类）。文件夹不在、或在另一棵树上，算未分类。给的是 page_ref 字串时不核哪棵树。"""
        lab = self.label_of(page)
        if lab is None or not lab.folder_id:
            return 0
        f = self.folders.get(int(lab.folder_id))
        if f is None:
            return 0
        if not isinstance(page, str) and f.section != section_of(page):
            return 0
        return f.id

    def tags_of(self, page) -> tuple[str, ...]:
        lab = self.label_of(page)
        return tuple(lab.tags) if lab is not None else ()

    # -- 文件夹 --

    def path_of(self, folder_id) -> tuple[str, ...]:
        """从顶层到这一层的名字；0 / 不在的回 ()。"""
        names: list[str] = []
        seen: set[int] = set()
        try:
            cur = int(folder_id or 0)
        except (TypeError, ValueError):
            return ()
        while cur and cur in self.folders and cur not in seen and len(names) < 64:
            seen.add(cur)
            f = self.folders[cur]
            names.append(f.name)
            cur = int(f.parent_id or 0)
        return tuple(reversed(names))

    def path_text(self, folder_id) -> str:
        """「工艺 / 钢化」；0 / 不在的是「未分类」。"""
        return PATH_SEP.join(self.path_of(folder_id)) or NONE_NAME

    def children_of(self, section: str, parent_id: int = 0) -> list[Folder]:
        got = [f for f in self.folders.values() if f.section == section and int(f.parent_id or 0) == int(parent_id)]
        return sorted(got, key=lambda f: (int(f.sort_order or 0), natural(f.name), f.id))

    def subtree(self, folder_id) -> set[int]:
        """这一个和它下面所有的文件夹（编号）；不在的回空。"""
        try:
            root = int(folder_id or 0)
        except (TypeError, ValueError):
            return set()
        if root not in self.folders:
            return set()
        kids: dict[int, list[int]] = {}
        for f in self.folders.values():
            kids.setdefault(int(f.parent_id or 0), []).append(f.id)
        out: set[int] = set()
        todo = [root]
        while todo:
            cur = todo.pop()
            if cur in out:
                continue
            out.add(cur)
            todo.extend(kids.get(cur, ()))
        return out

    def depth_of(self, folder_id) -> int:
        return len(self.path_of(folder_id))

    def count(self, section: str) -> int:
        return sum(1 for f in self.folders.values() if f.section == section)

    def walk(self, section: str) -> list[tuple[Folder, int]]:
        """(文件夹, 深度)，照树上的先后（先父后子、同层按名字）。"""
        out: list[tuple[Folder, int]] = []
        seen: set[int] = set()

        def visit(parent: int, depth: int) -> None:
            for f in self.children_of(section, parent):
                if f.id in seen:
                    continue
                seen.add(f.id)
                out.append((f, depth))
                visit(f.id, depth + 1)

        visit(0, 0)
        return out

    def choices(self, section: str, *, with_none: bool = True) -> list[tuple[int, str]]:
        """平铺的路径 [(编号, 「工艺 / 钢化」)]，照树上的先后；`with_none` 在最前面摆 (0, 「未分类」)。"""
        out = [(0, NONE_NAME)] if with_none else []
        out += [(f.id, PATH_SEP.join(self.path_of(f.id))) for f, _d in self.walk(section)]
        return out

    def find_child(self, section: str, parent_id: int, name) -> Folder | None:
        key = name_key(name)
        return next((f for f in self.folders.values()
                     if f.section == section and int(f.parent_id or 0) == int(parent_id) and f.name_key == key), None)

    def resolve_path(self, section: str, path) -> int | None:
        """一条路径在这棵树上是哪个文件夹：0 = 未分类（空、「未分类」）；找不到回 None。也认文件夹编号。"""
        if isinstance(path, int) and not isinstance(path, bool):
            if path == 0:
                return 0
            f = self.folders.get(path)
            return f.id if f is not None and f.section == section else None
        parts, why = split_path(path)
        if why:
            return None
        cur = 0
        for name in parts:
            f = self.find_child(section, cur, name)
            if f is None:
                return None
            cur = f.id
        return cur

    # -- 标签 --

    def known_tags(self, rows) -> list[str]:
        """这几页（页，或 page_ref 字串）上已有的标签（同一个标签照第一次见到的写法、按名字排），给 `norm_tags(known=)`、
        补全、整理分类的提示词用。**只看交进来的这几页**（2026-11-08 复核：原先不收参数、把每一页的标签都摆出来——
        `labels` 里有别人的个人页，那些标签于是进了交给百炼的「已有的标签」与补全词表）。看的人看得见的那一份由调用方交：
        界面交它列着的行，没有行的用 `vocabulary`。"""
        out: list[str] = []
        seen: set[str] = set()
        for row in rows or ():
            for t in self.tags_of(row):
                key = fold(t)
                if key and key not in seen:
                    seen.add(key)
                    out.append(t)
        return sorted(out, key=natural)

    # -- 给界面用的几样（同模块级的那几个函数） --

    def nodes(self, rows, section: str, tag: str = "") -> list[Node]:
        return nodes(self, rows, section, tag)

    def pick(self, rows, node=ALL_KEY, tag: str = "") -> list:
        return pick(self, rows, node, tag)

    def tag_choices(self, rows, node=ALL_KEY) -> list[tuple[str, int]]:
        return tag_choices(self, rows, node)

    def tag_hit_refs(self, keyword: str) -> set[str]:
        return tag_hit_refs(self, keyword)


_LOAD_SQL = (
    # 一趟往返读两张表（UNION ALL：两边按列对齐，MySQL 上排序规则一样的列对在一起，不混用）
    f"SELECT 'f' AS t, id, section, parent_id, name, name_key, sort_order, '' AS tags, '' AS orig_sha256,"
    f" '' AS orig_name FROM {FOLDERS}"
    f" UNION ALL"
    f" SELECT 'l' AS t, id, '' AS section, folder_id AS parent_id, '' AS name, page_ref AS name_key,"
    f" 0 AS sort_order, tags, orig_sha256, orig_name FROM {LABELS}")


def is_missing(exc: Exception) -> bool:
    """这个错是不是「这两张表还没建」。只认这一种（同 `store.is_missing_table`）。"""
    said = str(exc).lower()
    return (any(t in said for t in (FOLDERS, LABELS))
            and ("no such table" in said or "doesn't exist" in said or "1146" in said))


def is_denied(exc: Exception) -> bool:
    """这个错是不是「没有这两张表的权限」（MySQL 1142）。"""
    said = str(exc).lower()
    return any(t in said for t in (FOLDERS, LABELS)) and ("1142" in said or "command denied" in said)


def _trouble(exc: Exception, what: str) -> str:
    if is_missing(exc):
        return MISSING_SAID
    if is_denied(exc):
        return f"{what}：{DENIED_SAID}"
    _LOG.warning("知识库分类：%s：%s: %s", what, type(exc).__name__, exc)
    return f"{what}。"


def _rollback(conn) -> None:
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001 - 回滚本身出错（连接已断 / 测试替身没有这个方法）就算了
        pass


def _cell(row, key: str, default=None):
    try:
        value = row[key]
    except (KeyError, IndexError, TypeError):
        value = getattr(row, key, default)
    return default if value is None else value


def load(conn) -> Shelf:
    """两张表一趟读完。表没建 / 没权限 / 库断了：`ok=False`、两样都空、`said` 是那一句。永不抛。"""
    from bll.knowledge.model import split_terms

    try:
        rows = conn.execute(_LOAD_SQL).fetchall()
    except Exception as exc:  # noqa: BLE001
        if is_missing(exc):
            return Shelf(ok=False, said=MISSING_SAID, missing=True)
        if is_denied(exc):
            return Shelf(ok=False, said=f"读不出知识库的文件夹与标签：{DENIED_SAID}", denied=True)
        return Shelf(ok=False, said=_trouble(exc, "读不出知识库的文件夹与标签"))
    shelf = Shelf()
    for r in rows:
        try:
            if str(_cell(r, "t", "")) == "f":
                fid = int(_cell(r, "id", 0))
                section = str(_cell(r, "section", "") or "pages")
                shelf.folders[fid] = Folder(id=fid, section=section, parent_id=int(_cell(r, "parent_id", 0) or 0),
                                            name=str(_cell(r, "name", "")), name_key=str(_cell(r, "name_key", "")),
                                            sort_order=int(_cell(r, "sort_order", 0) or 0))
            else:
                ref = str(_cell(r, "name_key", ""))
                if ref:
                    shelf.labels[ref] = Label(page_ref=ref, folder_id=int(_cell(r, "parent_id", 0) or 0),
                                              tags=split_terms(_cell(r, "tags", "")),
                                              orig_sha256=str(_cell(r, "orig_sha256", "")).strip().lower(),
                                              orig_name=str(_cell(r, "orig_name", "")))
        except (TypeError, ValueError):
            continue            # 一行写坏了（别人手改过库）就跳过这一行
    _drop_orphans(shelf)
    return shelf


def _drop_orphans(shelf: Shelf) -> None:
    """从顶层走不到的文件夹当不在（2026-11-08 终审）：上一层被删掉了（另一台机器删「工艺」的同时，这台拿着还有「工艺」的
    那一份在它下面建了「钢化」、或往里放了页），或者上一层在另一棵树上、成了环。不收掉的话 `folder_of` 照样认它，树上又
    画不出它——里面的页哪一格都不在（不在任何节点下，也不数进「未分类」），只在「全部」里。收掉之后里面的页落「未分类」。
    行留在库里不动（谁都不删别人建的行；同名再建一个照样建得出——唯一索引按上一层的编号分）。"""
    if not shelf.folders:
        return
    kids: dict[tuple[str, int], list[int]] = {}
    for f in shelf.folders.values():
        kids.setdefault((f.section, int(f.parent_id or 0)), []).append(f.id)
    keep: set[int] = set()
    for section in {f.section for f in shelf.folders.values()}:
        todo = list(kids.get((section, 0), ()))
        while todo:
            cur = todo.pop()
            if cur in keep:
                continue
            keep.add(cur)
            todo.extend(kids.get((section, cur), ()))
    for fid in [fid for fid in shelf.folders if fid not in keep]:
        del shelf.folders[fid]


def refs_with_original(conn, sha256: str) -> list[str]:
    """哪几页记着这份原件的指纹（`orig_sha256`）。表没建 / 读不出回空（认法 ② 就当没认上）。"""
    sha = str(sha256 or "").strip().lower()
    if not sha:
        return []
    try:
        rows = conn.execute(f"SELECT page_ref FROM {LABELS} WHERE orig_sha256 = ?", (sha,)).fetchall()
    except Exception as exc:  # noqa: BLE001
        if not (is_missing(exc) or is_denied(exc)):
            _LOG.warning("知识库分类：读原件指纹没成：%s: %s", type(exc).__name__, exc)
        return []
    return [str(_cell(r, "page_ref", "")) for r in rows if _cell(r, "page_ref", "")]


def visible_refs(conn, refs, *, section: str | None = None) -> set[str]:
    """这几个 page_ref 里，看的人在这一棵树上（不给 = 他用得了的那几棵）看得见的那几个：公司共享的页、他自己的个人页、
    文件里的页（随程序发的 / 本机文件）。别人的个人页、库里已经不在的页、规则、用户记忆、规则样本不算；外协、看不到公司知识库、
    岗位用不了那一段的，一个都不算（同 `_base_refusal`）。库里的页一条 IN 查询（每批至多 800 个）只读编号、归属、类型、单据四格；
    读不出回空集（往紧的方向错：少一个词表，不多一个别人的标签）。2026-11-08 复核加的，`vocabulary` 用它。"""
    from types import SimpleNamespace

    from bll.knowledge.model import MEMORY_KIND, RULE_KIND, is_rule

    try:
        allowed = [s for s in ([section] if section in SECTIONS else SECTIONS) if not _base_refusal(s)]
    except Exception as exc:  # noqa: BLE001 - 判不出就当都看不见
        _LOG.warning("知识库分类：判不出看得见哪棵树：%s: %s", type(exc).__name__, exc)
        return set()
    if not allowed:
        return set()
    try:
        from bll.knowledge.sources import current_owner_name

        me = current_owner_name()
    except Exception:  # noqa: BLE001 - 认不出是谁就当谁都不是（只算公司共享的）
        me = ""
    refs = [str(r or "") for r in refs or ()]
    out: set[str] = set()
    db_ids = list(dict.fromkeys(int(r[3:]) for r in refs if r.startswith("db:") and r[3:].isdigit()))
    if db_ids:
        from bll.knowledge.store import TABLE

        try:
            for chunk in _chunks(db_ids):
                holes = ",".join("?" * len(chunk))
                for row in conn.execute(f"SELECT id, owner, kind, doc_kind FROM {TABLE} WHERE id IN ({holes})",
                                        chunk).fetchall():
                    owner = str(_cell(row, "owner", "") or "")
                    kind = str(_cell(row, "kind", "") or "")
                    if (owner and owner != me) or kind in (RULE_KIND, MEMORY_KIND, "sample"):
                        continue
                    stub = SimpleNamespace(kind=kind, doc_kind=str(_cell(row, "doc_kind", "") or ""))
                    if section_of(stub) in allowed:
                        out.add(f"db:{int(_cell(row, 'id', 0))}")
        except Exception as exc:  # noqa: BLE001
            _LOG.warning("知识库分类：读不出哪几页看得见：%s: %s", type(exc).__name__, exc)
            return set()
    files = {r for r in refs if r.startswith(("shipped:", "local:"))}
    if files:
        try:
            from bll.knowledge.sources import load_shipped

            shipped, _problems = load_shipped()
        except Exception as exc:  # noqa: BLE001 - 文件读不出就当那几页不在
            _LOG.warning("知识库分类：读不出文件里的页：%s: %s", type(exc).__name__, exc)
            shipped = []
        for p in shipped:
            pid = str(getattr(p, "id", "") or "")
            owner = str(getattr(p, "owner", "") or "")
            if pid in files and not is_rule(p) and (not owner or owner == me) and section_of(p) in allowed:
                out.add(pid)
    return out


def vocabulary(conn, shelf: Shelf, *, section: str | None = None) -> list[str]:
    """看的人看得见的那几页上已有的标签（`Shelf.known_tags` 只看交进来的行，这里替手上没有行的调用方挑，`visible_refs`）：
    写标签时「同名照已有写法」（`change_tags` / `set_label` / `place` / `label_new`）、整理分类交给模型的「已有的标签」
    （`sorting.suggest`）都用它。2026-11-08 复核：原先拿 `labels` 里每一页的标签当词表，别人的个人页上的标签就跟着进了
    交给百炼的提示词、补全词表与「照已有写法」。两张表没建、读不出回空（照这次写的存，不替人改写法）。"""
    if shelf is None or not getattr(shelf, "ok", False) or not shelf.labels:
        return []
    return shelf.known_tags(sorted(visible_refs(conn, list(shelf.labels), section=section)))


# ---------------------------------------------------------------- 纯函数：树、筛、标签

def _tag_is(shelf: Shelf, page, tag: str) -> bool:
    want = fold(norm_tag(tag))
    return bool(want) and any(fold(t) == want for t in shelf.tags_of(page))


def nodes(shelf: Shelf, rows, section: str, tag: str = "") -> list[Node]:
    """树上的几格：全部、未分类、这棵树的文件夹（照树上的先后，`depth` 是第几层）。
    数量 = 交进来的行（除文件夹外都筛过的那一份）里落在这一格的页数，**文件夹的数含它下面的子文件夹**；
    给了 `tag` 就只数带这个标签的页。纯函数，不连库。"""
    rows = [p for p in rows if _tag_is(shelf, p, tag)] if tag else list(rows)
    direct: dict[int, int] = {}
    none = 0
    for p in rows:
        fid = shelf.folder_of(p)
        f = shelf.folders.get(fid) if fid else None
        if f is not None and f.section == section:
            direct[fid] = direct.get(fid, 0) + 1
        else:
            none += 1
    totals: dict[int, int] = {}
    for fid, n in direct.items():
        seen: set[int] = set()
        cur = fid
        while cur and cur in shelf.folders and cur not in seen:
            seen.add(cur)
            totals[cur] = totals.get(cur, 0) + n
            cur = int(shelf.folders[cur].parent_id or 0)
    out = [Node(key=ALL_KEY, name=ALL_NAME, count=len(rows), folder_id=None),
           Node(key=NONE_KEY, name=NONE_NAME, count=none, folder_id=0, path=NONE_NAME)]
    for f, depth in shelf.walk(section):
        parent = int(f.parent_id or 0)
        out.append(Node(key=str(f.id), name=f.name, count=totals.get(f.id, 0), depth=depth, folder_id=f.id,
                        parent=str(parent) if parent else "", path=PATH_SEP.join(shelf.path_of(f.id))))
    return out


def pick(shelf: Shelf, rows, node=ALL_KEY, tag: str = "") -> list:
    """按树上那一格（含子文件夹）与标签筛。纯函数，不连库；行的先后不动。"""
    fid = node_folder(node)
    keep = list(rows)
    if fid == 0:
        keep = [p for p in keep if shelf.folder_of(p) == 0]
    elif fid is not None:
        under = shelf.subtree(fid)
        keep = [p for p in keep if shelf.folder_of(p) in under]
    if tag:
        keep = [p for p in keep if _tag_is(shelf, p, tag)]
    return keep


def tag_choices(shelf: Shelf, rows, node=ALL_KEY) -> list[tuple[str, int]]:
    """标签下拉那几项：[(标签, 带它的页数)]，只数树上那一格里的行；多的在前、同样多按名字。纯函数。"""
    counts: dict[str, int] = {}
    spelled: dict[str, str] = {}
    for p in pick(shelf, rows, node):
        for t in shelf.tags_of(p):
            key = fold(t)
            if not key:
                continue
            spelled.setdefault(key, t)
            counts[key] = counts.get(key, 0) + 1
    return sorted(((spelled[k], n) for k, n in counts.items()), key=lambda kv: (-kv[1], natural(kv[0])))


def tag_hit_refs(shelf: Shelf, keyword: str) -> set[str]:
    """关键词按标签命中的那几页（page_ref）：标签里含着这几个字（不分大小写、全角半角，开头的「#」不算）。
    列表按关键词查库只查标题正文，标签在另一张表里——命中的这几页由调用方另外补查（`store.pages_by_ids`）。"""
    want = fold(norm_tag(keyword))
    if not want:
        return set()
    return {ref for ref, lab in shelf.labels.items() if any(want in fold(t) for t in lab.tags)}


# ---------------------------------------------------------------- 闸

def _base_refusal(section: str) -> str:
    """外协、看不到公司知识库、岗位那一段用不了：一律不写。回拒绝的那一句；空串 = 放行。"""
    from bll.auth import features, limits

    if limits.is_outsourcer():
        return limits.READ_ONLY_SAID
    if not limits.can_view_kb():
        return limits.VIEW_HIDDEN_SAID[limits.KB_HIDDEN]
    key = f"kb.{section if section in SECTIONS else 'pages'}"
    if not features.allowed(key):
        return features.hidden_said(key)
    return ""


def _structure_refusal(section: str) -> str:
    """文件夹结构（建、改名、删）：上面那一道 + 「维护知识库」。"""
    why = _base_refusal(section)
    if why:
        return why
    from bll.auth import caps

    ok, why = caps.check(caps.KB_EDIT)
    return "" if ok else why


def _pages_refusal(pages) -> str:
    """改已有那几页的文件夹 / 标签：每一棵树的那一道 + 「维护知识库」（全是自己的个人页不要）。"""
    for sec in sorted({section_of(p) for p in pages}):
        why = _base_refusal(sec)
        if why:
            return why
    from bll.auth import caps
    from bll.knowledge import store

    return store.denied(caps.KB_EDIT, [str(getattr(p, "owner", "") or "") for p in pages] or [""])


def can_edit(section: str) -> bool:
    """这个人能不能动这棵树的文件夹结构（建、改名、删、整理分类里新建）。灰着不说为什么（铁律 12）。"""
    try:
        return not _structure_refusal(section)
    except Exception:  # noqa: BLE001 - 判不出就当不能（往紧的方向错）
        return False


def can_label(pages) -> bool:
    """这个人能不能改这几页的文件夹 / 标签（自己的个人页不要「维护知识库」）。"""
    try:
        return bool(pages) and not _pages_refusal(list(pages))
    except Exception:  # noqa: BLE001
        return False


# ---------------------------------------------------------------- 写：分类行

def _chunks(items: list, size: int = _IN_CHUNK):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def _label_rows(conn, refs) -> dict[str, dict]:
    """这几页现在的分类行。"""
    out: dict[str, dict] = {}
    for chunk in _chunks(list(dict.fromkeys(refs))):
        holes = ",".join("?" * len(chunk))
        for r in conn.execute(f"SELECT page_ref, folder_id, tags, orig_sha256, orig_name FROM {LABELS}"
                              f" WHERE page_ref IN ({holes})", chunk).fetchall():
            out[str(_cell(r, "page_ref", ""))] = {k: _cell(r, k, "") for k in
                                                   ("folder_id", "tags", "orig_sha256", "orig_name")}
    return out


_INSERT_LABEL = (f"INSERT INTO {LABELS}(page_ref, folder_id, tags, orig_sha256, orig_name, updated_at, updated_by)"
                 " VALUES(?,?,?,?,?,?,?)")


def _insert_values(ref: str, cols: dict, now: str, who: str) -> tuple:
    return (ref, int(cols.get("folder_id", 0) or 0), str(cols.get("tags", "") or ""),
            str(cols.get("orig_sha256", "") or ""), str(cols.get("orig_name", "") or ""), now, who)


def _upsert_one(conn, ref: str, cols: dict, now: str, who: str) -> None:
    """一页：先更新、更新不到再插、插的时候撞上唯一索引（另一台机器刚插了）再更新。"""
    from bll.store import dbapi

    sets = ", ".join(f"{c} = ?" for c in cols)
    sql = f"UPDATE {LABELS} SET {sets}, updated_at = ?, updated_by = ? WHERE page_ref = ?"
    if conn.execute(sql, (*cols.values(), now, who, ref)).rowcount:
        return
    try:
        conn.execute(_INSERT_LABEL, _insert_values(ref, cols, now, who))
    except dbapi.IntegrityError:
        conn.execute(sql, (*cols.values(), now, who, ref))


def _write_labels(conn, plan: dict, who: str) -> None:
    """plan：page_ref → {列: 值}（只写给出的那几列；这一页还没有行就插一行，没给的列取缺省）。不提交、出错照抛。
    值一样的几页并成一条 `UPDATE … WHERE page_ref IN (…)`（PyMySQL 的 executemany 对 UPDATE 是一行一个来回）。"""
    from bll.store import dbapi

    if not plan:
        return
    now = clock.now_str()
    have = set(_label_rows(conn, list(plan)))
    groups: dict[tuple, list[str]] = {}
    inserts: list[tuple[str, dict]] = []
    for ref, cols in plan.items():
        if ref in have:
            groups.setdefault(tuple(cols.items()), []).append(ref)
        else:
            inserts.append((ref, cols))
    for items, refs in groups.items():
        cols = dict(items)
        sets = ", ".join(f"{c} = ?" for c in cols)
        for chunk in _chunks(refs, _IN_CHUNK - len(cols) - 2):
            holes = ",".join("?" * len(chunk))
            conn.execute(f"UPDATE {LABELS} SET {sets}, updated_at = ?, updated_by = ? WHERE page_ref IN ({holes})",
                         (*cols.values(), now, who, *chunk))
    if inserts:
        try:
            conn.executemany(_INSERT_LABEL, [_insert_values(ref, cols, now, who) for ref, cols in inserts])
        except dbapi.IntegrityError:
            for ref, cols in inserts:
                _upsert_one(conn, ref, cols, now, who)


def _usable(pages) -> tuple[list, int]:
    """能写分类行的那几页（认得出 page_ref、MySQL 那一格装得下）与跳过了几页。"""
    keep, skipped = [], 0
    for p in pages or ():
        ref = ref_of(p)
        if ref and len(ref) <= MAX_REF_CHARS:
            keep.append(p)
        else:
            skipped += 1
    return keep, skipped


def set_folder(conn, pages, folder_id, *, updated_by: str = "") -> tuple[bool, str]:
    """把这几页放进一个文件夹（0 = 放回未分类）。只改分类行，页本身一个字不动、状态不变。
    文件夹在另一棵树上的那几页不动、说一句。"""
    pages, _skipped = _usable(pages)
    if not pages:
        return False, NOTHING_SAID
    shelf = load(conn)
    if not shelf.ok:
        return False, shelf.said
    why = _pages_refusal(pages)
    if why:
        return False, f"{why}，没有改。"
    fid = int(folder_id or 0)
    target = shelf.folders.get(fid) if fid else None
    if fid and target is None:
        return False, GONE_SAID
    plan: dict = {}
    other = 0
    for p in pages:
        if target is not None and target.section != section_of(p):
            other += 1
            continue
        plan[ref_of(p)] = {"folder_id": fid}
    if not plan:
        return False, f"这 {other} 页在另一个页签，没动。" if other > 1 else "这一页在另一个页签，没动。"
    try:
        _write_labels(conn, plan, updated_by)
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return False, _trouble(exc, "没放进去")
    said = f"已把 {len(plan)} 页放进「{shelf.path_text(fid)}」。"
    if other:
        said += f"另有 {other} 页在另一个页签，没动。"
    return True, said


def _new_tags(current, add, remove, replace) -> list[str]:
    if replace is not None:
        return list(replace)
    drop = {fold(t) for t in remove}
    out = [t for t in current if fold(t) not in drop]
    have = {fold(t) for t in out}
    for t in add:
        if fold(t) not in have:
            have.add(fold(t))
            out.append(t)
    return out


def _quoted(tags) -> str:
    return "".join(f"「{t}」" for t in tags)


def change_tags(conn, pages, *, add=(), remove=(), replace=None, updated_by: str = "",
                cut: bool = False) -> tuple[bool, str]:
    """改这几页的标签：`add` 加上、`remove` 去掉，或 `replace` 整个换成这几个（给了就不看前两样）。
    人填的（`cut=False`）太长、太多拒收并说一句；导入 / AI 来的（`cut=True`）截掉并报数。按页「后写的为准」。"""
    pages, _skipped = _usable(pages)
    if not pages:
        return False, NOTHING_SAID
    shelf = load(conn)
    if not shelf.ok:
        return False, shelf.said
    why = _pages_refusal(pages)
    if why:
        return False, f"{why}，没有改。"
    conf = settings()
    known = vocabulary(conn, shelf)                # 只照他看得见的那几页的写法（2026-11-08 复核）
    add_t = norm_tags(add, known=known)
    rem_t = norm_tags(remove, known=known)
    rep_t = norm_tags(replace, known=known) if replace is not None else None
    if not cut:
        problem = tag_problem(rep_t if rep_t is not None else add_t, conf) if (rep_t or add_t) else ""
        if problem:
            return False, problem.rstrip("。") + "，没有改。"
    plan: dict = {}
    dropped = 0
    for p in pages:
        cur = list(shelf.tags_of(p))
        new = _new_tags(cur, add_t, rem_t, rep_t)
        if cut:
            new, lost = fit_tags(new, conf)
            dropped += lost
        elif len(new) > conf["max_tags"]:
            return False, f"一页最多 {conf['max_tags']} 个标签，没有改。"
        if new != cur:
            from bll.knowledge.model import join_terms

            plan[ref_of(p)] = {"tags": join_terms(new)}
    if not plan:
        return True, "标签没有改动。"
    try:
        _write_labels(conn, plan, updated_by)
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return False, _trouble(exc, "标签没存进去")
    if rep_t is not None:
        said = f"已改了 {len(plan)} 页的标签。"
    else:
        parts = ([f"加上标签{_quoted(add_t)}"] if add_t else []) + ([f"去掉标签{_quoted(rem_t)}"] if rem_t else [])
        said = f"已给 {len(plan)} 页" + "、".join(parts) + "。" if parts else f"已改了 {len(plan)} 页的标签。"
    if dropped:
        said += f"另有 {dropped} 个标签没有收（一页最多 {conf['max_tags']} 个、每个最多 {conf['tag_chars']} 个字）。"
    return True, said


def set_label(conn, page, *, folder_id=None, tags=None, updated_by: str = "") -> tuple[bool, str]:
    """已有的一页（编辑小窗只改了分类）：文件夹（None = 不动）与标签（None = 不动；人填的，拒收太长太多的）一起存。
    页本身一个字不动、**不退回待确认**。"""
    from bll.knowledge.model import join_terms

    pages, _skipped = _usable([page])
    if not pages:
        return False, "这一页还没存进公司库，分类存不了。"
    shelf = load(conn)
    if not shelf.ok:
        return False, shelf.said
    why = _pages_refusal(pages)
    if why:
        return False, f"{why}，没有改。"
    conf = settings()
    cols: dict = {}
    said: list[str] = []
    title = str(getattr(page, "title", "") or "这一页")
    if folder_id is not None:
        fid = int(folder_id or 0)
        target = shelf.folders.get(fid) if fid else None
        if fid and (target is None or target.section != section_of(page)):
            return False, GONE_SAID
        if fid != shelf.folder_of(page):
            cols["folder_id"] = fid
            said.append(f"已把「{title}」放进「{shelf.path_text(fid)}」")
    if tags is not None:
        new = norm_tags(tags, known=vocabulary(conn, shelf))
        problem = tag_problem(new, conf)
        if problem:
            return False, problem.rstrip("。") + "，没有改。"
        if [fold(t) for t in new] != [fold(t) for t in shelf.tags_of(page)] or list(new) != list(shelf.tags_of(page)):
            cols["tags"] = join_terms(new)
            said.append(f"标签改成{_quoted(new)}" if new else "去掉了全部标签")
    if not cols:
        return True, "没有改动。"
    try:
        _write_labels(conn, {ref_of(page): cols}, updated_by)
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return False, _trouble(exc, "分类没存进去")
    text = "，".join(said)
    if not text.startswith("已"):
        text = f"「{title}」" + text
    return True, text + "。"


def place(conn, entries, *, updated_by: str = "") -> tuple[int, int, str]:
    """整理分类落库（`sorting.apply` 用）：entries = [(页, 文件夹编号, 标签)]——文件夹由调用方核过、建好（0 = 未分类；
    在另一棵树上的那一页落未分类）；标签整个换成这几个，照导入 / AI 来的口径截（太长的不要、多的截掉）。
    闸同 `set_folder`（改公司页要「维护知识库」，自己的个人页不要）。一批写完、一次提交。
    返回 (放好了几页, 去掉了几个标签, 没成时那一句——成了是空串)。"""
    from bll.knowledge.model import join_terms

    entries = [(p, f, t) for p, f, t in entries or () if ref_of(p) and len(ref_of(p)) <= MAX_REF_CHARS]
    if not entries:
        return 0, 0, NOTHING_SAID
    shelf = load(conn)
    if not shelf.ok:
        return 0, 0, shelf.said
    why = _pages_refusal([p for p, _f, _t in entries])
    if why:
        return 0, 0, f"{why}，没有改。"
    conf = settings()
    known = vocabulary(conn, shelf)
    plan: dict = {}
    dropped = 0
    for page, folder_id, tags in entries:
        fid = int(folder_id or 0)
        target = shelf.folders.get(fid) if fid else None
        if target is None or target.section != section_of(page):
            fid = 0
        kept, lost = fit_tags(norm_tags(tags or (), known=known), conf)
        dropped += lost
        plan[ref_of(page)] = {"folder_id": fid, "tags": join_terms(kept)}
    try:
        _write_labels(conn, plan, updated_by)
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return 0, 0, _trouble(exc, "没放进去")
    return len(plan), dropped, ""


def _silent(exc: Exception, what: str) -> None:
    """不说话的那几样（`label_new` / `note_original` / `forget`）出错只记一行运行记录。"""
    if is_missing(exc) or is_denied(exc):
        _LOG.info("知识库分类：%s（表没建或没权限）", what)
    else:
        _LOG.warning("知识库分类：%s：%s: %s", what, type(exc).__name__, exc)


def label_new(conn, pages, *, folder_id=0, tags=(), orig_sha256: str = "", orig_name: str = "",
              updated_by: str = "", known=None) -> str:
    """刚存进库的几页（`add_page` 刚交回、`db_id` 有值的那几页）：一次把文件夹、标签、原件指纹写好。
    **不要权限**（新增人人可的一部分）；外协、看不到公司知识库、岗位用不了那一段的照旧不写。
    文件夹不在、或和这一页不在一棵树上（认出是标准、自动进了行业通识的那一页）写 0（未分类）。
    标签照导入 / AI 来的那样截（多的不要）；截了几个回一句报数，别的情形回空串。
    `known`：照哪一份写法（`vocabulary`，同一批几页共用一份的调用方交进来）；不给就现取（他看得见的那几页上的标签，
    2026-11-08 复核：原先读整张表的标签，别人的个人页上的写法也算）。
    表没建、没权限、库出错都**不说话**（只记运行记录），导入的结果句不多一句。"""
    from bll.knowledge.model import join_terms

    pages = [p for p in pages or () if getattr(p, "db_id", None) is not None]
    pages, _skipped = _usable(pages)
    if not pages:
        return ""
    try:
        for sec in sorted({section_of(p) for p in pages}):
            if _base_refusal(sec):
                _LOG.info("知识库分类：这个账号写不了「%s」那一段的分类，新页没有分类", sec)
                pages = [p for p in pages if section_of(p) != sec]
    except Exception as exc:  # noqa: BLE001 - 判不出就当写不了
        _silent(exc, "判不出能不能写分类")
        return ""
    if not pages:
        return ""
    conf = settings()
    fid = int(folder_id or 0)
    sha = str(orig_sha256 or "").strip().lower()
    name = str(orig_name or "")
    try:
        target_section = ""
        if fid:
            row = conn.execute(f"SELECT id, section FROM {FOLDERS} WHERE id = ?", (fid,)).fetchone()
            target_section = str(_cell(row, "section", "")) if row is not None else ""
            if not target_section:
                fid = 0
        clean = norm_tags(tags) if tags else []
        if clean:
            if known is None:
                try:
                    known = vocabulary(conn, load(conn))
                except Exception as exc:  # noqa: BLE001 - 读不出已有写法就照这次的写
                    _silent(exc, "读已有的标签")
                    known = []
            clean = norm_tags(clean, known=list(known))
        kept, dropped = fit_tags(clean, conf)
        plan = {ref_of(p): {"folder_id": fid if fid and target_section == section_of(p) else 0,
                            "tags": join_terms(kept), "orig_sha256": sha, "orig_name": name}
                for p in pages}
        # 没有一样要记的（未分类、没标签、没原件）就不写空行
        plan = {ref: cols for ref, cols in plan.items() if cols["folder_id"] or cols["tags"] or cols["orig_sha256"]}
        if plan:
            _write_labels(conn, plan, updated_by)
            conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        _silent(exc, "新页的分类没写进去")
        return ""
    if dropped:
        return f"另有 {dropped} 个标签没有收（一页最多 {conf['max_tags']} 个、每个最多 {conf['tag_chars']} 个字）。"
    return ""


def note_original(conn, pages, *, sha256: str, name: str = "", updated_by: str = "") -> None:
    """已有的几页刚挂上原件：把原件的指纹与原名记进分类行（文件夹、标签不动）。不说话（同 `label_new`）。
    `files` 那一行以后被还停在 1.13.0 的电脑删掉或改了类型，新客户端按这一格核得出「这不是原件了」、按它推得出对象键。"""
    sha = str(sha256 or "").strip().lower()
    refs = [r for r in (ref_of(p) for p in pages or ()) if r and len(r) <= MAX_REF_CHARS]
    if not sha or not refs:
        return
    try:
        _write_labels(conn, {ref: {"orig_sha256": sha, "orig_name": str(name or "")} for ref in refs}, updated_by)
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        _silent(exc, "原件指纹没记进分类")


def forget(conn, refs) -> None:
    """删掉的页：它的分类行一起删（`store.delete_pages` 收尾时调）。尽力而为、不说话、永不抛。"""
    refs = [str(r) for r in refs or () if str(r or "").startswith(("db:", "shipped:", "local:"))]
    if not refs:
        return
    try:
        for chunk in _chunks(list(dict.fromkeys(refs))):
            holes = ",".join("?" * len(chunk))
            conn.execute(f"DELETE FROM {LABELS} WHERE page_ref IN ({holes})", chunk)
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        _silent(exc, "删页之后清分类行")


def _editable(pages) -> tuple[list, int, str]:
    """这几页里这个人改得动分类的（自己的个人页恒改得动；公司的要「维护知识库」）：(改得动的, 改不动的页数, 为什么)。"""
    from bll.auth import caps
    from bll.knowledge.sources import current_owner_name

    keep, why_out = [], ""
    stuck = 0
    try:
        me = current_owner_name()
    except Exception:  # noqa: BLE001
        me = ""
    has_edit, why_cap = caps.check(caps.KB_EDIT)
    for p in pages:
        sec_why = _base_refusal(section_of(p))
        owner = str(getattr(p, "owner", "") or "")
        if sec_why:
            stuck += 1
            why_out = why_out or sec_why
        elif owner and owner == me:
            keep.append(p)
        elif has_edit:
            keep.append(p)
        else:
            stuck += 1
            why_out = why_out or why_cap
    return keep, stuck, why_out


def rename_tag(conn, pages, old, new, *, updated_by: str = "") -> tuple[bool, str]:
    """标签改名：交进来的页（他看得见的那几页）里带着 `old` 的，改成 `new`；只动他改得动的（同 `_editable`）。"""
    from bll.knowledge.model import join_terms

    pages, _skipped = _usable(pages)
    old_t = norm_tag(old)
    conf = settings()
    new_list = norm_tags([new])
    if not old_t:
        return False, "没有选中标签。"
    if not new_list:
        return False, EMPTY_NEW_TAG_SAID
    problem = tag_problem(new_list[:1], conf)
    if problem:
        return False, problem.rstrip("。") + "，没有改。"
    new_t = new_list[0]
    shelf = load(conn)
    if not shelf.ok:
        return False, shelf.said
    holders = [p for p in pages if _tag_is(shelf, p, old_t)]
    if not holders:
        return False, f"没有带标签「{old_t}」的页。"
    keep, stuck, why = _editable(holders)
    plan: dict = {}
    for p in keep:
        cur = list(shelf.tags_of(p))
        out: list[str] = []
        for t in cur:
            t2 = new_t if fold(t) == fold(old_t) else t
            if fold(t2) not in {fold(x) for x in out}:
                out.append(t2)
        if out != cur:
            plan[ref_of(p)] = {"tags": join_terms(out)}
    if plan:
        try:
            _write_labels(conn, plan, updated_by)
            conn.commit()
        except Exception as exc:  # noqa: BLE001
            _rollback(conn)
            return False, _trouble(exc, "标签没改成")
    said = f"已把 {len(plan)} 页的标签「{old_t}」改成「{new_t}」。" if plan else ""
    if stuck:
        said += f"另有 {stuck} 页没有改：{why}。"
    return bool(plan), said or "标签没有改动。"


def remove_tag(conn, pages, tag, *, updated_by: str = "") -> tuple[bool, str]:
    """从交进来的页（他看得见的那几页）里去掉一个标签；只动他改得动的（同 `_editable`）。"""
    from bll.knowledge.model import join_terms

    pages, _skipped = _usable(pages)
    tag_t = norm_tag(tag)
    if not tag_t:
        return False, "没有选中标签。"
    shelf = load(conn)
    if not shelf.ok:
        return False, shelf.said
    holders = [p for p in pages if _tag_is(shelf, p, tag_t)]
    if not holders:
        return False, f"没有带标签「{tag_t}」的页。"
    keep, stuck, why = _editable(holders)
    plan = {ref_of(p): {"tags": join_terms([t for t in shelf.tags_of(p) if fold(t) != fold(tag_t)])} for p in keep}
    if plan:
        try:
            _write_labels(conn, plan, updated_by)
            conn.commit()
        except Exception as exc:  # noqa: BLE001
            _rollback(conn)
            return False, _trouble(exc, "标签没去掉")
    said = f"已从 {len(plan)} 页去掉标签「{tag_t}」。" if plan else ""
    if stuck:
        said += f"另有 {stuck} 页没有改：{why}。"
    return bool(plan), said or "标签没有改动。"


# ---------------------------------------------------------------- 写：文件夹

def _insert_folder(conn, section: str, parent_id: int, name: str, who: str) -> int:
    now = clock.now_str()
    cur = conn.execute(f"INSERT INTO {FOLDERS}(section, parent_id, name, name_key, sort_order, created_at,"
                       " updated_at, updated_by) VALUES(?,?,?,?,0,?,?,?)",
                       (section, int(parent_id), name, name_key(name), now, now, who))
    return int(cur.lastrowid)


def _read_back(conn, section: str, parent_id: int, name: str) -> Folder | None:
    row = conn.execute(f"SELECT id, name, name_key, sort_order FROM {FOLDERS}"
                       " WHERE section = ? AND parent_id = ? AND name_key = ?",
                       (section, int(parent_id), name_key(name))).fetchone()
    if row is None:
        return None
    return Folder(id=int(_cell(row, "id", 0)), section=section, parent_id=int(parent_id),
                  name=str(_cell(row, "name", name)), name_key=str(_cell(row, "name_key", "")),
                  sort_order=int(_cell(row, "sort_order", 0) or 0))


def _ensure(conn, shelf: Shelf, section: str, parts: tuple[str, ...], *, create: bool, who: str,
            conf: dict) -> tuple[int | None, int, str]:
    """一条路径一层一层找、找不到就建（`create`）。返回 (最里面那一层的编号, 新建了几个, 说不成时那一句)。
    建的时候撞上唯一索引（另一台机器刚建了同名的）按 name_key 回读、直接复用。新建的照样记进 `shelf`。不提交。"""
    from bll.store import dbapi

    cur = 0
    created = 0
    for depth, name in enumerate(parts, start=1):
        hit = shelf.find_child(section, cur, name)
        if hit is not None:
            cur = hit.id
            continue
        if not create:
            return None, created, f"没有「{PATH_SEP.join(parts)}」这个文件夹。"
        if depth > conf["max_depth"]:
            return None, created, f"文件夹最多 {conf['max_depth']} 层。"
        if shelf.count(section) >= conf["max_folders"]:
            return None, created, f"这一棵树最多 {conf['max_folders']} 个文件夹，没有再建。"
        try:
            fid = _insert_folder(conn, section, cur, name, who)
            shelf.folders[fid] = Folder(id=fid, section=section, parent_id=cur, name=name, name_key=name_key(name))
            created += 1
        except dbapi.IntegrityError:
            back = _read_back(conn, section, cur, name)
            if back is None:
                return None, created, "文件夹没建成。"
            shelf.folders[back.id] = back
            fid = back.id
        cur = fid
    return cur, created, ""


def ensure_path(conn, section: str, path, *, create: bool = True, updated_by: str = "",
                shelf: Shelf | None = None) -> tuple[int | None, str]:
    """一条路径（「工艺 / 钢化」或 ["工艺", "钢化"]）在这棵树上的文件夹，缺的那几层建出来（`create=True` 要「维护知识库」）。
    返回 (编号, 那一句)：0 = 未分类（路径是空的）；建不了、找不到回 None。撞上同名的直接复用。`shelf` 给了就跟着更新。"""
    if section not in SECTIONS:
        return None, "没有这一段。"
    if shelf is None:
        shelf = load(conn)
    if not shelf.ok:
        return None, shelf.said
    if isinstance(path, int) and not isinstance(path, bool):
        found = shelf.resolve_path(section, path)
        return (found, "") if found is not None else (None, GONE_SAID)
    conf = settings()
    parts, why = split_path(path, conf)
    if why:
        return None, why
    if not parts:
        return 0, ""
    found = shelf.resolve_path(section, parts)
    text = PATH_SEP.join(parts)
    if found is not None:
        return found, f"文件夹「{text}」本来就有。"
    if not create:
        return None, f"没有「{text}」这个文件夹。"
    refusal = _structure_refusal(section)
    if refusal:
        return None, f"{refusal}，没有新建文件夹。"
    before = dict(shelf.folders)
    try:
        fid, created, said = _ensure(conn, shelf, section, parts, create=True, who=updated_by, conf=conf)
        if fid is None:
            _rollback(conn)
            shelf.folders.clear()
            shelf.folders.update(before)          # 回滚了：这一趟记进来的那几个也不算
            return None, said
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        shelf.folders.clear()
        shelf.folders.update(before)
        return None, _trouble(exc, "文件夹没建成")
    return fid, (f"已新建文件夹「{text}」。" if created else f"文件夹「{text}」本来就有。")


def add_folder(conn, section: str, name, *, parent_id: int = 0, updated_by: str = "") -> tuple[int | None, str]:
    """在一棵树的某一层下面建一个文件夹（人点的「新建文件夹」「新建子文件夹」）。要「维护知识库」。
    返回 (新的编号, 那一句)；同一层已经有同名的（按 name_key）不建，说「同一层已经有「X」」。"""
    from bll.store import dbapi

    if section not in SECTIONS:
        return None, "没有这一段。"
    refusal = _structure_refusal(section)
    if refusal:
        return None, f"{refusal}，没有新建文件夹。"
    conf = settings()
    clean, why = norm_name(name, conf)
    if why:
        return None, why
    shelf = load(conn)
    if not shelf.ok:
        return None, shelf.said
    parent = int(parent_id or 0)
    if parent:
        up = shelf.folders.get(parent)
        if up is None or up.section != section:
            return None, GONE_SAID
        if shelf.depth_of(parent) + 1 > conf["max_depth"]:
            return None, f"「{shelf.path_text(parent)}」下面不能再建一层了（最多 {conf['max_depth']} 层）。"
    if shelf.count(section) >= conf["max_folders"]:
        return None, f"这一棵树最多 {conf['max_folders']} 个文件夹，没有再建。"
    clash = shelf.find_child(section, parent, clean)
    if clash is not None:
        return None, f"同一层已经有「{clash.name}」。"
    try:
        fid = _insert_folder(conn, section, parent, clean, updated_by)
        conn.commit()
    except dbapi.IntegrityError:
        _rollback(conn)
        back = None
        try:
            back = _read_back(conn, section, parent, clean)
        except Exception:  # noqa: BLE001 - 回读不出就照这一次的名字说
            back = None
        return None, f"同一层已经有「{back.name if back is not None else clean}」。"
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return None, _trouble(exc, "文件夹没建成")
    shelf.folders[fid] = Folder(id=fid, section=section, parent_id=parent, name=clean, name_key=name_key(clean))
    return fid, f"已新建文件夹「{shelf.path_text(fid)}」。"


def rename_folder(conn, folder_id, new_name, *, updated_by: str = "") -> tuple[bool, str]:
    """文件夹改名。要「维护知识库」。同一层已经有同名的不改。"""
    from bll.store import dbapi

    shelf = load(conn)
    if not shelf.ok:
        return False, shelf.said
    try:
        f = shelf.folders.get(int(folder_id))
    except (TypeError, ValueError):
        f = None
    if f is None:
        return False, GONE_SAID
    refusal = _structure_refusal(f.section)
    if refusal:
        return False, f"{refusal}，没有改名。"
    clean, why = norm_name(new_name)
    if why:
        return False, why
    if clean == f.name:
        return True, "名字没有变。"
    clash = shelf.find_child(f.section, f.parent_id, clean)
    if clash is not None and clash.id != f.id:
        return False, f"同一层已经有「{clash.name}」。"
    old = shelf.path_text(f.id)
    try:
        conn.execute(f"UPDATE {FOLDERS} SET name = ?, name_key = ?, updated_at = ?, updated_by = ? WHERE id = ?",
                     (clean, name_key(clean), clock.now_str(), updated_by, f.id))
        conn.commit()
    except dbapi.IntegrityError:
        _rollback(conn)
        return False, f"同一层已经有「{clean}」。"
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return False, _trouble(exc, "没改成")
    return True, f"已把文件夹「{old}」改名为「{clean}」。"


def delete_preview(shelf: Shelf, folder_id) -> str:
    """删之前摆出来的那一句（确认卡上「动的是：…」）：「删除文件夹「工艺」（连同下面 2 个）」。"""
    try:
        fid = int(folder_id)
    except (TypeError, ValueError):
        return ""
    if fid not in shelf.folders:
        return ""
    below = len(shelf.subtree(fid)) - 1
    return f"删除文件夹「{shelf.path_text(fid)}」" + (f"（连同下面 {below} 个）" if below else "")


def delete_folder(conn, folder_id, *, updated_by: str = "") -> tuple[bool, str]:
    """删一个文件夹，连它下面的子文件夹一起删；里面的页（含子文件夹里的）挪到被删那一层的上一层，顶层的进未分类。
    一个事务。要「维护知识库」。页本身一个字不动。"""
    shelf = load(conn)
    if not shelf.ok:
        return False, shelf.said
    try:
        f = shelf.folders.get(int(folder_id))
    except (TypeError, ValueError):
        f = None
    if f is None:
        return False, GONE_SAID
    refusal = _structure_refusal(f.section)
    if refusal:
        return False, f"{refusal}，没有删。"
    ids = sorted(shelf.subtree(f.id))
    parent = int(f.parent_id or 0)
    if parent and parent not in shelf.folders:
        parent = 0
    path = shelf.path_text(f.id)
    # 结果那一句只数**看的人看得见的**页（2026-11-08 终审，同树上的计数）：别人放进这个公司文件夹的个人页照样挪，
    # 但不数进去——数进去了，那个数和树上的对不上，还等于告诉他文件夹里藏着几页别人的个人页
    inside = set(ids)
    refs = [ref for ref, lab in shelf.labels.items() if int(lab.folder_id or 0) in inside]
    moved = len(visible_refs(conn, refs, section=f.section)) if refs else 0
    try:
        now = clock.now_str()
        for chunk in _chunks(ids, _IN_CHUNK - 3):
            holes = ",".join("?" * len(chunk))
            conn.execute(f"UPDATE {LABELS} SET folder_id = ?, updated_at = ?, updated_by = ?"
                         f" WHERE folder_id IN ({holes})", (parent, now, updated_by, *chunk))
        for chunk in _chunks(ids):
            holes = ",".join("?" * len(chunk))
            conn.execute(f"DELETE FROM {FOLDERS} WHERE id IN ({holes})", chunk)
        conn.commit()
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        return False, _trouble(exc, "没删成")
    said = f"已删除文件夹「{path}」"
    if len(ids) > 1:
        said += f"（连同下面 {len(ids) - 1} 个）"
    if moved:
        said += f"，里面的 {moved} 页挪进了「{shelf.path_text(parent)}」"
    return True, said + "。"


__all__ = [
    "ALL_KEY", "ALL_NAME", "DEFAULTS", "DENIED_SAID", "Folder", "GONE_SAID", "Label", "MISSING_SAID", "NONE_KEY",
    "NONE_NAME", "Node", "PATH_SEP", "SECTIONS", "SECTION_ZH", "Shelf", "add_folder", "can_edit", "can_label",
    "change_tags", "delete_folder", "delete_preview", "ensure_path", "fit_tags", "fold", "forget", "is_denied",
    "is_missing", "label_new", "load", "name_key", "natural", "node_folder", "node_key", "nodes", "norm_name",
    "norm_tag", "norm_tags", "note_original", "pick", "place", "ref_of", "refs_with_original", "remove_tag", "rename_folder",
    "rename_tag", "section_of", "set_folder", "set_label", "settings", "split_path", "tag_choices", "tag_hit_refs",
    "tag_problem", "visible_refs", "vocabulary",
]
