"""开发机补原件工具的计划与落库（2026-11-08；`tools/kb_attach_originals.py` 用，计划第四节「其余补法」、第二节末）。

用户 2026-11-07：「现在知识库所有的知识都没有储存原来的格式……所以需要 oss 的一个新分区存储」。新版导入的每一份都当场存原件；
发版之前就已经在公司库里的那几十页（「从文件导入」/ `.erpfkb.md` 进来的，来历里只有文件名）要拿手上的原件补上——这里是那一趟的
计划与落库，工具只管读参数、核公司与桶、打印。

四样，都只看**公司共享**的页（owner = ''）：
- **按文件补**（`plan_files`）：认哪一页交给 `originals.plan_backfill`（认法 ①～④ 再加标准号与归一标题、只认唯一、要点页跟着全文页）。
  它前后各补一道：
  - 同一份内容放在两个文件夹里只算一份（不然两份都认到同一页，按「只认唯一」一份都不配）；
  - 来历逐字写着「X.doc」、手上 X.doc 与另存的 X.docx 都有的，用来历写的那一份，另存的那一份说一句、不配；
    只给了另存的 .docx 的照配，那一行摆出来历写的名字（人要重点看的就是这几行）；
  - 认上的页**自己手上的证据说是另一份内容**——分类行记着的原件指纹、或来历里的内容指纹对不上这一份——不配
    （同 `originals.match_existing` 的认法 ③，2026-11-08 复核那一条：拿另一份内容去「补」，等于把新版挂成旧版文字的原件）；
  - `--map 页编号=文件` 是人指定的：压过自动认的（那一页、那一份文件都不再参与自动认），「已经有原件」「证据说是另一份内容」照样不配。
- **重新挂回**（`plan_relink`）：分类行记着原件指纹、页却「缺原件」的——还停在 1.13.0 的电脑把原件那一行删了、改了类型、回传改了内容。
  库里还有这份内容的原件行就直接挂回去；没有就按指纹推出 kb 分区的键（`kb_keys`，后缀照记着的原名试几种写法）、HEAD 到了算找着。
  `--apply` 时把那个对象取回来**核一遍指纹**，照常交给 `originals.register` 登记一行：对象键由那份文件的后缀组成，所以登记用的名字
  取找着的那个键的后缀（`relink_name`），上传那一步 HEAD 到同一个键、不再传第二份。
- **老原件拷进 kb 分区**（`plan_legacy`）：2026-10-13 起从资源页拖来的老页挂着业务那一行（会被资源页删掉、会被 Excel 回传换键）。
  照旧 `blobs.materialize` 业务那一行，取回来的内容还是登记时那一份才拷一份进 kb 分区另登记一行（名字取资源页那一行的名字），
  业务那一行不改挂单、不改类型。
- **补记原件指纹**（`plan_note`）：挂着知识库原件、分类行里没记原件指纹的页（挂的时候那两张分类表还没建）：把指纹与原名记进去，
  以后那一行被 1.13.0 删掉或改掉时新客户端认得出、按它推得出键。

写的那几步全走现成的写入口——登记 `originals.register`、挂上 `originals.attach`（`store.set_file` + `classify.note_original`）、
取件 `blobs.materialize`——这里一条 SQL 都不写。每一行动手前再读一遍那几页（计划与落库之间别的电脑可能已经补上了），还缺才写。
写要「维护知识库」（`access_refusal`）；外协、看不到公司知识库、岗位用不了那两段的一律不行。

纯 bll、零 Qt；只给开发机工具用（应用与网页服务端都不 import 它）。
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import tempfile
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from bll import errtext
from bll.knowledge import classify, originals, store
from bll.knowledge.model import REFERENCE

#: 一次最多看多少页（`originals.plan_backfill` 自己也只读这么多；读满了工具上说一句）
PAGE_LIMIT = 5000
#: 人用 `--map` 指定的那一种「认法」；标准号、归一标题是 `plan_backfill` 在认法 ①～④ 之后加的两条
MAP, CODE, TITLE = "map", "code", "title"
HOW_ZH = {originals.FINGERPRINT: "内容指纹", originals.ORIGINAL: "原件指纹", originals.FILENAME: "来历文件名",
          originals.SAME_TEXT: "同名同文", CODE: "标准号", TITLE: "标题", MAP: "--map 指定"}
#: 收文件时跳过的：Office 的锁文件与隐藏文件、系统的缩略图库、半截文件、快捷方式、备份，以及程序自己导出的知识文件（不是原件）
_JUNK_NAMES = ("desktop.ini", "thumbs.db")
_JUNK_SUFFIXES = (".part", ".tmp", ".lnk", ".bak", ".erpfkb.md")
_MIB = 1024 * 1024

_LOG = logging.getLogger(__name__)


def how_zh(how: str) -> str:
    """认法给人看的叫法。"""
    return HOW_ZH.get(str(how or ""), str(how or "") or "未提供")


# ---------------------------------------------------------------- 公司共享的那几页此刻的样子

@dataclass
class Library:
    """公司共享的那几页此刻的样子：页、两张分类表（`classify.load`）、各页挂着的原件（`originals.describe`）。"""

    owner: str
    pages: list
    shelf: object
    desc: dict
    #: 读满了 `PAGE_LIMIT`（更早的页没看到）
    truncated: bool = False

    def original(self, page):
        return self.desc.get(str(getattr(page, "id", "") or ""))

    def label(self, page):
        return self.shelf.label_of(page) if getattr(self.shelf, "ok", False) else None

    @property
    def missing(self) -> set:
        """缺原件的那几页（`describe` 给「未提供」的）的编号。"""
        return {p.db_id for p in self.pages if self.original(p) is None}


def load_library(conn, *, owner: str = "") -> tuple[Library | None, str]:
    """读一遍公司共享的页（规则、用户记忆、规则样本不在里面，`store.list_pages`）。返回 (样子, 读不出时那一句)。"""
    owner = str(owner or "")
    pages, why = store.list_pages(conn, owner=owner, limit=PAGE_LIMIT)
    if why:
        return None, why
    truncated = len(pages) >= PAGE_LIMIT
    pages = [p for p in pages if (p.owner or "") == owner and p.db_id is not None]
    shelf = classify.load(conn)
    desc = originals.describe(conn, pages, shelf=shelf)
    return Library(owner=owner, pages=pages, shelf=shelf, desc=desc, truncated=truncated), ""


# ---------------------------------------------------------------- 参数：文件夹、--map、公司与桶、权限

def _junk(path: Path) -> bool:
    name = path.name
    low = name.casefold()
    return name.startswith(("~$", ".")) or low in _JUNK_NAMES or low.endswith(_JUNK_SUFFIXES)


def collect_files(dirs) -> tuple[list[Path], list[str]]:
    """`--dir` 给的几个文件夹（连子文件夹）里的文件，按路径排好、同一个文件只算一次；给的是一个文件也收。
    返回 (文件, 认不出的那几句)。"""
    files: list[Path] = []
    problems: list[str] = []
    seen: set[str] = set()
    for raw in dirs or ():
        text = str(raw or "").strip().strip('"')
        if not text:
            problems.append("--dir 后面是空的。")
            continue
        p = Path(text)
        if p.is_file():
            found = [p]
        elif p.is_dir():
            found = sorted((q for q in p.rglob("*") if q.is_file()), key=lambda q: str(q).casefold())
        else:
            problems.append(f"没有这个文件夹：{text}")
            continue
        for q in found:
            if _junk(q):
                continue
            key = os.path.normcase(os.path.abspath(str(q)))
            if key not in seen:
                seen.add(key)
                files.append(q)
    return files, problems


def parse_maps(items) -> tuple[list[tuple[int, Path]], list[str]]:
    """`--map 页编号=文件`（页编号也认「db:12」那种写法）。返回 ([(页编号, 文件)], 认不出的那几句)。"""
    out: list[tuple[int, Path]] = []
    problems: list[str] = []
    for raw in items or ():
        text = str(raw or "").strip()
        left, eq, right = text.partition("=")
        left, right = left.strip(), right.strip().strip('"')
        if left.startswith("db:"):
            left = left[3:]
        if not eq or not (left.isascii() and left.isdigit()) or not right:
            problems.append(f"--map 要写成「页编号=文件」，认不出「{text}」。")
            continue
        path = Path(right)
        if not path.is_file():
            problems.append(f"--map 给的文件不在：{right}")
            continue
        out.append((int(left), path))
    return out, problems


def company_refusal(identity, cfg, *, company: str, bucket: str, cfg_company: str = "") -> str:
    """`--company` / `--bucket` 必须正是这台电脑登录的公司、配的云存储桶，对不上回那一句（空串 = 放行）。

    为什么两样都要人写出来：登录时几份配置一起取回，其中一份没取成时「本机仍在用之前取回的那一份」——登录的是这一家、
    桶却还是上一家的，往里补原件就是把这一家的文件放进别家的桶、库里记一个别家桶里的键。程序认不出桶是谁家的，只能对人说的。
    `cfg_company`：云存储配置里写了公司标识时也要对得上。"""
    company = str(company or "").strip()
    bucket = str(bucket or "").strip()
    if not company or not bucket:
        return "要给 --company（这台电脑登录的公司）与 --bucket（它配的云存储桶），什么都没做。"
    via = str(getattr(identity, "via", "") or "")
    if via == "standalone":
        return "这台电脑是单机模式，没有登录公司账号，什么都没做。"
    if via != "cloud" or not getattr(identity, "authenticated", False):
        why = str(getattr(identity, "why_not", "") or "").strip().rstrip("。") or "这台电脑没有登录公司账号"
        return f"{why}，什么都没做。"
    got = str(getattr(identity, "server_id", "") or "").strip()
    if got != company:
        return f"这台电脑登录的是公司「{got or '未提供'}」，不是「{company}」，什么都没做。"
    ok, why = cfg.is_ready()
    if not ok:
        return f"{str(why or '云存储没配好').strip().rstrip('。')}，什么都没做。"
    have = str(getattr(cfg, "bucket", "") or "").strip()
    if have != bucket:
        return f"这台电脑配的云存储桶是「{have}」，不是「{bucket}」，什么都没做。"
    cfg_company = str(cfg_company or "").strip()
    if cfg_company and cfg_company != company:
        return f"这台电脑的云存储配置写的是公司「{cfg_company}」，不是「{company}」，什么都没做。"
    return ""


def access_refusal(*, write: bool) -> str:
    """这个账号能不能用这个工具：外协、看不到公司知识库、岗位用不了「公司知识」「行业通识」任一段的不行；
    `write` 时还要「维护知识库」（按文件名、标准号、标题认的、`--map` 指定的都是改已有的公司页）。回拒绝那一句，空串 = 放行。"""
    from bll.auth import caps, features, limits

    try:
        if limits.is_outsourcer():
            return limits.READ_ONLY_SAID + "。"
        if not limits.can_view_kb():
            return limits.VIEW_HIDDEN_SAID[limits.KB_HIDDEN] + "。"
        for sec in classify.SECTIONS:
            key = f"kb.{sec}"
            if not features.allowed(key):
                return features.hidden_said(key) + "。"
        if write:
            ok, why = caps.check(caps.KB_EDIT)
            if not ok:
                return why + "。"
    except Exception as exc:  # noqa: BLE001 - 判不出就当不行（往紧的方向错）
        _LOG.warning("补原件：判不出权限：%s: %s", type(exc).__name__, exc)
        return "判不出这个账号能不能动公司知识库。"
    return ""


# ---------------------------------------------------------------- 按文件补

@dataclass
class Pairing:
    """一份文件的计划：认上哪一页（全文页优先）、跟着的要点页、怎么认上的；没配上时 `said` 是那一句。"""

    path: str
    name: str
    sha: str = ""
    size: int | None = None
    page: object | None = None
    followers: list = field(default_factory=list)
    how: str = ""
    said: str = ""
    #: 这一页来历写的文件名和这一份不是逐字同一个时，来历写的那个（「X.doc」配另存的「X.docx」那几行，人要重点看）
    source_name: str = ""
    #: `--map` 指定的页编号
    wanted: int | None = None


def _read_row(path, how: str = "") -> Pairing:
    p = Path(str(path))
    row = Pairing(path=str(p), name=p.name, how=how)
    try:
        row.sha = originals.content_sha(p)
        row.size = p.stat().st_size
    except OSError:
        row.said = "读不出这份文件。"
    return row


def contrary_evidence(lib: Library, page, sha: str) -> str:
    """这一页自己手上的证据说它是**另一份内容**：分类行记着的原件指纹、或来历里的内容指纹对不上 `sha`。回那一句，空串 = 没有。"""
    title = str(getattr(page, "title", "") or "这一页")
    lab = lib.label(page)
    recorded = str(getattr(lab, "orig_sha256", "") or "").strip().lower()
    if recorded and recorded != sha:
        return f"「{title}」记着的原件是另一份内容，没有配。"
    fp = originals.fingerprint_in(getattr(page, "source_ref", ""))
    if fp and not str(sha or "").startswith(fp):
        return f"「{title}」来历里的内容指纹对不上这一份，没有配。"
    return ""


def _source_name(page) -> str:
    """来历「从文件导入：名」里的那个名字；不是这一种来历回空串。"""
    ref = str(getattr(page, "source_ref", "") or "")
    return ref[len(originals.FILE_HEAD):].strip() if ref.startswith(originals.FILE_HEAD) else ""


def _suffix(name) -> str:
    base = unicodedata.normalize("NFKC", str(name or "")).replace("\\", "/").split("/")[-1].strip()
    return os.path.splitext(base)[1].casefold()


def same_exact_name(a, b) -> bool:
    """两个文件名逐字算同一个（NFKC + casefold、后缀也一样）。`originals.same_file_name` 还放过只差 .doc / .docx / .wps 的。"""
    return originals.same_file_name(a, b) and _suffix(a) == _suffix(b)


def _proven(lib: Library, row: Pairing) -> bool:
    """这一份的内容本身认得出是某一页的（认法 ①②）：分类行记着它的指纹、或某一页来历里的内容指纹是它。"""
    if getattr(lib.shelf, "ok", False) and any(lab.orig_sha256 == row.sha for lab in lib.shelf.labels.values()):
        return True
    fp = row.sha[:12]
    return bool(fp) and any(originals.fingerprint_in(p.source_ref) == fp for p in lib.pages)


def _prefer_exact(lib: Library, rows: list) -> list:
    """同名的 .doc 与另存的 .docx（.wps）都给了时：来历逐字写着其中**一个**的，另一个不参与自动认（说一句）。
    另一个本身是哪一页逐字写着的、或内容认得出是哪一页的（认法 ①②），照样参与——那时两份各认各的，认不准照旧不配。"""
    named = [n for n in (_source_name(p) for p in lib.pages if p.kind == REFERENCE) if n]
    exact_somewhere = {id(r) for r in rows if any(same_exact_name(n, r.name) for n in named)}
    shadow: dict[int, Pairing] = {}
    for n in named:
        exact = [r for r in rows if same_exact_name(n, r.name)]
        if len(exact) != 1:
            continue
        for r in rows:
            if (r is exact[0] or id(r) in exact_somewhere or id(r) in shadow
                    or not originals.same_file_name(n, r.name) or _proven(lib, r)):
                continue
            shadow[id(r)] = exact[0]
    for r in rows:
        winner = shadow.get(id(r))
        if winner is not None:
            r.said = f"来历写的是「{winner.name}」，原件用那一份。"
    return [r for r in rows if id(r) not in shadow]


def followers_of(lib: Library, full) -> list:
    """跟着这一页的要点页：「标题（要点）」或同一来历、也缺原件（同 `originals.plan_backfill` 那一条）。"""
    from bll.knowledge.doc_digest import SUMMARY_KIND

    missing = lib.missing
    title = str(getattr(full, "title", "") or "")
    ref = str(getattr(full, "source_ref", "") or "")
    return [p for p in lib.pages
            if p.kind == SUMMARY_KIND and p.db_id in missing and p.db_id != getattr(full, "db_id", None)
            and (p.title == f"{title}（要点）" or (ref and p.source_ref == ref))]


def _resolve_maps(lib: Library, mapped: list) -> None:
    by_id = {p.db_id: p for p in lib.pages}
    missing = lib.missing
    for row in mapped:
        if row.said:
            continue
        page = by_id.get(row.wanted)
        if page is None:
            row.said = f"公司知识里没有编号为 {row.wanted} 的页。"
        elif page.db_id not in missing:
            row.said = f"「{page.title}」已经有原件了。"
        else:
            row.said = contrary_evidence(lib, page, row.sha)
            if not row.said:
                row.page = page
    by_page: dict[int, list] = {}
    by_sha: dict[str, list] = {}
    for row in mapped:
        if row.page is not None:
            by_page.setdefault(row.page.db_id, []).append(row)
            by_sha.setdefault(row.sha, []).append(row)
    for group in by_page.values():
        if len(group) > 1:
            for row in group:
                row.said = f"--map 给「{row.page.title}」指定了好几份文件。"
    for group in by_sha.values():
        if len(group) > 1:
            for row in group:
                row.said = row.said or "这一份 --map 给了好几页。"
    for row in mapped:
        if row.said:
            row.page = None
        elif row.page is not None:
            row.followers = followers_of(lib, row.page)


def plan_files(conn, lib: Library, files, *, maps=(), read_text=None) -> list[Pairing]:
    """按文件补原件的计划（见文件头「按文件补」）：`files` 那几份按认法自动认，`maps` 是人指定的 (页编号, 文件)。
    `read_text(路径)` 给了才跑认法 ④（要读全文）。只读，一个字不写。返回每一份文件一行：先 `files` 的先后、再 `maps` 的。"""
    rows: list[Pairing] = []
    first: dict[str, Pairing] = {}
    for f in files or ():
        row = _read_row(f)
        if not row.said:
            if row.sha in first:
                row.said = f"和「{first[row.sha].name}」是同一份内容。"
            else:
                first[row.sha] = row
        rows.append(row)
    mapped: list[Pairing] = []
    for pid, f in maps or ():
        row = _read_row(f, how=MAP)
        row.wanted = int(pid)
        mapped.append(row)
    claimed_shas = {r.sha for r in mapped if r.sha}
    # `--map` 指定过的那一份文件只在 --map 那一行出现（文件夹里同一份内容的不再自动认一遍）
    rows = [r for r in rows if not (r.sha and r.sha in claimed_shas)]
    _resolve_maps(lib, mapped)
    claimed = {r.page.db_id: r for r in mapped if r.page is not None}

    auto = _prefer_exact(lib, [r for r in rows if not r.said])
    if auto:
        planned = originals.plan_backfill(conn, [r.path for r in auto], owner=lib.owner, read_text=read_text,
                                          shelf=lib.shelf)
        for row, got in zip(auto, planned):
            row.page, row.followers, row.how = got.page, list(got.followers), got.how
            if got.page is None:
                row.said = got.said or "没认出是哪一页。"
    max_mb = originals.settings()["max_mb"]
    for row in auto:
        if row.page is None:
            continue
        winner = claimed.get(row.page.db_id)
        why = (f"「{row.page.title}」用 --map 指定的「{winner.name}」。" if winner is not None
               else contrary_evidence(lib, row.page, row.sha))
        if why:
            row.said, row.page, row.followers = why, None, []
            continue
        row.followers = [p for p in row.followers if p.db_id not in claimed]
    for row in [*auto, *mapped]:
        if row.page is None:
            continue
        if row.size is not None and row.size > max_mb * _MIB:
            row.said = f"认上了「{row.page.title}」，可是原件超过 {max_mb} MB，存不了。"
            row.page, row.followers = None, []
            continue
        src = _source_name(row.page)
        if src and not same_exact_name(src, row.name):
            row.source_name = src
    return rows + mapped


def apply_pairing(conn, row: Pairing, *, client=None, updated_by: str = "") -> tuple[bool, str]:
    """照计划补一份：动手前再读一遍那几页（还缺原件才挂）、再核一遍这份文件没改过；登记（同一份内容已有一行就用那一行，
    `originals.register` 当场上传）、挂上（`originals.attach`：只改 file_id、原件指纹记进分类行）。返回 (成没成, 那一句)；
    挂上了、原件却还没上云的算没成（那一句里说原因，种子在这台机器上，补传时自己传）。"""
    if row.page is None:
        return False, row.said or "没配上。"
    pages = _fresh(conn, [row.page, *row.followers], lambda orig, _lab: orig is None)
    if not any(p.db_id == row.page.db_id for p in pages):
        return False, f"「{row.page.title}」这期间已经有原件了，或者那一页不在了，没有动。"
    try:
        sha = originals.content_sha(row.path)
    except OSError:
        return False, "这份文件现在读不出来，没有动。"
    if sha != row.sha:
        return False, "这份文件和列计划的时候不一样了，没有动。"
    fid, note = originals.register(conn, row.path, name=row.name, sha=sha, client=client)
    if fid is None:
        return False, note or originals.NOT_SAVED_SAID.format(why="没登记上。")
    n, said = originals.attach(conn, pages, fid, sha256=sha, name=row.name, gate=True, updated_by=updated_by)
    if not n:
        return False, said
    return not note, _done(f"已挂上原件（编号 {fid}）：{_ids(pages)}。", note)


# ---------------------------------------------------------------- 重新挂回

@dataclass
class Relink:
    """分类行记着原件指纹 `sha`、却缺原件的那几页：库里还在的那一行原件（`file_id`），或者云上找着的键（`key`）；
    都没有时 `said` 是那一句。"""

    sha: str
    name: str
    pages: list
    file_id: int | None = None
    key: str = ""
    said: str = ""


def kb_keys(cfg, sha: str, name: str = "") -> list[str]:
    """按原件指纹推 kb 分区里那个对象可能的键（`blobs.key_prefix_for` 的 kb 前缀 + `oss.blob_key`）。后缀取上传那一次的文件名：
    种子的名字（`originals.safe_name`）、记着的原名，各试原样 / 小写 / 大写，最后试不带后缀的。"""
    from bll.store import blobs, oss
    from bll.store.customer_overview import KB_ORIGINAL_KIND

    prefix = blobs.key_prefix_for(cfg, {"doc_kind": KB_ORIGINAL_KIND})
    raw = str(name or "")
    exts: list[str] = []
    for cand in ((Path(originals.safe_name(raw)).suffix, Path(raw).suffix) if raw else ()):
        for ext in (cand, cand.lower(), cand.upper()):
            if ext not in exts:
                exts.append(ext)
    if "" not in exts:
        exts.append("")
    return [oss.blob_key(prefix, sha, ext) for ext in exts]


def relink_name(row: Relink) -> str:
    """重新登记那一行用的名字：记着的原名（没有就用那一页的标题），后缀换成云上找着的那个键的后缀——
    `blobs.upload_file` 按这一份文件名的后缀组键，对上了就 HEAD 到同一个对象、不再传第二份。"""
    want = row.key.rsplit("/", 1)[-1][len(row.sha):] if row.key else ""
    base = row.name or (str(getattr(row.pages[0], "title", "") or "") if row.pages else "") or "原件"
    if not want:
        # 云上那个键不带后缀：名字里也不能有一个像后缀的点（标题「GB/T 15763.3-2025 …」就有），
        # 不然种子名的「后缀」组出另一个键、再传一份。点换成全角的，只这一种情形
        return base.replace(".", "．")
    if base.casefold().endswith(want.casefold()):
        return base[: len(base) - len(want)] + want
    return base + want


def plan_relink(conn, lib: Library, client, *, skip=()) -> list[Relink]:
    """重新挂回的计划（见文件头）：只看分类行记着原件指纹、`describe` 却给「未提供」的页，按指纹并成一组。
    云上那一步只 HEAD，一个字不写。两张分类表不在时一组都没有（没有记着的指纹可推）。"""
    from bll.store import oss, stores

    if not getattr(lib.shelf, "ok", False):
        return []
    skip = {int(i) for i in skip or ()}
    groups: dict[str, list] = {}
    names: dict[str, str] = {}
    for p in lib.pages:
        if p.db_id in skip or lib.original(p) is not None:
            continue
        lab = lib.label(p)
        sha = str(getattr(lab, "orig_sha256", "") or "").strip().lower()
        if not sha:
            continue
        groups.setdefault(sha, []).append(p)
        if not names.get(sha):
            names[sha] = str(getattr(lab, "orig_name", "") or "")
    rows: list[Relink] = []
    for sha, pages in groups.items():
        row = Relink(sha=sha, name=names.get(sha, ""), pages=sorted(pages, key=lambda p: p.db_id))
        rows.append(row)
        try:
            kb = stores.find_kb_original(conn, sha)
        except Exception as exc:  # noqa: BLE001
            _rollback(conn)
            row.said = f"读不出这份内容的原件行：{errtext.said(exc).rstrip('。')}。"
            continue
        if kb is not None:
            row.file_id = int(kb["id"])
            continue
        if client is None:
            row.said = f"{oss.status_text().rstrip('。')}。"
            continue
        keys = kb_keys(client.cfg, sha, row.name)
        try:
            row.key = next((k for k in keys if client.object_exists(k)), "")
        except oss.OssUnavailable as exc:
            row.said = f"{errtext.said(exc).rstrip('。')}。"
            continue
        if not row.key:
            row.said = f"云上没有这份原件（按记着的指纹试了 {len(keys)} 个键）。"
    return rows


def apply_relink(conn, row: Relink, *, client=None, updated_by: str = "") -> tuple[bool, str]:
    """照计划挂回一组：动手前再读一遍（还缺原件、分类行还记着这个指纹才挂）。库里还有那一行就直接挂；没有就把云上那个对象取回来、
    核指纹、照常登记一行（`relink_name`）再挂。返回 (成没成, 那一句)；挂上了、原件却还没上云的算没成。"""
    from bll.store import oss

    def keep(orig, lab) -> bool:
        return orig is None and lab is not None and lab.orig_sha256 == row.sha

    pages = _fresh(conn, row.pages, keep)
    if not pages:
        return False, "这几页这期间已经有原件了，或者不在了，没有动。"
    if row.file_id is not None:
        n, said = originals.attach(conn, pages, row.file_id, sha256=row.sha, name=row.name, gate=True,
                                   updated_by=updated_by)
        if not n:
            return False, said
        return True, f"已挂回库里还在的那一行原件（编号 {row.file_id}）：{_ids(pages)}。"
    if not row.key or client is None:
        return False, row.said or "云上没找着这份原件。"
    try:
        data = client.get_object(row.key)
    except oss.OssUnavailable as exc:
        return False, f"云上那一份没取回来：{errtext.said(exc).rstrip('。')}。"
    if hashlib.sha256(data).hexdigest() != row.sha:
        return False, "云上那一份和记着的原件指纹对不上，没有用。"
    name = relink_name(row)
    tmp = Path(tempfile.mkdtemp(prefix="erpf_kb_relink_"))
    try:
        path = tmp / originals.safe_name(name)
        path.write_bytes(data)
        fid, note = originals.register(conn, path, name=name, sha=row.sha, client=client)
    except OSError as exc:
        return False, f"取回来的那一份落不了盘：{errtext.said(exc).rstrip('。')}。"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if fid is None:
        return False, note or originals.NOT_SAVED_SAID.format(why="没登记上。")
    n, said = originals.attach(conn, pages, fid, sha256=row.sha, name=name, gate=True, updated_by=updated_by)
    if not n:
        return False, said
    return not note, _done(f"已从云上取回、重新登记一行原件（编号 {fid}）挂上：{_ids(pages)}。", note)


# ---------------------------------------------------------------- 老原件拷进 kb 分区

@dataclass
class Legacy:
    """挂着业务那一行（`file_id`）的老页；拷不了时 `said` 是那一句。`sha` 是那一行登记时的内容指纹。"""

    file_id: int
    name: str
    sha: str
    size: int | None
    pages: list
    said: str = ""


def plan_legacy(conn, lib: Library, *, skip=()) -> list[Legacy]:
    """老原件拷进 kb 分区的计划：`describe` 认作老原件（挂着业务那一行、核对过了）的页，按那一行并成一组。只读。"""
    from bll.store.customer_overview import hidden_file_said

    skip = {int(i) for i in skip or ()}
    max_mb = originals.settings()["max_mb"]
    groups: dict[int, Legacy] = {}
    for p in lib.pages:
        if p.db_id in skip:
            continue
        orig = lib.original(p)
        if orig is None or not orig.legacy:
            continue
        row = groups.get(orig.file_id)
        if row is None:
            row = Legacy(file_id=orig.file_id, name=orig.name or str(p.title or ""), sha=orig.sha256,
                         size=orig.size, pages=[])
            groups[orig.file_id] = row
            if not orig.visible:
                row.said = f"{hidden_file_said(conn, orig.file_id).rstrip('。')}，没有拷。"
            elif orig.size and orig.size > max_mb * _MIB:
                row.said = f"超过 {max_mb} MB，存不了。"
        row.pages.append(p)
    for row in groups.values():
        row.pages.sort(key=lambda p: p.db_id)
    return list(groups.values())


def apply_legacy(conn, row: Legacy, *, client=None, updated_by: str = "") -> tuple[bool, str]:
    """照计划拷一组：动手前再读一遍（那几页还挂着这一行老原件才动）；`blobs.materialize` 取回业务那一行，内容还是登记时那一份
    才登记一行知识库原件（名字取资源页那一行的名字）、挂上。业务那一行不改挂单、不改类型。返回 (成没成, 那一句)；
    挂上了、原件却还没上云的算没成。"""
    from bll.store import blobs

    if row.said:
        return False, row.said

    def keep(orig, _lab) -> bool:
        return orig is not None and orig.legacy and orig.file_id == row.file_id

    pages = _fresh(conn, row.pages, keep)
    if not pages:
        return False, "这几页这期间已经不挂着那一份了，没有动。"
    try:
        path, said = blobs.materialize(conn, {"id": int(row.file_id)}, client=client)
    except Exception as exc:  # noqa: BLE001 - 取件出错不该把后面几组拖黄
        _LOG.warning("补原件：取件出错：%s: %s", type(exc).__name__, exc)
        path, said = "", "取件的时候出错了。"
    if not path:
        return False, f"业务那一份取不到：{str(said or '').rstrip('。')}。"
    try:
        sha = originals.content_sha(path)
    except OSError:
        return False, "取回来的那一份读不出来，没有拷。"
    if row.sha and sha != row.sha:
        return False, "取回来的那一份和登记时的内容对不上，没有拷。"
    fid, note = originals.register(conn, path, name=row.name, sha=sha, client=client)
    if fid is None:
        return False, note or originals.NOT_SAVED_SAID.format(why="没登记上。")
    n, said = originals.attach(conn, pages, fid, sha256=sha, name=row.name, gate=True, updated_by=updated_by)
    if not n:
        return False, said
    return not note, _done(f"已拷进知识库分区（原件编号 {fid}）：{_ids(pages)}。", note)


# ---------------------------------------------------------------- 补记原件指纹

@dataclass
class Note:
    """挂着知识库原件 `file_id`（内容 `sha`、原名 `name`）、分类行里没记原件指纹的那几页。"""

    file_id: int
    sha: str
    name: str
    pages: list


def plan_note(lib: Library, *, skip=()) -> list[Note]:
    """补记原件指纹的计划：挂着知识库原件（`describe` 核对过、不是老原件）、分类行里没记指纹（或没记原名）的页。
    两张分类表不在时一组都没有（记不进去）。只读。"""
    if not getattr(lib.shelf, "ok", False):
        return []
    skip = {int(i) for i in skip or ()}
    groups: dict[tuple, Note] = {}
    for p in lib.pages:
        if p.db_id in skip:
            continue
        orig = lib.original(p)
        if orig is None or orig.legacy or not orig.sha256:
            continue
        lab = lib.label(p)
        if lab is not None and lab.orig_sha256 == orig.sha256 and (lab.orig_name or not orig.name):
            continue
        key = (orig.file_id, orig.sha256)
        if key not in groups:
            groups[key] = Note(file_id=orig.file_id, sha=orig.sha256, name=orig.name, pages=[])
        groups[key].pages.append(p)
    for row in groups.values():
        row.pages.sort(key=lambda p: p.db_id)
    return list(groups.values())


def apply_note(conn, rows, *, updated_by: str = "") -> tuple[int, int, str]:
    """照计划把原件指纹与原名记进分类行（`classify.note_original`，它不说话）；记完再读一遍分类行数一数记上了几页。
    返回 (记上了几页, 要记几页, 两张分类表读不出时那一句)。"""
    tried: list[tuple[object, str]] = []
    for row in rows or ():
        def keep(orig, lab, row=row) -> bool:
            if orig is None or orig.legacy or orig.sha256 != row.sha:
                return False
            return not (lab is not None and lab.orig_sha256 == row.sha and (lab.orig_name or not row.name))

        pages = _fresh(conn, row.pages, keep)
        if pages:
            classify.note_original(conn, pages, sha256=row.sha, name=row.name, updated_by=updated_by)
            tried += [(p, row.sha) for p in pages]
    shelf = classify.load(conn)
    if not shelf.ok:
        return 0, len(tried), shelf.said
    done = 0
    for page, sha in tried:
        lab = shelf.label_of(page)
        if lab is not None and lab.orig_sha256 == sha:
            done += 1
    return done, len(tried), ""


# ---------------------------------------------------------------- 共用

def _fresh(conn, pages, keep) -> list:
    """这几页**现在**的样子里，`keep(原件, 分类行)` 回真的那几页（按给的先后）。读不出回空（往「不动」那边错）。"""
    ids = [int(p.db_id) for p in pages or () if getattr(p, "db_id", None) is not None]
    if not ids:
        return []
    try:
        now = store.pages_of(conn, ids)
    except Exception as exc:  # noqa: BLE001
        _rollback(conn)
        _LOG.warning("补原件：动手前读不出那几页：%s: %s", type(exc).__name__, exc)
        return []
    shelf = classify.load(conn)
    desc = originals.describe(conn, now, shelf=shelf)
    order = {pid: i for i, pid in enumerate(ids)}
    out = [p for p in now
           if keep(desc.get(str(p.id)), shelf.label_of(p) if getattr(shelf, "ok", False) else None)]
    return sorted(out, key=lambda p: order.get(p.db_id, len(order)))


def _rollback(conn) -> None:
    """出错时先回滚：半截事务不许留在连接上（同一条连接后面几组还要接着用）。"""
    try:
        conn.rollback()
    except Exception:  # noqa: BLE001 - 回滚本身出错（连接已断）就算了
        pass


def _ids(pages) -> str:
    return "、".join(f"编号 {p.db_id}" for p in pages)


def _done(head: str, note: str) -> str:
    """做成的那一句后面接登记那一步的话（「原件还没上云：原因」）；那一步全成了 `note` 是空串。"""
    note = str(note or "").strip()
    return f"{head}{note}" if note else head


__all__ = [
    "CODE", "HOW_ZH", "Legacy", "Library", "MAP", "Note", "PAGE_LIMIT", "Pairing", "Relink", "TITLE",
    "access_refusal", "apply_legacy", "apply_note", "apply_pairing", "apply_relink", "collect_files",
    "company_refusal", "contrary_evidence", "followers_of", "how_zh", "kb_keys", "load_library", "parse_maps",
    "plan_files", "plan_legacy", "plan_note", "plan_relink", "relink_name", "same_exact_name",
]
