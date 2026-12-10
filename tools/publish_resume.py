# -*- coding: utf-8 -*-
"""发版续传：`publish_release.py` 的 scp 被掐断之后，接着把包发完（2026-09-16 发 0.6.12 时写）。

为什么要有这一份：这条线路只有 0.06～0.13 MB/s，exe + zip 两百多 MB 一趟要半小时以上，
0.6.11 撞的是脚本自带的 600 秒时限，0.6.12 时限已放到 6 小时却直接 `scp: Connection closed`
——scp 不会续传，掐一次就从头来。0.6.11 是手工 `tail -c +N | ssh 'cat >>'` 补完的，
这里把那套手法写成脚本，照 `docs/发版与运维.md` 的发版记录逐条做：

1. 闸门同 `publish_release._passes_publish_gate`（build_info clean、HEAD 一致、树干净）；
2. 远端已有半截文件：核 `head -c N | sha256sum` 与本机前 N 字节一致才接着传，不一致从零传；
   分块 `cat >>`，每块传完核一次远端长度，掐断了从新的长度接着来（远端多出半块就 truncate 回去）；
3. 传完在服务器上 `sha256sum` 与本机比，不一致就停；
4. zip **在服务器上生成**（与 `build_zip` 同一写法：ZIP_STORED，exe + 清单两个成员），
   不再上传第二份一百多 MB；
5. 清单 / 下载页用 `publish_release` 自己的 `build_manifest` / `_page_for_all_variants` 生成后写上去，
   恒定名与 chmod 照 `_publish_web` 第三步；
6. 签过名的更新清单 `ERPF-latest{后缀}.json`（2026-10-11 应用内自动更新）照 `_publish_web` 最后那两步：
   **恒定名落好之后**才写上去。私钥与 `publish_release` 读同一处（`load_signing_key`），
   没有私钥、签出来用程序里的公钥验不过，**连服务器之前就停**——与那边同一个 fail-closed 口径。

用法（在构建树根目录里跑，与 publish_release.py 同一份 paths.yaml）：
    python tools/publish_resume.py            # Win10
    python tools/publish_resume.py --win7     # Win7
    python tools/publish_resume.py --both     # 先 Win7 后 Win10，最后统一出页面
    python tools/publish_resume.py --dry-run  # 只看要续传什么，不连服务器（2026-10-04 加，--help 看全部）

不是替代 `publish_release.py`：正常情况仍先跑它；它在 scp 那步失败了再跑这个。
"""
from __future__ import annotations

import hashlib
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import publish_release as pr  # noqa: E402
from bll import clock  # noqa: E402
from bll.config import load_paths_config  # noqa: E402
from bll.version import VERSION  # noqa: E402

#: 每块多大。6 MB 在 0.12 MB/s 上约 50 秒一块，掐断了最多重传这么多
CHUNK = 6 * 1024 * 1024
MAX_RETRY = 30


def _ssh_opts(cfg: dict) -> list[str]:
    return pr._ssh_base(cfg) + ["-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4"]


class Remote:
    def __init__(self, cfg: dict) -> None:
        self.target = str(cfg["ssh_target"])
        self.dir = str(cfg["remote_dir"]).rstrip("/")
        self.opts = _ssh_opts(cfg)

    def run(self, cmd: str, *, stdin: bytes | None = None, timeout: int = 600) -> tuple[int, str, str]:
        r = subprocess.run(["ssh", *self.opts, self.target, cmd], input=stdin,
                           capture_output=True, timeout=timeout)
        return (r.returncode, r.stdout.decode("utf-8", "replace").strip(),
                r.stderr.decode("utf-8", "replace").strip())

    def size(self, name: str) -> int:
        code, out, _ = self.run(f"stat -c%s '{self.dir}/{name}' 2>/dev/null || echo 0")
        return int(out.strip() or 0) if code == 0 else 0

    def prefix_sha(self, name: str, n: int) -> str:
        code, out, _ = self.run(f"head -c {n} '{self.dir}/{name}' | sha256sum | cut -d' ' -f1", timeout=900)
        return out.strip() if code == 0 else ""

    def sha(self, name: str) -> str:
        code, out, _ = self.run(f"sha256sum '{self.dir}/{name}' | cut -d' ' -f1", timeout=900)
        return out.strip() if code == 0 else ""


def _local_prefix_sha(path: Path, n: int) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        left = n
        while left > 0:
            b = fh.read(min(CHUNK, left))
            if not b:
                break
            h.update(b)
            left -= len(b)
    return h.hexdigest()


