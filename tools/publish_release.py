# -*- coding: utf-8 -*-
"""把刚出炉的安装包发布出去：本地取包目录 + 云服务器网页下载（两路各自可配可跳）。

v0.4.1 收尾（2026-08-30）补的本地目录发布；2026-08-31 用户拍板「和明言大脑
一样开放网页下载」，加了云端一路——同一台阿里云 ECS，照明言大脑的路子：
**免登录下载页 + 恒定下载链接**（明言大脑是 FastAPI 动态页 + APK 原地覆盖；
ERPF 没有服务端进程，用 nginx 静态目录 + 发布时现生成的 index.html，效果一样）。

用法：`build_installer.bat` 出完安装包后自动调用；也可手动跑。

配置都在 `config/paths.yaml`（模板见 paths.example.yaml）：
- `release_dir`  —— 本地/共享盘取包目录，留空跳过；
- `web_release:` —— ssh_target / remote_dir / public_url 三项全填才上传，
  任一留空**如实说并跳过**——不猜地址、不往任何没被指定的地方传文件。

云端发布动作：
1. 生成静态下载页 index.html（版本号/大小/SHA-256/发布时间都烤在页里，
   工控绿黑、纯文字，与应用一个风格）；
2. 把安装包装一份 zip（2026-09-06 加，理由见 build_zip：http 站点上浏览器会拦 exe）；
3. scp 传 带版本号的安装包 + zip + ERPF-最新版本.txt + index.html 到 remote_dir
   （两个恒定名 ERPF-Setup-latest.exe / .zip 由服务器端 cp 复制出来）；
4. 服务器上 chmod 保证 nginx（www-data）读得到。

nginx 侧的 location /erpf/ 是一次性配好的（见 docs/装机与部署.md 6.0）。
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MANIFEST_NAME = "ERPF-最新版本.txt"
LATEST_NAME = "ERPF-Setup-latest.exe"
LATEST_ZIP_NAME = "ERPF-Setup-latest.zip"
#: 同一个安装包、换个浏览器不认识的扩展名（2026-09-06 加，理由见下载页「下载被拦住了」段）。
#: SmartScreen 盯的是 exe/msi/zip 这些眼熟的容器；.dat 不在名单里，下下来改回 .exe 就能装。
LATEST_RAW_NAME = "ERPF-Setup-latest.dat"


def build_zip(setup: Path, manifest: str) -> Path:
    """把安装包装进 zip，与 exe 并排发布（2026-09-06 加）。

    为什么必须有这一份（当天实测）：下载页是**纯 HTTP**（没有备案域名就上不了 HTTPS），
    而 Edge/Chrome 对 http 来源的可执行文件一律判「不安全下载已阻止」，**请求根本不发出**
    ——服务器访问日志里只有页面 200、没有 .exe 那一行，看着像服务器坏了，其实是浏览器拦的。
    微信内置浏览器更直接，连 exe 链接都不给点。

    ⚠ zip 也不是万灵药：同日现场反馈 **Edge 把 zip 也拦了一次**。那是 SmartScreen 的
    「信誉度」拦截（包没买代码签名证书、下载量又少），与 http 无关，换 HTTPS 也照拦。
    所以下载页同时给三条路：下载栏里点「保留」、下 zip、下 `.dat` 改名。根治要买代码签名证书。

    ZIP_STORED 不再压缩：exe 已经是 lzma2 压过的，再压一遍只多等几分钟、省不下几 MB。
    顺手把版本清单也装进去，解压出来就能核对 SHA-256。
    """
    out = setup.with_suffix(".zip")
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        z.write(setup, setup.name)
        z.writestr(MANIFEST_NAME, manifest)
    return out


def build_manifest(version: str, setup_name: str, sha: str, now: datetime) -> str:
    """版本清单正文（本地目录与云端放的是同一份）。"""
    return (
        f"版本：{version}\n"
        f"发布时间：{now:%Y-%m-%d %H:%M:%S}\n"
        f"文件：{setup_name}（{LATEST_NAME} 是同一份）\n"
        f"SHA-256：{sha}\n"
        f"浏览器拦下 exe 时：改下 {LATEST_ZIP_NAME}（解压即是同一个安装包），\n"
        f"或下 {LATEST_RAW_NAME} 后把扩展名改回 .exe。\n"
    )


def build_download_page(version: str, setup_name: str, size_bytes: int,
                        sha: str, now: datetime, zip_name: str = "") -> str:
    """静态下载页。纯文字、工控绿黑，禁 emoji/图形记号（产品线约定同样管网页）。

    所有事实（版本/大小/SHA-256/时间）在发布时烤进页面——没有服务端进程，
    页面永远和旁边的安装包同一次发布产出，不会互相说不上话。
    """
    mb = size_bytes / 1048576
    zip_row = (
        f'      <tr><td>备选一</td><td><a href="{LATEST_ZIP_NAME}">{LATEST_ZIP_NAME}</a>'
        f"（同一个安装包，装在 zip 里）</td></tr>\n" if zip_name else "")
    raw_row = (
        f'      <tr><td>备选二</td><td><a href="{LATEST_RAW_NAME}">{LATEST_RAW_NAME}</a>'
        f"（同一个安装包，下完把扩展名改回 .exe）</td></tr>\n")
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>明之言ERPF系统 下载</title>
<style>
  body {{ background: #05070c; color: #e8edf4; margin: 0;
         font-family: "Microsoft YaHei", "PingFang SC", sans-serif; }}
  .wrap {{ max-width: 640px; margin: 0 auto; padding: 48px 24px; }}
  h1 {{ font-size: 22px; font-weight: 600; margin: 0 0 4px; }}
  .sub {{ color: #8b95a5; font-size: 13px; margin-bottom: 32px; }}
  .card {{ background: #0e131d; border: 1px solid #1c2534;
           border-radius: 3px; padding: 24px; }}
  .ver {{ font-size: 16px; margin-bottom: 16px; }}
  .btn {{ display: block; text-align: center; background: #27c06b;
          color: #05070c; text-decoration: none; font-weight: 600;
          padding: 12px 0; border-radius: 2px; margin: 20px 0 8px; }}
  .btn:hover {{ background: #2fd97b; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  td {{ padding: 6px 0; vertical-align: top; }}
  td:first-child {{ color: #8b95a5; width: 88px; white-space: nowrap; }}
  .sha {{ word-break: break-all; font-family: Consolas, monospace;
          font-size: 12px; color: #b7c0cd; }}
  .note {{ color: #8b95a5; font-size: 13px; line-height: 1.8;
           margin-top: 28px; }}
  .note b {{ color: #c8d1dd; }}
  code {{ font-family: Consolas, monospace; color: #e8edf4;
          background: #0e131d; padding: 1px 4px; border-radius: 2px; }}
  a {{ color: #53b2cf; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>明之言ERPF系统</h1>
  <div class="sub">钢化玻璃厂订单核对与 AI 交互桌面应用（Windows）</div>
  <div class="card">
    <div class="ver">当前版本 {version}</div>
    <table>
      <tr><td>发布时间</td><td>{now:%Y-%m-%d %H:%M}</td></tr>
      <tr><td>安装包大小</td><td>{mb:.1f} MB</td></tr>
      <tr><td>SHA-256</td><td class="sha">{sha}</td></tr>
    </table>
    <a class="btn" href="{LATEST_NAME}">下载安装包（{version}）</a>
    <table>
{zip_row}{raw_row}      <tr><td>带版本号包</td><td><a href="{quote(setup_name)}">{setup_name}</a></td></tr>
      <tr><td>版本清单</td><td><a href="{quote(MANIFEST_NAME)}">{MANIFEST_NAME}</a></td></tr>
    </table>
  </div>
  <div class="note">
    <b>下载被拦住了怎么办</b><br>
    这个安装包是公司自己出的，没有买对外的代码签名证书，
    Edge 与 Chrome 会把它当成「不常规的下载」挡下来（有时连提示都不给）。
    文件本身没问题，按下面的顺序试：<br><br>
    <b>一、让浏览器放行（最快）</b>：点下载后，在浏览器右上角或右下角的下载列表里找到被挡的那条，
    点它右边的「…」，选「保留」；如果又弹出一句「此文件可能有害」，
    点「显示更多」再点「仍然保留」。两步点完文件就下下来了。<br>
    <b>二、下上面的 zip</b>：解压出来就是同一个安装包。<br>
    <b>三、下上面的 .dat</b>：这个扩展名浏览器不拦。下完把文件名末尾的
    <code>.dat</code> 改成 <code>.exe</code> 再双击。看不到扩展名的话，
    在文件资源管理器的「查看」里勾上「文件扩展名」。<br><br>
    在微信里点开本页是下不了的，请复制地址到 Edge 或 Chrome 里打开。
    装的时候 Windows 若提示「已保护你的电脑」，点「更多信息」再点「仍要运行」。<br><br>
    升级说明：直接运行新安装包覆盖安装即可，不用先卸载；
    数据与本机配置全部保留。下载后可用清单里的 SHA-256 核对文件完整性。
  </div>
</div>
</body>
</html>
"""


