# -*- coding: utf-8 -*-
"""造发版签名钥匙（2026-10-11 应用内自动更新）：Ed25519 一对，私钥落发版机、公钥贴进程序。

只做一次。发版脚本（`tools/publish_release.py` / `publish_resume.py`）用这把私钥给更新清单
`ERPF-latest{后缀}.json` 签名，客户端（`bll/update/manifest.py`）用编译进程序的公钥验签——
验不过就不更新。私钥**丢了就得发一版换公钥**（新 key_id 另起一行加进 `PUBLIC_KEYS`、发一版、
等每台都升上去再换私钥签名），所以丢之前先备份到别处。

用法：
    python tools/make_release_key.py                 # 写到 <data_root>/config/erpf_release_key.pem
    python tools/make_release_key.py --out 路径      # 写到指定位置（paths.yaml 的 web_release.signing_key 要指到它）
    python tools/make_release_key.py --force         # 已经有一把时才需要：**覆盖**（旧钥匙签的清单从此没人认）

口径：
- 私钥只在发版机，不进 git（`.gitignore` 的 `*.pem`）、不进安装包；本脚本**不印私钥**，
  只印公钥与要贴进 `bll/update/manifest.py` 的那一行。
- 缺省位置与发版脚本读的是同一处（`publish_release.signing_key_path`），两边各写一份路径
  的下场就是「钥匙造在 A、脚本去 B 找」。
- 已经有一把时拒绝覆盖（铁律 1 那一族：静默覆盖等于把正在用的钥匙换掉而一句话不说）。
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import publish_release as pr  # noqa: E402


def default_key_path(web_cfg: "dict | None" = None) -> Path:
    """缺省落点 = 发版脚本会去读的那一处（`web_release.signing_key`，留空就是 `<data_root>/config/erpf_release_key.pem`）。"""
    return pr.signing_key_path(web_cfg or {})


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="make_release_key.py", allow_abbrev=False,
        description="造一对发版签名钥匙：私钥写到发版机数据盘，公钥打印出来贴进 bll/update/manifest.py。只做一次。")
    p.add_argument("--out", default="", help="私钥写到哪（缺省 <data_root>/config/erpf_release_key.pem，或 paths.yaml 里 signing_key 指的位置）")
    p.add_argument("--force", action="store_true", help="已经有一把时覆盖它（旧钥匙签的清单从此验不过，想清楚再加）")
    p.add_argument("--key-id", default="", help="写进清单的钥匙编号（缺省用 bll/update/manifest.py 的 CURRENT_KEY_ID）")
    return p


def main(argv: "list[str] | None" = None) -> int:
    args, unknown = build_parser().parse_known_args(sys.argv[1:] if argv is None else argv)
    if unknown:
        print(f"[钥匙] 不认识的参数：{' '.join(unknown)}。什么都没做；看用法加 --help。")
        return 2

    try:
        from bll.update import manifest  # noqa: PLC0415
    except ImportError:
        print("[钥匙] 程序里还没有 bll/update/manifest.py（签名与验签都在它里面），造不了钥匙。")
        return 1

    if args.out.strip():
        out = Path(args.out.strip()).expanduser()
    else:
        from bll.config import load_paths_config  # noqa: PLC0415

        out = default_key_path((load_paths_config() or {}).get("web_release") or {})

    if out.exists() and not args.force:
        print(f"[钥匙] {out} 已经有一把了，没有动它。")
        print("[钥匙] 真要换钥匙加 --force（旧钥匙签的清单从此验不过，得发一版换公钥）。")
        return 1

    try:
        pem, pub = manifest.generate_private_key_pem()
    except RuntimeError as exc:          # 没有 cryptography
        print(f"[钥匙] 造不了：{exc}")
        return 1

    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        with open(out, "wb" if args.force else "xb") as fh:
            fh.write(pem)
        try:
            os.chmod(out, 0o600)          # Windows 上基本是空操作，发版机若是 Linux 就有用
        except OSError:
            pass
    except OSError as exc:
        print(f"[钥匙] 私钥没写成（{exc.__class__.__name__}：{exc}）。")
        return 1

    key_id = args.key_id.strip() or str(getattr(manifest, "CURRENT_KEY_ID", "") or pr.DEFAULT_KEY_ID)
    registered = str((getattr(manifest, "PUBLIC_KEYS", {}) or {}).get(key_id) or "")
    print(f"[钥匙] 私钥已写到：{out}（只在这台发版机，不进 git、不进安装包；丢了就得发一版换公钥，先备份）")
    print(f"[钥匙] 公钥（base64，32 字节 Ed25519）：{pub}")
    print("[钥匙] 把下面这一行贴进 bll/update/manifest.py 的 PUBLIC_KEYS：")
    print(f'    "{key_id}": "{pub}",')
    if registered and registered != pub:
        print(f"[钥匙] 注意：程序里 key_id「{key_id}」已经登记了另一把公钥。换钥匙要另起一个 key_id"
              "（新旧并存一版，等每台都升上去再换私钥签名），别直接覆盖那一行。")
    elif not registered:
        print(f"[钥匙] 贴完、提交、发一版之后，客户端才认这把钥匙签的清单（现在 key_id「{key_id}」那一格是空的）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