def resume_upload(remote: Remote, path: Path) -> None:
    name, total = path.name, path.stat().st_size
    have = remote.size(name)
    if have > total:
        have = 0
    if have:
        if remote.prefix_sha(name, have) == _local_prefix_sha(path, have):
            print(f"[续传] {name} 远端已有 {have:,} B，前缀一致，接着传", flush=True)
        else:
            print(f"[续传] {name} 远端 {have:,} B 前缀对不上，从零传", flush=True)
            have = 0
            remote.run(f": > '{remote.dir}/{name}'")
    fails = 0
    while have < total:
        with path.open("rb") as fh:
            fh.seek(have)
            block = fh.read(CHUNK)
        t0 = time.monotonic()
        code, _out, err = remote.run(f"cat >> '{remote.dir}/{name}'", stdin=block, timeout=1800)
        now = remote.size(name)
        if code == 0 and now == have + len(block):
            have, fails = now, 0
            rate = len(block) / max(time.monotonic() - t0, 0.01) / 1048576
            print(f"[续传] {name} {have:,}/{total:,} B（{have * 100 // total}%，{rate:.2f} MB/s）", flush=True)
            continue
        fails += 1
        print(f"[续传] 这一块没传全（code={code} 远端 {now:,} B，{err[-80:]}），第 {fails} 次重试", flush=True)
        if now < have or fails > MAX_RETRY:
            raise SystemExit(f"续传失败：{name}")
        if now != have:
            remote.run(f"truncate -s {have} '{remote.dir}/{name}'")
        time.sleep(min(5 * fails, 60))


def finish_variant(remote: Remote, v: pr.Variant, now, key_pem=None, notes: str = "") -> None:
    """把一个变体续传完并补齐清单 / zip / 恒定名 / 更新清单。

    `key_pem`（2026-10-11）：签更新清单的私钥，`main` 从 `pr.load_signing_key` 取来；没有就停，
    一个字节都不传——传上去的包没有验得过的清单，每台机器的自动更新都会白跑。签名在**续传之前**做
    （SHA-256 那时就有了），签不成不往下走。"""
    setup = ROOT / "dist_installer" / v.setup_name(VERSION)
    if not setup.is_file():
        raise SystemExit(f"找不到当前版本的安装包：{setup}")
    ok, problems = pr.check_build_is_publishable(v)
    if not ok:
        raise SystemExit("闸门没过：" + "；".join(problems))
    sha = hashlib.sha256(setup.read_bytes()).hexdigest()
    if key_pem is None:
        raise SystemExit("没有签名私钥，更新清单签不了；没有续传。")
    payload = pr.build_update_manifest(VERSION, v, setup.name, setup.stat().st_size, sha, now, notes=notes)
    update_doc, why = pr.signed_update_doc(payload, key_pem)
    if update_doc is None:
        raise SystemExit(f"更新清单没签成，没有续传：{why}")
    resume_upload(remote, setup)
    got = remote.sha(setup.name)
    if got != sha:
        raise SystemExit(f"远端 {setup.name} 的 SHA-256 与本机不一致：{got} vs {sha}")
    print(f"[完成] {setup.name} 远端 SHA-256 与本机一致", flush=True)

    manifest = pr.build_manifest(VERSION, setup.name, sha, now, v)
    code, _o, err = remote.run(f"cat > '{remote.dir}/{v.manifest}'", stdin=manifest.encode("utf-8"))
    if code != 0:
        raise SystemExit(f"清单没写上：{err}")
    zip_name = setup.with_suffix(".zip").name
    py = ("import zipfile\n"
          f"z=zipfile.ZipFile('{remote.dir}/{zip_name}','w',zipfile.ZIP_STORED)\n"
          f"z.write('{remote.dir}/{setup.name}','{setup.name}')\n"
          f"z.writestr('{v.manifest}',open('{remote.dir}/{v.manifest}',encoding='utf-8').read())\n"
          "z.close()\n")
    code, _o, err = remote.run("python3 -", stdin=py.encode("utf-8"), timeout=900)
    if code != 0:
        raise SystemExit(f"服务器上生成 zip 失败（服务器要有 python3）：{err}")
    code, _o, err = remote.run(
        f"cd {remote.dir} && cp -f {setup.name} {v.latest} && cp -f {setup.name} {v.latest_raw}"
        f" && cp -f {zip_name} {v.latest_zip} && chmod 644 * && chmod 755 .")
    if code != 0:
        raise SystemExit(f"恒定名没落上：{err}")
    print(f"[完成] {v.latest} / {v.latest_raw} / {v.latest_zip} 已指向 {setup.name}", flush=True)
    # 更新清单**最后**写（2026-10-11）：恒定名已经指向新包，客户端读到它时文件已经在了
    code, _o, err = remote.run(
        f"cat > '{remote.dir}/{v.manifest_json}' && chmod 644 '{remote.dir}/{v.manifest_json}'",
        stdin=pr.update_manifest_text(update_doc).encode("utf-8"))
    if code != 0:
        raise SystemExit(f"更新清单 {v.manifest_json} 没写上（包与恒定名已经在服务器上了）：{err}")
    print(f"[完成] {v.manifest_json} 已写上（key_id {update_doc['key_id']}），应用内自动更新从此看得到 {VERSION}",
          flush=True)