def _publish_local(release_dir: str, setup: Path, manifest: str,
                   zip_path: Path | None = None) -> int:
    target = Path(release_dir)
    try:
        target.mkdir(parents=True, exist_ok=True)
        shutil.copy2(setup, target / setup.name)
        shutil.copy2(setup, target / LATEST_NAME)
        shutil.copy2(setup, target / LATEST_RAW_NAME)
        if zip_path is not None:
            shutil.copy2(zip_path, target / LATEST_ZIP_NAME)
        (target / MANIFEST_NAME).write_text(manifest, encoding="utf-8")
    except OSError as exc:
        print(f"[发布] 本地取包目录发布失败（{exc}），请检查 {target}。")
        return 1
    print(f"[发布] 已发布 {setup.name}（{setup.stat().st_size / 1048576:.1f} MB）到 {target}")
    return 0


def _ssh_base(cfg: dict) -> list[str]:
    base = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=15"]
    key = str(cfg.get("ssh_key") or "").strip()
    if key:
        base += ["-i", str(Path(key).expanduser())]
    return base


def _publish_web(cfg: dict, setup: Path, manifest: str, page: str,
                 zip_path: Path | None = None) -> int:
    target, remote = str(cfg["ssh_target"]), str(cfg["remote_dir"]).rstrip("/")
    opts = _ssh_base(cfg)
    staging = setup.parent
    (staging / MANIFEST_NAME).write_text(manifest, encoding="utf-8")
    (staging / "index.html").write_text(page, encoding="utf-8")

    payload = [str(setup)]
    if zip_path is not None:
        payload.append(str(zip_path))
    payload += [str(staging / MANIFEST_NAME), str(staging / "index.html")]
    rename_zip = f" && cp -f {zip_path.name} {LATEST_ZIP_NAME}" if zip_path is not None else ""

    steps = [
        (["ssh", *opts, target, f"mkdir -p {remote}"], "建远端目录"),
        (["scp", *opts, *payload, f"{target}:{remote}/"], "上传安装包与下载页"),
        (["ssh", *opts, target,
          f"cd {remote} && cp -f {setup.name} {LATEST_NAME}"
          f" && cp -f {setup.name} {LATEST_RAW_NAME}{rename_zip}"
          f" && chmod 644 * && chmod 755 ."], "服务器上落恒定名"),
    ]
    for cmd, said in steps:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            err = (r.stderr or r.stdout or "").strip().splitlines()
            print(f"[发布] 云端发布在「{said}」这步失败：{err[-1] if err else '无输出'}")
            print("[发布] 网页上仍是旧版本，请排查后重跑本脚本。")
            return 1
    url = str(cfg.get("public_url") or "").strip()
    print(f"[发布] 云端已更新：{setup.name} 已上传，{LATEST_NAME} 已指向它。")
    if zip_path is not None:
        print(f"[发布] 同时放了 {LATEST_ZIP_NAME} 与 {LATEST_RAW_NAME}（浏览器拦 exe 时的两条备选）。")
    if url:
        print(f"[发布] 下载页：{url}")
    return 0


