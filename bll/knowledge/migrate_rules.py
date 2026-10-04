"""把各人自己那份「个人转换规则」迁进规则库（2026-09-30 用户拍板）。

由来：用户 2026-09-30「个人转换规则是完全弃用的，这个东西不应该独立于 ai 规则存在」；
问「别的电脑上各人自己改过的那份怎么处理」，拍板**「升级后自动交成待确认的提议」**。

旧的那份在哪
------------
- 每台机器 `<data_root>/config/prompt_doc_format.md`（规则窗改的就是它，`## common` / `## contract` …
  分节、节里「一、二、」分条，格式见 `bll/formats/rules_doc.py`）；
- 0.10.0 起还有一份存在公司库 `erpf_doc_rules`（一人一行，规则窗「与公司库同步」推上去的）。

怎么迁
------
1. 两份都读，按旧格式拆成一条条（带序号的节按序号切；`order` / `statement` 这种按 `- ` 写的节
   **整节算一条**——随程序发的那一条就是整节并起来的，拆开交上去会把另一半盖没）。
2. **出厂原样的条目不交**：随程序发过的每一个版本（git 里 6 个）里出现过的条目，归一之后算指纹
   （`legacy_rule_hashes.SHIPPED`）；指纹对得上 = 这个人没改过，新版随包的那条已经替它了。
3. 改过的、新加的，交成**待确认的公司共享规则**（`kind = rule`、`feature = format`，版式按节名），
   由有「审核确认」权限的人确认。旧模板里就有的那几条（按「节 + 序号」认）用随包规则的 slug，
   确认之后**盖住**随包那一条；新加的另起 slug。库里已经有一模一样的（别人先交过）就不再交。
4. 正文里「第四条」「common 第四条」这种按旧序号互相指的话，换成那一条的标题——规则一条条挑，
   编号每次都会变，按序号指一定指错。换过的在来源里写一句。
5. **全部交成了才收尾**：本机那份改名 `.migrated-<日期>.bak`（留底、不删），公司库那一行不动，
   在 `<data_root>/config/rules_migrated.json` 记下这个人已经迁过。交的时候库出了错（表没建 / 没权限 /
   网断）就**什么都不改**，下次启动再试——宁可多试几次，不能丢一条。

纯 bll、零 Qt；启动时在后台线程里跑一次（`bll/knowledge/startup.py`）。
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

LEGACY_NAME = "prompt_doc_format.md"
MARKER_NAME = "rules_migrated.json"

#: 旧节名 → 规则的版式
_LAYOUT_OF = {"common": "forms", "contract": "contract", "order": "order",
              "statement": "statement", "detail": "detail", "drawing": "drawing"}

#: 旧模板里就有的那几条（节 + 序号）→ 随包规则的 slug。整节算一条的节，序号记成 "all"。
LEGACY_SLUGS = {
    ("common", "一"): "fmt-customer-vs-project",
    ("common", "一之二"): "fmt-customer-on-stamp",
    ("common", "二"): "fmt-date-style",
    ("common", "三"): "fmt-product-config-full-name",
    ("common", "四"): "fmt-requirements-order",
    ("common", "五"): "fmt-delivery-mode",
    ("common", "六"): "fmt-delivery-date",
    ("contract", "一"): "fmt-contract-header",
    ("contract", "二"): "fmt-contract-requirements-column",
    ("contract", "三"): "fmt-contract-money-copy",
    ("order", "all"): "fmt-order-remarks-column",
    ("statement", "all"): "fmt-statement-no-requirements",
    ("drawing", "一"): "fmt-drawing-piece-rows",
    ("drawing", "二"): "fmt-drawing-requirements",
    ("drawing", "三"): "fmt-drawing-title-block",
    ("drawing", "四"): "fmt-drawing-no-size-on-process-drawing",
    ("drawing", "五"): "fmt-drawing-with-material-list",
}

_ORDINAL_RE = re.compile(r"^([一二三四五六七八九十百零〇]+(?:之[一二三四五六七八九十]+)?)[、.]\s*")
_REF_RE = re.compile(r"(?:(common)\s*|上面\s*)?第\s*([一二三四五六七八九十]+(?:之[一二三四五六七八九十]+)?)\s*条")


@dataclass
class LegacyEntry:
    section: str
    ordinal: str          # 「一」「一之二」；整节算一条的是 "all"，节开头的说明是 "lead"
    title: str
    text: str             # 旧文件里这一条的原文（逐字）

    @property
    def key(self) -> tuple[str, str]:
        return (self.section, self.ordinal)


def normalize_text(text: str) -> str:
    """算指纹前的归一：去掉首行的序号或条目符号、去掉 ** 与反引号、去掉所有空白。"""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    if lines:
        first = _ORDINAL_RE.sub("", lines[0].lstrip())
        lines[0] = re.sub(r"^-\s+", "", first)
    got = "\n".join(lines).replace("**", "").replace("`", "")
    return re.sub(r"\s+", "", got)


def fingerprint(section: str, text: str) -> str:
    return hashlib.sha1(f"{section}\n{normalize_text(text)}".encode("utf-8")).hexdigest()


def _title_of(first_line: str) -> str:
    # 条目符号后面可以不带空格（2026-10-01 张浩雨那台机器真迁出来一条标题「-加工要求规则按此顺序」）。
    # **只改标题，不改 `normalize_text`**——指纹靠它算，一动就和 `legacy_rule_hashes.SHIPPED` 对不上了
    got = _ORDINAL_RE.sub("", first_line.strip())
    got = re.sub(r"^-\s*", "", got).replace("**", "").replace("`", "").strip()
    got = got.rstrip("。；;，,:：").strip()
    return (got[:60] + "…") if len(got) > 60 else got


def entries_of(text: str) -> list[LegacyEntry]:
    """旧格式整份 → 一条条（见文件头第 1 步）。永不抛。"""
    from bll.formats import rules_doc

    out: list[LegacyEntry] = []
    doc = rules_doc.parse(text or "")
    for sec in doc.sections:
        key = sec.key
        if not key:
            continue
        if not rules_doc.uses_ordinals(sec):
            body = "\n".join(sec.lead + [ln for e in sec.entries for ln in e.lines]).strip()
            if body:
                first = next((ln for ln in body.splitlines() if ln.strip()), "")
                title = f"{sec.title or key}：{_title_of(first)}" if sec.title else _title_of(first)
                out.append(LegacyEntry(key, "all", title[:60], body))
            continue
        lead = "\n".join(sec.lead).strip()
        if lead:
            out.append(LegacyEntry(key, "lead", f"{sec.title or key}（开头的说明）", lead))
        for entry in sec.entries:
            body = entry.text.strip()
            if not body:
                continue
            first = body.splitlines()[0]
            got = _ORDINAL_RE.match(first.strip())
            ordinal = got.group(1) if got else ""
            out.append(LegacyEntry(key, ordinal, _title_of(first) or f"{key} {ordinal}", body))
    return out


def _rewrite_refs(entry: LegacyEntry, titles: dict[tuple[str, str], str]) -> tuple[str, int]:
    """正文里「第四条」「common 第四条」换成那一条的标题。返回 (新正文, 换了几处)。"""
    count = 0

    def repl(m: re.Match) -> str:
        nonlocal count
        section = "common" if m.group(1) else entry.section
        title = titles.get((section, m.group(2))) or titles.get(("common", m.group(2)))
        if not title:
            return m.group(0)
        count += 1
        return f"「{title}」那条"

    return _REF_RE.sub(repl, entry.text), count


def _page_body(entry: LegacyEntry, text: str) -> str:
    """规则正文：首行去掉旧序号（标题另摆在【】里）；首行就是标题本身时不重复它。"""
    lines = text.strip().split("\n")
    first = _ORDINAL_RE.sub("", lines[0].strip())
    if entry.ordinal == "all":
        return text.strip()
    if _title_of(first) == entry.title and len(lines) > 1 and len(first) <= 40:
        return "\n".join(lines[1:]).strip()
    lines[0] = first
    return "\n".join(lines).strip()


@dataclass
class Plan:
    """要交的提议与跳过的原因（给人看、给测试看）。"""

    pages: list = field(default_factory=list)
    unchanged: int = 0         # 出厂原样，不交
    duplicate: int = 0         # 库里已经有一模一样的，不交


def plan(texts: list[tuple[str, str]], *, known: frozenset, existing: set[str],
         shipped_priority: dict[str, int] | None = None) -> Plan:
    """几份旧规则（(来历, 原文)）→ 要交的提议。`known`：出厂过的指纹；`existing`：库里已有规则的指纹。"""
    from bll.knowledge.model import RULE_KIND, Page, slugify

    out = Plan()
    seen: set[str] = set(existing)
    for origin, text in texts:
        entries = entries_of(text)
        titles = {e.key: e.title for e in entries if e.ordinal not in ("all", "lead")}
        for entry in entries:
            fp = fingerprint(entry.section, entry.text)
            if fp in known:
                out.unchanged += 1
                continue
            body_text, refs = _rewrite_refs(entry, titles)
            body = _page_body(entry, body_text)
            body_fp = fingerprint(entry.section, body)
            if fp in seen or body_fp in seen:
                out.duplicate += 1
                continue
            seen.update({fp, body_fp})
            slug = LEGACY_SLUGS.get(entry.key) or slugify(entry.title)
            note = f"从{origin}迁来（旧 {entry.section} 节" + (
                f"第{entry.ordinal}条" if entry.ordinal not in ("", "all", "lead") else "") + "）"
            if refs:
                note += f"；正文里按旧序号指的 {refs} 处换成了标题"
            out.pages.append(Page(
                slug=slug, title=entry.title or slug, body=body, feature="format",
                layout=_LAYOUT_OF.get(entry.section, "forms"), kind=RULE_KIND,
                priority=(shipped_priority or {}).get(slug, 2), owner="", status="pending",
                source="db", source_ref=note))
    return out


# ---------------------------------------------------------------- 读两份旧的、交上去

@dataclass
class Result:
    done: bool = False        # 这个人的迁移收尾了（交完了或本来就没东西可交）
    proposed: int = 0
    said: str = ""


def _config_dir() -> Path | None:
    try:
        from bll.config import data_root

        return data_root() / "config"
    except Exception:  # noqa: BLE001
        return None


def _marker(cfg_dir: Path) -> dict:
    try:
        return json.loads((cfg_dir / MARKER_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_marker(cfg_dir: Path, data: dict) -> None:
    try:
        (cfg_dir / MARKER_NAME).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError as exc:
        print(f"[rules-migrate] 记不下迁移标记：{exc!r}", file=sys.stderr, flush=True)


def _cloud_text(conn, owner: str) -> str:
    """这个人在公司库 erpf_doc_rules 里那一份。表没建 / 没权限 / 没有这一行都算没有。"""
    try:
        row = conn.execute("SELECT body FROM doc_rules WHERE owner = ? AND name = ?"
                           " ORDER BY id DESC LIMIT 1", (owner, LEGACY_NAME)).fetchone()
    except Exception:  # noqa: BLE001 - 旧表可有可无
        return ""
    return str(row["body"] or "") if row is not None else ""


def _existing_fingerprints(conn) -> set[str]:
    from bll.knowledge import store

    pages, _why = store.list_pages(conn, owner=None, rules=True, limit=5000)
    out: set[str] = set()
    for p in pages:
        for section in ("common", p.layout, "contract", "order", "statement", "drawing"):
            out.add(fingerprint(section, p.body))
    return out


def run(conn, owner: str) -> Result:
    """迁这个人的（本机那份 + 公司库里他那一行）。永不抛。"""
    from bll.knowledge import store
    from bll.knowledge.legacy_rule_hashes import SHIPPED
    from bll.knowledge.sources import load_shipped

    out = Result()
    cfg_dir = _config_dir()
    if cfg_dir is None or not cfg_dir.is_dir():
        out.said = "找不到数据盘的 config 目录，这一次不迁。"
        return out
    marker = _marker(cfg_dir)
    try:
        from bll.knowledge.sources import current_proposer_label

        label = current_proposer_label() if owner else "本机"
    except Exception:  # noqa: BLE001
        label = owner or "本机"
    local = cfg_dir / LEGACY_NAME
    texts: list[tuple[str, str]] = []
    if local.is_file():
        try:
            texts.append((f"{label} 这台电脑上的转换规则", local.read_text(encoding="utf-8-sig")))
        except OSError as exc:
            out.said = f"读不出本机那份转换规则：{exc}"
            return out
    owner_key = owner or "（本机）"
    cloud_done = owner_key in (marker.get("owners") or {})
    if not cloud_done:
        got = _cloud_text(conn, owner)
        if got.strip():
            texts.append((f"{label} 存在公司库里的转换规则", got))
    if not texts:
        if not cloud_done:
            marker.setdefault("owners", {})[owner_key] = "没有可迁的"
            _save_marker(cfg_dir, marker)
        out.done = True
        return out

    shipped, _problems = load_shipped()
    priority = {p.slug: int(p.priority or 2) for p in shipped}
    got_plan = plan(texts, known=SHIPPED, existing=_existing_fingerprints(conn),
                    shipped_priority=priority)
    kept = 0
    for page in got_plan.pages:
        ok, said, db_failed = store._add_page(conn, page, label)   # noqa: SLF001 - 只要提议，不经权限降级
        if db_failed:
            # 库那边出错（表没建 / 没权限 / 断了）：什么都不改，下次再试
            out.said = f"交了 {kept} 条之后停下了：{said}" if kept else said
            out.proposed = kept
            return out
        if ok:
            kept += 1
    from bll import clock

    stamp = clock.now_str()
    if local.is_file():
        try:
            local.rename(local.with_name(f"{LEGACY_NAME}.migrated-{clock.today_str().replace('-', '')}.bak"))
        except OSError as exc:
            print(f"[rules-migrate] 本机那份改名没成（下次启动会认出已交过的，不会重复交）：{exc!r}",
                  file=sys.stderr, flush=True)
    marker.setdefault("owners", {})[owner_key] = stamp
    _save_marker(cfg_dir, marker)
    out.done, out.proposed = True, kept
    out.said = (f"旧的转换规则已迁进规则库：交了 {kept} 条待确认的提议，"
                f"{got_plan.unchanged} 条是出厂原样（新版随包的已经替它了），"
                f"{got_plan.duplicate} 条库里已经有了。")
    return out
