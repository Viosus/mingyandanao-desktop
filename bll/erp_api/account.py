"""员工自己的 ERP 账号：口令用 Windows DPAPI 加密，存在本人电脑上（2026-11-17）。

用户拍板「每人用自己的」：程序录进 ERP 的单，制单人就是这个人自己；ERP 按他自己的权限放行。

存在哪
------
`<data_root>/erp_web/<我们的登录账号>/erp_account.dat`——和侧栏「ERP」那份 Edge 档案同一个目录（`bll/erp_web.profile_dir`），
张三退出、李四登录，读到的是李四自己那一份。内容是 JSON：ERP 账号原样、口令是 DPAPI 加过密的 base64、记着是哪个 ERP 主机
（本厂资料里的 ERP 地址换了主机，这一份就不认，不拿 A 厂的账号去登 B 厂）。

DPAPI（`CryptProtectData`，当前 Windows 用户的密钥）：同一台电脑别的 Windows 账号、拷到别的电脑上都解不开；
不是 Windows（网页版服务端在 Linux 上）一律说存不了。口令**不进日志、不进异常、不回给界面**（`saved()` 只交账号名）。
"""

from __future__ import annotations

import base64
import json
import os

FILE_NAME = "erp_account.dat"
#: 加进 DPAPI 的附加熵：别的程序用 DPAPI 存的东西解不出这一份，这一份也冒充不了别的
_ENTROPY = b"mingyan-brain-erp-account-v1"
_FLAG_UI_FORBIDDEN = 0x01

NOT_WINDOWS = "这台电脑存不了 ERP 口令（不是 Windows）。"
UNREADABLE = "存着的 ERP 口令解不开（多半是换了 Windows 账号或换了电脑），要重新填一次。"


def _blob_api():
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    return ctypes, Blob, crypt32, kernel32


def _call(raw: bytes, protect: bool) -> bytes:
    if os.name != "nt":
        raise OSError(NOT_WINDOWS)
    ctypes, Blob, crypt32, kernel32 = _blob_api()
    in_buf = ctypes.create_string_buffer(raw, len(raw))
    ent_buf = ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY))
    blob_in = Blob(len(raw), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    blob_ent = Blob(len(_ENTROPY), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = Blob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    ok = fn(ctypes.byref(blob_in), None, ctypes.byref(blob_ent), None, None, _FLAG_UI_FORBIDDEN, ctypes.byref(blob_out))
    if not ok:
        raise OSError(UNREADABLE if not protect else "没能加密 ERP 口令。")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _path(account: str | None = None):
    from bll import erp_web

    return erp_web.profile_dir(account if account is not None else erp_web.account_name()) / FILE_NAME


def _read(account: str | None = None) -> dict:
    try:
        data = json.loads(_path(account).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def saved(host: str, account: str | None = None) -> str:
    """这台电脑上记着的、这个 ERP 主机的 ERP 账号名；没有回空串（口令不交出来）。"""
    data = _read(account)
    if str(data.get("host") or "") != str(host or ""):
        return ""
    return str(data.get("username") or "").strip()


def credentials(host: str, account: str | None = None) -> tuple[str, str]:
    """(ERP 账号, 口令)。没存过、存的是别的 ERP 主机的回 ("", "")；解不开抛 OSError（UNREADABLE）。"""
    data = _read(account)
    if str(data.get("host") or "") != str(host or "") or not data.get("username"):
        return "", ""
    try:
        secret = base64.b64decode(str(data.get("secret") or ""), validate=True)
    except ValueError as exc:
        raise OSError(UNREADABLE) from exc
    return str(data["username"]).strip(), _call(secret, protect=False).decode("utf-8")


def save(host: str, username: str, password: str, account: str | None = None) -> None:
    """记下这个人的 ERP 账号（覆盖原来那一份）。写不进去抛 OSError。"""
    from bll import clock

    name = str(username or "").strip()
    if not name or not password:
        raise ValueError("ERP 账号和口令都要填。")
    secret = base64.b64encode(_call(str(password).encode("utf-8"), protect=True)).decode("ascii")
    path = _path(account)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".part")
    tmp.write_text(json.dumps({"v": 1, "host": str(host or ""), "username": name, "secret": secret,
                               "saved_at": clock.now_str()}, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def forget(account: str | None = None) -> bool:
    """删掉这台电脑上记着的 ERP 账号。删了回 True，本来就没有回 False。"""
    try:
        _path(account).unlink()
        return True
    except FileNotFoundError:
        return False
