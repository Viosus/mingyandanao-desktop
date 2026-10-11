"""同一条规则的几个版本：由程序认，不靠 AI（2026-10-04 用户拍板）。

**2026-10-09 起只剩两个用处**：规则中心搬家那一次（`bll/rules/migrate.py`：把 knowledge_pages 里同一条规则的几行
并成一条规则、几个版本——最后用一次这里的认法），以及 `shipped_titles`（随程序发的那几条，规则中心与界面都读）。
规则中心里一条规则一个身份、同一条最多一版生效一版等审，「两个版本一起发给模型」从结构上不会再有，原先冲突列、
确认闸、二选一用的那几个函数（`versions_of` / `pair_said` / `home_slug` 等）随之删了。下面是当初的由来，留档。

由来
----
两台电脑把同一条规则各改了一遍、先后交进公司库（营运部同一个人的两台电脑：出厂的「玻璃配置写全称」各改一种写法；
他自己写的「加工要求规则按此顺序」两台各一份、差一行）。第二份交上来时 `store.unique_slug` 撞名补了 `-2`，
按 `(owner, slug)` 盖不住第一份、也盖不住随程序发的那一条——谁先确认谁生效，确认了第二份就是**两种写法
一起发给模型**。这件事不是「意思上打不打架」，是同一条规则交了两份：程序认得准、不会误报，所以不交给 AI
按意思判（AI 那一路提示词明写「拿不准的不列」，同一套清单的两个版本多半被判成补充）。
用户拍板（2026-10-04，四条都按推荐）：

1. **哪几行算同一条规则的版本**（判据只此一处，冲突列、确认的闸门、二选一都调这里）：
   - **随程序发的规则 S**：公司库里 slug 为 S 或 S-数字 的公司共享行（owner 为空）。只认安装目录里随包的那一份
     （`config/prompt_knowledge_*.md`），**本机数据盘上的不算**——各台机器的本机文件不一样，判法就会不一样；
   - **公司库里的规则 X**：同一个 owner 下 slug 为 X 与 X-数字（或 X-数字 与 X-数字），并且其中一条的来历是
     迁移 / 导入（「从…迁来」「由…导入」），或者两条的标题归一之后相同。
2. 程序查出来的在冲突列标「同一条的两个版本」（`conflicts.version_conflicts`，by=program，零模型）；
   **没二选一之前确认不了**（`store.set_status`，界面、对话两条确认路走同一道）；二选一留下的那条
   slug 改回基名，接替随包那条 / 原来那条。

**收窄的一处（写在这里，别人别再放宽）**：公司库那一组里，带 -数字 的那一行若是它**自己的标题**就生出这个 slug
（标题「加工要求 2」→ slug「加工要求-2」，`slugify(标题) == slug`），那个数字是标题里本来就有的，不是撞名补的，
不认作版本（`base_name` 回空串）。不收窄的话，一条迁来的「加工要求」会把另一条标题恰好带数字的新规则扣成它的
「另一个版本」，而认成版本就**确认不了**——误报在这里的代价是一条规则卡死，比漏报重。

**收窄的第二处（2026-10-04 复核，同一个理由）**：公司库那一组里，两条的「用在哪」都写了具体的、又不一样，或者
「版式」两边都写了具体的、哪一种单据都碰不到一起（一条只管合同、一条只管订单），不认作版本（`scopes_meet`）。
标题一样、分管合同和订单的两条手写规则原先被认成两个版本、两条都确认不了，只能二选一丢掉一条；迁来的规则改了标题
也绕不开（来历是迁移就算）。拍板要防的是「两种写法一起发给模型」，这两条永远不会进同一份提示词。
「都适用」「各种单据」「图纸」照装配挑页的口径算碰得到（`assemble._layout_ok`）。随包那一组不看这一条：
S 与 S-数字 争的是同一个位置（确认之后落回 S、盖住随包原条），版式不一样也是同一条的改法。
2026-10-05 起「各种单据」不再管订货明细（用户拍板，`model.DOC_LAYOUTS`），所以一条「各种单据」、一条「订货明细」的
同名规则也碰不到一起、不认作版本——跟着同一份词表走，这里没另写判据。

**随包原条也是一方的那一种**（`live_pair_said`，`conflicts.version_conflicts` 用）：S-数字 已确认、却没落回 S
（老客户端二选一留下的残局），它盖不住随包原条，两种写法一起生效——原先程序不标（随包原条不算版本），复核实跑过
删掉 S 上那一行已关掉的之后谁都查不出来。

纯 bll、零 Qt。
"""

from __future__ import annotations

import re
import unicodedata

from bll.knowledge.model import is_rule, slugify

_SUFFIX_RE = re.compile(r"^(.+)-(\d+)$")
#: 来历是迁移 / 导入的两种写法：旧规则迁移写「从 X 这台电脑上的转换规则迁来（…）」，从文件导入旧规则写
#: 「由 X 从文件《…》导入」。迁移与导入 2026-10-05 删了（D14），判据留着：公司库里已经交上来的那些行来历照旧这么写
_MOVED_RE = re.compile(r"^\s*(从.*迁来|由.*导入)")