def main() -> int:
    from bll.config import load_paths_config
    from bll.version import VERSION

    cfg = load_paths_config() or {}
    release_dir = str(cfg.get("release_dir") or "").strip()
    web = cfg.get("web_release") or {}
    web_ready = all(str(web.get(k) or "").strip()
                    for k in ("ssh_target", "remote_dir"))

    if not release_dir and not web_ready:
        print("[发布] 没有配置发布目标（config/paths.yaml 的 release_dir 或 web_release），跳过发布。")
        print("[发布] 填好其中任意一路再重跑本脚本，网页/取包目录就会自动拿到新版。")
        return 0

    setup = ROOT / "dist_installer" / f"ERPF-Setup-{VERSION}.exe"
    if not setup.is_file():
        print(f"[发布] 找不到当前版本的安装包：{setup}")
        print("[发布] 先跑 build_installer.bat；若版本号刚改过，确认 erpf.iss 已同步。")
        return 1

    now = datetime.now()
    sha = hashlib.sha256(setup.read_bytes()).hexdigest()
    manifest = build_manifest(VERSION, setup.name, sha, now)
    try:
        zip_path = build_zip(setup, manifest)
    except OSError as exc:
        print(f"[发布] zip 备份包没打成（{exc}），本次只发 exe。")
        zip_path = None

    rc = 0
    if release_dir:
        rc |= _publish_local(release_dir, setup, manifest, zip_path)
    else:
        print("[发布] 本地取包目录（release_dir）未配置，跳过这一路。")
    if web_ready:
        page = build_download_page(VERSION, setup.name, setup.stat().st_size, sha, now,
                                   zip_name=zip_path.name if zip_path else "")
        rc |= _publish_web(web, setup, manifest, page, zip_path)
    else:
        print("[发布] 云服务器（web_release）未配置，跳过这一路。")
    return rc


if __name__ == "__main__":
    sys.exit(main())