def build_parser():
    """命令行参数（2026-10-04 加）：原先认不出的参数一律当没看见、照常续传，`--help` 也一样。"""
    import argparse

    p = argparse.ArgumentParser(
        prog="publish_resume.py",
        allow_abbrev=False,  # `--pr` 不许被认成 --prune、`--a` 不许被认成 --allow-dirty
        description="publish_release.py 的上传断了之后接着传完：核过服务器上半截文件的前缀再续，"
                    "zip 在服务器上生成，清单 / 下载页 / 恒定名照原脚本补齐。")
    who = p.add_mutually_exclusive_group()
    who.add_argument("--win7", action="store_true", help="续传 Win7 那份（缺省 Win10）")
    who.add_argument("--both", action="store_true", help="先 Win7 后 Win10，最后统一出下载页")
    p.add_argument("--dry-run", action="store_true",
                   help="只看：查闸门、算本机 SHA-256、说要续传什么，不连服务器")
    p.add_argument("--notes", default="",
                   help="写进更新清单 notes 的一句话（应用内更新提示给人看的；缺省留空）")
    return p


def _dry_run(cfg: dict, order: list) -> int:
    """`--dry-run`：只在本机查和算，一个网络连接都不开（不建 Remote、不问服务器有多少字节）。"""
    worst = 0
    for v in order:
        setup = ROOT / "dist_installer" / v.setup_name(VERSION)
        print(f"[续传] 只看不传（--dry-run）：{v.title} 那份")
        if not setup.is_file():
            print(f"[续传]   找不到当前版本的安装包：{setup}")
            worst = 1
            continue
        ok, problems = pr.check_build_is_publishable(v)
        print(f"[续传]   安装包：{setup.name}（{setup.stat().st_size / 1048576:.1f} MB）")
        print(f"[续传]   SHA-256：{hashlib.sha256(setup.read_bytes()).hexdigest()}")
        print("[续传]   闸门：" + ("通过" if ok else "不通过——" + "；".join(p.rstrip("。") for p in problems)))
        worst = worst or (0 if ok else 1)
    print(f"[续传]   会续传到：{cfg.get('ssh_target')}:{str(cfg.get('remote_dir')).rstrip('/')}/")
    key_pem, why = pr.load_signing_key(cfg)
    if key_pem is None:
        print(f"[续传]   更新清单：签不了，真续传时会在连服务器之前停下：{why}")
    else:
        print(f"[续传]   更新清单：有签名私钥（{pr.signing_key_path(cfg)}），恒定名落好之后会写上"
              f" {'、'.join(v.manifest_json for v in order)}")
    print("[续传] 没有连服务器、没有上传。")
    return worst


def main(argv: "list[str] | None" = None) -> int:
    args, unknown = build_parser().parse_known_args(sys.argv[1:] if argv is None else argv)
    if unknown:
        print(f"[续传] 不认识的参数：{' '.join(unknown)}。什么都没做；看用法加 --help。")
        return 2
    cfg = (load_paths_config() or {}).get("web_release") or {}
    if not all(str(cfg.get(k) or "").strip() for k in ("ssh_target", "remote_dir")):
        print("[续传] 没有配置发布目标（config/paths.yaml 的 web_release），什么都不做。")
        return 0
    if args.both:
        order = [pr.VARIANTS["win7"], pr.VARIANTS["win10"]]
    else:
        order = [pr.VARIANTS["win7"] if args.win7 else pr.VARIANTS["win10"]]
    if args.dry_run:
        return _dry_run(cfg, order)
    # 签名私钥（2026-10-11）：连服务器之前先确认在、读得出；没有就停，一个字节都不传
    key_pem, why = pr.load_signing_key(cfg)
    if key_pem is None:
        print(f"[续传] 不能续传：{why}")
        print("[续传] 已停下，没有连服务器、没有上传。")
        return 1
    remote = Remote(cfg)
    now = clock.now()
    for v in order:
        finish_variant(remote, v, now, key_pem, notes=args.notes)
    last = order[-1]
    # zip_path 只用来判「有没有 zip 那一行」，zip 已在服务器上生成，给个占位即可
    page = pr._page_for_all_variants(VERSION, now, last, Path("zip-on-server"), cfg)
    code, _o, err = remote.run(f"cat > '{remote.dir}/index.html' && chmod 644 '{remote.dir}/index.html'",
                               stdin=page.encode("utf-8"))
    if code != 0:
        raise SystemExit(f"下载页没写上：{err}")
    print("[完成] 下载页已更新", flush=True)
    names = " ".join(f"ERPF-Setup-{VERSION}{s}.exe ERPF-Setup-latest{s}.exe ERPF-Setup-latest{s}.dat"
                     for s in ("", "-win7"))
    _code, out, _ = remote.run(f"cd {remote.dir} && sha256sum {names}", timeout=900)
    print(out, flush=True)
    url = str(cfg.get("public_url") or "").strip()
    if url:
        print(f"[完成] 下载页：{url}——发完照发版记录的路子核公网 Content-Length 与首尾各 1 MB。", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