def split_suffix(slug: str) -> tuple[str, int]:
    """「fmt-a-2」→ ("fmt-a", 2)；不带 -数字 的原样回、数字记 0。"""
    text = str(slug or "")
    got = _SUFFIX_RE.match(text)
    if not got:
        return text, 0
    return got.group(1), int(got.group(2))


def title_key(title: str) -> str:
    """标题归一：全角半角（NFKC）、大小写、空白与标点一律不算（截断留下的「…」也不算）。"""
    text = unicodedata.normalize("NFKC", str(title or "")).lower()
    return re.sub(r"[\W_]+", "", text)


def is_moved(source_ref: str) -> bool:
    """来历是不是迁移 / 导入来的（见 `_MOVED_RE`）。"""
    return bool(_MOVED_RE.match(str(source_ref or "")))


def base_name(page) -> str:
    """slug 带着撞名补的 -数字 时，去掉它的基名；不带、或那个数字是标题里本来就有的，回空串（文件头「收窄的一处」）。"""
    root, n = split_suffix(getattr(page, "slug", ""))
    if not n:
        return ""
    if slugify(getattr(page, "title", "")) == getattr(page, "slug", ""):
        return ""
    return root


def shipped_root(page, shipped) -> str:
    """这一行是不是随程序发的规则 S 的改法（slug 为 S 或 S-数字、公司共享）：是就回 S，不是回空串。"""
    if str(getattr(page, "owner", "") or ""):
        return ""
    slug = str(getattr(page, "slug", "") or "")
    if slug in shipped:
        return slug
    root, n = split_suffix(slug)
    return root if n and root in shipped else ""


def same_rule(a, b, shipped) -> str:
    """a、b 是不是同一条规则的两个版本：是就回这一组的基名（随包那一组就是随包的 slug），不是回空串。

    只认公司库里的规则行（随程序发的那一条本身不算它自己的「另一个版本」：待确认的 S 对随包原条是有意的替换）。"""
    if a is b or not (is_rule(a) and is_rule(b)):
        return ""
    if getattr(a, "db_id", None) is None or getattr(b, "db_id", None) is None or a.db_id == b.db_id:
        return ""
    if str(a.owner or "") != str(b.owner or ""):
        return ""
    sa, sb = shipped_root(a, shipped), shipped_root(b, shipped)
    if sa or sb:
        return sa if sa == sb else ""
    ba, bb = base_name(a), base_name(b)
    if not (ba or bb):
        return ""
    root = ba or a.slug
    if root != (bb or b.slug):
        return ""
    if not scopes_meet(a, b):
        return ""
    if is_moved(a.source_ref) or is_moved(b.source_ref) or title_key(a.title) == title_key(b.title):
        return root
    return ""


def scopes_meet(a, b) -> bool:
    """两条规则会不会被同一次装配一起带上（文件头「收窄的第二处」）：「用在哪」两边都写了具体的、又不一样，或者
    「版式」两边都写了具体的、哪一种单据都碰不到一起，就不会。判据照装配挑页的口径（`assemble._layout_ok`）：
    都适用（any）碰得到一切；各种单据（forms）碰得到合同 / 订单 / 对账单（2026-10-05 起不含明细）；图纸（drawing）在转图纸时跟着
    任何一种单据一起带。"""
    from bll.knowledge.model import DOC_LAYOUTS

    fa, fb = str(getattr(a, "feature", "") or "any"), str(getattr(b, "feature", "") or "any")
    if "any" not in (fa, fb) and fa != fb:
        return False
    la, lb = str(getattr(a, "layout", "") or "any"), str(getattr(b, "layout", "") or "any")
    if "any" in (la, lb) or la == lb or "drawing" in (la, lb):
        return True
    if "forms" in (la, lb):
        other = lb if la == "forms" else la
        return other in DOC_LAYOUTS
    return False


# ---------------------------------------------------------------- 随程序发的那几条

def shipped_titles(*, rules_only: bool = True) -> dict[str, str]:
    """随程序发的页：slug → 标题。**只读安装目录 config 下的那几份**（数据盘上同名的本机文件不算，见文件头）。

    `rules_only=False` 连随包的公司知识页一起（关掉一行会不会连带关掉随包那一页，按页算，不分类型）。
    读不出就当没有（随包那一组认不出来，公司库那一组照常）。"""
    from bll import config as _cfg
    from bll.knowledge import pagefile
    from bll.knowledge.sources import SHIPPED_GLOB

    out: dict[str, str] = {}
    try:
        paths = sorted(_cfg._CONFIG_DIR.glob(SHIPPED_GLOB))        # noqa: SLF001 - 同包内的路径
    except OSError:
        return out
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8-sig")
        except OSError:
            continue
        label = path.name.replace("prompt_knowledge_", "").replace(".md", "")
        pages, _bad = pagefile.parse(text, source="shipped", file_label=label)
        for p in pages:
            if rules_only and not is_rule(p):
                continue
            out.setdefault(p.slug, p.title)
    return out
