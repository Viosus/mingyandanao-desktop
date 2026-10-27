"""把 ERP 助手扩展打成签过名的更新包、传到下载目录（2026-10-27，电脑版代为更新扩展）。

用法（发版机上，先 --dry-run）：

    python tools/publish_erp_extension.py --src D:\\ERP拓展\\erp-assistant-extension --dry-run
    python tools/publish_erp_extension.py --src D:\\ERP拓展\\erp-assistant-extension [--notes "…"]

做的事：
1. 读 `src/manifest.json` 的版本号；除 manifest.json 以外的文件放进 `v<版本>/`，manifest 里引用的路径前面接
   `v<版本>/`（`versioned_manifest`）。为什么分版本目录见 `bll/update/erp_extension.py` 文件头。
   跳过 `*.bak`、`README.md`、点开头的；别的后缀不在 `erp_extension.ALLOWED_SUFFIXES` 里就拒绝（客户端也不收）。
2. 打成 `ERP-extension-<版本>.zip`：按名字排序、固定时间戳——同一份源码打两遍字节相同。
3. 清单 payload：`product = erp-extension`、`erp_hosts` = content_scripts 的 matches 里的主机；用发版私钥签名，
   **签完用程序里的公钥验一遍、再拿客户端那一套 `erp_extension.validate_zip` 核 zip**——客户端不收的包在这儿就拦下。
4. 不是 `--dry-run`：scp zip → scp 清单（**最后一步**，客户端读到清单时 zip 一定已经在了）→ chmod 644。
   上传目标、签名私钥同 `tools/publish_release.py`（`paths.yaml` 的 `web_release`、`<data_root>/config/erpf_release_key.pem`）。
   不删服务器上的旧包（一份不到 100 KB）。zip 同时留一份在 `--out`（缺省是 src 旁边的「发布」目录），手动装用的就是它。

返回码：0 成了；1 没成（原因印出来）；2 参数不认识（什么都没做）。
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

#: 打包时跳过的（源码文件夹里的备份与说明）
SKIP_SUFFIXES = (".bak",)
SKIP_NAMES = frozenset({"readme.md"})
#: zip 里每个文件的时间戳（固定，好让同一份源码打两遍字节相同）
ZIP_TIME = (2026, 1, 1, 0, 0, 0)


def _prefixed(value, prefix: str):
    if isinstance(value, str) and value.strip() and "://" not in value:
        return prefix + value.strip().lstrip("/")
    return value


def versioned_manifest(doc: dict, version: str) -> dict:
    """manifest 里引用文件的那几格都接上 `v<版本>/`（扩展加载时从这里读）。别的格原样。"""
    prefix = f"v{version}/"
    out = json.loads(json.dumps(doc))
    background = out.get("background")
    if isinstance(background, dict):
        if "service_worker" in background:
            background["service_worker"] = _prefixed(background["service_worker"], prefix)
        if isinstance(background.get("scripts"), list):
            background["scripts"] = [_prefixed(x, prefix) for x in background["scripts"]]
    for script in out.get("content_scripts") or []:
        if isinstance(script, dict):
            for key in ("js", "css"):
                if isinstance(script.get(key), list):
                    script[key] = [_prefixed(x, prefix) for x in script[key]]
    for war in out.get("web_accessible_resources") or []:
        if isinstance(war, dict) and isinstance(war.get("resources"), list):
            war["resources"] = [_prefixed(x, prefix) for x in war["resources"]]
    if isinstance(out.get("icons"), dict):
        out["icons"] = {k: _prefixed(v, prefix) for k, v in out["icons"].items()}
    action = out.get("action")
    if isinstance(action, dict):
        if "default_popup" in action:
            action["default_popup"] = _prefixed(action["default_popup"], prefix)
        icon = action.get("default_icon")
        if isinstance(icon, dict):
            action["default_icon"] = {k: _prefixed(v, prefix) for k, v in icon.items()}
        elif isinstance(icon, str):
            action["default_icon"] = _prefixed(icon, prefix)
    if "options_page" in out:
        out["options_page"] = _prefixed(out["options_page"], prefix)
    if isinstance(out.get("options_ui"), dict) and "page" in out["options_ui"]:
        out["options_ui"]["page"] = _prefixed(out["options_ui"]["page"], prefix)
    if isinstance(out.get("side_panel"), dict) and "default_path" in out["side_panel"]:
        out["side_panel"]["default_path"] = _prefixed(out["side_panel"]["default_path"], prefix)
    return out


def erp_hosts(doc: dict) -> list:
    """content_scripts 的 matches 里的主机（小写、去重、排序）——客户端只在本厂 ERP 是其中之一时才装。"""
    hosts: set = set()
    for script in doc.get("content_scripts") or []:
        for pattern in (script or {}).get("matches") or []:
            try:
                host = (urlsplit(str(pattern)).hostname or "").lower()
            except ValueError:
                host = ""
            if host and "*" not in host:
                hosts.add(host)
    return sorted(hosts)


def source_files(src: Path) -> tuple:
    """(要放进 v<版本>/ 的文件 [(包里相对路径, 本机路径)], 拒收的原因)。"""
    from bll.update.erp_extension import ALLOWED_SUFFIXES

    files = []
    for path in sorted(src.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(src).as_posix()
        if rel == "manifest.json":
            continue
        name = path.name.lower()
        if any(part.startswith(".") for part in path.relative_to(src).parts) or name in SKIP_NAMES \
                or name.endswith(SKIP_SUFFIXES) or "__pycache__" in rel:
            continue
        if path.suffix.lower() not in ALLOWED_SUFFIXES:
            return [], f"{rel} 这种文件不能放进扩展包（客户端不收 {path.suffix or '没有后缀的'}）"
        files.append((rel, path))
    return files, ""


def build_zip(src: Path) -> tuple:
    """打包。返回 (zip 字节, 版本号, manifest dict（原样）, "") 或 (None, "", None, 原因)。"""
    try:
        doc = json.loads((src / "manifest.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return None, "", None, f"{src / 'manifest.json'} 读不出来（{exc.__class__.__name__}）"
    version = str(doc.get("version") or "").strip()
    if not version:
        return None, "", None, "manifest.json 里没有版本号"
    files, why = source_files(src)
    if why:
        return None, "", None, why
    if not files:
        return None, "", None, "源码文件夹里除了 manifest.json 什么都没有"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        def put(name: str, data: bytes) -> None:
            info = zipfile.ZipInfo(name, date_time=ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)

        manifest_text = json.dumps(versioned_manifest(doc, version), ensure_ascii=False, indent=2) + "\n"
        put("manifest.json", manifest_text.encode("utf-8"))
        for rel, path in files:
            put(f"v{version}/{rel}", path.read_bytes())
    return buf.getvalue(), version, doc, ""


def build_payload(version: str, file_name: str, data: bytes, hosts: list, now: datetime, notes: str = "") -> dict:
    from bll.update import manifest as manifest_mod
    from bll.update.erp_extension import PRODUCT

    return {
        "schema": manifest_mod.SCHEMA,
        "product": PRODUCT,
        "version": str(version),
        "file": str(file_name),
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "erp_hosts": list(hosts),
        "published_at": f"{now:%Y-%m-%d %H:%M:%S}",
        "notes": str(notes or ""),
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="把 ERP 助手扩展打成签过名的更新包并传到下载目录", allow_abbrev=False)
    p.add_argument("--src", required=True, help="扩展源码文件夹（里面直接是 manifest.json）")
    p.add_argument("--out", default="", help="zip 与清单在本机留一份的目录（缺省：src 旁边的「发布」）")
    p.add_argument("--notes", default="", help="写进清单的一句说明（可空）")
    p.add_argument("--dry-run", action="store_true", help="只打包、签名、核对，不上传")
    return p


def main(argv: "list[str] | None" = None) -> int:
    parser = build_parser()
    args, unknown = parser.parse_known_args(argv)
    if unknown:
        print(f"[扩展] 不认识的参数：{' '.join(unknown)}。什么都没做；看用法加 --help。")
        return 2

    from bll import clock
    from bll.config import load_paths_config
    from bll.update import erp_extension
    import tools.publish_release as pr

    src = Path(args.src).expanduser()
    if not (src / "manifest.json").is_file():
        print(f"[扩展] {src} 里没有 manifest.json。")
        return 1
    data, version, doc, why = build_zip(src)
    if data is None:
        print(f"[扩展] 没打成包：{why}。")
        return 1
    hosts = erp_hosts(doc)
    if not hosts:
        print("[扩展] manifest.json 的 content_scripts 里认不出 ERP 的主机，客户端不会装它。")
        return 1
    file_name = f"ERP-extension-{version}.zip"
    out = Path(args.out).expanduser() if args.out else src.parent / "发布"
    out.mkdir(parents=True, exist_ok=True)
    zip_path = out / file_name
    zip_path.write_bytes(data)
    _, why = erp_extension.validate_zip(zip_path, version)
    if why:
        print(f"[扩展] 打出来的包客户端不会收：{why}。")
        return 1

    web = (load_paths_config() or {}).get("web_release") or {}
    key_pem, why = pr.load_signing_key(web)
    if key_pem is None:
        print(f"[扩展] {why}")
        return 1
    payload = build_payload(version, file_name, data, hosts, clock.now(), args.notes)
    signed, why = pr.signed_update_doc(payload, key_pem)
    if signed is None:
        print(f"[扩展] {why}")
        return 1
    manifest_path = out / erp_extension.MANIFEST_NAME
    manifest_path.write_text(pr.update_manifest_text(signed), encoding="utf-8")
    print(f"[扩展] {file_name}：{payload['size']} 字节，sha256 {payload['sha256']}，ERP 主机 {', '.join(hosts)}。")
    print(f"[扩展] 本机留了一份：{zip_path}、{manifest_path}")

    if args.dry_run:
        target = f"{web.get('ssh_target') or '（没配）'}:{str(web.get('remote_dir') or '（没配）').rstrip('/')}/"
        print(f"[扩展] --dry-run：没有上传。真发会传到 {target}")
        return 0
    if not all(str(web.get(k) or "").strip() for k in ("ssh_target", "remote_dir")):
        print("[扩展] 没有配置发布目标（config/paths.yaml 的 web_release），没有上传。")
        return 1
    target, remote = str(web["ssh_target"]), str(web["remote_dir"]).rstrip("/")
    opts = pr._ssh_base(web)  # noqa: SLF001 - 同一套 ssh 参数
    steps = [
        (["scp", *opts, str(zip_path), f"{target}:{remote}/"], "上传扩展包"),
        (["scp", *opts, str(manifest_path), f"{target}:{remote}/"], "上传清单"),
        (["ssh", *opts, target, f"cd {remote} && chmod 644 {file_name} {erp_extension.MANIFEST_NAME}"], "落权限"),
    ]
    for cmd, said in steps:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        if r.returncode != 0:
            err = (r.stderr or r.stdout or "").strip().splitlines()
            print(f"[扩展] 「{said}」这步没成：{err[-1] if err else '没有输出'}")
            return 1
    print(f"[扩展] 已上传，电脑版下一次检查时会装上 {version}（key_id {signed.get('key_id')}）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
