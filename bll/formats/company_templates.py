"""出单格式：一家公司自己的单据格式，存在哪儿、怎么取（2026-12-03）。

由来：中融玻璃上线计划里写了「中融人员可以在软件里随时更换任一种单据的格式文件，也可以新建一种格式保存使用；新建的格式与
原有格式一样，可以用 AI 规则管理怎么填、怎么写。格式与规则只在中融内部生效。」用户 2026-12-03 拍板一期：先只做 Excel、
交与生效分开（有「维护 AI 规则」能交、有「审核确认」交了当场生效，同绘图标准）、入口 = 设置页「出单格式」一组 + 整理页「其他」
转完能存成本厂格式、网页版电脑版做完再跟。界面上叫「出单格式」——「单据格式」已经是知识库里一种页的类型（认大公司来单长什么样）。

**一份格式 = 规则中心一条程序执行的规则 + 文件桶里按内容存的模板文件**，零 DDL：

- **记录**：类型 `doc_template`（`program_more` 登记，参数校验、正文都在这里），一个格式一条、归公司（owner 空），
  固定 slug `doc-template-<格式键>`。版本、谁交的、待确认、回滚、跟着规则快照走到每台电脑——全是规则中心现成的。
  参数：`{key, base, name, hidden, file:{sha, ext, size, name}, original:{sha, ext, size, name}}`。
- **两种格式**：原有格式（`BUILTIN` 那几个键）能换成本厂的文件、还原成随程序发的（= 关掉这一条）、停用（第二个框不列）；
  本厂新建的键是 `tpl-<8 位>`，带「照哪种单据的规则填」（`base`）。大合同（Word）这一期不能换。
  订货明细（`HIDE_ONLY`）没有模板可换，只能停用 / 启用（2026-12-15 中融把转 Excel 那几种全停）。
- **文件**：模板文件（标记过、带占位的那一份）与原件按内容存进文件桶 `<key_prefix>tpl/<sha 前 2 位>/<sha><后缀>`
  （`oss.TPL_SUBDIR`，留在配置的前缀下——锦绣前程那把 RAM 密钥只许读写 `erpf/blobs/*`）；**不进 `files` 表**
  （不是业务文件，同车间页图 `bll/shop/pages.py`）。交的那台电脑留底 `<data_root>/tpl/files/…`，别的电脑取回来落
  `<data_root>/cache/tpl/<桶名>/…`，按桶分：两家公司在一台电脑上不串。取回来的字节先核 sha256 再落盘。
- **取**：`active()` 只读本机规则快照（转格式那一刻不连库，2026-09-20 口径），按快照文件改动时间记住；`resolve(key)` 交回
  本机那份模板。缓存里没有就从文件桶取一次（不碰数据库）。**换过的格式取不到文件就停下说原因，绝不悄悄退回随程序发的那份**
  （退回去就是把锦绣前程的抬头印到别家的单子上）。

看不到 AI 规则的账号照样用公司格式出单（格式不是给模型看的规矩），只是设置页那一组不摆。纯 bll、零 Qt。
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from bll.store import oss

log = logging.getLogger(__name__)

#: 规则中心里的类型码、「AI 规矩」页签「用在哪」那一类的键与名字（同绘图标准 `bll/dwg/draw/company.py`）
TYPE_CODE = "doc_template"
FILTER_KEY = "doc_tpl"
CATEGORY_ZH = "出单格式"
SLUG_PREFIX = "doc-template-"

#: 原有格式：格式键 → 照哪一种单据（`base`）。名字现取（`builtin_title`），不在这里另抄一份。
#: **订货明细、报价单这一期不能换**（2026-12-03 接线时定的）：订货明细是模型整理成一张表、没有模板可换；报价单一种产品一行、
#: 规格是一串字（「1500×1000」）不是宽高两格、还有 Word 那一份——通用填写器的表体是逐片的，硬套进去就是印错。二期另做适配。
BUILTIN = {"contract": "contract", "contract_flat": "contract", "order": "order",
           "statement": "statement", "statement_plain": "statement", "outsource": "outsource"}
#: 只能停用的原有格式（2026-12-15 中融：「锦绣前程用到的中融都用不到」，转 Excel 那几种全停）：订货明细是模型整理成的一张表、
#: 没有模板可换，设置页那一行只摆「停用 / 启用」（启用 = 关掉这一条，同还原）。老版本读到这个键认不出、整条跳过
#: （`_confirmed` 过 `validate_params`），升级之前那几台照摆、不出错。
HIDE_ONLY = {"detail": "detail"}
#: 不在 `excel_layouts` 里的那一种的名字（同 `planner.OUTSOURCE_NAME`）
_EXTRA_TITLES = {"outsource": "外协单"}
#: 照哪种单据的规则填（新建格式选它）；空串 = 不照哪一种（只带「都适用」的与挂在它自己身上的规则）。
#: 新建的走「填 → 问缺漏 → 落文件」那一条（同合同 / 订单 / 对账单）；外协单是合同那一份派生的另一张，只能换、不能当底子新建
BASES = {"contract": "加工承揽合同", "order": "订单", "statement": "对账单", "": "不照哪一种"}
#: 模板文件能是什么（这一期只做 Excel；原件可以是 xls，标记时转成 xlsx）
TEMPLATE_EXTS = (".xlsx",)
ORIGINAL_EXTS = (".xlsx", ".xls")
#: 名字最多几个字、文件最大多少
NAME_MAX = 30
FILE_MAX_BYTES = 10 * 1024 * 1024

NEW_KEY_RE = re.compile(r"tpl-[0-9a-f]{8}\Z")
_SHA_RE = re.compile(r"[0-9a-f]{64}\Z")

NOT_HERE = "取不回来"
NO_CLOUD = "云存储没有配好，模板只在交它的那台电脑上。"
BAD_BYTES = "取回来的文件对不上"
SAVED_LIVE = "已生效。"
SAVED_PENDING = "已交上，待确认。"
NO_CHANGE = "没有改动。"

_ACTIVE: dict = {}
_FETCH_LOCKS: dict = {}
_FETCH_GUARD = threading.Lock()


# ---------------------------------------------------------------- 键与名字

def is_builtin(key: str) -> bool:
    return str(key or "") in BUILTIN


def is_hide_only(key: str) -> bool:
    return str(key or "") in HIDE_ONLY


def is_shipped(key: str) -> bool:
    """随程序发的那几种（能换的 + 只能停用的）。"""
    return is_builtin(key) or is_hide_only(key)


def shipped_base(key: str) -> str:
    """随程序发的那一种照哪种单据（不是随程序发的回空串）。"""
    key = str(key or "")
    return BUILTIN.get(key) or HIDE_ONLY.get(key) or ""


def is_new_key(key: str) -> bool:
    return bool(NEW_KEY_RE.match(str(key or "")))


def valid_key(key: str) -> bool:
    return is_shipped(key) or is_new_key(key)


def new_key() -> str:
    return "tpl-" + uuid.uuid4().hex[:8]


def slug_of(key: str) -> str:
    return SLUG_PREFIX + str(key or "")


def key_of_slug(slug: str) -> str:
    s = str(slug or "")
    return s[len(SLUG_PREFIX):] if s.startswith(SLUG_PREFIX) else ""


def builtin_title(key: str) -> str:
    """原有格式随程序发的那个名字（第二个框里那一条）。"""
    key = str(key or "")
    if key in _EXTRA_TITLES:
        return _EXTRA_TITLES[key]
    try:
        from bll.formats import excel_layouts

        for row in excel_layouts._BUILTIN_LAYOUTS:  # noqa: SLF001 - 名字只此一份
            if row.get("key") == key:
                return str(row.get("title") or key)
    except Exception:  # noqa: BLE001
        log.exception("出单格式：取原有格式的名字出错")
    return key


def base_of(key: str) -> str:
    """原有格式照哪一种单据；新建格式看它自己那一条的 `base`（取不到回空串）。"""
    key = str(key or "")
    if key in BUILTIN:
        return BUILTIN[key]
    rec = record_for(key)
    return rec.base if rec is not None else ""


# ---------------------------------------------------------------- 一条记录

@dataclass
class FileRef:
    sha: str = ""
    ext: str = ""
    size: int = 0
    name: str = ""

    @classmethod
    def from_dict(cls, d) -> "FileRef | None":
        if not isinstance(d, dict) or not d.get("sha"):
            return None
        try:
            size = int(d.get("size") or 0)
        except (TypeError, ValueError):
            size = 0
        return cls(sha=str(d.get("sha") or "").lower(), ext=str(d.get("ext") or "").lower(), size=size,
                   name=str(d.get("name") or ""))

    def to_dict(self) -> dict:
        return {"sha": self.sha, "ext": self.ext, "size": int(self.size), "name": self.name}


@dataclass
class Record:
    """这家公司一份格式现在生效的那一版。"""

    key: str = ""
    base: str = ""
    name: str = ""
    hidden: bool = False
    file: FileRef | None = None
    original: FileRef | None = None
    ref: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def builtin(self) -> bool:
        return is_builtin(self.key)

    @property
    def replaced(self) -> bool:
        """这一份由公司的模板填（换过的原有格式、本厂新建的）。"""
        return self.file is not None and not self.hidden

    @property
    def title(self) -> str:
        return self.name or (builtin_title(self.key) if is_shipped(self.key) else self.key)


def record_from_params(params: dict, *, ref: str = "") -> Record:
    p = params if isinstance(params, dict) else {}
    key = str(p.get("key") or "")
    base = shipped_base(key) or str(p.get("base") or "")
    return Record(key=key, base=base, name=str(p.get("name") or "").strip(), hidden=bool(p.get("hidden")),
                  file=FileRef.from_dict(p.get("file")), original=FileRef.from_dict(p.get("original")), ref=ref)


def make_params(*, key: str, name: str = "", base: str = "", hidden: bool = False,
                file: FileRef | None = None, original: FileRef | None = None) -> dict:
    params: dict = {"key": str(key), "name": str(name or "").strip(), "hidden": bool(hidden)}
    params["base"] = shipped_base(key) or str(base or "")
    if file is not None:
        params["file"] = file.to_dict()
    if original is not None:
        params["original"] = original.to_dict()
    return params


def _file_problems(d, exts, what: str) -> list[str]:
    ref = FileRef.from_dict(d)
    if ref is None:
        return [f"{what}没有"]
    bad = []
    if not _SHA_RE.match(ref.sha):
        bad.append(f"{what}的内容指纹不对")
    if ref.ext not in exts:
        bad.append(f"{what}只能是 " + " / ".join(exts))
    if ref.size <= 0 or ref.size > FILE_MAX_BYTES:
        bad.append(f"{what}的大小不对（最大 {FILE_MAX_BYTES // (1024 * 1024)} MB）")
    return bad


def validate_params(params: dict) -> list[str]:
    """存进规则之前的校验。空列表 = 合法。"""
    p = params if isinstance(params, dict) else {}
    key = str(p.get("key") or "")
    bad: list[str] = []
    if not valid_key(key):
        bad.append("格式的键不对")
        return bad
    name = str(p.get("name") or "").strip()
    if len(name) > NAME_MAX:
        bad.append(f"名字最多 {NAME_MAX} 个字")
    if is_hide_only(key):
        if str(p.get("base") or HIDE_ONLY[key]) != HIDE_ONLY[key]:
            bad.append("原有格式照哪种单据填改不了")
        if not bool(p.get("hidden")):
            bad.append(f"「{builtin_title(key)}」只能停用")
        if p.get("file") is not None or p.get("original") is not None:
            bad.append(f"「{builtin_title(key)}」换不了文件")
        return bad
    if is_new_key(key):
        if not name:
            bad.append("新建的格式要有名字")
        if str(p.get("base") or "") not in BASES:
            bad.append("照哪种单据的规则填只能是：" + "、".join(BASES.values()))
    elif str(p.get("base") or BUILTIN[key]) != BUILTIN[key]:
        bad.append("原有格式照哪种单据填改不了")
    hidden = bool(p.get("hidden"))
    if p.get("file") is not None:
        bad += _file_problems(p.get("file"), TEMPLATE_EXTS, "模板文件")
    elif not hidden or is_new_key(key):
        bad.append("模板文件没有")
    if p.get("original") is not None:
        bad += _file_problems(p.get("original"), ORIGINAL_EXTS, "原件")
    return bad


def fingerprint(params: dict) -> str:
    text = json.dumps(params if isinstance(params, dict) else {}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def summary(params: dict) -> str:
    """一行摘要（数据）。"""
    rec = record_from_params(params)
    head = rec.title
    if rec.hidden:
        return f"{head}：停用"
    base = BASES.get(rec.base, rec.base)
    tail = f"，模板 {rec.file.name}" if rec.file is not None and rec.file.name else ""
    return f"{head}：照{base}填{tail}"


def render(params: dict) -> tuple[str, str]:
    """按参数写出（标题, 正文）。正文带内容指纹：参数改了一格，这一版的正文就不一样。"""
    rec = record_from_params(params)
    return f"{CATEGORY_ZH}：{rec.title}", f"{summary(params)}。内容指纹 {fingerprint(params)}。"


def is_template_rule(page) -> bool:
    """这一条是不是「出单格式」（程序执行的规则、类型 `doc_template`）。"""
    extra = getattr(page, "extra", None) or {}
    return (str(getattr(page, "kind", "") or "") == "rule" and str(extra.get("enforce") or "") == "program"
            and str(extra.get("type_code") or "") == TYPE_CODE)


# ---------------------------------------------------------------- 取：只读本机快照

def _confirmed(pages) -> dict:
    out: dict = {}
    for page in pages or []:
        if not is_template_rule(page) or getattr(page, "status", "") != "confirmed":
            continue
        if str(getattr(page, "owner", "") or ""):
            continue
        params = (page.extra or {}).get("params")
        if not isinstance(params, dict) or validate_params(params):
            continue
        rec = record_from_params(params, ref=str(getattr(page, "id", "") or ""))
        if key_of_slug(getattr(page, "slug", "")) not in ("", rec.key):
            continue
        out[rec.key] = rec
    return out


def active(*, pages=None) -> dict:
    """这家公司现在生效的格式 {格式键: Record}。读本机的规则快照，不连库，永不抛；没有就是空字典。"""
    if pages is not None:
        return _confirmed(pages)
    try:
        from bll.knowledge import snapshot

        target = snapshot.path()
        if target is None or not target.is_file():
            return {}
        st = target.stat()
        key = (str(target), st.st_mtime_ns, st.st_size)
        if _ACTIVE.get("key") != key:
            got, _taken = snapshot.read()
            _ACTIVE.update(key=key, recs=_confirmed(got))
        return dict(_ACTIVE.get("recs") or {})
    except Exception:  # noqa: BLE001 - 取不到就当没有
        log.exception("出单格式：读本机快照出错")
        return {}


def forget() -> None:
    """丢掉记住的那一份（交完一版、刷完快照之后）。"""
    _ACTIVE.clear()


def record_for(key: str) -> Record | None:
    return active().get(str(key or ""))


def replaced(key: str) -> bool:
    """这个格式由公司的模板填（换过的原有格式、本厂新建的）。"""
    rec = record_for(key)
    return rec is not None and rec.replaced


def hidden_keys() -> set:
    return {k for k, rec in active().items() if rec.hidden}


def new_formats() -> list:
    """本厂新建、没停用的格式（第二个框里接在原有格式后面），按名字排。"""
    recs = [rec for rec in active().values() if is_new_key(rec.key) and not rec.hidden and rec.file is not None]
    return sorted(recs, key=lambda r: (r.title, r.key))


def display_name(key: str) -> str:
    """格式的名字：本厂起的名字 → 随程序发的名字 → 键本身。"""
    rec = record_for(key)
    if rec is not None and rec.name:
        return rec.name
    return builtin_title(key) if is_shipped(key) else str(key or "")


# ---------------------------------------------------------------- 文件：交的那台电脑留底、文件桶、缓存

def _cfg() -> "oss.OssConfig":
    from bll.config import load_oss_config

    return oss.OssConfig.from_dict(load_oss_config() or {})


def valid_sha(sha) -> bool:
    return bool(_SHA_RE.match(str(sha or "")))


def _ext(ext: str) -> str:
    e = str(ext or "").lower()
    return e if e.startswith(".") else (("." + e) if e else "")


def object_key(sha: str, ext: str, cfg: "oss.OssConfig | None" = None) -> str:
    cfg = cfg or _cfg()
    return oss.blob_key(str(cfg.key_prefix or "") + oss.TPL_SUBDIR, sha, _ext(ext))


def local_dir() -> Path:
    """交这一份的电脑留的底（单机没配云存储时只有这里）。"""
    from bll.config import data_path

    return data_path("tpl", "files")


def cache_dir(cfg: "oss.OssConfig | None" = None) -> Path:
    """从文件桶取回来的缓存（按桶分开：换一家公司登录不会读到另一家的模板）。"""
    from bll.config import data_path

    cfg = cfg or _cfg()
    bucket = re.sub(r"[^A-Za-z0-9._-]", "_", str(cfg.bucket or "")) or "_unconfigured"
    return data_path("cache", "tpl", bucket)


def _file_in(root: Path, sha: str, ext: str) -> Path:
    return root / sha[:2] / f"{sha}{_ext(ext)}"


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def keep_local(data: bytes, ext: str, *, name: str = "") -> FileRef:
    """把一份文件留在本机（交的那台电脑），交回它的 FileRef。已经有了就不再写。"""
    sha = hashlib.sha256(data).hexdigest()
    path = _file_in(local_dir(), sha, ext)
    if not path.is_file():
        _write(path, data)
    return FileRef(sha=sha, ext=_ext(ext), size=len(data), name=str(name or ""))


def local_path(sha: str, ext: str, cfg: "oss.OssConfig | None" = None) -> Path | None:
    """这份文件在本机哪儿（留的底或缓存）；都没有回 None。`cfg`：看哪一个桶的缓存（缺省 = 现在配的那个桶）。"""
    if not valid_sha(sha):
        return None
    for root in (local_dir(), cache_dir(cfg)):
        path = _file_in(root, sha, ext)
        if path.is_file():
            return path
    return None


def put(ref: FileRef, *, client=None) -> tuple:
    """把本机留底的那份传进文件桶。桶里已经有了就不传。交回 (传上去了没有, 那一句)。

    没配云存储：(False, NO_CLOUD)——不算错，单机的厂照样在这台电脑上用。"""
    if client is None:
        client = oss.load_client()
    path = local_path(ref.sha, ref.ext, client.cfg if client is not None else None)
    if path is None:
        return False, NOT_HERE
    if client is None:
        return False, NO_CLOUD
    key = object_key(ref.sha, ref.ext, client.cfg)
    try:
        if client.object_exists(key):
            return True, ""
        client.put_object(key, path.read_bytes())
    except OSError as exc:
        from bll.errtext import said

        return False, said(exc)
    return True, ""


def _lock_for(sha: str) -> threading.Lock:
    with _FETCH_GUARD:
        lock = _FETCH_LOCKS.get(sha)
        if lock is None:
            lock = _FETCH_LOCKS[sha] = threading.Lock()
        return lock


def fetch(ref: FileRef, *, client=None) -> tuple:
    """拿到这份文件在本机的路径：本机有就用本机的，没有从文件桶取回来（核过 sha256 才落缓存）。交回 (路径 | None, 那一句)。"""
    if ref is None or not valid_sha(ref.sha):
        return None, NOT_HERE
    path = local_path(ref.sha, ref.ext, client.cfg if client is not None else None)
    if path is not None:
        return path, ""
    with _lock_for(ref.sha):
        if client is None:
            client = oss.load_client()
        path = local_path(ref.sha, ref.ext, client.cfg if client is not None else None)
        if path is not None:
            return path, ""
        if client is None:
            return None, NO_CLOUD
        try:
            data = client.get_object(object_key(ref.sha, ref.ext, client.cfg))
        except OSError as exc:
            log.warning("出单格式：模板 %s 取不回来：%s", ref.sha[:12], exc)
            from bll.errtext import said

            return None, said(exc)
        if hashlib.sha256(data).hexdigest() != ref.sha:
            return None, BAD_BYTES
        path = _file_in(cache_dir(client.cfg), ref.sha, ref.ext)
        try:
            _write(path, data)
        except OSError as exc:
            log.warning("出单格式：模板 %s 落不了缓存：%s", ref.sha[:12], exc)
            from bll.errtext import said

            return None, said(exc)
        return path, ""


@dataclass
class Resolved:
    """`resolve` 的结果：`path` 是本机那份模板；`record` 是这一份的记录（没换过就是 None）；`said` 是取不到的原因。"""

    path: Path | None = None
    record: Record | None = None
    said: str = ""

    @property
    def company(self) -> bool:
        return self.record is not None and self.record.replaced


def resolve(key: str, *, client=None, fetch_missing: bool = True) -> Resolved:
    """这个格式由谁填、本机那份模板在哪儿。没换过 / 停用 → `Resolved(record=…或 None)`，`path` 是 None（调用方照原样用随程序发的）；
    换过的取不到文件 → `said` 写着原因，调用方必须停下、不许退回随程序发的那份。
    `fetch_missing=False`：只看本机有没有、不去文件桶取（界面线程上列选项用；没有时 `path` 是 None、`said` 空）。"""
    rec = record_for(key)
    if rec is None or not rec.replaced:
        return Resolved(record=rec)
    if not fetch_missing:
        return Resolved(path=_cached(rec.file), record=rec)
    path, why = fetch(rec.file, client=client)
    if path is None:
        return Resolved(record=rec, said=f"本厂的「{rec.title}」格式文件{NOT_HERE}：{why}" if why != NOT_HERE
                        else f"本厂的「{rec.title}」格式文件{NOT_HERE}。")
    return Resolved(path=path, record=rec)


def _cached(ref: FileRef):
    """本机已经有的那一份（交的那台电脑留底、或取回来的缓存）；没有回 None。不连网。"""
    try:
        path = local_path(ref.sha, ref.ext)
        return path if path is not None and path.is_file() else None
    except Exception:  # noqa: BLE001
        return None


def prefetch(*, client=None) -> tuple:
    """把生效的那几份模板先取回本机（登录后、启动时、交完一版之后在后台调）。交回 (取到几份, 没取到的几句)。永不抛。"""
    got, bad = 0, []
    try:
        for rec in active().values():
            if rec.file is None:
                continue
            path, why = fetch(rec.file, client=client)
            if path is None:
                bad.append(f"「{rec.title}」：{why}")
            else:
                got += 1
    except Exception as exc:  # noqa: BLE001
        log.exception("出单格式：预取模板出错")
        bad.append(str(exc))
    return got, bad


# ---------------------------------------------------------------- 交一版、看状态（要连库）

@dataclass
class Row:
    """设置页那一张表的一行（一份格式）。`live` / `pending` 是那一版的参数（没有就是 None）。"""

    key: str = ""
    rule_ref: str = ""
    live: dict | None = None
    live_by: str = ""
    live_at: str = ""
    pending: dict | None = None
    pending_ref: str = ""
    pending_by: str = ""
    pending_at: str = ""
    closed: bool = False

    @property
    def builtin(self) -> bool:
        return is_builtin(self.key)

    @property
    def shipped(self) -> bool:
        """随程序发的那几种（含只能停用的订货明细）。"""
        return is_shipped(self.key)

    @property
    def record(self) -> Record | None:
        return record_from_params(self.live, ref=self.rule_ref) if self.live is not None and not self.closed else None

    @property
    def title(self) -> str:
        # 关掉了（还原成随程序发的）的那一版不算：名字回到随程序发的那一个
        for params in (self.live if not self.closed else None, self.pending):
            if params and str(params.get("name") or "").strip():
                return str(params.get("name")).strip()
        return builtin_title(self.key) if self.shipped else self.key


@dataclass
class State:
    rows: list = field(default_factory=list)
    trouble: str = ""

    def row(self, key: str) -> Row | None:
        for r in self.rows:
            if r.key == key:
                return r
        return None


def state(conn) -> State:
    """公司库里这家公司的每一份格式现在什么样（原有格式一份不少，本厂新建的接在后面）。读不了时 `trouble` 是原因。"""
    out = State()
    try:
        from bll.rules import store

        rules = [r for r in store.load_rules(conn, owners=[""]) if r.slug.startswith(SLUG_PREFIX)]
    except Exception as exc:  # noqa: BLE001
        from bll.errtext import said

        out.trouble = said(exc)
        rules = []
    by_key: dict = {}
    for rule in rules:
        key = key_of_slug(rule.slug)
        if not valid_key(key):
            continue
        row = Row(key=key, rule_ref=rule.ref, closed=bool(rule.closed))
        if rule.live is not None:
            row.live = dict(rule.live.params or {})
            row.live_by = rule.live.decided_by or rule.live.created_by
            row.live_at = rule.live.decided_at or rule.live.created_at
        if rule.pending is not None:
            row.pending = dict(rule.pending.params or {})
            row.pending_ref = f"ver:{rule.pending.id}"
            row.pending_by, row.pending_at = rule.pending.created_by, rule.pending.created_at
        by_key[key] = row
    for key in (*BUILTIN, *HIDE_ONLY):
        out.rows.append(by_key.pop(key, None) or Row(key=key))
    out.rows += sorted(by_key.values(), key=lambda r: (r.title, r.key))
    return out


def _page(params: dict, by: str):
    from bll.knowledge.model import Page

    title, body = render(params)
    return Page(slug=slug_of(params.get("key")), title=title, body=body, kind="rule", feature="format", layout="any",
                stage="global", priority=2, owner="", status="pending", source="db", updated_by=by,
                extra={"enforce": "program", "type_code": TYPE_CODE, "params": dict(params)})


def _after_write(conn) -> None:
    try:
        from bll.knowledge.sources import refresh_snapshot

        refresh_snapshot(conn)
    except Exception:  # noqa: BLE001 - 快照没刷成：下一次刷快照时自然带上
        log.exception("出单格式：交完刷快照出错")
    forget()


def save(conn, params: dict, *, note: str = "") -> tuple:
    """交一版。有「审核确认」的人交了当场生效，没有的停在待确认。返回 (成没成, 那一句)。

    `note`：来历，记在提议人后面。和现在生效的那一份一字不差就不交。"""
    title = record_from_params(params).title
    bad = validate_params(params)
    if bad:
        return False, f"「{title}」没存：" + "；".join(bad) + "。"
    from bll.auth import caps
    from bll.knowledge.sources import current_proposer_label
    from bll.rules import store

    who = current_proposer_label()
    by = f"{who}：{note}" if note else who
    try:
        rule = store.find_slot(conn, "", slug_of(params.get("key")))
    except Exception as exc:  # noqa: BLE001
        from bll.errtext import said

        return False, f"「{title}」没存：{said(exc)}"
    if (rule is not None and rule.live is not None and not rule.closed and rule.pending is None
            and fingerprint(rule.live.params) == fingerprint(params)):
        return True, f"「{title}」{NO_CHANGE}"
    ok, said_, ref = store.propose(conn, _page(params, by), base=rule.ref if rule is not None else None, updated_by=by)
    if not ok:
        return False, said_
    live = False
    if caps.has(caps.KB_REVIEW):
        live, said2 = store.confirm_now(conn, ref, updated_by=by)
        if not live:
            said_ = said2 or said_
    _after_write(conn)
    if live:
        return True, f"「{title}」{SAVED_LIVE}"
    return True, f"「{title}」{SAVED_PENDING}" if not caps.has(caps.KB_REVIEW) else said_


def restore(conn, key: str) -> str:
    """原有格式还原成随程序发的、本厂新建的停掉不用：关掉这一条（要「维护 AI 规则」；历史留着，能重新打开）。"""
    from bll.knowledge.sources import current_proposer_label
    from bll.rules import store

    try:
        rule = store.find_slot(conn, "", slug_of(key))
    except Exception as exc:  # noqa: BLE001
        from bll.errtext import said

        return said(exc)
    if rule is None:
        return f"「{display_name(key)}」本来就是随程序发的。"
    said_ = store.close(conn, [rule.ref], updated_by=current_proposer_label())
    _after_write(conn)
    return said_


def history(conn, key: str) -> list:
    """这一份格式的每一版（设置页「历史版本」）。读不出回空列表。"""
    from bll.rules import store

    try:
        rule = store.find_slot(conn, "", slug_of(key))
        return store.versions_of(conn, rule.id) if rule is not None else []
    except Exception:  # noqa: BLE001
        log.exception("出单格式：读历史版本出错")
        return []


def rollback(conn, key: str, version_id: int) -> tuple:
    """回到某一版（要「审核确认」）。"""
    from bll.knowledge.sources import current_proposer_label
    from bll.rules import store

    try:
        rule = store.find_slot(conn, "", slug_of(key))
    except Exception as exc:  # noqa: BLE001
        from bll.errtext import said

        return False, said(exc)
    if rule is None:
        return False, f"「{display_name(key)}」没有历史版本。"
    ok, said_ = store.rollback(conn, rule.ref, int(version_id), updated_by=current_proposer_label())
    _after_write(conn)
    return ok, said_


def submit(conn, *, key: str, name: str, base: str, marked: bytes, original: bytes = b"",
           original_name: str = "", note: str = "") -> tuple:
    """标记窗「保存」那一下：模板与原件留在本机、传进文件桶、交一版记录。返回 (成没成, 那一句)。"""
    title = str(name or "").strip() or display_name(key)
    file = keep_local(marked, ".xlsx", name=f"{title}.xlsx")
    orig = None
    if original:
        ext = Path(str(original_name or "")).suffix.lower()
        orig = keep_local(original, ext if ext in ORIGINAL_EXTS else ".xlsx", name=str(original_name or ""))
    bad = upload(file, orig)
    params = make_params(key=key, name=name, base=base, file=file, original=orig)
    ok, said = save(conn, params, note=note)
    if ok and bad:
        said = f"{said} {'；'.join(bad)}"
    return ok, said


def set_hidden(conn, key: str, hidden: bool, *, current: dict | None = None) -> tuple:
    """停用 / 启用一份格式。`current`：这一份现在生效的那一版参数（没有 = 原有格式还没换过）。"""
    params = dict(current or {"key": key})
    params["hidden"] = bool(hidden)
    if not hidden and is_shipped(key) and not params.get("file"):
        return restore_said(conn, key)
    return save(conn, params, note="停用" if hidden else "启用")


def file_of(row: "Row") -> FileRef | None:
    """这一行眼前那一份模板（等审的那一版优先，没有就是生效的那一版）。"""
    for params in (row.pending, row.live if not row.closed else None):
        if params and params.get("file"):
            return FileRef.from_dict(params.get("file"))
    return None


def original_of(row: "Row") -> FileRef | None:
    for params in (row.pending, row.live if not row.closed else None):
        if params and params.get("original"):
            return FileRef.from_dict(params.get("original"))
    return None


def row_actions(row: "Row") -> set:
    """设置页那一行能做哪几样（界面照它亮灭键，不另判）：replace 换成本厂的文件（原有格式）、edit 改标记、disable 停用、
    enable 启用、restore 还原成随程序发的（原有格式换过或停用过）、history 历史版本、save_as 另存为。"""
    out = set()
    rec = row.record
    hidden = bool(rec is not None and rec.hidden)
    if is_hide_only(row.key):
        # 只能停用的（订货明细）：停用 / 启用（启用 = 关掉这一条），没有文件可换、可改
        out.add("enable" if hidden else "disable")
        if row.rule_ref:
            out.add("history")
        return out
    has_file = file_of(row) is not None
    if row.builtin:
        out.add("replace")
        if rec is not None:
            out.add("restore")
    if has_file:
        out |= {"edit", "save_as"}
    out.add("enable" if hidden else "disable")
    if not row.builtin and rec is None and not has_file:
        out.discard("disable")
    if row.rule_ref:
        out.add("history")
    return out


def restore_said(conn, key: str) -> tuple:
    said = restore(conn, key)
    return ("已关掉" in said or "本来就是" in said), said


def upload(*refs: FileRef) -> list:
    """把本机留底的几份文件传进文件桶；交回没传上的几句（空列表 = 都传上了或没配云存储但本机有）。"""
    bad = []
    for ref in refs:
        if ref is None:
            continue
        ok, why = put(ref)
        if not ok and why != NO_CLOUD:
            bad.append(f"「{ref.name or ref.sha[:8]}」没传上：{why}")
    return bad
