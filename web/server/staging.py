"""浏览器交上来的文件先落在这个人自己的暂存目录里（2026-10-26 网页版第 2 期）。

电脑版是「从电脑上选 / 拖进来 / 粘贴」拿到一条本机路径，再交给 bll（`importer.import_paths`、`import_file`、
`excel.session` 这几处吃的都是路径）。网页上那条路径不在服务器上，所以分两步：

1. `POST api/uploads?name=…`：请求体就是那份文件，流式落进 `<data_root>/web/users/<人>/staged/<号>/<原名>`，
   回一个号（`token`）。**名字照原名**（只换掉路径分隔符与几个不安全的字）——导入按文件名认单据类型、
   登记档案的文件名也是它；粘贴的图片照电脑版起名「粘贴的图片_<北京时间>.png」（`bll/widgets/pasted`）。
2. 真干活的接口收几个号，`take` 换回服务器上的路径（只认这个人自己的号、号的样子不对一律拒）。

暂存目录里的东西什么时候删：
- 用完了、而且那一行已经上了云（`files.oss_key` 有值）的，导入接口自己删（`drop_if_on_cloud`）——云端为真；
- **没上成云的留着**：那一行的 `src_path` 就指着它，`blobs.materialize` 以后会拿它补传（同电脑版「上云失败不拦入库」）；
  用过的目录里放一个 `.used` 记号，扫的时候不碰；
- 交上来却一直没人用的，过 `uploads.keep_hours` 小时扫掉（每次收文件时顺手扫这个人的，进程启动扫一遍全部）。
"""

from __future__ import annotations

import re
import secrets
import shutil
import time
from pathlib import Path
from typing import Iterable

from fastapi import HTTPException, Request

#: 号的样子（24 位小写十六进制）
TOKEN_RE = re.compile(r"^[0-9a-f]{24}$")
#: 用过的记号
USED_MARK = ".used"
#: 文件名里换成 _ 的字（路径分隔符、Windows 不认的几个、控制字符）
_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f\x7f]')
#: 文件名最多多长（不算后缀）
_STEM_MAX = 120

NO_FILE = "那份文件已经不在服务器上了，再放一次。"
TOO_LARGE = "这份文件超过 {mb} MB，没有收下。"
EMPTY = "这份文件是空的，没有收下。"


def safe_name(name: str) -> str:
    """原名去掉路径与不安全的字；空了叫「未命名」。后缀照留（导入按内容判档，后缀只是参考）。"""
    raw = str(name or "").replace("\\", "/").split("/")[-1]
    raw = _BAD.sub("_", raw).strip().lstrip(".")
    if not raw:
        return "未命名"
    stem, dot, ext = raw.rpartition(".")
    if not dot:
        stem, ext = raw, ""
    stem = stem[:_STEM_MAX] or "未命名"
    ext = ext[:16]
    return f"{stem}.{ext}" if ext else stem


def root_for(user) -> Path:
    from bll.context import user_dir

    return user_dir("staged", ctx=user.ctx)


def _token_dir(user, token: str) -> Path:
    if not TOKEN_RE.match(str(token or "")):
        raise HTTPException(status_code=400, detail=NO_FILE)
    return root_for(user) / token


def sweep(folder: Path, keep_s: float) -> int:
    """扫掉 `folder` 底下没用过、放了超过 `keep_s` 秒的号目录。回扫掉几个。"""
    removed = 0
    cutoff = time.time() - float(keep_s)
    try:
        entries = list(Path(folder).iterdir())
    except OSError:
        return 0
    for d in entries:
        if not d.is_dir() or not TOKEN_RE.match(d.name) or (d / USED_MARK).exists():
            continue
        try:
            if d.stat().st_mtime >= cutoff:
                continue
        except OSError:
            continue
        shutil.rmtree(d, ignore_errors=True)
        removed += 1
    return removed


def sweep_all(keep_s: float) -> int:
    """进程启动时扫一遍所有人的暂存目录。"""
    from bll.config import data_path
    from bll.context import USERS_DIR

    total = 0
    users = Path(data_path(*USERS_DIR))
    try:
        people = list(users.iterdir())
    except OSError:
        return 0
    for person in people:
        if person.is_dir():
            total += sweep(person / "staged", keep_s)
    return total


