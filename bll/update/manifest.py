"""更新清单的签名与验签（2026-10-11 自动更新）。

下载页是**明文 HTTP、没有代码签名证书**（docs/发版与运维.md）：不验签的自动更新 = 任何中间人都能让每台机器
装一个任意的 exe。所以发版机用 Ed25519 私钥给清单签名，公钥编在这里（`PUBLIC_KEYS`，按 `key_id` 登记、轮换时
新旧并存一版），客户端签名缺了 / 不对 / 钥匙不认一律不更新、说出原因。

清单长这样（`tools/publish_release.build_update_manifest` 写、`verify` 读）：

    {"payload": {"schema": 1, "variant": "win10", "version": "0.16.0", "file": "ERPF-Setup-0.16.0.exe",
                 "size": 85012345, "sha256": "<64 hex>", "published_at": "2026-10-12 10:00:00", "notes": ""},
     "sig": "<base64，对 payload 规范化字节的 Ed25519 签名>", "key_id": "2026-10"}

规范化字节 = `json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")`
——Python 3.8（Win7 包）与 3.14 一致，只装 int / str。

私钥只在发版机 `<data_root>/config/erpf_release_key.pem`（`tools/make_release_key.py` 生成；`.gitignore` 的 `*.pem`），
不进 git、不进安装包。公钥是公开的，写在代码里不算泄密。

依赖 `cryptography`（Win10 包 50.x、Win7 包 42.0.5 都有 Ed25519）；万一装不上，`verify` 只会说「没法验签」，
不会放行。纯 bll。
"""

from __future__ import annotations

import base64
import json

try:  # cryptography 是 pdfminer 的依赖、两套包都带；这里显式 import 让 PyInstaller 一定收它
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519
except Exception:  # noqa: BLE001 - 没有这个库只能不验签、不更新
    InvalidSignature = None       # type: ignore[assignment]
    serialization = None          # type: ignore[assignment]
    ed25519 = None                # type: ignore[assignment]

#: 清单格式版本：客户端只认得这一版
SCHEMA = 1
#: 现在发版用的那把钥匙的编号（发版脚本签名时写进 `key_id`）
CURRENT_KEY_ID = "2026-10"
#: 程序登记的发版公钥：key_id -> base64 的 32 字节原始公钥。`tools/make_release_key.py` 生成后把它打印的那一行贴进来。
#: 轮换：新钥匙另起一个 key_id 加在这里、发一版，等每台都升到带新公钥的版本之后再换私钥签名。
PUBLIC_KEYS: dict = {
    # 2026-10-11 在发版机（这台开发机）上 `tools/make_release_key.py` 生成；私钥 `<data_root>/config/erpf_release_key.pem`
    "2026-10": "VjSj67epUXIkLHonVfPs62Fr1f6KJTZtZK9vtXO0bYI=",
}


def canonical_bytes(payload: dict) -> bytes:
    """签名与验签都对这一份字节算（见文件头）。"""
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _need_lib() -> str:
    return "" if ed25519 is not None else "这台程序没有带验签库（cryptography），没法验签。"


def generate_private_key_pem() -> tuple:
    """造一对钥匙：返回 (私钥 PEM 字节（PKCS8、不加密）, 公钥 base64)。只给 `tools/make_release_key.py` 用。"""
    why = _need_lib()
    if why:
        raise RuntimeError(why)
    key = ed25519.Ed25519PrivateKey.generate()
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption())
    return pem, public_key_b64(pem)


def _load_private(pem) -> "ed25519.Ed25519PrivateKey":
    raw = pem.encode("utf-8") if isinstance(pem, str) else bytes(pem)
    key = serialization.load_pem_private_key(raw, password=None)
    if not isinstance(key, ed25519.Ed25519PrivateKey):
        raise ValueError("这把钥匙不是 Ed25519 的")
    return key


def public_key_b64(private_key_pem) -> str:
    """从私钥 PEM 算出要贴进 `PUBLIC_KEYS` 的那串 base64。"""
    why = _need_lib()
    if why:
        raise RuntimeError(why)
    pub = _load_private(private_key_pem).public_key()
    raw = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return base64.b64encode(raw).decode("ascii")


def sign(payload: dict, private_key_pem, key_id: str = CURRENT_KEY_ID) -> dict:
    """给一份 payload 签名，交回整份清单 `{"payload", "sig", "key_id"}`。"""
    why = _need_lib()
    if why:
        raise RuntimeError(why)
    key = _load_private(private_key_pem)
    sig = key.sign(canonical_bytes(payload))
    return {"payload": dict(payload), "sig": base64.b64encode(sig).decode("ascii"), "key_id": str(key_id)}


def verify(doc, keys: dict | None = None) -> tuple:
    """验一份清单。返回 (payload, "") 或 (None, 中文原因)。`keys` 只给测试换钥匙用。"""
    keys = PUBLIC_KEYS if keys is None else keys
    if not isinstance(doc, dict):
        return None, "版本信息不是约定的格式。"
    payload = doc.get("payload")
    if not isinstance(payload, dict):
        return None, "版本信息里没有正文。"
    try:
        schema = int(payload.get("schema") or 0)
    except (TypeError, ValueError):
        schema = 0
    if schema != SCHEMA:
        return None, f"版本信息的格式（第 {schema} 版）这台程序不认。"
    key_id = str(doc.get("key_id") or "")
    pub_b64 = str(keys.get(key_id) or "")
    if not key_id or not pub_b64:
        return None, f"签名用的钥匙「{key_id or '（空）'}」这台程序不认。"
    why = _need_lib()
    if why:
        return None, why
    try:
        pub_raw = base64.b64decode(pub_b64, validate=True)
        sig = base64.b64decode(str(doc.get("sig") or ""), validate=True)
    except (ValueError, TypeError):
        return None, "签名读不出来。"
    if len(pub_raw) != 32 or len(sig) != 64:
        return None, "签名读不出来。"
    try:
        ed25519.Ed25519PublicKey.from_public_bytes(pub_raw).verify(sig, canonical_bytes(payload))
    except InvalidSignature:
        return None, "签名验不过。"
    except Exception:  # noqa: BLE001 - 钥匙本身坏了也算验不过
        return None, "签名验不过。"
    return payload, ""
