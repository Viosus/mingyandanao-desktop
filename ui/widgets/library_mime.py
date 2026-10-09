"""资源页文件列表里拖出去的「库里的文件」（2026-10-07 用户：「资源页里面虽然有文件列表界面，
但是没法把文件直接拖出到任何界面」）。

拖的是**库里登记的那几行**（files.id + 显示名），不是本机路径：
- 真库里绝大多数文件本机没有实体（都在云上），系统级的文件拖放只能递交本机路径——要么起拖那一下
  先同步下载（界面卡住，`card_grid` 原先「不往外拖」就是这个理由），要么递一份按哈希命名的缓存
  （拖到哪儿都是一串 sha256）。所以这里只带一条本应用自己的格式 `LIBRARY_MIME`，收的那一边
  （整理页、核对框、明言AI）认出它，再按 id 在后台取回（`blobs.materialize`，云端为真那一条）。
- **不带 URL、也不带纯文本**：带了 URL，拖回资源页自己就成了「再导入一遍」；带了纯文本，落在任何
  一个输入框上都会插进一串文件名。认不得这个格式的地方就是不收（不亮、不接），不是收下乱用。
  拖到资源管理器 / 微信这类本应用以外的地方因此不起作用——要拿到本机的那份走「用电脑程序打开」。

零业务逻辑，只管装与拆（铁律 9：ui 不碰 bll）。
"""

from __future__ import annotations

import json

from PySide6.QtCore import QByteArray, QMimeData

#: 本应用自己的拖放格式：值是 JSON 数组，每项 {"id": 文件编号, "name": 显示名}
LIBRARY_MIME = "application/x-erpf-library-files"


def library_rows_of(rows) -> list[dict]:
    """把调用方给的文件行收成 [{id, name}]：没有编号的行回不了库，一律不带（不猜）。同一份只留一次。"""
    out: list[dict] = []
    seen: set[int] = set()
    for r in rows or ():
        if not isinstance(r, dict):
            continue
        raw = r.get("id")
        if raw is None or isinstance(raw, bool):
            continue
        try:
            fid = int(raw)
        except (TypeError, ValueError):
            continue
        if fid in seen:
            continue
        seen.add(fid)
        out.append({"id": fid, "name": str(r.get("name") or "")})
    return out


def make_library_mime(rows) -> QMimeData | None:
    """拖出去的 mime。一份带编号的都没有时返回 None（调用方据此不起拖）。"""
    picked = library_rows_of(rows)
    if not picked:
        return None
    mime = QMimeData()
    mime.setData(LIBRARY_MIME, QByteArray(json.dumps(picked, ensure_ascii=False).encode("utf-8")))
    return mime


def carries_library_files(mime) -> bool:
    if mime is None:
        return False
    try:
        return bool(mime.hasFormat(LIBRARY_MIME))
    except (AttributeError, RuntimeError):
        return False


def library_rows(mime) -> list[dict]:
    """从 mime 里拆出 [{id, name}]；拆不出来（不是这个格式、内容坏了）回空列表。"""
    if not carries_library_files(mime):
        return []
    try:
        raw = mime.data(LIBRARY_MIME)
        data = raw.data() if hasattr(raw, "data") else bytes(raw)
        got = json.loads(bytes(data).decode("utf-8"))
    except (AttributeError, TypeError, ValueError, RuntimeError):
        return []
    return library_rows_of(got if isinstance(got, list) else [])