async def receive(request: Request, user, *, name: str = "", pasted: bool = False,
                  max_bytes: int, keep_s: float) -> dict:
    """把请求体流式落进一个新号目录。回 {token, name, size}。超限 / 空文件不收、目录删掉。"""
    from starlette.concurrency import run_in_threadpool

    from bll.widgets import pasted as pasted_names

    root = root_for(user)
    await run_in_threadpool(root.mkdir, parents=True, exist_ok=True)
    await run_in_threadpool(sweep, root, keep_s)
    token = secrets.token_hex(12)
    folder = root / token
    await run_in_threadpool(folder.mkdir)
    if pasted:
        target = pasted_names.free_name(folder, pasted_names.pasted_base(), Path(safe_name(name)).suffix or ".png")
    else:
        target = folder / safe_name(name)
    total = 0
    try:
        with open(target, "wb") as fh:
            async for chunk in request.stream():
                total += len(chunk)
                if total > max_bytes:
                    break
                fh.write(chunk)
        if total > max_bytes:
            raise HTTPException(status_code=400, detail=TOO_LARGE.format(mb=max_bytes // (1024 * 1024)))
        if total == 0:
            raise HTTPException(status_code=400, detail=EMPTY)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return {"token": token, "name": target.name, "size": total}


def take(user, tokens: Iterable[str]) -> list[Path]:
    """几个号换回服务器上的路径（按给的先后）。哪一个不在了就整批拒（少一份而没人发现是最凶的那种）。"""
    out: list[Path] = []
    for token in tokens or []:
        folder = _token_dir(user, token)
        files = [p for p in folder.iterdir() if p.is_file() and p.name != USED_MARK] if folder.is_dir() else []
        if len(files) != 1:
            raise HTTPException(status_code=400, detail=NO_FILE)
        out.append(files[0])
    if not out:
        raise HTTPException(status_code=400, detail=NO_FILE)
    return out


def adopt(user, path: Path, name: str = "") -> str:
    """服务器上已经有的一份文件（整理页转出来的产物）挂进这个人的暂存，回一个号：预览、下载、拖进核对框都按这个号走
    （同浏览器交上来的那些）。挂硬链接，挂不上才复制；名字照原名。和交上来的一样过 `uploads.keep_hours` 没人用就扫掉
    ——产物本身照旧在导出目录里（下载走整理页自己的接口，不靠这一份）。"""
    import os

    root = root_for(user)
    root.mkdir(parents=True, exist_ok=True)
    token = secrets.token_hex(12)
    folder = root / token
    folder.mkdir()
    target = folder / safe_name(name or Path(path).name)
    try:
        os.link(path, target)
    except OSError:
        shutil.copy2(path, target)
    return token


def rename(user, token: str, name: str) -> None:
    """挂在这个号上的那一份换个名字（整理页给转出来的文件改了名：下载、拖走时带的是新名字）。换不了就算了——
    名字只管下载时叫什么，号与内容都不变。"""
    folder = _token_dir(user, token)
    files = [p for p in folder.iterdir() if p.is_file() and p.name != USED_MARK] if folder.is_dir() else []
    if len(files) != 1:
        return
    target = folder / safe_name(name)
    if target.name == files[0].name:
        return
    try:
        files[0].rename(target)
    except OSError:
        pass


def mark_used(path: Path) -> None:
    """这一份进了库：扫的时候别碰它（没上成云时它是唯一的那一份）。"""
    try:
        (Path(path).parent / USED_MARK).touch()
    except OSError:
        pass


def drop(user, token: str) -> None:
    """人在框里拿掉了一份还没用的：删掉那个号目录（用过的不删）。"""
    folder = _token_dir(user, token)
    if folder.is_dir() and not (folder / USED_MARK).exists():
        shutil.rmtree(folder, ignore_errors=True)


def drop_if_on_cloud(conn, path: Path, file_id) -> bool:
    """这份已经登记成 `file_id` 且那一行上了云：删掉暂存的这一份（云端为真）。没上云的留着、打用过的记号。"""
    try:
        fid = int(file_id)
    except (TypeError, ValueError):
        mark_used(path)
        return False
    row = conn.execute("SELECT oss_key FROM files WHERE id = ?", (fid,)).fetchone()
    key = ""
    if row is not None:
        key = str((row["oss_key"] if hasattr(row, "keys") else row[0]) or "").strip()
    if not key:
        mark_used(path)
        return False
    shutil.rmtree(Path(path).parent, ignore_errors=True)
    return True


def expand_members(user, path: Path, name: str = "") -> tuple[list[tuple[str, Path, str]], str, bool]:
    """一份交上来的文件是压缩包时换成里面的一份份（2026-11-18 整理页那一份挪过来，2026-11-24 核对页也用，同电脑版
    `from_files.expand_paths`）：每一份挂一个暂存号（`adopt`）。回 ([(号, 服务器上的路径, 名字)…], 那一句, 解没解开)。
    不是压缩包、解不开的回 ([], 原因那一句, False)，调用方照原样留着它；包里套得比 `max_depth` 还深的那几个不挂（那一句里说了）。"""
    from bll import archive

    if not archive.kind_of(path):
        return [], "", False
    exp = archive.expand_paths([str(path)], names={str(path): name or Path(path).name})
    if not exp.unpacked:
        return [], exp.said, False
    out: list[tuple[str, Path, str]] = []
    for f in exp.files:
        if f in exp.failed or archive.kind_of(f):
            continue
        member = Path(f).name
        token = adopt(user, Path(f), member)
        out.append((token, take(user, [token])[0], member))
    return out, exp.said, True


def expand_archives(user, entries) -> dict:
    """核对页放进框的几份（已经交进暂存，`entries` 是有 `token` / `name` 两格的对象）：压缩包换成里面的一份份、各挂一个号，
    原来那个号删掉；不是压缩包、解不开的照原样留着。回 {"keep": [{token, name}…], "note": 那一句}。
    框里摆的就是这一份份——每一份有自己的号，跑核对时它们的路径都在名单里，报告里换得回原名（服务器上的缓存目录不上屏）。"""
    keep: list[dict] = []
    saids: list[str] = []
    for e in list(entries or []):
        token = str(getattr(e, "token", "") or (e.get("token") if isinstance(e, dict) else "") or "")
        shown = str(getattr(e, "name", "") or (e.get("name") if isinstance(e, dict) else "") or "")
        path = take(user, [token])[0]
        members, said, opened = expand_members(user, path, shown or path.name)
        if said:
            saids.append(said)
        if not opened:
            keep.append({"token": token, "name": shown or path.name})
            continue
        keep.extend({"token": t, "name": n} for t, _p, n in members)
        drop(user, token)
    return {"keep": keep, "note": "　".join(saids)}


def keep_folder(user, folder: str, entries) -> dict:
    """浏览器交上来的一个文件夹（每一份已经交进暂存、带着它在文件夹里的相对路径 `rel`）：哪几份算单据照电脑版拖文件夹进框
    那一套口径挑（`check_drop_box.add_paths` → `from_files.expand_paths` 的网页版 `scanner.scan_uploaded`：跳过临时文件与认不出格式的、
    单次上限在 config/sources.yaml），不收的当场从暂存里删掉。回收下的那几个号与那一句（`from_files.folder_note`）。
    `entries` 是有 `token` / `rel` 两格的对象。核对页「整个文件夹都放进来…」、整理页与报价页拖进来的文件夹都走这一份（2026-11-05）。"""
    from bll.check.from_files import folder_note
    from bll.sources.scanner import scan_uploaded

    entries = list(entries or [])
    paths = take(user, [e.token for e in entries]) if entries else []
    by_path = {str(p): e for p, e in zip(paths, entries)}
    result = scan_uploaded([(e.rel or p.name, p) for p, e in zip(paths, entries)], root_name=folder)
    kept = {it.path for it in result.items}
    for p, e in zip(paths, entries):
        if str(p) not in kept:
            drop(user, e.token)
    keep = [{"token": by_path[it.path].token, "name": Path(it.path).name} for it in result.items if it.path in by_path]
    return {"keep": keep, "note": folder_note(folder, len(keep), result.truncated)}
